"""HTTP client for Pepper's ``/api/v1/...`` surface.

This module is intentionally small and dependency-light. It is the
**de-facto API contract** that future iOS / Android ports will
reproduce: when you can't quite remember whether ``trajectory_id`` is
optional in the chat-send response, this file is the source of truth.

Two design rules drove the shape:

1. *Sync, not async.* The server side is asynchronous but the CLI is
   not a long-running event loop — one HTTP call per command. Sync
   ``httpx.Client`` avoids dragging an event loop into the call stack
   and keeps stack traces shallow when something fails.
2. *Raise on error, return data on success.* Each method returns a
   plain Python dict matching the server's response JSON (the server-
   side Pydantic models define the canonical schema). On a non-2xx response we raise
   :class:`ApiError` with the status + body so the CLI can render
   useful messages without parsing twice.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import email.utils
import importlib
import json as _json
import math
import os
import re as _re
import socket
import sys
import tempfile
import threading
import time
import uuid
import zipfile
import zlib
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, field
from typing import Any, NoReturn, Self, cast
from urllib.parse import quote, urlencode, urlsplit

import httpx

from pepper_cli._version import USER_AGENT, get_version
from pepper_cli.secret import SecretStr
from pepper_cli.terminal_text import CONTROL_CHAR_RE, sanitize_text, strip_sequences

#: Ordinary API request timeout (seconds). Chat streams may have long gaps
#: between frames while the agent works, so they get a separate read limit.
DEFAULT_TIMEOUT = 60.0

#: An agent member's token. It authenticates as the agent, not a Pepper account, so it reaches
#: only the room routes (and a room's notes, named with ``?principal=``).
AGENT_TOKEN_PREFIX = "pep_agt_"
DEFAULT_CHAT_STREAM_READ_TIMEOUT = 600.0
#: Longest the agent event stream may go without a byte before the read is
#: abandoned and the caller reconnects. The server sends a ``: ping`` comment
#: about every 15 s while idle, so a minute of silence means a dead connection.
FEED_STREAM_READ_TIMEOUT = 60.0

#: Fallback output filename for ``ApiClient.download_takeout`` when the
#: caller didn't pass ``--out`` and the server's response somehow lacks
#: a ``Content-Disposition`` header (shouldn't happen against a real
#: server — the route always sets one — but a fallback here means a
#: malformed/mocked response still lands somewhere sensible).
DEFAULT_TAKEOUT_FILENAME = "pepper-takeout.zip"


class ProxyEnvironmentError(Exception):
    """``httpx`` could not build a client from the proxy environment.

    Raised by :func:`make_http_client` when ``HTTP_PROXY``/``HTTPS_PROXY``/``ALL_PROXY`` or a
    ``NO_PROXY`` entry is malformed. The message names the variables (and, for ``NO_PROXY``, the
    position of the bad entry) and never carries their values: a proxy URL can hold a
    password, and a ``NO_PROXY`` entry can be one pasted in by mistake.
    """


#: Every spelling of the proxy variables ``httpx`` reads through ``urllib``.
_PROXY_ENV_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")

#: Serializes every client construction against the temporary proxy environment
#: ``_no_proxy_entry_builds`` installs while probing one entry (#419): httpx reads
#: the proxy variables when a client is built and the environment is process-wide,
#: so an unserialized construction in another thread could observe the probe's
#: half-swapped values and route through the wrong proxy (or none). Reentrant
#: because the probe runs on the error path of a construction already holding it.
_PROXY_ENV_LOCK = threading.RLock()


def _client_builds() -> bool:
    """Whether ``httpx`` accepts the current proxy environment."""
    with _PROXY_ENV_LOCK:
        try:
            httpx.Client().close()
        except (httpx.InvalidURL, ValueError):
            return False
    return True


def _no_proxy_entry_builds(entry: str) -> bool:
    """Whether ``entry`` alone, as the whole ``NO_PROXY``, builds a client.

    Every other proxy variable is hidden meanwhile, so a malformed ``HTTPS_PROXY`` is not
    blamed on the entry; the environment is restored before returning. (On Windows the
    environment is case-insensitive, so ``NO_PROXY`` and ``no_proxy`` are one variable; the
    save and restore below work either way.) The whole swap runs under
    :data:`_PROXY_ENV_LOCK`, so no other thread can construct a client mid-swap.
    """
    with _PROXY_ENV_LOCK:
        saved = {key: value for key, value in os.environ.items() if key.upper() in _PROXY_ENV_NAMES}
        for key in saved:
            del os.environ[key]
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = entry
        try:
            return _client_builds()
        finally:
            for key in ("NO_PROXY", "no_proxy"):
                os.environ.pop(key, None)
            os.environ.update(saved)


def _malformed_no_proxy_entries() -> list[str]:
    """Where the ``NO_PROXY``/``no_proxy`` entries ``httpx`` cannot parse sit, as
    ``"NO_PROXY entry 2"`` labels: the variable and the 1-based position, never the value."""
    found: list[str] = []
    # On Windows the two spellings are one variable; read it once.
    names = ("NO_PROXY",) if os.name == "nt" else ("NO_PROXY", "no_proxy")
    for name in names:
        raw = os.environ.get(name)
        if not raw:
            continue
        for position, part in enumerate(raw.split(","), start=1):
            entry = part.strip()
            if entry and not _no_proxy_entry_builds(entry):
                found.append(f"{name} entry {position}")
    return found


def make_http_client(
    *,
    timeout: float,
    client_factory: Callable[..., httpx.Client] | None = None,
    **client_kwargs: Any,
) -> httpx.Client:
    """An ``httpx.Client`` built from the proxy environment, or :class:`ProxyEnvironmentError`.

    ``httpx`` parses the proxy environment when the client is built and raises
    ``httpx.InvalidURL`` (not a ``RequestError``) on a bad value, such as the ``NO_PROXY``
    entry ``[fe80::1]``. Nothing is skipped: a ``NO_PROXY`` entry is an instruction to reach a
    host directly, and dropping it would send that host's requests, bearer token included,
    through the proxy the user excluded. So the command stops, and the error names the
    variable (and the bad entry's position) without its value.

    Construction (and the entry probe on the error path) runs under
    :data:`_PROXY_ENV_LOCK`, so the probe's temporary environment can never be
    observed by a client built in another thread. Extra keyword arguments pass
    through to the client (headers, transport, event hooks, and so on).
    ``client_factory`` builds it (default ``httpx.Client``), for callers that
    need an ``httpx.Client`` subclass such as the article reader's pinned
    client; it runs under the same lock, so every client construction path is
    serialized.
    """
    factory = client_factory or httpx.Client
    with _PROXY_ENV_LOCK:
        try:
            return factory(timeout=timeout, **client_kwargs)
        except (httpx.InvalidURL, ValueError) as exc:
            bad_entries = _malformed_no_proxy_entries()
            if bad_entries:
                msg = (
                    "Couldn't set up the HTTP client: "
                    f"{', '.join(bad_entries)} cannot be parsed. Fix or remove that entry (it "
                    "names a host to reach without the proxy, so it is not skipped), or unset "
                    "NO_PROXY/no_proxy."
                )
            else:
                msg = (
                    "Couldn't set up the HTTP client: a proxy setting is malformed. Check "
                    "HTTP_PROXY, HTTPS_PROXY, ALL_PROXY and NO_PROXY/no_proxy "
                    "(and unset the bad one)."
                )
            raise ProxyEnvironmentError(msg) from exc


def _within(limit: float | None, budget: float | None) -> float | None:
    """``limit``, shortened to ``budget`` when one is given (``None`` is no limit)."""
    if budget is None:
        return limit
    return budget if limit is None else min(limit, budget)


def _response_socket(resp: httpx.Response) -> socket.socket | None:
    """The socket under a streaming response, or ``None`` when the transport has none to reach."""
    stream = resp.extensions.get("network_stream")
    if stream is None:
        return None
    try:
        sock = stream.get_extra_info("socket")
    except Exception:
        return None
    return sock if isinstance(sock, socket.socket) else None


def _shutdown_socket(sock: socket.socket) -> None:
    """Wake a read blocked on ``sock`` and close it.

    shutdown wakes a blocked recv on POSIX and sends FIN to the peer, while close alone
    does not wake a recv in another thread there. Windows does not end a pending recv on
    shutdown, only on closesocket, so the socket is closed too. The reader then sees an
    OSError, which httpx raises as ReadError.
    """
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    with contextlib.suppress(OSError):
        sock.close()


def _interrupt_response_read(resp: httpx.Response) -> None:
    """Interrupt a read blocked on ``resp`` from another thread, when it has a socket.

    A closed response may already have returned its socket to the shared pool for
    reuse by an unrelated request, so it must never be shut down here.
    """
    if resp.is_closed:
        return
    sock = _response_socket(resp)
    if sock is not None:
        _shutdown_socket(sock)


class _DeadlineCut:
    """Cut a streaming response's connection at a ``time.monotonic()`` deadline.

    A read timeout is per read, so a stream that delivers a frame just before the deadline
    gets the whole timeout again for the next read. This enforces one absolute end instead: a
    timer shuts down and closes the connection's socket at the deadline, which wakes a read
    blocked on it (on Windows only the close does), and :attr:`fired` tells the reader that the
    error it then sees is the deadline. A response
    with no socket to reach (a test transport, an unusual network stream) cannot be cut, so
    :meth:`ApiClient._stream_feed` also ends the stream at the first frame past the deadline,
    and the read timeout (already capped at the window's length) bounds a silent one.
    """

    def __init__(self, resp: httpx.Response, deadline: float | None) -> None:
        self.fired = False
        self._timer: threading.Timer | None = None
        if deadline is None:
            return
        sock = _response_socket(resp)
        if sock is None:
            return

        def cut() -> None:
            self.fired = True
            if not resp.is_closed:
                _shutdown_socket(sock)

        self._timer = threading.Timer(max(deadline - time.monotonic(), 0.0), cut)
        self._timer.daemon = True
        self._timer.start()

    def cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()


class ApiError(Exception):
    """HTTP error response from the server.

    Distinct from ``httpx.HTTPError`` so the CLI can catch the
    "Pepper said no" case separately from transport-level failures
    (DNS, connection refused, TLS error) where there's no body to
    surface. Carries the status code and the response body — both
    matter to the CLI: 401 means "log in again", 502 means "server
    hiccup, try again", everything else gets the body printed.

    ``detail`` is server text bound for the terminal (every ``except
    ApiError`` handler prints it, directly or as ``str(exc)``), so it is
    cleaned here, once, with :func:`~pepper_cli.terminal_text.sanitize_text`:
    escape sequences, control characters other than newline and tab, and
    invisible format characters are gone before any handler sees it.
    ``body`` stays exactly as received; it is for parsing, never printed.
    """

    def __init__(
        self,
        status: int,
        body: str,
        *,
        detail: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.status = status
        self.body = body
        #: Seconds a ``Retry-After`` header asked the client to wait, when it sent one.
        self.retry_after = retry_after
        detail = sanitize_text(detail) if detail is not None else None
        self.detail = detail
        msg = f"HTTP {status}"
        if detail:
            msg += f": {detail}"
        super().__init__(msg)

    @property
    def after_id(self) -> int | None:
        """The ``after_id`` a 503 from the agent events page carries after a ``start=head``
        read (``{"detail": ..., "after_id": N}``): the head that read found, which a retry must
        resume from. ``None`` for any other body."""
        try:
            body = _json.loads(self.body)
        except ValueError:
            return None
        value = body.get("after_id") if isinstance(body, dict) else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None


class UpgradeRequiredError(Exception):
    """A 426 from the server: this client version is no longer supported.

    Deliberately *not* an :class:`ApiError`: the many ``except ApiError``
    handlers in the CLI each map an error to one command's message, and none
    of them should swallow this. It propagates to :func:`pepper_cli.cli.main`,
    which prints ``message`` to stderr and exits non-zero. Never retried.
    """

    def __init__(self, message: str, minimum_version: str | None = None) -> None:
        self.message = message
        #: The oldest supported release, from the 426 body's ``minimum_version`` field.
        self.minimum_version = minimum_version
        super().__init__(message)


class ArtifactConflictError(ApiError):
    """A 412 from ``POST /api/v1/artifacts/{id}/edit`` — the ``If-Match``
    the caller sent no longer matches:
    someone else's write landed first. A subclass of :class:`ApiError`
    rather than a distinct type so a caller that only wants the generic
    "server said no" handling still catches it; ``pepper notes edit``'s
    conflict flow catches this specifically, before it would otherwise
    reach that generic handling.

    Carries the artifact's *current* body/etag/updated_at exactly as the
    412 response body did, so the CLI can diff and re-open without a
    second request.
    """

    def __init__(
        self,
        status: int,
        body: str,
        *,
        detail: str | None,
        current_body: str | None,
        current_etag: str | None,
        current_updated_at: str | None,
    ) -> None:
        super().__init__(status, body, detail=detail)
        self.current_body = current_body
        self.current_etag = current_etag
        self.current_updated_at = current_updated_at


class InvalidTakeoutArchiveError(ApiError):
    """A 2xx takeout response whose streamed body is not a readable ZIP archive (#534).

    A subclass of :class:`ApiError`, like :class:`ArtifactConflictError`, rather
    than a standalone exception, so the CLI's existing ``except ApiError``
    handling (``_run_personal`` and ``_fail_api``) reports it and exits 1
    instead of the failure leaking past as a traceback. ``status`` is the
    HTTP status actually received (a 2xx: the request succeeded, the body
    did not), ``body`` is empty because the body was streamed to disk and
    never held in memory, and ``detail`` states that nothing was replaced.
    """

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(status, "", detail=detail)


# MIRROR: src/pepper/api/groups/_bodies.py::AgentSelf
@dataclass(frozen=True)
class AgentSelf:
    """Response shape of ``GET /api/v1/groups/self`` (an agent token only)."""

    person_id: str
    display_name: str
    room_count: int
    #: The sponsoring person's display name; ``None`` when the agent has none.
    sponsor_display_name: str | None = None
    #: When the agent's token expires (ISO-8601 as the server wrote it); ``None`` if never.
    expires_at: str | None = None


# MIRROR: src/pepper/api/router.py::SeasonMark
@dataclass(frozen=True)
class SeasonMark:
    """Today's seasonal mark for the account (``Whoami.season``): a solstice, an equinox.

    ``key`` is the stable id, ``glyph`` the small emoji drawn beside the name, ``title`` the
    words it stands for. The server decides the day in the account's timezone and hemisphere.
    """

    key: str
    glyph: str
    title: str


def _season_mark(raw: object) -> SeasonMark | None:
    """``Whoami.season`` from the wire, or ``None`` when absent or not the shape we know.

    A server older than the field sends nothing; a malformed value is treated the same, because
    a seasonal glyph is never worth failing ``whoami`` over.
    """
    if not isinstance(raw, dict):
        return None
    key, glyph, title = raw.get("key"), raw.get("glyph"), raw.get("title")
    if not (isinstance(key, str) and isinstance(glyph, str) and isinstance(title, str)):
        return None
    return SeasonMark(key=key, glyph=glyph, title=title)


# MIRROR: src/pepper/api/router.py::WhoamiResponse
# This package deliberately doesn't depend on pepper-server — the
# pydantic model on the server has a plain-dataclass twin here so
# the iOS/Android port reference stays dep-light. Field changes here
# MUST land at the mirror site in the same PR.
@dataclass(frozen=True)
class Whoami:
    """Response shape of ``GET /api/v1/whoami``.

    Mirrors the server's ``WhoamiResponse`` Pydantic model. Kept as a
    plain dataclass rather than re-using pydantic — the CLI's runtime
    just needs attribute access, and avoiding pydantic keeps the
    dependency tree tight for the iOS/Android port reference.
    """

    user_id: str
    email: str | None
    display_name: str
    timezone: str | None
    #: Every source-account id ever merged into this one (direct or
    #: chained). Always present; empty when this user was never a merge
    #: target.
    merged_from: list[str] = field(default_factory=list)
    #: The account's date order and clock, normalized server-side.
    #: Defaulted so a server older than the field still parses.
    date_format: str = "mdy"
    time_format: str = "12h"
    #: The caller's groups *person* id (what group messages carry in ``mentions`` and
    #: ``author_person_id``), distinct from ``user_id``. ``None`` when the server does not
    #: know it or is older than the field.
    person_id: str | None = None
    #: Today's seasonal mark (a solstice, an equinox) in the account's timezone; ``None`` on
    #: an ordinary day, when the account has seasonal marks off, or from an older server.
    season: SeasonMark | None = None


# MIRROR: src/pepper/api/router.py::SkillSummary
# Same dual-definition rule as Whoami above — keep the field list in
# sync with the server's pydantic twin.
@dataclass(frozen=True)
class SkillSummary:
    """One entry from ``GET /api/v1/skills``.

    Mirrors the server's ``SkillSummary`` Pydantic model. Used by the
    REPL to build its slash-command completer and by ``pepper skills
    list``; the full skill body isn't part of the wire shape — fetch
    one skill with :meth:`ApiClient.get_skill` when you need it.
    ``builtin`` distinguishes Pepper's shared built-ins (editing one
    means creating a same-named override) from the user's own rows.
    """

    name: str
    description: str
    builtin: bool = False


# MIRROR: src/pepper/skills/router.py::SkillRead
# Plain-dataclass twin of the server's full skill shape (the CLI never
# depends on pepper-server). Field changes there MUST land here in the
# same PR. ``id``/``created_at``/``updated_at`` are deliberately
# dropped — the editor round-trip doesn't need them.
@dataclass(frozen=True)
class SkillDetail:
    """Full skill from ``GET /api/v1/skills/{name}``.

    ``model`` / ``toolsets`` / ``max_tool_rounds`` are the optional
    frontmatter extras; ``builtin`` marks a shared built-in served by
    the read-only fall-back (PUT/DELETE on it 404 — create an override
    instead).
    """

    name: str
    description: str
    body: str
    model: str | None
    toolsets: tuple[str, ...]
    max_tool_rounds: int | None
    builtin: bool


def _skill_detail_from_dict(row: dict) -> SkillDetail:
    what = "skill"
    row = _wire_row(row, what)
    return SkillDetail(
        name=_wire_get(row, "name", what, str),
        description=_wire_get(row, "description", what, str),
        body=_wire_get(row, "body", what, str),
        model=row.get("model"),
        toolsets=tuple(_optional_list(row, "toolsets", what)),
        max_tool_rounds=row.get("max_tool_rounds"),
        builtin=bool(row.get("builtin", False)),
    )


# MIRROR: src/pepper/api/group_skills.py::RoomSkillRow
# Same dual-definition rule as Whoami above — keep the field list in
# sync with the server's pydantic twin.
@dataclass(frozen=True)
class RoomSkill:
    """One skill shared with a room, from ``GET /api/v1/groups/{id}/skills``.

    A room never owns a skill: this is a *grant* — a live reference to a
    skill one of its members owns (or a built-in one, which a room owner can
    grant; ``builtin`` marks those) — and ``id`` is the **grant's** id, which
    is what show and revoke are addressed by. Two members can each share a
    skill of the same name, so ``name`` alone does not pick a row.

    ``state`` is ``"active"`` (a room turn can run it), ``"inactive"`` (it
    declares a toolset a room cannot run — ``ungrantable_toolsets`` names
    them) or ``"shadowed"`` (an earlier same-named grant wins).
    ``granted_by`` is a display name, ``None`` when that account is gone.
    ``can_revoke`` is the server's answer for this caller: their own skill,
    or a room they manage.
    """

    id: str
    name: str
    description: str
    granted_by: str | None
    owner_is_you: bool
    builtin: bool
    toolsets: tuple[str, ...]
    state: str
    ungrantable_toolsets: tuple[str, ...]
    can_revoke: bool


# MIRROR: src/pepper/api/group_skills.py::RoomSkillDetail
@dataclass(frozen=True)
class RoomSkillDetail:
    """``GET /api/v1/groups/{id}/skills/{grant_id}``: the row plus the skill
    itself, as the :class:`SkillDetail` ``get_skill`` answers — so the same
    code renders it as SKILL.md."""

    row: RoomSkill
    skill: SkillDetail


def _skill_summary_from_dict(row: dict) -> SkillSummary:
    what = "skill"
    row = _wire_row(row, what)
    return SkillSummary(
        name=_wire_get(row, "name", what, str),
        description=_wire_get(row, "description", what, str),
        builtin=bool(row.get("builtin", False)),
    )


def _room_skill_from_dict(row: dict) -> RoomSkill:
    what = "room skill"
    row = _wire_row(row, what)
    return RoomSkill(
        id=_wire_get(row, "id", what, str),
        name=_wire_get(row, "name", what, str),
        description=_wire_get(row, "description", what, str),
        granted_by=row.get("granted_by"),
        owner_is_you=bool(row.get("owner_is_you", False)),
        builtin=bool(row.get("builtin", False)),
        toolsets=tuple(_optional_list(row, "toolsets", what)),
        state=row.get("state", "active"),
        ungrantable_toolsets=tuple(_optional_list(row, "ungrantable_toolsets", what)),
        can_revoke=bool(row.get("can_revoke", False)),
    )


# MIRROR: src/pepper/api/groups.py::agent_events_stream
# MIRROR: src/pepper/api/groups.py::room_events_stream
# MIRROR: src/pepper/api/groups.py::topic_events_stream
# (SSE routes; frames are not described by the snapshot)
@dataclass(frozen=True)
class FeedFrame:
    """One SSE frame from ``GET /api/v1/groups/events/stream`` (an agent member's
    event feed), or from one of its scoped forms,
    ``GET /api/v1/groups/{gid}/events/stream`` and
    ``GET /api/v1/groups/{gid}/topics/{tid}/events/stream``.

    ``kind`` is the frame's ``event:`` line: ``"cursor"`` (``payload`` is
    ``{"cursor": N}``, a resume point past events the agent was not in scope
    for, or ``{"cursor": N, "head": true}``, the live edge an honored
    ``start=head`` reports), ``"error"`` (``payload`` is
    ``{"error": slug, "retry": bool}`` and the server closes after it),
    ``"scope"`` (scoped streams only: the first data frame, see
    :class:`WatchScope`), or an event kind such as ``"message.created"``
    (``payload`` is the event: ``id``, ``kind``, ``group_id``, ``person_id``,
    ``payload``, ``created_at``, and on a scoped stream ``room_id``).

    ``"comment"`` (empty ``payload``) stands for an SSE comment line, the
    server's ``: connected`` / ``: ping`` heartbeat: it carries nothing to act
    on but tells the caller the connection is healthy. A ``: ping`` is also the
    replay boundary: the server sends one only while it has nothing past the
    caller's position, so the first ping after connecting means the stream has
    caught up. A ``cursor`` frame is not a boundary: it can arrive mid-replay,
    or not at all. A ``start=head`` stream opens with its head ``cursor`` frame
    (after ``scope``) before any event or ping, and that frame alone carries
    ``"head": true``: replay skip cursors stay plain.

    ``id`` is the frame's SSE ``id:``: for an event frame the event id, for a
    ``cursor`` frame the cursor, ``None`` on ``error`` and ``scope``. Either
    of the first two is a valid ``Last-Event-ID`` to resume after.

    ``malformed`` is ``None`` on every frame the parser could read. On a frame it could not
    (data that is not a JSON object, a malformed ``id:``, a position with no data, a line past
    :data:`MAX_SSE_LINE_BYTES`, a frame with more than :data:`MAX_SSE_FIELDS` fields, or a
    frame past :data:`MAX_SSE_FRAME_BYTES`) it is a short, payload-free description of the
    problem and ``payload`` is empty. ``id`` is the frame's position for a frame that was read
    but could not be delivered (a bad body, a bad id, a position with no data). A line, field
    or frame-size overflow hands over no position even when the frame carried an ``id:``,
    because its payload was never kept: committing that id would skip an event the caller never
    saw. The frame is never an event: a caller moves its cursor past ``id`` (when there is
    one), says that it skipped a frame, and delivers nothing from it. Skipping it, rather than
    failing the connection, is what keeps one bad frame from stalling a watch: a reconnect
    would resume before it and read it again, forever.
    """

    kind: str
    id: int | None
    payload: dict[str, Any]
    malformed: str | None = None


# MIRROR: src/pepper/gateway/channels/groups_service/agent_feed.py::scope_frame
# (the ``scope`` frame's data; SSE frames are not described by the snapshot)
@dataclass(frozen=True)
class WatchScope:
    """What a scoped event stream says it resolved, before it sends any event.

    ``requested_room_id`` is the room id the client put in the path.
    ``room_id`` is the room the stream is actually scoped to: the same id,
    unless the requested room was merged into another, in which case it is
    the surviving room. ``service_group_id`` is the id event frames carry as
    ``group_id``. ``topic_id`` is ``None`` for a room-scoped stream.
    ``agent_person_id`` is the agent's own person id in the groups service.
    """

    room_id: str
    requested_room_id: str
    service_group_id: str
    topic_id: str | None
    agent_person_id: str


#: The ``v`` a ``scope`` frame must carry for :func:`watch_scope_from_frame`
#: to read it. A different version is a frame this client does not understand.
WATCH_SCOPE_VERSION = 1


def watch_scope_from_frame(frame: FeedFrame) -> WatchScope | None:
    """The :class:`WatchScope` a ``scope`` frame carries, or ``None`` when the
    frame is not a ``scope`` frame this client can read (another kind, another
    ``v``, a missing or non-string id). ``None`` is never a scope to trust."""
    if frame.kind != "scope" or frame.payload.get("v") != WATCH_SCOPE_VERSION:
        return None
    data = frame.payload
    ids = [data.get(k) for k in ("room_id", "requested_room_id", "service_group_id")]
    agent = data.get("agent_person_id")
    topic = data.get("topic_id")
    if not all(isinstance(v, str) and v for v in [*ids, agent]):
        return None
    if topic is not None and not (isinstance(topic, str) and topic):
        return None
    return WatchScope(
        room_id=data["room_id"],
        requested_room_id=data["requested_room_id"],
        service_group_id=data["service_group_id"],
        topic_id=topic,
        agent_person_id=data["agent_person_id"],
    )


# MIRROR: src/pepper/api/router.py::chat_send
# (SSE path of the chat route; frames are not described by the snapshot)
@dataclass(frozen=True)
class StreamEvent:
    """One SSE frame from ``POST /api/v1/chat/send`` (SSE path).

    ``kind`` is the SSE ``event:`` line value — one of:

    - ``"model_thought"`` — a *fragment* of a thought, of any size:
      a whole paragraph on the Gemini backend, a single token on the
      OpenAI and Anthropic ones. ``payload`` carries ``{"text": "..."}``.
      A client appends it to the thought it has open; it is never a whole
      thought and never marks a boundary.
    - ``"model_thought_block"`` — the terminal frame for one thought, whose
      ``payload`` ``{"text": "..."}`` is the assembled thought (the same text
      the trajectory stores). Exactly one arrives per thought on every
      backend, so this — not the shape of the fragments — is what closes a
      thought.
    - ``"retry_attempt"`` — the generation was abandoned by a transient
      provider failure and is being re-run. No payload; drop the
      thought accumulated so far, since the abandoned attempt sends no block.
    - ``"tool_call"`` — model invoked a tool. ``payload`` matches the
      server's ``_event_payload_for_sse`` output (``{"name", "args",
      ...}``).
    - ``"tool_result"`` — tool returned. ``payload`` carries
      ``{"name", "status", "text", "latency_ms", "error", ...}``.
    - ``"status_phrase"`` — a short loading phrase for a status line while the
      turn runs, ``{"text": "..."}``. The server sends one at stream open and
      another whenever a few seconds pass with no other frame. Purely
      cosmetic; an older server never sends it.
    - ``"client_tools"`` — which of the tools this client declared the
      server accepted, and why it dropped the rest. ``payload`` carries
      ``{"accepted": [{"name", "exposed_name"}], "rejected": [{"name",
      "reason"}], "manifest_reason": str | None}``. Informational.
    - ``"client_tool_call"`` — the server is asking **this process** to run
      one of the tools it declared. ``payload`` carries ``{"call_id",
      "name", "exposed_name", "arguments", "deadline_ms"}``, and the answer
      goes back out of band via :meth:`ApiClient.post_tool_result` before
      ``deadline_ms`` elapses. The only frame in this list that is a request
      rather than a notification; ignoring it costs the turn that tool.
    - ``"error"`` — terminal failure (model error, policy denial).
      ``payload`` is ``{"kind": "error"|"denied", "message": "..."}``.
      No further events follow.
    - ``"reply"`` — terminal success. ``payload`` mirrors
      :class:`ChatReply` field-for-field (``reply``, ``trajectory_id``,
      ``user_message_id``, ``assistant_message_id``, ``steps``, and the
      optional ``client_message_id`` / ``replayed`` that an older server omits;
      the payload is passed through unparsed). No further events follow.

    Unknown ``kind`` values pass through unchanged so a forward-
    compatible client (or one talking to a newer server) sees novel
    events without crashing.
    """

    kind: str
    payload: dict[str, Any] = field(default_factory=dict)


# MIRROR: src/pepper/api/router.py::TrajectoryRef
@dataclass(frozen=True)
class TrajectoryRef:
    """Header row for a single trajectory.

    Mirrors the server's ``TrajectoryRef`` Pydantic model. ``meta``
    carries the system-stamped commit SHA + dirty flag, mirrored from
    the agent-token export endpoint so the CLI's render can match the
    bash-script fallback exactly.
    """

    id: str
    user_id: str
    channel: str
    #: Which conversation the turn belongs to; ``None`` for turns that
    #: predate the column. Rendered because a mechanism is transport, so
    #: ``channel`` no longer tells you which conversation this is.
    conversation_key: str | None = None
    created_at: str = ""
    closed_at: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


# MIRROR: src/pepper/api/router.py::TrajectoryEventRef
@dataclass(frozen=True)
class TrajectoryEvent:
    """One row from ``trajectory_events``.

    ``payload`` is opaque — its shape varies per ``event_type``, and
    the CLI doesn't try to type it.
    """

    id: str
    seq: int
    event_type: str
    payload: dict[str, Any]
    created_at: str


# MIRROR: src/pepper/api/router.py::TrajectoryDetailResponse
@dataclass(frozen=True)
class TrajectoryDetail:
    """Bundled trajectory + events for ``GET /api/v1/trajectories/{id}``."""

    trajectory: TrajectoryRef
    events: list[TrajectoryEvent]


# MIRROR: src/pepper/api/router.py::TrajectoryListEntry
@dataclass(frozen=True)
class TrajectoryListEntry:
    """One row in ``GET /api/v1/trajectories``."""

    id: str
    channel: str
    created_at: str
    closed_at: str | None
    meta: dict[str, Any]
    event_count: int
    first_user_message: str | None
    group_id: str | None
    group_name: str | None


# MIRROR: src/pepper/api/router.py::EmailDraftCardEntry
@dataclass(frozen=True)
class DraftCard:
    """One outbound draft Pepper staged in a turn: an email, or a calendar suggestion to an
    organizer. Nothing leaves until the user sends it (:meth:`ApiClient.send_draft`)."""

    draft_id: str
    to: str
    subject: str
    body: str
    #: The account it leaves from: the user's own label for it, or its address.
    account: str = ""
    account_email: str = ""
    #: ``[id, label]`` per account the draft could go from.
    accounts: list[list[str]] = field(default_factory=list)
    sent: bool = False

    @property
    def sends_from(self) -> str:
        """The account a send leaves from, named only when there are several, as the web card."""
        return (self.account or self.account_email) if len(self.accounts) > 1 else ""


def draft_cards_from(raw: object) -> list[DraftCard]:
    """The ``drafts`` list of a reply or history row; see :func:`parse_draft_cards`, which also
    says how many drafts were skipped as malformed."""
    return parse_draft_cards(raw)[0]


def parse_draft_cards(raw: object) -> tuple[list[DraftCard], int]:
    """The ``drafts`` list of a reply or history row, and how many malformed drafts were left
    out. A draft with no id, or that is not an object, is skipped and not counted (nothing could
    be sent from it, as before). A card's ``accounts`` is checked against the wire contract, a
    list of ``[id, label]`` string pairs (a longer entry keeps its first two): a draft whose
    ``accounts`` is malformed is left out and counted, rather than shown with an account choice
    that may be wrong. One bad draft never costs the others, or the reply or row it came with;
    the caller says how many were left out."""
    cards: list[DraftCard] = []
    skipped = 0
    for d in raw if isinstance(raw, list) else []:
        if isinstance(d, dict) and d.get("draft_id"):
            try:
                accounts = _draft_accounts(d)
            except ApiError:
                skipped += 1
                continue
            cards.append(
                DraftCard(
                    draft_id=str(d["draft_id"]),
                    to=str(d.get("to") or ""),
                    subject=str(d.get("subject") or ""),
                    body=str(d.get("body") or ""),
                    accounts=accounts,
                    account=str(d.get("account") or ""),
                    account_email=str(d.get("account_email") or ""),
                    sent=d.get("sent") is True,
                )
            )
    return cards, skipped


def _draft_accounts(draft: dict[str, Any]) -> list[list[str]]:
    """The ``[id, label]`` pairs of a draft card's ``accounts``; absent or ``null`` is none."""
    raw = draft.get("accounts")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _malformed("draft accounts is not a list")
    accounts: list[list[str]] = []
    for entry in raw:
        if (
            not isinstance(entry, list)
            or len(entry) < 2
            or not all(isinstance(x, str) for x in entry[:2])
        ):
            raise _malformed("draft account entry is not an [id, label] string pair")
        accounts.append(entry[:2])
    return accounts


# MIRROR: src/pepper/api/router.py::ChatHistoryEntry
@dataclass(frozen=True)
class ChatHistoryEntry:
    """One row of ``GET /api/v1/chat/history`` — today's live Pepper thread.

    Only the fields the terminal UI reads. ``role`` is ``"user"`` or
    ``"assistant"``; ``created_at`` is raw UTC ISO-8601 (``Z`` suffix), so a
    client localizes it itself. The mail, brief and schedule-proposal cards the server
    also sends are not mirrored; ``drafts`` is, since a draft waits for a send.
    """

    id: str
    role: str
    text: str
    channel: str
    created_at: str
    attachments: list[dict[str, Any]] = field(default_factory=list)
    reactions: list[dict[str, Any]] = field(default_factory=list)
    #: The turn this row belongs to. The server links a user row and writes its reply with the
    #: same id in one transaction. A row written outside a chat turn (a reminder, a scheduled
    #: announcement) has none or its own.
    trajectory_id: str | None = None
    #: The ``client_message_id`` the sender gave this message (user rows only; ``None`` on an
    #: assistant row, a row sent without one, or a server that predates the field).
    client_message_id: str | None = None
    #: Drafts this turn staged (assistant rows), oldest first.
    drafts: list[DraftCard] = field(default_factory=list)
    #: Drafts on this row left out of ``drafts`` because they were malformed
    #: (:func:`parse_draft_cards`), for the caller to mention.
    skipped_drafts: int = 0


class ChatHistory(list[ChatHistoryEntry]):
    """``GET /api/v1/chat/history``'s rows, oldest first, plus ``skipped``: how many rows were
    left out because they were malformed. A plain list otherwise."""

    skipped: int = 0


# MIRROR: src/pepper/gateway/channels/client_api/adapter.py::ChatSendResponse
# Same dual-definition rule as the other ``/api/v1`` payload shapes.
@dataclass(frozen=True)
class ChatReply:
    """Response shape of ``POST /api/v1/chat/send`` (JSON path).

    Mirrors the server's ``ChatSendResponse``. The reply is raw
    markdown — the CLI renders it locally via
    :mod:`pepper_cli.render`. ``trajectory_id`` is nullable because
    a denied / errored turn never minted one (the SSE branch handles
    this differently, but the JSON branch surfaces those errors as
    :class:`ApiError` before they ever produce a reply).
    """

    reply: str
    trajectory_id: str | None
    user_message_id: str
    assistant_message_id: str
    steps: list[dict[str, Any]]
    #: Why a declared ``client_tools`` manifest was not honoured, or ``None``
    #: when none was declared. Always set on this path when one *was*:
    #: client tools need the streaming path, which is why ``--root`` makes
    #: ``pepper chat`` stream even for a one-shot message.
    client_tools_ignored: str | None = None
    #: The ``client_message_id`` the request carried, echoed back; ``None`` when the request
    #: carried none or the server predates the field. The CLI does not send one yet.
    client_message_id: str | None = None
    #: ``True`` when the server answered a duplicate send from the original turn's stored
    #: reply instead of running a new turn. ``False`` on a fresh turn or an older server.
    replayed: bool = False


# MIRROR: src/pepper/api/router.py::TodoPerson
@dataclass(frozen=True)
class TodoPerson:
    """Who an ask is from or to: the server's ``{user_id, label}`` on a ``TodoEntry``.

    ``label`` is display text the asker's record carries; it is data, never an
    instruction, and is shown through the sanitising renderer. Both are nullable on the
    wire (a person with no account, a record with no display name) and stay ``None``
    here; the renderer supplies the display fallback."""

    user_id: str | None
    label: str | None


