"""``pepper graph``'s People page reads from P2-P4: labels, Outstanding, Reach out, a person's
Where things stand and shared work, and a meeting's People section."""

from __future__ import annotations

import json

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_ID = "0b0a0000-0000-4000-8000-000000000001"
_LABEL = "1abe1000-0000-4000-8000-000000000001"
_PEOPLE = "/api/v1/graph/people"
_LABELS = "/api/v1/graph/labels"
_MEETING = "/api/v1/graph/meetings/people"
_PERSON = f"/api/v1/graph/people/{_ID}"

_FAMILY = {"id": _LABEL, "name": "Family", "colour": "rose"}
_TODO = {
    "title": "Send the deck",
    "direction": "you_owe",
    "due": "2026-12-14T00:00:00Z",
    "due_is_date_only": True,
    "overdue": True,
    "todo_id": None,
    "href": None,
}


def _row(**over: object) -> dict[str, object]:
    row: dict[str, object] = {
        "entity_id": _ID,
        "name": "Casey Close",
        "aliases": [{"kind": "email", "value": "casey@x.io"}],
        "last_contact": "2026-11-11T17:00:00Z",
        "tie": None,
        "meetings": [],
        "is_new": False,
        "next_meeting": None,
        "labels": [_FAMILY],
        "outstanding": {
            "kind": "todo",
            "todos": [_TODO],
            "todo_count": 3,
            "next_meeting": None,
            "withheld": False,
        },
        "reach_out": True,
    }
    row.update(over)
    return row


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


def test_a_list_row_shows_labels_what_is_outstanding_and_reach_out(server, capsys) -> None:
    server.reply(_PEOPLE, {"status": "ok", "people": [_row()], "next_cursor": "c2"})
    assert cli.main(["graph", "list"]) == 0
    out = capsys.readouterr().out
    assert "labels: Family" in out
    assert "you owe · Send the deck · due 2026-12-14 (overdue) (+2 more)" in out
    assert "Reach out:" in out
    assert "more: --before c2" in out


def test_a_row_with_nothing_owed_shows_the_next_meeting(server, capsys) -> None:
    nxt = {"event_id": "ev1", "starts_at": "2026-12-20T17:00:00Z"}
    outstanding = {"kind": "next", "todos": [], "todo_count": 0, "next_meeting": nxt}
    row = _row(outstanding=outstanding, reach_out=False, labels=[])
    server.reply(_PEOPLE, {"status": "ok", "people": [row]})
    assert cli.main(["graph", "list"]) == 0
    out = capsys.readouterr().out
    assert "next: " in out and "Reach out" not in out and "labels:" not in out


def test_an_older_server_row_still_prints(server, capsys) -> None:
    row = {k: v for k, v in _row().items() if k not in ("labels", "outstanding", "reach_out")}
    server.reply(_PEOPLE, {"status": "ok", "people": [row]})
    assert cli.main(["graph", "list"]) == 0
    assert "Casey Close" in capsys.readouterr().out


def test_the_filters_and_cursor_are_sent(server, capsys) -> None:
    server.reply(_PEOPLE, {"status": "ok", "people": [], "next_cursor": None})
    argv = ["graph", "list", "--reach-out", "--label", _LABEL, "--before", "c1", "--limit", "5"]
    assert cli.main(argv) == 0
    params = server.seen[0].url.params
    assert params["reach_out"] == "true"
    assert params["label"] == _LABEL
    assert params["cursor"] == "c1"
    assert params["limit"] == "5"
    assert "nobody is due a message" in capsys.readouterr().out


def test_no_filter_sends_none(server, capsys) -> None:
    server.reply(_PEOPLE, {"status": "ok", "people": []})
    assert cli.main(["graph", "list"]) == 0
    params = server.seen[0].url.params
    assert "reach_out" not in params and "label" not in params and "cursor" not in params


def test_the_list_says_when_the_todos_were_partly_read(server, capsys) -> None:
    server.reply(_PEOPLE, {"status": "ok", "people": [_row()], "outstanding_status": "partial"})
    assert cli.main(["graph", "list"]) == 0
    assert "could not be read" in capsys.readouterr().out


def test_list_json_carries_the_cursor_and_outstanding_status(server, capsys) -> None:
    server.reply(
        _PEOPLE,
        {"status": "ok", "people": [_row()], "next_cursor": "c2", "outstanding_status": "ok"},
    )
    assert cli.main(["graph", "list", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "items": [_row()],
        "next_before": "c2",
        "status": "ok",
        "outstanding_status": "ok",
    }


def test_a_filtered_404_names_the_label_and_the_people_page(server, capsys) -> None:
    server.reply(_PEOPLE, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "list", "--reach-out"]) == 1
    assert "People page" in capsys.readouterr().err


