"""Relay link tokens (spec §18): compact, signed, expiring, and within Relay's 200-character cap."""

from __future__ import annotations

import uuid

import pytest
from app.security import relay_link

SECRET = "k" * 40


def test_round_trip_for_each_kind() -> None:
    session_id = str(uuid.uuid4())
    chat = relay_link.read(SECRET, relay_link.issue(SECRET, "s", session_id, ttl_seconds=60))
    assert (chat.kind, chat.subject, chat.reviewer, chat.scenario) == ("s", session_id, "", "")
    link = relay_link.issue(
        SECRET,
        "r",
        "GEO-STR-045876",
        ttl_seconds=60,
        reviewer="lease_admin-central",
        scenario="s21",
    )
    review = relay_link.read(SECRET, link)
    assert (review.kind, review.subject, review.reviewer, review.scenario) == (
        "r",
        "GEO-STR-045876",
        "lease_admin-central",
        "s21",
    )


def test_links_fit_relays_end_user_id() -> None:
    link = relay_link.issue(
        SECRET,
        "r",
        "GEO-SPC-999999",
        ttl_seconds=7200,
        reviewer="rplm_specialty-eastern",
        scenario="flow-v2-s21-forecasted-sales",
    )
    assert len(link) <= 200
    assert len(relay_link.issue(SECRET, "s", str(uuid.uuid4()), ttl_seconds=7200)) < 100


@pytest.mark.parametrize(
    "tamper",
    [
        lambda link: "s" + link[1:],  # turn a reviewer link into a chat link
        lambda link: link[:-1] + ("A" if link[-1] != "A" else "B"),
        lambda link: link.replace("GEO-STR-1", "GEO-STR-2"),
        lambda link: "garbage",
        lambda link: "",
    ],
)
def test_tampered_links_are_refused(tamper) -> None:
    link = relay_link.issue(SECRET, "r", "GEO-STR-1", ttl_seconds=60, reviewer="rev-1")
    with pytest.raises(relay_link.RelayLinkError):
        relay_link.read(SECRET, tamper(link))


def test_other_secret_and_expiry_are_refused() -> None:
    link = relay_link.issue(SECRET, "s", "abc", ttl_seconds=60, now=1000)
    with pytest.raises(relay_link.RelayLinkError):
        relay_link.read("x" * 40, link, now=1001)
    with pytest.raises(relay_link.RelayLinkError):
        relay_link.read(SECRET, link, now=1060)
    assert relay_link.read(SECRET, link, now=1059).subject == "abc"


@pytest.mark.parametrize(
    ("kind", "subject", "reviewer"),
    [("s", "has.dot", ""), ("s", "", ""), ("r", "GEO-1", ""), ("s", "space here", "")],
)
def test_bad_fields_are_refused_at_issue(kind, subject, reviewer) -> None:
    with pytest.raises(relay_link.RelayLinkError):
        relay_link.issue(SECRET, kind, subject, ttl_seconds=60, reviewer=reviewer)
