# Send Inquiry Agent — technical spec (source of truth)

Everything Cursor builds must match this file. If a contract here is missing or wrong, update this file in the same change.

> **Flow v2 (13–18 Nov 2026).** [`specs/flow-v2-alignment.md`](specs/flow-v2-alignment.md) changes the intake order, the CR check on the public page, the second level and the status names. Its §7 lists the contract changes by build day (F1–F5); each day's PR folds its row into this file. Until a row lands, this file describes `main`. **F3 (public intake) has landed behind `flow_v2_intake.enabled`: see §16. F4 (call centre and reviewer assistant): see §17.**

## 1. Flow summary

1. User opens the chat from "Send us an inquiry" on the sign-in page. A session is created and the agent greets them.
2. **Gate**: the agent asks for the CR number. `verify_cr` → existing account: point to Sign In, stop. New: prefill company details as `verified` (unconfirmed). The user may skip.
3. **Collect**: brand, unit type, sales category, one mall, space and budget, contact. The agent derives what it can and asks the user to confirm.
4. **Verify**: a one-time link to the email (mocked; a demo button stands in for the click) and, when a mobile was given, an SMS code (mock code from `OTP_MOCK_CODE`). A landline-only applicant is verified by email alone.
5. **Documents**: Company Profile and Brand Profile are required; others optional. Presence, type and size only.
6. **Review**: review card with every field and its source, edit, consent checkbox, Submit.
7. **Submit**: deterministic, from the review card. Returns a reference `GEO-{UNIT}-{6 digits}` and a success card.

## 2. Data model (`backend/app/domain/models.py`)

```python
class Source(str, Enum):
    USER = "user"          # the user stated it, or picked it in a card
    DERIVED = "derived"    # the agent inferred it from conversation
    VERIFIED = "verified"  # returned by verify_cr
    DEFAULT = "default"    # system default

class FieldValue(BaseModel):
    value: Any | None = None
    source: Source | None = None
    confirmed: bool = False      # USER and DEFAULT values are confirmed on write
    evidence: str | None = None  # derived values only: the user's words (≤ 80 chars, L3 §3.9)

class DocumentRef(BaseModel):
    doc_type: DocType
    file_id: str
    file_name: str
    size_bytes: int
    uploaded_at: datetime
    copied_from: str | None = None   # reused from that reference by a follow-on inquiry

class InquiryDraft(BaseModel):
    fields: dict[FieldKey, FieldValue]      # every FieldKey present; empty FieldValue when unknown
    cr_status: Literal["unknown", "new", "existing", "skipped"] = "unknown"
    registered_no_login: bool = False       # M2: registered CR, no login, raised as new (§16)
    documents: dict[DocType, DocumentRef] = {}
    email_verified: bool = False            # one-time link
    mobile_verified: bool = False           # SMS code; only needed when a mobile is given
    email_link_sent_to: str | None = None   # address the live link went to
    otp_sent_to: str | None = None          # mobile the live code went to
    otp_attempts_left: int = 3
    terms_accepted: bool = False
    reference: str | None = None
    verified_at: datetime | None = None     # when the contact became fully verified
    follow_on_of: str | None = None         # the submitted reference this inquiry follows on from
```

### Durable inquiry (`backend/app/store/models.py`, M0 §5)

The **inquiry** is the durable case; a **session handle** (`session_id` in the API) points at the current inquiry. In M0 they start as the same UUID; after `start_follow_on` a new inquiry row is created and the handle is repointed while the submitted row stays `submitted`.

`Inquiry` carries `InquiryDraft`, card bookkeeping (`cards_shown`, `confirm_card_keys`, `card_counter`), workflow `InquiryStatus`, optimistic `version`, `submit_key`, `reference`, and a `session_state` jsonb blob (transcript, cards, turn counters, form mode, and similar). Postgres columns match [m0-modular-core.md §5.3](specs/m0-modular-core.md); `inquiry_events.inquiry_id` is nullable for case-scoped events (step 15).

`InquiryRepository` (`memory` | `postgres`): `create(*, channel=…)`, `get`, `save` (bumps `version`; raises `VersionConflict`), `touch` (only `last_seen_at` / `expires_at`, no version bump), `acquire_turn` / `renew_turn` / `release_turn`, `purge_expired`, `pending_by_email(email)` and `expire_pending(now, ttl)` (flow v2 pending inquiry, §16). `save` settles the status (`store.models.settle_status`): a reference → `submitted`; a verified v2 inquiry without one → `pending` (§16). `SessionStore` adapts the repository; `begin_turn` returns a lease id and `end_turn(session_id, lease_id)` releases it. A failed save after one reload raises `turn_conflict` (409 or SSE `error` with code `turn_conflict`).

**Arabic digits.** Every numeric rule (CR, phone numbers, VAT, National ID, area, rent, the OTP code) runs on `validation.normalise_digits(text)`, which maps Arabic-Indic (`٠–٩`) and Eastern Arabic-Indic (`۰–۹`) digits to ASCII. Contact detection (`contact_infer`), the guard's checks and the tools see normalised text too (L3 §3.10).

### Field keys

| Key | Label | Group | Type | Required | Rule |
| --- | --- | --- | --- | --- | --- |
| `cr_number` | CR number | company | str | no | 10 digits |
| `company_name` | Company name | company | str | yes | 2–120 chars |
| `company_address` | Company address | company | str | yes | 5–250 chars |
| `brand_name_en` | Brand name (EN) | brand | str | yes | 1–80 chars, Latin script |
| `brand_name_ar` | Brand name (AR) | brand | str | yes | 1–80 chars, contains Arabic script |
| `unit_type` | Unit type | brand | enum id | yes | master `unit_types` and a policy `product_lines` entry |
| `sales_category` | Sales category | brand | enum id | yes | master `sales_categories` |
| `malls` | Mall | space | list[mall id] | yes | 1 to policy `max_malls_per_inquiry` (default 1: `one_mall_per_inquiry`; above 1: `too_many_malls`), in master `malls` |
| `area_min` | Area min (sqm) | space | int | no | default 10, source default |
| `area_max` | Area max (sqm) | space | int | no | default 25000, source default; 10 ≤ min ≤ max ≤ 25000 |
| `rent_period` | Rent period | space | enum id | no | master `rent_periods`; required if rent given |
| `rent_min` | Rent min (SAR) | space | int | no | ≥ 0 |
| `rent_max` | Rent max (SAR) | space | int | no | ≥ rent_min |
| `lease_period` | Lease period | space | enum id | no | master `lease_periods` |

**Space values as people write them.** Area and rent accept a whole number written the usual ways — `250,000`, `250k`, `30 sqm`, `about 30`, `up to 250,000 SAR per year` — and keep only the number (`validation._normalised_number`); `30.5` or words still fail. `lease_period` and `rent_period` accept the id, its label or a common phrase (`3 years`, `three years`, `3-year` → `3y`; `per year`, `annual` → `yearly`; `a month` → `monthly`) and store the id (`validation._period_id`); a period not in master data (`4 years`, `weekly`) still fails. A lease may also be a number of years (`3`) or months (`36 months`).

**`area` and `rent` pseudo keys.** `write_fields` (so `update_draft`) also accepts `area` and `rent`, the names of the summary rows, which the model uses too (2 Nov live-eval trace). One value or a range (`30 sqm` → 30–30; `25-35 sqm`; `200-250k`) is split into the min and max fields and each side goes through its own validator. A one-sided rent is the budget cap (`rent_max`) unless it says "from" or "at least" (`rent_min`). "Per year" or "a month" in a rent fills `rent_period` unless the same write sets it. A derived `area` or `rent` is shown on the confirm card as the fields it wrote.
| `first_name` | First name | contact | str | yes | 1–50 chars |
| `last_name` | Last name | contact | str | yes | 1–50 chars |
| `email` | Email | contact | str | yes | valid email |
| `mobile` | Mobile | contact | str | one of | `+9665XXXXXXXX`, or a non-Saudi number in E.164 (`+` + 8–15 digits) from a country the policy allows (`phone_country_not_allowed`) |
| `landline` | Office landline | contact | str | one of | `+966` + 8 or 9 digits, not starting with 5, or a non-Saudi number in E.164 from a country the policy allows |
| `vat_number` | VAT number | documents | str | no | 15 digits, starts and ends with 3 |
| `national_id_number` | National ID / Iqama | documents | str | no | 10 digits starting with 1 or 2 |
| `national_address` | National address | documents | str | no | 5–250 chars |

"Required" for contact means `mobile` or `landline`. The pseudo key `contact_number` is accepted by `update_draft`: it is normalised and written to `mobile` or `landline` by prefix. Saudi numbers are classified by prefix; a non-Saudi number defaults to `mobile` (no numbering-plan library in the POC), so a foreign landline must be written to `landline` explicitly.

Changing `email` clears `email_verified` and `email_link_sent_to`; changing `mobile` clears `mobile_verified`, `otp_sent_to` and resets `otp_attempts_left`.

Display values: enum ids render as labels; `malls` as the mall name; area as `"25 – 35 sqm"`; rent as `"Up to SAR 250,000 / year"` or `"SAR 100,000 – 250,000 / year"`.

### Document types

| `doc_type` | Label | Required |
| --- | --- | --- |
| `company_profile` | Company Profile | yes |
| `brand_profile` | Brand Profile | yes |
| `cr_certificate` | CR certificate | no |
| `vat_certificate` | VAT certificate | no |
| `national_id` | National ID / Iqama | no |
| `national_address` | National Address | no |
| `articles_of_association` | Article of Association | no |

Allowed extensions: `pdf, jpg, jpeg, png, doc, docx, xlsx, zip`. Max size `MAX_UPLOAD_MB` (5). Content is never read.

### `can_submit(draft) -> list[Blocker]` (empty list = can submit)

Blockers, in this order:
1. `cr_existing`: `cr_status == "existing"`.
2. `cr_pending`: `cr_status == "unknown"` (neither verified as new nor skipped).
3. `missing_field:<key>`: each required field without a value (contact counts once as `missing_field:contact`).
4. `unconfirmed_field:<key>`: each required or provided field whose source is derived/verified and `confirmed` is false. Document numbers (the documents group: VAT, national ID, national address) are not counted; the draft summary's `checks.unconfirmed` counts the same way.
5. `email_not_verified`, then `mobile_not_verified` (only when a mobile is given).
6. `missing_document:<doc_type>`: each required document not uploaded.
7. `terms_not_accepted`.

### Phase (`domain/summary.py: compute_phase`)

`existing_account` if cr existing → `submitted` if reference → `gate` if cr unknown → `collecting` if any blocker 3–4 → `verifying` if any blocker 5 → `documents` if blocker 6 → `review`.

### What's left (`domain/rules.py: remaining_steps`)

The phase is a single label; the user can still do things in any order (upload documents before opening the email link, correct a value after the verification card). `remaining_steps(draft)` lists everything still needed before submit, from the blockers, in the usual order: `cr`, `fields` (blockers 3–4), `verify_email`, `verify_mobile`, `documents`, `terms`. Empty once submitted or for an existing account. The agent's hint (`bundles.still_needed_line`), the guard (§5 rule 7), the `documents_complete` note and the draft checks (`remaining`, `next_step`) all read it, so nothing points to Submit while anything but the terms is left.

## 3. Agent tools (`backend/app/agent/tools.py`)

All tools return a short factual string for the LLM. Tools that change state return `Command(update=...)` with a `ToolMessage`, and emit `draft` (and cards) via the stream writer.

| Tool | Args | Behaviour |
| --- | --- | --- |
| `verify_cr` | `cr_number: str` | Validate format; call `CrService.verify`. Existing → `cr_status="existing"`. New → `cr_status="new"`, write `cr_number` (user) and any returned `company_name`/`company_address` as `verified`, unconfirmed; emit a `confirm_fields` card for them. |
| `skip_cr` | — | Only after the user agreed to skip. `cr_status="skipped"`. |
| `get_master_data` | `kind: str, city: str \| None` | Read-only lookup: `unit_types`, `sales_categories`, `cities`, `malls`, `lease_periods`, `rent_periods`. |
| `update_draft` | `fields: list[{key, value, source: "user" \| "derived", evidence?: str}]` | Validate each; write valid ones (user → confirmed, derived → unconfirmed); return per-field errors. Emit a `confirm_fields` card listing newly written derived values. `evidence` (derived only) quotes the user's words the value came from, ≤ 80 chars; it is kept only if the user really wrote it (case and spacing ignored), otherwise the result says `Evidence ignored …`. The LLM can't write `verified`, `default`, `email_verified`, `mobile_verified`, `terms_accepted`, `documents` or `reference`. With policy `flow_v2_intake.category_from_options_only` (on since MS7), a v2 inquiry's `sales_category` is refused with `use_show_category_options`: the user's tap on the option buttons sets it. |
| `confirm_fields` | `keys: list[str]` | Mark those unconfirmed fields confirmed (only after the user agreed and the key was on a confirm card shown before this turn). Skips others with `not_shown`, and with `user_expressed_doubt` when the user doubted that field (English or Arabic, `confirm_policy.py`) or sent only a short message of doubt ("hmm, not sure", «مو متأكد»). Updates the existing confirm card. |
| `get_missing_fields` | — | Returns blockers from `can_submit` in plain words. |
| `show_category_options` | `candidates: list[str], evidence: str` | 18 Nov B1 (§3.2, ADR-N1): the sales category as option buttons. `candidates` are sales category or group ids (`sales_category_groups`) from what the user said they sell; code keeps known category ids, expands group ids, drops unknown ones, removes duplicates and keeps at most `flow_v2_intake.max_choice_options` (4). Emits a `choice` card (`choice-sales_category`) with the labels in the chat's language (`Session.lang`). Writes nothing: the user's tap does (`choose_option`). Results: `Options shown: …`, `no_category_match`, or `category_needs_what_you_sell` when `evidence` is only the brand name. Not offered in staff (assisted) chats. |
| `show_mall_picker` | `city: str` | Emits a `mall_picker` card with that city's malls and the current selection. |
| `send_verification` | `resend: bool = False` | Requires `email` and a contact number. Emails a link via `EmailVerificationService.send_link` unless one already went to the current address; texts a code via `OtpService.send` when a mobile is given and no code went to it yet (`resend` forces both). Emits the `verification` card. |
| `request_documents` | — | Emits the `document_upload` card. |
| `show_review` | — | Only when the only remaining blocker is `terms_not_accepted`; emits the `review` card. Otherwise returns the blockers. |
| `suggest_replies` | `options: list[str]` (1–4, ≤ 60 chars each; 4 since 18 Nov B1, for the four unit types) | Emits a `quick_replies` card for this turn. |
| `search_faq` | `query: str` | Top 2 matches from `faq.json` (keyword score). The agent answers only from these. |
| `get_inquiry_status` | `reference: str` | Only this conversation's own references (the current inquiry and, after a follow-on, the one it follows); a reference alone must not expose an applicant's case, so others point to the tracking link. Calls `StatusService.get` through the gateway. |
| `start_follow_on` | `mall_id: str \| None` | Only after this inquiry was submitted (L3 §3.11). Starts the next inquiry in the same chat (`inquiry_seq` + 1) with `follow_on_of=<reference>`: company, brand, unit type, sales category and contact copied as `verified`, unconfirmed, on one `confirm_fields` card titled "Same details as <reference>"; Company Profile and Brand Profile reused by reference (`copied_from`); the contact stays verified when it was verified within policy `follow_on_reuse_hours`. `mall_id` is saved only when the user named that mall, and never the submitted inquiry's mall. Result starts `follow_on_started from=<ref>`; audit `follow_on_started`. |

