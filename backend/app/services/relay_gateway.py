"""The Relay gateway, as seen from SIA: start a Relay session for one SIA session.

Relay evaluation only (relay-sia-integration ``docs/contract.md`` §2). The gateway is on the
private network; SIA calls its development session endpoint, which must never be public.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)


class RelayGatewayError(Exception):
    """The gateway didn't start a session. The message is safe to log (no tokens)."""


@dataclass(frozen=True)
class RelaySessionGrant:
    session_id: str
    token: str
    expires_at: str | None


class RelayGateway(Protocol):
    async def create_session(
        self, *, project_id: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant: ...

    async def aclose(self) -> None: ...


class HttpRelayGateway:
    """``POST {gateway}/dev/sessions`` with the link token as the session's end user."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/dev/sessions"
        self._client = httpx.AsyncClient(
            timeout=timeout_seconds, transport=transport, follow_redirects=False
        )

    async def create_session(
        self, *, project_id: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant:
        body = {"project_id": project_id, "agent_id": agent_id, "user": {"id": user_id}}
        try:
            response = await self._client.post(self._url, json=body)
        except httpx.HTTPError as exc:
            raise RelayGatewayError(f"gateway unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise RelayGatewayError(f"gateway answered {response.status_code}")
        try:
            data = response.json()
            return RelaySessionGrant(
                session_id=str(data["session_id"]),
                token=str(data["dev_token"]),
                expires_at=(
                    str(data["token_expires_at"]) if data.get("token_expires_at") else None
                ),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise RelayGatewayError("gateway answered an unexpected body") from exc

    async def aclose(self) -> None:
        await self._client.aclose()
