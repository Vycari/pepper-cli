"""The person event stream client against a fake SSE server on a real socket.

The server answers one scripted connection per request (event frames, heartbeats, an error
frame, a bare close), and records what each connection asked for. That is what pins the
reconnect rules: ``Last-Event-ID`` after a drop, ``?since=`` after ``cursor_ahead``, a catch-up
once when the stream starts at the head, and giving up on a 403.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from pepper_cli import api_client
from pepper_cli.secret import SecretStr
from pepper_cli.tui import stream
from tests import tui_support as ts

if TYPE_CHECKING:
    from collections.abc import Iterator


@dataclass
class Connection:
    frames: list[bytes] = field(default_factory=list)
    status: int = 200


@dataclass
class FakeSse:
    scripts: list[Connection] = field(default_factory=list)
    #: ``(path, Last-Event-ID, since, Authorization)`` of each connection.
    opens: list[tuple[str, str | None, str | None, str | None]] = field(default_factory=list)
    done: threading.Event = field(default_factory=threading.Event)


@pytest.fixture
def sse() -> Iterator[tuple[FakeSse, api_client.ApiClient]]:
    fake = FakeSse()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlparse(self.path)
            since = parse_qs(url.query).get("since", [None])[0]
            fake.opens.append(
                (
                    url.path,
                    self.headers.get("Last-Event-ID"),
                    since,
                    self.headers.get("Authorization"),
                )
            )
            script = fake.scripts.pop(0) if fake.scripts else Connection()
            if script.status != 200:
                body = json.dumps({"detail": "refused"}).encode()
                self.send_response(script.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for frame in script.frames:
                self.wfile.write(frame)
                self.wfile.flush()
            self.close_connection = True
            if not fake.scripts:
                fake.done.set()

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}", token=SecretStr("pep_pat_test")
    )
    try:
        yield fake, api
    finally:
        server.shutdown()
        server.server_close()


@dataclass
class Recorder:
    frames: list[api_client.FeedFrame] = field(default_factory=list)
    live: list[bool] = field(default_factory=list)
    skipped: list[api_client.FeedFrame] = field(default_factory=list)
    report_skipped: bool = False
    resyncs: int = 0

    def handler(self) -> stream.StreamHandler:
        return stream.StreamHandler(
            on_frame=self.frames.append,
            on_live=self.live.append,
            on_resync=self._resync,
            on_skipped=self.skipped.append if self.report_skipped else None,
        )

    def _resync(self) -> None:
        self.resyncs += 1


def run_until_done(
    fake: FakeSse, api: api_client.ApiClient, rec: Recorder, *, frames: int = 0
) -> stream.PersonStream:
    """Run the stream until every scripted connection was served and ``frames`` event frames
    reached the handler, then stop it."""
    person = stream.PersonStream(api, rec.handler(), delay=lambda _failures: 0.0)
    person.start()
    assert fake.done.wait(timeout=10), "the fake server's scripts were not all used"
    deadline = time.monotonic() + 10
    while len(rec.frames) < frames and time.monotonic() < deadline:
        time.sleep(0.01)
    person.stop()
    person.join(timeout=10)
    return person


def advanced(event_id: int, at: str = "2026-09-16T18:00:00.000001+00:00") -> bytes:
    return ts.read_advanced(ts.TOPIC_A1, at, event_id)


def test_hands_over_events_and_swallows_heartbeats_and_unknown_frames(sse) -> None:
    fake, api = sse
    fake.scripts = [
        Connection(
            [
                b": connected\n\n",
                ts.CURSOR_HEAD,
                ts.HEARTBEAT,
                advanced(2),
                b"event: some.future_kind\ndata: not json\n\n",
                ts.feed_frame("message.created", {"topic_id": ts.TOPIC_A1}, 3),
                b'event: chat.message\ndata: {"message_id": "x"}\n\n',
            ]
        ),
    ]
    rec = Recorder()
    run_until_done(fake, api, rec, frames=3)
    assert [f.kind for f in rec.frames] == [
        "read_state.advanced",
        "message.created",
        "chat.message",
    ]
    assert rec.frames[0].payload["payload"]["last_read_at"] == "2026-09-16T18:00:00.000001+00:00"
    assert fake.opens[0][0] == "/api/v1/groups/events/stream"
    assert fake.opens[0][3] == "Bearer pep_pat_test"  # the PAT, as on every other route
    assert rec.live[0] is True


def test_the_first_connection_starts_at_the_head_and_catches_up_once(sse) -> None:
    fake, api = sse
    fake.scripts = [Connection([ts.CURSOR_HEAD, advanced(2)]), Connection([ts.HEARTBEAT])]
    rec = Recorder()
    run_until_done(fake, api, rec)
    # No position named: no header and no ``since``, so the server starts at its head.
    assert fake.opens[0][1:3] == (None, None)
    assert rec.resyncs == 1


def test_a_plain_cursor_on_a_first_connection_still_catches_up(sse) -> None:
    fake, api = sse
    # Older servers predate the marker and send the first cursor plain. No position named
    # still means the stream starts at the head, so the one catch-up fetch is correct and
    # idempotent; skipping it would miss changes made before the cursor was selected.
    fake.scripts = [Connection([ts.CURSOR_SKIP, advanced(2)])]
    rec = Recorder()
    run_until_done(fake, api, rec, frames=1)
    assert [f.id for f in rec.frames] == [2]
    assert rec.resyncs == 1


def test_a_drop_reconnects_with_last_event_id_and_no_catch_up(sse) -> None:
    fake, api = sse
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(7)]),  # then the connection just closes
        Connection([advanced(8)]),
    ]
    rec = Recorder()
    person = run_until_done(fake, api, rec, frames=2)
    assert fake.opens[1][1:3] == ("7", None)
    assert person.last_id == 8
    assert [f.id for f in rec.frames] == [7, 8]
    assert rec.resyncs == 1  # the head once, not again on a resume
    assert False in rec.live  # the drop was reported


def test_a_malformed_positioned_frame_is_skipped_and_the_stream_goes_on(sse) -> None:
    """VR-4266a8f0: the bad frame used to fail the connection, and every reconnect resumed
    before it and failed there again, so nothing after it ever arrived."""
    fake, api = sse
    fake.scripts = [
        Connection(
            [
                ts.CURSOR_HEAD,
                advanced(3),
                b"id: 4\nevent: message.created\ndata: [1]\n\n",
                advanced(5),
            ]
        ),
        Connection([ts.HEARTBEAT]),
    ]
    rec = Recorder()
    skipped: list[api_client.FeedFrame] = []
    handler = stream.StreamHandler(
        on_frame=rec.frames.append,
        on_live=rec.live.append,
        on_resync=rec._resync,
        on_skipped=skipped.append,
    )
    person = stream.PersonStream(api, handler, delay=lambda _failures: 0.0)
    person.start()
    assert fake.done.wait(timeout=10)
    deadline = time.monotonic() + 10
    while len(rec.frames) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    person.stop()
    person.join(timeout=10)
    assert [f.id for f in rec.frames] == [3, 5]
    assert [(f.id, f.malformed) for f in skipped] == [(4, "frame data is not a valid JSON object")]
    # The next connection resumes past everything, the skipped frame included.
    assert fake.opens[1][1] == "5"


def test_an_oversized_positioned_line_is_skipped_and_the_stream_goes_on(sse, monkeypatch) -> None:
    """VR-aac1dcb0: raising on the oversized line made every reconnect replay the same
    positioned frame, so the later event never arrived."""
    monkeypatch.setattr(api_client, "MAX_SSE_LINE_BYTES", 512)
    fake, api = sse
    oversized = b"id: 4\nevent: message.created\ndata: " + b"x" * 600 + b"\n\n"
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), oversized, advanced(5)]),
        Connection([ts.HEARTBEAT]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    assert [(f.id, f.malformed) for f in rec.skipped] == [(None, "line larger than 512 bytes")]
    assert fake.opens[1][1] == "5"


def test_an_oversized_line_is_skipped_across_reconnects_without_a_replay_loop(
    sse, monkeypatch
) -> None:
    monkeypatch.setattr(api_client, "MAX_SSE_LINE_BYTES", 512)
    fake, api = sse
    oversized = b"id: 4\nevent: message.created\ndata: " + b"x" * 600 + b"\n\n"
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), oversized]),
        Connection([oversized, advanced(5)]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    # The reconnect used the last valid event, not the rejected frame's id.
    assert fake.opens[1][1] == "3"
    assert [f.id for f in rec.skipped] == [None, None]


def test_a_field_flood_is_skipped_and_the_stream_goes_on(sse, monkeypatch) -> None:
    monkeypatch.setattr(api_client, "MAX_SSE_FIELDS", 3)
    fake, api = sse
    flood = b'id: 4\nevent: message.created\ndata: {"id":4}\nretry: 1\n\n'
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), flood, advanced(5)]),
        Connection([ts.HEARTBEAT]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    assert [(f.id, f.malformed) for f in rec.skipped] == [(None, "frame has more than 3 fields")]
    assert fake.opens[1][1] == "5"


def _oversized_frame(event_id: int, pad: int = 600) -> bytes:
    return (
        f"id: {event_id}\nevent: message.created\ndata: "
        f'{{"id":{event_id},"pad":"' + "x" * pad + '"}\n\n'
    ).encode()


def test_an_oversized_positioned_frame_is_skipped_and_the_stream_goes_on(sse, monkeypatch) -> None:
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 512)
    fake, api = sse
    oversized = _oversized_frame(4)
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), oversized, advanced(5)]),
        Connection([ts.HEARTBEAT]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    assert [(f.id, f.malformed) for f in rec.skipped] == [(None, "frame larger than 512 bytes")]
    assert fake.opens[1][1] == "5"


def test_an_oversized_frame_resumes_from_the_previous_cursor_across_a_reconnect(
    sse, monkeypatch
) -> None:
    monkeypatch.setattr(api_client, "MAX_SSE_FRAME_BYTES", 512)
    fake, api = sse
    oversized = _oversized_frame(4)
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), oversized]),
        Connection([oversized, advanced(5)]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    # The reconnect used the last valid event, not the rejected frame's id.
    assert fake.opens[1][1] == "3"
    assert [f.id for f in rec.skipped] == [None, None]


def test_a_three_mib_line_is_skipped_and_the_stream_goes_on(sse) -> None:
    """VR-bb838be7: a finite 3 MiB line fits the 4 MiB frame budget, so the reader drains it
    and the feed parser skips the frame instead of ending the connection."""
    fake, api = sse
    oversized = b"id: 4\nevent: message.created\ndata: " + b"x" * (3 * 1024 * 1024) + b"\n\n"
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), oversized, advanced(5)]),
        Connection([ts.HEARTBEAT]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    assert [(f.id, f.malformed) for f in rec.skipped] == [(None, "line larger than 1048576 bytes")]
    assert fake.opens[1][1] == "5"


def test_a_three_mib_line_replays_from_the_previous_cursor(sse) -> None:
    fake, api = sse
    oversized = b"id: 4\nevent: message.created\ndata: " + b"x" * (3 * 1024 * 1024) + b"\n\n"
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(3), oversized]),
        Connection([oversized, advanced(5)]),
    ]
    rec = Recorder(report_skipped=True)
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    # The reconnect used the last valid event, not the skipped frame's id.
    assert fake.opens[1][1] == "3"
    assert [f.id for f in rec.skipped] == [None, None]


def test_a_skipped_frame_falls_back_to_a_catch_up_without_its_own_handler(sse) -> None:
    fake, api = sse
    fake.scripts = [Connection([advanced(3), b"id: 4\nevent: message.created\n\n", advanced(5)])]
    rec = Recorder()
    person = run_until_done(fake, api, rec, frames=2)
    assert [f.id for f in rec.frames] == [3, 5]
    assert person.last_id == 5
    assert rec.resyncs == 1


def test_a_retryable_error_frame_reconnects_from_the_last_id(sse) -> None:
    fake, api = sse
    fake.scripts = [
        Connection(
            [advanced(4), b'event: error\ndata: {"error":"server_restarting","retry":true}\n\n']
        ),
        Connection([advanced(5)]),
    ]
    rec = Recorder()
    run_until_done(fake, api, rec, frames=2)
    assert fake.opens[1][1] == "4"
    assert [f.id for f in rec.frames] == [4, 5]


def test_cursor_ahead_resyncs_and_reopens_at_the_servers_position(sse) -> None:
    fake, api = sse
    fake.scripts = [
        Connection(
            [
                advanced(40),
                b'event: error\ndata: {"error":"cursor_ahead","retry":false,"next_after_id":3}\n\n',
            ]
        ),
        Connection([advanced(4)]),
    ]
    rec = Recorder()
    person = run_until_done(fake, api, rec, frames=2)
    assert rec.resyncs == 1
    # The new stream names the server's id with ``?since=``, not the stale Last-Event-ID.
    assert fake.opens[1][1:3] == (None, "3")
    assert person.last_id == 4  # an event after that is the position from then on


def test_a_final_error_frame_ends_the_stream_for_good(sse) -> None:
    fake, api = sse
    fake.scripts = [
        Connection([b'event: error\ndata: {"error":"stream_limit","retry":false}\n\n']),
        Connection([advanced(9)]),
    ]
    rec = Recorder()
    person = stream.PersonStream(api, rec.handler(), delay=lambda _failures: 0.0)
    person.run()
    assert person.gave_up
    assert len(fake.opens) == 1
    assert rec.frames == []


@pytest.mark.parametrize("status", [403, 404])
def test_a_refused_stream_is_not_retried(sse, status: int) -> None:
    fake, api = sse
    fake.scripts = [Connection(status=status), Connection([advanced(1)])]
    person = stream.PersonStream(api, Recorder().handler(), delay=lambda _failures: 0.0)
    person.run()
    assert person.gave_up
    assert len(fake.opens) == 1


def test_a_server_error_backs_off_and_retries(sse) -> None:
    fake, api = sse
    fake.scripts = [Connection(status=503), Connection([advanced(1)])]
    delays: list[int] = []

    def delay(failures: int) -> float:
        delays.append(failures)
        return 0.0

    rec = Recorder()
    person = stream.PersonStream(api, rec.handler(), delay=delay)
    person.start()
    assert fake.done.wait(timeout=10)
    person.stop()
    person.join(timeout=10)
    # ``ApiError`` 503 is not a give-up status: a second connection was made.
    assert len(fake.opens) >= 2
    assert delays[0] == 1


def test_reconnect_delay_doubles_and_caps() -> None:
    assert [stream.reconnect_delay(n) for n in (0, 1, 2, 3)] == [0.0, 1.0, 2.0, 4.0]
    assert stream.reconnect_delay(50) == stream.RECONNECT_MAX


def test_reconnect_delay_stays_capped_after_a_very_long_outage() -> None:
    # 2 ** 1024 does not fit a float: an unclamped exponent raised OverflowError here and
    # ended the stream thread for the rest of the session.
    assert stream.reconnect_delay(1025) == stream.RECONNECT_MAX
    assert stream.reconnect_delay(10**6) == stream.RECONNECT_MAX


def test_stop_closes_an_open_stream_without_waiting_for_frames() -> None:
    """#558: stop() must interrupt a blocked read waiting for the next frame."""
    opened = threading.Event()
    registered = threading.Event()
    client_closed = threading.Event()
    release = threading.Event()
    responses: list[httpx.Response] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(ts.CURSOR_HEAD)
            self.wfile.flush()
            opened.set()
            self.connection.settimeout(0.1)
            while not release.is_set():
                try:
                    chunk = self.connection.recv(1)
                except TimeoutError:
                    continue
                except OSError:
                    client_closed.set()
                    return
                if chunk == b"":
                    client_closed.set()
                    return
            self.close_connection = True

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}",
        token=SecretStr("pep_pat_test"),
    )
    real_watch = api.watch_person_events

    def watch_person_events(*, since=None, last_event_id=None, on_response=None):
        def capture(response):
            if response is not None:
                responses.append(response)
                registered.set()
            if on_response is not None:
                on_response(response)

        return real_watch(since=since, last_event_id=last_event_id, on_response=capture)

    api.watch_person_events = watch_person_events  # type: ignore[method-assign]
    rec = Recorder()
    person = stream.PersonStream(api, rec.handler(), delay=lambda _failures: 0.0)
    try:
        person.start()
        assert opened.wait(timeout=5), "stream connection was not opened"
        assert registered.wait(timeout=5), "active response was not registered"
        # The head cursor proves the worker consumed a frame and looped back
        # into the blocking read for the next one. Settle briefly so it is
        # inside that read before stop() has to interrupt it.
        deadline = time.monotonic() + 5
        while rec.resyncs < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert rec.resyncs == 1, "worker did not consume the head cursor"
        assert person.last_id == 1
        time.sleep(0.25)
        person.stop()
        person.join(timeout=2)
        worker = person._thread
        assert worker is not None and not worker.is_alive()
        assert client_closed.wait(timeout=2), "server did not observe client close"
        assert len(responses) == 1
        assert responses[0].is_closed
        assert rec.frames == []
        assert rec.resyncs == 1
    finally:
        release.set()
        person.stop()
        person.join(timeout=2)
        server.shutdown()
        server.server_close()
        api.close()


