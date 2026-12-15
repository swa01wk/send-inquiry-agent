const DEFAULT_API_BASE = 'http://localhost:8000'

export const API_BASE =
  (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? DEFAULT_API_BASE

export const MOCK_MODE = import.meta.env.VITE_MOCK === '1'

export const DEMO_MODE = import.meta.env.VITE_DEMO === '1'

export const E2E_MODE = import.meta.env.VITE_E2E === '1'

/** Dev inbox route and `/api/dev/*` (must match backend DEV_TOOLS). */
export const DEV_TOOLS = import.meta.env.VITE_DEV_TOOLS === '1'

/** Reviewer console routes (must match backend REVIEWER_CONSOLE). */
export const REVIEWER_CONSOLE = import.meta.env.VITE_REVIEWER_CONSOLE === '1'

/** Call-centre console (must match backend CALLCENTRE_CONSOLE). */
export const CALLCENTRE_CONSOLE = import.meta.env.VITE_CALLCENTRE_CONSOLE === '1'

/** Simulated Tenant Central: sign-in, Leasing Opportunities, My inquiries (TENANT_PORTAL). */
export const TENANT_PORTAL = import.meta.env.VITE_TENANT_PORTAL === '1'

/**
 * Relay evaluation (relay-sia-integration docs/contract.md): typed messages go through the Relay
 * gateway and the SIA bridge plugin. Card actions, codes, consent, Submit and uploads still go
 * straight to the SIA API. Must match backend RELAY_ENABLED. Off by default.
 */
export const RELAY_MODE = import.meta.env.VITE_RELAY === '1'

/**
 * Relay evaluation E3/E5: a microphone button in the chat (intake and call centre). Spoken words go
 * through Relay's speech recognition to the same agent; replies are spoken back. Needs RELAY_MODE.
 * Codes are never taken by voice (the backend withholds them). Off by default.
 */
export const RELAY_VOICE = RELAY_MODE && import.meta.env.VITE_RELAY_VOICE === '1'

/**
 * Relay evaluation E4: "Ask about your inquiry" on the private tracking page, answered by Relay's
 * own model from SIA's read-only tools. Must match backend RELAY_API_KEY being set. Off by default.
 */
export const RELAY_TRACK = import.meta.env.VITE_RELAY_TRACK === '1'

export const RELAY_GATEWAY_URL =
  (import.meta.env.VITE_RELAY_GATEWAY_URL as string | undefined)?.replace(/\/$/, '') ??
  'http://localhost:8080'

/**
 * Look of the app: 'midnight' (default, the dark navy and teal of the Relay demo) or 'cenomi'
 * (the original light purple and magenta). Tokens for both are in styles/tokens.css.
 */
export const THEME: 'midnight' | 'cenomi' =
  import.meta.env.VITE_THEME === 'cenomi' ? 'cenomi' : 'midnight'
