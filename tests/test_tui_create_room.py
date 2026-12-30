"""Pilot and worker tests for creating a room inside ``pepper tui``."""

from __future__ import annotations

import threading
from collections.abc import Callable
from types import SimpleNamespace

import httpx
import pytest
from rich.text import Text
from textual.widgets import Button, Input, Static

from pepper_cli import api_client
from pepper_cli.secret import SecretStr
from pepper_cli.tui import app as tui_app
from pepper_cli.tui import poller, state
from pepper_cli.tui.screens import ConfirmScreen, InfoScreen, NewRoomScreen, PickerScreen
from tests import tui_support as ts
from tests.tui_support import notices, plain, until


@pytest.fixture(autouse=True)
def _fast_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(state, "ACTIVE_INTERVAL", 0.05)
    monkeypatch.setattr(state, "COOLING_INTERVAL", 0.05)
    monkeypatch.setattr(state, "IDLE_INTERVAL", 0.05)
    monkeypatch.setattr(state, "RAIL_INTERVAL", 0.05)
    monkeypatch.setattr(state, "DM_INTERVAL", 0.05)
    monkeypatch.setattr(state, "BACKOFF_STEPS", (0.05, 0.05, 0.05, 0.05))
    monkeypatch.setattr(tui_app, "utcnow", lambda: ts.NOW)


async def test_zero_room_account_shows_new_room_enabled() -> None:
    server = ts.standard_server()
    server.rooms = []
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: app._groups_loaded)
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        row = app.sidebar._by_key["newroom"].data
        assert row is not None and not row.disabled
        assert app.check_action("new_room", ()) is True


async def test_n_binding_yields_to_composer_and_modals_and_sidebar_row_opens_modal() -> None:
    server = ts.standard_server()
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        # Focus composer: capital N types into composer, does not open modal.
        app.composer.focus()
        await pilot.pause()
        await pilot.press("N")
        await pilot.pause()
        assert app.composer.text == "N"
        assert not isinstance(app.screen, NewRoomScreen)

        # From sidebar, capital N opens NewRoomScreen with contacts focused first.
        app.sidebar.focus()
        await pilot.pause()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        assert app.screen.focused is app.screen.query_one("#room-contacts-input", Input)
        await pilot.press("N")
        await pilot.pause()
        assert app.screen.query_one("#room-contacts-input", Input).value == "N"
        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))

        # Selecting the "+ New room" sidebar row also opens the modal.
        app.sidebar.focus()
        app.sidebar.select_key("newroom")
        await pilot.pause()
        await pilot.press("enter")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))


async def test_degraded_keeps_new_room_visible_disabled_and_notifies() -> None:
    server = ts.standard_server()
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        sig_before = app._binding_signature()
        server.degraded = True
        server.bump()
        await until(pilot, lambda: app.groups_degraded)
        assert app._binding_signature() != sig_before
        row = app.sidebar._by_key["newroom"].data
        assert row is not None and row.disabled
        assert "(unavailable)" in str(app.sidebar._by_key["newroom"].label)
        assert app.check_action("new_room", ()) is True

        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: any("temporarily unavailable" in m for m in seen))
        assert not isinstance(app.screen, NewRoomScreen)


async def test_solo_room_creation_reversed_order_focuses_composer_and_updates_header() -> None:
    server = ts.standard_server()
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        # Ensure provisional header renders while the room is absent from self.rooms on first open.
        gate = threading.Event()
        server.create_group_handler = lambda body: {
            "group_id": "solo-gid",
            "topic_id": "solo-tid",
            "display_name": body["name"],
            "created": True,
        }
        server.gates["GET /api/v1/groups"] = gate
        try:
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            # Enter on empty contacts input advances focus to room name input.
            await pilot.press("enter")
            await pilot.pause()
            assert app.screen.focused is app.screen.query_one("#room-name-input", Input)
            await pilot.press(*"Trip planning")
            await pilot.press("enter")
            await until(pilot, lambda: app.current == state.Conversation("solo-gid", "solo-tid"))
            assert server.created_rooms == [{"people": [], "name": "Trip planning"}]
            # No fallback GET /topics before POST /api/v1/groups (open_conversation's
            # _ensure_topics may fetch the topic rail afterward).
            post_idx = next(
                i
                for i, (m, p, _q) in enumerate(server.requests)
                if m == "POST" and p == "/api/v1/groups"
            )
            assert not any(
                m == "GET" and p == "/api/v1/groups/solo-gid/topics"
                for m, p, _q in server.requests[:post_idx]
            )
            assert "Trip planning" in plain(app, "#header")
            await until(pilot, lambda: app.focused is app.composer)
        finally:
            gate.set()
            server.gates.pop("GET /api/v1/groups", None)

        # Now add the created room on the server and let the dirty rail poll refresh.
        server.rooms.insert(
            0,
            ts.room(
                "solo-gid",
                "Trip planning",
                [ts.topic("solo-tid", "general", "2026-09-16T19:00:00Z")],
            ),
        )
        server.bump()
        await until(pilot, lambda: any(r.group_id == "solo-gid" for r in app.rooms))
        await until(pilot, lambda: "topic:solo-tid" in app.sidebar._by_key)
        await until(
            pilot,
            lambda: getattr(app.sidebar.highlighted_row, "key", None) == "topic:solo-tid",
        )
        assert "solo-gid" not in app._provisional_room_names