def test_stop_does_not_harm_another_request_after_the_stream_ends() -> None:
    """#558: stop() after a clean stream end must not shut down a socket another
    request may have reused from the shared client pool."""
    whoami_started = threading.Event()
    release_whoami = threading.Event()
    outcome: dict[str, Any] = {}
    holder: dict[str, Any] = {}
    client_ports: dict[str, int] = {}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            client_ports[self.path.split("?")[0]] = self.client_address[1]
            if self.path.startswith("/api/v1/groups/events/stream"):
                # Keep the socket open even if the client asked to close it:
                # non-reuse must hold on the client side alone.
                self.close_connection = False
                frame = b'id: 2\nevent: message.created\ndata: {"topic_id": "x"}\n'
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(f"{len(frame):x}\r\n".encode() + frame + b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return
            if self.path.startswith("/api/v1/whoami"):
                whoami_started.set()
                release_whoami.wait(timeout=10)
                body = json.dumps(
                    {
                        "user_id": "u1",
                        "email": "alice@example.com",
                        "display_name": "Alice",
                        "timezone": "UTC",
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}",
        token=SecretStr("pep_pat_test"),
    )

    def fetch_whoami() -> None:
        try:
            outcome["whoami"] = api.whoami()
        except Exception as exc:  # surfaced by the assertion below
            outcome["error"] = exc

    def on_frame(_frame: api_client.FeedFrame) -> None:
        # The trailing frame arrives after the response closed, so a pooled
        # socket may already serve the whoami request started here.
        thread = threading.Thread(target=fetch_whoami, daemon=True)
        holder["whoami_thread"] = thread
        thread.start()
        whoami_started.wait(timeout=10)
        holder["person"].stop()
        release_whoami.set()

    handler = stream.StreamHandler(
        on_frame=on_frame, on_live=lambda _live: None, on_resync=lambda: None
    )
    person = stream.PersonStream(api, handler, delay=lambda _failures: 0.0)
    holder["person"] = person
    try:
        person.start()
        person.join(timeout=10)
        worker = person._thread
        assert worker is not None and not worker.is_alive()
        whoami_thread = holder.get("whoami_thread")
        assert whoami_thread is not None
        whoami_thread.join(timeout=10)
        assert not whoami_thread.is_alive()
        assert outcome.get("error") is None, outcome.get("error")
        assert outcome["whoami"].email == "alice@example.com"
        # The streamed connection was not reused for the whoami request.
        assert client_ports["/api/v1/groups/events/stream"] != client_ports["/api/v1/whoami"]
    finally:
        release_whoami.set()
        person.stop()
        person.join(timeout=10)
        server.shutdown()
        server.server_close()
        api.close()


def test_short_lived_live_connections_keep_backing_off(sse) -> None:
    """#556: a live frame then immediate disconnect must not reset backoff."""
    fake, api = sse
    # Each connection becomes live (cursor + event) then the server closes it.
    fake.scripts = [Connection([ts.CURSOR_HEAD, advanced(1)])] + [
        Connection([advanced(i)]) for i in range(2, 9)
    ]
    delays: list[int] = []
    holder: dict[str, stream.PersonStream] = {}

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 7:
            holder["person"].stop()
        return 0.0

    rec = Recorder()
    person = stream.PersonStream(api, rec.handler(), delay=delay)
    holder["person"] = person
    person.start()
    person.join(timeout=10)
    # Every reconnect followed a short-lived live connection, so failures grew.
    assert delays[:7] == [1, 2, 3, 4, 5, 6, 7]


def test_a_stable_live_connection_resets_backoff() -> None:
    """#556: backoff resets only after healthy activity spans the stable window."""
    scripts = [
        Connection([ts.CURSOR_HEAD, advanced(1)]),
        Connection([advanced(2)]),
        Connection([advanced(3)]),
        Connection([advanced(4)]),
    ]
    opens = 0
    hold_second = threading.Event()
    release_second = threading.Event()
    second_closed = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal opens
            opens += 1
            index = opens
            script = scripts.pop(0) if scripts else Connection()
            self.send_response(script.status)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for frame in script.frames:
                self.wfile.write(frame)
                self.wfile.flush()
            if index == 2:
                hold_second.set()
                while not release_second.is_set():
                    self.wfile.write(ts.HEARTBEAT)
                    self.wfile.flush()
                    time.sleep(0.05)
                second_closed.set()
            self.close_connection = True

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}",
        token=SecretStr("pep_pat_test"),
    )

    delays: list[int] = []
    now = [0.0]
    watch_calls = 0

    def clock() -> float:
        return now[0]

    holder: dict[str, stream.PersonStream] = {}

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 4:
            holder["person"].stop()
            release_second.set()
        return 0.0

    rec = Recorder()
    real_watch = api.watch_person_events

    def watch_person_events(*, since=None, last_event_id=None, **kwargs):
        nonlocal watch_calls
        watch_calls += 1
        index = watch_calls
        for frame in real_watch(since=since, last_event_id=last_event_id, **kwargs):
            # The second connection stays open and live while healthy activity spans
            # the full stable window; only then do we let it disconnect.
            if index == 2 and frame.kind == "heartbeat" and not release_second.is_set():
                now[0] += 15.0
                if now[0] >= stream.STABLE_CONNECTION_SECONDS:
                    assert hold_second.wait(timeout=10)
                    assert not second_closed.is_set()
                    release_second.set()
            yield frame

    api.watch_person_events = watch_person_events  # type: ignore[method-assign]
    person = stream.PersonStream(api, rec.handler(), delay=delay, clock=clock)
    holder["person"] = person
    try:
        person.start()
        person.join(timeout=10)
        # Conn1 short-lived (1). Conn2 stable: reset counter but keep min delay (1).
        # Conn3 short-lived after reset (1). Conn4 proves count restarted (2).
        assert delays[:4] == [1, 1, 1, 2]
        assert second_closed.is_set()
    finally:
        release_second.set()
        person.stop()
        person.join(timeout=10)
        server.shutdown()
        server.server_close()
        api.close()


