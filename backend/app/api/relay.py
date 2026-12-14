"""Relay evaluation endpoints (relay-sia-integration ``docs/contract.md``).

Mounted only with ``RELAY_ENABLED=true``; otherwise both paths are plain 404s.

- ``POST /api/sessions/{session_id}/relay``: the SIA web app asks for a Relay session for its
  SIA session. SIA mints a link token (purpose ``relay``) and starts the Relay session with it as
  the end user, so the raw SIA session id never reaches Relay.
- ``POST /api/review/cases/{case_id}/assistant/relay``: the reviewer console asks for a Relay
  session for its reviewer assistant (reviewer sign-in and queue checks as the assistant itself).
- ``POST /api/relay/chat``: the Relay bridge plugin sends one typed (later spoken) message.
  Needs the bridge token *and* a valid link token; runs exactly the same turn as
  ``POST /api/sessions/{id}/chat`` (or, for a reviewer link, the reviewer assistant) and streams
  the same events. Card actions, codes, consent, Submit and uploads never come this way.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import uuid
from typing import Any, Literal, cast

from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, ValidationError
from sse_starlette.sse import EventSourceResponse

from app.api.chat import RelayTurn, stream_chat_turn
from app.api.deps import get_master_data, get_services, get_session_store, get_settings
from app.api.errors import ApiError
from app.api.limiter import limiter
from app.api.review import _case_for, current_reviewer, reviewer_turn_response
from app.api.schemas import ChatRequestMessage
from app.config import Settings
from app.domain.master import MasterData
from app.domain.rules import compute_phase
from app.security import relay_link
from app.services.container import ServiceContainer
from app.services.relay_gateway import RelayGateway, RelayGatewayError
from app.services.reviewers import Reviewer
from app.sessions import Session, SessionStore

logger = logging.getLogger(__name__)

router = APIRouter(tags=["relay"])


class RelaySessionResponse(BaseModel):
    relay_session_id: str
    relay_token: str
    agent_id: str
    expires_at: str | None = None


class RelaySessionStart(BaseModel):
    """Optional body: the language the applicant will speak (E3/E5), "en" or "ar"."""

    voice_language: Literal["en", "ar"] | None = None


class RelayChatRequest(BaseModel):
    type: Literal["message"]
    text: str
    source: Literal["typed", "voice"] = "typed"


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _relay_gateway(request: Request) -> RelayGateway:
    return cast(RelayGateway, request.app.state.relay_gateway)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _session_key(request: Request) -> str:
    return f"relay-start:{request.path_params.get('session_id', '')}"


def _link(settings: Settings, link: str) -> relay_link.RelayLink | None:
    """The claims of a valid Relay link, or None."""
    if not link:
        return None
    try:
        return relay_link.read(settings.relay_link_token_secret.get_secret_value(), link)
    except relay_link.RelayLinkError:
        return None


def _bridge_chat_key(request: Request) -> str:
    # Bridge calls all come from the gateway's address: limit them per chat instead.
    claims = _link(_settings(request), request.headers.get("X-Relay-Link", ""))
    if claims is None:
        return f"relay-bad:{_client_ip(request)}"
    if claims.kind == "r":
        return f"review:{claims.subject}:{claims.reviewer}"
    return f"session:{claims.subject}"


def agent_id_for(session: Session) -> str:
    """The Relay agent that serves this kind of chat (one per chat, integration plan §2.2)."""
    if session.mode == "case":
        return "sia-case"
    if session.assisted:
        return "sia-assisted"
    return "sia-intake"


@router.post("/api/sessions/{session_id}/relay", response_model=RelaySessionResponse)
@limiter.limit("10/minute", key_func=_session_key)
async def start_relay_session(
    request: Request,
    session_id: str,
    body: RelaySessionStart | None = None,
    store: SessionStore = Depends(get_session_store),
    services: ServiceContainer = Depends(get_services),
    settings: Settings = Depends(get_settings),
) -> RelaySessionResponse:
    session = await store.get(session_id)  # 404 session_not_found when unknown or expired
    language = (body.voice_language if body else None) or session.lang
    speech_language = (
        settings.relay_speech_language_ar if language == "ar" else settings.relay_speech_language_en
    )
    agent_id = agent_id_for(session)
    if agent_id not in settings.relay_agent_id_list:
        raise ApiError(404, "relay_not_available", "Relay isn't available for this chat yet.")
    link = relay_link.issue(
        settings.relay_link_token_secret.get_secret_value(),
        "s",
        session.id,
        ttl_seconds=settings.session_ttl_minutes * 60,
    )
    try:
        grant = await _relay_gateway(request).create_session(
            project_id=settings.relay_project_id,
            agent_id=agent_id,
            user_id=link,
            speech_language=speech_language,
        )
    except RelayGatewayError as exc:
        logger.warning("relay: session start failed for session_id=%s: %s", session.id, exc)
        raise ApiError(
            503, "relay_unavailable", "The voice and chat service isn't available right now."
        ) from exc
    services.audit.record(
        session.id,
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


def _reviewer_start_key(request: Request) -> str:
    return f"relay-review-start:{request.headers.get('X-Reviewer-Id', '')}"


@router.post("/api/review/cases/{case_id}/assistant/relay", response_model=RelaySessionResponse)
@limiter.limit("10/minute", key_func=_reviewer_start_key)
async def start_reviewer_relay_session(
    request: Request,
    case_id: str,
    reviewer: Reviewer = Depends(current_reviewer),
    services: ServiceContainer = Depends(get_services),
    settings: Settings = Depends(get_settings),
) -> RelaySessionResponse:
    if not settings.reviewer_console:
        raise ApiError(404, "not_found", "Not found.")
    case = _case_for(services, case_id, reviewer)  # 404 unless the case is in their queue
    agent_id = "sia-reviewer"
    if agent_id not in settings.relay_agent_id_list:
        raise ApiError(404, "relay_not_available", "Relay isn't available for this chat yet.")
    scenario = request.headers.get("X-Test-Scenario") or ""
    if settings.agent_mode != "scripted":
        scenario = ""  # scripted test runs only
    try:
        link = relay_link.issue(
            settings.relay_link_token_secret.get_secret_value(),
            "r",
            case.id,
            ttl_seconds=settings.session_ttl_minutes * 60,
            reviewer=reviewer.id,
            scenario=scenario,
        )
    except relay_link.RelayLinkError as exc:
        raise ApiError(400, "invalid_request", "This case can't be linked.") from exc
    try:
        grant = await _relay_gateway(request).create_session(
            project_id=settings.relay_project_id, agent_id=agent_id, user_id=link
        )
    except RelayGatewayError as exc:
        logger.warning("relay: reviewer session start failed for case %s: %s", case.id, exc)
        raise ApiError(
            503, "relay_unavailable", "The voice and chat service isn't available right now."
        ) from exc
    services.audit.record(
        case.id,  # after submit, case events are audited under the case (as transitions are)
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


@router.post("/api/relay/chat")
@limiter.limit("30/minute", key_func=_bridge_chat_key)
async def relay_chat(
    request: Request,
    body: dict[str, Any] = Body(...),
    store: SessionStore = Depends(get_session_store),
    services: ServiceContainer = Depends(get_services),
    settings: Settings = Depends(get_settings),
) -> EventSourceResponse:
    expected = settings.relay_bridge_token.get_secret_value()
    presented = request.headers.get("X-Relay-Bridge", "")
    if not expected or not hmac.compare_digest(presented.encode(), expected.encode()):
        raise ApiError(401, "bridge_unauthorized", "Not allowed.")
    claims = _link(settings, request.headers.get("X-Relay-Link", ""))
    if claims is None:
        raise ApiError(404, "session_not_found", "This conversation has expired.")
    if body.get("type") != "message":
        raise ApiError(
            400, "actions_not_supported", "Card actions go to the chat endpoint, not the bridge."
        )
    try:
        message = RelayChatRequest.model_validate(body)
    except ValidationError as exc:
        raise ApiError(400, "invalid_request", "The message isn't valid.") from exc
    relay = RelayTurn(
        relay_session=request.headers.get("X-Relay-Session", ""),
        relay_turn=request.headers.get("X-Relay-Turn", ""),
        source=message.source,
    )
    if claims.kind == "r":
        return _reviewer_bridge_turn(request, claims, message.text, relay, services, settings)
    if message.source == "voice":
        withheld = await _withhold_spoken_code(claims.subject, message.text, relay, store, services)
        if withheld is not None:
            return withheld
    return await stream_chat_turn(
        request,
        claims.subject,
        ChatRequestMessage(type="message", text=message.text),
        store,
        services,
        settings,
        relay=relay,
    )


# Digits as speech recognition writes them, single spaces, dots or dashes allowed between
# ("1 2 3 4", "12-34", "050 123 4567"). A group of 4-6 digits in all looks like a code; a phone
# number (more digits) or a year inside a longer group doesn't.
_DIGIT_GROUP = re.compile(r"\d(?:[\s.\-]?\d)*")


def looks_like_code(text: str) -> bool:
    return any(4 <= sum(c.isdigit() for c in m.group()) <= 6 for m in _DIGIT_GROUP.finditer(text))


CODE_BY_VOICE_TEXT = {
    "en": (
        "For your security I can't take codes by voice. Please type the code into the box on "
        "the verification card."
    ),
    "ar": (
        "حفاظاً على أمانك لا يمكنني استلام الرموز صوتياً. "
        "يرجى كتابة الرمز في الخانة على بطاقة التحقق."
    ),
}


def code_pending(session: Session) -> bool:
    """A mobile code was sent and isn't verified yet: the verification card is waiting for it."""
    draft = session.draft
    return bool(draft.otp_sent_to) and not draft.mobile_verified


