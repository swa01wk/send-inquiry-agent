import { describe, expect, it, vi } from 'vitest'
import type { RelayEventEnvelope, RelaySession } from '@sumukhj1219-wkt-org/relay-web-sdk'
import type { SseEvent } from '../types/contracts'
import {
  ACTION_DRAFT,
  ACTION_TURN_DONE,
  ACTION_UI_CARD,
  RelayChatTransport,
  type RelayTransportDeps,
} from './relayTransport'

type Handler = (event: RelayEventEnvelope) => void
type Action = (params: Record<string, unknown>) => void

/** A stand-in for the SDK session: the test plays the gateway's side. */
class FakeRelaySession {
  actions = new Map<string, Action>()
  handlers = new Map<string, Handler[]>()
  stateHandlers: ((state: string) => void)[] = []
  sent: string[] = []
  connected = false
  connectFails = false
  disconnected = false

  registerAction(name: string, handler: Action) {
    this.actions.set(name, handler)
    return () => this.actions.delete(name)
  }
  on(type: string, handler: Handler) {
    this.handlers.set(type, [...(this.handlers.get(type) ?? []), handler])
    return () => undefined
  }
  state = 'disconnected'
  // Like the SDK: a new listener hears the current state at once.
  onConnectionState(handler: (state: string) => void) {
    this.stateHandlers.push(handler)
    handler(this.state)
    return () => undefined
  }
  async connect() {
    this.setState('connecting')
    if (this.connectFails) {
      this.setState('error')
      throw new Error('websocket error')
    }
    this.connected = true
    this.setState('ready')
  }
  disconnect() {
    this.disconnected = true
  }
  sendText(text: string) {
    if (!this.connected) throw new Error('not connected')
    this.sent.push(text)
  }

  emit(
    type: string,
    payload: Record<string, unknown> = {},
    metadata: Record<string, unknown> = {},
  ) {
    for (const h of this.handlers.get(type) ?? []) h({ type, payload, metadata })
  }
  action(name: string, params: Record<string, unknown>) {
    this.actions.get(name)?.(params)
  }
  setState(state: string) {
    this.state = state
    for (const h of this.stateHandlers) h(state)
  }
}

function setup(overrides: Partial<RelayTransportDeps> = {}) {
  const fake = new FakeRelaySession()
  const start = vi.fn(async () => ({
    relay_session_id: 'relay-s-1',
    relay_token: 'dev-token',
    agent_id: 'sia-intake',
  }))
  const create = vi.fn(() => fake as unknown as RelaySession)
  const recorded: SseEvent[] = []
  const transport = new RelayChatTransport({
    gatewayUrl: 'http://gw:8080',
    start,
    create,
    record: (e) => recorded.push(e),
    ...overrides,
  })
  return { fake, start, create, transport, recorded }
}

async function flushMicrotasks() {
  for (let i = 0; i < 5; i++) await Promise.resolve()
}

