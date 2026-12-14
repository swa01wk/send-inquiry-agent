"""Chat streaming endpoint."""

from __future__ import annotations

import contextlib
import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request
from langchain_core.messages import HumanMessage
from sse_starlette.sse import EventSourceResponse

from app.agent.actions import customer_check_result, handle_ui_action, typed_option_choice
from app.agent.cr_check import check_existing_customer
from app.agent.cr_question import first_cr_number, scrub_cr_numbers
from app.agent.events import SseEvent, run_turn
from app.agent.form_mode import form_mode_cards
from app.agent.lang import message_lang
from app.agent.redirect import stream_redirect_reply
from app.agent.router import Intent, record_routing_audit, route_message
from app.agent.runtime import AgentRuntime
from app.api.cards import remember_confirm_card_keys, scope_card_data
from app.api.deps import get_services, get_session_store, get_settings
from app.api.errors import ApiError
from app.api.limiter import limiter
from app.api.schemas import ChatRequestAction, ChatRequestMessage, UiCard
from app.audit.draft_changes import record_draft_changes
from app.config import Settings
from app.domain.master import load_master_data
from app.domain.rules import compute_phase
from app.domain.summary import build_draft_summary
from app.services.container import ServiceContainer
from app.sessions import Session, SessionStore, TurnConflict

router = APIRouter(prefix="/api/sessions", tags=["chat"])

ChatRequestBody = Annotated[
    ChatRequestMessage | ChatRequestAction,
    Body(discriminator="type"),
]


def _session_rate_limit_key(request: Request) -> str:
    session_id = request.path_params.get("session_id")
    if session_id:
        return f"session:{session_id}"
    return request.client.host if request.client else "unknown"


def _sse(event: SseEvent) -> dict[str, str]:
    return {"event": event["event"], "data": json.dumps(event["data"])}


def _scoped(event: SseEvent, session: Session) -> SseEvent:
    """Card ids carry the inquiry's number after a follow-on (L3 §3.11)."""
    if event["event"] != "ui_card":
        return event
    return SseEvent(event="ui_card", data=scope_card_data(event["data"], session.inquiry_seq))


@dataclass(frozen=True)
class RelayTurn:
    """Correlation ids for a turn that came through the Relay bridge (never trusted for access)."""

    relay_session: str
    relay_turn: str
    source: str


@router.post("/{session_id}/chat")
@limiter.limit("30/minute", key_func=_session_rate_limit_key)
async def chat_stream(
    request: Request,
    session_id: str,
    body: ChatRequestBody,
    store: SessionStore = Depends(get_session_store),
    services: ServiceContainer = Depends(get_services),
    settings: Settings = Depends(get_settings),
) -> EventSourceResponse:
    return await stream_chat_turn(request, session_id, body, store, services, settings)


