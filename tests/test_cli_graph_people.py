"""``pepper graph person`` and ``pepper graph activity``: the People page's two reads."""

from __future__ import annotations

import json

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_ID = "0b0a0000-0000-4000-8000-000000000001"
_OLD = "0b0a0000-0000-4000-8000-000000000009"
_PERSON = f"/api/v1/graph/people/{_ID}"
_ACTIVITY = f"/api/v1/graph/people/{_ID}/activity"


def _person(**over: object) -> dict[str, object]:
    person: dict[str, object] = {
        "entity_id": _ID,
        "requested_id": _ID,
        "name": "Casey Close",
        "sensitive": False,
        "withheld": False,
        "addresses": [{"kind": "email", "value": "casey@x.io"}],
        "organisation": "Acme",
        "band": 15,
        "band_label": "Close 15",
        "trend": "Closer than a year ago",
        "is_new": False,
        "last_contact": "2026-11-11T17:00:00Z",
        "last_contact_channel": "mail",
        "upcoming": [
            {"event_id": "ev1", "starts_at": "2026-12-12T17:00:00Z", "title": "Sync", "url": None}
        ],
        "projects": [{"entity_id": "pr1", "name": "Launch"}],
        "mentioned_in": [
            {"note_id": "n1", "title": "Plan notes", "mentioned_at": "2026-12-01T10:00:00Z"}
        ],
        "suggestion": {
            "suggestion_id": "q1",
            "other_entity_id": "e2",
            "other_name": "C. Close",
            "confidence": 0.8,
        },
        "rooms": [{"room_id": "r1", "name": "Team"}],
        "rooms_status": "ok",
    }
    person.update(over)
    return person


