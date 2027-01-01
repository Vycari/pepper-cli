"""Modal screens: the emoji picker, yes/no confirmation, a one-line prompt, the Ctrl+K jump
list and the room-info card.

Every string that came from the server is drawn as a ``Text`` after ``sanitize_line``; none is
ever parsed as Rich markup.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from rich.text import Text
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from pepper_cli.terminal_text import sanitize_line
from pepper_cli.tui import state

if TYPE_CHECKING:
    from collections.abc import Sequence

    from textual import events
    from textual.app import ComposeResult


class PickerScreen(ModalScreen[str | None]):
    """A short list to pick one entry from: Enter (or its number) chooses, Esc cancels."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, choices: Sequence[tuple[str, str]]) -> None:
        """``choices`` are ``(value, label)`` pairs; the value is what the screen answers."""
        super().__init__()
        self._title = title
        self._choices = list(choices)

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Text(self._title, style="bold"))
            yield OptionList(
                *(
                    Option(Text(f"{i}  {sanitize_line(label)}"), id=str(i - 1))
                    for i, (_, label) in enumerate(self._choices, start=1)
                ),
                id="picker-list",
            )
            yield Static(Text("Enter picks · 1-9 picks directly · Esc cancels", style="dim"))

    def on_mount(self) -> None:
        self.query_one(OptionList).highlighted = 0
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(self._choices[event.option_index][0])

    def on_key(self, event: events.Key) -> None:
        if event.character and event.character.isdigit():
            index = int(event.character) - 1
            if 0 <= index < len(self._choices):
                event.stop()
                self.dismiss(self._choices[index][0])

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    """A yes/no question. ``y`` confirms; ``n`` or Esc backs out."""

    AUTO_FOCUS = "#confirm-no"

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y", "yes", "Yes"),
        Binding("n,escape", "no", "No"),
    ]

    def __init__(self, question: str, detail: str = "") -> None:
        super().__init__()
        self._question = question
        self._detail = detail

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Text(self._question, style="bold"), classes="dialog-title")
            if self._detail:
                yield Static(Text(sanitize_line(self._detail)), classes="dialog-detail")
            yield Static(Text("y confirms · n or Esc cancels", style="dim"))
            with Horizontal(classes="dialog-buttons"):
                yield Button("Yes (y)", variant="primary", id="confirm-yes")
                yield Button("Cancel (n)", variant="default", id="confirm-no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "confirm-yes":
            self.dismiss(True)
        else:
            self.dismiss(False)

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class PromptScreen(ModalScreen[str | None]):
    """A one-line text prompt. Enter answers the stripped text; Esc cancels (``None``)."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        *,
        placeholder: str = "",
        max_length: int = 0,
        allow_blank: bool = False,
    ) -> None:
        """``max_length`` stops typing there (0: no cap). ``allow_blank`` lets Enter answer an
        empty line (``""``), for a step that may be skipped; Esc still cancels (``None``)."""
        super().__init__()
        self._title = title
        self._placeholder = placeholder
        self._max_length = max_length
        self._allow_blank = allow_blank

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Text(self._title, style="bold"))
            yield Input(
                placeholder=self._placeholder, max_length=self._max_length, id="prompt-input"
            )
            yield Static(Text("Enter confirms · Esc cancels", style="dim"))

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        value = event.value.strip()
        if value or self._allow_blank:
            self.dismiss(value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class JumpScreen(ModalScreen[state.Conversation | state.OwnApp | None]):
    """``Ctrl+K``: type to filter your own Todos and Notes, Pepper and every room and topic;
    Enter opens the highlighted one."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("up", "move(-1)", "Up", show=False),
        Binding("down", "move(1)", "Down", show=False),
    ]

    def __init__(self, targets: Sequence[state.JumpTarget]) -> None:
        super().__init__()
        self._targets = list(targets)
        self._shown: list[state.JumpTarget] = list(targets)

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Input(placeholder="Jump to a room or topic…", id="jump-input")
            yield OptionList(id="jump-list")

    def on_mount(self) -> None:
        self._refill("")
        self.query_one(Input).focus()

    def _refill(self, query: str) -> None:
        self._shown = state.fuzzy_filter(query, self._targets)
        options = self.query_one(OptionList)
        options.clear_options()
        options.add_options(Option(Text(sanitize_line(t.label))) for t in self._shown)
        options.highlighted = 0 if self._shown else None

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._refill(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._choose(self.query_one(OptionList).highlighted)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self._choose(event.option_index)

    def _choose(self, index: int | None) -> None:
        if index is not None and 0 <= index < len(self._shown):
            self.dismiss(self._shown[index].conversation)

    def action_move(self, step: int) -> None:
        options = self.query_one(OptionList)
        (options.action_cursor_down if step > 0 else options.action_cursor_up)()

    def action_cancel(self) -> None:
        self.dismiss(None)


@dataclass(frozen=True)
class RoomInfoCard:
    """Normalized room-info payload shared by :func:`room_info_text` and :class:`InfoScreen`."""

    display_name: str
    kind: str
    members: tuple[str, ...]
    active_topics: int
    archived_topics: int
    apps_unavailable: bool
    apps: tuple[str, ...]


def parse_room_info(info: dict[str, Any]) -> RoomInfoCard:
    """Normalize ``GET /groups/{id}`` defensively: missing or odd values are skipped rather
    than raised on."""
    display_name = sanitize_line(str(info.get("display_name") or "Room"))
    kind = sanitize_line(str(info.get("kind") or ""))
    members: list[str] = []
    for member in info.get("members") or []:
        if not isinstance(member, dict):
            continue
        name = sanitize_line(str(member.get("display_name") or "?"))
        role = sanitize_line(str(member.get("role") or ""))
        you = " (you)" if member.get("is_you") else ""
        members.append(f"{name}{you}" + (f" · {role}" if role else ""))
    topics = [t for t in info.get("topics") or [] if isinstance(t, dict)]
    active_topics = sum(1 for t in topics if not t.get("archived"))
    archived_topics = len(topics) - active_topics
    apps_raw = info.get("apps")
    apps_dict = apps_raw if isinstance(apps_raw, dict) else {}
    apps_unavailable = bool(apps_dict.get("unavailable"))
    installed: list[str] = []
    if not apps_unavailable:
        for app in apps_dict.get("installed") or []:
            if not isinstance(app, dict):
                continue
            label = app.get("title") or app.get("name") or app.get("app_key") or "app"
            installed.append(sanitize_line(str(label)))
    return RoomInfoCard(
        display_name=display_name,
        kind=kind,
        members=tuple(members),
        active_topics=active_topics,
        archived_topics=archived_topics,
        apps_unavailable=apps_unavailable,
        apps=tuple(installed),
    )


def room_info_text(info: dict[str, Any]) -> Text:
    """The room-info card from ``GET /groups/{id}``. Every field is read defensively: the
    answer is a plain dict, and a missing or odd value is skipped rather than raised on."""
    card = parse_room_info(info)
    out = Text()
    out.append(card.display_name, style="bold")
    if card.kind:
        out.append(f"  ({card.kind})", style="dim")
    out.append(f"\n\nMembers ({len(card.members)})", style="bold")
    for member in card.members:
        out.append(f"\n  {member}")
    out.append("\n\nApps", style="bold")
    if card.apps_unavailable:
        out.append("\n  unavailable right now", style="dim")
    elif not card.apps:
        out.append("\n  none installed", style="dim")
    else:
        for app in card.apps:
            out.append(f"\n  {app}")
    out.append(
        f"\n\nTopics ({card.active_topics} active, {card.archived_topics} archived)",
        style="bold",
    )
    return out


class _RoomInfoSectionHeader(Static):
    """Focusable toggle header for a collapsible Room info section."""

    can_focus = True
    ALLOW_SELECT = False

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("enter,space", "toggle_section", "Toggle section", show=False),
    ]

    def __init__(self, title: str, *, classes: str | None = None) -> None:
        self._title = title
        super().__init__(self._label(False), classes=classes)

    def _label(self, expanded: bool) -> Text:
        arrow = "▼" if expanded else "▶"
        return Text(f"{arrow} {self._title}")

    def set_expanded(self, expanded: bool) -> None:
        self.update(self._label(expanded))

    def action_toggle_section(self) -> None:
        if isinstance(self.parent, _RoomInfoSection):
            self.parent.toggle()

    async def _on_click(self, event: events.Click) -> None:
        self.focus()
        event.stop()
        if isinstance(self.parent, _RoomInfoSection):
            self.parent.toggle()