async def test_delayed_rail_poll_does_not_hijack_cursor_after_navigation() -> None:
    server = ts.standard_server()
    gate = threading.Event()
    server.create_group_handler = lambda body: {
        "group_id": "solo-gid",
        "topic_id": "solo-tid",
        "display_name": body["name"],
        "created": True,
    }
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        server.gates["GET /api/v1/groups"] = gate
        try:
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            await pilot.press("enter")
            await pilot.press(*"Delayed")
            await pilot.press("enter")
            await until(pilot, lambda: app.current == state.Conversation("solo-gid", "solo-tid"))

            # Navigate away programmatically (as Ctrl+K does) while the rail poll is gated.
            app._jumped(state.Conversation(ts.ROOM_A, ts.TOPIC_A1))
            await until(
                pilot,
                lambda: getattr(app.sidebar.highlighted_row, "key", None) == f"topic:{ts.TOPIC_A1}",
            )
            server.rooms.insert(
                0,
                ts.room(
                    "solo-gid",
                    "Delayed",
                    [ts.topic("solo-tid", "general", "2026-09-16T19:00:00Z")],
                ),
            )
            server.bump()
        finally:
            gate.set()
            server.gates.pop("GET /api/v1/groups", None)

        await until(pilot, lambda: any(r.group_id == "solo-gid" for r in app.rooms))
        await pilot.pause()
        assert getattr(app.sidebar.highlighted_row, "key", None) == f"topic:{ts.TOPIC_A1}"


async def test_contacts_ambiguous_keeps_inputs_and_deduplicates_handles() -> None:
    server = ts.standard_server()
    server.contacts = [
        {"name": "Sam One", "handle": "sam1@example.com"},
        {"name": "Sam Two", "handle": "sam2@example.com"},
        {"name": "Ada", "handle": "ada@example.com"},
    ]
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        contacts_in = app.screen.query_one("#room-contacts-input", Input)
        name_in = app.screen.query_one("#room-name-input", Input)

        contacts_in.value = "ada@example.com, sam"
        name_in.value = "Launch"
        await pilot.click("#room-create")
        await until(
            pilot,
            lambda: (
                isinstance(app.screen, NewRoomScreen)
                and "multiple contacts" in plain(app.screen, "#room-error")
            ),
        )
        assert server.created_rooms == []
        # Both inputs stay intact.
        assert contacts_in.value == "ada@example.com, sam"
        assert name_in.value == "Launch"
        err = plain(app.screen, "#room-error")
        assert "Sam One <sam1@example.com>" in err
        assert "Sam Two <sam2@example.com>" in err

        # Resolve ambiguity and duplicate Ada by token and resolved handle.
        contacts_in.value = "Ada, ada@example.com, sam one, Ada"
        await pilot.click("#room-create")
        await until(pilot, lambda: len(server.created_rooms) == 1)
        assert server.created_rooms[0] == {
            "people": ["ada@example.com", "sam1@example.com"],
            "name": "Launch",
        }


async def test_contacts_validation_and_esc_blocked_while_busy() -> None:
    server = ts.standard_server()
    gate = threading.Event()
    server.gates["POST /api/v1/groups"] = gate
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        contacts_in = app.screen.query_one("#room-contacts-input", Input)
        name_in = app.screen.query_one("#room-name-input", Input)

        # Trailing blank segment rejected inline.
        contacts_in.value = "Ada, "
        name_in.value = "Test"
        await pilot.click("#room-create")
        await pilot.pause()
        assert "blank" in plain(app.screen, "#room-error")
        assert server.created_rooms == []

        # Blank room name shows TUI message, not CLI --name usage.
        contacts_in.value = ""
        name_in.value = "   "
        await pilot.click("#room-create")
        await pilot.pause()
        blank_err = plain(app.screen, "#room-error")
        assert "Enter a room name." in blank_err
        assert "--name" not in blank_err
        assert "pepper rooms create" not in blank_err
        assert server.created_rooms == []

        # >20 contacts rejected inline.
        contacts_in.value = ", ".join(f"u{i}@ex.com" for i in range(21))
        await pilot.click("#room-create")
        await pilot.pause()
        assert "max 20" in plain(app.screen, "#room-error")
        assert server.created_rooms == []

        # Valid submit blocks Esc while POST is in flight.
        contacts_in.value = ""
        name_in.value = "Slow room"
        await pilot.click("#room-create")
        await until(pilot, lambda: app._loops["newroom"].busy)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, NewRoomScreen)
        assert "Creating room" in plain(app.screen, "#room-status")
        assert app.screen.query_one("#room-create", Button).disabled
        gate.set()
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))
        assert len(server.created_rooms) == 1


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("timeout"),
        httpx.ProxyError("proxy http://secret:pw@host"),
    ],
)
async def test_pre_send_errors_stay_open_retry_safe_without_leaking_proxy_url(
    exc: Exception,
) -> None:
    server = ts.standard_server()
    server.raise_on["POST /api/v1/groups"] = exc
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "RetryMe"
        await pilot.click("#room-create")
        await until(
            pilot,
            lambda: (
                isinstance(app.screen, NewRoomScreen)
                and not app.screen.query_one("#room-create", Button).disabled
                and app.screen.query_one("#room-error", Static).display
            ),
        )
        assert "secret:pw" not in plain(app.screen, "#room-error")
        assert app.screen.query_one("#room-name-input", Input).value == "RetryMe"
        post_count = sum(1 for m, p, _q in server.requests if m == "POST" and p == "/api/v1/groups")
        assert post_count == 1