There is no submit tool and no verify tool: both happen through UI actions, so the link token, the SMS code and consent never pass through the LLM.

## 4. UI actions (handled in the chat endpoint before the graph runs)

**Quiet actions.** When the card already shows the outcome, no agent turn runs: the endpoint streams the action's `ui_card` and `draft` events, then `done`, and adds no reply and no note to the graph. Quiet: `otp_failed` with attempts left, a manual `resend_email_link` or `resend_otp` (sent or `resend_throttled`), `email_verified` or `mobile_verified` while the other channel is still pending, `document_number_set`, and a `confirm_field` tap while other rows on that card still wait (or on a row already confirmed). Everything else runs the graph as below — including `verification_complete`, the automatic resend after the last wrong code, `documents_complete`, errors and submit.

| Action | Payload | Backend does, then runs the graph with a `[ui_event]` note |
| --- | --- | --- |
| `select_malls` | `{mall_ids: list[str]}` | Validate (1 to `max_malls_per_inquiry` malls); write `malls` as user, confirmed. Note: `malls_selected: <name>` or `malls_invalid <code>` |
| `verify_email` | `{token: str}` | `EmailVerificationService.verify`; valid only for the link sent to the current email. Sets `email_verified`. Note: `email_verified` (+ ` verification_complete` when nothing else is pending, + ` documents_complete` when the required documents are already uploaded) or `email_link_invalid`. The token is never added to messages. |
| `resend_email_link` | `{}` | New link to the current email (the old one stops working), within the resend limits (policy `resend`). Note: `email_link_resent`, `resend_throttled <seconds>` or `service_error email <kind>` |
| `submit_otp` | `{code: str}` | Only for the code sent to the current mobile. `OtpService.verify`; on success `mobile_verified=True`; on failure decrement attempts (0 → auto resend within the resend limits, reset to 3). Note: `mobile_verified` (+ ` verification_complete`, + ` documents_complete` as for `verify_email`), `otp_failed attempts_left=N`, `otp_resent`, `resend_throttled <seconds>`, `service_error otp <kind>` or `otp_not_sent`. The code is never added to messages. |
| `resend_otp` | `{}` | Resend to the mobile within the resend limits, reset attempts. Note: `otp_resent`, `resend_throttled <seconds>`, `service_error otp <kind>` or `otp_send_blocked no_mobile` |
| `edit_field` | `{key, value}` | Validate; write as user, confirmed. Note: `field_edited <key>`. Once the review card is on screen, it is re-sent (same card id, updated in place); so are `confirm_card` and `documents_updated`, and the guard re-sends it after a turn that changed the draft |
| `confirm_field` | `{card_id, key}` | 18 Nov B1 (M27, NG3): a row's value button. Confirms that key only, when it is on that card and still waits for confirmation; re-sends the card. Quiet while other rows on the card still wait; the card's last open row runs the turn with `fields_confirmed <keys>` (every confirmed key on the card), so a card costs one turn. `fields_already_confirmed <key>` (quiet), `confirm_failed`, `confirm_failed stale_card` as for `confirm_card` |
| `choose_option` | `{card_id, key, value}` | 18 Nov B1 (§3.2, ADR-N2): a tap on a `choice` card. The card must be open (this inquiry's, not yet answered) and `value` one of its options, else **409** `choice_not_open` / `option_not_on_card`. Writes the value as `source: user`, confirmed (a derived value that matches becomes the user's), closes the card (`chosen`), re-sends it and the review card. Note: `option_chosen <key>=<value>`, or `option_invalid <key> <code>`. A typed message that is exactly one open option's label (English or Arabic, or the part after "·", case and end punctuation ignored) is handled the same way before the graph: the message goes to the model with the note, and the intent router is skipped |
| `confirm_card` | `{card_id}` | Old sessions only (no card sends it since 18 Nov B1). Confirm all fields on that confirm card. Note: `fields_confirmed <keys>`; `fields_already_confirmed` when everything on the card is already confirmed (the card is re-sent; not a failure); `confirm_failed` for an unknown card; `confirm_failed stale_card` for a card of an earlier inquiry in the chat |
| `accept_and_submit` | `{terms_accepted: true}` | **Submit once:** if a reference exists, re-emit the same `success` card (note `submitted reference=<ref> (repeat)`). Otherwise set `terms_accepted`; run `can_submit`; if clear, `SubmitService.submit` with idempotency key `inq:<session_id>:v<inquiry_seq>` (`v1`, then `v2`… for follow-on inquiries) → set `reference`, send `submission_email` (verified email) and `submission_sms` (verified mobile), emit `success` with the private `tracking_url`. Note: `submitted reference=<ref>`, `submit_blocked <blockers>`, `submit_pending timeout\|unavailable` (nothing lost; Submit again returns the same reference) or `submit_failed rejected\|invalid` |
| `documents_updated` | `{}` or `{doc_type}` | Recompute required documents from the draft. Note: `documents_complete` (+ ` still_needed=<items>` when `remaining_steps` has more than documents and terms, e.g. `still_needed=verify_email`; the `fields` step is spelled out as the missing field keys and `confirm:<key>` for unconfirmed ones, e.g. `still_needed=brand_name_ar`) or `documents_pending <doc_types>`. With `doc_type` (the profile just uploaded; the frontend sends it when the upload's `fields_filled` or `mismatches` is non-empty, demo feedback §3.7), the note starts with `document_fields <doc_type> filled=<keys>` and one `document_mismatch <field>` line per difference (` source=cenomi_record` when the draft value is `verified`, e.g. a signed-in tenant's company from Yardi, R4): field names only, never a value from the document |
| `set_document_number` | `{key, value}` | Validate and write the document number field as user, confirmed. Note: `document_number_set <key>` or `document_number_invalid <key> <code>` |
| `cr_check` | `{cr_number}` | The CR check from a card (form mode): same rules as `verify_cr` (existing account → sign in, or new with the company name and address prefilled on a confirm card). Note: `cr_checked existing\|new`, `cr_invalid <code>`, `cr_already_done` or `service_error cr <kind>` |
| `cr_skip` | `{}` | Skip the CR (form mode). Note: `cr_skipped` or `cr_already_done` |
| `continue_without_login` | `{}` | Flow v2 (§16, M2): "I don't have a login" on the `sign_in_prompt` card, only with policy `registered_cr_without_login: continue`. A registered CR's person raises the inquiry as new: `cr_status="new"`, `registered_no_login=true`, the CR kept, `Session.closed` cleared, audit `inquiry_continued_without_login {channel}`. Re-sends `company_registration` (`continued_no_login`) and `sign_in_prompt` (`continued_without_login: true`). Note: `continued_without_login`, or `no_login_unavailable` (quiet) when the policy is off, the CR isn't registered, or it was already done |
| `accept_terms` | `{terms_accepted: true}` | Flow v2 (§16): the `terms` card's checkbox. Sets `terms_accepted`, audit `terms_accepted`, re-sends the `terms` card (`accepted: true`) and the review card if shown. Note: `terms_accepted` or `terms_not_accepted` |
| `resume_pending` | `{email}` | Flow v2 (§16): "Continue my inquiry". The email never reaches the model or the transcript. A pending inquiry for it gets a `resume_link` email (within the resend limits). **No agent turn:** the reply is always `RESUME_PENDING_REPLY`, found or not; audit `pending_resume_requested {found}` |
| `request_handoff` | `{reason?: "user_asked" \| "model_unavailable"}` | Human handoff (L3 §3.6): `CallCentreService.create_case` with the inquiry, the reason and a summary built from the draft and the last three user messages (no model call); emit the `handoff` card. One open case per inquiry: asking again shows the same case. Needs no model, so form mode uses it. The router's `human_help` intent calls the same handler. Note: `handoff_created <reason>`, `handoff_created <reason> (repeat)`, or `handoff_created <reason> service_error call_centre <kind>` (the card still shows the phone number and hours) |

**Form mode (L3 §3.14).** When the model fails twice in one turn (provider timeout or outage, or an `llm` fault), or always with `FORM_MODE=true`, the session enters form mode (`Session.form_mode`, audit `form_mode_entered`): the turn ends with a fixed bubble ("Our assistant isn't available right now…"), the `form_mode` card and the card for the next step. In form mode a UI action applies its change and emits its cards, then the phase decides the next card — no agent turn runs: CR (`cr_check` / `cr_skip`), details (missing values typed into the form-mode card and saved with `edit_field`; a `confirm-form` card for derived or prefilled values still unconfirmed; a mall picker listing every mall), verification (sent without the model, then the `verification` card), documents, review. Values the tools saved before the failure are kept. The next typed message tries the model again with a `[ui_event] form_mode_resume` note; if it answers, the session leaves form mode (audit `form_mode_left`) and the `form_mode` card is re-sent with `active: false`. A bug in our own code is still an `error` event, never form mode.

Every service call goes through the gateway (`app/gateway/`). A failure becomes one of four kinds, `timeout`, `unavailable`, `rejected` or `invalid`, and reaches the agent as `service_error <service> <kind>` (in a note, or at the start of a tool result) — never as a raw error.

`[ui_event]` notes are appended as a `HumanMessage` whose content starts with `[ui_event]`. They are never shown in the chat UI. The system prompt tells the agent they are system notifications, not the user's words.

### Intent router (`app/agent/router.py`, L3 §3.5)

Before the agent graph runs on a typed message (not a UI action, not while the session is in form mode), `route_message(text, session) -> RouteDecision` chooses an intent:

| Intent | Handling |
| --- | --- |
| `inquiry_intake` | Run the agent graph (default) |
| `inquiry_status` | Run the agent graph (`get_inquiry_status` tool) |
| `human_help` | `request_handoff` with `{reason: "user_asked"}` (handoff card + case), then run the graph with one `HumanMessage`: the user's text plus the `[ui_event] handoff_created …` note |
| `general_inquiry`, `existing_tenant_new_space`, `off_topic` | Short redirect reply from a small prompt with no write tools, streamed as `token` events, then `done` (no graph turn) |

