"""Pure logic of the terminal UI: ordering, the unread cache, cursors, cadence, backoff.

Nothing here imports Textual or touches the network, so it is unit-testable on its own and
carries most of the package's coverage (``planning/terminal-ui.md`` §11). The rules are ported
from the web client: ``groups_read_marks.js`` (read marks; unread itself is the server's),
``group_room.js`` (the poll cursor, pepper#4829) and ``group_poll_cadence.js`` (cadence).

Every timestamp comparison goes through :func:`parse_ts`. The server spells the same instant
as ``...Z`` in one route and ``...+00:00`` in another, so comparing the strings would
disagree with comparing the moments.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urljoin, urlsplit

from pepper_cli.api_client import TodoEntry
from pepper_cli.due import parse_due
from pepper_cli.room_create import MAX_ROOM_CONTACTS, ROOM_CREATE_BLANK_PERSON

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from pepper_cli.api_client import (
        ArtifactDetail,
        ArtifactListItem,
        ChatHistoryEntry,
        GroupMessage,
        GroupRosterMember,
        GroupSummary,
        GroupTopicSummary,
        GroupUnreadRow,
        RoomTodos,
    )

#: How far behind the newest ``created_at`` a topic poll asks (§6.2, pepper#4829). A row that
#: committed late but carries an earlier timestamp than one already seen still lands.
LOOKBACK = timedelta(seconds=10)
#: The topic poll re-reads the recent window on every Nth tick, to catch edits, deletes and
#: any row the lookback missed.
RECONCILE_EVERY = 5
#: Topics shown under the open room before "Show more" (§15 F).
TOPIC_LIMIT = 5
#: Seconds since the last keypress for the three cadence tiers, and the interval of each.
ACTIVE_WINDOW = 60.0
COOLING_WINDOW = 120.0
ACTIVE_INTERVAL = 3.0
COOLING_INTERVAL = 10.0
IDLE_INTERVAL = 15.0
#: Rail (sidebar) and Pepper DM history poll interval.
RAIL_INTERVAL = 15.0
#: The same polls while the person event stream is healthy: a safety net, not the source. The
#: stream says when to fetch (a message, a read on another device), so these only cover a
#: frame the stream dropped.
RAIL_INTERVAL_LIVE = 120.0
TOPIC_INTERVAL_LIVE = 60.0
DM_INTERVAL = 15.0
#: An open Todos or Notes pane re-reads this often: the person stream carries no todo or note
#: frames (``planning/tui-room-todos-notes.md`` §6.6).
PANE_INTERVAL = 30.0
#: Seconds to wait after the Nth consecutive failure: 3, 6, 12, then 30 and no more.
BACKOFF_STEPS = (3.0, 6.0, 12.0, 30.0)
#: After a DM stream drops, how long history is re-read for the reply before giving up (§6.5).
#: Also how long an answered turn waits for its rows to show before it is retired (a turn
#: that straddles midnight never shows its user row in today's history).
DM_RECONCILE_WINDOW = 120.0
#: History cadence while waiting for a dropped turn's reply.
DM_RECONCILE_INTERVAL = 3.0
#: A room whose newest topic activity is older than this folds under "Show inactive (N)".
#: The server's own rail default (``groups_rail_inactive_after_days``); the client computes
#: it from ``topics[].last_activity_at`` rather than reading the server's ``inactive`` flag.
INACTIVE_AFTER = timedelta(days=7)
#: The reaction picker: key ``1``..``6`` picks the matching emoji.
EMOJI_CHOICES = ("👍", "❤️", "😂", "🎉", "😮", "🙏")
#: Messages asked for in a "load older" page (the server caps it at 100).
OLDER_PAGE = 50
#: Longest quote snippet shown above the composer and on a pending row (local, from the
#: quoted message's own body; never the server's ``quote_excerpt``).
QUOTE_SNIPPET_CHARS = 80

_EPOCH = datetime.min.replace(tzinfo=UTC)


def parse_ts(value: str | None) -> datetime | None:
    """An ISO-8601 instant as an aware datetime, or ``None`` if it is absent or unparseable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _ts_or_epoch(value: str | None) -> datetime:
    return parse_ts(value) or _EPOCH


# ---------------------------------------------------------------------------
# Conversations


@dataclass(frozen=True)
class Conversation:
    """What the right-hand pane shows: the Pepper DM (both ids ``None``) or one room topic."""

    room_id: str | None = None
    topic_id: str | None = None

    @property
    def is_pepper(self) -> bool:
        return self.room_id is None


PEPPER = Conversation()


def sidebar_key(conv: Conversation) -> str:
    """The sidebar row that marks ``conv`` as open: the DM, its topic, or (a room opened with
    no topic, for its app pane) the room's own row."""
    if conv.is_pepper:
        return "pepper"
    if conv.topic_id is None:
        return f"room:{conv.room_id}"
    return f"topic:{conv.topic_id}"


def room_action_target(
    *,
    groups_enabled: bool,
    fatal: bool,
    current: Conversation,
    pane: AppPaneState | None,
    highlighted_row: SidebarRow | None,
    sidebar_focused: bool,
    sidebar_visible: bool = True,
) -> str | None:
    """Room id targeted by ``room_info`` (``i``) and ``room_apps`` (``a``), or ``None``."""
    if not groups_enabled or fatal or (pane is not None and pane.owner is None):
        return None
    cursor_room = (
        highlighted_row.room_id
        if sidebar_focused and sidebar_visible and highlighted_row is not None
        else None
    )
    return cursor_room or current.room_id


# ---------------------------------------------------------------------------
# Read marks and unread


@dataclass
class ReadMarks:
    """The session's cache of the server's read state (§6.3, read-state-sync §6).

    The server decides what is unread (its floor, your own messages, tombstones, a carried
    topic's reach) and answers it as ``unread`` rows; this holds the latest answer per topic
    and the read cursors that came with it. The one thing the client adds is that a cursor can
    only ever clear: a mark that moved after the server counted, and is at or after the topic's
    newest activity, leaves nothing in it unread under any rule, so :meth:`settle` drops the
    cached row until the server's next answer.
    Nothing here ever *raises* a count, and a topic the server has no row for is not unread.
    Mark merges are "take the max", so a late answer cannot walk a mark backwards.
    """

    marks: dict[str, datetime] = field(default_factory=dict)
    #: ``topic_id -> the server's unread row`` (zero-count rows are kept: they say "read").
    unread: dict[str, GroupUnreadRow] = field(default_factory=dict)
    #: ``topic_id -> the cursor the server counted that row from`` (``None``: it had none).
    counted_from: dict[str, datetime | None] = field(default_factory=dict)
    #: The server's deduped total from the last unread answer. Any count shown is this, never a
    #: sum of ``unread``: a message listed under a superseded room and its successor is one.
    unread_total: int | None = None

    def merge(self, topic_id: str, at: datetime | None) -> bool:
        """Raise the mark for ``topic_id`` to ``at`` if that is newer. True when it moved."""
        if at is None:
            return False
        current = self.marks.get(topic_id)
        if current is not None and current >= at:
            return False
        self.marks[topic_id] = at
        return True

    def merge_server(self, server_marks: Mapping[str, str]) -> None:
        for topic_id, raw in server_marks.items():
            self.merge(topic_id, parse_ts(raw))

    def merge_unread(
        self,
        rows: Iterable[GroupUnreadRow],
        marks: Mapping[str, str],
        *,
        total: int | None = None,
        snapshot: bool = False,
    ) -> None:
        """Take the server's unread rows (and the cursors answered with them).

        With ``snapshot`` the rows are the server's whole answer, so a topic it no longer lists
        loses its cached row (otherwise rows only accumulate and a topic the server dropped
        stays as it was last counted). Leave it off for a partial or absent answer.

        Every row is kept, even one counted from a cursor older than one held here (an answer
        that crossed a read on this device or another): it may count a message newer than that
        read, and dropping it would hide the message until the room moved again. Each row
        remembers the cursor it was counted from, and :meth:`settle` applies only a cursor that
        moved after it.
        """
        self.merge_server(marks)
        rows = list(rows)
        if snapshot:
            listed = {row.topic_id for row in rows}
            for topic_id in self.unread.keys() - listed:
                del self.unread[topic_id]
                self.counted_from.pop(topic_id, None)
        for row in rows:
            self.unread[row.topic_id] = row
            self.counted_from[row.topic_id] = parse_ts(marks.get(row.topic_id))
        if total is not None or snapshot:
            self.unread_total = total  # a snapshot without a total leaves none, not a stale one

    def merge_advanced(self, payload: object) -> str | None:
        """Fold a ``read_state.advanced`` event payload (``{topic_id, group_id, last_read_at}``)
        into the marks. Forward only, and at the server's own precision: ``last_read_at`` is a
        stored ``created_at`` with microseconds, and ``datetime`` compares at microseconds, so a
        mark one microsecond behind the message it names still leaves that message unread.

        Returns the topic id when the mark moved (the sidebar should repaint), else ``None``;
        a malformed payload is ignored.
        """
        if not isinstance(payload, dict):
            return None
        topic_id, raw = payload.get("topic_id"), payload.get("last_read_at")
        if not isinstance(topic_id, str) or not isinstance(raw, str):
            return None
        return topic_id if self.merge(topic_id, parse_ts(raw)) else None

    def settle(self, rooms: Iterable[GroupSummary]) -> bool:
        """Clear the cached row of every topic whose mark has passed its newest activity.

        Only a mark newer than the cursor the row was counted from can clear it: ``rooms`` is
        read before the rows (the rail asks ``/groups``, then the unread route), so its activity can
        be older than the answer, and a cursor the server already counted from says nothing
        the row does not. True when a row was cleared. A mark short of the activity (a partial
        read) clears nothing: the count is the server's, and the caller asks it again.
        """
        cleared = False
        for room in rooms:
            for topic in room.topics:
                row = self.unread.get(topic.topic_id)
                if row is None or (row.unread_count == 0 and not row.has_unread_mention):
                    continue
                mark, activity = self.marks.get(topic.topic_id), parse_ts(topic.last_activity_at)
                if mark is None or activity is None or mark < activity:
                    continue
                since = self.counted_from.get(topic.topic_id)
                if since is None or mark > since:
                    self.unread[topic.topic_id] = replace(
                        row, unread_count=0, has_unread_mention=False
                    )
                    cleared = True
        return cleared

    def is_unread(self, topic: GroupTopicSummary) -> bool:
        """The server says this topic has unread messages. Archived topics are not shown as
        unread (the server counts them; the rail hides them)."""
        row = self.unread.get(topic.topic_id)
        return bool(row and row.unread_count > 0 and not topic.archived_at)

    def is_mentioned(self, topic: GroupTopicSummary) -> bool:
        """The server says an unread message in this topic mentions you."""
        row = self.unread.get(topic.topic_id)
        return bool(row and row.has_unread_mention and self.is_unread(topic))

    def room_unread(self, room: GroupSummary) -> bool:
        return any(self.is_unread(t) for t in room.topics)

    def room_mentioned(self, room: GroupSummary) -> bool:
        return any(self.is_mentioned(t) for t in room.topics)

    def mentioned_topics(self, rooms: Iterable[GroupSummary]) -> set[str]:
        """Ids of the topics shown as mentioned (for spotting a new one; archived ones are not)."""
        return {t.topic_id for room in rooms for t in room.topics if self.is_mentioned(t)}