def test_a_rejected_cursor_is_usage(server, capsys) -> None:
    server.reply(_PEOPLE, {"detail": "Invalid cursor"}, status=422)
    assert cli.main(["graph", "list", "--before", "junk"]) == 2


def test_a_rejected_cursor_in_json_carries_the_422(server, capsys) -> None:
    server.reply(_PEOPLE, {"detail": "Invalid cursor"}, status=422)
    assert cli.main(["graph", "list", "--before", "junk", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error"] == {
        "code": "usage",
        "status": 422,
        "message": "The server rejected the --before cursor or --label id.",
    }


@pytest.mark.parametrize("flag", ["--label", "--before"])
def test_a_blank_filter_is_refused_before_any_request(server, capsys, flag) -> None:
    assert cli.main(["graph", "list", flag, " "]) == 2
    assert not server.seen


def test_labels_lists_each_with_its_count_and_id(server, capsys) -> None:
    server.reply(
        _LABELS,
        {"labels": [{**_FAMILY, "people": 3}, {**_FAMILY, "name": "Work", "people": 1}]},
    )
    assert cli.main(["graph", "labels"]) == 0
    out = capsys.readouterr().out
    assert "Family" in out and "3 people" in out and _LABEL in out
    assert "Work" in out and "1 person" in out


def test_labels_json_is_the_list_envelope(server, capsys) -> None:
    server.reply(_LABELS, {"labels": [{**_FAMILY, "people": 3}]})
    assert cli.main(["graph", "labels", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"items": [{**_FAMILY, "people": 3}], "next_before": None}


def test_no_labels_says_so(server, capsys) -> None:
    server.reply(_LABELS, {"labels": []})
    assert cli.main(["graph", "labels"]) == 0
    assert "no labels yet" in capsys.readouterr().out


def test_labels_404_names_the_people_page(server, capsys) -> None:
    server.reply(_LABELS, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "labels"]) == 1
    assert "People page" in capsys.readouterr().err


def _meeting(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "status": "ok",
        "found": True,
        "event_id": "ev1",
        "people": [
            {
                "entity_id": _ID,
                "name": "Casey Close",
                "sensitive": False,
                "band_label": "Close 15",
                "last_contact_at": "2026-11-11T17:00:00Z",
                "labels": [_FAMILY],
                "outstanding": {
                    "kind": "todo",
                    "todos": [_TODO],
                    "todo_count": 1,
                    "next_meeting": None,
                },
            },
            {
                "entity_id": "0b0a0000-0000-4000-8000-000000000002",
                "name": "Dr Private",
                "sensitive": True,
                "band_label": "",
                "last_contact_at": None,
                "labels": [],
                "outstanding": None,
            },
        ],
        "outstanding_status": "ok",
        "last_time": {
            "event_id": "old",
            "starts_at": "2026-11-01T17:00:00Z",
            "title": "Kickoff",
            "url": None,
        },
        "notes": [{"note_id": "n1", "title": "Plan notes", "mentioned_at": "2026-12-01T10:00:00Z"}],
    }
    body.update(over)
    return body


def test_meeting_shows_each_attendee_what_is_open_last_time_and_notes(server, capsys) -> None:
    server.reply(_MEETING, _meeting())
    assert cli.main(["graph", "meeting", "ev1"]) == 0
    out = capsys.readouterr().out
    assert server.seen[0].url.params["event"] == "ev1"
    for text in (
        "Casey Close",
        "Close 15",
        "labels: Family",
        "you owe · Send the deck",
        "Dr Private",
        "marked sensitive",
        "Last time you all met",
        "Kickoff",
        "Plan notes",
    ):
        assert text in out, text
    assert out.index("Dr Private") < out.index("Last time you all met")


def test_meeting_the_graph_lacks_says_so(server, capsys) -> None:
    server.reply(_MEETING, _meeting(found=False, people=[], last_time=None, notes=[]))
    assert cli.main(["graph", "meeting", "ev1"]) == 0
    assert "holds no attendees" in capsys.readouterr().out


def test_meeting_json_is_the_body(server, capsys) -> None:
    server.reply(_MEETING, _meeting())
    assert cli.main(["graph", "meeting", "ev1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == _meeting()


def test_meeting_error_status_exits_non_zero(server, capsys) -> None:
    server.reply(_MEETING, _meeting(status="error", people=[], found=False))
    assert cli.main(["graph", "meeting", "ev1"]) == 1
    assert "failed" in capsys.readouterr().err


def test_meeting_404_names_the_people_page(server, capsys) -> None:
    server.reply(_MEETING, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "meeting", "ev1"]) == 1
    assert "People page" in capsys.readouterr().err


def test_a_blank_event_is_refused_before_any_request(server, capsys) -> None:
    assert cli.main(["graph", "meeting", "  "]) == 2
    assert not server.seen


def _person(**over: object) -> dict[str, object]:
    person: dict[str, object] = {
        "entity_id": _ID,
        "requested_id": _ID,
        "name": "Casey Close",
        "sensitive": False,
        "withheld": False,
        "addresses": [],
        "organisation": None,
        "band": 15,
        "band_label": "Close 15",
        "trend": None,
        "is_new": False,
        "last_contact": "2026-11-11T17:00:00Z",
        "last_contact_channel": "mail",
        "upcoming": [
            {"event_id": "ev1", "starts_at": "2026-12-20T17:00:00Z", "title": "Sync", "url": None}
        ],
        "projects": [],
        "mentioned_in": [],
        "suggestion": None,
        "rooms": [],
        "rooms_status": "ok",
        "labels": [_FAMILY],
        "birthday": {"month": 3, "day": 4, "source": "you"},
        "note": {"id": "n9", "title": "About Casey", "url": "/artifacts/n9"},
        "outstanding": {
            "kind": "todo",
            "todos": [_TODO],
            "todo_count": 7,
            "next_meeting": None,
            "withheld": False,
        },
        "outstanding_status": "partial",
        "shared_work": [
            {
                "id": "f1",
                "title": "Q1 plan",
                "mime_type": "application/vnd.google-apps.document",
                "modified_at": "2026-12-02T10:00:00Z",
                "web_link": "https://docs.google.com/d/f1",
            }
        ],
        "shared_work_status": "ok",
        "cadence": {"usual_gap_days": 7.0, "current_gap_days": 30},
        "where_things_stand": {
            "lines": [
                {
                    "kind": "cadence",
                    "text": "You're usually in touch every week. It's been 4 weeks.",
                    "href": None,
                }
            ],
            "footer": "From your mail, calendar, rooms and to-dos.",
        },
    }
    person.update(over)
    return person


def test_a_person_leads_with_where_things_stand_then_outstanding(server, capsys) -> None:
    server.reply(_PERSON, {"status": "ok", "person": _person()})
    assert cli.main(["graph", "person", _ID]) == 0
    out = capsys.readouterr().out
    for text in (
        "labels: Family",
        "birthday: Mar 4",
        "It's been 4 weeks.",
        "From your mail, calendar, rooms and to-dos.",
        "you owe · Send the deck",
        "and 6 more",
        "could not be read",
        "Q1 plan",
        "https://docs.google.com/d/f1",
        "About Casey",
    ):
        assert text in out, text
    assert out.index("Where things stand") < out.index("Outstanding") < out.index("Upcoming")


def test_a_withheld_person_shows_no_stand_or_outstanding(server, capsys) -> None:
    body = _person(
        withheld=True,
        sensitive=True,
        where_things_stand=None,
        outstanding=None,
        outstanding_status="withheld",
        shared_work=[],
        note=None,
        labels=[],
        birthday=None,
    )
    server.reply(_PERSON, {"status": "ok", "person": body})
    assert cli.main(["graph", "person", _ID]) == 0
    out = capsys.readouterr().out
    assert "Where things stand" not in out and "Outstanding" not in out and "--reveal" in out


def test_unreadable_shared_work_says_so(server, capsys) -> None:
    body = _person(shared_work=[], shared_work_status="unavailable")
    server.reply(_PERSON, {"status": "ok", "person": body})
    assert cli.main(["graph", "person", _ID]) == 0
    assert "shared files could not be read" in capsys.readouterr().out


def test_meeting_says_how_many_more_todos_an_attendee_has(server, capsys) -> None:
    body = _meeting()
    first = body["people"][0]  # type: ignore[index]
    first["outstanding"] = {"kind": "todo", "todos": [_TODO], "todo_count": 5, "next_meeting": None}
    server.reply(_MEETING, body)
    assert cli.main(["graph", "meeting", "ev1"]) == 0
    assert "and 4 more" in capsys.readouterr().out


def test_search_pages_with_the_cursor_it_prints(server, capsys) -> None:
    server.reply(_PEOPLE, {"status": "ok", "people": [_row()], "next_cursor": "c2"})
    assert cli.main(["graph", "search", "casey"]) == 0
    assert "more: --before c2" in capsys.readouterr().out
    assert cli.main(["graph", "search", "casey", "--before", "c2"]) == 0
    params = server.seen[1].url.params
    assert params["q"] == "casey" and params["cursor"] == "c2"