@pytest.mark.parametrize(
    "mode",
    ["pool_timeout", "read_timeout", "http_500", "bad_json", "missing_group_id"],
)
async def test_unconfirmed_errors_close_immediately_warn_and_never_retry(mode: str) -> None:
    server = ts.standard_server()
    if mode == "pool_timeout":
        server.raise_on["POST /api/v1/groups"] = httpx.PoolTimeout("pool")
    elif mode == "read_timeout":
        server.raise_on["POST /api/v1/groups"] = httpx.ReadTimeout("read")
    elif mode == "http_500":
        server.fail["POST /api/v1/groups"] = 500
    elif mode == "bad_json":
        server.create_group_handler = lambda _b: httpx.Response(200, content=b"{not-json")
    elif mode == "missing_group_id":
        server.create_group_handler = lambda _b: {"display_name": "Taxes"}

    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    gate = threading.Event()
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        server.gates["GET /api/v1/groups"] = gate
        try:
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Taxes"
            await pilot.click("#room-create")
            await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))
            await until(pilot, lambda: any("Couldn't confirm creating 'Taxes'" in m for m in seen))
            assert "Taxes" in plain(app, "#notice")
            assert app._pending_create_check is not None
            post_count = sum(
                1 for m, p, _q in server.requests if m == "POST" and p == "/api/v1/groups"
            )
            assert post_count == 1
        finally:
            gate.set()
            server.gates.pop("GET /api/v1/groups", None)


async def test_unconfirmed_reconciliation_single_match_overrides_rail_backoff() -> None:
    server = ts.standard_server()

    def commit_then_timeout(_body: dict[str, object]) -> None:
        server.rooms.insert(
            0,
            ts.room(
                "taxes-gid",
                "Taxes [bold]",
                [ts.topic("taxes-tid", "general", "2026-09-16T20:00:00Z")],
            ),
        )
        server.bump()
        raise httpx.ReadTimeout("lost")

    server.create_group_handler = commit_then_timeout
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: len(app.rooms) == 2)
        # Put rail loop in backoff.
        app._loops["rail"].failures = 4
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "Taxes [bold]"
        await pilot.click("#room-create")
        await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
        # Confirm opens matched room and focuses composer.
        await pilot.press("y")
        await until(pilot, lambda: app.current == state.Conversation("taxes-gid", "taxes-tid"))
        await until(pilot, lambda: app.focused is app.composer)


async def test_unconfirmed_reconciliation_preserves_newly_opened_new_room_screen() -> None:
    server = ts.standard_server()
    gate = threading.Event()

    def commit_then_timeout(_body: dict[str, object]) -> None:
        server.rooms.insert(
            0,
            ts.room(
                "trip-gid",
                "Trip",
                [ts.topic("trip-tid", "general", "2026-09-16T20:00:00Z")],
            ),
        )
        server.bump()
        raise httpx.ReadTimeout("lost")

    server.create_group_handler = commit_then_timeout
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: len(app.rooms) == 2)
        server.gates["GET /api/v1/groups"] = gate
        try:
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Trip"
            await pilot.click("#room-create")
            await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))
            await until(pilot, lambda: app._pending_create_check is not None)

            # Reopen a fresh NewRoomScreen while the forced rail refresh is still gated.
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Lunch"
        finally:
            gate.set()
            server.gates.pop("GET /api/v1/groups", None)

        await until(pilot, lambda: any(r.group_id == "trip-gid" for r in app.rooms))
        await until(
            pilot,
            lambda: any("A new room named 'Trip' appeared in the sidebar." in m for m in seen),
        )
        assert isinstance(app.screen, NewRoomScreen)
        assert app.screen.query_one("#room-name-input", Input).value == "Lunch"