# Nested in ``TodoEntry.next_action``; declared inline by the server, so nothing to mirror.
@dataclass(frozen=True)
class TodoNextAction:
    """A todo's GTD-style next action: the one concrete step that moves it on.

    ``by`` is ``"user"`` for text the person wrote and ``"model"`` for text Pepper wrote.
    The text is display data, shown through the sanitising renderer."""

    text: str
    by: str
    updated_at: str


# Nested in ``TodoEntry.next_action_suggestion``; likewise declared inline.
@dataclass(frozen=True)
class TodoNextActionSuggestion:
    """What Pepper proposes as the next action when the person's own text is already set;
    it replaces nothing until accepted (``todos edit --accept-suggestion``)."""

    text: str
    updated_at: str


# MIRROR: src/pepper/api/router.py::TodoEntry
# Same dual-definition rule as the other ``/api/v1`` payload shapes —
# keep the field list in sync with the server's pydantic twin.
@dataclass(frozen=True)
class TodoEntry:
    """One row from ``GET /api/v1/todos`` (and create/done/dismiss).

    Mirrors the server's ``TodoEntry``. Times are raw UTC ISO-8601
    strings (``due_date`` / ``created_at`` / ``done_at``); the CLI
    localizes ``due_date`` for display, unless ``due_is_date_only`` is
    ``true`` — then ``due_date`` is midnight UTC on a named day and must
    be shown as that bare day with no zone conversion. ``source`` is
    ``"user"`` or a producer name; ``source_ref`` is the producer's
    back-link (None for user todos). ``remind_at`` is the UTC instant of
    the todo's one pending reminder, or None.

    ``assignee`` and ``requested_by`` are set on an ask (a todo assigned to a
    room member): who it was asked of and who asked. Both are None on a plain
    todo. The ask's state (``pending``, ``declined``, ...) and a decline's
    reason ride in ``source_ref`` as display data.

    ``next_action`` and ``next_action_suggestion`` are None when the todo has none, and
    also when the server predates them and does not send the keys.
    """

    id: str
    title: str
    details: str | None
    status: str
    source: str
    priority: str | None
    due_date: str | None
    due_is_date_only: bool | None
    created_at: str
    done_at: str | None
    source_ref: dict[str, Any] | None
    remind_at: str | None = None
    assignee: TodoPerson | None = None
    requested_by: TodoPerson | None = None
    next_action: TodoNextAction | None = None
    next_action_suggestion: TodoNextActionSuggestion | None = None


class TodoList(list[TodoEntry]):
    """``GET /api/v1/todos`` rows, plus ``skipped``: how many rows were
    left out because they were malformed when ``skip_bad_rows=True``. A plain list otherwise."""

    skipped: int = 0


# Follows ``GET /api/v1/todos/rooms`` (the server model is named in ``ApiClient.list_room_todos``).
@dataclass(frozen=True)
class RoomTodos:
    """One room's section of ``GET /api/v1/todos/rooms``: its id, name and every item.

    The route's items are the stored to-do documents (``item_to_json``), not ``TodoEntry``
    rows: they carry no ``assignee``/``requested_by``. :func:`_room_todo_from_dict` reads an
    ask's two parties from ``source_ref`` the way the server's ``asks`` helpers do.
    """

    group_id: str
    name: str
    items: list[TodoEntry]


@dataclass(frozen=True)
class RoomTodosList:
    """``GET /api/v1/todos/rooms``: the rooms with todos, and whether the list is partial."""

    rooms: list[RoomTodos]
    #: The server could not read the caller's rooms: ``rooms`` is empty, not "no todos".
    degraded: bool = False


# MIRROR: src/pepper/api/scheduled_tasks.py::TaskSummary
# Same dual-definition rule as the other ``/api/v1`` payload shapes.
@dataclass(frozen=True)
class ScheduledTaskSummary:
    """One row from ``GET /api/v1/scheduled-tasks`` (and every write
    response) — a task's configuration.

    Times are raw UTC ISO-8601 strings; the CLI localizes at display
    time. ``destinations`` has three states and a client must not
    coalesce the last two: a list pins those destinations, ``[]`` is a
    deliberately silent task, and ``None`` inherits the user's
    notification preference.
    """

    id: str
    name: str
    description: str | None
    cron: str | None
    timezone: str | None
    destinations: list[str] | None
    active: bool
    one_shot: bool
    last_run_at: str | None
    next_run_at: str


# MIRROR: src/pepper/api/group_scheduled_tasks.py::RoomTaskSummary
@dataclass(frozen=True)
class RoomScheduledTaskSummary(ScheduledTaskSummary):
    """One row from ``GET /api/v1/groups/{id}/scheduled-tasks`` (and every
    room write response) — the summary plus what a room listing adds.

    On a room's task ``destinations`` being ``None`` means *the room's
    default*, not the reader's notification preference, so ``delivery`` is
    the server's own one-line answer and the thing to print.
    ``last_run_status`` is how the newest run ended; only the listing
    computes it, a write answers ``None``.
    """

    delivery: str
    last_run_status: str | None


# MIRROR: src/pepper/api/scheduled_tasks.py::RunEntry
@dataclass(frozen=True)
class ScheduledTaskRunEntry:
    """One row from ``GET /api/v1/scheduled-tasks/{id}/runs``.

    ``status`` is ``running`` / ``succeeded`` / ``error`` /
    ``interrupted`` — the raw stored value. The server deliberately
    doesn't compute a "stale" label for JSON clients, so a run left
    ``running`` past its lease is the caller's judgment to make.
    """

    id: str
    fired_at: str
    finished_at: str | None
    status: str
    error: str | None
    delivered_channels: list[str] | None
    trajectory_id: str | None
    reply_preview: str | None


# MIRROR: src/pepper/api/scheduled_tasks.py::TaskDetailResponse
@dataclass(frozen=True)
class ScheduledTaskDetail(ScheduledTaskSummary):
    """``GET /api/v1/scheduled-tasks/{id}`` — the summary plus the most
    recent fire, so a caller can show a task card in one round-trip.
    ``latest_run`` is ``None`` when the task has never fired.

    The ``group_*`` fields are filled only for a *room* task (the room
    detail route): the room's name, its members' display names, and the
    server's own sentence for where the task delivers. A room task's
    ``destinations`` of ``None`` means the room's default, so
    ``group_delivery`` is the thing to print there."""

    latest_run: ScheduledTaskRunEntry | None
    group_name: str | None = None
    group_members: list[str] = field(default_factory=list)
    group_delivery: str | None = None


# MIRROR: src/pepper/api/scheduled_tasks.py::ThreadMessageEntry
@dataclass(frozen=True)
class ScheduledTaskMessage:
    """One row from ``GET /api/v1/scheduled-tasks/{id}/thread`` — a
    message in the task's own conversation, oldest first within a page."""

    id: str
    role: str
    text: str
    channel: str
    trajectory_id: str | None
    created_at: str
    attachments: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Research projects (``/api/v1/research-projects``)
#
# Mirrors src/pepper/api/research_projects.py, the personal read routes
# (``planning/research-projects.md``). Every shape is a typed response model, so the
# contract test checks each field below against the snapshot. An optional field the server
# omits reads as ``None``; a required one missing is a malformed response (``_fields``); an
# unknown one is ignored.
# ---------------------------------------------------------------------------


# MIRROR: src/pepper/api/research_projects.py::ResearchPersonOut
@dataclass(frozen=True)
class ResearchPerson:
    user_id: str
    name: str


# MIRROR: src/pepper/api/research_projects.py::ResearchScheduleOut
@dataclass(frozen=True)
class ResearchSchedule:
    """A project's schedule. ``delivery_topic_id`` is the room topic scheduled runs post to;
    ``None`` is a personal project or the room's default delivery. An older server leaves the
    field out: ``delivery_topic_reported`` is then False (it is not a wire field)."""

    cron: str | None
    timezone: str | None
    active: bool
    delivery_topic_id: str | None

    delivery_topic_reported = True  # class attribute, not a dataclass field


# MIRROR: src/pepper/api/research_projects.py::ResearchLastIterationOut
@dataclass(frozen=True)
class ResearchLastIteration:
    id: str
    status: str
    started_at: str
    finished_at: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchInflightRunOut
@dataclass(frozen=True)
class ResearchInflightRun:
    id: str
    status: str
    requested_at: str
    requested_by: ResearchPerson | None


# MIRROR: src/pepper/api/research_projects.py::ResearchQuestionOut
@dataclass(frozen=True)
class ResearchQuestion:
    id: str
    text: str


# MIRROR: src/pepper/api/research_projects.py::ResearchFilterOut
@dataclass(frozen=True)
class ResearchFilter:
    text: str
    author_user_id: str | None
    author_name: str | None
    set_at: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchOwnerOut
@dataclass(frozen=True)
class ResearchOwner:
    kind: str
    id: str


# MIRROR: src/pepper/api/research_projects.py::ResearchProjectSummary
@dataclass(frozen=True)
class ResearchProjectSummary:
    """One row of ``GET /api/v1/research-projects``. A queued or running manual run is
    ``inflight_run``; times are raw UTC ISO-8601 strings."""

    id: str
    name: str
    status: str
    delivery_policy: str
    brief_snippet: str
    skill: str
    scheduled_task_id: str | None
    schedule: ResearchSchedule | None
    last_iteration: ResearchLastIteration | None
    inflight_run: ResearchInflightRun | None
    created_at: str


# MIRROR: src/pepper/api/research_projects.py::ResearchProjectDetail
@dataclass(frozen=True)
class ResearchProjectDetail(ResearchProjectSummary):
    """``GET /api/v1/research-projects/{id}``: the summary plus brief, filters, ledger
    counts, pending steering and the report's open questions (``q1``..). ``pending_steering``
    is ``None`` when the server does not send it (an older server), so a renderer falls back to
    ``pending_steering_count``."""

    brief: str
    source_url: str | None
    filters: list[ResearchFilter]
    pending_steering_count: int
    item_counts: dict[str, int]
    report_artifact_id: str | None
    open_questions: list[ResearchQuestion]
    owner: ResearchOwner | None
    pending_steering: list[ResearchSteeringNote] | None


# MIRROR: src/pepper/api/research_projects.py::ResearchSteeringOut
@dataclass(frozen=True)
class ResearchSteeringNote:
    """One entry of a project detail's ``pending_steering``: a note waiting for the next run,
    oldest first. ``author_name`` is ``None`` when the server cannot name the author."""

    id: str
    text: str
    question_id: str | None
    author_user_id: str | None
    author_name: str | None
    created_at: str
    consumed_at: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchIterationOut
@dataclass(frozen=True)
class ResearchIteration:
    """One row of ``GET .../{id}/iterations``: what actually executed. ``trigger`` is
    ``manual`` or ``scheduled``; ``requested_by`` names who pressed run (manual only)."""

    id: str
    occurrence_key: str | None
    trigger: str
    requested_by: ResearchPerson | None
    run_id: str | None
    status: str
    started_at: str
    finished_at: str | None
    error: str | None
    source_failures: dict[str, Any] | None


# MIRROR: src/pepper/api/research_projects.py::ResearchChangelogOut
@dataclass(frozen=True)
class ResearchChangelogEntry:
    day: str
    text: str
    evidence_ids: list[str]
    iteration_id: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchReport
@dataclass(frozen=True)
class ResearchReport:
    """``GET .../{id}/report``: the report document (``body``, markdown) and the pieces
    the server parsed out of it."""

    artifact_id: str | None
    body: str
    summary: str
    current_recommendation: str
    open_questions: list[ResearchQuestion]
    changelog: list[ResearchChangelogEntry]
    collapsed_changelog: int
    updated_at: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchItemOut
@dataclass(frozen=True)
class ResearchItem:
    """One ledger row. ``seq`` is globally monotonic, not a per-project counter, so the CLI
    never shows it as a number to type (``planning/research-projects.md`` §5.2)."""

    id: str
    seq: int
    title: str
    state: str
    state_reason: str | None
    url: str | None
    summary: str | None
    first_seen_at: str
    state_changed_at: str


# MIRROR: src/pepper/api/research_projects.py::ResearchItemDetail
@dataclass(frozen=True)
class ResearchItemDetail(ResearchItem):
    source_type: str
    creator: str | None
    year: int | None
    published_at: str | None
    citations: list[Any]
    superseded_by: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchRunReceipt
@dataclass(frozen=True)
class ResearchRunReceipt:
    """``POST .../{id}/runs`` (202): the queued run to poll."""

    run_id: str
    project_id: str
    status: str
    requested_at: str


# MIRROR: src/pepper/api/research_projects.py::ResearchRunOut
@dataclass(frozen=True)
class ResearchRun:
    """A manual run receipt. ``status`` is ``queued``, ``running``, ``succeeded``, ``error``
    or ``interrupted``; the last three are terminal."""

    id: str
    status: str
    requested_by_user_id: str
    requested_at: str
    started_at: str | None
    finished_at: str | None
    attempts: int
    error: str | None


# MIRROR: src/pepper/api/research_projects.py::ResearchRunDetail
@dataclass(frozen=True)
class ResearchRunDetail(ResearchRun):
    """``GET .../{id}/runs/{run_id}``: the receipt, the iteration it produced (once it has
    started one) and the change-log lines that iteration wrote."""

    iteration: ResearchIteration | None
    changelog: list[ResearchChangelogEntry]


# MIRROR: src/pepper/api/research_projects.py::ResearchSteeringOut
@dataclass(frozen=True)
class ResearchSteering:
    id: str
    text: str
    question_id: str | None
    author_user_id: str | None
    author_name: str | None
    created_at: str
    consumed_at: str | None


#: A run in one of these states is over (the server's ``RunDetail``).
RESEARCH_RUN_TERMINAL = frozenset({"succeeded", "error", "interrupted"})


class ResearchRunInFlightError(ApiError):
    """A 409 whose body names the run already queued or running (server G1): not a failure,
    the run to attach to. ``run_id`` is in canonical lowercase."""

    def __init__(self, exc: ApiError, run_id: str) -> None:
        super().__init__(exc.status, exc.body, detail=exc.detail)
        self.run_id = run_id


class ResearchAlreadyScheduledError(ApiError):
    """A 409 whose body carries ``scheduled_task_id``: the project already has a schedule.
    The server points at ``PATCH /api/v1/scheduled-tasks/{id}`` to change it."""

    def __init__(self, exc: ApiError, scheduled_task_id: str) -> None:
        super().__init__(exc.status, exc.body, detail=exc.detail)
        self.scheduled_task_id = scheduled_task_id


@dataclass(frozen=True)
class ResearchPage[T]:
    """A ``{items, next_before}`` page; ``next_before`` is the server's opaque cursor."""

    items: list[T]
    next_before: str | None


# MIRROR: src/pepper/web/auth/device_router.py::DeviceStartResponse
# Same dual-definition rule as the other wire shapes in this module.
@dataclass(frozen=True)
class DeviceStart:
    """Response shape of ``POST /auth/device/start`` (unauthenticated).

    ``device_code`` is the secret the client polls with — wrapped in
    :class:`SecretStr` like every other bearer-shaped value in this
    module, even though it isn't a login token itself. ``user_code``
    is the short human-facing pair (``XXXX-XXXX``) meant to be printed
    and typed/confirmed by a person, so it stays a plain string.
    """

    device_code: SecretStr
    user_code: str
    verification_url: str
    expires_in: int
    interval: int


# MIRROR: src/pepper/web/auth/device_router.py::device_poll (response shapes)
@dataclass(frozen=True)
class DevicePoll:
    """Result of one ``POST /auth/device/poll`` attempt (unauthenticated).

    ``status`` is one of ``"pending"``, ``"denied"``, ``"expired"``,
    ``"approved"``, or ``"slow_down"``. The last one is synthesized by
    :func:`device_poll` from the server's HTTP 429 response rather than
    raised as an :class:`ApiError` and is never accepted from a 2xx body:
    a poll loop treats "you're polling
    too fast" as an ordinary backoff signal, not a failure. ``token`` /
    ``user`` are only populated when ``status == "approved"``;
    ``interval`` (seconds the server suggests backing off by) only when
    ``status == "slow_down"``.
    """

    status: str
    token: SecretStr | None = None
    user: Whoami | None = None
    interval: int | None = None


#: The profiles the CLI can show, named as the server's registry names them
#: (pepper ``planning/client-capabilities.md`` section 6.1). Markdown is canonical, so a
#: reader that declares it gets today's text unchanged.
PROFILE_MARKDOWN = "md:pepper/1"
PROFILE_PLAIN = "text:plain/1"


def _capabilities(profile: str) -> dict[str, Any]:
    # ``render.cards`` and ``render.media`` are left out on purpose: the CLI never draws a
    # card or an image, and an absent namespace entry declares nothing.
    return {
        "version": 1,
        "client": {"kind": "cli", "version": get_version()},
        "render": {"profiles": [profile]},
    }


def stored_capabilities() -> dict[str, Any]:
    """The declaration ``PUT /api/v1/client/capabilities`` stores at sign-in.

    Always ``md:pepper/1``: sign-in says nothing about how a later invocation's stdout
    will be wired, and markdown is what the server stores, so it is the declaration that
    changes nothing for history. A piped invocation overrides it per turn
    (:func:`turn_capabilities`).
    """
    return _capabilities(PROFILE_MARKDOWN)


def turn_capabilities(stdout_is_tty: bool) -> dict[str, Any] | None:
    """The per-turn ``capabilities`` object for ``POST /api/v1/chat/send``.

    ``None`` on a terminal: the stored (or default) markdown already applies, and the
    request body stays what it was. When stdout is piped or redirected the reader is a
    script, so ask for ``text:plain/1``; the turn's declaration wins over the stored one.
    A server without the feature ignores the unknown field, and one with the flag off
    ignores the object.
    """
    if stdout_is_tty:
        return None
    return _capabilities(PROFILE_PLAIN)


def device_start(
    server_url: str,
    device_name: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    client: httpx.Client | None = None,
) -> DeviceStart:
    """``POST /auth/device/start``. Begins a device-authorization login.

    Deliberately a free function, not an ``ApiClient`` method: this
    call (and :func:`device_poll`) happen *before* there's a token to
    authenticate with, so there's no ``ApiClient`` instance to hang it
    off of yet. ``device_name`` is a free-text label (1-80 chars) shown
    to the human on the web approval page — ``pepper login`` passes
    ``user@hostname``.

    ``client`` is the test seam (pass an ``httpx.Client`` wrapping a
    ``MockTransport``); when omitted a throwaway client is constructed
    and closed before returning. Raises :class:`ApiError` on a non-2xx
    response (422 for a bad ``device_name``, 5xx for a server hiccup);
    ``httpx.RequestError`` propagates for transport failures, same as
    every other call in this module.
    """
    server_url = server_url.rstrip("/")
    owns_client = client is None
    http = client or make_http_client(timeout=timeout)
    try:
        resp = http.post(
            f"{server_url}/auth/device/start",
            json={"client": "cli", "device_name": device_name},
            headers={"User-Agent": USER_AGENT},
        )
        if resp.status_code >= 400:
            _raise_for_error(resp)
        try:
            body = resp.json()
        except (ValueError, ApiError):
            body = None
        return _device_start_from_body(body, server_url=server_url, status=resp.status_code)
    finally:
        if owns_client:
            http.close()


#: Bounds on what ``POST /auth/device/start`` may ask the CLI to do. The server sends 600 s and
#: 5 s; anything outside these is a broken or hostile response, not a deployment choice.
DEVICE_MAX_EXPIRES_IN = 3600
DEVICE_MAX_INTERVAL = 60


def _device_start_from_body(body: object, *, server_url: str, status: int) -> DeviceStart:
    """Validate a ``/auth/device/start`` body before the CLI prints, opens or polls with it.

    Unknown extra keys are ignored (``/api/v1`` and ``/auth/device`` are additive-only). A
    required field that is missing, of the wrong type or out of bounds raises :class:`ApiError`
    with a ``malformed device-login response`` detail that names the field, never its value
    (``device_code`` is a secret). The ``verification_url`` is opened in a browser, so it must
    be ``http(s)`` with a host and no userinfo or control characters, and must not downgrade an
    ``https`` server to plain ``http``.
    """

    def bad(why: str) -> ApiError:
        return ApiError(status=status, body="", detail=f"malformed device-login response: {why}")

    if not isinstance(body, dict):
        raise bad("not a JSON object")
    texts: dict[str, str] = {}
    for key in ("device_code", "user_code", "verification_url"):
        value = body.get(key)
        if not isinstance(value, str) or not value.strip():
            raise bad(f"{key} is missing or not a non-empty string")
        texts[key] = value
    numbers: dict[str, int] = {}
    for key, ceiling in (("expires_in", DEVICE_MAX_EXPIRES_IN), ("interval", DEVICE_MAX_INTERVAL)):
        value = body.get(key)
        if not isinstance(value, int) or isinstance(value, bool):
            raise bad(f"{key} is missing or not an integer")
        if not 1 <= value <= ceiling:
            raise bad(f"{key} must be between 1 and {ceiling} seconds")
        numbers[key] = value
    if numbers["interval"] > numbers["expires_in"]:
        raise bad("interval is longer than expires_in")
    url = texts["verification_url"]
    if any(ch.isspace() or ord(ch) < 0x20 or ch == "\x7f" for ch in url):
        raise bad("verification_url contains spaces or control characters")
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError as exc:
        raise bad("verification_url is not a valid URL") from exc
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        raise bad("verification_url must be an http(s) URL with a host")
    if "@" in parts.netloc:
        raise bad("verification_url must not carry a user name or password")
    if scheme == "http" and urlsplit(server_url).scheme.lower() == "https":
        raise bad("verification_url is plain http for an https server")
    return DeviceStart(
        device_code=SecretStr(texts["device_code"]),
        user_code=texts["user_code"],
        verification_url=url,
        expires_in=numbers["expires_in"],
        interval=numbers["interval"],
    )


def device_poll(
    server_url: str,
    device_code: SecretStr,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    client: httpx.Client | None = None,
) -> DevicePoll:
    """``POST /auth/device/poll``. One poll attempt; the caller loops.

    A 429 response ("you're polling too fast") maps to
    ``DevicePoll(status="slow_down", interval=...)`` rather than an
    :class:`ApiError` (see :class:`DevicePoll`). On that path ``interval``
    is kept only when it is a non-negative int (bool excluded); a missing
    or invalid value becomes ``None``, which the caller treats as its own
    default backoff, instead of failing an otherwise ordinary slow-down
    signal. Every other non-2xx response still raises :class:`ApiError`
    normally.

    On a 2xx response ``status`` must be a string in ``{"pending",
    "denied", "expired", "approved"}``. ``slow_down`` is synthesized only
    from HTTP 429 and is never accepted from a 2xx body. A missing,
    non-string or unknown status raises a malformed-response
    :class:`ApiError` (via :func:`_malformed`), so no ``DevicePoll`` is
    constructed from a body the login loop cannot act on. Unknown extra
    fields are ignored: the endpoint is additive-only.
    """
    server_url = server_url.rstrip("/")
    owns_client = client is None
    http = client or make_http_client(timeout=timeout)
    try:
        resp = http.post(
            f"{server_url}/auth/device/poll",
            json={"device_code": device_code.get_secret_value()},
            headers={"User-Agent": USER_AGENT},
        )
        if resp.status_code == 429:
            interval: int | None = None
            try:
                slow_body = resp.json()
            except ValueError:
                slow_body = {}
            if isinstance(slow_body, dict):
                raw_interval = slow_body.get("interval")
                if (
                    isinstance(raw_interval, int)
                    and not isinstance(raw_interval, bool)
                    and raw_interval >= 0
                ):
                    interval = raw_interval
            return DevicePoll(status="slow_down", interval=interval)
        if resp.status_code >= 400:
            _raise_for_error(resp)
        what = "device poll response"
        try:
            raw_body = resp.json()
        except (ValueError, _json.JSONDecodeError) as exc:
            raise _malformed(f"{what} is not valid JSON", status=resp.status_code) from exc
        body = _wire_row(raw_body, what)
        status_value = _wire_get(body, "status", what, str)
        if status_value not in {"pending", "denied", "expired", "approved"}:
            raise _malformed(
                f"{what} field 'status' is not a supported value", status=resp.status_code
            )
        if status_value == "approved":
            user_row = _wire_row(_wire_get(body, "user", what), "device poll user")
            return DevicePoll(
                status="approved",
                token=SecretStr(_wire_get(body, "token", what, str)),
                user=_whoami_from(user_row, "device poll user", person_id=False),
            )
        return DevicePoll(status=status_value)
    finally:
        if owns_client:
            http.close()


# ---------------------------------------------------------------------------
# Groups
#
# MIRROR: src/pepper/api/groups.py — the route module that the server's
# other front doors share. Field changes on the server MUST be matched here:
# this package is the canonical reference a native port reproduces, and a
# reference client one release behind stops being a reference.
#
# Where a shape below is a plain ``dict`` rather than a dataclass, the
# docstring says why. The rule is: anything a *caller* reads field by field
# gets a dataclass; a blob a caller hands straight to a renderer (room info,
# an activity row) stays a dict, because typing thirty fields that nothing in
# this package reads would be a second description to drift from rather than a
# contract.
# ---------------------------------------------------------------------------


# MIRROR: src/pepper/api/groups/_responses.py::RoomRailTopicRow
@dataclass(frozen=True)
class GroupTopicSummary:
    """One topic, as the rooms list and the topic rail both send it.

    ``last_activity_at`` is the *recency* key, not the raw field — a topic the
    service never bumped carries its creation time here rather than ``None``,
    so a client can sort without a special case.
    """

    topic_id: str
    name: str
    last_activity_at: str
    dedicated_conversation: bool = False
    archived_at: str | None = None
    imported_history: bool = False
    #: Whether this is the room's default topic — the one an unprompted post
    #: lands in. Only the topic rail
    #: (``GET .../topics``) says so; the rooms list leaves it ``False``.
    is_default: bool = False
    #: The note's id when this is a note's comment topic; ``None`` otherwise.
    subject_artifact_id: str | None = None


# MIRROR: src/pepper/api/groups/_responses.py::RoomListRow
@dataclass(frozen=True)
class GroupSummary:
    """One room on ``GET /api/v1/groups``.

    ``sub`` is a preformatted relative label ("active 2h ago") and ``color``
    a hex accent — both server-rendered, both to be shown rather than
    re-derived. ``archived`` is a *per-viewer* preference, not a
    groups-service concept.

    ``mascot_url`` is the room's mascot picture as a server-relative path
    (``/api/v1/artifacts/{id}/raw``), fetched with the same PAT bearer token.
    ``None`` when the room shows no mascot (none set, the picture deleted, the
    rollout off for the room), for an agent token, and from a server that
    predates the field. The terminal shows nothing for it; ``--json`` carries it.

    ``kind`` (``"open"`` for a named room, ``"sealed"`` for an email/text
    thread) and ``dm_label`` ride on the list row itself, so no per-room fetch
    is needed to tell an email/text thread from a channel; both are ``None``
    when the server sends no kind (an older server, or a row that carries
    none). ``inactive`` is the server's inactive flag, ``False`` when absent.
    """

    group_id: str
    display_name: str
    color: str
    sub: str
    member_count: int
    archived: bool
    topics: list[GroupTopicSummary] = field(default_factory=list)
    mascot_url: str | None = None
    kind: str | None = None
    dm_label: str | None = None
    inactive: bool = False


# MIRROR: src/pepper/api/groups.py::person_unread
# (route handler; untyped dict response, no snapshot schema)
@dataclass(frozen=True)
class GroupUnreadRow:
    """One topic's unread answer, as the server computed it (read-state-sync §6).

    The server owns the rule: the floor, the person's own messages, tombstones and a carried
    topic's reach are already applied. ``floor`` is informational.
    """

    topic_id: str
    unread_count: int
    has_unread_mention: bool = False
    floor: str | None = None


# MIRROR: src/pepper/api/groups.py::person_unread
# (route handler; untyped dict response, no snapshot schema)
@dataclass(frozen=True)
class GroupsUnread:
    """``GET /api/v1/groups/unread``: the unread rows of every room, and the cursors they came with.

    ``marks`` is ``topic_id -> read_through`` for the rows that carry one. ``unread_total`` is
    the server's deduped count of distinct unread messages (a message listed under a superseded
    room and its successor counts once): show it as it is, never a sum of ``unread``. ``None``
    when the server did not send one.
    """

    marks: dict[str, str] = field(default_factory=dict)
    unread: list[GroupUnreadRow] = field(default_factory=list)
    unread_total: int | None = None


def _unread_row_from_dict(raw: dict[str, Any]) -> GroupUnreadRow | None:
    topic_id, count = raw.get("topic_id"), raw.get("unread_count")
    if not isinstance(topic_id, str) or isinstance(count, bool) or not isinstance(count, int):
        return None
    floor = raw.get("floor")
    return GroupUnreadRow(
        topic_id=topic_id,
        unread_count=max(count, 0),
        has_unread_mention=raw.get("has_unread_mention") is True,
        floor=floor if isinstance(floor, str) else None,
    )


# MIRROR: src/pepper/api/groups/_responses.py::RoomsListResponse
@dataclass(frozen=True)
class GroupList:
    """``GET /api/v1/groups`` — and the capability signal for the surface.

    ``enabled`` is ``False`` when the deployment has no groups service
    configured: there is no per-user flag, so this is how a client decides
    whether to offer a Groups surface at all. ``degraded`` means something
    different — "could not ask" — and a client tracking unread must hold its
    last-known state rather than read it as "all caught up".

    ``features`` names what the server can do beyond the base surface. A
    server that predates the field sends none, which reads as "nothing
    extra": ``"watch_scope"`` (the room- and topic-scoped event streams) is
    used only when the server lists it.
    """

    enabled: bool
    degraded: bool
    total: int
    archived_total: int
    groups: list[GroupSummary] = field(default_factory=list)
    features: tuple[str, ...] = ()
    skipped: int = 0


# MIRROR: src/pepper/api/groups/_responses.py::RoomMessageCard
@dataclass(frozen=True)
class GroupCard:
    """One structured app card carried on a message (``cards[]``).

    Replaces the web door's ``card_html``: a native client cannot inject a
    host-rendered fragment into a native stream. ``kind`` is ``"card"`` for an
    app summary and ``"conversation"`` for the room's in-app thread with
    Pepper — a client that does not know a kind degrades to the markdown link
    the body still carries, which is what the web page does too.
    """

    kind: str
    app_key: str
    slug: str
    title: str
    principal: str
    url: str
    view: str | None = None
    summary_lines: list[str] = field(default_factory=list)


# MIRROR: src/pepper/api/groups/_responses.py::RoomMessageRow
@dataclass(frozen=True)
class GroupMessage:
    """One message in a topic.

    Every field the server sends, including the ones this package does not
    read: the point of the mirror is that a native port can see the whole
    shape here. Three things are worth knowing before reproducing it:

    - ``raw_body`` is the markdown source and is what a native client
      renders; ``rendered_html`` is the web door's render, kept on both doors
      so there is one shape, and ignored by a native client.
    - ``created_at_display``, ``day_label``, ``day_kicker`` and
      ``day_heading`` are **preformatted server-side** in the user's own
      timezone and date format. Show them; never re-derive them. A client
      computes only the *grouping* (which messages share a day, which start a
      run) from ``day_key`` and ``run_start``.
    - ``reactions`` is server-authoritative, ``mine`` included — a client
      never computes whether a reaction is its own.
    """

    id: str
    is_pepper: bool
    is_you: bool
    is_deleted: bool
    is_broken: bool
    run_start: bool
    display_name: str
    initial: str
    avatar_tint: str
    raw_body: str
    rendered_html: str
    created_at: str
    created_at_display: str
    day_key: str
    day_kicker: str
    day_heading: str
    day_label: str
    quote_excerpt: str
    picture_url: str | None = None
    #: The bridge the message arrived through ("via X"). The server stamps Pepper here
    #: on every ``/api/v1`` post as an audit marker, so a client shows the chip only when
    #: ``is_bridged`` is also true — the web does the same.
    via_display_name: str | None = None
    #: True when ``via_display_name`` names a real bridge (an email or chat mirror), not
    #: the audit marker. ``False`` on rows from an older server that does not send it.
    is_bridged: bool = False
    #: True when the person wrote this in Pepper's composer and Pepper posted it for them
    #: (groups#279's ``composed_via``): a native post, not a bridge. ``False`` on rows from
    #: an older server that does not send it.
    composed_via: bool = False
    is_edited: bool = False
    edited_at: str | None = None
    deleted_at: str | None = None
    reactions: list[dict[str, Any]] = field(default_factory=list)
    link_previews: list[dict[str, Any]] = field(default_factory=list)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    mention_names: list[str] = field(default_factory=list)
    quote: dict[str, Any] | None = None
    cards: list[GroupCard] = field(default_factory=list)
    is_permalink_target: bool = False
    #: Structured ids alongside the display fields (``display_name``,
    #: ``mention_names``, ``quote``): the groups service's own ids for the
    #: author, the mentioned persons, and the parent. A caller
    #: deciding *who* wrote a message or *whom* it addresses — an
    #: agent-member watcher, say — needs ids, not names.
    #: ``None``/``[]`` on rows from an older server that does not send them.
    #: Nothing in this package reads them.
    author_person_id: str | None = None
    mentions: list[str] = field(default_factory=list)
    parent_message_id: str | None = None
    #: An agent member's post, and whom it was
    #: answering — "*agent* · for *requester*". ``False``/``None`` on rows
    #: from an older server.
    is_agent: bool = False
    for_display_name: str | None = None
    #: Note comments: the quoted passage a thread root is anchored to
    #: (``{exact, prefix, suffix, etag}``), and when/by whom the thread was
    #: resolved. ``None`` on ordinary messages and on rows from an older server.
    anchor: dict[str, Any] | None = None
    resolved_at: str | None = None
    resolved_by_name: str | None = None
    #: A conversation card's title (the root's heading or first line), and where it came
    #: from: ``heading`` or ``first_line``. ``None`` on a reply, on a row that is not a
    #: conversation card, and on rows from an older server.
    title: str | None = None
    title_source: str | None = None
    #: A conversation card's links, each ``{type, label, href, …}`` ("Note", "Source", …).
    links: list[dict[str, Any]] = field(default_factory=list)
    #: A room activity line (someone joined, a topic was renamed), never a card.
    is_activity: bool = False
    #: A blocked author's message, collapsed to a stub; never a card.
    is_blocked_collapsed: bool = False


# MIRROR: src/pepper/api/groups/_responses.py::RoomMessagesResponse
@dataclass(frozen=True)
class GroupMessagePage:
    """One page of a topic's messages, oldest-first.

    ``next_before`` is the cursor for the page *older* than this one, and
    ``None`` once there is nothing older. ``permalink_target_missing`` says an
    ``at=`` anchor was not found and this is the newest page instead — a note,
    never an error: the room is real, only the anchor was not. The ``skipped_*``
    fields keep the timestamp of a dropped row when the wire still carries it,
    flag the gaps where it does not, and keep the readable rows beside the gap,
    so a caller can hold a read mark until a clean page returns the missing row.
    """

    messages: list[GroupMessage] = field(default_factory=list)
    next_before: str | None = None
    permalink_target_missing: bool = False
    skipped: int = 0
    #: ``created_at`` values recovered from skipped rows that still carry one.
    skipped_at: list[str] = field(default_factory=list)
    #: A skipped row carried no usable ``created_at`` string.
    skipped_at_unknown: bool = False
    #: Last readable row before any skipped row, when there is one.
    skipped_before_last: str | None = None
    #: First readable row after any skipped row, when there is one.
    skipped_after_first: str | None = None
    #: Last readable row after any skipped row, when there is one.
    skipped_after_last: str | None = None


# MIRROR: src/pepper/api/groups/_responses.py::RoomRosterMember
@dataclass(frozen=True)
class GroupRosterMember:
    """One addressable member. Pepper is prepended by the server and flagged
    ``is_pepper`` — she is never a membership row, so a roster built from the
    member list alone would never offer her."""

    person_id: str
    display_name: str
    picture_url: str | None = None
    is_pepper: bool = False
    #: An agent member, so ``groups roster``
    #: never presents one as a person.
    is_agent: bool = False


# MIRROR: src/pepper/api/groups/_responses.py::RoomLauncherTile
@dataclass(frozen=True)
class GroupAppTile:
    """One tile of a room's launcher. ``principal`` is the room, so opening
    the tile opens the *room's* copy of the app rather than the caller's."""

    app_key: str
    slug: str
    title: str
    principal: str
    icon: str | None = None


#: The fields an app card carries. ``RoomMessageCard`` requires only ``kind``: a conversation,
#: a Following feed item or an HTML card may leave any of these out or null.
_APP_CARD_FIELDS = ("app_key", "slug", "title", "principal", "url")


def _group_cards(raw: list[Any]) -> list[GroupCard]:
    """The app cards on a message. Every entry must be an object with a string ``kind`` (the
    schema's one required field), or the page is malformed. An entry without every app-card
    field is a kind this client does not draw, so it is skipped (the message body still carries
    its markdown link) rather than failing the whole page."""
    what = "group card"
    cards: list[GroupCard] = []
    for c in raw:
        row = _wire_row(c, what)
        _wire_get(row, "kind", what, str)
        if all(isinstance(row.get(k), str) for k in _APP_CARD_FIELDS):
            cards.append(_group_card_from_dict(row))
    return cards