def topics_by_recency(room: GroupSummary) -> list[GroupTopicSummary]:
    """Non-archived topics, most recent activity first (the server's order, made explicit)."""
    live = [t for t in room.topics if not t.archived_at]
    return sorted(live, key=lambda t: _ts_or_epoch(t.last_activity_at), reverse=True)


# ---------------------------------------------------------------------------
# Sidebar model


def new_room_state(
    *, groups_loaded: bool, groups_enabled: bool, groups_degraded: bool, fatal: bool
) -> Literal["enabled", "disabled", "hidden"]:
    """Visibility and enabled state of the ``+ New room`` row and ``N`` binding."""
    if not groups_loaded or not groups_enabled or fatal:
        return "hidden"
    if groups_degraded:
        return "disabled"
    return "enabled"


def parse_contacts_csv(raw: str) -> tuple[list[str], str | None]:
    """Parse comma-separated contact entries for the new-room modal.

    An empty or whitespace-only field yields ``([], None)``. Any blank segment between
    commas (including trailing ``"Ada, "`` or interior ``"Ada, , Bob"``) is refused to
    match ``pepper rooms create``. More than :data:`MAX_ROOM_CONTACTS` entries are refused.
    Exact trimmed tokens are deduplicated preserving order.
    """
    if not raw.strip():
        return [], None
    parts = [part.strip() for part in raw.split(",")]
    if any(not part for part in parts):
        return [], ROOM_CREATE_BLANK_PERSON
    if len(parts) > MAX_ROOM_CONTACTS:
        return [], f"Too many contacts (max {MAX_ROOM_CONTACTS})."
    return list(dict.fromkeys(parts)), None


@dataclass(frozen=True)
class SidebarRow:
    """One line of the Messages tree. ``key`` is stable across rebuilds."""

    key: str
    #: "pepper" | "room" | "topic" | "more" | "archived" | "newtopic" | "inactive" | "other" |
    #: "app" (a room's open app) | "own_app" (your own Todos or Notes) | "rule" (under them) |
    #: "spacer" (blank gap around the new-room button) | "newroom" (create a room)
    kind: str
    label: str
    depth: int
    #: ``todo`` or ``notes`` on an ``own_app`` row.
    slug: str | None = None
    room_id: str | None = None
    topic_id: str | None = None
    color: str | None = None
    unread: bool = False
    #: Unread, and something in it mentions you (shown as ``@`` in place of the dot).
    mention: bool = False
    expandable: bool = False
    expanded: bool = False
    hidden_count: int = 0
    disabled: bool = False

    @property
    def conversation(self) -> Conversation | None:
        if self.kind == "pepper":
            return PEPPER
        if self.kind == "topic":
            return Conversation(self.room_id, self.topic_id)
        return None


def room_recency(room: GroupSummary) -> datetime | None:
    """The newest live-topic activity of a room, or ``None`` when it has none to go by."""
    stamps = [parse_ts(t.last_activity_at) for t in room.topics if not t.archived_at]
    return max((s for s in stamps if s is not None), default=None)


def room_inactive(room: GroupSummary, *, now: datetime) -> bool:
    """Whether a room has been quiet longer than :data:`INACTIVE_AFTER`.

    A room with no dated topic is not called inactive: the server also falls back to the
    room's creation time, which ``/api/v1/groups`` does not send, so this errs toward showing.
    """
    recency = room_recency(room)
    return recency is not None and now - recency > INACTIVE_AFTER


def archived_topics(
    room: GroupSummary, fetched: Sequence[GroupTopicSummary] = ()
) -> list[GroupTopicSummary]:
    """A room's archived topics, newest first: those the rooms list carries plus ``fetched``
    (the full topic rail, read when the room is opened), deduped by id."""
    found = {t.topic_id: t for t in room.topics if t.archived_at}
    found.update({t.topic_id: t for t in fetched if t.archived_at})
    return sorted(found.values(), key=lambda t: _ts_or_epoch(t.last_activity_at), reverse=True)


@dataclass(frozen=True)
class SidebarFolds:
    """What the user has unfolded: archived topics per room, the inactive rooms, and the
    sealed email/text threads under "Other conversations"."""

    archived: AbstractSet[str] = frozenset()
    inactive: bool = False
    #: The Other conversations fold: ``None`` until the user toggles it (then it follows
    #: the open room), ``True``/``False`` once they have chosen for themselves.
    other: bool | None = None
    #: Archived topics read from the topic rail, per room (the rooms list may omit them).
    fetched: Mapping[str, Sequence[GroupTopicSummary]] = field(default_factory=dict)


def _sidebar_room_order(rooms: list[GroupSummary]) -> list[GroupSummary]:
    """Rooms in sidebar order: regular rooms first, sealed threads last."""
    return [r for r in rooms if r.kind != "sealed"] + [r for r in rooms if r.kind == "sealed"]