def test_slow_setup_then_immediate_disconnect_does_not_reset_backoff(sse) -> None:
    """#556: setup time before the first live frame must not count as stable."""
    fake, api = sse
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, advanced(1)]),
        Connection([advanced(2)]),
    ]
    delays: list[int] = []
    now = [0.0]

    def clock() -> float:
        return now[0]

    holder: dict[str, stream.PersonStream] = {}

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 2:
            holder["person"].stop()
        return 0.0

    real_watch = api.watch_person_events

    def watch_person_events(*, since=None, last_event_id=None, **kwargs):
        # Slow setup/connect: time passes before any frame is read.
        now[0] += stream.STABLE_CONNECTION_SECONDS + 1
        return real_watch(since=since, last_event_id=last_event_id, **kwargs)

    api.watch_person_events = watch_person_events  # type: ignore[method-assign]
    rec = Recorder()
    person = stream.PersonStream(api, rec.handler(), delay=delay, clock=clock)
    holder["person"] = person
    person.start()
    person.join(timeout=10)
    # Both connections went live only briefly; setup time must not reset backoff.
    assert delays[:2] == [1, 2]


def test_read_timeout_after_silence_does_not_reset_backoff(monkeypatch) -> None:
    """#556: a read timeout after silence is not proof of a stable connection."""
    monkeypatch.setattr(api_client, "FEED_STREAM_READ_TIMEOUT", 0.2)
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(ts.CURSOR_HEAD)
            self.wfile.flush()
            release.wait(timeout=10)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}",
        token=SecretStr("pep_pat_test"),
    )

    delays: list[int] = []
    now = [0.0]
    holder: dict[str, stream.PersonStream] = {}

    def clock() -> float:
        return now[0]

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 2:
            holder["person"].stop()
            release.set()
        return 0.0

    rec = Recorder()
    base_handler = rec.handler()

    def on_live(value: bool) -> None:
        base_handler.on_live(value)
        if value:
            # Time passes while the server hangs with no activity.
            now[0] += stream.STABLE_CONNECTION_SECONDS + 30

    handler = stream.StreamHandler(
        on_frame=base_handler.on_frame,
        on_live=on_live,
        on_resync=base_handler.on_resync,
        on_skipped=base_handler.on_skipped,
    )
    person = stream.PersonStream(api, handler, delay=delay, clock=clock)
    holder["person"] = person
    try:
        person.start()
        person.join(timeout=10)
        assert delays[:2] == [1, 2]
    finally:
        release.set()
        person.stop()
        person.join(timeout=10)
        server.shutdown()
        server.server_close()
        api.close()


