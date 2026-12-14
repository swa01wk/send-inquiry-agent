import { randomBytes } from 'node:crypto'
import { defineConfig, devices, type PlaywrightTestConfig } from '@playwright/test'
import base from './playwright.config'

/**
 * Relay evaluation (relay-sia-integration docs/contract.md): the same backend and app as
 * `playwright.config.ts`, plus a Relay gateway with the SIA bridge plugin, and every chat's typed
 * messages going through Relay (`VITE_RELAY=1`). Runs the Relay stories and, for parity (E1b), the
 * whole flow v2 catalogue (S1–S24, CC1–CC3) unchanged. Scripted model only.
 *
 * Needs the gateway command with the bridge installed: `RELAY_GATEWAY_BIN` (default
 * `relay-gateway` on PATH; e.g. the relay-sia-integration venv). `E2E_BROWSER_CHANNEL=chrome`
 * uses an installed Chrome instead of Playwright's browser.
 *
 * DEVELOPMENT ONLY: the gateway runs with RELAY_DEV_SESSIONS=1 on 127.0.0.1.
 */

// Fresh per run and shared only between the servers this config starts; never stored.
const bridgeToken = randomBytes(32).toString('hex')
const linkSecret = randomBytes(32).toString('hex')
const gatewayBin = process.env.RELAY_GATEWAY_BIN ?? 'relay-gateway'
const GATEWAY = 'http://127.0.0.1:8080'

type WebServer = NonNullable<PlaywrightTestConfig['webServer']> extends (infer T)[] ? T : never
const [backend, frontend] = base.webServer as WebServer[]

export default defineConfig({
  ...base,
  testDir: './tests',
  testMatch: ['relay/**/*.spec.ts', 'flow-v2/**/*.spec.ts'],
  projects: [
    {
      name: 'desktop-chrome',
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 1440, height: 900 },
        ...(process.env.E2E_BROWSER_CHANNEL ? { channel: process.env.E2E_BROWSER_CHANNEL } : {}),
        // Video needs Playwright's ffmpeg; E2E_VIDEO=off where it can't be installed.
        ...(process.env.E2E_VIDEO === 'off' ? { video: 'off' as const } : {}),
      },
    },
  ],
  webServer: [
    {
      ...backend,
      reuseExistingServer: false,
      env: {
        ...backend.env,
        RELAY_ENABLED: 'true',
        RELAY_GATEWAY_URL: GATEWAY,
        RELAY_BRIDGE_TOKEN: bridgeToken,
        RELAY_LINK_TOKEN_SECRET: linkSecret,
      },
    },
    {
      command: gatewayBin,
      url: `${GATEWAY}/health`,
      reuseExistingServer: false,
      env: {
        RELAY_GATEWAY_HOST: '127.0.0.1',
        RELAY_GATEWAY_PORT: '8080',
        RELAY_DEV_SESSIONS: '1',
        RELAY_AGENT_PLUGINS: 'sia',
        RELAY_SIA_BRIDGE_URL: 'http://127.0.0.1:8000',
        SIA_BRIDGE_TOKEN: bridgeToken,
        SIA_BRIDGE_AGENTS: 'sia-intake,sia-assisted,sia-case,sia-reviewer',
        RELAY_DISABLE_WEBRTC: '1',
        RELAY_AGENTS_DIR: '/nonexistent',
      },
    },
    {
      ...frontend,
      reuseExistingServer: false,
      env: { ...frontend.env, VITE_RELAY: '1', VITE_RELAY_GATEWAY_URL: GATEWAY },
    },
  ],
})