async def test_unconfirmed_reconciliation_multi_match_and_empty_topics() -> None:
    server = ts.standard_server()

    def commit_dupes_then_timeout(_body: dict[str, object]) -> None:
        server.rooms.insert(0, ts.room("d1", "Dupes", []))
        server.rooms.insert(0, ts.room("d2", "Dupes", []))
        server.bump()
        raise httpx.ReadTimeout("lost")

    server.create_group_handler = commit_dupes_then_timeout
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: len(app.rooms) == 2)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "Dupes"
        await pilot.click("#room-create")
        await until(pilot, lambda: isinstance(app.screen, PickerScreen))
        await pilot.press("1")
        await until(pilot, lambda: app.current.room_id in ("d1", "d2"))
        assert app.current.topic_id is None


async def test_created_no_topic_and_created_false_absent_room() -> None:
    server = ts.standard_server()
    server.create_group_handler = lambda body: {
        "group_id": "no-topic-gid",
        "display_name": body["name"],
        "created": False,
    }
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "NoTopic"
        await pilot.click("#room-create")
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))
        await until(pilot, lambda: any("That conversation already existed." in m for m in seen))
        await until(pilot, lambda: any("no topic id was returned" in m for m in seen))
        await until(pilot, lambda: any("may be archived" in m for m in seen))

    # created: false with valid topic_id where group_id is absent after full refresh.
    server2 = ts.standard_server()
    server2.create_group_handler = lambda body: {
        "group_id": "archived-gid",
        "topic_id": "archived-tid",
        "display_name": body["name"],
        "created": False,
    }
    app2 = tui_app.PepperApp(server2.client())
    seen2 = notices(app2)
    async with app2.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app2.sidebar._by_key)
        app2.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app2.screen, NewRoomScreen))
        app2.screen.query_one("#room-name-input", Input).value = "OldRoom"
        await pilot.click("#room-create")
        await until(pilot, lambda: any("That conversation already existed." in m for m in seen2))
        await until(pilot, lambda: any("may be archived" in m for m in seen2))
        assert "archived-gid" not in app2._provisional_room_names


@pytest.mark.parametrize("status", [401, 426])
async def test_401_and_426_pop_new_room_screen(status: int) -> None:
    server = ts.standard_server()
    server.fail["POST /api/v1/groups"] = status
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "AuthFail"
        await pilot.click("#room-create")
        await until(pilot, lambda: app.fatal is not None)
        assert not isinstance(app.screen, NewRoomScreen)
        notice = plain(app, "#notice").lower()
        if status == 401:
            assert "401" in notice
            assert app._upgrade_is_426 is False
        else:
            assert "synthetic failure" in notice
            assert app._upgrade_is_426 is True
            assert app.update_version is not None


async def test_create_room_worker_sanitizes_api_error_detail_and_429_is_pre_send() -> None:
    server = ts.standard_server()
    server.create_group_handler = lambda _b: httpx.Response(
        429, json={"detail": "slow down\x1b[31m [bold]now[/bold]"}
    )
    res = poller.create_room(server.client(), name="Rate", tokens=[])
    assert res.kind == "pre_send"
    assert res.status == 429
    assert "\x1b" not in res.message
    assert "slow down" in res.message


async def test_new_room_screen_closes_after_modal_pushed_over_it_during_create() -> None:
    server = ts.standard_server()
    info_gate = threading.Event()
    post_gate = threading.Event()
    server.gates[f"GET /api/v1/groups/{ts.ROOM_A}"] = info_gate
    server.gates["POST /api/v1/groups"] = post_gate
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.open_conversation(state.Conversation(ts.ROOM_A, ts.TOPIC_A1))
        app.sidebar.focus()
        app.sidebar.select_key(f"topic:{ts.TOPIC_A1}")
        await pilot.pause()
        try:
            await pilot.press("i")
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "StuckRoom"
            await pilot.click("#room-create")
            await until(pilot, lambda: app._loops["newroom"].busy)

            info_gate.set()
            await until(pilot, lambda: isinstance(app.screen, InfoScreen))
            post_gate.set()
            await until(pilot, lambda: not app._loops["newroom"].busy)
        finally:
            info_gate.set()
            post_gate.set()
            server.gates.pop(f"GET /api/v1/groups/{ts.ROOM_A}", None)
            server.gates.pop("POST /api/v1/groups", None)

        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, InfoScreen))
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))


async def test_unexpected_type_error_unlocks_new_room_screen_and_surfaces_error() -> None:
    server = ts.standard_server()
    server.raise_on["POST /api/v1/groups"] = TypeError("unexpected")
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "Boom"
        await pilot.click("#room-create")
        await until(
            pilot,
            lambda: (
                not app._loops["newroom"].busy
                and not app.screen.query_one("#room-create", Button).disabled
            ),
        )
        assert "unexpected" in plain(app.screen, "#room-error")
        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))


