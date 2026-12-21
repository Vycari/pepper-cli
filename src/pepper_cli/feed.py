"""``pepper feed``: the server's ranked stream, mapped to rows for display.

The server ranks, folds and decides (``data.feed`` of the Following app's document, best first);
the CLI fetches and renders. Nothing in this module scores, orders, folds or reads a time back
from a label. It only picks the server's list out of the document, tidies each entry's shape,
and filters it by a plain field for ``--group``.
"""

from __future__ import annotations

import os
import sys
import webbrowser
from datetime import UTC, datetime, tzinfo
from typing import Any
from urllib.parse import urlparse

from pepper_cli.numbered_view import NumberedView

VIEW = NumberedView("feed-view.json", "feed item", "pepper feed list")

#: Shown by ``pepper feed list`` when the document has no ``feed`` key (a server that predates
#: pepper#4852). The CLI never falls back to ranking by itself.
NOT_RANKED_NOTE = "this Pepper server doesn't rank the feed yet (needs pepper#4852)"


#: Keys a newer server adds to a Sports entry (``league`` ... ``broadcast``) or a podcast entry
#: (``episode_id``). Copied when present and non-empty, so an older server's rows are unchanged.
EXTRA_KEYS = (
    "league",
    "records",
    "headline",
    "note",
    "status",
    "venue",
    "broadcast",
    "episode_id",
)


def server_feed(data: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The server's ranked entries, in the server's order; ``None`` when it sends none at all."""
    raw = data.get("feed")
    if not isinstance(raw, list):
        return None
    return [row(e) for e in raw if isinstance(e, dict)]


def _base_row(entry: dict[str, Any]) -> dict[str, Any]:
    """One entry with every display key present, without looking at its ``more`` list.

    The boolean flags accept an actual ``True`` only: a string such as ``"false"``, a
    number, ``None`` or a missing key all read as ``False`` rather than being coerced.
    """
    return {
        "source": entry.get("source"),
        "ref": entry.get("ref") or "",
        "group": entry.get("group") or "Other",
        "kind": entry.get("kind"),
        "title": str(entry.get("title") or "").strip(),
        "url": entry.get("url") or None,
        "when_label": entry.get("when_label") or "",
        "published_at": entry.get("published_at") or None,
        "starts_at": entry.get("starts_at") or None,
        "summary": entry.get("summary") or None,
        "new": entry.get("new") is True,
        "upcoming": entry.get("upcoming") is True,
        "live": entry.get("live") is True,
        "fold": entry.get("fold") or None,
        "more": [],
    } | {k: entry[k] for k in EXTRA_KEYS if entry.get(k)}


def row(entry: dict[str, Any]) -> dict[str, Any]:
    """One server entry with every display key present and its one level of ``more``
    entries tidied the same way. Values are the server's, untouched.

    Only the supported shape is normalized: a child's own ``more`` is never traversed
    (children always get ``more=[]`` and ``fold=None``), so deep or cyclic ``more``
    payloads cannot exhaust the recursion limit. A non-dict entry reads as empty, and a
    non-list ``more`` (or non-dict children in it) yields no children.
    """
    if not isinstance(entry, dict):
        entry = {}
    out = _base_row(entry)
    more = entry.get("more")
    if isinstance(more, list):
        out["more"] = [_base_row(m) | {"fold": None} for m in more if isinstance(m, dict)]
    return out


def only_group(entries: list[dict[str, Any]], group: str | None) -> list[dict[str, Any]]:
    """``--group``: a plain filter on the entries' ``group`` field."""
    return [e for e in entries if e["group"] == group] if group else entries


def identity(entry: dict[str, Any]) -> dict[str, Any]:
    """What ``pepper feed list`` remembers about a numbered row: enough to name it again."""
    return {
        "id": f"{entry['ref']}\n{entry['url'] or ''}\n{entry['title']}",
        "ref": entry["ref"],
        "url": entry["url"],
        "title": entry["title"],
    }


def find(entries: list[dict[str, Any]], remembered: dict[str, Any]) -> dict[str, Any] | None:
    """The entry (top-level or under a ``more``) with a remembered row's ref, url and title."""
    for e in entries:
        for cand in (e, *e["more"]):
            if (cand["ref"], cand["url"], cand["title"]) == (
                remembered.get("ref"),
                remembered.get("url"),
                remembered.get("title"),
            ):
                return cand
    return None


def exact_time(entry: dict[str, Any], zone: tzinfo | None) -> datetime | None:
    """The entry's own exact time (``starts_at`` for an event, else ``published_at``) in
    ``zone``, the account's timezone; ``None`` when the server sent neither or it is unreadable.
    This only displays a timestamp the server gave; it never orders anything.

    A timestamp with no offset is treated as UTC at this API boundary, then converted to
    ``zone``. It is never interpreted in the host machine's local timezone, so the same
    entry displays the same time on every machine. Offset-aware timestamps are unchanged.
    """
    stamp = entry.get("starts_at") or entry.get("published_at")
    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(str(stamp))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.astimezone(zone)
    except ValueError:
        return None


def _is_safe_web_url(url: str) -> bool:
    """True only for an absolute ``http`` or ``https`` URL with a hostname and no userinfo,
    and no whitespace or control characters anywhere in it."""
    if not isinstance(url, str) or not url:
        return False
    if any(c.isspace() or ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in url):
        return False
    try:
        parts = urlparse(url)
        host = parts.hostname
        _ = parts.port  # raises ValueError on a malformed or out-of-range port
        has_userinfo = parts.username is not None or parts.password is not None
    except ValueError:  # malformed bracketed host, for example
        return False
    return parts.scheme.lower() in ("http", "https") and bool(host) and not has_userinfo


def open_browser(url: str) -> bool:
    """Open ``url`` in the default browser; False when none could be.

    Only absolute ``http`` or ``https`` URLs with a hostname, no userinfo and no
    whitespace or control characters are opened. Validation runs first, so an unsupported
    scheme or a malformed link is refused with ``False`` before anything is launched,
    even when ``BROWSER`` is set.

    Nothing is launched in an SSH session (``SSH_CONNECTION`` or ``SSH_TTY`` set), nor on
    Linux and the BSDs with no ``DISPLAY`` or ``WAYLAND_DISPLAY``: there ``webbrowser`` can
    fall back to a text browser such as lynx and take over the terminal, which ``ssh -X``
    (``DISPLAY`` set, no graphical opener on the host) does not prevent. An explicit
    ``BROWSER`` is the user's own choice and is honoured after validation (an editor's
    remote session sets it to a helper that opens the link on the local machine), bypassing
    the SSH and no-display guards. Everywhere else ``webbrowser.open`` decides.
    """
    if not _is_safe_web_url(url):
        return False
    env = os.environ
    if not env.get("BROWSER"):
        if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
            return False
        no_display = not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
        if no_display and sys.platform.startswith(("linux", "freebsd", "openbsd", "netbsd")):
            return False
    try:
        return bool(webbrowser.open(url))
    except webbrowser.Error:
        return False
