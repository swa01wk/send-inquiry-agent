import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  createRelaySession,
  type RelayEventEnvelope,
  type RelaySession,
  type RelaySessionOptions,
} from '@sumukhj1219-wkt-org/relay-web-sdk'
import { startTrackAssistant } from '../../api/client'
import { RELAY_GATEWAY_URL } from '../../config'
import styles from './TrackAssistant.module.css'

interface Line {
  id: string
  role: 'user' | 'assistant'
  text: string
}

interface TrackAssistantProps {
  reference: string
  token: string
  /** Tests inject the SDK and the session start. */
  create?: (options: RelaySessionOptions) => RelaySession
  start?: typeof startTrackAssistant
}

const UNAVAILABLE = "The assistant isn't available right now. Your inquiry's status is shown above."

/**
 * Relay evaluation E4: questions about this inquiry, answered by Relay's own model from SIA's
 * read-only tracking tools. The page's track token goes to SIA only (which starts the Relay
 * session); the assistant can't change anything and never sees codes. User lines come from Relay's
 * transcript, so typed and (later) spoken questions show the same way.
 */
export function TrackAssistant({
  reference,
  token,
  create = createRelaySession,
  start = startTrackAssistant,
}: TrackAssistantProps) {
  const [open, setOpen] = useState(false)
  const [lines, setLines] = useState<Line[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [value, setValue] = useState('')
  const [ready, setReady] = useState(false)
  const sessionRef = useRef<RelaySession | null>(null)

  useEffect(() => {
    if (!open || sessionRef.current) return
    let cancelled = false
    void (async () => {
      try {
        const grant = await start(reference, token)
        if (cancelled) return
        const session = create({
          gatewayUrl: RELAY_GATEWAY_URL,
          agentId: grant.agent_id,
          sessionId: grant.relay_session_id,
          devToken: grant.relay_token,
        })
        // Read-only summaries the agent may show: acknowledge, the reply text carries the facts.
        session.registerAction('PRESENT_UI', () => ({ shown: false }))
        session.on('TRANSCRIPT_FINAL', (e: RelayEventEnvelope) => {
          const text = typeof e.payload.text === 'string' ? e.payload.text.trim() : ''
          if (text) setLines((l) => [...l, { id: `u-${l.length}`, role: 'user', text }])
        })
        session.on('RESPONSE_DELTA', (e: RelayEventEnvelope) => {
          const text = typeof e.payload.text === 'string' ? e.payload.text : ''
          const id = `a-${String(e.metadata.response_id ?? e.metadata.turn_id ?? 'r')}`
          if (!text) return
          setLines((l) => {
            const last = l.at(-1)
            if (last?.id === id) return [...l.slice(0, -1), { ...last, text: last.text + text }]
            return [...l, { id, role: 'assistant', text }]
          })
        })
        session.on('TURN_COMPLETED', () => setBusy(false))
        session.on('SESSION_ERROR', () => {
          setBusy(false)
          setError('Sorry, that question could not be answered. Please try again.')
        })
        await session.connect()
        sessionRef.current = session
        setReady(true)
      } catch {
        if (!cancelled) setError(UNAVAILABLE)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [create, open, reference, start, token])

  useEffect(() => () => sessionRef.current?.disconnect(), [])

  const ask = (e: FormEvent) => {
    e.preventDefault()
    const text = value.trim()
    const session = sessionRef.current
    if (!text || !session || busy) return
    setError(null)
    setBusy(true)
    setValue('')
    try {
      session.sendText(text)
    } catch {
      setBusy(false)
      setError(UNAVAILABLE)
    }
  }

  if (!open) {
    return (
      <button type="button" className={styles.open} onClick={() => setOpen(true)}>
        Ask about your inquiry
      </button>
    )
  }

  return (
    <section className={styles.panel} aria-label="Ask about your inquiry">
      <h3 className={styles.title}>Ask about your inquiry</h3>
      <ul className={styles.lines} aria-live="polite">
        {lines.map((line) => (
          <li key={line.id} className={line.role === 'user' ? styles.user : styles.assistant}>
            {line.text}
          </li>
        ))}
        {busy ? <li className={styles.assistant}>…</li> : null}
      </ul>
      {error ? <p className={styles.error}>{error}</p> : null}
      <form className={styles.form} onSubmit={ask}>
        <input
          className={styles.input}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="Where is my inquiry? How long does review take?"
          aria-label="Your question"
          disabled={!ready}
        />
        <button type="submit" className={styles.send} disabled={!ready || busy || !value.trim()}>
          Ask
        </button>
      </form>
    </section>
  )
}