def test_stalled_stream_without_activity_does_not_reset_backoff() -> None:
    """#556: a silent stalled connection must not reset backoff."""
    scripts = [
        Connection([ts.CURSOR_HEAD]),
        Connection([ts.CURSOR_HEAD]),
    ]
    opens = 0
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal opens
            opens += 1
            script = scripts.pop(0) if scripts else Connection()
            self.send_response(script.status)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for frame in script.frames:
                self.wfile.write(frame)
                self.wfile.flush()
            # Hold open with no further activity, then disconnect cleanly.
            release.wait(timeout=10)
            self.close_connection = True

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}",
        token=SecretStr("pep_pat_test"),
    )

    delays: list[int] = []
    now = [0.0]
    holder: dict[str, stream.PersonStream] = {}

    def clock() -> float:
        return now[0]

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 2:
            holder["person"].stop()
            release.set()
        return 0.0

    rec = Recorder()
    base_handler = rec.handler()
    saw_live = threading.Event()

    def on_live(value: bool) -> None:
        nonlocal opens
        base_handler.on_live(value)
        if value:
            # The stream is live but silent; time passes without healthy activity.
            now[0] += stream.STABLE_CONNECTION_SECONDS + 5
            if opens == 1:
                saw_live.set()

    handler = stream.StreamHandler(
        on_frame=base_handler.on_frame,
        on_live=on_live,
        on_resync=base_handler.on_resync,
        on_skipped=base_handler.on_skipped,
    )
    person = stream.PersonStream(api, handler, delay=delay, clock=clock)
    holder["person"] = person
    try:
        person.start()
        assert saw_live.wait(timeout=10)
        # Let the stream observe the silent gap, then disconnect cleanly.
        time.sleep(0.1)
        release.set()
        person.join(timeout=10)
        assert delays[:2] == [1, 2]
    finally:
        release.set()
        person.stop()
        person.join(timeout=10)
        server.shutdown()
        server.server_close()
        api.close()


