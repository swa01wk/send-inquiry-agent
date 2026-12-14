/**
 * Relay evaluation transport (relay-sia-integration docs/contract.md).
 *
 * Sends a typed message through the Relay gateway instead of `POST /api/sessions/{id}/chat`, and
 * turns what comes back into the same `SseEvent`s the chat store already handles:
 *
 * - `RESPONSE_DELTA` → `token` (the bridge releases a reply only after SIA's guard accepted it)
 * - page actions `SIA_UI_CARD` / `SIA_DRAFT` → `ui_card` / `draft`, held until the reply's first
 *   text so a card still appears after the message it belongs to
 * - `SIA_TURN_DONE` + `TURN_COMPLETED` → `done`; `SESSION_ERROR` → `error`
 *
 * Only messages use this path. Card actions, codes, consent, Submit and uploads stay on SIA's own
 * endpoints, so they never pass through Relay.
 */
import {
  createRelaySession,
  type RelayEventEnvelope,
  type RelaySession,
  type RelaySessionOptions,
} from '@sumukhj1219-wkt-org/relay-web-sdk'
import type { Phase, SseEvent, UiCard, DraftSummary } from '../types/contracts'
import { startRelaySession, type RelaySessionStart } from './client'

export const ACTION_UI_CARD = 'SIA_UI_CARD'
export const ACTION_DRAFT = 'SIA_DRAFT'
export const ACTION_TURN_DONE = 'SIA_TURN_DONE'

const FALLBACK_PHASE: Phase = 'collecting'
const GENERIC_ERROR = 'Something went wrong. Please try again.'

export type RelayTurnOutcome = 'ok' | 'error'

export interface RelayTransportDeps {
  gatewayUrl: string
  start: (siaSessionId: string) => Promise<RelaySessionStart>
  create: (options: RelaySessionOptions) => RelaySession
  /** Called with every event handed to the chat store (Playwright capture). */
  record?: (event: SseEvent) => void
}

interface Turn {
  onEvent: (event: SseEvent) => void
  finish: (outcome: RelayTurnOutcome) => void
  held: SseEvent[]
  textSeen: boolean
  /** The chat message this turn's reply is rendered as (Relay's response id). */
  replyId: string | null
  phase: Phase | null
  failed: boolean
}

interface Connection {
  session: RelaySession
  turn: Turn | null
  lastPhase: Phase
}

function codedError(message: string, code: string): Error {
  return Object.assign(new Error(message), { code })
}

export class RelayChatTransport {
  private readonly connections = new Map<string, Promise<Connection>>()

  constructor(private readonly deps: RelayTransportDeps) {}

  /** One typed message through Relay. Resolves when the turn is complete. */
  async sendMessage(
    siaSessionId: string,
    text: string,
    onEvent: (event: SseEvent) => void,
    signal: AbortSignal,
  ): Promise<RelayTurnOutcome> {
    const connection = await this.connection(siaSessionId)
    if (connection.turn) {
      throw codedError('Another turn is still in progress.', 'turn_in_progress')
    }
    return new Promise<RelayTurnOutcome>((resolve, reject) => {
      const onAbort = () => {
        connection.turn = null
        reject(Object.assign(new Error('Stream aborted'), { name: 'StreamAbortError' }))
      }
      if (signal.aborted) return onAbort()
      signal.addEventListener('abort', onAbort, { once: true })
      connection.turn = {
        onEvent,
        held: [],
        textSeen: false,
        replyId: null,
        phase: null,
        failed: false,
        finish: (outcome) => {
          signal.removeEventListener('abort', onAbort)
          connection.turn = null
          resolve(outcome)
        },
      }
      try {
        connection.session.sendText(text)
      } catch (err) {
        connection.turn = null
        signal.removeEventListener('abort', onAbort)
        this.connections.delete(siaSessionId)
        reject(codedError(err instanceof Error ? err.message : GENERIC_ERROR, 'relay_unavailable'))
      }
    })
  }

  /** Forget a session's Relay connection (new SIA session, reset, or a dropped socket). */
  close(siaSessionId: string): void {
    const pending = this.connections.get(siaSessionId)
    this.connections.delete(siaSessionId)
    void pending?.then((c) => c.session.disconnect()).catch(() => undefined)
  }

