import { expect, test } from '@playwright/test'
import { fetchDevAudit } from '../../support/events'
import { expectFlowPath } from '../../support/flowV2'
import { clearDevOutbox } from '../../support/outbox'
import { scenario } from '../../support/scenarios'
import { openEntryChat, runStep } from '../../support/steps'

/**
 * Relay evaluation E1 (relay-sia-integration docs/contract.md): the flow v2 S1 happy path with
 * every typed message going through the Relay gateway and the SIA bridge plugin, the same script
 * and chart path as the catalogue (`tests/flow-v2/catalogue.spec.ts`). Run with
 * `playwright.relay.config.ts` (`make e2e-relay`).
 */
test.describe('S1 through Relay @relay', () => {
  test('follows its chart path with typed messages carried by Relay', async ({
    page,
    browser,
    request,
  }) => {
    test.setTimeout(240_000)
    const entry = scenario('S1')
    await clearDevOutbox(request)
    const ctx = await openEntryChat(page, browser, request, entry, false)
    try {
      for (const step of entry.steps ?? []) {
        await test.step(JSON.stringify(step).slice(0, 80), () => runStep(ctx, step))
      }
      const sessionId = ctx.chat.sessionId
      expect(sessionId, 'chat session').toBeTruthy()
      await expectFlowPath(request, sessionId!, entry.chart_paths, entry.not_path ?? [])

      // Every typed message came through the bridge; card actions did not.
      const audit = await fetchDevAudit(request, sessionId!)
      const said = (entry.steps ?? []).filter((s) => 'say' in s).length
      const relayTurns = audit.filter((e) => e.type === 'relay_turn')
      const userMessages = audit.filter((e) => e.type === 'user_message')
      expect(audit.some((e) => e.type === 'relay_session_started')).toBe(true)
      expect(relayTurns).toHaveLength(said)
      expect(userMessages).toHaveLength(said)
      for (const turn of relayTurns) {
        expect(turn.payload.relay_session, 'correlation id').toBeTruthy()
        expect(turn.payload.source).toBe('typed')
      }
    } finally {
      for (const context of ctx.contexts) await context.close()
    }
  })
})
