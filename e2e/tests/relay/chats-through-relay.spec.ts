import { expect, test, type APIRequestContext } from '@playwright/test'
import { InquiryPage } from '../../pages/inquiry'
import { fetchDevAudit } from '../../support/events'
import { mailForCase, seedFlowCase } from '../../support/flowV2'
import { clearDevOutbox, latestByTemplate } from '../../support/outbox'
import { scenario } from '../../support/scenarios'
import { openCaseAs } from '../../support/stories'
import { openEntryChat, runStep } from '../../support/steps'

/**
 * Relay evaluation E1b (spec §18): every chat's typed messages go through its own Relay agent.
 * The catalogue specs (`tests/flow-v2/`) prove the stories still pass through Relay; these
 * prove, from SIA's audit trail, which Relay agent carried each chat's messages.
 */


async function relayAudit(request: APIRequestContext, inquiryId: string) {
  const audit = await fetchDevAudit(request, inquiryId)
  return {
    agents: audit
      .filter((e) => e.type === 'relay_session_started')
      .map((e) => String(e.payload.agent_id)),
    turns: audit.filter((e) => e.type === 'relay_turn').length,
  }
}

test.describe('Each chat on its own Relay agent @relay', () => {
  test('call-centre staff dictation goes through sia-assisted (CC2)', async ({
    page,
    browser,
    request,
  }) => {
    test.setTimeout(240_000)
    const entry = scenario('CC2')
    await clearDevOutbox(request)
    const ctx = await openEntryChat(page, browser, request, entry, false)
    try {
      for (const step of entry.steps ?? []) {
        await test.step(JSON.stringify(step).slice(0, 80), () => runStep(ctx, step))
      }
      expect(ctx.staffSessionId, 'staff session').toBeTruthy()
      const staff = await relayAudit(request, ctx.staffSessionId!)
      expect(staff.agents).toContain('sia-assisted')
      expect(staff.turns).toBeGreaterThan(0)
    } finally {
      for (const context of ctx.contexts) await context.close()
    }
  })

  test('the case chat goes through sia-case (S24 contacts request)', async ({
    browser,
    request,
  }) => {
    test.setTimeout(240_000)
    const seeded = await seedFlowCase(request, 'lead_approved')
    const mail = latestByTemplate(
      await mailForCase(request, seeded.applicant_email, seeded.reference),
      'contacts_request',
    )
    const link = mail?.links.find((l) => l.includes('/inquiry/case'))
    expect(link).toBeTruthy()
    const caseUrl = new URL(link!)
    caseUrl.searchParams.set('e2eCaseScenario', 'flow-v2-s24')

    const applicantContext = await browser.newContext()
    try {
      const applicantPage = await applicantContext.newPage()
      const applicant = new InquiryPage(applicantPage)
      await applicantPage.goto(caseUrl.toString())
      await applicant.waitForChatReady()
      await applicant.answerSignatoryQuestion(true)
      const contacts = applicant.cards('contacts')
      await expect(contacts.getByText('Same as primary contact')).toBeVisible({ timeout: 60_000 })
      await applicant.say('Billing contact is Omar Saleh, omar@beanstreet.example, +966551234567')
      await expect(contacts.getByTestId('contact-row-billing_contact')).toContainText('@', {
        timeout: 60_000,
      })
      const caseSession = applicant.sessionId
      expect(caseSession, 'case chat session').toBeTruthy()
      const caseChat = await relayAudit(request, caseSession!)
      expect(caseChat.agents).toContain('sia-case')
      expect(caseChat.turns).toBe(1)
    } finally {
      await applicantContext.close()
    }
  })

  test('the reviewer assistant goes through sia-reviewer', async ({ page, request }) => {
    test.setTimeout(120_000)
    const seed = await seedFlowCase(request, 'submitted')
    expect(seed.first_reviewer, 'first reviewer').toBeTruthy()
    await openCaseAs(page, { id: seed.first_reviewer!, name: '' }, seed.reference)

    const panel = page.getByTestId('reviewer-assistant-panel')
    await panel.getByPlaceholder('Ask the assistant…').fill('Summarise this case.')
    await panel.getByRole('button', { name: 'Send' }).click()
    await expect(panel.getByTestId('assistant-reply').last()).not.toBeEmpty({ timeout: 30_000 })
    await expect(panel.getByRole('button', { name: 'Send' })).toBeVisible()

    // After submit, case events are audited under the case reference.
    const reviewerAudit = await relayAudit(request, seed.reference)
    expect(reviewerAudit.agents).toContain('sia-reviewer')
    expect(reviewerAudit.turns).toBe(1)
  })
})
