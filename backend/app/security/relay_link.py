"""Relay link tokens: what a Relay session carries as its end user (spec §18).

Relay caps an end user's id at 200 characters, so these are compact rather than the general
``tokens`` format: ``<kind>.<subject>.<reviewer>.<scenario>.<expires>.<signature>``, the
signature being HMAC-SHA256 truncated to 128 bits (base64url, 22 characters). Signed, not
encrypted: they carry ids only, never contact details or codes. A link alone is useless; the
bridge endpoint also needs the bridge token.

Kinds: ``s`` a chat session (subject = the SIA session id); ``r`` a reviewer's assistant for one
case (subject = the case id, ``reviewer`` = the reviewer id); ``t`` the tracking page's assistant
for one submitted inquiry (subject = the reference, from a valid track token; E4). ``scenario``
is set only in scripted test runs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from typing import Literal

Kind = Literal["s", "r", "t"]
MAX_LENGTH = 200
_FIELD = re.compile(r"^[A-Za-z0-9_\-:]*$")


class RelayLinkError(ValueError):
    """A link that can't be used (bad shape, signature or expiry)."""


@dataclass(frozen=True)
class RelayLink:
    kind: Kind
    subject: str
    reviewer: str
    scenario: str
    expires_at: int


def _sign(secret: str, body: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:16]).rstrip(b"=").decode("ascii")


def issue(
    secret: str,
    kind: Kind,
    subject: str,
    *,
    ttl_seconds: int,
    reviewer: str = "",
    scenario: str = "",
    now: float | None = None,
) -> str:
    for name, value in (("subject", subject), ("reviewer", reviewer), ("scenario", scenario)):
        if not _FIELD.match(value):
            raise RelayLinkError(f"{name} has characters a link can't carry")
    if not subject:
        raise RelayLinkError("subject is required")
    if kind == "r" and not reviewer:
        raise RelayLinkError("a reviewer link needs the reviewer")
    expires_at = int(now if now is not None else time.time()) + ttl_seconds
    body = ".".join((kind, subject, reviewer, scenario, str(expires_at)))
    link = f"{body}.{_sign(secret, body)}"
    if len(link) > MAX_LENGTH:
        raise RelayLinkError("link is longer than Relay allows")
    return link


def read(secret: str, link: str, *, now: float | None = None) -> RelayLink:
    parts = link.split(".")
    if len(parts) != 6:
        raise RelayLinkError("bad shape")
    kind, subject, reviewer, scenario, expires, signature = parts
    body = ".".join(parts[:5])
    if not hmac.compare_digest(_sign(secret, body), signature):
        raise RelayLinkError("bad signature")
    if kind not in ("s", "r", "t") or not subject or (kind == "r" and not reviewer):
        raise RelayLinkError("bad claims")
    try:
        expires_at = int(expires)
    except ValueError as exc:
        raise RelayLinkError("bad expiry") from exc
    if int(now if now is not None else time.time()) >= expires_at:
        raise RelayLinkError("expired")
    return RelayLink(
        kind=kind,  # type: ignore[arg-type]
        subject=subject,
        reviewer=reviewer,
        scenario=scenario,
        expires_at=expires_at,
    )
