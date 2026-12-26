"""The Messages tree: Pepper first, rooms by recency, topics nested under the open room."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from rich.style import Style
from rich.text import Text
from textual.binding import Binding, BindingType
from textual.message import Message
from textual.widgets import Tree

from pepper_cli.terminal_text import sanitize_line
from pepper_cli.tui.rows import safe_color
from pepper_cli.tui.state import RULE, SidebarRow

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.widgets.tree import TreeNode

DOT = "●"
#: In place of the dot on a row whose unread activity mentions you (§15 C).
MENTION = "@"


def row_label(row: SidebarRow, *, current: bool) -> Text:
    """One line of the tree. Server text is only ever a ``Text`` segment, never markup."""
    label = Text()
    if row.kind == "room":
        label.append("■ ", style=safe_color(row.color) or "")
    name = sanitize_line(row.label)
    if row.kind == "app" or (row.kind == "own_app" and current):
        label.append("▌ ", style="bold")  # an open app: a room's row exists only while open
    if row.kind == "spacer":
        return Text("")
    if row.kind == "rule":
        label.append(name, style="dim")
    elif row.kind == "newroom":
        button_text = f"{name} (unavailable)" if row.disabled else name
        pill = button_text.center(len(RULE))
        label.append(pill, style="dim" if row.disabled else "bold")
    elif row.kind in ("more", "archived", "newtopic", "inactive", "other"):
        label.append(name, style="dim italic")
    else:
        label.append(name, style="bold reverse" if current else "bold" if row.unread else "")
    if row.mention:
        label.append(f" {MENTION}", style="bold")
    elif row.unread:
        label.append(f" {DOT}", style="bold")
    return label


class Sidebar(Tree[SidebarRow]):
    """A flat-row-driven tree: the app owns the rows, this only draws them."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("right", "expand_room", "Expand", show=False),
        Binding("left", "collapse_room", "Collapse", show=False),
    ]

    class RoomToggled(Message):
        """The user asked to expand or collapse a room by hand."""

        def __init__(self, room_id: str, *, expanded: bool) -> None:
            super().__init__()
            self.room_id = room_id
            self.expanded = expanded

    class UserCursorMoved(Message):
        """The user moved the sidebar cursor explicitly (arrow keys or click)."""

    def __init__(self) -> None:
        super().__init__("Messages", id="sidebar")
        self.show_root = False
        self.auto_expand = False
        self.guide_depth = 2
        self._signature: tuple[object, ...] = ()
        self._by_key: dict[str, TreeNode[SidebarRow]] = {}
        #: A row the app asked for by key; a redraw still waiting to restore the old cursor
        #: yields to it.
        self._wanted: str | None = None
        #: False until a redraw has placed the cursor: before that the tree's default cursor
        #: (the first row) is not a choice worth keeping across a second early redraw.
        self._placed = False
        #: Bumped by every redraw, so a restore queued for a redraw since replaced does nothing.
        self._generation = 0

    @property
    def highlighted_row(self) -> SidebarRow | None:
        node = self.cursor_node
        return node.data if node is not None else None

    def set_rows(self, rows: list[SidebarRow], *, current_key: str) -> None:
        """Redraw only when something visible changed; keep the cursor on the same row."""
        signature = (tuple(rows), current_key)
        if signature == self._signature:
            return
        self._signature = signature
        row = self.highlighted_row if self._placed else None
        keep = row.key if row is not None else None
        self.clear()
        self.root.expand()
        self._by_key = {}
        parent: TreeNode[SidebarRow] = self.root
        for row in rows:
            label = row_label(row, current=row.key == current_key)
            if row.kind == "room":
                node = self.root.add(label, data=row, expand=row.expanded)
                parent = node
            elif row.kind in (
                "pepper",
                "newroom",
                "spacer",
                "inactive",
                "other",
                "own_app",
                "rule",
            ):
                node = self.root.add_leaf(label, data=row)
            else:
                node = parent.add_leaf(label, data=row)
            self._by_key[row.key] = node
        self._generation += 1
        self.call_after_refresh(self._restore_cursor, self._generation, keep, current_key)

    def _restore_cursor(self, generation: int, key: str | None, current_key: str | None) -> None:
        if generation != self._generation:
            return  # (a later redraw replaced these nodes; its own restore places the cursor)
        key = self._wanted or key
        node = self._by_key.get(key) if key else None
        if node is None and current_key is not None:
            node = self._by_key.get(current_key)  # (first draw: rest on the open conversation)
        if node is None:
            node = next(iter(self._by_key.values()), None)
        if node is not None:
            _ = self.last_line  # (builds the tree's lines, so the node's line is this tree's)
            self.move_cursor(node)
            self._placed = True

    def has_key(self, key: str) -> bool:
        return key in self._by_key

    def select_key(self, key: str) -> None:
        """Move the cursor to a row by key (used by next-unread)."""
        self._wanted = key
        self.call_after_refresh(self._forget_wanted)
        if (node := self._by_key.get(key)) is not None:
            self.move_cursor(node)

    def _forget_wanted(self) -> None:
        self._wanted = None

    def action_cursor_up(self) -> None:
        super().action_cursor_up()
        self._step_over_rule(super().action_cursor_up)
        self.post_message(self.UserCursorMoved())

    def action_cursor_down(self) -> None:
        super().action_cursor_down()
        self._step_over_rule(super().action_cursor_down)
        self.post_message(self.UserCursorMoved())

    def on_click(self) -> None:
        self.post_message(self.UserCursorMoved())

    def _newroom_box_width(self) -> int:
        region_w = self.scrollable_content_region.width
        available = region_w if region_w > 0 else (self.size.width or 31)
        return max(len(RULE) + 2, available - 1)

    def _newroom_disabled(self) -> bool:
        node = self._by_key.get("newroom")
        return bool(node is not None and node.data is not None and node.data.disabled)

    def _newroom_focused(self) -> bool:
        node = self._by_key.get("newroom")
        return bool(self.has_focus and node is not None and node is self.cursor_node)

    def render_label(self, node: TreeNode[SidebarRow], base_style: Style, style: Style) -> Text:
        row = node.data
        if row is not None and row.kind in ("newroom", "spacer"):
            theme = self.app.theme_variables
            bg = theme.get("background", "#121212")
            fg = theme.get("foreground", "#e0e0e0")
            primary = theme.get("primary", "#0178d4")
            disabled = row.disabled if row.kind == "newroom" else self._newroom_disabled()
            focused = self._newroom_focused()
            border_style = (
                Style(color=fg, bgcolor=bg, dim=True)
                if disabled
                else Style(color=primary, bgcolor=bg, bold=focused)
            )
            meta = Style(meta=style.meta)
            inner = self._newroom_box_width() - 2
            if row.key == "spacer:newroom:top":
                return Text(f"╭{'─' * inner}╮", style=border_style + meta)
            if row.key == "spacer:newroom:bottom":
                return Text(f"╰{'─' * inner}╯", style=border_style + meta)
            if row.kind == "newroom":
                name = sanitize_line(row.label)
                button_text = f"{name} (unavailable)" if disabled else name
                centered = button_text.center(inner)
                text_style = (
                    Style(color=fg, bgcolor=bg, dim=True)
                    if disabled
                    else Style(color=fg, bgcolor=primary, bold=True)
                    if focused
                    else Style(color=fg, bgcolor=bg, bold=True)
                )
                return Text.assemble(
                    ("│", border_style + meta),
                    (centered, text_style + meta),
                    ("│", border_style + meta),
                )
        return super().render_label(node, base_style, style)

    def _step_over_rule(self, step: Callable[[], None]) -> None:
        """The divider rule and spacer lines are not places to rest the cursor."""
        while (row := self.highlighted_row) is not None and row.kind in ("rule", "spacer"):
            before = self.cursor_line
            step()
            if self.cursor_line == before:
                break

    def action_expand_room(self) -> None:
        row = self.highlighted_row
        if row is not None and row.kind == "room" and row.room_id and not row.expanded:
            self.post_message(self.RoomToggled(row.room_id, expanded=True))

    def action_collapse_room(self) -> None:
        row = self.highlighted_row
        if row is None or row.room_id is None:
            return
        if row.kind == "room":
            if row.expanded:
                self.post_message(self.RoomToggled(row.room_id, expanded=False))
        elif (node := self._by_key.get(f"room:{row.room_id}")) is not None:
            self.move_cursor(node)
