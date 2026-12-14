import { beforeEach, describe, expect, it, vi } from 'vitest'

const sendMessage = vi.fn(async () => 'ok' as const)
const transports: { start: () => Promise<unknown> }[] = []
const fetchEventSource = vi.fn(async () => undefined)

vi.mock('../config', () => ({
  API_BASE: 'http://api',
  E2E_MODE: false,
  MOCK_MODE: false,
  RELAY_MODE: true,
  RELAY_GATEWAY_URL: 'http://gw:8080',
}))
vi.mock('./relayTransport', () => ({
  RelayChatTransport: class {
    constructor(deps: { start: () => Promise<unknown> }) {
      transports.push(deps)
    }
    sendMessage = sendMessage
  },
}))
vi.mock('@microsoft/fetch-event-source', () => ({ fetchEventSource }))

const { streamReviewerAssistant } = await import('./review')

describe('reviewer assistant with VITE_RELAY=1', () => {
  beforeEach(() => {
    sendMessage.mockClear()
    fetchEventSource.mockClear()
  })

  it('sends the reviewer message through Relay, one Relay session per reviewer and case', async () => {
    const onEvent = vi.fn()
    const signal = new AbortController().signal
    await streamReviewerAssistant('rev-1', 'GEO-STR-000001', 'Summarise', onEvent, signal)
    await streamReviewerAssistant('rev-1', 'GEO-STR-000001', 'And again', onEvent, signal)
    expect(sendMessage).toHaveBeenCalledWith('rev-1:GEO-STR-000001', 'Summarise', onEvent, signal)
    expect(transports).toHaveLength(1)
    expect(fetchEventSource).not.toHaveBeenCalled()
  })

  it('starts the Relay session with the reviewer header', async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({ relay_session_id: 'r', relay_token: 't', agent_id: 'sia-reviewer' }),
          { status: 200 },
        ),
    )
    vi.stubGlobal('fetch', fetchMock)
    await streamReviewerAssistant(
      'rev-2',
      'GEO-STR-000002',
      'x',
      vi.fn(),
      new AbortController().signal,
    )
    await transports[transports.length - 1].start()
    expect(fetchMock).toHaveBeenCalledWith(
      'http://api/api/review/cases/GEO-STR-000002/assistant/relay',
      expect.objectContaining({ method: 'POST', headers: { 'X-Reviewer-Id': 'rev-2' } }),
    )
    vi.unstubAllGlobals()
  })
})