def build_sidebar(
    rooms: list[GroupSummary],
    marks: ReadMarks,
    *,
    current: Conversation,
    manual: dict[str, bool],
    show_all: set[str],
    pepper_dot: bool,
    folds: SidebarFolds | None = None,
    now: datetime | None = None,
    pane: AppPaneState | None = None,
    new_room: Literal["enabled", "disabled", "hidden"] = "hidden",
) -> list[SidebarRow]:
    """The Messages tree as flat rows: your own Todos and Notes, a rule, Pepper, then regular
    rooms in server (recency) order, then sealed threads under Other conversations.

    The two top-level app rows are always there (they need no rooms) and carry no unread dot.

    A room is expanded when the user said so by hand (``manual``), else when it is the open
    room. An expanded room lists its 5 most recent topics plus a "Show more (N)" row (the
    open topic stays visible even past the fifth), then "Show archived (N)" and "+ New topic".
    With ``now`` given, rooms quiet for over a week fold behind "Show inactive (N)" at the end
    (never the open room, nor one with something unread); without it nothing folds. Sealed
    email/text threads never sit with the regular rooms: they fold into one "Other
    conversations (N)" entry below them (the section follows the open room until the user
    folds it themselves; the open sealed room stays visible either way), and the inactive
    fold counts only regular rooms.
    """
    folds = folds or SidebarFolds()
    rows = [own_app_row(slug) for slug in APP_TITLES]
    if new_room != "hidden":
        rows.append(SidebarRow(key="gap:newroom:top", kind="spacer", label="", depth=0))
        rows.append(SidebarRow(key="spacer:newroom:top", kind="spacer", label="", depth=0))
        rows.append(
            SidebarRow(
                key="newroom",
                kind="newroom",
                label="+ New room",
                depth=0,
                disabled=new_room == "disabled",
                unread=False,
                mention=False,
            )
        )
        rows.append(SidebarRow(key="spacer:newroom:bottom", kind="spacer", label="", depth=0))
        rows.append(SidebarRow(key="gap:newroom:bottom", kind="spacer", label="", depth=0))
    else:
        rows.append(SidebarRow(key="rule", kind="rule", label=RULE, depth=0))
    rows.append(SidebarRow(key="pepper", kind="pepper", label="Pepper", depth=0, unread=pepper_dot))
    ordered = _sidebar_room_order(rooms)
    regular = [r for r in ordered if r.kind != "sealed"]
    sealed = [r for r in ordered if r.kind == "sealed"]

    def room_rows(room: GroupSummary) -> list[SidebarRow]:
        expanded = manual.get(room.group_id, room.group_id == current.room_id)
        out = [
            SidebarRow(
                key=f"room:{room.group_id}",
                kind="room",
                label=room.display_name,
                depth=0,
                room_id=room.group_id,
                color=room.color,
                unread=marks.room_unread(room),
                mention=marks.room_mentioned(room),
                expandable=True,
                expanded=expanded,
            )
        ]
        if expanded:
            out.extend(
                _room_children(
                    room,
                    marks,
                    current=current,
                    folds=folds,
                    show_all=room.group_id in show_all,
                    pane=pane if pane is not None and pane.owner == room.group_id else None,
                )
            )
        return out

    folded: set[str] = set()
    if now is not None:
        folded = {
            r.group_id
            for r in regular
            if room_inactive(r, now=now)
            and r.group_id != current.room_id
            and not marks.room_unread(r)
        }
    for room in regular:
        if room.group_id in folded and not folds.inactive:
            continue
        rows.extend(room_rows(room))
    if folded:
        verb = "Hide" if folds.inactive else "Show"
        rows.append(
            SidebarRow(
                key="inactive",
                kind="inactive",
                label=f"{verb} inactive ({len(folded)})",
                depth=0,
                expanded=folds.inactive,
                hidden_count=len(folded),
            )
        )
    if sealed:
        # An explicit toggle wins over following the open room: the app negates the
        # displayed expanded state, so storing that choice here makes the next Enter
        # visibly fold or unfold. The open sealed room itself stays visible either way.
        other_open = (
            folds.other
            if folds.other is not None
            else current.room_id in {r.group_id for r in sealed}
        )
        verb = "Hide" if other_open else "Show"
        rows.append(
            SidebarRow(
                key="other",
                kind="other",
                label=f"{verb} other conversations ({len(sealed)})",
                depth=0,
                expanded=other_open,
                hidden_count=len(sealed),
                unread=any(marks.room_unread(r) for r in sealed),
                mention=any(marks.room_mentioned(r) for r in sealed),
            )
        )
        visible = sealed if other_open else [r for r in sealed if r.group_id == current.room_id]
        for room in visible:
            rows.extend(room_rows(room))
    return rows


def _room_children(
    room: GroupSummary,
    marks: ReadMarks,
    *,
    current: Conversation,
    folds: SidebarFolds,
    show_all: bool,
    pane: AppPaneState | None = None,
) -> list[SidebarRow]:
    open_topic_id = current.topic_id
    topics = topics_by_recency(room)
    shown = topics if show_all else topics[:TOPIC_LIMIT]
    if open_topic_id and current.room_id == room.group_id and shown != topics:
        extra = next((t for t in topics if t.topic_id == open_topic_id), None)
        if extra is not None and extra not in shown:
            shown = [*shown, extra]
    out = [pane_row(pane)] if pane is not None else []
    out.extend(
        SidebarRow(
            key=f"topic:{t.topic_id}",
            kind="topic",
            label=t.name,
            depth=1,
            room_id=room.group_id,
            topic_id=t.topic_id,
            unread=marks.is_unread(t),
            mention=marks.is_mentioned(t),
        )
        for t in shown
    )
    if (hidden := len(topics) - len(shown)) > 0:
        out.append(
            SidebarRow(
                key=f"more:{room.group_id}",
                kind="more",
                label=f"Show more ({hidden})",
                depth=1,
                room_id=room.group_id,
                hidden_count=hidden,
            )
        )
    archived = archived_topics(room, folds.fetched.get(room.group_id, ()))
    unfolded = room.group_id in folds.archived
    if archived:
        verb = "Hide" if unfolded else "Show"
        out.append(
            SidebarRow(
                key=f"archived:{room.group_id}",
                kind="archived",
                label=f"{verb} archived ({len(archived)})",
                depth=1,
                room_id=room.group_id,
                expanded=unfolded,
                hidden_count=len(archived),
            )
        )
        if unfolded:
            out.extend(
                SidebarRow(
                    key=f"topic:{t.topic_id}",
                    kind="topic",
                    label=t.name,
                    depth=1,
                    room_id=room.group_id,
                    topic_id=t.topic_id,
                )
                for t in archived
            )
    out.append(
        SidebarRow(
            key=f"newtopic:{room.group_id}",
            kind="newtopic",
            label="+ New topic",
            depth=1,
            room_id=room.group_id,
        )
    )
    return out


def unread_conversations(
    rooms: list[GroupSummary], marks: ReadMarks, *, current: Conversation, pepper_dot: bool
) -> list[Conversation]:
    """Every unread conversation in sidebar order, whether or not its room is expanded."""
    found = [PEPPER] if pepper_dot else []
    for room in _sidebar_room_order(rooms):
        found.extend(
            Conversation(room.group_id, t.topic_id)
            for t in topics_by_recency(room)
            if marks.is_unread(t)
        )
    return found


def next_unread(
    rooms: list[GroupSummary],
    marks: ReadMarks,
    *,
    current: Conversation,
    pepper_dot: bool,
    step: int = 1,
) -> Conversation | None:
    """The next (``step=1``) or previous (``-1``) unread conversation, wrapping; ``None`` if
    nothing is unread."""
    order = [PEPPER] + [
        Conversation(room.group_id, t.topic_id)
        for room in _sidebar_room_order(rooms)
        for t in topics_by_recency(room)
    ]
    unread = set(unread_conversations(rooms, marks, current=current, pepper_dot=pepper_dot))
    if not unread:
        return None
    start = order.index(current) if current in order else -1
    for offset in range(1, len(order) + 1):
        candidate = order[(start + step * offset) % len(order)]
        if candidate in unread:
            return candidate
    return None


def header_text(
    current: Conversation,
    rooms: list[GroupSummary],
    *,
    provisional_names: Mapping[str, str] | None = None,
) -> str:
    """``Room › Topic`` (``[archived]`` where it applies), or ``Pepper · Today`` for the DM."""
    if current.is_pepper:
        return "Pepper · Today"
    for room in rooms:
        if room.group_id != current.room_id:
            continue
        for topic in room.topics:
            if topic.topic_id == current.topic_id:
                tail = " [archived]" if topic.archived_at else ""
                return f"{room.display_name} › {topic.name}{tail}"
        return room.display_name
    if provisional_names and current.room_id:
        return provisional_names.get(current.room_id, "")
    return ""


def any_mention(rooms: list[GroupSummary], marks: ReadMarks) -> bool:
    """Whether any unread topic holds a mention of you (the terminal title shows ``@``)."""
    return any(marks.room_mentioned(room) for room in rooms)


def any_unread(rooms: list[GroupSummary], marks: ReadMarks, *, pepper_dot: bool) -> bool:
    """Whether the terminal title should carry the ``●`` prefix."""
    return pepper_dot or any(marks.room_unread(room) for room in rooms)


# ---------------------------------------------------------------------------
# Open-topic message store (pepper#4829)


