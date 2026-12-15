import { describe, expect, it, vi } from 'vitest'
import type {
  RelayEventEnvelope,
  RelaySession,
  RelaySessionOptions,
} from '@sumukhj1219-wkt-org/relay-web-sdk'
import type { SseEvent } from '../types/contracts'
import { ACTION_TURN_DONE, ACTION_UI_CARD, RelayChatTransport } from './relayTransport'

type Handler = (event: RelayEventEnvelope) => void
type Action = (params: Record<string, unknown>) => void

/** The SDK session with voice, played from the gateway's side (E3/E5). */
class FakeVoiceSession {
  constructor(readonly options: RelaySessionOptions) {}
  actions = new Map<string, Action>()
  handlers = new Map<string, Handler[]>()
  voiceHandlers: ((s: string) => void)[] = []
  voiceConnected = false
  voiceFails = false
  disconnected = false
  sent: string[] = []

  registerAction(name: string, handler: Action) {
    this.actions.set(name, handler)
    return () => this.actions.delete(name)
  }
  on(type: string, handler: Handler) {
    this.handlers.set(type, [...(this.handlers.get(type) ?? []), handler])
    return () => undefined
  }
  // Like the SDK: a new listener hears the current state at once.
  stateHandlers: ((s: string) => void)[] = []
  state = 'disconnected'
  onConnectionState(handler: (s: string) => void) {
    this.stateHandlers.push(handler)
    handler(this.state)
    return () => undefined
  }
  onVoiceState(handler: (s: string) => void) {
    this.voiceHandlers.push(handler)
    return () => undefined
  }
  async connect() {
    this.state = 'ready'
    for (const h of this.stateHandlers) h('ready')
  }
  async connectVoice() {
    // Like the SDK: voice needs a WebRTC session.
    if (this.options.transport !== 'small-webrtc') {
      throw new Error('voice requires transport: "small-webrtc"')
    }
    if (this.voiceFails) throw new Error('mic denied')
    this.voiceConnected = true
    for (const h of this.voiceHandlers) h('connected')
  }
  async disconnectVoice() {
    this.voiceConnected = false
  }
  disconnect() {
    this.disconnected = true
  }
  sendText(text: string) {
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
}

function setup() {
  const sessions: FakeVoiceSession[] = []
  const start = vi.fn(async (_sid: string, lang?: string) => ({
    relay_session_id: `relay-${lang ?? 'typed'}`,
    relay_token: 't',
    agent_id: 'sia-intake',
  }))
  const create = vi.fn((options: RelaySessionOptions) => {
    const s = new FakeVoiceSession(options)
    sessions.push(s)
    return s as unknown as RelaySession
  })
  const transport = new RelayChatTransport({ gatewayUrl: 'http://gw', start, create })
  return { sessions, start, transport }
}

function listen(transport: RelayChatTransport) {
  const turns: { text: string; events: SseEvent[]; outcome?: string }[] = []
  transport.setVoiceTurnListener('sia-1', (text) => {
    const turn: { text: string; events: SseEvent[]; outcome?: string } = { text, events: [] }
    turns.push(turn)
    return {
      onEvent: (e) => turn.events.push(e),
      finish: (o) => {
        turn.outcome = o
      },
    }
  })
  return turns
}

describe('RelayChatTransport voice (E3/E5)', () => {
  it('sends a typed message on the voice session, so Relay speaks the reply', async () => {
    const { sessions, start, transport } = setup()
    await transport.startVoice('sia-1', 'en', () => undefined)
    const done = transport.sendMessage(
      'sia-1',
      'a store',
      () => undefined,
      new AbortController().signal,
    )
    await new Promise((r) => setTimeout(r, 0))
    expect(start).toHaveBeenCalledTimes(1)
    expect(sessions).toHaveLength(1)
    expect(sessions[0].sent).toEqual(['a store'])
    sessions[0].emit('TURN_COMPLETED')
    await done
  })

  it('starts Relay with the speaking language and connects the microphone', async () => {
    const { sessions, start, transport } = setup()
    const states: string[] = []
    await transport.startVoice('sia-1', 'ar', (s) => states.push(s))
    expect(start).toHaveBeenCalledWith('sia-1', 'ar')
    expect(sessions[0].options.transport).toBe('small-webrtc')
    expect(sessions[0].voiceConnected).toBe(true)
    expect(states).toEqual(['connected'])
  })

  it('turns spoken words into a voice turn with the reply and cards', async () => {
    const { sessions, transport } = setup()
    const turns = listen(transport)
    await transport.startVoice('sia-1', 'en', () => undefined)
    const fake = sessions[0]
    fake.emit('TRANSCRIPT_FINAL', { text: 'we sell specialty' })
    fake.emit('TRANSCRIPT_FINAL', { text: 'coffee' })
    fake.emit('TURN_STARTED')
    fake.action(ACTION_UI_CARD, {
      card_id: 'c1',
      card_type: 'choice',
      message_id: 'sia-m',
      payload: {},
    })
    fake.emit('RESPONSE_DELTA', { text: 'Café it is.' }, { response_id: 'x' })
    fake.action(ACTION_TURN_DONE, { phase: 'collecting' })
    fake.emit('TURN_COMPLETED')
    expect(turns).toHaveLength(1)
    expect(turns[0].text).toBe('we sell specialty coffee')
    expect(turns[0].events.map((e) => e.event)).toEqual(['token', 'ui_card', 'done'])
    expect((turns[0].events[1].data as { message_id: string }).message_id).toBe('r_x')
    expect(turns[0].outcome).toBe('ok')
  })

  it("leaves typed turns alone: their echoed transcript isn't a voice turn", async () => {
    const { sessions, transport } = setup()
    const turns = listen(transport)
    await transport.startVoice('sia-1', 'en', () => undefined)
    const fake = sessions[0]
    const events: SseEvent[] = []
    const typed = transport.sendMessage(
      'sia-1',
      'hello',
      (e) => events.push(e),
      new AbortController().signal,
    )
    await Promise.resolve()
    await Promise.resolve()
    fake.emit('TURN_STARTED')
    fake.emit('TRANSCRIPT_FINAL', { text: 'hello' })
    fake.emit('RESPONSE_DELTA', { text: 'Hi!' }, { response_id: 'y' })
    fake.emit('TURN_COMPLETED')
    await expect(typed).resolves.toBe('ok')
    // The next spoken turn starts clean: the typed echo isn't added to it.
    fake.emit('TRANSCRIPT_FINAL', { text: 'Riyadh Mall A' })
    fake.emit('TURN_STARTED')
    expect(turns.map((t) => t.text)).toEqual(['Riyadh Mall A'])
  })

  it('a new utterance during a spoken reply closes that turn first', async () => {
    const { sessions, transport } = setup()
    const turns = listen(transport)
    await transport.startVoice('sia-1', 'en', () => undefined)
    const fake = sessions[0]
    fake.emit('TRANSCRIPT_FINAL', { text: 'first' })
    fake.emit('TURN_STARTED')
    fake.emit('TRANSCRIPT_FINAL', { text: 'second' })
    fake.emit('TURN_STARTED')
    expect(turns.map((t) => [t.text, t.outcome])).toEqual([
      ['first', 'ok'],
      ['second', undefined],
    ])
    expect(turns[0].events.at(-1)?.event).toBe('done')
  })

  it('changing the speaking language opens a new Relay session', async () => {
    const { sessions, start, transport } = setup()
    await transport.startVoice('sia-1', 'en', () => undefined)
    await transport.startVoice('sia-1', 'ar', () => undefined)
    expect(start.mock.calls.map((c) => c[1])).toEqual(['en', 'ar'])
    expect(sessions[0].disconnected).toBe(true)
    expect(sessions[1].voiceConnected).toBe(true)
  })

  it('a microphone failure is reported, typing still works', async () => {
    const { sessions, transport } = setup()
    const p = transport.startVoice('sia-1', 'en', () => undefined)
    await Promise.resolve()
    await Promise.resolve()
    sessions[0].voiceFails = true
    await expect(p).rejects.toMatchObject({ code: 'voice_unavailable' })
  })
})