async def test_live_stream_reconciles_unconfirmed_create_after_skipped_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(state, "RAIL_INTERVAL", 15.0)
    monkeypatch.setattr(state, "RAIL_INTERVAL_LIVE", 120.0)
    now = [1000.0]
    monkeypatch.setattr(tui_app, "time", SimpleNamespace(monotonic=lambda: now[0]))

    hold = threading.Event()
    server = ts.standard_server()
    server.streams = [ts.StreamScript(frames=[ts.CURSOR_HEAD], hold=hold)]

    def _create_then_corrupt_and_timeout(body: dict[str, object]) -> dict[str, object]:
        server.rooms.append(ts.room("trip-gid", str(body["name"]), [{"topic_id": "x"}]))
        server.bump()
        raise httpx.ReadTimeout("lost")

    server.create_group_handler = _create_then_corrupt_and_timeout
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        try:
            await until(pilot, lambda: len(app.rooms) == 2 and app._stream_healthy)
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Trip"
            await pilot.click("#room-create")

            await until(
                pilot,
                lambda: (
                    app._pending_create_check is not None
                    and app._rail_skipped == 1
                    and not app._loops["rail"].busy
                ),
            )
            delay = app._interval("rail")
            assert delay == 15.0
            assert delay < 60.0

            server.rooms[-1]["topics"][0] = ts.topic(
                "trip-tid", "General", "2026-09-16T18:00:00+00:00"
            )
            server.bump()
            now[0] += delay
            app._run("rail")

            await until(
                pilot,
                lambda: (
                    app._rail_skipped == 0
                    and any(r.group_id == "trip-gid" for r in app.rooms)
                    and not app._loops["rail"].busy
                ),
            )
            assert isinstance(app.screen, ConfirmScreen)
            assert app._unconfirmed_notice == ""
        finally:
            hold.set()


async def test_unconfirmed_reconciliation_offers_late_room_on_subsequent_conditional_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(state, "RAIL_INTERVAL", 15.0)
    monkeypatch.setattr(state, "RAIL_INTERVAL_LIVE", 120.0)
    now = [1000.0]
    monkeypatch.setattr(tui_app, "time", SimpleNamespace(monotonic=lambda: now[0]))

    hold = threading.Event()
    server = ts.standard_server()
    server.streams = [ts.StreamScript(frames=[ts.CURSOR_HEAD], hold=hold)]

    def _timeout_before_commit(_body: dict[str, object]) -> dict[str, object]:
        raise httpx.ReadTimeout("lost")

    server.create_group_handler = _timeout_before_commit
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        try:
            await until(pilot, lambda: len(app.rooms) == 2 and app._stream_healthy)
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Late"
            await pilot.click("#room-create")

            # First forced full refresh completes cleanly with no match yet:
            # the check stays active with target_full relaxed to 0.
            await until(
                pilot,
                lambda: (
                    app._pending_create_check is not None
                    and app._pending_create_check[2] == 0
                    and not app._loops["rail"].busy
                ),
            )
            delay = app._interval("rail")
            assert delay == 15.0
            assert not isinstance(app.screen, ConfirmScreen)

            # Server finishes creating the room before the 60s deadline; next
            # poll is conditional (update.full == 0).
            server.rooms.append(
                ts.room(
                    "late-gid",
                    "Late",
                    [ts.topic("late-tid", "General", "2026-09-16T18:00:00+00:00")],
                )
            )
            server.bump()
            now[0] += delay
            app._run("rail")

            await until(
                pilot,
                lambda: (
                    any(r.group_id == "late-gid" for r in app.rooms) and not app._loops["rail"].busy
                ),
            )
            assert isinstance(app.screen, ConfirmScreen)
            assert app._pending_create_check is None
            assert app._unconfirmed_notice == ""
        finally:
            hold.set()


@pytest.mark.parametrize("with_topic", [False, True])
async def test_retry_after_unconfirmed_excludes_confirmed_group_from_reconciliation(
    with_topic: bool,
) -> None:
    server = ts.standard_server()
    seen_calls = [0]

    def _timeout_then_succeed(body: dict[str, object]) -> dict[str, object]:
        seen_calls[0] += 1
        if seen_calls[0] == 1:
            raise httpx.ReadTimeout("lost")
        server.rooms.append(
            ts.room(
                "trip-2",
                str(body["name"]),
                [ts.topic("trip-2-tid", "General", "2026-09-16T18:00:00+00:00")],
            )
        )
        server.bump()
        resp: dict[str, object] = {
            "group_id": "trip-2",
            "display_name": body["name"],
            "created": True,
        }
        if with_topic:
            resp["topic_id"] = "trip-2-tid"
        return resp

    server.create_group_handler = _timeout_then_succeed
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: len(app.rooms) == 2)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "Trip"
        await pilot.click("#room-create")

        await until(
            pilot,
            lambda: (
                app._pending_create_check is not None
                and app._pending_create_check[2] == 0
                and not app._loops["rail"].busy
            ),
        )
        assert not any(r.display_name == "Trip" for r in app.rooms)

        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "Trip"
        await pilot.click("#room-create")

        await until(
            pilot,
            lambda: any(r.group_id == "trip-2" for r in app.rooms) and not app._loops["rail"].busy,
        )
        await pilot.pause()
        assert not isinstance(app.screen, ConfirmScreen)
        assert not any("appeared in the sidebar" in m for m in seen)
        assert app._pending_create_check is not None
        assert "trip-2" in app._pending_create_check[0]


