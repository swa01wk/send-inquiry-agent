import { beforeEach, describe, expect, it, vi } from 'vitest'

const sendMessage = vi.fn(async () => 'ok' as const)
const fetchEventSource = vi.fn(async () => undefined)

vi.mock('../config', () => ({
  API_BASE: 'http://api',
  E2E_MODE: false,
  MOCK_MODE: false,
  RELAY_MODE: true,
  RELAY_GATEWAY_URL: 'http://gw:8080',
}))
vi.mock('./relayTransport', () => ({ relayTransport: () => ({ sendMessage }) }))
vi.mock('@microsoft/fetch-event-source', () => ({ fetchEventSource }))

const { streamChat } = await import('./stream')

describe('streamChat with VITE_RELAY=1', () => {
  beforeEach(() => {
    sendMessage.mockClear()
    fetchEventSource.mockClear()
  })

  it('sends typed messages through Relay', async () => {
    const onEvent = vi.fn()
    const signal = new AbortController().signal
    await expect(
      streamChat('sia-1', { type: 'message', text: 'hi' }, onEvent, signal),
    ).resolves.toBe('ok')
    expect(sendMessage).toHaveBeenCalledWith('sia-1', 'hi', onEvent, signal)
    expect(fetchEventSource).not.toHaveBeenCalled()
  })

  it('keeps card actions (codes, consent, submit) on the direct SIA endpoint', async () => {
    await streamChat(
      'sia-1',
      { type: 'action', action: 'accept_and_submit', payload: {} },
      vi.fn(),
      new AbortController().signal,
    )
    expect(sendMessage).not.toHaveBeenCalled()
    expect(fetchEventSource).toHaveBeenCalledWith(
      'http://api/api/sessions/sia-1/chat',
      expect.anything(),
    )
  })
})
