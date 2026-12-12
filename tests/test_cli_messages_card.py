"""``pepper messages card``: Card Atom posted straight into a topic.

The real ``ApiClient`` runs over an ``httpx.MockTransport``, so the request's method, path,
content type and body are pinned as well as the rendered output and exit codes.
"""

from __future__ import annotations

import functools
import io
import json

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_GID = "00000000-0000-0000-0000-0000000000a1"
_TID = "00000000-0000-0000-0000-0000000000b2"
_PATH = f"/api/v1/groups/{_GID}/topics/{_TID}/cards"

_FEED = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>urn:card:1</id></entry></feed>
"""

_ANSWER = {
    "cards": [
        {"atom_id": "urn:card:1", "message_id": "m1", "action": "posted"},
        {"atom_id": "urn:card:2", "message_id": None, "action": "skipped", "reason": "no title"},
        {"atom_id": "urn:card:3", "message_id": "m3", "action": "frobbed", "extra": 1},
    ],
    "future_field": True,
}


class _Server:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


@pytest.fixture
def serve(tmp_home, monkeypatch):
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    real = api_client.ApiClient

    def install(response: httpx.Response) -> _Server:
        server = _Server(response)
        client = httpx.Client(transport=httpx.MockTransport(server))
        monkeypatch.setattr(api_client, "ApiClient", functools.partial(real, client=client))
        return server

    return install


def _argv(*extra: str) -> list[str]:
    return ["messages", "card", "--room", _GID, "--topic", _TID, *extra]


def test_posts_a_feed_file_and_prints_a_line_per_card(serve, tmp_path, capsys) -> None:
    server = serve(httpx.Response(200, json=_ANSWER))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main(_argv(str(feed))) == 0

    (request,) = server.requests
    assert request.method == "POST"
    assert request.url.path == _PATH
    assert request.headers["content-type"] == "application/atom+xml"
    assert request.content == _FEED
    assert capsys.readouterr().out.splitlines() == [
        "posted  urn:card:1",
        "skipped  urn:card:2  (no title)",
        "frobbed  urn:card:3",
    ]


def test_reads_stdin_when_the_file_is_a_dash(serve, monkeypatch, capsys) -> None:
    server = serve(httpx.Response(200, json=_ANSWER))
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(_FEED)))

    assert cli.main(_argv("-")) == 0

    assert server.requests[0].content == _FEED
    assert "posted  urn:card:1" in capsys.readouterr().out


def test_reads_piped_stdin_when_no_file_is_given(serve, monkeypatch) -> None:
    server = serve(httpx.Response(200, json=_ANSWER))
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(_FEED)))

    assert cli.main(_argv()) == 0

    assert server.requests[0].content == _FEED


def test_no_file_on_a_terminal_is_a_usage_error_without_a_request(
    serve, monkeypatch, capsys
) -> None:
    server = serve(httpx.Response(200, json=_ANSWER))
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)

    assert cli.main(_argv()) == 2

    assert server.requests == []
    assert "no Card Atom given" in capsys.readouterr().err


def test_a_missing_file_is_a_usage_error_without_a_request(serve, tmp_path, capsys) -> None:
    server = serve(httpx.Response(200, json=_ANSWER))

    assert cli.main(_argv(str(tmp_path / "nope.xml"))) == 2

    assert server.requests == []
    assert "couldn't read" in capsys.readouterr().err


def test_json_prints_the_servers_answer_as_sent(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(200, json=_ANSWER))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main([*_argv(str(feed)), "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == _ANSWER


def test_422_shows_the_servers_detail(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(422, json={"detail": "not well-formed XML: line 3"}))
    feed = tmp_path / "bad.xml"
    feed.write_bytes(b"<feed>")

    assert cli.main(_argv(str(feed))) == 1

    assert "not well-formed XML: line 3" in capsys.readouterr().err


def test_404_says_the_room_cannot_take_cards(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(404, json={"detail": "Not Found"}))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main(_argv(str(feed))) == 2

    err = capsys.readouterr().err
    assert "can't take cards" in err
    assert "aren't on for this room" in err


def test_503_says_cards_before_the_failure_stand(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(503, json={"detail": "groups unavailable"}))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main(_argv(str(feed))) == 1

    err = " ".join(capsys.readouterr().err.split())
    assert "Cards sent before the failure stand" in err
    assert "unchanged" in err


def test_415_is_reported(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(415, json={"detail": "Unsupported Media Type"}))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main(_argv(str(feed))) == 1

    assert "content type" in capsys.readouterr().err


def test_413_says_to_send_smaller_parts(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(413, json={"detail": "send at most 1 MiB of Atom per request"}))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main(_argv(str(feed))) == 1

    assert "1 MiB" in capsys.readouterr().err


def test_a_malformed_answer_exits_non_zero(serve, tmp_path, capsys) -> None:
    serve(httpx.Response(200, json={"nope": []}))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main(_argv(str(feed))) == 1
    assert "malformed response" in capsys.readouterr().err


def test_a_malformed_card_fails_with_json_too(serve, tmp_path, capsys) -> None:
    """VR-cf5e6ca2: --json printed a malformed answer and exited 0."""
    serve(httpx.Response(200, json={"cards": [{"wrong": 1}]}))
    feed = tmp_path / "cards.xml"
    feed.write_bytes(_FEED)

    assert cli.main([*_argv(str(feed)), "--json"]) == 1

    out, err = capsys.readouterr()
    assert out == ""
    assert "malformed response" in json.loads(err)["error"]["message"]


class _UnreadableStdin:
    # Stands in for sys.stdin.buffer.
    class buffer:
        @staticmethod
        def read() -> bytes:
            raise IsADirectoryError(21, "Is a directory")


def test_unreadable_stdin_is_a_usage_error_without_a_request(serve, monkeypatch, capsys) -> None:
    """VR-dfe29f55: a stdin that can't be read crashed with a traceback."""
    server = serve(httpx.Response(200, json=_ANSWER))
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    monkeypatch.setattr("sys.stdin", _UnreadableStdin())

    assert cli.main([*_argv("-"), "--json"]) == 2

    out, err = capsys.readouterr()
    assert server.requests == []
    assert out == ""
    assert json.loads(err)["error"]["code"] == "usage"
