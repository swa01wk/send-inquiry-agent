"""Relay evaluation E4 (spec §18): the tracking page's assistant on Relay's own model.

The session start needs the page's track token; the tools service needs Relay's v2 signature,
and the inquiry comes only from the signed end user's link, never from the model's arguments.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from app.api.relay_track import TOOLS, signature_is_valid
from app.config import Settings
from app.domain.draft_ops import new_inquiry_draft
from app.domain.master import load_master_data
from app.security import relay_link, tokens
from app.services.relay_gateway import RelayGatewayError, RelaySessionGrant
from pydantic import ValidationError

BRIDGE = "b" * 40
LINK_SECRET = "s" * 40
SIGNING = "rts_" + "k" * 40
API_KEY = "rsk_" + "a" * 40


class FakeGateway:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, str]] = []

    async def create_session(self, *, project_id: str, agent_id: str, user_id: str):
        raise AssertionError("the track assistant never uses dev sessions")

    async def create_project_session(
        self, *, api_key: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant:
        self.calls.append({"api_key": api_key, "agent_id": agent_id, "user_id": user_id})
        if self.fail:
            raise RelayGatewayError("gateway answered 409")
        return RelaySessionGrant(session_id="relay-t-1", token="session-token", expires_at=None)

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
        relay_api_key=API_KEY,
        relay_tools_signing_secret=SIGNING,
    )


@pytest.fixture
def gateway(app) -> FakeGateway:
    fake = FakeGateway()
    app.state.relay_gateway = fake
    return fake


def _submitted(app) -> tuple[str, str]:
    reference = app.state.services.submit.submit(new_inquiry_draft(), load_master_data())
    token, _ = tokens.issue(app.state.settings.token_secret, "track", reference, ttl_seconds=600)
    return reference, token


def _signed(
    operation: str,
    body: bytes = b"",
    *,
    user: str | None = None,
    secret: str = SIGNING,
    timestamp: int | None = None,
) -> dict[str, str]:
    ts = str(timestamp if timestamp is not None else int(time.time()))
    user_header = json.dumps({"id": user}) if user is not None else ""
    lines = "\n".join(("relay-v2", ts, operation, "relay-t-1", user_header)).encode()
    digest = hmac.new(secret.encode(), lines + b"\n" + body, hashlib.sha256).hexdigest()
    headers = {
        "X-Relay-Timestamp": ts,
        "X-Relay-Session": "relay-t-1",
        "X-Relay-Signature-V2": f"sha256={digest}",
        "Content-Type": "application/json",
    }
    if user_header:
        headers["X-Relay-User"] = user_header
    return headers


def _track_link(reference: str) -> str:
    return relay_link.issue(LINK_SECRET, "t", reference, ttl_seconds=600)


async def _call(client, name: str, args: dict, *, user: str | None, **kw):
    body = json.dumps(args).encode()
    return await client.post(
        f"/api/relay-tools/tools/{name}",
        content=body,
        headers=_signed(f"tools.call:{name}", body, user=user, **kw),
    )


# --- settings and mounting -------------------------------------------------------------------


def test_key_and_signing_secret_go_together(tmp_path: Path) -> None:
    base = {
        "upload_dir": str(tmp_path),
        "relay_enabled": True,
        "relay_gateway_url": "http://g:8080",
        "relay_bridge_token": BRIDGE,
        "relay_link_token_secret": LINK_SECRET,
    }
    with pytest.raises(ValidationError, match="go together"):
        Settings(**base, relay_api_key=API_KEY)
    with pytest.raises(ValidationError, match="secret key"):
        Settings(**base, relay_api_key="rpk_" + "x" * 40, relay_tools_signing_secret=SIGNING)
    assert Settings(**base).relay_track_enabled is False
    assert (
        Settings(
            **base, relay_api_key=API_KEY, relay_tools_signing_secret=SIGNING
        ).relay_track_enabled
        is True
    )


@pytest.mark.asyncio
async def test_not_mounted_without_a_project_key(tmp_path: Path) -> None:
    from app.main import create_app
    from httpx import ASGITransport, AsyncClient

    plain = Settings(
        upload_dir=str(tmp_path),
        relay_enabled=True,
        relay_gateway_url="http://g:8080",
        relay_bridge_token=BRIDGE,
        relay_link_token_secret=LINK_SECRET,
    )
    app = create_app(settings=plain)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        assert (await http.get("/api/relay-tools/health")).status_code == 404


# --- session start ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_track_token_starts_a_project_session_with_a_track_link(app, client, gateway) -> None:
    reference, token = _submitted(app)
    response = await client.post(
        f"/api/inquiries/{reference}/assistant/relay", json={"token": token}
    )
    assert response.status_code == 200
    assert response.json() == {
        "relay_session_id": "relay-t-1",
        "relay_token": "session-token",
        "agent_id": "sia-track",
        "expires_at": None,
    }
    call = gateway.calls[0]
    assert call["api_key"] == API_KEY and call["agent_id"] == "sia-track"
    link = relay_link.read(LINK_SECRET, call["user_id"])
    assert (link.kind, link.subject) == ("t", reference)
    assert token not in call["user_id"]  # the track token itself never goes to Relay


@pytest.mark.asyncio
async def test_wrong_or_missing_track_token_is_the_same_404(app, client, gateway) -> None:
    reference, _ = _submitted(app)
    other, other_token = _submitted(app)
    for body in ({"token": other_token}, {"token": "nope"}):
        response = await client.post(f"/api/inquiries/{reference}/assistant/relay", json=body)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "reference_not_found"
    assert (
        await client.post(f"/api/inquiries/{reference}/assistant/relay", json={})
    ).status_code == 400
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_gateway_failure_is_503(app, client, gateway) -> None:
    gateway.fail = True
    reference, token = _submitted(app)
    response = await client.post(
        f"/api/inquiries/{reference}/assistant/relay", json={"token": token}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "relay_unavailable"


# --- tools service ---------------------------------------------------------------------------


def test_signature_check() -> None:
    headers = _signed("tools.list")
    assert signature_is_valid(SIGNING, headers, "tools.list", b"")
    assert not signature_is_valid(SIGNING, headers, "tools.call:get_help", b"")  # other operation
    assert not signature_is_valid("rts_" + "x" * 40, headers, "tools.list", b"")
    assert not signature_is_valid(SIGNING, headers, "tools.list", b"", now=time.time() + 600)


@pytest.mark.asyncio
async def test_tools_list_needs_the_signature(client) -> None:
    assert (await client.get("/api/relay-tools/tools")).status_code == 401
    response = await client.get("/api/relay-tools/tools", headers=_signed("tools.list"))
    assert response.status_code == 200
    tools = response.json()["tools"]
    assert {t["name"] for t in tools} == set(TOOLS)
    assert all(t["classification"] == "read_only" for t in tools)
    # The status tool takes no arguments: the model can't name a reference.
    status = next(t for t in tools if t["name"] == "get_my_inquiry_status")
    assert status["input_schema"]["properties"] == {}


@pytest.mark.asyncio
async def test_status_comes_from_the_signed_link_only(app, client) -> None:
    reference, _ = _submitted(app)
    other, _ = _submitted(app)
    # Whatever the model passes, the answer is about the link's inquiry.
    response = await _call(
        client, "get_my_inquiry_status", {"reference": other}, user=_track_link(reference)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["inquiry"]["reference"] == reference
    assert other not in json.dumps(body)
    assert body["headline"].startswith(f"Inquiry {reference}:")
    assert body["inquiry"]["current_stage"]


@pytest.mark.asyncio
async def test_tampered_user_or_body_fails_the_signature(app, client) -> None:
    reference, _ = _submitted(app)
    other, _ = _submitted(app)
    body = b"{}"
    headers = _signed("tools.call:get_my_inquiry_status", body, user=_track_link(reference))
    headers["X-Relay-User"] = json.dumps({"id": _track_link(other)})
    response = await client.post(
        "/api/relay-tools/tools/get_my_inquiry_status", content=body, headers=headers
    )
    assert response.status_code == 401
    stale = await _call(
        client,
        "get_my_inquiry_status",
        {},
        user=_track_link(reference),
        timestamp=int(time.time()) - 3600,
    )
    assert stale.status_code == 401


@pytest.mark.asyncio
async def test_links_of_other_kinds_or_no_user_get_no_inquiry(app, client) -> None:
    session_link = relay_link.issue(LINK_SECRET, "s", "some-session", ttl_seconds=600)
    forged = relay_link.issue("x" * 40, "t", "GEO-STR-000001", ttl_seconds=600)
    for user in (session_link, forged, None):
        response = await _call(client, "get_my_inquiry_status", {}, user=user)
        assert response.status_code == 200
        assert response.json() == {"error": "This conversation isn't linked to an inquiry."}


@pytest.mark.asyncio
async def test_help_answers_from_seeded_faq_only(app, client) -> None:
    reference, _ = _submitted(app)
    link = _track_link(reference)
    ok = (await _call(client, "get_help", {"topic": "review_time"}, user=link)).json()
    assert ok["topic"] == "review_time" and ok["answer"]
    bad = (await _call(client, "get_help", {"topic": "cr_number"}, user=link)).json()
    assert bad["error"] == "No help on that topic."


@pytest.mark.asyncio
async def test_unknown_tool_and_bad_body(app, client) -> None:
    reference, _ = _submitted(app)
    link = _track_link(reference)
    assert (await _call(client, "submit_inquiry", {}, user=link)).status_code == 404
    body = b"[1]"
    headers = _signed("tools.call:get_help", body, user=link)
    response = await client.post("/api/relay-tools/tools/get_help", content=body, headers=headers)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_tool_calls_are_audited_without_arguments(app, client) -> None:
    reference, _ = _submitted(app)
    await _call(client, "get_help", {"topic": "process_steps"}, user=_track_link(reference))
    events = app.state.services.audit.events(reference)
    called = [e for e in events if e["type"] == "tool_called"]
    assert called[-1]["payload"]["layer"] == "relay_track"
    assert called[-1]["payload"]["name"] == "get_help"
    assert "topic" not in called[-1]["payload"]