async def stream_chat_turn(
    request: Request,
    session_id: str,
    body: ChatRequestMessage | ChatRequestAction,
    store: SessionStore,
    services: ServiceContainer,
    settings: Settings,
    *,
    relay: RelayTurn | None = None,
) -> EventSourceResponse:
    """One chat turn as server-sent events. Shared by the chat endpoint and the Relay bridge
    endpoint (`app/api/relay.py`), so both run exactly the same turn."""
    lease_id = await store.begin_turn(session_id)
    try:
        session = await store.touch(session_id)
    except Exception:
        await store.end_turn(session_id, lease_id)
        raise

    if session.mode == "case":
        graph = request.app.state.case_graph
    elif session.assisted:
        graph = request.app.state.assisted_graph
    else:
        graph = request.app.state.graph

    if isinstance(body, ChatRequestMessage):
        # 18 Nov B1 (§3.2): the chat's language comes from what the user types.
        session.lang = message_lang(body.text, session.lang)
    runtime = AgentRuntime(
        services=services,
        master=load_master_data(),
        settings=settings,
        repo=store.inquiry_repo,
        lang=session.lang,
    )

    audit = services.audit
    if relay is not None:
        audit.record(
            session.id,
            "relay_turn",
            actor="system",
            payload={
                "relay_session": relay.relay_session[:64],
                "relay_turn": relay.relay_turn[:64],
                "source": relay.source,
            },
        )
    before_draft = session.draft.model_copy(deep=True)
    action_events: list[SseEvent] = []
    action_quiet = False
    action_reply: str | None = None
    route_decision = None
    user_text: str | None = None
    turn_user_message = HumanMessage(content="")
    user_message_id = f"u_{uuid.uuid4().hex[:10]}"
    if isinstance(body, ChatRequestMessage):
        user_text = body.text
        turn_user_message = HumanMessage(content=body.text)
        if session.mode != "case" and session.draft.intake_flow == "v2" and not session.assisted:
            # Flow v2 (§3.2, ADR-V4): a CR typed in the public chat is removed before the
            # transcript, the audit trail and the model, and checked like the card's Verify
            # while the Company Registration step is open; the model gets only the outcome.
            user_text, typed = scrub_cr_numbers(body.text)
            turn_user_message = HumanMessage(content=user_text)
            number = first_cr_number(body.text) if typed else None
            if number and session.draft.cr_status == "unknown":
                check = check_existing_customer(session, runtime, number)
                action_events = customer_check_result(session, runtime, check).events
                turn_user_message = HumanMessage(content=f"{user_text}\n\n{check.note}")
        option_typed = False
        if session.mode != "case" and not session.assisted:
            # 18 Nov B1 (§3.2): typing exactly one option's name is the same as tapping it.
            typed_option = typed_option_choice(session, user_text)
            if typed_option is not None:
                card_id, key, value = typed_option
                try:
                    chosen = await handle_ui_action(
                        "choose_option",
                        {"card_id": card_id, "key": key, "value": value},
                        session,
                        runtime,
                    )
                except Exception:
                    await store.end_turn(session_id, lease_id)
                    raise
                action_events = [*action_events, *chosen.events]
                turn_user_message = HumanMessage(
                    content=f"{turn_user_message.content}\n\n{chosen.note.content}"
                )
                option_typed = True
        audit.record(
            session.id,
            "user_message",
            actor="user",
            payload={"chars": len(user_text), "message_id": user_message_id},
        )
        # Staff (assisted) and case chats skip the intent router: they're on task. A typed
        # option is an answer to the card, not a new intent.
        if (
            not session.form_mode
            and session.mode != "case"
            and not session.assisted
            and not option_typed
        ):
            route_decision = await route_message(user_text, session, runtime)
            record_routing_audit(
                runtime,
                session.id,
                intent=route_decision.intent,
                via=route_decision.via,
                confidence=route_decision.confidence,
            )
    else:
        try:
            result = await handle_ui_action(body.action, body.payload, session, runtime)
        except Exception:
            await store.end_turn(session_id, lease_id)
            raise
        action_events = result.events
        action_quiet = result.quiet
        action_reply = result.reply
        turn_user_message = result.note
        note = str(result.note.content).removeprefix("[ui_event]").strip()
        audit.record(
            session.id,
            "ui_action",
            actor="user",
            payload={"action": body.action, "outcome": note.split(" ", 1)[0]},
        )
        try:
            await store.save(session)
        except TurnConflict as exc:
            await store.end_turn(session_id, lease_id)
            raise ApiError(
                409,
                "turn_conflict",
                (
                    "This turn couldn't be saved because the inquiry changed "
                    "elsewhere. Please try again."
                ),
            ) from exc

    replies: dict[str, str] = {}
    removed: set[str] = set()

    def observe(item: SseEvent) -> None:
        data = item["data"]
        if item["event"] == "token":
            message_id = str(data.get("message_id", ""))
            replies[message_id] = replies.get(message_id, "") + str(data.get("text", ""))
        elif item["event"] == "message_remove":
            removed.add(str(data.get("message_id", "")))
        elif item["event"] == "ui_card":
            session.remember_card(data)
            audit.record(
                session.id,
                "card_shown",
                actor="agent",
                payload={"card_type": data.get("card_type"), "card_id": data.get("card_id")},
            )

    async def turn_events() -> AsyncGenerator[SseEvent, None]:
        nonlocal turn_user_message
        for item in action_events:
            if item["event"] == "ui_card":
                remember_confirm_card_keys(session, UiCard.model_validate(item["data"]))
            item = _scoped(item, session)
            observe(item)
            yield item
        if action_reply is not None:
            # A fixed reply (flow v2 `resume_pending`): no agent turn, the same words
            # whatever the outcome.
            reply_id = f"m_{uuid.uuid4().hex[:10]}"
            item = SseEvent(event="token", data={"message_id": reply_id, "text": action_reply})
            observe(item)
            yield item
            yield SseEvent(event="done", data={"phase": compute_phase(session.draft).value})
            return
        if action_quiet:
            # The card already shows the outcome (wrong code, resend, one channel of two
            # verified): no agent turn, so no extra reply (spec §6, quiet card actions).
            yield SseEvent(event="done", data={"phase": compute_phase(session.draft).value})
            return
        if session.form_mode and user_text is None:
            # Form mode (L3 §3.14): the action is applied; no agent turn runs. The phase
            # decides the next card.
            for card in await form_mode_cards(session, runtime):
                remember_confirm_card_keys(session, card)
                item = _scoped(SseEvent(event="ui_card", data=card.model_dump()), session)
                observe(item)
                yield item
            summary = build_draft_summary(session.draft, runtime.master, [])
            yield SseEvent(event="draft", data=summary.model_dump())
            yield SseEvent(event="done", data={"phase": compute_phase(session.draft).value})
            return
        if user_text is not None and route_decision is not None:
            intent = route_decision.intent
            if intent == Intent.HUMAN_HELP:
                session.add_message(user_message_id, "user", user_text)
                result = await handle_ui_action(
                    "request_handoff",
                    {"reason": "user_asked"},
                    session,
                    runtime,
                )
                for item in result.events:
                    if item["event"] == "ui_card":
                        remember_confirm_card_keys(session, UiCard.model_validate(item["data"]))
                    item = _scoped(item, session)
                    observe(item)
                    yield item
                note_content = str(result.note.content)
                turn_user_message = HumanMessage(content=f"{user_text}\n\n{note_content}")
            elif intent in (
                Intent.GENERAL_INQUIRY,
                Intent.EXISTING_TENANT_NEW_SPACE,
                Intent.OFF_TOPIC,
            ):
                async for item in stream_redirect_reply(intent, user_text, session, runtime):
                    observe(item)
                    yield item
                return
        async for item in run_turn(
            graph,
            session,
            turn_user_message,
            runtime=runtime,
            settings=settings,
            store=store,
            lease_id=lease_id,
        ):
            item = _scoped(item, session)
            observe(item)
            yield item

    async def finish() -> bool:
        """Record the turn, save the session and release the turn lease. Returns whether
        the save hit a conflict."""
        if user_text is not None and not any(
            m.get("id") == user_message_id for m in session.transcript
        ):
            session.add_message(user_message_id, "user", user_text)
        for message_id, text in replies.items():
            if message_id not in removed and text.strip():
                session.add_message(message_id, "assistant", text)
        record_draft_changes(
            audit,
            session.id,
            before_draft,
            session.draft,
            actor="user" if user_text is None else "agent",
            via="card" if user_text is None else "agent",
        )
        conflict = False
        try:
            await store.save(session)
        except TurnConflict:
            conflict = True
        await store.end_turn(session_id, lease_id)
        return conflict

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        # `done` goes out only once the session is saved and the turn lease released: the
        # client sends its next action (a queued `documents_updated`, a card click) as soon as
        # it sees `done`, and on Postgres that request used to arrive while the lease was still
        # held, so it got 409 `turn_in_progress` and the chat stayed disabled (day R5).
        held_done: SseEvent | None = None
        conflict = False
        try:
            async with contextlib.aclosing(turn_events()) as events:
                async for item in events:
                    if item["event"] == "done":
                        held_done = item
                        continue
                    yield _sse(item)
        finally:
            conflict = await finish()
        if held_done is not None:
            yield _sse(held_done)
        if conflict:
            yield _sse(
                SseEvent(
                    event="error",
                    data={
                        "code": "turn_conflict",
                        "message": (
                            "This turn couldn't be saved because the inquiry changed "
                            "elsewhere. Please try again."
                        ),
                    },
                )
            )

    return EventSourceResponse(event_generator())
