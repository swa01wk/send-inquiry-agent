import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { RelayEventEnvelope, RelaySession } from '@sumukhj1219-wkt-org/relay-web-sdk'
import { describe, expect, it, vi } from 'vitest'
import { TrackAssistant } from './TrackAssistant'

class FakeSession {
  handlers = new Map<string, ((e: RelayEventEnvelope) => void)[]>()
  sent: string[] = []
  registerAction() {
    return () => undefined
  }
  on(type: string, h: (e: RelayEventEnvelope) => void) {
    this.handlers.set(type, [...(this.handlers.get(type) ?? []), h])
    return () => undefined
  }
  async connect() {}
  disconnect() {}
  sendText(text: string) {
    this.sent.push(text)
    this.emit('TRANSCRIPT_FINAL', { text })
    this.emit('RESPONSE_DELTA', { text: 'Your inquiry is with ' }, { response_id: 'r1' })
    this.emit('RESPONSE_DELTA', { text: 'the leasing team.' }, { response_id: 'r1' })
    this.emit('TURN_COMPLETED')
  }
  emit(
    type: string,
    payload: Record<string, unknown> = {},
    metadata: Record<string, unknown> = {},
  ) {
    for (const h of this.handlers.get(type) ?? []) h({ type, payload, metadata })
  }
}

describe('TrackAssistant (E4)', () => {
  it('starts with the page token and answers through Relay', async () => {
    const user = userEvent.setup()
    const fake = new FakeSession()
    const start = vi.fn(async () => ({
      relay_session_id: 's',
      relay_token: 't',
      agent_id: 'sia-track',
    }))
    render(
      <TrackAssistant
        reference="GEO-STR-123456"
        token="track-token"
        start={start}
        create={() => fake as unknown as RelaySession}
      />,
    )
    await user.click(screen.getByRole('button', { name: /ask about your inquiry/i }))
    expect(start).toHaveBeenCalledWith('GEO-STR-123456', 'track-token')
    const input = screen.getByRole('textbox', { name: /your question/i })
    await waitFor(() => expect(input).toBeEnabled())
    await user.type(input, 'Where is my inquiry?{Enter}')
    expect(fake.sent).toEqual(['Where is my inquiry?'])
    expect(screen.getByText('Where is my inquiry?')).toBeInTheDocument()
    expect(screen.getByText('Your inquiry is with the leasing team.')).toBeInTheDocument()
  })

  it('says so when the assistant is unavailable', async () => {
    const user = userEvent.setup()
    const start = vi.fn(async () => {
      throw new Error('503')
    })
    render(<TrackAssistant reference="GEO-STR-1" token="t" start={start} />)
    await user.click(screen.getByRole('button', { name: /ask about your inquiry/i }))
    expect(await screen.findByText(/isn't available right now/i)).toBeInTheDocument()
  })
})
