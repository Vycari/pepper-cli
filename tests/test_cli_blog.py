"""``pepper blog stage`` / ``unschedule`` / ``unstage`` / ``publish`` against a faked ``ApiClient``.

Same approach as ``test_cli_notes.py``: ``cli.main([...])`` with ``api_client.ApiClient``
replaced, so no network. The server's own rules (owner only, the blog rollout, what a finding is)
are the server's tests; here the CLI is held to fetching, rendering, confirming and sending.
"""

from __future__ import annotations

import json

import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr

_GID = "00000000-0000-0000-0000-0000000000a1"
_NID = "00000000-0000-0000-0000-0000000000d1"
_SOURCE = "a" * 64 + "." + "b" * 64 + "." + "c" * 64


def _login(tmp_home) -> None:
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))


def _check(**over) -> dict:
    base = {
        "note_id": _NID,
        "title": "Hello World",
        "slug": "2026/11/19/hello-world",
        "republish": False,
        "summary": "",
        "max_summary": 280,
        "source": _SOURCE,
        "findings": False,
        "refusal": None,
        "flattened_links": [],
        "linked_posts": [],
        "other_images": [],
        "copied_images": 0,
        "unreviewed_images": 0,
        "warnings": [],
        "review": {"human_version_found": True, "diff": "", "body": ""},
    }
    base.update(over)
    return base


def _stage(**over) -> dict:
    base = {
        "slug": None,
        "summary": None,
        "publish_at": None,
        "publish_at_display": None,
        "timezone": "America/Los_Angeles",
        "updated_at": None,
        "staged_by": None,
    }
    base.update(over)
    return base


_SCHEDULED = _stage(
    slug="my-post",
    summary="A greeting.",
    publish_at="2026-11-21T17:00:00+00:00",
    publish_at_display="Sat, Nov 21, 9:00 AM \u00b7 America/Los_Angeles",
)

_PUBLISHED = {
    "post_id": "00000000-0000-0000-0000-0000000000f1",
    "slug": "2026/11/19/hello-world",
    "url": f"/blog/{_GID}/2026/11/19/hello-world",
    "republished": False,
    "card": "posted",
}


_PID = "00000000-0000-0000-0000-0000000000f1"
_POSTS = {
    "posts": [
        {
            "id": _PID,
            "title": "Hello World",
            "slug": "2026/11/19/hello-world",
            "published_at": "2026-11-19T10:00:00+00:00",
            "withdrawn": False,
            "edited_since": True,
        },
        {
            "id": "00000000-0000-0000-0000-0000000000f2",
            "title": "Old News",
            "slug": "2019/04/02/old-news",
            "published_at": "2019-04-02T16:30:00+00:00",
            "withdrawn": True,
            "edited_since": False,
            "scheduled_for": "2026-12-01T09:00:00+00:00",
        },
    ],
    "unpublished": [{"note_id": _NID, "title": "Draft"}],
}


_PG1 = "00000000-0000-0000-0000-0000000000a1"
_PG2 = "00000000-0000-0000-0000-0000000000a2"
_PG3 = "00000000-0000-0000-0000-0000000000a3"
_PAGES = {
    "pages": [
        {
            "id": _PG1,
            "note_id": None,
            "slug": "about",
            "title": "About",
            "url": f"/blog/{_GID}/about",
            "nav_position": 1,
            "in_navigation": True,
            "published_at": "2026-12-18T10:00:00+00:00",
        },
        {
            "id": _PG2,
            "note_id": None,
            "slug": "gemini-scribe",
            "title": "Gemini Scribe",
            "url": f"/blog/{_GID}/gemini-scribe",
            "nav_position": 2,
            "in_navigation": True,
            "published_at": "2026-12-18T11:00:00+00:00",
        },
        {
            "id": _PG3,
            "note_id": None,
            "slug": "colophon",
            "title": "Colophon",
            "url": f"/blog/{_GID}/colophon",
            "nav_position": None,
            "in_navigation": False,
            "published_at": "2026-12-18T12:00:00+00:00",
        },
    ]
}


class _FakeBlogApi:
    instances: list[_FakeBlogApi] = []

    def __init__(self, *, server_url, token, **canned) -> None:
        self.is_agent_token = canned.pop("agent", False)
        self._canned = canned
        self.calls: list[tuple] = []
        self.stage_reads: list[str | None] = []
        self.schedule_previews: list[str | None] = []
        _FakeBlogApi.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def _result(self, key):
        value = self._canned[key]
        if isinstance(value, Exception):
            raise value
        return value

    def list_groups(self, *, archived=False):
        return api_client.GroupList(
            enabled=True, degraded=False, total=0, archived_total=0, groups=[]
        )

    def list_artifacts(self, *, principal=None, kind=None, name=None, name_prefix=None, **_):
        self.calls.append(("list_artifacts", principal, name, name_prefix))
        return self._result("notes")

    def get_blog_stage(self, group_id, note_id, published_at=None, publish_at=None):
        self.calls.append(("get_stage", group_id, note_id))
        self.stage_reads.append(published_at)
        self.schedule_previews.append(publish_at)
        updated = self._canned.get("updated")
        if self.sent("update_stage") and isinstance(updated, dict) and "check" in updated:
            return updated  # the read-back after a PATCH sees what was saved
        check = self._result("check")
        return {**self._result("stage"), "check": check}

    def update_blog_stage(self, group_id, note_id, fields):
        self.calls.append(("update_stage", group_id, note_id, fields))
        return self._result("updated")

    def delete_blog_stage(self, group_id, note_id):
        self.calls.append(("delete_stage", group_id, note_id))
        self._result("deleted")

    def list_blog_posts(self, group_id):
        self.calls.append(("list_posts", group_id))
        return self._result("posts")

    def withdraw_blog_post(self, group_id, post_id):
        self.calls.append(("withdraw", group_id, post_id))
        return self._result("withdrawn")

    def get_blog_post_picture(self, group_id, post_id):
        self.calls.append(("get_picture", group_id, post_id))
        return self._result("picture")

    def set_blog_post_picture(self, group_id, post_id, *, use, image=None):
        self.calls.append(("set_picture", group_id, post_id, use, image))
        return self._result("chosen")

    def list_blog_pages(self, group_id):
        self.calls.append(("list_pages", group_id))
        return self._result("pages")

    def order_blog_pages(self, group_id, ids):
        self.calls.append(("order_pages", group_id, ids))
        return self._result("pages_after")

    def set_blog_page_navigation(self, group_id, page_id, *, shown):
        self.calls.append(("page_navigation", group_id, page_id, shown))
        return self._result("pages_after")

    def publish_blog_note(self, group_id, note_id, **kwargs):
        self.calls.append(("publish", group_id, note_id, kwargs))
        return self._result("publish")

    def sent(self, name: str) -> list[tuple]:
        return [c for c in self.calls if c[0] == name]


@pytest.fixture
def patch_api(monkeypatch):
    _FakeBlogApi.instances.clear()

    def install(**canned):
        canned.setdefault("check", _check())
        canned.setdefault("publish", _PUBLISHED)
        canned.setdefault("stage", _stage())
        canned.setdefault("updated", _SCHEDULED)
        canned.setdefault("deleted", None)
        canned.setdefault("posts", _POSTS)
        canned.setdefault("pages", _PAGES)
        canned.setdefault("pages_after", _PAGES)
        canned.setdefault("withdrawn", {"post_id": _PID, "already": False, "card": "posted"})
        canned.setdefault("picture", {"picture": _picture()})
        canned.setdefault("chosen", {"picture": _picture(source="picked"), "changed": True})
        monkeypatch.setattr(api_client, "ApiClient", lambda **kw: _FakeBlogApi(**canned, **kw))

    return install


