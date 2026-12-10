"""``pepper graph stories`` and ``pepper graph story``: the client methods and both commands,
with the HTTP layer mocked."""

from __future__ import annotations

import json

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_ROOM = "11111111-1111-4111-8111-111111111111"
_STORY = "5a0e0000-0000-4000-8000-000000000001"
_OLD = "5a0e0000-0000-4000-8000-000000000009"
_ENTITY = "e0000000-0000-4000-8000-000000000001"
_OPENED = {
    "story_id": _STORY,
    "state": "active",
    "label": "Rates rise again",
    "item_count": 4,
    "feed_count": 3,
    "first_item_at": "2026-12-08T10:00:00Z",
    "last_item_at": "2026-12-09T10:00:00Z",
    "entity_id": _ENTITY,
    "score": 1.25,
}
_UNOPENED = {
    **_OPENED,
    "story_id": "5a0e0000-0000-4000-8000-000000000002",
    "label": "A new chip",
    "entity_id": None,
    "score": None,
}
_PAGE = {
    "status": "ok",
    "story": {
        **_OPENED,
        "requested_id": _OLD,
        "interest": [{"channel": "feed", "score": 1.25, "last_mention_at": "2026-12-09T10:00:00Z"}],
        "entities": [
            {
                "kind": "org",
                "name": "Federal Reserve",
                "catalog_id": "c0000000-0000-4000-8000-000000000001",
                "weight": 0.9,
                "feed_count": 3,
                "entity": {
                    "id": "e0000000-0000-4000-8000-000000000002",
                    "kind": "topic",
                    "subtype": "org",
                    "name": "Federal Reserve",
                    "interest": [],
                },
            },
            {
                "kind": "person",
                "name": "J. Powell",
                "catalog_id": None,
                "weight": 0.5,
                "feed_count": 1,
                "entity": None,
            },
        ],
        "items": [
            {
                "item_id": "i-1",
                "feed_id": "f-1",
                "feed_title": "Daily Paper",
                "title": "The Fed raises rates",
                "url": "https://example.com/fed",
                "published_at": "2026-12-09T10:00:00Z",
            }
        ],
    },
}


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


def test_stories_marks_the_opened_ones_and_lists_the_rest(server, capsys) -> None:
    server.reply("/api/v1/graph/stories", {"status": "ok", "stories": [_OPENED, _UNOPENED]})
    assert cli.main(["graph", "stories"]) == 0
    out = capsys.readouterr().out
    assert "Rates rise again" in out and "opened 1.25" in out
    assert "A new chip" in out and out.count("opened") == 1
    params = server.seen[0].url.params
    assert params["limit"] == "20" and "mine" not in params


def test_stories_mine_and_limit_go_to_the_server(server, capsys) -> None:
    server.reply("/api/v1/graph/stories", {"status": "ok", "stories": []})
    assert cli.main(["graph", "stories", "--mine", "--limit", "5"]) == 0
    assert "(no stories)" in capsys.readouterr().out
    params = server.seen[0].url.params
    assert (params["mine"], params["limit"]) == ("only", "5")


def test_stories_json_is_the_list_envelope(server, capsys) -> None:
    server.reply("/api/v1/graph/stories", {"status": "ok", "stories": [_OPENED]})
    assert cli.main(["graph", "stories", "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["items"] == [_OPENED]


def test_a_room_reads_the_rooms_stories(server, capsys) -> None:
    path = f"/api/v1/graph/rooms/{_ROOM}/stories"
    server.reply(path, {"status": "ok", "stories": [_UNOPENED]})
    assert cli.main(["graph", "stories", "--room", _ROOM]) == 0
    assert [r.url.path for r in server.seen] == [path]


def test_stories_refuses_a_bad_limit_or_blank_room_before_any_request(server, capsys) -> None:
    assert cli.main(["graph", "stories", "--limit", "51"]) == 2
    assert cli.main(["graph", "stories", "--room", " "]) == 2
    assert server.seen == []


def test_story_page_shows_the_merge_interest_names_and_items(server, capsys) -> None:
    server.reply(f"/api/v1/graph/stories/{_OLD}", _PAGE)
    assert cli.main(["graph", "story", _OLD]) == 0
    out = capsys.readouterr().out
    assert f"merged: {_OLD} is now this story" in out
    assert "opened: feed 1.25" in out
    assert "org: Federal Reserve" in out and "yours: Federal Reserve (topic/org)" in out
    assert "person: J. Powell" in out
    assert "The Fed raises rates" in out and "Daily Paper" in out


def test_a_room_story_page_reads_the_room_route(server, capsys) -> None:
    path = f"/api/v1/graph/rooms/{_ROOM}/stories/{_STORY}"
    server.reply(path, _PAGE)
    assert cli.main(["graph", "story", "--room", _ROOM, _STORY, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == _PAGE
    assert [r.url.path for r in server.seen] == [path]


def test_story_404_says_what_to_check(server, capsys) -> None:
    server.reply(f"/api/v1/graph/stories/{_STORY}", {"detail": "Not Found"}, status=404)
    assert cli.main(["graph", "story", _STORY]) == 1
    err = capsys.readouterr().err
    assert "no item of that story" in err


def test_a_fail_soft_story_read_exits_non_zero(server, capsys) -> None:
    server.reply(f"/api/v1/graph/stories/{_STORY}", {"status": "timeout", "story": None})
    assert cli.main(["graph", "story", _STORY]) == 1


def test_a_room_story_page_names_the_rooms_entities_not_yours(server, capsys) -> None:
    server.reply(f"/api/v1/graph/rooms/{_ROOM}/stories/{_STORY}", _PAGE)
    assert cli.main(["graph", "story", "--room", _ROOM, _STORY]) == 0
    out = capsys.readouterr().out
    assert "the room's: Federal Reserve" in out and "yours:" not in out


def test_null_labels_and_titles_fall_back_rather_than_print_none(server, capsys) -> None:
    item = {**_PAGE["story"]["items"][0], "title": None, "feed_title": None}
    page = {"status": "ok", "story": {**_PAGE["story"], "label": None, "items": [item]}}
    server.reply(f"/api/v1/graph/stories/{_STORY}", page)
    assert cli.main(["graph", "story", _STORY]) == 0
    out = capsys.readouterr().out
    assert "None" not in out and out.count("(untitled)") == 2