def _group_card_from_dict(row: dict[str, Any]) -> GroupCard:
    what = "group card"
    row = _wire_row(row, what)
    summary = row.get("summary")
    if summary is not None and not isinstance(summary, dict):
        raise _malformed(f"{what} field 'summary' has the wrong type")
    return GroupCard(
        kind=row.get("kind", "card"),
        app_key=_wire_get(row, "app_key", what, str),
        slug=_wire_get(row, "slug", what, str),
        title=_wire_get(row, "title", what, str),
        principal=_wire_get(row, "principal", what, str),
        url=_wire_get(row, "url", what, str),
        view=row.get("view"),
        summary_lines=_optional_list(summary or {}, "lines", what),
    )


def _mention_ids(raw: object) -> list[str]:
    """Bare person-id strings from a ``mentions`` field, whichever of the
    two shapes the service uses (a bare id, or a dict carrying
    ``person_id``); anything else is dropped rather than guessed at."""
    if not isinstance(raw, list):
        return []
    ids: list[str] = []
    for item in raw:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict) and isinstance(item.get("person_id"), str):
            ids.append(item["person_id"])
    return ids


# MIRROR: src/pepper/api/groups/_responses.py::DirectCardResult
@dataclass(frozen=True)
class DirectCardResult:
    """One card's outcome from ``POST .../topics/{tid}/cards``.

    ``action`` is open: the server's known values are ``posted``, ``edited``, ``unchanged``,
    ``deleted`` and ``skipped``, but an unknown one is kept as sent, never rejected.
    ``reason`` says why an entry was skipped (or otherwise not applied), when the server does.
    """

    atom_id: str
    action: str
    message_id: str | None = None
    reason: str | None = None


# MIRROR: src/pepper/api/groups/_responses.py::DirectCardsResponse
@dataclass(frozen=True)
class DirectCardsResponse:
    """The answer to posting Card Atom straight into a topic: one result per entry."""

    cards: list[DirectCardResult] = field(default_factory=list)


def direct_cards_response_from_dict(raw: object) -> DirectCardsResponse:
    """Parse the direct-cards answer, tolerating unknown fields and unknown actions."""
    what = "direct cards response"
    rows = _wire_get(_wire_row(raw, what), "cards", what, list)
    results: list[DirectCardResult] = []
    for item in rows:
        row = _wire_row(item, "direct card result")
        results.append(
            DirectCardResult(
                atom_id=_wire_get(row, "atom_id", "direct card result", str),
                action=_wire_get(row, "action", "direct card result", str),
                message_id=_wire_opt(row, "message_id", "direct card result", None, str),
                reason=_wire_opt(row, "reason", "direct card result", None, str),
            )
        )
    return DirectCardsResponse(cards=results)


def group_message_from_dict(row: dict[str, Any]) -> GroupMessage:
    """Parse one message. A free function so the page read and any later
    single-message read parse through one place and cannot drift."""
    what = "group message"
    row = _wire_row(row, what)
    required = {
        **{
            k: _wire_get(row, k, what, str)
            for k in (
                "id",
                "display_name",
                "initial",
                "avatar_tint",
                "raw_body",
                "rendered_html",
                "created_at",
                "created_at_display",
                "day_key",
                "day_kicker",
                "day_heading",
                "day_label",
                "quote_excerpt",
            )
        },
        **{
            k: _wire_get(row, k, what, bool)
            for k in ("is_pepper", "is_you", "is_deleted", "is_broken", "run_start")
        },
    }
    return GroupMessage(
        **required,
        picture_url=row.get("picture_url"),
        via_display_name=row.get("via_display_name"),
        is_bridged=bool(row.get("is_bridged", False)),
        # ``composed_via`` is groups' name; ``is_composed`` is the render-dict spelling that
        # sits beside ``is_bridged``. Accept either so the label shows whichever pepper serves.
        composed_via=bool(row.get("composed_via") or row.get("is_composed")),
        is_edited=row.get("is_edited", False),
        edited_at=row.get("edited_at"),
        deleted_at=row.get("deleted_at"),
        reactions=_optional_list(row, "reactions", what),
        link_previews=_optional_list(row, "link_previews", what),
        attachments=_optional_list(row, "attachments", what),
        mention_names=_optional_list(row, "mention_names", what),
        quote=row.get("quote"),
        cards=_group_cards(_optional_list(row, "cards", what)),
        is_permalink_target=row.get("is_permalink_target", False),
        author_person_id=row.get("author_person_id"),
        mentions=_mention_ids(row.get("mentions")),
        is_agent=bool(row.get("is_agent", False)),
        for_display_name=row.get("for_display_name"),
        parent_message_id=row.get("parent_message_id"),
        anchor=row.get("anchor") if isinstance(row.get("anchor"), dict) else None,
        resolved_at=row.get("resolved_at"),
        resolved_by_name=row.get("resolved_by_name"),
        title=row.get("title") if isinstance(row.get("title"), str) else None,
        title_source=row.get("title_source") if isinstance(row.get("title_source"), str) else None,
        links=[link for link in _optional_list(row, "links", what) if isinstance(link, dict)],
        is_activity=bool(row.get("is_activity", False)),
        is_blocked_collapsed=bool(row.get("is_blocked_collapsed", False)),
    )


def _roster_member_from_dict(row: dict[str, Any]) -> GroupRosterMember:
    what = "group roster member"
    row = _wire_row(row, what)
    return GroupRosterMember(
        person_id=_wire_get(row, "person_id", what, str),
        display_name=_wire_get(row, "display_name", what, str),
        picture_url=row.get("picture_url"),
        is_pepper=row.get("is_pepper", False),
        is_agent=bool(row.get("is_agent", False)),
    )


def _app_tile_from_dict(row: dict[str, Any]) -> GroupAppTile:
    what = "group app tile"
    row = _wire_row(row, what)
    return GroupAppTile(
        app_key=_wire_get(row, "app_key", what, str),
        slug=_wire_get(row, "slug", what, str),
        title=_wire_get(row, "title", what, str),
        principal=_wire_get(row, "principal", what, str),
        icon=row.get("icon"),
    )


def _group_list_from_dict(body: dict[str, Any], *, skip_bad_rows: bool = False) -> GroupList:
    """A malformed room fails the whole list, so no caller ever sees a partial list as
    complete (the rail keeps its last list, and a name lookup cannot miss a room)."""
    what = "group list"
    body = _wire_row(body, what)
    raw_groups = _optional_list(body, "groups", what)
    if not skip_bad_rows:
        groups = _wire_rows(raw_groups, "group", _group_summary_from_dict)
        skipped = 0
    else:
        groups = []
        skipped = 0
        for item in _wire_list(raw_groups, what):
            try:
                groups.append(_group_summary_from_dict(_wire_row(item, "group")))
            except ApiError:
                skipped += 1
    return GroupList(
        enabled=_wire_get(body, "enabled", what, bool),
        degraded=_wire_get(body, "degraded", what, bool),
        total=_wire_get(body, "total", what, int),
        archived_total=_wire_get(body, "archived_total", what, int),
        groups=groups,
        features=tuple(f for f in _optional_list(body, "features", what) if isinstance(f, str)),
        skipped=skipped,
    )


def _group_summary_from_dict(row: dict[str, Any]) -> GroupSummary:
    what = "group"
    row = _wire_row(row, what)
    return GroupSummary(
        group_id=_wire_get(row, "group_id", what, str),
        display_name=_wire_get(row, "display_name", what, str),
        color=_wire_get(row, "color", what, str),
        sub=_wire_get(row, "sub", what, str),
        member_count=_wire_get(row, "member_count", what, int),
        archived=_wire_get(row, "archived", what, bool),
        topics=_wire_rows(
            _optional_list(row, "topics", what), "group topic", _group_topic_from_dict
        ),
        mascot_url=mascot if isinstance(mascot := row.get("mascot_url"), str) else None,
        kind=kind if isinstance(kind := row.get("kind"), str) else None,
        dm_label=label if isinstance(label := row.get("dm_label"), str) else None,
        inactive=row.get("inactive") is True,
    )


def _group_topic_from_dict(row: dict[str, Any]) -> GroupTopicSummary:
    what = "group topic"
    row = _wire_row(row, what)
    return GroupTopicSummary(
        topic_id=_wire_get(row, "topic_id", what, str),
        name=_wire_get(row, "name", what, str),
        last_activity_at=_wire_get(row, "last_activity_at", what, str, nullable=True),
        dedicated_conversation=row.get("dedicated_conversation", False),
        archived_at=row.get("archived_at"),
        imported_history=row.get("imported_history", False),
        is_default=row.get("is_default", False),
        subject_artifact_id=row.get("subject_artifact_id"),
    )


# ---------------------------------------------------------------------------
# Artifacts / notes
#
# MIRROR: src/pepper/api/artifacts.py::ArtifactListItem / ArtifactListResponse
# (``GET /api/v1/artifacts``) and the server's artifact-detail reader
# (``GET /api/v1/artifacts/{id}/detail``). The detail route answers a plain
# ``JSONResponse``, not a declared Pydantic model, so :class:`ArtifactDetail`
# below is a curated subset of that function's returned dict — the fields
# ``pepper notes`` reads — rather than a field-for-field mirror. Field
# changes to either MUST be matched here.
#
# ``pepper notes`` is the one caller today and
# always passes ``kind="inline_text"``, but these shapes are kind-agnostic
# like the routes themselves — a future ``images``/``links`` surface would
# read the same types.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArtifactListItem:
    """One row of ``GET /api/v1/artifacts``.

    No ``body`` — a shelf of a hundred notes costs a hundred summaries, not a
    hundred bodies. :meth:`ApiClient.get_artifact_detail` reads one artifact's
    full text once it's open.
    """

    id: str
    name: str
    kind: str
    updated_at: str
    etag: str
    labels: list[str] = field(default_factory=list)
    summary: str | None = None


# MIRROR: src/pepper/api/artifacts.py::ArtifactSharedItem
@dataclass(frozen=True)
class ArtifactSharedItem:
    """A note or file lent to the room being listed: still its owner's, so no labels or etag.

    ``level`` is what the room may do with it (``read``, ``comment`` or ``write``; a newer
    server may send a word this build does not know). ``shared_by`` is the owner's name, or
    ``None`` when the server has none to show.
    """

    id: str
    name: str
    kind: str
    updated_at: str
    level: str
    shared_by: str | None = None


@dataclass(frozen=True)
class ArtifactListResponse:
    """The page, plus whether it's a page.

    ``truncated`` comes from the server fetching one row past ``limit`` — see
    ``list_artifacts_route``'s own docstring — not from a separate count. ``shared`` is what
    others lent the room (filled only on an unfiltered listing of a room, and empty from a
    server that predates it); ``shared_truncated`` says that list was cut short.
    """

    truncated: bool
    items: list[ArtifactListItem] = field(default_factory=list)
    skipped: int = 0
    shared: list[ArtifactSharedItem] = field(default_factory=list)
    shared_truncated: bool = False


# The note-comment routes answer untyped JSON the server has not published in the vendored
# snapshot yet, so these carry no contract marker; add one once the snapshot refresh lands.
# They follow the prototype contract (GET/POST /api/v1/artifacts/{id}/comments, and
# POST .../{thread_id}/resolve|reopen).
@dataclass(frozen=True)
class NoteComment:
    """One message of a note-comment thread (a root or a reply)."""

    id: str
    body: str
    author: str
    created_at: str
    mentions: list[str] = field(default_factory=list)
    anchor: dict[str, Any] | None = None
    resolved_at: str | None = None
    resolved_by: str | None = None
    deleted: bool = False


@dataclass(frozen=True)
class NoteCommentThread:
    """A thread: its root message, where the quote sits now, and its replies."""

    message: NoteComment
    position: dict[str, int] | None
    detached: bool
    replies: list[NoteComment] = field(default_factory=list)


@dataclass(frozen=True)
class NoteComments:
    """``GET /api/v1/artifacts/{id}/comments``."""

    artifact_id: str
    group_id: str | None
    topic_id: str | None
    etag: str | None
    threads: list[NoteCommentThread] = field(default_factory=list)
    resolved_count: int = 0


def _note_comment_from_dict(row: dict[str, Any]) -> NoteComment:
    what = "note comment"
    row = _wire_row(row, what)
    anchor = row.get("anchor")
    resolver = row.get("resolved_by")
    author = row.get("author")
    if author is not None and not isinstance(author, dict):
        raise _malformed(f"{what} field 'author' has the wrong type")
    return NoteComment(
        id=str(_wire_get(row, "id", what, str, int)),
        body=_wire_opt(row, "body", what, "", str),
        author=_wire_opt(author or {}, "display_name", "note comment author", "", str),
        created_at=_wire_opt(row, "created_at", what, "", str),
        mentions=_mention_ids(
            [
                {"person_id": m["id"]} if isinstance(m, dict) and "id" in m else m
                for m in _optional_list(row, "mentions", what)
            ]
        ),
        anchor=anchor if isinstance(anchor, dict) else None,
        resolved_at=row.get("resolved_at"),
        resolved_by=str(resolver.get("display_name") or "") if isinstance(resolver, dict) else None,
        deleted=row.get("deleted") is True,
    )


def _note_thread_from_dict(t: dict[str, Any]) -> NoteCommentThread:
    what = "note comment thread"
    t = _wire_row(t, what)
    position = t.get("position")
    return NoteCommentThread(
        message=_note_comment_from_dict(_wire_get(t, "message", what, dict)),
        position=position if isinstance(position, dict) else None,
        detached=bool(t.get("detached", False)),
        replies=_wire_rows(
            _optional_list(t, "replies", what), "note comment", _note_comment_from_dict
        ),
    )


def _note_comments_from_dict(body: dict[str, Any]) -> NoteComments:
    what = "note comments response"
    body = _wire_row(body, what)
    threads = _wire_rows(
        _optional_list(body, "threads", what), "note comment thread", _note_thread_from_dict
    )
    return NoteComments(
        artifact_id=str(_wire_opt(body, "artifact_id", what, "", str, int)),
        group_id=body.get("group_id"),
        topic_id=body.get("topic_id"),
        etag=body.get("etag"),
        threads=threads,
        resolved_count=_wire_opt(body, "resolved_count", what, 0, int),
    )


# MIRROR: src/pepper/api/artifacts.py::ImageDetailsResponse
@dataclass(frozen=True)
class ImageDetails:
    """One picture's alt text, title, caption and long description, from
    ``GET``/``PUT /api/v1/artifacts/{id}/image-details``.

    Each field is ``""`` when unset. ``sources`` says who set each field and
    ``last_run`` is the last suggestion run (or ``None``); both are kept as
    the server sent them.
    """

    id: str
    alt_text: str
    title: str
    caption: str
    long_description: str
    sources: dict[str, Any] = field(default_factory=dict)
    suggestions_enabled: bool = False
    last_run: dict[str, Any] | None = None


def _image_details_from_dict(body: dict[str, Any]) -> ImageDetails:
    what = "image details response"
    body = _wire_row(body, what)
    sources = body.get("sources")
    last_run = body.get("last_run")
    return ImageDetails(
        id=str(_wire_get(body, "id", what, str, int)),
        alt_text=body.get("alt_text") or "",
        title=body.get("title") or "",
        caption=body.get("caption") or "",
        long_description=body.get("long_description") or "",
        sources=sources if isinstance(sources, dict) else {},
        suggestions_enabled=bool(body.get("suggestions_enabled")),
        last_run=last_run if isinstance(last_run, dict) else None,
    )


# MIRROR: src/pepper/api/hubs.py::HubSummary
@dataclass(frozen=True)
class HubSummary:
    """One of the caller's own hubs. ``shared_level`` is ``view`` or ``edit`` while the hub is
    offered to the people in its rooms, else ``None``."""

    id: str
    name: str
    pinned: bool = False
    shared_level: str | None = None


# MIRROR: src/pepper/api/hubs.py::SharedHubSummary
@dataclass(frozen=True)
class SharedHub:
    """Someone else's hub the caller was offered, or took.

    ``pinned`` is the caller's own pin on a hub they took; a server that does not send it
    (or an offer, which cannot be pinned) reads as not pinned.
    """

    id: str
    name: str
    owner_name: str
    pinned: bool = False


# MIRROR: src/pepper/api/profile.py::ProfileFriendsPage
@dataclass(frozen=True)
class ProfileFriendsPage:
    """The friends-and-family page: on or off, and where it opens (``None`` while off)."""

    enabled: bool
    url: str | None = None


# MIRROR: src/pepper/api/profile.py::ProfilePublicPage
@dataclass(frozen=True)
class ProfilePublicPage:
    """The public page. ``offered`` is ``False`` when the person's plan has none; ``url`` is
    ``None`` while it is off."""

    offered: bool
    enabled: bool
    url: str | None = None


# MIRROR: src/pepper/api/profile.py::ProfileVanityName
@dataclass(frozen=True)
class ProfileVanityName:
    """One ``/@name`` address. ``url`` and ``short_url`` are ``None`` while it is not live."""

    name: str
    url: str | None = None
    short_url: str | None = None
    primary: bool = False


# MIRROR: src/pepper/api/profile.py::ProfileVanityNames
@dataclass(frozen=True)
class ProfileVanityNames:
    """The vanity addresses: whether the plan offers and allows them, the cap, and the names
    (primary first)."""

    offered: bool
    allowed: bool
    max: int
    names: list[ProfileVanityName] = field(default_factory=list)


# MIRROR: src/pepper/api/profile.py::ProfileBookingChoice
@dataclass(frozen=True)
class ProfileBookingChoice:
    """The booking page chosen for one version of the profile. ``live`` means the profile draws
    its Book time button now; ``url`` is ``None`` while it is not live."""

    page_id: str
    name: str
    live: bool
    url: str | None = None


# MIRROR: src/pepper/api/profile.py::ProfileBooking
@dataclass(frozen=True)
class ProfileBooking:
    """The Book time buttons. ``offered`` is ``False`` until the server's ``profile-booking``
    rollout reaches the person and they have a profile; a version with no page is ``None``."""

    offered: bool
    friends: ProfileBookingChoice | None = None
    public: ProfileBookingChoice | None = None


# MIRROR: src/pepper/api/profile.py::ProfileResponse
@dataclass(frozen=True)
class ProfileResponse:
    """``GET /api/v1/profile``: the token owner's profile links. ``booking`` is ``None`` from a
    server that predates it."""

    friends: ProfileFriendsPage
    public: ProfilePublicPage
    vanity: ProfileVanityNames
    booking: ProfileBooking | None = None


def _profile_from_dict(raw: object) -> ProfileResponse:
    what = "profile response"
    body = _wire_row(raw, what)
    friends = _wire_row(_wire_get(body, "friends", what, dict), what)
    public = _wire_row(_wire_get(body, "public", what, dict), what)
    vanity = _wire_row(_wire_get(body, "vanity", what, dict), what)

    def name(row: dict[str, Any]) -> ProfileVanityName:
        return ProfileVanityName(
            name=str(_wire_get(row, "name", what, str)),
            url=_wire_opt(row, "url", what, None, str),
            short_url=_wire_opt(row, "short_url", what, None, str),
            primary=bool(_wire_opt(row, "primary", what, False, bool)),
        )

    def choice(raw_choice: object) -> ProfileBookingChoice | None:
        if raw_choice is None:
            return None
        row = _wire_row(raw_choice, what)
        return ProfileBookingChoice(
            page_id=str(_wire_get(row, "page_id", what, str)),
            name=str(_wire_get(row, "name", what, str)),
            live=bool(_wire_opt(row, "live", what, False, bool)),
            url=_wire_opt(row, "url", what, None, str),
        )

    booking: ProfileBooking | None = None
    raw_booking = _wire_opt(body, "booking", what, None, dict)
    if raw_booking is not None:
        booking_row = _wire_row(raw_booking, what)
        booking = ProfileBooking(
            offered=bool(_wire_opt(booking_row, "offered", what, False, bool)),
            friends=choice(booking_row.get("friends")),
            public=choice(booking_row.get("public")),
        )

    return ProfileResponse(
        friends=ProfileFriendsPage(
            enabled=bool(_wire_opt(friends, "enabled", what, False, bool)),
            url=_wire_opt(friends, "url", what, None, str),
        ),
        public=ProfilePublicPage(
            offered=bool(_wire_opt(public, "offered", what, False, bool)),
            enabled=bool(_wire_opt(public, "enabled", what, False, bool)),
            url=_wire_opt(public, "url", what, None, str),
        ),
        vanity=ProfileVanityNames(
            offered=bool(_wire_opt(vanity, "offered", what, False, bool)),
            allowed=bool(_wire_opt(vanity, "allowed", what, False, bool)),
            max=int(_wire_opt(vanity, "max", what, 0, int)),
            names=_wire_rows(_wire_opt(vanity, "names", what, [], list), what, name),
        ),
        booking=booking,
    )


# MIRROR: src/pepper/api/usage.py::UsageNight
@dataclass(frozen=True)
class UsageNight:
    """One midnight's refill: the days saved once the local day ``day`` (``YYYY-MM-DD``) has
    begun, and whether the allowance is full from then."""

    day: str
    days: float
    full: bool = False


# MIRROR: src/pepper/api/usage.py::UsageBucket
@dataclass(frozen=True)
class UsageBucket:
    """What one charged kind of work used over the last 7 local days. ``bucket`` is open."""

    bucket: str
    label: str
    days: float


# MIRROR: src/pepper/api/usage.py::UsagePaused
@dataclass(frozen=True)
class UsagePaused:
    """A feature paused while the allowance is used up. ``feature`` is open."""

    feature: str
    label: str


# MIRROR: src/pepper/api/usage.py::UsageSkippedRun
@dataclass(frozen=True)
class UsageSkippedRun:
    """A scheduled run the allowance skipped, and the local day it was due."""

    task: str
    day: str


# MIRROR: src/pepper/api/usage.py::UsageHeaviestDay
@dataclass(frozen=True)
class UsageHeaviestDay:
    """When behind: the day that used the most, and the label of what used most of it."""

    day: str
    days: float
    mostly: str


# MIRROR: src/pepper/api/usage.py::UsageResponse
@dataclass(frozen=True)
class UsageResponse:
    """``GET /api/v1/usage``: the token owner's allowance, in days. Every date is the person's
    own local day as ``YYYY-MM-DD``. It never carries a price."""

    metered: bool
    unavailable: bool
    state: str
    days_saved: float
    cap_days: int
    tier: str
    tier_title: str
    full: bool
    behind: bool
    no_refill: bool
    chat_degraded: bool
    brief_free: bool
    today: str | None = None
    full_on: str | None = None
    back_on: str | None = None
    refill_on: str | None = None
    nights: list[UsageNight] = field(default_factory=list)
    used_7d: list[UsageBucket] = field(default_factory=list)
    paused: list[UsagePaused] = field(default_factory=list)
    skipped: list[UsageSkippedRun] = field(default_factory=list)
    heaviest: UsageHeaviestDay | None = None


def _usage_from_dict(raw: object) -> UsageResponse:
    what = "usage response"
    body = _wire_row(raw, what)

    def days(row: dict[str, Any], key: str = "days") -> float:
        return float(_wire_get(row, key, what, int, float))

    def flag(key: str) -> bool:
        return bool(_wire_opt(body, key, what, False, bool))

    def day(key: str) -> str | None:
        return _wire_opt(body, key, what, None, str)

    def rows[T](key: str, parse: Callable[[dict[str, Any]], T]) -> list[T]:
        return _wire_rows(_wire_opt(body, key, what, [], list), what, parse)

    heaviest: UsageHeaviestDay | None = None
    if (raw_heaviest := _wire_opt(body, "heaviest", what, None, dict)) is not None:
        heaviest = UsageHeaviestDay(
            day=str(_wire_get(raw_heaviest, "day", what, str)),
            days=days(raw_heaviest),
            mostly=str(_wire_get(raw_heaviest, "mostly", what, str)),
        )

    return UsageResponse(
        metered=bool(_wire_get(body, "metered", what, bool)),
        unavailable=flag("unavailable"),
        state=str(_wire_opt(body, "state", what, "normal", str)),
        days_saved=float(_wire_opt(body, "days_saved", what, 0.0, int, float)),
        cap_days=int(_wire_opt(body, "cap_days", what, 0, int)),
        tier=str(_wire_opt(body, "tier", what, "", str)),
        tier_title=str(_wire_opt(body, "tier_title", what, "", str)),
        full=flag("full"),
        behind=flag("behind"),
        no_refill=flag("no_refill"),
        chat_degraded=flag("chat_degraded"),
        brief_free=flag("brief_free"),
        today=day("today"),
        full_on=day("full_on"),
        back_on=day("back_on"),
        refill_on=day("refill_on"),
        nights=rows(
            "nights",
            lambda r: UsageNight(
                day=str(_wire_get(r, "day", what, str)),
                days=days(r),
                full=bool(_wire_opt(r, "full", what, False, bool)),
            ),
        ),
        used_7d=rows(
            "used_7d",
            lambda r: UsageBucket(
                bucket=str(_wire_get(r, "bucket", what, str)),
                label=str(_wire_get(r, "label", what, str)),
                days=days(r),
            ),
        ),
        paused=rows(
            "paused",
            lambda r: UsagePaused(
                feature=str(_wire_get(r, "feature", what, str)),
                label=str(_wire_get(r, "label", what, str)),
            ),
        ),
        skipped=rows(
            "skipped",
            lambda r: UsageSkippedRun(
                task=str(_wire_get(r, "task", what, str)),
                day=str(_wire_get(r, "day", what, str)),
            ),
        ),
        heaviest=heaviest,
    )


# MIRROR: src/pepper/api/hubs.py::HubsResponse
@dataclass(frozen=True)
class Hubs:
    """``GET /api/v1/hubs``: the caller's hubs, the ones they took and the ones on offer.

    ``rooms_complete`` is ``False`` when the server could not read all of the caller's rooms,
    so ``shared`` and ``offers`` may be short.
    """

    hubs: list[HubSummary] = field(default_factory=list)
    shared: list[SharedHub] = field(default_factory=list)
    offers: list[SharedHub] = field(default_factory=list)
    rooms_complete: bool = True


# MIRROR: src/pepper/api/hubs.py::HubRoom
@dataclass(frozen=True)
class HubRoom:
    """A room of a hub the caller is in. ``notification_level`` is the caller's own level for
    the room (``all``, ``mentions`` or ``muted``), or ``None`` when the server does not say."""

    id: str
    name: str
    notification_level: str | None = None


# MIRROR: src/pepper/api/hubs.py::HubItem
@dataclass(frozen=True)
class HubItem:
    """One of the caller's own notes or files in a hub."""

    id: str
    name: str
    kind: str


# MIRROR: src/pepper/api/hubs.py::HubDetail
@dataclass(frozen=True)
class HubDetail:
    """One hub as the caller sees it: only the rooms they are in and only their own items.

    ``role`` is ``owner``, or the level a hub the caller took was shared at (``view`` or
    ``edit``); a role this client does not know is treated as ``view``.
    """

    id: str
    name: str
    role: str
    owner_name: str | None = None
    pinned: bool = False
    shared_level: str | None = None
    can_share: bool = False
    rooms: list[HubRoom] = field(default_factory=list)
    items: list[HubItem] = field(default_factory=list)
    rooms_complete: bool = True


def _hubs_from_dict(raw: object) -> Hubs:
    what = "hubs response"
    body = _wire_row(raw, what)

    def own(row: dict[str, Any]) -> HubSummary:
        return HubSummary(
            id=str(_wire_get(row, "id", what, str)),
            name=str(_wire_get(row, "name", what, str)),
            pinned=bool(_wire_opt(row, "pinned", what, False, bool)),
            shared_level=_wire_opt(row, "shared_level", what, None, str),
        )

    def other(row: dict[str, Any]) -> SharedHub:
        return SharedHub(
            id=str(_wire_get(row, "id", what, str)),
            name=str(_wire_get(row, "name", what, str)),
            owner_name=str(_wire_opt(row, "owner_name", what, "", str)),
            pinned=bool(_wire_opt(row, "pinned", what, False, bool)),
        )

    return Hubs(
        hubs=_wire_rows(_wire_get(body, "hubs", what, list), what, own),
        shared=_wire_rows(_wire_opt(body, "shared", what, [], list), what, other),
        offers=_wire_rows(_wire_opt(body, "offers", what, [], list), what, other),
        rooms_complete=bool(_wire_opt(body, "rooms_complete", what, True, bool)),
    )


def _hub_detail_from_dict(raw: object) -> HubDetail:
    what = "hub response"
    body = _wire_row(raw, what)

    def room(row: dict[str, Any]) -> HubRoom:
        return HubRoom(
            id=str(_wire_get(row, "id", what, str)),
            name=str(_wire_get(row, "name", what, str)),
            notification_level=_wire_opt(row, "notification_level", what, None, str),
        )

    def item(row: dict[str, Any]) -> HubItem:
        return HubItem(
            id=str(_wire_get(row, "id", what, str)),
            name=str(_wire_get(row, "name", what, str)),
            kind=str(_wire_opt(row, "kind", what, "", str)),
        )

    return HubDetail(
        id=str(_wire_get(body, "id", what, str)),
        name=str(_wire_get(body, "name", what, str)),
        role=str(_wire_get(body, "role", what, str)),
        owner_name=_wire_opt(body, "owner_name", what, None, str),
        pinned=bool(_wire_opt(body, "pinned", what, False, bool)),
        shared_level=_wire_opt(body, "shared_level", what, None, str),
        can_share=bool(_wire_opt(body, "can_share", what, False, bool)),
        rooms=_wire_rows(_wire_opt(body, "rooms", what, [], list), what, room),
        items=_wire_rows(_wire_opt(body, "items", what, [], list), what, item),
        rooms_complete=bool(_wire_opt(body, "rooms_complete", what, True, bool)),
    )


# MIRROR: src/pepper/api/artifacts.py::ArtifactShare
@dataclass(frozen=True)
class ArtifactShare:
    """One room an artifact is shared with. ``level`` is ``read``, ``comment`` or ``write``;
    a level this client does not know is shown as sent and treated as read-only."""

    room_id: str
    room_name: str
    level: str


# MIRROR: src/pepper/api/artifacts.py::ArtifactShareRoom
@dataclass(frozen=True)
class ArtifactShareRoom:
    """A room the caller could share the artifact with."""

    room_id: str
    room_name: str


# MIRROR: src/pepper/api/artifacts.py::ArtifactSharesResponse
@dataclass(frozen=True)
class ArtifactShares:
    """Who an artifact is shared with, from ``/api/v1/artifacts/{id}/shares``.

    ``rooms`` is where else its owner could share it, and ``levels`` the levels the caller may
    share at, weakest first (``["read"]`` from a server that sends none).
    """

    artifact_id: str
    name: str
    shares: list[ArtifactShare] = field(default_factory=list)
    rooms: list[ArtifactShareRoom] = field(default_factory=list)
    levels: list[str] = field(default_factory=lambda: ["read"])


def _artifact_shares_from_dict(raw: object) -> ArtifactShares:
    what = "artifact shares response"
    body = _wire_row(raw, what)

    def share(row: dict[str, Any]) -> ArtifactShare:
        return ArtifactShare(
            room_id=str(_wire_get(row, "room_id", what, str)),
            room_name=str(_wire_get(row, "room_name", what, str)),
            level=str(_wire_get(row, "level", what, str)),
        )

    def room(row: dict[str, Any]) -> ArtifactShareRoom:
        return ArtifactShareRoom(
            room_id=str(_wire_get(row, "room_id", what, str)),
            room_name=str(_wire_get(row, "room_name", what, str)),
        )

    levels = [x for x in _wire_opt(body, "levels", what, [], list) if isinstance(x, str)]
    return ArtifactShares(
        artifact_id=str(_wire_get(body, "artifact_id", what, str)),
        name=str(_wire_get(body, "name", what, str)),
        shares=_wire_rows(_wire_get(body, "shares", what, list), what, share),
        rooms=_wire_rows(_wire_get(body, "rooms", what, list), what, room),
        levels=levels or ["read"],
    )


# MIRROR: src/pepper/api/artifacts.py::ImageSuggestResponse
@dataclass(frozen=True)
class ImageSuggestion:
    """``POST /api/v1/artifacts/{id}/image-details/suggest`` (202): whether Pepper
    started writing suggestions, and the run number that does it (``None``
    when nothing was left to suggest)."""

    id: str
    started: bool
    run: int | None = None


# MIRROR: src/pepper/api/artifacts_detail.py::ArtifactDetail
@dataclass(frozen=True)
class ArtifactDetail:
    """One opened artifact from ``GET /api/v1/artifacts/{id}/detail``.

    ``body`` is the markdown exactly as written — ``None`` for a non-text
    artifact, never the rendered HTML (``read_detail``'s own docstring: an
    editor needs what was typed, and rendering to HTML and back is not a
    round trip). ``shared`` is true when the artifact belongs to a group the
    caller is a member of rather than to the caller themself.
    """

    id: str
    name: str
    kind: str
    #: When it last changed (ISO-8601); ``None`` when the server sends none, which the schema
    #: allows (``ArtifactDetail.updated_at`` is optional and nullable).
    updated_at: str | None
    etag: str
    shared: bool
    body: str | None = None
    labels: list[str] = field(default_factory=list)
    summary: str | None = None


def _artifact_list_item_from_dict(row: dict[str, Any]) -> ArtifactListItem:
    what = "artifact list item"
    row = _wire_row(row, what)
    return ArtifactListItem(
        id=str(_wire_get(row, "id", what, str, int)),
        name=_wire_get(row, "name", what, str),
        kind=_wire_get(row, "kind", what, str),
        updated_at=_wire_get(row, "updated_at", what, str),
        etag=_wire_get(row, "etag", what, str),
        labels=_optional_list(row, "labels", what),
        summary=row.get("summary"),
    )


def _artifact_shared_item_from_dict(row: dict[str, Any]) -> ArtifactSharedItem:
    what = "artifact shared item"
    row = _wire_row(row, what)
    return ArtifactSharedItem(
        id=str(_wire_get(row, "id", what, str, int)),
        name=_wire_get(row, "name", what, str),
        kind=_wire_get(row, "kind", what, str),
        updated_at=_wire_get(row, "updated_at", what, str),
        level=_wire_get(row, "level", what, str),
        shared_by=_wire_get(row, "shared_by", what, str, nullable=True)
        if "shared_by" in row
        else None,
    )


def _artifact_detail_from_dict(body: dict[str, Any]) -> ArtifactDetail:
    """Parse a detail-shaped dict into :class:`ArtifactDetail`.

    One place for this rather than inlining it at each call site: the same
    shape comes back from ``GET /{id}/detail`` (:meth:`ApiClient.get_artifact_detail`)
    and from the ``artifact`` field of ``POST /{id}/edit``'s success response
    (:meth:`ApiClient.edit_artifact`) — both routes build it from the
    server's own ``read_detail`` — so parsing it once here means the two
    callers can't drift on which fields are required versus defaulted.
    """
    what = "artifact detail"
    body = _wire_row(body, what)
    return ArtifactDetail(
        id=str(_wire_get(body, "id", what, str, int)),
        name=_wire_get(body, "name", what, str),
        kind=_wire_get(body, "kind", what, str),
        updated_at=(
            _wire_get(body, "updated_at", what, str, nullable=True)
            if "updated_at" in body
            else None
        ),
        etag=_wire_get(body, "etag", what, str),
        shared=bool(body.get("shared", False)),
        body=body.get("body"),
        labels=_optional_list(body, "labels", what),
        summary=body.get("summary"),
    )


@dataclass(frozen=True)
class NoteWikiLink:
    """One outgoing ``[[wiki link]]`` in a note, with what it resolved to.

    ``state`` is the server's own word: ``resolved``, ``ambiguous`` or
    ``missing``. It is kept as a plain string rather than an enum so a
    state the server adds later still prints instead of failing to parse
    (``/api/v1`` is additive-only).

    ``note_id`` is the target note when the link resolved, ``None``
    otherwise; ``principal`` names the owner whose note it points at,
    when the server includes one.
    """

    text: str
    label: str
    state: str
    note_id: str | None = None
    principal: str | None = None


@dataclass(frozen=True)
class NoteLinks:
    """``GET /api/v1/artifacts/{id}/detail``, the link fields only.

    ``backlinks`` is deliberately untyped: ``contracts/api-v1.openapi.json``
    declares its entries only as open objects (``ArtifactDetail.backlinks``),
    so the raw entries are kept exactly as the server sent them. Typing
    them would either discard fields we cannot see or invent a schema the
    server has not promised; ``--json`` passes them through untouched.
    """

    artifact_id: str
    wiki_links: list[NoteWikiLink] = field(default_factory=list)
    backlinks: list[Any] = field(default_factory=list)
    #: ``wiki_links`` entries that were not objects and could not be read,
    #: kept exactly as the server sent them. Reported rather than silently
    #: dropped, so a changed server shape shows up in the output (and in
    #: full under ``--json``) instead of looking like a note with no links.
    skipped_wiki_links: list[Any] = field(default_factory=list)