async def test_concurrent_rail_poll_during_retry_defers_reconciliation() -> None:
    server = ts.standard_server()
    seen_calls = [0]
    committed = threading.Event()
    post_gate = threading.Event()

    def _timeout_then_gated_succeed(body: dict[str, object]) -> dict[str, object]:
        seen_calls[0] += 1
        if seen_calls[0] == 1:
            raise httpx.ReadTimeout("lost")
        server.rooms.append(
            ts.room(
                "trip-2",
                str(body["name"]),
                [ts.topic("trip-2-tid", "General", "2026-09-16T18:00:00+00:00")],
            )
        )
        server.bump()
        committed.set()
        assert post_gate.wait(timeout=10.0)
        return {
            "group_id": "trip-2",
            "topic_id": "trip-2-tid",
            "display_name": body["name"],
            "created": True,
        }

    server.create_group_handler = _timeout_then_gated_succeed
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    async with app.run_test(size=(120, 40)) as pilot:
        try:
            await until(pilot, lambda: len(app.rooms) == 2)
            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Trip"
            await pilot.click("#room-create")

            await until(
                pilot,
                lambda: (
                    app._pending_create_check is not None
                    and app._pending_create_check[2] == 0
                    and not app._loops["rail"].busy
                ),
            )

            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Trip"
            await pilot.click("#room-create")

            await until(pilot, lambda: committed.is_set() and app._loops["newroom"].busy)
            app._run("rail")
            await until(
                pilot,
                lambda: (
                    any(r.group_id == "trip-2" for r in app.rooms) and not app._loops["rail"].busy
                ),
            )
            await pilot.pause()
            assert not any("appeared in the sidebar" in m for m in seen)
            assert app._pending_create_check is not None

            post_gate.set()
            await until(pilot, lambda: not app._loops["newroom"].busy)
            await until(pilot, lambda: not app._loops["rail"].busy)
            await pilot.pause()
            assert not isinstance(app.screen, ConfirmScreen)
            assert not any("appeared in the sidebar" in m for m in seen)
            assert app._pending_create_check is not None
            assert "trip-2" in app._pending_create_check[0]
        finally:
            post_gate.set()


async def test_fail_fatal_before_new_room_screen_mounts() -> None:
    server = ts.standard_server()
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app._open_new_room()
        app.fail_fatal(tui_app.LOGIN_HINT)
        assert app.fatal == tui_app.LOGIN_HINT
        await pilot.pause()
        assert not isinstance(app.screen, NewRoomScreen)
        assert "401" in plain(app, "#notice")


async def test_on_screen_resume_skips_dismiss_while_covered_by_another_modal() -> None:
    server = ts.standard_server()
    app = tui_app.PepperApp(server.client())
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        new_room = app.screen
        assert isinstance(new_room, NewRoomScreen)

        app.push_screen(InfoScreen(Text("info")))
        await until(pilot, lambda: isinstance(app.screen, InfoScreen))

        new_room.request_close()
        assert new_room._close_pending is True

        app.pop_screen()
        app.push_screen(PickerScreen("Pick", [("a", "A")]))
        new_room.on_screen_resume()
        assert new_room._close_pending is True
        await pilot.pause()
        assert isinstance(app.screen, PickerScreen)
        assert new_room._close_pending is True

        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, PickerScreen))
        await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))


async def test_null_topic_id_falls_back_to_topics_default_topic_id() -> None:
    server = ts.standard_server()
    server.create_group_handler = lambda body: (
        server.rooms.insert(
            0,
            ts.room(
                "fallback-gid",
                body["name"],
                [ts.topic("fallback-tid", "general", "2026-09-16T19:00:00Z")],
            ),
        )
        or server.bump()
        or {
            "group_id": "fallback-gid",
            "topic_id": None,
            "display_name": body["name"],
            "created": True,
        }
    )
    server.topic_groups["fallback-gid"] = {
        "group_id": "fallback-gid",
        "default_topic_id": "fallback-tid",
    }
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    async with app.run_test(size=(120, 40)) as pilot:
        await until(pilot, lambda: "newroom" in app.sidebar._by_key)
        app.sidebar.focus()
        await pilot.press("N")
        await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
        app.screen.query_one("#room-name-input", Input).value = "Fallback"
        await pilot.click("#room-create")
        await until(
            pilot, lambda: app.current == state.Conversation("fallback-gid", "fallback-tid")
        )
        await until(pilot, lambda: app.focused is app.composer)
        post_indices = [
            i
            for i, (m, p, _q) in enumerate(server.requests)
            if m == "POST" and p == "/api/v1/groups"
        ]
        assert len(post_indices) == 1
        assert any(
            m == "GET" and p == "/api/v1/groups/fallback-gid/topics"
            for m, p, _q in server.requests[post_indices[0] + 1 :]
        )
        assert not any("no topic id was returned" in m for m in seen)