def _api() -> _FakeBlogApi:
    return _FakeBlogApi.instances[-1]


def _tty(monkeypatch, answer: str | None) -> list[str]:
    """A terminal answering ``answer`` (``None``: no terminal); the prompts asked are returned."""
    asked: list[str] = []
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: answer is not None)

    def prompt(text: str) -> str:
        asked.append(text)
        return answer or ""

    monkeypatch.setattr(cli, "_prompt", prompt)
    return asked


def _error_lines(stderr: str) -> int:
    """How many error lines were printed: the check shown before a failed publish is not one."""
    return sum(1 for line in stderr.splitlines() if line.startswith("error:"))


def _err(status: int, detail: str | None = "nope", body: str = "") -> api_client.ApiError:
    return api_client.ApiError(status=status, body=body, detail=detail)


# ---------------------------------------------------------------------------
# stage (no flags): the check and the saved stage


def test_stage_show_renders_what_publishing_would_do(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(
        check=_check(
            summary="A greeting.",
            flattened_links=["Nowhere"],
            other_images=["https://example.com/a.png"],
            copied_images=2,
            warnings=["1 image has suggested descriptions nobody has reviewed."],
            findings=True,
            review={"human_version_found": True, "diff": "-old line\n+new line", "body": ""},
        )
    )
    rc = cli.main(["blog", "stage", "--room", _GID, _NID])
    assert rc == 0
    out = capsys.readouterr().out
    assert "First publish: Hello World" in out
    assert "Address: 2026/11/19/hello-world" in out
    assert "Summary: A greeting." in out
    assert "Nowhere" in out
    assert "https://example.com/a.png" in out
    assert "Images copied into the blog: 2" in out
    assert "suggested descriptions nobody has reviewed" in out
    assert "-old line" in out and "+new line" in out
    assert "review before this goes public" in out
    assert _api().calls == [("get_stage", _GID, _NID)]


def test_stage_show_without_a_human_version_shows_the_whole_body_to_review(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(
        check=_check(
            findings=True,
            review={"human_version_found": False, "diff": "", "body": "The whole draft.\nLine 2."},
        )
    )
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    out = capsys.readouterr().out
    assert "whole text is unreviewed" in out
    assert "The whole draft." in out and "Line 2." in out


def test_stage_show_says_republish_and_a_refusal(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True, refusal="Only a text note can be published."))
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    out = capsys.readouterr().out
    assert "Republish: Hello World" in out
    assert "Cannot be published: Only a text note can be published." in out


def test_stage_show_strips_terminal_escapes_from_server_text(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(title="Evil\x1b[31m title\nsecond line"))
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "second line" in out.splitlines()[0]


def test_stage_show_json_passes_the_server_answer_through(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    check = {**_check(), "added_later": {"x": 1}}
    server = {**_stage(), "check": check}
    patch_api(check=check)
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == server
    assert captured.err == ""


def test_stage_show_resolves_the_note_by_name_in_the_room(tmp_home, patch_api) -> None:
    _login(tmp_home)
    item = api_client.ArtifactListItem(
        id=_NID,
        name="Hello World",
        kind="inline_text",
        updated_at="2026-09-16T17:30:00+00:00",
        etag="e",
        labels=[],
        summary=None,
    )
    patch_api(notes=api_client.ArtifactListResponse(truncated=False, items=[item]))
    assert cli.main(["blog", "stage", "--room", _GID, "Hello World"]) == 0
    assert _api().calls[0] == ("list_artifacts", _GID, "Hello World", None)
    assert _api().sent("get_stage") == [("get_stage", _GID, _NID)]


def test_stage_show_unknown_note_name_is_exit_2(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ArtifactListResponse(truncated=False, items=[]))
    assert cli.main(["blog", "stage", "--room", _GID, "nope"]) == 2
    assert "no note named 'nope'" in capsys.readouterr().err
    assert not _api().sent("get_stage")


def test_stage_show_requires_a_room() -> None:
    with pytest.raises(SystemExit) as ei:
        cli.main(["blog", "stage", _NID])
    assert ei.value.code == 2


def test_stage_show_empty_prints_check_then_no_stage(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    out = capsys.readouterr().out
    assert out.index("First publish: Hello World") < out.index("Address:")
    assert "Address: 2026/11/19/hello-world" in out
    assert out.count("Address:") == 1
    assert "Not scheduled \u2014 publish with `pepper blog publish NOTE`" in out
    assert [c[0] for c in _api().calls] == ["get_stage"]


def test_stage_show_set_prints_slug_summary_and_schedule(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(stage=_SCHEDULED)
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    out = capsys.readouterr().out
    assert "Address: my-post" in out
    assert "Summary: A greeting." in out
    assert "Scheduled: Sat, Nov 21, 9:00 AM \u00b7 America/Los_Angeles" in out
    assert "Not scheduled" not in out


# ---------------------------------------------------------------------------
# stage (flags): PATCH only what was given


def test_stage_patches_only_the_given_fields(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--slug", "my-post"]) == 0
    assert _api().sent("update_stage")[0][3] == {"slug": "my-post"}
    captured = capsys.readouterr()
    assert "Address: my-post" in captured.out
    assert "First publish: Hello World" in captured.err
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--summary", ""]) == 0
    assert _api().sent("update_stage")[0][3] == {"summary": ""}


def test_stage_at_is_sent_verbatim_with_acknowledge_after_yes(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(findings=True, flattened_links=["Nowhere"]))
    rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "tomorrow 9am", "--yes"])
    assert rc == 0
    assert _api().sent("update_stage")[0][3] == {
        "publish_at": "tomorrow 9am",
        "acknowledge": True,
    }
    captured = capsys.readouterr()
    assert "Nowhere" in captured.err
    assert "Scheduled: Sat, Nov 21" in captured.out


def test_stage_at_shows_what_an_agent_saved_and_sends_the_check_that_showed_it(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(check=_check(findings=True, agent_saved={"picture_idea": "two friends", "slug": ""}))
    args = ["blog", "stage", "--room", _GID, _NID, "--at", "tomorrow 9am", "--yes"]
    assert cli.main(args) == 0
    assert _api().sent("update_stage")[0][3] == {
        "publish_at": "tomorrow 9am",
        "acknowledge": True,
        "source": _SOURCE,
    }
    err = capsys.readouterr().err
    assert "Saved by an agent" in err
    assert "picture idea: two friends" in err
    assert "slug: (left empty)" in err


def test_a_field_an_agent_cleared_never_reads_as_none(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(findings=True, agent_saved={"picture_idea": None}))
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    assert "picture idea: (left empty)" in capsys.readouterr().out


@pytest.mark.parametrize(
    "command",
    [
        ["stage", "--page"],
        ["stage", "--at", "tomorrow 9am", "--post"],
        ["publish", "--page"],
        ["publish", "--published-at", "2019-04-02T09:30:00Z"],
    ],
)
def test_an_agent_cannot_use_an_owners_flags(tmp_home, patch_api, capsys, command) -> None:
    _login(tmp_home)
    patch_api(agent=True)
    args = ["blog", *command, "--room", _GID, _NID, "--slug", "hello", "--yes"]
    assert cli.main(args) == 2
    assert _api().calls == []
    assert "Nothing was saved" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["publish"], ["stage", "--at", "tomorrow 9am"]])
@pytest.mark.parametrize("status", [401, 403])
def test_an_agent_not_allowed_to_publish_saves_nothing(
    tmp_home, patch_api, capsys, command, status
) -> None:
    _login(tmp_home)
    patch_api(agent=True, posts=_err(status, "This agent isn't allowed to publish."))
    args = ["blog", *command, "--room", _GID, _NID, "--slug", "hello", "--yes"]
    assert cli.main(args) == 1
    assert _api().sent("update_stage") == []
    assert _api().sent("publish") == []
    err = capsys.readouterr().err
    assert ("isn't allowed to publish" if status == 403 else "not an agent's") in err


def test_an_allowed_agent_publishes_and_schedules(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(agent=True)
    base = ["--room", _GID, _NID, "--yes"]
    assert cli.main(["blog", "publish", *base]) == 0
    assert _api().sent("publish")[0][3]["acknowledge"] is True
    assert cli.main(["blog", "stage", *base, "--at", "tomorrow 9am"]) == 0
    assert _api().sent("update_stage")[-1][3]["publish_at"] == "tomorrow 9am"


@pytest.mark.parametrize("command", [["publish"], ["stage", "--at", "tomorrow 9am"]])
def test_an_agents_publish_keeps_the_page_an_owner_staged(tmp_home, patch_api, command) -> None:
    _login(tmp_home)
    patch_api(agent=True, check=_check(kind="page"))
    assert cli.main(["blog", *command, "--room", _GID, _NID, "--yes"]) == 0
    sent = _api().sent("publish" if command == ["publish"] else "update_stage")
    assert sent[-1][3]["kind"] == "page"


def test_list_names_the_agent_that_published_a_post(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(posts={"posts": [{"id": _PID, "title": "Hello", "posted_by": "Claude (Vycari)"}]})
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    assert "posted by Claude (Vycari)" in capsys.readouterr().out


def test_an_agent_saves_the_words_of_a_post(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(agent=True)
    args = ["blog", "stage", "--room", _GID, _NID, "--slug", "hello", "--summary", "Hi."]
    assert cli.main(args) == 0
    assert _api().sent("update_stage")[0][3] == {"slug": "hello", "summary": "Hi."}


def test_stage_at_asks_and_a_yes_saves(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api()
    asked = _tty(monkeypatch, "y")
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2026-11-21 09:00"]) == 0
    assert len(asked) == 1
    assert _api().sent("update_stage")[0][3]["acknowledge"] is True
    assert _api().sent("update_stage")[0][3]["publish_at"] == "2026-11-21 09:00"


def test_stage_at_declined_saves_nothing(tmp_home, patch_api, monkeypatch, capsys) -> None:
    _login(tmp_home)
    patch_api()
    _tty(monkeypatch, "n")
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2026-11-21 09:00"]) == 0
    assert "Aborted." in capsys.readouterr().err
    assert not _api().sent("update_stage")


def test_stage_at_shows_the_address_and_summary_before_asking(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    patch_api(stage={**_stage(summary="Saved."), "address": "2026/12/01/hello-world"})
    prompts = _tty(monkeypatch, "n")
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2026-12-01 09:00"]) == 0
    api = _api()
    assert api.schedule_previews == ["2026-12-01 09:00"]  # the address is that day's
    err = capsys.readouterr().err
    assert err.index("Address: 2026/12/01/hello-world") < err.index("Aborted.")
    assert "Summary: Saved." in err
    assert "Not scheduled" not in err
    assert prompts


def test_stage_at_with_a_slug_saves_it_first_so_the_preview_shows_it(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    staged = {**_stage(slug="mine"), "address": "2026/12/01/mine", "check": _check()}
    patch_api(updated=staged)
    rc = cli.main(
        [
            "blog", "stage", "--room", _GID, _NID,
            "--slug", "mine", "--at", "2026-12-01 09:00", "--yes",
        ]
    )  # fmt: skip
    assert rc == 0
    api = _api()
    assert [c[0] for c in api.calls[-3:]] == ["update_stage", "get_stage", "update_stage"]
    assert api.sent("update_stage")[0][3] == {"slug": "mine"}
    assert api.sent("update_stage")[1][3]["publish_at"] == "2026-12-01 09:00"
    assert "Address: 2026/12/01/mine" in capsys.readouterr().err


def test_stage_at_refused_check_exits_1_without_saving(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(refusal="Only a text note can be published."))
    rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2026-11-21 09:00", "--yes"])
    assert rc == 1
    assert "Only a text note can be published." in capsys.readouterr().err
    assert not _api().sent("update_stage")


def test_stage_at_json_without_yes_refuses(tmp_home, patch_api, monkeypatch, capsys) -> None:
    _login(tmp_home)
    patch_api()
    _tty(monkeypatch, "y")
    rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2026-11-21 09:00", "--json"])
    assert rc == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "usage"
    assert not _api().sent("update_stage")


def test_stage_at_422_message_surfaces(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(updated=_err(422, "That time is in the past."))
    rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2001-01-01", "--yes"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "422: That time is in the past." in err
    assert _error_lines(err) == 1


def test_stage_server_409_refusal_is_one_line(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(updated=_err(409, "Only a text note can be published."))
    rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--at", "2026-11-21 09:00", "--yes"])
    assert rc == 1
    assert _error_lines(capsys.readouterr().err) == 1


def test_stage_flags_json_prints_the_stage(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--slug", "my-post", "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == _SCHEDULED
    assert captured.err == ""


def test_unschedule_clears_the_time_and_prints_the_stage(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(updated=_stage(slug="my-post"))
    assert cli.main(["blog", "unschedule", "--room", _GID, _NID]) == 0
    assert _api().sent("update_stage")[0][3] == {"publish_at": None}
    assert "Not scheduled" in capsys.readouterr().out


def test_unstage_deletes_the_stage(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "unstage", "--room", _GID, _NID]) == 0
    assert _api().sent("delete_stage") == [("delete_stage", _GID, _NID)]
    assert "Stage removed." in capsys.readouterr().out


def test_removed_check_command_is_gone() -> None:
    with pytest.raises(SystemExit) as ei:
        cli.main(["blog", "check", "--room", _GID, _NID])
    assert ei.value.code == 2


# ---------------------------------------------------------------------------
# publish


def test_publish_yes_checks_then_publishes_with_the_source(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"])
    assert rc == 0
    captured = capsys.readouterr()
    # The check is shown on stderr, the result on stdout.
    assert "First publish: Hello World" in captured.err
    assert "Published." in captured.out
    assert f"/blog/{_GID}/2026/11/19/hello-world" in captured.out
    api = _api()
    assert [c[0] for c in api.calls] == ["get_stage", "publish"]
    assert api.sent("publish")[0][3] == {
        "source": _SOURCE,
        "acknowledge": True,
        "slug": None,
        "summary": "",  # what was shown: none, so readers get an excerpt
        "picture_idea": None,
        "published_at": None,
        "kind": None,
    }


def test_publish_without_slug_or_summary_leaves_them_out_for_the_saved_stage(
    tmp_home, patch_api
) -> None:
    _login(tmp_home)
    patch_api(stage=_SCHEDULED)
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    api = _api()
    assert api.sent("update_stage") == []


def test_publish_slug_and_summary_are_staged_first_so_the_preview_is_what_publishes(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    staged = {
        **_stage(slug="my-post", summary="A short one."),
        "address": "2026/11/19/my-post",
        "check": _check(),
    }
    patch_api(updated=staged)
    rc = cli.main(
        [
            "blog", "publish", "--room", _GID, _NID, "--yes",
            "--slug", "my-post", "--summary", "A short one.",
        ]
    )  # fmt: skip
    assert rc == 0
    api = _api()
    assert [c[0] for c in api.calls] == ["get_stage", "update_stage", "get_stage", "publish"]
    assert api.sent("update_stage")[0][3] == {"slug": "my-post", "summary": "A short one."}
    err = capsys.readouterr().err
    # The preview is the server's answer for the values given, and only that address shows.
    assert "Address: 2026/11/19/my-post" in err
    assert "hello-world" not in err
    assert "A short one." in err
    sent = api.sent("publish")[0][3]
    # The values shown are pinned, so a stage changed during the question cannot replace them.
    assert sent["slug"] == "my-post"
    assert sent["summary"] == "A short one."


def test_publish_pins_the_saved_stage_it_showed(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(stage=_stage(slug="saved-name", summary="Saved."))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    sent = _api().sent("publish")[0][3]
    assert sent["slug"] == "saved-name"
    assert sent["summary"] == "Saved."


def test_publish_with_nothing_saved_pins_the_servers_default_it_showed(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(
        stage={**_stage(), "address": "2026/11/19/hello-world"},
        check=_check(summary="The post's own."),
    )
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    sent = _api().sent("publish")[0][3]
    assert sent["slug"] == "hello-world"
    assert sent["summary"] == "The post's own."


def test_publish_published_at_previews_the_backdated_address(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(stage={**_stage(), "address": "2014/03/02/hello-world"})
    when = "2014-03-02T17:00:00Z"
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--published-at", when])
    assert rc == 0
    api = _api()
    assert api.stage_reads == [when]  # the preview is the server's for that day
    assert "Address: 2014/03/02/hello-world" in capsys.readouterr().err
    assert api.sent("publish")[0][3]["published_at"] == when


def test_publish_a_republish_sends_no_slug(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True), stage=_stage(slug="saved-name"))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert _api().sent("publish")[0][3]["slug"] is None


def test_publish_declined_after_staging_publishes_nothing(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    patch_api(updated={**_stage(slug="my-post"), "check": _check()})
    _tty(monkeypatch, "n")
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--slug", "my-post"]) == 0
    api = _api()
    assert api.sent("update_stage")[0][3] == {"slug": "my-post"}
    assert api.sent("publish") == []


def test_publish_slug_on_a_published_post_exits_2_and_sends_nothing(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True))
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--slug", "other"])
    assert rc == 2
    assert "keeps its address" in capsys.readouterr().err
    assert [c[0] for c in _api().calls] == ["get_stage"]


def test_publish_an_empty_summary_is_staged_not_dropped(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(updated={**_stage(summary=""), "check": _check()})
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--summary", ""]) == 0
    assert _api().sent("update_stage")[0][3] == {"summary": ""}


def test_publish_confirm_yes_publishes_and_acknowledges(tmp_home, patch_api, monkeypatch, capsys):
    _login(tmp_home)
    patch_api(check=_check(findings=True, flattened_links=["Nowhere"]))
    asked = _tty(monkeypatch, "y")
    assert cli.main(["blog", "publish", "--room", _GID, _NID]) == 0
    assert len(asked) == 1
    assert "Publish 'Hello World'" in asked[0]
    assert "Nowhere" in capsys.readouterr().err
    assert _api().sent("publish")[0][3]["acknowledge"] is True


def test_publish_confirm_no_publishes_nothing(tmp_home, patch_api, monkeypatch, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(findings=True, flattened_links=["Nowhere"]))
    _tty(monkeypatch, "n")
    rc = cli.main(["blog", "publish", "--room", _GID, _NID])
    assert rc == 0
    assert "Aborted." in capsys.readouterr().err
    assert not _api().sent("publish")


def test_publish_a_republish_asks_to_republish(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True))
    asked = _tty(monkeypatch, "y")
    assert cli.main(["blog", "publish", "--room", _GID, _NID]) == 0
    assert asked[0].startswith("Republish 'Hello World'")


def test_publish_without_a_terminal_needs_yes_and_sends_nothing(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    patch_api(check=_check(findings=True))
    _tty(monkeypatch, None)
    assert cli.main(["blog", "publish", "--room", _GID, _NID]) == 2
    assert "--yes" in capsys.readouterr().err
    assert not _api().sent("publish")


def test_publish_json_never_prompts_and_needs_yes(tmp_home, patch_api, monkeypatch, capsys) -> None:
    _login(tmp_home)
    patch_api()
    _tty(monkeypatch, "y")  # a terminal is there, but --json never asks
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--json"]) == 2
    err = json.loads(capsys.readouterr().err)
    assert err["error"]["code"] == "usage"
    assert not _api().sent("publish")


def test_publish_json_yes_prints_only_the_server_answer(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(publish={**_PUBLISHED, "copy": "written"})
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {**_PUBLISHED, "copy": "written"}
    assert captured.err == ""


def test_publish_stops_on_a_refused_check_without_asking(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    patch_api(check=_check(refusal="Only a text note can be published."))
    asked = _tty(monkeypatch, "y")
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 1
    err = capsys.readouterr().err
    assert "Only a text note can be published." in err
    assert asked == []
    assert not _api().sent("publish")


def test_publish_notes_a_card_or_copy_that_could_not_be_written(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(publish={**_PUBLISHED, "card": "unavailable", "copy": "unavailable"})
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    out = capsys.readouterr().out
    assert "comments card could not be posted" in out
    assert "public room" in out
    assert "Republish to try again." in out


def test_publish_says_republished(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(publish={**_PUBLISHED, "republished": True})
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert "Republished." in capsys.readouterr().out


# ---------------------------------------------------------------------------
# errors: one line each, from the check or the publish


@pytest.mark.parametrize("step", ["check", "publish"])
def test_401_says_blog_needs_a_persons_token(tmp_home, patch_api, capsys, step) -> None:
    _login(tmp_home)
    patch_api(**{step: _err(401, "invalid bearer token")})
    argv = ["blog", "stage" if step == "check" else "publish", "--room", _GID, _NID]
    if step == "publish":
        argv.append("--yes")
    assert cli.main(argv) == 1
    err = capsys.readouterr().err
    assert "401" in err and "your own token" in err
    assert _error_lines(err) == 1


@pytest.mark.parametrize(
    ("status", "detail", "code", "expect"),
    [
        (403, "Only an owner of this room can publish.", 1, "403: Only an owner"),
        (404, "Publishing is not available yet.", 2, "Publishing is not available yet."),
        (409, "The note changed since the check.", 1, "409: The note changed"),
    ],
)  # fmt: skip
def test_stage_show_and_publish_errors_are_one_line(
    tmp_home, patch_api, capsys, status, detail, code, expect
) -> None:
    _login(tmp_home)
    for step, argv in (
        ("check", ["blog", "stage", "--room", _GID, _NID]),
        ("publish", ["blog", "publish", "--room", _GID, _NID, "--yes"]),
    ):
        patch_api(**{"check": _err(status, detail)} if step == "check" else {})
        if step == "publish":
            patch_api(publish=_err(status, detail))
        assert cli.main(argv) == code
        err = capsys.readouterr().err
        assert expect in err
        assert _error_lines(err) == 1


def test_404_without_a_detail_uses_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_err(404, None))
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_422_surfaces_the_first_validation_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    body = json.dumps({"detail": [{"loc": ["body", "source"], "msg": "Field required"}]})
    patch_api(publish=_err(422, None, body=body))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 1
    err = capsys.readouterr().err
    assert "Server returned 422: Field required (body.source)" in err
    assert _error_lines(err) == 1


def test_422_with_an_unreadable_body_is_still_one_line(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_err(422, None, body="<html>"))
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 1
    assert capsys.readouterr().err.strip() == "error: Server returned 422."


def test_a_summary_the_server_refuses_is_its_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(updated=_err(422, "A summary is at most 280 characters."))
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--summary", "x" * 400])
    assert rc == 1
    assert "A summary is at most 280 characters." in capsys.readouterr().err


def test_errors_are_json_on_stderr_under_json(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_err(403, "Only an owner of this room can publish or withdraw its posts."))
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)["error"]
    assert error["code"] == "forbidden" and error["status"] == 403


def test_publish_prints_the_full_addresses_the_server_names() -> None:
    from pepper_cli.blog_view import published_lines

    lines = published_lines(
        {
            **_PUBLISHED,
            "post_url": f"https://pepper.vycari.ai/blog/{_GID}/2026/11/19/hello-world",
            "public_url": "https://blog.vycari.ai/2026/11/19/hello-world",
        }
    )
    assert "Public: https://blog.vycari.ai/2026/11/19/hello-world" in lines
    assert f"Members: https://pepper.vycari.ai/blog/{_GID}/2026/11/19/hello-world" in lines
    assert f"/blog/{_GID}/2026/11/19/hello-world" not in lines


def test_publish_names_only_the_members_page_while_the_blog_is_not_public() -> None:
    from pepper_cli.blog_view import published_lines

    members = f"https://pepper.vycari.ai/blog/{_GID}/2026/11/19/hello-world"
    lines = published_lines({**_PUBLISHED, "post_url": members, "public_url": None})
    assert f"Members: {members}" in lines
    assert not any(line.startswith("Public:") for line in lines)


def test_stage_show_prints_the_one_address_the_server_names(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(stage={**_SCHEDULED, "address": "2026/11/21/my-post"})
    assert cli.main(["blog", "stage", "--room", _GID, _NID]) == 0
    out = capsys.readouterr().out
    # The check's own address (today's date, the title's name) is not shown beside it.
    assert "Address: 2026/11/21/my-post" in out
    assert out.count("Address:") == 1 and "hello-world" not in out


# ---------------------------------------------------------------------------
# list


def test_list_prints_title_address_date_and_tags(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    out = capsys.readouterr().out
    assert "Hello World" in out and "2026/11/19/hello-world" in out
    assert "2026-11-19T10:00:00+00:00" in out and "note edited since" in out
    assert "withdrawn" in out and "scheduled for 2026-12-01T09:00:00+00:00" in out
    assert "Not published yet:" in out and "Draft" in out
    assert _api().sent("list_posts") == [("list_posts", _GID)]


def test_list_omits_scheduled_for_when_the_server_does_not_send_it(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(posts={"posts": [_POSTS["posts"][0]], "unpublished": []})
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    out = capsys.readouterr().out
    assert "scheduled" not in out and "Not published" not in out


def test_list_empty_and_json_and_escapes(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(posts={"posts": [], "unpublished": []})
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    assert "No posts yet." in capsys.readouterr().out
    patch_api()
    assert cli.main(["blog", "list", "--room", _GID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "items": _POSTS["posts"],
        "next_before": None,
        "unpublished": _POSTS["unpublished"],
    }
    patch_api(posts={"posts": [{**_POSTS["posts"][0], "title": "Hi\x1b[31m"}]})
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_list_shows_a_posts_picture_only_when_the_server_sends_one(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    url = "https://blogs.vycari.ai/abc/card/hero-x.jpg"
    first, second = _POSTS["posts"][0], _POSTS["posts"][1]
    patch_api(posts={"posts": [{**first, "hero_url": url}, {**second, "hero_url": None}]})
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    out = capsys.readouterr().out
    assert out.count("  picture ") == 1 and f"  picture {url}" in out


def test_list_requires_a_room() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["blog", "list"])
    assert exc.value.code == 2


def test_list_401_and_403_are_one_line(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(posts=_err(401))
    assert cli.main(["blog", "list", "--room", _GID]) == 1
    assert "need your own token" in capsys.readouterr().err
    patch_api(posts=_err(403, "Only an owner"))
    assert cli.main(["blog", "list", "--room", _GID]) == 1
    assert "403" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# publish --published-at


def test_publish_sends_published_at_as_typed(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(publish={**_PUBLISHED, "card": "none"})
    when = "2019-04-02 09:30"  # not even valid ISO: the server decides, the CLI does not parse
    argv = ["blog", "publish", "--room", _GID, _NID, "--yes", "--published-at", when]
    assert cli.main(argv) == 0
    assert _api().sent("publish")[0][3]["published_at"] == when


def test_publish_without_published_at_sends_none(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert _api().sent("publish")[0][3]["published_at"] is None


def test_publish_published_at_422_message_surfaces(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(publish=_err(422, "published_at must be in the past"))
    argv = ["blog", "publish", "--room", _GID, _NID, "--yes", "--published-at", "2999-01-01T00:00Z"]
    assert cli.main(argv) == 1
    assert "published_at must be in the past" in capsys.readouterr().err


def test_publish_help_says_it_backdates_and_what_is_refused(capsys) -> None:
    with pytest.raises(SystemExit):
        cli.main(["blog", "publish", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "Backdate an import" in text and "future" in text and "republish" in text


# ---------------------------------------------------------------------------
# withdraw


def test_withdraw_yes_by_id_posts_without_listing(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID, "--yes"]) == 0
    assert _api().sent("withdraw") == [("withdraw", _GID, _PID)]
    assert _api().sent("list_posts") == []
    assert "Withdrawn." in capsys.readouterr().out


def test_withdraw_resolves_title_or_address(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    for value in ("hello world", "2026/11/19/hello-world"):
        assert cli.main(["blog", "withdraw", "--room", _GID, value, "--yes"]) == 0
        assert _api().sent("withdraw") == [("withdraw", _GID, _PID)]


def test_withdraw_unknown_and_ambiguous_titles_are_exit_2(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "withdraw", "--room", _GID, "Nope", "--yes"]) == 2
    assert "no post" in capsys.readouterr().err
    dup = {"posts": [_POSTS["posts"][0], {**_POSTS["posts"][1], "title": "Hello World"}]}
    patch_api(posts=dup)
    assert cli.main(["blog", "withdraw", "--room", _GID, "Hello World", "--yes"]) == 2
    assert "more than one post" in capsys.readouterr().err
    assert _api().sent("withdraw") == []


def test_withdraw_confirm_yes_and_no(tmp_home, patch_api, monkeypatch, capsys) -> None:
    _login(tmp_home)
    patch_api()
    asked = _tty(monkeypatch, "n")
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID]) == 0
    assert "Aborted." in capsys.readouterr().err
    assert _api().sent("withdraw") == [] and "Withdraw" in asked[0]
    _tty(monkeypatch, "y")
    patch_api()
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID]) == 0
    assert len(_api().sent("withdraw")) == 1


def test_withdraw_without_terminal_or_under_json_needs_yes(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    patch_api()
    _tty(monkeypatch, None)
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID]) == 2
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID, "--json"]) == 2
    assert "--yes" in capsys.readouterr().err
    assert _api().sent("withdraw") == []


def test_withdraw_json_prints_the_answer_and_notes_already(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    answer = {"post_id": _PID, "already": True, "card": "unavailable"}
    patch_api(withdrawn=answer)
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID, "--yes", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == answer
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID, "--yes"]) == 0
    out = capsys.readouterr().out
    assert "Already withdrawn." in out and "could not be brought in step" in out


def test_withdraw_errors_are_one_line(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(withdrawn=_err(404, "No such post"))
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID, "--yes"]) == 2
    assert "No such post" in capsys.readouterr().err
    patch_api(withdrawn=_err(401))
    assert cli.main(["blog", "withdraw", "--room", _GID, _PID, "--yes"]) == 1
    assert "need your own token" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# picture


def _picture(**over) -> dict:
    base = {
        "card_url": "https://blogs.example/t/card/hero-abc.jpg",
        "thumb_url": None,
        "source": "drawn",
        "drawing": False,
        "has_drawn": True,
        "picked": None,
        "images": [
            {"name": "myhero", "url": "/blog-assets/myhero", "alt": "My own hero"},
            {"name": "later", "url": "/blog-assets/later", "alt": "A later shot"},
        ],
        "new_left": 5,
        "opens_with": "myhero",
        "left_out": {"svg": 1, "external": 1},
    }
    base.update(over)
    return base


def _refusal(status: int, reason: str, detail: str) -> api_client.ApiError:
    return _err(status, detail, json.dumps({"detail": detail, "reason": reason}))


def test_picture_shows_the_source_and_numbers_only_usable_images(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 0
    out = capsys.readouterr().out
    assert "Picture: Pepper's drawing" in out
    assert "card https://blogs.example/t/card/hero-abc.jpg" in out
    assert "1. My own hero  /blog-assets/myhero  [opens the post]" in out
    assert "2. A later shot" in out
    assert "3." not in out
    assert "1 SVG drawing and 1 image from another site" in out
    assert _api().calls == [("get_picture", _GID, _PID)]


def test_images_without_descriptions_are_told_apart_by_address(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    blank = [
        {"name": "one", "url": "/blog-assets/one", "alt": ""},
        {"name": "two", "url": "/blog-assets/two", "alt": ""},
    ]
    patch_api(picture={"picture": _picture(images=blank, opens_with="one")})
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 0
    out = capsys.readouterr().out
    assert "1. (no description)  /blog-assets/one  [opens the post]" in out
    assert "2. (no description)  /blog-assets/two" in out


def test_picture_resolves_a_unique_title_prefix_among_live_posts(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    # A prefix of one live post's title names it; "Old News" is withdrawn and never matches.
    assert cli.main(["blog", "picture", "--room", _GID, "hel"]) == 0
    assert _api().sent("get_picture") == [("get_picture", _GID, _PID)]


def test_picture_an_unknown_or_ambiguous_post_is_exit_2(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    posts = {
        "posts": [
            {"id": _PID, "title": "Kitchen one", "slug": "a"},
            {"id": "00000000-0000-0000-0000-0000000000f3", "title": "Kitchen two", "slug": "b"},
            {"id": "00000000-0000-0000-0000-0000000000f2", "title": "Old News", "withdrawn": True},
        ]
    }
    patch_api(posts=posts)
    assert cli.main(["blog", "picture", "--room", _GID, "kitchen"]) == 2
    assert "more than one post matches" in capsys.readouterr().err
    assert cli.main(["blog", "picture", "--room", _GID, "Old News"]) == 2
    assert "no live post" in capsys.readouterr().err
    assert _api().sent("get_picture") == []


def test_use_image_sends_the_numbered_images_name(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-image", "2"]) == 0
    assert _api().sent("set_picture") == [("set_picture", _GID, _PID, "image", "later")]
    out = capsys.readouterr().out
    assert "The post's picture is now one of the post's own images" in out


def test_use_image_out_of_range_sends_nothing(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    for n in ("0", "3"):
        assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-image", n]) == 2
        assert "the post has 2 images that can be its picture" in capsys.readouterr().err
    assert _api().sent("set_picture") == []


def test_an_svg_only_post_lists_nothing_and_says_what_was_left_out(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    picture = _picture(images=[], opens_with=None, left_out={"svg": 2, "external": 0})
    patch_api(picture={"picture": picture})
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 0
    out = capsys.readouterr().out
    assert "no images of its own that can be its picture" in out
    assert "2 SVG drawings" in out
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-image", "1"]) == 2
    assert "the post has 0 images" in capsys.readouterr().err


def test_use_first_and_use_drawn_switch_and_back(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first"]) == 0
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-drawn"]) == 0
    assert _api().sent("set_picture") == [("set_picture", _GID, _PID, "drawn", None)]
    assert _FakeBlogApi.instances[-2].sent("set_picture") == [
        ("set_picture", _GID, _PID, "first", None)
    ]
    # Neither choice read the image list first: the server picks the opening image.
    assert _FakeBlogApi.instances[-2].sent("get_picture") == []


def test_a_repeated_choice_says_nothing_changed(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(chosen={"picture": _picture(source="drawn"), "changed": False})
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-drawn"]) == 0
    assert "Already using Pepper's drawing; nothing changed." in capsys.readouterr().out


def test_use_first_on_a_post_opening_with_text_prints_the_refusal(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    detail = "That post doesn't open with an image of its own that can be its picture."
    patch_api(chosen=_refusal(422, "no_lead", detail))
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first"]) == 1
    err = capsys.readouterr().err
    assert detail in err and _error_lines(err) == 1


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (404, "off"),
        (409, "not_public"),
        (404, "gone"),
        (422, "not_an_image"),
        (409, "no_drawn"),
    ],
)
def test_each_refusal_prints_the_servers_sentence_and_exits_1(
    tmp_home, patch_api, capsys, status, reason
) -> None:
    _login(tmp_home)
    detail = f"Refused because {reason}. Nothing was changed."
    patch_api(picture=_refusal(status, reason, detail), chosen=_refusal(status, reason, detail))
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 1
    assert detail in capsys.readouterr().err
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-drawn"]) == 1
    assert detail in capsys.readouterr().err


def test_an_older_server_without_the_routes_says_so(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    old = _err(404, "Not Found", json.dumps({"detail": "Not Found"}))
    patch_api(picture=old, chosen=old)
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 1
    assert "doesn't support choosing a post's picture" in capsys.readouterr().err
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first"]) == 1
    assert "doesn't support choosing a post's picture" in capsys.readouterr().err


def test_a_404_finding_the_post_is_not_mistaken_for_an_older_server(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    gone = _err(404, "Publishing is not available yet.")
    patch_api(posts=gone)
    assert cli.main(["blog", "picture", "--room", _GID, "hello"]) == 2
    err = capsys.readouterr().err
    assert "Publishing is not available yet." in err
    assert "doesn't support choosing a post's picture" not in err
    assert _api().sent("get_picture") == []


def test_a_blog_refusal_on_a_picture_route_is_not_mistaken_for_an_older_server(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    off = _err(404, "Publishing is not available yet.")
    patch_api(picture=off, chosen=off)
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 2
    err = capsys.readouterr().err
    assert "Publishing is not available yet." in err
    assert "doesn't support choosing a post's picture" not in err
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-drawn"]) == 2
    assert "Publishing is not available yet." in capsys.readouterr().err


@pytest.mark.parametrize("post", ["", "   "])
def test_a_blank_post_names_nothing_and_changes_nothing(tmp_home, patch_api, capsys, post) -> None:
    _login(tmp_home)
    patch_api(posts={"posts": [{"id": _PID, "title": "Hello", "slug": "hello"}]})
    assert cli.main(["blog", "picture", "--room", _GID, post, "--use-drawn"]) == 2
    assert "name the post" in capsys.readouterr().err
    assert _api().sent("set_picture") == []


def test_an_agent_token_and_a_non_owner_are_refused(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(picture=_err(401, "Agent tokens can't do this."))
    assert cli.main(["blog", "picture", "--room", _GID, _PID]) == 1
    assert "need your own token, not an agent's" in capsys.readouterr().err
    patch_api(chosen=_err(403, "Only an owner of this room can change its blog."))
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first"]) == 1
    assert "Only an owner of this room" in capsys.readouterr().err


def test_the_use_flags_are_mutually_exclusive(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    with pytest.raises(SystemExit) as exc:
        cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first", "--use-drawn"])
    assert exc.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


def test_picture_json_is_the_servers_answer(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"picture": _picture()}
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["changed"] is True
    patch_api(chosen=_refusal(422, "no_lead", "No opening image."))
    assert cli.main(["blog", "picture", "--room", _GID, _PID, "--use-first", "--json"]) == 1
    error = json.loads(capsys.readouterr().err.strip().splitlines()[-1])["error"]
    assert error["message"] == "No opening image." and error["status"] == 422


# ---------------------------------------------------------------------------
# pages: --page / --post, and ``blog pages``


def test_publish_page_stages_the_kind_first_and_publishes_the_kind_it_showed(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    staged = {
        **_stage(slug="about"),
        "kind": "page",
        "address": "about",
        "check": _check(kind="page", slug="about"),
    }
    patch_api(updated=staged)
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--page", "--slug", "about"])
    assert rc == 0
    api = _api()
    assert [c[0] for c in api.calls] == ["get_stage", "update_stage", "get_stage", "publish"]
    assert api.sent("update_stage")[0][3] == {"slug": "about", "kind": "page"}
    captured = capsys.readouterr()
    assert "First publish as a page: Hello World" in captured.err
    assert "Address: about" in captured.err
    sent = api.sent("publish")[0][3]
    assert sent["kind"] == "page"
    assert sent["slug"] == "about"


def test_publish_sends_a_page_kind_saved_on_the_stage(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(stage={**_stage(slug="about"), "kind": "page"}, check=_check(kind="page"))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert _api().sent("publish")[0][3]["kind"] == "page"


def test_publish_post_undoes_a_saved_page(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(
        check=_check(kind="page"),
        updated={**_stage(), "kind": "post", "check": _check(kind="post")},
    )
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--post"]) == 0
    api = _api()
    assert api.sent("update_stage")[0][3] == {"kind": "post"}
    assert api.sent("publish")[0][3]["kind"] == "post"


def test_publish_a_republished_page_keeps_its_kind_and_sends_none(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True, kind="page"))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--page"]) == 0
    api = _api()
    assert api.sent("update_stage") == []
    assert api.sent("publish")[0][3]["kind"] is None


def test_publish_cannot_turn_a_published_post_into_a_page(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True, kind="post"))
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--page"])
    assert rc == 2
    assert "published as a post" in capsys.readouterr().err
    assert [c[0] for c in _api().calls] == ["get_stage"]


def test_publish_page_and_post_together_is_a_usage_error(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    with pytest.raises(SystemExit) as exc:
        cli.main(["blog", "publish", "--room", _GID, _NID, "--page", "--post"])
    assert exc.value.code == 2


def test_publish_page_asks_about_a_page(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(check=_check(kind="page"))
    asked = _tty(monkeypatch, "n")
    assert cli.main(["blog", "publish", "--room", _GID, _NID]) == 0
    assert "as a page" in asked[0]
    assert _api().sent("publish") == []


def test_published_page_says_so(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(kind="page"), publish={**_PUBLISHED, "kind": "page"})
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert "Published as a page." in capsys.readouterr().out


def test_stage_page_saves_the_kind(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--page"]) == 0
    assert _api().sent("update_stage")[0][3] == {"kind": "page"}


def test_stage_page_at_saves_the_kind_before_the_preview(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(
        updated={**_SCHEDULED, "kind": "page", "check": _check(kind="page")},
    )
    asked = _tty(monkeypatch, "y")
    when = "2026-11-21 09:00"
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--page", "--at", when]) == 0
    updates = [c[3] for c in _api().sent("update_stage")]
    assert updates[0] == {"kind": "page"}
    assert updates[1] == {"kind": "page", "publish_at": when, "acknowledge": True}
    assert "this page" in asked[0]


def test_list_marks_pages(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    posts = {
        "posts": [
            {**_POSTS["posts"][0], "kind": "page", "nav_position": 1, "slug": "about"},
            {**_POSTS["posts"][1], "kind": "page", "nav_position": None},
        ],
        "unpublished": [],
    }
    patch_api(posts=posts)
    assert cli.main(["blog", "list", "--room", _GID]) == 0
    out = capsys.readouterr().out
    assert "[page, note edited since]" in out
    assert "page, not in navigation" in out


def test_pages_lists_the_navigation_then_the_hidden(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "pages", "--room", _GID]) == 0
    out = capsys.readouterr().out
    assert out.index("In the navigation:") < out.index("1. About")
    assert out.index("1. About") < out.index("2. Gemini Scribe")
    assert out.index("2. Gemini Scribe") < out.index("Not in the navigation:")
    assert out.index("Not in the navigation:") < out.index("Colophon")
    assert f"/blog/{_GID}/about" in out
    assert [c[0] for c in _api().calls] == ["list_pages"]


def test_pages_none_yet(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(pages={"pages": []})
    assert cli.main(["blog", "pages", "--room", _GID]) == 0
    assert "No pages yet" in capsys.readouterr().out


def test_pages_json_prints_the_servers_answer(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "pages", "--room", _GID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == _PAGES


def test_pages_order_resolves_names_and_prints_the_new_list(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    after = {"pages": [_PAGES["pages"][1], _PAGES["pages"][0], _PAGES["pages"][2]]}
    patch_api(pages_after=after)
    rc = cli.main(["blog", "pages", "--room", _GID, "--order", "gemini-scribe", "About"])
    assert rc == 0
    assert _api().sent("order_pages")[0][2] == [_PG2, _PG1]
    out = capsys.readouterr().out
    assert "1. Gemini Scribe" in out
    assert "2. About" in out


def test_pages_hide_and_show(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "pages", "--room", _GID, "--hide", _PG1]) == 0
    assert _api().sent("page_navigation")[0][2:] == (_PG1, False)
    assert cli.main(["blog", "pages", "--room", _GID, "--show", "Colophon"]) == 0
    assert _api().sent("page_navigation")[0][2:] == (_PG3, True)


def test_pages_unknown_page_exits_2_and_changes_nothing(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    rc = cli.main(["blog", "pages", "--room", _GID, "--order", "About", "nowhere"])
    assert rc == 2
    assert "no page 'nowhere'" in capsys.readouterr().err
    assert _api().sent("order_pages") == []


def test_pages_rollout_off_is_the_servers_404(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(pages=_err(404, "Not Found"))
    assert cli.main(["blog", "pages", "--room", _GID]) == 2
    assert "Not Found" in capsys.readouterr().err


def test_publish_page_stops_when_the_stage_does_not_read_back_as_a_page(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    # Another owner changed the stage, or the server did not save the kind.
    for check in (_check(kind="post"), _check()):
        patch_api(updated={**_stage(), "check": check})
        rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--page"])
        assert rc == 1
        assert "nothing was published" in capsys.readouterr().err
        assert _api().sent("publish") == []


@pytest.mark.parametrize("flag", ["--show", "--hide"])
def test_pages_show_or_hide_an_empty_name_exits_2(tmp_home, patch_api, capsys, flag) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "pages", "--room", _GID, flag, ""]) == 2
    assert _api().sent("page_navigation") == []


def test_pages_order_an_empty_name_matches_nothing(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(pages={"pages": [_PAGES["pages"][0]]})
    assert cli.main(["blog", "pages", "--room", _GID, "--order", ""]) == 2
    assert _api().sent("order_pages") == []


@pytest.mark.parametrize("name", [f"/blog/{_GID}/about", "/about", "about", "ABOUT"])
def test_pages_take_the_address_the_listing_prints(tmp_home, patch_api, name) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "pages", "--room", _GID, "--hide", name]) == 0
    assert _api().sent("page_navigation")[0][2:] == (_PG1, False)


def test_publish_page_on_a_republish_with_no_kind_named_is_refused(tmp_home, patch_api, capsys):
    _login(tmp_home)
    # A server that names no kind has only posts.
    patch_api(check=_check(republish=True))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--page"]) == 2
    assert "published as a post" in capsys.readouterr().err
    assert _api().sent("publish") == []


def test_stage_at_page_stops_when_the_stage_does_not_read_back_as_a_page(
    tmp_home, patch_api, monkeypatch, capsys
) -> None:
    _login(tmp_home)
    for check in (_check(kind="post"), _check()):
        patch_api(updated={**_SCHEDULED, "check": check})
        _tty(monkeypatch, "y")
        rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--page", "--at", "2026-11-21 09:00"])
        assert rc == 1
        assert "nothing was published or scheduled" in capsys.readouterr().err
        updates = [c[3] for c in _api().sent("update_stage")]
        assert updates == [{"kind": "page"}]  # the kind was saved; no time was


def test_stage_at_pins_the_kind_the_preview_showed(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(updated={**_SCHEDULED, "check": _check(kind="page")})
    _tty(monkeypatch, "y")
    when = "2026-11-21 09:00"
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--slug", "about", "--at", when]) == 0
    assert _api().sent("update_stage")[-1][3] == {
        "slug": "about",
        "kind": "page",
        "publish_at": when,
        "acknowledge": True,
    }


def test_stage_at_page_on_a_published_post_is_refused(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(check=_check(republish=True, kind="post"))
    _tty(monkeypatch, "y")
    rc = cli.main(["blog", "stage", "--room", _GID, _NID, "--page", "--at", "2026-11-21 09:00"])
    assert rc == 2
    assert _api().sent("update_stage") == []


@pytest.mark.parametrize("name", ["/", "//", " "])
def test_pages_a_slash_only_name_matches_nothing(tmp_home, patch_api, name) -> None:
    _login(tmp_home)
    patch_api(pages={"pages": [{**_PAGES["pages"][0], "slug": ""}]})
    assert cli.main(["blog", "pages", "--room", _GID, "--hide", name]) == 2
    assert _api().sent("page_navigation") == []


def test_pages_match_a_title_with_spaces_around_it(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(pages={"pages": [{**_PAGES["pages"][0], "title": " About "}]})
    assert cli.main(["blog", "pages", "--room", _GID, "--hide", " About "]) == 0
    assert _api().sent("page_navigation")[0][2:] == (_PG1, False)


def test_stage_page_on_a_published_post_is_refused_before_saving(tmp_home, patch_api, capsys):
    _login(tmp_home)
    patch_api(check=_check(republish=True, kind="post"))
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--page"]) == 2
    assert "published as a post" in capsys.readouterr().err
    assert _api().sent("update_stage") == []


def test_publish_page_stops_when_the_note_was_published_as_a_post_meanwhile(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(updated={**_stage(), "check": _check(republish=True, kind="post")})
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--page"])
    assert rc == 2
    assert "published as a post" in capsys.readouterr().err
    assert _api().sent("publish") == []


def test_withdraw_matches_a_slash_only_title(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(posts={"posts": [{**_POSTS["posts"][0], "title": "/", "slug": "root"}]})
    assert cli.main(["blog", "withdraw", "--room", _GID, "/", "--yes"]) == 0
    assert _api().sent("withdraw") == [("withdraw", _GID, _PID)]


def test_publish_picture_idea_is_staged_shown_and_sent(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(updated={**_stage(picture_idea="Two friends planning a trip"), "check": _check()})
    rc = cli.main(
        [
            "blog", "publish", "--room", _GID, _NID, "--yes",
            "--picture-idea", "Two friends planning a trip",
        ]
    )  # fmt: skip
    assert rc == 0
    api = _api()
    assert api.sent("update_stage")[0][3] == {"picture_idea": "Two friends planning a trip"}
    assert "Picture idea: Two friends planning a trip" in capsys.readouterr().err
    assert api.sent("publish")[0][3]["picture_idea"] == "Two friends planning a trip"


def test_publish_sends_no_picture_idea_without_one_saved(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert _api().sent("publish")[0][3]["picture_idea"] is None


def test_publish_a_page_sends_and_shows_no_picture_idea(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(check=_check(kind="page"), stage=_stage(picture_idea="A lighthouse"))
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes"]) == 0
    assert _api().sent("publish")[0][3]["picture_idea"] is None
    assert "Picture idea" not in capsys.readouterr().err


def test_publish_an_empty_picture_idea_is_sent_as_a_clear(tmp_home, patch_api) -> None:
    # VR-85672c08: a stage that answers the cleared idea as null still clears a republished
    # post's own, since "" goes with the publish rather than nothing.
    _login(tmp_home)
    patch_api(check=_check(republish=True), updated={**_stage(), "check": _check(republish=True)})
    assert cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--picture-idea", ""]) == 0
    api = _api()
    assert api.sent("update_stage")[0][3] == {"picture_idea": ""}
    assert api.sent("publish")[0][3]["picture_idea"] == ""


def test_stage_picture_idea_saves_and_clears(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api()
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--picture-idea", "A barn"]) == 0
    assert cli.main(["blog", "stage", "--room", _GID, _NID, "--picture-idea", ""]) == 0
    sent = [c[3] for api in _FakeBlogApi.instances for c in api.sent("update_stage")]
    assert sent == [{"picture_idea": "A barn"}, {"picture_idea": ""}]


def test_publish_a_picture_idea_lost_to_an_unstage_clears_nothing(tmp_home, patch_api) -> None:
    # VR-ab94f97d: another owner's unstage between the save and the read-back is not a clear.
    _login(tmp_home)
    patch_api(check=_check(republish=True), updated={**_stage(), "check": _check(republish=True)})
    rc = cli.main(["blog", "publish", "--room", _GID, _NID, "--yes", "--picture-idea", "A barn"])
    assert rc == 0
    assert _api().sent("publish")[0][3]["picture_idea"] is None