def _note_links_from_dict(body: dict[str, Any], *, artifact_id: str | None = None) -> NoteLinks:
    """Parse the link fields out of a detail-shaped dict.

    An absent key means the server sent no links. A key that is present
    but not a list is a response-contract error, not an empty list: reading
    it as ``[]`` would print a note with links as an orphan and exit 0,
    which is indistinguishable from "this note has none". Guessing a
    different key name would be worse still, since that invents a contract
    the server has not documented.

    Inside a list, a ``wiki_links`` entry that is not an object is kept raw
    in ``skipped_wiki_links`` rather than failing the whole read, so one odd
    row does not hide the rest.
    """
    for name in ("wiki_links", "backlinks"):
        value = body.get(name)
        if value is not None and not isinstance(value, list):
            raise ApiError(
                status=200,
                body=str(body),
                detail=f"{name} was not a list ({type(value).__name__})",
            )
    links: list[NoteWikiLink] = []
    skipped: list[Any] = []
    for row in body.get("wiki_links") or []:
        if not isinstance(row, dict):
            skipped.append(row)
            continue
        target = row.get("note_id")
        principal = row.get("principal")
        links.append(
            NoteWikiLink(
                text=str(row.get("text") or ""),
                label=str(row.get("label") or ""),
                state=str(row.get("state") or ""),
                note_id=str(target) if target is not None else None,
                principal=str(principal) if principal is not None else None,
            )
        )
    backlinks = body.get("backlinks")
    return NoteLinks(
        artifact_id=artifact_id or str(body.get("id") or ""),
        wiki_links=links,
        # Already checked above: a list, or absent.
        backlinks=backlinks or [],
        skipped_wiki_links=skipped,
    )


# MIRROR: src/pepper/api/artifacts.py::ArtifactCreateResponse
@dataclass(frozen=True)
class ArtifactCreateResult:
    """Response of ``POST /api/v1/artifacts/new`` (:meth:`ApiClient.create_artifact`).

    Deliberately not a full :class:`ArtifactDetail` — the create route
    answers only ``id``/``name``/``etag`` (``ArtifactCreateResponse``
    server-side; a caller that wants the rest re-reads ``/detail``, which
    is exactly what a client that immediately opens what it just created
    would do anyway).
    """

    id: str
    name: str
    etag: str


class _ByteArrayUploadStream:
    """A seekable read-only view over a ``bytearray`` for multipart uploads.

    httpx treats only ``str``/``bytes`` as inline multipart content; any other
    object is read as a file-like stream. This adapter exposes the small
    ``read``/``seek``/``tell`` surface httpx uses, while keeping the original
    ``bytearray`` as the single backing buffer (no second full-size copy).
    """

    def __init__(self, buffer: bytearray) -> None:
        self._buffer = buffer
        self._pos = 0

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if whence == os.SEEK_SET:
            pos = offset
        elif whence == os.SEEK_CUR:
            pos = self._pos + offset
        elif whence == os.SEEK_END:
            pos = len(self._buffer) + offset
        else:
            raise ValueError(f"invalid whence: {whence}")
        if pos < 0:
            raise ValueError("negative seek position")
        self._pos = pos
        return self._pos

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._buffer):
            return b""
        end = len(self._buffer) if size < 0 else min(len(self._buffer), self._pos + size)
        chunk = bytes(self._buffer[self._pos : end])
        self._pos = end
        return chunk


