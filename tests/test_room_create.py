"""Pure unit tests for ``pepper_cli.room_create``."""

from __future__ import annotations

import json

import httpx
import pytest

from pepper_cli import room_create
from pepper_cli.api_client import ApiError, UpgradeRequiredError


def test_validate_room_name() -> None:
    assert room_create.validate_room_name("  Trip planning  ") == ("Trip planning", None)
    assert room_create.validate_room_name("") == (None, room_create.ROOM_CREATE_NAME_REQUIRED)
    assert room_create.validate_room_name("   ") == (None, room_create.ROOM_CREATE_NAME_REQUIRED)
    assert room_create.validate_room_name(None) == (None, room_create.ROOM_CREATE_NAME_REQUIRED)


def test_is_direct_handle() -> None:
    assert room_create.is_direct_handle("ada@example.com") is True
    assert room_create.is_direct_handle("+1 (555) 123-4567") is True
    assert room_create.is_direct_handle("555-1234") is True
    assert room_create.is_direct_handle("@") is True
    assert room_create.is_direct_handle("Ada Lovelace") is False
    assert room_create.is_direct_handle("-------") is False
    assert room_create.is_direct_handle("123") is False


def test_resolve_contact_token_direct_handle_skips_search() -> None:
    called = False

    def search(_q: str) -> list[dict[str, object]]:
        nonlocal called
        called = True
        return []

    res = room_create.resolve_contact_token("ada@example.com", search)
    assert res == room_create.ContactMatch(
        handle="ada@example.com", error_kind="none", candidates=()
    )
    assert called is False


def test_resolve_contact_token_too_short_and_missing_fields() -> None:
    assert room_create.resolve_contact_token("a", lambda _q: []) == room_create.ContactMatch(
        handle=None, error_kind="too_short", candidates=()
    )
    assert (
        room_create.format_contact_error(
            "a\x1b[2J", room_create.ContactMatch(handle=None, error_kind="too_short", candidates=())
        )
        == "Enter at least 2 characters (or an email/phone) for 'a'."
    )

    # Entries missing handle or non-dict rows are filtered out.
    res = room_create.resolve_contact_token(
        "sam",
        lambda _q: [
            "bad",  # type: ignore[list-item]
            {"name": "No Handle"},
            {"name": "Blank Handle", "handle": "   "},
            {"handle": "sam@example.com"},
        ],
    )
    assert res == room_create.ContactMatch(handle=None, error_kind="not_found", candidates=())
    assert "No contact matches 'sam'" in room_create.format_contact_error("sam", res)


def test_resolve_contact_token_exact_prefix_and_ambiguous() -> None:
    contacts = [
        {"name": "Sam", "handle": "sam@example.com"},
        {"name": "Samantha", "handle": "samantha@example.com"},
    ]
    exact = room_create.resolve_contact_token("sam", lambda _q: contacts)
    assert exact == room_create.ContactMatch(
        handle="sam@example.com", error_kind="none", candidates=()
    )

    prefix = room_create.resolve_contact_token("sama", lambda _q: contacts)
    assert prefix == room_create.ContactMatch(
        handle="samantha@example.com", error_kind="none", candidates=()
    )

    ambiguous = room_create.resolve_contact_token("sa", lambda _q: contacts)
    assert ambiguous == room_create.ContactMatch(
        handle=None,
        error_kind="ambiguous",
        candidates=(("Sam", "sam@example.com"), ("Samantha", "samantha@example.com")),
    )
    assert (
        room_create.format_contact_error("sa", ambiguous)
        == "'sa' matches multiple contacts: Sam <sam@example.com>, Samantha <samantha@example.com>"
    )

    # Duplicate exact matches with missing name format bare handle without angle brackets.
    bare = room_create.resolve_contact_token(
        "",
        lambda _q: [
            {"name": "", "handle": "one@example.com"},
            {"name": None, "handle": "two@example.com"},
        ],
    )
    assert bare.error_kind == "ambiguous"
    assert bare.candidates == (("", "one@example.com"), ("", "two@example.com"))
    assert (
        room_create.format_contact_error("x", bare)
        == "'x' matches multiple contacts: one@example.com, two@example.com"
    )


