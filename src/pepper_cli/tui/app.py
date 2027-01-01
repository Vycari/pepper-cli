"""The full-screen app: layout, key bindings, and the scheduling around the poll functions.

Everything that talks to the network runs on a worker thread (``pepper_cli.tui.poller``) and
hands plain data back through ``call_from_thread``; the shared state (read marks, the open
topic's rows, the sidebar rows, the rail's ETag) is only touched on the UI thread.

There are five poll loops: ``startup`` (whoami, until it succeeds), ``rail``, ``dm``, ``topic``
(the open topic) and ``publish`` (owed read marks). Posting adds three more that run only on
demand: ``send`` (one room POST at a time, oldest first), ``roster`` (the open room's ``@``
list) and ``turn`` (the streamed Pepper turn). Each is a :class:`_Loop`, and the rules are the
same for all of them:

- At most one request per loop is in flight. ``_run`` is a no-op while one is, so a timer, a
  focus return or a key press can never start a second one.
- A loop's ``generation`` changes only when what it is about changes (switching topics). A
  result from an older generation is dropped. Nothing a worker returns has been committed
  yet, so dropping it loses nothing: the rail's ETag is adopted only when its result is
  applied, and a topic's cursor moves only when its rows are merged.
- Success resets the failure count and arms the next timer at the normal cadence; failure
  counts up and arms the next timer at the backoff delay. A 401 or 426 stops everything.

The ``turn`` loop is the exception to "runs on a Textual worker". A streamed turn can sit in
one read for minutes, and Textual's thread workers run on asyncio's default executor, which
``asyncio.run`` joins on exit: quitting mid-turn would hang until the read timed out. So the
turn runs on its own daemon thread, posts back through :meth:`PepperApp._post` (which drops
everything once the app is closing), and is simply abandoned on quit. It never resends.
The optional update check also runs on a daemon thread, so release lookups cannot delay quit;
it stops trying fallback sources once the app starts closing.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import os
import threading
import time
import uuid
import warnings
import webbrowser
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import quote

import httpx
from rich.console import Group
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult, ScreenStackError, SuspendNotSupported
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Static

from pepper_cli import note_edit, room_create
from pepper_cli import turn as turns
from pepper_cli.api_client import ApiError, ArtifactConflictError, UpgradeRequiredError
from pepper_cli.terminal_text import sanitize_line
from pepper_cli.tui import apps_pane, cards, poller, rows, state, stream
from pepper_cli.tui.apps_pane import AppPane, PaneScroll
from pepper_cli.tui.composer import PLACEHOLDER, Composer, MentionMenu
from pepper_cli.tui.screens import (
    ConfirmScreen,
    InfoScreen,
    JumpScreen,
    NewRoomScreen,
    PickerScreen,
    PromptScreen,
    SplashScreen,
    room_info_text,
)
from pepper_cli.tui.sidebar import Sidebar
from pepper_cli.tui.thread import ThreadScroll, ThreadView

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.driver import Driver
    from textual.timer import Timer
    from textual.widgets import Tree

    from pepper_cli.api_client import (
        ApiClient,
        ArtifactCreateResult,
        ArtifactDetail,
        ArtifactListResponse,
        ChatHistoryEntry,
        DraftCard,
        FeedFrame,
        GroupAppTile,
        GroupList,
        GroupMessage,
        GroupMessagePage,
        GroupRosterMember,
        GroupSummary,
        GroupTopicSummary,
        TodoEntry,
    )
    from pepper_cli.provider.fs import FilesystemProvider

LOGIN_HINT = "Authentication failed (401). Run 'pepper login' to refresh your token."
#: What a request can fail with and be handled by ``_failed``: retried with backoff, or (401,
#: 426) shown as a fatal notice. Anything else is a bug and should surface as a traceback
#: rather than as an endless "offline" banner.
_EXPECTED = (ApiError, UpgradeRequiredError, httpx.RequestError, ValueError, KeyError, TypeError)
#: Feed event kinds that mean a room, a topic or a message changed: the rail is fetched again
#: (an unchanged list is a 304). ``read_state.advanced`` and ``chat.message`` have their own
#: handling; anything else is ignored.
_ROOM_EVENT_KINDS = frozenset(
    {
        "message.created",
        "message.edited",
        "message.deleted",
        "message.link_previews_updated",
        "message.link_cards_updated",
        "mention.created",
        "member.joined",
        "member.removed",
        "member.role_changed",
        "member.room_deleted",
        "group.renamed",
        "group.archived",
        "app.installed",
        "app.uninstalled",
    }
)
#: Loops whose failures put "offline, retrying" in the header.
#: Older pages read, at most, to reach a read cursor that is further back than the newest page.
_OPEN_PAGES_MAX = 20

_LOOPS = ("startup", "rail", "dm", "topic", "publish")
#: On-demand loops. A failed send is not retried by itself (it waits for ``r``), so it does not
#: say "retrying"; the roster retries quietly; the turn reports in the status line.
#: P3 adds one-at-a-time requests started by a key: an older page, a reaction, an edit or
#: delete (``mutate``), a new topic, the room-info card, and a room's full topic rail.
#: How many times one opening of a topic asks again for a card's root after a lost read.
ROOT_RETRIES = 3
_ON_DEMAND = (
    "send",
    "roster",
    "turn",
    "older",
    "react",
    "mutate",
    "newtopic",
    "newroom",
    "info",
    "topics",
    "refresh",
    # The Todos/Notes pane (planning/tui-room-todos-notes.md): ``apps`` reads the open pane's
    # list (and is polled while it is open), ``note`` an open note, ``shelf`` a room's launcher.
    "apps",
    "note",
    "shelf",
    # A todo write from the Todos pane (done, dismiss, reopen, add), one at a time.
    "todo",
    # A note write (new, edit, delete, tick): one at a time, started by a key.
    "notewrite",
    # A conversation card's root older than the loaded page, read by id so its replies nest.
    "roots",
    # The open conversation's full view: its root and replies, newest page then older ones.
    "card",
)
#: Transport failures that mean a turn's request never reached the server, so it is safe to
#: give the text back for the user to send again.
_NOT_SENT = room_create.PRE_SEND_ERRORS
#: Client errors a read-mark PUT will keep getting however often it is retried (no access to
#: the topic any more, the topic is gone, the request is refused). The mark is dropped.
_PUBLISH_PERMANENT = frozenset({400, 403, 404, 409, 410, 422})
#: A skipped refresh target keeps its old body on screen, so the notice must say that rather
#: than claim the row was left out entirely.
_UNREADABLE_REFRESH = "The edited message could not be read and still shows its previous text."


def utcnow() -> datetime:
    """The wall clock, in one place so a test can replace it (or pass ``now=`` to the app)."""
    return datetime.now(UTC)


def _top_line() -> int:
    """The anchor that holds a thread at its first line."""
    return 0


@dataclass
class _Loop:
    """Scheduling state of one poll loop (see the module docstring)."""

    failures: int = 0
    generation: int = 0
    #: The generation of the request in flight, or ``None``.
    in_flight: int | None = None
    timer: Timer | None = None

    @property
    def busy(self) -> bool:
        return self.in_flight is not None and self.in_flight == self.generation

    def stop_timer(self) -> None:
        if self.timer is not None:
            self.timer.stop()
            self.timer = None


#: ``update_version`` after a 426: the flow is open, but the server named no release to print.
UNKNOWN_RELEASE = "unknown"


class PepperApp(App[None]):
    """Terminal client for Pepper's messages: rooms, topics and the Pepper DM."""

    CSS_PATH = "styles.tcss"
    TITLE = "Pepper"
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+n", "next_unread", "Next unread"),
        Binding("ctrl+p", "previous_unread", "Prev unread"),
        Binding("ctrl+b", "toggle_sidebar", "Sidebar"),
        Binding("pageup", "page_up", "Page up", show=False),
        Binding("pagedown", "page_down", "Page down", show=False),
        Binding("slash", "focus_composer", "Compose", show=False),
        # Priority: a focused TextArea would otherwise take Ctrl+K as "delete to line end".
        Binding("ctrl+k", "jump", "Jump", priority=True),
        Binding("i", "room_info", "Room info"),
        Binding("a", "room_apps", "Apps"),
        Binding("N", "new_room", "New room"),
        Binding("f10", "upgrade", "Update"),
        Binding("ctrl+q", "quit_app", "Quit", priority=True),
    ]

    def get_driver_class(self) -> type[Driver]:
        """Textual's driver, except under macOS Terminal.app.

        Terminal.app answers the in-band resize query (mode 2048), which Textual takes as
        leave to switch the mouse to pixel coordinates (mode 1016). Terminal.app ignores 1016
        and keeps reporting cells, so Textual divides cell numbers by the cell's pixel size and
        every click lands near the top-left corner: the composer cannot be clicked. Skipping
        the query keeps the mouse in cells; resizes still arrive by SIGWINCH.
        """
        driver = super().get_driver_class()
        if os.environ.get("TERM_PROGRAM") != "Apple_Terminal":
            return driver
        from textual.drivers.linux_driver import LinuxDriver  # imports termios: POSIX only

        if driver is not LinuxDriver:
            return driver

        class CellMouseDriver(LinuxDriver):
            def _query_in_band_window_resize(self) -> None:
                pass

        return CellMouseDriver

    def __init__(
        self,
        api: ApiClient,
        *,
        provider: FilesystemProvider | None = None,
        open_url: Callable[[str], object] = webbrowser.open,
        now: Callable[[], datetime] | None = None,
        bell: bool = False,
        live: bool = True,
        update_checker: Callable[[], str | None] | None = None,
        splash: str | None = None,
    ) -> None:
        super().__init__()
        #: The fortune for the rare full-screen pepper at start (``whimsy.splash_fortune``);
        #: ``None``, almost always, shows none.
        self._splash = splash
        self._api = api
        #: Ring the terminal bell when the server first reports an unread mention in another
        #: topic (§15 C, opt-in only).
        self._bell = bell
        #: Hands a link to the system browser (``o``); a test passes a recorder.
        self._open_url = open_url
        #: The clock for the "inactive rooms" fold.
        self._now = now or utcnow
        #: The ``--root`` filesystem toolset served to Pepper's client-tool calls, if any.
        self._provider = provider
        self._rail = poller.RailPoller(api)
        #: Follow the person event stream once ``whoami`` has answered (the polls keep running
        #: at a slow rate while it is healthy, and at the normal rate whenever it is not).
        self._live = live
        self._person_stream: stream.PersonStream | None = None
        self._stream_healthy = False
        #: Loops an event asked to run while a request of theirs was already in flight; run
        #: again as soon as that one lands, so the event is not lost behind it.
        self._dirty: set[str] = set()
        self.rooms: list[GroupSummary] = []
        self._groups_loaded = False
        self.groups_enabled = True
        self.groups_degraded = False
        #: Pending unconfirmed ``POST /api/v1/groups`` check:
        #: ``(snapshot_group_ids, name, target_full, deadline_monotonic)``.
        self._pending_create_check: tuple[set[str], str, int, float] | None = None
        #: Last healthy committed rail poll so a deferred pending-create check can replay.
        self._last_rail_update: tuple[GroupList, poller.RailUpdate] | None = None
        #: ``created: false`` responses waiting for a full rail poll to confirm active presence.
        self._pending_created_existing: dict[str, int] = {}
        #: Display names for newly created rooms until the rail lists them (or confirms absence).
        self._provisional_room_names: dict[str, str] = {}
        #: Sidebar key to select once ``refresh_chrome()`` renders it (cleared on user movement).
        self._pending_select_key: str | None = None
        #: Persistent notice left on screen after an unconfirmed room creation.
        self._unconfirmed_notice = ""
        #: The cache of the server's read state: its unread rows and read cursors.
        self.marks = state.ReadMarks()
        self.current = state.PEPPER
        self.store = state.MessageStore()
        self.dm = state.DmTracker()
        #: How many unreadable rows and drafts today's Pepper thread had at the last notice, so
        #: a poll says so once, not on every tick.
        self._dm_unreadable = 0
        #: How many malformed rows the TUI panes had at the last notice, so each pane says so
        #: once per count change, not on every poll tick.
        self._rail_skipped = 0
        self._topic_skipped = 0
        self._refresh_skipped = 0
        #: The held copy each unreadable-refresh warning was raised for. Only a newer readable
        #: copy of that row may clear the warning.
        self._refresh_warned_rows: dict[str, GroupMessage] = {}
        self._todos_skipped = 0
        self._notes_skipped = 0
        self._partial_notices: dict[str, str] = {}
        self._partial_counts: dict[str, int] = {}
        self._partial_notice = ""
        self.manual: dict[str, bool] = {}
        self.show_all: set[str] = set()
        #: Which archived/inactive/other folds are open, and the topic rails read for archived.
        self.folds = state.SidebarFolds()
        #: Rooms opened while another room's topic rail was being read; read next, in order.
        self._topics_waiting: list[str] = []
        self._topics_reading: str | None = None
        #: The message being edited in the composer: ``(conversation, message id)``.
        self.editing: tuple[state.Conversation, str] | None = None
        #: Your groups person id: what ``mentions`` and ``author_person_id`` carry. Not the
        #: core user id (``whoami().user_id``), which never appears in a group payload.
        self.you_person_id: str | None = None
        #: Your core user id (``whoami``): what a todo's ask names people by. The server's
        #: ``TodoPerson.user_id`` is ``users.id``, never a groups person id.
        self.you_user_id: str | None = None
        #: The open Todos/Notes pane, or ``None``. While one is open the thread and the
        #: composer box are hidden (a room's composer would not say where a post lands).
        self.pane: state.AppPaneState | None = None
        #: ``room_id -> (tiles, installed_unavailable)``: a room's launcher, read when first
        #: needed. An unavailable answer is not kept, so the next ask reads it again.
        self._shelves: dict[str, tuple[list[GroupAppTile], bool]] = {}
        self.hour24 = False
        self.loaded_topic = False
        self.fatal: str | None = None
        self._bindings_sig: tuple[object, ...] | None = None
        self._loops = {kind: _Loop() for kind in _LOOPS + _ON_DEMAND}
        self._topic_error: str | None = None
        self._last_input = time.monotonic()
        self._blurred = False
        #: A topic with unread messages is being opened at the person's read cursor (§5.1):
        #: ``_open_cursor`` is where it stood, and the first render that has the rows from
        #: there lands on them and ends the opening. ``_open_pages`` counts the older pages
        #: read to reach the cursor.
        self._opening = False
        #: The rail's unread request has answered once, so unread rows and cursors are known.
        #: A topic whose first page lands before that cannot tell if it is unread: it marks
        #: nothing until the answer arrives (``_opening_deferred``), then decides.
        self._rail_seen = False
        self._opening_deferred = False
        self._open_cursor: datetime | None = None
        self._open_pages = 0
        #: Id of the first message after the cursor: the ``new messages`` divider sits above it
        #: for as long as the topic stays open.
        self._new_from: str | None = None
        #: What the open topic's last render showed, to measure which rows are on screen:
        #: its items, the ``created_at`` of each message item, and the measured line spans.
        self._rendered_items: list[tuple[str | None, Any]] = []
        self._rendered_stamps: dict[str, str] = {}
        self._spans_cache: tuple[int, list[tuple[str, int, int]], int] | None = None
        #: Held rows of the open topic a stream event said changed, to be read again one at
        #: a time (``_refresh_next``): a row on an older page is in no poll's window.
        self._stale_rows: list[str] = []
        #: ``topic_id -> read_through`` the server has acknowledged.
        self._published: dict[str, str] = {}
        self._started = False
        #: Marks still to send, oldest first: ``topic_id -> (conversation, read_through)``.
        self._owed: dict[str, tuple[state.Conversation, str]] = {}
        #: Room messages being posted, from Enter until a poll returns them.
        self.pending = state.PendingSends()
        #: What the composer held for each destination, and the message it quotes.
        self.drafts: dict[state.Conversation, state.Draft] = {}
        #: ``room_id -> roster`` for ``@`` mentions, fetched when a room is first opened.
        self.rosters: dict[str, list[GroupRosterMember]] = {}
        #: Draft ids sent this session, hidden at once rather than at the next history read.
        self.sent_drafts: set[str] = set()
        #: The selected thread row (``msg:<id>``, ``pending:<key>`` or ``fold:<card id>``),
        #: the target of ``r``.
        self.selected: str | None = None
        #: Cards of the open topic whose fold is open (all their replies shown).
        self.expanded_cards: set[str] = set()
        #: Cards the reader is busy with, to the message each was placed at when the hold
        #: began (``cards.settle_holds``): another person's reply does not move them.
        self.card_holds: dict[str, str] = {}
        #: Messages read by id from before the open topic's loaded page (a card's root, or a
        #: reply on the way to it), so replies on the page can nest (``cards.missing_parents``).
        self.fetched_roots: dict[str, GroupMessage] = {}
        #: Ids asked for that way, found or not: each is asked once per opening of a topic.
        self._root_attempts: set[str] = set()
        #: Lost reads (a dropped connection, a 429 or a 5xx) per root id, this opening.
        self._root_failures: Counter[str] = Counter()
        #: ``created_at`` of the replies the last render folded away (a card's earlier replies,
        #: behind its fold line). They were never on screen, so no read mark passes them.
        self._folded_stamps: list[str] = []
        #: The conversation open in full view (its root's id), over the topic; ``None`` in the
        #: topic itself. Its rows as the conversation read gave them, and the cursor for the
        #: page of its replies older than those held (``None`` once there are none).
        self.open_card: str | None = None
        self.card_rows: dict[str, GroupMessage] = {}
        self._card_failures = 0
        self.card_older: str | None = None
        #: Pepper turns, oldest first. At most one is streaming or being checked at a time.
        self.turns: list[state.DmTurn] = []
        #: Every history id a reply frame has named this session. Each new turn's snapshot
        #: holds them, so a dropped turn never takes an earlier turn's reply for its own,
        #: even once that turn is retired before a history read has caught up with it.
        self._answered_ids: set[str] = set()
        #: The DM status line when no turn is running (an error, "no reply yet").
        self.dm_note = ""
        self.update_version: str | None = None
        #: The F10 question and detail; set when the server says this client is too old.
        self._upgrade_prompt: tuple[str, str] | None = None
        #: The release a 426 named, so confirmation runs the reinstall that reaches it.
        self._upgrade_target: str | None = None
        self._upgrade_is_426 = False
        self.upgrade_requested: bool = False
        self._update_checker = update_checker
        #: Set once quitting starts; workers and the turn thread then post nothing back.
        self._quitting = False

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        with Vertical(id="left"):
            yield Sidebar()
            yield Static("", id="subline")
        with Vertical(id="right"):
            yield Static("Pepper · Today", id="header")
            yield Static("", id="notice", classes="empty")
            yield AppPane()
            yield ThreadView()
            with Vertical(id="compose-box"):
                yield Static("", id="dm-status", classes="empty")
                yield Static("", id="quote", classes="empty")
                menu = MentionMenu()
                yield menu
                yield Composer(menu, key_hook=self._composer_key)
        yield Footer()

    @property
    def sidebar(self) -> Sidebar:
        return self.query_one(Sidebar)

    @property
    def thread(self) -> ThreadView:
        return self.query_one(ThreadView)

    @property
    def composer(self) -> Composer:
        return self.query_one(Composer)

    def on_mount(self) -> None:
        self.refresh_chrome()
        self.sidebar.focus()
        self._run("startup")
        self._start_update_check()
        if self._splash is not None:
            self.push_screen(SplashScreen(self._splash))

    # ------------------------------------------------------------------ workers

    def _start[T](
        self,
        kind: str,
        work: Callable[[], T],
        deliver: Callable[[T], None],
        *,
        on_error: Callable[[Exception], bool] | None = None,
    ) -> None:
        """Run ``work`` on a thread; apply its result (or failure) on the UI thread.

        ``on_error`` runs for a non-fatal failure of a current request. It returns True when
        that failure was final for the item and the loop should move on at once instead of
        backing off (the publish loop drops a mark the server will never accept).
        """
        loop = self._loops[kind]
        generation = loop.generation
        loop.in_flight = generation

        def run() -> None:
            try:
                result = work()
            except _EXPECTED as exc:
                self._post(self._failed, kind, exc, generation, on_error)
            else:
                self._post(self._delivered, kind, deliver, result, generation)

        self.run_worker(run, thread=True, group=kind, exit_on_error=True)

    def _post(self, callback: Callable[..., object], *args: Any) -> None:
        """Run ``callback`` on the UI thread, from a worker; dropped once the app is closing.

        ``call_from_thread`` raises once the app's event loop is gone, and a worker (above
        all the turn thread) can outlive it. A result that arrives after quit has nowhere
        to go and nothing waiting on it, so it is dropped rather than raised. The loop can also
        close between the check above and the call, which cancels the call's future: that is
        the same "app is closing" answer, not an error in the worker thread.
        """
        if self._quitting or not self.is_running:
            return
        loop = getattr(self, "_loop", None)
        if loop is None or getattr(loop, "is_closed", lambda: False)():
            return
        if getattr(self, "_closing", False) or getattr(self, "_closed", False):
            return
        with (
            contextlib.suppress(RuntimeError, concurrent.futures.CancelledError),
            warnings.catch_warnings(),
        ):
            warnings.filterwarnings(
                "ignore",
                message=(
                    r"coroutine 'App\.call_from_thread\.<locals>\.run_callback' "
                    r"was never awaited"
                ),
                category=RuntimeWarning,
            )
            self.call_from_thread(callback, *args)

    def exit(self, *args: Any, **kwargs: Any) -> None:
        self._quitting = True
        if self._person_stream is not None:
            self._person_stream.stop()
        super().exit(*args, **kwargs)

    def _finish(self, kind: str, generation: int) -> bool:
        """Clear the in-flight token; True when the result should be applied."""
        loop = self._loops[kind]
        if loop.in_flight == generation:
            loop.in_flight = None
        if not self._mounted():
            return False  # a worker can finish after quit has torn the screen down
        return not self.fatal and generation == loop.generation

    def _mounted(self) -> bool:
        if not self.is_running:
            # Textual's shutdown clears this first, then closes the widgets one by one: a
            # callback queued behind it can find the sidebar still there and the header gone.
            return False
        try:
            if not self.query(Sidebar):
                return False
            # The thread is mounted for the app's whole run, so no thread means teardown has
            # already removed it (#324). One on its way out (#177) still answers a query but
            # has no children to paint.
            threads = self.query(ThreadView)
            return bool(threads) and not any(thread.going for thread in threads)
        except ScreenStackError:
            return False

    def _delivered[T](
        self,
        kind: str,
        deliver: Callable[[T], None],
        result: T,
        generation: int,
    ) -> None:
        if not self._finish(kind, generation):
            return
        self._loops[kind].failures = 0
        if kind == "topic":
            self._topic_error = None
        deliver(result)
        self.refresh_chrome()
        self._schedule(kind)
        if kind in self._dirty:
            self._dirty.discard(kind)
            self._want(kind)

    def _failed(
        self,
        kind: str,
        exc: Exception,
        generation: int,
        on_error: Callable[[Exception], bool] | None,
    ) -> None:
        if not self._finish(kind, generation):
            return
        if isinstance(exc, ApiError) and exc.status == 401:
            self.fail_fatal(LOGIN_HINT)
            return
        if isinstance(exc, UpgradeRequiredError):
            self._upgrade_required(exc)
            return
        if on_error is not None and on_error(exc):
            # The server answered, so the connection is fine: no backoff, no offline banner.
            self._loops[kind].failures = 0
            self.refresh_chrome()
            self._run(kind)
            return
        self._loops[kind].failures += 1
        if kind == "topic" and isinstance(exc, ApiError):
            self._topic_error = "You can't open this topic." if exc.status in (403, 404) else None
        if kind == "rail":
            self._rail.forget_etag()
        self.refresh_chrome()
        self._schedule(kind)

    def fail_fatal(self, message: str) -> None:
        """Stop every loop and wait for a keypress, then exit 1 (§10)."""
        self.fatal = message
        for loop in self._loops.values():
            loop.stop_timer()
        for screen in list(self.screen_stack):
            if isinstance(screen, NewRoomScreen):
                screen.request_close()
        self.refresh_chrome()

    def _upgrade_required(self, exc: UpgradeRequiredError) -> None:
        """A 426: this client must upgrade, so F10 opens the upgrade flow even pinned.

        Unlike the background offer this skips the pin check: the server will refuse every
        request until the client moves, and a pinned install has to be told how (#127).
        """
        from pepper_cli.tui import upgrade_prompt

        if self.fatal:
            return  # an earlier fatal state (the 401 login hint) is the more useful message
        self._upgrade_target = exc.minimum_version
        self._upgrade_is_426 = True
        self._upgrade_prompt = upgrade_prompt(
            exc.message, offer=False, target_version=self._upgrade_target
        )
        # ``update_version`` is what F10 is gated on, but it is also printed as a release
        # number on exit, and this message is a sentence; mark the flow open without one.
        self.update_version = UNKNOWN_RELEASE
        self.fail_fatal(str(exc))

    def on_key(self, event: events.Key) -> None:
        self._last_input = time.monotonic()
        if self.fatal and not isinstance(self.screen, ModalScreen):
            if self.update_version and event.key == "f10":
                return
            event.stop()
            self.exit(return_code=1)

    def _composer_key(self, event: events.Key) -> bool:
        """Every key the composer gets: counts as activity; in the fatal state, exits."""
        self._last_input = time.monotonic()
        if self.fatal:
            if self.update_version and event.key == "f10":
                return False
            self.exit(return_code=1)
            return True
        return False

    def on_mouse_down(self, _event: events.MouseDown) -> None:
        self._last_input = time.monotonic()

    def on_mouse_scroll_down(self, _event: events.MouseScrollDown) -> None:
        self._last_input = time.monotonic()

    def on_mouse_scroll_up(self, _event: events.MouseScrollUp) -> None:
        self._last_input = time.monotonic()

    def on_app_blur(self, _event: events.AppBlur) -> None:
        """Pause the open-topic poll. A request already in flight still lands, but its rows
        are not marked read until focus returns (§6.3: open *and focused* = read). A backoff
        retry stays armed: recovering from a failure does not wait for focus."""
        self._blurred = True
        for kind in ("topic", "apps"):
            loop = self._loops[kind]
            if loop.failures == 0:
                loop.stop_timer()

    def on_app_focus(self, _event: events.AppFocus) -> None:
        self._blurred = False
        self._last_input = time.monotonic()
        if self.query(ThreadView):
            self._note_seen(self.thread.render_id)  # what stayed on screen while away is now seen
        self._poll_now()
        if self.pane is not None:
            self._run("apps")
        if self._stale_rows and self._loops["refresh"].timer is None:
            self._run("refresh")

    # ------------------------------------------------------------------ scheduling

    def _interval(self, kind: str) -> float | None:
        if kind == "newroom":
            return None
        if kind == "apps" and self.pane is None:
            return None  # nothing is polled while no pane is open
        failures = self._loops[kind].failures
        if failures:
            return state.backoff_delay(failures)
        if kind == "rail":
            if (
                self._pending_create_check is not None
                and time.monotonic() <= self._pending_create_check[3]
            ):
                return state.RAIL_INTERVAL
            return state.RAIL_INTERVAL_LIVE if self._stream_healthy else state.RAIL_INTERVAL
        if kind == "dm":
            if any(turn.phase == "checking" for turn in self.turns):
                return state.DM_RECONCILE_INTERVAL
            return state.DM_INTERVAL
        if kind == "topic":
            interval = state.poll_interval(
                time.monotonic() - self._last_input, hidden=self._blurred
            )
            if interval is not None and self._stream_healthy:
                return max(interval, state.TOPIC_INTERVAL_LIVE)
            return interval
        if kind == "apps":
            return None if self._blurred else state.PANE_INTERVAL
        # startup runs once; publish and send run when there is something to send; the
        # roster is fetched when a room opens; the turn runs when one is composed.
        return None

    def _schedule(self, kind: str) -> None:
        """Arm the next run of one loop. Open-topic polling is skipped while blurred (it is
        restarted by focus); the rail and DM keep their slow cadence."""
        loop = self._loops[kind]
        loop.stop_timer()
        # Teardown stops the timers it can see, then closes the queue; a worker that delivers
        # in between would arm a timer nothing stops, left pending after the loop is gone (#204).
        if self.fatal or self._closing or self._closed:
            return
        if kind == "topic" and self.current.is_pepper:
            return
        delay = self._interval(kind)
        if delay is None:
            return
        loop.timer = self.set_timer(delay, lambda: self._run(kind))

    def _run(self, kind: str) -> None:
        """Start one request for ``kind`` now, unless one is already in flight."""
        loop = self._loops[kind]
        if self.fatal or loop.busy:
            return
        loop.stop_timer()
        if kind == "startup":
            self._start(kind, self._load_identity, self._on_identity)
        elif kind == "rail":
            self._start(kind, self._rail.step, self._on_rail)
        elif kind == "dm":
            if self._loops["turn"].busy:
                return  # paused while a turn streams; the turn's end polls (see _turn_ended)
            self._start(kind, lambda: poller.fetch_dm(self._api), self._on_dm)
        elif kind == "publish":
            self._send_next_mark()
        elif kind == "send":
            self._send_next()
        elif kind == "roster":
            self._fetch_roster()
        elif kind == "refresh":
            self._refresh_next()
        elif kind == "turn":
            self._start_turn()
        elif kind == "apps":
            self._read_pane()
        elif kind == "roots":
            self._fetch_roots()
        elif kind == "topic" and not self.current.is_pepper:
            conv = self.current
            reconcile = self.store.next_is_reconcile()
            since = None if reconcile else self.store.since()
            self._start(
                kind,
                lambda: poller.fetch_topic(self._api, conv, since=since),
                lambda page: self._on_topic_page(
                    page, newest=since is None, reconcile=since is None
                ),
            )

    def _poll_now(self) -> None:
        """Focus came back: poll every healthy loop now, except one whose request is already
        in flight (its result will land and re-arm it). A failing loop keeps its backoff, and
        is re-armed if nothing is pending for it. Started only once ``whoami`` has."""
        if not self._started:
            return
        for kind in ("rail", "dm", "topic", "publish"):
            loop = self._loops[kind]
            if loop.failures == 0:
                self._run(kind)
            elif loop.timer is None and not loop.busy:
                self._schedule(kind)

    # ------------------------------------------------------------------ startup

    def _load_identity(self) -> tuple[str | None, bool, str | None]:
        who = self._api.whoami()
        return who.person_id, who.time_format == "24h", who.user_id

    def _on_identity(self, result: tuple[str | None, bool, str | None]) -> None:
        person_id, self.hour24, self.you_user_id = result
        if person_id:
            self._learn_person_id(person_id)
        self._started = True
        self._run("rail")
        self._run("dm")
        self._start_stream()

    # ------------------------------------------------------------------ person stream

    def _start_stream(self) -> None:
        """Follow ``GET /api/v1/groups/events/stream`` (read-state sync phase 4). The stream
        only says *when* to fetch: a message or a read mark moving elsewhere. Every fetch goes
        through the paths the polls already use, and the polls stay armed, slower while the
        stream is healthy."""
        if not self._live or self._person_stream is not None:
            return
        handler = stream.StreamHandler(
            on_frame=lambda frame: self._post(self._on_stream_frame, frame),
            on_live=lambda healthy: self._post(self._on_stream_state, healthy),
            on_resync=lambda: self._post(self._catch_up),
            on_skipped=lambda _frame: self._post(self._on_stream_skipped),
        )
        self._person_stream = stream.PersonStream(self._api, handler)
        self._person_stream.start()

    def _on_stream_state(self, healthy: bool) -> None:
        if healthy == self._stream_healthy:
            return
        self._stream_healthy = healthy
        # The cadence changed (slow while healthy, normal when not): re-arm the loops it
        # governs, unless one is failing (its backoff owns the timer) or has a request out.
        for kind in ("rail", "topic"):
            loop = self._loops[kind]
            if loop.failures == 0 and not loop.busy:
                self._schedule(kind)

    def _want(self, kind: str) -> None:
        """Run ``kind`` now because an event says there is something new. A request already in
        flight may have been issued before the event, so it is run again once it lands."""
        if not self._started or self.fatal:
            return
        if kind == "topic" and self._blurred:
            # Paused like its timer (``on_app_blur``): focus coming back reads the topic once
            # (``_poll_now``), and a reconcile an edit asked for is still pending in the store.
            return
        loop = self._loops[kind]
        if loop.busy:
            self._dirty.add(kind)
        elif loop.failures == 0:
            self._run(kind)

    def _catch_up(self) -> None:
        """One fetch of everything the stream would have said: it just started at the feed's
        head, or the server said the saved position is past it (``cursor_ahead``). A read on
        another device in that gap changed no room's activity, so the rail reads every mark."""
        self._rail.refetch_all()
        for kind in ("rail", "topic", "dm"):
            self._want(kind)

    def _on_stream_skipped(self) -> None:
        """The live stream skipped a frame it could not read: say so, and catch up with one
        fetch, since whatever it carried is not coming again."""
        self.notify("Skipped an unreadable update from the server; refreshing.", timeout=3)
        self._catch_up()

    def _on_stream_frame(self, frame: FeedFrame) -> None:
        kind = frame.kind
        if kind == "chat.message":
            self._want("dm")
            return
        event = frame.payload.get("payload")
        if kind == "read_state.advanced":
            topic_id = self.marks.merge_advanced(event)
            if topic_id is not None and isinstance(event, dict):
                # The server's cursor moved (another device read): a mark still owed for
                # this topic that it has passed is obsolete, and the rail repaints as is.
                raw = event.get("last_read_at")
                stamp, done = state.parse_ts(raw), state.parse_ts(self._published.get(topic_id))
                if isinstance(raw, str) and stamp is not None and (done is None or stamp > done):
                    self._published[topic_id] = raw
                self.marks.settle(self.rooms)
                row = self.marks.unread.get(topic_id)
                if row is not None and row.unread_count > 0:
                    # A partial read: how much is left is the server's to say.
                    self._rail.refetch_all()
                    self._want("rail")
                self.refresh_chrome()
            return
        if kind not in _ROOM_EVENT_KINDS:
            return  # additive API: a kind this client does not know is not an error
        self._want("rail")
        if kind in ("app.installed", "app.uninstalled"):
            # The room's launcher changed: the next ``a``, ``/todo`` or ``/notes`` reads it again,
            # and a read already in flight (from before the change) is dropped, not cached.
            self._loops["shelf"].generation += 1
            group_id = frame.payload.get("group_id")
            if isinstance(group_id, str):
                self._shelves.pop(group_id, None)
            else:
                self._shelves.clear()
        if kind.startswith("message.") and self.current.topic_id is not None:
            topic_id = event.get("topic_id") if isinstance(event, dict) else None
            message_id = event.get("message_id") if isinstance(event, dict) else None
            held = isinstance(message_id, str) and self._held_row(message_id) is not None
            if kind != "message.created" and topic_id == self.current.topic_id and held:
                # A row held here, maybe from an older page no poll re-reads: read it again
                # by itself. Paused like the topic poll while blurred; focus reads it.
                if message_id not in self._stale_rows:
                    self._stale_rows.append(message_id)
                if self._loops["refresh"].failures == 0:
                    self._run("refresh")
                return
            if kind != "message.created":
                # An edit, delete or preview changes a row the since-fetch will not return.
                self.store.expect_reconcile()
            if topic_id in (None, self.current.topic_id):
                self._want("topic")

    # ------------------------------------------------------------------ results

    def _learn_person_id(self, person_id: str) -> None:
        """Keep your person id for the session."""
        if self.you_person_id is not None:
            return
        self.you_person_id = person_id

    def _learn_from_messages(self, messages: list[GroupMessage]) -> None:
        """Until whoami carries ``person_id``: your own message names you."""
        if self.you_person_id is not None:
            return
        for m in messages:
            if m.is_you and m.author_person_id:
                self._learn_person_id(m.author_person_id)
                return

    def _force_rail_refresh(self) -> int:
        """Request an immediate full 200 rail poll, overriding backoff and any in-flight poll."""
        target = self._rail.refetch_all()
        loop = self._loops["rail"]
        loop.failures = 0
        loop.stop_timer()
        if loop.busy:
            self._dirty.add("rail")
        else:
            self._run("rail")
        return target

    def _on_rail(self, update: poller.RailUpdate) -> None:
        self._rail.commit(update)
        groups = update.groups
        if groups is None:
            return
        self._groups_loaded = True
        self.groups_enabled = groups.enabled
        self.groups_degraded = groups.degraded
        if groups.enabled and not groups.degraded:
            self._apply_groups(groups, update)
        else:
            self._last_rail_update = None

    def _apply_groups(self, groups: GroupList, update: poller.RailUpdate) -> None:
        had = self.marks.mentioned_topics(self.rooms) if self._bell else set()
        self.rooms = groups.groups
        self._note_pane_skipped(groups.skipped, "_rail_skipped", "the sidebar")
        self.marks.merge_unread(
            update.unread,
            update.server_marks,
            total=update.unread_total,
            snapshot=update.unread_answered,
        )
        self.marks.settle(self.rooms)
        # Only an unread answer (or a server with no such route) releases a deferred opening: a
        # rail whose unread request failed says nothing about what is unread, and a later poll
        # asks again.
        if update.unread_answered or update.unread_missing:
            self._rail_seen = True
        if self._rail_seen and self._opening_deferred:
            self._resume_opening()
        if self._bell and (self.marks.mentioned_topics(self.rooms) - had - {self.current.topic_id}):
            self.bell()
        present_ids = {r.group_id for r in self.rooms}
        for gid in list(self._provisional_room_names):
            if gid in present_ids:
                del self._provisional_room_names[gid]
        if update.full and getattr(groups, "skipped", 0) == 0:
            for gid, target_full in list(self._pending_created_existing.items()):
                if update.full >= target_full:
                    del self._pending_created_existing[gid]
                    if gid not in present_ids:
                        self._provisional_room_names.pop(gid, None)
                        if self.current.room_id == gid:
                            self._pending_select_key = None
                        self.notify(
                            "That conversation already existed, but isn't in your active room list "
                            "(it may be archived).",
                            markup=False,
                        )
        self._last_rail_update = (groups, update)
        self._reconcile_pending_create(groups, update)

    def _reconcile_pending_create(self, groups: GroupList, update: poller.RailUpdate) -> None:
        if self._pending_create_check is None:
            return
        snapshot_ids, name, target_full, deadline = self._pending_create_check
        if time.monotonic() > deadline:
            self._pending_create_check = None
            return
        if self._loops["newroom"].busy:
            return
        if groups.degraded or update.full < target_full or getattr(groups, "skipped", 0) > 0:
            return
        folded_name = name.strip().casefold()
        matches = [
            r
            for r in self.rooms
            if r.group_id not in snapshot_ids and r.display_name.strip().casefold() == folded_name
        ]
        if not matches:
            if target_full:
                self._pending_create_check = (snapshot_ids, name, 0, deadline)
            return
        self._pending_create_check = None
        self._unconfirmed_notice = ""
        safe_name = sanitize_line(name)
        in_input_or_modal = isinstance(self.screen, ModalScreen) or self.focused is self.composer
        if len(matches) == 1:
            match = matches[0]
            if in_input_or_modal:
                self.notify(
                    f"A new room named {safe_name!r} appeared in the sidebar.",
                    markup=False,
                )
            else:
                self.push_screen(
                    ConfirmScreen(
                        f"Open the new room {safe_name!r}?",
                        detail=(
                            "A matching room appeared in the sidebar after the unconfirmed create."
                        ),
                    ),
                    lambda ok: self._open_matched_room(match) if ok else None,
                )
            return
        if in_input_or_modal:
            self.notify(
                f"{len(matches)} new rooms named {safe_name!r} appeared in the sidebar.",
                markup=False,
            )
            return
        choices = [(r.group_id, f"{r.display_name} ({r.group_id})") for r in matches]
        by_id = {r.group_id: r for r in matches}
        self.push_screen(
            PickerScreen(f"Multiple rooms named {safe_name!r}", choices),
            lambda gid: self._open_matched_room(by_id[gid]) if gid and gid in by_id else None,
        )

    def _reconcile_pending_create_after_settle(self) -> None:
        """Replay a deferred pending-create check once a non-creating room attempt settles."""
        if self._pending_create_check is None:
            return
        last = self._last_rail_update
        if last is not None:
            groups, update = last
            self._reconcile_pending_create(groups, update)
        if self._pending_create_check is None:
            return
        target_full = self._pending_create_check[2]
        if last is None or last[1].full == 0 or target_full > 0:
            self._force_rail_refresh()

    def _open_matched_room(self, room: GroupSummary) -> None:
        self.manual[room.group_id] = True
        recent = state.topics_by_recency(room)
        topic_id = (
            recent[0].topic_id if recent else (room.topics[0].topic_id if room.topics else None)
        )
        self.open_conversation(state.Conversation(room.group_id, topic_id))
        if topic_id is not None:
            self.call_after_refresh(self.composer.focus)
        else:
            self.notify(
                f"Opened {sanitize_line(room.display_name)!r}, which has no topics yet.",
                markup=False,
            )

    def _refresh_next(self) -> None:
        """Read the next changed row again: the window around it (``at``), from which only
        that row is kept. A malformed neighbour is skipped instead of failing the refresh, so
        one bad row cannot hold the queue; a transport or server failure still retries the row
        with backoff. One in flight; each delivery asks for the next. Paused like the topic poll
        while blurred (a retry's timer included): focus starts it again."""
        if self._blurred:
            return
        conv = self.current
        while self._stale_rows:
            message_id = self._stale_rows.pop(0)
            if self._held_row(message_id) is not None and conv.room_id and conv.topic_id:
                break
        else:
            return
        room_id, topic_id = conv.room_id, conv.topic_id
        self._start(
            "refresh",
            lambda: self._api.list_group_messages(
                room_id, topic_id, at=message_id, skip_bad_rows=True
            ),
            lambda page: self._refreshed(message_id, page),
            on_error=lambda exc: self._refresh_failed(message_id, exc),
        )

    def _refreshed(self, message_id: str, page: GroupMessagePage) -> None:
        """Apply a refresh, and say so when the target itself could not be read."""
        fresh = [m for m in page.messages if m.id == message_id]
        if fresh:
            self._clear_refresh_notice(message_id)
            self._patch_row(message_id, lambda rows: rows.add(fresh))
        elif page.permalink_target_missing:
            # gone for good: show its tombstone
            self._clear_refresh_notice(message_id)
            self._patch_row(message_id, lambda rows: rows.apply_delete(message_id, {}))
        elif page.skipped:
            # A skipped neighbour is harmless once the target is patched, but a skipped target
            # leaves the old body on screen. Keep the queue moving, and do not call that success.
            self._warn_unreadable_refresh(message_id)
        self._render_topic(new_rows=0, reset=False)
        self._run("refresh")

    def _refresh_failed(self, message_id: str, exc: Exception) -> bool:
        """A refusal (the topic can no longer be read) drops the row: the queue moves on and
        the next reconcile of the newest page covers what it can. Anything else retries the
        row first, with backoff."""
        if isinstance(exc, ApiError) and exc.status in _PUBLISH_PERMANENT:
            self.store.expect_reconcile()
            return True
        self._stale_rows.insert(0, message_id)
        return False

    def _on_dm(self, history: list[ChatHistoryEntry]) -> None:
        self._note_dm_unreadable(history)
        # Your own pane sits over the DM without showing it: only the replies its strip
        # carries count as seen there; anything else still lights the dot (design §6.6).
        pane = self.pane
        seen: set[str] = set()
        if pane is not None and pane.owner is None:
            entries = {entry.id: entry for entry in history}
            seen = {rid for turn in pane.exchanges if (rid := turn.reply_id(entries))}
        new_ids = self.dm.update(
            history, is_open=self.current.is_pepper and pane is None, seen=seen
        )
        self._settle_turns()
        if self.current.is_pepper:
            self._render_dm(new_rows=len(new_ids), reset=False)

    def _note_dm_unreadable(self, history: list[ChatHistoryEntry]) -> None:
        """Say, once per change, that the thread had rows or drafts it could not read. The
        rest of the thread still shows; those are left out (``ApiClient.chat_history``)."""
        unreadable = getattr(history, "skipped", 0) + sum(e.skipped_drafts for e in history)
        if unreadable > self._dm_unreadable:
            self.notify(
                f"{unreadable} item(s) in today's Pepper thread could not be read and are not "
                "shown.",
                severity="warning",
                timeout=4,
            )
        self._dm_unreadable = unreadable

    def _skip_scope(self, attr: str) -> str:
        """The pane or conversation a skipped-row notice belongs to."""
        if attr == "_rail_skipped":
            return "rail"
        current = getattr(self, "current", None)
        pane = getattr(self, "pane", None)
        if attr == "_topic_skipped" and current is not None:
            return f"topic:{state.sidebar_key(current)}"
        if pane is not None:
            return f"pane:{pane.key}"
        return attr

    def _refresh_notice_scope(self, message_id: str) -> str:
        """The notice key for one stale row's unreadable refresh."""
        current = getattr(self, "current", None)
        if current is None:
            return "_refresh_skipped"
        return f"refresh:{state.sidebar_key(current)}:{message_id}"

    def _warn_unreadable_refresh(self, message_id: str) -> None:
        """Warn, remembering the held copy that a later read must replace."""
        scope = self._refresh_notice_scope(message_id)
        held = self._held_row(message_id)
        if held is not None:
            self._refresh_warned_rows[scope] = held
        self._note_pane_skipped(
            1, "_refresh_skipped", "this message", scope=scope, text=_UNREADABLE_REFRESH
        )

    def _clear_refresh_notice(self, message_id: str) -> None:
        """Clear one message's unreadable-refresh notice after its row was read."""
        scope = self._refresh_notice_scope(message_id)
        self._refresh_warned_rows.pop(scope, None)
        self._note_pane_skipped(
            0,
            "_refresh_skipped",
            "this message",
            scope=scope,
            text=_UNREADABLE_REFRESH,
        )

    def _clear_refresh_notices_from_rows(self, messages: list[GroupMessage]) -> None:
        """Clear warnings only where a parsed row proves the old text is gone."""
        for message in messages:
            scope = self._refresh_notice_scope(message.id)
            warned = self._refresh_warned_rows.get(scope)
            if warned is None or state.is_stale_copy(message, warned):
                continue
            # An unrelated field, such as a reaction, does not replace the text the warning
            # describes. The body or the deleted state has to change.
            if message.raw_body == warned.raw_body and message.is_deleted == warned.is_deleted:
                continue
            self._clear_refresh_notice(message.id)

    def _refresh_partial_notice(self) -> None:
        """Show only the partial notices that apply to what the user is looking at."""
        notices = getattr(self, "_partial_notices", None)
        if not isinstance(notices, dict):
            self._partial_notice = ""
            return
        if not hasattr(self, "current") or not hasattr(self, "pane"):
            self._partial_notice = " ".join(notices.values())
            return
        parts = []
        rail = notices.get("rail")
        if rail:
            parts.append(rail)
        pane = getattr(self, "pane", None)
        if pane is not None:
            pane_notice = notices.get(f"pane:{pane.key}")
            if pane_notice:
                parts.append(pane_notice)
        else:
            current = getattr(self, "current", None)
            if current is not None:
                key = state.sidebar_key(current)
                topic_notice = notices.get(f"topic:{key}")
                if topic_notice:
                    parts.append(topic_notice)
                prefix = f"refresh:{key}:"
                refresh_notices = [
                    notice for scope, notice in notices.items() if scope.startswith(prefix)
                ]
                if refresh_notices:
                    # The records stay per message so each one can clear on its own. The banner
                    # shows one sentence, with a count when more than one row is unreadable.
                    if len(refresh_notices) == 1:
                        parts.append(refresh_notices[0])
                    else:
                        parts.append(
                            f"{len(refresh_notices)} edited messages could not be read and "
                            "still show their previous text."
                        )
        self._partial_notice = " ".join(parts)

    def _note_pane_skipped(
        self,
        skipped: int,
        attr: str,
        label: str,
        *,
        text: str | None = None,
        scope: str | None = None,
    ) -> None:
        """Say, once per count change, that a TUI read left out malformed rows.

        The count and the persistent notice are scoped to the conversation, pane, or row they
        describe, so a warning never follows the user somewhere unrelated. ``text`` replaces the
        default wording when the old row is still on screen rather than omitted. ``scope`` names
        one row's warning instead of the surrounding pane.
        """
        skip_scope = getattr(self, "_skip_scope", None)
        target_scope = scope or (skip_scope(attr) if callable(skip_scope) else attr)
        counts = getattr(self, "_partial_counts", None)
        had_counts = isinstance(counts, dict)
        if not had_counts:
            counts = {}
            self._partial_counts = counts
        last = counts.get(target_scope, 0 if had_counts else getattr(self, attr, 0))
        message = text or f"{skipped} item(s) could not be read and are not shown in {label}."
        if skipped > last:
            self.notify(message, severity="warning", timeout=4)
        setattr(self, attr, skipped)
        counts[target_scope] = skipped
        notices = getattr(self, "_partial_notices", None)
        if not isinstance(notices, dict):
            notices = {}
            self._partial_notices = notices
        if skipped > 0:
            notices[target_scope] = message
        else:
            notices.pop(target_scope, None)
        refresh_partial = getattr(self, "_refresh_partial_notice", None)
        if callable(refresh_partial):
            refresh_partial()
        else:
            self._partial_notice = " ".join(notices.values())

    def _on_topic_page(
        self, page: GroupMessagePage, *, newest: bool = False, reconcile: bool = False
    ) -> None:
        """A poll's page.

        ``newest`` keeps its existing meaning (a read of the newest page, which moves
        ``next_before``). ``reconcile`` is the separate full-reconcile signal. In the
        topic poll, ``reconcile`` is true exactly when ``since is None``; ``newest`` is
        retained for compatibility and implies the same newest-page read.
        """
        if newest or reconcile:
            self.store.note_newest_page(page.next_before)
        # An incremental poll can omit a malformed row from its window without proving the
        # topic is complete. Keep that partial state until a full reconcile reports zero.
        if reconcile or page.skipped > 0:
            self._note_pane_skipped(page.skipped, "_topic_skipped", "this topic")
        # Any poll can clear a warning, but only when the parsed row differs from the old copy
        # the warning was raised for and is not an older version of it. A late pre-edit read
        # brings back the same old copy, so it cannot clear the warning it predates.
        self._clear_refresh_notices_from_rows(page.messages)
        self._on_topic(page.messages)

    def _on_topic(self, messages: list[GroupMessage]) -> None:
        self._learn_from_messages(messages)
        new_ids = self.store.add(messages)
        # A send the poll has now returned is the store's row from here on; a selection on
        # its pending row is dropped with it.
        for key in self.pending.confirm(self.current, self.store.rows):
            if self.selected == f"pending:{key}":
                self.selected = None
        fresh = [m for m in messages if m.id in new_ids and not m.is_you]
        first = not self.loaded_topic
        self.loaded_topic = True
        if first:
            self._begin_opening()
        self._render_topic(new_rows=len(fresh), reset=first)
        self._fetch_roots()
        if not self._blurred:
            # Every mark waits for its guarded scroll to land (``Landed``): a pinned poll
            # the reader interrupts restores its cue, and those rows must stay unread.
            self._run("publish")

    # ------------------------------------------------------------------ rendering

    def _render_dm(self, *, new_rows: int, reset: bool) -> None:
        self.thread.show(
            rows.dm_renderable(
                self.dm.ordered(),
                hour24=self.hour24,
                provisional=self._provisional(),
                sent_drafts=self.sent_drafts,
            ),
            new_rows=new_rows,
            reset=reset,
        )
        self._paint_dm_status()

    def _provisional(self) -> list[tuple[str, str, str]]:
        """The turns of this session that today's history does not show yet."""
        out: list[tuple[str, str, str]] = []
        entries = self.dm.entries
        for turn in self.turns:
            if not turn.user_landed(entries):
                label = {"queued": "waiting to send", "streaming": "sending…"}.get(turn.phase, "")
                out.append(("user", turn.text, label))
            if turn.reply is not None and not turn.reply_landed(entries):
                out.append(("assistant", turn.reply, ""))
        return out

    def _takes_cards(self) -> bool:
        """Whether the open topic draws conversation cards: any room topic but a bridged
        thread (``dedicated_conversation``), whose messages stay plain rows."""
        conv = self.current
        if conv.is_pepper or conv.topic_id is None:
            return False
        room = next((r for r in self.rooms if r.group_id == conv.room_id), None)
        topic = (
            next((t for t in room.topics if t.topic_id == conv.topic_id), None) if room else None
        )
        return not (topic is not None and topic.dedicated_conversation)

    def _stream(self) -> cards.Stream:
        """The open topic as cards and plain rows, with the cards the reader is busy with held
        in place (the holds are settled here, so every caller sees the same layout)."""
        messages = self._with_fetched_roots()
        takes = self._takes_cards()
        # A root read by id that has since joined the loaded rows (an older page brought it) is
        # an ordinary row again: it is drawn from the store and placed by the usual rule.
        fetched = {mid for mid in self.fetched_roots if mid not in self.store.rows}
        laid = cards.build_stream(
            messages, takes_cards=takes, holds=self.card_holds, fetched=fetched
        )
        selected = self.selected or ""
        if selected.startswith("fold:"):
            selected = selected.removeprefix("fold:")
        elif selected.startswith("msg:"):
            selected = selected.removeprefix("msg:")
        else:
            selected = ""
        busy = cards.hold_ids(laid, selected=selected or None, replying_to=self._draft().quote_id)
        holds = cards.settle_holds(self.card_holds, busy, laid.placement)
        if holds != self.card_holds:
            self.card_holds = holds
            laid = cards.build_stream(messages, takes_cards=takes, holds=holds, fetched=fetched)
        return laid

    def _held_row(self, message_id: str) -> GroupMessage | None:
        """A message drawn in the open topic: a loaded row, a root read by id, or a row the
        open conversation's own read gave."""
        return (
            self.store.rows.get(message_id)
            or self.fetched_roots.get(message_id)
            or self.card_rows.get(message_id)
        )

    def _patch_row(self, message_id: str, change: Callable[[state.MessageStore], object]) -> None:
        """Apply ``change`` to the row ``message_id`` wherever it is held. A root read by id is
        changed in place, outside the loaded rows, so it never moves the poll cursor or the
        start of older pages. The same holds for a row the open conversation's read gave."""
        others = [held for held in (self.fetched_roots, self.card_rows) if message_id in held]
        if message_id in self.store.rows or not others:
            change(self.store)
        for held in others:
            side = state.MessageStore(rows={message_id: held[message_id]})
            change(side)
            if (row := side.rows.get(message_id)) is not None:
                held[message_id] = row

    def _card_messages(self) -> list[GroupMessage]:
        """The open conversation's rows: what its own read gave, and every row of the topic
        whose chain of parents reaches its root (so a reply the poll brings shows at once)."""
        root = self.open_card
        # One copy per message, the newest version: a later edit or a delete wins whichever
        # read brought it (a copy as new as another is taken from the loaded rows).
        held: dict[str, GroupMessage] = {}
        for source in (self.fetched_roots, self.card_rows, self.store.rows):
            for mid, m in source.items():
                if mid not in held or not state.is_stale_copy(m, held[mid]):
                    held[mid] = m
        out: list[GroupMessage] = []
        for m in held.values():
            if m.id in self.card_rows:
                out.append(m)  # the conversation's own read: it is in it, parent loaded or not
                continue
            node, seen = m, set()
            while node.parent_message_id and node.id not in seen and node.id != root:
                seen.add(node.id)
                parent = held.get(node.parent_message_id)
                if parent is None:
                    break
                node = parent
            if node.id == root:
                out.append(m)
        return sorted(
            out,
            key=lambda m: (state.parse_ts(m.created_at) or datetime.min.replace(tzinfo=UTC), m.id),
        )

    def _card_items(self) -> list[tuple[str | None, Any]]:
        """The full view: the open conversation as one card with every reply shown."""
        messages = self._card_messages()
        if not any(m.id == self.open_card for m in messages):
            return [(None, Text("Loading…", style="dim"))]
        # A reply whose parent is on an older page not read yet still belongs here: it is
        # drawn in the conversation, with its quote line saying what it answers.
        ids = {m.id for m in messages}
        orphans = {
            m.id: m
            for m in messages
            if m.id != self.open_card and m.parent_message_id and m.parent_message_id not in ids
        }
        laid = cards.build_stream(
            [
                replace(m, parent_message_id=self.open_card) if m.id in orphans else m
                for m in messages
            ],
            takes_cards=True,
        )
        laid.entries = [
            replace(
                e,
                replies=[
                    replace(r, message=orphans[r.message.id], to_card=False)
                    if r.message.id in orphans
                    else r
                    for r in e.replies
                ],
            )
            for e in laid.entries
            if isinstance(e, cards.Card) and e.id == self.open_card
        ]
        older = (
            [(None, Text("↑ earlier replies load as you scroll up", style="dim italic"))]
            if self.card_older
            else []
        )
        return older + rows.thread_items(
            messages,
            you_id=self.you_person_id,
            pending=[
                p
                for p in self.pending.in_conversation(self.current)
                if cards.card_of(laid, p.parent_id) is not None
            ],
            selected=self.selected,
            stream=laid,
            full_view=True,
        )

    def _open_card_title(self) -> str:
        root = next((m for m in self._card_messages() if m.id == self.open_card), None)
        if root is None:
            return "Conversation"
        return (
            cards.note_comment_face(root) if cards.is_note_comment(root) else cards.face(root)
        ).title

    def _open_card(self, card_id: str) -> None:
        """Open one conversation in full view, over the topic."""
        draft = self._draft()
        if draft.quote_id is not None and cards.card_of(self._stream(), draft.quote_id) != card_id:
            # A quote left from another conversation would send the reply there, not into the
            # one on screen: it is dropped.
            draft.quote_id, draft.quote_name, draft.quote_text = None, "", ""
        self.open_card, self.card_rows, self.card_older = card_id, {}, None
        self._card_failures = 0
        self.selected = f"msg:{card_id}"
        loop = self._loops["card"]
        loop.generation += 1
        self._render_topic(new_rows=0, reset=True)
        self._paint_quote()
        self.refresh_chrome()
        self._read_card(before=None)

    def _close_card(self) -> None:
        """Back to the topic, with the conversation's card selected and on screen."""
        card_id = self.open_card
        self.open_card, self.card_rows, self.card_older = None, {}, None
        self._loops["card"].generation += 1
        self.selected = f"msg:{card_id}" if card_id else None
        self._render_topic(new_rows=0, reset=True)
        self._reveal_selected()
        self._paint_quote()
        self.refresh_chrome()

    def _read_card(self, *, before: str | None) -> None:
        conv, root = self.current, self.open_card
        if root is None or conv.is_pepper or self._loops["card"].busy:
            return
        self._start(
            "card",
            lambda: poller.fetch_conversation(self._api, conv, root, before=before),
            lambda page: self._got_card(page, older=before is not None),
            on_error=lambda exc: self._card_failed(root, before, exc),
        )

    def _card_failed(self, root: str, before: str | None, exc: Exception) -> bool:
        """A conversation read failed. A lost connection, a 429 or a 5xx is asked again after
        a backoff, up to :data:`ROOT_RETRIES` times; anything else, or the last retry, says
        so (Esc goes back, Enter on the card asks again)."""
        transient = isinstance(exc, httpx.RequestError) or (
            isinstance(exc, ApiError) and (exc.status >= 500 or exc.status == 429)
        )
        self._card_failures += 1
        if not transient or self._card_failures > ROOT_RETRIES:
            return self._action_failed("open this conversation", exc)
        generation = self._loops["card"].generation

        def again() -> None:
            if self.open_card == root and self._loops["card"].generation == generation:
                self._read_card(before=before)

        self.set_timer(state.backoff_delay(self._card_failures), again)
        return True

    def _got_card(self, page: GroupMessagePage, *, older: bool) -> None:
        # A card can hold the only copy of a message. Apply the same freshness rule as a topic
        # poll before card_rows takes the new copy, so the warning is compared with the row it
        # was raised for rather than with what this read is about to install.
        self._clear_refresh_notices_from_rows(page.messages)
        self._learn_from_messages(page.messages)
        for m in page.messages:
            held = self.card_rows.get(m.id)
            if held is None or not state.is_stale_copy(m, held):
                self.card_rows[m.id] = m  # a late page never undoes a newer edit or a delete
        self.card_older = page.next_before
        self._render_topic(new_rows=0, reset=not older, prepended=older)

    def _with_fetched_roots(self) -> list[GroupMessage]:
        """The open topic's rows with the roots read by id before them, in time order."""
        rows_held = self.store.ordered()
        extra = [m for mid, m in self.fetched_roots.items() if mid not in self.store.rows]
        if not extra:
            return rows_held
        return sorted(
            [*extra, *rows_held],
            key=lambda m: (state.parse_ts(m.created_at) or datetime.min.replace(tzinfo=UTC), m.id),
        )

    def _fetch_roots(self) -> None:
        """Read, one at a time, the next message a reply on the page needs to reach its card."""
        conv = self.current
        loop = self._loops["roots"]
        if conv.is_pepper or conv.room_id is None or conv.topic_id is None or loop.busy:
            return
        if not self._takes_cards():
            # A bridged thread draws its replies as plain rows: a root read here would never
            # be shown. (A note comment there whose root is older than the page is a plain row
            # too, like everything else in that topic.)
            return
        missing = cards.missing_parents(
            self.store.ordered(), held=self.fetched_roots, attempted=self._root_attempts
        )
        if not missing:
            return
        target = missing[0]
        self._root_attempts.add(target)
        room, topic = conv.room_id, conv.topic_id
        self._start(
            "roots",
            lambda: self._api.list_group_messages(room, topic, at=target, limit=1),
            lambda page, target=target: self._got_root(target, page),
            on_error=lambda exc, target=target: self._root_failed(target, exc),
        )

    def _root_failed(self, target: str, exc: Exception) -> bool:
        """A root read failed. The loop always moves on to the next root at once (True), so one
        root that keeps failing never holds up the others. A refusal (a 4xx but 429) or an
        answer that would not parse is final: its replies stay plain rows. A lost connection,
        a 429 or a 5xx is not: the root is asked again after a backoff, up to
        :data:`ROOT_RETRIES` times in one opening of the topic."""
        transient = isinstance(exc, httpx.RequestError) or (
            isinstance(exc, ApiError) and (exc.status >= 500 or exc.status == 429)
        )
        if not transient:
            return True
        self._root_failures[target] += 1
        failures = self._root_failures[target]
        if failures > ROOT_RETRIES:
            return True
        conv = self.current

        def again() -> None:
            if self.current != conv or target in self.fetched_roots:
                return  # another topic is open now, or the root arrived some other way
            self._root_attempts.discard(target)
            self._fetch_roots()

        self.set_timer(state.backoff_delay(failures), again)
        return True

    def _got_root(self, target: str, page: GroupMessagePage) -> None:
        found = next((m for m in page.messages if m.id == target), None)
        if found is not None and found.id not in self.store.rows:
            self.fetched_roots[found.id] = found
            self._render_topic(new_rows=0, reset=False)
        self._fetch_roots()

    def _topic_items(self) -> list[tuple[str | None, Any]]:
        if self.open_card is not None:
            return self._card_items()
        laid = self._stream()
        self._keep_selected_unfolded(laid)
        self._folded_stamps = [
            reply.message.created_at
            for entry in laid.entries
            if isinstance(entry, cards.Card)
            for reply in entry.replies[: entry.shown(expanded=entry.id in self.expanded_cards)[0]]
        ]
        return rows.thread_items(
            self.store.ordered(),
            you_id=self.you_person_id,
            pending=self.pending.in_conversation(self.current),
            selected=self.selected,
            new_before=self._new_from,
            stream=laid,
            expanded=self.expanded_cards,
        )

    def _keep_selected_unfolded(self, laid: cards.Stream) -> None:
        """A newer reply never pushes the selected reply behind its card's fold: the fold
        opens instead, so the selection stays where the reader left it."""
        selected = (self.selected or "").removeprefix("msg:")
        card_id = cards.card_of(laid, selected) if self.selected else None
        if card_id is None or card_id in self.expanded_cards:
            return
        card = next(
            (e for e in laid.entries if isinstance(e, cards.Card) and e.id == card_id), None
        )
        if card is None:
            return
        hidden = card.shown(expanded=False)[0]
        if any(reply.message.id == selected for reply in card.replies[:hidden]):
            self.expanded_cards.add(card_id)

    def _below_folded(self, through: str | None, cursor: datetime | None) -> str | None:
        """``through``, or the newest held row older than the first reply a fold hides that is
        newer than ``cursor``: a read mark never claims a reply the reader has not opened."""
        stamp = state.parse_ts(through) if through is not None else None
        if stamp is None:
            return through
        hidden = [
            moment
            for raw in self._folded_stamps
            if (moment := state.parse_ts(raw)) is not None and (cursor is None or moment > cursor)
        ]
        if not hidden or stamp < min(hidden):
            return through
        floor = min(hidden)
        best: tuple[datetime, str] | None = None
        for m in self.store.ordered():
            moment = state.parse_ts(m.created_at)
            if moment is not None and moment < floor and (best is None or moment > best[0]):
                best = (moment, m.created_at)
        return best[1] if best else None

    def _begin_opening(self) -> None:
        """A topic's first page landed: open it at the read cursor if it has unread messages.

        The cursor is the server's, as the rail last said it, and the topic must be unread by
        the server's count: a topic with no cursor, or nothing unread, opens at the foot
        (§5.1 "Where a topic opens"; first sight never marks, §5.3).
        """
        self._opening, self._open_cursor, self._open_pages = False, None, 0
        self._new_from = None
        self._opening_deferred = False
        topic_id = self.current.topic_id
        if self.current.is_pepper or topic_id is None:
            return
        if not self._rail_seen:
            self._opening_deferred = True  # decided when the rail's unread answer lands
            return
        row, cursor = self.marks.unread.get(topic_id), self.marks.marks.get(topic_id)
        if row is not None and row.unread_count > 0 and cursor is not None:
            self._opening, self._open_cursor = True, cursor

    def _resume_opening(self) -> None:
        """The rail's unread answer landed for a topic whose first page came first: decide now,
        before any mark (every mark path stands down while it was deferred)."""
        self._opening_deferred = False
        if not self.loaded_topic or not self.query(ThreadView):
            return
        self._begin_opening()
        if self._opening:
            self._render_topic(new_rows=0, reset=True)
        else:
            self._note_viewed(render_id=self.thread.render_id, through=self.thread.through)
            self._run("publish")

    def _cursor_gap(self, cursor: datetime | None) -> bool:
        """Messages between ``cursor`` and the oldest row held may exist: an older page is
        still to read and the oldest row held is already past the cursor. A mark may not
        claim across that gap, as it was never on screen."""
        if not self.store.has_older:
            return False
        stamps = [parse for m in self.store.ordered() if (parse := state.parse_ts(m.created_at))]
        return bool(stamps) and (cursor is None or stamps[0] > cursor)

    def _first_after(self, cursor: datetime) -> str | None:
        for message in self.store.ordered():
            stamp = state.parse_ts(message.created_at)
            if stamp is not None and stamp > cursor:
                return message.id
        return None

    def _render_topic(self, *, new_rows: int, reset: bool, prepended: bool = False) -> None:
        if not self.loaded_topic:
            self.thread.show(Text("Loading…", style="dim"), reset=True)
            return
        anchor = None
        chase = False
        if reset and self._opening and self._open_cursor is not None:
            if self._cursor_gap(self._open_cursor) and self._open_pages < _OPEN_PAGES_MAX:
                # The cursor is further back than the page held: hold at the top, with nothing
                # marked, while older pages are read until it is covered.
                chase = True
                anchor = _top_line
            else:
                self._opening = False
                self._new_from = self._first_after(self._open_cursor)
                if self._new_from is not None:
                    anchor = self._divider_line
        items = self._topic_items()
        self._rendered_items = items
        self._rendered_stamps = {f"msg:{m.id}": m.created_at for m in self.store.ordered()}
        self._spans_cache = None
        body = Group(*(r for _, r in items)) if items else Text("(no messages)", style="dim")
        self.thread.show(
            body,
            new_rows=new_rows,
            reset=reset,
            prepended=prepended,
            through=self.store.newest_created_at(),
            anchor=anchor,
        )
        if chase:
            self._load_older()

    def _item_lines(self) -> list[int]:
        options = self.console.options.update_width(self.thread.body_width())
        return [
            len(self.console.render_lines(r, options, pad=False)) for _, r in self._rendered_items
        ]

    def _divider_line(self) -> int | None:
        """The body line of the ``new messages`` divider (the top of what opens in view)."""
        keys = [key for key, _ in self._rendered_items]
        if self._new_from is None:
            return None
        # Inside a card the divider sits above the card's head.
        target = cards.card_of(self._stream(), self._new_from) or self._new_from
        if f"msg:{target}" not in keys:
            return None
        index = keys.index(f"msg:{target}") - 1  # the divider sits right above it
        return sum(self._item_lines()[:index])

    def _message_spans(self) -> list[tuple[str, int, int]] | None:
        """``(created_at, top, bottom)`` body lines of each server message the last render showed,
        or ``None`` when the view has not measured that render yet (its height differs)."""
        width = self.thread.body_width()
        if self._spans_cache is not None and self._spans_cache[0] == width:
            spans, total = self._spans_cache[1], self._spans_cache[2]
        else:
            spans, top = [], 0
            for (key, _), lines in zip(self._rendered_items, self._item_lines(), strict=True):
                if key is not None and (stamp := self._rendered_stamps.get(key)) is not None:
                    spans.append((stamp, top, top + lines))
                top += lines
            total = top
            self._spans_cache = (width, spans, total)
        if self.thread.scroller.virtual_size.height != total:
            return None
        return spans

    def _seen_through(self, top: float | None = None, height: int | None = None) -> str | None:
        """The ``created_at`` (the server's own string) of the newest message row that lies
        fully inside the visible region, or ``None``. A row cut by either edge is not seen.
        The region is the live one unless the scroll that raised the event is given."""
        spans = self._message_spans()
        if not spans:
            return None
        scroller = self.thread.scroller
        top = scroller.scroll_y if top is None else top
        bottom = top + (scroller.scrollable_content_region.height if height is None else height)
        # Cards put rows out of time order (a reply sits in its card, a card moves to its
        # latest reply), so the newest row seen is not simply the last one: it is the newest
        # seen row older than every row still below the region, which is the last seen row
        # when the rows are in time order.
        below = [
            parsed for stamp, _, end in spans if end > bottom and (parsed := state.parse_ts(stamp))
        ]
        floor = min(below) if below else None
        best: tuple[datetime, str] | None = None
        for stamp, start, end in spans:
            if start < top or end > bottom or (moment := state.parse_ts(stamp)) is None:
                continue
            if floor is not None and moment >= floor:
                continue
            if best is None or moment >= best[0]:
                best = (moment, stamp)
        return best[1] if best else None

    def _note_seen(
        self,
        render_id: int,
        *,
        top: float | None = None,
        height: int | None = None,
        show_id: int | None = None,
    ) -> None:
        """Progressive read mark (read-state-sync §5.1 (b), decision Q8): move the cursor to the
        newest message that has been fully on screen, even with rows below it unread. It never
        claims a row that was not on screen, and it sends that row's own ``created_at``.

        The same guards as :meth:`_note_viewed` (torn down, Pepper DM, blurred, a pane over the
        thread, a replaced render), plus: not while a topic is still being opened at its cursor
        (the first render lands before anything is marked), and not across a gap of older
        unread pages (the rows between the cursor and the oldest row held were never shown).
        A region given with ``show_id`` counts only against that render's layout: once a later
        render has moved the rows, its lines no longer say which rows were on screen, so the
        live position is read instead (what is on screen now), with the height the scroll
        measured or the live one if that is smaller. Dropping it would leave the rows the
        reader did see unmarked until they scrolled again (VR-6a37bf4b).
        """
        if not self.query(ThreadView) or self.thread.going or not self.loaded_topic:
            return
        if self.open_card is not None:
            return  # one conversation, out of the topic's order: the topic marks as it always did
        conv = self.current
        if conv.is_pepper or conv.topic_id is None or self._blurred or self.pane is not None:
            return
        if render_id != self.thread.render_id or self._opening or self._opening_deferred:
            return
        if show_id is not None and show_id != self.thread.show_id:
            top = None
            live = self.thread.scroller.scrollable_content_region.height
            if height is not None:
                # The viewport may have shrunk since (a poll's ``N new`` line): never count
                # past the screen as it is now.
                height = min(height, live)
        cursor = self.marks.marks.get(conv.topic_id)
        if cursor is None or self._cursor_gap(cursor):
            return  # first sight never marks (§5.3); and no mark claims across a gap
        through = self._below_folded(self._seen_through(top, height), cursor)
        stamp = state.parse_ts(through) if through is not None else None
        if through is None or stamp is None or not self.marks.merge(conv.topic_id, stamp):
            return
        self._owe(conv, through)
        self._run("publish")
        self.refresh_chrome()

    def refresh_chrome(self) -> None:
        """Sidebar, header, notice, subline and terminal title from the current state."""
        self._refresh_partial_notice()
        shown = self.rooms if self.groups_enabled else []
        self.marks.settle(shown)
        current_key = state.sidebar_key(self.current)
        if self.pane is not None:
            current_key = self.pane.key
        new_room = state.new_room_state(
            groups_loaded=self._groups_loaded,
            groups_enabled=self.groups_enabled,
            groups_degraded=self.groups_degraded,
            fatal=bool(self.fatal),
        )
        self.sidebar.set_rows(
            state.build_sidebar(
                shown,
                self.marks,
                current=self.current,
                manual=self.manual,
                show_all=self.show_all,
                pepper_dot=self.dm.dot,
                folds=self.folds,
                now=self._now(),
                pane=self.pane,
                new_room=new_room,
            ),
            current_key=current_key,
        )
        if self._pending_select_key is not None:
            if self.pane is not None or self._pending_select_key != state.sidebar_key(self.current):
                self._pending_select_key = None
            elif self.sidebar.has_key(self._pending_select_key):
                self.sidebar.select_key(self._pending_select_key)
                self._pending_select_key = None
        header = sanitize_line(
            state.pane_header(self.pane, shown)
            if self.pane is not None
            else state.header_text(
                self.current, shown, provisional_names=self._provisional_room_names
            )
        )
        if self.open_card is not None and self.pane is None:
            header += " › " + sanitize_line(self._open_card_title())
        if any(self._loops[kind].failures for kind in _LOOPS):
            header += "  · offline, retrying"
        base_screen = self.screen_stack[0] if self.screen_stack else self.screen
        for header_box in base_screen.query("#header"):
            if isinstance(header_box, Static):
                header_box.update(Text(header))
        notice = " ".join(part for part in (self._partial_notice, self._notice()) if part)
        for notice_box in base_screen.query("#notice"):
            if isinstance(notice_box, Static):
                notice_box.update(Text(notice))
                notice_box.set_class(not notice, "empty")
        self._update_subline()
        unread = state.any_unread(shown, self.marks, pepper_dot=self.dm.dot)
        mention = state.any_mention(shown, self.marks)
        self.title = ("@ " if mention else "● " if unread else "") + "Pepper"
        self._refresh_base_bindings(only_if_changed=True)

    def _notice(self) -> str:
        if self.fatal:
            return f"{self.fatal}  Press any key to exit."
        if not self.groups_enabled:
            return "Rooms aren't enabled on this server; only your Pepper chat is available."
        if self.groups_degraded:
            return "Rooms are temporarily unavailable; showing the last known list."
        if self._unconfirmed_notice:
            return self._unconfirmed_notice
        if self._topic_error and not self.current.is_pepper:
            return self._topic_error
        return ""

    def _update_subline(self) -> None:
        if not self._mounted():  # a highlight event can outlive the screen at shutdown
            return
        row = self.sidebar.highlighted_row
        text = ""
        if row is not None and row.room_id:
            room = next((r for r in self.rooms if r.group_id == row.room_id), None)
            if room is not None:
                text = f"{room.member_count} people · {room.sub}"
        self.query_one("#subline", Static).update(Text(sanitize_line(text)))

    # ------------------------------------------------------------------ navigation

    def on_tree_node_highlighted(self, _event: Tree.NodeHighlighted[state.SidebarRow]) -> None:
        if not self._mounted():
            return
        self._update_subline()
        self._refresh_base_bindings()

    def on_tree_node_selected(self, event: Tree.NodeSelected[state.SidebarRow]) -> None:
        row = event.node.data
        if row is None:
            return
        if row.kind == "room" and row.room_id:
            self.manual[row.room_id] = not row.expanded
            if not row.expanded:
                self._ensure_topics(row.room_id)
            self.refresh_chrome()
        elif row.kind == "more" and row.room_id:
            self.show_all.add(row.room_id)
            self.refresh_chrome()
        elif row.kind == "archived" and row.room_id:
            archived = set(self.folds.archived) ^ {row.room_id}
            self.folds = replace(self.folds, archived=frozenset(archived))
            self.refresh_chrome()
        elif row.kind == "inactive":
            self.folds = replace(self.folds, inactive=not self.folds.inactive)
            self.refresh_chrome()
        elif row.kind == "other":
            self.folds = replace(self.folds, other=not row.expanded)
            self.refresh_chrome()
        elif row.kind == "newtopic" and row.room_id:
            self._prompt_topic(row.room_id)
        elif row.kind == "newroom" or row.key in ("spacer:newroom:top", "spacer:newroom:bottom"):
            self._open_new_room()
        elif row.kind == "app":
            self._pane_home()
        elif row.kind == "own_app" and row.slug:
            self._open_own_pane(row.slug)
        elif (conv := row.conversation) is not None:
            self.open_conversation(conv)

    def on_sidebar_user_cursor_moved(self, _event: Sidebar.UserCursorMoved) -> None:
        self._pending_select_key = None

    def on_sidebar_room_toggled(self, event: Sidebar.RoomToggled) -> None:
        self.manual[event.room_id] = event.expanded
        if event.expanded:
            self._ensure_topics(event.room_id)
        self.refresh_chrome()

    def open_conversation(self, conv: state.Conversation) -> None:
        """Switch the right pane. Leaving a topic first publishes what was read of it.

        The composer's text is kept per destination; a send still in flight for the topic
        being left keeps going, and its row is there when the topic is opened again.
        """
        had_pane = self.pane is not None
        if had_pane:
            self._hide_pane()
            if conv == self.current:
                if conv.is_pepper:  # your own pane sat over the DM
                    self.dm.read()
                    self._render_dm(new_rows=0, reset=True)
                else:
                    self._render_topic(new_rows=0, reset=True)
                self.refresh_chrome()
                return
        if conv == self.current:
            return
        if not had_pane and self.query(ThreadView):
            # A pane hid the thread: what arrived behind it was not seen.
            self._note_viewed(
                render_id=self.thread.render_id,
                through=self.thread.through,
            )
        self._run("publish")
        self._end_edit()
        self._draft().text = self.composer.text
        if self.current.room_id and self.current.room_id != conv.room_id:
            self._provisional_room_names.pop(self.current.room_id, None)
        self.current = conv
        self.selected = None
        self.expanded_cards, self.card_holds = set(), {}
        self.fetched_roots, self._root_attempts = {}, set()
        self._root_failures = Counter()
        self.open_card, self.card_rows, self.card_older = None, {}, None
        self._load_draft()
        self.store = state.MessageStore()
        self.loaded_topic = False
        self._opening, self._open_cursor, self._open_pages = False, None, 0
        self._new_from = None
        self._opening_deferred = False
        self._rendered_items, self._rendered_stamps, self._spans_cache = [], {}, None
        self._topic_error = None
        # A new subject for the topic and refresh loops: cancel their timers, clear the
        # previous subject's failures and any rerun held behind its in-flight request, and
        # let a request still in flight land as stale.
        topic = self._loops["topic"]
        topic.stop_timer()
        topic.failures = 0
        topic.generation += 1
        refresh = self._loops["refresh"]
        refresh.stop_timer()
        refresh.failures = 0
        refresh.generation += 1
        self._dirty.discard("topic")
        self._loops["older"].generation += 1
        self._loops["roots"].generation += 1
        self._loops["card"].generation += 1
        # A launcher still being read was asked for where the user was: its answer would
        # open a picker or a pane for a place they have left.
        self._loops["shelf"].generation += 1
        self._stale_rows.clear()
        if conv.room_id is not None:
            self.manual.setdefault(conv.room_id, True)
            self._ensure_topics(conv.room_id)
        if conv.is_pepper:
            self.dm.read()
            self._render_dm(new_rows=0, reset=True)
        else:
            self._render_topic(new_rows=0, reset=True)
            self._run("topic")
            self._run("roster")
        self._paint_dm_status()
        self.refresh_chrome()

    def _jump_unread(self, step: int) -> None:
        target = state.next_unread(
            self.rooms, self.marks, current=self.current, pepper_dot=self.dm.dot, step=step
        )
        if target is None:
            self.notify("Nothing unread.", timeout=2)
            return
        self.open_conversation(target)
        self.sidebar.select_key(state.sidebar_key(target))

    def action_next_unread(self) -> None:
        self._jump_unread(1)

    def action_previous_unread(self) -> None:
        self._jump_unread(-1)

    def action_toggle_sidebar(self) -> None:
        if not self._mounted():
            return
        self.query_one("#left").toggle_class("hidden")
        self._refresh_base_bindings()

    def action_page_up(self) -> None:
        (self.query_one(AppPane) if self.pane is not None else self.thread).scroll_page(down=False)

    def action_page_down(self) -> None:
        (self.query_one(AppPane) if self.pane is not None else self.thread).scroll_page(down=True)

    def action_quit_app(self) -> None:
        self.exit(return_code=0)

    def _binding_signature(self) -> tuple[object, ...]:
        row = self.sidebar.highlighted_row
        return (
            bool(self.update_version),
            self._groups_loaded,
            self.groups_enabled,
            self.groups_degraded,
            bool(self.fatal),
            self.current.room_id,
            self.pane is not None and self.pane.owner is None,
            row.room_id if row is not None else None,
            self.sidebar.has_focus,
            not self.query_one("#left").has_class("hidden"),
        )

    def _refresh_base_bindings(self, *, only_if_changed: bool = False) -> None:
        if not self._mounted():
            return
        sig = self._binding_signature()
        if only_if_changed and sig == self._bindings_sig:
            return
        self._bindings_sig = sig
        base_screen = self.screen_stack[0] if self.screen_stack else self.screen
        base_screen.refresh_bindings()

    def _room_action_target(self) -> str | None:
        """Room id for ``room_info`` and ``room_apps``, or ``None`` when hidden/disabled."""
        if not self._mounted():
            return None
        return state.room_action_target(
            groups_enabled=self.groups_enabled,
            fatal=bool(self.fatal),
            current=self.current,
            pane=self.pane,
            highlighted_row=self.sidebar.highlighted_row,
            sidebar_focused=self.sidebar.has_focus,
            sidebar_visible=not self.query_one("#left").has_class("hidden"),
        )

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "upgrade":
            return bool(self.update_version)
        if action == "new_room":
            return (
                state.new_room_state(
                    groups_loaded=self._groups_loaded,
                    groups_enabled=self.groups_enabled,
                    groups_degraded=self.groups_degraded,
                    fatal=bool(self.fatal),
                )
                != "hidden"
            )
        if action in ("room_info", "room_apps"):
            return self._room_action_target() is not None
        return super().check_action(action, parameters)

    def action_upgrade(self) -> None:
        """``F10``: show confirmation to exit and upgrade Pepper."""
        if not self.update_version or isinstance(self.screen, ModalScreen):
            return
        assert self._upgrade_prompt is not None  # set with update_version, never apart
        self.push_screen(ConfirmScreen(*self._upgrade_prompt), self._on_confirm_upgrade)

    def _on_confirm_upgrade(self, confirmed: bool | None) -> None:
        if confirmed:
            self.upgrade_requested = True
            self.exit(return_code=0)

    def _start_update_check(self) -> None:
        """Query for new releases in the background."""
        checker = self._update_checker
        from pepper_cli import _version

        if checker is None:

            def checker() -> str | None:
                return _version.check_latest_version(should_stop=lambda: self._quitting)

        def run() -> None:
            if self._quitting:
                return
            try:
                latest = checker()
            except Exception:
                return
            # An offer this install cannot take would only return on the next check (#127).
            if latest and not _version.pinned_below(latest):
                self._post(self._on_update_available, latest)

        threading.Thread(target=run, name="pepper-update-check", daemon=True).start()

    def _on_update_available(self, version: str) -> None:
        """Surface available update in footer."""
        # A 426 owns the upgrade flow once it is fatal: an offer still in flight must not
        # replace the release it requires with one the exclusion may not reach (#127).
        if self._quitting or self.fatal or not self._mounted():
            return
        from pepper_cli.tui import upgrade_prompt

        self._upgrade_prompt = upgrade_prompt(version)
        self._upgrade_target = None
        self._upgrade_is_426 = False
        self.update_version = version
        self.refresh_chrome()

    def action_focus_composer(self) -> None:
        if self.pane is not None and self.pane.owner is not None:
            return  # a room's pane has no composer: nothing would say where a post lands
        self.composer.focus()

    def action_jump(self) -> None:
        """``Ctrl+K``: fuzzy-pick a room or topic to open."""
        if self.fatal or isinstance(self.screen, ModalScreen):
            return
        shown = self.rooms if self.groups_enabled else []
        self.push_screen(JumpScreen(state.jump_targets(shown)), self._jumped)

    def _jumped(self, conv: state.Conversation | state.OwnApp | None) -> None:
        if conv is None:
            return
        if isinstance(conv, state.OwnApp):
            self._open_own_pane(conv.slug)
            self.sidebar.select_key(f"app:me:{conv.slug}")
            return
        self.open_conversation(conv)
        self.sidebar.select_key(state.sidebar_key(conv))

    def action_room_info(self) -> None:
        """``i``: members, topics and apps of the room under the cursor (or the open one)."""
        if isinstance(self.screen, ModalScreen):
            return
        room_id = self._room_action_target()
        if room_id is None:
            return
        if self._loops["info"].busy:
            return
        self._start(
            "info",
            lambda: poller.fetch_room_info(self._api, room_id),
            lambda info: self._show_info(info, room_id),
            on_error=lambda exc: self._action_failed("load the room info", exc),
        )

    def _show_info(self, info: dict[str, Any], room_id: str) -> None:
        self._shelves.pop(room_id, None)  # the room's apps may have changed: read them again
        self.push_screen(InfoScreen(room_info_text(info)))

    # ------------------------------------------------------------------ read marks

    def _scrolled_up(self) -> bool:
        """The open topic's thread shows an earlier part of it: its newest rows are below."""
        return self.loaded_topic and not self.current.is_pepper and not self.thread.pinned

    def _note_viewed(self, *, render_id: int, through: str | None, at_end: bool = True) -> bool:
        """Publish the open topic's read mark only if this event's rows were on screen.

        One decision for every path that can mark (§5.2): the terminal is focused, no pane
        hides the thread, ``render_id`` is the thread's current render (a queued event from a
        replaced one describes a screen no longer showing), the scroll that raised the event
        was at the true end (``at_end``; ``pinned``'s one-line tolerance would claim a row the
        viewport hides, and a marker clear must not turn a one-line shortfall into a mark),
        the view is still there, and ``through`` is a timestamp that render actually showed.
        Returns whether a mark was published.
        """
        if not self.query(ThreadView) or self.thread.going:
            return False  # torn down or mid-removal (#139, #177)
        if self.open_card is not None:
            return False  # a conversation's full view never moves the topic's read mark
        conv = self.current
        if conv.is_pepper or conv.topic_id is None or self._blurred or self.pane is not None:
            return False  # an open Todos/Notes pane hides the thread: its rows are not on screen
        if render_id != self.thread.render_id or not at_end or not self.thread.at_end:
            return False
        if self._opening or self._opening_deferred:
            return False  # still reading older pages to reach the cursor: nothing landed yet
        rendered = self.thread.through
        if through is None or rendered is None:
            return False  # a reset with nothing to show (the Loading screen): no row was seen
        stamp, shown = state.parse_ts(through), state.parse_ts(rendered)
        if stamp is None or shown is None or stamp > shown:
            return False  # the event claims a row this render never put on screen
        cursor = self.marks.marks.get(conv.topic_id)
        capped = self._below_folded(through, cursor)
        if capped != through:
            # Everything newer than the first folded-away reply stays unread.
            capped_at = state.parse_ts(capped) if capped is not None else None
            if capped is None or capped_at is None or (cursor is not None and capped_at <= cursor):
                return False
            through, stamp = capped, capped_at
        self.marks.merge(conv.topic_id, stamp)
        self._owe(conv, through)
        return True

    def _owe(self, conv: state.Conversation, through: str) -> None:
        """Queue ``through`` as ``conv``'s read mark unless a later one is already queued."""
        stamp = state.parse_ts(through)
        if conv.topic_id is None or stamp is None:
            return
        owed = self._owed.get(conv.topic_id)
        if owed is None or (state.parse_ts(owed[1]) or stamp) < stamp:
            self._owed[conv.topic_id] = (conv, through)

    def _send_next_mark(self) -> None:
        """Send the oldest owed mark (one PUT in flight at a time, across all topics).

        The queue is independent of the open conversation: a failed PUT is retried by the
        publish loop's own backoff timer, and a mark that failed goes to the back of the
        queue so one bad topic cannot hold up the others.
        """
        for topic_id, (conv, through) in list(self._owed.items()):
            done = state.parse_ts(self._published.get(topic_id))
            if done is not None and (state.parse_ts(through) or done) <= done:
                del self._owed[topic_id]
                continue
            self._start(
                "publish",
                lambda c=conv, t=through: poller.publish_read_mark(self._api, c, t),
                lambda kept, tid=topic_id, t=through: self._published_ok(tid, t, kept),
                on_error=lambda exc, tid=topic_id, t=through: self._publish_failed(tid, t, exc),
            )
            return
        loop = self._loops["publish"]
        if loop.failures:  # nothing left to retry, so nothing is failing
            loop.failures = 0
            loop.stop_timer()
            self.refresh_chrome()

    def _published_ok(self, topic_id: str, through: str, kept: str) -> None:
        self._published[topic_id] = through
        self.marks.merge(topic_id, state.parse_ts(kept))
        owed = self._owed.get(topic_id)
        if owed is not None and owed[1] == through:
            del self._owed[topic_id]
        self._run("publish")

    def _publish_failed(self, topic_id: str, through: str, exc: Exception) -> bool:
        """Drop a mark the server will never accept (True); requeue any other at the back."""
        owed = self._owed.pop(topic_id, None)
        if isinstance(exc, ApiError) and exc.status in _PUBLISH_PERMANENT:
            if owed is not None and owed[1] != through:
                self._owed[topic_id] = owed  # a newer mark arrived meanwhile; let it try
            return True
        if owed is not None:
            self._owed[topic_id] = owed
        return False

    # ------------------------------------------------------------------ composer and drafts

    def _draft(self) -> state.Draft:
        return self.drafts.setdefault(self.current, state.Draft())

    def _load_draft(self) -> None:
        """Put the open conversation's draft (text, quote, roster) into the composer."""
        composer = self.composer
        composer.load_text(self._draft().text)
        composer.move_cursor(composer.document.end)
        room = self.current.room_id
        composer.roster = self.rosters.get(room, []) if room else []
        composer.menu.close()
        self._paint_quote()

    def _paint_quote(self) -> None:
        draft = self._draft()
        box = self.query_one("#quote", Static)
        if self.editing is not None:
            line = Text("✎ Editing your message", style="bold")
            line.append("  (Enter saves · Esc cancels)", style="dim italic")
            box.update(line)
            box.set_class(False, "empty")
            return
        if draft.quote_id is None and self.open_card is None:
            box.update("")
            box.set_class(True, "empty")
            return
        laid = self._stream() if not self.current.is_pepper else None
        target = draft.quote_id or self.open_card
        card_id = cards.card_of(laid, target) if laid is not None else None
        if card_id is None and self.open_card is not None:
            card_id = self.open_card
        card = laid.card(card_id) if laid is not None and card_id is not None else None
        if card is not None:
            title = (
                cards.note_comment_face(card.root)
                if cards.is_note_comment(card.root)
                else cards.face(card.root)
            ).title
            line = Text("↳ Replying in ", style="dim")
            line.append(f"“{sanitize_line(title)}”", style="bold")
            if draft.quote_id is not None and draft.quote_id != card.id:
                line.append(" to ", style="dim")
                line.append(sanitize_line(draft.quote_name) or "message", style="bold")
                line.append(": " + sanitize_line(draft.quote_text), style="dim")
            line.append(
                "  (Esc cancels)"
                if draft.quote_id is not None
                else "  (Esc in the thread goes back)",
                style="dim italic",
            )
            box.update(line)
            box.set_class(False, "empty")
            return
        line = Text("┃ Replying to ", style="dim")
        line.append(sanitize_line(draft.quote_name) or "message", style="bold")
        line.append(": " + sanitize_line(draft.quote_text), style="dim")
        line.append("  (Esc cancels)", style="dim italic")
        box.update(line)
        box.set_class(False, "empty")

    def _paint_dm_status(self) -> None:
        """The dim line above the composer: what the running turn is doing (DM only)."""
        text = ""
        if self.current.is_pepper:
            active = self._active_turn()
            text = active.status if active is not None and active.status else self.dm_note
        box = self.query_one("#dm-status", Static)
        box.update(Text(sanitize_line(text), style="dim italic"))
        box.set_class(not text, "empty")

    def on_composer_submitted(self, event: Composer.Submitted) -> None:
        text = event.text
        if not text.strip():
            return
        if text.strip() == "/quit":
            self.action_quit_app()
            return
        if self.fatal:
            return
        self._last_input = time.monotonic()
        if self.editing is not None:
            self._submit_edit(text)
            return
        if self._slash_app(text.strip()):
            return
        if self.current.is_pepper:
            self._send_turn(text)
        elif self.current.topic_id is None:  # a topicless room (opened for its app pane)
            self.notify("This room has no open topic to post in.", timeout=3)
            return
        else:
            self._send_room(text)
        draft = self._draft()
        draft.text, draft.quote_id, draft.quote_name, draft.quote_text = "", None, "", ""
        self.composer.load_text("")
        self._paint_quote()

    def on_composer_escaped(self, _event: Composer.Escaped) -> None:
        """Esc cancels an edit, else a quote; the next Esc leaves the composer for the thread."""
        if self.editing is not None:
            self._end_edit()
            return
        draft = self._draft()
        if draft.quote_id is not None:
            draft.quote_id, draft.quote_name, draft.quote_text = None, "", ""
            self._paint_quote()
            return
        if self.pane is not None:
            # Your own pane stands in for the thread: Esc moves to it and never closes it, so
            # a draft can't strand you in the DM.
            self.query_one(AppPane).focus_scroller()
            return
        self.thread.focus_scroller()

    # ------------------------------------------------------------------ selection

    def _selectable(self) -> list[str]:
        if self.current.is_pepper:
            return []
        return [key for key, _ in self._topic_items() if key is not None]

    def on_thread_scroll_select(self, event: ThreadScroll.Select) -> None:
        keys = self._selectable()
        if not keys:
            return
        if self.selected not in keys:
            index = len(keys) - 1  # the first ↑ or ↓ selects the newest row
        else:
            index = max(0, min(len(keys) - 1, keys.index(self.selected) + event.step))
        self.selected = keys[index]
        self._render_topic(new_rows=0, reset=False)
        self._reveal_selected()
        if index == 0 and event.step < 0:
            if self.open_card is not None:
                if self.card_older:
                    self._read_card(before=self.card_older)
            else:
                self._load_older()  # ↑ past the first row asks for the page before it

    def on_thread_scroll_unselect(self, _event: ThreadScroll.Unselect) -> None:
        if self.open_card is not None:
            self._close_card()
            return
        if self.selected is not None:
            self.selected = None
            self._render_topic(new_rows=0, reset=False)

    def _reveal_selected(self) -> None:
        """Scroll so the selected row is on screen, measuring the rows rendered above it."""
        items = self._topic_items()
        keys = [key for key, _ in items]
        if self.selected not in keys:
            return
        index = keys.index(self.selected)
        options = self.console.options.update_width(self.thread.body_width())

        def height(parts: list[Any]) -> int:
            return len(self.console.render_lines(Group(*parts), options, pad=False))

        top = height([r for _, r in items[:index]]) if index else 0
        self.thread.reveal_lines(top, top + height([items[index][1]]))

    def on_thread_scroll_activate(self, _event: ThreadScroll.Activate) -> None:
        """``Enter`` on a card's fold opens its earlier replies, or folds them again."""
        key = self.selected or ""
        if key.startswith("msg:") and self.open_card is None:
            card_id = cards.card_of(self._stream(), key.removeprefix("msg:"))
            if card_id is not None:
                self._open_card(card_id)
            return
        if not key.startswith("fold:"):
            return
        card_id = key.removeprefix("fold:")
        if card_id in self.expanded_cards:
            self.expanded_cards.discard(card_id)
        else:
            self.expanded_cards.add(card_id)
        self._render_topic(new_rows=0, reset=False)
        self._reveal_selected()

    def on_thread_scroll_reply(self, _event: ThreadScroll.Reply) -> None:
        """``r``: retry a failed send, or reply to the selected message: into its card when it
        is one or is in one, else as a quote-reply."""
        if self.current.is_pepper:
            self.notify("Quote-reply works in rooms.", timeout=2)
            return
        key = self.selected
        if key is None:
            self.notify("Select a message with ↑/↓ first.", timeout=2)
            return
        if key.startswith("fold:"):
            key = "msg:" + key.removeprefix("fold:")  # the fold replies to its card
        if key.startswith("pending:"):
            pending_key = key.removeprefix("pending:")
            if self.pending.retry(pending_key):
                self._render_topic(new_rows=0, reset=False)
                self._run("send")
            return
        message = self._held_row(key.removeprefix("msg:"))
        if message is None or message.is_deleted or message.is_broken:
            return
        draft = self._draft()
        draft.quote_id = message.id
        draft.quote_name = "you" if message.is_you else message.display_name
        draft.quote_text = state.quote_snippet(message.raw_body)
        self._paint_quote()
        self.composer.focus()

    # ------------------------------------------------------------------ room sends (§6.4)

    def _send_room(self, text: str) -> None:
        conv = self.current
        draft = self._draft()
        roster = self.rosters.get(conv.room_id or "", [])
        self.pending.add(
            state.PendingSend(
                key=str(uuid.uuid4()),
                conversation=conv,
                body=text,
                mentions=state.mention_ids(text, roster),
                # In a conversation's full view a message with no quote answers its root.
                parent_id=draft.quote_id or self.open_card,
                quote_text=draft.quote_text,
            )
        )
        self._render_topic(new_rows=0, reset=True)
        self._run("send")

    def _send_next(self) -> None:
        """POST the oldest queued send. Its key goes with it, so a retry is the same send."""
        item = self.pending.next_queued()
        if item is None:
            return
        item.status = "sending"
        self._start(
            "send",
            lambda: poller.post_message(self._api, item),
            lambda message, key=item.key: self._sent(key, message),
            on_error=lambda exc, key=item.key: self._send_failed(key, exc),
        )

    def _sent(self, key: str, message: GroupMessage) -> None:
        """The server stored it. The row stays pending until a poll returns it.

        The topic counts as read through it (§5.1 "own sends": the send put it on screen at the
        foot), so an own message does not light its own topic, but only while that is still
        true: the topic open, the terminal focused and the thread at its end. The mark is a
        high-water mark, so raising it to this row would also claim every row stored before it,
        and one that landed while the person scrolled up, or looked away, during the round trip
        has not been on screen. Otherwise nothing is marked here; reaching the end does it
        (:meth:`_note_viewed`), and groups does not advance a cursor on post (Q7).
        """
        item = self.pending.get(key)
        if item is not None:
            item.status, item.server_id, item.created_at = "sent", message.id, message.created_at
            conv = item.conversation
            # Not from the full view either: it shows one conversation, not the topic's rows.
            on_screen = (
                conv == self.current
                and self.open_card is None
                and not self._blurred
                and not self._scrolled_up()
            )
            if conv.topic_id is not None and on_screen:
                # Not past a reply a fold still hides, as for any other read mark.
                through = self._below_folded(
                    message.created_at, self.marks.marks.get(conv.topic_id)
                )
                stamp = state.parse_ts(through) if through is not None else None
                if through is not None and stamp is not None:
                    self.marks.merge(conv.topic_id, stamp)
                    self._owe(conv, through)
                    self._run("publish")
            if conv == self.current:
                self.pending.confirm(conv, self.store.rows)
                self._last_input = time.monotonic()
                self._render_topic(new_rows=0, reset=False)
                self._run("topic")
        self._run("send")

    def _send_failed(self, key: str, exc: Exception) -> bool:
        """Mark the row failed (``r`` retries it with the same key) and go on to the next."""
        item = self.pending.get(key)
        if item is not None:
            item.status = "failed"
            item.error = _short_error(exc)
            if item.conversation == self.current:
                self._render_topic(new_rows=0, reset=False)
        return True

    # ------------------------------------------------------------------ roster

    def _fetch_roster(self) -> None:
        room = self.current.room_id
        if room is None or room in self.rosters:
            return
        self._start(
            "roster",
            lambda: poller.fetch_roster(self._api, room),
            lambda members: self._got_roster(room, members),
        )

    def _got_roster(self, room: str, members: list[GroupRosterMember]) -> None:
        self.rosters[room] = members
        if self.current.room_id == room:
            self.composer.roster = members
        # A room opened while this request ran was skipped (one roster request at a time):
        # fetch it now. A no-op when the open room's roster is already held.
        self._run("roster")

    # ------------------------------------------------------------------ P3: parity

    def _browse(self, url: str) -> None:
        """Hand ``url`` to the system browser and say whether that worked."""
        try:
            opened = bool(self._open_url(url))
        except webbrowser.Error:
            opened = False
        shown = sanitize_line(url)
        self.notify(
            f"Opened {shown}" if opened else f"Couldn't open a browser for {shown}",
            markup=False,
            timeout=3,
        )

    def _action_failed(self, what: str, exc: Exception) -> bool:
        """A key-started request failed: say so. Never retried by itself (False: back off)."""
        self.notify(f"Couldn't {what} ({_short_error(exc)}).", severity="error", timeout=4)
        return False

    def _selected_message(self) -> GroupMessage | None:
        """The selected sent message, or ``None`` after saying why not."""
        key = self.selected
        if self.current.is_pepper:
            self.notify("This works on room messages.", timeout=2)
        elif key is None:
            self.notify("Select a message with ↑/↓ first.", timeout=2)
        elif key.startswith("fold:"):
            # The fold line only opens and closes the earlier replies (and r replies into its
            # card, handled before this): it is not the root, so nothing acts on the root here.
            self.notify("Select a message with ↑/↓ first.", timeout=2)
        elif not key.startswith("msg:"):
            self.notify("That message hasn't been sent yet.", timeout=2)
        else:
            return self._held_row(key.removeprefix("msg:"))
        return None

    def _own_message(self, verb: str) -> GroupMessage | None:
        message = self._selected_message()
        if message is not None and not state.is_own_editable(message):
            self.notify(f"You can only {verb} your own messages.", timeout=2)
            return None
        return message

    # reactions

    def on_thread_scroll_react(self, _event: ThreadScroll.React) -> None:
        message = self._selected_message()
        if message is None:
            return
        if message.is_deleted or message.is_broken:
            self.notify("Nothing to react to.", timeout=2)
            return
        mine = {c.get("emoji") for c in message.reactions if c.get("mine") is True}
        choices = [
            (e, e + ("   yours: picks it back" if e in mine else "")) for e in state.EMOJI_CHOICES
        ]
        self.push_screen(
            PickerScreen("React", choices), lambda emoji: self._react(message.id, emoji)
        )

    def _react(self, message_id: str, emoji: str | None) -> None:
        room = self.current.room_id
        message = self._held_row(message_id)
        if emoji is None or room is None or message is None:
            return
        if self._loops["react"].busy:
            self.notify("Still sending the last reaction.", timeout=2)
            return
        clear = state.reaction_action(message.reactions, emoji) == "clear"
        self._start(
            "react",
            lambda: poller.react(self._api, room, message_id, emoji=emoji, clear=clear),
            lambda chips: self._reacted(message_id, chips),
            on_error=lambda exc: self._action_failed("react", exc),
        )

    def _reacted(self, message_id: str, chips: list[dict[str, Any]]) -> None:
        self._patch_row(message_id, lambda rows: rows.set_reactions(message_id, chips))
        self._render_topic(new_rows=0, reset=False)

    # edit and delete

    def on_thread_scroll_edit(self, _event: ThreadScroll.Edit) -> None:
        if (message := self._own_message("edit")) is None:
            return
        # One change at a time: Esc leaves edit mode while a save carries on, and a new edit
        # opened before its reply lands would be ended by that reply (``_mutated``), its
        # text lost. Wait for the save, which also starts the new edit from the saved text.
        if self.composer.read_only or self._loops["mutate"].busy:
            self.notify("Still saving the last change.", timeout=2)
            return
        draft = self._draft()
        draft.text = self.composer.text if self.editing is None else draft.text
        self.editing = (self.current, message.id)
        self.composer.load_text(message.raw_body)
        self.composer.move_cursor(self.composer.document.end)
        self._paint_quote()
        self.composer.focus()

    def _end_edit(self) -> None:
        """Leave edit mode and put the draft that was set aside back in the composer."""
        if self.editing is None:
            return
        self.editing = None
        self.composer.read_only = False
        self._load_draft()

    def _submit_edit(self, text: str) -> None:
        if self.editing is None:
            return
        conv, message_id = self.editing
        original = self._held_row(message_id)
        if not text.strip() or (original is not None and text.strip() == original.raw_body.strip()):
            self._end_edit()  # nothing changed (an empty edit is not a delete)
            return
        if self._loops["mutate"].busy or conv.room_id is None:
            self.notify("Still saving the last change.", timeout=2)
            return
        room = conv.room_id
        # Hold the text still while it saves: whatever was typed meanwhile would be thrown
        # away when the reply ends edit mode. Esc still leaves (the save carries on).
        self.composer.read_only = True
        self._start(
            "mutate",
            lambda: poller.edit_message(self._api, room, message_id, body=text),
            lambda answer: self._mutated(message_id, answer, deleted=False),
            on_error=self._edit_failed,
        )

    def _edit_failed(self, exc: Exception) -> bool:
        """The edit didn't save: stay in edit mode with the text, editable again, to retry."""
        if self.editing is not None:
            self.composer.read_only = False
        return self._action_failed("save your edit", exc)

    def on_thread_scroll_delete(self, _event: ThreadScroll.Delete) -> None:
        if (message := self._own_message("delete")) is None:
            return
        snippet = state.quote_snippet(message.raw_body)
        self.push_screen(
            ConfirmScreen("Delete this message?", snippet),
            lambda yes: self._delete(message.id) if yes else None,
        )

    def _delete(self, message_id: str) -> None:
        room = self.current.room_id
        if room is None:
            return
        if self._loops["mutate"].busy:
            self.notify("Still saving the last change.", timeout=2)
            return
        self._start(
            "mutate",
            lambda: poller.delete_message(self._api, room, message_id),
            lambda answer: self._mutated(message_id, answer, deleted=True),
            on_error=lambda exc: self._action_failed("delete the message", exc),
        )

    def _mutated(self, message_id: str, answer: object, *, deleted: bool) -> None:
        """The server took an edit or delete: patch the row from its reply (it may be on an
        older page no poll re-reads), leave edit mode, and re-read the newest page."""
        reply = answer if isinstance(answer, dict) else {}
        if deleted:
            self._patch_row(message_id, lambda rows: rows.apply_delete(message_id, reply))
        else:
            self._patch_row(message_id, lambda rows: rows.apply_edit(message_id, reply))
            if self.editing is not None and self.editing[1] == message_id:
                self._end_edit()
        if not self.current.is_pepper:
            self._render_topic(new_rows=0, reset=False)
        self.store.expect_reconcile()
        self._run("topic")

    # open a link

    def on_thread_scroll_open(self, _event: ThreadScroll.Open) -> None:
        if (message := self._selected_message()) is None:
            return
        url = state.first_url(message, base=self._api.server_url)
        if url is None:
            self.notify("No link in this message.", timeout=2)
            return
        self._browse(url)

    # send a draft

    def on_thread_scroll_send_draft(self, _event: ThreadScroll.SendDraft) -> None:
        """``s``: send a draft Pepper staged; one is confirmed, several are picked from first."""
        if not self.current.is_pepper:
            self.notify("Drafts are in your Pepper thread.", timeout=2)
            return
        open_drafts = [
            d
            for e in self.dm.ordered()
            for d in e.drafts
            if not d.sent and d.draft_id not in self.sent_drafts
        ]
        if not open_drafts:
            self.notify("No draft to send.", timeout=2)
            return
        if len(open_drafts) == 1:
            self._confirm_draft(open_drafts[0])
            return
        by_id = {d.draft_id: d for d in open_drafts}
        choices = [(d.draft_id, f"to {d.to}: {d.subject}") for d in open_drafts]
        self.push_screen(
            PickerScreen("Send which draft?", choices),
            lambda draft_id: self._confirm_draft(by_id[draft_id]) if draft_id else None,
        )

    def _confirm_draft(self, draft: DraftCard) -> None:
        self.push_screen(
            ConfirmScreen(
                f"Send this draft to {draft.to}?",
                f"From {draft.sends_from}: {draft.subject}" if draft.sends_from else draft.subject,
            ),
            lambda yes: self._send_draft(draft.draft_id) if yes else None,
        )

    def _send_draft(self, draft_id: str) -> None:
        if self._loops["mutate"].busy:
            self.notify("Still saving the last change.", timeout=2)
            return
        self._start(
            "mutate",
            lambda: self._api.send_draft(draft_id),
            lambda _done: self._draft_sent(draft_id),
            on_error=self._draft_failed,
        )

    def _draft_failed(self, exc: Exception) -> bool:
        if isinstance(exc, ApiError) and exc.status == 409:
            self.notify(
                "Not sent: it is being sent from another window, or changed since.",
                severity="warning",
                timeout=4,
            )
            return False
        return self._action_failed("send the draft", exc)

    def _draft_sent(self, draft_id: str) -> None:
        self.sent_drafts.add(draft_id)
        self.notify("Sent.", timeout=2)
        if self.current.is_pepper:
            self._render_dm(new_rows=0, reset=False)
        self._run("dm")

    # load older

    def on_thread_view_at_top(self, _event: ThreadView.AtTop) -> None:
        if self.open_card is not None:
            # The full view pages its own conversation, never the topic behind it.
            if self.card_older:
                self._read_card(before=self.card_older)
            return
        self._load_older()

    def on_thread_view_pin_changed(self, event: ThreadView.PinChanged) -> None:
        """Reached the end (the newest row may be on screen, so it may be read) or scrolled
        away from it (rows below are unseen: the open topic shows as unread). ``pinned``
        tolerates one line for the marker; the decision function requires the true end, so
        scrolling back to one line short does not mark the row that line hides."""
        if not self._mounted():
            # A message queued as the app tears down is dispatched after the screen's widgets
            # are gone; there is no thread left to read or mark (#139). Teardown removes the
            # widgets one by one, so the thread can outlive the sidebar ``refresh_chrome``
            # paints: Windows queue run 45063121569 found it so and raised ``NoMatches``.
            return
        self._note_viewed(
            render_id=event.render_id,
            through=event.through,
            at_end=event.at_end,
        )
        self._run("publish")
        self.refresh_chrome()

    def on_thread_view_scrolled(self, event: ThreadView.Scrolled) -> None:
        """The visible region moved: mark what has been fully on screen (progressive, §5.1 (b))."""
        self._note_seen(event.render_id, top=event.top, height=event.height, show_id=event.show_id)

    def on_thread_view_landed(self, event: ThreadView.Landed) -> None:
        """A guarded scroll put the newest row of ``event``'s render on screen: the topic is
        read through it. The decision function drops a landing whose render has been
        replaced, whose timestamp is missing, or that the reader has since scrolled past."""
        if not self._mounted():
            # Same teardown window as ``PinChanged`` (#139, queue run 45063121569).
            return
        self._note_viewed(render_id=event.render_id, through=event.through)
        self._run("publish")
        self.refresh_chrome()

    def _load_older(self) -> None:
        conv, before = self.current, self.store.older
        if conv.is_pepper or before is None or self._loops["older"].busy:
            return
        self._start(
            "older",
            lambda: poller.fetch_older(self._api, conv, before=before, limit=state.OLDER_PAGE),
            self._got_older,
            on_error=self._older_failed,
        )

    def _older_failed(self, exc: Exception) -> bool:
        """A failed older page. While a topic is being opened at its cursor nothing else would
        retry it, and the hold would never end (no mark, even at the end): so the opening ends
        here, landing as it does at the page cap, with the gap rule still keeping progressive
        marks off the rows that were never shown."""
        if self._opening:
            self._open_pages = _OPEN_PAGES_MAX
            self._render_topic(new_rows=0, reset=True)
        return self._action_failed("load older messages", exc)

    def _got_older(self, page: GroupMessagePage) -> None:
        # An older page can be the first readable copy of a message whose refresh target was
        # unreadable. Clear before the merge, against the copy the warning was raised for.
        self._clear_refresh_notices_from_rows(page.messages)
        self._learn_from_messages(page.messages)
        added = self.store.add_older(page.messages, page.next_before)
        if self._opening:
            # Still reaching the read cursor: this render re-anchors (or reads another page).
            self._open_pages += 1
            self._render_topic(new_rows=0, reset=True)
            return
        self._render_topic(new_rows=0, reset=False, prepended=bool(added))
        self._fetch_roots()

    # new topic and the topic rail

    def action_new_room(self) -> None:
        """``N``: open the room-creation modal (or explain why rooms are unavailable)."""
        if isinstance(self.screen, ModalScreen):
            return
        self._open_new_room()

    def _open_new_room(self) -> None:
        mode = state.new_room_state(
            groups_loaded=self._groups_loaded,
            groups_enabled=self.groups_enabled,
            groups_degraded=self.groups_degraded,
            fatal=bool(self.fatal),
        )
        if mode == "hidden":
            return
        if mode == "disabled":
            self.notify("Rooms are temporarily unavailable.", markup=False)
            return
        if self._loops["newroom"].busy:
            self.notify("Already creating a room.", markup=False)
            return
        self.push_screen(NewRoomScreen(on_submit=self._submit_new_room, on_cancel=lambda: None))

    def _submit_new_room(self, raw_name: str, raw_contacts: str, screen: NewRoomScreen) -> None:
        if self._loops["newroom"].busy:
            return
        tokens, contacts_err = state.parse_contacts_csv(raw_contacts)
        if contacts_err is not None:
            screen.set_error(contacts_err)
            return
        name, name_err = room_create.validate_room_name(raw_name)
        if name_err is not None or name is None:
            screen.set_error("Enter a room name.")
            return
        snapshot = {r.group_id for r in self.rooms}
        self._unconfirmed_notice = ""
        screen.set_busy("Checking contacts…" if tokens else "Creating room…")
        self._start(
            "newroom",
            lambda: poller.create_room(self._api, name=name, tokens=tokens),
            lambda result: self._on_new_room_result(result, screen, snapshot, name),
            on_error=lambda exc: self._on_new_room_error(exc, screen),
        )

    def _on_new_room_error(self, exc: Exception, screen: NewRoomScreen) -> bool:
        message = sanitize_line(f"Couldn't create room: {exc}")
        if screen in self.screen_stack:
            screen.unlock()
            screen.set_error(message)
        if self.screen is not screen:
            self.notify(message, severity="error", markup=False)
        self._reconcile_pending_create_after_settle()
        return True

    def _on_new_room_result(
        self,
        result: poller.CreateRoomResult,
        screen: NewRoomScreen,
        snapshot: set[str],
        name: str,
    ) -> None:
        if result.kind == "cancelled":
            return
        if result.kind in ("contact_error", "pre_send"):
            if screen in self.screen_stack:
                screen.unlock()
                screen.set_error(result.message)
            if self.screen is not screen:
                self.notify(result.message, severity="error", markup=False)
            self._reconcile_pending_create_after_settle()
            return
        if result.kind == "unconfirmed":
            if screen in self.screen_stack:
                screen.request_close()
            target = self._force_rail_refresh()
            self._pending_create_check = (snapshot, name, target, time.monotonic() + 60.0)
            safe_name = sanitize_line(name)
            self._unconfirmed_notice = f"Couldn't confirm creating {safe_name!r}: {result.message}"
            self.notify(self._unconfirmed_notice, severity="warning", markup=False)
            return
        if result.kind == "created_no_topic":
            if screen in self.screen_stack:
                screen.request_close()
            resp = result.response
            if resp is not None and self._pending_create_check is not None:
                self._pending_create_check[0].add(resp.group_id)
            target = self._force_rail_refresh()
            if resp is not None and not resp.created:
                self.notify("That conversation already existed.", markup=False)
                self._pending_created_existing[resp.group_id] = target
            gid = sanitize_line(resp.group_id) if resp is not None else "unknown"
            self.notify(
                f"Created {sanitize_line(name)!r} ({gid}), but no topic id was returned; "
                "select it in the sidebar after refresh.",
                severity="warning",
                markup=False,
            )
            return
        if result.kind == "created" and result.response is not None:
            resp = result.response
            if screen in self.screen_stack:
                screen.request_close()
            if self._pending_create_check is not None:
                self._pending_create_check[0].add(resp.group_id)
            target = self._force_rail_refresh()
            if not resp.created:
                self.notify("That conversation already existed.", markup=False)
                self._pending_created_existing[resp.group_id] = target
            self._provisional_room_names[resp.group_id] = resp.display_name
            self._pending_select_key = f"topic:{resp.topic_id}"
            self.manual[resp.group_id] = True
            self.open_conversation(state.Conversation(resp.group_id, resp.topic_id))
            self.call_after_refresh(self.composer.focus)

    def _prompt_topic(self, room_id: str) -> None:
        self.push_screen(
            PromptScreen("New topic", placeholder="Topic name"),
            lambda name: self._create_topic(room_id, name),
        )

    def _create_topic(self, room_id: str, name: str | None) -> None:
        if not name:
            return
        if self._loops["newtopic"].busy:
            return
        self._start(
            "newtopic",
            lambda: poller.create_topic(self._api, room_id, name=name),
            lambda topic: self._topic_created(room_id, topic),
            on_error=lambda exc: self._action_failed("create the topic", exc),
        )

    def _topic_created(self, room_id: str, topic: dict[str, Any]) -> None:
        """Open the new topic at once; the sidebar lists it when the rail next answers."""
        self._rail.forget_etag()
        self._run("rail")
        topic_id = topic.get("topic_id") or topic.get("id")
        if isinstance(topic_id, str):
            self.manual[room_id] = True
            self.open_conversation(state.Conversation(room_id, topic_id))

    def _ensure_topics(self, room_id: str) -> None:
        """Read a room's whole topic rail once (archived topics included) when it is opened.

        One read at a time: a room opened while another's is in flight waits its turn.
        """
        if room_id in self.folds.fetched or not self._started:
            return
        if self._loops["topics"].busy:
            if room_id != self._topics_reading and room_id not in self._topics_waiting:
                self._topics_waiting.append(room_id)
            return
        self._topics_reading = room_id
        self._start(
            "topics",
            lambda: poller.fetch_topic_rail(self._api, room_id),
            lambda topics: self._got_topics(room_id, topics),
            on_error=self._topics_failed,
        )

    def _got_topics(self, room_id: str, topics: list[GroupTopicSummary]) -> None:
        self.folds = replace(self.folds, fetched={**self.folds.fetched, room_id: topics})
        self._next_topics()

    def _topics_failed(self, _exc: Exception) -> bool:
        """That room is left for its next opening to retry; the waiting ones still go."""
        self._next_topics()
        return False

    def _next_topics(self) -> None:
        while self._topics_waiting:
            room_id = self._topics_waiting.pop(0)
            if room_id not in self.folds.fetched:
                self._ensure_topics(room_id)
                return

    # ------------------------------------------------------------------ Todos and Notes panes
    # planning/tui-room-todos-notes.md. The pane takes the thread's place; a room's pane also
    # hides the composer box (its draft is kept). Reads go through the ``apps`` loop (the list,
    # polled every 30s while open), ``note`` (one note) and ``shelf`` (a room's launcher).

    @property
    def you_ids(self) -> set[str]:
        """The ids a todo's ask means you by: your core user id only (not ``you_person_id``)."""
        return {self.you_user_id} if self.you_user_id else set()

    def action_room_apps(self) -> None:
        """``a``: a picker of the installed apps of the room under the cursor (or the open one)."""
        if isinstance(self.screen, ModalScreen):
            return
        room_id = self._room_action_target()
        if room_id is None:
            return
        self._with_shelf(
            room_id, lambda tiles, unavailable: self._launcher(room_id, tiles, unavailable)
        )

    def _with_shelf(self, room_id: str, then: Callable[[list[GroupAppTile], bool], None]) -> None:
        """Hand ``then`` the room's installed apps, reading them first when not held."""
        if (held := self._shelves.get(room_id)) is not None:
            then(*held)
            return
        if self._loops["shelf"].busy:
            self.notify("Still checking this room's apps.", timeout=2)
            return

        def got(shelf: tuple[list[GroupAppTile], bool]) -> None:
            if not shelf[1]:
                self._shelves[room_id] = shelf
            then(*shelf)

        self._start(
            "shelf",
            lambda: poller.fetch_room_shelf(self._api, room_id),
            got,
            on_error=lambda exc: self._action_failed("load the room's apps", exc),
        )

    def _launcher(self, room_id: str, tiles: list[GroupAppTile], unavailable: bool) -> None:
        if not tiles:
            self.notify(
                "Apps unavailable right now." if unavailable else "No apps installed in this room.",
                timeout=3,
            )
            return
        room = next((r for r in self.rooms if r.group_id == room_id), None)
        title = f"Apps in {room.display_name}" if room is not None else "Apps"
        choices = [(t.slug, t.title) for t in tiles]
        self.push_screen(PickerScreen(title, choices), lambda slug: self._picked_app(room_id, slug))

    def _picked_app(self, room_id: str, slug: str | None) -> None:
        if slug is None:
            return
        if slug in state.APP_TITLES:
            self._open_pane(room_id, slug)
            return
        # Any other app has no pane here: it opens in the browser, as the web's launcher does.
        url = f"{self._api.server_url.rstrip('/')}/groups/{room_id}?open={quote(slug, safe='')}"
        self._browse(url)

    def _slash_app(self, text: str) -> bool:
        """``/todo`` or ``/notes`` typed alone in a composer: in a room, open that room's pane
        (when the room has the app); in the Pepper DM, open your own. True when the text was one
        of them."""
        slug = {"/todo": "todo", "/notes": "notes"}.get(text)
        if slug is None:
            return False
        if self.current.is_pepper:
            self._draft().text = ""
            self.composer.load_text("")
            self._open_own_pane(slug)
            return True
        room_id = self.current.room_id
        if room_id is None:
            return False
        title = state.APP_TITLES[slug]

        def consume() -> None:
            # The command stays in the composer until the room's apps answer, so a busy or
            # failed read leaves it there to send again. Text typed since is the user's.
            if self.composer.text.strip() == text:
                self._draft().text = ""
                self.composer.load_text("")

        def decide(tiles: list[GroupAppTile], unavailable: bool) -> None:
            if any(t.slug == slug for t in tiles):
                consume()
                self._open_pane(room_id, slug)
            elif unavailable:
                self.notify("Apps unavailable right now.", timeout=3)
            else:
                consume()
                self.notify(
                    f"{title} isn't installed in this room. Install it from Room info on the web.",
                    timeout=4,
                )

        self._with_shelf(room_id, decide)
        return True

    def _open_pane(self, room_id: str, slug: str) -> None:
        """Show a room's Todos or Notes in place of its thread."""
        # Another room's app: move to that room first, with any open pane still up, so
        # ``open_conversation`` sees it and does not mark the hidden thread read.
        if self.current.room_id != room_id and (
            room := next((r for r in self.rooms if r.group_id == room_id), None)
        ):
            topics = state.topics_by_recency(room)
            # A room with only archived topics has none to open: it gets a conversation with
            # no topic, so the pane, the header and Esc all stay in this room.
            self.open_conversation(
                state.Conversation(room_id, topics[0].topic_id if topics else None)
            )
        self._show_pane(state.AppPaneState(owner=room_id, slug=slug))

    def _open_own_pane(self, slug: str) -> None:
        """Your own Todos or Notes in place of the Pepper DM's thread. The Pepper composer stays
        under it (design decision 10), so the DM is the open conversation while it is up."""
        if self.pane is not None and self.pane.owner is None and self.pane.slug == slug:
            self._pane_home()  # re-entered from its row: back to the list, read again
            return
        if not self.current.is_pepper:
            self.open_conversation(state.PEPPER)  # drops a room's pane on the way
        self._show_pane(state.AppPaneState(owner=None, slug=slug))

    def _show_pane(self, pane: state.AppPaneState) -> None:
        """Put ``pane`` on screen, focus it and read its list."""
        if self.pane is not None:
            self._hide_pane()
        self.pane = pane
        self._pane_layout()
        self._refresh_partial_notice()
        for kind in ("apps", "note"):
            loop = self._loops[kind]
            loop.stop_timer()
            loop.failures = 0
            loop.generation += 1
        self._render_pane(reset=True)
        self.refresh_chrome()
        self.sidebar.select_key(self.pane.key)
        self.query_one(AppPane).focus_scroller()
        self._run("apps")

    def _pane_layout(self) -> None:
        """Thread and composer box, or the pane: whichever the state says is on screen."""
        pane = self.pane
        self.query_one(AppPane).display = pane is not None
        self.thread.display = pane is None
        self.query_one("#compose-box").display = pane is None or pane.owner is None
        self.composer.placeholder = state.pane_placeholder(pane, PLACEHOLDER)

    def _hide_pane(self) -> None:
        """Drop the pane and put the thread back. Its reads are dropped as stale."""
        self.pane = None
        self._refresh_partial_notice()
        for kind in ("apps", "note"):
            loop = self._loops[kind]
            loop.stop_timer()
            loop.generation += 1
        self._pane_layout()

    def _close_pane(self, *, notice: str = "") -> None:
        """Back to the room's current topic (the one under the pane), at its newest rows; for
        your own pane, back to the Pepper DM.

        A pane belongs to one room (design §10): moving to another room's app lands on that
        room's newest topic when it has one, so closing returns there, not to the room the user
        came from."""
        own = self.pane is not None and self.pane.owner is None
        self._hide_pane()
        if own:
            # Your own pane sat over the Pepper DM: back to it, with the cursor on its row.
            self.dm.read()
            self._render_dm(new_rows=0, reset=True)
            self.sidebar.select_key("pepper")
        else:
            self._render_topic(new_rows=0, reset=True)
        self.refresh_chrome()
        self.thread.focus_scroller()
        if notice:
            self.notify(notice, timeout=4)

    def _pane_home(self) -> None:
        """Enter on the room's app row: back to the pane's list, read again."""
        pane = self.pane
        if pane is None:
            return
        self._end_note()
        self._render_pane(reset=True)
        self.refresh_chrome()  # the header drops the note's name
        self.query_one(AppPane).focus_scroller()
        self._run("apps")

    def _render_pane(self, *, reset: bool = False) -> None:
        pane = self.pane
        if pane is None or not self._mounted():
            return
        now = self._now()
        if pane.slug == "todo":
            items = apps_pane.todo_items(pane, you_ids=self.you_ids, now=now, hour24=self.hour24)
        elif pane.note_id is not None:
            items = apps_pane.note_items(pane, now=now)
        else:
            items = apps_pane.notes_items(pane, now=now)
        host = self.query_one(AppPane)
        host.scroller.note_open = pane.note_id is not None
        host.show(
            items, pane.selected, slug=pane.slug, reset=reset, composer_below=pane.owner is None
        )
        host.show_strip(apps_pane.strip_items(pane.exchanges))

    def _read_pane(self) -> None:
        """Read the open pane's list (the Notes list also when a note is open: it is behind it)."""
        pane = self.pane
        if pane is None:
            return
        if pane.slug == "todo" and pane.owner is None:
            self._start(
                "apps",
                lambda: poller.fetch_own_todos(self._api, mine=pane.mine),
                lambda found: self._got_own_todos(pane, found),
                on_error=lambda exc: self._pane_failed(pane, exc),
            )
        elif pane.slug == "todo":
            self._start(
                "apps",
                lambda: poller.fetch_todos(self._api, pane.owner, mine=pane.mine),
                lambda todos: self._got_todos(pane, todos),
                on_error=lambda exc: self._pane_failed(pane, exc),
            )
        else:
            self._start(
                "apps",
                lambda: poller.fetch_notes(self._api, pane.owner),
                lambda found: self._got_notes(pane, found),
                on_error=lambda exc: self._pane_failed(pane, exc),
            )

    def _got_own_todos(self, pane: state.AppPaneState, found: poller.OwnTodos) -> None:
        if pane is not self.pane:
            return
        # A failed rooms read leaves your own items on screen under one line saying so.
        # (a failed re-read keeps the sections already on screen, like any other re-read)
        if found.rooms is not None:
            pane.rooms = found.rooms
        pane.rooms_error = found.rooms is None
        self._got_todos(pane, found.todos)

    def _got_todos(self, pane: state.AppPaneState, todos: list[TodoEntry]) -> None:
        if pane is not self.pane:
            return
        self._note_pane_skipped(getattr(todos, "skipped", 0), "_todos_skipped", "todos")
        pane.todos, pane.error = state.keep_placeholders(pane, todos), None
        pane.selected = state.settle_selection(state.pane_rows(pane), pane.selected)
        self._render_pane()

    def _got_notes(self, pane: state.AppPaneState, found: ArtifactListResponse) -> None:
        if pane is not self.pane:
            return
        self._note_pane_skipped(found.skipped, "_notes_skipped", "notes")
        pane.notes, pane.truncated, pane.error = found.items, found.truncated, None
        pane.selected = state.settle_selection(state.pane_rows(pane), pane.selected)
        self._render_pane()
        # An open note is re-read when the list's etag says it changed since it was read
        # (§6.6): the list is the poll, so an unchanged note costs no extra call.
        listed = next((n for n in found.items if n.id == pane.note_id), None)
        if pane.note is not None and listed is not None and listed.etag != pane.note.etag:
            self._read_note()

    def _pane_failed(self, pane: state.AppPaneState, exc: Exception) -> bool:
        """A pane read failed. The last good list stays up with the error over it; ``r`` (or the
        backoff) tries again. A room the caller has left closes its pane. Never True: the loop
        would re-run at once."""
        if pane is not self.pane:
            return False
        if pane.owner is not None and isinstance(exc, ApiError) and exc.status in (403, 404):
            self._close_pane(notice=f"You can't open this room's {pane.title} any more.")
            return False
        pane.error = f"Couldn't load {pane.title} ({_short_error(exc)}). r tries again."
        self._render_pane()
        return False

    def _end_note(self) -> None:
        """Leave an open note for the list (its read, if still running, is dropped as stale)."""
        pane = self.pane
        if pane is None or pane.note_id is None:
            return
        pane.note_id, pane.note_name, pane.note, pane.note_error = None, "", None, None
        self._loops["note"].generation += 1

    def _open_note(self, note_id: str, name: str) -> None:
        pane = self.pane
        if pane is None:
            return
        pane.note_id, pane.note_name, pane.note, pane.note_error = note_id, name, None, None
        self._loops["note"].generation += 1
        self._render_pane(reset=True)
        self.refresh_chrome()
        self._read_note()

    def _read_note(self) -> None:
        pane = self.pane
        if pane is None or pane.note_id is None or self._loops["note"].busy:
            return
        note_id = pane.note_id
        self._start(
            "note",
            lambda: poller.fetch_note(self._api, note_id),
            lambda detail: self._got_note(pane, note_id, detail),
            on_error=lambda exc: self._note_failed(pane, note_id, exc),
        )

    def _got_note(self, pane: state.AppPaneState, note_id: str, detail: ArtifactDetail) -> None:
        if pane is not self.pane or pane.note_id != note_id:
            return
        pane.note, pane.note_name, pane.note_error = detail, detail.name, None
        self._render_pane()
        self.refresh_chrome()

    def _note_failed(self, pane: state.AppPaneState, note_id: str, exc: Exception) -> bool:
        if pane is not self.pane or pane.note_id != note_id:
            return False
        pane.note_error = f"Couldn't open the note ({_short_error(exc)}). r tries again."
        self._render_pane()
        return False

    def on_pane_scroll_move(self, event: PaneScroll.Move) -> None:
        pane = self.pane
        if pane is None or pane.note_id is not None:
            if pane is not None:
                self.query_one(AppPane).scroller.scroll_relative(y=event.step, animate=False)
            return
        pane.selected = state.move_selection(state.pane_rows(pane), pane.selected, event.step)
        self._render_pane()

    def on_pane_scroll_activate(self, _event: PaneScroll.Activate) -> None:
        pane = self.pane
        if pane is None or pane.note_id is not None:
            return
        row = next((r for r in state.pane_rows(pane) if r.key == pane.selected), None)
        if row is None:
            return
        if row.kind == "fold":
            pane.closed_open = not pane.closed_open
            self._render_pane()
        elif row.kind == "note" and row.note is not None:
            self._open_note(row.note.id, row.note.name)
        elif row.kind == "todo" and row.todo is not None:
            text = apps_pane.todo_detail_text(
                row.todo, you_ids=self.you_ids, now=self._now(), hour24=self.hour24
            )
            self.push_screen(InfoScreen(text))

    def on_pane_scroll_back(self, _event: PaneScroll.Back) -> None:
        """Esc: an open note goes back to its list; a list closes the pane."""
        pane = self.pane
        if pane is None:
            return
        if pane.note_id is not None:
            self._end_note()
            self._render_pane(reset=False)
            self.refresh_chrome()
            return
        self._close_pane()

    def on_pane_scroll_asks(self, _event: PaneScroll.Asks) -> None:
        pane = self.pane
        if pane is None or pane.slug != "todo":
            return
        pane.mine = not pane.mine
        pane.todos, pane.rooms, pane.rooms_error, pane.error = None, None, False, None
        self._loops["apps"].generation += 1
        self._render_pane(reset=True)
        self._run("apps")

    def on_pane_scroll_refresh(self, _event: PaneScroll.Refresh) -> None:
        if self.pane is None:
            return
        self._run("apps")
        self._read_note()

    def on_pane_scroll_open_link(self, _event: PaneScroll.OpenLink) -> None:
        pane = self.pane
        if pane is None:
            return
        base = self._api.server_url
        url = None
        if pane.slug == "todo":
            row = next((r for r in state.pane_rows(pane) if r.key == pane.selected), None)
            url = state.todo_source_url(row.todo, base=base) if row and row.todo else None
        elif pane.note is not None:
            url = state.first_text_url(pane.note.body or "", base=base)
        if url is None:
            self.notify("No link here.", timeout=2)
            return
        self._browse(url)

    # ------------------------------------------------------------------ todo writes (P2, §6.7)

    def _selected_todo(self) -> tuple[state.AppPaneState, TodoEntry] | None:
        """The open Todos list and its selected todo, or ``None`` after saying why not."""
        pane = self.pane
        if pane is None or pane.slug != "todo":
            return None
        row = next((r for r in state.pane_rows(pane) if r.key == pane.selected), None)
        if row is None or row.todo is None:
            self.notify("Select a todo first.", timeout=2)
            return None
        return pane, row.todo

    def on_pane_scroll_done(self, _event: PaneScroll.Done) -> None:
        self._todo_verb("done")

    def on_pane_scroll_dismiss(self, _event: PaneScroll.Dismiss) -> None:
        self._todo_verb("dismiss")

    def on_pane_scroll_reopen(self, _event: PaneScroll.Reopen) -> None:
        self._todo_verb("reopen")

    def _todo_verb(self, verb: str) -> None:
        """Mark the selected todo done, dismiss it, or reopen it. The row shows a pending mark
        until the answer; the returned row replaces it."""
        found = self._selected_todo()
        if found is None:
            return
        pane, todo = found
        if todo.id in pane.pending:
            return
        if verb == "reopen" and todo.status == "open":
            self.notify("That todo is already open.", timeout=2)
            return
        if verb != "reopen" and todo.status != "open":
            self.notify("That todo is closed. u reopens it.", timeout=2)
            return
        if self._loops["todo"].busy:
            self.notify("Still saving the last change.", timeout=2)
            return
        owner = state.todo_owner(pane, todo.id)
        pane.pending.add(todo.id)
        self._render_pane()
        what = {"done": "mark the todo done", "dismiss": "dismiss the todo"}.get(
            verb, "reopen the todo"
        )
        self._start(
            "todo",
            lambda: poller.todo_verb(self._api, verb, todo.id, owner),
            lambda entry: self._todo_written(pane, entry, todo.id),
            on_error=lambda exc: self._todo_failed(pane, todo.id, what, exc),
        )

    def _todo_written(self, pane: state.AppPaneState, entry: TodoEntry, pending_id: str) -> None:
        """A write answered: the returned row replaces the pending one at once, then the list is
        read again (a read already in flight is dropped, so it cannot bring the old row back)."""
        pane.pending.discard(pending_id)
        if pane is not self.pane:
            return
        before = state.pane_rows(pane)
        placeholder = pending_id if pending_id.startswith(state.PLACEHOLDER_PREFIX) else None
        state.apply_todo(pane, entry, replacing=placeholder)
        pane.selected = state.reselect(before, pane.selected, state.pane_rows(pane))
        self._render_pane()
        self._loops["apps"].generation += 1
        self._run("apps")

    def _todo_failed(
        self, pane: state.AppPaneState, pending_id: str, what: str, exc: Exception
    ) -> bool:
        """A write failed: the row is as it was (an add's placeholder goes), and the server's
        message shows."""
        pane.pending.discard(pending_id)
        if pane is self.pane:
            before = state.pane_rows(pane)
            if pending_id.startswith(state.PLACEHOLDER_PREFIX):
                state.drop_todo(pane, pending_id)  # an add's placeholder; a real row stays
            pane.selected = state.reselect(before, pane.selected, state.pane_rows(pane))
            self._render_pane()
        return self._action_failed(what, exc)

    def on_pane_scroll_add(self, _event: PaneScroll.Add) -> None:
        """``n``: title, then an optional due date, then (in a room) an optional member to ask.
        On your own Todos it always adds to your own list, never to a room's section."""
        pane = self.pane
        if pane is None or pane.slug != "todo":
            return
        if not pane.loaded:
            self.notify("Todos are still loading.", timeout=2)
            return
        if self._loops["todo"].busy:
            # One todo request at a time, the roster read an add may need included: a second
            # add started while the first one's roster is still loading would race it.
            self.notify("Still saving the last change.", timeout=2)
            return
        self.push_screen(
            PromptScreen("New todo", placeholder="Title", max_length=state.TITLE_MAX),
            lambda title: self._add_due(pane, title),
        )

    def _add_due(self, pane: state.AppPaneState, title: str | None) -> None:
        if not title or pane is not self.pane:
            return
        title = title[: state.TITLE_MAX]
        room = pane.owner is not None
        hint = "YYYY-MM-DD" if room else "YYYY-MM-DD or YYYY-MM-DD HH:MM"

        def chosen(raw: str | None) -> None:
            if raw is None:
                return
            due_date, due_day, error = state.parse_add_due(raw, room=room)
            if error is not None:
                self.notify(error, severity="error", timeout=4)
                self._add_due(pane, title)
                return
            self._add_asked(pane, title, due_date, due_day)

        self.push_screen(
            PromptScreen("Due date", placeholder=f"{hint}, or blank for none", allow_blank=True),
            chosen,
        )

    def _add_asked(
        self, pane: state.AppPaneState, title: str, due_date: str | None, due_day: str | None
    ) -> None:
        """The optional third step, in a room only: pick a member to ask (§6.5). Skipped while
        your own person id is unknown (an older server): the picker could not leave you out."""
        room = pane.owner
        if room is None or self.you_person_id is None or pane is not self.pane:
            self._create_todo(pane, title, due_date, due_day, None)
            return
        roster = self.rosters.get(room)
        if roster is None:

            def got(members: list[GroupRosterMember]) -> None:
                self._got_roster(room, members)
                self._pick_assignee(pane, title, due_date, due_day, members)

            self._start(
                "todo",
                lambda: poller.fetch_roster(self._api, room),
                got,
                on_error=lambda exc: self._action_failed("load the room's members", exc),
            )
            return
        self._pick_assignee(pane, title, due_date, due_day, roster)

    def _pick_assignee(
        self,
        pane: state.AppPaneState,
        title: str,
        due_date: str | None,
        due_day: str | None,
        roster: list[GroupRosterMember],
    ) -> None:
        members = state.assignable_members(roster, self.you_person_id)
        if not members or pane is not self.pane:
            self._create_todo(pane, title, due_date, due_day, None)
            return
        choices = [("", "Nobody: just add it"), *members]

        def picked(person_id: str | None) -> None:
            if person_id is not None:  # Esc cancels the whole add
                self._create_todo(pane, title, due_date, due_day, person_id or None)

        self.push_screen(PickerScreen("Ask a member?", choices), picked)

    def _create_todo(
        self,
        pane: state.AppPaneState,
        title: str,
        due_date: str | None,
        due_day: str | None,
        assignee: str | None,
    ) -> None:
        if pane is not self.pane:
            return
        if self._loops["todo"].busy:
            self.notify("Still saving the last change.", timeout=2)
            return
        owner = pane.owner
        row = state.placeholder_todo(
            pane, title, due_date=due_date, due_day=due_day, now=self._now()
        )
        pane.selected = f"todo:{row.id}"
        self._render_pane()
        self._start(
            "todo",
            lambda: poller.add_todo(
                self._api,
                owner,
                title=title,
                due_date=due_date,
                due_day=due_day,
                assignee_person_id=assignee,
            ),
            lambda entry: self._todo_written(pane, entry, row.id),
            on_error=lambda exc: self._todo_failed(pane, row.id, "add the todo", exc),
        )

    # ------------------------------------------------------------------ Note writes (§6.8)
    # New, edit, delete and tick, for your own notes and a room's alike (``pane.owner`` goes to
    # every call as ``principal``). One write at a time (the ``notewrite`` loop); after each the
    # response is applied at once and the list is read again (§6.6).

    def _note_target(self) -> tuple[str, str] | None:
        """The open note, or the selected one in the list; ``None`` after saying why not."""
        pane = self.pane
        if pane is None or pane.slug != "notes":
            return None
        if pane.note_id is not None:
            return pane.note_id, pane.note_name
        row = next((r for r in state.pane_rows(pane) if r.key == pane.selected), None)
        if row is None or row.note is None:
            self.notify("Select a note first.", timeout=2)
            return None
        return row.note.id, row.note.name

    def _write_busy(self) -> bool:
        if self._loops["notewrite"].busy:
            self.notify("Still saving the last change.", timeout=2)
            return True
        return False

    def _run_editor(self, initial: str, command: str) -> str | None:
        """Hand the terminal to ``$EDITOR`` holding ``initial``; the edited text, or ``None``
        after a notice (no terminal to hand over, or the editor failed).

        Needs a real terminal: under Pilot, or anywhere ``App.suspend`` is not supported, the
        notice points at ``pepper notes <command>`` instead."""
        try:
            with self.suspend():
                # Caught inside the ``with``: ``suspend`` resumes the app only when its block
                # ends normally, and the temp file can fail (a full disk, an unreadable save).
                try:
                    text, error = note_edit.open_in_editor(initial, prefix="pepper-note-")
                except (OSError, UnicodeDecodeError) as exc:
                    text, error = None, f"couldn't use the editor's file: {exc}"
        except SuspendNotSupported:
            self.notify(
                "This terminal can't hand over to an editor. "
                f"Run `pepper notes {command}` from a shell instead.",
                markup=False,
                timeout=6,
            )
            return None
        if error is not None:
            self.notify(sanitize_line(error), severity="error", markup=False, timeout=6)
        return text

    def _note_write_failed(self, what: str, exc: Exception) -> bool:
        """A note write failed. The server's own sentence for a refusal (an imported note that
        can't be edited, a checklist line that has gone) is shown as it is; anything else
        through the usual one-line failure."""
        if isinstance(exc, ApiError) and exc.status in (400, 403, 409) and exc.detail:
            self.notify(sanitize_line(exc.detail), severity="error", markup=False, timeout=6)
            return False
        return self._action_failed(what, exc)

    def on_pane_scroll_new_note(self, _event: PaneScroll.NewNote) -> None:
        pane = self.pane
        if pane is None or pane.slug != "notes" or self._write_busy():
            return
        text = self._run_editor("", "create")
        if text is None:
            return
        parsed = state.split_new_note(text)
        if parsed is None:
            self.notify("Nothing written. No note created.", timeout=3)
            return
        title, body = parsed
        if not body:
            self.notify("A note needs some text under its title. Nothing saved.", timeout=4)
            return
        owner = pane.owner
        self._start(
            "notewrite",
            lambda: self._api.create_artifact(name=title, body=body, principal=owner),
            lambda made: self._note_created(pane, made),
            on_error=lambda exc: self._note_write_failed("create the note", exc),
        )

    def _note_created(self, pane: state.AppPaneState, made: ArtifactCreateResult) -> None:
        self.notify(f"Created {sanitize_line(made.name)}.", markup=False, timeout=3)
        if pane is self.pane:
            pane.selected = f"note:{made.id}"
            self._want("apps")

    def on_pane_scroll_edit_note(self, _event: PaneScroll.EditNote) -> None:
        pane = self.pane
        if (target := self._note_target()) is None or pane is None or self._write_busy():
            return
        note_id = target[0]
        # A fresh read, so the editor holds what is stored now and its etag is the precondition.
        self._start(
            "notewrite",
            lambda: poller.fetch_note(self._api, note_id),
            lambda detail: self._edit_in_editor(pane, detail),
            on_error=lambda exc: self._action_failed("read the note", exc),
        )

    def _edit_in_editor(self, pane: state.AppPaneState, detail: ArtifactDetail) -> None:
        if pane is not self.pane:
            return
        current = detail.body or ""
        text = self._run_editor(current, "edit")
        if text is None:
            return
        if note_edit.texts_match(current, text):
            self.notify("No changes.", timeout=2)
        elif not text.strip():
            self.notify("The note would be empty. Nothing saved.", timeout=4)
        else:
            self._send_edit(pane, detail.id, detail.name, text, detail.etag)

    def _send_edit(
        self, pane: state.AppPaneState, note_id: str, name: str, text: str, etag: str | None
    ) -> None:
        owner = pane.owner
        self._start(
            "notewrite",
            lambda: self._api.edit_artifact(note_id, body=text, principal=owner, if_match=etag),
            lambda saved: self._note_saved(pane, saved),
            on_error=lambda exc: self._edit_rejected(pane, note_id, name, text, exc),
        )

    def _note_saved(self, pane: state.AppPaneState, saved: ArtifactDetail) -> None:
        self.notify(f"Saved {sanitize_line(saved.name)}.", markup=False, timeout=3)
        if pane is self.pane:
            if pane.note_id == saved.id:
                self._apply_written_note(pane, saved.id, saved)
            self._want("apps")

    def _edit_rejected(
        self, pane: state.AppPaneState, note_id: str, name: str, text: str, exc: Exception
    ) -> bool:
        if isinstance(exc, ArtifactConflictError):
            self._edit_conflict(pane, note_id, name, text, exc)
            return False
        return self._note_write_failed("save the note", exc)

    def _edit_conflict(
        self,
        pane: state.AppPaneState,
        note_id: str,
        name: str,
        text: str,
        exc: ArtifactConflictError,
    ) -> None:
        """The note changed since it was read (412). As ``pepper notes edit`` does: the user's
        text is saved beside the working directory, the diff is shown, and three choices follow."""
        saved, save_error = note_edit.save_conflict_copy(name, exc.current_etag, text)
        if saved is not None:
            where = f"Your text is saved at {sanitize_line(saved)}."
        else:
            where = f"{sanitize_line(save_error or '')} Your text is in the diff below."
        report = Text()
        report.append("That note has changed since you read it.\n", style="bold")
        report.append(f"{where}\n\n")
        report.append(note_edit.note_diff(exc.current_body or "", text))
        etag = exc.current_etag

        def chosen(choice: str | None) -> None:
            if pane is not self.pane or choice not in ("reopen", "overwrite"):
                kept = f" Your text is kept at {sanitize_line(saved)}." if saved else ""
                self.notify(f"Not saved.{kept}", markup=False, timeout=5)
                return
            if choice == "overwrite":
                self._send_edit(pane, note_id, name, text, etag)
                return
            reopened = self._run_editor(text, "edit")
            if reopened is None:
                return
            if not reopened.strip():
                self.notify("The note would be empty. Nothing saved.", timeout=4)
                return
            self._send_edit(pane, note_id, name, reopened, etag)

        picker = PickerScreen(
            "Save your edit?",
            [
                ("reopen", "Re-open the editor on your text, against the new version"),
                ("overwrite", "Overwrite the new version with your text"),
                # Only a copy that was written is "kept": with none, quitting drops the text.
                ("quit", "Quit (your text stays saved)" if saved else "Quit (your text is lost)"),
            ],
        )
        self.push_screen(InfoScreen(report), lambda _: self.push_screen(picker, chosen))

    def on_pane_scroll_delete_note(self, _event: PaneScroll.DeleteNote) -> None:
        pane = self.pane
        if (target := self._note_target()) is None or pane is None:
            return
        note_id, name = target
        label = sanitize_line(name) or "this note"
        self.push_screen(
            ConfirmScreen(f"Delete {label}?"),
            lambda yes: self._delete_note(pane, note_id, label) if yes else None,
        )

    def _delete_note(self, pane: state.AppPaneState, note_id: str, label: str) -> None:
        if pane is not self.pane or self._write_busy():
            return
        owner = pane.owner
        self._start(
            "notewrite",
            lambda: self._api.delete_artifact(note_id, principal=owner),
            lambda _name: self._note_deleted(pane, note_id, label),
            on_error=lambda exc: self._note_write_failed("delete the note", exc),
        )

    def _note_deleted(self, pane: state.AppPaneState, note_id: str, label: str) -> None:
        self.notify(f"Deleted {label}.", markup=False, timeout=3)
        if pane is not self.pane:
            return
        if pane.note_id == note_id:
            self._end_note()
        pane.notes = [n for n in pane.notes or [] if n.id != note_id]
        pane.selected = state.settle_selection(state.pane_rows(pane), pane.selected)
        self._render_pane(reset=True)
        self.refresh_chrome()
        self._want("apps")

    def on_pane_scroll_tick(self, _event: PaneScroll.Tick) -> None:
        pane = self.pane
        if pane is None or pane.slug != "notes" or pane.note is None or self._write_busy():
            return
        items = state.checklist_items(pane.note.body)
        if not items:
            self.notify("This note has no checklist.", timeout=2)
        elif len(items) == 1:
            self._tick(pane, items[0])
        else:
            self.push_screen(
                PickerScreen("Tick which line?", [(str(i.index), i.label) for i in items]),
                lambda picked: self._tick(pane, items[int(picked)]) if picked is not None else None,
            )

    def _tick(self, pane: state.AppPaneState, item: state.ChecklistItem) -> None:
        note_id = pane.note_id
        if pane is not self.pane or note_id is None or self._write_busy():
            return
        owner = pane.owner
        self._start(
            "notewrite",
            lambda: self._api.toggle_checklist(
                note_id,
                index=item.index,
                checked=not item.checked,
                text=item.text,
                occurrence=item.occurrence,
                matches=item.matches,
                principal=owner,
            ),
            lambda detail: self._ticked(pane, note_id, detail),
            on_error=lambda exc: self._tick_failed(pane, note_id, exc),
        )

    def _ticked(
        self, pane: state.AppPaneState, note_id: str, detail: ArtifactDetail | None
    ) -> None:
        if pane is not self.pane:
            return
        if detail is not None:
            self._apply_written_note(pane, note_id, detail)
        else:
            self._reread_note()
        self._want("apps")

    def _tick_failed(self, pane: state.AppPaneState, note_id: str, exc: Exception) -> bool:
        """A refused tick (409: the line has gone) says why, then the note is read again."""
        self._note_write_failed("tick the line", exc)
        if pane is self.pane and pane.note_id == note_id:
            self._reread_note()
        return False

    def _apply_written_note(
        self, pane: state.AppPaneState, note_id: str, detail: ArtifactDetail
    ) -> None:
        """Show the note as a write left it. A read of it that began before the write is
        dropped, so it can't land afterwards and draw the text from before (§6.6). Once the
        note has been left, the read in flight is another note's, so it is kept."""
        if pane is not self.pane or pane.note_id != note_id:
            return
        self._loops["note"].generation += 1
        self._got_note(pane, note_id, detail)

    def _reread_note(self) -> None:
        """Read the open note again now, dropping a read that began before the write."""
        self._loops["note"].generation += 1
        self._read_note()

    # ------------------------------------------------------------------ Pepper turns (§6.5)

    def _send_turn(self, text: str) -> None:
        self.dm_note = ""
        # Under your own Todos or Notes the turn says which app is on screen, and the reply
        # strip at the pane's foot shows the exchange (design §6.9).
        subject, context = state.pane_subject(self.pane)
        turn = state.DmTurn(text=text, subject=subject, context=context)
        self.turns.append(turn)
        if self.pane is not None and subject is not None:
            state.remember_exchange(self.pane, turn)
            self._render_pane()
        if len(self.turns) > 1:
            self.notify("Sends when Pepper finishes this answer.", timeout=3)
        self._render_dm(new_rows=0, reset=True)
        self._run("turn")

    def _active_turn(self) -> state.DmTurn | None:
        return next((turn for turn in self.turns if turn.active), None)

    def _start_turn(self) -> None:
        """Start the first waiting turn if none is streaming or being checked."""
        if self._quitting or self._active_turn() is not None:
            return
        turn = next((t for t in self.turns if t.phase == "queued"), None)
        if turn is None:
            return
        loop = self._loops["turn"]
        loop.generation += 1
        generation = loop.generation
        loop.in_flight = generation
        # An earlier answered turn's rows may not be in history yet; they are not this turn's.
        turn.snapshot = frozenset(self.dm.entries) | self._answered_ids
        turn.phase, turn.status = "streaming", "Thinking…"
        self._loops["dm"].stop_timer()
        self._paint_dm_status()
        if turn.subject is not None:
            self._render_strip()  # no longer "waiting to send"
        worker = threading.Thread(
            target=self._turn_worker, args=(turn, generation), name="pepper-turn", daemon=True
        )
        worker.start()

    def _turn_worker(self, turn: state.DmTurn, generation: int) -> None:
        """The turn thread: stream, serve client tools, then hand the outcome back."""
        sink = _TurnStatus(
            lambda text: self._post(self._turn_status, turn, generation, text),
            self._api,
            self._provider,
        )
        outcome: str = "ended"
        error: Exception | None = None
        try:
            outcome = turns.run_turn(
                self._api,
                turn.text,
                sink,
                provider=self._provider,
                should_stop=lambda: self._quitting,
                subject=turn.subject,
                client_context=turn.context,
            )
        except (*_EXPECTED, OSError) as exc:
            error = exc
        self._post(self._turn_ended, turn, generation, outcome, sink.payload, error)

    def _turn_status(self, turn: state.DmTurn, generation: int, text: str) -> None:
        if generation != self._loops["turn"].generation or turn.phase != "streaming":
            return
        turn.status = text
        self._paint_dm_status()

    def _turn_ended(
        self,
        turn: state.DmTurn,
        generation: int,
        outcome: str,
        payload: dict[str, Any],
        error: Exception | None,
    ) -> None:
        loop = self._loops["turn"]
        if loop.in_flight == generation:
            loop.in_flight = None
        if not self._mounted() or self.fatal or turn not in self.turns:
            return
        if isinstance(error, ApiError) and error.status == 401:
            self.fail_fatal(LOGIN_HINT)
            return
        if isinstance(error, UpgradeRequiredError):
            self._upgrade_required(error)
            return
        if outcome == "reply" and error is None:
            turn.phase, turn.status = "done", ""
            turn.done_at = time.monotonic()
            turn.reply = str(payload.get("reply") or "")
            turn.user_id = _str_or_none(payload.get("user_message_id"))
            turn.assistant_id = _str_or_none(payload.get("assistant_message_id"))
            self._answered_ids |= turn.known_ids()
        elif outcome == "error" and error is None:
            self.turns.remove(turn)
            turn.phase, turn.status = "done", ""  # (the reply strip reads "no answer")
            message = sanitize_line(str(payload.get("message") or "model service unavailable"))
            self.dm_note = f"Pepper couldn't answer: {message}"
        elif error is not None and isinstance(error, (ApiError, *_NOT_SENT)):
            # Refused before any frame, or never connected: the turn did not run, so the
            # text goes back to the composer to send again by hand.
            self.turns.remove(turn)
            turn.phase = "done"
            self._drop_exchange(turn)  # its text is back in the composer
            self._give_back(turn.text)
            reason = _short_error(error)
            self.dm_note = f"Couldn't send ({reason}). Your message is back in the composer."
        else:
            # The stream dropped (or closed without a reply). The turn may well have run:
            # never send it again; re-read history until its reply shows or time runs out.
            turn.phase, turn.status = "checking", "Connection lost, checking…"
            turn.lost_at = time.monotonic()
        self._settle_turns()
        if self.current.is_pepper:
            self._render_dm(new_rows=0, reset=False)
        self._run("dm")
        self._turn_finished(turn)

    def _turn_finished(self, turn: state.DmTurn) -> None:
        """A turn sent from one of your own panes has ended, lost its stream, or had its answer
        found: the strip shows how it stands. Once it is over the pane reads its list again,
        because Pepper may have just added or ticked something (design §6.9)."""
        if turn.subject is None or self.pane is None:
            return
        # A DM read can return the reply before its frame does, and light the dot for it:
        # the strip shows it now, so it is read.
        shown = turn.reply is not None and turn in self.pane.exchanges
        if shown and turn.assistant_id and self.dm.mark_seen(turn.assistant_id):
            self.refresh_chrome()
        self._render_strip()
        if turn.phase != "checking":
            self._want("apps")

    def _render_strip(self) -> None:
        """Redraw only the reply strip under your own pane, on a turn's phase change (the
        list is drawn by :meth:`_render_pane`). A phase change can narrow what it holds."""
        pane = self.pane
        if pane is None or pane.owner is not None:
            return
        pane.exchanges = state.strip_turns(pane.exchanges)
        self.query_one(AppPane).show_strip(apps_pane.strip_items(pane.exchanges))

    def _drop_exchange(self, turn: state.DmTurn) -> None:
        pane = self.pane
        if pane is not None and turn in pane.exchanges:
            pane.exchanges.remove(turn)

    def _give_back(self, text: str) -> None:
        """Put a refused turn's text back in the Pepper draft. A draft typed since is kept:
        the refused text goes above it, a blank line between, so neither is lost."""
        draft = self.drafts.setdefault(state.PEPPER, state.Draft())
        if self.current.is_pepper:
            draft.text = self.composer.text
        draft.text = f"{text}\n\n{draft.text}" if draft.text.strip() else text
        if self.current.is_pepper:
            self.composer.load_text(draft.text)
            self.composer.move_cursor(self.composer.document.end)

    def _settle_turns(self) -> None:
        """Retire turns whose rows history now shows, or that are past their window, and
        start the next queued turn once nothing is streaming or being checked.

        An answered turn is retired after the window even when history never shows both
        rows (its user row was stored before midnight, and today's history has dropped it).
        """
        entries = self.dm.entries
        now = time.monotonic()
        for turn in list(self.turns):
            if turn.phase == "done" and (
                (turn.reply_landed(entries) and turn.user_landed(entries)) or turn.gave_up(now)
            ):
                self.turns.remove(turn)
            elif turn.phase == "checking" and turn.reply_landed(entries):
                self.turns.remove(turn)
                turn.reply = turn.found_reply(entries) or turn.reply
                turn.assistant_id = turn.reply_id(entries)  # (so the strip can mark it seen)
                turn.phase = "done"
                self.dm_note = ""
                self._turn_finished(turn)
            elif turn.phase == "checking" and turn.gave_up(now):
                self.turns.remove(turn)
                # Not "no answer": the turn may well have run, and its reply can still land.
                turn.phase, turn.status = "done", "no reply yet; it may still show in the DM"
                self.dm_note = "No reply yet. It may still arrive; check back in a moment."
                self._turn_finished(turn)
        if any(turn.phase == "queued" for turn in self.turns):
            self._run("turn")
        self._paint_dm_status()


