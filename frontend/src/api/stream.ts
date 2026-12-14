import { fetchEventSource } from '@microsoft/fetch-event-source'
import { API_BASE, E2E_MODE, MOCK_MODE, RELAY_GATEWAY_URL, RELAY_MODE } from '../config'
import { replayMockChat } from '../mocks/mockStream'
import type { ChatRequest, SseEvent } from '../types/contracts'
import { relayTransport } from './relayTransport'

export class StreamAbortError extends Error {
  constructor() {
    super('Stream aborted')
    this.name = 'StreamAbortError'
  }
}

function parseSseMessage(eventType: string, data: string): SseEvent | null {
  if (!eventType || !data) return null
  try {
    const parsed = JSON.parse(data) as SseEvent['data']
    return { event: eventType, data: parsed } as SseEvent
  } catch {
    return null
  }
}

function recordE2eEvent(event: SseEvent): void {
  if (!E2E_MODE || typeof window === 'undefined') return
  const w = window as Window & { __e2eEvents?: unknown[] }
  w.__e2eEvents = w.__e2eEvents ?? []
  w.__e2eEvents.push(event)
}

function recordFeMockRequest(body: ChatRequest): void {
  if (!MOCK_MODE || !E2E_MODE || typeof window === 'undefined') return
  const w = window as Window & { __feMockRequests?: ChatRequest[] }
  w.__feMockRequests = w.__feMockRequests ?? []
  w.__feMockRequests.push(body)
}

/** The chat's Relay transport (shared by typed turns and voice, E3), with Playwright capture. */
export function chatRelayTransport() {
  return relayTransport(RELAY_GATEWAY_URL, recordE2eEvent)
}

export type StreamOutcome = 'ok' | 'error'

export async function streamChat(
  sessionId: string,
  body: ChatRequest,
  onEvent: (event: SseEvent) => void,
  signal: AbortSignal,
): Promise<StreamOutcome> {
  if (MOCK_MODE) {
    recordFeMockRequest(body)
    let sawError = false
    const wrapped = (event: SseEvent) => {
      if (event.event === 'error') sawError = true
      recordE2eEvent(event)
      onEvent(event)
    }
    await replayMockChat(body, wrapped, signal)
    return sawError ? 'error' : 'ok'
  }

  if (RELAY_MODE && body.type === 'message') {
    // Relay evaluation: messages go through Relay; actions stay on the direct endpoint below.
    try {
      return await chatRelayTransport().sendMessage(sessionId, body.text, onEvent, signal)
    } catch (err) {
      if (err instanceof Error && err.name === 'StreamAbortError') throw new StreamAbortError()
      throw err
    }
  }

  let sawError = false

  await fetchEventSource(`${API_BASE}/api/sessions/${sessionId}/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify(body),
    signal,
    openWhenHidden: true,
    async onopen(res) {
      if (res.ok && res.headers.get('content-type')?.includes('text/event-stream')) {
        return
      }
      if (res.status === 429) {
        throw Object.assign(new Error('Rate limited'), { code: 'rate_limited' })
      }
      if (res.status === 404) {
        throw Object.assign(new Error('Session not found'), { code: 'session_not_found' })
      }
      if (res.status === 409) {
        throw Object.assign(new Error('Another turn is still in progress.'), {
          code: 'turn_in_progress',
        })
      }
      let code = 'stream_failed'
      let message = 'Stream failed'
      try {
        const errBody = (await res.json()) as { error?: { code: string; message: string } }
        if (errBody.error) {
          code = errBody.error.code
          message = errBody.error.message
        }
      } catch {
        /* ignore */
      }
      throw Object.assign(new Error(message), { code })
    },
    onmessage(msg) {
      const event = parseSseMessage(msg.event, msg.data)
      if (event) {
        if (event.event === 'error') sawError = true
        recordE2eEvent(event)
        onEvent(event)
      }
    },
    onerror(err) {
      if (signal.aborted) throw new StreamAbortError()
      throw err
    },
  })

  return sawError ? 'error' : 'ok'
}