class ApiClient:
    """Bearer-token client for one (server_url, token) pair.

    Constructed once per CLI invocation. Holds a single
    ``httpx.Client`` so connection reuse + TLS session caching
    work — matters less for the one-shot ``pepper chat`` path and
    more for the REPL, which sends many turns over one client.

    Use as a context manager (``with ApiClient(...) as api:``) so the
    underlying httpx client closes deterministically; the CLI's
    top-level handler does exactly that.
    """

    def __init__(
        self,
        *,
        server_url: str,
        token: SecretStr,
        timeout: float | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        # ``server_url`` is stored without trailing slash (the
        # credentials loader already strips it, but defense in depth
        # here matters because tests pass URLs directly).
        self._server_url = server_url.rstrip("/")
        # ``client`` is the test seam — pass an ``httpx.Client`` with a
        # ``MockTransport`` to exercise this module without a real
        # server. Production code constructs one for itself.
        self._client = client or make_http_client(
            timeout=DEFAULT_TIMEOUT if timeout is None else timeout
        )
        # Keep explicit caller/test timeouts intact. Only the normal CLI
        # default gets more time between SSE frames for a long model turn;
        # other API calls still use the ordinary 60-second limit.
        self._chat_stream_read_timeout = (
            client.timeout.read
            if client is not None
            else DEFAULT_CHAT_STREAM_READ_TIMEOUT
            if timeout is None
            else timeout
        )
        # Hold the :class:`SecretStr` rather than the pre-formatted
        # header — the unwrap happens at each request in
        # :meth:`_request` so the plaintext doesn't live on a long-
        # lived attribute that ``repr(api)`` could surface.
        self._token = token

    @property
    def server_url(self) -> str:
        """The server's base URL, without a trailing slash (a client resolves the
        server-relative links a message carries against it)."""
        return self._server_url

    @property
    def is_agent_token(self) -> bool:
        """Whether this client authenticates as a room's agent member (a ``pep_agt_`` token),
        which the server lets list notes only of a room it names."""
        return self._token.get_secret_value().startswith(AGENT_TOKEN_PREFIX)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------
    # Endpoint methods

    def whoami(self, *, timeout: float | None = None) -> Whoami:
        """``GET /api/v1/whoami``. Used by ``pepper login`` to validate
        a freshly-pasted token, and by ``pepper whoami`` to show the
        identity behind the current credentials. ``timeout`` shortens the
        wait for a caller that can do without the answer (the REPL banner)."""
        resp = self._request("GET", "/api/v1/whoami", timeout=timeout)
        return _whoami_from(_wire_row(resp.json(), "whoami response"), "whoami response")

    def rollout_keys(self, *, timeout: float | None = None) -> frozenset[str]:
        """``GET /api/v1/rollouts``: the rollout keys turned on for this token's person.

        A 404 means an older server with no rollout endpoint, so no key is on. Unknown
        keys are returned as-is and ignored by callers. A body that cannot be read raises,
        so a caller deciding what to show falls back to showing everything.
        """
        try:
            resp = self._request("GET", "/api/v1/rollouts", timeout=timeout)
        except ApiError as exc:
            if exc.status == 404:
                return frozenset()
            raise
        body = _wire_row(resp.json(), "rollouts response")
        keys = body.get("rollouts")
        if not isinstance(keys, list):
            raise _malformed("rollouts response field 'rollouts' has the wrong type")
        return frozenset(key for key in keys if isinstance(key, str))

    def get_agent_self(self) -> AgentSelf | None:
        """``GET /api/v1/groups/self``: who this agent token is. Agent tokens only (a PAT is a
        403). ``None`` when the server has no such route (a 404, an older server), so the caller
        keeps its earlier behaviour without an error."""
        try:
            resp = self._request("GET", "/api/v1/groups/self")
        except ApiError as exc:
            if exc.status == 404:
                return None
            raise
        # A body this can't read (a proxy's HTML page, a missing field) is no answer, the same
        # as an older server's: the caller keeps its earlier output rather than crashing.
        try:
            body = resp.json()
        except (ValueError, ApiError):
            return None
        if not isinstance(body, dict):
            return None
        person_id = body.get("person_id")
        display_name = body.get("display_name")
        room_count = body.get("room_count")
        if (
            not isinstance(person_id, str)
            or not isinstance(display_name, str)
            or not isinstance(room_count, int)
            or isinstance(room_count, bool)
        ):
            return None
        sponsor = body.get("sponsor_display_name")
        expires = body.get("expires_at")
        return AgentSelf(
            person_id=person_id,
            display_name=display_name,
            room_count=room_count,
            sponsor_display_name=sponsor if isinstance(sponsor, str) else None,
            expires_at=expires if isinstance(expires, str) else None,
        )

    def list_skills(self) -> list[SkillSummary]:
        """``GET /api/v1/skills``. Returns the calling user's skills
        (name, description, and whether each is a shared built-in).

        The REPL calls this once at startup to seed its slash-command
        completer. Errors propagate as :class:`ApiError` so the REPL
        can choose to bail (401) or degrade to static-only completion
        (everything else)."""
        resp = self._request("GET", "/api/v1/skills")
        return _wire_rows(resp.json(), "skill", _skill_summary_from_dict)

    def get_skill(self, name: str) -> SkillDetail:
        """``GET /api/v1/skills/{name}`` — full skill, yours or built-in.

        The server serves your row when you have one, else falls back to
        the shared built-in (``builtin=True`` in the result). 404 →
        :class:`ApiError`."""
        resp = self._request("GET", f"/api/v1/skills/{name}")
        return _skill_detail_from_dict(resp.json())

    def create_skill(
        self,
        *,
        name: str,
        description: str,
        body: str,
        model: str | None = None,
        toolsets: list[str] | None = None,
        max_tool_rounds: int | None = None,
    ) -> SkillDetail:
        """``POST /api/v1/skills``. 409 when you already have the name;
        422 with the server's issue list on invalid input."""
        payload: dict = {"name": name, "description": description, "body": body}
        if model is not None:
            payload["model"] = model
        if toolsets:
            payload["toolsets"] = toolsets
        if max_tool_rounds is not None:
            payload["max_tool_rounds"] = max_tool_rounds
        resp = self._request("POST", "/api/v1/skills", json=payload)
        return _skill_detail_from_dict(resp.json())

    def update_skill(
        self,
        *,
        name: str,
        description: str,
        body: str,
        model: str | None = None,
        toolsets: list[str] | None = None,
        max_tool_rounds: int | None = None,
    ) -> SkillDetail:
        """``PUT /api/v1/skills/{name}`` — full replace of YOUR row.

        Extras omitted are cleared server-side, so callers pass exactly
        what the edited document declares. A built-in-only name 404s
        (create a same-named skill to override it instead)."""
        payload: dict = {"description": description, "body": body}
        if model is not None:
            payload["model"] = model
        if toolsets:
            payload["toolsets"] = toolsets
        if max_tool_rounds is not None:
            payload["max_tool_rounds"] = max_tool_rounds
        resp = self._request("PUT", f"/api/v1/skills/{name}", json=payload)
        return _skill_detail_from_dict(resp.json())

    def delete_skill(self, name: str) -> None:
        """``DELETE /api/v1/skills/{name}`` — your row only; 404 otherwise."""
        self._request("DELETE", f"/api/v1/skills/{name}")

    def list_room_skills(self, group_id: str) -> list[RoomSkill]:
        """``GET /api/v1/groups/{id}/skills``. Every skill shared with the
        room, for any member — including ones a room turn cannot run now."""
        resp = self._request("GET", _room_skills_path(group_id))
        body = resp.json()
        return _wire_rows(body, "room skill", _room_skill_from_dict)

    def get_room_skill(self, group_id: str, grant_id: str) -> RoomSkillDetail:
        """``GET /api/v1/groups/{id}/skills/{grant_id}``. 404 for an id that
        is not one of this room's grants."""
        resp = self._request("GET", f"{_room_skills_path(group_id)}/{grant_id}")
        body = resp.json()
        body = _wire_row(body, "room skill response")
        return RoomSkillDetail(
            row=_room_skill_from_dict(body),
            skill=_skill_detail_from_dict(_wire_get(body, "skill", "room skill response", dict)),
        )

    def share_room_skill(self, group_id: str, name: str) -> RoomSkill:
        """``POST /api/v1/groups/{id}/skills`` — share one of YOUR skills.

        Idempotent: sharing one the room already holds answers the same row.
        404 no such skill of yours · 409 a room that takes no skills · 422 a
        skill a room cannot run."""
        resp = self._request("POST", _room_skills_path(group_id), json={"name": name})
        body = resp.json()
        body = _wire_row(body, "share room skill response")
        return _room_skill_from_dict(body)

    def revoke_room_skill(self, group_id: str, grant_id: str) -> None:
        """``DELETE /api/v1/groups/{id}/skills/{grant_id}`` — stop sharing it.
        The skill is untouched. 403 unless it is your skill or you own the
        room; 404 for an id that is not one of this room's grants."""
        self._request("DELETE", f"{_room_skills_path(group_id)}/{grant_id}")

    def list_todos(
        self,
        *,
        status: str = "open",
        group_id: str | None = None,
        mine: bool = False,
        asked: bool = False,
        skip_bad_rows: bool = False,
    ) -> list[TodoEntry]:
        """``GET /api/v1/todos?status=`` (a room's: ``/api/v1/groups/{id}/todos``).

        ``status`` is one of ``open`` (default) / ``done`` / ``dismissed``
        / ``all``; the server 422s anything else. Open items come back
        ordered by due date (soonest first, undated last).

        ``mine`` keeps what someone asked of the caller: ``asked_of_me=true`` on
        the caller's own list (every room), ``assignee=me`` on a room's list.
        ``asked`` keeps what the caller asked (``requester=me``) and is a room
        list's filter only; the server does the filtering."""
        path = f"{_todos_path(group_id)}?status={status}"
        if mine:
            path += "&assignee=me" if group_id else "&asked_of_me=true"
        if asked:
            if not group_id:
                raise ValueError("asked is a room list's filter: pass group_id")
            path += "&requester=me"
        resp = self._request("GET", path)
        body = resp.json()
        if not skip_bad_rows:
            return _wire_rows(body, "todo", _todo_from_dict)
        raw_items = _wire_list(body, "todos")
        todos = TodoList()
        for item in raw_items:
            try:
                todos.append(_todo_from_dict(_wire_row(item, "todo")))
            except ApiError:
                todos.skipped += 1
        return todos

    def list_room_todos(self, *, mine: bool = False) -> RoomTodosList:
        """``GET /api/v1/todos/rooms``: the todos on each of the caller's rooms.

        Most recently active room first; a room with no todos is left out. Items are open
        and closed together. ``mine`` sends ``assignee=me`` (only the asks made of the
        caller). ``degraded`` is true when the server could not list the caller's rooms.
        """
        path = "/api/v1/todos/rooms" + ("?assignee=me" if mine else "")
        # MIRROR: src/pepper/api/router.py::list_room_todos
        body = self._request("GET", path).json()
        what = "room todos response"
        body = _wire_row(body, what)
        rooms: list[RoomTodos] = []
        # A room that is not an object, or has no id, and an item that is not an object are
        # left out, as this read always has; a todo object of the wrong shape fails it.
        for raw in _wire_get(body, "rooms", what, list):
            if not isinstance(raw, dict) or "group_id" not in raw:
                continue
            raw_items = _optional_list(raw, "items", "room todos")
            objects = [item for item in raw_items if isinstance(item, dict)]
            # An object that is not a todo means the shape is not the one this client knows:
            # that fails the whole read (the caller shows your own list and no rooms).
            rooms.append(
                RoomTodos(
                    group_id=str(_wire_get(raw, "group_id", "room todos", str, int)),
                    name=_wire_opt(raw, "name", "room todos", "", str),
                    items=_wire_rows(objects, "room todo", _room_todo_from_dict),
                )
            )
        return RoomTodosList(rooms=rooms, degraded=bool(body.get("degraded")))

    def calendar_range(
        self, *, start: str, days: int, principal: str | None = None, view: str | None = None
    ) -> dict[str, Any]:
        """``GET /api/v1/calendars/range?start=YYYY-MM-DD&days=N[&principal=][&view=]`` (1-31 days).

        ``principal`` is a room id: the room's calendar view instead of the caller's. ``view``
        asks for the person's saved view: ``saved`` leaves out hidden calendars, and ``week``
        also takes its dates from their week settings (the week ``start`` is in).
        Returns the server's preformatted agenda payload as-is."""
        return self._calendar_object(
            "range", start=start, days=days, principal=principal, view=view
        )

    def _calendar_object(
        self, route: str, *, start: str, days: int, principal: str | None, view: str | None = None
    ) -> dict[str, Any]:
        path = f"/api/v1/calendars/{route}?start={start}&days={days}"
        if principal is not None:
            path += f"&principal={principal}"
        if view is not None:
            path += f"&view={view}"
        resp = self._request("GET", path)
        body = resp.json()
        return _wire_row(body, "calendar object response")

    def calendar_environment(self, *, dates: list[str], focus: str) -> dict[str, Any]:
        """``GET /api/v1/calendars/environment``: per-day weather and daylight (read-only)."""
        return self._get_object(
            f"/api/v1/calendars/environment?dates={','.join(dates)}&focus={focus}"
        )

    def calendar_travel(self, token: str) -> dict[str, Any]:
        """``GET /api/v1/calendars/travel``: drive facts for one signed leg from the range."""
        return self._get_object(f"/api/v1/calendars/travel?mode=drive&t={token}")

    def calendar_schedule_plan(self) -> dict[str, Any]:
        """``GET /api/v1/calendars/schedule-plan``: today's schedule plan, read-only."""
        return self._get_object("/api/v1/calendars/schedule-plan")

    def calendar_feed(self) -> dict[str, Any]:
        """``GET /api/v1/calendars/feed``: the subscribe feed's status and sources. Never carries
        the link (only its hash is stored)."""
        return self._feed_object("GET", "")

    def calendar_feed_enable(self, consent_to: list[str] | None = None) -> dict[str, Any]:
        """``POST /api/v1/calendars/feed/enable``: status plus ``url`` and ``webcal_url``, shown
        once (409 when already on). The URL is a credential: callers print it, never keep it.

        No body is sent unless ``consent_to`` is given, then ``{"consent": true, "calendars":
        consent_to}``: the answer to a first publish's 409 ``consent_required`` once the person
        has agreed to its disclosure, naming the calendar ids that answer listed. The server
        publishes only those still selected."""
        body = None if consent_to is None else {"consent": True, "calendars": consent_to}
        return self._feed_object("POST", "/enable", json=body)

    def calendar_feed_rotate(self) -> dict[str, Any]:
        """``POST /api/v1/calendars/feed/rotate``: a new link, same shape as enable (409 when
        the feed is off). The old link stops working."""
        return self._feed_object("POST", "/rotate")

    def calendar_feed_disable(self) -> dict[str, Any]:
        """``POST /api/v1/calendars/feed/disable``: turn the feed off (idempotent)."""
        return self._feed_object("POST", "/disable")

    def calendar_feed_sources(self, changes: dict[str, Any]) -> dict[str, Any]:
        """``PATCH /api/v1/calendars/feed/sources``: only the keys in ``changes`` are sent
        (``calendars``, ``follows_off``, ``titles_off``, ``detail``, ``meals``, ``workouts``,
        ``todos``, ``consent``); the server leaves the rest alone."""
        return self._feed_object("PATCH", "/sources", json=changes)

    def _feed_object(
        self, method: str, suffix: str, *, json: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        resp = self._request(method, f"/api/v1/calendars/feed{suffix}", json=json)
        body = resp.json()
        return _wire_row(body, "feed object response")

    def achievements(self) -> dict[str, Any]:
        """``GET /api/v1/achievements``: the token's own sticker book, every sticker in order.

        404 when the ``achievements`` rollout does not reach the caller (or an older server).
        """
        return self._get_object("/api/v1/achievements")

    def profile(self) -> ProfileResponse:
        """``GET /api/v1/profile``: the token owner's profile links.

        404 when the ``profiles`` rollout does not reach the caller (or an older server).
        """
        return _profile_from_dict(self._request("GET", "/api/v1/profile").json())

    def usage(self) -> UsageResponse:
        """``GET /api/v1/usage``: the token owner's allowance, in days.

        404 when the ``allowance-view`` rollout does not reach the caller (or an older server).
        """
        return _usage_from_dict(self._request("GET", "/api/v1/usage").json())

    def graph_people(
        self,
        query: str | None = None,
        *,
        limit: int = 10,
        cursor: str | None = None,
        label: str | None = None,
        reach_out: bool = False,
    ) -> dict[str, Any]:
        """``GET /api/v1/graph/people``: people matching ``query``, else the strongest ties.

        ``cursor`` is a ``next_cursor`` from the page before. ``label`` keeps the people who wear
        that label id, ``reach_out`` the people due a message. 404 when the ``entity-graph``
        rollout does not reach the caller, or (with ``label`` or ``reach_out``) the
        ``people-page`` rollout does not; 422 for a cursor the server rejects.
        """
        params: dict[str, str] = {"limit": str(limit)}
        if query:
            params["q"] = query
        if cursor:
            params["cursor"] = cursor
        if label:
            params["label"] = label
        if reach_out:
            params["reach_out"] = "true"
        return self._get_object(f"/api/v1/graph/people?{urlencode(params)}")

    def graph_labels(self) -> dict[str, Any]:
        """``GET /api/v1/graph/labels``: the caller's people labels by name, each with how many
        people wear it. 404 when the ``people-page`` rollout does not reach the caller."""
        return self._get_object("/api/v1/graph/labels")

    def graph_label_create(self, *, name: str, colour: str | None) -> dict[str, Any]:
        """``POST /api/v1/graph/labels``: make one of the caller's people labels.

        ``colour`` is sent only when given; the contract allows null or absent.
        201 with the created label; 404 when the ``people-page`` rollout does
        not reach the caller, 422 for a name the server rejects."""
        payload: dict[str, Any] = {"name": name}
        if colour is not None:
            payload["colour"] = colour
        resp = self._request("POST", "/api/v1/graph/labels", json=payload)
        return _wire_row(resp.json(), "label create response")

    def graph_label_update(
        self, label_id: str, *, name: str | None, colour: str | None
    ) -> dict[str, Any]:
        """``PATCH /api/v1/graph/labels/{id}``: rename or recolour one label.

        Only the fields given are sent, and ``colour: null`` clears it. 404 for
        an id that is not one of the caller's labels or the rollout being off,
        422 for a name the server rejects."""
        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = name
        if colour is not None:
            # "" is the CLI's clear form; the contract spells it null.
            payload["colour"] = colour or None
        resp = self._request(
            "PATCH", f"/api/v1/graph/labels/{quote(label_id, safe='')}", json=payload
        )
        return _wire_row(resp.json(), "label update response")

    def graph_label_delete(self, label_id: str) -> None:
        """``DELETE /api/v1/graph/labels/{id}``: delete one of the caller's labels (204).

        404 for an id that is not one of the caller's labels or the rollout
        being off."""
        self._request("DELETE", f"/api/v1/graph/labels/{quote(label_id, safe='')}")

    def graph_person_labels_set(self, entity_id: str, label_ids: list[str]) -> dict[str, Any]:
        """``PUT /api/v1/graph/people/{id}/labels``: set the labels a person wears.

        The list replaces the person's labels wholesale (``[]`` clears them).
        404 for an id that is not one of the caller's people or the rollout
        being off, 422 for a label id the server rejects."""
        resp = self._request(
            "PUT",
            f"/api/v1/graph/people/{quote(entity_id, safe='')}/labels",
            json={"label_ids": label_ids},
        )
        return _wire_row(resp.json(), "person labels response")

    def graph_person_birthday_set(
        self, entity_id: str, *, month: int, day: int, year: int | None
    ) -> dict[str, Any]:
        """``PUT /api/v1/graph/people/{id}/birthday``: set a person's birthday.

        ``year`` is optional (null or omitted both mean no year). 404 for an
        id that is not one of the caller's people or the rollout being off,
        422 for a month, day or year the server rejects."""
        payload: dict[str, Any] = {"month": month, "day": day}
        if year is not None:
            payload["year"] = year
        resp = self._request(
            "PUT",
            f"/api/v1/graph/people/{quote(entity_id, safe='')}/birthday",
            json=payload,
        )
        return _wire_row(resp.json(), "birthday response")

    def graph_person_birthday_clear(self, entity_id: str) -> dict[str, Any]:
        """``DELETE /api/v1/graph/people/{id}/birthday``: clear a person's birthday.

        200 with ``birthday: null``; 404 for an id that is not one of the
        caller's people or the rollout being off."""
        resp = self._request("DELETE", f"/api/v1/graph/people/{quote(entity_id, safe='')}/birthday")
        return _wire_row(resp.json(), "birthday response")

    def graph_person_note_create(self, entity_id: str) -> dict[str, Any]:
        """``POST /api/v1/graph/people/{id}/note``: get or create a person's note (200).

        Sends an empty POST (no request body). The first call creates the note
        titled with the person's name (``created: true``); later calls return
        that same note (``created: false``). 404 for an id that is not one of
        the caller's people or the rollout being off, 422 for a rejected id."""
        resp = self._request("POST", f"/api/v1/graph/people/{quote(entity_id, safe='')}/note")
        data = _wire_row(resp.json(), "person note response")
        note = data.get("note")
        if not isinstance(note, dict):
            raise _malformed("person note response missing 'note' object")
        note_id = note.get("id")
        if not isinstance(note_id, str) or not note_id.strip():
            raise _malformed("person note response missing 'id'")
        for key in ("title", "url"):
            if not isinstance(note.get(key), str):
                raise _malformed(f"person note response missing '{key}'")
        if not isinstance(data.get("created"), bool):
            raise _malformed("person note response missing 'created' boolean")
        return data

    def graph_meeting_people(self, event_id: str) -> dict[str, Any]:
        """``GET /api/v1/graph/meetings/people``: the People section of one meeting: each attendee
        with what is open with them, when this group last met, and the notes that name them.
        404 when the ``people-page`` rollout does not reach the caller."""
        q = urlencode({"event": event_id})
        return self._get_object(f"/api/v1/graph/meetings/people?{q}")

    def graph_event_brief(self, event_id: str) -> dict[str, Any]:
        """``GET /api/v1/graph/meetings/brief``: a card for each attendee of one calendar event."""
        return self._get_object(f"/api/v1/graph/meetings/brief?{urlencode({'event': event_id})}")

    def graph_upcoming(self, *, limit: int = 5) -> dict[str, Any]:
        """``GET /api/v1/graph/meetings/upcoming``: the next meetings, each with attendee cards."""
        return self._get_object(f"/api/v1/graph/meetings/upcoming?{urlencode({'limit': limit})}")

    def graph_person(self, entity_id: str, *, reveal: bool = False) -> dict[str, Any]:
        """``GET /api/v1/graph/people/{id}``: one of the caller's people, as the People page shows.

        A sensitive person comes back with ``withheld`` set and only the header and upcoming
        meetings unless ``reveal``. 404 for an id that is not the caller's person, or either the
        ``entity-graph`` or the ``people-page`` rollout not reaching the caller.
        """
        q = urlencode({"reveal": "true" if reveal else "false"})
        return self._get_object(f"/api/v1/graph/people/{quote(entity_id, safe='')}?{q}")

    def graph_person_activity(
        self, entity_id: str, *, cursor: str | None = None, reveal: bool = False
    ) -> dict[str, Any]:
        """``GET /api/v1/graph/people/{id}/activity``: ten of a person's mail, meetings and room
        messages, newest first. ``next_cursor`` pages; 422 for a cursor the server rejects."""
        params = {"reveal": "true" if reveal else "false", **({"cursor": cursor} if cursor else {})}
        person = quote(entity_id, safe="")
        return self._get_object(f"/api/v1/graph/people/{person}/activity?{urlencode(params)}")

    def graph_entity(self, entity_id: str, *, history: bool = False) -> dict[str, Any]:
        """``GET /api/v1/graph/entities/{id}``: one of the caller's entities with its edges.

        404 for an unknown id, another owner's id, or the ``entity-graph`` rollout being off.
        """
        q = urlencode({"history": "true" if history else "false"})
        return self._get_object(f"/api/v1/graph/entities/{quote(entity_id, safe='')}?{q}")

    def graph_room_entity(
        self, room_id: str, entity_id: str, *, history: bool = False
    ) -> dict[str, Any]:
        """``GET /api/v1/graph/rooms/{room}/entities/{id}``: one entity of a room's own graph.

        The same page shape as :meth:`graph_entity`, read from the room's graph (its follows and
        inferred interest), never the caller's. 404 for a non-member, a room off the
        ``entity-graph-rooms`` rollout, or an id that is not the room's.
        """
        q = urlencode({"history": "true" if history else "false"})
        room, entity = quote(room_id, safe=""), quote(entity_id, safe="")
        return self._get_object(f"/api/v1/graph/rooms/{room}/entities/{entity}?{q}")

    def graph_stories(
        self, *, room_id: str | None = None, mine_only: bool = False, limit: int = 20
    ) -> dict[str, Any]:
        """``GET /api/v1/graph/stories``: the news stories the caller opened, ranked by their
        interest, then the active ones in their feeds they have not opened (``mine_only`` drops
        those). With ``room_id``, ``GET /api/v1/graph/rooms/{room}/stories``: the room's own.

        404 for the ``entity-graph`` rollout being off; with a room, also for a non-member or a
        room off ``entity-graph-rooms``.
        """
        params: dict[str, Any] = {"limit": limit}
        if mine_only:
            params["mine"] = "only"
        if room_id is None:
            return self._get_object(f"/api/v1/graph/stories?{urlencode(params)}")
        room = quote(room_id, safe="")
        return self._get_object(f"/api/v1/graph/rooms/{room}/stories?{urlencode(params)}")

    def graph_story(self, story_id: str, *, room_id: str | None = None) -> dict[str, Any]:
        """``GET /api/v1/graph/stories/{id}``: one story by any id it had, with its items, the
        names it carries and the caller's interest. With ``room_id``, the room's page at
        ``GET /api/v1/graph/rooms/{room}/stories/{id}``.

        404 when no item of the story is visible (or for the reasons :meth:`graph_stories` gives).
        """
        story = quote(story_id, safe="")
        if room_id is None:
            return self._get_object(f"/api/v1/graph/stories/{story}")
        return self._get_object(f"/api/v1/graph/rooms/{quote(room_id, safe='')}/stories/{story}")

    def graph_catalog(self, catalog_id: str, *, history: bool = False) -> dict[str, Any]:
        """``GET /api/v1/graph/catalog/{id}``: a catalog entry and the caller's entities on it."""
        q = urlencode({"history": "true" if history else "false"})
        return self._get_object(f"/api/v1/graph/catalog/{quote(catalog_id, safe='')}?{q}")

    def graph_catalog_lookup(
        self, scheme: str, value: str, *, history: bool = False
    ) -> dict[str, Any]:
        """``GET /api/v1/graph/catalog?scheme=&value=``: the same page, by one external id."""
        q = urlencode({"scheme": scheme, "value": value, "history": "true" if history else "false"})
        return self._get_object(f"/api/v1/graph/catalog?{q}")

    def graph_merge(self, from_id: str, into_id: str) -> dict[str, Any]:
        """``POST /api/v1/graph/merge``: merge two of the caller's entities.

        409 carries the guard's reason code in ``detail``; 404 is an id that is not the caller's
        or the rollout being off."""
        return self._post_object("/api/v1/graph/merge", {"from_id": from_id, "into_id": into_id})

    def graph_merges(self, entity_id: str) -> dict[str, Any]:
        """``GET /api/v1/graph/merges?entity_id=``: merges into an entity's merged group."""
        return self._get_object(f"/api/v1/graph/merges?{urlencode({'entity_id': entity_id})}")

    def graph_undo_merge(self, log_id: str) -> dict[str, Any]:
        """``POST /api/v1/graph/merges/{log_id}/undo``: undo one user merge."""
        return self._post_object(f"/api/v1/graph/merges/{quote(log_id, safe='')}/undo", None)

    def graph_duplicates(self) -> dict[str, Any]:
        """``GET /api/v1/graph/duplicates``: likely duplicate people, computed on read."""
        return self._get_object("/api/v1/graph/duplicates")

    def graph_not_same(self, a_id: str, b_id: str) -> dict[str, Any]:
        """``POST /api/v1/graph/not-same``: mark two entities as different people."""
        return self._post_object("/api/v1/graph/not-same", {"a_id": a_id, "b_id": b_id})

    def graph_suggestions(self, entity_id: str | None = None) -> dict[str, Any]:
        """``GET /api/v1/graph/suggestions``: the caller's open "same thing?" questions, newest
        first, narrowed to one entity's with ``entity_id``."""
        q = f"?{urlencode({'entity_id': entity_id})}" if entity_id else ""
        return self._get_object(f"/api/v1/graph/suggestions{q}")

    def graph_decide(self, suggestion_id: str, answer: str) -> dict[str, Any]:
        """``POST /api/v1/graph/suggestions/{id}/decide``: answer one question (``same``,
        ``different`` or ``not_sure``)."""
        path = f"/api/v1/graph/suggestions/{quote(suggestion_id, safe='')}/decide"
        return self._post_object(path, {"answer": answer})

    def graph_households(self) -> dict[str, Any]:
        """``GET /api/v1/graph/households``: the caller's households."""
        return self._get_object("/api/v1/graph/households")

    def graph_household_create(
        self, name: str, address: str, member_ids: list[str]
    ) -> dict[str, Any]:
        """``POST /api/v1/graph/households``: a household of one address."""
        body = {"name": name, "address": address, "member_ids": member_ids}
        return self._post_object("/api/v1/graph/households", body)

    def graph_household_add(self, household_id: str, entity_id: str) -> dict[str, Any]:
        """``POST /api/v1/graph/households/{id}/members``."""
        path = f"/api/v1/graph/households/{quote(household_id, safe='')}/members"
        return self._post_object(path, {"entity_id": entity_id})

    def graph_household_remove(
        self, household_id: str, entity_id: str | None = None
    ) -> dict[str, Any]:
        """``POST /api/v1/graph/households/{id}/members/remove``; no ``entity_id`` removes the
        caller."""
        path = f"/api/v1/graph/households/{quote(household_id, safe='')}/members/remove"
        return self._post_object(path, {"entity_id": entity_id})

    def graph_household_dissolve(
        self, household_id: str, into_id: str | None = None
    ) -> dict[str, Any]:
        """``POST /api/v1/graph/households/{id}/dissolve``: its address goes back to ``into_id``
        (or the household turns back into a person in place)."""
        path = f"/api/v1/graph/households/{quote(household_id, safe='')}/dissolve"
        return self._post_object(path, {"into_id": into_id})

    def graph_me(self) -> dict[str, Any]:
        """``GET /api/v1/graph/me``: the addresses the caller marked as their own."""
        return self._get_object("/api/v1/graph/me")

    def graph_me_mark(
        self, entity_id: str, addresses: list[str] | None = None, *, every: bool = False
    ) -> dict[str, Any]:
        """``POST /api/v1/graph/me``: mark ``addresses`` of an entity (or ``every`` one it has)
        as the caller's own. Exactly one of the two is sent. 409 carries the reason in
        ``detail``; 503 is ``groups_unavailable`` or a busy server."""
        body: dict[str, Any] = {"entity_id": entity_id}
        if every:
            body["all"] = True
        else:
            body["addresses"] = addresses
        return self._post_object("/api/v1/graph/me", body)

    def graph_me_unmark(self, address: str) -> dict[str, Any]:
        """``DELETE /api/v1/graph/me``: take one address off the caller's marks."""
        resp = self._request("DELETE", "/api/v1/graph/me", json={"address": address})
        body = resp.json()
        return _wire_row(body, "graph me unmark response")

    def _post_object(self, path: str, payload: dict[str, Any] | None) -> dict[str, Any]:
        resp = self._request("POST", path, json=payload)
        body = resp.json()
        return _wire_row(body, "post object response")

    def _get_object(self, path: str) -> dict[str, Any]:
        resp = self._request("GET", path)
        body = resp.json()
        return _wire_row(body, "get object response")

    def create_todo(
        self,
        *,
        title: str,
        details: str | None = None,
        priority: str | None = None,
        due_date: str | None = None,
        due: str | None = None,
        group_id: str | None = None,
        assignee_person_id: str | None = None,
        next_action: str | None = None,
    ) -> TodoEntry:
        """``POST /api/v1/todos`` (a room's: ``/api/v1/groups/{id}/todos``).

        ``due_date`` is an ISO-8601 string (timezone-aware); ``due`` is a bare
        ``YYYY-MM-DD`` day, stored date-only. Both are a soft deadline for
        display/sort, never a trigger. ``assignee_person_id`` (a room's list
        only) is a member's roster person id: the todo becomes an ask of that
        member; the server refuses a non-member, an agent, or the caller, and an
        over-long title or details, with a 422 that says why. Returns the
        created row."""
        payload: dict[str, Any] = {"title": title}
        for key, value in (
            ("details", details),
            ("priority", priority),
            ("due_date", due_date),
            ("due", due),
            ("assignee_person_id", assignee_person_id),
            ("next_action", next_action),
        ):
            if value is not None:
                payload[key] = value
        resp = self._request("POST", _todos_path(group_id), json=payload)
        return _todo_from_dict(resp.json())

    def complete_todo(self, todo_id: str, *, group_id: str | None = None) -> TodoEntry:
        """``POST …/todos/{id}/done``. Mark done and release its held time (idempotent).

        Raises :class:`ApiError` (404) if the id is unknown or not the
        calling user's (or room's) — the CLI surfaces that as "not found, or
        not yours"."""
        return self._todo_verb(todo_id, "done", group_id)

    def dismiss_todo(
        self, todo_id: str, *, group_id: str | None = None, reason: str | None = None
    ) -> TodoEntry:
        """``POST …/todos/{id}/dismiss``. Close without completing.

        On an ask, the person asked turning it down (a decline) and the person
        who asked taking it back (a withdraw) both come here. ``reason`` is sent
        when given and is optional; any refusal is the server's, shown as it came."""
        if reason is None:
            return self._todo_verb(todo_id, "dismiss", group_id)
        resp = self._request(
            "POST", f"{_todos_path(group_id)}/{todo_id}/dismiss", json={"reason": reason}
        )
        return _todo_from_dict(resp.json())

    def edit_todo(
        self,
        todo_id: str,
        fields: dict[str, Any],
        *,
        group_id: str | None = None,
    ) -> TodoEntry:
        """``PATCH …/todos/{id}``: only the keys of ``fields`` change.

        ``fields`` is sent as the body: ``title``, ``details``, ``priority``,
        ``due`` (a ``YYYY-MM-DD`` day), ``due_date`` (an ISO-8601 instant) and,
        on a room's todo, ``assignee_person_id`` (ask that member, or reassign an
        ask). A key set to ``None`` clears that field (not ``title``). On an ask
        only the person who asked may edit, and both copies follow. A 409 means
        the todo changed under the edit (or the ask is not in a state that can
        be edited); a 403 is someone else's ask."""
        resp = self._request("PATCH", f"{_todos_path(group_id)}/{todo_id}", json=fields)
        return _todo_from_dict(resp.json())

    def reopen_todo(self, todo_id: str, *, group_id: str | None = None) -> TodoEntry:
        """``POST …/todos/{id}/reopen``. Put a done or dismissed todo back on the list."""
        return self._todo_verb(todo_id, "reopen", group_id)

    def _todo_verb(self, todo_id: str, verb: str, group_id: str | None) -> TodoEntry:
        resp = self._request("POST", f"{_todos_path(group_id)}/{todo_id}/{verb}")
        return _todo_from_dict(resp.json())

    # ------------------------------------------------------------------
    # Scheduled tasks (``/api/v1/scheduled-tasks``)
    #
    # The whole surface, reads and writes. Writes reach the same service
    # layer the agent tools and the web page use, so cron validation, the
    # next-fire recomputation and the destination eligibility gate behave
    # identically here — a task created from the CLI is not a second kind
    # of task.

    def list_scheduled_tasks(
        self, *, include_inactive: bool = False, group_id: str | None = None
    ) -> list[ScheduledTaskSummary]:
        """``GET /api/v1/scheduled-tasks``. The user's tasks, by name.

        Cancelled tasks and spent one-shots are excluded unless
        ``include_inactive`` — matching the web page's default.

        With ``group_id``, ``GET /api/v1/groups/{id}/scheduled-tasks``: that
        room's tasks, readable by any member, as
        :class:`RoomScheduledTaskSummary` rows."""
        query = "?include_inactive=true" if include_inactive else ""
        resp = self._request("GET", f"{_scheduled_tasks_path(group_id)}{query}")
        body = resp.json()
        if group_id:
            return [*_wire_rows(body, "room scheduled task", _room_scheduled_task_from_dict)]
        return _wire_rows(body, "scheduled task", _scheduled_task_from_dict)

    def get_scheduled_task(
        self, task_id: str, *, group_id: str | None = None
    ) -> ScheduledTaskDetail:
        """``GET /api/v1/scheduled-tasks/{id}``. Config + most recent fire.

        404 whether the id is unknown or belongs to another user — the
        server never distinguishes the two.

        With ``group_id``, ``GET /api/v1/groups/{id}/scheduled-tasks/{task}``:
        a room task, readable by any member, with the ``group_*`` fields set."""
        resp = self._request("GET", f"{_scheduled_tasks_path(group_id)}/{task_id}")
        row = _wire_row(resp.json(), "scheduled task")
        latest = row.get("latest_run")
        return ScheduledTaskDetail(
            **_scheduled_task_fields(row),
            latest_run=_scheduled_run_from_dict(latest) if latest else None,
            group_name=row.get("group_name"),
            group_members=row.get("group_members") or [],
            group_delivery=row.get("group_delivery"),
        )

    def list_scheduled_task_runs(
        self,
        task_id: str,
        *,
        limit: int = 20,
        before: str | None = None,
        before_id: str | None = None,
        group_id: str | None = None,
    ) -> list[ScheduledTaskRunEntry]:
        """``GET /api/v1/scheduled-tasks/{id}/runs``. Fire history, newest first.

        The server caps ``limit`` at 100. ``before`` (a ``fired_at``) and
        ``before_id`` (that row's id) are the keyset cursor for the next, older
        page; the server refuses ``before_id`` without ``before``.

        With ``group_id``, the room route under
        ``/api/v1/groups/{id}/scheduled-tasks`` — any member may read."""
        resp = self._request(
            "GET",
            f"{_scheduled_tasks_path(group_id)}/{task_id}/runs",
            params=_keyset_params(limit, before, before_id),
        )
        body = resp.json()
        return _wire_rows(body, "scheduled task run", _scheduled_run_from_dict)

    def get_scheduled_task_thread(
        self,
        task_id: str,
        *,
        limit: int = 20,
        before: str | None = None,
        before_id: str | None = None,
        group_id: str | None = None,
    ) -> list[ScheduledTaskMessage]:
        """``GET /api/v1/scheduled-tasks/{id}/thread``. The newest ``limit``
        messages of the task's own conversation, oldest first within the
        page. The server caps ``limit`` at 100. ``before`` (a ``created_at``)
        and ``before_id`` (that message's id) page back to older messages.

        With ``group_id``, the room route under
        ``/api/v1/groups/{id}/scheduled-tasks`` — any member may read."""
        resp = self._request(
            "GET",
            f"{_scheduled_tasks_path(group_id)}/{task_id}/thread",
            params=_keyset_params(limit, before, before_id),
        )
        body = resp.json()
        return _wire_rows(body, "scheduled task message", _scheduled_message_from_dict)

    def create_scheduled_task(
        self,
        *,
        name: str,
        prompt: str | None = None,
        cron: str | None = None,
        run_at: str | None = None,
        timezone: str | None = None,
        description: str | None = None,
        destinations: list[str] | None = None,
        group_id: str | None = None,
        topic: str | None = None,
        skill: str | None = None,
    ) -> ScheduledTaskSummary:
        """``POST /api/v1/scheduled-tasks``. Schedule a new task.

        Exactly one of ``cron`` (recurring) or ``run_at`` (a one-off, ISO
        8601 *with* an offset). ``destinations`` omitted inherits the
        user's notification preference; pass ``[]`` for a silent task.
        409 when an active task already holds ``name``; 422 for an invalid
        cron, a past ``run_at``, or an unreachable destination.

        With ``group_id``, ``POST /api/v1/groups/{id}/scheduled-tasks``: a
        task on that room — a room owner's write (403 otherwise). A room
        task takes exactly one of ``cron`` / ``run_at`` and at least one of
        ``prompt`` / ``skill`` (a room-granted skill's name; 422 otherwise),
        and has no description, so ``description`` is never sent. Keys the
        caller left unset are *omitted*, never sent as ``null`` (the server
        types ``prompt`` and ``cron`` as strings). ``destinations`` omitted
        leaves the delivery to the server, and ``topic`` (which needs
        ``destinations``) names the room topic a ``groups_service`` delivery
        posts into. 409 for a taken name or a room at its task budget.
        """
        if group_id:
            if topic is not None and destinations is None:
                msg = "topic needs explicit destinations"
                raise ValueError(msg)
            room_payload: dict[str, Any] = {"name": name}
            if prompt is not None:
                room_payload["prompt"] = prompt
            if skill is not None:
                room_payload["skill"] = skill
            if cron is not None:
                room_payload["cron"] = cron
            if run_at is not None:
                room_payload["run_at"] = run_at
            if timezone is not None:
                room_payload["timezone"] = timezone
            if destinations is not None:
                room_payload["delivery"] = _room_delivery(destinations, topic)
            resp = self._request("POST", _scheduled_tasks_path(group_id), json=room_payload)
            return _room_scheduled_task_from_dict(resp.json())
        if prompt is None or skill is not None:
            msg = "a personal task needs a prompt and takes no skill"
            raise ValueError(msg)
        payload: dict[str, Any] = {"name": name, "prompt": prompt}
        if cron is not None:
            payload["cron"] = cron
        if run_at is not None:
            payload["run_at"] = run_at
        if timezone is not None:
            payload["timezone"] = timezone
        if description is not None:
            payload["description"] = description
        if destinations is not None:
            payload["destinations"] = destinations
        resp = self._request("POST", "/api/v1/scheduled-tasks", json=payload)
        return _scheduled_task_from_dict(resp.json())

    def update_scheduled_task(self, task_id: str, *, edits: dict[str, Any]) -> ScheduledTaskSummary:
        """``PATCH /api/v1/scheduled-tasks/{id}``. Partial edit.

        ``edits`` is passed through verbatim so "the caller didn't mention
        this field" survives to the server — which is the whole contract
        of the endpoint. Building the dict is the caller's job precisely
        so a ``None`` default here can't turn an omission into a value.
        Legal keys: ``prompt``, ``cron``, ``run_at``, ``timezone``,
        ``description`` (the only one that accepts ``null``, to clear it).
        """
        resp = self._request("PATCH", f"/api/v1/scheduled-tasks/{task_id}", json=edits)
        return _scheduled_task_from_dict(resp.json())

    def cancel_scheduled_task(
        self, task_id: str, *, group_id: str | None = None
    ) -> ScheduledTaskSummary:
        """``POST /api/v1/scheduled-tasks/{id}/cancel``. Pause a task.

        A soft delete: the row stays (with its run history) and can be
        resumed. Idempotent.

        With ``group_id``, ``PATCH /api/v1/groups/{id}/scheduled-tasks/{task}``
        with ``{"active": false}`` — a room owner's write (403 otherwise)."""
        if group_id:
            return self._patch_room_scheduled_task(group_id, task_id, {"active": False})
        resp = self._request("POST", f"/api/v1/scheduled-tasks/{task_id}/cancel")
        return _scheduled_task_from_dict(resp.json())

    def resume_scheduled_task(
        self, task_id: str, *, group_id: str | None = None
    ) -> ScheduledTaskSummary:
        """``POST /api/v1/scheduled-tasks/{id}/resume``. Put it back on
        the schedule, next fire re-derived from the cron.

        422 for a one-off whose moment has passed — the server's message
        says so, and the CLI surfaces it verbatim.

        With ``group_id``, the room PATCH with ``{"active": true}`` — a room
        owner's write (403 otherwise); 409 when the room is at its task
        budget or the name has since been taken."""
        if group_id:
            return self._patch_room_scheduled_task(group_id, task_id, {"active": True})
        resp = self._request("POST", f"/api/v1/scheduled-tasks/{task_id}/resume")
        return _scheduled_task_from_dict(resp.json())

    def renew_scheduled_task(
        self, task_id: str, *, group_id: str | None = None
    ) -> ScheduledTaskSummary:
        """``POST /api/v1/scheduled-tasks/{id}/renew``. Keep a task going past its
        renewal warning ("Keep it going" in the web UI).

        422 when the server refuses (nothing to renew, a one-off, a paused task); its
        ``detail`` is written for the user and the CLI surfaces it verbatim.

        With ``group_id``, the room route — a room owner's write (403 otherwise)."""
        resp = self._request("POST", f"{_scheduled_tasks_path(group_id)}/{task_id}/renew")
        if group_id:
            return _room_scheduled_task_from_dict(resp.json())
        return _scheduled_task_from_dict(resp.json())

    def delete_scheduled_task(self, task_id: str, *, group_id: str | None = None) -> None:
        """``DELETE /api/v1/scheduled-tasks/{id}``. Remove a personal task for good
        (its run history goes with it); 204. 404 whether the id is unknown or
        another user's.

        With ``group_id``, ``DELETE /api/v1/groups/{id}/scheduled-tasks/{task}`` —
        a room owner's write (403 otherwise)."""
        self._request("DELETE", f"{_scheduled_tasks_path(group_id)}/{task_id}")

    def update_room_scheduled_task(
        self,
        group_id: str,
        task_id: str,
        *,
        edits: dict[str, Any],
        destinations: list[str] | None = None,
        topic: str | None = None,
    ) -> RoomScheduledTaskSummary:
        """``PATCH /api/v1/groups/{id}/scheduled-tasks/{task}`` with field edits
        and, optionally, a new delivery — all in ONE request, which the server
        applies atomically (a room owner's write; 403 otherwise).

        ``edits`` is passed through verbatim (legal keys: ``prompt``, ``cron``,
        ``timezone``, ``description`` — the only one that accepts ``null`` —
        and ``run_at``). ``destinations`` ``None`` leaves the delivery alone —
        a room has no preference to inherit — while a list (``[]`` is silent)
        sends ``delivery``; ``topic`` needs ``destinations``. ``active`` is
        never combined with these: the server answers 422."""
        if topic is not None and destinations is None:
            msg = "topic needs explicit destinations"
            raise ValueError(msg)
        change = dict(edits)
        if destinations is not None:
            change["delivery"] = _room_delivery(destinations, topic)
        return self._patch_room_scheduled_task(group_id, task_id, change)

    def _patch_room_scheduled_task(
        self, group_id: str, task_id: str, change: dict[str, Any]
    ) -> RoomScheduledTaskSummary:
        """``PATCH /api/v1/groups/{id}/scheduled-tasks/{task}``. ``change`` is
        either ``{"active": ...}`` alone or a set of edit fields (with
        ``delivery`` among them) applied atomically; mixing ``active`` with
        anything else is the server's 422."""
        resp = self._request("PATCH", f"{_scheduled_tasks_path(group_id)}/{task_id}", json=change)
        return _room_scheduled_task_from_dict(resp.json())

    def set_scheduled_task_destinations(
        self,
        task_id: str,
        *,
        destinations: list[str] | None,
        group_id: str | None = None,
        topic: str | None = None,
    ) -> ScheduledTaskSummary:
        """``PUT /api/v1/scheduled-tasks/{id}/destinations``. Replace the set.

        ``None`` inherits the user's notification preference, ``[]`` makes
        the task silent, a list pins exactly those. The field is required
        on the wire — this method always sends it — so an omission can
        never be read as "make it silent".

        With ``group_id``, the room PATCH with ``{"delivery": {...}}`` — a
        room owner's write (403 otherwise). A room's delivery is always
        explicit: ``[]`` is silent, a list pins those, and ``None`` is a
        ``ValueError`` — a room has no personal preference to inherit, and
        what "the default" stores server-side depends on a deployment flag.
        ``topic`` names the room topic a ``groups_service`` delivery posts
        into; it is a room-only field."""
        if group_id:
            if destinations is None:
                msg = "a room task's destinations must be an explicit list"
                raise ValueError(msg)
            return self._patch_room_scheduled_task(
                group_id, task_id, {"delivery": _room_delivery(destinations, topic)}
            )
        resp = self._request(
            "PUT",
            f"/api/v1/scheduled-tasks/{task_id}/destinations",
            json={"destinations": destinations},
        )
        return _scheduled_task_from_dict(resp.json())

    def trajectory_get(self, trajectory_id: str) -> TrajectoryDetail:
        """``GET /api/v1/trajectories/{id}``. Bundled trajectory + events.

        Visibility is scoped to the calling user's principal — own
        trajectories plus group ones — and 404s otherwise. The CLI's
        ``pepper trajectories show`` command surfaces that as "not found,
        or not yours".
        """
        return _trajectory_detail_from_dict(self.trajectory_get_raw(trajectory_id))

    def trajectory_get_raw(self, trajectory_id: str) -> dict[str, Any]:
        """Same call as :meth:`trajectory_get` but returns the raw JSON
        body so ``pepper trajectories show --json`` can pipe the wire
        format through unchanged."""
        resp = self._request("GET", f"/api/v1/trajectories/{trajectory_id}")
        body = resp.json()
        return _wire_row(body, "trajectory get raw response")

    def trajectory_list(
        self, *, limit: int = 20, offset: int = 0, principal: str | None = None
    ) -> list[TrajectoryListEntry]:
        """``GET /api/v1/trajectories?limit=N&offset=N``. Newest-first.

        Default ``limit`` is small (20) — the CLI is rendering rows to
        a terminal, not paging a web view. The server caps at 200.

        ``principal`` (a room's id) narrows the listing to that room's turns,
        filtered server-side so ``limit``/``offset`` page the filtered set;
        404 for a room the caller isn't in.
        """
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if principal is not None:
            params["principal"] = principal
        resp = self._request("GET", "/api/v1/trajectories", params=params)
        body = resp.json()
        return _wire_rows(body, "trajectory", _trajectory_list_entry)

    def chat_history(self) -> ChatHistory:
        """``GET /api/v1/chat/history`` — today's live Pepper thread, oldest first.

        No pagination and no ``since``: the whole day comes back each time. A response that is
        not a list raises :class:`ApiError` (status 200). A row that is malformed (not an
        object, or a required field missing or of the wrong type) is left out and counted in
        the result's ``skipped``, so one bad row never hides the rest of the thread, which a
        poller would otherwise fail to read on every poll for the rest of the day.
        """
        rows = self._request("GET", "/api/v1/chat/history").json()
        if not isinstance(rows, list):
            raise _malformed("chat history is not a list")
        history = ChatHistory()
        for r in rows:
            try:
                history.append(_chat_history_entry(_wire_row(r, "chat history row")))
            except ApiError:
                history.skipped += 1
        return history

    def post_tool_result(
        self, *, call_id: str, content: list[dict[str, Any]], is_error: bool = False
    ) -> None:
        """``POST /api/v1/chat/tool-result`` — answer one ``client_tool_call``.

        The uplink half of the client-tools round trip. Issued **while the SSE stream is
        still open**, on a second connection from the same pool: the chat
        request body closed before the turn started, so there is nowhere else
        for an answer to go.

        204 on success. A 404 means the ``call_id`` is unknown, not ours, or
        already settled — the server deliberately does not say which — and is
        not worth retrying: the turn has already moved on or is about to time
        the call out. 413 means the result was too large to accept; the
        server settles the call as an error in that case, so the turn is not
        left waiting either way.
        """
        self._request(
            "POST",
            "/api/v1/chat/tool-result",
            json={"call_id": call_id, "content": content, "is_error": is_error},
        )

    def put_client_capabilities(self) -> dict[str, Any] | None:
        """``PUT /api/v1/client/capabilities``: store this client's declaration on
        the token (see :func:`stored_capabilities`).

        Returns the server's accepted set (``{}`` when a success body is empty or
        not a JSON object), or ``None`` when the server does not
        offer the endpoint: a 404 means an older server, or one with
        ``client_capabilities_enabled`` off, and is "not supported", not an
        error. Any other failure (403 for a token not minted by the device flow,
        422, 5xx) raises :class:`ApiError`; the caller decides how loud to be.
        Never retried: the call is idempotent and the declaration is re-sent at
        the next sign-in.
        """
        try:
            resp = self._request("PUT", "/api/v1/client/capabilities", json=stored_capabilities())
        except ApiError as exc:
            if exc.status == 404:
                return None
            raise
        # The accepted set is informational; an empty, 204 or non-JSON success
        # body still means the declaration was stored.
        try:
            body = resp.json()
        except (ValueError, ApiError):
            return {}
        return body if isinstance(body, dict) else {}

    def chat_send(self, message: str, *, attachment_ids: list[str] | None = None) -> ChatReply:
        """``POST /api/v1/chat/send`` (JSON path).

        Single turn, full reply. Returns when the server has finalized
        the assistant message into the trajectory. For the streaming
        variant — used by the interactive REPL — see
        :meth:`chat_send_stream`.

        ``attachment_ids`` reference artifacts (kind ``blob``) already
        uploaded elsewhere (e.g. ``POST /artifacts/upload``); an unknown
        or foreign id 422s server-side before any turn runs.
        """
        payload: dict[str, Any] = {"message": message}
        if attachment_ids:
            payload["attachment_ids"] = attachment_ids
        if (capabilities := turn_capabilities(sys.stdout.isatty())) is not None:
            payload["capabilities"] = capabilities
        resp = self._request("POST", "/api/v1/chat/send", json=payload)
        what = "chat send response"
        body = _wire_row(resp.json(), what)
        return ChatReply(
            reply=_wire_get(body, "reply", what, str),
            trajectory_id=body.get("trajectory_id"),
            user_message_id=_wire_get(body, "user_message_id", what, str),
            assistant_message_id=_wire_get(body, "assistant_message_id", what, str),
            steps=_optional_list(body, "steps", what),
            client_tools_ignored=body.get("client_tools_ignored"),
            client_message_id=body.get("client_message_id") or None,
            replayed=body.get("replayed") is True,
        )

    def chat_send_stream(
        self,
        message: str,
        *,
        attachment_ids: list[str] | None = None,
        client_tools: list[dict[str, Any]] | None = None,
        subject: str | None = None,
        client_context: dict[str, Any] | None = None,
    ) -> Iterator[StreamEvent]:
        """``POST /api/v1/chat/send`` (SSE path).

        Yields one :class:`StreamEvent` per server-sent event, in
        order. The stream terminates after either an ``"error"`` event
        or a ``"reply"`` event — the REPL uses the latter as the
        "done, ready for next line" signal.

        ``attachment_ids`` — same contract as :meth:`chat_send`.

        ``subject`` (``"app:todo"``, ``"app:notes"``) and ``client_context``
        (``{"note_id": ...}`` over an open note) tell Pepper which of the
        caller's own apps is on screen, as the web's ``/chat`` sends them
        (``ChatSendRequest``). The server resolves both as keys and reads the
        data itself; both are omitted from the body when ``None``.

        Implementation detail: the SSE wire format is line-based, but
        a single logical event spans multiple lines (``event:`` line,
        one or more ``data:`` lines, blank line terminator). The
        parser inside :func:`_iter_sse_events` accumulates lines into
        whole events so callers see a flat iterator.

        Errors:
        - Non-2xx HTTP response → :class:`ApiError` (raised before any
          events are yielded — the stream never opens).
        - Transport error → ``httpx.RequestError`` (propagates).
        - Malformed SSE frame → skipped silently; a defensive client
          should be tolerant of stray frames since SSE allows
          comments and unknown event types.
        - A successful ``application/json`` reply from an older server →
          one terminal reply event from the same request. An invalid JSON
          reply becomes a terminal error event, never a second POST.

        With the default client settings, each SSE read may wait up to ten
        minutes for the next frame. An explicit constructor ``timeout`` still
        applies to this stream; no timeout triggers an automatic resend.
        """
        url = f"{self._server_url}/api/v1/chat/send"
        headers = {
            "Authorization": f"Bearer {self._token.get_secret_value()}",
            "User-Agent": USER_AGENT,
            "Accept": "text/event-stream",
        }
        payload: dict[str, Any] = {"message": message}
        if attachment_ids:
            payload["attachment_ids"] = attachment_ids
        if (capabilities := turn_capabilities(sys.stdout.isatty())) is not None:
            payload["capabilities"] = capabilities
        if client_tools:
            # The manifest this process is offering to serve for this one
            # turn. An older server ignores the unknown field — pydantic
            # models here are not ``extra="forbid"`` — so declaring it is
            # safe against a server that predates the feature, which is what
            # lets the CLI ship ahead of a deploy.
            payload["client_tools"] = client_tools
        if subject is not None:
            payload["subject"] = subject
        if client_context:
            payload["client_context"] = client_context
        base_timeout = self._client.timeout
        with self._client.stream(
            "POST",
            url,
            json=payload,
            headers=headers,
            timeout=httpx.Timeout(
                connect=base_timeout.connect,
                read=self._chat_stream_read_timeout,
                write=base_timeout.write,
                pool=base_timeout.pool,
            ),
        ) as resp:
            if resp.status_code >= 400:
                # ``read()`` materializes the streaming body so we can
                # build a useful ``ApiError`` even for the error path.
                # Without this the body would be a closed stream by the
                # time the caller sees the exception.
                resp.read()
                _raise_for_error(resp)
            media_type = resp.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type == "application/json":
                # Older servers may ignore Accept and complete the turn as
                # a unary response. Decode that response in place; retrying
                # the POST could submit the user's turn twice.
                resp.read()
                try:
                    body = resp.json()
                except ValueError:
                    body = None
                if isinstance(body, dict) and isinstance(body.get("reply"), str):
                    yield StreamEvent(kind="reply", payload=body)
                else:
                    yield StreamEvent(
                        kind="error",
                        payload={
                            "message": "Server returned an invalid chat reply. "
                            "Check the web chat before sending again."
                        },
                    )
                return
            yield from _iter_sse_events(_bounded_lines(resp.iter_text()))

    def get_agent_events_page(
        self,
        *,
        after_id: int | None = 0,
        limit: int = 100,
        wait: int = 0,
        start: str | None = None,
    ) -> dict[str, Any]:
        """``GET /api/v1/groups/events`` — one page of an agent member's roster-scoped event
        feed as JSON, the non-streaming twin of :meth:`watch_agent_events`.

        Returns the body, ``{"events": [...], "next_after_id": N}``: events with an id above
        ``after_id`` (at most ``limit``, the server's cap is 100), in the shapes the stream
        yields. A caller resumes from ``next_after_id``, which may be past the last event's id
        (events the agent's roster does not show still move it), not from the last event.
        ``wait`` (0 to 25 seconds) holds the request until an in-scope event arrives or the
        wait ends, with an empty page. Agent-token only: a PAT is a 403, a revoked token a 401.

        ``start="head"`` with ``after_id=None`` reads from the feed's current head (the server
        takes ``start`` only when ``after_id`` is absent, so none is sent). A 503 after such a
        read carries the head as :attr:`ApiError.after_id`; the retry resumes from that, never
        from ``start="head"`` again. A server older than the parameter ignores it and reads
        from the beginning.
        """
        params: dict[str, Any] = {"limit": limit, "wait": wait}
        if after_id is not None:
            params["after_id"] = after_id
        if start is not None:
            params["start"] = start
        resp = self._request(
            "GET",
            "/api/v1/groups/events",
            params=params,
            timeout=DEFAULT_TIMEOUT + wait,
        )
        try:
            body = resp.json()
        except ValueError:
            # Not JSON at all: the caller sees a page with no events list and reports it.
            return {}
        return body if isinstance(body, dict) else {}

    def watch_agent_events(
        self,
        *,
        since: int | None = 0,
        last_event_id: int | None = None,
        start: str | None = None,
        read_timeout: float | None = None,
        deadline: float | None = None,
    ) -> Generator[FeedFrame]:
        """``GET /api/v1/groups/events/stream`` — an agent member's roster-scoped
        event feed, as :class:`FeedFrame`s until the server closes it.

        Resumes after ``last_event_id`` (sent as ``Last-Event-ID``, what a
        reconnect uses) when given, else after ``since`` (a first connect). With neither and
        ``start="head"`` the stream begins at the feed's current head and opens with a
        ``cursor`` frame naming it, carrying ``"head": true``; a server that does not know
        ``start`` begins at 0 instead and sends no such marker.
        Agent-token only: a PAT is a 403 and a revoked token a 401, both
        raised as :class:`ApiError` before any frame is yielded.

        The generator ends when the server closes the stream; a dropped or
        stalled connection raises ``httpx.RequestError`` instead. Either way
        the caller reconnects from the last cursor it saw. Heartbeat comments
        surface as ``kind="comment"`` frames so the caller can tell a quiet
        healthy connection from a dead one. ``read_timeout`` shortens the wait for the next
        frame (never lengthens it), so a caller with a deadline gets
        ``httpx.ReadTimeout`` on a quiet stream when the deadline comes. ``deadline`` (a
        ``time.monotonic()`` instant) is the absolute end: the connection is cut then, and the
        generator ends, however recently the last frame arrived (a read timeout alone is per
        read, so it restarts with every frame).
        """
        yield from self._stream_feed(
            "/api/v1/groups/events/stream",
            since=since,
            last_event_id=last_event_id,
            start=start,
            read_timeout=read_timeout,
            deadline=deadline,
        )

    def watch_scoped_events(
        self,
        room_id: str,
        *,
        topic_id: str | None = None,
        since: int | None = 0,
        last_event_id: int | None = None,
        start: str | None = None,
        read_timeout: float | None = None,
        deadline: float | None = None,
    ) -> Generator[FeedFrame]:
        """``GET /api/v1/groups/{room_id}/events/stream`` (or, with
        ``topic_id``, ``.../topics/{topic_id}/events/stream``): the agent
        feed narrowed by the server to one room, or one topic in it.

        The same frames, cursor and resume rules as :meth:`watch_agent_events`,
        plus a ``scope`` frame (see :func:`watch_scope_from_frame`) ahead of
        the first event on every connection, naming the room and topic the
        server is actually serving. A room the caller cannot see is a 404,
        indistinguishable from one that does not exist; a topic that is not
        in the room is a 404 too. This never falls back to the roster-wide
        stream.
        """
        path = f"/api/v1/groups/{room_id}"
        if topic_id is not None:
            path += f"/topics/{topic_id}"
        yield from self._stream_feed(
            f"{path}/events/stream",
            since=since,
            last_event_id=last_event_id,
            start=start,
            read_timeout=read_timeout,
            deadline=deadline,
        )

    def watch_person_events(
        self,
        *,
        since: int | None = None,
        last_event_id: int | None = None,
        on_response: Callable[[httpx.Response | None], None] | None = None,
    ) -> Generator[FeedFrame]:
        """``GET /api/v1/groups/events/stream`` as a signed-in person (a PAT): your own
        feed, scoped by the server to the rooms you are in and the kinds a client needs.

        Resumes after ``last_event_id`` (what a reconnect sends), else after ``since``;
        with neither, the stream starts at the feed's current head and opens with a
        ``cursor`` frame carrying ``"head": true``, so a caller catches up with one fetch
        of its own. A server that predates the marker sends that first cursor plain; it
        still names the head, because no position was given. Frames beyond
        :meth:`watch_agent_events`' are ``"heartbeat"`` (``event: heartbeat``, what a
        person's stream sends where an agent's sends ``: ping``) and ``"chat.message"``
        (Pepper wrote to your 1:1 thread; ``payload`` is ``{"message_id": ...}``, no
        ``id``). A ``read_state.advanced`` frame's event carries ``payload``
        ``{topic_id, group_id, last_read_at, via_person_id}``.
        Unknown frame kinds are the caller's to ignore (``/api/v1`` is additive).
        """
        # Frames: pepper's ``gateway/channels/groups_service/person_feed.py`` wraps the agent
        # stream's (see :class:`FeedFrame`); not described by the snapshot.
        yield from self._stream_feed(
            "/api/v1/groups/events/stream",
            since=since,
            last_event_id=last_event_id,
            on_response=on_response,
        )

    def _stream_feed(
        self,
        path: str,
        *,
        since: int | None,
        last_event_id: int | None,
        start: str | None = None,
        read_timeout: float | None = None,
        deadline: float | None = None,
        on_response: Callable[[httpx.Response | None], None] | None = None,
    ) -> Generator[FeedFrame]:
        """Open one SSE feed connection at ``path`` and yield its frames, until ``deadline``
        (see :class:`_DeadlineCut`) when one is given. A non-2xx response raises
        :class:`ApiError` before any frame; a 2xx empty body ends the feed cleanly.
        ``on_response`` receives the live response when it opens and ``None`` when it
        closes, so a caller in another thread can close it to interrupt a blocked read."""
        headers = {
            "Authorization": f"Bearer {self._token.get_secret_value()}",
            "User-Agent": USER_AGENT,
            "Accept": "text/event-stream",
            # A dedicated stream connection is never pooled for reuse by an
            # unrelated request on this shared client.
            "Connection": "close",
        }
        if last_event_id is not None:
            headers["Last-Event-ID"] = str(last_event_id)
        base_timeout = self._client.timeout
        params: dict[str, Any] = {}
        if since is not None:
            params["since"] = since
        if start is not None:
            params["start"] = start
        with self._client.stream(
            "GET",
            f"{self._server_url}{path}",
            params=params or None,
            headers=headers,
            # ``read_timeout`` is a ``--for`` budget: connect, write and pool waits are bounded
            # by it too, so a host that never answers cannot hold the run past its window. The
            # read timeout restarts with every read, so ``deadline`` (``_DeadlineCut``) is what
            # holds the window's end once the stream is open.
            timeout=httpx.Timeout(
                connect=_within(base_timeout.connect, read_timeout),
                read=_within(FEED_STREAM_READ_TIMEOUT, read_timeout),
                write=_within(base_timeout.write, read_timeout),
                pool=_within(base_timeout.pool, read_timeout),
            ),
        ) as resp:
            # Strict 2xx, like the JSON paths: httpx does not follow redirects
            # by default, so a 3xx body would otherwise parse as an empty feed
            # and look like a clean close. A redirect must fail loudly instead,
            # and the bearer token must never follow a Location.
            if not resp.is_success:
                resp.read()
                _raise_for_error(resp)
            if on_response is not None:
                on_response(resp)
            cut = _DeadlineCut(resp, deadline)
            try:
                for frame in _iter_feed_frames(_bounded_lines(resp.iter_text())):
                    yield frame
                    # Whether or not the cut could be armed, a stream never outlasts its
                    # window by more than the frame in hand.
                    if deadline is not None and time.monotonic() >= deadline:
                        return
            except (httpx.RequestError, httpx.StreamClosed):
                if cut.fired:
                    # The deadline cut the connection: the stream ends, it did not fail.
                    return
                raise
            finally:
                cut.cancel()
                if on_response is not None:
                    on_response(None)

    # ------------------------------------------------------------------
    # Research projects (``/api/v1/research-projects``)
    #
    # A project, run or item that is not yours is the same 404 as one that does not exist.
    # With the feature switched off every route answers 403 with a ``code`` (see
    # :func:`error_code`). Every method takes ``group_id``: given, it addresses the room's
    # twin of the route under ``/api/v1/groups/{gid}/research-projects`` (same paths, bodies
    # and shapes; any member reads, steers, takes and reconsiders, the owner role does the
    # rest, ``planning/research-projects.md`` §9.3).

    def list_research_projects(
        self, *, status: str | None = None, limit: int = 200, group_id: str | None = None
    ) -> ResearchPage[ResearchProjectSummary]:
        """``GET /api/v1/research-projects``. Newest first; ``status`` (``active``,
        ``paused``, ``stopped``) is the server's filter, and none means every status.
        The server never issues a cursor here in v1 (a person or a room has a handful)."""
        params: dict[str, Any] = {"limit": limit}
        if status is not None:
            params["status"] = status
        body = self._research_get(_research_base(group_id), params)
        return _research_page(body, _research_summary)

    def get_research_project(
        self, project_id: str, *, group_id: str | None = None
    ) -> ResearchProjectDetail:
        """``GET /api/v1/research-projects/{id}``."""
        return _research_detail(self._research_get(_research_path(group_id, project_id)))

    def get_research_report(
        self, project_id: str, *, group_id: str | None = None
    ) -> ResearchReport:
        """``GET /api/v1/research-projects/{id}/report``."""
        return _research_report(self._research_get(_research_path(group_id, project_id, "report")))

    def list_research_iterations(
        self,
        project_id: str,
        *,
        limit: int = 50,
        before: str | None = None,
        group_id: str | None = None,
    ) -> ResearchPage[ResearchIteration]:
        """``GET /api/v1/research-projects/{id}/iterations``. What executed, newest first;
        ``before`` is a ``next_before`` the previous page returned."""
        body = self._research_get(
            _research_path(group_id, project_id, "iterations"), _page_params(limit, before)
        )
        return _research_page(body, _research_iteration)

    def list_research_items(
        self,
        project_id: str,
        *,
        states: list[str] | None = None,
        limit: int = 50,
        before: str | None = None,
        group_id: str | None = None,
    ) -> ResearchPage[ResearchItem]:
        """``GET /api/v1/research-projects/{id}/items``. Newest ``seq`` first; ``states``
        repeats the ``state`` query parameter (any of them matches)."""
        params = _page_params(limit, before)
        if states:
            params["state"] = list(states)
        body = self._research_get(_research_path(group_id, project_id, "items"), params)
        return _research_page(body, _research_item)

    def get_research_item(
        self, project_id: str, item_id: str, *, group_id: str | None = None
    ) -> ResearchItemDetail:
        """``GET /api/v1/research-projects/{id}/items/{item_id}``."""
        body = self._research_get(_research_path(group_id, project_id, "items", item_id))
        return _research_item_detail(body)

    # The write side. Every write answers the object it changed, as the server returns it.

    def create_research_project(
        self,
        *,
        name: str,
        brief: str,
        delivery_policy: str,
        skill_name: str | None = None,
        source_url: str | None = None,
        group_id: str | None = None,
    ) -> ResearchProjectDetail:
        """``POST /api/v1/research-projects``. A manual-only project; the server runs
        ``web-research`` when ``skill_name`` is omitted. In a room the skill must be one
        granted to the room (the server's 422 ``skill_not_granted`` says so)."""
        body: dict[str, Any] = {"name": name, "brief": brief, "delivery_policy": delivery_policy}
        if skill_name is not None:
            body["skill_name"] = skill_name
        if source_url is not None:
            body["source_url"] = source_url
        return _research_detail(self._research_write("POST", _research_base(group_id), body))

    def edit_research_project(
        self, project_id: str, *, brief: str, group_id: str | None = None
    ) -> ResearchProjectDetail:
        """``PATCH /api/v1/research-projects/{id}``: replace the brief."""
        path = _research_path(group_id, project_id)
        return _research_detail(self._research_write("PATCH", path, {"brief": brief}))

    def set_research_filters(
        self, project_id: str, filters: list[str], *, group_id: str | None = None
    ) -> ResearchProjectDetail:
        """``PUT /api/v1/research-projects/{id}/filters``: replace the whole list (``[]``
        clears it)."""
        path = _research_path(group_id, project_id, "filters")
        body = {"filters": [{"text": text} for text in filters]}
        return _research_detail(self._research_write("PUT", path, body))

    def run_research_project(
        self, project_id: str, *, group_id: str | None = None
    ) -> ResearchRunReceipt:
        """``POST /api/v1/research-projects/{id}/runs`` (202). Raises
        :class:`ResearchRunInFlightError` for the 409 that names the run already in flight."""
        path = _research_path(group_id, project_id, "runs")
        try:
            body = self._research_write("POST", path, None)
        except ApiError as exc:
            run_id = _in_flight_run_id(exc)
            if run_id is None:
                raise
            raise ResearchRunInFlightError(exc, run_id) from exc
        return _fields(ResearchRunReceipt, body)

    def enable_research_schedule(
        self,
        project_id: str,
        *,
        cron: str,
        timezone: str | None = None,
        topic_id: str | None = None,
        group_id: str | None = None,
    ) -> ResearchProjectDetail:
        """``POST /api/v1/research-projects/{id}/schedule`` (201): the project's first
        schedule. ``timezone`` is left out when ``None`` so the server uses the profile zone.
        ``topic_id`` (a room's only) is the topic each scheduled run posts to; left out, the
        room's default delivery applies. Raises :class:`ResearchAlreadyScheduledError` for
        the 409 that names the task."""
        body = _schedule_body(cron, timezone)
        if topic_id is not None:
            body["topic_id"] = topic_id
        path = _research_path(group_id, project_id, "schedule")
        try:
            return _research_detail(self._research_write("POST", path, body))
        except ApiError as exc:
            task_id = _scheduled_task_id(exc)
            if task_id is None:
                raise
            raise ResearchAlreadyScheduledError(exc, task_id) from exc

    def detach_research_schedule(
        self, project_id: str, *, group_id: str | None = None
    ) -> ResearchProjectDetail:
        """``DELETE /api/v1/research-projects/{id}/schedule``: manual-only again; the run
        history stays."""
        path = _research_path(group_id, project_id, "schedule")
        return _research_detail(self._research_write("DELETE", path, None))

    def change_research_schedule(
        self,
        task_id: str,
        *,
        cron: str,
        timezone: str | None = None,
        topic_id: str | None = None,
        group_id: str | None = None,
    ) -> None:
        """``PATCH /api/v1/scheduled-tasks/{id}``: the cadence of an existing schedule (the
        server keeps changes on the scheduled-tasks routes). Only the keys given are sent.

        In a room it is the room twin, ``PATCH /api/v1/groups/{gid}/scheduled-tasks/{id}``
        (owner role), and ``topic_id`` moves the delivery to that topic of the room."""
        body = _schedule_body(cron, timezone)
        if group_id is None:
            self._research_write("PATCH", f"/api/v1/scheduled-tasks/{task_id}", body)
            return
        if topic_id is not None:
            body["delivery"] = _room_delivery(["groups_service"], topic_id)
        self._research_write("PATCH", f"{_scheduled_tasks_path(group_id)}/{task_id}", body)

    def get_research_run(
        self, project_id: str, run_id: str, *, group_id: str | None = None
    ) -> ResearchRunDetail:
        """``GET /api/v1/research-projects/{id}/runs/{run_id}``."""
        return self.poll_research_run(project_id, run_id, group_id=group_id)[0]

    def poll_research_run(
        self,
        project_id: str,
        run_id: str,
        *,
        timeout: float | None = None,
        group_id: str | None = None,
    ) -> tuple[ResearchRunDetail, float | None]:
        """:meth:`get_research_run` plus the seconds a ``Retry-After`` header asked for.

        ``timeout`` bounds this one request in seconds (``None``: the client's own), so a
        ``--wait`` poll near its deadline cannot run a full :data:`DEFAULT_TIMEOUT` past it.
        """
        path = _research_path(group_id, project_id, "runs", run_id)
        resp = self._request("GET", path, timeout=timeout)
        body = resp.json()
        body = _wire_row(body, "poll research run response")
        return _research_run_detail(body), _retry_after(resp)

    def steer_research_project(
        self,
        project_id: str,
        *,
        text: str,
        question_id: str | None = None,
        group_id: str | None = None,
    ) -> ResearchSteering:
        """``POST /api/v1/research-projects/{id}/steering`` (201): queue guidance for the next
        run, optionally answering an open question (``q1``..)."""
        path = _research_path(group_id, project_id, "steering")
        body: dict[str, Any] = {"text": text}
        if question_id is not None:
            body["question_id"] = question_id
        return _fields(ResearchSteering, self._research_write("POST", path, body))

    def withdraw_research_steering(
        self, project_id: str, note_id: str, *, group_id: str | None = None
    ) -> ResearchSteering:
        """``DELETE /api/v1/research-projects/{id}/steering/{note_id}`` (200): take back a
        steering note no run has read yet; answers the withdrawn note. 409 when the note is
        gone, belongs to another project or a run already claimed it; in a room, 403 unless you
        wrote it."""
        path = _research_path(group_id, project_id, "steering", note_id)
        return _fields(ResearchSteering, self._research_write("DELETE", path, None))

    def pause_research_project(
        self, project_id: str, *, group_id: str | None = None
    ) -> ResearchProjectDetail:
        """``POST /api/v1/research-projects/{id}/pause``. Already paused is a 200."""
        path = _research_path(group_id, project_id, "pause")
        return _research_detail(self._research_write("POST", path, None))

    def resume_research_project(
        self, project_id: str, *, group_id: str | None = None
    ) -> ResearchProjectDetail:
        """``POST /api/v1/research-projects/{id}/resume``. Resuming never runs the project."""
        path = _research_path(group_id, project_id, "resume")
        return _research_detail(self._research_write("POST", path, None))

    def take_research_item(
        self, project_id: str, item_id: str, *, group_id: str | None = None
    ) -> ResearchItem:
        """``POST .../{id}/items/{item_id}/take``: the caller had a delivered item."""
        path = _research_path(group_id, project_id, "items", item_id, "take")
        return _research_item(self._research_write("POST", path, None))

    def reconsider_research_item(
        self, project_id: str, item_id: str, *, reason: str, group_id: str | None = None
    ) -> ResearchItem:
        """``POST .../{id}/items/{item_id}/reconsider``: bring a rejected item back as a
        candidate. ``reason`` goes as given; the server refuses a blank one."""
        path = _research_path(group_id, project_id, "items", item_id, "reconsider")
        return _research_item(self._research_write("POST", path, {"reason": reason}))

    def _research_write(
        self, method: str, path: str, body: dict[str, Any] | None
    ) -> dict[str, Any]:
        resp = self._request(method, path, json=body)
        parsed = resp.json()
        return _wire_row(parsed, "research write response")

    def _research_get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        body = self._request("GET", path, params=params).json()
        return _wire_row(body, "research get response")

    # ------------------------------------------------------------------
    # Groups (MIRROR: src/pepper/api/groups.py)
    #
    # One method per route of the groups API, so a native port can walk
    # the two side by side.

    def list_groups(self, *, archived: bool = False, skip_bad_rows: bool = False) -> GroupList:
        """``GET /api/v1/groups``: the caller's rooms, and the surface's
        capability signal. See :class:`GroupList`."""
        resp = self._request("GET", "/api/v1/groups", params={"archived": int(archived)})
        return _group_list_from_dict(resp.json(), skip_bad_rows=skip_bad_rows)

    def get_group(self, group_id: str) -> dict[str, Any]:
        """``GET /api/v1/groups/{gid}``: room info: kind, members, topics,
        apps, sources of context, this viewer's archive flag.

        A dict rather than a dataclass on purpose (see the section header):
        nothing in this package reads it field by field, and five nested
        shapes typed here would be a second description of the server's, not a
        contract. Note the three availability flags — ``apps.unavailable``,
        ``apps.catalog_unavailable`` and ``context.unavailable`` — which are
        *not* the same as an empty list and must not be rendered as one.
        """
        return self._request("GET", f"/api/v1/groups/{group_id}").json()

    def list_group_topics(self, group_id: str) -> list[GroupTopicSummary]:
        """``GET /api/v1/groups/{gid}/topics`` — every topic, archived
        included; hiding them is the client's fold over one full answer."""
        what = "group topics response"
        body = _wire_row(self._request("GET", f"/api/v1/groups/{group_id}/topics").json(), what)
        return _wire_rows(
            _optional_list(body, "topics", what), "group topic", _group_topic_from_dict
        )

    def list_group_messages(
        self,
        group_id: str,
        topic_id: str,
        *,
        since: str | None = None,
        before: str | None = None,
        at: str | None = None,
        limit: int | None = None,
        conversation: str | None = None,
        skip_bad_rows: bool = False,
    ) -> GroupMessagePage:
        """``GET /api/v1/groups/{gid}/topics/{tid}/messages``.

        ``since`` (the poll), ``before`` (load older, paged by the returned
        ``next_before``) and ``at`` (the window around one message, for a
        permalink) are **mutually exclusive** — sending two is a 422, not a
        precedence rule.

        ``conversation`` (a conversation's root message id) reads that
        conversation instead: the root, however old, then its latest replies,
        with ``before`` paging back through its replies. It is exclusive with
        ``since`` and ``at``.
        """
        params: dict[str, Any] = {}
        for name, value in (
            ("since", since),
            ("before", before),
            ("at", at),
            ("limit", limit),
            ("conversation", conversation),
        ):
            if value is not None:
                params[name] = value
        body = self._request(
            "GET", f"/api/v1/groups/{group_id}/topics/{topic_id}/messages", params=params
        ).json()
        what = "group messages response"
        body = _wire_row(body, what)
        raw_messages = _optional_list(body, "messages", what)
        skipped_at: list[str] = []
        skipped_at_unknown = False
        before_last: str | None = None
        after_first: str | None = None
        after_last: str | None = None
        last_readable: str | None = None
        saw_skipped = False
        if not skip_bad_rows:
            messages = _wire_rows(raw_messages, "group message", group_message_from_dict)
            skipped = 0
        else:
            messages: list[GroupMessage] = []
            skipped = 0
            for item in _wire_list(raw_messages, what):
                try:
                    message = group_message_from_dict(_wire_row(item, "group message"))
                except ApiError:
                    skipped += 1
                    if not saw_skipped:
                        before_last = last_readable
                        saw_skipped = True
                    at = item.get("created_at") if isinstance(item, dict) else None
                    if isinstance(at, str):
                        skipped_at.append(at)
                    else:
                        skipped_at_unknown = True
                    continue
                messages.append(message)
                if saw_skipped:
                    if after_first is None:
                        after_first = message.created_at
                    after_last = message.created_at
                else:
                    last_readable = message.created_at
        return GroupMessagePage(
            messages=messages,
            next_before=body.get("next_before"),
            permalink_target_missing=body.get("permalink_target_missing", False),
            skipped=skipped,
            skipped_at=skipped_at,
            skipped_at_unknown=skipped_at_unknown,
            skipped_before_last=before_last,
            skipped_after_first=after_first,
            skipped_after_last=after_last,
        )

    def post_group_message(
        self,
        group_id: str,
        topic_id: str,
        *,
        message: str,
        attachment_ids: list[str] | None = None,
        mentions: list[str] | None = None,
        parent_message_id: str | None = None,
        idempotency_key: str | None = None,
        on_behalf_of_person_id: str | None = None,
    ) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/topics/{tid}/messages`` — post as the
        caller, as themself.

        Runs no turn and streams no reply: Pepper answers through the room's
        own poller if her reply policy gives one, and the client sees it on
        its next :meth:`list_group_messages`.

        ``mentions`` are bare person-id strings — the roster's ``person_id``,
        not a display name. Send one only if its literal ``@Display Name``
        token is still in ``message`` at send time.

        ``on_behalf_of_person_id`` names the person an agent member is
        answering:
        the service shows the post as the agent's, "for" that person. Only an
        agent token may send it; Pepper refuses it from a signed-in person.
        """
        payload: dict[str, Any] = {"message": message}
        if attachment_ids:
            payload["attachment_ids"] = attachment_ids
        if mentions:
            payload["mentions"] = mentions
        if parent_message_id:
            payload["parent_message_id"] = parent_message_id
        if on_behalf_of_person_id:
            payload["on_behalf_of_person_id"] = on_behalf_of_person_id
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        resp = self._request(
            "POST",
            f"/api/v1/groups/{group_id}/topics/{topic_id}/messages",
            json=payload,
            extra_headers=headers,
        )
        return _wire_field(resp.json(), "message", "group message response", dict)

    def post_group_cards(self, group_id: str, topic_id: str, *, atom: bytes) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/topics/{tid}/cards`` — post Card Atom (an Atom
        ``<feed>`` of cards, or one bare ``<entry>``) straight into a topic.

        The body is the raw XML, ``application/atom+xml``. Returns the server's answer
        as sent (``{"cards": [...]}``); parse it with :func:`direct_cards_response_from_dict`.
        A 404 is "not a member, topic not in the room, or direct cards are off for this
        room"; 415 and 422 name a body the server could not read; 503 is groups being
        unavailable (cards before the failure stand, and a resend reports them unchanged).
        """
        resp = self._request(
            "POST",
            f"/api/v1/groups/{group_id}/topics/{topic_id}/cards",
            content=atom,
            extra_headers={"Content-Type": "application/atom+xml"},
        )
        body = resp.json()
        _wire_field(body, "cards", "direct cards response", list)
        return body

    def upload_group_attachment(
        self, group_id: str, *, filename: str, content: bytes, content_type: str
    ) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/attachments`` — the room's own store,
        not Pepper's. The returned ``id`` is what a later
        :meth:`post_group_message` sends as one of ``attachment_ids``."""
        resp = self._request(
            "POST",
            f"/api/v1/groups/{group_id}/attachments",
            files={"file": (filename, content, content_type)},
        )
        return resp.json()

    def get_group_attachment(self, group_id: str, attachment_id: str) -> bytes:
        """``GET /api/v1/groups/{gid}/attachments/{aid}`` — raw bytes, member
        -gated. An attachment id is not a capability: a non-member gets the
        same 404 they get for the room."""
        return self._request(
            "GET", f"/api/v1/groups/{group_id}/attachments/{attachment_id}"
        ).content

    def edit_group_message(self, group_id: str, message_id: str, *, body: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/messages/{mid}/edit`` — own messages
        only (the service enforces it). Answers the re-rendered body plus the
        ``edited_at`` version marker a reconcile pass compares against."""
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/messages/{message_id}/edit", json={"body": body}
        ).json()

    def delete_group_message(self, group_id: str, message_id: str) -> dict[str, Any]:
        """``DELETE /api/v1/groups/{gid}/messages/{mid}`` — leaves a tombstone,
        which still renders as a row, which is why this answers a body.

        A real ``DELETE`` where the session door answers ``POST …/delete``: a
        form cannot send one and this door is JSON.
        """
        return self._request("DELETE", f"/api/v1/groups/{group_id}/messages/{message_id}").json()

    def react_to_group_message(
        self, group_id: str, message_id: str, *, emoji: str
    ) -> list[dict[str, Any]]:
        """``POST /api/v1/groups/{gid}/messages/{mid}/reactions``.

        Answers the whole chip set, ``mine`` included — server-authoritative,
        so a client never computes whether a reaction is its own.
        """
        resp = self._request(
            "POST",
            f"/api/v1/groups/{group_id}/messages/{message_id}/reactions",
            json={"emoji": emoji},
        )
        return _wire_field(resp.json(), "reactions", "group reactions response", list)

    def clear_group_reaction(
        self, group_id: str, message_id: str, *, emoji: str
    ) -> list[dict[str, Any]]:
        """``POST /api/v1/groups/{gid}/messages/{mid}/reactions/clear`` — take
        the caller's own reaction back. Same answer as :meth:`react_to_group_message`."""
        resp = self._request(
            "POST",
            f"/api/v1/groups/{group_id}/messages/{message_id}/reactions/clear",
            json={"emoji": emoji},
        )
        return _wire_field(resp.json(), "reactions", "group reactions response", list)

    def create_group_topic(
        self, group_id: str, *, name: str, origin_message_id: str | None = None
    ) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/topics``. ``origin_message_id`` splits
        the topic out of an existing message rather than starting it empty."""
        payload: dict[str, Any] = {"name": name}
        if origin_message_id:
            payload["origin_message_id"] = origin_message_id
        resp = self._request("POST", f"/api/v1/groups/{group_id}/topics", json=payload)
        return _wire_field(resp.json(), "topic", "create group topic response", dict)

    def rename_group_topic(self, group_id: str, topic_id: str, *, name: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/topics/{tid}/rename``."""
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/topics/{topic_id}/rename", json={"name": name}
        ).json()

    def set_group_topic_archived(
        self, group_id: str, topic_id: str, *, archived: bool
    ) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/topics/{tid}/archive`` or
        ``/unarchive`` — two server paths, one method, because they are exact
        inverses and a caller holding a boolean should not have to branch."""
        verb = "archive" if archived else "unarchive"
        return self._request("POST", f"/api/v1/groups/{group_id}/topics/{topic_id}/{verb}").json()

    def rename_group(self, group_id: str, *, name: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/rename``."""
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/rename", json={"name": name}
        ).json()

    def leave_group(self, group_id: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/leave`` — **open rooms only**; the
        service refuses this on an email/text thread (wire ``kind: "sealed"``) with a 403."""
        return self._request("POST", f"/api/v1/groups/{group_id}/leave").json()

    def set_group_archived(self, group_id: str, *, archived: bool) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/archive`` or ``/unarchive`` — a
        **per-viewer** preference with no groups-service call, which is why it
        is the one write here that still works during a groups outage."""
        verb = "archive" if archived else "unarchive"
        return self._request("POST", f"/api/v1/groups/{group_id}/{verb}").json()

    def invite_to_group(self, group_id: str, *, handle: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/members``: an email, a phone number or an
        agent's address. 403 on an email/text thread (service-enforced), 422 on an
        unparseable handle."""
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/members", json={"handle": handle}
        ).json()

    def remove_group_member(self, group_id: str, person_id: str) -> dict[str, Any]:
        """``DELETE /api/v1/groups/{gid}/members/{person_id}``."""
        return self._request("DELETE", f"/api/v1/groups/{group_id}/members/{person_id}").json()

    def set_group_member_role(self, group_id: str, person_id: str, *, role: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/members/{person_id}/role`` — grant or
        revoke owner on ``person_id``. ``role`` is ``"owner"`` or ``"member"``.
        **Open rooms only**, owner-gated: a non-owner caller gets a 403, and
        the service's last-owner refusal comes back as a 409."""
        return self._request(
            "POST",
            f"/api/v1/groups/{group_id}/members/{person_id}/role",
            json={"role": role},
        ).json()

    def set_group_muted(self, group_id: str, *, muted: bool) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/mute`` or ``/unmute`` — room push for this viewer only."""
        verb = "mute" if muted else "unmute"
        return self._request("POST", f"/api/v1/groups/{group_id}/{verb}").json()

    def set_group_read_mark(
        self, group_id: str, topic_id: str, *, read_through: str
    ) -> dict[str, Any]:
        """``PUT /api/v1/groups/{gid}/topics/{tid}/read`` — mark a topic read through an ISO
        timestamp. Monotonic: answers the mark that stuck."""
        return self._request(
            "PUT",
            f"/api/v1/groups/{group_id}/topics/{topic_id}/read",
            json={"read_through": read_through},
        ).json()

    def get_groups_unread(self) -> GroupsUnread:
        """``GET /api/v1/groups/unread`` — the caller's unread rows for every room in one
        request, and the server's deduped ``unread_total`` (read-state-sync phase 5b).

        Each row's ``read_through`` is the cursor the count was made from; a topic with no mark
        has none. A server without the route answers 404 (an :class:`ApiError`)."""
        # MIRROR: src/pepper/api/groups.py::person_unread
        # (route handler; the response is an untyped dict, so no snapshot schema)
        what = "group unread response"
        body = _wire_row(self._request("GET", "/api/v1/groups/unread").json(), what)
        raw_rows = [r for r in _optional_list(body, "topics", what) if isinstance(r, dict)]
        total = body.get("unread_total")
        return GroupsUnread(
            marks={
                r["topic_id"]: r["read_through"]
                for r in raw_rows
                if isinstance(r.get("topic_id"), str) and isinstance(r.get("read_through"), str)
            },
            unread=[row for r in raw_rows if (row := _unread_row_from_dict(r)) is not None],
            unread_total=total if isinstance(total, int) and not isinstance(total, bool) else None,
        )

    def list_groups_conditional(
        self, *, if_none_match: str | None = None, skip_bad_rows: bool = False
    ) -> tuple[GroupList | None, str | None]:
        """``GET /api/v1/groups`` with ``If-None-Match``: ``(None, etag)`` on a bodyless 304.

        The rail poll's form of :meth:`list_groups` (the server makes the list
        ETag-conditional for a client that polls it every 15 seconds). Returns the
        ``ETag`` the server sent, or ``if_none_match`` back on a 304.
        """
        headers = {"If-None-Match": if_none_match} if if_none_match else None
        resp = self._request(
            "GET",
            "/api/v1/groups",
            params={"archived": 0},
            extra_headers=headers,
            allow_not_modified=True,
        )
        if resp.status_code == 304:
            return None, if_none_match
        return _group_list_from_dict(resp.json(), skip_bad_rows=skip_bad_rows), resp.headers.get(
            "etag"
        )

    def get_group_sharing(self, group_id: str) -> dict[str, Any]:
        """``GET /api/v1/groups/{gid}/sharing``: which of your calendars this room sees."""
        return self._request("GET", f"/api/v1/groups/{group_id}/sharing").json()

    def set_group_sharing(self, group_id: str, *, calendars: dict[str, str]) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/sharing`` — replaces your whole ``{calendar_id: level}``
        record for the room."""
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/sharing", json={"calendars": calendars}
        ).json()

    def group_roster(self, group_id: str) -> list[GroupRosterMember]:
        """``GET /api/v1/groups/{gid}/roster`` — the ``@``-mention roster,
        Pepper prepended."""
        what = "group roster response"
        body = _wire_row(self._request("GET", f"/api/v1/groups/{group_id}/roster").json(), what)
        return _wire_rows(
            _optional_list(body, "members", what), "group roster member", _roster_member_from_dict
        )

    def create_group(self, *, people: list[str], name: str | None = None) -> dict[str, Any]:
        """``POST /api/v1/groups`` — start a room from a member set.

        ``people`` is a **list** of handles, where the web form takes one
        comma-joined string. The caller never names themself; the service adds
        them. ``name`` is required for a person: the service answers 422 to an
        unnamed create (email and text threads are made by the system, never
        by a person). ``name=None`` is still accepted here so the response
        shapes of older servers parse, but the CLI refuses an unnamed create
        before calling this.

        Answers ``{group_id, display_name, created}``. ``created`` is ``False``
        when the service handed back a room that already existed.
        """
        payload: dict[str, Any] = {"people": people}
        if name:
            payload["name"] = name
        return self._request("POST", "/api/v1/groups", json=payload).json()

    def group_activity(
        self, *, since: str, topic_ids: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """``GET /api/v1/groups/activity`` — what moved, across the topics the
        caller names.

        ``topic_ids`` is the caller's own candidate set; omitting it answers
        empty. There is deliberately no "just tell me what's new" mode —
        naming the set is what stops the same few busiest topics winning every
        poll. Only *other-authored* messages are reported.
        """
        params: dict[str, Any] = {"since": since}
        if topic_ids:
            params["topic_ids"] = ",".join(topic_ids)
        body = self._request("GET", "/api/v1/groups/activity", params=params).json()
        return _wire_field(body, "topics", "group activity response", list)

    def search_group_topics(self, q: str) -> list[dict[str, Any]]:
        """``GET /api/v1/groups/topics/search`` — case-insensitive substring
        across the caller's unarchived rooms. An archived topic matches only
        on its exact name."""
        body = self._request("GET", "/api/v1/groups/topics/search", params={"q": q}).json()
        return _wire_field(body, "topics", "group topic search response", list)

    def install_group_app(self, group_id: str, *, app_key: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/apps``. A key this build does not know,
        and one this deployment does not install, are both 422s the person can
        act on rather than outages."""
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/apps", json={"app_key": app_key}
        ).json()

    def uninstall_group_app(self, group_id: str, install_id: str) -> None:
        """``DELETE /api/v1/groups/{gid}/apps/{install_id}``. 204, no body. A
        row the registry no longer holds is a 404 — a stale list, not an
        outage."""
        self._request("DELETE", f"/api/v1/groups/{group_id}/apps/{install_id}")

    def group_app_launcher(self, group_id: str) -> tuple[list[GroupAppTile], bool]:
        """``GET /api/v1/groups/{gid}/apps/launcher``.

        Returns the tiles and ``installed_unavailable``, which is **not** the
        same as an empty shelf: both answer no tiles, and a client that treats
        a transient registry failure as "this room has no apps" wipes tiles it
        had already drawn correctly.
        """
        what = "group app launcher response"
        body = _wire_row(
            self._request("GET", f"/api/v1/groups/{group_id}/apps/launcher").json(), what
        )
        tiles = _wire_rows(
            _optional_list(body, "tiles", what), "group app tile", _app_tile_from_dict
        )
        return tiles, body.get("installed_unavailable", False)

    def group_app_chat(
        self,
        group_id: str,
        slug: str,
        *,
        message: str,
        topic_id: str,
        attachment_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """``POST /api/v1/groups/{gid}/apps/{slug}/chat`` (JSON path) — talk to
        Pepper about the room's copy of an app.

        The exchange is not posted into the topic; the topic learns of it
        through one conversation card instead. For the streaming variant the
        frames are byte-identical to ``/api/v1/chat/send``'s, so
        :func:`_iter_sse_events` parses them unchanged — see
        :meth:`chat_send_stream` for the shape of that loop.
        """
        payload: dict[str, Any] = {"message": message, "topic_id": topic_id}
        if attachment_ids:
            payload["attachment_ids"] = attachment_ids
        return self._request(
            "POST", f"/api/v1/groups/{group_id}/apps/{slug}/chat", json=payload
        ).json()

    def group_app_transcript(self, group_id: str, slug: str) -> list[dict[str, Any]]:
        """``GET /api/v1/groups/{gid}/apps/{slug}/chat`` — the last lines of
        the room's **shared** thread about this app, oldest-first."""
        body = self._request("GET", f"/api/v1/groups/{group_id}/apps/{slug}/chat").json()
        return _wire_field(body, "exchanges", "group app transcript response", list)

    def search_contacts(self, q: str) -> list[dict[str, Any]]:
        """``GET /api/v1/people/contacts/search`` — the create-group field's
        autocomplete. Under ``people``, not ``groups``: what it returns is a
        Contacts search, and groups is merely its first caller. Under two
        characters answers empty rather than erroring.

        ``handle`` is the one field to fill into :meth:`create_group`.
        """
        body = self._request("GET", "/api/v1/people/contacts/search", params={"q": q}).json()
        return _wire_field(body, "contacts", "contact search response", list)

    def list_artifacts(
        self,
        *,
        principal: str | None = None,
        kind: str | None = None,
        q: str | None = None,
        label: str | None = None,
        name: str | None = None,
        name_prefix: str | None = None,
        limit: int | None = None,
        skip_bad_rows: bool = False,
    ) -> ArtifactListResponse:
        """``GET /api/v1/artifacts``: list and search one owner's artifacts.

        ``principal`` omitted (or equal to the caller) is self-access with no
        membership call; any other value must be a live group the caller
        belongs to, or the request 404s — an unanswerable membership check is
        a 503. ``q`` is a case-insensitive substring match over name and
        body, not semantic search; ``name`` and ``name_prefix`` are
        case-insensitive matches on the whole name and its start, for
        resolving one. ``limit`` defaults to 50 server-side and
        caps at 200.
        """
        params: dict[str, Any] = {}
        for key, value in (
            ("principal", principal),
            ("kind", kind),
            ("q", q),
            ("label", label),
            ("name", name),
            ("name_prefix", name_prefix),
            ("limit", limit),
        ):
            if value is not None:
                params[key] = value
        what = "artifact list response"
        body = _wire_row(self._request("GET", "/api/v1/artifacts", params=params).json(), what)
        raw_items = _optional_list(body, "items", what)
        if not skip_bad_rows:
            items = _wire_rows(raw_items, "artifact list item", _artifact_list_item_from_dict)
            skipped = 0
        else:
            items: list[ArtifactListItem] = []
            skipped = 0
            for item in _wire_list(raw_items, what):
                try:
                    items.append(
                        _artifact_list_item_from_dict(_wire_row(item, "artifact list item"))
                    )
                except ApiError:
                    skipped += 1
        # The lent rows ride beside the room's own, and most callers never read them, so a
        # badly formed one must never cost the listing itself: it is left out, and the list
        # then says there is more than it shows.
        raw_shared = body.get("shared")
        shared: list[ArtifactSharedItem] = []
        shared_dropped = raw_shared is not None and not isinstance(raw_shared, list)
        for item in raw_shared if isinstance(raw_shared, list) else []:
            try:
                shared.append(_artifact_shared_item_from_dict(item))
            except ApiError:
                shared_dropped = True
        return ArtifactListResponse(
            truncated=_wire_get(body, "truncated", what, bool),
            items=items,
            skipped=skipped,
            shared=shared,
            shared_truncated=bool(body.get("shared_truncated", False)) or shared_dropped,
        )

    def get_artifact_detail(self, artifact_id: str) -> ArtifactDetail:
        """``GET /api/v1/artifacts/{id}/detail`` — one artifact's full text.

        Viewer-scoped server-side (no ``?principal=`` here): widened to the
        caller's own artifacts plus their groups' shared documents, so a
        member reads a room's note without naming the room. 404 covers
        missing, deleted and inaccessible alike — the same non-distinction
        the web door makes, so a prober learns nothing about which ids exist.
        """
        body = self._request("GET", f"/api/v1/artifacts/{artifact_id}/detail").json()
        return _artifact_detail_from_dict(body)

    def get_note_links(self, artifact_id: str) -> NoteLinks | None:
        """``GET /api/v1/artifacts/{id}/detail`` — a note's outgoing wiki links
        and its backlinks. Same viewer scoping and 404 behaviour as
        :meth:`get_artifact_detail`.

        ``None`` when the artifact is not a note (a file or saved link): the
        link fields alone would make it look like a note with no links. The
        kind is checked on this same response, so the note is read once."""
        body = self._request("GET", f"/api/v1/artifacts/{artifact_id}/detail").json()
        body = _wire_row(body, "get note links response")
        if body.get("kind") != "inline_text":
            return None
        return _note_links_from_dict(body, artifact_id=artifact_id)

    def list_note_comments(self, artifact_id: str) -> NoteComments:
        """``GET /api/v1/artifacts/{id}/comments`` — a note's comment threads, oldest first."""
        body = self._request("GET", f"/api/v1/artifacts/{artifact_id}/comments").json()
        body = _wire_row(body, "list note comments response")
        return _note_comments_from_dict(body)

    def create_note_comment(
        self,
        artifact_id: str,
        *,
        body: str,
        quote: str | None = None,
        reply_to: str | None = None,
        mentions: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """``POST /api/v1/artifacts/{id}/comments`` — comment on a quote, the whole note, or
        reply to a thread. The server finds the quote and builds the anchor; the answer
        (``thread_root_id``, ``message``, ``topic_id``) is returned as the server's own dict."""
        payload: dict[str, Any] = {"body": body, "quote": quote, "start": None}
        payload["reply_to"] = reply_to
        payload["mentions"] = mentions or []
        if idempotency_key:
            payload["idempotency_key"] = idempotency_key
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        resp = self._request(
            "POST",
            f"/api/v1/artifacts/{artifact_id}/comments",
            json=payload,
            extra_headers=headers,
        ).json()
        return _wire_row(resp, "create note comment response")

    def _set_note_thread_resolved(
        self, artifact_id: str, thread_id: str, action: str
    ) -> NoteCommentThread:
        resp = self._request(
            "POST", f"/api/v1/artifacts/{artifact_id}/comments/{thread_id}/{action}"
        ).json()
        thread = resp.get("thread") if isinstance(resp, dict) else None
        thread = _wire_row(thread, "set note thread resolved response")
        return _note_thread_from_dict(thread)

    def resolve_note_thread(self, artifact_id: str, thread_id: str) -> NoteCommentThread:
        """``POST /api/v1/artifacts/{id}/comments/{thread_id}/resolve`` (idempotent)."""
        return self._set_note_thread_resolved(artifact_id, thread_id, "resolve")

    def reopen_note_thread(self, artifact_id: str, thread_id: str) -> NoteCommentThread:
        """``POST /api/v1/artifacts/{id}/comments/{thread_id}/reopen`` (idempotent)."""
        return self._set_note_thread_resolved(artifact_id, thread_id, "reopen")

    def create_artifact(
        self,
        *,
        name: str,
        body: str,
        principal: str | None = None,
    ) -> ArtifactCreateResult:
        """``POST /api/v1/artifacts/new`` — save a new note.

        Hardcodes ``kind="inline_text"``: this wraps the notes write path
        only, not the general
        artifact-creation route, which also takes links. ``principal``
        resolves the same as every other artifact call — omitted is
        self-access, a room name must be a group the caller belongs to or
        the request 404s.
        """
        params: dict[str, Any] = {}
        if principal is not None:
            params["principal"] = principal
        resp = self._request(
            "POST",
            "/api/v1/artifacts/new",
            json={"name": name, "kind": "inline_text", "body": body},
            params=params or None,
        ).json()
        what = "create artifact response"
        resp = _wire_row(resp, what)
        return ArtifactCreateResult(
            id=str(_wire_get(resp, "id", what, str, int)),
            name=_wire_get(resp, "name", what, str),
            etag=_wire_get(resp, "etag", what, str),
        )

    def edit_artifact(
        self,
        artifact_id: str,
        *,
        name: str | None = None,
        body: str | None = None,
        principal: str | None = None,
        if_match: str | None = None,
    ) -> ArtifactDetail:
        """``POST /api/v1/artifacts/{id}/edit`` — rewrite a note in place.

        "Only what arrives is touched" (``ArtifactEditRequest``'s own
        contract, server-side): a ``None`` field here is left alone, so a
        caller that only renames sends no ``body``, and a caller whose text
        is unchanged (``pepper notes edit``'s round trip) sends no
        ``body`` either, avoiding a spurious version row.

        ``if_match`` is the bare etag digest or ``None`` for last-write-wins
        (``--force``); a mismatch raises :class:`ArtifactConflictError`
        rather than the generic :class:`ApiError`, carrying the artifact's
        current body/etag/updated_at exactly as the 412 response did, so the
        CLI's conflict flow can diff and re-open without a second request.
        """
        params: dict[str, Any] = {}
        if principal is not None:
            params["principal"] = principal
        headers = {"If-Match": if_match} if if_match else None
        try:
            resp = self._request(
                "POST",
                f"/api/v1/artifacts/{artifact_id}/edit",
                json={"name": name, "body": body},
                params=params or None,
                extra_headers=headers,
            ).json()
        except ApiError as exc:
            if exc.status != 412:
                raise
            current: dict[str, Any] = {}
            with contextlib.suppress(_json.JSONDecodeError):
                current = _json.loads(exc.body)
            raise ArtifactConflictError(
                exc.status,
                exc.body,
                detail=exc.detail,
                current_body=current.get("body"),
                current_etag=current.get("etag"),
                current_updated_at=current.get("updated_at"),
            ) from exc
        return _artifact_detail_from_dict(
            _wire_field(resp, "artifact", "edit artifact response", dict)
        )

    def toggle_checklist(
        self,
        artifact_id: str,
        *,
        index: int,
        checked: bool,
        text: str,
        occurrence: int,
        matches: int,
        principal: str | None = None,
    ) -> ArtifactDetail | None:
        """``POST /api/v1/artifacts/{id}/toggle`` — tick or untick one checklist line.

        The line is named by what it says, not where it sat: ``text`` is its text,
        ``occurrence`` which of the identically worded lines it is and ``matches`` how many
        read that way (``state.checklist_items`` builds all three from a body). ``checked`` is
        the state to set, not the state it was in. The server does the flip under the row
        lock, so an edit to another line made in the meantime survives. ``principal`` is a
        room's id for a room's note.

        A 409 means the note no longer has that line (or the set of identical lines changed);
        it raises :class:`ApiError` with the server's own sentence in ``detail``, to be shown
        as it is, and the caller re-reads. Returns the note as the write left it, or ``None``
        when the server sent none.
        """
        # MIRROR: src/pepper/api/artifacts.py::ArtifactToggleResponse
        params: dict[str, Any] = {}
        if principal is not None:
            params["principal"] = principal
        resp = self._request(
            "POST",
            f"/api/v1/artifacts/{artifact_id}/toggle",
            json={
                "index": index,
                "checked": checked,
                "text": text,
                "occurrence": occurrence,
                "matches": matches,
            },
            params=params or None,
        ).json()
        artifact = resp.get("artifact") if isinstance(resp, dict) else None
        return _artifact_detail_from_dict(artifact) if isinstance(artifact, dict) else None

    def delete_artifact(
        self, artifact_id: str, *, principal: str | None = None, app: str = "notes"
    ) -> str:
        """``POST /api/v1/apps/notes/actions/delete`` — soft-delete a note.

        ``app="artifacts"`` is the same action under the generic Artifacts app, which is what
        ``pepper artifacts delete`` calls; both delete any artifact kind.

        The notes applet's declared ``delete`` action
        (``pepper.agent.artifacts.actions``), not a bespoke artifacts route:
        deleting is ``owner_scoped``, so ``principal`` reaches the same
        room-resolution the read/write routes use, and the action's audit
        trail (trajectory, policy gate) is the one every other delete in the
        product goes through. Returns the deleted note's name.
        """
        params: dict[str, Any] = {}
        if principal is not None:
            params["principal"] = principal
        resp = self._request(
            "POST",
            f"/api/v1/apps/{app}/actions/delete",
            json={"params": {"id": artifact_id}},
            params=params or None,
        ).json()
        result = resp.get("result") or {}
        return str(result.get("name", ""))

    def list_apps(self) -> list[dict[str, Any]]:
        """``GET /api/v1/apps``: every app's summary (``slug``, ``title``, ``description``,
        ``owner_scoped_actions``, ...). The list is the only place the server names an
        app's actions, and it names just the ``owner_scoped`` ones."""
        body = self._request("GET", "/api/v1/apps").json()
        body = _wire_list(body, "list apps response")
        return [row for row in body if isinstance(row, dict)]

    def get_blog_stage(
        self,
        group_id: str,
        note_id: str,
        *,
        published_at: str | None = None,
        publish_at: str | None = None,
    ) -> dict[str, Any]:
        """``GET /api/v1/groups/{group_id}/blog/notes/{note_id}/stage`` — the note's saved stage
        (``slug``, ``summary``, ``publish_at``, ``publish_at_display``, ``timezone``, ...; all
        null when nothing is staged) with the publish check under ``check`` (including the
        ``source`` token a publish must hand back).

        A person's token only (an agent token is a 401) and a room owner's (403 otherwise). The
        schema is open in the contract: the CLI renders what it finds and passes the rest through.
        ``published_at`` (sent as typed) previews a backdated publish: ``address`` is that day's.
        ``publish_at`` (sent as typed) previews scheduling at that time before it is saved.
        """
        given = {"published_at": published_at, "publish_at": publish_at}
        params = {k: v for k, v in given.items() if v is not None} or None
        body = self._request("GET", self._blog_stage_path(group_id, note_id), params=params).json()
        return _wire_row(body, "blog response")

    def update_blog_stage(
        self, group_id: str, note_id: str, fields: dict[str, Any]
    ) -> dict[str, Any]:
        """``PATCH .../blog/notes/{note_id}/stage`` — change only the keys in ``fields``
        (``slug``, ``summary``, ``picture_idea``, ``publish_at``, ``acknowledge``); an explicit
        ``None`` clears.
        ``publish_at`` is sent exactly as given: the server parses it. 409 on a refusal or when
        findings need ``acknowledge``; 422 for an unparseable or past time. Returns the stage.
        """
        body = self._request("PATCH", self._blog_stage_path(group_id, note_id), json=fields).json()
        return _wire_row(body, "blog response")

    def delete_blog_stage(self, group_id: str, note_id: str) -> None:
        """``DELETE .../blog/notes/{note_id}/stage`` — remove the saved stage."""
        self._request("DELETE", self._blog_stage_path(group_id, note_id))

    @staticmethod
    def _blog_stage_path(group_id: str, note_id: str) -> str:
        return f"/api/v1/groups/{group_id}/blog/notes/{note_id}/stage"

    def publish_blog_note(
        self,
        group_id: str,
        note_id: str,
        *,
        source: str,
        acknowledge: bool = False,
        slug: str | None = None,
        summary: str | None = None,
        published_at: str | None = None,
        kind: str | None = None,
        picture_idea: str | None = None,
    ) -> dict[str, Any]:
        """``POST /api/v1/groups/{group_id}/blog/notes/{note_id}/publish`` — publish (or
        republish) the note as the check (``GET .../stage``, under ``check``) that returned
        ``source`` saw it.

        ``slug`` is a bare name, honoured on a first publish only; the server puts a
        ``YYYY/MM/DD/`` prefix in front. ``summary`` is validated server-side (at most 280
        characters). Both are left out of the body when ``None``; ``acknowledge`` is sent only
        when true. ``published_at`` is sent exactly as given (the server parses it) and dates an
        imported post: 422 for a future time, a time without a zone, or a republish. 409 when the
        note changed since the check, or the check had findings and ``acknowledge`` is not true.
        ``kind`` (``post`` or ``page``) is fixed at first publish; a page's ``slug`` is its whole
        address. Left out when ``None``: the server takes the stage's, else a post.
        ``picture_idea`` (at most 300 characters) is what the post's first drawing shows; left
        out when ``None`` (the server takes the stage's), ``""`` clears it, and a page refuses one.
        """
        payload: dict[str, Any] = {"source": source}
        if acknowledge:
            payload["acknowledge"] = True
        if slug is not None:
            payload["slug"] = slug
        if summary is not None:
            payload["summary"] = summary
        if published_at is not None:
            payload["published_at"] = published_at
        if kind is not None:
            payload["kind"] = kind
        if picture_idea is not None:
            payload["picture_idea"] = picture_idea
        body = self._request(
            "POST", f"/api/v1/groups/{group_id}/blog/notes/{note_id}/publish", json=payload
        ).json()
        return _wire_row(body, "blog response")

    def list_blog_posts(self, group_id: str) -> dict[str, Any]:
        """``GET /api/v1/groups/{group_id}/blog/posts`` — the room's posts (``id``, ``slug``,
        ``title``, ``url``, ``published_at``, ``withdrawn``, ``edited_since``, ...) newest first,
        and the ``unpublished`` notes. A person's token only; owner-only routes answer 403."""
        body = self._request("GET", f"/api/v1/groups/{group_id}/blog/posts").json()
        return _wire_row(body, "blog response")

    def list_blog_pages(self, group_id: str) -> dict[str, Any]:
        """``GET /api/v1/groups/{group_id}/blog/pages`` — the blog's live ``pages`` (``id``,
        ``slug``, ``title``, ``url``, ``nav_position``, ``in_navigation``, ...): those in the
        navigation in order, then those taken out of it. 404 while the room's ``blog-pages``
        rollout is off."""
        body = self._request("GET", self._blog_pages_path(group_id)).json()
        return _wire_row(body, "blog response")

    def order_blog_pages(self, group_id: str, ids: list[str]) -> dict[str, Any]:
        """``PUT .../blog/pages/order`` — the shown pages among ``ids`` first, in that order,
        then the other shown pages as they were. A hidden page stays hidden. Answers the list."""
        body = self._request(
            "PUT", f"{self._blog_pages_path(group_id)}/order", json={"ids": ids}
        ).json()
        return _wire_row(body, "blog response")

    def set_blog_page_navigation(
        self, group_id: str, page_id: str, *, shown: bool
    ) -> dict[str, Any]:
        """``PUT .../blog/pages/{page_id}/navigation`` — put a page in the navigation (at its
        end) or take it out. Answers the list."""
        body = self._request(
            "PUT", f"{self._blog_pages_path(group_id)}/{page_id}/navigation", json={"shown": shown}
        ).json()
        return _wire_row(body, "blog response")

    @staticmethod
    def _blog_pages_path(group_id: str) -> str:
        return f"/api/v1/groups/{group_id}/blog/pages"

    def get_blog_post_picture(self, group_id: str, post_id: str) -> dict[str, Any]:
        """``GET /api/v1/groups/{group_id}/blog/posts/{post_id}/picture`` — where the post's
        picture comes from (``source``), its ``card_url``, the ``images`` that can be it (in the
        post's order), ``opens_with`` and ``left_out`` (``svg`` and ``external`` counts)."""
        body = self._request("GET", self._blog_picture_path(group_id, post_id)).json()
        return _wire_row(body, "blog response")

    def set_blog_post_picture(
        self, group_id: str, post_id: str, *, use: str, image: str | None = None
    ) -> dict[str, Any]:
        """``POST .../picture/image`` (``use="image"``, with the image's public name),
        ``.../picture/first`` or ``.../picture/drawn``. Answers ``{"picture", "changed"}``."""
        if use not in ("image", "first", "drawn"):
            raise ValueError(f"unknown picture choice {use!r}")
        path = f"{self._blog_picture_path(group_id, post_id)}/{use}"
        payload = {"image": image} if use == "image" else None
        body = self._request("POST", path, json=payload).json()
        return _wire_row(body, "blog response")

    @staticmethod
    def _blog_picture_path(group_id: str, post_id: str) -> str:
        return f"/api/v1/groups/{group_id}/blog/posts/{post_id}/picture"

    def withdraw_blog_post(self, group_id: str, post_id: str) -> dict[str, Any]:
        """``POST /api/v1/groups/{group_id}/blog/posts/{post_id}/withdraw`` — take a post down.
        Answers ``post_id``, ``already`` (it was withdrawn before), ``card`` and ``copy``."""
        body = self._request(
            "POST", f"/api/v1/groups/{group_id}/blog/posts/{post_id}/withdraw"
        ).json()
        return _wire_row(body, "blog response")

    # Hubs. Every route but ``unshare_hub``'s answers 404 unless the ``hubs`` rollout reaches
    # the caller; a hub they may not see is the same 404.

    def list_hubs(self) -> Hubs:
        """``GET /api/v1/hubs``."""
        return _hubs_from_dict(self._request("GET", "/api/v1/hubs").json())

    def _hub(self, method: str, hub_id: str, tail: str = "", **kw: Any) -> HubDetail:
        return _hub_detail_from_dict(
            self._request(method, f"/api/v1/hubs/{hub_id}{tail}", **kw).json()
        )

    def create_hub(self, name: str) -> HubDetail:
        """``POST /api/v1/hubs``. 409 for a name the caller already uses, 422 for a bad one."""
        return _hub_detail_from_dict(
            self._request("POST", "/api/v1/hubs", json={"name": name}).json()
        )

    def get_hub(self, hub_id: str) -> HubDetail:
        """``GET /api/v1/hubs/{id}``."""
        return self._hub("GET", hub_id)

    def rename_hub(self, hub_id: str, name: str) -> HubDetail:
        """``PATCH /api/v1/hubs/{id}``."""
        return self._hub("PATCH", hub_id, json={"name": name})

    def delete_hub(self, hub_id: str) -> None:
        """``DELETE /api/v1/hubs/{id}`` (the owner only). Its rooms and items are untouched."""
        self._request("DELETE", f"/api/v1/hubs/{hub_id}")

    def set_hub_room(self, hub_id: str, room_id: str, *, present: bool) -> HubDetail:
        """``PUT``/``DELETE /api/v1/hubs/{id}/rooms/{room_id}``. 403 for a room the caller is
        not in."""
        return self._hub("PUT" if present else "DELETE", hub_id, f"/rooms/{room_id}")

    def set_hub_item(self, hub_id: str, artifact_id: str, *, present: bool) -> HubDetail:
        """``PUT``/``DELETE /api/v1/hubs/{id}/items/{artifact_id}``: one of the caller's own
        notes or files. 404 for one that is not theirs."""
        return self._hub("PUT" if present else "DELETE", hub_id, f"/items/{artifact_id}")

    def set_hub_pinned(self, hub_id: str, *, pinned: bool) -> HubDetail:
        """``PUT``/``DELETE /api/v1/hubs/{id}/pin``: the owner's chat focus."""
        return self._hub("PUT" if pinned else "DELETE", hub_id, "/pin")

    def share_hub(self, hub_id: str, level: str) -> HubDetail:
        """``PUT /api/v1/hubs/{id}/sharing``: offer the hub to the people in its rooms, at
        ``view`` or ``edit``."""
        return self._hub("PUT", hub_id, "/sharing", json={"level": level})

    def unshare_hub(self, hub_id: str) -> None:
        """``DELETE /api/v1/hubs/{id}/sharing``: stop offering it. Everyone who took it loses
        it."""
        self._request("DELETE", f"/api/v1/hubs/{hub_id}/sharing")

    def take_hub(self, hub_id: str) -> HubDetail:
        """``PUT /api/v1/hubs/{id}/membership``: take a hub the caller was offered."""
        return self._hub("PUT", hub_id, "/membership")

    def leave_hub(self, hub_id: str) -> None:
        """``DELETE /api/v1/hubs/{id}/membership``: dismiss an offer, or leave a hub taken."""
        self._request("DELETE", f"/api/v1/hubs/{hub_id}/membership")

    def set_hub_notifications(
        self, hub_id: str, level: str, *, room_id: str | None = None
    ) -> HubDetail:
        """``PUT /api/v1/hubs/{id}/notifications``: set the caller's own level (``all``,
        ``mentions`` or ``muted``) on the hub's rooms once, or on one of them."""
        body: dict[str, Any] = {"level": level}
        if room_id is not None:
            body["room_id"] = room_id
        return self._hub("PUT", hub_id, "/notifications", json=body)

    def list_artifact_shares(self, artifact_id: str) -> ArtifactShares:
        """``GET /api/v1/artifacts/{id}/shares``: the rooms an artifact is shared with.

        404 unless the caller may share it (its owner, or the owner of the room it lives in)
        and sharing is on for their account.
        """
        return _artifact_shares_from_dict(
            self._request("GET", f"/api/v1/artifacts/{artifact_id}/shares").json()
        )

    def share_artifact(
        self, artifact_id: str, room_id: str, *, level: str | None = None
    ) -> ArtifactShares:
        """``POST /api/v1/artifacts/{id}/shares``: share with a room the caller is in.

        Idempotent. ``level`` omitted keeps the level the room already holds, or shares to
        read. 403 for a room the caller is not in, 409 when the room already owns it.
        """
        body: dict[str, Any] = {"room_id": room_id}
        if level is not None:
            body["level"] = level
        return _artifact_shares_from_dict(
            self._request("POST", f"/api/v1/artifacts/{artifact_id}/shares", json=body).json()
        )

    def unshare_artifact(self, artifact_id: str, room_id: str) -> ArtifactShares:
        """``DELETE /api/v1/artifacts/{id}/shares/{room_id}``: stop sharing with a room."""
        return _artifact_shares_from_dict(
            self._request("DELETE", f"/api/v1/artifacts/{artifact_id}/shares/{room_id}").json()
        )

    def get_artifact_detail_raw(self, artifact_id: str) -> dict[str, Any]:
        """``GET /api/v1/artifacts/{id}/detail`` as the server's own dict (``kind_label``,
        ``mime_type``, ``size_label``, ``text_body``, ``link``, ``viewer``, ... for every kind),
        where :meth:`get_artifact_detail` keeps only the note fields."""
        body = self._request("GET", f"/api/v1/artifacts/{artifact_id}/detail").json()
        return _wire_row(body, "get artifact detail raw response")

    def get_image_details(self, artifact_id: str, *, principal: str | None = None) -> ImageDetails:
        """``GET /api/v1/artifacts/{id}/image-details`` — a picture's alt text and captions.

        Owner-scoped like the edit routes: ``principal`` names the room the
        picture is saved in, omitted is the caller's own. A picture saved
        somewhere else, a missing one and an artifact that is not a picture
        are all the same 404, which is what lets ``notes create``/``edit``
        ask "is this picture saved in this room?".
        """
        params = {"principal": principal} if principal is not None else None
        body = self._request(
            "GET", f"/api/v1/artifacts/{artifact_id}/image-details", params=params
        ).json()
        body = _wire_row(body, "get image details response")
        return _image_details_from_dict(body)

    def put_image_details(
        self,
        artifact_id: str,
        *,
        principal: str | None = None,
        alt_text: str | None = None,
        title: str | None = None,
        caption: str | None = None,
        long_description: str | None = None,
    ) -> ImageDetails:
        """``PUT /api/v1/artifacts/{id}/image-details`` — set some of a picture's details.

        Only the fields given are sent; ``""`` clears one, ``None`` leaves it
        as it is. Same owner scoping and 404 as :meth:`get_image_details`.
        """
        payload = {
            key: value
            for key, value in (
                ("alt_text", alt_text),
                ("title", title),
                ("caption", caption),
                ("long_description", long_description),
            )
            if value is not None
        }
        params = {"principal": principal} if principal is not None else None
        body = self._request(
            "PUT",
            f"/api/v1/artifacts/{artifact_id}/image-details",
            json=payload,
            params=params,
        ).json()
        body = _wire_row(body, "put image details response")
        return _image_details_from_dict(body)

    def suggest_image_details(
        self, artifact_id: str, *, principal: str | None = None, replace_all: bool = False
    ) -> ImageSuggestion:
        """``POST /api/v1/artifacts/{id}/image-details/suggest`` — ask Pepper to suggest them.

        ``replace_all`` false fills only the blank fields nobody set; true
        replaces every field. A 404 also covers an account that doesn't have
        suggestions.
        """
        params = {"principal": principal} if principal is not None else None
        body = self._request(
            "POST",
            f"/api/v1/artifacts/{artifact_id}/image-details/suggest",
            json={"all": replace_all},
            params=params,
        ).json()
        body = _wire_row(body, "suggest image details response")
        run = body.get("run")
        return ImageSuggestion(
            id=str(_wire_get(body, "id", "suggest image details response", str, int)),
            started=bool(body.get("started")),
            run=run if isinstance(run, int) else None,
        )

    def download_artifact(self, artifact_id: str) -> bytes:
        """``GET /api/v1/artifacts/{id}/raw``: a file artifact's bytes. 404 for a missing,
        deleted or inaccessible artifact, and for one that is not a file (notes and links have
        no bytes). The server caps a file at ``artifact_max_blob_bytes`` (25 MiB by default),
        so the body is read whole."""
        return self._request("GET", f"/api/v1/artifacts/{artifact_id}/raw").content

    def upload_artifact(
        self,
        *,
        filename: str,
        content: bytes | bytearray,
        content_type: str,
        name: str = "",
        summary: str = "",
        labels: str = "",
        principal: str | None = None,
    ) -> dict[str, Any]:
        """``POST /api/v1/artifacts/upload`` (multipart): store a file as a ``blob`` artifact.

        Answers ``{id, name, mime_type, byte_size}``. 415 for a type off the server's
        allowlist (or bytes that do not match the declared type), 413 over the size cap, 400
        for an empty file. ``labels`` is the form field's comma-separated string. The
        answer's ``id`` is also what :meth:`chat_send_stream` takes in ``attachment_ids``.
        """
        params = {"principal": principal} if principal is not None else None
        # httpx treats only str/bytes as inline multipart content; a bytearray
        # would be read as a file-like object and fail because it has no read().
        # Stream from a seekable view over the same buffer instead of copying.
        file_content: bytes | _ByteArrayUploadStream = (
            _ByteArrayUploadStream(content) if isinstance(content, bytearray) else content
        )
        resp = self._request(
            "POST",
            "/api/v1/artifacts/upload",
            files={
                "file": (filename, file_content, content_type),
                "name": (None, name),
                "summary": (None, summary),
                "labels": (None, labels),
            },
            params=params,
        ).json()
        resp = _wire_row(resp, "upload artifact response")
        if not resp.get("id"):
            raise _malformed("upload artifact response has no 'id'")
        return resp

    def send_draft(self, draft_id: str) -> None:
        """``POST /api/v1/chat/drafts/send``: send a draft Pepper staged. 404 is not a draft
        of yours, 409 is already being sent from another window or changed since, 502 is a
        send that failed."""
        self._request("POST", "/api/v1/chat/drafts/send", json={"draft_id": draft_id})

    def get_calendar_preferences(self) -> dict[str, Any]:
        """``GET /api/v1/calendars/preferences``: the Calendar > Preferences page's values
        (addresses, timezone, work days and hours, meals, workout, weather switches) plus
        two page helpers, ``timezones`` (the allowed zone names) and ``maps``."""
        body = self._request("GET", "/api/v1/calendars/preferences").json()
        return _wire_row(body, "get calendar preferences response")

    def set_calendar_preferences(self, changes: dict[str, Any]) -> dict[str, Any]:
        """``POST /api/v1/calendars/preferences`` with only the keys given: the server keeps
        every field the body leaves out (``PreferencesIn.model_fields_set``). Answers the
        saved values. 422 for a value it refuses (unknown timezone, an address Maps cannot
        place, a bad time)."""
        body = self._request("POST", "/api/v1/calendars/preferences", json=changes).json()
        return _wire_row(body, "set calendar preferences response")

    def get_app_data(self, slug: str, *, principal: str | None = None) -> dict[str, Any]:
        """``GET /api/v1/apps/{slug}/data[?principal=]``: ``{"rev": int, "data": {...}}``,
        the app's document for the caller, or for the room ``principal``."""
        params = {"principal": principal} if principal is not None else None
        body = self._request("GET", f"/api/v1/apps/{slug}/data", params=params).json()
        return _wire_row(body, "get app data response")

    def run_app_action(
        self,
        slug: str,
        action: str,
        params: dict[str, Any],
        *,
        principal: str | None = None,
    ) -> dict[str, Any]:
        """``POST /api/v1/apps/{slug}/actions/{action}[?principal=]`` with ``{"params": ...}``:
        the action's ``{"result": {...}}``. An action the app does not declare is a 404."""
        query = {"principal": principal} if principal is not None else None
        body = self._request(
            "POST",
            f"/api/v1/apps/{slug}/actions/{action}",
            json={"params": params},
            params=query,
        ).json()
        return _wire_row(body, "run app action response")

    def download_takeout(self, *, out_path: str | None = None) -> str:
        """``GET /api/v1/takeout``. Streams the zip archive straight to
        disk — never buffers the whole body in memory, since an archive
        with blobs/embeddings can run to hundreds of MB.

        ``out_path`` is where to write the file. When omitted, the
        server's ``Content-Disposition`` filename is used if present,
        else :data:`DEFAULT_TAKEOUT_FILENAME`. Returns the path actually
        written to, so a caller that didn't pass ``out_path`` still
        knows where the file landed.

        The archive streams into a uniquely named temporary file in the
        destination directory and replaces the destination only after the
        whole body arrives, the staged file is flushed and fsynced, and it
        validates as a readable ZIP archive with at least one entry
        (:func:`_validate_takeout_archive`, #534). After the rename the
        destination directory is fsynced where the platform supports it
        (#535, :func:`_fsync_directory`). A failed or interrupted download
        leaves an existing archive untouched.

        The archive holds your data but none of your credentials: the
        server excludes OAuth tokens and API-token hashes, listing the
        accounts to reconnect in the manifest instead.

        Raises :class:`ApiError` on a non-2xx response before anything is
        written to disk, and :class:`InvalidTakeoutArchiveError` when a 2xx
        body is empty, truncated, or otherwise not a readable ZIP archive;
        in that case the staging file is removed and any existing
        destination is preserved.
        """
        url = f"{self._server_url}/api/v1/takeout"
        headers = {
            "Authorization": f"Bearer {self._token.get_secret_value()}",
            "User-Agent": USER_AGENT,
        }
        with self._client.stream("GET", url, headers=headers) as resp:
            # Strict 2xx, like the JSON paths: httpx doesn't follow redirects
            # by default, and a 3xx body written to disk would masquerade as a
            # complete backup.
            if not resp.is_success:
                # Materialize the body so the ApiError can carry a detail
                # message — same dance as the other error paths.
                resp.read()
                _raise_for_error(resp)
            resolved_path = (
                out_path
                or _filename_from_content_disposition(resp.headers.get("content-disposition"))
                or DEFAULT_TAKEOUT_FILENAME
            )
            # Stream into a uniquely named sibling and rename into place only
            # once the body is fully written. A connection dropped mid-download
            # must not leave a truncated archive at the final path where it could
            # later pass for a complete backup. A fixed .part name would let two
            # downloads to the same destination share, truncate or delete each
            # other's staging file.
            target_dir = os.path.dirname(resolved_path) or "."
            # Keep the staging name short: folding in the destination basename
            # can push a name that the filesystem accepts past NAME_MAX.
            prefix = ".pepper-takeout."
            fd, part_path = tempfile.mkstemp(dir=target_dir, prefix=prefix, suffix=".part")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.writelines(resp.iter_bytes())
                    # Flush and fsync before the rename (#535), following the
                    # _write_cursor_file precedent in cli.py: a rename alone is
                    # atomic for readers, but a crash can still leave the
                    # renamed file's data unwritten.
                    fh.flush()
                    os.fsync(fh.fileno())
                # Validate the staged file before it may replace the
                # destination (#534): an empty, truncated, or non-ZIP 2xx
                # body must not displace a previously valid backup.
                _validate_takeout_archive(part_path, status=resp.status_code)
                os.replace(part_path, resolved_path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(part_path)
                raise
            # The file data is durable; sync the directory so the rename
            # itself is durable too (#535), where the platform allows it.
            _fsync_directory(target_dir)
        return resolved_path

    # ------------------------------------------------------------------
    # Plumbing

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        files: dict[str, Any] | None = None,
        content: bytes | None = None,
        timeout: float | None = None,
        allow_not_modified: bool = False,
    ) -> httpx.Response:
        """Issue one request with the bearer header. Raises
        :class:`ApiError` on any response outside 2xx, since httpx does not
        follow redirects and a 3xx body must not be parsed as success; lets
        transport-level errors (``httpx.RequestError`` subclasses) bubble up
        since those are caller-handled at the CLI boundary.

        ``params`` are query parameters, ``extra_headers`` merges over the
        bearer (``Idempotency-Key`` is the only caller today), and ``files``
        is a multipart body for the one upload endpoint, ``content`` a raw body (its
        ``Content-Type`` rides in ``extra_headers``). All of them exist
        because ``/api/v1/groups`` needs them; they default to ``None`` so
        every caller written before them is untouched. ``timeout`` overrides the client's
        timeout for this request only; ``None`` keeps the client's (never "no timeout").
        ``allow_not_modified`` lets the one ETag-conditional poll accept a
        bodyless 304, which is a successful "nothing changed" for that caller.
        """
        url = f"{self._server_url}{path}"
        # Build the Authorization header from the wrapped token on
        # every call — keeps the plaintext off ``self`` and confined
        # to this stack frame.
        headers = {
            "Authorization": f"Bearer {self._token.get_secret_value()}",
            "User-Agent": USER_AGENT,
        }
        if extra_headers:
            headers.update(extra_headers)
        resp = self._client.request(
            method,
            url,
            json=json,
            params=params,
            files=files,
            content=content,
            headers=headers,
            timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
        )
        if not resp.is_success and not (allow_not_modified and resp.status_code == 304):
            _raise_for_error(resp)
        orig_json = resp.json

        def _safe_json(**kwargs: Any) -> Any:
            try:
                return orig_json(**kwargs)
            except (ValueError, _json.JSONDecodeError) as exc:
                raise _malformed("body is not valid JSON", status=resp.status_code) from exc

        resp.json = _safe_json
        return resp


def _trajectory_list_entry(row: dict[str, Any]) -> TrajectoryListEntry:
    what = "trajectory"
    row = _wire_row(row, what)
    meta = row.get("meta")
    if meta is not None and not isinstance(meta, dict):
        raise _malformed(f"{what} field 'meta' has the wrong type")
    return TrajectoryListEntry(
        id=_wire_get(row, "id", what, str),
        channel=_wire_get(row, "channel", what, str),
        created_at=_wire_get(row, "created_at", what, str),
        closed_at=row.get("closed_at"),
        meta=meta or {},
        event_count=_wire_get(row, "event_count", what, int),
        first_user_message=row.get("first_user_message"),
        group_id=row.get("group_id"),
        group_name=row.get("group_name"),
    )


def _trajectory_detail_from_dict(body: dict[str, Any]) -> TrajectoryDetail:
    """Parse a ``TrajectoryDetailResponse`` JSON body into dataclasses.

    Kept as a free function (not an ``ApiClient`` method) so the
    raw-dict / parsed surfaces don't drift — both go through this
    when a caller wants the typed shape.
    """
    body = _wire_row(body, "trajectory response")
    traj_row = _wire_row(body.get("trajectory"), "trajectory")
    events = body.get("events") or []
    if not isinstance(events, list):
        raise _malformed("trajectory events is not a list")
    parsed: list[TrajectoryEvent] = []
    for raw in events:
        ev = _wire_row(raw, "trajectory event")
        payload = ev.get("payload") or {}
        if not isinstance(payload, dict):
            raise _malformed("trajectory event payload is not an object")
        parsed.append(
            TrajectoryEvent(
                id=_wire_get(ev, "id", "trajectory event", str),
                seq=_wire_get(ev, "seq", "trajectory event", int),
                event_type=_wire_get(ev, "event_type", "trajectory event", str),
                payload=payload,
                created_at=_wire_get(ev, "created_at", "trajectory event", str),
            )
        )
    meta = traj_row.get("meta") or {}
    if not isinstance(meta, dict):
        raise _malformed("trajectory meta is not an object")
    return TrajectoryDetail(
        trajectory=TrajectoryRef(
            id=_wire_get(traj_row, "id", "trajectory", str),
            user_id=_wire_get(traj_row, "user_id", "trajectory", str),
            channel=_wire_get(traj_row, "channel", "trajectory", str),
            conversation_key=traj_row.get("conversation_key"),
            created_at=_wire_get(traj_row, "created_at", "trajectory", str),
            closed_at=traj_row.get("closed_at"),
            meta=meta,
        ),
        events=parsed,
    )


def _todos_path(group_id: str | None) -> str:
    return f"/api/v1/groups/{group_id}/todos" if group_id else "/api/v1/todos"


def _wire_row_copy(row: dict[str, Any]) -> dict[str, Any]:
    """The identity parser for :func:`_wire_rows`: each element only has to be an object."""
    return row


def _todo_from_dict(row: dict[str, Any]) -> TodoEntry:
    """Parse one ``TodoEntry`` JSON object into the dataclass.

    Free function (not an ``ApiClient`` method) so the list and the
    single-row create/done/dismiss responses all parse through one
    place and can't drift on field handling.
    """
    what = "todo"
    row = _wire_row(row, what)
    return TodoEntry(
        id=_wire_get(row, "id", what, str),
        title=_wire_get(row, "title", what, str),
        details=row.get("details"),
        status=_wire_get(row, "status", what, str),
        source=_wire_get(row, "source", what, str),
        priority=row.get("priority"),
        due_date=row.get("due_date"),
        due_is_date_only=row.get("due_is_date_only"),
        created_at=_wire_get(row, "created_at", what, str),
        done_at=row.get("done_at"),
        source_ref=row.get("source_ref"),
        remind_at=row.get("remind_at"),
        assignee=_todo_person(row.get("assignee")),
        requested_by=_todo_person(row.get("requested_by")),
        next_action=_todo_next_action(row.get("next_action")),
        next_action_suggestion=_todo_next_action_suggestion(row.get("next_action_suggestion")),
    )


def _todo_next_action(raw: object) -> TodoNextAction | None:
    """A ``TodoNextAction`` from the wire, or None when absent or not the expected shape."""
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str) or not raw["text"]:
        return None
    return TodoNextAction(
        text=raw["text"],
        by=str(raw.get("by") or "user"),
        updated_at=str(raw.get("updated_at") or ""),
    )


def _todo_next_action_suggestion(raw: object) -> TodoNextActionSuggestion | None:
    """A ``TodoNextActionSuggestion`` from the wire, or None when absent or malformed."""
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str) or not raw["text"]:
        return None
    return TodoNextActionSuggestion(text=raw["text"], updated_at=str(raw.get("updated_at") or ""))


def _room_todo_from_dict(row: dict[str, Any]) -> TodoEntry:
    """A ``/todos/rooms`` item as a ``TodoEntry``.

    The stored document has no ``assignee``/``requested_by``; an ask's copy names them in
    ``source_ref`` (``assignee_user_id``/``assignee_label``, ``requester_id``/
    ``requester_label``), and only when ``source`` is ``"request"`` (``asks._party``).
    """
    entry = _todo_from_dict(row)
    ref = row.get("source_ref")
    if row.get("source") != "request" or not isinstance(ref, dict):
        return entry
    assignee = _ref_person(ref, "assignee_user_id", "assignee_label")
    requester = _ref_person(ref, "requester_id", "requester_label")
    return dataclasses.replace(entry, assignee=assignee, requested_by=requester)


def _ref_person(ref: dict[str, Any], id_key: str, label_key: str) -> TodoPerson | None:
    user_id, label = ref.get(id_key), ref.get(label_key)
    if user_id is None and not label:
        return None
    return TodoPerson(
        user_id=None if user_id is None else str(user_id),
        label=label if isinstance(label, str) else None,
    )


def _todo_person(raw: object) -> TodoPerson | None:
    """A ``TodoPerson`` from the wire, or None when absent or not the expected shape."""
    if not isinstance(raw, dict) or "user_id" not in raw or "label" not in raw:
        return None
    return TodoPerson(user_id=_opt_str(raw["user_id"]), label=_opt_str(raw["label"]))


def _opt_str(value: object) -> str | None:
    """``None`` stays ``None`` (never the string ``"None"``); anything else is its text."""
    return None if value is None else str(value)


def _room_skills_path(group_id: str) -> str:
    return f"/api/v1/groups/{group_id}/skills"


def _scheduled_tasks_path(group_id: str | None) -> str:
    return f"/api/v1/groups/{group_id}/scheduled-tasks" if group_id else "/api/v1/scheduled-tasks"


def _room_delivery(destinations: list[str], topic: str | None) -> dict[str, Any]:
    """The room wire's ``delivery`` object. ``destinations`` is required there;
    ``topic`` is sent only when named, so an omission stays the server's choice."""
    delivery: dict[str, Any] = {"destinations": destinations}
    if topic is not None:
        delivery["topic"] = topic
    return delivery


def _scheduled_task_fields(row: dict[str, Any]) -> dict[str, Any]:
    """The ``ScheduledTaskSummary`` field mapping, as a kwargs dict.

    Split out from :func:`_scheduled_task_from_dict` so the detail
    response — which is the same shape plus ``latest_run`` — can reuse it
    instead of restating ten field names that would then drift.
    """
    what = "scheduled task"
    row = _wire_row(row, what)
    return {
        "id": _wire_get(row, "id", what, str),
        "name": _wire_get(row, "name", what, str),
        "description": row.get("description"),
        "cron": row.get("cron"),
        "timezone": row.get("timezone"),
        # ``.get`` would collapse a missing key onto ``None``, which is a
        # real state here (inherit) — but the server always sends the key,
        # so a missing one is a malformed response, not a silent task.
        "destinations": _wire_get(row, "destinations", what, list, nullable=True),
        "active": _wire_get(row, "active", what, bool),
        "one_shot": _wire_get(row, "one_shot", what, bool),
        "last_run_at": row.get("last_run_at"),
        "next_run_at": _wire_get(row, "next_run_at", what, str, nullable=True),
    }


def _scheduled_task_from_dict(row: dict[str, Any]) -> ScheduledTaskSummary:
    """Parse one task row — the list endpoint and every write response."""
    return ScheduledTaskSummary(**_scheduled_task_fields(row))


def _room_scheduled_task_from_dict(row: dict[str, Any]) -> RoomScheduledTaskSummary:
    """Parse one room task row — the room listing and every room write."""
    return RoomScheduledTaskSummary(
        **_scheduled_task_fields(row),
        delivery=_wire_get(row, "delivery", "room scheduled task", str),
        last_run_status=row.get("last_run_status"),
    )


def _keyset_params(limit: int, before: str | None, before_id: str | None) -> dict[str, Any]:
    """Query params for a ``before``/``before_id`` keyset page (None cursor parts dropped)."""
    params: dict[str, Any] = {"limit": limit}
    if before is not None:
        params["before"] = before
    if before_id is not None:
        params["before_id"] = before_id
    return params


#: Base path of the personal research-project routes.
RESEARCH_PROJECTS_PATH = "/api/v1/research-projects"


def _research_base(group_id: str | None) -> str:
    """The research-project routes: yours, or the room's twin under ``/groups/{gid}``."""
    if group_id is None:
        return RESEARCH_PROJECTS_PATH
    return f"/api/v1/groups/{group_id}/research-projects"


def _research_path(group_id: str | None, project_id: str, *parts: str) -> str:
    """``{base}/{project_id}[/part…]`` for the personal or the room route."""
    return "/".join([_research_base(group_id), project_id, *parts])


#: The 403 ``code`` values the server uses to say the feature is switched off, as opposed to
#: a role 403 (``planning/research-projects.md`` §8).
RESEARCH_DISABLED_CODES = frozenset(
    {"research_projects_disabled", "research_group_projects_disabled"}
)


def error_code(exc: ApiError) -> str | None:
    """The machine ``code`` an error body carries beside ``detail``, or ``None``."""
    try:
        body = _json.loads(exc.body)
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None


def _whoami_from(row: dict[str, Any], what: str, *, person_id: bool = True) -> Whoami:
    """A :class:`Whoami` from ``/api/v1/whoami`` or the user object of an approved device poll.
    ``merged_from``, the two formats, ``person_id`` and ``season`` may be missing (an older
    server)."""
    return Whoami(
        user_id=_wire_get(row, "user_id", what, str),
        email=row.get("email"),
        display_name=_wire_get(row, "display_name", what, str),
        timezone=row.get("timezone"),
        merged_from=_optional_list(row, "merged_from", what),
        date_format=row.get("date_format", "mdy"),
        time_format=row.get("time_format", "12h"),
        person_id=row.get("person_id") if person_id else None,
        season=_season_mark(row.get("season")),
    )


def _page_params(limit: int, before: str | None) -> dict[str, Any]:
    params: dict[str, Any] = {"limit": limit}
    if before is not None:
        params["before"] = before
    return params


def _malformed(what: str, *, status: int = 200) -> ApiError:
    """A malformed successful response: status 200 (or the response's status) and ``what``
    naming the shape or field that failed. A response body is never put in the error: it
    can carry a credential (the device poll's token), and an ``ApiError`` is printed and logged."""
    return ApiError(status=status, body="", detail=f"malformed response: {what}")


def _wire_row(raw: object, what: str) -> dict[str, Any]:
    """``raw`` as a JSON object, or a malformed-response :class:`ApiError` naming ``what``."""
    if not isinstance(raw, dict):
        raise _malformed(f"{what} is not an object")
    return raw


def _chat_history_entry(r: dict[str, Any]) -> ChatHistoryEntry:
    """One ``/api/v1/chat/history`` row. ``attachments``/``reactions`` may be missing or
    ``null`` (an empty list), but a present value must be a list."""
    what = "chat history row"
    drafts, skipped_drafts = parse_draft_cards(r.get("drafts"))
    return ChatHistoryEntry(
        id=str(_wire_get(r, "id", what, str, int)),
        role=_wire_get(r, "role", what, str),
        text=r.get("text") or "",
        channel=r.get("channel") or "",
        created_at=_wire_get(r, "created_at", what, str),
        attachments=list(_optional_list(r, "attachments", what)),
        reactions=list(_optional_list(r, "reactions", what)),
        trajectory_id=str(t) if (t := r.get("trajectory_id")) else None,
        client_message_id=str(c) if (c := r.get("client_message_id")) else None,
        drafts=drafts,
        skipped_drafts=skipped_drafts,
    )


def _optional_list(row: dict[str, Any], key: str, what: str) -> list[Any]:
    """``row[key]`` as a list: missing or ``null`` is empty, any other non-list is malformed."""
    if row.get(key) is None:
        return []
    return _wire_get(row, key, what, list)


def _wire_opt(row: dict[str, Any], key: str, what: str, default: Any, *types: type) -> Any:
    """``row[key]`` when present and one of ``types``; ``default`` when it is missing or
    ``null``. A value of any other type (a bool where an int is wanted, say) is a
    malformed-response :class:`ApiError` naming the field, never a ``TypeError``."""
    if row.get(key) is None:
        return default
    return _wire_get(row, key, what, *types)


def _wire_get(
    row: dict[str, Any], key: str, what: str, *types: type, nullable: bool = False
) -> Any:
    """``row[key]``, required to be present and one of ``types`` (``None`` too, when
    ``nullable``). A bool is never an int here. Anything else is a malformed-response
    :class:`ApiError` naming the field, so a command handler never sees a ``KeyError`` or a
    value of the wrong type."""
    if key not in row:
        raise _malformed(f"{what} has no {key!r}")
    value = row[key]
    if value is None and nullable:
        return None
    if types and (not isinstance(value, types) or (isinstance(value, bool) and bool not in types)):
        raise _malformed(f"{what} field {key!r} has the wrong type")
    return value


def _wire_field(raw: object, key: str, what: str, *types: type) -> Any:
    """``raw[key]`` for a response that is one object and carries the field wanted, of one of
    ``types``; any other shape is a malformed-response :class:`ApiError`."""
    return _wire_get(_wire_row(raw, what), key, what, *types)


def _wire_list(raw: object, what: str) -> list[Any]:
    """``raw`` as a JSON array, or a malformed-response :class:`ApiError` naming ``what``."""
    if not isinstance(raw, list):
        raise _malformed(f"{what} is not a list")
    return raw


def _wire_rows[T](raw: object, what: str, parse: Callable[[dict[str, Any]], T]) -> list[T]:
    """``parse`` over each element of the array ``raw``. A response that is not an array, or any
    row that fails to parse, fails the whole response: no row is ever silently left out."""
    return [parse(_wire_row(item, what)) for item in _wire_list(raw, what)]


def _fields[T](cls: type[T], row: dict[str, Any], **parsed: Any) -> T:
    """``cls`` built from the keys of ``row`` it declares. An unknown key is ignored (``/api/v1``
    is additive-only); an optional field (``X | None``) the server leaves out reads as ``None``.
    A required field that is missing or ``null`` is a malformed response, raised as an
    :class:`ApiError` naming it, so no renderer ever sees ``None`` where the type says it can't
    be. ``parsed`` overrides nested fields."""
    values: dict[str, Any] = {}
    for f in dataclasses.fields(cast("Any", cls)):
        if f.name in parsed:
            continue
        value = row.get(f.name)
        # ``from __future__ import annotations`` leaves ``f.type`` as the annotation's text.
        if value is None and "None" not in str(f.type):
            raise ApiError(
                status=200,
                body=str(row)[:200],
                detail=f"malformed response: {cls.__name__} has no {f.name!r}",
            )
        values[f.name] = value
    return cls(**{**values, **parsed})


def _research_schedule_from(row: object) -> ResearchSchedule | None:
    schedule = _nested(ResearchSchedule, row)
    if schedule is not None and isinstance(row, dict) and "delivery_topic_id" not in row:
        object.__setattr__(schedule, "delivery_topic_reported", False)
    return schedule


def _nested[T](cls: type[T], row: object) -> T | None:
    return _fields(cls, row) if isinstance(row, dict) else None


def _nested_list[T](cls: type[T], rows: object) -> list[T]:
    return [_fields(cls, r) for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _research_summary_parts(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "schedule": _research_schedule_from(row.get("schedule")),
        "last_iteration": _nested(ResearchLastIteration, row.get("last_iteration")),
        "inflight_run": _research_inflight(row.get("inflight_run")),
    }


def _research_inflight(row: object) -> ResearchInflightRun | None:
    if not isinstance(row, dict):
        return None
    return _fields(
        ResearchInflightRun, row, requested_by=_nested(ResearchPerson, row.get("requested_by"))
    )


def _research_summary(row: dict[str, Any]) -> ResearchProjectSummary:
    return _fields(ResearchProjectSummary, row, **_research_summary_parts(row))


def _research_detail(row: dict[str, Any]) -> ResearchProjectDetail:
    steering = row.get("pending_steering")
    return _fields(
        ResearchProjectDetail,
        row,
        pending_steering=_nested_list(ResearchSteeringNote, steering)
        if isinstance(steering, list)
        else None,
        **_research_summary_parts(row),
        filters=_nested_list(ResearchFilter, row.get("filters")),
        open_questions=_nested_list(ResearchQuestion, row.get("open_questions")),
        item_counts=row.get("item_counts") or {},
        owner=_nested(ResearchOwner, row.get("owner")),
    )


def _research_iteration(row: dict[str, Any]) -> ResearchIteration:
    return _fields(
        ResearchIteration, row, requested_by=_nested(ResearchPerson, row.get("requested_by"))
    )


def _research_report(row: dict[str, Any]) -> ResearchReport:
    return _fields(
        ResearchReport,
        row,
        open_questions=_nested_list(ResearchQuestion, row.get("open_questions")),
        changelog=_nested_list(ResearchChangelogEntry, row.get("changelog")),
    )


def _research_item(row: dict[str, Any]) -> ResearchItem:
    return _fields(ResearchItem, row)


def _research_item_detail(row: dict[str, Any]) -> ResearchItemDetail:
    return _fields(ResearchItemDetail, row, citations=row.get("citations") or [])


def _research_run_detail(row: dict[str, Any]) -> ResearchRunDetail:
    return _fields(
        ResearchRunDetail,
        row,
        iteration=(
            _research_iteration(row["iteration"])
            if isinstance(row.get("iteration"), dict)
            else None
        ),
        changelog=_nested_list(ResearchChangelogEntry, row.get("changelog")),
    )


def _in_flight_run_id(exc: ApiError) -> str | None:
    """The ``run_id`` a 409 body carries when the conflict is a run already in flight."""
    if exc.status != 409:
        return None
    try:
        body = _json.loads(exc.body)
    except ValueError:
        return None
    run_id = body.get("run_id") if isinstance(body, dict) else None
    if not isinstance(run_id, str):
        return None
    try:
        return str(uuid.UUID(run_id))
    except ValueError:
        return None


def _schedule_body(cron: str, timezone: str | None) -> dict[str, Any]:
    """The cron, and the zone only when one was given (else the server uses the profile's)."""
    return {"cron": cron} if timezone is None else {"cron": cron, "timezone": timezone}


def _scheduled_task_id(exc: ApiError) -> str | None:
    """The ``scheduled_task_id`` a 409 body carries when the project is already scheduled."""
    if exc.status != 409:
        return None
    try:
        body = _json.loads(exc.body)
    except ValueError:
        return None
    task_id = body.get("scheduled_task_id") if isinstance(body, dict) else None
    if not isinstance(task_id, str):
        return None
    try:
        return str(uuid.UUID(task_id))
    except ValueError:
        return None


def _research_page[T](
    body: dict[str, Any], parse: Callable[[dict[str, Any]], T]
) -> ResearchPage[T]:
    rows = body.get("items")
    rows = _wire_list(rows, "research page items")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise _malformed(f"research page item {i} is not an object")
    cursor = body.get("next_before")
    return ResearchPage(
        items=[parse(r) for r in rows],
        next_before=cursor if isinstance(cursor, str) else None,
    )


def _scheduled_message_from_dict(row: dict[str, Any]) -> ScheduledTaskMessage:
    """Parse one row of a scheduled task's thread."""
    what = "scheduled task message"
    row = _wire_row(row, what)
    return ScheduledTaskMessage(
        id=_wire_get(row, "id", what, str),
        role=_wire_get(row, "role", what, str),
        text=_wire_get(row, "text", what, str),
        channel=_wire_get(row, "channel", what, str),
        trajectory_id=row.get("trajectory_id"),
        created_at=_wire_get(row, "created_at", what, str),
        attachments=_optional_list(row, "attachments", what),
    )


def _scheduled_run_from_dict(row: dict[str, Any]) -> ScheduledTaskRunEntry:
    """Parse one run row — the runs listing and ``latest_run``."""
    what = "scheduled task run"
    row = _wire_row(row, what)
    return ScheduledTaskRunEntry(
        id=_wire_get(row, "id", what, str),
        fired_at=_wire_get(row, "fired_at", what, str),
        finished_at=row.get("finished_at"),
        status=_wire_get(row, "status", what, str),
        error=row.get("error"),
        delivered_channels=row.get("delivered_channels"),
        trajectory_id=row.get("trajectory_id"),
        reply_preview=row.get("reply_preview"),
    )


#: Printed on a 426 whose body carries no usable instruction of its own.
DEFAULT_UPGRADE_MESSAGE = (
    "This version of pepper is no longer supported. Upgrade with: uv tool upgrade vycari-pepper"
)

_MAX_UPGRADE_MESSAGE_CHARS = 300


def _sanitize_terminal_line(text: str, *, max_chars: int) -> str:
    """First non-blank line of server-supplied ``text``, safe to print.

    Server text is untrusted for terminal purposes: an escape sequence in it
    could clear the screen, move the cursor or retitle the window. This drops
    whole escape sequences and invisible format characters (bidirectional
    overrides, zero-width characters), turns every other control character
    into a space, collapses whitespace runs and caps the length. Returns
    ``""`` when nothing printable is left.
    """
    text = strip_sequences(text)
    text = CONTROL_CHAR_RE.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if line:
            return line[:max_chars].rstrip()
    return ""


def _upgrade_message(resp: httpx.Response) -> str:
    """The server's one-line upgrade instruction, or the built-in default.

    Takes the JSON ``detail`` string when there is one, else the first line of
    a plain-text body, else :data:`DEFAULT_UPGRADE_MESSAGE`. The text is
    printed straight to the terminal, so it goes through
    :func:`_sanitize_terminal_line` first. Needs a materialized body, like
    :func:`_extract_detail`.
    """
    text = _extract_detail(resp)
    if text is None:
        try:
            resp.json()
        except ValueError:
            # Not JSON at all: treat the body as the plain-text instruction.
            text = resp.text
    line = _sanitize_terminal_line(text or "", max_chars=_MAX_UPGRADE_MESSAGE_CHARS)
    return line or DEFAULT_UPGRADE_MESSAGE


def _minimum_version(resp: httpx.Response) -> str | None:
    """The 426 body's ``minimum_version`` when it is a string that parses as a version."""
    try:
        data = resp.json()
    except ValueError:
        return None
    value = data.get("minimum_version") if isinstance(data, dict) else None
    if not isinstance(value, str):
        return None
    from packaging.version import InvalidVersion, Version

    value = _sanitize_terminal_line(value, max_chars=64)
    try:
        Version(value)
    except InvalidVersion:
        return None
    return value


def _raise_for_error(resp: httpx.Response) -> NoReturn:
    """Raise for an error response (the body must already be read).

    The one place a status >= 400 becomes an exception: 426 becomes
    :class:`UpgradeRequiredError`, everything else :class:`ApiError`.
    """
    if resp.status_code == 426:
        raise UpgradeRequiredError(_upgrade_message(resp), _minimum_version(resp))
    raise ApiError(
        status=resp.status_code,
        body=resp.text,
        detail=_extract_detail(resp),
        retry_after=_retry_after(resp),
    )


def _utcnow() -> dt.datetime:
    """The current UTC time, a seam for the ``Retry-After`` tests."""
    return dt.datetime.now(dt.UTC)


def _retry_after(resp: httpx.Response) -> float | None:
    """The ``Retry-After`` header as seconds to wait, or ``None`` when absent or unreadable.

    Both forms RFC 9110 §10.2.3 allows: delta-seconds, and an HTTP date (IMF-fixdate, or the
    obsolete RFC 850 and asctime forms), which is turned into the delay until then. A date
    already past is ``0.0`` (retry now), never negative. A number that is negative or not
    finite is not delta-seconds at all, so it is ``None``, like any other unreadable value.
    """
    value = resp.headers.get("Retry-After", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        pass
    else:
        return seconds if seconds >= 0 and math.isfinite(seconds) else None
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:  # asctime carries no zone; HTTP dates are always GMT
        when = when.replace(tzinfo=dt.UTC)
    return max((when - _utcnow()).total_seconds(), 0.0)


def _extract_detail(resp: httpx.Response) -> str | None:
    """Pull ``{"detail": "..."}`` from a FastAPI-style error response.

    Returns ``None`` for non-JSON bodies, non-dict JSON payloads, and
    ``detail`` values that aren't a string (FastAPI's 422 validation
    error uses ``detail: [...]`` — a list — which we surface via
    ``body`` instead). Lets every error path build its ``ApiError``
    in one line without duplicating the extraction dance.

    The response must already have a materialized body — streaming
    responses need a ``resp.read()`` call before this for ``resp.json``
    / ``resp.text`` to be available.
    """
    try:
        payload = resp.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    detail = payload.get("detail")
    if isinstance(detail, str):
        return detail
    return None


def _filename_from_content_disposition(value: str | None) -> str | None:
    r"""Pull the ``filename="..."`` (or bare ``filename=...``) parameter
    out of a ``Content-Disposition`` header value.

    Returns ``None`` when the header is missing or has no filename
    parameter — the caller falls back to :data:`DEFAULT_TAKEOUT_FILENAME`
    in that case. Doesn't handle RFC 5987 ``filename*=`` (Pepper's server
    only ever sends plain ``filename=``, and this is a thin client, not a
    general-purpose HTTP library).

    The result is reduced to its final path segment (both ``/`` and ``\\``
    separators): the header is server-controlled, and without this a
    malicious or MITM'd ``--server`` target could point the write at
    ``../../.ssh/authorized_keys`` or an absolute path.
    """
    if not value:
        return None
    match = _re.search(r'filename="?([^";]+)"?', value)
    if not match:
        return None
    name = match.group(1).strip()
    name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if name in ("", ".", ".."):
        return None
    return name


def _takeout_archive_error_types() -> tuple[type[BaseException], ...]:
    """The exception types reading a malformed archive raises in :mod:`zipfile`.

    Every entry is a failure the archive bytes themselves cause inside the
    small ``try`` in :func:`_validate_takeout_archive`, which only opens the
    staged file we just wrote: structure errors, truncated reads, encrypted
    entries, and damaged deflate streams, plus the failures ``zipfile``
    dispatches on fields taken from the archive. An unsupported compression
    method or ZIP version raises ``NotImplementedError``, a name that is not
    valid UTF-8 raises ``UnicodeError`` (also a ``ValueError``, named here
    for the name decoding case), corrupt header offsets raise ``ValueError``
    when ``zipfile`` seeks with them, and a damaged LZMA or Zstandard stream
    raises that decompressor's own error type. The LZMA and Zstandard types
    are looked up by module name so a Python built without one of them (or
    older than ``compression.zstd``, which arrived in 3.14) still validates
    takeout archives instead of failing to import this module.
    """
    errors: list[type[BaseException]] = [
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        EOFError,
        OSError,
        RuntimeError,
        zlib.error,
        NotImplementedError,
        UnicodeError,
        ValueError,
    ]
    for module_name, error_name in (
        ("lzma", "LZMAError"),
        ("compression.zstd", "ZstdError"),
    ):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        error_type = getattr(module, error_name, None)
        if isinstance(error_type, type) and issubclass(error_type, BaseException):
            errors.append(error_type)
    return tuple(errors)


#: Malformed archive failures translated by :func:`_validate_takeout_archive`
#: into :class:`InvalidTakeoutArchiveError` (#540), so a damaged or hostile
#: 2xx body is reported like every other server failure instead of leaking
#: past the CLI's ``ApiError`` handling as a traceback.
_INVALID_TAKEOUT_ARCHIVE_ERRORS = _takeout_archive_error_types()


def _validate_takeout_archive(part_path: str, *, status: int) -> None:
    """Raise :class:`InvalidTakeoutArchiveError` unless ``part_path`` is a readable ZIP.

    Reopens the staged file by path (#534) and reads every entry in bounded
    chunks to check its CRC, so validation never buffers the whole archive
    (or a whole entry) in memory, matching the streaming download. Each
    :class:`zipfile.ZipInfo` is opened directly and streamed to EOF: going
    through :meth:`zipfile.ZipFile.testzip` would reopen duplicate names by
    filename, resolving to the last copy and never checking a corrupt
    earlier duplicate (#540). A zero-entry archive (a bare end-of-central-
    directory record) is refused too: a real takeout always carries entries,
    and an empty body fails here either way because it is not a ZIP file at
    all. ``status`` is the HTTP status the 2xx response arrived with, carried
    through so the error reports what the server actually sent. Decompressor
    and name decoding failures on malformed archives are translated the same
    way (#540, :data:`_INVALID_TAKEOUT_ARCHIVE_ERRORS`).
    """
    detail = "Downloaded takeout body is not a readable ZIP archive; no file was replaced."
    try:
        with zipfile.ZipFile(part_path) as archive:
            entries = archive.infolist()
            if not entries:
                raise InvalidTakeoutArchiveError(status, detail)
            for entry in entries:
                with archive.open(entry) as stream:
                    while stream.read(64 * 1024):
                        pass
    except InvalidTakeoutArchiveError:
        raise
    except _INVALID_TAKEOUT_ARCHIVE_ERRORS as exc:
        raise InvalidTakeoutArchiveError(status, detail) from exc


def _fsync_directory(path: str) -> None:
    """Best-effort fsync of a directory after a rename into it (#535).

    Syncing the directory entry makes the rename itself durable across a
    crash, complementing the staging file's own fsync before it. Some
    platforms refuse to open or fsync a directory (Windows does both):
    there the durability is best effort only, the download has already
    replaced the destination, and that refusal must not fail a completed
    download, so ``OSError`` and ``AttributeError`` (a platform without the
    calls at all) are suppressed here and nowhere else is affected.
    """
    with contextlib.suppress(OSError, AttributeError):
        dir_fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            with contextlib.suppress(OSError):
                os.close(dir_fd)


#: The most one SSE frame may carry, in bytes of its ``event:`` / ``data:`` / ``id:`` lines
#: (4 MiB, far above any frame the server sends). A frame past it is a broken or hostile stream,
#: not data to buffer. The chat parser raises :class:`ApiError` (status 200) instead of growing
#: without bound; the feed parser stops buffering the frame's data and hands it on as a
#: :attr:`FeedFrame.malformed` frame with no position, so the watch skips it, visibly, keeps its
#: last committed cursor and reads on rather than reconnecting into it forever; one that has not
#: ended after as much again raises, so a stream that never ends a frame cannot be read forever.
#: A frame of exactly this size is accepted.
MAX_SSE_FRAME_BYTES = 4 * 1024 * 1024

#: The most one SSE line may carry, in bytes of decoded text without its line ending (1 MiB,
#: far above any line the server sends). ``httpx``'s own line iterator holds a line until it
#: ends, so a line that never ends would be buffered for as long as the connection lives; the
#: reader below drains a longer line without keeping it and hands it to the parser as an
#: overflow, so the frame is skipped. A line that has not ended within twice
#: :data:`MAX_SSE_FRAME_BYTES` raises instead, so a line that never ends cannot be read forever.
#: A line of exactly this size is accepted.
MAX_SSE_LINE_BYTES = 1024 * 1024

#: The most fields (``event:``, ``data:``, ``id:``, ``retry:`` or an unknown field) one SSE
#: frame may carry (1000, far above any frame the server sends). The frame byte cap alone
#: still lets a hostile frame make the parser build a huge list of tiny lines; past this many
#: fields the chat parser raises, and the feed parser hands the frame on as malformed with no
#: position, so the watch warns, keeps its last committed cursor and carries on to later
#: events instead of reconnecting into the same frame forever.
MAX_SSE_FIELDS = 1000


@dataclass(frozen=True)
class _OversizedLine:
    """A line past :data:`MAX_SSE_LINE_BYTES`, drained without being retained.

    ``bytes`` is how much of the line was read before its line ending, up to twice
    :data:`MAX_SSE_FRAME_BYTES` (the point at which a line that never ends is refused). The
    feed parser counts it toward the frame so a frame of oversized lines still meets the frame
    cap.
    """

    bytes: int


#: SSE ends a line with CR, LF or CRLF. One scan per chunk keeps splitting linear.
_SSE_LINE_END = _re.compile(r"\r\n|\r|\n")


def _stream_problem(what: str, body: str = "") -> ApiError:
    """A malformed-stream failure: status 200 like any malformed successful response, with a
    bounded, payload-free diagnostic (``body`` is cut to 200 characters)."""
    return ApiError(status=200, body=body[:200], detail=f"malformed event stream: {what}")


def _bounded_lines(chunks: Iterator[str]) -> Iterator[str | _OversizedLine]:
    """Split decoded text chunks into SSE lines, bounding each line's size.

    ``httpx.Response.iter_lines`` buffers a whole line before yielding it, so a line that
    never ends grows for as long as the connection lives. This reader keeps at most
    :data:`MAX_SSE_LINE_BYTES` of the current line. A line that passes the bound is drained
    without being kept and yielded as :class:`_OversizedLine` when it ends, so the feed parser
    can skip that frame and carry on even when the line is many times the line limit but still
    fits the frame budget. One that has not ended within twice :data:`MAX_SSE_FRAME_BYTES`
    raises :class:`ApiError`, so a stream that never ends a line cannot be read forever while
    memory stays bounded.

    SSE ends a line with CR, LF or CRLF. One scan per chunk keeps splitting linear in the
    chunk size, and a CR at the end of a chunk does not start the next line when the next
    chunk opens with LF. A line of exactly the limit is accepted, and a final line with no
    line ending is yielded at end of input as before.
    """
    pending: list[str] = []
    pending_bytes = 0
    oversized = False
    discarded = 0
    skip_lf = False

    def add(text: str) -> None:
        nonlocal pending_bytes, oversized, discarded
        if not text:
            return
        size = len(text.encode("utf-8", "replace"))
        if oversized:
            discarded += size
            if discarded > 2 * MAX_SSE_FRAME_BYTES:
                raise _stream_problem(
                    f"line larger than {MAX_SSE_LINE_BYTES} bytes did not end within "
                    f"{2 * MAX_SSE_FRAME_BYTES} bytes"
                )
            return
        total = pending_bytes + size
        if total > MAX_SSE_LINE_BYTES:
            oversized = True
            discarded = total
            pending.clear()
            pending_bytes = 0
            if discarded > 2 * MAX_SSE_FRAME_BYTES:
                raise _stream_problem(
                    f"line larger than {MAX_SSE_LINE_BYTES} bytes did not end within "
                    f"{2 * MAX_SSE_FRAME_BYTES} bytes"
                )
            return
        pending.append(text)
        pending_bytes = total

    def take() -> str | _OversizedLine:
        nonlocal pending_bytes, oversized, discarded
        line: str | _OversizedLine = _OversizedLine(discarded) if oversized else "".join(pending)
        pending.clear()
        pending_bytes = 0
        oversized = False
        discarded = 0
        return line

    for chunk in chunks:
        if not chunk:
            continue
        start = 0
        if skip_lf:
            skip_lf = False
            if chunk.startswith("\n"):
                start = 1
        for match in _SSE_LINE_END.finditer(chunk, start):
            add(chunk[start : match.start()])
            yield take()
            start = match.end()
            if match.group() == "\r" and match.start() == len(chunk) - 1:
                skip_lf = True
        if start < len(chunk):
            add(chunk[start:])
    if pending or oversized:
        yield take()


def _frame_size_after(size: int, line: str) -> int:
    """``size`` plus ``line``'s bytes (and its newline); raises past :data:`MAX_SSE_FRAME_BYTES`."""
    size += len(line.encode("utf-8", "replace")) + 1
    if size > MAX_SSE_FRAME_BYTES:
        raise _stream_problem(f"frame larger than {MAX_SSE_FRAME_BYTES} bytes")
    return size


def _iter_sse_events(lines: Iterator[str | _OversizedLine]) -> Iterator[StreamEvent]:
    r"""Parse a line-iterator into :class:`StreamEvent` frames.

    SSE wire format: each frame is one or more ``event:`` / ``data:``
    / ``id:`` / ``retry:`` / ``:`` (comment) lines terminated by a
    blank line. We only care about ``event:`` (frame type) and
    ``data:`` (JSON payload). Multiple ``data:`` lines in one frame
    are joined with ``\\n`` per the spec.

    Frames with no JSON-parseable ``data:`` payload are dropped
    silently — defends against the server emitting a comment line or
    a future heartbeat frame the client doesn't understand. Frames
    with no ``event:`` line default to ``"message"`` (the SSE
    default) so a non-pepper SSE stream wouldn't crash this parser.
    A frame larger than :data:`MAX_SSE_FRAME_BYTES` raises :class:`ApiError`,
    as does a line larger than :data:`MAX_SSE_LINE_BYTES` or a frame with
    more than :data:`MAX_SSE_FIELDS` fields.
    """
    event_type: str | None = None
    data_lines: list[str] = []
    size = 0
    fields = 0
    for line in lines:
        if isinstance(line, _OversizedLine):
            raise _stream_problem(f"line larger than {MAX_SSE_LINE_BYTES} bytes")
        if not line:
            # Blank line — end of frame. Emit if we have anything to
            # emit, then reset for the next frame.
            if data_lines:
                event = _build_stream_event(event_type, data_lines)
                if event is not None:
                    yield event
            event_type = None
            data_lines = []
            size = 0
            fields = 0
            continue
        if len(line.encode("utf-8", "replace")) > MAX_SSE_LINE_BYTES:
            raise _stream_problem(f"line larger than {MAX_SSE_LINE_BYTES} bytes")
        if line.startswith(":"):
            # SSE comment line — used for keep-alives. Ignore.
            continue
        fields += 1
        if fields > MAX_SSE_FIELDS:
            raise _stream_problem(f"frame has more than {MAX_SSE_FIELDS} fields")
        size = _frame_size_after(size, line)
        field_name, _, value = line.partition(":")
        # Per spec, a single optional space after the colon is part of
        # the separator, not the value.
        value = value.removeprefix(" ")
        if field_name == "event":
            event_type = value
        elif field_name == "data":
            data_lines.append(value)
        # Other field names (id, retry) intentionally ignored — we
        # don't reconnect on disconnect and don't track event ids.

    # Flush a trailing frame that wasn't terminated with a blank line
    # (the server's last write before EOF). Real SSE always sends the
    # blank but httpx's iter_lines may not.
    if data_lines:
        event = _build_stream_event(event_type, data_lines)
        if event is not None:
            yield event


#: Frame kinds that carry no resume position of their own, so a malformed ``id:`` on one is
#: ignored rather than reported as a skipped frame: the server closes after an ``error``, and
#: a ``scope`` frame is not an event.
_ID_OPTIONAL_KINDS = frozenset({"error", "scope"})


def _iter_feed_frames(lines: Iterator[str | _OversizedLine]) -> Iterator[FeedFrame]:
    r"""Parse a line-iterator into :class:`FeedFrame`s.

    Unlike :func:`_iter_sse_events` this keeps the ``id:`` field, because the
    feed's id *is* the resume cursor, and it never drops a positioned frame quietly: a later
    valid frame would move the caller's cursor past the lost one unseen. A frame it cannot
    read is handed on with :attr:`FeedFrame.malformed` set instead (and an empty payload): one
    whose ``data:`` is not a JSON object (and that carries an ``id:``, or is a ``cursor``
    frame), whose ``id:`` is present but not a decimal integer (except on an ``error`` or
    ``scope`` frame), that has a position but no data, or that is larger than
    :data:`MAX_SSE_FRAME_BYTES` (one that runs on for as much again without ending raises
    :class:`ApiError`, status 200, so a stream that never ends a frame cannot be read forever
    with nothing yielded). A line larger than :data:`MAX_SSE_LINE_BYTES`, a frame with more
    than :data:`MAX_SSE_FIELDS` fields, or a frame past :data:`MAX_SSE_FRAME_BYTES` is drained
    without keeping its payload and handed on as malformed with no position, so the caller
    warns, keeps its last committed cursor and reads on; a line or frame that has not ended
    within twice :data:`MAX_SSE_FRAME_BYTES` raises :class:`ApiError`. A frame that was read
    but could not be delivered keeps its ``id`` in the malformed frame, so the caller moves
    past it; the overflows do not, because the frame was not kept and committing its id would
    skip an event the caller never saw.
    An unknown ``event:`` kind or ``retry:`` / unknown field is not malformed and
    passes through; an absent ``id:`` is fine too (control frames carry none, and
    callers skip an event they cannot checkpoint). An unreadable ``scope`` frame (no event, no
    position) reaches the caller with an empty payload, which fails scope confirmation. A
    comment line (``: ping``) becomes a ``"comment"`` frame.
    """
    event_type: str | None = None
    event_id: int | None = None
    bad_id = False
    oversize = False
    bad_line = False
    too_many_fields = False
    data_lines: list[str] = []

    def skipped(kind: str, problem: str) -> FeedFrame:
        return FeedFrame(kind=kind, id=event_id, payload={}, malformed=problem)

    def build() -> FeedFrame | None:
        kind = event_type or "message"
        positioned = event_id is not None or kind == "cursor"

        def unpositioned(problem: str) -> FeedFrame:
            """An unreadable frame whose payload was not kept, so it has no position to
            commit. A scope frame reaches the caller empty, which fails scope confirmation."""
            if kind == "scope":
                return FeedFrame(kind=kind, id=None, payload={})
            return FeedFrame(kind=kind, id=None, payload={}, malformed=problem)

        if bad_line:
            return unpositioned(f"line larger than {MAX_SSE_LINE_BYTES} bytes")
        if too_many_fields:
            return unpositioned(f"frame has more than {MAX_SSE_FIELDS} fields")
        if oversize:
            return unpositioned(f"frame larger than {MAX_SSE_FRAME_BYTES} bytes")
        if not data_lines:
            if positioned or (bad_id and kind not in _ID_OPTIONAL_KINDS):
                # A position with no body: dropping it quietly would let the next frame move
                # the caller's cursor past an event it never saw.
                return skipped(kind, "frame has a position but no data")
            # No position (a bare ``event:``, ``retry:`` or ``id:`` reset): nothing to deliver.
            return None
        try:
            payload = _json.loads("\n".join(data_lines))
        except _json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict):
            if kind == "scope":
                # A scope frame carries no event and no position, so an unreadable one loses
                # nothing: it reaches the caller empty, and the scope it fails to confirm
                # stops the watch (fail closed) instead of retrying a stream that repeats it.
                return FeedFrame(kind=kind, id=None, payload={})
            if not positioned and not bad_id:
                # No ``id:`` and not a position: nothing a caller could checkpoint past, so a
                # frame of a kind this client does not know with an unreadable body is ignored,
                # as an unknown kind always has been.
                return None
            return skipped(kind, "frame data is not a valid JSON object")
        if bad_id and kind not in _ID_OPTIONAL_KINDS:
            return skipped(kind, "frame has a malformed id")
        return FeedFrame(kind=kind, id=event_id, payload=payload)

    size = 0
    fields = 0

    def skip_overlong(line_bytes: int) -> None:
        """Count an over-limit line toward the frame without keeping it.

        The frame is handed on as malformed with no position, so the caller warns, keeps its
        last committed cursor and reads on. A frame that runs on past twice the frame cap
        without ending still ends the connection, so it cannot be read forever.
        """
        nonlocal bad_line, data_lines, size, oversize, fields
        bad_line = True
        data_lines = []
        fields += 1
        size += line_bytes + 1
        if size > 2 * MAX_SSE_FRAME_BYTES:
            raise _stream_problem(
                f"frame larger than {MAX_SSE_FRAME_BYTES} bytes did not end within "
                f"{MAX_SSE_FRAME_BYTES} more"
            )
        if size > MAX_SSE_FRAME_BYTES and not oversize:
            oversize = True
            data_lines = []

    for raw in lines:
        if isinstance(raw, _OversizedLine):
            skip_overlong(raw.bytes)
            continue
        line = raw
        line_bytes = len(line.encode("utf-8", "replace"))
        if line_bytes > MAX_SSE_LINE_BYTES:
            skip_overlong(line_bytes)
            continue
        if not line:
            frame = build()
            if frame is not None:
                yield frame
            (
                event_type,
                event_id,
                bad_id,
                oversize,
                bad_line,
                too_many_fields,
                data_lines,
                size,
                fields,
            ) = (None, None, False, False, False, False, [], 0, 0)
            continue
        if line.startswith(":"):
            # ``: connected`` / ``: ping``: proof the connection is alive. The
            # text is kept so a caller can tell an accepted connection from one
            # that has stayed healthy long enough to send a heartbeat.
            yield FeedFrame(kind="comment", id=None, payload={"comment": line[1:].strip()})
            continue
        fields += 1
        if fields > MAX_SSE_FIELDS:
            # Stop buffering, but keep reading the frame's ``event:`` and ``id:`` so its
            # kind is known. The frame is handed on without its id, so the cursor stays put.
            too_many_fields = True
            data_lines = []
        size += line_bytes + 1
        if size > 2 * MAX_SSE_FRAME_BYTES:
            # Drained as far again past the limit and still no end of frame: a stream that
            # never sends its blank line would otherwise be read forever, yielding nothing, so
            # no caller could stop it or notice. End the connection; the caller retries.
            raise _stream_problem(
                f"frame larger than {MAX_SSE_FRAME_BYTES} bytes did not end within "
                f"{MAX_SSE_FRAME_BYTES} more"
            )
        if size > MAX_SSE_FRAME_BYTES and not oversize:
            # Stop buffering, but keep reading the frame's ``event:`` and ``id:`` so the
            # frame's kind is known when it is handed on. It carries no position, so the
            # cursor stays put until a later valid event moves it.
            oversize = True
            data_lines = []
        field_name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field_name == "event":
            event_type = value
        elif field_name == "data":
            if not oversize and not too_many_fields and not bad_line:
                data_lines.append(value)
        elif field_name == "id":
            # An empty ``id:`` resets the id (SSE spec): no position, not a malformed one.
            valid = value.isascii() and value.isdecimal()
            event_id = int(value) if valid else None
            bad_id = bool(value) and not valid
    frame = build()
    if frame is not None:
        yield frame


def _build_stream_event(event_type: str | None, data_lines: list[str]) -> StreamEvent | None:
    """Build a :class:`StreamEvent` from the accumulated SSE fields,
    or return ``None`` if the payload isn't parseable JSON.

    Returning ``None`` (rather than raising) keeps a single malformed
    frame from killing the whole stream — the next valid frame still
    lands. Operationally we'd much rather drop one bad event than
    burn the user's whole REPL turn.
    """
    raw = "\n".join(data_lines)
    try:
        payload = _json.loads(raw)
    except _json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return StreamEvent(kind=event_type or "message", payload=payload)