@dataclass
class MessageStore:
    """The rows of the open topic, and the poll cursor that goes with them.

    The cursor is the newest ``created_at`` the **server returned**, and nothing else; rows are
    deduped by id and kept in ``(created_at, id)`` order rather than appended. P2's pending
    (own, not yet echoed) rows will live outside this store, so they cannot move the cursor.
    """

    rows: dict[str, GroupMessage] = field(default_factory=dict)
    cursor: datetime | None = None
    ticks: int = 0
    #: The ``next_before`` of the oldest page held: what "load older" asks for next. ``None``
    #: means nothing is older (or the first page has not landed yet).
    older: str | None = None
    #: A "load older" page has been merged, so the newest page's cursor no longer applies.
    paged_back: bool = False

    def add(self, incoming: Iterable[GroupMessage]) -> list[str]:
        """Merge server rows. Returns the ids that are new (an edit replaces, it is not new)."""
        new_ids: list[str] = []
        for message in incoming:
            held = self.rows.get(message.id)
            if held is None:
                new_ids.append(message.id)
            if held is None or not is_stale_copy(message, held):
                self.rows[message.id] = message
            stamp = parse_ts(message.created_at)
            if stamp is not None and (self.cursor is None or stamp > self.cursor):
                self.cursor = stamp
        return new_ids

    def note_newest_page(self, next_before: str | None) -> None:
        """A read of the newest page told us where the older ones start. Once the user has
        paged back, a later reconcile read of the newest page must not move that cursor."""
        if not self.paged_back:
            self.older = next_before

    def add_older(self, incoming: Iterable[GroupMessage], next_before: str | None) -> list[str]:
        """Merge a "load older" page. Rows are deduped by id; the poll cursor is untouched
        because older rows are never newer than it. Returns the ids that are new."""
        new_ids = self.add(incoming)
        self.older = next_before
        self.paged_back = True
        return new_ids

    @property
    def has_older(self) -> bool:
        return self.older is not None

    def ordered(self) -> list[GroupMessage]:
        return sorted(self.rows.values(), key=lambda m: (_ts_or_epoch(m.created_at), m.id))

    def set_reactions(self, message_id: str, reactions: list[dict[str, Any]]) -> None:
        """Adopt the server's chip set for a message (it is authoritative, ``mine`` included)."""
        if (row := self.rows.get(message_id)) is not None:
            self.rows[message_id] = replace(row, reactions=list(reactions))

    def apply_edit(self, message_id: str, answer: dict[str, Any]) -> None:
        """Swap in the body the server answered an edit with.

        The row may be on an older page that no poll re-reads, so the reply is what puts the
        server's version on screen. Its ``edited_at`` is the version marker that stops a poll
        already in flight (carrying the row as it was) from undoing this (see :meth:`add`).
        """
        row = self.rows.get(message_id)
        if row is None:
            return
        raw_body = answer.get("raw_body")
        rendered = answer.get("rendered_html")
        edited_at = answer.get("edited_at")
        self.rows[message_id] = replace(
            row,
            raw_body=raw_body if isinstance(raw_body, str) else row.raw_body,
            rendered_html=rendered if isinstance(rendered, str) else row.rendered_html,
            is_edited=True,
            edited_at=edited_at if isinstance(edited_at, str) else row.edited_at,
        )

    def apply_delete(self, message_id: str, answer: dict[str, Any]) -> None:
        """Turn a row the server confirmed deleted into its tombstone (as a poll would show it)."""
        row = self.rows.get(message_id)
        if row is None:
            return
        deleted_at = answer.get("deleted_at")
        self.rows[message_id] = replace(
            row,
            is_deleted=True,
            raw_body="",
            rendered_html="",
            deleted_at=deleted_at if isinstance(deleted_at, str) else row.deleted_at,
        )

    def newest_created_at(self) -> str | None:
        """The ``created_at`` to publish as the read mark: the newest row's own spelling."""
        rows = self.ordered()
        return rows[-1].created_at if rows else None

    def since(self) -> str | None:
        """The ``since`` query value: the cursor minus the lookback, or ``None`` before the
        first page (the first read is the newest page, unconditioned)."""
        if self.cursor is None:
            return None
        return (self.cursor - LOOKBACK).isoformat()

    def expect_reconcile(self) -> None:
        """Make the next poll a full re-read (after an edit or delete: the newest page comes
        back as the server holds it, whatever was patched in from the reply)."""
        self.ticks = RECONCILE_EVERY - 1

    def next_is_reconcile(self) -> bool:
        """Count a poll tick; True on every ``RECONCILE_EVERY``-th one."""
        self.ticks += 1
        return self.ticks % RECONCILE_EVERY == 0


def is_stale_copy(incoming: GroupMessage, held: GroupMessage) -> bool:
    """Whether ``incoming`` is an older version of ``held`` than the one already shown.

    Edits only move forward and a delete is final, so a read that started before the change
    landed (and carries the row as it was) must not put the old text back.
    """
    if held.is_deleted and not incoming.is_deleted:
        return True
    held_at = parse_ts(held.edited_at)
    if held_at is None:
        return False
    incoming_at = parse_ts(incoming.edited_at)
    return incoming_at is None or incoming_at < held_at


# ---------------------------------------------------------------------------
# The Pepper DM


@dataclass
class DmTracker:
    """History rows of the Pepper DM, diffed by id, and the session-local unread dot (§15 D).

    The first history read is the baseline: it never lights the dot. After that, an assistant
    row not seen before lights it, unless the DM is the open conversation.
    """

    entries: dict[str, ChatHistoryEntry] = field(default_factory=dict)
    dot: bool = False
    #: The assistant rows behind the dot, so showing one elsewhere puts out only its share.
    unseen: set[str] = field(default_factory=set)
    _primed: bool = False

    def update(
        self,
        history: Iterable[ChatHistoryEntry],
        *,
        is_open: bool,
        seen: AbstractSet[str] = frozenset(),
    ) -> list[str]:
        """Replace the rows with a history read. Returns the ids not in the previous read.

        The read is the whole of today's thread, so it replaces what was held rather than
        merging into it: after midnight, yesterday's rows drop out instead of staying under
        the "Today" heading. An assistant row in ``seen`` was already shown elsewhere (the
        reply strip under your own pane) and does not light the dot.
        """
        previous = self.entries
        self.entries = {entry.id: entry for entry in history}
        new_ids = [eid for eid in self.entries if eid not in previous]
        fresh = {
            eid for eid in new_ids if self.entries[eid].role == "assistant" and eid not in seen
        }
        if is_open:
            self.read()
        elif self._primed and fresh:
            self.unseen |= fresh
            self.dot = True
        self._primed = True
        return new_ids

    def read(self) -> None:
        """The DM is on screen: nothing in it is unread."""
        self.dot = False
        self.unseen.clear()

    def mark_seen(self, eid: str) -> bool:
        """``eid`` was shown elsewhere (the reply strip). Returns whether the dot went out."""
        if eid not in self.unseen:
            return False
        self.unseen.discard(eid)
        if self.unseen:
            return False
        self.dot = False
        return True

    def ordered(self) -> list[ChatHistoryEntry]:
        return sorted(self.entries.values(), key=lambda e: (_ts_or_epoch(e.created_at), e.id))


# ---------------------------------------------------------------------------
# Cadence and backoff


def poll_interval(idle_seconds: float, *, hidden: bool = False) -> float | None:
    """Seconds until the next open-topic poll, or ``None`` while paused (§3, §6.2).

    3s while the user interacted within a minute, 10s through two minutes, 15s after that.
    """
    if hidden:
        return None
    if idle_seconds < ACTIVE_WINDOW:
        return ACTIVE_INTERVAL
    if idle_seconds < COOLING_WINDOW:
        return COOLING_INTERVAL
    return IDLE_INTERVAL


def backoff_delay(failures: int) -> float:
    """Wait after ``failures`` consecutive errors: 3 -> 6 -> 12 -> 30s, capped."""
    if failures <= 0:
        return 0.0
    return BACKOFF_STEPS[min(failures, len(BACKOFF_STEPS)) - 1]


# ---------------------------------------------------------------------------
# Posting (P2): pending room sends, drafts, mentions, the DM turn


type SendStatus = Literal["queued", "sending", "sent", "failed"]


@dataclass
class PendingSend:
    """One room message this session is posting, from Enter until a poll returns it.

    ``key`` is the idempotency key: minted once, when the message is composed, and reused by
    every retry, so a POST whose answer was lost and is sent again is stored once (§6.4).
    The row never enters :class:`MessageStore`; the store's copy, when the poll brings it,
    replaces this one (matched by ``server_id``), so the poll cursor never moves on an echo.
    """

    key: str
    conversation: Conversation
    body: str
    mentions: tuple[str, ...] = ()
    parent_id: str | None = None
    quote_text: str = ""
    status: SendStatus = "queued"
    error: str = ""
    #: The stored message's id and ``created_at``, once the POST has answered.
    server_id: str | None = None
    created_at: str | None = None


@dataclass
class PendingSends:
    """Room sends in the order they were composed. One POST is in flight at a time."""

    items: list[PendingSend] = field(default_factory=list)

    def add(self, item: PendingSend) -> None:
        self.items.append(item)

    def get(self, key: str) -> PendingSend | None:
        return next((p for p in self.items if p.key == key), None)

    def next_queued(self) -> PendingSend | None:
        return next((p for p in self.items if p.status == "queued"), None)

    def in_conversation(self, conv: Conversation) -> list[PendingSend]:
        return [p for p in self.items if p.conversation == conv]

    def retry(self, key: str) -> bool:
        """Queue a failed send again, with the key it already had. True when it was failed."""
        item = self.get(key)
        if item is None or item.status != "failed":
            return False
        item.status, item.error = "queued", ""
        return True

    def confirm(self, conv: Conversation, store_ids: Iterable[str]) -> list[str]:
        """Drop sends whose stored copy the poll has returned; their keys."""
        present = set(store_ids)
        gone = [
            p
            for p in self.items
            if p.conversation == conv and p.server_id is not None and p.server_id in present
        ]
        for p in gone:
            self.items.remove(p)
        return [p.key for p in gone]