def test_healthy_activity_then_read_timeout_resets_backoff(monkeypatch) -> None:
    """#556: a healthy long-running stream can reset backoff before a timeout."""
    monkeypatch.setattr(api_client, "FEED_STREAM_READ_TIMEOUT", 0.2)
    release = threading.Event()
    hold = threading.Event()
    opens = 0
    scripts = [
        Connection([ts.CURSOR_HEAD, advanced(1)]),
        Connection([advanced(2)]),
        Connection([advanced(3)]),
        Connection([advanced(4)]),
    ]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal opens
            opens += 1
            index = opens
            script = scripts.pop(0) if scripts else Connection()
            self.send_response(script.status)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for frame in script.frames:
                self.wfile.write(frame)
                self.wfile.flush()
            if index == 2:
                while not release.is_set():
                    self.wfile.write(ts.HEARTBEAT)
                    self.wfile.flush()
                    time.sleep(0.05)
                # Stop sending activity; the client should hit a read timeout.
                hold.wait(timeout=10)
            self.close_connection = True

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = api_client.ApiClient(
        server_url=f"http://127.0.0.1:{server.server_address[1]}",
        token=SecretStr("pep_pat_test"),
    )

    delays: list[int] = []
    now = [0.0]
    watch_calls = 0
    holder: dict[str, stream.PersonStream] = {}

    def clock() -> float:
        return now[0]

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 4:
            holder["person"].stop()
            release.set()
            hold.set()
        return 0.0

    rec = Recorder()
    real_watch = api.watch_person_events

    def watch_person_events(*, since=None, last_event_id=None, **kwargs):
        nonlocal watch_calls
        watch_calls += 1
        index = watch_calls
        for frame in real_watch(since=since, last_event_id=last_event_id, **kwargs):
            if index == 2 and frame.kind == "heartbeat" and not release.is_set():
                now[0] += 15.0
                if now[0] >= stream.STABLE_CONNECTION_SECONDS:
                    release.set()
            yield frame

    api.watch_person_events = watch_person_events  # type: ignore[method-assign]
    person = stream.PersonStream(api, rec.handler(), delay=delay, clock=clock)
    holder["person"] = person
    try:
        person.start()
        person.join(timeout=10)
        # Conn1 short-lived (1). Conn2 healthy past window then read timeout: reset but
        # keep min delay (1). Conn3/4 prove counter restarted (1,2).
        assert delays[:4] == [1, 1, 1, 2]
    finally:
        release.set()
        hold.set()
        person.stop()
        person.join(timeout=10)
        server.shutdown()
        server.server_close()
        api.close()