def _str_or_none(value: object) -> str | None:
    return str(value) if value else None


def _short_error(exc: Exception) -> str:
    """A one-line reason for a status line or a failed row (never a token: see ApiError)."""
    if isinstance(exc, ApiError):
        return f"HTTP {exc.status}"
    if isinstance(exc, httpx.TimeoutException):
        return "timed out"
    if isinstance(exc, httpx.RequestError):
        return "network error"
    return sanitize_line(type(exc).__name__)


class _TurnStatus(turns.TurnSink):
    """Draws a streaming turn in the TUI's status line. Runs on the turn thread, so
    ``status`` must hand its text to the UI thread (the app passes one that does)."""

    def __init__(
        self,
        status: Callable[[str], None],
        api: ApiClient,
        provider: FilesystemProvider | None,
    ) -> None:
        self._status = status
        self.api = api
        self.provider = provider
        self.thought = ""
        #: A refusal or failure notice is on the line. A loading phrase never replaces one (the
        #: server sends phrases in exactly the quiet gaps a notice would otherwise stay up in);
        #: the turn's next real status does, as before.
        self._notice = False
        #: A ``status_phrase`` arrived this turn. Until one does (an older server sends none),
        #: a streaming thought paints its tail live, as it always has.
        self._phrases = False
        #: Labelled ``tool_call``s still waiting on their result, counted by tool name. Each
        #: such result leaves the line alone and uses up one count, so interleaved parallel
        #: calls never bring a labelled tool's raw name back, and any other result (an
        #: unlabelled call, a local tool, a later unlabelled call of the same tool) shows.
        self._labelled: Counter[str] = Counter()
        #: The terminal frame's payload (reply or error), read by the app when the turn ends.
        self.payload: dict[str, Any] = {}

    def _show(self, text: str, *, notice: bool = False) -> None:
        self._notice = notice
        self._status(text)

    def thought_delta(self, text: str, *, first: bool, title: str | None = None) -> None:
        # With loading phrases the line is the server's, so fragments are only accumulated (a
        # repaint per token would fight the phrase); the block that closes the thought paints
        # its tail once. Without them the live tail is the only sign of progress. A section
        # title (``**Title**``, sent by the server) is short and says what Pepper is doing, so
        # it shows whenever one arrives.
        self.thought = text if first else self.thought + text
        if title:
            self._show(f"{title}…")
        elif not self._phrases and (plain := turns.plain_thought(self.thought)).strip():
            self._show(_tail(plain))

    def thought_block(self, text: str, *, streamed: str, title: str | None = None) -> None:
        self.thought = ""
        if title:
            self._show(f"{title}…")
        elif (plain := turns.plain_thought(text)).strip():
            self._show(_tail(plain))

    def retry(self, *, streamed: str) -> None:
        self.thought = ""
        self._show("Retrying…")

    def status_phrase(self, text: str) -> None:
        self._phrases = True
        if not self._notice:
            self._show(text)

    def tool_call(self, payload: dict[str, Any]) -> None:
        if turns.tool_label(payload) is not None:
            self._labelled[str(payload.get("name"))] += 1
        self._show(turns.tool_call_status(payload))

    def tool_result(self, payload: dict[str, Any]) -> None:
        # A friendly label stays up until the next real status (see _ReplTurnSink).
        name = str(payload.get("name"))
        if self._labelled[name] > 0:
            self._labelled[name] -= 1
        else:
            self._show(turns.tool_result_status(payload))

    def client_tools(self, payload: dict[str, Any]) -> None:
        if payload.get("manifest_reason"):
            self._show(f"Local tools refused: {payload['manifest_reason']}", notice=True)

    def client_tool_call(self, payload: dict[str, Any]) -> None:
        self._show(f"Running local tool {payload.get('name') or ''}…")
        answer = turns.answer_client_tool_call(self.api, payload, provider=self.provider)
        if answer is None or answer.post_error is None:
            return
        error = answer.post_error
        if isinstance(error, ApiError) and error.status == 401:
            # The token stopped working: no later request will either. Raised out of the
            # stream so the turn ends and the app takes its fatal login path (_turn_ended).
            raise error
        # A call the server no longer waits on (404) or a network blip: the reply may still
        # come, so the stream is read on.
        self._show(f"Couldn't return {answer.name!r} to the server.", notice=True)

    def reply(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def error(self, payload: dict[str, Any]) -> None:
        self.payload = payload


def _tail(text: str, width: int = 70) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= width else "…" + flat[-(width - 1) :]