@dataclass
class Draft:
    """What is in the composer for one destination: text, and the message it quotes."""

    text: str = ""
    quote_id: str | None = None
    quote_name: str = ""
    quote_text: str = ""


def quote_snippet(body: str) -> str:
    """The first line of a message, cut to :data:`QUOTE_SNIPPET_CHARS`."""
    first = next((line.strip() for line in body.splitlines() if line.strip()), "")
    if len(first) > QUOTE_SNIPPET_CHARS:
        return first[: QUOTE_SNIPPET_CHARS - 1].rstrip() + "…"
    return first


def mention_ids(text: str, roster: Iterable[GroupRosterMember]) -> tuple[str, ...]:
    """Person ids of roster members whose ``@Display Name`` is in ``text``, longest name first.

    Decided at send time from the text, so a mention picked from the menu and then deleted is
    not sent, and one typed out in full is. The ``@`` must start the text or follow whitespace,
    as in :func:`mention_query`, so ``help@ada.com`` mentions no one. ``@Al`` does not match
    inside ``@Allen``: the name must end at a non-word character. Each matched span is
    consumed, so "@Ada Lovelace" does not also mention a member called "Ada".
    """
    remaining = text
    found: list[str] = []
    members = sorted(roster, key=lambda m: len(m.display_name), reverse=True)
    for member in members:
        name = member.display_name.strip()
        if not name or member.person_id in found:
            continue
        pattern = re.compile(r"(?<!\S)@" + re.escape(name) + r"(?!\w)", re.IGNORECASE)
        if pattern.search(remaining):
            found.append(member.person_id)
            remaining = pattern.sub(" ", remaining)
    return tuple(found)


def mention_query(before_cursor: str) -> str | None:
    """The partial name after an ``@`` the cursor is in, or ``None`` when not in a mention.

    The ``@`` must start the line or follow whitespace (so an e-mail address does not open
    the menu). Names have spaces, so the query runs to the cursor, up to 32 characters.
    """
    match = re.search(r"(?:^|\s)@([^@\n]{0,32})$", before_cursor)
    return match.group(1) if match else None


def roster_matches(
    query: str, roster: Iterable[GroupRosterMember], *, limit: int = 6
) -> list[GroupRosterMember]:
    """Roster members whose name (or any word of it) starts with ``query``, roster order kept."""
    q = query.casefold()
    out = []
    for member in roster:
        name = member.display_name.casefold()
        if not name:
            continue
        if name.startswith(q) or any(word.startswith(q) for word in name.split()):
            out.append(member)
    return out[:limit]


type TurnPhase = Literal["queued", "streaming", "checking", "done"]


@dataclass
class DmTurn:
    """One message to Pepper, from Enter until its rows are in today's history (§6.5).

    ``snapshot`` holds the history ids on screen when the turn started. A reply frame names
    its rows (``user_message_id``/``assistant_message_id``); a dropped stream does not, and
    then the turn finds its own user row (the first new user row with the text it sent) and its
    reply is the first assistant row created after that row in the same trajectory. The turn
    is never sent twice: a drop only ever re-reads history.

    Only a ``streaming`` or ``checking`` turn holds back the next one. A ``done`` turn stays
    just to show its rows until history does, and is retired after
    :data:`DM_RECONCILE_WINDOW` even if history never shows them.
    """

    text: str
    #: Sent from one of your own panes: the app on screen (``app:todo``) and, over a note,
    #: ``{"note_id": ...}``. Both ride on the request (``ChatSendRequest``).
    subject: str | None = None
    context: dict[str, Any] | None = None
    snapshot: frozenset[str] = frozenset()
    phase: TurnPhase = "queued"
    status: str = ""
    reply: str | None = None
    user_id: str | None = None
    assistant_id: str | None = None
    #: ``time.monotonic()`` when the stream was found dropped.
    lost_at: float | None = None
    #: ``time.monotonic()`` when the reply frame arrived.
    done_at: float | None = None

    @property
    def active(self) -> bool:
        """Streaming, or re-reading history after a drop: the next turn waits for this one."""
        return self.phase in ("streaming", "checking")

    def known_ids(self) -> set[str]:
        """The history ids the reply frame named."""
        return {i for i in (self.user_id, self.assistant_id) if i is not None}

    def user_landed(self, entries: dict[str, ChatHistoryEntry]) -> bool:
        if self.user_id is not None:
            return self.user_id in entries
        if self.phase == "queued":
            return False
        if self.phase == "checking":
            return self._own_user_row(entries) is not None
        return any(e.role == "user" and eid not in self.snapshot for eid, e in entries.items())

    def _own_user_row(self, entries: dict[str, ChatHistoryEntry]) -> ChatHistoryEntry | None:
        """After a dropped stream, this turn's own user row: the earliest user row not in the
        snapshot whose text is what was sent. ``None`` when history shows no such row."""
        sent = self.text.strip()
        mine = [
            (_ts_or_epoch(e.created_at), eid, e)
            for eid, e in entries.items()
            if e.role == "user" and eid not in self.snapshot and e.text.strip() == sent
        ]
        return min(mine, key=lambda row: row[:2])[2] if mine else None

    def reply_landed(self, entries: dict[str, ChatHistoryEntry]) -> bool:
        if self.assistant_id is not None:
            return self.assistant_id in entries
        if self.phase != "checking":
            return False
        return self.reply_id(entries) is not None

    def reply_id(self, entries: dict[str, ChatHistoryEntry]) -> str | None:
        """The id of this turn's assistant row: the one the reply frame named, or after a
        dropped stream the first assistant row (not in the snapshot) created after the turn's
        own user row and carrying the same ``trajectory_id``.

        The server writes a turn's reply and links its user row to the turn in one
        transaction, so once the user row is linked only that turn's reply matches. Earlier
        assistant rows are always excluded, but a row with no trajectory (a reminder, a
        scheduled announcement) created after a user row that is not linked yet (its reply
        not written, the error path, or a server that does not send the field) can still
        match. With no identifiable user row there is no guess."""
        if self.assistant_id is not None or self.phase != "checking":
            return self.assistant_id
        user = self._own_user_row(entries)
        if user is None:
            return None
        sent_at = _ts_or_epoch(user.created_at)
        later = [
            (_ts_or_epoch(e.created_at), eid)
            for eid, e in entries.items()
            if e.role == "assistant"
            and eid not in self.snapshot
            and e.trajectory_id == user.trajectory_id
            and _ts_or_epoch(e.created_at) > sent_at
        ]
        return min(later)[1] if later else None

    def found_reply(self, entries: dict[str, ChatHistoryEntry]) -> str | None:
        """The text of the assistant row history shows for this turn, once :meth:`reply_landed`."""
        found = entries.get(reply_id) if (reply_id := self.reply_id(entries)) else None
        return found.text if found is not None else None

    def gave_up(self, now: float) -> bool:
        """A dropped turn whose reply, or an answered turn whose rows, did not show within
        :data:`DM_RECONCILE_WINDOW`."""
        since = {"checking": self.lost_at, "done": self.done_at}.get(self.phase)
        return since is not None and now - since >= DM_RECONCILE_WINDOW


# ---------------------------------------------------------------------------
# Parity (P3): reactions, own messages, links, jump


def reaction_action(reactions: Iterable[dict[str, Any]], emoji: str) -> Literal["add", "clear"]:
    """What picking ``emoji`` does: take your own back when the chip is already yours, else add.

    ``mine`` is the server's word, never computed here. Reactions are per emoji, so picking a
    different one adds a second chip rather than swapping the first.
    """
    for chip in reactions:
        if chip.get("emoji") == emoji and chip.get("mine") is True:
            return "clear"
    return "add"


def is_own_editable(message: GroupMessage) -> bool:
    """Whether ``e``/``d`` apply: the caller's own live message (the server enforces it too)."""
    return message.is_you and not message.is_deleted and not message.is_broken


# A bare link in a body. A ``(...)`` or ``[...]`` pair inside it is kept (Wikipedia's
# ``Pixel_(computer)``, an IPv6 host ``[::1]``), one level deep; an unmatched closer ends it,
# so ``(see https://x.com/a)`` and markdown's ``[text](https://x.com/a)`` stop before the
# ``)``. Sentence punctuation after it is trimmed separately (``_URL_TRAILING``).
_URL_IN_TEXT = re.compile(r"""https?://(?:[^\s<>"'()\[\]]|\([^\s<>"'()]*\)|\[[^\s<>"'\[\]]*\])+""")
_URL_TRAILING = ".,;:!?"


