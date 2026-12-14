import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import type { RelayVoice } from '../../hooks/useRelayVoice'
import styles from './Composer.module.css'

interface ComposerProps {
  disabled: boolean
  onSend: (text: string) => void
  inputPlaceholder?: string
  focusNonce?: number
  /** Relay evaluation E3/E5: the microphone, when voice is on. */
  voice?: RelayVoice
}

const VOICE_LABELS: Record<string, string> = {
  off: 'Speak',
  connecting: 'Connecting the microphone',
  listening: 'Stop speaking',
  error: 'Microphone unavailable, try again',
}

export function Composer({ disabled, onSend, inputPlaceholder, focusNonce, voice }: ComposerProps) {
  const [value, setValue] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (focusNonce === undefined || focusNonce === 0) return
    inputRef.current?.focus()
  }, [focusNonce])

  const submit = () => {
    const trimmed = value.trim()
    if (!trimmed || disabled) return
    onSend(trimmed)
    setValue('')
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    submit()
  }

  return (
    <form className={styles.composer} onSubmit={onSubmit}>
      <textarea
        ref={inputRef}
        className={styles.input}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={inputPlaceholder ?? 'Type a message…'}
        disabled={disabled}
        rows={1}
        aria-label="Message"
      />
      {voice?.available ? (
        <div className={styles.voice}>
          <select
            className={styles.voiceLanguage}
            value={voice.language}
            onChange={(e) => voice.chooseLanguage(e.target.value as 'en' | 'ar')}
            aria-label="Speaking language"
          >
            <option value="en">EN</option>
            <option value="ar">عربي</option>
          </select>
          <button
            type="button"
            className={styles.mic}
            data-state={voice.status}
            onClick={voice.toggle}
            aria-pressed={voice.status === 'listening'}
            aria-label={VOICE_LABELS[voice.status]}
            title={voice.error ?? VOICE_LABELS[voice.status]}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <rect
                x="9"
                y="3"
                width="6"
                height="11"
                rx="3"
                stroke="currentColor"
                strokeWidth="2"
              />
              <path
                d="M5 11a7 7 0 0 0 14 0M12 18v3"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              />
            </svg>
          </button>
        </div>
      ) : null}
      <button
        type="submit"
        className={styles.send}
        disabled={disabled || !value.trim()}
        aria-label="Send message"
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M5 12h12m0 0-5-5m5 5-5 5"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>
    </form>
  )
}
