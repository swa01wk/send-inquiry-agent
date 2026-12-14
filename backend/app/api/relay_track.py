"""Relay evaluation E4: the tracking page's assistant on Relay's own model (spec §18).

The other Relay chats keep SIA's agent (the bridge). This one is Relay-native: an agent pushed to
a Relay project (``sia-track``, relay-sia-integration ``agents/``) whose model answers from the
read-only tools below. Mounted only when ``RELAY_ENABLED`` and ``RELAY_API_KEY`` /
``RELAY_TOOLS_SIGNING_SECRET`` are set.

- ``POST /api/inquiries/{reference}/assistant/relay`` ``{token}``: the tracking page asks for a
  Relay session. Needs the page's ``track`` token for that reference (same rule as
  ``GET /api/inquiries/{reference}``: anything else is the same 404). SIA starts the session with
  the project's secret key and a Relay link (kind ``t``) as the end user.
- ``GET /api/relay-tools/tools``, ``POST /api/relay-tools/tools/{name}``: the tools service Relay
  calls. Every request must carry Relay's v2 signature (``X-Relay-Signature-V2``) made with the
  project's signing secret, which also covers the end user (``X-Relay-User``). The inquiry comes
  only from that signed end user's link, never from the model's arguments, so the model cannot
  ask about any other reference. Every tool is read-only: nothing here changes an inquiry.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.deps import get_services, get_settings
from app.api.errors import ApiError
from app.api.limiter import limiter
from app.api.relay import RelaySessionResponse, _client_ip, _relay_gateway
from app.config import Settings
from app.domain.faq import load_faq_entries
from app.gateway import GatewayError
from app.security import relay_link, tokens
from app.services.container import ServiceContainer
from app.services.errors import ReferenceNotFoundError
from app.services.relay_gateway import RelayGatewayError
from app.services.status import InquiryStatus, inquiry_status_summary, status_stages

logger = logging.getLogger(__name__)

router = APIRouter(tags=["relay"])

SIGNATURE_MAX_AGE_SECONDS = 300
# The tracking link lives as long as the track token; a Relay session needs far less.
TRACK_LINK_TTL_SECONDS = 2 * 60 * 60
# Seeded FAQ entries (app/data/faq.json) that matter after submitting.
FAQ_TOPICS = (
    "process_steps",
    "review_time",
    "edit_after_submit",
    "track_inquiry",
    "document_handling",
)


class TrackAssistantRequest(BaseModel):
    token: str = Field(min_length=1, max_length=1024)


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


@router.post("/api/inquiries/{reference}/assistant/relay", response_model=RelaySessionResponse)
@limiter.limit("10/minute")
async def start_track_assistant(
    request: Request,
    reference: str,
    body: TrackAssistantRequest,
    services: ServiceContainer = Depends(get_services),
    settings: Settings = Depends(get_settings),
) -> RelaySessionResponse:
    try:
        claims = tokens.read(settings.token_secret, body.token, "track")
    except tokens.TokenError as exc:
        raise ReferenceNotFoundError(reference) from exc
    if claims.subject != reference:
        raise ReferenceNotFoundError(reference)
    try:
        link = relay_link.issue(
            settings.relay_link_token_secret.get_secret_value(),
            "t",
            reference,
            ttl_seconds=TRACK_LINK_TTL_SECONDS,
        )
    except relay_link.RelayLinkError as exc:
        raise ReferenceNotFoundError(reference) from exc
    agent_id = settings.relay_track_agent_id
    try:
        grant = await _relay_gateway(request).create_project_session(
            api_key=settings.relay_api_key.get_secret_value(), agent_id=agent_id, user_id=link
        )
    except RelayGatewayError as exc:
        logger.warning("relay track: session start failed: %s", exc)
        raise ApiError(
            503, "relay_unavailable", "The assistant isn't available right now."
        ) from exc
    services.audit.record(
        reference,
        "relay_session_started",
        actor="system",
        payload={"relay_session": grant.session_id[:64], "agent_id": agent_id},
    )
    return RelaySessionResponse(
        relay_session_id=grant.session_id,
        relay_token=grant.token,
        agent_id=agent_id,
        expires_at=grant.expires_at,
    )


# --- the tools service Relay calls -----------------------------------------------------------


def signature_is_valid(
    secret: str, headers: Any, operation: str, body: bytes, *, now: float | None = None
) -> bool:
    """Relay's v2 request signature (relay ``packages/web-sdk/docs/02-backend.md`` §3)."""
    timestamp = str(headers.get("X-Relay-Timestamp", ""))
    if not timestamp.isdigit():
        return False
    if abs((now if now is not None else time.time()) - int(timestamp)) > SIGNATURE_MAX_AGE_SECONDS:
        return False
    signed = "\n".join(
        (
            "relay-v2",
            timestamp,
            operation,
            str(headers.get("X-Relay-Session", "")),
            str(headers.get("X-Relay-User", "")),
        )
    ).encode()
    expected = hmac.new(secret.encode(), signed + b"\n" + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(str(headers.get("X-Relay-Signature-V2", "")), f"sha256={expected}")


async def _verified_body(request: Request, operation: str) -> bytes:
    body = await request.body()
    secret = _settings(request).relay_tools_signing_secret.get_secret_value()
    if not signature_is_valid(secret, request.headers, operation, body):
        logger.warning("relay tools: bad signature from %s op=%s", _client_ip(request), operation)
        raise ApiError(401, "bad_signature", "Request not signed by Relay.")
    return body


def _reference_for(request: Request) -> str | None:
    """The inquiry the signed end user's link names, or None."""
    raw = request.headers.get("X-Relay-User", "")
    try:
        user_id = str(json.loads(raw).get("id", "")) if raw else ""
    except (ValueError, AttributeError):
        return None
    try:
        link = relay_link.read(
            _settings(request).relay_link_token_secret.get_secret_value(), user_id
        )
    except relay_link.RelayLinkError:
        return None
    return link.subject if link.kind == "t" else None


@dataclass(frozen=True)
class TrackTool:
    fn: Callable[[ServiceContainer, str, dict[str, Any]], dict[str, Any]]
    description: str
    properties: dict[str, Any]

    def manifest(self, name: str) -> dict[str, Any]:
        return {
            "name": name,
            "description": self.description,
            "input_schema": {"type": "object", "properties": self.properties},
            "classification": "read_only",
        }


def _status_result(inquiry: InquiryStatus) -> dict[str, Any]:
    stages = [{"stage": label, "state": state} for _key, label, state in status_stages(inquiry)]
    current = next((s["stage"] for s in stages if s["state"] == "current"), None)
    waiting = list(inquiry.waiting_on_you)
    headline = f"Inquiry {inquiry.reference}: {inquiry_status_summary(inquiry)}"
    if waiting:
        headline += f" We need from you: {'; '.join(waiting)}."
    return {
        "headline": headline,
        "inquiry": {
            "reference": inquiry.reference,
            "status": inquiry.status,
            "submitted_on": inquiry.submitted_at.date().isoformat(),
            "current_stage": current,
            "stages": stages,
            "with": inquiry.owner_role,
            "waiting_on_you": waiting,
            "last_change": inquiry.last_change.isoformat() if inquiry.last_change else None,
        },
    }


def _get_my_inquiry_status(
    services: ServiceContainer, reference: str, _args: dict[str, Any]
) -> dict[str, Any]:
    try:
        inquiry = services.gateway.call_sync("status", "get", services.status.get, reference)
    except (GatewayError, ReferenceNotFoundError):
        return {"error": "The inquiry's status can't be read right now. Please try again later."}
    return _status_result(inquiry)


def _get_help(_services: ServiceContainer, _reference: str, args: dict[str, Any]) -> dict[str, Any]:
    topic = str(args.get("topic") or "")
    entry = next((e for e in load_faq_entries() if e.id == topic), None)
    if entry is None or topic not in FAQ_TOPICS:
        return {
            "error": "No help on that topic.",
            "fields": {"topic": f"one of {list(FAQ_TOPICS)}"},
        }
    return {"topic": topic, "question": entry.question, "answer": entry.answer}


TOOLS: dict[str, TrackTool] = {
    "get_my_inquiry_status": TrackTool(
        _get_my_inquiry_status,
        "The status of the applicant's own submitted inquiry: reference, status, review stages "
        "(done / current / upcoming), which team has it (a role, never a person), anything we "
        "are waiting on from the applicant, and the last change. Takes no arguments.",
        {},
    ),
    "get_help": TrackTool(
        _get_help,
        "Cenomi's own answer to a common question about the process after submitting. Topics: "
        "process_steps (the steps of an inquiry), review_time (how long review takes), "
        "edit_after_submit (changing details after submitting), track_inquiry (tracking), "
        "document_handling (what happens to uploaded documents).",
        {"topic": {"type": "string", "enum": list(FAQ_TOPICS)}},
    ),
}


@router.get("/api/relay-tools/health")
async def relay_tools_health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/relay-tools/tools")
async def relay_tools_list(request: Request) -> dict[str, Any]:
    await _verified_body(request, "tools.list")
    return {"tools": [tool.manifest(name) for name, tool in TOOLS.items()]}


@router.post("/api/relay-tools/tools/{name}")
async def relay_tools_call(
    request: Request, name: str, services: ServiceContainer = Depends(get_services)
) -> JSONResponse:
    body = await _verified_body(request, f"tools.call:{name}")
    tool = TOOLS.get(name)
    if tool is None:
        return JSONResponse({"error": f"unknown tool {name}"}, status_code=404)
    try:
        args = json.loads(body or b"{}")
    except ValueError:
        return JSONResponse({"error": "invalid JSON"}, status_code=400)
    if not isinstance(args, dict):
        return JSONResponse({"error": "arguments must be an object"}, status_code=400)
    reference = _reference_for(request)
    if reference is None:
        return JSONResponse({"error": "This conversation isn't linked to an inquiry."})
    started = time.monotonic()
    result = tool.fn(services, reference, args)
    services.audit.record(
        reference,
        "tool_called",
        actor="system",
        payload={
            "layer": "relay_track",
            "name": name,
            "outcome": "error" if "error" in result else "ok",
            "latency_ms": round((time.monotonic() - started) * 1000),
        },
    )
    return JSONResponse(result)
