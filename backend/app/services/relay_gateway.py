"""The Relay gateway, as seen from SIA: start a Relay session for one SIA session.

Relay evaluation only (relay-sia-integration ``docs/contract.md`` §2). The gateway is on the
private network; SIA calls its development session endpoint, which must never be public.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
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
        self, *, project_id: str, agent_id: str, user_id: str, speech_language: str = ""
    ) -> RelaySessionGrant: ...

    async def create_project_session(
        self, *, api_key: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant: ...

    async def aclose(self) -> None: ...


class HttpRelayGateway:
    """Start Relay sessions with a link token as the end user.

    ``create_session``: ``POST {gateway}/dev/sessions`` (the bridge's agents; development only).
    ``create_project_session``: ``POST {gateway}/v1/sessions`` with the project's secret key
    (E4: an agent pushed to a Relay project, the production path).
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/dev/sessions"
        self._project_url = f"{base_url.rstrip('/')}/v1/sessions"
        self._client = httpx.AsyncClient(
            timeout=timeout_seconds, transport=transport, follow_redirects=False
        )

    async def create_session(
        self, *, project_id: str, agent_id: str, user_id: str, speech_language: str = ""
    ) -> RelaySessionGrant:
        body: dict[str, object] = {
            "project_id": project_id,
            "agent_id": agent_id,
            "user": {"id": user_id},
        }
        if speech_language:
            body["speech_language"] = speech_language
        return await self._start(self._url, body, {}, token_key="dev_token")

    async def create_project_session(
        self, *, api_key: str, agent_id: str, user_id: str
    ) -> RelaySessionGrant:
        body = {"agent_id": agent_id, "user": {"id": user_id}}
        headers = {"Authorization": f"Bearer {api_key}"}
        return await self._start(self._project_url, body, headers, token_key="token")

    async def _start(
        self, url: str, body: Mapping[str, object], headers: dict[str, str], *, token_key: str
    ) -> RelaySessionGrant:
        try:
            response = await self._client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise RelayGatewayError(f"gateway unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise RelayGatewayError(f"gateway answered {response.status_code}")
        try:
            data = response.json()
            return RelaySessionGrant(
                session_id=str(data["session_id"]),
                token=str(data[token_key]),
                expires_at=(
                    str(data["token_expires_at"]) if data.get("token_expires_at") else None
                ),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise RelayGatewayError("gateway answered an unexpected body") from exc

    async def aclose(self) -> None:
        await self._client.aclose()
