import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Composer } from './Composer'

describe('Composer', () => {
  it('sends on Enter', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    render(<Composer disabled={false} onSend={onSend} />)

    const input = screen.getByRole('textbox')
    await user.type(input, 'Hello{Enter}')

    expect(onSend).toHaveBeenCalledWith('Hello')
  })

  it('is disabled while streaming', () => {
    render(<Composer disabled onSend={() => undefined} />)
    expect(screen.getByRole('textbox')).toBeDisabled()
    expect(screen.getByRole('button', { name: /send message/i })).toBeDisabled()
  })

  it('has no microphone unless voice is on', () => {
    render(<Composer disabled={false} onSend={() => undefined} />)
    expect(screen.queryByRole('button', { name: /speak/i })).toBeNull()
  })

  it('shows the microphone and speaking language with voice (E3/E5)', async () => {
    const user = userEvent.setup()
    const voice = {
      available: true,
      status: 'off' as const,
      language: 'en' as const,
      error: null,
      toggle: vi.fn(),
      chooseLanguage: vi.fn(),
    }
    render(<Composer disabled={false} onSend={() => undefined} voice={voice} />)
    await user.click(screen.getByRole('button', { name: 'Speak' }))
    expect(voice.toggle).toHaveBeenCalled()
    await user.selectOptions(screen.getByRole('combobox', { name: /speaking language/i }), 'ar')
    expect(voice.chooseLanguage).toHaveBeenCalledWith('ar')
  })
})
