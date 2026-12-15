# Implementation status

The single place to see what's built, what's next and how the agent maps to the business flow. **Every implementation PR updates its row here**, and each gate step records its gate result (`.cursor/rules/project.mdc`).

**Objective.** Align the Send Inquiry Agent with the inquiry business process in requirements v2.1.7.1 §7.1 — from "Send us an inquiry" to a Yardi-ready lead — and make it genuinely agentic per the Agent Capability Maturity Framework (L3 → L4 → L5). Every external Cenomi system is simulated until Cenomi gives access.

**Scope:** locked in [`docs/PRD.md`](PRD.md) v1.1 (4 Nov 2026, demo feedback; v1.0 tagged `poc-prd-v1.0`); changes follow PRD §11.

**Lifecycle:** the whole process with diagrams, verified against the agent, the framework (L1–L5) and the specs: [`docs/POC-LIFECYCLE.md`](POC-LIFECYCLE.md).

**Testing:** every step follows [`docs/specs/testing-strategy.md`](specs/testing-strategy.md); §7 below shows the state of each layer.

**Status values:** ✅ Done · 🟡 In progress, or built at demo depth during the breadth days · ⬜ Not started · ⛔ Blocked · ➖ Waived (with reason)

**Last updated:** 23 Nov 2026 · 18 Nov demo feedback planned ([spec](specs/demo-18nov-feedback.md), days B1–B5 in `prompts/demo-18nov/`, gate Fri 4 Dec); earlier, 17 Nov 2026 · flow v2 gate (F5) met: FV21 day 2 28/28 on `main`; earlier, 16 Nov 2026 · FV19, FV20 and FV22 met, FV21 day 1 of 2 (#109); scenario queries and their Playwright tests (#106, #107) and the live fixes (#108) merged; earlier, 15 Nov 2026 · flow v2 F0–F4 merged (#91–#100), F5 part 1 merged (#101); earlier, 4 Nov 2026 · demo feedback planned (PRD v1.1, [spec](specs/demo-feedback.md), days R1–R5 in `prompts/feedback/`, re-demo Tue 10 Nov); earlier: step 12 done (parity suite, live-eval baseline 27/27), 11e out-of-order intake, 5-day close-out (30 Oct)

## 0. Delivery plan

[`docs/DELIVERY-PLAN.md`](DELIVERY-PLAN.md) (§A4 lists every L3–L5 capability in the 5 days and its depth): Part A is the 5-day plan (every level at demo depth; day prompts in `prompts/breadth/`). Part B is the full implementation plan: two 2-week sprints and a short closing phase finish each step to its gate. §B0 there maps every step to what the 5 days built and what's left. In §2 below, 🟡 on a step means it was built at demo depth.

| Phase | Planned | Goal | Backend PR (Claude) | Frontend and agent PR (Swaroop) | Status | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| Day 1 | Tue 27 Oct | Foundation: 11c, harness, policy and master data | #24 harness; #26 card fix; #27 policy; #28 CI without Playwright; #29 live targets load `.env` | #25 (11c) | ✅ | **Merged 27 Oct.** Live checks recorded in `docs/eval-notes.md` |
| Day 2 | Wed 28 Oct | Simulated Cenomi, verification by link, resume, submit once, tracking; L3 core: restart-safe store, audit log v0, thin gateway | Day 2 backend PR (#31) | Day 2 frontend track (#33); #32 (two malls ask first) | ✅ | **Merged 28 Oct.** Verify/resume/status/dev inbox, resend countdown, S1 Playwright, prompt notes |
| Day 3 | Thu 29 Oct | Routing, handoff, Arabic, follow-on; L3 core: form mode, evidence — every L3 capability at demo depth | #35 (handoff, Arabic, follow-on, evidence); #37 (form mode, S2/S3/S13); #39 (confirm card already confirmed) | #38 (router, redirect, handoff card, divider, evidence line, prompt) | ✅ | **Merged 28 Oct** (#38, #39 just after midnight). Router, redirect, handoff card, follow-on divider, Arabic guard capture, prompt sync |
| Day 4 | Fri 30 Oct | Review lifecycle, reviewer console with audit timeline, case assistant — L4 core | #40 (lifecycle backend, review API, case links); #41 (console UI, Yardi relink) | #43 (case agent, case cards, `/inquiry/case`, T2) | ✅ | **Merged 29 Oct** (#42 docs). Case agent, case cards, `/inquiry/case`, T2, case eval scenarios |
| Day 5 | Mon 2 Nov | Yardi handover, reviewer assistant, intake channels; L5 core: clock, triggers, notification policy, "Needs attention", drafted reminders; demo | #44 (L5 core, `/dev`, reset, `make demo`); #46 (intake channels backend, tenant APIs) | #45 (reviewer assistant, T1, approval wording); #47 (assisted and tenant prompts, cards, reminder drafting, demo script) | ✅ | **Merged 29 Oct.** End-of-day check automated: `make e2e-demo`; runs in CI as `e2e.yml` suite **demo** |
| Re-demo F0 docs | Wed 4 Nov | Docs: demo feedback spec, PRD v1.1, day prompts, three-lane flow, assumptions | #60; #76 (approvals in POC-LIFECYCLE) | — | ✅ | [DELIVERY-PLAN](DELIVERY-PLAN.md) Part C |
| Re-demo R1 | Thu 5 Nov | "Do you have a CR?"; Lease Admin first level and "Inquiry for approval" email; document review service (expiry) | #61, #62 | R1 Cursor PR | ✅ | D1–D4, D9, D14. Policy `ask_then_sign_in`; `CrQuestionCard`; intake prompt; reply guard; `rd-cr-question`; golden; `cr_privacy` eval; I8 in Playwright invariants |
| Re-demo R2 | Fri 6 Nov | Per-document approval with expiry; per-contact approval; signatory question | #63, feat/r2-cursor | | ✅ | D5–D8. Backend #63; Cursor track: `SignatoryQuestionCard`, contacts approval chips, `record_signatory_answer`, case prompt, `rd-contact-approval` script/E2E, `signatory` live eval. Golden `rd-contact-approval` skipped (parity recorder is intake-only). |
| Re-demo R3 | Sat 7 Nov | Type or upload; profile checks | #68 (backend) | R3 Cursor PR | ✅ | D11, D12. Intake prompt; confirm-card evidence; documents-card note; `rd-type-or-upload`; golden; `document_extract` eval; `unnecessary_questions` KPI |
| Re-demo R4 | Mon 9 Nov (moved from Sun 8 Nov) | Signed-in new brand (Yardi by CR) | #72 (backend, prompt, scripts and Playwright in one PR) | — | 🟡 | D13. `company_by_cr`; Leasing Opportunities prefills the company from Yardi, no brand, both profiles uploaded afresh, the Company Profile checked against the record; no brand picker; `rd-signed-in-new-brand`; a1 stories re-scripted; rehearsal step 11. Golden skipped (the parity recorder is intake-only). Live `channels` eval: Swaroop |
| Re-demo R5 | Mon 9 Nov | Hardening on Postgres; `demo.spec.ts` for 10 Nov; demo script | #71 (seeds, `/dev` demo cases, rehearsal spec, `done` after save and lease release); #73 (uploads wait for a reply in progress; brand pick); #74 (CI: `demo_stack` suite) | #75 (demo script and queries, written by Claude); #76 (POC-LIFECYCLE approvals, F14/F15) | 🟡 | D10: `make e2e-demo` green on Postgres in Actions (×4), and the restart beat green on the Docker stack in Actions (`demo_stack`). D15 open: live evals need the model locally (the Actions OpenAI key has expired). Left for Swaroop: live tuning and evals, `make e2e-live`, machine check, rehearsal from `/dev`, sharing the flow with Muzammil. **Re-demo Tue 10 Nov** |
| Flow v2 F0 docs | Thu 12 Nov | Docs: flow v2 spec, scenario catalogue (S1–S24, CC1–CC3), test plan, day prompts | F0 docs PR | — | ✅ | [spec](specs/flow-v2-alignment.md); [tracker](https://claude.ai/artifact/N6P9iLDCZBniCLoNmXng67); decisions M13–M26 and A1–A3 confirmed 11–12 Nov |
| Flow v2 F1 | Fri 13 Nov | Chart names, revoke on Reject Lead, console fixes (V4, V5, V8, V9, V14) | #91 | #95 | ✅ | FV2–FV4; S19, S20 case agent, `flow_v2` eval (S19–S20), Playwright case-chat steps |
| Flow v2 F2 | Sat 14 Nov | Approve Lead? → contacts → Approve Lead; unit assignment; reminders; `FlowNode` (V6, V7, V11, E4) | #92/#93/#94 (backend) | #96 | ✅ | FV1, FV5–FV8; S21–S24 case agent, cards, scripts, `flow_v2` eval (S19–S24) |
| Flow v2 F3 | Mon 16 Nov | Public intake in the app's order; Company Registration; Store and Office; pending inquiry (V1, V2, V10–V13, E1) | #97 (backend) | #98 | ✅ | Policy on; v2 prompt, cards, scripts s01–s17; FE Vitest + @fe flow-v2 cards. `flow_v2` eval 100% before merge |
| Flow v2 F4 | Tue 17 Nov | Call-centre contact check; case agent and reviewer assistant (V3, E2, E3, E5) | #99 | #100 | ✅ | Contact check card (not an endpoint), Inform + Email sign-in link, one chart path across both chats, `assess_forecasted_sales_need`. `flow_v2` eval 28/28 (14 Nov), `channels` 5/5, `case` 4/4 |
| Flow v2 F5 | Wed 18 Nov | Full Playwright and eval runs, demo script, docs | #101; F5 demo PR; #106–#109 | — | ✅ Gate met (FV19–FV22, 17 Nov). Left: Swaroop's manual pass | AGENT-DET catalogue runner (S1–S17, CC1–CC3, demo path) green in CI; Playwright catalogue spec and S18 spec; this file and POC-LIFECYCLE §2 redrawn; `docs/demo-script.md`, `docs/demo-queries.md` and `demo.spec.ts` on the v2 order (`make e2e-demo` green in Actions). Gate runs below |
| 18 Nov B0 docs | Mon 23 – Tue 24 Nov | Docs and CI: 18 Nov demo spec, decisions M27–M35, CI suites, test plan, day prompts | #114, #115, MS2 PR | — | 🟡 | [spec](specs/demo-18nov-feedback.md); [test plan](testing/demo-18nov-test-plan.md); [prompts](../prompts/demo-18nov/README.md); [tracker](https://claude.ai/artifact/4KmQbw2D1bwVzw7TGKTnJd); M27–M35 decided 23 Nov (#118); external items in #119 |
| 18 Nov B1 | Wed 25 Nov | Unit types incl. Media and Specialty; option and value buttons; the leasing team's voice; no link in chat (N1–N7, N13) | MS6 (#123) | MS7 | 🟡 | NG1–NG5, NG17; NV01, NV02 |
| 18 Nov B2 | Thu 26 Nov | SMS code expiry; the email no longer blocks Submit (N8, N9) | MS8 | MS9 | ⬜ | NG6, NG7; NV03–NV05 |
| 18 Nov B3 | Fri 27 Nov | Property Details one at a time; desired start; mall matching (N10–N12) | MS10 | MS11 | ⬜ | NG8–NG10; NV06, NV07 |
| 18 Nov B4 | Mon 30 Nov – Tue 1 Dec | Track your inquiry; status strip; action-only case page; contacts on cards; GI status contract (N14–N18, X4) | MS12 | MS13 | ⬜ | NG11–NG14, NG16; NV08–NV10 |
| 18 Nov B5 | Wed 2 – Thu 3 Dec | Console buttons; full scripted, live and demo runs (N19) | MS14 | MS15 | ⬜ | NG15, NG18, NG19; NV11; gate Fri 4 Dec |
| Relay eval E1 | Mon 14 – Tue 15 Dec | Typed messages through Relay (evaluation of Relay as the channel; spec §18). Off by default | relay-eval PR (this repo); swa01wk/relay#6 (plugin hook); swa01wk/relay-sia-integration#1 (bridge) | — | 🟡 | Backend 1275 passed; frontend 212 passed; `make e2e-relay` S1 through Relay passed (Chrome, 15 Dec). Plans: claude.ai project "Cenomi - Send Inquiry Agent" |
| Relay eval E1b | Tue 15 Dec | Parity: all four chats through Relay (call centre, case page, reviewer assistant); compact Relay links; CI job `playwright-relay` | relay-e1b PR (this repo); relay-sia-integration feat/e1b-parity | — | 🟡 | `make e2e-relay` 31/31 in Chrome (15 Dec): the whole flow v2 catalogue (27) through Relay + 4 Relay stories. Backend 1293 passed; frontend 214 passed. Live through Relay: Swaroop (`E2E_LIVE=1 make e2e-relay ARGS='--grep @live'`) |
| Relay eval E0 + live CI | Tue 15 Dec | Live parity through Relay in CI (`make e2e-relay-live`, suite `relay_live`, nightly with `NIGHTLY_LIVE`); turn timings direct vs Relay (suite `relay_latency`); shared `.github/actions/relay-gateway` and `check-llm` | relay-live-ci PR (this repo); relay-sia-integration eval/e0-latency | — | 🟡 | CI on the branch (15 Dec): `relay_live` 22/22 passed with the real model through Relay; `relay_latency` live (5×4 turns): turn p50 3.6 s direct vs 3.5 s through Relay, first words p50 2.8 s vs 3.5 s (the bridge holds a reply until SIA's guard accepts it); scripted: +3.6 ms per turn |
| Relay eval E4 | Tue 15 Dec | The tracking page's assistant the Relay-native way: Relay's model on SIA's signed read-only tools (`api/relay_track.py`), session on Relay's customer path; CI job `relay-track` | relay-e4-track PR (this repo); relay-sia-integration feat/e4-track | — | 🟡 | Backend `test_relay_track.py` 13 passed (1306 total). CI on the branch (15 Dec): `relay-track` scripted 4/4; live 4/4 with SIA's Azure OpenAI model through Relay (Azure's OpenAI-compatible v1 endpoint), first words ~2.2 s. The repository's `OPENAI_API_KEY` secret is refused by api.openai.com (401). No web app panel yet |
| Relay eval E3 + E5 | Tue 15 Dec | Voice through Relay, built and tested without audio: microphone and EN/عربي choice in the chat (intake, call centre), spoken turns in the transport, codes never taken by voice, speech language per Relay session, key terms from master data; tracking-page assistant panel (E4 UI) | relay-e3-e5-voice PR (this repo); relay-sia-integration feat/e3-e5-voice; swa01wk/relay#7 (input_mode), #8 (per-session speech language) | — | 🟡 | Live voice runs and the UAT wait for Cenomi's decision on sending test audio to a speech provider, and a speech key. Relay can't speak Arabic replies yet (its only voice provider has no Arabic) |
| Sprint 1 | 3–16 Nov (proposed to 20 Nov, Part C) | M0 and L3 gates (incl. E10, intake channels); full test harness | #48 (Day 5 leftovers); #49 (11d-a) | #50 (11d-b); #51 (11d-c) | 🟡 | **Started early, 30 Oct.** Steps 11d, 11e, 12 done; step 13 in progress; re-demo days R1–R5 (5–9 Nov, incl. the weekend) run inside this sprint |
| Sprint 2 | 17–30 Nov | L4 gate; channels row C5 | | | ⬜ | |
| Closing | 1 Dec – ~16 Dec | L5 to gate quality (thin L5 runs from Day 5); production readiness | | | ⬜ | |

### 5-day close-out (30 Oct): dev tested and demo ready

Every layer ran on GitHub Actions against `main` at #51, or against the close-out branch where only test tooling, one mock fixture and the case guard differ. Run ids are `e2e.yml` runs.

| Layer | Command | Result |
| --- | --- | --- |
| BE + AGENT-DET, FE checks + Vitest | `ci.yml` | ✅ on `main` and on the close-out PR |
| INT (`@scripted`, desktop + mobile) | `make e2e-int` | ✅ `main` (41094858529) and branch (41097903838) |
| FE Playwright (`@fe`, incl. card screenshots) | `make e2e-fe` | ✅ branch (41097895440), after the Linux baselines were committed |
| DEMO (Day 5 end-of-day check, every §7.1 workflow and the L3–L5 moments) | `make e2e-demo` | ✅ branch (41095388578) |
| E2E-LIVE (`@live`, real model) | `make e2e-live` | ✅ `main` (41094879588) |
| AGENT-LIVE (all groups, ×3, invariants) | `make eval-live` | ✅ 26/26 (41096900622); two scenarios at 2/3. With the contacts-card guard, case group 4/4 (41099339596), contacts bundle 3/3 in two runs (see `docs/eval-notes.md`) |

Day 1–5 end-of-day checks (`prompts/breadth/day*.md`) are covered by those suites plus backend tests: idempotent submit, restart from the snapshot, audit redaction, queue access (404 for another queue), Arabic digits and doubt, follow-on, evidence, quiet hours and escalation.

### What slipped (Day 5) — for Sprint 1 planning

- **#46** was closed when **#44**'s base branch was deleted on merge; stacked PRs need retargeting before merge order is retried.
- **`tenant-portal.spec.ts`** had never run before merge; it failed on a strict-mode locator (sr-only live region); fixed in #47.
- **Channel notes** were lost to the channel-unaware `next_bundle_hint`; fixed in code (assisted and existing-tenant hints, tenant brand pick before the model). The channels live eval has two scenarios and no repeats.
- The **reviewer assistant** had no scripted mode; added in C1 (`X-Test-Scenario` on the assistant endpoint).
- **`show_application_link`** still ran after **Ask them to sign in**; it is now blocked once that choice is made.
- **Document-row locators** in e2e matched the whole card; rows now have `doc-row-<type>` test ids.
- Live eval **"Case: contacts bundle"** didn't show the contacts card in about 1 run in 3 (2/3 on 30 Oct). Fixed in the 5-day close-out (#52) with a case guard retry (`_contacts_card_missing_note`), not the prompt: 3/3 in two runs since.
- Live eval **"Two malls named"** is 2/3 on 30 Oct (the agent sometimes starts with one mall instead of asking). Watch in step 12's baseline.
- Live eval **"channels: dictated caller"** failed 0/3: the assisted agent thanked the caller by name ("Thanks, Sara") despite `ASSISTED_NOTES`; fixed with an assisted guard retry (`_assisted_addresses_caller_note`, 11d-b review).
- There is no **kiosk** unit type in master data; kiosks map to **specialty**.

## 1. Gates

| Gate | Spec | Rows | Status | Result |
| --- | --- | --- | --- | --- |
| Pre-baseline | [pre-baseline-fixes.md](specs/pre-baseline-fixes.md) §2 | P1–P5 | ✅ | P1–P3, P5 in CI (#25, #26). P4: CI green; eval 18/20 (11c), 19/20 and a passing run 2 (#27); `@live` smoke 26/28, then 01 and 05 passing (`docs/eval-notes.md`) |
| M0 modular core | [m0-modular-core.md](specs/m0-modular-core.md) §2 | G1–G7 | ⬜ | — |
| Demo feedback | [demo-feedback.md](specs/demo-feedback.md) §2 | D1–D15, all by Mon 9 Nov for the 10 Nov re-demo | ⬜ | — |
| L3 reliable intake | [l3-reliable-intake.md](specs/l3-reliable-intake.md) §2 | E1–E9 | ⬜ | — |
| Intake channels | [intake-channels.md](specs/intake-channels.md) §2 | C1–C6 (C1–C4, C6 with L3 as E10; C5 with L4) | ⬜ | — |
| L4 outcome assistance | [l4-outcome-assistance.md](specs/l4-outcome-assistance.md) §2 | X1–X9 | ⬜ | — |
| L5 governed proactivity | [l5-governed-proactivity.md](specs/l5-governed-proactivity.md) §2 | Y1–Y6 | ⬜ | — |

## 2. Steps

Each step is one Cursor prompt in `prompts/` and normally one PR.

| Step | Prompt | Delivers | Gate rows | Status | PR | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 00–11, 11b | `00`–`11b` | v1 POC, POC assumptions, UI fixes, Playwright suites | — | ✅ | #1–#13 | Live e2e: desktop 14/14; mobile test 14 fix in #13, needs a live run to confirm |
| 11c | `11c-pre-baseline-fixes.md` | Confirm only what was shown; turn on documents complete; Office removed; document numbers on the documents card; landline and `written_keys` fixes | P1–P5 | ✅ | #25, #26 | #26: a corrected document number clears its card error |
| 11d | `11d-test-harness.md` | Six test layers with one command each, frontend Playwright, eval repeats and invariants, scenario catalogue, `ci.yml`, PR template | — | ✅ | Day 1 harness PR; B1 FE slice | Make targets, `ci.yml`, PR template, markers/coverage/catalogue/prompt snapshots, AGENT-LIVE + E2E-LIVE invariants, `@flaky`, `eval-live` CI job, `make e2e-fe` with JSON mock scenarios and `@fe` suites |
| 11e | `11e-out-of-order-intake.md` | Out-of-order intake: independent step tabs, tab click shows its card, next-step strip, queued card clicks, prompt rules for `still_needed` | — | ✅ | | Backend + frontend + agent prompt; S14 scripted e2e; AGENT-LIVE 27/27 incl. O out of order 3/3 (3 Nov) |
| 12 | `12-baseline-parity.md` | Golden transcripts, `make golden`, frontend fixtures from goldens, live-eval baseline | G1 | ✅ | | Seven goldens in `tests/parity/golden/`, `make golden`, FE export + `@fe` parity replay; live-eval baseline 27/27 (3 Nov, `docs/eval-notes.md`) |
| 13 | `13-durable-state.md` | Inquiry store (memory, Postgres), turn lease, checkpointer, bounded history, retention | G2 | 🟡 | | `app/store/` repository + session handles; Alembic `0001_inquiries`; lease + `turn_conflict`; Postgres checkpointer; hourly purge; CI postgres job |
| 14 | `14-workflow-gateway-submit.md` | State machine (L4 rows defined), tool gateway, idempotent submit | G3, G5, G6 | 🟡 | Day 2 backend PR | Day 2: thin gateway (timeouts, four error kinds, faults, audited calls), submit once with an idempotency key. Left: retries, reconciliation (`submit_pending` follow-up), `InquiryPayload`, state machine (Day 4) |
| 15 | `15-audit-trail.md` | Redacted, append-only audit trail | G4 | 🟡 | Day 2 backend PR | Day 2: audit log v0 with a redaction allowlist, `GET /api/dev/audit/{id}`. Left: `inquiry_events` table, correlation ids, `audit_dump.py` |
| 16 | `16-supervisor-registry.md` | Supervisor, agent registry, `status` agent, Postgres CI matrix | G1, G7 | ⬜ | | Closes the M0 gate |
| 17 | `17-policy-config.md` | Policy file; generated master data with regions and Arabic names | E2 | 🟡 | #27 | Built: `policy.yaml` read by validators, `can_submit`, cards, `verify_cr`; "Rules in force" prompt block; 20 malls with Arabic names and regions; `MasterDataSource`; flip tests. Left: verification-channel flips (19), resend limits read (19), duplicate and follow-on read (21b), `allow_inquiry` tenant prefill (21c) |
| 18 | `18-integration-adapters.md` | Simulated Cenomi: mocks, scenario data, faults, notification outbox, dev inbox | E4, E7 | 🟡 | Day 2 backend PR (#31), Day 2 frontend | `/dev/inbox`, outbox API wired in e2e. Left: contract tests, `MOCK_LATENCY_MS`, sandbox/live stubs |
| 19 | `19-email-link-resume.md` | Email-link verification, cross-device resume, resend limits | E3 | 🟡 | Day 2 backend PR (#31), Day 2 frontend | `/inquiry/verify`, resume hydrate, resend countdown. Left: "Continue later", card polling |
| 20 | `20-status-page-notifications.md` | Submission email and SMS, tokenised status page | E4, E5 | 🟡 | Day 2 backend PR (#31), Day 2 frontend | Status page, success card tracking link. Left: retried failed sends |
| 21 | `21-routing-handoff.md` | Intent router, redirect agent, human handoff, form mode when the model is down | E1 | 🟡 | Day 3 backend PR A; Day 3 frontend and agent track | Built: handoff backend, form mode (PR B), `route_message` + redirect stream, `HandoffCard`, routing fixtures (≥ 90%). Left: other handoff triggers (Sprint 1), 60-message routing set |
| 21b | `21b-arabic-follow-on-duplicates.md` | Arabic safety nets; follow-on inquiries; duplicate check | E8 | 🟡 | Day 3 backend PR A; Day 3 frontend and agent track | Built: digits, doubt, `start_follow_on`, Arabic capture in guard, follow-on divider + prompt. Left: duplicate check, follow-on from tracking page, Arabic golden (Sprint 1) |
| 21c | `21c-intake-channels.md` | Call-centre assisted intake (§7.1.1 a2, §7.1.2 a2); existing tenants via Leasing Opportunities (§7.1.2 a1); public-page sign-in path (§7.1); `staff` source; contacts prefill and remove | E10, C1–C6 | 🟡 | #46; #47 | Built: backend (#46) plus #47 assisted and existing-tenant prompts, `basic_info_review`, `sign_in_prompt`, `existing_cr_choice`, send-link cards, `/callcentre` with mock staff sign-in, Tenant Central UI, channel badges, Guest Service console label, and `/dev` persona links. Left: stories S9–S12, T10, `channels` eval repeats and invariants, access tests, prompt snapshots for both modes |
| 22 | `22-l3-gate.md` | Stories S1–S13, KPI report, the L3 gate run (evidence built on Day 3) | E1–E10 | 🟡 | Day 2 frontend (S1), Day 3 PR B (S2, S3, S13) | Stories S1, S2, S3, S13 scripted; evidence for derived values (Day 3 PR A). Left: S4–S8, KPI report. Closes the L3 gate |
| 23 | `23-lifecycle-core.md` | Case data, live L4 transitions, review routing, effects, Azure AD and Yardi mocks | X1, X2, X5, X7 | 🟡 | #40 | Built (Day 4 depth): `transition()` with every M0 §6 row and the queue check, case record in JSON snapshots, routing from the policy, inline effects keyed per event, reviewer directory, Azure AD and Yardi mocks, every §3.4 template, automatic contacts request, Yardi retries and operations flag. Left: `case_effects` outbox and worker, migration, Postgres (Sprint 2) |
| 24 | `24-reviewer-console.md` | Review API, mock sign-in, queue and case pages, case brief | X4, X6 | 🟡 | #40 (API, brief); #41 (pages); #44 / Day 5 UI | Built: Day 4 console plus channel labels on queue and case, **Remove** on prefilled contacts, re-link pickers, **Needs attention** entry and badge. Left: request history, reason categories, funnel and pending approvals (Should), form polish |
| 25 | `25-case-assistant.md` | Case links, `case` agent, re-upload loop, outcome framing, full status page | X1, X3 | 🟡 | #40; #44 / Day 5 | Built: Day 4 case agent and T2; status page **Waiting for you** with case-link buttons; second-review stage labelled **Lead — second review**; Yardi-approved copy only after `sent_to_yardi`. Left: guard rules, expired or closed links, `case` eval group |
| 26 | `26-second-level-requests.md` | Contacts and estimated sales data | X1, X3 | 🟡 | #40; #46 | Built: Day 4 contacts and sales cards; existing-tenant contacts prefilled at second review (Day 5). Left: edge cases, `contacts` eval group, story T4 |
| 27 | `27-reviewer-assistant.md` | Reviewer agent, Yardi suggestions, drafted notes | X2, X4 | 🟡 | #45; #47 | Built at demo depth in #45 (case-page assistant, Yardi **Use**, defers approve/reject) and #47 (assistant-drafted tenant reminders on Needs attention). Left: suggestion audit, guard rules, `reviewer` eval group — finishes in Sprint 2 |
| 28 | `28-yardi-handover-l4-gate.md` | Approval to Yardi, L4 KPIs, stories T1–T8 | X1–X9 | 🟡 | #44; #45 (T1, wording) | Built: `send_lead`, re-link validation, `waiting_on_you`, invitations for contacts without accounts, story **T1** to Yardi, approved tracking copy. Left: L4 KPI report, stories T3–T10, retries and operations-flag hardening — **closes L4 gate** in Sprint 2 |
| 29 | `29-event-engine-policy.md` | Event engine, simulated clock, notification policy, opt-out | Y2 | 🟡 | #44 | Built (thin): `SimulatedClock`, dev clock API, tick on advance and background, `NotificationPolicy` (tiers, quiet hours, once per 48 h per case), audited decisions, `/dev` clock controls. Left: engine on `inquiry_events`, throttles, opt-out link, abandoned-draft trigger, persisted clock offset |
| 30 | `30-triggers-attention.md` | Triggers, "Needs attention", drafting agent | Y1, Y3, Y4 | 🟡 | #44; #47 | Built (thin): stalled review, escalation, unanswered-request triggers; attention API and console; reviewer-assistant drafts for reminders (#47); `reminder_check` in #47 (names each open request, no promise/timeline, no reviewer names, falls back to standard text). Left: abandoned-draft and late-duplicate triggers, stories P1–P6, `proactive` eval group |
| 31 | `31-insights-l5-gate.md` | Insight report, L5 KPIs | Y5, Y6 | ⬜ | | Closes the L5 gate |

## 3. Business flow coverage (requirements §7.1)

Summary by workflow. Line-by-line coverage of every statement in §7.1, §7.1.1 and §7.1.2 (rows R1–R81) is in [`docs/specs/workflows-7-1.md`](specs/workflows-7-1.md).

| Workflow | Where it's built | 5-day plan | Status |
| --- | --- | --- | --- |
| §7.1.1 a1 — prospective, self-service: CR check or skip, 12 basic-info fields, one product line and mall, email link and mobile OTP with resend after a set time, documents with their numbers, submit, reference and tracking link | v1; 11c; 17–20 | Days 1–3 | 🟡 (demo depth: email link, OTP resend countdown, document numbers, submit once, tracking link; stories S1–S3, S13) |
| §7.1.1 a2 — prospective, via the call centre: executive raises it; applicant completes from the emailed link (email auto-verified, review basic info, Proceed, OTP, documents, submit) | 21c | Day 5 | 🟡 (demo depth; Playwright `a2-call-centre.spec.ts`, `a2-guest-service.spec.ts`, and `make e2e-demo`) |
| §7.1.2 a1 — existing tenant via Leasing Opportunities | 21c | Day 5 | ⛔ Removed 15 Nov (#103): not on the client-approved chart, which ends at Leasing Opportunities (S3, M13) |
| §7.1.2 a2 — existing tenant via the call centre: CR exists → ask to sign in, or continue with the record prefilled | 21c | Day 5 | 🟡 (demo depth; Playwright `a2-existing-cr.spec.ts` and `make e2e-demo`) |
| §7.1 — existing tenant on the public page: sign in, no inquiry (S3) | 17, 21c | Days 1, 5 | 🟡 |
| b — routing to RLM-Store / RPLM-Media / RPLM-Specialty by unit type and region | 23 | Day 4 | 🟡 (policy routing by unit type and the mall's region; reviewers notified) |
| b — first-level review: re-upload by email link, reject with remarks, approve with Azure AD invitation (only if no account) | 23–25 | Day 4 | 🟡 (console, API and applicant chat built at demo depth) |
| b — automatic contacts request "on contact creation"; qualified as a lead | 23, 25 | Days 4, 5 | 🟡 (demo depth: `_auto_contacts_request` after first approval, behind the policy flag; `contacts_request` email) |
| c — additional contacts (prefilled for existing tenants; reviewer can remove), estimated sales data with notifications both ways | 26, 21c | Days 4, 5 | 🟡 |
| c — re-link company and brand from Yardi matches | 24, 27 | Day 5 | 🟡 (console form and Yardi lookups, #41; reviewer assistant suggestions on Day 5) |
| c — approve (invitations for new contacts, acceptance email, data to Yardi) or reject with email | 28 | Days 4, 5 | 🟡 (demo depth: `send_lead`, invitations only for contacts without accounts, story T1, `make e2e-demo`) |
| Tracking link: stage, owner and what's waiting on the applicant | 20, 25 | Days 2, 5 | 🟡 (status page Day 2; case chat from track link and stage/owner on `case_status` card Day 4) |
| Notifications: information vs action required (§7.15) | 18, 23 | Days 2, 4 | 🟡 (every template has kind `information` or `action_required`; content synthetic until Cenomi sends §7.15) |
| Audit log of actions by customers and staff (§7.10) | 15, 23 | Days 2, 4 | 🟡 (audit log v0, redacted; case audit timeline with actors on the console. `inquiry_events` table in Sprint 1) |
| Review SLAs (Phase 2) | Demo thresholds in 29–30 | Day 5, Closing | 🟡 (thin: stalled-review and escalation thresholds on the simulated clock) |
| **Out of scope:** Super Admin onboarding of existing tenants (§7.1, user management); profile completion after sign-in; General Inquiries (§7.8.1.1, router redirects); Proposal stage (§7.2); document-content checks in the agent (from 4 Nov, content checks come only from the mocked document review service); request access and CR certificate extraction (parked, PRD v1.1) | — | — | ➖ |

## 4. Agentic capability coverage (framework §5–§7)

🟡 means shown working at demo depth in the 5 days ([DELIVERY-PLAN.md](DELIVERY-PLAN.md) §A4 gives full or thin per capability). A capability turns ✅ when its level's gate passes (§1).

| Level | Capability | Where | Status |
| --- | --- | --- | --- |
| L1 | Task can be completed through a reliable digital form (incl. when the model is down) | Cards and review card (v1); form mode L3 §3.14 (21) | 🟡 |
| L1 | Schema, accessibility, authorisation, persistence, duplicate-submission controls | Validators (v1); axe (11d); mock identities (21c, 24); Postgres (13); idempotent submit (14) | 🟡 |
| L2 | All form paths conversational with no field loss | v1; parity goldens (12) | 🟡 |
| L2 | Clear handoff to the original transaction | 21; call-centre continuation (21c) | 🟡 |
| L3 | 1 Intent detection and routing | 16 (supervisor), 21 (router; Day 3, thin) | 🟡 |
| L3 | 2 Multi-field extraction | v1; Arabic digits and doubt (Day 3); evidence for derived values on the confirm card and in the audit (Day 3) | 🟡 |
| L3 | 3 Entity resolution | v1 mall and category matching; Arabic mall names and aliases matched (17) | 🟡 |
| L3 | 4 Verified context reuse | v1 CR prefill; follow-on inquiries reuse verified details (Day 3, 21b) | 🟡 |
| L3 | 5 Adaptive slot filling | v1 bundles; documents-complete turn in 11c | 🟡 |
| L3 | 6 Deterministic validation | v1; "confirm only what was shown" in 11c; policy in 17 | 🟡 |
| L3 | 7 Durable drafts and resume | 13, 19 (Day 2: JSON snapshots, resume by link) | 🟡 |
| L3 | 8 Explicit review and consent | v1 | ✅ |
| L3 | 9 Reliable tool and API execution | 14, 18 (Day 2: thin gateway, submit once) | 🟡 |
| L3 | 10 Audit and recovery | 15, 18, 21 (Day 2: audit log v0, faults end in clear notes; Day 3: handoff to the call centre with a case, `handoff_created` audit) | 🟡 |
| L4 | 1 Outcome framing | 25 | 🟡 |
| L4 | 2 Structured context assembly | 24 (case brief) | 🟡 |
| L4 | 3 Grounded derivation and prefill | Day 3 evidence (22), 26 (reuse primary contact), 21c (tenant-record prefill) | 🟡 |
| L4 | 4 Adaptive dialogue | 25, 26 | 🟡 |
| L4 | 5 Bounded read-and-reason tools | 25, 27 | 🟡 |
| L4 | 6 Cross-step continuity | 23, 25; 21c (executive → applicant handover) | 🟡 |
| L4 | 7 Reviewer assistance | 24, 27 | 🟡 |
| L4 | 8 Exception and rework reduction | 25, 26, 21b (duplicates) | 🟡 |
| L4 | 9 Human collaboration (reviewers decide) | 23 (actor checks), 27 | 🟡 |
| L4 | 10 Outcome tracking | 20, 25 | 🟡 |
| L5 | 1 Event and state awareness | 29 | 🟡 |
| L5 | 2 Next-best-action recommendations | 30 | 🟡 |
| L5 | 3 Proactive preparation | 30 | 🟡 |
| L5 | 4 Cross-role coordination | 30 (escalation) | 🟡 |
| L5 | 5 Process optimisation | 31 | 🟡 (counts only; insight report in 31) |
| L5 | 6 Bounded automation | 29 (tiers) | 🟡 |
| L5 | 7 Attention management | 29 (quiet hours, throttles, opt-out) | 🟡 |
| L5 | 8 Feedback and learning | 31 (KPIs) | 🟡 |

## 5. Assumptions and decisions waiting on Cenomi

Nothing is blocked: each item has a working assumption implemented in a mock or the policy file.

| Where | Items |
| --- | --- |
| POC assumptions (25 Oct) | `docs/assumptions.md`; handoff doc §4 |
| M0 | Postgres hosting, retention, payload shape (M0 §13) |
| L3 | Q1–Q8 as assumptions (L3 §7) |
| L4 | A1–A10 (L4 §6) |
| Intake channels | D1–D8 ([intake-channels.md](specs/intake-channels.md) §6), including the `staff` source and signed-in tenants skipping verification |
| L5 | B1–B6 (L5 §6). **B6 extends POC assumption 9** (resume link for an abandoned draft sent without approval) |
| Demo feedback | `docs/assumptions.md` "Demo feedback assumptions" (4 Nov); client questions M1–M12 in the [tracker](https://claude.ai/artifact/U4cXzYrjUKofTVjWR4oEHx) section 6 |

## 6. Known issues

| Issue | Resolved in | Status |
| --- | --- | --- |
| Saudi landline rule expects 8 digits after +966; real numbers have 9 | 11c | ✅ |
| `write_fields` lists `mobile`/`landline` twice for `contact_number` | 11c | ✅ |
| `domain/draft_merge.py` unused | 11c | ✅ |
| `docs/eval-notes.md` first entry mentions forced tool choice | 11c | ✅ |
| Document uploads don't trigger an agent turn | 11c | ✅ |
| `OFF` (Office) unit code and `office` in seed data and FAQ | 11c | ✅ |
| Golden rules mention a `submit_inquiry` tool that doesn't exist | 11c | ✅ |
| `confirm_fields` can confirm values the user never saw | 11c | ✅ |
| Documents card has no inputs for VAT ID, National ID, National Address; CR ID not shown | 11c | ✅ |
| §7.1 flow diagrams are embedded at 96 ppi and can't be read; ask Cenomi for the source files | — | ⬜ |
| No way to finish the inquiry when the model is down (L1 baseline) | Day 3 (form mode); hardened in 21 | 🟡 |
| §7.15 notification content and the UX/UI design links aren't available; templates and pages are synthetic | Cenomi input | ⬜ |
| LangGraph warns about deserialising unregistered types from checkpoints. *Resolution (step 13):* register `Source`, `InquiryDraft`, and `DocType` in LangGraph `allowed_msgpack_modules` (or equivalent) with the checkpointer | Sprint 1 PR 1 | ✅ |
| CI runs only `e2e.yml`; no test and lint workflow | Day 1 harness PR (`ci.yml`) | ✅ |
| `scripts/` not covered by `make check-be` (27 ruff findings across `eval_live.py`, `generate_e2e_scripts.py`, `chat_cli.py`; 2 files unformatted) | Sprint 1 PR 1 | ✅ |
| No resend cooldown for OTP or email link | Day 2 backend PR (policy `resend`) | ✅ |
| Status API returns a fixed `under_review` and hard-coded steps | Day 2: stages and owner role, token required; real stages with the lifecycle (Day 4) | 🟡 |
| Doubt detection and capture heuristics are English-only; no Arabic-Indic digits | 21b | ⬜ |
| `EMAIL_LINK_DEMO` defaults to `true` | Before any non-demo deploy | ⬜ |
| `app/agent/e2e_scripts.py` reads scripts from `tests/` | Only matters for a slim image | ⬜ |
| 4 ESLint fast-refresh warnings in `frontend/src/state/chatStore.tsx` | Low priority | ⬜ |
| Live test 14 failed on mobile in CI (WebKit) | PR #13 (read text from the DOM); passed on mobile in the 27 Oct live smoke run | ✅ |
| Manual test 2 Nov — out-of-order intake: documents before the email link → agent said "everything's in" / "last step" with the email unverified; "give me the submit button" got no card | Step 11e: `remaining_steps`, hint, guard rule 7, `documents_complete still_needed=`, prompt + UI | ✅ |
| Manual test 2 Nov — "about 30 sqm, up to 250,000 SAR per year, 3-year lease" dropped: strict int parsing and exact period ids | Backend: natural number and period parsing (this PR) | ✅ |
| Manual test 2 Nov — every wrong code, resend and single-channel tick produced its own agent reply | Backend: quiet card actions (this PR) | ✅ |
| Manual test 2 Nov — "Open verification link (demo)" didn't verify: card clicks are dropped silently while a reply streams (`useChatSession.sendAction` returns when `status === 'streaming'`) | Step 11e: queued card actions + 400 ms typing delay on quiet turns | ✅ |
| Step tabs are strictly linear: Documents shows no tick while the contact is unverified, even with both files uploaded | Step 11e: independent tabs from `checks.remaining` / `next_step` | ✅ |

## 7. Test layers

What each layer proves and when it runs: [`docs/specs/testing-strategy.md`](specs/testing-strategy.md) §2 and §4. A step that adds a layer or a suite updates this table.

| Layer | What it covers | Command | In CI | Status today | Notes |
| --- | --- | --- | --- | --- | --- |
| BE | ruff, `mypy --strict` on `app` and `scripts/`; pytest with markers (default excludes `sandbox`, `live`); coverage on every run | `make check-be`, `make test-be` | Every PR (`ci.yml` `backend`) | 🟡 | Markers, coverage floors and `scripts/` mypy in 11d B1 slice |
| FE | ESLint, `tsc`, Prettier; Vitest; Playwright against the frontend alone (`VITE_MOCK=1`, `?scenario=`) | `make check-fe`, `make test-fe`, `make e2e-fe` | Every PR (`ci.yml` `frontend`; `e2e-fe` locally; `e2e.yml` suite **fe** on demand) | ✅ | `@fe` suites in `e2e/tests/fe/`; fixtures in `frontend/src/mocks/scenarios/*.json` (step 12 export from goldens). Card-screenshot baselines (desktop, Linux) committed 30 Oct from `e2e.yml` suite **fe** with **update_snapshots**, which rewrites them on `ubuntu-latest` and commits to the branch |
| INT | Playwright, real frontend + backend, scripted agent, mocks | `make e2e-int` (`make e2e`) | Every PR, locally (CI on demand: `e2e.yml`, suite `scripted`) | ✅ | `@scripted` suites, desktop and mobile. Taken out of per-PR CI on 27 Oct: installing browsers took most of each run |
| DEMO | Full demo-script walkthrough (Day 5 end-of-day check); desktop only | `make e2e-demo`, `make e2e-demo-headed`, `make e2e-demo-step` | Local rehearsal (not part of `e2e-int`); CI on demand: `e2e.yml` suite **demo** | ✅ | `@demo` suite in `e2e/tests/demo.spec.ts`; same order as [demo-script.md](./demo-script.md) §A3 automation |
| AGENT-DET | Tools, guard, actions, bundles, prompt snapshot, routing, allowlists, scenarios, parity goldens | `make test-agent` (`pytest -m agent`) | Every PR (inside `test-be`) | ✅ | Parity suite in `tests/parity/` (step 12); catalogue adds landline-only and two-malls-named |
| AGENT-LIVE | `eval_live.py` scenario groups, ×3 repeats, invariants I1–I7, score vs baseline | `make eval-live` | `workflow_dispatch` suite `eval`; nightly opt-in | ✅ | `EVAL_REPEATS` / `EVAL_TOLERANCE`, per-turn invariants (`app/agent/invariants.py`), JSON+MD in `backend/eval-results/`; formal baseline recording in step 12 |
| E2E-LIVE | Playwright, real frontend + backend + model; personas and live stories | `make e2e-live` | `workflow_dispatch` suite `live`; nightly opt-in | ✅ | `@live` personas; per-turn invariants in `e2e/support/invariants.ts`; `@flaky` excluded from stable pass rate (`liveSummary` reporter) |

### Flow v2 layers and gate (F5)

Every catalogue scenario on every layer that can see it ([test plan](testing/flow-v2-test-plan.md) §1). Gate rows: [spec](specs/flow-v2-alignment.md) FV19–FV22.

| Layer | What runs | Command | Result |
| --- | --- | --- | --- |
| AGENT-DET | `tests/flow_v2/test_catalogue.py`: S1–S17, CC1–CC3 through the HTTP app with their scripts (`flow-v2-<id>.json`); path rule, `expect`, invariants | `make test-agent` (in `ci.yml`) | ✅ 20/20 on #101 |
| INT | `e2e/tests/flow-v2/catalogue.spec.ts` (S1–S17, CC1–CC3, same scripts and steps as AGENT-DET) and `s18`–`s24` specs, desktop and mobile | `make e2e-int ARGS='--grep @flow-v2'` | ✅ **FV19 met** (16 Nov, #109, run 43887926265): `@scripted` **80 passed**; all 27 flow v2 stories on desktop Chrome and on mobile (iPhone 13, WebKit). The same run is the FV22 regression check: every remaining R1–R5 story is in `@scripted`. Before: full `@scripted` 150 passed, 2 skipped on #101 (runs 43579711101, 43620009941); with the S18 spec **152 passed, 2 skipped** (run 43652080245, F5 demo PR), including the 54 `@flow-v2` (27 × desktop Chrome and mobile WebKit). |
| AGENT-LIVE | `eval_live.py GROUP=flow_v2`: S1–S24, CC1–CC3 (+ S21 E2), ×3 | `make eval-live GROUP=flow_v2` | ✅ **FV21 met.** Day 2 (17 Nov, `main` afe35bc, run 44017661016, `20261117T045149Z`): **28/28**, S20 and S24 2/3, retractions 5. Day 1 (16 Nov, #109, run 43872572884, `20261116T133722Z`): **28/28**, S9 2/3, retractions 8. All groups ×3 the same day: **47/47** (run 43851807068, #108). Before: 28/28 (14 Nov, before #100); full `make eval-live` (all groups, ×3) **67/67** on 14 Nov (`20261114T222345Z`, gpt-5.4-mini, 19 retractions; S20 at 2/3) after the #101 eval fixes. |
| E2E-LIVE | the same specs, `@live`, real model | `make e2e-live ARGS='--grep @flow-v2'` | ✅ **FV20 met** (16 Nov, #109): **44/44** twice (runs 43887921820, 43893000853), no retries: the 19 `e2e_live` scenarios (S1–S5, S9–S13, S15, S16, S18–S24) and CC1–CC3, on desktop Chrome and mobile. S18–S24 were tagged `@live` in #109. The scenario queries add S6, S7, S8 and S14 live (`@qa-live`, #107) |
| DEMO | `e2e/tests/demo.spec.ts` on the v2 order (beats 0–14 of `docs/demo-script.md`; beat 1 is the catalogue's `demo` path) | `make e2e-demo`, `make e2e-demo-stack` | ✅ Actions: `demo` (run 43652078184) and `demo_stack` restart on the Docker stack (run 43652082267). Rehearsal from `/dev` with the live model: Swaroop |

**Only the chart's flows (15 Nov, PR #103).** Every scripted story and live-eval scenario is now a flow on the [scenario page](https://claude.ai/artifact/Kkt57H5ZLgu2mBbG7nZRi6) (S1–S24, CC1–CC3), the demo path, or a conversation check on the v2 order. Removed: 14 Playwright story files that drove the pre-v2 public chat, the live persona specs, the `intake`, `cr_privacy` and `document_extract` eval groups, the "Do you have a CR?" question (`ask_then_sign_in`), per-contact approval, and raising an inquiry from Tenant Central (R4: the `existing_tenant` chat channel, tenant prefill, documents on file, My inquiries, `existing_tenant_policy`, `signed_in_skips_verification`) — code, cards, scripts, goldens. Tenant Central keeps the mock sign-in and a read-only Leasing Opportunities, where the chart's S3 ends (M13). INT is now **80 passed** (run 43680557591, after R4 was removed); `fe` and `demo` green (43679747927, 43680559154). The next full `make eval-live` is the new baseline. Still in the code as policy switches the backend unit tests use: the pre-v2 intake for scripted self-service sessions, the CR lookup on the public page, and the pre-v2 second level (`lead_approval.enabled: false`); the call-centre and Tenant Central chats run the v1 prompt by design.

Coverage (from 11d): `app/domain` **93%** (target floor 95%) · `app/agent` **89%** (floor 85%, enforced) · `app` **92%** (floor 85%, enforced).

