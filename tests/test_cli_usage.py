"""``pepper usage``: the client method and the command, with the HTTP layer mocked."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from pepper_cli import api_client, cli, credentials, usage_view
from pepper_cli.secret import SecretStr

_PATH = "/api/v1/usage"


def _body(**over: Any) -> dict[str, Any]:
    """A Plus person with 4½ of 14 days saved on Monday 2026-12-21."""
    body: dict[str, Any] = {
        "metered": True,
        "unavailable": False,
        "state": "normal",
        "today": "2026-12-21",
        "days_saved": 4.5,
        "cap_days": 14,
        "tier": "plus",
        "tier_title": "Plus",
        "full": False,
        "full_on": "2027-01-01",
        "behind": False,
        "back_on": None,
        "no_refill": False,
        "refill_on": None,
        "nights": [
            {"day": "2026-12-22", "days": 5.5, "full": False},
            {"day": "2026-12-23", "days": 6.5, "full": False},
        ],
        "used_7d": [
            {"bucket": "interactive", "label": "Chat", "days": 2.5},
            {"bucket": "scheduled", "label": "Scheduled tasks", "days": 1},
            {"bucket": "voice", "label": "Voice", "days": 0},
        ],
        "paused": [],
        "chat_degraded": False,
        "skipped": [],
        "heaviest": None,
        "brief_free": True,
        "future_field": "ignored",
    }
    body.update(over)
    return body


def _behind(**over: Any) -> dict[str, Any]:
    """Two days behind on Monday 2026-12-21, back above zero on Wednesday's midnight."""
    fields: dict[str, Any] = {
        "state": "limited",
        "days_saved": -2,
        "behind": True,
        "full_on": None,
        "back_on": "2026-12-24",
        "nights": [
            {"day": "2026-12-22", "days": -1, "full": False},
            {"day": "2026-12-23", "days": 0, "full": False},
            {"day": "2026-12-24", "days": 0.5, "full": False},
        ],
        "paused": [
            {"feature": "scheduled", "label": "scheduled tasks"},
            {"feature": "voice", "label": "voice calls"},
        ],
        "chat_degraded": True,
        "skipped": [
            {"task": "Charisma tips", "day": "2026-12-20"},
            {"task": "Charisma tips", "day": "2026-12-21"},
            {"task": "Weekly review", "day": "2026-12-20"},
        ],
        "heaviest": {"day": "2026-12-19", "days": 3.5, "mostly": "Chat"},
    }
    fields.update(over)
    return _body(**fields)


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


def test_days_saved_the_next_nights_and_what_used_it(server, capsys) -> None:
    server.reply(_body())
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "4½ days of 14 saved" in out and "Plus plan" in out
    assert "up to 14. If you use nothing, it's full again the night of Dec 31." in out
    assert "Tonight  5½" in out and "Tuesday  6½" in out
    assert "Chat             2½ days" in out
    assert "Scheduled tasks  1 day" in out and "Voice            0 days" in out
    assert "your morning brief, Dash, and Pepper's overnight housekeeping" in out
    assert "Right now" not in out and "$" not in out
    assert server.seen[0].method == "GET"


def test_full(server, capsys) -> None:
    server.reply(_body(days_saved=14, full=True, full_on=None, nights=[]))
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "14 days of 14 saved" in out and "It's full." in out
    assert "The next nights" not in out


def test_behind_says_what_is_paused_and_when_it_is_back(server, capsys) -> None:
    server.reply(_behind())
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "2 days behind" in out and "of 14 saved" not in out
    assert "Paused until you're back above zero: scheduled tasks, voice calls." in out
    assert "You're back above zero Wednesday night." in out
    assert "Tonight    −1" in out and "Wednesday  ½" in out
    assert "Morning brief    Still arrives." in out
    assert "Chat             Works, in a lighter mode" in out
    assert "Skipped so far: Charisma tips (Sun, Mon), Weekly review (Sun)." in out
    assert "Voice calls      Paused." in out
    assert "Saturday used 3½ days, mostly chat." in out