  private connection(siaSessionId: string): Promise<Connection> {
    const existing = this.connections.get(siaSessionId)
    if (existing) return existing
    const created = this.open(siaSessionId).catch((err: unknown) => {
      this.connections.delete(siaSessionId)
      throw err
    })
    this.connections.set(siaSessionId, created)
    return created
  }

  private async open(siaSessionId: string): Promise<Connection> {
    const grant = await this.deps.start(siaSessionId)
    const session = this.deps.create({
      gatewayUrl: this.deps.gatewayUrl,
      agentId: grant.agent_id,
      sessionId: grant.relay_session_id,
      devToken: grant.relay_token,
    })
    const connection: Connection = { session, turn: null, lastPhase: FALLBACK_PHASE }

    const deliver = (event: SseEvent) => {
      const turn = connection.turn
      if (!turn) return
      if (event.event === 'ui_card') {
        // SIA's cards name the SIA message they belong to; through Relay that message is this
        // turn's reply. With no reply, the store attaches the card to the last assistant message.
        event = { event: 'ui_card', data: { ...event.data, message_id: turn.replyId } }
      }
      this.deps.record?.(event)
      turn.onEvent(event)
    }
    const flush = (turn: Turn) => {
      const held = turn.held.splice(0)
      for (const event of held) deliver(event)
    }
    const holdOrDeliver = (event: SseEvent) => {
      const turn = connection.turn
      if (!turn) return
      if (turn.textSeen) deliver(event)
      else turn.held.push(event)
    }

    // Registered before connect(), without a spec: the model-facing catalogue never lists them.
    session.registerAction(ACTION_UI_CARD, (params) => {
      holdOrDeliver({ event: 'ui_card', data: params as unknown as UiCard })
    })
    session.registerAction(ACTION_DRAFT, (params) => {
      holdOrDeliver({ event: 'draft', data: params as unknown as DraftSummary })
    })
    session.registerAction(ACTION_TURN_DONE, (params) => {
      const turn = connection.turn
      const phase = typeof params.phase === 'string' ? (params.phase as Phase) : null
      if (turn && phase) turn.phase = phase
      if (phase) connection.lastPhase = phase
    })
    session.on('RESPONSE_DELTA', (event: RelayEventEnvelope) => {
      const turn = connection.turn
      const text = typeof event.payload.text === 'string' ? event.payload.text : ''
      if (!turn || !text) return
      const responseId = String(event.metadata.response_id ?? event.metadata.turn_id ?? 'relay')
      turn.replyId = `r_${responseId}`
      deliver({ event: 'token', data: { message_id: turn.replyId, text } })
      if (!turn.textSeen) {
        turn.textSeen = true
        flush(turn)
      }
    })
    session.on('SESSION_ERROR', (event: RelayEventEnvelope) => {
      const turn = connection.turn
      if (!turn) return
      turn.failed = true
      const code = typeof event.payload.code === 'string' ? event.payload.code : 'relay_error'
      const message =
        typeof event.payload.message === 'string' ? event.payload.message : GENERIC_ERROR
      deliver({ event: 'error', data: { code, message } })
    })
    session.on('TURN_COMPLETED', () => {
      const turn = connection.turn
      if (!turn) return
      turn.textSeen = true
      flush(turn)
      deliver({ event: 'done', data: { phase: turn.phase ?? connection.lastPhase } })
      turn.finish(turn.failed ? 'error' : 'ok')
    })
    session.onConnectionState((state) => {
      if (state !== 'disconnected') return
      const turn = connection.turn
      this.connections.delete(siaSessionId)
      if (!turn) return
      deliver({
        event: 'error',
        data: { code: 'relay_disconnected', message: 'The connection was lost. Please try again.' },
      })
      turn.finish('error')
    })

    try {
      await session.connect()
    } catch {
      throw codedError('The chat service is not available right now.', 'relay_unavailable')
    }
    return connection
  }
}

let defaultTransport: RelayChatTransport | null = null

export function relayTransport(
  gatewayUrl: string,
  record?: (event: SseEvent) => void,
): RelayChatTransport {
  defaultTransport ??= new RelayChatTransport({
    gatewayUrl,
    start: startRelaySession,
    create: createRelaySession,
    record,
  })
  return defaultTransport
}
