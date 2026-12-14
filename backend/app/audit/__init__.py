"""Audit log v0 (M0 §8 at Day 2 depth): append-only events per inquiry, redacted at write.

`AuditLog.record(inquiry_id, type, actor, payload)` keeps only the payload keys allowed
for that event type (`ALLOWED_KEYS`), and never keeps codes, tokens, raw contact details,
file names or message text. Events live in memory and, when `DATA_DIR` is set, in
`<DATA_DIR>/audit/<inquiry_id>.json` so they survive a restart.

The `inquiry_events` table, correlation ids and `audit_dump.py` arrive in step 15.
"""

from __future__ import annotations

import hashlib
import re
import threading
from typing import Any, Literal

from app import clock
from app.persistence import JsonFile, data_path

Actor = Literal["user", "agent", "system", "reviewer", "staff"]

# Payload keys each event type may keep. Anything else is dropped.
ALLOWED_KEYS: dict[str, frozenset[str]] = {
    "inquiry_created": frozenset({"channel"}),
    "user_message": frozenset({"chars", "message_id"}),
    # A chat turn that arrived through the Relay bridge (correlation ids only; never text).
    "relay_turn": frozenset({"relay_session", "relay_turn", "source"}),
    "relay_session_started": frozenset({"relay_session", "agent_id"}),
    # E3: a spoken message that looked like a code while one was pending; never sent on.
    "relay_voice_code_withheld": frozenset({"relay_session", "relay_turn"}),
    "ui_action": frozenset({"action", "outcome"}),
    "tool_called": frozenset({"layer", "name", "outcome", "latency_ms"}),
    "field_written": frozenset(
        {"key", "source", "confirmed", "value_sha256", "display", "evidence"}
    ),
    "field_confirmed": frozenset({"keys", "via"}),
    "guard_verdict": frozenset({"rule", "retried", "retractions"}),
    "card_shown": frozenset({"card_type", "card_id"}),
    "verification_sent": frozenset({"channel", "result"}),
    "verification_result": frozenset({"channel", "result"}),
    "document_added": frozenset({"doc_type", "ext", "size_bytes"}),
    "document_removed": frozenset({"doc_type"}),
    # Demo feedback §3.3: the document review service answered (or didn't). No content.
    "document_reviewed": frozenset({"doc_type", "status", "has_expiry"}),
    # Demo feedback §3.7: field names only, never a value from the document.
    "document_fields_filled": frozenset({"doc_type", "fields"}),
    "document_mismatch": frozenset({"doc_type", "fields"}),
    "submit_attempt": frozenset({"submit_key", "outcome"}),
    "submit_result": frozenset({"submit_key", "outcome", "reference", "repeat"}),
    "notification_sent": frozenset({"template", "channel", "outcome", "message_id"}),
    "error": frozenset({"where", "kind"}),
    "handoff_created": frozenset({"reason", "case_id", "created", "via"}),
    "follow_on_started": frozenset({"from_reference", "inquiry_seq", "reused_verification"}),
    "form_mode_entered": frozenset({"kind"}),
    "form_mode_left": frozenset(),
    # Review lifecycle (L4)
    "case_created": frozenset({"session"}),
    # `subject`: the document type or contact role a per-item decision is about (§3.4, §3.5).
    "case_transition": frozenset({"event", "from_status", "to_status", "by", "outcome", "subject"}),
    "effect_run": frozenset({"effect", "event", "outcome"}),
    # Flow v2 §3.6 (V9): Reject Lead revoked the first-approval invitation.
    "identity_revoked": frozenset({"invitation_id", "role"}),
    # Flow v2 §3.1 (ADR-V2): a chart step the case reached, recorded by code.
    "flow_step": frozenset({"node", "outcome"}),
    # Flow v2 intake (§3.3, day F3).
    "terms_accepted": frozenset({"channel"}),
    "inquiry_pending": frozenset({"channel"}),
    "pending_resume_requested": frozenset({"found"}),
    "inquiry_expired": frozenset({"reason"}),
    # Flow v2 call centre (§3.4, day F4).
    "contact_checked": frozenset({"result"}),
    "sign_in_link_sent": frozenset({"channel"}),
    "routing_decision": frozenset({"intent", "via", "confidence"}),
    "assistant_suggestion": frozenset({"kind", "action", "used"}),
    # Intake channels (spec §15)
    "application_link_sent": frozenset({"by", "resend"}),
    "inquiry_redirected": frozenset({"reason", "channel"}),
    "inquiry_continued_without_login": frozenset({"channel"}),
    # Demo feedback §3.5: "Are you the authorised signatory?" answered (yes | no).
    "signatory_answered": frozenset({"answer"}),
    "tenant_prefill": frozenset(
        {"tenant_id", "channel", "keys", "documents", "company_source", "yardi_company_id"}
    ),
    # Proactive work (L5): what fired, and every decision on it.
    "proactive_raised": frozenset({"item_id", "trigger", "tier", "stage", "hours"}),
    "proactive_decision": frozenset({"item_id", "trigger", "decision", "reason", "by"}),
}

# Never kept, whatever the event type says.
FORBIDDEN_KEYS = frozenset(
    {"code", "token", "email", "mobile", "landline", "file_name", "to", "text", "value", "body"}
)

# Personal fields: a hash instead of the value in `field_written`.
HASHED_FIELDS = frozenset(
    {"first_name", "last_name", "email", "mobile", "landline", "national_id_number"}
)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONG_DIGITS_RE = re.compile(r"\+?\d[\d\s-]{6,}\d")


def value_hash(value: Any) -> str:
    return hashlib.sha256(str(value).strip().lower().encode("utf-8")).hexdigest()[:16]


def _clean(value: Any) -> Any:
    """Scrub stray emails and long digit runs from any string that slips into a payload."""
    if isinstance(value, str):
        return _LONG_DIGITS_RE.sub("[number]", _EMAIL_RE.sub("[email]", value))
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def redact(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    allowed = ALLOWED_KEYS[event_type]
    kept: dict[str, Any] = {}
    for key, value in payload.items():
        if key in FORBIDDEN_KEYS or key not in allowed:
            continue
        kept[key] = _clean(value)
    return kept


class AuditLog:
    def __init__(self, data_dir: str | None = None) -> None:
        self._data_dir = data_dir
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def _file(self, inquiry_id: str) -> JsonFile:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", inquiry_id)
        return JsonFile(data_path(self._data_dir, "audit", f"{safe}.json"))

    def _load(self, inquiry_id: str) -> list[dict[str, Any]]:
        if inquiry_id not in self._events:
            self._events[inquiry_id] = list(self._file(inquiry_id).load([]))
        return self._events[inquiry_id]

    def record(
        self,
        inquiry_id: str,
        event_type: str,
        *,
        actor: Actor,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if event_type not in ALLOWED_KEYS:
            msg = f"unknown audit event type: {event_type}"
            raise ValueError(msg)
        with self._lock:
            events = self._load(inquiry_id)
            events.append(
                {
                    "seq": len(events) + 1,
                    "at": clock.now().isoformat(),
                    "type": event_type,
                    "actor": actor,
                    "payload": redact(event_type, payload or {}),
                }
            )
            self._file(inquiry_id).save(events)

    def events(self, inquiry_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._load(inquiry_id)]