@pytest.fixture
def server(monkeypatch, tmp_path):
    """Route every ApiClient through a MockTransport; ``server.reply`` queues a response."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("PEPPER_JSON", raising=False)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    seen: list[httpx.Request] = []
    replies: dict[str, httpx.Response] = {}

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
    s.reply = lambda path, body, status=200: replies.__setitem__(  # type: ignore[attr-defined]
        path, httpx.Response(status, json=body)
    )
    return s


def test_person_prints_every_section(server, capsys) -> None:
    server.reply(_PERSON, {"status": "ok", "person": _person()})
    assert cli.main(["graph", "person", _ID]) == 0
    out = capsys.readouterr().out
    for text in (
        "Casey Close",
        "Acme",
        "casey@x.io",
        "Close 15",
        "Closer than a year ago",
        "(mail)",
        "Sync",
        "Launch",
        "Team",
        "Plan notes",
        "C. Close",
    ):
        assert text in out, text
    assert server.seen[0].url.params["reveal"] == "false"


def test_person_withheld_says_how_to_reveal(server, capsys) -> None:
    body = _person(
        sensitive=True, withheld=True, projects=[], rooms=[], mentioned_in=[], suggestion=None
    )
    body["rooms_status"] = "withheld"
    server.reply(_PERSON, {"status": "ok", "person": body})
    assert cli.main(["graph", "person", _ID]) == 0
    out = capsys.readouterr().out
    assert "Sync" in out and "--reveal" in out and "Projects" not in out


def test_person_reveal_is_sent(server, capsys) -> None:
    server.reply(_PERSON, {"status": "ok", "person": _person(sensitive=True)})
    assert cli.main(["graph", "person", _ID, "--reveal"]) == 0
    assert server.seen[0].url.params["reveal"] == "true"


def test_person_shows_a_merge_and_unavailable_rooms(server, capsys) -> None:
    body = _person(requested_id=_OLD, rooms=[], rooms_status="unavailable")
    server.reply(f"/api/v1/graph/people/{_OLD}", {"status": "ok", "person": body})
    assert cli.main(["graph", "person", _OLD]) == 0
    out = capsys.readouterr().out
    assert f"merged: {_OLD}" in out and "could not be read" in out


def test_person_json_is_the_body(server, capsys) -> None:
    body = {"status": "ok", "person": _person()}
    server.reply(_PERSON, body)
    assert cli.main(["graph", "person", _ID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == body


def test_person_timeout_exits_non_zero(server, capsys) -> None:
    server.reply(_PERSON, {"status": "timeout", "person": None})
    assert cli.main(["graph", "person", _ID]) == 1
    assert "timed out" in capsys.readouterr().err


def test_person_404_names_the_people_page(server, capsys) -> None:
    server.reply(_PERSON, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "person", _ID]) == 1
    assert "People page" in capsys.readouterr().err


def test_person_blank_id_is_usage(server, capsys) -> None:
    assert cli.main(["graph", "person", "  "]) == 2
    assert not server.seen


def test_activity_lists_rows_and_the_next_cursor(server, capsys) -> None:
    server.reply(
        _ACTIVITY,
        {
            "status": "ok",
            "withheld": False,
            "titles_status": "partial",
            "next_cursor": "c2",
            "rows": [
                {
                    "source_kind": "gmail",
                    "source_ref": "a:1",
                    "channel": "mail",
                    "role": "from",
                    "occurred_at": "2026-12-01T10:00:00Z",
                    "label": "Email",
                    "direction": "received",
                    "title": "Hello there",
                    "url": "https://mail.example/1",
                },
                {
                    "source_kind": "gcal",
                    "source_ref": "a:2",
                    "channel": "meeting",
                    "role": "attendee",
                    "occurred_at": "2026-11-30T10:00:00Z",
                    "label": "Meeting",
                    "direction": None,
                    "title": None,
                    "url": None,
                },
            ],
        },
    )
    assert cli.main(["graph", "activity", _ID, "--before", "c1"]) == 0
    out = capsys.readouterr().out
    assert "Hello there" in out and "(received)" in out and "title not available" in out
    assert "--before c2" in out
    params = server.seen[0].url.params
    assert params["cursor"] == "c1" and params["reveal"] == "false"


def test_activity_json_is_the_list_envelope(server, capsys) -> None:
    server.reply(
        _ACTIVITY,
        {
            "status": "ok",
            "withheld": False,
            "titles_status": "none",
            "next_cursor": "c2",
            "rows": [],
        },
    )
    assert cli.main(["graph", "activity", _ID, "--reveal", "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["items"] == [] and body["next_before"] == "c2" and body["withheld"] is False
    assert "cursor" not in server.seen[0].url.params
    assert server.seen[0].url.params["reveal"] == "true"


def test_activity_empty_page_still_shows_the_next_cursor(server, capsys) -> None:
    server.reply(
        _ACTIVITY,
        {
            "status": "ok",
            "withheld": False,
            "titles_status": "none",
            "next_cursor": "c2",
            "rows": [],
        },
    )
    assert cli.main(["graph", "activity", _ID]) == 0
    out = capsys.readouterr().out
    assert "no activity" in out and "--before c2" in out


def test_activity_withheld_says_how_to_reveal(server, capsys) -> None:
    server.reply(
        _ACTIVITY,
        {
            "status": "ok",
            "withheld": True,
            "titles_status": "none",
            "next_cursor": None,
            "rows": [],
        },
    )
    assert cli.main(["graph", "activity", _ID]) == 0
    assert "--reveal" in capsys.readouterr().out


def test_activity_bad_cursor_is_usage(server, capsys) -> None:
    server.reply(_ACTIVITY, {"detail": "Invalid cursor"}, status=422)
    assert cli.main(["graph", "activity", _ID, "--before", "junk"]) == 2
    assert "ID or cursor" in capsys.readouterr().err


def test_activity_blank_before_is_usage(server, capsys) -> None:
    for blank in ("", "   "):
        assert cli.main(["graph", "activity", _ID, "--before", blank]) == 2
    assert not server.seen


def test_person_bad_id_is_not_called_a_cursor(server, capsys) -> None:
    server.reply("/api/v1/graph/people/casey", {"detail": [{"msg": "bad uuid"}]}, status=422)
    assert cli.main(["graph", "person", "casey"]) == 2
    err = capsys.readouterr().err
    assert "not a person's id" in err and "cursor" not in err