def _api_for(handler: Callable[[httpx.Request], httpx.Response]) -> api_client.ApiClient:
    return api_client.ApiClient(
        server_url="http://pepper.test",
        token=SecretStr("pep_pat_test"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.parametrize(
    ("post_body", "topics_response"),
    [
        (
            {"group_id": "g-1", "topic_id": None, "display_name": "NullTid", "created": True},
            lambda: httpx.Response(
                200,
                json={
                    "topics": [],
                    "group": {"group_id": "g-1", "default_topic_id": "  t-fb\x1b[31m  "},
                },
            ),
        ),
        (
            {"group_id": "g-2", "display_name": "MissingTid", "created": True},
            lambda: httpx.Response(
                200, json={"topics": [], "group": {"group_id": "g-2", "default_topic_id": "t-2"}}
            ),
        ),
    ],
)
def test_create_room_uses_fallback_default_topic_id(
    post_body: dict, topics_response: Callable[[], httpx.Response]
) -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/api/v1/groups":
            return httpx.Response(201, json=post_body)
        if (
            request.method == "GET"
            and request.url.path == f"/api/v1/groups/{post_body['group_id']}/topics"
        ):
            return topics_response()
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    with _api_for(handler) as api:
        res = poller.create_room(api, name=post_body["display_name"], tokens=[])

    assert res.kind == "created"
    assert res.response is not None
    expected_tid = "t-fb" if post_body["group_id"] == "g-1" else "t-2"
    assert res.response.topic_id == expected_tid
    assert calls == [
        ("POST", "/api/v1/groups"),
        ("GET", f"/api/v1/groups/{post_body['group_id']}/topics"),
    ]


@pytest.mark.parametrize(
    "topics_outcome",
    [
        "null_default",
        "missing_group",
        "http_500",
        "http_404",
        "read_timeout",
        "malformed_json",
    ],
)
def test_create_room_fallback_failure_returns_created_no_topic_without_retrying_post(
    topics_outcome: str,
) -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/api/v1/groups":
            return httpx.Response(
                201,
                json={
                    "group_id": "g-fb",
                    "topic_id": None,
                    "display_name": "NoTopic",
                    "created": True,
                },
            )
        if request.method == "GET" and request.url.path == "/api/v1/groups/g-fb/topics":
            if topics_outcome == "null_default":
                return httpx.Response(
                    200,
                    json={"topics": [], "group": {"group_id": "g-fb", "default_topic_id": None}},
                )
            if topics_outcome == "missing_group":
                return httpx.Response(200, json={"topics": []})
            if topics_outcome == "http_500":
                return httpx.Response(500, json={"detail": "boom"})
            if topics_outcome == "http_404":
                return httpx.Response(404, json={"detail": "missing"})
            if topics_outcome == "read_timeout":
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(200, json=["not", "an", "object"])
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    with _api_for(handler) as api:
        res = poller.create_room(api, name="NoTopic", tokens=[])

    assert res.kind == "created_no_topic"
    assert res.response is not None
    assert res.response.group_id == "g-fb"
    assert res.response.topic_id is None
    assert calls == [
        ("POST", "/api/v1/groups"),
        ("GET", "/api/v1/groups/g-fb/topics"),
    ]


@pytest.mark.parametrize("status", [401, 426])
def test_create_room_fallback_propagates_fatal_statuses(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/v1/groups":
            return httpx.Response(
                201,
                json={
                    "group_id": "g-fatal",
                    "topic_id": None,
                    "display_name": "Fatal",
                    "created": True,
                },
            )
        return httpx.Response(status, json={"detail": "fatal"})

    with _api_for(handler) as api:
        if status == 401:
            with pytest.raises(api_client.ApiError) as exc_info:
                poller.create_room(api, name="Fatal", tokens=[])
            assert exc_info.value.status == 401
        else:
            with pytest.raises(api_client.UpgradeRequiredError):
                poller.create_room(api, name="Fatal", tokens=[])


@pytest.mark.parametrize("present_during_busy_poll", [True, False])
async def test_failed_second_create_replays_deferred_reconciliation(
    present_during_busy_poll: bool,
) -> None:
    server = ts.standard_server()
    server.create_group_handler = lambda _body: (_ for _ in ()).throw(httpx.ReadTimeout("lost"))
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    rail_gate = threading.Event()
    contact_gate = threading.Event()
    async with app.run_test(size=(120, 40)) as pilot:
        try:
            await until(pilot, lambda: len(app.rooms) == 2 and not app._loops["rail"].busy)
            server.gates["GET /api/v1/groups"] = rail_gate
            server.gates["GET /api/v1/people/contacts/search"] = contact_gate

            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Trip"
            await pilot.click("#room-create")

            await until(
                pilot,
                lambda: (
                    not isinstance(app.screen, NewRoomScreen)
                    and app._pending_create_check is not None
                    and app._pending_create_check[2] > 0
                ),
            )

            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-contacts-input", Input).value = "unknown_person"
            app.screen.query_one("#room-name-input", Input).value = "Budget"
            await pilot.click("#room-create")
            await until(pilot, lambda: app._loops["newroom"].busy)

            if present_during_busy_poll:
                server.rooms.append(
                    ts.room(
                        "trip-1",
                        "Trip",
                        [ts.topic("trip-1-tid", "General", "2026-09-16T18:00:00+00:00")],
                    )
                )
                server.bump()
            rail_gate.set()
            server.gates.pop("GET /api/v1/groups", None)
            await until(pilot, lambda: not app._loops["rail"].busy)
            if present_during_busy_poll:
                await until(pilot, lambda: any(r.group_id == "trip-1" for r in app.rooms))
            assert app._pending_create_check is not None

            contact_gate.set()
            await until(
                pilot,
                lambda: (
                    not app._loops["newroom"].busy
                    and isinstance(app.screen, NewRoomScreen)
                    and not app.screen.query_one("#room-create", Button).disabled
                ),
            )

            if present_during_busy_poll:
                await until(pilot, lambda: app._pending_create_check is None)
                assert any("A new room named 'Trip' appeared in the sidebar." in m for m in seen)
                assert isinstance(app.screen, NewRoomScreen)
            else:
                assert app._pending_create_check is not None
                assert app._pending_create_check[2] == 0
                await pilot.press("escape")
                await until(pilot, lambda: not isinstance(app.screen, NewRoomScreen))
                server.rooms.append(
                    ts.room(
                        "trip-1",
                        "Trip",
                        [ts.topic("trip-1-tid", "General", "2026-09-16T18:00:00+00:00")],
                    )
                )
                server.bump()
                app._run("rail")
                await until(pilot, lambda: not app._loops["rail"].busy)
                await until(pilot, lambda: isinstance(app.screen, ConfirmScreen))
                assert app._pending_create_check is None
        finally:
            rail_gate.set()
            contact_gate.set()
            server.gates.pop("GET /api/v1/groups", None)
            server.gates.pop("GET /api/v1/people/contacts/search", None)


async def test_unexpected_error_in_second_create_replays_deferred_reconciliation() -> None:
    server = ts.standard_server()
    calls = [0]
    error_gate = threading.Event()

    def _timeout_then_error(_body: dict[str, object]) -> dict[str, object]:
        calls[0] += 1
        if calls[0] == 1:
            raise httpx.ReadTimeout("lost")
        assert error_gate.wait(timeout=10.0)
        raise TypeError("boom")

    server.create_group_handler = _timeout_then_error
    app = tui_app.PepperApp(server.client())
    seen = notices(app)
    rail_gate = threading.Event()
    async with app.run_test(size=(120, 40)) as pilot:
        try:
            await until(pilot, lambda: len(app.rooms) == 2 and not app._loops["rail"].busy)
            server.gates["GET /api/v1/groups"] = rail_gate

            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Trip"
            await pilot.click("#room-create")

            await until(
                pilot,
                lambda: (
                    not isinstance(app.screen, NewRoomScreen)
                    and app._pending_create_check is not None
                    and app._pending_create_check[2] > 0
                ),
            )

            app.sidebar.focus()
            await pilot.press("N")
            await until(pilot, lambda: isinstance(app.screen, NewRoomScreen))
            app.screen.query_one("#room-name-input", Input).value = "Budget"
            await pilot.click("#room-create")
            await until(pilot, lambda: app._loops["newroom"].busy and calls[0] == 2)

            server.rooms.append(
                ts.room(
                    "trip-1",
                    "Trip",
                    [ts.topic("trip-1-tid", "General", "2026-09-16T18:00:00+00:00")],
                )
            )
            server.bump()
            rail_gate.set()
            server.gates.pop("GET /api/v1/groups", None)
            await until(pilot, lambda: any(r.group_id == "trip-1" for r in app.rooms))
            await until(pilot, lambda: not app._loops["rail"].busy)
            assert app._pending_create_check is not None

            error_gate.set()
            await until(pilot, lambda: not app._loops["newroom"].busy)
            await until(pilot, lambda: app._pending_create_check is None)
            assert any("A new room named 'Trip' appeared in the sidebar." in m for m in seen)
        finally:
            rail_gate.set()
            error_gate.set()
            server.gates.pop("GET /api/v1/groups", None)