describe('RelayChatTransport', () => {
  it('starts one Relay session per SIA session with the ids SIA returned', async () => {
    const { fake, start, create, transport } = setup()
    const turn = transport.sendMessage(
      'sia-1',
      'hello',
      () => undefined,
      new AbortController().signal,
    )
    await flushMicrotasks()
    expect(start).toHaveBeenCalledWith('sia-1')
    expect(create).toHaveBeenCalledWith({
      gatewayUrl: 'http://gw:8080',
      agentId: 'sia-intake',
      sessionId: 'relay-s-1',
      devToken: 'dev-token',
      transport: 'text-only',
    })
    expect(fake.sent).toEqual(['hello'])
    expect([...fake.actions.keys()]).toEqual([ACTION_UI_CARD, ACTION_DRAFT, ACTION_TURN_DONE])
    fake.emit('TURN_COMPLETED')
    await turn
    const again = transport.sendMessage(
      'sia-1',
      'again',
      () => undefined,
      new AbortController().signal,
    )
    await flushMicrotasks()
    fake.emit('TURN_COMPLETED')
    await again
    expect(start).toHaveBeenCalledTimes(1)
  })

  it('maps a turn to the chat store events, cards after the reply text', async () => {
    const { fake, transport, recorded } = setup()
    const events: SseEvent[] = []
    const turn = transport.sendMessage(
      'sia-1',
      'a store',
      (e) => events.push(e),
      new AbortController().signal,
    )
    await flushMicrotasks()
    fake.action(ACTION_UI_CARD, {
      card_id: 'malls',
      card_type: 'mall_picker',
      message_id: 'm_sia_123',
      payload: {},
    })
    fake.action(ACTION_DRAFT, { changed_keys: ['unit_type'] })
    fake.emit('RESPONSE_DELTA', { text: 'Which mall?' }, { response_id: 'resp-1' })
    fake.action(ACTION_TURN_DONE, { phase: 'collecting' })
    fake.emit('TURN_COMPLETED')
    await expect(turn).resolves.toBe('ok')
    expect(events.map((e) => e.event)).toEqual(['token', 'ui_card', 'draft', 'done'])
    expect(events[0]).toEqual({
      event: 'token',
      data: { message_id: 'r_resp-1', text: 'Which mall?' },
    })
    // The card belongs to the reply it came with, not to SIA's own message id.
    expect(events[1]).toMatchObject({
      event: 'ui_card',
      data: { card_id: 'malls', message_id: 'r_resp-1' },
    })
    expect(events[3]).toEqual({ event: 'done', data: { phase: 'collecting' } })
    expect(recorded).toEqual(events)
  })

  it('still delivers cards and done when a turn has no reply text', async () => {
    const { fake, transport } = setup()
    const events: SseEvent[] = []
    const turn = transport.sendMessage(
      'sia-1',
      'x',
      (e) => events.push(e),
      new AbortController().signal,
    )
    await flushMicrotasks()
    fake.action(ACTION_UI_CARD, {
      card_id: 'review',
      card_type: 'review',
      message_id: 'm_sia_9',
      payload: {},
    })
    fake.action(ACTION_TURN_DONE, { phase: 'review' })
    fake.emit('TURN_COMPLETED')
    await turn
    expect(events.map((e) => e.event)).toEqual(['ui_card', 'done'])
    expect(events[0].data).toMatchObject({ message_id: null })
    expect(events[1]).toEqual({ event: 'done', data: { phase: 'review' } })
  })

  it('reports a failed turn as an error and ends it', async () => {
    const { fake, transport } = setup()
    const events: SseEvent[] = []
    const turn = transport.sendMessage(
      'sia-1',
      'x',
      (e) => events.push(e),
      new AbortController().signal,
    )
    await flushMicrotasks()
    fake.emit('SESSION_ERROR', { code: 'turn_failed', message: 'Something broke.' })
    fake.emit('TURN_COMPLETED')
    await expect(turn).resolves.toBe('error')
    expect(events).toEqual([
      { event: 'error', data: { code: 'turn_failed', message: 'Something broke.' } },
      { event: 'done', data: { phase: 'collecting' } },
    ])
  })

  it('refuses a second message while a turn is running', async () => {
    const { fake, transport } = setup()
    const first = transport.sendMessage(
      'sia-1',
      'one',
      () => undefined,
      new AbortController().signal,
    )
    await flushMicrotasks()
    await expect(
      transport.sendMessage('sia-1', 'two', () => undefined, new AbortController().signal),
    ).rejects.toMatchObject({ code: 'turn_in_progress' })
    fake.emit('TURN_COMPLETED')
    await first
    expect(fake.sent).toEqual(['one'])
  })

  it('surfaces SIA refusing to start Relay with its own code', async () => {
    const start = vi.fn(async () => {
      throw Object.assign(new Error('Relay is not available for this chat yet.'), {
        code: 'relay_not_available',
      })
    })
    const { transport } = setup({ start })
    await expect(
      transport.sendMessage('sia-1', 'x', () => undefined, new AbortController().signal),
    ).rejects.toMatchObject({ code: 'relay_not_available' })
  })

  it('turns a gateway that cannot connect into relay_unavailable and retries next time', async () => {
    const { fake, start, transport } = setup()
    fake.connectFails = true
    await expect(
      transport.sendMessage('sia-1', 'x', () => undefined, new AbortController().signal),
    ).rejects.toMatchObject({ code: 'relay_unavailable' })
    fake.connectFails = false
    const turn = transport.sendMessage('sia-1', 'y', () => undefined, new AbortController().signal)
    await flushMicrotasks()
    fake.emit('TURN_COMPLETED')
    await turn
    expect(start).toHaveBeenCalledTimes(2)
  })

  it('ends a turn with an error when the connection drops', async () => {
    const { fake, transport } = setup()
    const events: SseEvent[] = []
    const turn = transport.sendMessage(
      'sia-1',
      'x',
      (e) => events.push(e),
      new AbortController().signal,
    )
    await flushMicrotasks()
    fake.setState('disconnected')
    await expect(turn).resolves.toBe('error')
    expect(events[0]).toMatchObject({ event: 'error', data: { code: 'relay_disconnected' } })
  })

  it('rejects with a StreamAbortError when the caller aborts', async () => {
    const { transport } = setup()
    const controller = new AbortController()
    const turn = transport.sendMessage('sia-1', 'x', () => undefined, controller.signal)
    await flushMicrotasks()
    controller.abort()
    await expect(turn).rejects.toMatchObject({ name: 'StreamAbortError' })
  })

  it('ignores events that arrive outside a turn', async () => {
    const { fake, transport } = setup()
    const events: SseEvent[] = []
    const turn = transport.sendMessage(
      'sia-1',
      'x',
      (e) => events.push(e),
      new AbortController().signal,
    )
    await flushMicrotasks()
    fake.emit('TURN_COMPLETED')
    await turn
    fake.emit('RESPONSE_DELTA', { text: 'late' })
    fake.action(ACTION_UI_CARD, { card_id: 'late' })
    expect(events.map((e) => e.event)).toEqual(['done'])
  })
})