class _RoomInfoSection(Vertical):
    """A collapsible Room info section starting closed with count in its header."""

    def __init__(self, title: str, items: Sequence[str], *, classes: str | None = None) -> None:
        super().__init__(classes=classes)
        self.expanded = False
        self._header = _RoomInfoSectionHeader(title, classes="info-section-header")
        self._body = Static(Text("\n".join(items)), classes="info-section-body")
        self._body.display = False

    def compose(self) -> ComposeResult:
        yield self._header
        yield self._body

    def toggle(self) -> None:
        self.expanded = not self.expanded
        self._body.display = self.expanded
        self._header.set_expanded(self.expanded)
        if self.expanded:
            self.call_after_refresh(self._header.scroll_visible)


class InfoScreen(ModalScreen[None]):
    """Modal info card: either plain ``Text`` (Esc, q or Enter closes) or a collapsible
    :class:`RoomInfoCard` (Esc or q closes; Enter/Space toggles the focused section)."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,q", "close", "Close"),
        Binding("enter", "close_if_plain", "Close", show=False),
        Binding("up", "nav(-1)", "Previous / scroll up", show=False, priority=True),
        Binding("down", "nav(1)", "Next / scroll down", show=False, priority=True),
    ]

    def __init__(self, body: Text | RoomInfoCard) -> None:
        super().__init__()
        self._body = body

    def _has_collapsibles(self) -> bool:
        if not isinstance(self._body, RoomInfoCard):
            return False
        card = self._body
        return bool(card.members or (not card.apps_unavailable and card.apps))

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            if isinstance(self._body, Text):
                # A long body is taller than the screen: it scrolls (↑/↓, PgUp/PgDn, the
                # wheel) and the closing hint stays in view under it.
                with VerticalScroll(id="info-body"):
                    yield Static(self._body)
                yield Static(Text("Esc closes", style="dim"))
                return

            card = self._body
            has_collapsibles = self._has_collapsibles()
            with VerticalScroll(id="info-body", can_focus=not has_collapsibles):
                title = Text(card.display_name, style="bold")
                if card.kind:
                    title.append(f"  ({card.kind})", style="dim")
                yield Static(title)

                if card.members:
                    yield _RoomInfoSection(
                        f"Members ({len(card.members)})",
                        card.members,
                        classes="info-section",
                    )
                else:
                    empty_members = Text("Members (0)", style="bold")
                    empty_members.append("\n  none", style="dim")
                    yield Static(empty_members, classes="info-section")

                if card.apps_unavailable:
                    unavailable = Text("Apps", style="bold")
                    unavailable.append("\n  unavailable right now", style="dim")
                    yield Static(unavailable, classes="info-section")
                elif card.apps:
                    yield _RoomInfoSection(
                        f"Apps ({len(card.apps)})",
                        card.apps,
                        classes="info-section",
                    )
                else:
                    empty_apps = Text("Apps", style="bold")
                    empty_apps.append("\n  none installed", style="dim")
                    yield Static(empty_apps, classes="info-section")

                yield Static(
                    Text(
                        f"Topics ({card.active_topics} active, {card.archived_topics} archived)",
                        style="bold",
                    ),
                    classes="info-section",
                )

            hint = (
                "↑/↓ scroll · Enter toggle · Esc close"
                if has_collapsibles
                else "↑/↓ scroll · Esc close"
            )
            yield Static(Text(hint, style="dim"))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "close_if_plain":
            return isinstance(self._body, Text)
        return True

    def action_close(self) -> None:
        self.dismiss(None)

    def action_close_if_plain(self) -> None:
        if isinstance(self._body, Text):
            self.dismiss(None)

    def action_nav(self, direction: int) -> None:
        body = self.query_one("#info-body", VerticalScroll)
        headers = (
            list(self.query(_RoomInfoSectionHeader)) if isinstance(self._body, RoomInfoCard) else []
        )
        focused = self.focused
        if not headers or not isinstance(focused, _RoomInfoSectionHeader) or focused not in headers:
            (body.scroll_down if direction > 0 else body.scroll_up)(animate=False)
            return
        if direction > 0 and body.scroll_y < body.max_scroll_y:
            body.scroll_down(animate=False)
            return
        if direction < 0 and body.scroll_y > 0:
            body.scroll_up(animate=False)
            return
        idx = headers.index(focused)
        next_idx = max(0, min(len(headers) - 1, idx + direction))
        if next_idx != idx:
            target = headers[next_idx]
            target.focus()
            target.scroll_visible()


class SplashScreen(ModalScreen[None]):
    """The rare full-screen pepper at TUI start (``pepper_cli.whimsy``).

    Any key or a click closes it, and it closes itself after :attr:`SECONDS`. The app's
    first reads run behind it, so it never delays startup.
    """

    #: How long the pepper stays up on its own.
    SECONDS: ClassVar[float] = 4.0

    def __init__(self, fortune: str) -> None:
        super().__init__(id="splash")
        self._fortune = fortune

    def compose(self) -> ComposeResult:
        from pepper_cli.whimsy import SPLASH_ART

        with Vertical(id="splash-body"):
            yield Static(Text(SPLASH_ART, style="bold green"), id="splash-art")
            yield Static(Text(self._fortune, style="italic"), id="splash-fortune")
            yield Static(Text("any key to continue", style="dim"), id="splash-hint")

    def on_mount(self) -> None:
        self.set_timer(self.SECONDS, self._close)

    def on_key(self, event: events.Key) -> None:
        event.stop()
        self._close()

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self._close()

    def _close(self) -> None:
        if self.is_current:
            self.dismiss(None)
