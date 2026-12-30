"""People page writes (#479): label create/update/delete, a person's labels, birthday, and note."""

from __future__ import annotations

import json

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_ID = "0b0a0000-0000-4000-8000-000000000001"
_LABEL = "1abe1000-0000-4000-8000-000000000001"
_LABELS = "/api/v1/graph/labels"
_LABEL_ONE = f"/api/v1/graph/labels/{_LABEL}"
_PERSON = f"/api/v1/graph/people/{_ID}"
_PERSON_LABELS = f"{_PERSON}/labels"
_PERSON_BIRTHDAY = f"{_PERSON}/birthday"
_PERSON_NOTE = f"{_PERSON}/note"
_NOTE_OUT = {
    "note": {
        "id": "n07e0000-0000-4000-8000-000000000001",
        "title": "Ada Lovelace",
        "url": "/artifacts/n07e0000-0000-4000-8000-000000000001",
    },
    "created": True,
}
_LABEL_OUT = {"id": _LABEL, "name": "Family", "colour": "rose"}


@pytest.fixture
def server(monkeypatch, tmp_path):
    """Route every ApiClient through a MockTransport; queues are per (method, path)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("PEPPER_JSON", raising=False)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    seen: list[httpx.Request] = []
    replies: dict[tuple[str, str], list[httpx.Response]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        queue = replies.get((request.method, request.url.path))
        if not queue:
            return httpx.Response(404, json={"detail": "unrouted in test fake"})
        return queue.pop(0) if len(queue) > 1 else queue[0]

    real = api_client.ApiClient

    def make(**kw):
        return real(**kw, client=httpx.Client(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(api_client, "ApiClient", make)

    class S:
        pass

    s = S()
    s.seen = seen  # type: ignore[attr-defined]

    def reply(method: str, path: str, body: object, status: int = 200) -> None:
        replies.setdefault((method, path), []).append(httpx.Response(status, json=body))

    def reply_raw(method: str, path: str, body: bytes, status: int = 200) -> None:
        replies.setdefault((method, path), []).append(httpx.Response(status, content=body))

    s.reply = reply  # type: ignore[attr-defined]
    s.reply_raw = reply_raw  # type: ignore[attr-defined]
    return s


def _only(server) -> httpx.Request:
    (request,) = server.seen
    return request


def _json_error(capsys) -> dict:
    return json.loads(capsys.readouterr().err.strip().splitlines()[-1])["error"]


# ---------------------------------------------------------------------------
# label-create


def test_label_create_posts_the_name_and_colour(server, capsys) -> None:
    server.reply("POST", _LABELS, _LABEL_OUT, status=201)
    assert cli.main(["graph", "label-create", "Family", "--colour", "rose"]) == 0
    request = _only(server)
    assert request.method == "POST"
    assert json.loads(request.content) == {"name": "Family", "colour": "rose"}
    out = capsys.readouterr().out
    assert "Created label Family" in out
    assert _LABEL in out


def test_label_create_without_colour_omits_it(server, capsys) -> None:
    server.reply("POST", _LABELS, {**_LABEL_OUT, "colour": ""}, status=201)
    assert cli.main(["graph", "label-create", "Family"]) == 0
    assert json.loads(_only(server).content) == {"name": "Family"}


def test_label_create_json_carries_the_label(server, capsys) -> None:
    server.reply("POST", _LABELS, _LABEL_OUT, status=201)
    assert cli.main(["graph", "label-create", "Family", "--colour", "rose", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == _LABEL_OUT


@pytest.mark.parametrize(
    "argv",
    [
        ["graph", "label-create", "  "],
        ["graph", "label-create", "x" * 201],
        ["graph", "label-create", "Family", "--colour", "  "],
    ],
)
def test_label_create_refuses_invalid_input_before_any_request(server, capsys, argv) -> None:
    assert cli.main(argv) == 2
    assert server.seen == []


def test_label_create_404_names_the_people_page(server, capsys) -> None:
    server.reply("POST", _LABELS, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "label-create", "Family", "--json"]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.err.strip().splitlines()[-1])["error"]["code"] == "not_found"


def test_label_create_server_422_is_usage(server, capsys) -> None:
    server.reply("POST", _LABELS, {"detail": "name too long"}, status=422)
    assert cli.main(["graph", "label-create", "Family", "--json"]) == 2
    error = _json_error(capsys)
    assert error["code"] == "usage"
    assert error["status"] == 422


def test_label_create_malformed_success_body_is_a_server_error(server, capsys) -> None:
    server.reply_raw("POST", _LABELS, b"not json", status=201)
    assert cli.main(["graph", "label-create", "Family"]) == 1
    err = capsys.readouterr().err
    assert "not valid JSON" in err


# ---------------------------------------------------------------------------
# label-update


def test_label_update_sends_only_the_given_fields(server, capsys) -> None:
    server.reply("PATCH", _LABEL_ONE, _LABEL_OUT)
    assert cli.main(["graph", "label-update", _LABEL, "--name", "Kin"]) == 0
    request = _only(server)
    assert request.method == "PATCH"
    assert json.loads(request.content) == {"name": "Kin"}
    assert "Updated label" in capsys.readouterr().out


def test_label_update_blank_colour_clears_it(server, capsys) -> None:
    server.reply("PATCH", _LABEL_ONE, {**_LABEL_OUT, "colour": ""})
    assert cli.main(["graph", "label-update", _LABEL, "--colour", ""]) == 0
    assert json.loads(_only(server).content) == {"colour": None}


@pytest.mark.parametrize(
    "argv",
    [
        ["graph", "label-update", _LABEL],
        ["graph", "label-update", _LABEL, "--name", "  "],
        ["graph", "label-update", _LABEL, "--name", "x" * 201],
        ["graph", "label-update", "  ", "--name", "Kin"],
    ],
)
def test_label_update_refuses_invalid_input_before_any_request(server, argv) -> None:
    assert cli.main(argv) == 2
    assert server.seen == []


def test_label_update_unknown_label_is_not_found(server, capsys) -> None:
    server.reply("PATCH", _LABEL_ONE, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "label-update", _LABEL, "--name", "Kin", "--json"]) == 1
    assert _json_error(capsys)["code"] == "not_found"


# ---------------------------------------------------------------------------
# label-delete


def test_label_delete_needs_yes_off_a_terminal(server, capsys) -> None:
    server.reply("DELETE", _LABEL_ONE, None, status=204)
    assert cli.main(["graph", "label-delete", _LABEL]) == 2
    assert server.seen == []


def test_label_delete_with_yes_issues_the_delete(server, capsys) -> None:
    server.reply("DELETE", _LABEL_ONE, None, status=204)
    assert cli.main(["graph", "label-delete", _LABEL, "--yes"]) == 0
    request = _only(server)
    assert request.method == "DELETE"
    assert "Deleted label" in capsys.readouterr().err


def test_label_delete_json_reports_ok_and_id(server, capsys) -> None:
    server.reply("DELETE", _LABEL_ONE, None, status=204)
    assert cli.main(["graph", "label-delete", _LABEL, "--yes", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "id": _LABEL}


def test_label_delete_unknown_label_is_not_found(server, capsys) -> None:
    server.reply("DELETE", _LABEL_ONE, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "label-delete", _LABEL, "--yes", "--json"]) == 1
    assert _json_error(capsys)["code"] == "not_found"


# ---------------------------------------------------------------------------
# person-labels


def test_person_labels_posts_the_replacement_set(server, capsys) -> None:
    other = "1abe1000-0000-4000-8000-000000000002"
    server.reply("PUT", _PERSON_LABELS, {"labels": [_LABEL_OUT]})
    assert cli.main(["graph", "person-labels", _ID, "--label", _LABEL]) == 0
    request = _only(server)
    assert request.method == "PUT"
    assert json.loads(request.content) == {"label_ids": [_LABEL]}
    assert "Labels: Family" in capsys.readouterr().out
    assert other not in str(json.loads(request.content))


def test_person_labels_with_no_label_clears_them(server, capsys) -> None:
    server.reply("PUT", _PERSON_LABELS, {"labels": []})
    assert cli.main(["graph", "person-labels", _ID]) == 0
    assert json.loads(_only(server).content) == {"label_ids": []}
    assert "Labels: none" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["graph", "person-labels", _ID, "--label", "  "],
        ["graph", "person-labels", _ID] + ["--label", _LABEL] * 401,
        ["graph", "person-labels", "  ", "--label", _LABEL],
    ],
)
def test_person_labels_refuses_invalid_input_before_any_request(server, argv) -> None:
    assert cli.main(argv) == 2
    assert server.seen == []


def test_person_labels_unknown_person_is_not_found(server, capsys) -> None:
    server.reply("PUT", _PERSON_LABELS, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "person-labels", _ID, "--label", _LABEL, "--json"]) == 1
    assert _json_error(capsys)["code"] == "not_found"


def test_person_labels_bad_label_id_is_usage(server, capsys) -> None:
    server.reply("PUT", _PERSON_LABELS, {"detail": "unknown label"}, status=422)
    assert cli.main(["graph", "person-labels", _ID, "--label", _LABEL, "--json"]) == 2
    assert _json_error(capsys)["code"] == "usage"


# ---------------------------------------------------------------------------
# birthday


def test_birthday_set_posts_month_day_and_year(server, capsys) -> None:
    server.reply(
        "PUT",
        _PERSON_BIRTHDAY,
        {"birthday": {"month": 3, "day": 5, "year": 1990, "source": "user"}},
    )
    assert cli.main(["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990"]) == 0
    request = _only(server)
    assert request.method == "PUT"
    assert json.loads(request.content) == {"month": 3, "day": 5, "year": 1990}
    assert "Birthday: 3/5/1990" in capsys.readouterr().out


def test_birthday_set_without_year_omits_it(server, capsys) -> None:
    server.reply("PUT", _PERSON_BIRTHDAY, {"birthday": {"month": 12, "day": 25, "source": "user"}})
    assert cli.main(["graph", "birthday", _ID, "--month", "12", "--day", "25", "--json"]) == 0
    assert json.loads(_only(server).content) == {"month": 12, "day": 25}
    out = json.loads(capsys.readouterr().out)
    assert out == {"birthday": {"month": 12, "day": 25, "source": "user"}}


def test_birthday_clear_deletes_it(server, capsys) -> None:
    server.reply("DELETE", _PERSON_BIRTHDAY, {"birthday": None})
    assert cli.main(["graph", "birthday", _ID, "--clear"]) == 0
    assert _only(server).method == "DELETE"
    assert "Birthday cleared." in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["graph", "birthday", _ID],
        ["graph", "birthday", _ID, "--month", "3"],
        ["graph", "birthday", _ID, "--day", "5"],
        ["graph", "birthday", _ID, "--month", "13", "--day", "5"],
        ["graph", "birthday", _ID, "--month", "0", "--day", "5"],
        ["graph", "birthday", _ID, "--month", "3", "--day", "32"],
        ["graph", "birthday", _ID, "--month", "3", "--day", "0"],
        ["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "0"],
        ["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "10000"],
        ["graph", "birthday", _ID, "--clear", "--month", "3"],
        ["graph", "birthday", _ID, "--clear", "--year", "1990"],
    ],
)
def test_birthday_refuses_invalid_input_before_any_request(server, argv) -> None:
    assert cli.main(argv) == 2
    assert server.seen == []


def test_birthday_unknown_person_is_not_found(server, capsys) -> None:
    server.reply("PUT", _PERSON_BIRTHDAY, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "birthday", _ID, "--month", "3", "--day", "5", "--json"]) == 1
    assert _json_error(capsys)["code"] == "not_found"


def test_birthday_server_422_is_usage(server, capsys) -> None:
    server.reply("PUT", _PERSON_BIRTHDAY, {"detail": "day out of range"}, status=422)
    assert cli.main(["graph", "birthday", _ID, "--month", "2", "--day", "31", "--json"]) == 2
    assert _json_error(capsys)["code"] == "usage"


def test_a_fastapi_422_list_detail_shows_the_validation_reason(server, capsys) -> None:
    """VR-ed335ca2: FastAPI puts a list in detail; show its first msg+loc, never None."""
    payload = {
        "detail": [
            {
                "type": "uuid_parsing",
                "loc": ["path", "label_id"],
                "msg": "Input should be a valid UUID",
                "input": "not-a-uuid",
            }
        ]
    }
    server.reply("PATCH", "/api/v1/graph/labels/not-a-uuid", payload, status=422)
    assert cli.main(["graph", "label-update", "not-a-uuid", "--name", "Kin", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err.strip().splitlines()[-1])["error"]
    assert error["code"] == "usage"
    assert error["status"] == 422
    assert "Input should be a valid UUID (path.label_id)" in error["message"]
    assert "None" not in error["message"]


def test_birthday_confirmation_echoes_the_submitted_year_when_the_response_omits_it(
    server, capsys
) -> None:
    """BirthdayOut declares no year, so a contract-following server may omit it."""
    server.reply("PUT", _PERSON_BIRTHDAY, {"birthday": {"month": 3, "day": 5, "source": "user"}})
    assert cli.main(["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990"]) == 0
    assert "Birthday: 3/5/1990" in capsys.readouterr().out


def test_birthday_json_passes_the_response_through_verbatim(server, capsys) -> None:
    """VR-786174bb: --json never injects the submitted year (BirthdayOut has
    none); the human confirmation is the only place it is echoed."""
    server.reply("PUT", _PERSON_BIRTHDAY, {"birthday": {"month": 3, "day": 5, "source": "user"}})
    assert (
        cli.main(
            ["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990", "--json"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {
        "birthday": {"month": 3, "day": 5, "source": "user"}
    }


def test_birthday_json_does_not_overwrite_an_explicit_null_year(server, capsys) -> None:
    """VR-786174bb: an explicit year:null is the server saying no year; keep it."""
    server.reply(
        "PUT",
        _PERSON_BIRTHDAY,
        {"birthday": {"month": 3, "day": 5, "year": None, "source": "user"}},
    )
    assert (
        cli.main(
            ["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990", "--json"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {
        "birthday": {"month": 3, "day": 5, "year": None, "source": "user"}
    }


def test_birthday_human_confirmation_keeps_an_explicit_null_year(server, capsys) -> None:
    """VR-786174bb round 3: explicit year:null must not be overwritten by --year."""
    server.reply(
        "PUT",
        _PERSON_BIRTHDAY,
        {"birthday": {"month": 3, "day": 5, "year": None, "source": "user"}},
    )
    assert cli.main(["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990"]) == 0
    out = capsys.readouterr().out
    assert "Birthday: 3/5" in out
    assert "1990" not in out


def test_birthday_empty_object_response_stays_cleared_in_both_modes(server, capsys) -> None:
    """VR-786174bb: an empty birthday object must not gain a fabricated year."""
    server.reply("PUT", _PERSON_BIRTHDAY, {"birthday": {}})
    assert cli.main(["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990"]) in (
        0,
        1,
    )
    out, err = capsys.readouterr()
    assert "None/None" not in out and "None/None" not in err
    assert "Birthday cleared." in out

    server.reply("PUT", _PERSON_BIRTHDAY, {"birthday": {}})
    assert (
        cli.main(
            ["graph", "birthday", _ID, "--month", "3", "--day", "5", "--year", "1990", "--json"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {"birthday": {}}


def test_birthday_malformed_success_body_is_a_server_error(server, capsys) -> None:
    server.reply_raw("PUT", _PERSON_BIRTHDAY, b"not json")
    assert cli.main(["graph", "birthday", _ID, "--month", "3", "--day", "5"]) == 1
    assert "not valid JSON" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# person-note


def test_person_note_sends_empty_post_and_renders_created(server, capsys) -> None:
    server.reply("POST", _PERSON_NOTE, _NOTE_OUT)
    assert cli.main(["graph", "person-note", _ID]) == 0
    request = _only(server)
    assert request.method == "POST"
    assert request.url.path == _PERSON_NOTE
    assert request.content == b""
    out = capsys.readouterr().out
    assert "Created note Ada Lovelace" in out
    assert "n07e0000-0000-4000-8000-000000000001" in out


def test_person_note_existing_shows_note_without_created_prefix(server, capsys) -> None:
    server.reply("POST", _PERSON_NOTE, {**_NOTE_OUT, "created": False})
    assert cli.main(["graph", "person-note", _ID]) == 0
    out = capsys.readouterr().out
    assert "Note Ada Lovelace" in out
    assert "Created note" not in out


def test_person_note_json_passes_through_server_payload(server, capsys) -> None:
    server.reply("POST", _PERSON_NOTE, _NOTE_OUT)
    assert cli.main(["graph", "person-note", _ID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == _NOTE_OUT


def test_person_note_404_names_the_people_page(server, capsys) -> None:
    server.reply("POST", _PERSON_NOTE, {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "person-note", _ID, "--json"]) == 1
    assert _json_error(capsys)["code"] == "not_found"


def test_person_note_server_422_is_usage(server, capsys) -> None:
    server.reply(
        "POST",
        _PERSON_NOTE,
        {"detail": [{"loc": ["path", "entity_id"], "msg": "Input should be a valid UUID"}]},
        status=422,
    )
    assert cli.main(["graph", "person-note", _ID, "--json"]) == 2
    err = _json_error(capsys)
    assert err["code"] == "usage"
    assert "Input should be a valid UUID" in err["message"]


def test_person_note_malformed_success_body_is_a_server_error(server, capsys) -> None:
    server.reply_raw("POST", _PERSON_NOTE, b"not json")
    assert cli.main(["graph", "person-note", _ID]) == 1
    assert "not valid JSON" in capsys.readouterr().err


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"created": True},
        {"note": None, "created": True},
        {"note": "bad", "created": True},
        {"note": [], "created": True},
        {"note": {}, "created": True},
        {"note": {"id": "  ", "title": "Ada", "url": "/artifacts/1"}, "created": True},
        {"note": {"id": None, "title": "Ada", "url": "/artifacts/1"}, "created": True},
        {"note": {"id": 7, "title": "Ada", "url": "/artifacts/1"}, "created": True},
        {"note": {"id": "n1", "url": "/artifacts/1"}, "created": True},
        {"note": {"id": "n1", "title": "Ada"}, "created": True},
        {"note": {"id": "n1", "title": None, "url": "/artifacts/1"}, "created": True},
        {"note": {"id": "n1", "title": "Ada", "url": None}, "created": True},
        {"note": {"id": "n1", "title": "Ada", "url": "/artifacts/1"}},
        {"note": {"id": "n1", "title": "Ada", "url": "/artifacts/1"}, "created": "true"},
        {"note": {"id": "n1", "title": "Ada", "url": "/artifacts/1"}, "created": 1},
    ],
)
@pytest.mark.parametrize("json_mode", [False, True])
def test_person_note_rejects_incomplete_or_invalid_note_created_payload(
    server, capsys, payload, json_mode: bool
) -> None:
    server.reply("POST", _PERSON_NOTE, payload)
    argv = ["graph", "person-note", _ID, *(["--json"] if json_mode else [])]
    assert cli.main(argv) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "None" not in captured.err
    assert "malformed response" in captured.err


@pytest.mark.parametrize(
    "payload",
    [
        {"note": {"id": "n1", "title": "", "url": "/artifacts/1"}, "created": False},
        {"note": {"id": "n1", "title": "Ada", "url": ""}, "created": True},
        {"note": {"id": "n1", "title": "  ", "url": "  "}, "created": True},
    ],
)
@pytest.mark.parametrize("json_mode", [False, True])
def test_person_note_accepts_empty_title_and_url(server, capsys, payload, json_mode: bool) -> None:
    server.reply("POST", _PERSON_NOTE, payload)
    argv = ["graph", "person-note", _ID, *(["--json"] if json_mode else [])]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    if json_mode:
        assert json.loads(out) == payload
    else:
        assert "n1" in out
        if payload["note"]["title"] == "":
            assert "Untitled" in out
        elif payload["note"]["title"].strip():
            assert "Ada" in out