def safe_http_url(url: str | None, *, base: str) -> str | None:
    """``url`` resolved against the server, or ``None`` unless it is http(s).

    A message can carry any string as a link; handing a ``javascript:`` or ``file:`` URL to
    the system browser is how a chat message becomes a local exploit, so only http and https
    pass.
    """
    if not url or not url.strip():
        return None
    try:
        absolute = urljoin(base.rstrip("/") + "/", url.strip())
        parts = urlsplit(absolute)
        host = parts.hostname
    except ValueError:  # a malformed address ("https://[") is not a link
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    return absolute


def message_urls(message: GroupMessage, *, base: str) -> list[str]:
    """Every openable URL of a message: links (previews, then bare links in the body), then
    attachments, then card urls, then the linked items a conversation card lists, in that
    order, each at most once."""
    candidates: list[object] = [p.get("url") for p in message.link_previews]
    candidates.extend(
        url.rstrip(_URL_TRAILING) for url in _URL_IN_TEXT.findall(message.raw_body or "")
    )
    candidates.extend(a.get("url") for a in message.attachments)
    candidates.extend(c.url for c in message.cards)
    candidates.extend(
        link.get("href")
        for link in message.links
        if isinstance(link, dict) and not (link.get("removed") or link.get("is_removed"))
    )
    found: list[str] = []
    for raw in candidates:
        url = safe_http_url(raw if isinstance(raw, str) else None, base=base)
        if url is not None and url not in found:
            found.append(url)
    return found


def first_url(message: GroupMessage, *, base: str) -> str | None:
    """The URL ``o`` opens, or ``None`` when the message has none."""
    urls = message_urls(message, base=base)
    return urls[0] if urls else None


def url_domain(url: str) -> str:
    """The host of a link, without ``www.`` (empty when it has none or cannot be parsed)."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host.removeprefix("www.")


@dataclass(frozen=True)
class OwnApp:
    """A ``Ctrl+K`` target that opens your own Todos (``todo``) or Notes (``notes``) pane."""

    slug: str


@dataclass(frozen=True)
class JumpTarget:
    """One entry of the ``Ctrl+K`` list: a label and what it opens, a conversation or one of
    your own app panes."""

    label: str
    conversation: Conversation | OwnApp


def jump_targets(rooms: list[GroupSummary]) -> list[JumpTarget]:
    """Your own Todos and Notes, Pepper, every room (opens its newest topic) and every live
    topic, in sidebar order. A room's own copy is not listed: its shelf is read lazily."""
    targets = [JumpTarget(title, OwnApp(slug)) for slug, title in APP_TITLES.items()]
    targets.append(JumpTarget("Pepper", PEPPER))
    for room in _sidebar_room_order(rooms):
        topics = topics_by_recency(room)
        if topics:
            newest = Conversation(room.group_id, topics[0].topic_id)
            targets.append(JumpTarget(room.display_name, newest))
        targets.extend(
            JumpTarget(f"{room.display_name} › {t.name}", Conversation(room.group_id, t.topic_id))
            for t in topics
        )
    return targets


def fuzzy_score(query: str, text: str) -> int | None:
    """How well ``query`` matches ``text`` as an in-order subsequence, or ``None`` if it does
    not. Higher is better: consecutive letters and word starts count extra, and a shorter
    haystack beats a longer one with the same hits."""
    needle = query.casefold().replace(" ", "")
    hay = text.casefold()
    if not needle:
        return 0
    score = 0
    position = 0
    previous = -2
    for ch in needle:
        found = hay.find(ch, position)
        if found < 0:
            return None
        score += 10
        if found == previous + 1:
            score += 15
        if found == 0 or not hay[found - 1].isalnum():
            score += 12
        position = found + 1
        previous = found
    return score - len(hay)


def fuzzy_filter(query: str, targets: Sequence[JumpTarget]) -> list[JumpTarget]:
    """Targets matching ``query``, best first (stable on ties); all of them for an empty query."""
    scored = [(fuzzy_score(query, t.label), i, t) for i, t in enumerate(targets)]
    hits = [(sc, i, t) for sc, i, t in scored if sc is not None]
    hits.sort(key=lambda h: (-h[0], h[1]))
    return [t for _, _, t in hits]


# ---------------------------------------------------------------------------
# App panes: Todos and Notes (planning/tui-room-todos-notes.md)

#: The apps the TUI draws itself, by launcher slug. Any other installed app opens in the browser.
APP_TITLES = {"todo": "Todos", "notes": "Notes"}
#: Notes asked of ``GET /api/v1/artifacts`` (the route's cap), and the "Showing N" row's number.
NOTES_LIMIT = 200
#: The rule between your own Todos and Notes rows and Pepper: the web's "Messages" label.
RULE = "─" * 24
#: How many turns the reply strip holds: the exchange in flight and the one before it.
STRIP_TURNS = 2
#: What the closing line of a truncated notes list says, after the count.
NOTES_TRUNCATED = "Showing {limit} notes. `pepper notes list` searches the rest."


@dataclass
class AppPaneState:
    """One open Todos or Notes pane: whose it is, what it last read, and where the cursor is.

    ``owner`` is a room's id, or ``None`` for your own. The pane holds the last good read, so a
    failed re-read leaves the list on screen with ``error`` set.
    """

    owner: str | None
    slug: str
    #: ``m``: only the todos someone asked of you.
    mine: bool = False
    todos: list[TodoEntry] | None = None
    #: Your own Todos only: each of your rooms' items (``GET /todos/rooms``), once read.
    rooms: list[RoomTodos] | None = None
    #: Your own Todos only: the rooms' read failed, so the list shows your own items alone.
    rooms_error: bool = False
    notes: list[ArtifactListItem] | None = None
    #: The notes list was cut at :data:`NOTES_LIMIT`.
    truncated: bool = False
    #: The note being read, once its detail has arrived; ``note_id`` is set as soon as it is asked.
    note_id: str | None = None
    note_name: str = ""
    note: ArtifactDetail | None = None
    #: The selected row's key (see :func:`pane_rows`).
    selected: str | None = None
    closed_open: bool = False
    #: The list's last read failed (the last good list stays up under it).
    error: str | None = None
    #: The open note's last read failed. Kept apart from ``error``: the list is re-read behind
    #: an open note, and its success must not clear the note's failure.
    note_error: str | None = None
    #: Your own panes only: the turns sent from this pane, newest last, kept as
    #: :func:`strip_turns` says for the reply strip. Dropped with the pane.
    exchanges: list[DmTurn] = field(default_factory=list)
    #: Todos with a write in flight (P2): their row shows a pending mark until the response
    #: lands. An add's placeholder row (``pending:N``) is in here too.
    pending: set[str] = field(default_factory=set)
    #: Counts the add placeholders handed out, so each has its own id.
    pending_seq: int = 0

    @property
    def title(self) -> str:
        return APP_TITLES.get(self.slug, self.slug)

    @property
    def key(self) -> str:
        """The key of its sidebar row (and of the tree's current row while it is open)."""
        return f"app:{self.owner or 'me'}:{self.slug}"

    @property
    def loaded(self) -> bool:
        return (self.todos if self.slug == "todo" else self.notes) is not None


def pane_subject(pane: AppPaneState | None) -> tuple[str | None, dict[str, Any] | None]:
    """What a turn sent under ``pane`` tells Pepper is on screen: ``("app:todo", None)``, or
    over an open note ``("app:notes", {"note_id": ...})``. Nothing for a room's pane (it has no
    composer) or no pane."""
    if pane is None or pane.owner is not None:
        return None, None
    context = {"note_id": pane.note_id} if pane.slug == "notes" and pane.note_id else None
    return f"app:{pane.slug}", context


def pane_placeholder(pane: AppPaneState | None, default: str) -> str:
    """The composer's placeholder: ``Ask Pepper about your todos…`` under your own pane."""
    if pane is None or pane.owner is not None:
        return default
    return f"Ask Pepper about your {pane.title.lower()}…"


def strip_turns(turns: Sequence[DmTurn]) -> list[DmTurn]:
    """The turns the reply strip holds: the exchange in flight and the one before it (§6.9).

    With every turn over, the last :data:`STRIP_TURNS`. Otherwise everything from the one
    before the first unfinished turn, so sends queued behind a running turn never push its
    answer out before it arrives; the strip narrows again as the queue drains.
    """
    first = next((i for i, turn in enumerate(turns) if turn.phase != "done"), None)
    if first is None:
        return list(turns[-STRIP_TURNS:])
    return list(turns[max(0, first - 1) :])