def test_format_contact_error_sanitizes_control_chars() -> None:
    match = room_create.ContactMatch(
        handle=None,
        error_kind="ambiguous",
        candidates=(("Ada\nLovelace\x1b[31m", "ada@ex.com\r\n"),),
    )
    text = room_create.format_contact_error("ad\x00a", match)
    assert "\x1b" not in text
    assert "\n" not in text
    assert "\r" not in text
    assert "\x00" not in text
    assert "Ada Lovelace <ada@ex.com >" in text


def test_classify_create_exception_matches_cli_partition() -> None:
    assert (
        room_create.classify_create_exception(UpgradeRequiredError("upgrade", minimum_version="2"))
        == "fatal"
    )
    assert room_create.classify_create_exception(ApiError(401, "nope")) == "fatal"

    assert room_create.classify_create_exception(httpx.ConnectError("refused")) == "pre_send"
    assert room_create.classify_create_exception(httpx.ConnectTimeout("timeout")) == "pre_send"
    assert room_create.classify_create_exception(httpx.ProxyError("proxy down")) == "pre_send"

    for status in (100, 302, 400, 403, 404, 422, 429):
        assert room_create.classify_create_exception(ApiError(status, "err")) == "pre_send"

    assert room_create.classify_create_exception(httpx.PoolTimeout("pool")) == "unconfirmed"
    assert room_create.classify_create_exception(httpx.ReadTimeout("read")) == "unconfirmed"
    assert room_create.classify_create_exception(httpx.WriteTimeout("write")) == "unconfirmed"
    assert room_create.classify_create_exception(httpx.ReadError("drop")) == "unconfirmed"
    assert room_create.classify_create_exception(httpx.RemoteProtocolError("eof")) == "unconfirmed"
    for status in (200, 201, 500, 502, 503):
        assert room_create.classify_create_exception(ApiError(status, "bad")) == "unconfirmed"
    assert room_create.classify_create_exception(ValueError("bad json")) == "unconfirmed"
    assert (
        room_create.classify_create_exception(json.JSONDecodeError("err", "{", 0)) == "unconfirmed"
    )

    with pytest.raises(TypeError):
        room_create.classify_create_exception(TypeError("bug"))
    with pytest.raises(KeyError):
        room_create.classify_create_exception(KeyError("bug"))


def test_parse_create_response() -> None:
    assert room_create.parse_create_response("not a dict", fallback_name="Fallback") is None
    assert room_create.parse_create_response({}, fallback_name="Fallback") is None
    assert room_create.parse_create_response({"group_id": "   "}, fallback_name="Fallback") is None
    assert room_create.parse_create_response({"group_id": 123}, fallback_name="Fallback") is None
    assert (
        room_create.parse_create_response({"group_id": "\x1b[2J  "}, fallback_name="Fallback")
        is None
    )

    parsed = room_create.parse_create_response(
        {
            "group_id": "grp-1",
            "topic_id": "top-1",
            "display_name": "Trip\nPlan",
            "created": True,
        },
        fallback_name="Fallback",
    )
    assert parsed == room_create.CreateResponse(
        group_id="grp-1", topic_id="top-1", display_name="Trip Plan", created=True
    )

    # Blank display_name falls back; created=None coerces via bool() to False (matching cli.py).
    edge = room_create.parse_create_response(
        {
            "group_id": "grp-2",
            "topic_id": "   ",
            "display_name": "   ",
            "created": None,
        },
        fallback_name="Fallback",
    )
    assert edge == room_create.CreateResponse(
        group_id="grp-2", topic_id=None, display_name="Fallback", created=False
    )

    # Missing created defaults to True.
    missing_created = room_create.parse_create_response({"group_id": "grp-3"}, fallback_name="Solo")
    assert missing_created == room_create.CreateResponse(
        group_id="grp-3", topic_id=None, display_name="Solo", created=True
    )


def test_unconfirmed_message_matches_cli_wording() -> None:
    msg = room_create.room_create_unconfirmed_message("Trip", check_hint="'pepper rooms list'")
    assert msg == (
        "the room may or may not have been created. Check 'pepper rooms list' before running "
        "this again, or you may end up with two rooms named 'Trip'."
    )