async def _withhold_spoken_code(
    session_id: str,
    text: str,
    relay: RelayTurn,
    store: SessionStore,
    services: ServiceContainer,
) -> EventSourceResponse | None:
    """Golden rule 3 / invariant I10 for voice (E3): codes never reach the model.

    While a code is pending, a spoken message with a code-like digit run gets a fixed reply that
    asks for the code on the card, and nothing goes to the agent or the chat history. Returns
    None when the turn can go ahead.
    """
    session = await store.get(session_id)
    if not code_pending(session) or not looks_like_code(text):
        return None
    services.audit.record(
        session.id,
        "relay_voice_code_withheld",
        actor="system",
        payload={"relay_session": relay.relay_session[:64], "relay_turn": relay.relay_turn[:64]},
    )
    reply = CODE_BY_VOICE_TEXT.get(session.lang, CODE_BY_VOICE_TEXT["en"])
    phase = compute_phase(session.draft).value
    message_id = f"m_{uuid.uuid4().hex[:12]}"

    async def events() -> Any:
        yield {"event": "token", "data": json.dumps({"message_id": message_id, "text": reply})}
        yield {"event": "done", "data": json.dumps({"phase": phase})}

    return EventSourceResponse(events())


def _reviewer_bridge_turn(
    request: Request,
    claims: relay_link.RelayLink,
    text: str,
    relay: RelayTurn,
    services: ServiceContainer,
    settings: Settings,
) -> EventSourceResponse:
    """A reviewer-assistant turn from the bridge. The reviewer and queue are checked again on
    every turn, so a reviewer who loses the case loses the assistant too."""
    if not settings.reviewer_console:
        raise ApiError(404, "session_not_found", "This conversation has expired.")
    reviewer = services.reviewers.get(claims.reviewer)
    if reviewer is None:
        raise ApiError(404, "session_not_found", "This conversation has expired.")
    case = _case_for(services, claims.subject, reviewer)
    services.audit.record(
        case.id,
        "relay_turn",
        actor="system",
        payload={
            "relay_session": relay.relay_session[:64],
            "relay_turn": relay.relay_turn[:64],
            "source": relay.source,
        },
    )
    master: MasterData = get_master_data()
    return reviewer_turn_response(
        request,
        case=case,
        reviewer=reviewer,
        text=text,
        services=services,
        master=master,
        settings=settings,
        scenario=claims.scenario or None,
    )