def remember_exchange(pane: AppPaneState, turn: DmTurn) -> None:
    """Keep ``turn`` for the reply strip (see :func:`strip_turns`)."""
    pane.exchanges = strip_turns([*pane.exchanges, turn])


def own_app_row(slug: str) -> SidebarRow:
    """The top-level Todos or Notes row. Its key is the key of your own pane, so the tree marks
    it current while that pane is open."""
    return SidebarRow(
        key=f"app:me:{slug}", kind="own_app", label=APP_TITLES[slug], depth=0, slug=slug
    )


def pane_row(pane: AppPaneState) -> SidebarRow:
    """The web's room-app rail row: nested first under the open room while its app is open."""
    return SidebarRow(
        key=pane.key, kind="app", label=pane.title, depth=1, room_id=pane.owner, expanded=True
    )


def pane_header(pane: AppPaneState, rooms: list[GroupSummary]) -> str:
    """``Room › Todos``, ``Room › Notes`` or, over an open note, ``Room › Notes › Name``."""
    parts = [pane.title]
    if pane.slug == "notes" and pane.note_id is not None:
        parts.append(pane.note_name or "Note")
    if pane.owner is not None:
        room = next((r for r in rooms if r.group_id == pane.owner), None)
        parts.insert(0, room.display_name if room is not None else "Room")
    return " › ".join(parts)


def _due_key(entry: TodoEntry) -> tuple[bool, datetime]:
    due = parse_ts(entry.due_date)
    return (due is None, due or _EPOCH)


def todo_sections(entries: Sequence[TodoEntry]) -> tuple[list[TodoEntry], list[TodoEntry]]:
    """``(open, closed)`` as ``todo.html`` orders them.

    Open: due date soonest first, undated last, then created, then the server's order. Closed
    (done and dismissed alike): ``done_at`` (else ``created_at``), newest first.
    """
    opened = [e for e in entries if e.status == "open"]
    closed = [e for e in entries if e.status != "open"]
    opened.sort(key=lambda e: (*_due_key(e), _ts_or_epoch(e.created_at)))
    closed.sort(key=lambda e: _ts_or_epoch(e.done_at or e.created_at), reverse=True)
    return opened, closed


def own_todo_sections(
    entries: Sequence[TodoEntry], rooms: Sequence[RoomTodos]
) -> tuple[list[TodoEntry], list[tuple[RoomTodos, list[TodoEntry]]], list[TodoEntry]]:
    """``(your open, [(room, its open)], closed)`` for your own Todos, as ``todo.html`` draws it.

    Your own open items come first, then a section per room that has an open item, in the
    route's order (most recently active room first). Every closed item, yours and every
    room's, is merged into the one Closed fold.
    """
    own_open, _ = todo_sections(entries)
    sections = [(room, todo_sections(room.items)[0]) for room in rooms]
    everything = [*entries, *(item for room in rooms for item in room.items)]
    return (
        own_open,
        [(room, items) for room, items in sections if items],
        (todo_sections(everything)[1]),
    )


#: A todo's title is at most this long: the web's field stops there.
TITLE_MAX = 500
#: The id prefix of an add's placeholder row (``pending:N``), shown until the server answers.
PLACEHOLDER_PREFIX = "pending:"


def todo_owner(pane: AppPaneState, todo_id: str) -> str | None:
    """The ``group_id`` a write to ``todo_id`` goes to: the pane's owner, except that a row in
    one of the room sections on your own Todos belongs to that room (``None``: your own list)."""
    if pane.owner is None and not any(t.id == todo_id for t in pane.todos or []):
        for room in pane.rooms or []:
            if any(t.id == todo_id for t in room.items):
                return room.group_id
    return pane.owner


def _swap(
    items: Sequence[TodoEntry], entry: TodoEntry, target: str
) -> tuple[list[TodoEntry], bool]:
    out: list[TodoEntry] = []
    hit = False
    for item in items:
        if item.id != target:
            out.append(item)
            continue
        hit = True
        # A re-read may already hold the created row: then the placeholder just goes.
        if target == entry.id or all(other.id != entry.id for other in items):
            out.append(entry)
    return out, hit


def apply_todo(pane: AppPaneState, entry: TodoEntry, *, replacing: str | None = None) -> None:
    """Put a write's returned row in place of the one it answers (``replacing`` names an add's
    placeholder row). An add whose placeholder a re-read already dropped is appended."""
    target = replacing or entry.id
    hit = False
    if pane.todos is not None:
        pane.todos, hit = _swap(pane.todos, entry, target)
    if pane.rooms is not None and not hit:
        rooms = []
        for room in pane.rooms:
            items, found = _swap(room.items, entry, target)
            hit = hit or found
            rooms.append(replace(room, items=items) if found else room)
        pane.rooms = rooms
    if (
        not hit
        and replacing is not None
        and pane.todos is not None
        and all(t.id != entry.id for t in pane.todos)
    ):
        pane.todos = [*pane.todos, entry]


def keep_placeholders(pane: AppPaneState, todos: list[TodoEntry]) -> list[TodoEntry]:
    """A read's rows plus the add placeholders still waiting on the server, so a re-read during
    a slow add does not take the new row (and its pending mark) off the screen."""
    waiting = [
        t for t in pane.todos or [] if t.id.startswith(PLACEHOLDER_PREFIX) and t.id in pane.pending
    ]
    return [*todos, *waiting]


def drop_todo(pane: AppPaneState, todo_id: str) -> None:
    """Take a row out of the pane's own list (a failed add's placeholder)."""
    if pane.todos is not None:
        pane.todos = [t for t in pane.todos if t.id != todo_id]


def placeholder_todo(
    pane: AppPaneState, title: str, *, due_date: str | None, due_day: str | None, now: datetime
) -> TodoEntry:
    """The row an add shows (pending) until the server answers. It is added to the pane's own
    list and to :attr:`AppPaneState.pending`."""
    pane.pending_seq += 1
    entry = TodoEntry(
        id=f"{PLACEHOLDER_PREFIX}{pane.pending_seq}",
        title=title,
        details=None,
        status="open",
        source="user",
        priority=None,
        due_date=due_date or (f"{due_day}T00:00:00+00:00" if due_day else None),
        due_is_date_only=True if due_day else None,
        created_at=now.isoformat(),
        done_at=None,
        source_ref=None,
    )
    pane.todos = [*(pane.todos or []), entry]
    pane.pending.add(entry.id)
    return entry


def parse_add_due(raw: str, *, room: bool) -> tuple[str | None, str | None, str | None]:
    """``(due_date, due_day, error)`` for an add's due-date step, by ``todos create --due``'s rule.

    Blank: no due date. Your own list takes ``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM`` in the local
    zone (:func:`parse_due`); a room's takes a bare ``YYYY-MM-DD`` day, as the CLI's does."""
    raw = raw.strip()
    if not raw:
        return None, None, None
    if room:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
                raise ValueError(raw)
            date.fromisoformat(raw)
        except ValueError:
            return None, None, f"In a room, a due date is a day: YYYY-MM-DD (not {raw!r})."
        return None, raw, None
    iso, error = parse_due(raw, flag="due date")
    return iso, None, error


def assignable_members(
    roster: Iterable[GroupRosterMember], you_person_id: str | None
) -> list[tuple[str, str]]:
    """``(person_id, name)`` of the members a todo can be asked of: not Pepper, not an agent
    (the server refuses both) and not you. None while your own person id is unknown (an older
    server): you could not be told apart from the others, and asking yourself is refused, so
    the add goes ahead without the picker."""
    if you_person_id is None:
        return []
    return [
        (m.person_id, m.display_name)
        for m in roster
        if not m.is_pepper and not m.is_agent and m.person_id != you_person_id
    ]


def reselect(
    before: Sequence[PaneRow], selected: str | None, after: Sequence[PaneRow]
) -> str | None:
    """The selection once a write changed the list: the same row if it is still there, else
    the row now at its place (so marking a run of todos done walks down the list)."""
    old = [r.key for r in before if r.selectable]
    new = [r.key for r in after if r.selectable]
    if not new:
        return None
    if selected in new:
        return selected
    if selected in old:
        return new[min(old.index(selected), len(new) - 1)]
    return new[0]


def _person_name(person: Any, you_ids: AbstractSet[str]) -> str:
    if person.user_id is not None and person.user_id in you_ids:
        return "you"
    return person.label or "someone"


def ask_line(entry: TodoEntry, you_ids: AbstractSet[str]) -> str | None:
    """``asked of Sam by you`` under a todo that is an ask, or ``None`` for a plain one.

    ``you_ids`` holds the ids that mean you: your core user id (``whoami().user_id``), which is
    what the server's ``TodoPerson.user_id`` carries.
    """
    parts = []
    if entry.assignee is not None:
        parts.append(f"of {_person_name(entry.assignee, you_ids)}")
    if entry.requested_by is not None:
        parts.append(f"by {_person_name(entry.requested_by, you_ids)}")
    return "asked " + " ".join(parts) if parts else None