Rules (in order): a `GEO-{STR\|MED\|SPC}-{6 digits}` reference → `inquiry_status`; an explicit request for a person (English or Arabic; not a contact line like "call me on …") → `human_help`; only in phase `gate` and when the inquiry has no `reference` or `follow_on_of`, phrasing about already leasing → `existing_tenant_new_space`. Otherwise, only in phase `gate`, a structured-output classifier (`ROUTER_MODEL`, default `OPENAI_MODEL`) returns `{intent, confidence}`. Below `ROUTER_MIN_CONFIDENCE` (default `0.6`), or when phase is not `gate`, the router defaults to `inquiry_intake` without calling the classifier. In `AGENT_MODE=scripted`, rules apply and redirects use fixed copy (no classifier or redirect model). Classifier and redirect calls use the gateway as service `llm_router` (separate from the agent's `llm` budget). Each decision is recorded as audit type `routing_decision` `{intent, via, confidence?}`.

## 5. Guard node (deterministic)

After the agent's final reply each turn:
1. Recompute `phase`; emit a `draft` event.
2. Attach the card for a phase the user just entered if it hasn't been shown: `documents` → `document_upload`, `review` → `review`. (`verifying` cards come from `send_verification`.) On the upload path (the user said they'll upload the profiles, after CR = no), `document_upload` is attached in `collecting` or `verifying` too: the company and brand fields come from the profiles, so the phase can't reach `documents` before they're uploaded (`_documents_card_due` in `guard.py`). A signed-in tenant's new-brand question (the turn after `basic_info_confirmed`, no brand yet) gets `quick_replies` "I'll type it" / "I'll upload the Brand Profile" when the agent didn't suggest them (`_new_brand_choice_due`); the upload choice then brings `document_upload` the same way.
3. If the reply claims the inquiry was submitted (`claims_submission` in `guard.py`: "has been submitted", "I've sent your inquiry", "your reference is …"; conditional mentions such as "once the inquiry is sent" don't count) while `reference` is None → add a system note and route back to `agent` once. After a follow-on, a reply about the earlier inquiry (it names `follow_on_of`, or `start_follow_on` ran this turn) is allowed.
4. If phase is `existing_account`, ensure the reply points to Sign In.
5. Doubt: when the user doubts a derived or prefilled value ("not sure about the category", «مو متأكد من الفئة»), that field is un-confirmed (values the user typed are left alone). Doubt is attributed to the nearest field named after the doubt phrase, else before it, in the same sentence.
6. When `malls` is empty and the user's message names exactly one seed mall (same mention rules as `filter_mall_ids`), write that mall id as `user` (naming two or more writes nothing, so the agent asks which one) (see `fill_mentioned_malls` in `mall_match.py`). Also runs after `update_draft` when malls were omitted. Mall mention: the full normalised mall name (or optional `aliases` on a mall in master data) must appear as whole words in the user message (`\b` boundaries, optional leading “the”); city or country tokens alone do not match.
7. Not ready to submit (`_premature_submit_note`): after collection, if verification or documents are still open (`remaining_steps`) and the reply sends the user to Submit ("last step", "everything's in", "press Submit", "submit when you're ready", "the review card") without naming what's open (email or link; code or SMS; documents or upload) → add a note with `still_needed_line` and route back to `agent` once. Not in assisted mode.
8. Speaks as the leasing team (rule 9, `third_person_team_note`; 18 Nov B1, N2): a self-service or case reply that says "our leasing team", "the leasing team will" or «فريق التأجير لدينا» goes back once with `third_person_team`. "leasing" alone, or "the leasing team" without "will", is fine. Not in staff chats.

## 6. REST API (`/api`)

Errors: `{"error": {"code": str, "message": str}}` with 4xx/5xx.

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| GET | `/api/health` | — | `{status:"ok"}` |
| POST | `/api/sessions` | — | `{session_id, messages:[{id, role:"assistant", text}], cards:[UiCard], draft:DraftSummary}` (fixed welcome, see design spec) |
| POST | `/api/sessions/resume` | `{token}` (purpose `resume`) | Same shape as `POST /api/sessions` for the same `session_id`: the last 20 messages (`role` `user` or `assistant`), the latest version of each card, the draft. 400 `token_invalid` / `token_expired`; 404 `inquiry_not_found` |
| POST | `/api/verifications/email` | `{token}` (purpose `verify_email`, from the emailed link) | `{status:"verified", session_id, email_masked, resume_token}`. 400 `token_invalid` / `token_expired` / `token_used` / `email_changed`. A link works once; only the latest link works. Honors `X-Test-Scenario` in scripted mode for `complete` tokens (applicant session only) |
| POST | `/api/sessions/{id}/chat` | `ChatRequest` | `text/event-stream` (section 7) |
| POST | `/api/sessions/{id}/documents` | multipart: `doc_type`, `file` | `{document, card: UiCard(document_upload), draft, fields_filled: [key], mismatches: [key]}` · 400 `invalid_extension` / `too_large` / `unknown_doc_type` · 409 `turn_in_progress` only if a chat turn is still running after `UPLOAD_TURN_WAIT_SECONDS` (default 30; the upload and the removal wait for it first). Intake only: a Company or Brand Profile fills empty fields from `DocumentReview.fields` (`source: derived`, unconfirmed, evidence `"<label>: <file name>, uploaded <time>"`; `domain/document_fill.py`), never overwrites a value, and lists the fields it filled on `DocumentRef.filled_fields`. A replaced profile first takes back the values it filled that are unchanged (ADR-R4). `mismatches`: fields this profile disagrees with (`domain/document_checks.py`; never a blocker). Audit `document_fields_filled` / `document_mismatch` `{doc_type, fields}` |
| DELETE | `/api/sessions/{id}/documents/{doc_type}` | — | `{card, draft}`. Intake: a removed profile takes back the values it filled (ADR-R4) |
| GET | `/api/sessions/{id}/draft` | — | `DraftSummary` |
| GET | `/api/master/{kind}` | `?city=` for malls | list of master items |
| GET | `/api/inquiries/{reference}` | `?t=<token>` (purpose `track`, required) | `{reference, status:"under_review", submitted_at, steps:[…], stages:[{key, label, state}] (submitted → first_review → second_review → outcome), current_stage, owner_role (a role, never a person), waiting_on_you:[], last_change}`. A missing, wrong or expired token gets the same 404 `reference_not_found` as an unknown reference |
| GET / DELETE | `/api/dev/outbox?to=` | — | `DEV_TOOLS=true` only: `{messages:[{id, inquiry_id, channel, to, template, kind, subject, body, links, created_at}]}`, newest first; DELETE clears it |
| GET | `/api/dev/audit/{inquiry_id}` | — | `DEV_TOOLS=true` only: `{inquiry_id, events:[{seq, at, type, actor, payload}]}` (redacted) |
| POST | `/api/sessions/{id}/relay` | Optional body `{voice_language: "en" \| "ar"}` (E3/E5; default: the chat's language) | `RELAY_ENABLED=true` only (§18): `{relay_session_id, relay_token, agent_id, expires_at}`. 404 `session_not_found`, 404 `relay_not_available` (a chat the bridge doesn't serve yet), 503 `relay_unavailable`. 10/min per session. The Relay session's speech recognition uses `RELAY_SPEECH_LANGUAGE_EN` / `_AR` (Relay's `speech_language`); 422 another language |
| POST | `/api/review/cases/{id}/assistant/relay` | Header `X-Reviewer-Id` | `RELAY_ENABLED=true` and `REVIEWER_CONSOLE=true` only (§18): the reviewer assistant's Relay session, same shape as above (`agent_id: sia-reviewer`). 401 `unknown_reviewer`, 404 `case_not_found`, 503 `relay_unavailable` |
| POST | `/api/relay/chat` | Headers `X-Relay-Bridge`, `X-Relay-Link`, `X-Relay-Session`, `X-Relay-Turn`; body `{type: "message", text, source: "typed" \| "voice"}` | `RELAY_ENABLED=true` only, for the Relay bridge on the private network (§18): the same SSE stream as `POST /api/sessions/{id}/chat`. 401 `bridge_unauthorized`, 404 `session_not_found`, 400 `actions_not_supported` / `invalid_request`. 30/min per session. A `source: "voice"` message while a mobile code is pending that holds a 4–6 digit group gets a fixed reply asking for the code on the card; nothing reaches the agent or the history (audit `relay_voice_code_withheld`) |
| POST | `/api/inquiries/{reference}/assistant/relay` | Body `{token}` (purpose `track`, the tracking page's token) | `RELAY_ENABLED=true` with `RELAY_API_KEY` and `RELAY_TOOLS_SIGNING_SECRET` only (§18, E4): the tracking page's assistant, a Relay session on the Relay project's `sia-track` agent, started with the project's secret key → `{relay_session_id, relay_token, agent_id, expires_at}`. A missing, wrong or other inquiry's token gets the same 404 `reference_not_found`; 503 `relay_unavailable`. 10/min |
| GET, POST | `/api/relay-tools/tools`, `/api/relay-tools/tools/{name}` (and `GET /api/relay-tools/health`) | Relay's v2 signature (`X-Relay-Timestamp`, `X-Relay-Session`, `X-Relay-User`, `X-Relay-Signature-V2`, HMAC-SHA256 with `RELAY_TOOLS_SIGNING_SECRET`, at most 5 minutes old) | Same condition (§18, E4): the tools service Relay calls for `sia-track`. `GET` lists `get_my_inquiry_status` (no arguments) and `get_help {topic}` (seeded FAQ, five topics), both `read_only`; `POST` runs one for the inquiry named by the signed end user's Relay link (kind `t`). 401 `bad_signature`; 404 unknown tool; 400 a body that isn't a JSON object; `200 {error}` when the link isn't a valid track link |

`ChatRequest`:
```json
{"type": "message", "text": "We run Bean Street, a specialty coffee brand"}
{"type": "action", "action": "select_malls", "payload": {"mall_ids": ["riyadh-mall-a"]}}
```

Test hooks: when `AGENT_MODE=scripted`, `POST /api/sessions`, `POST /api/callcentre/inquiries` and `POST /api/cases/open` accept an `X-Test-Scenario` header naming a script in `backend/tests/e2e_scripts/`; the session then replays that script (intake tools on inquiry sessions, assisted tools on assisted sessions, case tools on case-mode sessions). `POST /api/verifications/email` with a `complete` token also accepts the header and sets `test_scenario` on the **new applicant** session (not the staff session). Unknown or missing headers leave `test_scenario` unset. Reopening a case chat with a different script starts that script from its first step; the same script carries on. It also accepts `X-Mock-Faults` (`service:kind[:count],…`; services `cr`, `email`, `otp`, `notifications`, `submit`, `status`, `storage`, `call_centre`, `llm` (the chat model); kinds `timeout`, `unavailable`, `rejected`) for faults in that session only; a bad spec is 400 `bad_mock_faults`. Both headers are ignored in `openai` mode.

Unknown session → 404 `session_not_found`. Sessions expire after 2 hours idle; a signed link (verification, resume) reaches an idle session again. A connected system that fails surfaces as 503 `<service>_<kind>`. Rate limits: 30 chat requests/min per session, 60/min per IP → 429 `rate_limited`.

## 7. SSE events

Each event is `event: <type>` + `data: <json>`.

| Event | Data | Frontend |
| --- | --- | --- |
| `token` | `{message_id, text}` | Append to the assistant message `message_id` (create it if new) |
| `ui_card` | `UiCard` | Insert after the current assistant message, or replace in place if `card_id` exists. After a follow-on (`inquiry_seq` ≥ 2) card ids carry the inquiry's number (`review~2`, `confirm-1~2`), so the earlier inquiry's cards stay as they were; actions send the id back as received |
| `draft` | `DraftSummary` | Replace draft state; flash and scroll to `changed_keys` |
| `message_remove` | `{message_id}` | Remove the assistant bubble with that id (guard retracted a rejected reply) |
| `done` | `{phase}` | Stop typing indicator, enable composer. Sent only after the session is saved and the turn lease released, so the client's next request (a queued action) never gets 409 `turn_in_progress`. A save conflict's `error` follows it. |
| `error` | `{code, message}` | Show a friendly error bubble with Retry |

At the start of each turn the frontend clears the previous `quick_replies` chips.

### `UiCard`
```json
{"card_id": "confirm-1", "card_type": "confirm_fields", "message_id": "m_12", "payload": {}}
```

| `card_type` | `payload` |
| --- | --- |
| `confirm_fields` | `{title, fields:[{key, label, display, source, confirmed, evidence, value_label}], all_confirmed}` (`evidence`: the user's words a derived value came from, shown as "from: '…'"; else null. `value_label`: the value as its button shows it ("Use Sara Ali"; cut at 48 characters with "…"), null when there is no value; a tap sends `confirm_field`, Change sends `edit_field`. There is no card-level confirm since 18 Nov B1; `all_confirmed` is state only. `title` is "Same details as <reference>" for a follow-on prefill) |
| `choice` | 18 Nov B1 (§3.2): `{key, prompt, options:[{value, label, label_ar}], lang: "en"\|"ar", chosen}`, card id `choice-<key>` (`choice-sales_category`). Labels from master data; `lang` is the chat's language (`Session.lang`, set by code from what the user types, `agent/lang.message_lang`); a tap sends `choose_option {card_id, key, value}`; `chosen` is set once answered |
| `mall_picker` | `{city:{id,label}, malls:[{id,name}], selected:[id], min_select:1, max_select}` (`max_select` = policy `max_malls_per_inquiry`, default 1) |
| `verification` | `{email:{masked, link_sent, verified, resend_available_at}, mobile:{masked, code_sent, verified, attempts_left, code_length:4, resend_available_at} \| null, all_verified}` (`mobile` is null for a landline-only applicant; `resend_available_at` is an ISO time while the resend cooldown or hourly cap applies, else null). The link is never on the card, in any mode (18 Nov B1, N7, ADR-N3): the applicant opens it from their email; tests and demos from the dev outbox |
| `document_upload` | `{docs:[{doc_type,label,required,uploaded,file_name,size_bytes}], numbers:[{key,label,value,editable,error}], required_uploaded, required_total, allowed_extensions (dotted, e.g. `.pdf`), max_mb}` |
| `review` | `{groups:[{title, rows:[{key,label,display,source,confirmed,required}]}], documents:[...], checks:Checks, can_submit, terms_accepted, blockers:[str]}` |
| `success` | `{reference, tracking_url, steps:[{label, detail, state}]}` (`tracking_url` = `<PUBLIC_BASE_URL>/inquiry/status/<reference>?t=<track token>`, the private tracking page) |
| `quick_replies` | `{options:[{label, text, action?: "send" \| "focus_input" \| "resume_pending", placeholder?: string}]}` — default `action` is `send`; `resume_pending` (flow v2, §16): ask for the email in place and post the `resume_pending` action, not a chat message |
| `company_registration` | Flow v2 (§16), card id `company_registration`, updated in place: `{prompt, input_placeholder, verify_label, skip_label, skip_confirm:{prompt, yes_label, no_label}, state: "open"\|"confirm_skip"\|"skipped"\|"not_registered"\|"registered"\|"continued_no_login", cr_masked, error, upload_label, allowed_extensions, certificate_name}`. Verify sends `cr_check {cr_number}`; Skip sends `cr_skip {}`, then `cr_skip {confirmed: true}` from the inline confirm. **M1:** "Upload CR certificate" sends the file to `POST /documents` as `cr_certificate` (the response's card is this card, with `certificate_name`), then `cr_check {source: "certificate"}`. The CR is never in the payload in full (`cr_masked` = `•••••• 1234`) |
| `terms` | Flow v2 (§16), card id `terms`: `{text, privacy_url, accepted}`; the checkbox sends `accept_terms {terms_accepted: true}` |
| `form_mode` | `{active, message, next_step: "existing_account"\|"cr"\|"details"\|"verification"\|"documents"\|"review"\|"submitted", fields:[{key, label, kind: "text"\|"select", master_kind}], can_skip_cr}` (card id `form_mode`; `fields` are the required values still empty, saved with `edit_field`, `contact_number` saved as mobile or landline; `active: false` once the assistant is back) |
| `sign_in_prompt` | `{message, sign_in_url, button_label, no_login_label, continued_without_login}` — `sign_in_url` is `<PUBLIC_BASE_URL>/tenant` (sign in, then Leasing Opportunities). The message depends on why it's shown: an existing CR found by a lookup, or a Yes to "Do you have a CR?". **M2:** `no_login_label` ("I don't have a login", sends `continue_without_login {}`) only with policy `registered_cr_without_login: continue`; once chosen, `continued_without_login: true` and the card shows a line instead of the buttons |
| `handoff` | `{phone, email, hours, short_ref, case_id, reason}` (call-centre details from `CALL_CENTRE_*`; `short_ref` is the reference, or `INQ-XXXXXX` before submit; `case_id` is empty when the case system was down) |

### `DraftSummary`
```json
{
  "phase": "collecting",
  "fields": [{"key": "company_name", "label": "Company name", "group": "company", "display": "Bean Street Trading Co.", "source": "verified", "confirmed": false, "required": true}],
  "documents": [{"doc_type": "company_profile", "label": "Company Profile", "required": true, "uploaded": false, "file_name": null, "size_bytes": null}],
  "checks": {"required_filled": 7, "required_total": 11, "unconfirmed": 2, "email_verified": false, "mobile_verified": false, "contact_verified": false, "required_docs_uploaded": 0, "required_docs_total": 2, "terms_accepted": false, "remaining": ["fields", "verify_email", "verify_mobile", "documents", "terms"], "next_step": "fields"},
  "can_submit": false,
  "changed_keys": ["company_name", "company_address"],
  "follow_on_of": null
}
```
`checks.remaining` is `remaining_steps(draft)` and `checks.next_step` its first item (`null` when nothing is left); the UI uses them for the step tabs and the next-step prompt, so a stage done out of order still shows as done.
`follow_on_of` is the earlier reference on a follow-on inquiry; the chat shows a "New inquiry" divider when it changes.
Groups in order: company, brand, space, contact. Area shows as one row (`area`), rent as one row (`rent`), lease as one row.

## 8. Services (simulated Cenomi, `backend/app/services/`)

Every call goes through the gateway (`app/gateway/`): a timeout per service, four error kinds, fault injection (`MOCK_FAULTS`, `X-Mock-Faults`) and an audit record per call. With `DATA_DIR` set, each simulated system keeps its state across restarts (`<DATA_DIR>/mock_world/`), as a real one would.

| Interface | Simulated behaviour |
| --- | --- |
| `CrService.verify(cr) -> CrResult` | Scenario data `app/data/mock_world/cr_registry.json`: `1010123456` → new, "Bean Street Trading Co.", "King Fahd Road, Al Olaya, Riyadh" · `1010222222` → new, "Fawaz Alhokair Trading Co.", "King Fahd Road, Riyadh" · `1010333333` → new, Arabic company name and address · `1010000000` → existing · `1010999991` → timeout · `1010999992` → unavailable · any other valid number → new, no details |
| `EmailVerificationService.send_link(session, email, context)` / `verify(session, token)` / `verify_link(token)` / `demo_token(session)` (tests and dev only; never on a card) | Issues a signed `verify_email` token (inquiry id, address fingerprint, nonce, expiry) and emails `<PUBLIC_BASE_URL>/inquiry/verify?t=<token>` (template `email_verification_link`). Only the latest link works, once. Logs "Email verification link sent" without the token |
| `OtpService.send(session, mobile, context)` / `verify(session, code)` | Mobile only. Code = `OTP_MOCK_CODE`, delivered to the outbox as an SMS (`sms_otp`); logs "OTP sent" without the code |
| `NotificationService.send(template, to, context, inquiry_id) -> message id` | Renders `app/notifications/templates/<template>.txt` (`kind`, `channel`, `subject`, `string.Template` body) into the outbox. Templates: `email_verification_link`, `sms_otp`, `resume_link`, `submission_email`, `submission_sms`, `call_centre_case` |
| `CallCentreService.create_case(inquiry_id, payload, reason, transcript_summary, short_ref, context) -> (case, created)` / `open_case(inquiry_id)` | Opens a case (`CC-NNNNNN`) a customer-care executive continues in the Tenant Admin Platform (§7.1.1 a2); one open case per inquiry. The mock keeps cases in `mock_world/cases.json` and emails each to `CALL_CENTRE_EMAIL` (template `call_centre_case`), so it shows in the dev inbox |
| `StorageService.save(session, doc_type, upload) -> DocumentRef` | Writes to `UPLOAD_DIR/<session>/<uuid><ext>`; never opens content |
| `DocumentReviewService.review(ref, content) -> DocumentReview` | Demo feedback §3.3; the only place document content is checked (golden rule 5). Called through the gateway (service `document_review`, timeout 15 s) after a Company Profile or Brand Profile upload; the result is stored on `DocumentRef.review` = `{status: done\|pending\|failed, expiry_date, fields: {key: {value, page}}, checked_at}` (typed values only, no document text). A timeout or outage stores `pending` and the upload still succeeds. Audit `document_reviewed {doc_type, status, has_expiry}`. The mock (`MockDocumentReviewService`) answers from the file name: `expired` → 30 days ago, `soon` → in 7 days, otherwise in 365 days; `timeout` / `unavailable` → the matching outage. Fields (day R3): from `mock_world/document_review.json`, keyed by file name (`company_profile_match.pdf`, `company_profile_mismatch.pdf`, `brand_profile_match.pdf`, `company_profile_injection.pdf`); company profile → `company_name`, `company_address`; brand profile → `brand_name_en`, `sales_category` (a master-data id). Any other file gives no fields |
| `SubmitService.submit(draft, master, idempotency_key) -> reference` / `lookup(key)` | `GEO-{unit code}-{6 random digits}`; the same key returns the same reference |
| `StatusService.get(reference)` | Known reference → `under_review`, stage `first_review`, owner role by product line (Regional Sales Manager (Store, Office), Regional Product Line Manager (Media / Specialty); `workflow/labels.py`, flow v2 §3.5); else 404 |
| `ResendLimiter` | Policy `resend`: `cooldown_seconds` between sends on a channel, at most `max_per_hour` per channel per inquiry; the first send is never delayed |
| `AuditLog.record(inquiry_id, type, actor, payload)` | Append-only, numbered, redacted at write (allowlist per event type; never codes, tokens, contact details, file names or message text). Types: `inquiry_created`, `user_message`, `ui_action`, `tool_called` (agent tools and service calls), `field_written`, `field_confirmed`, `guard_verdict`, `card_shown`, `verification_sent`, `verification_result`, `document_added`, `document_removed`, `submit_attempt`, `submit_result`, `notification_sent`, `error`, `handoff_created` (reason, case_id, created, via), `follow_on_started` (from_reference, inquiry_seq, reused_verification), `form_mode_entered` (kind), `form_mode_left`, `document_reviewed` (doc_type, status, has_expiry), `document_fields_filled` (doc_type, fields), `document_mismatch` (doc_type, fields), `identity_revoked` (invitation_id, role; flow v2 §3.6), `flow_step` (node, outcome; flow v2 §3.1). Each model call is a `tool_called` record (layer `service`, name `llm.invoke`). `field_written` keeps `evidence` for derived values (never for personal fields) |

**Sessions** (`app/sessions.py`) keep `inquiry_seq` (1, then 2, 3… after follow-ons), the transcript (`{id, role, text}`) and the latest version of each card, for resume. With `DATA_DIR`, each session is saved after every turn, action, upload and verification and reloaded at start-up; the first turn after a restart gives the model the last 20 messages again, since the graph's checkpointer is in memory.

Unit codes: store `STR`, media `MED`, specialty `SPC`.

## 9. Seed data and policy

### Master data (`backend/app/data/master_data.json`)

Generated by `backend/scripts/generate_master_data.py` (deterministic; `--check` fails if the committed file is stale). Synthetic until Cenomi supplies its own (assumption 6). Shape:

```json
{
  "regions": [{"id": "central", "label": "Central", "label_ar": "المنطقة الوسطى"}, "… western, eastern"],
  "unit_types": [{"id": "store", "label": "Store", "label_ar": "متجر", "code": "STR"}, "… media MED, specialty SPC"],
  "sales_categories": [{"id": "fnb_cafe", "label": "Food & Beverage · Café", "label_ar": "أغذية ومشروبات · مقهى"}, "… 7 in all"],
  "sales_category_groups": [{"id": "fnb", "label": "Food & Beverage", "label_ar": "أغذية ومشروبات", "categories": ["fnb_cafe", "fnb_restaurant"]}, "… retail, beauty, entertainment, services"],
  "cities": [{"id": "riyadh", "label": "Riyadh", "label_ar": "الرياض", "region": "central"}, "… 8 in all"],
  "malls": [
    {"id": "riyadh-mall-a", "name": "Riyadh Mall A", "name_ar": "الرياض مول أ", "city": "riyadh", "region": "central",
     "aliases": ["مول الرياض أ", "الرياض مول ا"]},
    "… 20 in all"
  ],
  "lease_periods": [{"id": "1y", "label": "1 year", "label_ar": "سنة واحدة"}, "…"],
  "rent_periods": [{"id": "monthly", "label": "Monthly", "label_ar": "شهري"}, "…"]
}
```

- **Ids are stable.** Today's ids (the 9 malls in Riyadh, Jeddah and Dammam, 3 cities, 7 categories) never change; new malls are in new cities (Buraidah, Makkah, Madinah, Al Khobar, Jubail).
- **Matching.** Mall matching uses the English name, the Arabic name and every alias.
- **Category groups** (18 Nov B1): a broad answer ("food", "clothes") offers a group's categories as buttons (`MasterData.expand_category_candidates`). Seed groups until Cenomi shares the app's list (G6).
- **Source.** `MasterDataSource` (`app/domain/master.py`): `SeedMasterDataSource` (this file) or `CenomiMasterDataSource` (stub until access; falls back to the seed), chosen by `MASTER_DATA_SOURCE`. Cached with a daily refresh; a failed refresh keeps the last good copy.
- The REST endpoint `GET /api/master/{kind}` keeps its response shape (no Arabic fields) and lists only the policy's product lines.

### Policy (`backend/app/policy/policy.yaml`)

Business rules, validated at start-up into `PolicyConfig` (`app/policy/config.py`); a bad file stops the app with a readable error (`PolicyError`), and so does a product line missing from master data. Read by the validators, `can_submit`, the cards and `verify_cr`; rendered into the prompt as the "Rules in force" block (`prompts.rules_in_force`). Keys:

| Key | Default | Read by |
| --- | --- | --- |
| `product_lines` | `[store, media, specialty]` | Unit type validator, `get_master_data`, `GET /api/master/unit_types` |
| `public_cr_check` | `lookup` (staff channels: a CR given in chat is checked in the registry). Every new self-service inquiry runs the flow v2 intake, whose policy view uses `verify_or_skip` (the Company Registration card, §16); a CR typed in the public chat is replaced with `[CR number removed]` before the transcript, audit and model. The 4 Nov `ask_then_sign_in` question was removed with flow v2 | `verify_cr`, `cr_check`, prompts, bundle hint |
| `first_level_review_role` | `lease_admin` (null: the `review_routing` role does both levels) | Routing (`ReviewQueue.first_role`), the state machine's actor check, effects, console, status |
| `document_approval` | `true`: the first-level reviewer approves or rejects each document; `approved_first` waits for them (demo feedback §3.4) | `workflow/documents.document_blockers`, `legal_events`, brief |
| `document_expiry` | `{expiring_soon_days: 14, doc_types: [company_profile, brand_profile]}` | `workflow/expiry`, `document_approved`, brief |
| `contacts` | `{ask_signatory: true}` (demo feedback §3.5). No per-contact approval (flow v2 V7, M15) | contacts and signatory cards |
| `identity.revoke_on_lead_rejection` | `true`: Reject Lead revokes the first-approval invitation (flow v2 §3.6) | effect `revoke_primary` |
| `max_malls_per_inquiry` | `1` | `validate_malls`, `update_draft`, mall auto-fill, `mall_picker.max_select` |
| `flow_v2_intake` | `{enabled: true, product_lines: [store, office, media, specialty], max_malls: 5, pending_inquiry_ttl_minutes: 120, terms_before_documents: true, examples: {what_you_sell, office_business, basic_info_answer}, max_choice_options: 4, category_from_options_only: true}` (§16; 18 Nov B1 added Media and Specialty (N1, M34), the example answers quoted in Rules in force, the option cap, and the switch that keeps the sales category to the option buttons, on since MS7. Tests written before it run with it off unless marked `category_options`) | Session creation (`cr_question.flow_v2_intake_for`); the v2 policy view (`get_policy()` on a v2 inquiry); pending expiry |
| `phone.allowed_countries` | `any` (or calling codes, e.g. `["971"]`; +966 always allowed) | Phone normalisers, `classify_contact_number` |
| `verification` | `{email: link, mobile: otp}` (the only supported values) | Prompt block |
| `resend` | `{cooldown_seconds: 60, max_per_hour: 5}` | Step 19 |
| `documents.required` / `optional` | Company and Brand Profile required; the rest optional; every type listed once | `can_submit`, `documents_updated`, document card, review, draft checks |
| `duplicate_policy` | `warn` | Chart S15: same CR and at least one mall as an open case (`workflow/duplicates.open_duplicate`; open = submitted to lead approved). `warn`: the guard shows one `duplicate_notice` card and they can still submit; `block`: `accept_and_submit` returns the notice and `submit_blocked duplicate_open_inquiry <reference>`. A skipped CR never matches |
| `registered_cr_without_login` | `continue` | M2 (decided 16 Nov), chart S4: a registered CR's person with no Tenant Central login. `sign_in_only`: as on the chart, sign in only. `continue`: the `sign_in_prompt` card also offers "I don't have a login" (`continue_without_login`); the inquiry goes on as new with `registered_no_login` for the Leasing Admin |
| `follow_on_reuse_hours` | `24` | Step 21b |

`faq.json`: `[{id, question, keywords:[...], answer}]`, 8–10 entries (answers are placeholders marked `[to be confirmed]` where facts are unknown):
process steps · review time · required documents · what a CR number is · what a VAT certificate is · what each unit type means · editing after submit · how to track an inquiry · why we verify the phone/email · what happens to uploaded documents.

## 10. Configuration (`backend/.env`)

| Variable | Default |
| --- | --- |
| `LLM_PROVIDER` | — (`openai` \| `azure`; unset → `azure` if `AZURE_OPENAI_ENDPOINT` is set, else `openai`) |
| `OPENAI_API_KEY` | — (required when `LLM_PROVIDER=openai`) |
| `OPENAI_MODEL` | — (OpenAI chat model with tool calling; alias for deployment name when `LLM_MODEL` unset) |
| `LLM_MODEL` | — (model or Azure deployment name; wins over `OPENAI_MODEL` when both set) |
| `OPENAI_TEMPERATURE` / `LLM_TEMPERATURE` | `0.6` (`LLM_TEMPERATURE` wins; empty = omit temperature, needed for GPT-5) |
| `LLM_REASONING_EFFORT` | — (`minimal` \| `low` \| `medium` \| `high`; reasoning models only) |
| `AZURE_OPENAI_ENDPOINT` | — (required when `LLM_PROVIDER=azure`) |
| `AZURE_OPENAI_API_KEY` | — (required when `LLM_PROVIDER=azure`) |
| `AZURE_OPENAI_API_VERSION` | `2025-04-01-preview` |
| `ROUTER_MODEL` | — (defaults to the LLM model; structured-output intent classifier) |
| `ROUTER_MIN_CONFIDENCE` | `0.6` (below this, or mid-intake, → `inquiry_intake`) |
| `OTP_MOCK_CODE` | `1234` |
| `MAX_UPLOAD_MB` | `5` |
| `UPLOAD_DIR` | `./.uploads` |
| `SESSION_TTL_MINUTES` | `120` |
| `RATE_LIMIT_SESSION` | `30/minute` |
| `RATE_LIMIT_IP` | `60/minute` |
| `CORS_ORIGINS` | `http://localhost:5173` |
| `LOG_LEVEL` | `INFO` |
| `AGENT_MODE` | `openai`; `scripted` runs `ScriptedChatModel` for the Playwright e2e suite (never set in a deployed environment) |
| `POLICY_PATH` | — (the packaged `app/policy/policy.yaml`) |
| `MASTER_DATA_SOURCE` | `seed` (`cenomi` is a stub that falls back to the seed) |
| `INTEGRATIONS` | `mock` (the only tier until Cenomi gives access; `sandbox`/`live` refuse to start) |
| `DEV_TOOLS` | `false`; `true` mounts `/api/dev/outbox` and `/api/dev/audit/{id}` (refused unless `INTEGRATIONS=mock`) |
| `DEMO_SEED` | `false`; with `DEV_TOOLS`, seeds the three demo cases (`app/demo_seed.py`) on start when there is no case, and after `POST /api/dev/reset`. `make demo` sets it. The seeds use their own personas, so nothing reaches the live demo applicant's inbox |
| `MOCK_FAULTS` | empty; `service:kind[:count],…` injects faults into the simulated systems |
| `DATA_DIR` | empty = memory only; a directory = restart-safe JSON snapshots of sessions, the simulated systems' state (outbox, submissions, links, OTP, sends) and the audit log |
| `STATE_BACKEND` | `memory` (`postgres` for docker-compose dev) |
| `DATABASE_URL` | — (required when `STATE_BACKEND=postgres`; SQLAlchemy URL `postgresql+psycopg://…`) |
| `TEST_DATABASE_URL` | — (pytest `@pytest.mark.postgres` only) |
| `TURN_LEASE_SECONDS` | `120` |
| `DRAFT_RETENTION_DAYS` | `30` (`expires_at = last_seen_at + retention`; refreshed on `touch`) |
| `AGENT_HISTORY_MESSAGES` | `40` (model input trimmed at user / `[ui_event]` turn boundaries) |
| `PUBLIC_BASE_URL` | `http://localhost:5173` (links in emails and SMS) |
| `RESUME_TOKEN_SECRET` | `dev-only-change-me` (signs verification, resume and tracking links; set a real secret outside dev) |
| `EMAIL_LINK_TTL_HOURS` / `RESUME_TTL_DAYS` / `TRACK_TTL_DAYS` | `72` / `7` / `365` |
| `REVIEWER_CONSOLE` | `false`; `true` mounts `/api/review/*` (refused unless `INTEGRATIONS=mock`) |
| `YARDI_MAX_ATTEMPTS` | `3` (then the case is flagged for operations) |
| `PUBLIC_API_URL` | `http://localhost:8000` (links that hit the API, e.g. the mock Azure AD accept link) |
| `CASE_TTL_DAYS` | `30` (case links) |
| `FORM_MODE` | `false`; `true` (testing) treats the model as unavailable, so every turn runs in form mode |
| `CALLCENTRE_CONSOLE` | `false`; `true` mounts `/api/callcentre/*` (refused unless `INTEGRATIONS=mock`) |
| `TENANT_PORTAL` | `false`; `true` mounts `/api/tenant/*`, the simulated Tenant Central (refused unless `INTEGRATIONS=mock`) |
| `PROACTIVE_ENABLED` | `false`; `true` runs the proactive tick in the background (L5, §14) |
| `PROACTIVE_TICK_SECONDS` | `60`; how often the background tick runs |
| `RELAY_ENABLED` | `false`; `true` mounts the Relay evaluation endpoints (§18) and needs the four settings below |
| `RELAY_GATEWAY_URL` | — (the Relay gateway on the private network, e.g. `http://relay-gateway:8080`) |
| `RELAY_PROJECT_ID` / `RELAY_AGENT_IDS` | `sia-eval` / `sia-intake,sia-assisted,sia-case,sia-reviewer` (Relay agent ids served, one per chat; must match the bridge's `SIA_BRIDGE_AGENTS`) |
| `RELAY_BRIDGE_TOKEN` / `RELAY_LINK_TOKEN_SECRET` | — (each ≥ 32 characters, from a secret store; never committed). The bridge's credential, and the key that signs Relay links (`security/relay_link.py`) |
| `RELAY_API_KEY` / `RELAY_TOOLS_SIGNING_SECRET` | — (both or neither; from a secret store, never committed). The Relay project's secret key (`rsk_…`) and tools signing secret (≥ 32 characters). Both set (with `RELAY_ENABLED`) turn on the tracking page's Relay assistant (§18, E4) |
| `RELAY_TRACK_AGENT_ID` | `sia-track` (the agent pushed to the Relay project) |
| `RELAY_SPEECH_LANGUAGE_EN` / `RELAY_SPEECH_LANGUAGE_AR` | `en` / `ar-SA` (the speech-recognition language a Relay session starts with when the applicant speaks English or Arabic; §18, E3/E5) |
| `RELAY_GATEWAY_TIMEOUT_SECONDS` | `10` |
| `CALL_CENTRE_PHONE` / `CALL_CENTRE_EMAIL` / `CALL_CENTRE_HOURS` | `+966 11 000 0000` / `leasing-callcentre@example.com` / `Sunday to Thursday, 9 am to 5 pm (Riyadh time)` — placeholders until Cenomi confirms; shown on the `handoff` card; mock cases are emailed to `CALL_CENTRE_EMAIL` |

Frontend: `VITE_API_BASE` (default `http://localhost:8000`), `VITE_MOCK` (`1` = run on fixtures; with `?scenario=<name>` on the inquiry page, replays a named fixture from `frontend/src/mocks/scenarios/*.json`; default / unknown name = interactive `demo` flow), `VITE_E2E` (`1` = capture SSE and mock requests for Playwright; send the `X-Test-Scenario` header when not in mock mode), `VITE_RELAY` (`1` = typed messages go through the Relay gateway, §18; must match `RELAY_ENABLED`), `VITE_RELAY_GATEWAY_URL` (default `http://localhost:8080`), `VITE_RELAY_VOICE` (`1` = a microphone and speaking-language choice in the chat, intake and call centre; needs `VITE_RELAY`; §18 E3/E5), `VITE_RELAY_TRACK` (`1` = "Ask about your inquiry" on the tracking page; §18 E4).

## 11. Changes from the POC plan doc

- Submit and OTP verification moved from agent tools to UI actions, so the OTP code and consent never pass through the LLM.
- Added `show_mall_picker`, `suggest_replies` and the `confirm_card` / `edit_field` actions.
- `DraftSummary.changed_keys` drives the draft panel's highlight and auto-scroll.
- POC assumptions (Oct 2026, requirements §7.1.1): email verified by link and mobile by OTP as separate checks (`send_otp` → `send_verification`, `otp_input` card → `verification`, `otp_verified` → `email_verified` + `mobile_verified`); one mall per inquiry; international phone numbers accepted, OTP to mobile only.

## 12. Commands and CI

Test layers and when each runs: `docs/specs/testing-strategy.md`.

| Command | Runs |
| --- | --- |
| `make check-be` | `ruff check` and `ruff format --check` over `app` and `tests`; `mypy --strict` over `app` |
| `make check-fe` | ESLint, `tsc -b --noEmit`, Prettier `--check` (frontend) |
| `make check` | `check-be`, `check-fe` (`make lint` is an alias) |
| `make test-be` / `make test-fe` / `make test` | pytest / Vitest / both |
| `make test-agent` | `pytest -m agent` (tools, guard, actions, bundles, scenarios; excludes `sandbox` and `live`) |
| `make e2e-fe` | Playwright `@fe` suites, frontend only (`VITE_MOCK=1`, `e2e/playwright.fe.config.ts`) |
| `make e2e-int` | Playwright `@scripted` suites, real frontend + backend, `AGENT_MODE=scripted` (`make e2e` is an alias) |
| `make eval-live` | `scripts/eval_live.py` with the real model; optional `GROUP=` (default all scenarios; ungrouped scenarios are `intake`), `EVAL_REPEATS` (default 3, 2-of-3 pass rule), `EVAL_TOLERANCE` (default 5 percentage points vs baseline in `docs/eval-notes.md`). Writes JSON + Markdown to `backend/eval-results/` (gitignored). |
| `make e2e-live` | Playwright `@live` suites with the real model |
| `make ci` | `check`, `test`, `e2e-fe`, `e2e-int` (Playwright layers run locally before every PR) |
| `make ci-remote` | `check`, `test` (what CI runs on every PR) |
| `make gate` | `ci`, `eval-live`, `e2e-live` |

CI: `.github/workflows/ci.yml` runs `backend` (`check-be`, `test-be`) and `frontend` (`check-fe`, `test-fe`) on every PR and push to `main`. Playwright and live eval run locally (`make e2e-fe`, `make e2e-int`, `make e2e-live`, `make eval-live`), or in CI on demand from `e2e.yml` (`suite: scripted | live | eval`; uploads `backend/eval-results/` for `eval`). Dev-only `GET /api/dev/audit/{inquiry_id}` (with `/api/dev/outbox`) is documented in §10; INT and later steps assert on it via `e2e/support/events.ts`. Nightly live runs need the repository variable `NIGHTLY_LIVE=true` (runs `playwright-live` and `eval-live`). Safety invariants I1–I7: `app/agent/invariants.py` (AGENT-LIVE + pytest), `e2e/support/invariants.ts` (E2E-LIVE when `E2E_LIVE=1`).

## 13. Review lifecycle (L4, Day 4)

Contracts for [L4](specs/l4-outcome-assistance.md) at Day 4 depth. Code: `backend/app/workflow/` (models, machine, service, effects, store, contacts), `app/domain/case_brief.py`, `app/domain/payload.py`, `app/api/review.py`, `app/api/cases.py`, `app/api/case_cards.py`.

**Case** (`workflow/models.py`, one per submitted inquiry, keyed by its reference; JSON snapshots in `<DATA_DIR>/cases/`): `status` (`CaseStatus`: draft, submitting, submitted, first_review, reupload_requested, second_review, lead_approved, approved, sent_to_yardi, rejected, abandoned, redirected), `draft` (the inquiry as submitted; re-uploads replace documents), `review_queue {product_line, region, role, first_role}` (`role`: the final reviewer for the product line; `first_role`: the first-level reviewer, policy `first_level_review_role`, null on cases routed before 5 Nov 2026), `requests [{id, kind: reupload|contacts|sales_data, status: open|fulfilled|withdrawn, doc_types, roles, remarks, requested_by, requested_at, closed_at}]` (`roles`: a contacts request opened by a rejected contact asks only for these), `decisions [{level, outcome, remarks, reason_category, by, at}]` (`outcome`: approved, rejected, or `lead_approved` for "Approve Lead?" = Yes, flow v2 §3.7), `assigned_unit {mall_id, unit_ref, area_sqm, by, at}` (flow v2 §3.7, set by `unit_assigned`), `tenant_contacts [TenantContact]` (`FieldValue` per name, email, mobile, landline; `same_as_primary`; `contact_id`, `approval`, `approval_remarks`, `approved_by`, `added_by`, §13.1), `document_decisions {doc_type: DocumentDecision}` (§13.1), `sales_data`, `document_history`, `onboarding.invitations`, `yardi {company_id, brand_id, lead_ref, sent_at, attempts, needs_operations}`, `events` (applied transitions), `effects_done`, `case_session_id`. Created on submit (audit `case_created`) and routed at once.

**State machine** (`workflow/machine.py`): `transition(case, event, actor=, now=)` is pure and implements every row of M0 §6; it raises `IllegalTransition(code)` with `illegal_transition`, `not_allowed`, `not_in_queue`, `invalid_payload` or `stale_file` (§13.1). Reviewer events need a reviewer whose regions include the queue's region and whose role is the queue's role for that event's review level: `REVIEW_LEVEL[(status, event)]` is `first` for rows from `first_review` and `reupload_requested`, otherwise `final` (demo feedback §3.2), and `ReviewQueue.role_for(level)` names the role. Both roles see the case in their queue. `legal_events(case, actor)` lists what an actor can do now (the console's actions). `workflow/service.apply_event` is the only way a case changes: transition, save, audit `case_transition {event, from_status, to_status, by, outcome, subject?}` (refusals too; `subject` is the document type or contact role of a per-item decision), then effects.

**Routing:** policy `review_routing` maps the unit type to a role (store → `rlm_store`, media → `rplm_media`, specialty → `rplm_specialty`); the region is the mall's region in master data. Policy `first_level_review_role` (`lease_admin`) reviews first in every product line; the reviewer directory has one Lease Admin per region and a manager (`lease_admin-central`, `-western`, `-eastern`, `-manager`).

**Effects** (`workflow/effects.py`, inline, keyed `(case, event seq, effect)`, audit `effect_run`; a failure is audited and never rolls back the transition):

| Event | Effects |
| --- | --- |
| `routed` | `review_assigned` → the first-level reviewers (the Lease Admin of the region): subject "Inquiry for approval: …", link `<PUBLIC_BASE_URL>/review/cases/<ref>?as=<reviewer id>` (with dev tools, `?as=` signs that mock reviewer in; demo feedback F7) |
| `reupload_requested` | `reupload_request` → applicant, with a case link for the request |
| `documents_resubmitted` | `reupload_received` → first-level reviewers |
| `rejected` | `inquiry_rejected` → applicant (remarks, policy `after_rejection`) |
| `approved_first` | Azure AD invite of the primary contact (role `primary_contact`) unless `has_account`; `first_level_approved` (says the first review is done and names the final reviewer, `$final_reviewer`, from the queue; never "qualified", 18 Nov B1 N13); a system `contacts_requested` when policy `auto_request_contacts_after_first_approval` (off since flow v2); `review_assigned` → the final reviewers when another role does the first level |
| `lead_approved` | `lead_approved` → applicant; prefill tenant contacts; a system `contacts_requested` (flow v2 §3.7) |
| `contacts_requested` / `sales_data_requested` | `contacts_request` / `sales_data_request` → applicant, with a case link |
| `contacts_provided` / `sales_data_provided` | `contacts_received` (final reviewers) / `sales_data_received` → reviewers |
| `request_withdrawn` | `request_withdrawn` → applicant |
| `approved` | invite each additional contact without an account (role = contact role); `inquiry_accepted`; `send_lead` to Yardi (`lead:<reference>`; the payload carries `assigned_unit {mall, unit_ref, area_sqm}` or null), each failure a `yardi_failed` event, up to `YARDI_MAX_ATTEMPTS`, then `needs_operations` |

**Applicant actions** (case chats only, §4 table style):

| Action | Payload | Does | Note |
| --- | --- | --- | --- |
| `resubmit_documents` | `{}` | Every requested document re-uploaded after the request → `documents_resubmitted` | `documents_resubmitted`, or `resubmit_blocked <doc_types>` (the re-upload card is re-sent) |
| `submit_contacts` | `{}` | Pressing Send accepts the values on the contacts card (`confirm_contacts`); required roles complete → `contacts_provided` | `contacts_submitted`, or `contacts_blocked <reasons>` |
| `submit_sales_data` | `{}` | A `sales_data` file uploaded after the request → `sales_data_provided` | `sales_data_submitted`, or `sales_data_blocked missing_file` |
| `signatory_answer` | `{is_signatory: bool}` | "Are you the authorised signatory?" (§13.1). Yes: `authorized_signatory` = the verified primary contact (`same_as_primary`); No: a same-as-primary signatory is cleared. Stores `Session.signatory_answer`, audits `signatory_answered {answer}`, returns the answered `signatory_question` card and the refreshed contacts card | `signatory_answer yes` / `signatory_answer no`, or `signatory_answer no_request` / `signatory_answer_invalid` |

Contacts being collected live on the case session (`Session.contacts_draft`); `workflow/contacts.write_contacts(current, entries, primary_draft)` is the deterministic writer for the case agent's `update_contacts` tool (entries `{role, first_name?, last_name?, email?, contact_number?, same_as_primary?, source?}`; `role` is read through `normalize_role`, so the label or the UK spelling (`authorised_signatory`) works, and an unknown role's error lists the valid ones; a successful `update_contacts` re-sends the contacts card, same id, so it always shows what's saved; "that's me" copies the primary contact as `verified`, unconfirmed; Arabic digits normalised). `contacts_blockers` lists `missing_contact:<role>`, `incomplete_contact:<role>`, `unconfirmed_contact:<role>`.

**Case links:** token purpose `case` (subject the reference, `data.r` the request id, `CASE_TTL_DAYS`); links `<PUBLIC_BASE_URL>/inquiry/case?t=…`. `POST /api/cases/open {token}` accepts a `case` or `track` token, reopens the case's chat (`Session.mode = "case"`, `case_id`) or starts one seeded with the submitted inquiry, adds a short assistant message, and returns the `POST /api/sessions` shape with a `case_status` card and the card for each open request. 400 `token_invalid` / `token_expired`; 404 `inquiry_not_found`.

**Cards:**

| `card_type` | `payload` |
| --- | --- |
| `case_status` | `{reference, status, stage: submitted\|first_review\|second_review\|outcome, stage_label, status_headline?, owner_role, last_change, open_requests:[{id, kind, label, remarks, doc_types, requested_at}], outcome: approved\|rejected\|null, outcome_remarks, next_step}` — `status_headline` is set for `approved` and `sent_to_yardi` (see `FINAL_APPROVAL_LABELS` in `services/status.py`) (card id `case_status`) |
| `document_upload` | gains `mode: "intake"\|"reupload"`, `requested_doc_types`, `remarks`; in re-upload mode `docs` lists only the requested types and `uploaded` means uploaded after the request; the button is Resubmit (`resubmit_documents`) |
| `contacts` | `{request_id, remarks, rows:[{role, label, required, first_name, last_name, email, phone, source, confirmed, same_as_primary, approval, approval_remarks}], can_submit, blockers, roles, signatory_answer}` (card id `contacts`). `approval`: Cenomi's decision on the contact as sent (`pending` "Waiting for Cenomi", `approved`, `rejected` with `approval_remarks`), null when not sent or changed since; `roles`: a request opened by a rejection asks only for these; `signatory_answer`: `yes` \| `no` \| null |
| `signatory_question` | `{prompt, yes_label, no_label, answered: yes\|no\|null}` (card id `signatory_question`): shown before the contacts card when a contacts request covering every role opens, until answered (policy `contacts.ask_signatory`); the buttons send `signatory_answer {is_signatory}` |
| `sales_data_upload` | `{request_id, remarks, uploaded, file_name, size_bytes, allowed_extensions, max_mb}`; upload with `doc_type=sales_data` (card id `sales_data`) |
| `reviewer_suggestion` | `{kind, action, payload, text}` — console assistant only; **Use** prefills the matching action form or Yardi re-link pickers (never submits). `kind`: `yardi_company`, `yardi_brand`, `reupload_remarks`, `rejection_remarks`, `contacts_request`, `tenant_reminder`, `sales_data_need`. `action`: `request_reupload`, `reject`, `request_contacts`, `request_sales_data`, `relink_company`, `relink_brand`, or empty for `tenant_reminder`. `payload`: e.g. `{remarks}`, `{company_id}`, `{brand_id}` |

**Reviewer assistant** (`REVIEWER_CONSOLE`, L4 §3.6): third LangGraph from `build_agent_graph` (`app/agent/reviewer_graph.py`, `reviewer_tools.py`, `reviewer_prompt.md`). Thread id `review:{case_id}:{reviewer_id}`. Tools (read-only, no `apply_event`, no case save): `get_case_brief`, `search_yardi_companies`, `list_company_brands`, `draft_reviewer_note`, `assess_forecasted_sales_need` (§17). Each suggestion tool emits a `reviewer_suggestion` card; audit `assistant_suggestion {kind, action}` per card (`used` when the reviewer submits from it, later).

**Documents:** `DocType.sales_data` exists only for case chats (`POST …/documents` with it in an intake chat is 400 `unknown_doc_type`); it isn't in the intake checklist or the policy's document lists. In a case chat, an upload returns the re-upload or sales-data card.

**Reviewer console API** (`REVIEWER_CONSOLE=true`, `INTEGRATIONS=mock`; header `X-Reviewer-Id`, unknown → 401; a case outside the reviewer's queue → 404):

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/review/reviewers` | Reviewers for the mock sign-in `[{id, name, role, regions, manager}]` |
| GET | `/api/review/me` | The signed-in reviewer |
| GET | `/api/review/cases?waiting_on=` | Queue `[{reference, brand, company, mall, product_line, region, status, stage_label, waiting_on, age_days, last_change, open_requests, possible_duplicate, follow_on_of, needs_operations}]` |
| GET | `/api/review/cases/{reference}` | `{brief: CaseBrief, timeline:[{at, actor, type, summary}], legal_actions, approval_blockers, first_approval_blockers, lead_approval_blockers, assigned_unit, inquiry_malls:[{id, label}], rejection_categories, reupload_doc_types}` |
| GET | `/api/review/cases/{reference}/documents/{file_id}` | The file |
| GET | `/api/review/yardi/companies?q=` | Active Yardi companies by the first word of the name `[{id, name}]`: the options for `relink_company` |
| GET | `/api/review/yardi/companies/{company_id}/brands` | `[{id, name, source}]` (`lease` \| `proposal`): the options for `relink_brand`. 404 `company_not_found` |
| POST | `/api/review/cases/{reference}/actions` | `{action, payload}` → the updated detail. Actions: `request_reupload {doc_types, remarks}`, `reject {remarks, reason_category?}`, `approve_first`, `request_contacts {remarks?}`, `request_sales_data {remarks?}`, `withdraw_request {kind}`, `relink_company {company_id}`, `relink_brand {brand_id}`, `remove_contact {role}`, `assign_unit {mall_id, unit_ref, area_sqm?}`, `approve_lead {remarks?}`, `approve`, and (§13.1) `confirm_document_expiry {doc_type, file_id, expiry_date}`, `approve_document {doc_type, file_id, remarks?}`, `reject_document {doc_type, file_id, remarks}`. `request_reupload` with `doc_types: []` asks for the rejected documents. Errors: 400 `unknown_action` / `invalid_payload`, 403 `not_in_queue` / `not_allowed`, 409 `illegal_transition` / `stale_file` |
| POST | `/api/review/cases/{reference}/assistant` | `{text}` → SSE (`token`, `ui_card`, `done`, same as applicant chat). Honors `X-Test-Scenario` in scripted mode (one script step sequence per request, `step_index=0`; reviewer tools only). 401 `unknown_reviewer`; 404 `case_not_found` when the case is not in the reviewer's queue |

**Case brief** (`domain/case_brief.py`, deterministic): applicant, company, brand, product line, mall, region, CR status, every field with source, confirmation and evidence, verification, documents with replaced versions, sales data, contacts, requests, decisions, follow-on, Yardi link, stage ages, and a next-decision checklist from the policy.

**Services:** `ReviewerDirectory` (`data/mock_world/reviewers.json`: a reviewer per role × region, a manager per role, call-centre and guest-service staff), `IdentityService` (`invite(email, role, context)` sends `azure_ad_invitation` with an accept link `<PUBLIC_API_URL>/api/dev/identity/accept/{id}`; `has_account`; `status`; `accept` (refused for a revoked invitation); `revoke(invitation_id)` (flow v2 §3.6: marks `Invitation.revoked_at` and removes the account only if this invitation created it); seeded accounts in `data/mock_world/identity.json`), `YardiService` (`search_companies` by the first word, active only; `brands_for_company`; `company_by_cr(cr_number)` → the active company registered under that CR, or `None` (demo feedback §3.8; companies carry `cr_number` and `address`, linked to `tenants.json`); `send_lead(payload, idempotency_key)` → `YL-NNNNNN`; `data/mock_world/yardi.json`). Gateway services `identity`, `yardi`.

**Status page:** `GET /api/inquiries/{reference}?t=` follows the case: `status` is `under_review`, `approved`, `sent_to_yardi` or `rejected`; `summary` is applicant-facing copy (including `FINAL_APPROVAL_LABELS` when approved or sent to Yardi); stages Inquiry submitted → With the Leasing Admin → Tenant Qualified → Outcome (chart names, flow v2 §3.5); once decided, the Outcome stage is `done` and labelled "Outcome — Approved" (approved, sent to Yardi), "Outcome — Tenant Not Qualified" (first-level rejection) or "Outcome — Lead Rejected" (final-level rejection) (`status_stages`, `InquiryStatus.rejection_label`); `owner_role` from the queue; `waiting_on_you` lists open requests ("Re-upload documents", "Add company contacts", "Upload forecasted sales data").

**Chart names** (flow v2 §3.5, day F1): `app/workflow/labels.py` is the one place for display names. `status_label(case)` (console `stage_label`, case brief, tenant portal, reviewer assistant): Submitted, With the Leasing Admin, With the Leasing Admin — waiting for re-upload, Tenant Qualified, Approved — sending to Yardi, Approved and sent to Yardi, and for `rejected` "Tenant Not Qualified" (first level) or "Lead Rejected" (final level). `ROLE_LABELS`: `lease_admin` Leasing Admin, `rlm_store` Regional Sales Manager, `rplm_*` Regional Product Line Manager (Media / Specialty). Ids don't change (ADR-V3). "Forecasted Sales Data" replaces "estimated sales data" in templates, cards, console and the case brief; `inquiry_rejected` carries `Outcome: <label>`; `first_level_approved` says "Tenant Qualified".

**Reject Lead revokes** (flow v2 §3.6, V9): effect `revoke_primary` on a final-level `rejected` (policy `identity.revoke_on_lead_rejection`, default true) revokes the case's `primary_contact` invitation through the gateway (`identity.revoke`) and records audit `identity_revoked {invitation_id, role}`. An email that already had an account was never invited (`_invite`), so it's never revoked (A1).

**Second level, flow v2** (spec flow-v2-alignment §3.7, day F2; policy `lead_approval {enabled: true, require_unit_assigned: true}`): at `second_review` ("Tenant Qualified") the final reviewer (Regional Sales Manager / Regional Product Line Manager) can `unit_assigned {mall_id (one of the inquiry's malls), unit_ref, area_sqm? > 0}` (assigning again replaces it), `sales_data_requested`, `rejected` (Reject Lead, with revoke) and `lead_approved` ("Approve Lead?" = Yes, a second-level decision with outcome `lead_approved`). `lead_approval_blockers(case)`: `unit_not_assigned` (policy `require_unit_assigned`), `sales_data_pending`, `open_request:<kind>`; `legal_events` hides `lead_approved` while any apply. `lead_approved` → status `lead_approved` ("Lead Approved"; status page stage `second_review` with "Add company contacts" in `waiting_on_you`), where the rows are `contacts_requested`, `contacts_provided` (user), `request_withdrawn`, `company_relinked`, `brand_relinked` and `approved` (the final "Approve Lead", blocked by `missing_contact:<role>` and `open_request:<kind>`); there is no `rejected` row after Yes (M26). Contacts aren't approved one by one (V7, M15). The old second-level rows at `second_review` (`approved`, `contacts_*`, `contact_*`) apply only to a case that already had a contacts request when flow v2 shipped, or with `lead_approval.enabled: false` (`_row_enabled`). Console test ids: `action-assign_unit`, `assign-unit-mall|ref|area|submit`, `assigned-unit`, `action-approve_lead`, `approve-lead-yes`, `approve-lead-no` (focuses the Reject box), `lead-approval-blockers`, `approve-lead-final`. Proactive: a contacts request open in `lead_approved` raises no `stalled_review`/`escalation` (the tenant owes the step); applicant reminders cover sales data and contacts as before. Case agent: `get_case_status` adds "Still needed before the final Approve Lead: …" in `lead_approved`.

**Chart steps** (flow v2 §3.1, ADR-V2): `workflow/flow.py` `FlowNode` (the chart ids) and `record_flow_step` write audit `flow_step {node, outcome?}`; `apply_event` records the steps each transition reaches (`transition_steps`), the submit action records `complete1`, `ref1` on the reference, and effects record `az1`/`reg_link1` (primary invite), `az3`/`reg_link2` (contacts invites, once) and `az2` (revoke). Dev only: `GET /api/dev/flow/{reference|session_id}` → `{inquiry_id, reference, status, path:[node], steps:[{seq, at, node, outcome, actor}]}` (404 `flow_not_found`); `POST /api/dev/flow/seed {stage: submitted|qualified|lead_approved, unit_type?, malls?, cr_number?}` (`cr_number`: 10 digits, the seeded inquiry's CR, S15) → `{reference, case_id, status, applicant_email, first_reviewer, final_reviewer}` by applying the real events (409 `seed_failed`).

**Policy:** `review_routing`, `second_level_contacts {required, optional}`, `rejection_categories`, `after_rejection`, `require_contacts_before_approval`, `auto_request_contacts_after_first_approval`, `document_approval`, `document_expiry`, `contacts`, `lead_approval`.

### 13.1 Per-document and per-contact approval (demo feedback §3.4, §3.5; day R2)

**Profile checks** (demo feedback §3.7, D12): `CaseBrief.document_checks = [{field, label, typed, document_value, doc_type, doc_label}]`, computed from the case's draft (`domain/document_checks.document_mismatches`) rather than stored, so a value the applicant later corrects stops being flagged: a typed or chat-derived value that an uploaded profile disagrees with (case, spacing and punctuation ignored, Arabic normalised, categories by master-data id). The text brief lists them under "Profile checks"; at first review the checklist adds "The documents differ from what was typed: <labels>." (the profiles, and since M1 the CR certificate's `cr_number` against the inquiry's CR). Never a blocker.

**Document decisions** (`workflow/models.DocumentDecision`, `workflow/documents.py`): `Case.document_decisions[doc_type] = {doc_type, file_id, status: pending|approved|rejected, remarks, review_status, expiry_extracted, expiry_confirmed, expiry_confirmed_by, by, at}`, one per intake document, created at submit from the upload's `DocumentRef.review`. A decision names the upload it was made on: when the case's document is replaced (`documents_resubmitted`), the decision for that type starts again as pending with the new file and review result. `current_decisions(case)` fills in any that are missing (cases saved before 5 Nov 2026).

**Expiry** (`workflow/expiry.expiry_status(decision, today)`, pure): the date in force is `expiry_confirmed`, else `expiry_extracted`. `expired` before today; `expiring_soon` less than `document_expiry.expiring_soon_days` away; otherwise `valid`, or `unknown` with no date. Today comes from the app clock. Only the types in `document_expiry.doc_types` carry an expiry.

**First-level events** (state `first_review`, also `reupload_requested`; the first-level reviewer). Each names the `file_id`: one that isn't the current upload is refused with `stale_file` (409); a document whose re-upload is awaited, or that's already decided, with `invalid_payload`.

| Event | Payload | Guard |
| --- | --- | --- |
| `document_expiry_confirmed` | `doc_type, file_id, expiry_date` (ISO date) | A past date on an approved document sends it back to pending |
| `document_approved` | `doc_type, file_id, remarks?` | Pending; not `expired`; an `unknown` expiry is confirmed first |
| `document_rejected` | `doc_type, file_id, remarks` (required) | Pending |

`reupload_requested` with no `doc_types` asks for the rejected documents, with `"<label>: <remarks>"` lines as the request's remarks unless others are given. With `doc_types` and no remarks, the request takes those lines from the ticked documents when every one was rejected with remarks; otherwise remarks are required. `approved_first` is refused while `first_approval_blockers(case)` isn't empty: `document_pending:<type>` (a required document not approved), `document_rejected:<type>`, `expiry_unconfirmed:<type>`. Nothing changes a decision on its own (ADR-R6): an expired document stays pending until the reviewer rejects it.

**Contact ids.** `TenantContact.contact_id` is set by the state machine: an unchanged contact keeps its id, a new or changed one gets a new id. Contacts aren't approved one by one (flow v2 V7, M15): the final reviewer sees them inside "Approve Lead". `approval`, `approval_remarks` and `approved_by` stay on `TenantContact` only so cases saved before flow v2 load; nothing sets or reads them, and the brief and the contacts card don't send them.

**Signatory question.** `Session.signatory_answer` (`yes` | `no` | null) is persisted with the session and passed to the agent state as `signatory_answer`. `workflow/contacts.apply_signatory_answer(contacts, primary, is_signatory)` is shared by the `signatory_answer` action and the case agent's tool; `actions.signatory_answer_result(session, runtime, is_signatory)` returns the cards.

**Brief.**
- `BriefDocument` gains `approval, approval_remarks, decided_by, decided_at, expiry_tracked, expiry, expiry_extracted, expiry_confirmed, expiry_status, review_status, suggested_reject_remarks`. The last is set for an expired pending document: "This document expired on {date}. Please upload a current one."
- `BriefContact` gains `contact_id, approval, approval_remarks, approved_by, added_by`.
- The checklist lists "Approve or reject: …", "Rejected: … Request a re-upload.", "Confirm the expiry date: …" and "… waiting for the Lease Admin's approval."

**Console.**
- Document rows (`doc-row-<type>`): viewer link, expiry chip (`doc-expiry-status-<type>`), date input (`doc-expiry-<type>`, **Save date**), approval chip (`doc-approval-<type>`), **Approve** (`doc-approve-<type>`, disabled when expired or unknown) and **Reject** (`doc-reject-<type>`, remarks required, prefilled for an expired document).
- Contact rows (`contact-row-<role>`): approval chip (`contact-approval-<role>`), **Approve** (`contact-approve-<role>`) and **Reject** (`contact-reject-<role>`, remarks required).
- The buttons show only for the role whose actions they are; the final reviewer sees the chips.
- **Approve first level** is disabled, with the `first-approval-blockers` list, until the documents are decided. **Request re-upload** with nothing ticked asks for the rejected documents. Ticking only rejected documents also enables it with no remarks typed (`reupload-ticked-rejected-hint` names the rejection remarks that will be sent).

## 14. Proactive work and demo operability (L5 core, Day 5)

**Clock** (`app/clock.py`). `clock.now()` stamps every business record: case transitions and requests, document uploads, invitations, audit events, outbox messages, queue and brief ages. With `DEV_TOOLS=true` it's a `SimulatedClock` (real time plus an offset that only moves forward); otherwise `SystemClock`. Session idle timeouts, rate limits and signed-link expiry stay on real time. The offset isn't persisted; a restart or a reset puts it back to 0.

**Triggers** (`app/proactive/engine.py`, thresholds in `policy.proactive`). `tick()` evaluates every case; each firing is an `AttentionItem` keyed `(case, trigger, period)`, so a repeated tick or a restart doesn't fire twice:

| Trigger | Condition | Action | Tier |
| --- | --- | --- | --- |
| `stalled_review` | `first_review` or `second_review` for `review_stall_hours` (48) since entering the stage | Item for the queue; `review_stalled` email to the queue's reviewers (not managers) | 0 |
| `escalation` | Same stage for `review_escalate_hours` (96) | Item for the role's managers; `review_escalated` email to them | 0 |
| `applicant_reminder` | A request (re-upload, contacts, sales data) open for `tenant_reminder_hours` (72) | Item with a drafted reminder (`text`: what's missing and the reviewer's note); waits for approval | 2 (1 when `reminder_pre_approved`) |

The period is one stay in a stage (the stage plus its start time) or one request. A tick also sends held reminders whose time has come, and marks open items `dismissed` with reason `resolved` when their condition passed (the case moved on, the request was answered or withdrawn). No proactive path calls `transition()` or saves a case.

**Notification policy** (`app/proactive/notification_policy.py`, `NotificationPolicy.check`): tier 0 sends at any hour; tier 2 waits for approval; an approved or tier-1 applicant message is held during quiet hours (`22:00–08:00 Asia/Riyadh`, `policy.proactive.quiet_hours`) until the window closes, and throttled to one proactive message per case per `tenant_proactive_min_hours` (48). Each decision is audited as `proactive_decision {item_id, trigger, decision, reason, by}` (`sent`, `awaiting_approval`, `held_quiet_hours`, `throttled`, `dismissed`, `resolved`); each firing as `proactive_raised {item_id, trigger, tier, stage, hours}`.

**Templates:** `review_stalled`, `review_escalated` (information, staff), `applicant_reminder` (action required; `$message` is the approved text, `$case_url` opens the case scoped to the request).

**Needs attention API** (review router, `X-Reviewer-Id`):

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/review/attention` | `{items: [AttentionOut], counts: {open, raised, sent, dismissed: {reason: n}}, dismiss_reasons}`. Items are those still actionable (`open`, `awaiting_approval`, `held`) for the reviewer's queues, plus escalations for managers of that role; escalations first, then by age against the threshold |
| POST | `/api/review/attention/{id}/approve` | `{text?}` (edited reminder, 1–1000 chars) → the item, `sent` or `held` (with `send_after`). 409 `not_awaiting_approval` / `request_closed`, 400 `invalid_text` |
| POST | `/api/review/attention/{id}/dismiss` | `{reason}` from `policy.proactive.dismiss_reasons` → the item. 400 `invalid_reason`, 409 `already_closed` |

`AttentionOut`: `{id, trigger, label, recommended, reference, brand, mall, stage_label, status, audience (queue | manager), tier, age_hours, threshold_hours, request_kind, request_label, text, raised_at, send_after, sent_at, dismissed_reason}`. An item outside the reviewer's queues → 404 `item_not_found`.

**Dev tools** (`DEV_TOOLS=true`):

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/dev/clock` | `{now, offset_hours, simulated, timezone}` |
| POST | `/api/dev/clock/advance` | `{hours}` (0 < h ≤ 720) → moves the clock, runs a tick → `{clock, raised, sent, resolved}` |
| POST | `/api/dev/clock/to-morning` | Moves to the end of the next quiet-hours window, runs a tick |
| GET | `/api/dev/confirm-plan/{session_id}?section=unit_and_category\|basic_info\|property_details` | `{card_ids, say_yes}`: the confirm cards still showing an unconfirmed value of the section (newest first), or `say_yes` when no card covers it. The test runners' "confirm this section" step (AGENT-DET and Playwright follow the same plan; flow v2 test plan §4, §6). 404 `not_found` |
| POST | `/api/dev/proactive/tick` | Runs a tick now |
| POST | `/api/dev/reset` | Deletes sessions, cases, audit, outbox, invitations, Yardi leads, attention items (every folder under `DATA_DIR` the app writes) and uploads; resets the clock; rebuilds services and graphs → `{reset: true}`; with `DEMO_SEED=true`, seeds the three demo cases again |
| GET | `/api/dev/demo-cases` | Day R5: the seeded cases `[{key, title, reference, status, first_reviewer, final_reviewer}]` (A first review: expired Company Profile with a profile mismatch, Brand Profile expiring soon; B second review: signatory Yes, billing contact pending; C sent to Yardi). Empty when `DEMO_SEED` is off. `/dev` lists them with "as Lease Admin" / "as RLM" links |

With `PROACTIVE_ENABLED=true` a background task runs `tick()` every `PROACTIVE_TICK_SECONDS`. Moving the clock always runs a tick.

**Frontend:** `/dev` (with `VITE_DEV_TOOLS=1`): one link per persona (applicant chat, dev inbox, each reviewer queue via `/review?as=<reviewer id>`, Needs attention), **Reset demo**, and the clock (+24 h, +48 h, to morning). `/review/attention`: the Needs attention view (approve, edit and dismiss reminders; dismiss flags with a reason; open the case); the queue page shows its count as a badge.

**Policy:** `proactive {review_stall_hours, review_escalate_hours, tenant_reminder_hours, tenant_proactive_min_hours, reminder_pre_approved, quiet_hours {start, end, timezone}, dismiss_reasons}`.

## 15. Intake channels (Day 5)

Spec: `docs/specs/intake-channels.md`. Every channel ends in the same draft, rules, submit and lifecycle.

**Who entered a value.** `Source.staff`: typed by a call-centre executive or the Guest Service desk for the applicant. Like `derived` and `verified` it is unconfirmed until the applicant confirms it (`NEEDS_CONFIRMATION = {derived, verified, staff}`), and `can_submit` blocks on it. In assisted mode every `user` write in a turn (tool, guard capture, card edit) is restamped `staff` (`agent/channels.restamp_staff`).

**Channel on the session and the case.** `Session.channel` and `Case.channel`: `self_service | assisted` (`existing_tenant` is still read from cases saved before flow v2 and labelled in the console; nothing new uses it); `created_by` (staff id, or null for the applicant); `tenant_id` (saved cases only). The case brief, the queue (`QueueItem.channel`) and the console show it. When `channel` is `assisted`, `CaseBrief.staff_role` and `QueueItem.staff_role` are the staff member's role (`customer_care` | `guest_service`) so the console can distinguish the call centre from Guest Service. `Session.staff_id` is set while staff drive the chat (assisted mode).

**Tenant Central, simulated.** `TenantDirectory` (`data/mock_world/tenants.json`: `T-1001` Oasis Coffee Company, CR `1010000000`; `T-1002` Al Noor Retail Group, CR `1010444444`) and `OpportunityCatalogue` (`opportunities.json`). Tenant Central is where a registered company lands after "Customer already registered. Please login" (chart S3, M13): a mock sign-in and a read-only Leasing Opportunities page. Raising an inquiry from Tenant Central (R4), the tenant prefill (`prefill_from_tenant`, `prefill_for_new_brand`), documents on file and My inquiries were removed with flow v2: they aren't on the client-approved chart. The assisted contact check (§17) still looks the tenant up by CR.

**Cards:**

| `card_type` | Payload | Action |
| --- | --- | --- |
| `basic_info_review` | `{title, started_by, rows: [{key, label, display, source, confirmed, required}], missing, can_proceed, proceeded}` | Edit per field = `edit_field`; **Proceed** = `proceed_basic_info` (confirms every derived, verified or staff basic-info value in one step; audit `field_confirmed via=basic_info_review`). |
| `send_link` | `{email_masked, can_send, missing, sent_to_masked}` | **Send application link** = `send_application_link` |
| `contact_check` | `{prompt, company_name, input_placeholder, check_label, state: open \| existing \| new, email_masked, error}` | **Check contact** = `contact_check {email}` (§17) |
| `inform_tenant` | `{title, say, email_masked, sign_in_label, offer_sign_in_link, sent, error}` | **Email sign-in link** = `send_sign_in_link {}` (§17) |
| `sign_in_prompt` | `{message, sign_in_url, button_label}` | A link to `/tenant` |
| `duplicate_notice` | `{reference, malls, policy: warn \| block, message}` | None. Chart S15: card id `duplicate-<reference>`, shown once from code; the model's turn context says it was shown, so the reply doesn't repeat it |

**Assisted mode** (call centre and Guest Service, `CALLCENTRE_CONSOLE=true`):

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/callcentre/staff` | Staff for the mock sign-in `[{id, name, role, role_label}]` (roles `customer_care`, `guest_service`) |
| POST | `/api/callcentre/inquiries` | Header `X-Staff-Id`. A new inquiry, `channel: assisted`, `created_by` and `staff_id` = the staff id → `CreateSessionResponse`. Honors `X-Test-Scenario` in scripted mode |
| GET | `/api/callcentre/handoffs` | Open handoff cases `[{case_id, inquiry_id, short_ref, reason, reason_label, summary, created_at}]` |
| POST | `/api/callcentre/handoffs/{case_id}/open` | The same inquiry, now driven by the staff member (`staff_id` set), with a summary message → resume payload |

Unknown or non-staff `X-Staff-Id` → 401 `unknown_staff`. In assisted mode the chat uses `app.state.assisted_graph`: the intake tools minus `send_verification`, `request_documents`, `show_review` and `start_follow_on`, plus `show_application_link` (shows the `send_link` card; it never sends). The router is skipped. The guard doesn't require `send_verification` or the sign-in wording. `verify_cr` on an existing CR shows the `contact_check` card; nothing is prefilled from the tenant record (§17).

**Application link.** `send_application_link` (staff only; needs the CR checked or skipped and every required basic-info field) emails `complete_application` with `<PUBLIC_BASE_URL>/inquiry/verify?t=<complete token>` (valid `EMAIL_LINK_TTL_HOURS`). The staff session keeps the token's nonce (`complete_nonce`): a resend makes the old link stop working, and the link is single use. Audit `application_link_sent {by, resend}`. `POST /api/verifications/email` accepts a `complete` token:
- checks the nonce (400 `token_used`) and that the email is still the one it was sent to (400 `email_changed`);
- creates a new chat session for the applicant (same draft with `email_verified: true`, same `channel`, `created_by` and `tenant_id`, uploads copied over) starting with a greeting and the `basic_info_review` card;
- marks the staff session `closed: "handed_to_applicant"`;
- returns `{session_id, resume_token}` as for the email link.
Then the self-service flow continues: mobile OTP, documents, review, submit.

**Tenant Central** (`TENANT_PORTAL=true`, header `X-Tenant-Id`; unknown → 401 `unknown_tenant`):

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/tenant/tenants` | For the mock sign-in `[{id, company_name, contact_name, brands: [{id, name}]}]` |
| GET | `/api/tenant/me` | The signed-in tenant |
| GET | `/api/tenant/opportunities?city=&unit_type=` | `[{id, mall_id, mall, city_id, city, unit_type, unit_type_label, unit_ref, area_min, area_max}]` |

There is no route to raise an inquiry or list My inquiries.

**Public page with an existing CR.** `verify_cr` (and `cr_check`) on a CR with a Tenant Central account shows `sign_in_prompt` (button to `/tenant`) and audits `inquiry_redirected`; no inquiry is made (chart S3, M13, M18). The router's `existing_tenant_new_space` intent gives the same sign-in answer. There is no policy switch for this.

**Audit:** `application_link_sent`, `inquiry_redirected`, `inquiry_continued_without_login {channel}` (M2) (`tenant_prefill` is only in audit logs saved before flow v2). **Templates:** `complete_application`. **Token purpose:** `complete`.

**Frontend (this PR):**
- `/tenant`: mock sign-in;
- `/tenant/opportunities`: Leasing Opportunities with filters, read-only;
- `/dev`: links to the call centre, Guest Service and each tenant;
- the console: channel labels.
The chat cards above, the `/callcentre` page and the assisted prompt are Day 5 part B.

## 16. Flow v2 public intake (day F3)

[`specs/flow-v2-alignment.md`](specs/flow-v2-alignment.md) §3.2–§3.3, FV9–FV15, ADR-V4. Behind policy `flow_v2_intake.enabled` (off on `main` until the F3 Cursor PR flips it with the prompt and cards).

**Which inquiries.** `InquiryDraft.intake_flow: "v1" | "v2"` is set when the session is created and never changes: `v2` for a new self-service inquiry when the switch is on, or for a scripted scenario named `flow-v2-s…` (except S18–S24, which run after submit) or `flow-v2-demo` (the demo script's intake, `demo` in `docs/flow-v2/scenarios.json`), or `flow-v2-nv…` (the 18 Nov demo stories NV01…). Staff, call-centre and tenant-portal channels stay `v1`. The session store binds the inquiry's flow for the request (`policy.config.bind_intake_flow`), and `get_policy()` then returns the **v2 view**: `product_lines`, `max_malls_per_inquiry` from `flow_v2_intake`, and `public_cr_check: verify_or_skip`. Everything else is the shipped policy.

**Master data and routing.** Unit type `office` (`OFF`, «مكتب»); `review_routing.office: rlm_store` (Regional Sales Manager); references `GEO-OFF-NNNNNN`. Office is valid only on a v2 inquiry.

**Company Registration (Check for Existing Customer).** A deterministic handler, not a model tool (`agent/cr_check.check_existing_customer`, `skip_customer_check`). The welcome is the `company_registration` card plus quick replies "Continue my inquiry" (`resume_pending`) and "What do I need to get started?". A CR typed in the chat is scrubbed from the text (as under `ask_then_sign_in`) and, while `cr_status` is `unknown`, checked like Verify; the model gets only the note.

| Outcome | Draft and session | Card | Note |
| --- | --- | --- | --- |
| Invalid format | unchanged | `open` + `error` (quiet, no agent turn) | `cr_invalid <code>` |
| Registry error | unchanged | `open` + `error` (quiet) | `service_error cr <kind>` |
| Registered | `cr_status="existing"`, `cr_number` (user); `Session.closed="redirected_to_sign_in"`; audit `inquiry_redirected {reason: registered_cr}` | `registered` + `sign_in_prompt` ("Customer already registered. Please login"; with M2 also "I don't have a login") | `cr_checked registered` (+ ` no_login_offered` with M2) |
| No login, continues (M2) | `cr_status="new"`, `registered_no_login=true`, `cr_number` kept; `Session.closed=None`; the inquiry's `redirected` status goes back to `draft` on save; audit `inquiry_continued_without_login` | `continued_no_login` + `sign_in_prompt` (`continued_without_login`) | `continued_without_login` |
| Certificate unreadable (M1) | unchanged | `open` + `error` "type the number instead" (quiet) | `cr_certificate_unreadable` |
| Not registered | `cr_status="new"`, `cr_number` (user). The registry's company name and address are **not** written: Basic Info asks for them | `not_registered` | `cr_checked not_registered` |
| Skip | — | `confirm_skip` (quiet) | `cr_skip_confirm_shown` |
| Skip confirmed | `cr_status="skipped"` | `skipped` | `cr_skipped` |

`verify_cr` on a v2 inquiry checks nothing ("checked on the card"); `skip_cr(confirmed)` follows the same two steps.

**CR certificate (M1, decided 17 Nov; `docs/assumptions.md`).** Optional everywhere: never in `documents.required`. On the Company Registration card (`cr_status` `unknown`, public, v2) it stands in for typing: the upload stores it and the document review service reads `cr_number` (mock: `mock_world/document_review.json`, `cr_certificate_*.pdf`); `cr_check {source: "certificate"}` (`certificate_customer_check`) checks that number exactly like a typed one (registered, not registered, duplicate CR for S15). The number is never filled into the draft by the upload and never reaches the model. Uploaded later (the documents step, or the call-centre application link), the certificate is compared with the inquiry's CR by `document_mismatches`: a difference is a `cr_number` mismatch (note `document_mismatch cr_number`, case brief "The documents differ from what was typed"), never a blocker, and the inquiry's CR is not overwritten.

**Registered CR without a login (M2, decided 16 Nov).** Policy `registered_cr_without_login`: `sign_in_only` (the chart, S4 ends at sign in) or `continue` (shipped). With `continue`, the `sign_in_prompt` card offers "I don't have a login" (`continue_without_login`), and the inquiry goes on as new. The case brief shows `cr_status` "registered, no login" and the checklist item "Registered company, contact without a login … Check they belong to the company."

**Sections** (`domain/sections.py`). In the app's order: `company_registration`, `unit_and_category` (unit type, sales category), `basic_info` (names, company, brand EN/AR, email, a mobile or landline), `verification`, `property_details` (malls; lease, area and rent when given), `terms`, `documents`, `review`. A value given early is saved and never asked again; the agent asks one section at a time.
- `can_submit` sorts blockers by section; `remaining_steps` lists `cr`, `unit_and_category`, `basic_info`, `verify_email`, `verify_mobile`, `property_details`, `terms`, `documents`.
- `compute_phase`: verification → `verifying`; terms and documents → `documents`; review → `review`; else `collecting`.
- `DraftSummary.section` (current section key) and `checks.sections: [{key, label, done}]` for the step tabs; both empty or null on `v1`.
- The bundle hint and `still_needed_line` name the current section only; the guard adds a note when the reply asks about a later section (rule 8) and nudges verification once Basic Info is done.
- `update_draft` refuses a derived `sales_category` whose evidence is empty or only the brand name: `category_needs_what_you_sell`.
- `update_draft` refuses a placeholder value ("from documents", "see profile"): `placeholder_value`; and a write that isn't `source: user` over a value a profile filled that nobody has changed since (still `derived`, with that document's evidence): `filled_from_document`. The applicant typing a correction replaces it. When it writes `brand_name_en` and `brand_name_ar` is still empty, its result asks the model to propose the Arabic spelling (derived) for the card.

**Terms before documents** (`terms_before_documents`). Once Property Details and verification are done, the guard shows the `terms` card before the documents card; `accept_terms` sets `terms_accepted`. The review card carries `terms_on_own_card: true` and shows "Terms accepted" instead of the checkbox; `accept_and_submit` accepts the draft's `terms_accepted`.

**Pending inquiry** (FV12–FV13). `InquiryStatus.PENDING`: set by the repository on save when a v2 inquiry has `verified_at`, no reference, no case and `cr_status != "existing"`. A reference moves `pending` → `submitted`; a failed submit leaves it `pending`. `expire_pending` moves it to `abandoned` once `pending_inquiry_ttl_minutes` have passed since the later of `verified_at` and the last activity; it runs in the hourly purge loop and before each `resume_pending` lookup. Audit `inquiry_pending {channel}` when verification first succeeds, `flow_step` `emv` per send and `succ1 yes|no` per result.

**Resume.** `resume_pending {email}` (§4) looks up the newest pending inquiry for the verified email (`pending_by_email`, case-insensitive) and sends `EmailVerificationService.send_link(..., template="resume_link")`: the same signed link as email verification (`resume_url` = the verify link), so following it re-verifies the email and resumes that chat through `/inquiry/verify`. The reply is the same either way.

**Flow steps recorded:** `start`, `raise_tp` (session), `chk_tp`, `db`, `exist yes|no|skipped`, `display`, `redirect` (registered), `emv`, `succ1`.

**Invariants.** I8 applies to the v2 public chat (no CR repeated in replies or cards). **I9:** before submit, a v2 reply never names a unit or unit number (`unit|shop|kiosk <id>`, `OPP-n`).

## 17. Flow v2 call centre and reviewer assistant (day F4)

[`specs/flow-v2-alignment.md`](specs/flow-v2-alignment.md) §3.4, §3.11; V3, E2, E5; M16.

**Existing CR → "Primary Contact existing?"** In assisted mode `verify_cr` on an existing CR records `chk_cc`, `db` and `crx yes`, sets `cr_status="existing"` and writes the CR number, and shows the `contact_check` card. Nothing is prefilled from the tenant record (M16). The check is a **card action**, not a REST endpoint (the alignment spec's `POST …/contact-check` is replaced): `contact_check {email}` → `IdentityService.has_account(email)`, flow step `pcx yes|no`:

| Outcome | Session and draft | Cards | Note |
| --- | --- | --- | --- |
| Invalid email | unchanged | `contact_check` `open` + `error` (quiet) | `contact_check_invalid` |
| Has a login | `contact_check="inform"`, `contact_email`, `closed="redirected_existing_contact"`; inquiry status `redirected`; audit `contact_checked {result: existing}`, `inquiry_redirected {reason: existing_contact, channel}`; flow step `inform` | `contact_check` `existing`, `inform_tenant` | `contact_existing inform` |
| New contact | `contact_check="new_contact"`, `cr_status="new"`, `email` written (staff); audit `contact_checked {result: new}` | `contact_check` `new` | `contact_new fresh_capture` |

After Inform, `show_application_link` and `send_application_link` are refused (`link_blocked existing_contact`).

**Email sign-in link (E5).** `send_sign_in_link {}` (only after Inform, policy `callcentre.offer_sign_in_link`, default `true`) sends template `sign_in_link` (`$sign_in_url` = `<PUBLIC_BASE_URL>/tenant`, `$started_by`) to the checked email, throttled like resends (`{session}:sign_in`). Audit `sign_in_link_sent {channel}`; the card turns `sent`; note `sign_in_link_sent to=<masked>`. With the switch off the card shows the words to say only and the action is a quiet no-op.

**One chart path for a call-centre inquiry.** `Session.origin_id`: the applicant session created from a `complete` token keeps the staff session id; `workflow/flow.call_centre_flow_id(session)` returns it. Flow steps on the staff id: `raise_cc` (New inquiry), `chk_cc`, `db`, `crx`, `pcx`, `inform` or `exec` + `email_link` (first send), `open_form` (applicant opens the link), `bic yes|no` (+ `update_bi` on no: any applicant field write before **Proceed**), `mob`, `succ2`. On submit: `upload_submit` and `ref2` (instead of `complete1`, `ref1`). `GET /api/dev/flow/{id}` merges the origin id's steps. Also: `bic` reads **no** for any field write on the applicant chat whose source isn't `staff` (a card edit or a correction typed in the chat).

**Forecasted Sales Data suggestion (E2).** Reviewer tool `assess_forecasted_sales_need()` (`workflow/forecasted_sales.assess_forecasted_sales`) returns the facts (company new to Cenomi = no tenant record, no linked or matching Yardi company; unit type; area and rent ranges, defaults read as not given; malls) and the rule from policy `forecasted_sales.suggest_when {new_company: true, area_min_sqm_at_least: 150}` (any condition → suggest; assumption A-F1). When it suggests and no sales-data request exists on the case, it emits a `reviewer_suggestion` `{kind: sales_data_need, action: request_sales_data, payload: {remarks: ""}}`; **Use** prefills the Ask the applicant form. It never sends the request.

## 18. Relay evaluation (E1, E1b, E3, E4 and E5, 15 Dec 2026)

Off by default (`RELAY_ENABLED`, `VITE_RELAY`); with both off nothing here exists. The contract is `docs/contract.md` in `swa01wk/relay-sia-integration`; the plans are in the claude.ai project "Cenomi - Send Inquiry Agent".

**What changes.** Typed messages can go through the Relay gateway and the `relay-sia-bridge` plugin instead of `POST /api/sessions/{id}/chat`. The agent, guard, tools and every rule are unchanged: the bridge endpoint runs the same turn (`api/chat.stream_chat_turn`). Card actions, OTP and Track codes, verification links, consent, Submit and uploads still go straight to this API and never through Relay.

**Session start.** `POST /api/sessions/{id}/relay` mints a Relay link (`security/relay_link.py`: `<kind>.<subject>.<reviewer>.<scenario>.<expires>.<HMAC-SHA256/128>`, signed with `RELAY_LINK_TOKEN_SECRET`, expiry the session TTL, at most 200 characters because Relay caps an end user's id there) and starts the Relay session with it as the end user (`services/relay_gateway.py`, `POST {RELAY_GATEWAY_URL}/dev/sessions`). The raw session id never goes to Relay. One Relay agent per chat (E1b): `sia-intake` (public intake, and an applicant from a call-centre link), `sia-assisted` (staff), `sia-case` (case page); an agent missing from `RELAY_AGENT_IDS` answers `relay_not_available`. Audit `relay_session_started {relay_session, agent_id}`.

**Reviewer assistant (E1b).** `POST /api/review/cases/{id}/assistant/relay` runs the assistant's own checks (signed-in reviewer, case in their queue) and mints a reviewer link (kind `r`: the case and the reviewer; the test scenario in scripted runs only). On every bridge turn the reviewer and queue are checked again, and the turn runs `api/review.reviewer_turn_response`, the assistant endpoint's own code. Reviewer audits go under the case id, like the case's transitions.

**Bridge endpoint.** `POST /api/relay/chat` checks the bridge token (constant time), then the link token; a valid link alone is not enough. Limited per session (the bridge's calls all come from the gateway's address). Audit `relay_turn {relay_session, relay_turn, source}` per turn: correlation ids only, never text.

**Web app.** `api/relayTransport.ts`: with `VITE_RELAY=1`, `streamChat` sends a `message` through Relay (`@sumukhj1219-wkt-org/relay-web-sdk`) and maps Relay's events back to `SseEvent`s, so `chatStore` and every card are unchanged: `RESPONSE_DELTA` → `token` (message id `r_<response_id>`), page actions `SIA_UI_CARD` / `SIA_DRAFT` → `ui_card` / `draft` (held until the reply's first text; a card's `message_id` becomes the reply's), `SIA_TURN_DONE` + `TURN_COMPLETED` → `done`, `SESSION_ERROR` → `error`, a dropped connection → `error` `relay_disconnected`. Actions are registered without a spec, so Relay's model-facing catalogue never lists them.

**Web app, reviewer.** `api/review.ts`: with `VITE_RELAY=1` the reviewer assistant's messages go through one Relay session per reviewer and case, through the same transport.

**Tracking page assistant (E4).** The other way in, for comparison: Relay's own model and agent loop answer, and SIA is a tools service (relay-sia-integration `agents/sia-track.yaml`, pushed to a Relay project like a customer's agent). `POST /api/inquiries/{reference}/assistant/relay {token}` takes the page's `track` token in the body (never in a URL), checks it as `GET /api/inquiries/{reference}` does, mints a Relay link of kind `t` (the reference; 2 hours) and starts the session with the project's secret key on `POST {RELAY_GATEWAY_URL}/v1/sessions` (Relay's production path, not dev sessions); the track token itself never reaches Relay. Audit `relay_session_started` on the inquiry. `api/relay_track.py` is the tools service: every request must carry Relay's v2 signature, which also covers the end user, and the inquiry comes only from that user's link, never from the model's arguments, so the model can't reach another inquiry. Two `read_only` tools: `get_my_inquiry_status` (reference, status, stages, which team has it as a role, what's waiting on the applicant, last change, and a `headline`) and `get_help {topic}` (seeded FAQ: process_steps, review_time, edit_after_submit, track_inquiry, document_handling). Nothing changes an inquiry; codes and links never come this way. Audit `tool_called {layer: relay_track, name, outcome, latency_ms}` per call. With `VITE_RELAY_TRACK=1` the tracking page shows "Ask about your inquiry" (`components/track/TrackAssistant.tsx`): it starts the session with the page's token, sends questions with the Relay SDK and shows Relay's transcript and replies.

**Voice (E3, E5).** With `VITE_RELAY_VOICE=1` the chat (public intake and call centre) gets a microphone and a speaking-language choice (EN / عربي). The Relay session is started with that language (`POST /api/sessions/{id}/relay {voice_language}` → Relay `speech_language`, `RELAY_SPEECH_LANGUAGE_EN` / `_AR`); changing language starts a new Relay session for the same chat. Relay starts spoken turns itself: `api/relayTransport.ts` collects the recognised words (`TRANSCRIPT_FINAL`) and, on `TURN_STARTED`, `hooks/useRelayVoice.ts` shows them as the user's message and streams the reply like a typed one (cards, draft, done); a new utterance during a reply closes that turn first. The bridge marks spoken turns `source: "voice"` (Relay's `input_mode`), waits while SIA is still answering the previous turn instead of dropping words, and gives Relay the speech key terms from master data (relay-sia-integration `scripts/keyterms.py`, English and Arabic). **Codes are never taken by voice:** while a mobile code is pending, `POST /api/relay/chat` answers a spoken 4–6 digit group with a fixed reply asking for it on the card, and the words never reach the agent or the history (golden rule 3, invariant I10). Phone numbers (more digits) are not treated as codes. Replies are spoken by Relay's text-to-speech voice, which has no Arabic voice yet: Arabic speech is recognised, Arabic replies are shown but not spoken well (evaluation finding).

**Tests.** `tests/api/test_relay.py` (incl. E3: spoken codes withheld, voice language), `test_relay_reviewer.py`, `test_relay_track.py` (E4: track token, signature, link binding, audit), `tests/security/test_relay_link.py`; Vitest `api/relayTransport.test.ts`, `api/relayTransport.voice.test.ts` (voice turns, barge-in, language), `components/track/TrackAssistant.test.tsx`, `Composer.test.tsx` (microphone), `api/stream.relay.test.ts`, `api/review.relay.test.ts`; Playwright `playwright.relay.config.ts` (`make e2e-relay`; CI job `playwright-relay` on every PR): the Relay stories in `e2e/tests/relay/` (each chat on its own Relay agent, proved from the audit) and the whole flow v2 catalogue (S1–S24, CC1–CC3) unchanged, with every chat's messages going through Relay. With a real model: `make e2e-relay-live` (the 22 `@live` flow v2 stories through Relay; CI suite `relay_live`, and nightly when `NIGHTLY_LIVE=true`). Turn latency (evaluation E0): CI suite `relay_latency` (`relay_model` scripted or live; nightly with the live model) runs relay-sia-integration's `eval/latency_stack.sh`, which times the same S1 messages on `POST /api/sessions/{id}/chat` and through Relay and writes the table to the run summary. CI pins Relay and the bridge in the workflow's `RELAY_REF` / `BRIDGE_REF` (`.github/actions/relay-gateway`). `scripts/eval_live.py` drives the app in process, so it stays on the direct path; the agent is the same either way. E4 end to end: CI job `relay-track` (scripted model on every PR, an OpenAI-compatible stand-in; suite `relay_track` with `relay_model=live`, and nightly) runs relay-sia-integration's `eval/e4_stack.sh`: a gateway on the customer path, a throwaway project and pushed agent, SIA with the assistant, four questions over the WebSocket.

**DEVELOPMENT ONLY — NOT SECURE FOR PRODUCTION:** the gateway runs with `RELAY_DEV_SESSIONS=1`; its `/dev/*` must stay on the private network. The E4 runs also allow private tools URLs (`RELAY_ALLOW_PRIVATE_TOOLS_URLS=1`) and a throwaway account; hosted, `/api/relay-tools` is reached over https and only Relay's signed calls are served.