def test_retryable_error_after_silence_does_not_reset_backoff(sse) -> None:
    """#556: a retryable error frame is not healthy activity."""
    fake, api = sse
    retryable_error = b'event: error\ndata: {"error":"busy","retry":true}\n\n'
    fake.scripts = [
        Connection([ts.CURSOR_HEAD, retryable_error]),
        Connection([ts.CURSOR_HEAD, advanced(1)]),
    ]
    delays: list[int] = []
    now = [0.0]
    watch_calls = 0

    def clock() -> float:
        return now[0]

    holder: dict[str, stream.PersonStream] = {}

    def delay(failures: int) -> float:
        delays.append(failures)
        if len(delays) >= 2:
            holder["person"].stop()
        return 0.0

    rec = Recorder()
    real_watch = api.watch_person_events

    def watch_person_events(*, since=None, last_event_id=None, **kwargs):
        nonlocal watch_calls
        watch_calls += 1
        index = watch_calls
        for frame in real_watch(since=since, last_event_id=last_event_id, **kwargs):
            yield frame
            # Silence after cursor on the first connection, then the retryable error arrives.
            if index == 1 and frame.kind == "cursor":
                now[0] += 45.0

    api.watch_person_events = watch_person_events  # type: ignore[method-assign]
    person = stream.PersonStream(api, rec.handler(), delay=delay, clock=clock)
    holder["person"] = person
    person.start()
    person.join(timeout=10)
    # First connection was silent then errored: no reset. Second was short-lived.
    assert delays[:2] == [1, 2]