def day_label(moment: datetime, *, now: datetime) -> str:
    """``Oct 30``, with the year when it is not this one. ``moment`` is read in its own zone."""
    label = f"{moment.strftime('%b')} {moment.day}"
    return label if moment.year == now.year else f"{label}, {moment.year}"


def due_label(entry: TodoEntry, *, now: datetime, hour24: bool = False) -> str:
    """``due Oct 30``. A date-only due is that bare day with no zone conversion; a timed one is
    shown in the machine's zone with its time."""
    due = parse_ts(entry.due_date)
    if due is None:
        return ""
    if entry.due_is_date_only:
        return f"due {day_label(due, now=now)}"
    local = due.astimezone()
    clock = local.strftime("%H:%M") if hour24 else f"{local.hour % 12 or 12}:{local:%M} {local:%p}"
    return f"due {day_label(local, now=now.astimezone())} {clock}"


def edited_label(value: str | None, *, now: datetime) -> str:
    """``Today``, ``Yesterday`` or ``Oct 21`` for when a note was last edited (machine zone)."""
    moment = parse_ts(value)
    if moment is None:
        return ""
    local, here = moment.astimezone(), now.astimezone()
    days = (here.date() - local.date()).days
    if days == 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    return day_label(local, now=here)


_OWN_SOURCES = frozenset({"user", "request"})


def todo_source_label(entry: TodoEntry) -> str:
    """``from <producer>`` for a todo a producer made; nothing for one you typed. An ask
    (``request``) says who asked on its own line, so it is not also "from request"."""
    return f"from {entry.source}" if entry.source and entry.source not in _OWN_SOURCES else ""


def todo_source_url(entry: TodoEntry, *, base: str) -> str | None:
    """The producer's back-link when ``source_ref`` carries an http(s) one (``o``)."""
    ref = entry.source_ref
    if not isinstance(ref, dict):
        return None
    for key in ("url", "href"):
        value = ref.get(key)
        if isinstance(value, str) and (url := safe_http_url(value, base=base)) is not None:
            return url
    return None


def notes_order(items: Sequence[ArtifactListItem]) -> list[ArtifactListItem]:
    """Most recently edited first. The list route orders by creation, so the client re-sorts;
    exact while the list is whole, which is what the "Showing 200" row is for."""
    return sorted(items, key=lambda n: _ts_or_epoch(n.updated_at), reverse=True)


@dataclass(frozen=True)
class PaneRow:
    """One row of a pane's list. ``kind`` is ``todo``, ``fold`` ("Closed (N)"), ``note``,
    ``section`` (a room's heading on your own Todos) or ``limit`` (the "Showing 200" line);
    the last two are never selectable."""

    key: str
    kind: str
    todo: TodoEntry | None = None
    note: ArtifactListItem | None = None
    #: A ``fold`` row's closed count.
    count: int = 0
    #: A ``section`` row's room name.
    label: str = ""

    @property
    def selectable(self) -> bool:
        return self.kind not in ("limit", "section")


def pane_rows(pane: AppPaneState) -> list[PaneRow]:
    """The pane's list as flat rows: open todos, the Closed fold (and its todos once unfolded),
    or the notes with the truncation line last."""
    if pane.slug == "todo":
        opened, sections, closed = own_todo_sections(
            pane.todos or [], (pane.rooms or []) if pane.owner is None else []
        )
        rows = [PaneRow(f"todo:{e.id}", "todo", todo=e) for e in opened]
        for room, items in sections:
            rows.append(PaneRow(f"section:{room.group_id}", "section", label=room.name))
            rows.extend(PaneRow(f"todo:{e.id}", "todo", todo=e) for e in items)
        if closed:
            rows.append(PaneRow("fold", "fold", count=len(closed)))
            if pane.closed_open:
                rows.extend(PaneRow(f"todo:{e.id}", "todo", todo=e) for e in closed)
        return rows
    rows = [PaneRow(f"note:{n.id}", "note", note=n) for n in notes_order(pane.notes or [])]
    if pane.truncated:
        rows.append(PaneRow("limit", "limit"))
    return rows


def open_todo_count(pane: AppPaneState) -> int:
    """The "N open" count: your own open items and, on your own Todos, your rooms' too."""
    return sum(1 for row in pane_rows(pane) if row.todo is not None and row.todo.status == "open")


def move_selection(rows: Sequence[PaneRow], selected: str | None, step: int) -> str | None:
    """The key ``step`` selectable rows from ``selected`` (clamped), or the first when nothing
    (or a row that has since gone) is selected."""
    keys = [r.key for r in rows if r.selectable]
    if not keys:
        return None
    if selected not in keys:
        return keys[0]
    return keys[max(0, min(len(keys) - 1, keys.index(selected) + step))]


def settle_selection(rows: Sequence[PaneRow], selected: str | None) -> str | None:
    """Keep the selection across a re-read when its row is still there, else the first row."""
    return move_selection(rows, selected, 0)


# The server's own rule for what a checklist line is (agent/artifacts/notes/checklist.py), so
# the viewer draws a box for exactly the lines the web does. A mirror, not a second opinion.
_CHECKLIST_RE = re.compile(r"^(\s*[-*+]\s+)\[([ xX])\](\s?.*)$")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


def _fence_opens(line: str) -> str | None:
    match = _FENCE_RE.match(line)
    if match is None:
        return None
    run, info = match.group(1), match.group(2)
    if run[0] == "`" and "`" in info:
        return None
    return run


def _fence_closes(line: str, opening: str) -> bool:
    match = _FENCE_RE.match(line)
    if match is None:
        return False
    run, info = match.group(1), match.group(2)
    return run[0] == opening[0] and len(run) >= len(opening) and not info.strip()


def checklist_lines(body: str | None) -> list[tuple[int, bool, str]]:
    """Every task line in ``body`` as ``(line number, checked, text)``, skipping fenced code."""
    out: list[tuple[int, bool, str]] = []
    fence: str | None = None
    for number, line in enumerate((body or "").splitlines()):
        if fence is not None:
            if _fence_closes(line, fence):
                fence = None
            continue
        opening = _fence_opens(line)
        if opening is not None:
            fence = opening
            continue
        match = _CHECKLIST_RE.match(line)
        if match is not None:
            out.append((number, match.group(2).lower() == "x", match.group(3).strip()))
    return out


@dataclass(frozen=True)
class ChecklistItem:
    """One task line as ``POST /artifacts/{id}/toggle`` names it: by its text, which of the
    identically worded lines it is (``occurrence``) and how many read that way (``matches``).
    ``index`` is its place among the task lines. Mirrors ``checklist_items`` on the server."""

    index: int
    checked: bool
    text: str
    occurrence: int
    matches: int

    @property
    def label(self) -> str:
        return f"{'☑' if self.checked else '☐'} {self.text}"


def checklist_items(body: str | None) -> list[ChecklistItem]:
    """The note's task lines with what a tick needs to name each (the server's own shape)."""
    parsed = [(checked, text) for _number, checked, text in checklist_lines(body)]
    totals: dict[str, int] = {}
    for _checked, text in parsed:
        totals[text] = totals.get(text, 0) + 1
    seen: dict[str, int] = {}
    items: list[ChecklistItem] = []
    for index, (checked, text) in enumerate(parsed):
        items.append(ChecklistItem(index, checked, text, seen.get(text, 0), totals[text]))
        seen[text] = seen.get(text, 0) + 1
    return items


def split_new_note(text: str) -> tuple[str, str] | None:
    """What the editor returned for a new note: the first non-blank line is the title and the
    rest is the body. ``None`` for an empty result (nothing but whitespace).

    The body loses only the blank lines that separate it from the title and its trailing
    whitespace: its first line keeps its indent, which in markdown can be a code block."""
    lines = text.splitlines()
    for number, line in enumerate(lines):
        if line.strip():
            rest = lines[number + 1 :]
            while rest and not rest[0].strip():
                rest.pop(0)
            return line.strip(), "\n".join(rest).rstrip()
    return None


def draw_checklist(body: str) -> str:
    """``body`` with each checklist box drawn as ``☐`` / ``☑`` (only on the lines the server
    counts, so a box inside a code fence stays as typed)."""
    lines = body.splitlines()
    for number, checked, _text in checklist_lines(body):
        match = _CHECKLIST_RE.match(lines[number])
        if match is not None:
            lines[number] = f"{match.group(1)}{'☑' if checked else '☐'}{match.group(3)}"
    return "\n".join(lines)


def first_text_url(text: str, *, base: str) -> str | None:
    """The first http(s) link in a note's body (``o`` in the viewer)."""
    for found in _URL_IN_TEXT.findall(text):
        if (url := safe_http_url(found.rstrip(_URL_TRAILING), base=base)) is not None:
            return url
    return None
