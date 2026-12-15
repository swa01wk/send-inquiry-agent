import { useCallback, useEffect, useRef, useState } from 'react'
import type { VoiceLanguage } from '../api/client'
import type { RelayChatTransport } from '../api/relayTransport'
import { chatRelayTransport } from '../api/stream'
import { RELAY_VOICE } from '../config'
import { useChatStore } from '../state/chatStore'

export type VoiceStatus = 'off' | 'connecting' | 'listening' | 'error'

const VOICE_ERROR = "The microphone couldn't be connected. You can keep typing."
const TURN_ERROR = 'Sorry, something went wrong on our side. Please try again.'

/**
 * Relay evaluation E3/E5: speak to the same agent through Relay (`VITE_RELAY_VOICE=1`).
 *
 * Spoken turns are started by Relay, not by the app: the transport hands each one's recognised
 * words to this hook, which shows them as the user's message and streams the reply into the chat
 * like a typed turn. Codes are never taken by voice (SIA's bridge endpoint withholds them).
 */
export function useRelayVoice(transport?: RelayChatTransport) {
  const { state, dispatch } = useChatStore()
  const [status, setStatus] = useState<VoiceStatus>('off')
  const [language, setLanguage] = useState<VoiceLanguage>('en')
  const [error, setError] = useState<string | null>(null)
  const offRef = useRef<(() => void) | null>(null)
  const sessionId = state.sessionId
  const client = transport ?? (RELAY_VOICE ? chatRelayTransport() : null)

  useEffect(() => {
    if (!client || !sessionId) return
    client.setVoiceTurnListener(sessionId, (text) => {
      dispatch({ type: 'userMessage', text })
      dispatch({ type: 'turnStarted' })
      let failure: { code: string; message: string } | null = null
      return {
        onEvent: (event) => {
          dispatch({ type: 'sse', event })
          if (event.event === 'error') {
            failure = {
              code: String(event.data.code ?? 'agent_error'),
              message: String(event.data.message ?? TURN_ERROR),
            }
          }
        },
        finish: (outcome) => {
          if (outcome === 'error') {
            dispatch({
              type: 'streamFailed',
              error: failure ?? { code: 'agent_error', message: TURN_ERROR },
              pendingRetry: null,
            })
          }
        },
      }
    })
    return () => client.setVoiceTurnListener(sessionId, null)
  }, [client, dispatch, sessionId])

  const stop = useCallback(async () => {
    offRef.current?.()
    offRef.current = null
    setStatus('off')
    if (client && sessionId) await client.stopVoice(sessionId)
  }, [client, sessionId])

  const start = useCallback(
    async (lang: VoiceLanguage = language) => {
      if (!client || !sessionId) return
      setError(null)
      setStatus('connecting')
      try {
        offRef.current = await client.startVoice(sessionId, lang, (voiceState) => {
          if (voiceState === 'connected') setStatus('listening')
          else if (voiceState === 'failed') {
            setStatus('error')
            setError(VOICE_ERROR)
          } else if (voiceState === 'disconnected') setStatus('off')
        })
      } catch {
        setStatus('error')
        setError(VOICE_ERROR)
      }
    },
    [client, language, sessionId],
  )

  const toggle = useCallback(() => {
    if (status === 'listening' || status === 'connecting') void stop()
    else void start()
  }, [start, status, stop])

  const chooseLanguage = useCallback(
    (lang: VoiceLanguage) => {
      setLanguage(lang)
      // Recognition language is fixed per Relay session: reconnect in the new one if listening.
      if (status === 'listening') void stop().then(() => start(lang))
    },
    [start, status, stop],
  )

  useEffect(() => () => offRef.current?.(), [])

  return { available: client !== null, status, language, error, toggle, chooseLanguage }
}

export type RelayVoice = ReturnType<typeof useRelayVoice>
