"""``pepper profile``: the client method and the command, with the HTTP layer mocked."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_PATH = "/api/v1/profile"


def _body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "friends": {"enabled": True, "url": "https://x.test/profile", "future": 1},
        "public": {"offered": True, "enabled": True, "url": "https://x.test/p/tok"},
        "vanity": {
            "offered": True,
            "allowed": True,
            "max": 3,
            "names": [
                {
                    "name": "ada",
                    "url": "https://x.test/@ada",
                    "short_url": "https://x.test/a",
                    "primary": True,
                },
                {"name": "lovelace", "url": "https://x.test/@lovelace", "short_url": None},
            ],
        },
        "future_field": "ignored",
    }
    body.update(over)
    return body


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("PEPPER_JSON", raising=False)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    replies: dict[str, httpx.Response] = {}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return replies[request.url.path]

    real = api_client.ApiClient

    def make(**kw):
        return real(**kw, client=httpx.Client(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(api_client, "ApiClient", make)

    class S:
        pass

    s = S()
    s.seen = seen  # type: ignore[attr-defined]
    s.reply = lambda body, status=200: replies.__setitem__(  # type: ignore[attr-defined]
        _PATH, httpx.Response(status, json=body)
    )
    return s


def test_everything_on(server, capsys) -> None:
    server.reply(_body())
    assert cli.main(["profile"]) == 0
    out = capsys.readouterr().out
    assert "Friends page  on" in out and "https://x.test/profile" in out
    assert "Public page  on" in out and "https://x.test/p/tok" in out
    assert "2 of 3 used" in out
    assert "@ada  (primary)" in out and "https://x.test/@ada" in out and "https://x.test/a" in out
    assert "@lovelace" in out and "not live" not in out
    assert server.seen[0].method == "GET"


def test_pages_off_and_not_offered(server, capsys) -> None:
    server.reply(
        _body(
            friends={"enabled": False, "url": None},
            public={"offered": False, "enabled": False, "url": None},
            vanity={"offered": False, "allowed": False, "max": 0, "names": []},
        )
    )
    assert cli.main(["profile"]) == 0
    out = capsys.readouterr().out
    assert "Friends page  off" in out
    assert "Public page" not in out and "Vanity" not in out


def test_names_not_live_while_public_page_is_off(server, capsys) -> None:
    server.reply(
        _body(
            public={"offered": True, "enabled": False, "url": None},
            vanity={
                "offered": True,
                "allowed": True,
                "max": 3,
                "names": [{"name": "ada", "url": None, "short_url": None, "primary": True}],
            },
        )
    )
    assert cli.main(["profile"]) == 0
    out = capsys.readouterr().out
    assert "Public page  off" in out and "1 of 3 used" in out
    assert "not live while your public page is off" in out


def test_names_not_live_when_plan_does_not_allow(server, capsys) -> None:
    server.reply(
        _body(
            vanity={
                "offered": True,
                "allowed": False,
                "max": 0,
                "names": [{"name": "ada", "url": None, "short_url": None, "primary": True}],
            }
        )
    )
    assert cli.main(["profile"]) == 0
    assert "plan no longer allows" in capsys.readouterr().out


def test_json_is_the_parsed_response(server, capsys) -> None:
    server.reply(_body())
    assert cli.main(["profile", "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["friends"] == {"enabled": True, "url": "https://x.test/profile"}
    assert body["vanity"]["names"][0]["primary"] is True


def test_a_404_says_profiles_are_not_available(server, capsys) -> None:
    server.reply({"detail": "Not found."}, status=404)
    assert cli.main(["profile"]) == 1
    assert "not available for your account" in capsys.readouterr().err


def test_a_malformed_body_is_an_error(server, capsys) -> None:
    server.reply({"friends": {"enabled": True}})
    assert cli.main(["profile"]) == 1


def test_hidden_from_help_until_the_rollout_lists_it() -> None:
    _parser, names = cli._build_parser(hidden=frozenset({"profile"}))
    assert "profile" in names


def _choice(name: str, *, live: bool = True, url: str | None = "https://x.test/b/tok") -> dict:
    return {
        "page_id": "8f0c6d4e-0000-4000-8000-000000000001",
        "name": name,
        "live": live,
        "url": url,
    }


def test_no_booking_section_from_an_older_server(server, capsys) -> None:
    server.reply(_body())
    assert cli.main(["profile"]) == 0
    assert "Book time" not in capsys.readouterr().out


def test_no_booking_section_while_not_offered(server, capsys) -> None:
    server.reply(_body(booking={"offered": False, "friends": None, "public": None}))
    assert cli.main(["profile"]) == 0
    assert "Book time" not in capsys.readouterr().out


def test_booking_buttons_for_each_page(server, capsys) -> None:
    server.reply(
        _body(
            booking={
                "offered": True,
                "friends": _choice("Coffee chat"),
                "public": _choice("Office hours", live=False, url=None),
                "future": 1,
            }
        )
    )
    assert cli.main(["profile"]) == 0
    out = capsys.readouterr().out
    assert "Book time buttons" in out
    assert "Friends page: Coffee chat" in out and "https://x.test/b/tok" in out
    assert "Public page: Office hours" in out and "not taking bookings, so no button" in out


def test_no_public_booking_line_without_a_public_page(server, capsys) -> None:
    server.reply(
        _body(
            public={"offered": False, "enabled": False, "url": None},
            booking={"offered": True, "friends": None, "public": None},
        )
    )
    assert cli.main(["profile"]) == 0
    out = capsys.readouterr().out
    assert "Friends page: no button" in out
    assert "Public page:" not in out


def test_booking_in_json(server, capsys) -> None:
    server.reply(
        _body(booking={"offered": True, "friends": _choice("Coffee chat"), "public": None})
    )
    assert cli.main(["profile", "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["booking"]["friends"]["name"] == "Coffee chat"
    assert body["booking"]["public"] is None


def test_a_malformed_booking_choice_is_an_error(server, capsys) -> None:
    server.reply(_body(booking={"offered": True, "friends": {"name": "x"}, "public": None}))
    assert cli.main(["profile"]) == 1
