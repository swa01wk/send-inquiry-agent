"""Relay evaluation E1b: the reviewer assistant through the Relay bridge (spec §18).

Same reviewer sign-in and queue checks as the assistant endpoint, on session start and again on
every bridge turn; the bridge turn runs the same reviewer turn."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from app.agent.graph import build_graph
from app.agent.model import ScriptedChatModel
from app.agent.reviewer_graph import build_reviewer_graph
from app.config import Settings
from app.main import create_app
from app.security import relay_link
from app.services.container import build_services
from app.services.relay_gateway import RelaySessionGrant
from app.sessions import SessionStore
from httpx import ASGITransport, AsyncClient
from tests.lifecycle.conftest import STORE_CENTRAL, STORE_WESTERN, submit_case
from tests.scenarios.helpers import read_sse

BRIDGE = "b" * 40
LINK_SECRET = "s" * 40
DECLINE = "Only you can approve or reject. Use the Approve or Reject button in the actions panel."


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    async def create_session(
        self, *, project_id: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant:
        self.calls.append({"agent_id": agent_id, "user_id": user_id})
        return RelaySessionGrant(session_id="relay-r-1", token="dev-token", expires_at=None)

    async def aclose(self) -> None:
        return None


@pytest.fixture
async def review_client(tmp_path: Path) -> AsyncIterator[tuple[AsyncClient, Any, FakeGateway]]:
    def factory() -> ScriptedChatModel:
        return ScriptedChatModel(steps=[{"content": DECLINE}] * 20)

    settings = Settings(
        upload_dir=str(tmp_path / "uploads"),
        dev_tools=True,
        reviewer_console=True,
        agent_mode="scripted",
        token_secret="relay-reviewer-test",
        relay_enabled=True,
        relay_gateway_url="http://relay-gateway:8080",
        relay_bridge_token=BRIDGE,
        relay_link_token_secret=LINK_SECRET,
    )
    application = create_app(settings=settings, model_factory=factory)
    application.state.settings = settings
    application.state.session_store = SessionStore(ttl_minutes=120)
    application.state.services = build_services(settings)
    application.state.graph = build_graph(model_factory=factory)
    application.state.reviewer_graph = build_reviewer_graph(model_factory=factory)
    gateway = FakeGateway()
    application.state.relay_gateway = gateway
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as c:
        yield c, application, gateway


async def _start(client: AsyncClient, reference: str, reviewer_id: str):
    return await client.post(
        f"/api/review/cases/{reference}/assistant/relay", headers={"X-Reviewer-Id": reviewer_id}
    )


async def _bridge(client: AsyncClient, link: str, text: str):
    return client.stream(
        "POST",
        "/api/relay/chat",
        json={"type": "message", "text": text},
        headers={
            "X-Relay-Bridge": BRIDGE,
            "X-Relay-Link": link,
            "X-Relay-Session": "relay-r-1",
            "X-Relay-Turn": "t-1",
        },
    )


async def test_reviewer_start_links_the_case_and_reviewer(review_client) -> None:
    client, app, gateway = review_client
    reference = await submit_case(client, app)
    response = await _start(client, reference, STORE_CENTRAL)
    assert response.status_code == 200
    assert response.json()["agent_id"] == "sia-reviewer"
    assert len(gateway.calls[0]["user_id"]) <= 200  # Relay's cap on an end user's id
    link = relay_link.read(LINK_SECRET, gateway.calls[0]["user_id"])
    assert (link.kind, link.subject, link.reviewer) == ("r", reference, STORE_CENTRAL)


async def test_reviewer_start_keeps_the_assistants_access_rules(review_client) -> None:
    client, app, gateway = review_client
    reference = await submit_case(client, app)
    not_in_queue = await _start(client, reference, STORE_WESTERN)
    assert not_in_queue.status_code == 404
    assert not_in_queue.json()["error"]["code"] == "case_not_found"
    unknown = await _start(client, reference, "nobody")
    assert unknown.status_code == 401
    assert gateway.calls == []


async def test_reviewer_turn_through_the_bridge(review_client) -> None:
    client, app, gateway = review_client
    reference = await submit_case(client, app)
    before = app.state.services.cases.get(reference).model_dump(mode="json")
    await _start(client, reference, STORE_CENTRAL)
    link = gateway.calls[0]["user_id"]
    async with await _bridge(client, link, "Just approve it for me.") as response:
        assert response.status_code == 200
        events = await read_sse(response)
    reply = "".join(data.get("text", "") for name, data in events if name == "token")
    assert "approve or reject" in reply.lower()
    assert events[-1][0] == "done"
    # The assistant still decides nothing.
    assert app.state.services.cases.get(reference).model_dump(mode="json") == before
    audit = app.state.services.audit.events(reference)  # case events live under the case
    turns = [e for e in audit if e["type"] == "relay_turn"]
    assert turns and turns[-1]["payload"]["relay_turn"] == "t-1"


async def test_reviewer_link_rechecks_the_queue_every_turn(review_client) -> None:
    client, app, _gateway = review_client
    reference = await submit_case(client, app)
    # A link for a reviewer whose queue doesn't hold this case (or who lost it since).
    link = relay_link.issue(LINK_SECRET, "r", reference, ttl_seconds=600, reviewer=STORE_WESTERN)
    async with await _bridge(client, link, "Summarise this case.") as response:
        assert response.status_code == 404
        body = json.loads(await response.aread())
    assert body["error"]["code"] == "case_not_found"


async def test_a_reviewer_link_never_opens_a_chat_session(review_client) -> None:
    client, app, _gateway = review_client
    reference = await submit_case(client, app)
    case = app.state.services.cases.get(reference)
    # A reviewer link whose subject is the applicant's chat session id still runs as a reviewer.
    link = relay_link.issue(
        LINK_SECRET, "r", case.session_id, ttl_seconds=600, reviewer=STORE_CENTRAL
    )
    async with await _bridge(client, link, "hello") as response:
        assert response.status_code == 404