def test_an_unparseable_skipped_day_is_printed_literally(server, capsys) -> None:
    day = "[red]x[/red] [link=evil.example]y[/link]\r\nINJECTED [/bold]"
    server.reply(_behind(skipped=[{"task": "Weekly review", "day": day}]))
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "[red]x[/red]" in out and "[link=evil.example]y[/link]" in out
    assert not any(line.startswith("INJECTED") for line in out.splitlines())


def test_an_uppercase_tag_in_mostly_stays_literal(server, capsys) -> None:
    mostly = "[RED]x[/RED] [LINK=evil.example]y[/LINK]"
    server.reply(_behind(heaviest={"day": "2026-12-19", "days": 3.5, "mostly": mostly}))
    assert cli.main(["usage"]) == 0
    assert "mostly [red]x[/red] [link=evil.example]y[/link]." in capsys.readouterr().out


def test_behind_at_exactly_zero_is_used_up(server, capsys) -> None:
    server.reply(_behind(days_saved=0, brief_free=False, chat_degraded=False, heaviest=None))
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "Used up for now" in out
    assert "Morning brief    Paused, like other scheduled tasks." in out
    assert "Chat             Works." in out
    assert "Never uses your allowance: Dash and Pepper's" in out


def test_no_refill(server, capsys) -> None:
    server.reply(_body(no_refill=True, refill_on="2026-12-24", behind=False))
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "isn't refilling right now. It starts again Wednesday night." in out
    assert "What you have saved still works." in out
    assert "What used it" not in out


def test_no_refill_while_behind(server, capsys) -> None:
    server.reply(_behind(no_refill=True, refill_on=None))
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "Used up for now" in out and "isn't refilling right now." in out
    assert "Paused: scheduled tasks, voice calls." in out
    assert "Chat works in a lighter mode." in out


@pytest.mark.parametrize(
    ("over", "words"),
    [
        ({"metered": False, "today": None}, "isn't metered right now"),
        ({"unavailable": True}, "can't be shown right now"),
    ],
)
def test_not_metered_and_unavailable(server, capsys, over, words) -> None:
    server.reply(_body(**over))
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert words in out and "saved" not in out


def test_json_is_the_parsed_response(server, capsys) -> None:
    server.reply(_behind())
    assert cli.main(["usage", "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["days_saved"] == -2 and body["back_on"] == "2026-12-24"
    assert body["paused"][0] == {"feature": "scheduled", "label": "scheduled tasks"}
    assert body["heaviest"] == {"day": "2026-12-19", "days": 3.5, "mostly": "Chat"}
    assert "future_field" not in body


def test_a_404_says_it_is_not_available(server, capsys) -> None:
    server.reply({"detail": "Not found."}, status=404)
    assert cli.main(["usage"]) == 1
    assert "not available here yet" in capsys.readouterr().err


@pytest.mark.parametrize(
    "body",
    [
        {"days_saved": 1},
        {"metered": True, "nights": [{"day": "2026-12-22"}]},
        {"metered": True, "used_7d": [{"bucket": "voice", "label": "Voice", "days": True}]},
    ],
)
def test_a_malformed_body_is_an_error(server, body) -> None:
    server.reply(body)
    assert cli.main(["usage"]) == 1


def test_hidden_from_help_until_the_rollout_lists_it() -> None:
    _parser, names = cli._build_parser(hidden=frozenset({"usage"}))
    assert "usage" in names
    assert cli._GATED_COMMANDS["usage"] == "allowance-view"


@pytest.mark.parametrize(
    ("days", "text"),
    [(0, "less than half a day"), (0.5, "half a day"), (1, "1 day"), (4.5, "4½ days")],
)
def test_days_text(days, text) -> None:
    assert usage_view.days_text(days) == text


@pytest.mark.parametrize(("days", "text"), [(5.5, "5½"), (-0.5, "−½"), (0, "0"), (-3, "−3")])
def test_signed(days, text) -> None:
    assert usage_view.signed(days) == text
