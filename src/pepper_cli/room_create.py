"""Pure validation, contact-matching, and error-classification helpers for room creation.

Shared by ``pepper rooms create`` in ``cli.py`` and the room-creation modal in ``tui/``
so neither duplicates handle heuristics, name matching, or pre-send vs. unconfirmed
error rules. Nothing here imports Textual, argparse, Rich, or touches stdout/stderr.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import httpx

from pepper_cli.api_client import ApiError, UpgradeRequiredError
from pepper_cli.terminal_text import sanitize_line

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

PHONE_PATTERN = re.compile(r"\+?(?=.*\d)[\d\s().-]{7,}")
PRE_SEND_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError)
MAX_ROOM_CONTACTS = 20

#: ``rooms create`` without a name, refused before any request is sent.
ROOM_CREATE_NAME_REQUIRED = (
    "a room needs a name: pass --name NAME, as in 'pepper rooms create --name \"Trip\"'. "
    "Anything after it is a person to invite, not the name. "
    "Email and text threads are created by the system, not by you."
)
#: ``rooms create`` with an empty person (an unset shell variable), refused before any request.
ROOM_CREATE_BLANK_PERSON = (
    "a person to invite can't be blank: leave it out to create a room with just you and "
    "Pepper, or give an email, phone or contact's name."
)


def room_create_unconfirmed_message(name: str, *, check_hint: str) -> str:
    """Warning when ``POST /api/v1/groups`` left the outcome unconfirmed."""
    return (
        f"the room may or may not have been created. Check {check_hint} before running "
        f"this again, or you may end up with two rooms named {name!r}."
    )


@dataclass(frozen=True)
class ContactMatch:
    """Outcome of resolving one contact token."""

    handle: str | None
    error_kind: Literal["none", "too_short", "not_found", "ambiguous"]
    candidates: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class CreateResponse:
    """Parsed subset of a ``POST /api/v1/groups`` 201 body."""

    group_id: str
    topic_id: str | None
    display_name: str
    created: bool


def match_by_name[T](
    value: str, items: Sequence[T], *, name_of: Callable[[T], str]
) -> tuple[T | None, list[T]]:
    """Case-insensitive name resolution shared by group/topic/contact lookups.

    An exact (case-insensitive) name match wins outright even if it is also
    a prefix of other names. Failing that, a *unique* case-insensitive
    prefix match wins. Returns ``(None, candidates)`` on no match (empty
    ``candidates``) or an ambiguous one (``len(candidates) > 1``) so the
    caller can print a "which one?" error without a second pass over
    ``items``.
    """
    lowered = value.lower()
    exact = [it for it in items if name_of(it).lower() == lowered]
    if len(exact) == 1:
        return exact[0], exact
    if len(exact) > 1:
        return None, exact
    prefix = [it for it in items if name_of(it).lower().startswith(lowered)]
    if len(prefix) == 1:
        return prefix[0], prefix
    return None, prefix


def validate_room_name(raw: str | None) -> tuple[str | None, str | None]:
    """Trim and validate a room name; returns ``(trimmed, None)`` or ``(None, error)``."""
    trimmed = (raw or "").strip()
    if not trimmed:
        return None, ROOM_CREATE_NAME_REQUIRED
    return trimmed, None


def is_direct_handle(person: str) -> bool:
    """True when ``person`` looks like an email address or phone number."""
    return "@" in person or bool(PHONE_PATTERN.fullmatch(person))


def resolve_contact_token(
    token: str, search_contacts: Callable[[str], list[dict[str, Any]]]
) -> ContactMatch:
    """Resolve one contact token: direct handles pass through; names search Contacts."""
    if is_direct_handle(token):
        return ContactMatch(handle=token, error_kind="none", candidates=())
    raw = search_contacts(token)
    matches = [
        c
        for c in raw
        if isinstance(c, dict) and isinstance(c.get("handle"), str) and c["handle"].strip()
    ]
    if len(token) < 2 and not matches:
        return ContactMatch(handle=None, error_kind="too_short", candidates=())
    match, found = match_by_name(
        token, matches, name_of=lambda c: c["name"] if isinstance(c.get("name"), str) else ""
    )
    if match is not None:
        return ContactMatch(handle=match["handle"], error_kind="none", candidates=())
    if found:
        candidates = tuple(
            (c["name"] if isinstance(c.get("name"), str) and c["name"].strip() else "", c["handle"])
            for c in found
        )
        return ContactMatch(handle=None, error_kind="ambiguous", candidates=candidates)
    return ContactMatch(handle=None, error_kind="not_found", candidates=())


def format_contact_error(token: str, match: ContactMatch) -> str:
    """Human-readable inline error for an unresolved :class:`ContactMatch`."""
    safe_token = sanitize_line(token)
    if match.error_kind == "too_short":
        return f"Enter at least 2 characters (or an email/phone) for {safe_token!r}."
    if match.error_kind == "ambiguous":
        listing = ", ".join(
            f"{sanitize_line(n)} <{sanitize_line(h)}>" if n else sanitize_line(h)
            for n, h in match.candidates
        )
        return f"{safe_token!r} matches multiple contacts: {listing}"
    return f"No contact matches {safe_token!r} — try an email or phone."


def classify_create_exception(exc: Exception) -> Literal["fatal", "pre_send", "unconfirmed"]:
    """Partition exceptions from ``POST /api/v1/groups`` to match ``cmd_rooms_create``.

    ``UpgradeRequiredError`` and HTTP 401 are fatal. Connect/proxy failures and non-2xx
    statuses below 500 (including 429) are retry-safe (``"pre_send"``). All other
    ``httpx.RequestError`` (including ``PoolTimeout``), 5xx, unreadable 2xx, and
    ``ValueError``/``JSONDecodeError`` leave creation unconfirmed. Local programming
    errors such as ``TypeError`` and ``KeyError`` are re-raised instead of masked.
    """
    if isinstance(exc, UpgradeRequiredError) or (isinstance(exc, ApiError) and exc.status == 401):
        return "fatal"
    if isinstance(exc, PRE_SEND_ERRORS):
        return "pre_send"
    if isinstance(exc, ApiError):
        if exc.status < 500 and not (200 <= exc.status < 300):
            return "pre_send"
        return "unconfirmed"
    if isinstance(exc, (httpx.RequestError, ValueError)):
        return "unconfirmed"
    raise exc


def parse_create_response(body: object, *, fallback_name: str) -> CreateResponse | None:
    """Parse a ``POST /api/v1/groups`` body; returns ``None`` if ``group_id`` is missing/blank."""
    if not isinstance(body, dict):
        return None
    raw_gid = body.get("group_id")
    if not isinstance(raw_gid, str):
        return None
    group_id = sanitize_line(raw_gid).strip()
    if not group_id:
        return None
    raw_tid = body.get("topic_id")
    topic_id = sanitize_line(raw_tid).strip() if isinstance(raw_tid, str) else ""
    raw_name = body.get("display_name")
    display_name = sanitize_line(raw_name).strip() if isinstance(raw_name, str) else ""
    return CreateResponse(
        group_id=group_id,
        topic_id=topic_id or None,
        display_name=display_name or fallback_name,
        created=bool(body.get("created", True)),
    )
