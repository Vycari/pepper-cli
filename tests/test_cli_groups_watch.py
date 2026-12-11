"""``pepper rooms watch`` — the agent member's event stream, as one line per event.

``ApiClient.watch_agent_events`` is replaced by a scripted fake: each call is
one connection, which yields its frames and then ends or raises. When the
script runs out the fake raises ``KeyboardInterrupt``, which is how a person
stops the real command, so every test terminates the way the command does.
The reconnect sleep is recorded instead of slept.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.api_client import FeedFrame
from pepper_cli.secret import SecretStr

_GROUP = "00000000-0000-0000-0000-0000000000a1"
_PERSON = "00000000-0000-0000-0000-0000000000d1"
_TOPIC = "00000000-0000-0000-0000-0000000000b1"
_MESSAGE = "00000000-0000-0000-0000-0000000000c1"


@pytest.fixture(autouse=True)
def _logged_in(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_agt_abc"))


def _event(event_id: int, kind: str = "message.created") -> FeedFrame:
    return FeedFrame(
        kind=kind,
        id=event_id,
        payload={
            "id": event_id,
            "kind": kind,
            "group_id": _GROUP,
            "person_id": _PERSON,
            "payload": {"topic_id": _TOPIC, "message_id": _MESSAGE},
            "created_at": "2026-10-01T12:00:00+00:00",
        },
    )


def _cursor(n: int) -> FeedFrame:
    return FeedFrame(kind="cursor", id=n, payload={"cursor": n})


def _head_cursor(n: int) -> FeedFrame:
    return FeedFrame(kind="cursor", id=n, payload={"cursor": n, "head": True})


def _error(slug: str, *, retry: bool) -> FeedFrame:
    return FeedFrame(kind="error", id=None, payload={"error": slug, "retry": retry})


class _Connection:
    def __init__(self, *frames: FeedFrame, then: Exception | None = None) -> None:
        self.frames = frames
        self.then = then


class _Watch:
    """The scripted ``watch_agent_events`` and what it was called with."""

    def __init__(self, *connections: _Connection | Exception) -> None:
        self.connections = list(connections)
        self.calls: list[dict[str, int | None]] = []
        #: The ``start`` argument of each call (``"head"`` or ``None``).
        self.starts: list[str | None] = []
        self.sleeps: list[float] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> _Watch:
        outer = self

        class FakeApi:
            def __init__(self, *, server_url, token, **_kw) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return None

            def watch_agent_events(self, *, since=0, last_event_id=None, start=None):
                outer.calls.append({"since": since, "last_event_id": last_event_id})
                outer.starts.append(start)
                if not outer.connections:
                    raise KeyboardInterrupt
                item = outer.connections.pop(0)
                if isinstance(item, Exception):
                    raise item
                yield from item.frames
                if item.then is not None:
                    raise item.then

        monkeypatch.setattr(api_client, "ApiClient", FakeApi)
        monkeypatch.setattr(cli.time, "sleep", self.sleeps.append)
        return self


def _watch(monkeypatch, *connections) -> _Watch:
    return _Watch(*connections).install(monkeypatch)


def _lines(capsys) -> list[str]:
    return capsys.readouterr().out.splitlines()


def test_json_prints_the_event_fields_plus_the_cursor(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_event(7)))

    assert cli.main(["rooms", "watch", "--json"]) == 0

    (line,) = _lines(capsys)
    assert json.loads(line) == {**_event(7).payload, "cursor": 7}


def test_the_human_line_is_short_and_names_the_ids_to_read(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_event(7)))

    assert cli.main(["rooms", "watch"]) == 0

    (line,) = _lines(capsys)
    assert line == (
        f"#7 message.created group={_GROUP} person={_PERSON} "
        f"topic_id={_TOPIC} message_id={_MESSAGE}"
    )


def test_a_cursor_frame_is_silent_by_default_and_a_json_line_under_json(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_cursor(20)))
    assert cli.main(["rooms", "watch"]) == 0
    assert _lines(capsys) == []

    _watch(monkeypatch, _Connection(_event(3), _cursor(20)))
    assert cli.main(["rooms", "watch", "--json"]) == 0
    event, cursor = (json.loads(line) for line in _lines(capsys))
    assert event["cursor"] == 3
    assert cursor == {"kind": "cursor", "cursor": 20}


def test_since_is_the_first_connects_resume_point(monkeypatch):
    watch = _watch(monkeypatch)

    assert cli.main(["rooms", "watch", "--since", "41"]) == 0

    assert watch.calls == [{"since": 41, "last_event_id": None}]


def test_the_cursor_file_supplies_the_start_and_since_overrides_it(monkeypatch, tmp_path):
    cursor_file = tmp_path / "cursor"
    cursor_file.write_text("17\n")

    watch = _watch(monkeypatch)
    assert cli.main(["rooms", "watch", "--cursor-file", str(cursor_file)]) == 0
    assert watch.calls == [{"since": 17, "last_event_id": None}]

    watch = _watch(monkeypatch)
    assert cli.main(["rooms", "watch", "--cursor-file", str(cursor_file), "--since", "5"]) == 0
    assert watch.calls == [{"since": 5, "last_event_id": None}]


def test_a_missing_cursor_file_starts_at_the_live_edge(monkeypatch, tmp_path, capsys):
    watch = _watch(monkeypatch, _Connection(_head_cursor(5)))

    cli.main(["rooms", "watch", "--cursor-file", str(tmp_path / "nope")])

    # No position is sent: the server reads the head only when neither is given.
    assert watch.calls[0] == {"since": None, "last_event_id": None}
    assert watch.starts[0] == "head"
    assert "Starting at the live edge" in " ".join(capsys.readouterr().err.split())


def test_a_server_that_ignores_start_is_not_announced_as_the_live_edge(monkeypatch, capsys):
    # It replays from the beginning and sends no cursor frame first.
    _watch(monkeypatch, _Connection(_event(1)))

    cli.main(["rooms", "watch"])

    assert "live edge" not in capsys.readouterr().err


def test_a_plain_cursor_is_a_skip_point_not_the_live_edge(monkeypatch, capsys):
    # A server that ignored ``start`` can open its replay with a plain cursor: it names a
    # resume point, so no live edge is announced.
    _watch(monkeypatch, _Connection(_cursor(1), _event(2)))

    cli.main(["rooms", "watch"])

    assert "live edge" not in capsys.readouterr().err


def test_no_cursor_file_and_no_since_also_start_at_the_live_edge(monkeypatch):
    watch = _watch(monkeypatch)

    cli.main(["rooms", "watch"])

    assert watch.calls == [{"since": None, "last_event_id": None}]
    assert watch.starts == ["head"]


def test_start_beginning_replays_from_zero_and_says_nothing(monkeypatch, tmp_path, capsys):
    watch = _watch(monkeypatch)

    cli.main(["rooms", "watch", "--start", "beginning", "--cursor-file", str(tmp_path / "nope")])

    assert watch.calls == [{"since": 0, "last_event_id": None}]
    assert watch.starts == [None]
    assert capsys.readouterr().err == ""


def test_a_saved_position_wins_over_start(monkeypatch, tmp_path, capsys):
    cursor_file = tmp_path / "cursor"
    cursor_file.write_text("5\n")
    for start in ("head", "beginning"):
        watch = _watch(monkeypatch)

        cli.main(["rooms", "watch", "--start", start, "--cursor-file", str(cursor_file)])

        assert watch.calls == [{"since": 5, "last_event_id": None}]
        assert watch.starts == [None]
    assert capsys.readouterr().err == ""


def test_since_wins_over_start_head_and_conflicts_with_start_beginning(monkeypatch, capsys):
    watch = _watch(monkeypatch)
    cli.main(["rooms", "watch", "--start", "head", "--since", "3"])
    assert watch.calls == [{"since": 3, "last_event_id": None}]
    assert watch.starts == [None]
    capsys.readouterr()

    watch = _watch(monkeypatch)
    assert cli.main(["rooms", "watch", "--start", "beginning", "--since", "3"]) == 2
    assert watch.calls == []
    assert "--start beginning cannot be combined with --since" in capsys.readouterr().err


def test_the_head_cursor_frame_is_saved_even_when_no_event_follows(monkeypatch, tmp_path):
    cursor_file = tmp_path / "cursor"
    _watch(monkeypatch, _Connection(_head_cursor(42)))

    cli.main(["rooms", "watch", "--cursor-file", str(cursor_file)])

    assert cursor_file.read_text().strip() == "42"


def test_a_head_start_asks_for_the_head_again_until_it_is_learned(monkeypatch):
    watch = _watch(
        monkeypatch,
        _Connection(then=httpx.ReadError("dropped")),
        _Connection(_head_cursor(42), then=httpx.ReadError("dropped")),
    )

    cli.main(["rooms", "watch"])

    assert watch.calls == [
        {"since": None, "last_event_id": None},
        {"since": None, "last_event_id": None},
        {"since": 42, "last_event_id": 42},
    ]
    assert watch.starts == ["head", "head", None]


def test_the_line_names_the_pepper_room_when_the_event_carries_one():
    event = {
        "id": 7,
        "kind": "message.created",
        "group_id": _GROUP,
        "room_id": "00000000-0000-0000-0000-0000000000e1",
        "payload": {"topic_id": _TOPIC},
    }

    line = cli._watch_event_line(event, as_json=False, cursor=7)

    assert line == (
        f"#7 message.created group={_GROUP} room=00000000-0000-0000-0000-0000000000e1 "
        f"topic_id={_TOPIC}"
    )


def test_a_corrupt_cursor_file_is_an_error_not_a_silent_restart(monkeypatch, tmp_path, capsys):
    cursor_file = tmp_path / "cursor"
    cursor_file.write_text("garbage")
    watch = _watch(monkeypatch)

    assert cli.main(["rooms", "watch", "--cursor-file", str(cursor_file)]) == 2

    assert watch.calls == []
    assert "cursor file" in capsys.readouterr().err


def test_the_cursor_file_follows_each_event_and_each_cursor_frame(monkeypatch, tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    cursor_file = state / "cursor"
    seen_at_print: list[str] = []

    original = cli._emit_line

    def spy(line: str) -> None:
        # What the file held at the moment the event was printed: the cursor
        # moves only after the line is out, so a crash replays, never loses.
        seen_at_print.append(cursor_file.read_text().strip() if cursor_file.exists() else "")
        original(line)

    monkeypatch.setattr(cli, "_emit_line", spy)
    _watch(monkeypatch, _Connection(_event(3), _event(4), _cursor(9)))

    assert cli.main(["rooms", "watch", "--cursor-file", str(cursor_file)]) == 0

    assert seen_at_print == ["", "3"]
    assert cursor_file.read_text() == "9\n"
    # No temp file left behind; the sidecar lock file stays by design (never deleted).
    assert sorted(p.name for p in state.iterdir()) == ["cursor", "cursor.lock"]


def test_the_cursor_file_is_replaced_not_truncated(monkeypatch, tmp_path):
    cursor_file = tmp_path / "cursor"
    cursor_file.write_text("1\n")
    inode_before = cursor_file.stat().st_ino
    _watch(monkeypatch, _Connection(_event(2)))

    cli.main(["rooms", "watch", "--cursor-file", str(cursor_file)])

    assert cursor_file.read_text() == "2\n"
    assert cursor_file.stat().st_ino != inode_before


def test_a_dropped_stream_reconnects_from_the_last_cursor_with_last_event_id(monkeypatch, capsys):
    watch = _watch(
        monkeypatch,
        _Connection(_event(3), then=httpx.ReadError("dropped")),
        _Connection(_event(4), _cursor(12)),
        _Connection(),
    )

    assert cli.main(["rooms", "watch", "--start", "beginning", "--json"]) == 0

    assert watch.calls == [
        {"since": 0, "last_event_id": None},
        {"since": 3, "last_event_id": 3},
        {"since": 12, "last_event_id": 12},
        {"since": 12, "last_event_id": 12},
    ]
    assert [json.loads(line).get("cursor") for line in _lines(capsys)] == [3, 4, 12]


def test_a_stream_the_server_closed_cleanly_reconnects_too(monkeypatch):
    watch = _watch(monkeypatch, _Connection(_event(3)), _Connection())

    assert cli.main(["rooms", "watch"]) == 0

    assert [c["last_event_id"] for c in watch.calls] == [None, 3, 3]


def test_reconnects_back_off_and_a_frame_resets_the_backoff(monkeypatch):
    watch = _watch(
        monkeypatch,
        httpx.ConnectError("down"),
        httpx.ConnectError("down"),
        httpx.ConnectError("down"),
        _Connection(_event(1)),
        httpx.ConnectError("down"),
    )

    cli.main(["rooms", "watch"])

    assert watch.sleeps == [1.0, 2.0, 4.0, 1.0, 2.0]


def test_a_heartbeat_only_connection_resets_the_backoff(monkeypatch):
    """After an outage drives the delay to its cap, a connection that only ever
    sends ``: ping`` is healthy; its next drop waits 1 s, not 30 s."""
    connected = FeedFrame(kind="comment", id=None, payload={"comment": "connected"})
    ping = FeedFrame(kind="comment", id=None, payload={"comment": "ping"})
    watch = _watch(
        monkeypatch,
        *[httpx.ConnectError("down")] * 6,
        _Connection(connected, ping, ping),
        httpx.ConnectError("down"),
    )

    cli.main(["rooms", "watch"])

    assert watch.sleeps[:6] == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]
    assert watch.sleeps[6:] == [1.0, 2.0]


def test_a_groups_outage_backs_off_instead_of_retrying_every_second(monkeypatch):
    """During a groups outage every connection is accepted (``: connected``) and
    then answered with a retryable error. Neither proves the stream healthy, so
    the delay keeps doubling rather than resetting to 1 s on each attempt."""
    connected = FeedFrame(kind="comment", id=None, payload={"comment": "connected"})
    outage = _Connection(connected, _error("groups_unavailable", retry=True))
    watch = _watch(monkeypatch, *[outage] * 5)

    cli.main(["rooms", "watch"])

    assert watch.sleeps == [1.0, 2.0, 4.0, 8.0, 16.0]


def test_the_backoff_is_capped(monkeypatch):
    watch = _watch(monkeypatch, *[httpx.ConnectError("down")] * 8)

    cli.main(["rooms", "watch"])

    assert max(watch.sleeps) == cli._WATCH_BACKOFF_CAP
    assert watch.sleeps[:6] == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]


def test_a_retryable_error_frame_reconnects(monkeypatch):
    watch = _watch(
        monkeypatch,
        _Connection(_event(3), _error("groups_unavailable", retry=True)),
        _Connection(),
    )

    assert cli.main(["rooms", "watch"]) == 0

    assert [c["last_event_id"] for c in watch.calls] == [None, 3, 3]


def test_a_non_retryable_error_frame_exits_nonzero(monkeypatch, capsys):
    watch = _watch(
        monkeypatch, _Connection(_error("agent_unavailable", retry=False)), _Connection()
    )

    assert cli.main(["rooms", "watch"]) == 1

    assert len(watch.calls) == 1
    assert "agent_unavailable" in capsys.readouterr().err


def test_a_revoked_token_exits_nonzero_without_reconnecting(monkeypatch, capsys):
    watch = _watch(
        monkeypatch, api_client.ApiError(status=401, body="", detail="invalid bearer token")
    )

    assert cli.main(["rooms", "watch"]) == 1

    assert len(watch.calls) == 1
    assert watch.sleeps == []
    assert "401" in capsys.readouterr().err


@pytest.mark.parametrize("status", [403, 404])
def test_a_token_that_cannot_watch_exits_nonzero(monkeypatch, status):
    watch = _watch(monkeypatch, api_client.ApiError(status=status, body="", detail="no"))

    assert cli.main(["rooms", "watch"]) == 1

    assert len(watch.calls) == 1


def test_a_server_error_is_waited_out(monkeypatch):
    watch = _watch(
        monkeypatch,
        api_client.ApiError(status=503, body="", detail="Groups service is unavailable."),
        _Connection(),
    )

    assert cli.main(["rooms", "watch"]) == 0

    assert len(watch.calls) == 3
    assert watch.sleeps[0] == 1.0


def test_a_negative_since_is_a_usage_error(monkeypatch):
    watch = _watch(monkeypatch)

    assert cli.main(["rooms", "watch", "--since", "-1"]) == 2

    assert watch.calls == []


# --- the client end of the wire ----------------------------------------------------


def _api(handler) -> api_client.ApiClient:
    return api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_agt_abc"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_the_client_sends_since_and_last_event_id_and_parses_ids():
    seen: dict[str, httpx.Request] = {}
    body = (
        ": connected\n\n"
        'id: 7\nevent: message.created\ndata: {"id":7,"kind":"message.created"}\n\n'
        ": ping\n\n"
        'id: 20\nevent: cursor\ndata: {"cursor":20}\n\n'
        'event: error\ndata: {"error":"groups_unavailable","retry":true}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    with _api(handler) as api:
        frames = list(api.watch_agent_events(since=3, last_event_id=5))

    request = seen["request"]
    assert request.url.path == "/api/v1/groups/events/stream"
    assert dict(request.url.params) == {"since": "3"}
    assert request.headers["last-event-id"] == "5"
    assert request.headers["authorization"] == "Bearer pep_agt_abc"
    assert request.headers["accept"] == "text/event-stream"
    assert [(f.kind, f.id) for f in frames] == [
        ("comment", None),
        ("message.created", 7),
        ("comment", None),
        ("cursor", 20),
        ("error", None),
    ]
    assert frames[3].payload == {"cursor": 20}


def test_a_first_connect_sends_no_last_event_id():
    seen: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        return httpx.Response(200, text="")

    with _api(handler) as api:
        assert list(api.watch_agent_events(since=0)) == []

    assert "last-event-id" not in seen["request"].headers


def test_a_refusal_is_an_api_error_before_any_frame():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "invalid bearer token"})

    with _api(handler) as api, pytest.raises(api_client.ApiError) as raised:
        list(api.watch_agent_events())

    assert raised.value.status == 401


@pytest.mark.parametrize("status", [301, 302, 303, 304, 307, 308])
def test_a_redirect_is_an_api_error_before_any_frame(status: int):
    seen: list[httpx.Request] = []
    body = "" if status == 304 else "moved"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            status,
            text=body,
            headers={"location": "https://elsewhere.example/events/stream"},
        )

    with _api(handler) as api, pytest.raises(api_client.ApiError) as raised:
        list(api.watch_agent_events())

    assert (raised.value.status, raised.value.body) == (status, body)
    assert len(seen) == 1


def test_a_204_is_an_empty_feed():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    with _api(handler) as api:
        assert list(api.watch_agent_events()) == []


def _frames_of(body: str) -> list[FeedFrame]:
    with _api(lambda _r: httpx.Response(200, text=body)) as api:
        return list(api.watch_agent_events())


def test_unknown_kinds_and_fields_pass_through_the_feed_parser():
    frames = _frames_of(
        'retry: 3000\nx-future: 1\nevent: brand.new\ndata: {"a":1,"extra":[2]}\n\n'
        'id: 4\nevent: message.created\ndata: {"id":4}\n\n'
    )
    assert [(f.kind, f.id) for f in frames] == [("brand.new", None), ("message.created", 4)]


@pytest.mark.parametrize(
    "data", ["not json", "[1]", '"scalar"', "7", "null", '{"a":'], ids=lambda d: d
)
def test_a_malformed_event_payload_is_a_skipped_frame_not_a_silent_drop(data):
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        f"id: 4\nevent: message.created\ndata: {data}\n\n"
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    frames = _frames_of(body)
    # The bad frame is handed on, flagged and empty, with its position, so a consumer moves
    # past it and says so; the frame after it still arrives on the same connection.
    assert [(f.id, f.malformed is not None, f.payload) for f in frames] == [
        (3, False, {"id": 3}),
        (4, True, {}),
        (5, False, {"id": 5}),
    ]
    assert frames[1].kind == "message.created"
    assert frames[1].malformed == "frame data is not a valid JSON object"
    assert data not in frames[1].malformed


def test_an_id_less_unknown_frame_with_an_unreadable_body_is_ignored():
    frames = _frames_of(
        "event: some.future_kind\ndata: not json\n\n"
        "event: other\ndata: [1]\n\n"
        'id: 4\nevent: message.created\ndata: {"id":4}\n\n'
    )
    assert [(f.kind, f.id) for f in frames] == [("message.created", 4)]


def test_an_unreadable_cursor_frame_is_a_skipped_frame_even_without_an_id():
    (frame,) = _frames_of("event: cursor\ndata: not json\n\n")
    assert (frame.kind, frame.id, frame.payload) == ("cursor", None, {})
    assert frame.malformed is not None


@pytest.mark.parametrize(
    "frame",
    [
        "id: 4\nevent: message.created\n\n",
        "id: 4\n\n",
        "id: x4\nevent: message.created\n\n",
        "event: cursor\n\n",
    ],
    ids=["id-and-kind", "id-only", "bad-id", "cursor"],
)
def test_a_positioned_frame_with_no_data_is_a_skipped_frame_not_a_silent_drop(frame):
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        f"{frame}"
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    frames = _frames_of(body)
    assert [f.id for f in frames][::2] == [3, 5]
    assert [f.malformed for f in frames] == [None, "frame has a position but no data", None]
    # A readable id is kept, so the consumer can move past it; a malformed one is not.
    assert frames[1].id == (4 if frame.startswith("id: 4") else None)


def test_an_unpositioned_frame_with_no_data_is_still_ignored():
    frames = _frames_of(
        "event: heartbeat\n\n"
        "retry: 3000\n\n"
        "id:\n\n"
        "event: error\nid: nope\n\n"
        "event: scope\n\n"
        'id: 4\nevent: message.created\ndata: {"id":4}\n\n'
    )
    assert [(f.kind, f.id) for f in frames] == [("message.created", 4)]


def test_an_unreadable_scope_frame_reaches_the_caller_empty():
    frames = _frames_of("event: scope\ndata: not json\n\nevent: scope\ndata: [1]\n\n")
    assert [(f.kind, f.id, f.payload) for f in frames] == [("scope", None, {})] * 2


@pytest.mark.parametrize("bad_id", ["nope", "-1", "1.5", "12abc", "\u00b2"])
def test_a_malformed_event_id_is_a_skipped_frame(bad_id):
    body = f'id: {bad_id}\nevent: message.created\ndata: {{"id":9}}\n\n'
    (frame,) = _frames_of(body)
    assert (frame.id, frame.payload, frame.malformed) == (None, {}, "frame has a malformed id")


def test_cursor_less_and_control_frames_stay_compatible():
    frames = _frames_of(
        ": connected\n\n"
        'event: scope\nid: junk\ndata: {"v":1}\n\n'
        'event: error\nid: junk\ndata: {"error":"x","retry":true}\n\n'
        'event: cursor\nid: 8\ndata: {"cursor":8}\n\n'
        'event: message.created\nid:\ndata: {"id":1}\n\n'
        'event: future.kind\ndata: {"id":1}\n\n'
    )
    assert [(f.kind, f.id) for f in frames] == [
        ("comment", None),
        ("scope", None),
        ("error", None),
        ("cursor", 8),
        ("message.created", None),
        ("future.kind", None),
    ]


def test_a_feed_frame_at_the_size_limit_passes_and_one_over_fails(monkeypatch):
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 64)
    prefix = "data: "
    # ``event:`` and ``id:`` lines count too; build a frame of exactly 64 bytes with one line
    # (the newline counts as a byte).
    exact = prefix + "{" + '"k":"' + "x" * (64 - 1 - len(prefix) - 8) + '"}'
    assert len(exact.encode()) + 1 == 64
    (fits,) = _frames_of(exact + "\n\n")
    assert fits.malformed is None
    (over,) = _frames_of(exact + "x\n\n")
    assert (over.id, over.payload, over.malformed) == (None, {}, "frame larger than 64 bytes")


def test_a_feed_line_at_the_limit_passes_and_one_over_is_skipped_without_a_position(
    monkeypatch,
):
    monkeypatch.setattr(api_client, "MAX_SSE_LINE_BYTES", 32)
    exact = "data: {}" + " " * (32 - len("data: {}"))
    (fits,) = _frames_of(exact + "\n\n")
    assert fits.kind == "message" and fits.malformed is None
    (over,) = _frames_of(exact + " \n\n")
    assert (over.id, over.payload, over.malformed) == (
        None,
        {},
        "line larger than 32 bytes",
    )


def test_a_feed_frame_with_too_many_fields_is_skipped_without_a_position(monkeypatch):
    monkeypatch.setattr(api_client, "MAX_SSE_FIELDS", 3)
    (fits,) = _frames_of('id: 7\nevent: message.created\ndata: {"id":7}\n\n')
    assert (fits.id, fits.malformed) == (7, None)
    (over,) = _frames_of('id: 7\nevent: message.created\ndata: {"id":7}\nretry: 1\n\n')
    assert (over.id, over.payload, over.malformed) == (
        None,
        {},
        "frame has more than 3 fields",
    )


def test_many_small_data_lines_cannot_grow_a_frame_without_bound(monkeypatch):
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 64)
    # Nothing past the limit is buffered, and a frame that runs on past the drain ends the
    # connection rather than being read without end.
    lines = iter(["data: 0123456789"] * 100)
    with pytest.raises(api_client.ApiError):
        list(api_client._iter_feed_frames(lines))


def test_an_oversized_frame_that_never_ends_fails_the_connection(monkeypatch):
    """Greptile P2: a stream that sends ``data:`` lines with no blank line after an oversized
    frame used to be drained forever with nothing yielded, so no caller could stop it."""
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 64)

    def endless():
        yield "id: 4"
        while True:
            yield "data: 0123456789"

    with pytest.raises(api_client.ApiError) as raised:
        list(api_client._iter_feed_frames(endless()))
    assert raised.value.status == 200
    assert "did not end" in str(raised.value)


def test_an_oversized_frame_that_ends_within_the_drain_is_still_skipped(monkeypatch):
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 64)
    # 7 lines of 17 bytes: 119 bytes, past 64 and under 128.
    lines = ["id: 4", *["data: 0123456789"] * 6, "", "id: 5", 'data: {"id":5}', ""]
    frames = list(api_client._iter_feed_frames(iter(lines)))
    assert [(f.id, f.malformed) for f in frames] == [
        (None, "frame larger than 64 bytes"),
        (5, None),
    ]


def test_an_oversized_frame_is_skipped_without_a_position_and_the_stream_goes_on(monkeypatch):
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 64)
    body = (
        'id: 1\nevent: message.created\ndata: {"id":1}\n\n'
        "event: message.created\ndata: " + "x" * 90 + "\nid: 2\n\n"
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
    )
    frames = _frames_of(body)
    assert [(f.kind, f.id, f.malformed) for f in frames] == [
        ("message.created", 1, None),
        ("message.created", None, "frame larger than 64 bytes"),
        ("message.created", 3, None),
    ]


def test_an_oversized_line_is_skipped_and_the_feed_goes_on(monkeypatch):
    monkeypatch.setattr(api_client, "MAX_SSE_LINE_BYTES", 32)
    body = (
        'id: 7\nevent: message.created\ndata: {"id":7}\n\n'
        "id: 8\nevent: message.created\ndata: " + "x" * 40 + "\n\n"
        'id: 9\nevent: message.created\ndata: {"id":9}\n\n'
    )
    frames = list(api_client._iter_feed_frames(iter(body.splitlines())))
    assert [(f.kind, f.id, f.malformed) for f in frames] == [
        ("message.created", 7, None),
        ("message.created", None, "line larger than 32 bytes"),
        ("message.created", 9, None),
    ]


def _parsed_watch(monkeypatch, body: str | list[str]) -> list[dict[str, int | None]]:
    """``rooms watch`` against the real feed parser: one connection per body, then stop the
    run (as Ctrl-C would)."""
    bodies = [body] if isinstance(body, str) else list(body)
    calls: list[dict[str, int | None]] = []

    class FakeApi:
        def __init__(self, **_kw) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return None

        def watch_agent_events(self, *, since=0, last_event_id=None, start=None, **_kw):
            calls.append({"since": since, "last_event_id": last_event_id})
            if len(calls) > len(bodies):
                raise KeyboardInterrupt
            body = bodies[len(calls) - 1]
            yield from api_client._iter_feed_frames(api_client._bounded_lines(iter([body])))

    monkeypatch.setattr(api_client, "ApiClient", FakeApi)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: None)
    return calls


def test_an_oversized_positioned_line_is_skipped_and_the_cursor_advances(
    monkeypatch, capsys, tmp_path
):
    """VR-aac1dcb0: raising on the oversized line made every reconnect replay the same
    positioned frame, so later events never arrived. The frame is skipped without committing
    its id, and the next valid event moves the cursor on."""
    monkeypatch.setattr(api_client, "MAX_SSE_LINE_BYTES", 64)
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        "id: 4\nevent: message.created\ndata: " + "x" * 80 + "\n\n"
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    calls = _parsed_watch(monkeypatch, body)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert "Skipped an unreadable 'message.created' frame (line larger than 64 bytes)" in err
    assert cursor_file.read_text().strip() == "5"
    # The oversized frame's id was never committed; the next connection resumes after 5.
    assert calls[1]["last_event_id"] == 5


def test_an_oversized_line_is_skipped_across_reconnects_without_a_replay_loop(
    monkeypatch, capsys, tmp_path
):
    """The server replays the oversized frame after the drop: it is skipped again from the
    previous cursor, and the later valid event still arrives."""
    monkeypatch.setattr(api_client, "MAX_SSE_LINE_BYTES", 64)
    oversized = "id: 4\nevent: message.created\ndata: " + "x" * 80 + "\n\n"
    bodies = [
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n' + oversized,
        oversized + 'id: 5\nevent: message.created\ndata: {"id":5}\n\n',
    ]
    calls = _parsed_watch(monkeypatch, bodies)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, _err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert cursor_file.read_text().strip() == "5"
    # Resumed from 3, not from the rejected frame's 4, then again from 5.
    assert [c["last_event_id"] for c in calls] == [None, 3, 5]
    assert len(calls) == 3


def test_a_field_flood_is_skipped_and_the_cursor_advances(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(api_client, "MAX_SSE_FIELDS", 3)
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        'id: 4\nevent: message.created\ndata: {"id":4}\nretry: 1\n\n'
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    calls = _parsed_watch(monkeypatch, body)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert "Skipped an unreadable 'message.created' frame (frame has more than 3 fields)" in err
    assert cursor_file.read_text().strip() == "5"
    assert calls[1]["last_event_id"] == 5


def test_an_oversized_frame_leaves_the_cursor_at_the_last_valid_event(
    monkeypatch, capsys, tmp_path
):
    """#420: a terminated frame past the size cap must not commit its id. The connection ends
    after it, so the cursor file and the reconnect both stay at the last valid event."""
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 512)
    oversized = 'id: 4\nevent: message.created\ndata: {"id":4,"pad":"' + "x" * 600 + '"}\n\n'
    body = 'id: 3\nevent: message.created\ndata: {"id":3}\n\n' + oversized
    calls = _parsed_watch(monkeypatch, body)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3]
    assert "Skipped an unreadable 'message.created' frame (frame larger than 512 bytes)" in err
    assert cursor_file.read_text().strip() == "3"
    assert calls[1]["last_event_id"] == 3


def test_an_oversized_frame_is_skipped_and_a_later_event_moves_the_cursor(
    monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 512)
    oversized = 'id: 4\nevent: message.created\ndata: {"id":4,"pad":"' + "x" * 600 + '"}\n\n'
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        + oversized
        + 'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    calls = _parsed_watch(monkeypatch, body)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, _err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert cursor_file.read_text().strip() == "5"
    # The connection went on, so the next one resumes after the later valid event.
    assert calls[1]["last_event_id"] == 5


def test_a_three_mib_line_is_skipped_and_a_later_event_moves_the_cursor(
    monkeypatch, capsys, tmp_path
):
    """VR-bb838be7: a finite line past twice the 1 MiB line limit used to end the connection,
    even though it fits the 4 MiB frame budget, so the watch replayed it forever."""
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        "id: 4\nevent: message.created\ndata: " + "x" * (3 * 1024 * 1024) + "\n\n"
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    calls = _parsed_watch(monkeypatch, body)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert "Skipped an unreadable 'message.created' frame (line larger than 1048576 bytes)" in err
    assert cursor_file.read_text().strip() == "5"
    assert calls[1]["last_event_id"] == 5


def test_a_three_mib_line_replays_from_the_previous_cursor(monkeypatch, capsys, tmp_path):
    line = "data: " + "x" * (3 * 1024 * 1024)
    oversized = "id: 4\nevent: message.created\n" + line + "\n\n"
    bodies = [
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n' + oversized,
        oversized + 'id: 5\nevent: message.created\ndata: {"id":5}\n\n',
    ]
    calls = _parsed_watch(monkeypatch, bodies)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, _err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert cursor_file.read_text().strip() == "5"
    # The replay began at 3, never at the skipped frame's 4.
    assert [c["last_event_id"] for c in calls] == [None, 3, 5]


def test_a_malformed_positioned_frame_is_skipped_and_the_watch_goes_on(
    monkeypatch, capsys, tmp_path
):
    """VR-4266a8f0: one bad frame with a position used to fail every connection at the same
    place, so the watch reconnected into it forever and nothing after it arrived."""
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        "id: 4\nevent: message.created\ndata: [1]\n\n"
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    calls = _parsed_watch(monkeypatch, body)
    cursor_file = tmp_path / "cursor"

    assert cli.main(["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]) == 0

    out, err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert "Skipped an unreadable 'message.created' frame at position 4" in err
    assert cursor_file.read_text().strip() == "5"
    # The connection ended cleanly and the next one resumed past everything it delivered.
    assert calls[1]["last_event_id"] == 5


def test_a_malformed_frame_with_no_readable_position_is_skipped_too(monkeypatch, capsys):
    body = (
        'id: 3\nevent: message.created\ndata: {"id":3}\n\n'
        'id: 4x\nevent: message.created\ndata: {"id":4}\n\n'
        'id: 5\nevent: message.created\ndata: {"id":5}\n\n'
    )
    _parsed_watch(monkeypatch, body)

    assert cli.main(["rooms", "watch", "--json"]) == 0

    out, err = capsys.readouterr()
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5]
    assert "Skipped an unreadable 'message.created' frame (frame has a malformed id)" in err


def test_the_cursor_file_helpers_round_trip(tmp_path: Path):
    path = str(tmp_path / "c")
    assert cli._read_cursor_state(path) is None
    cli._write_cursor_file(path, 42)
    assert cli._read_cursor_state(path) == 42


def test_the_cursor_write_does_not_follow_a_planted_symlink(tmp_path):
    """The temp sibling is created exclusively under an unpredictable name, so a
    symlink planted at the old predictable path cannot redirect the write."""
    import os

    state = tmp_path / "state"
    state.mkdir()
    victim = state / "victim"
    victim.write_text("keep me\n")
    cursor_file = state / "cursor"
    (state / f".cursor.{os.getpid()}.tmp").symlink_to(victim)

    cli._write_cursor_file(str(cursor_file), 7)

    assert victim.read_text() == "keep me\n"
    assert cursor_file.read_text() == "7\n"
    assert sorted(p.name for p in state.iterdir() if not p.is_symlink()) == [
        "cursor",
        "victim",
    ]


def test_a_closed_reader_ends_the_watch_quietly(monkeypatch, capsys):
    """``pepper rooms watch | head -1``: the reader going away is not a
    cursor-file failure and is not reported as one."""
    _watch(monkeypatch, _Connection(_event(1), _event(2)))
    printed: list[str] = []

    def emit(line: str) -> None:
        if printed:
            raise BrokenPipeError
        printed.append(line)

    monkeypatch.setattr(cli, "_emit_line", emit)

    assert cli.main(["rooms", "watch", "--json"]) == 0
    assert "cursor file" not in capsys.readouterr().err


def test_a_retry_says_why_on_stderr_and_keeps_stdout_clean(monkeypatch, capsys):
    """A run of failures is retried, not fatal, but the operator is told what is
    happening once it is no longer a routine drop; stdout stays one line per
    event for the pipe."""
    _watch(
        monkeypatch,
        api_client.ApiError(503, "unavailable"),
        _Connection(_error("groups_unavailable", retry=True)),
        _Connection(_error("groups_unavailable", retry=True)),
    )

    assert cli.main(["rooms", "watch", "--json"]) == 0

    out, err = capsys.readouterr()
    assert out == ""
    # Only the third consecutive failure speaks.
    assert err.count("Feed unavailable") == 1
    assert "groups_unavailable" in err
    assert "HTTP 503" not in err


def test_one_dropped_connection_that_reconnects_prints_nothing_on_stderr(monkeypatch, capsys):
    watch = _watch(
        monkeypatch,
        _Connection(_event(3), then=httpx.RemoteProtocolError("peer closed connection")),
        _Connection(_event(4)),
    )

    assert cli.main(["rooms", "watch", "--start", "beginning", "--json"]) == 0

    out, err = capsys.readouterr()
    assert err == ""
    assert [json.loads(line)["id"] for line in out.splitlines()] == [3, 4]
    assert watch.sleeps == [1.0, 1.0]


def test_two_failures_in_a_row_are_still_quiet(monkeypatch, capsys):
    _watch(monkeypatch, httpx.ConnectError("down"), httpx.ConnectError("down"), _Connection())

    assert cli.main(["rooms", "watch", "--start", "beginning"]) == 0

    assert capsys.readouterr().err == ""


def test_consecutive_failures_print_the_notice_from_the_nth_and_keep_printing(monkeypatch, capsys):
    n = cli._WATCH_QUIET_FAILURES
    _watch(monkeypatch, *[httpx.ConnectError("down")] * (n + 2))

    cli.main(["rooms", "watch", "--start", "beginning"])

    notices = [line for line in capsys.readouterr().err.splitlines() if line]
    assert len(notices) == 3
    assert all(
        line.startswith("error: Feed unavailable (ConnectError); retrying in ") for line in notices
    )
    assert notices[0].endswith("retrying in 4s.")


def test_a_sign_of_life_restarts_the_quiet_count(monkeypatch, capsys):
    """Failures separated by a healthy frame are not one run."""
    ping = FeedFrame(kind="comment", id=None, payload={"comment": "ping"})
    down = httpx.ConnectError("down")
    _watch(monkeypatch, down, down, _Connection(ping, then=down), down, _Connection())

    assert cli.main(["rooms", "watch", "--start", "beginning"]) == 0

    assert capsys.readouterr().err == ""


def test_a_connection_that_only_says_connected_does_not_restart_the_count(monkeypatch, capsys):
    connected = FeedFrame(kind="comment", id=None, payload={"comment": "connected"})
    down = httpx.ConnectError("down")
    _watch(monkeypatch, down, _Connection(connected, then=down), down)

    cli.main(["rooms", "watch"])

    assert capsys.readouterr().err.count("Feed unavailable") == 1


def test_a_server_restarting_frame_resumes_quietly_and_at_once_from_the_cursor(monkeypatch, capsys):
    watch = _watch(
        monkeypatch,
        _Connection(_event(3), _cursor(5), _error("server_restarting", retry=True)),
        _Connection(_event(6), _event(7)),
    )

    assert cli.main(["rooms", "watch", "--start", "beginning", "--json"]) == 0

    out, err = capsys.readouterr()
    assert err == ""
    assert [json.loads(line)["cursor"] for line in out.splitlines()] == [3, 5, 6, 7]
    assert watch.calls[:2] == [
        {"since": 0, "last_event_id": None},
        {"since": 5, "last_event_id": 5},
    ]
    # The only sleep is the one after the second connection ends cleanly; the
    # reconnect after the restarting frame did not wait.
    assert watch.sleeps == [1.0]


def test_repeated_server_restarting_backs_off_after_the_first_immediate_retry(monkeypatch, capsys):
    restarting = _Connection(_error("server_restarting", retry=True))
    watch = _watch(monkeypatch, *[restarting] * 4)

    cli.main(["rooms", "watch"])

    assert watch.sleeps == [1.0, 2.0, 4.0]
    assert capsys.readouterr().err.count("Feed unavailable (server_restarting)") == 2


def test_a_non_retryable_frame_and_fatal_statuses_still_speak_at_once(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_error("unauthorized", retry=False)))
    assert cli.main(["rooms", "watch", "--start", "beginning"]) == 1
    assert capsys.readouterr().err.startswith("error: The server closed the stream")

    _watch(monkeypatch, api_client.ApiError(status=401, body="", detail="invalid bearer token"))
    assert cli.main(["rooms", "watch", "--start", "beginning"]) == 1
    assert "401" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# --kinds / --ignore-kinds


_CARDS = "message.link_cards_updated"


def _mixed() -> _Connection:
    return _Connection(
        _event(1, "message.created"),
        _event(2, _CARDS),
        _event(3, "mention.created"),
        _event(4, _CARDS),
        _event(5, "member.joined"),
    )


def _printed_ids(capsys) -> list[int]:
    return [json.loads(line)["id"] for line in _lines(capsys)]


def test_no_filter_prints_every_kind(monkeypatch, capsys):
    _watch(monkeypatch, _mixed())
    assert cli.main(["rooms", "watch", "--json"]) == 0
    assert _printed_ids(capsys) == [1, 2, 3, 4, 5]


def test_ignore_kinds_skips_only_the_named_kinds(monkeypatch, capsys):
    _watch(monkeypatch, _mixed())
    assert cli.main(["rooms", "watch", "--json", "--ignore-kinds", _CARDS]) == 0
    assert _printed_ids(capsys) == [1, 3, 5]


def test_kinds_is_an_allow_list(monkeypatch, capsys):
    _watch(monkeypatch, _mixed())
    assert cli.main(["rooms", "watch", "--json", "--kinds", "message.created,mention.created"]) == 0
    assert _printed_ids(capsys) == [1, 3]


def test_ignore_kinds_wins_when_combined_with_kinds(monkeypatch, capsys):
    _watch(monkeypatch, _mixed())
    argv = ["rooms", "watch", "--json", "--kinds", f"message.created,{_CARDS}"]
    argv += ["--ignore-kinds", _CARDS]
    assert cli.main(argv) == 0
    assert _printed_ids(capsys) == [1]


def test_the_filter_applies_to_the_human_output_too(monkeypatch, capsys):
    _watch(monkeypatch, _mixed())
    assert cli.main(["rooms", "watch", "--ignore-kinds", _CARDS]) == 0
    assert [line.split()[:2] for line in _lines(capsys)] == [
        ["#1", "message.created"],
        ["#3", "mention.created"],
        ["#5", "member.joined"],
    ]


def test_an_unknown_kind_is_accepted_and_matches_what_the_service_sends_later(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_event(1, "thing.invented_next_year"), _event(2)))
    assert cli.main(["rooms", "watch", "--json", "--kinds", "thing.invented_next_year"]) == 0
    assert _printed_ids(capsys) == [1]

    _watch(monkeypatch, _Connection(_event(1, "thing.invented_next_year"), _event(2)))
    assert cli.main(["rooms", "watch", "--json", "--ignore-kinds", "not.a.kind"]) == 0
    assert _printed_ids(capsys) == [1, 2]


def test_a_filtered_event_still_advances_the_cursor_file(monkeypatch, tmp_path, capsys):
    """The last event is a filtered one: a restart must resume after it, not replay it."""
    cursor_file = tmp_path / "cursor"
    _watch(monkeypatch, _Connection(_event(1), _event(2, _CARDS), _event(3, _CARDS)))
    argv = ["rooms", "watch", "--json", "--cursor-file", str(cursor_file)]
    assert cli.main([*argv, "--ignore-kinds", _CARDS]) == 0

    assert _printed_ids(capsys) == [1]
    assert cursor_file.read_text() == "3\n"

    watch = _watch(monkeypatch, _Connection(_event(4)))
    assert cli.main([*argv, "--ignore-kinds", _CARDS]) == 0
    assert watch.calls[0]["since"] == 3


def test_a_filtered_event_advances_the_cursor_the_reconnect_resumes_from(monkeypatch, capsys):
    watch = _watch(
        monkeypatch,
        _Connection(_event(1), _event(2, _CARDS), then=httpx.ReadError("dropped")),
        _Connection(_event(3)),
    )
    assert (
        cli.main(["rooms", "watch", "--start", "beginning", "--json", "--ignore-kinds", _CARDS])
        == 0
    )
    assert _printed_ids(capsys) == [1, 3]
    assert [c["since"] for c in watch.calls[:2]] == [0, 2]


def test_a_filtered_event_prints_nothing_not_even_a_cursor_line(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_event(2, _CARDS)))
    assert cli.main(["rooms", "watch", "--json", "--ignore-kinds", _CARDS]) == 0
    assert _lines(capsys) == []


def test_cursor_frames_are_not_subject_to_the_kind_filter(monkeypatch, capsys):
    _watch(monkeypatch, _Connection(_event(1), _cursor(20)))
    assert cli.main(["rooms", "watch", "--json", "--kinds", "mention.created"]) == 0
    assert [json.loads(line) for line in _lines(capsys)] == [{"kind": "cursor", "cursor": 20}]


@pytest.mark.parametrize("flag", ["--kinds", "--ignore-kinds"])
@pytest.mark.parametrize("value", ["", "a,,b", "a,", ","])
def test_an_empty_kind_entry_is_a_usage_error(monkeypatch, capsys, flag, value):
    watch = _watch(monkeypatch, _mixed())
    with pytest.raises(SystemExit) as exc:
        cli.main(["rooms", "watch", flag, value])
    assert exc.value.code == 2
    assert watch.calls == []
