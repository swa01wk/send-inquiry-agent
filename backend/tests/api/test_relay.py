"""Relay evaluation endpoints (relay-sia-integration docs/contract.md): session start and the
bridge endpoint. Off by default; with RELAY_ENABLED the bridge runs exactly the chat turn."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.agent.model import ScriptedChatModel
from app.api.relay import _bridge_chat_key, agent_id_for
from app.config import Settings
from app.security import relay_link, tokens
from app.services.relay_gateway import RelayGatewayError, RelaySessionGrant
from httpx import AsyncClient
from pydantic import ValidationError

BRIDGE = "b" * 40
LINK_SECRET = "s" * 40


class FakeGateway:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, str]] = []

    async def create_session(
        self, *, project_id: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant:
        self.calls.append({"project_id": project_id, "agent_id": agent_id, "user_id": user_id})
        if self.fail:
            raise RelayGatewayError("gateway answered 503")
        return RelaySessionGrant(
            session_id="relay-s-1", token="dev-token", expires_at="2026-12-15T00:00:00Z"
        )

    async def aclose(self) -> None:
        return None


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        upload_dir=str(tmp_path / "uploads"),
        max_upload_mb=5,
        session_ttl_minutes=120,
        relay_enabled=True,
        relay_gateway_url="http://relay-gateway:8080",
        relay_bridge_token=BRIDGE,
        relay_link_token_secret=LINK_SECRET,
    )


@pytest.fixture
def model_factory():
    return lambda: ScriptedChatModel(steps=[{"content": "Which mall are you interested in?"}])


@pytest.fixture
def gateway(app) -> FakeGateway:
    fake = FakeGateway()
    app.state.relay_gateway = fake
    return fake


async def _new_session(client: AsyncClient) -> str:
    created = await client.post("/api/sessions")
    return str(created.json()["session_id"])


async def _read_sse(response) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    current: str | None = None
    async for line in response.aiter_lines():
        if line.startswith("event:"):
            current = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and current:
            events.append((current, json.loads(line.split(":", 1)[1].strip())))
    return events


def _link(session_id: str, *, secret: str = LINK_SECRET) -> str:
    return relay_link.issue(secret, "s", session_id, ttl_seconds=600)


def _resume_token(session_id: str) -> str:
    token, _ = tokens.issue(LINK_SECRET, "resume", session_id, ttl_seconds=600)
    return token


def _bridge_headers(link: str, *, bridge: str = BRIDGE) -> dict[str, str]:
    return {
        "X-Relay-Bridge": bridge,
        "X-Relay-Link": link,
        "X-Relay-Session": "relay-s-1",
        "X-Relay-Turn": "turn-7",
    }


# --- session start -------------------------------------------------------------------------


async def test_start_issues_a_link_token_never_the_session_id(client, gateway, app) -> None:
    session_id = await _new_session(client)
    response = await client.post(f"/api/sessions/{session_id}/relay")
    assert response.status_code == 200
    assert response.json() == {
        "relay_session_id": "relay-s-1",
        "relay_token": "dev-token",
        "agent_id": "sia-intake",
        "expires_at": "2026-12-15T00:00:00Z",
    }
    call = gateway.calls[0]
    assert call["agent_id"] == "sia-intake"
    assert call["project_id"] == "sia-eval"
    assert len(call["user_id"]) <= 200  # Relay's cap on an end user's id
    link = relay_link.read(LINK_SECRET, call["user_id"])
    assert (link.kind, link.subject) == ("s", session_id)
    types = [e["type"] for e in app.state.services.audit.events(session_id)]
    assert "relay_session_started" in types


async def test_start_for_unknown_session_is_404(client, gateway) -> None:
    response = await client.post("/api/sessions/nope/relay")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "session_not_found"
    assert gateway.calls == []


async def test_start_when_gateway_fails_is_503(client, app) -> None:
    app.state.relay_gateway = FakeGateway(fail=True)
    session_id = await _new_session(client)
    response = await client.post(f"/api/sessions/{session_id}/relay")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "relay_unavailable"


def test_each_chat_kind_has_its_own_agent() -> None:
    assert agent_id_for(SimpleNamespace(mode="intake", assisted=False)) == "sia-intake"  # type: ignore[arg-type]
    assert agent_id_for(SimpleNamespace(mode="intake", assisted=True)) == "sia-assisted"  # type: ignore[arg-type]
    assert agent_id_for(SimpleNamespace(mode="case", assisted=False)) == "sia-case"  # type: ignore[arg-type]


async def test_each_chat_starts_on_its_own_relay_agent(client, gateway, app) -> None:
    call_centre = await _new_session(client)
    (await app.state.session_store.get(call_centre)).staff_id = "cc-1"
    case_chat = await _new_session(client)
    (await app.state.session_store.get(case_chat)).mode = "case"
    for session_id, agent in ((call_centre, "sia-assisted"), (case_chat, "sia-case")):
        response = await client.post(f"/api/sessions/{session_id}/relay")
        assert response.status_code == 200
        assert response.json()["agent_id"] == agent
    assert [c["agent_id"] for c in gateway.calls] == ["sia-assisted", "sia-case"]


async def test_chats_without_a_bridge_agent_are_refused(client, gateway, app, settings) -> None:
    settings.relay_agent_ids = "sia-intake"  # e.g. a bridge that serves the public intake only
    session_id = await _new_session(client)
    session = await app.state.session_store.get(session_id)
    session.staff_id = "cc-1"
    response = await client.post(f"/api/sessions/{session_id}/relay")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "relay_not_available"
    assert gateway.calls == []


# --- the bridge endpoint ---------------------------------------------------------------------


async def test_bridge_turn_streams_the_same_events_as_chat(client, gateway, app) -> None:
    session_id = await _new_session(client)
    async with client.stream(
        "POST",
        "/api/relay/chat",
        json={"type": "message", "text": "We'd like a store in Riyadh", "source": "typed"},
        headers=_bridge_headers(_link(session_id)),
    ) as response:
        assert response.status_code == 200
        events = await _read_sse(response)
    names = [name for name, _ in events]
    assert "token" in names
    assert names[-1] == "done"
    reply = "".join(d["text"] for n, d in events if n == "token")
    assert "mall" in reply.lower()
    audit = app.state.services.audit.events(session_id)
    relay_turns = [e for e in audit if e["type"] == "relay_turn"]
    assert relay_turns[0]["payload"] == {
        "relay_session": "relay-s-1",
        "relay_turn": "turn-7",
        "source": "typed",
    }
    session = await app.state.session_store.get(session_id)
    assert any(m.get("role") == "user" for m in session.transcript)


@pytest.mark.parametrize("bridge", ["", "wrong", BRIDGE[:-1]])
async def test_bridge_token_is_required(client, gateway, bridge) -> None:
    session_id = await _new_session(client)
    response = await client.post(
        "/api/relay/chat",
        json={"type": "message", "text": "hi"},
        headers=_bridge_headers(_link(session_id), bridge=bridge),
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "bridge_unauthorized"


async def test_link_token_must_be_a_valid_relay_token(client, gateway) -> None:
    session_id = await _new_session(client)
    for link in (
        "",
        "garbage",
        _link(session_id, secret="x" * 40),
        _resume_token(session_id),
    ):
        response = await client.post(
            "/api/relay/chat",
            json={"type": "message", "text": "hi"},
            headers=_bridge_headers(link),
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "session_not_found"


async def test_link_to_a_gone_session_is_404(client, gateway) -> None:
    response = await client.post(
        "/api/relay/chat",
        json={"type": "message", "text": "hi"},
        headers=_bridge_headers(_link("no-such-session")),
    )
    assert response.status_code == 404


async def test_card_actions_never_come_through_the_bridge(client, gateway) -> None:
    session_id = await _new_session(client)
    response = await client.post(
        "/api/relay/chat",
        json={"type": "action", "action": "accept_and_submit", "payload": {}},
        headers=_bridge_headers(_link(session_id)),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "actions_not_supported"


async def test_bridge_calls_are_limited_per_session_not_per_ip(app) -> None:
    link = _link("session-a")
    request = SimpleNamespace(
        app=app,
        headers={"X-Relay-Link": link},
        client=SimpleNamespace(host="10.0.0.5"),
    )
    assert _bridge_chat_key(request) == "session:session-a"  # type: ignore[arg-type]
    request.headers = {"X-Relay-Link": "bad"}
    assert _bridge_chat_key(request) == "relay-bad:10.0.0.5"  # type: ignore[arg-type]


# --- off by default and safe settings ----------------------------------------------------------


async def test_relay_endpoints_do_not_exist_when_disabled(tmp_path: Path) -> None:
    from app.main import create_app
    from httpx import ASGITransport

    off = Settings(upload_dir=str(tmp_path / "uploads"))
    assert off.relay_enabled is False
    application = create_app(settings=off, model_factory=lambda: ScriptedChatModel(steps=[]))
    paths = {getattr(route, "path", "") for route in application.routes}
    assert "/api/relay/chat" not in paths
    assert "/api/sessions/{session_id}/relay" not in paths
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://t") as http:
        response = await http.post("/api/relay/chat", json={"type": "message", "text": "x"})
    assert response.status_code == 404


@pytest.mark.parametrize(
    "overrides",
    [
        {"relay_gateway_url": ""},
        {"relay_bridge_token": ""},
        {"relay_link_token_secret": ""},
        {"relay_bridge_token": "short"},
        {"relay_link_token_secret": "short"},
        {"relay_gateway_url": "ftp://gw"},
    ],
)
def test_relay_needs_its_settings(overrides: dict[str, str]) -> None:
    base = {
        "relay_enabled": True,
        "relay_gateway_url": "http://gw:8080",
        "relay_bridge_token": BRIDGE,
        "relay_link_token_secret": LINK_SECRET,
    }
    with pytest.raises(ValidationError):
        Settings(**{**base, **overrides})
