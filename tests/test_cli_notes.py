"""End-to-end tests for the ``pepper notes`` subcommands (the read side:
``list``/``search``/``show``, plus the write side).

Same approach as ``test_cli_groups.py``: invoke ``cli.main([...])`` with a
monkeypatched ``api_client.ApiClient`` so commands run without the network.

Room-name resolution reuses ``_resolve_group`` (exercised in full in
``test_cli_groups.py``); here it's only checked end-to-end through one
``--room`` case, since the resolver itself doesn't change. Note-name
resolution (``_resolve_note``) gets its own ambiguous/unknown/unique
coverage, since that's new here.
"""

from __future__ import annotations

import io
import json
import sys

import pytest

from pepper_cli import api_client, cli, credentials, note_edit
from pepper_cli.secret import SecretStr

_GID_TRIP = "00000000-0000-0000-0000-0000000000a1"
_NID_PACKING = "00000000-0000-0000-0000-0000000000d1"
_NID_RUNBOOK_1 = "00000000-0000-0000-0000-0000000000d2"
_NID_RUNBOOK_2 = "00000000-0000-0000-0000-0000000000d3"


def _login(tmp_home) -> None:
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))


def _group(**over) -> api_client.GroupSummary:
    base = {
        "group_id": _GID_TRIP,
        "display_name": "Trip planning",
        "color": "#ffaa00",
        "sub": "active 2h ago",
        "member_count": 3,
        "archived": False,
        "topics": [],
    }
    base.update(over)
    return api_client.GroupSummary(**base)


def _group_list(*groups, enabled=True, degraded=False, archived_total=0) -> api_client.GroupList:
    return api_client.GroupList(
        enabled=enabled,
        degraded=degraded,
        total=len(groups),
        archived_total=archived_total,
        groups=list(groups),
    )


def _note(**over) -> api_client.ArtifactListItem:
    base = {
        "id": _NID_PACKING,
        "name": "Packing list",
        "kind": "inline_text",
        "updated_at": "2026-09-16T17:30:00+00:00",
        "etag": "abc123",
        "labels": [],
        "summary": None,
    }
    base.update(over)
    return api_client.ArtifactListItem(**base)


def _note_list(*notes, truncated=False) -> api_client.ArtifactListResponse:
    return api_client.ArtifactListResponse(truncated=truncated, items=list(notes))


def _detail(**over) -> api_client.ArtifactDetail:
    base = {
        "id": _NID_PACKING,
        "name": "Packing list",
        "kind": "inline_text",
        "updated_at": "2026-09-16T17:30:00+00:00",
        "etag": "abc123",
        "shared": False,
        "body": "- sunscreen\n- passport\n",
        "labels": [],
        "summary": None,
    }
    base.update(over)
    return api_client.ArtifactDetail(**base)


class _FakeNotesApi:
    """Records calls and returns canned notes/groups responses (or raises)."""

    instances: list[_FakeNotesApi] = []

    def __init__(self, *, server_url, token, **canned) -> None:
        self.server_url = server_url
        self.token = token
        self._canned = canned
        self.calls: list[tuple] = []
        self.name_filters: list[tuple[str | None, str | None]] = []
        self._edit_call_count = 0
        _FakeNotesApi.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def _result(self, key):
        value = self._canned.get(key)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise AssertionError(f"test forgot to set {key}")
        return value

    def list_groups(self, *, archived=False):
        self.calls.append(("list_groups", archived))
        key = "archived_groups" if archived else "groups"
        return self._result(key)

    def list_artifacts(
        self,
        *,
        principal=None,
        kind=None,
        q=None,
        label=None,
        name=None,
        name_prefix=None,
        limit=None,
    ):
        self.calls.append(("list_artifacts", principal, kind, q, label, limit))
        self.name_filters.append((name, name_prefix))
        # ``notes_named`` answers the resolver's exact-name listing when a
        # test needs it to differ from the prefix one; otherwise ``notes``
        # answers every listing.
        if name is not None and "notes_named" in self._canned:
            return self._result("notes_named")
        return self._result("notes")

    def get_artifact_detail(self, artifact_id):
        self.calls.append(("get_artifact_detail", artifact_id))
        return self._result("detail")

    def get_note_links(self, artifact_id):
        self.calls.append(("get_note_links", artifact_id))
        # ``links=None`` set explicitly is the client's "not a note" answer.
        if "links" in self._canned and self._canned["links"] is None:
            return None
        return self._result("links")

    def create_artifact(self, *, name, body, principal=None):
        self.calls.append(("create_artifact", name, body, principal))
        return self._result("create")

    def edit_artifact(self, artifact_id, *, name=None, body=None, principal=None, if_match=None):
        self.calls.append(("edit_artifact", artifact_id, name, body, principal, if_match))
        # ``edit`` may be a single canned result/exception (the common
        # case) or a list, consumed one per call in order — needed for the
        # conflict-then-retry tests, where the first call must 412 and a
        # later one must succeed.
        value = self._canned.get("edit")
        if isinstance(value, list):
            value = value[self._edit_call_count]
            self._edit_call_count += 1
            if isinstance(value, Exception):
                raise value
            return value
        return self._result("edit")

    def upload_artifact(self, *, filename, content, content_type, principal=None, **_):
        self.calls.append(("upload_artifact", filename, content_type, principal))
        return {"id": f"img-{filename}", "name": filename, "mime_type": content_type}

    def delete_artifact(self, artifact_id, *, principal=None):
        self.calls.append(("delete_artifact", artifact_id, principal))
        return self._result("delete")

    def get_image_details(self, artifact_id, *, principal=None):
        self.calls.append(("get_image_details", artifact_id, principal))
        # ``pictures`` maps a picture id to its answer; an id it doesn't
        # name is the server's 404 (not saved for that owner).
        value = (self._canned.get("pictures") or {}).get(artifact_id)
        if value is None:
            raise api_client.ApiError(status=404, body="", detail="not found")
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture
def patch_api(monkeypatch):
    _FakeNotesApi.instances.clear()

    def install(**canned):
        def factory(**kwargs):
            return _FakeNotesApi(**canned, **kwargs)

        monkeypatch.setattr(api_client, "ApiClient", factory)

    return install


# ---------------------------------------------------------------------------
# list


def test_notes_list_renders_rows(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list(_note()))
    rc = cli.main(["notes", "list"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Packing list" in out
    assert _NID_PACKING in out
    call = _FakeNotesApi.instances[-1].calls[-1]
    assert call == ("list_artifacts", None, "inline_text", None, None, None)


def test_notes_list_prints_labels_verbatim(tmp_home, patch_api, capsys) -> None:
    """Labels are user data interpolated beside Rich markup: a plain label
    must not be swallowed as a style tag, and a markup-shaped one must
    neither break the render nor restyle the line."""
    _login(tmp_home)
    patch_api(notes=_note_list(_note(labels=["recipe", "[/dim]", "[bold]x"])))
    rc = cli.main(["notes", "list"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "[recipe, [/dim], [bold]x]" in out


def test_notes_list_empty(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list())
    rc = cli.main(["notes", "list"])
    assert rc == 0
    assert "(no notes)" in capsys.readouterr().out


def test_notes_list_json_shape(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list(_note(labels=["trip"])))
    rc = cli.main(["notes", "list", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["truncated"] is False
    assert payload["items"][0]["id"] == _NID_PACKING
    assert payload["items"][0]["labels"] == ["trip"]


def test_notes_list_passes_the_label_filter(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list())
    rc = cli.main(["notes", "list", "--label", "trip"])
    assert rc == 0
    assert _FakeNotesApi.instances[-1].calls == [
        ("list_artifacts", None, "inline_text", None, "trip", None)
    ]


def test_notes_list_resolves_room_by_name(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(groups=_group_list(_group()), notes=_note_list())
    rc = cli.main(["notes", "list", "--room", "trip"])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    assert ("list_groups", False) in calls
    assert ("list_artifacts", _GID_TRIP, "inline_text", None, None, None) in calls


def test_notes_list_ambiguous_room_exits_2(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(
        groups=_group_list(
            _group(group_id=_GID_TRIP, display_name="Trip planning"),
            _group(group_id="00000000-0000-0000-0000-0000000000a2", display_name="Trip logistics"),
        )
    )
    rc = cli.main(["notes", "list", "--room", "trip"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "more than one room" in err
    assert not any(c[0] == "list_artifacts" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_list_capability_off_via_room_errors(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(groups=_group_list(enabled=False))
    rc = cli.main(["notes", "list", "--room", "trip"])
    assert rc == 1
    assert "not enabled" in capsys.readouterr().err


def test_notes_list_404_prints_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "list", "--room", _GID_TRIP])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_list_503_prints_retry_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ApiError(status=503, body="", detail="down"))
    rc = cli.main(["notes", "list", "--room", _GID_TRIP])
    assert rc == 1
    assert "membership check unavailable, try again" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# search


def test_notes_search_sends_the_query_and_filters(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list())
    rc = cli.main(["notes", "search", "flights", "to", "paris"])
    assert rc == 0
    assert _FakeNotesApi.instances[-1].calls == [
        ("list_artifacts", None, "inline_text", "flights to paris", None, None)
    ]


def test_notes_search_empty_query_exits_2_without_a_call(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api()
    rc = cli.main(["notes", "search", "   "])
    assert rc == 2
    assert "cannot be empty" in capsys.readouterr().err
    assert _FakeNotesApi.instances == []


def test_notes_search_renders_results(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list(_note(name="Packing list", summary="Bring sunscreen")))
    rc = cli.main(["notes", "search", "packing"])
    assert rc == 0
    assert "Packing list" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# show


def test_notes_show_by_uuid_prints_the_raw_body(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="- sunscreen\n- passport\n"))
    rc = cli.main(["notes", "show", _NID_PACKING])
    assert rc == 0
    out = capsys.readouterr().out
    # Byte-exact: no header, no trailing newline added beyond what's stored.
    assert out == "- sunscreen\n- passport\n"
    calls = _FakeNotesApi.instances[-1].calls
    assert calls == [("get_artifact_detail", _NID_PACKING)]


def test_notes_show_a_uuid_never_lists_to_resolve_it(tmp_home, patch_api) -> None:
    """A bare UUID passes straight through — same contract as
    ``_resolve_group``/``_resolve_task_id`` — so no ``list_artifacts`` call
    is spent just to resolve it."""
    _login(tmp_home)
    patch_api(detail=_detail())
    cli.main(["notes", "show", _NID_PACKING])
    assert not any(c[0] == "list_artifacts" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_show_by_unique_name_resolves_then_reads(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(
        notes=_note_list(_note(name="Packing list", id=_NID_PACKING)),
        detail=_detail(body="hi"),
    )
    rc = cli.main(["notes", "show", "Packing list"])
    assert rc == 0
    assert capsys.readouterr().out == "hi"
    calls = _FakeNotesApi.instances[-1].calls
    assert ("get_artifact_detail", _NID_PACKING) in calls


def test_notes_show_exact_name_resolves_in_one_listing(tmp_home, patch_api) -> None:
    """An exact name is looked up with ``name`` (never ``q``: the route has
    no offset, so body mentions must not fill the one page) and, when found,
    no prefix listing follows."""
    _login(tmp_home)
    patch_api(notes=_note_list(_note(name="Packing list")), detail=_detail())
    rc = cli.main(["notes", "show", "Packing list"])
    assert rc == 0
    fake = _FakeNotesApi.instances[-1]
    lists = [c for c in fake.calls if c[0] == "list_artifacts"]
    assert lists == [("list_artifacts", None, "inline_text", None, None, 200)]
    assert fake.name_filters == [("Packing list", None)]


def test_notes_show_exact_name_wins_however_many_names_share_its_prefix(
    tmp_home, patch_api
) -> None:
    """The exact listing runs first, so a crowded (truncated) prefix page
    is never consulted when a note is named exactly the value."""
    _login(tmp_home)
    patch_api(
        notes_named=_note_list(_note(name="Runbook", id=_NID_RUNBOOK_1)),
        notes=_note_list(_note(name="Runbook v2", id=_NID_RUNBOOK_2), truncated=True),
        detail=_detail(body="steps"),
    )
    rc = cli.main(["notes", "show", "runbook"])
    assert rc == 0
    fake = _FakeNotesApi.instances[-1]
    assert fake.name_filters == [("runbook", None)]
    assert ("get_artifact_detail", _NID_RUNBOOK_1) in fake.calls


def test_notes_show_resolves_a_unique_prefix(tmp_home, patch_api) -> None:
    """Nothing is named exactly ``Runb``, so a ``name_prefix`` listing
    follows — the ``_NOTE_ARG_HELP`` promise, same as groups and topics."""
    _login(tmp_home)
    patch_api(
        notes_named=_note_list(),
        notes=_note_list(_note(name="Runbook", id=_NID_RUNBOOK_1)),
        detail=_detail(body="x"),
    )
    rc = cli.main(["notes", "show", "Runb"])
    assert rc == 0
    fake = _FakeNotesApi.instances[-1]
    assert fake.name_filters == [("Runb", None), (None, "Runb")]
    assert ("get_artifact_detail", _NID_RUNBOOK_1) in fake.calls


def test_notes_show_ambiguous_prefix_exits_2(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(
        notes_named=_note_list(),
        notes=_note_list(
            _note(name="Runbook", id=_NID_RUNBOOK_1),
            _note(name="Runbook v2", id=_NID_RUNBOOK_2),
        ),
    )
    rc = cli.main(["notes", "show", "Run"])
    assert rc == 2
    assert "more than one note" in capsys.readouterr().err
    assert not any(c[0] == "get_artifact_detail" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_show_truncated_prefix_listing_refuses(tmp_home, patch_api, capsys) -> None:
    """A unique prefix inside a truncated page may not be unique."""
    _login(tmp_home)
    patch_api(
        notes_named=_note_list(),
        notes=_note_list(_note(name="Runbook", id=_NID_RUNBOOK_1), truncated=True),
    )
    rc = cli.main(["notes", "show", "Runb"])
    assert rc == 2
    assert "too many notes" in capsys.readouterr().err
    assert not any(c[0] == "get_artifact_detail" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_show_truncated_resolution_refuses_rather_than_guessing(
    tmp_home, patch_api, capsys
) -> None:
    """A truncated exact-name page means more same-named notes than fit, so
    any pick could be the wrong one: refuse and point at the id instead."""
    _login(tmp_home)
    patch_api(notes=_note_list(_note(name="Packing list"), truncated=True))
    rc = cli.main(["notes", "show", "Packing list"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "too many notes" in err
    assert "id" in err
    assert not any(c[0] == "get_artifact_detail" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_show_ambiguous_name_exits_2_and_lists_candidates(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(
        notes=_note_list(
            _note(name="Runbook", id=_NID_RUNBOOK_1),
            _note(name="Runbook", id=_NID_RUNBOOK_2),
        )
    )
    rc = cli.main(["notes", "show", "Runbook"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "more than one note" in err
    assert _NID_RUNBOOK_1 in err
    assert _NID_RUNBOOK_2 in err
    assert not any(c[0] == "get_artifact_detail" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_show_unknown_name_exits_2(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list())
    rc = cli.main(["notes", "show", "nope"])
    assert rc == 2
    assert "no note named" in capsys.readouterr().err


def test_notes_show_json_includes_etag_and_shared(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(shared=True, etag="xyz789", labels=["trip"]))
    rc = cli.main(["notes", "show", _NID_PACKING, "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["etag"] == "xyz789"
    assert payload["shared"] is True
    assert payload["labels"] == ["trip"]


def test_notes_show_other_kind_is_treated_as_not_a_note(tmp_home, patch_api, capsys) -> None:
    """A UUID that resolves to some other artifact kind (an image, a link)
    answers the same "doesn't exist for you" message a 404 would."""
    _login(tmp_home)
    patch_api(detail=_detail(kind="image"))
    rc = cli.main(["notes", "show", _NID_PACKING])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_show_does_not_forward_room_to_the_detail_call(tmp_home, patch_api, capsys) -> None:
    """``--room`` scopes name resolution only — the detail read itself is
    viewer-scoped server-side and takes no principal."""
    _login(tmp_home)
    patch_api(groups=_group_list(_group()), detail=_detail())
    rc = cli.main(["notes", "show", _NID_PACKING, "--room", "trip"])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    assert ("get_artifact_detail", _NID_PACKING) in calls
    # A bare UUID resolves without even needing the room list.
    assert not any(c[0] == "list_artifacts" for c in calls)


def test_notes_show_404_prints_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(detail=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "show", _NID_PACKING])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_show_503_prints_retry_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(detail=api_client.ApiError(status=503, body="", detail="down"))
    rc = cli.main(["notes", "show", _NID_PACKING])
    assert rc == 1
    assert "membership check unavailable, try again" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# links
#
# The fixtures below are synthetic. The server's ``backlinks`` shape is not
# pinned by the OpenAPI snapshot (the detail route answers an untyped
# ``JSONResponse``), so these cases establish that the CLI handles several
# plausible shapes without discarding data; they are not a claim about what
# the server actually sends.


def _links(*wiki_links, backlinks=None, skipped=(), **over) -> api_client.NoteLinks:
    base = {
        "artifact_id": _NID_PACKING,
        "wiki_links": list(wiki_links),
        "backlinks": list(backlinks or []),
        "skipped_wiki_links": list(skipped),
    }
    base.update(over)
    return api_client.NoteLinks(**base)


def _wiki_link(state="resolved", **over) -> api_client.NoteWikiLink:
    base = {
        "text": "Trip runbook",
        "label": "runbook",
        "state": state,
        "note_id": _NID_RUNBOOK_1 if state == "resolved" else None,
        "principal": "alice" if state == "resolved" else None,
    }
    base.update(over)
    return api_client.NoteWikiLink(**base)


def test_notes_links_by_uuid_prints_each_link_and_its_state(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(links=_links(_wiki_link(), _wiki_link(state="missing")))
    rc = cli.main(["notes", "links", _NID_PACKING])
    assert rc == 0
    out = capsys.readouterr().out
    assert "runbook" in out
    assert _NID_RUNBOOK_1 in out
    assert "resolved" in out
    assert "missing" in out
    # One read: the kind check rides on the link read, not a second /detail fetch.
    assert _FakeNotesApi.instances[-1].calls == [("get_note_links", _NID_PACKING)]


def test_notes_links_by_title_resolves_then_reads_links(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(notes=_note_list(_note()), links=_links(_wiki_link()))
    rc = cli.main(["notes", "links", "Packing list"])
    assert rc == 0
    assert [c[0] for c in _FakeNotesApi.instances[-1].calls] == [
        "list_artifacts",
        "get_note_links",
    ]


def test_notes_links_room_scopes_name_resolution_only(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(groups=_group_list(_group()), links=_links())
    rc = cli.main(["notes", "links", _NID_PACKING, "--room", "trip"])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    # Bare UUID: no room listing, and the detail read takes no principal.
    assert ("get_note_links", _NID_PACKING) in calls
    assert not any(c[0] == "list_artifacts" for c in calls)


def test_notes_links_json_passes_backlinks_through_untouched(tmp_home, patch_api, capsys) -> None:
    """``--json`` is the contract for anything the human view cannot show."""
    backlinks = [
        {"id": _NID_RUNBOOK_2, "name": "Runbook", "principal": "bob", "extra": 1},
        "a bare string the server might send",
    ]
    _login(tmp_home)
    patch_api(links=_links(_wiki_link(), backlinks=backlinks, skipped=[7, "odd"]))
    rc = cli.main(["notes", "links", _NID_PACKING, "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["artifact_id"] == _NID_PACKING
    assert payload["backlinks"] == backlinks
    # The unreadable entries themselves, so the human view's "use --json" hint holds.
    assert payload["skipped_wiki_links"] == [7, "odd"]
    assert payload["wiki_links"][0]["state"] == "resolved"
    assert payload["wiki_links"][0]["note_id"] == _NID_RUNBOOK_1


def test_notes_links_renders_object_and_string_backlinks(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(
        links=_links(_wiki_link(), backlinks=[{"name": "Day plan"}, "loose entry"]),
    )
    rc = cli.main(["notes", "links", _NID_PACKING])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Day plan" in out
    assert "loose entry" in out


def test_notes_links_empty_backlinks_says_none(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(links=_links(backlinks=[]))
    rc = cli.main(["notes", "links", _NID_PACKING])
    assert rc == 0
    out = capsys.readouterr().out
    assert "no outgoing links" in out
    assert "(none)" in out


def test_notes_links_reports_skipped_entries_without_hiding_them(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(links=_links(_wiki_link(), skipped=["odd"]))
    rc = cli.main(["notes", "links", _NID_PACKING])
    assert rc == 0
    assert "1 wiki link(s) not in a shape" in capsys.readouterr().out


def test_notes_links_refuses_a_non_note_uuid_like_show_does(tmp_home, patch_api, capsys) -> None:
    """A UUID for a file or saved link is "doesn't exist for you", not a note
    with no links; ``show`` and ``delete`` already answer it this way, so
    ``links`` must not be the one command that succeeds on a non-note."""
    _login(tmp_home)
    # ``get_note_links`` answers ``None`` for a non-note (see the client tests).
    patch_api(links=None)
    rc = cli.main(["notes", "links", _NID_PACKING])
    assert rc == 2
    captured = capsys.readouterr()
    assert "no such room or note, or you are not a member" in captured.err
    assert "Links from" not in captured.out


def test_notes_links_404_prints_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(links=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "links", _NID_PACKING])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# new


def _create_result(**over) -> api_client.ArtifactCreateResult:
    base = {"id": _NID_PACKING, "name": "Packing list", "etag": "abc123"}
    base.update(over)
    return api_client.ArtifactCreateResult(**base)


def test_notes_new_editor_round_trip_creates_the_note(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(create=_create_result())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "- sunscreen\n")
    rc = cli.main(["notes", "create", "Packing list"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Created 'Packing list'" in captured.err
    assert _NID_PACKING in captured.out
    calls = _FakeNotesApi.instances[-1].calls
    assert calls == [("create_artifact", "Packing list", "- sunscreen\n", None)]


def test_notes_new_aborted_editor_exits_2_without_a_call(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api()
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: None)
    rc = cli.main(["notes", "create", "Packing list"])
    assert rc == 2
    assert not any(c[0] == "create_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_new_empty_body_exits_2_without_a_call(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api()
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "   \n")
    rc = cli.main(["notes", "create", "Packing list"])
    assert rc == 2
    assert "empty" in capsys.readouterr().err
    assert not any(c[0] == "create_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_new_reads_body_from_file(tmp_home, patch_api, tmp_path) -> None:
    _login(tmp_home)
    patch_api(create=_create_result())
    body_path = tmp_path / "body.md"
    body_path.write_text("- passport\n", encoding="utf-8")
    rc = cli.main(["notes", "create", "Packing list", "--file", str(body_path)])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    assert calls == [("create_artifact", "Packing list", "- passport\n", None)]


def test_notes_new_reads_body_from_stdin(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(create=_create_result())
    monkeypatch.setattr(sys, "stdin", io.StringIO("- passport\n"))
    rc = cli.main(["notes", "create", "Packing list", "--file", "-"])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    assert calls == [("create_artifact", "Packing list", "- passport\n", None)]


def test_notes_new_unreadable_file_exits_2_before_any_client_is_built(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api()
    missing = tmp_path / "nope.md"
    rc = cli.main(["notes", "create", "Packing list", "--file", str(missing)])
    assert rc == 2
    assert "couldn't read" in capsys.readouterr().err
    assert _FakeNotesApi.instances == []


def test_notes_new_resolves_room_by_name(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(groups=_group_list(_group()), create=_create_result())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "body\n")
    rc = cli.main(["notes", "create", "Packing list", "--room", "trip"])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    assert ("create_artifact", "Packing list", "body\n", _GID_TRIP) in calls


def test_notes_new_404_prints_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(groups=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "create", "Packing list", "--room", "trip"])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_new_503_prints_retry_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(groups=api_client.ApiError(status=503, body="", detail="down"))
    rc = cli.main(["notes", "create", "Packing list", "--room", "trip"])
    assert rc == 1
    assert "membership check unavailable, try again" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# edit


def test_notes_edit_unchanged_text_sends_nothing(tmp_home, patch_api, capsys, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="same\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "same\n")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 0
    assert "Nothing to change." in capsys.readouterr().err
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_editor_trailing_newline_tolerance_sends_nothing(
    tmp_home, patch_api, monkeypatch
) -> None:
    """Vi appends a trailing newline on save — that alone must not count
    as a change (``_texts_match``)."""
    _login(tmp_home)
    patch_api(detail=_detail(body="same"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "same\n")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 0
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_changed_body_sends_it_with_the_fetched_etag(
    tmp_home, patch_api, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n", etag="abc123"), edit=_detail(body="new\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "new\n")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [("edit_artifact", _NID_PACKING, None, "new\n", None, "abc123")]


def test_notes_edit_rename_only_sends_name_with_no_body(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(
        detail=_detail(name="Packing list", body="same\n", etag="abc123"),
        edit=_detail(name="Renamed"),
    )
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "same\n")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--name", "Renamed"])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [("edit_artifact", _NID_PACKING, "Renamed", None, None, "abc123")]


def test_notes_edit_rename_to_same_name_and_unchanged_body_is_a_noop(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="same\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "same\n")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--name", "Packing list"])
    assert rc == 0
    assert "Nothing to change." in capsys.readouterr().err
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_empty_body_exits_2_without_a_call(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "   \n")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 2
    assert "empty" in capsys.readouterr().err
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_aborted_editor_exits_2(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: None)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 2
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_file_uses_the_freshly_fetched_etag(tmp_home, patch_api, tmp_path) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n", etag="fresh1"), edit=_detail(body="new\n"))
    body_path = tmp_path / "body.md"
    body_path.write_text("new\n", encoding="utf-8")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body_path)])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [("edit_artifact", _NID_PACKING, None, "new\n", None, "fresh1")]


def test_notes_edit_stdin_body(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n"), edit=_detail(body="new\n"))
    monkeypatch.setattr(sys, "stdin", io.StringIO("new\n"))
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", "-"])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls[0][3] == "new\n"


def test_notes_edit_if_match_overrides_the_fetched_etag(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n", etag="fresh1"), edit=_detail(body="new\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "new\n")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--if-match", "pinned"])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [("edit_artifact", _NID_PACKING, None, "new\n", None, "pinned")]


def test_notes_edit_force_sends_no_precondition(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="old\n", etag="fresh1"), edit=_detail(body="new\n"))
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "new\n")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--force"])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [("edit_artifact", _NID_PACKING, None, "new\n", None, None)]


def test_notes_edit_if_match_and_force_are_mutually_exclusive() -> None:
    parser, _ = cli._build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["notes", "edit", _NID_PACKING, "--if-match", "x", "--force"])


def test_notes_edit_conflict_off_tty_exits_1_with_saved_path(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    conflict = api_client.ArtifactConflictError(
        412,
        "",
        detail="conflict",
        current_body="server text\n",
        current_etag="newetag1",
        current_updated_at="2026-09-27T00:00:00+00:00",
    )
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=conflict)
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    err = capsys.readouterr().err
    assert "your text is saved at" in err
    saved = tmp_path / "packing-list.newetag1.mine.md"
    assert saved.exists()
    assert saved.read_text(encoding="utf-8") == "mine text\n"
    assert "-server text" in err or "server text" in err


def test_notes_edit_conflict_on_tty_overwrite_retries_with_new_etag(
    tmp_home, patch_api, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    conflict = api_client.ArtifactConflictError(
        412,
        "",
        detail="conflict",
        current_body="server text\n",
        current_etag="newetag1",
        current_updated_at="2026-09-27T00:00:00+00:00",
    )
    patch_api(
        detail=_detail(name="Packing list", body="old\n", etag="stale1"),
        edit=[conflict, _detail(body="mine text\n")],
    )
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "o")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert len(calls) == 2
    assert calls[0][5] == "stale1"
    assert calls[1][5] == "newetag1"
    assert calls[1][3] == "mine text\n"


def test_notes_edit_conflict_on_tty_reopen_seeds_the_editor_with_users_text(
    tmp_home, patch_api, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    conflict = api_client.ArtifactConflictError(
        412,
        "",
        detail="conflict",
        current_body="server text\n",
        current_etag="newetag1",
        current_updated_at="2026-09-27T00:00:00+00:00",
    )
    patch_api(
        detail=_detail(name="Packing list", body="old\n", etag="stale1"),
        edit=[conflict, _detail(body="mine text v2\n")],
    )
    editor_calls: list[str] = []

    def fake_editor(initial):
        editor_calls.append(initial)
        return "mine text\n" if len(editor_calls) == 1 else "mine text v2\n"

    monkeypatch.setattr(cli, "_open_in_editor", fake_editor)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "r")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 0
    assert editor_calls == ["old\n", "mine text\n"]
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert len(calls) == 2
    assert calls[1][3] == "mine text v2\n"
    assert calls[1][5] == "newetag1"


def test_notes_edit_conflict_on_tty_quit_exits_1(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    conflict = api_client.ArtifactConflictError(
        412,
        "",
        detail="conflict",
        current_body="server text\n",
        current_etag="newetag1",
        current_updated_at="2026-09-27T00:00:00+00:00",
    )
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=conflict)
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "q")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    assert "Aborted." in capsys.readouterr().err
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert len(calls) == 1


def _conflict(body="server text\n", etag="newetag1") -> api_client.ArtifactConflictError:
    return api_client.ArtifactConflictError(
        412,
        "",
        detail="conflict",
        current_body=body,
        current_etag=etag,
        current_updated_at="2026-09-27T00:00:00+00:00",
    )


def test_notes_edit_file_trailing_newline_is_a_real_change(tmp_home, patch_api, tmp_path) -> None:
    """``--file`` is byte-exact: the editor's one-newline tolerance must not
    swallow a scripted change that only appends a newline."""
    _login(tmp_home)
    patch_api(detail=_detail(body="same", etag="fresh1"), edit=_detail(body="same\n"))
    body_path = tmp_path / "body.md"
    body_path.write_text("same\n", encoding="utf-8")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body_path)])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [("edit_artifact", _NID_PACKING, None, "same\n", None, "fresh1")]


def test_notes_edit_file_identical_body_sends_nothing(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="same\n"))
    body_path = tmp_path / "body.md"
    body_path.write_text("same\n", encoding="utf-8")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body_path)])
    assert rc == 0
    assert "Nothing to change." in capsys.readouterr().err
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_invalid_utf8_file_exits_2_before_any_client_is_built(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail())
    body_path = tmp_path / "body.md"
    body_path.write_bytes(b"\xff\xfe not utf-8")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body_path)])
    assert rc == 2
    assert "couldn't read" in capsys.readouterr().err
    assert _FakeNotesApi.instances == []


def test_notes_new_invalid_utf8_stdin_exits_2_before_any_client_is_built(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(create=_create_result())
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"\xff"), encoding="utf-8"))
    rc = cli.main(["notes", "create", "Trip plan", "--file", "-"])
    assert rc == 2
    assert "couldn't read stdin" in capsys.readouterr().err
    assert _FakeNotesApi.instances == []


def test_notes_edit_rename_only_conflict_overwrite_never_sends_the_body(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """A rename-only edit that loses a race to someone's body edit must
    resend the rename alone — the old body would clobber theirs."""
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    patch_api(
        detail=_detail(name="Packing list", body="same\n", etag="stale1"),
        edit=[_conflict(body="their new text\n"), _detail(name="Renamed")],
    )
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "same\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    prompts: list[str] = []
    monkeypatch.setattr(cli, "_prompt", lambda prompt: prompts.append(prompt) or "o")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--name", "Renamed"])
    assert rc == 0
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert calls == [
        ("edit_artifact", _NID_PACKING, "Renamed", None, None, "stale1"),
        ("edit_artifact", _NID_PACKING, "Renamed", None, None, "newetag1"),
    ]
    assert "re-open" not in prompts[0]
    # No text of the user's to save or diff.
    assert list(tmp_path.glob("*.mine*.md")) == []
    assert "their new text" not in capsys.readouterr().err


def test_notes_edit_rename_only_conflict_off_tty_exits_1(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    patch_api(detail=_detail(body="same\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "same\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING, "--name", "Renamed"])
    assert rc == 1
    assert "that note has changed" in capsys.readouterr().err
    assert list(tmp_path.glob("*.mine*.md")) == []


def test_notes_edit_conflict_never_overwrites_an_earlier_saved_copy(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """Two attempts against the same server version save to two files."""
    monkeypatch.chdir(tmp_path)
    earlier = tmp_path / "packing-list.newetag1.mine.md"
    earlier.write_text("earlier attempt\n", encoding="utf-8")
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    assert earlier.read_text(encoding="utf-8") == "earlier attempt\n"
    second = tmp_path / "packing-list.newetag1.mine.1.md"
    assert second.read_text(encoding="utf-8") == "mine text\n"
    assert "packing-list.newetag1.mine.1.md" in capsys.readouterr().err


def test_notes_edit_conflict_copy_falls_back_to_the_temp_dir(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """An unwritable working directory must not lose the user's text."""
    import os

    cwd = tmp_path / "readonly"
    cwd.mkdir()
    fallback = tmp_path / "tmpdir"
    fallback.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(note_edit, "conflict_fallback_dir", lambda: str(fallback))
    real_open = os.open

    def refuse_cwd(path, flags, mode=0o777, **kwargs):
        if os.path.dirname(os.fspath(path)) == "":
            raise PermissionError("read-only")
        return real_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(os, "open", refuse_cwd)
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    saved = fallback / "packing-list.newetag1.mine.md"
    assert saved.read_text(encoding="utf-8") == "mine text\n"
    assert str(saved) in capsys.readouterr().err


def test_notes_edit_conflict_copy_write_failure_falls_back_and_keeps_the_flow(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """Opened but not writable (disk full): the partial file goes, the temp
    dir gets the copy, and the diff and prompt still run."""
    import os

    cwd = tmp_path / "full"
    cwd.mkdir()
    fallback = tmp_path / "tmpdir"
    fallback.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(note_edit, "conflict_fallback_dir", lambda: str(fallback))
    real_fdopen = os.fdopen
    cwd_fds: set[int] = set()
    real_open = os.open

    def tracking_open(path, flags, mode=0o777, **kwargs):
        fd = real_open(path, flags, mode, **kwargs)
        if os.path.dirname(os.fspath(path)) == "":
            cwd_fds.add(fd)
        return fd

    class _FullDisk:
        def __init__(self, fd):
            self._handle = real_fdopen(fd, "w", encoding="utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            self._handle.close()

        def write(self, text):
            raise OSError(28, "No space left on device")

    def fdopen(fd, *args, **kwargs):
        if fd in cwd_fds:
            cwd_fds.discard(fd)  # the number is reused by the next open
            return _FullDisk(fd)
        return real_fdopen(fd, *args, **kwargs)

    monkeypatch.setattr(os, "open", tracking_open)
    monkeypatch.setattr(os, "fdopen", fdopen)
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "q")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    assert list(cwd.iterdir()) == []
    saved = fallback / "packing-list.newetag1.mine.md"
    assert saved.read_text(encoding="utf-8") == "mine text\n"
    err = capsys.readouterr().err
    assert "+mine text" in err
    assert "Aborted." in err


def _refuse_every_conflict_copy(monkeypatch, tmp_path) -> None:
    """Neither the working directory nor the temp dir accepts the ``.mine`` copy."""
    import os

    fallback = tmp_path / "tmpdir"
    fallback.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(note_edit, "conflict_fallback_dir", lambda: str(fallback))
    real_open = os.open

    def refuse_copies(path, flags, mode=0o777, **kwargs):
        if ".mine" in os.fspath(path):
            raise PermissionError("read-only")
        return real_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(os, "open", refuse_copies)


def test_notes_edit_json_conflict_with_no_writable_copy_is_one_j8_line(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """J8: the save failure folds into the single ``conflict`` line — no text line before it."""
    monkeypatch.delenv("PEPPER_JSON", raising=False)
    body_path = tmp_path / "body.md"
    body_path.write_text("mine text\n", encoding="utf-8")
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    _refuse_every_conflict_copy(monkeypatch, tmp_path)
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body_path), "--json"])
    assert rc == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = [ln for ln in captured.err.splitlines() if ln.strip()]
    assert len(lines) == 1
    error = json.loads(lines[0])["error"]
    assert error["code"] == "conflict"
    assert error["status"] == 412
    assert "couldn't save your text to a file" in error["message"]


def test_notes_edit_conflict_with_no_writable_copy_still_says_why_in_text(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """The human path keeps its own ``couldn't save`` line and the diff."""
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    _refuse_every_conflict_copy(monkeypatch, tmp_path)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    err = capsys.readouterr().err
    assert "couldn't save your text to a file" in err
    assert "+mine text" in err
    assert "your text is in the diff above" in err


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX mode bits; the Windows model is tested below (#45)"
)
def test_notes_edit_conflict_copy_is_owner_only_whatever_the_umask(
    tmp_home, patch_api, monkeypatch, tmp_path
) -> None:
    """The copy can land in the shared temp dir; a note is private text."""
    import os

    monkeypatch.chdir(tmp_path)
    old_umask = os.umask(0o022)
    try:
        _login(tmp_home)
        patch_api(
            detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict()
        )
        monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
        monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
        rc = cli.main(["notes", "edit", _NID_PACKING])
    finally:
        os.umask(old_umask)
    assert rc == 1
    saved = tmp_path / "packing-list.newetag1.mine.md"
    assert saved.stat().st_mode & 0o777 == 0o600


def test_conflict_fallback_dir_is_the_temp_dir_on_posix(monkeypatch) -> None:
    import tempfile

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: "/shared/tmp")
    assert note_edit.conflict_fallback_dir() == "/shared/tmp"


def test_conflict_fallback_dir_on_windows_is_per_user_not_temp(monkeypatch, tmp_path) -> None:
    """Windows ignores mode bits, so the folder is the protection: never %TEMP%."""
    import tempfile

    local = tmp_path / "Local"
    shared = tmp_path / "SharedTemp"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(shared))
    assert note_edit.conflict_fallback_dir() == str(local / "pepper")
    assert (local / "pepper").is_dir()
    assert not shared.exists()


def test_conflict_fallback_dir_on_windows_without_localappdata_uses_the_profile(
    monkeypatch, tmp_home
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert note_edit.conflict_fallback_dir() == str(tmp_home / "AppData" / "Local" / "pepper")


def test_conflict_fallback_dir_on_windows_ignores_a_relative_localappdata(
    monkeypatch, tmp_home
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", "relative\\dir")
    assert note_edit.conflict_fallback_dir() == str(tmp_home / "AppData" / "Local" / "pepper")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only: real %LOCALAPPDATA% fallback")
def test_notes_edit_conflict_copy_on_windows_lands_in_cwd_or_the_per_user_folder(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """No ACL is set; the protection is where the copy lands (#45)."""
    import os

    local = tmp_path / "Local"
    cwd = tmp_path / "work"
    cwd.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.chdir(cwd)
    real_open = os.open

    def refuse_cwd(path, flags, mode=0o777, **kwargs):
        if os.path.dirname(os.fspath(path)) == "":
            raise PermissionError("read-only")
        return real_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(os, "open", refuse_cwd)
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    saved = local / "pepper" / "packing-list.newetag1.mine.md"
    assert saved.read_text(encoding="utf-8") == "mine text\n"
    assert not saved.is_symlink()
    assert list(cwd.iterdir()) == []
    assert str(saved) in capsys.readouterr().err


def test_notes_edit_conflict_copy_never_writes_through_a_planted_symlink(
    tmp_home, patch_api, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "victim.txt"
    target.write_text("untouched\n", encoding="utf-8")
    (tmp_path / "packing-list.newetag1.mine.md").symlink_to(target)
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    assert target.read_text(encoding="utf-8") == "untouched\n"
    second = tmp_path / "packing-list.newetag1.mine.1.md"
    assert second.read_text(encoding="utf-8") == "mine text\n"


def test_notes_edit_conflict_reopen_to_blank_exits_2_without_a_retry(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    patch_api(
        detail=_detail(name="Packing list", body="old\n", etag="stale1"),
        edit=[_conflict(), _detail(body="unreachable\n")],
    )
    editor_outputs = iter(["mine text\n", "  \n"])
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: next(editor_outputs))
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "r")
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 2
    assert "empty" in capsys.readouterr().err
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact"]
    assert len(calls) == 1


def test_notes_edit_404_prints_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "edit", "nope"])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_edit_503_prints_retry_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ApiError(status=503, body="", detail="down"))
    rc = cli.main(["notes", "edit", "nope"])
    assert rc == 1
    assert "membership check unavailable, try again" in capsys.readouterr().err


def test_notes_edit_other_kind_is_treated_as_not_a_note(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(kind="image"))
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# delete


def test_notes_delete_confirms_before_deleting(tmp_home, patch_api, capsys, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list"), delete="Packing list")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "y")
    rc = cli.main(["notes", "delete", _NID_PACKING])
    assert rc == 0
    assert "Deleted 'Packing list'" in capsys.readouterr().err
    assert any(c[0] == "delete_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_delete_declining_the_prompt_aborts_without_deleting(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list"))
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "n")
    rc = cli.main(["notes", "delete", _NID_PACKING])
    assert rc == 0
    assert "Aborted." in capsys.readouterr().err
    assert not any(c[0] == "delete_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_delete_off_a_terminal_without_yes_is_exit_2(
    tmp_home, patch_api, capsys, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list"), delete="Packing list")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "delete", _NID_PACKING])
    assert rc == 2
    assert "--yes" in capsys.readouterr().err
    assert not any(c[0] == "delete_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_old_spellings_are_rejected(tmp_home, capsys) -> None:
    for argv in (["notes", "new", "x"], ["notes", "rm", "x"]):
        with pytest.raises(SystemExit) as ei:
            cli.main(argv)
        assert ei.value.code == 2


def test_notes_delete_yes_skips_the_prompt(tmp_home, patch_api, monkeypatch) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list"), delete="Packing list")

    def fail_prompt(prompt):
        raise AssertionError("should not prompt with --yes")

    monkeypatch.setattr(cli, "_prompt", fail_prompt)
    rc = cli.main(["notes", "delete", _NID_PACKING, "--yes"])
    assert rc == 0
    assert any(c[0] == "delete_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_delete_404_prints_the_uniform_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "delete", "nope", "--yes"])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_delete_503_prints_retry_message(tmp_home, patch_api, capsys) -> None:
    _login(tmp_home)
    patch_api(notes=api_client.ApiError(status=503, body="", detail="down"))
    rc = cli.main(["notes", "delete", "nope", "--yes"])
    assert rc == 1
    assert "membership check unavailable, try again" in capsys.readouterr().err


def test_notes_delete_other_kind_is_refused_without_deleting(tmp_home, patch_api, capsys) -> None:
    """The delete action deletes any artifact kind; a raw UUID of an image
    must not reach it through ``pepper notes rm``."""
    _login(tmp_home)
    patch_api(detail=_detail(kind="image"), delete="photo.png")
    rc = cli.main(["notes", "delete", _NID_PACKING, "--yes"])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err
    assert not any(c[0] == "delete_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_delete_prompt_names_the_note_not_the_raw_argument(
    tmp_home, patch_api, monkeypatch
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list"), delete="Packing list")
    prompts: list[str] = []
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: prompts.append(prompt) or "y")
    rc = cli.main(["notes", "delete", _NID_PACKING])
    assert rc == 0
    assert "'Packing list'" in prompts[0]
    assert _NID_PACKING not in prompts[0]


def test_notes_delete_422_from_the_action_is_the_uniform_missing_note(
    tmp_home, patch_api, capsys
) -> None:
    """Deleted between the read and the delete, or a ``--room`` that doesn't
    own the UUID: the action's 422 "isn't in your collection"."""
    _login(tmp_home)
    patch_api(
        detail=_detail(),
        delete=api_client.ApiError(status=422, body="", detail="not in your collection"),
    )
    rc = cli.main(["notes", "delete", _NID_PACKING, "--yes"])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err


def test_notes_delete_404_on_the_detail_read_is_the_uniform_missing_note(
    tmp_home, patch_api, capsys
) -> None:
    _login(tmp_home)
    patch_api(detail=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "delete", _NID_PACKING, "--yes"])
    assert rc == 2
    assert "no such room or note, or you are not a member" in capsys.readouterr().err
    assert not any(c[0] == "delete_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_delete_other_api_errors_keep_the_generic_handling(tmp_home, patch_api) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(), delete=api_client.ApiError(status=500, body="", detail="boom"))
    rc = cli.main(["notes", "delete", _NID_PACKING, "--yes"])
    assert rc == 1


def test_notes_edit_conflict_dir_env_redirects_and_creates_the_copy(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    target = tmp_path / "scratch" / "nested"
    monkeypatch.setenv("PEPPER_CONFLICT_DIR", str(target))
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    rc = cli.main(["notes", "edit", _NID_PACKING])
    assert rc == 1
    saved = target / "packing-list.newetag1.mine.md"
    assert saved.read_text(encoding="utf-8") == "mine text\n"
    assert list(cwd.iterdir()) == []
    assert str(saved) in capsys.readouterr().err


def test_notes_edit_conflict_dir_env_relative_is_reported_absolute_in_json(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    monkeypatch.delenv("PEPPER_JSON", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PEPPER_CONFLICT_DIR", "rel-dir")
    body_path = tmp_path / "body.md"
    body_path.write_text("mine text\n", encoding="utf-8")
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body_path), "--json"])
    assert rc == 1
    error = json.loads(capsys.readouterr().err.strip().splitlines()[-1])["error"]
    saved = (tmp_path / "rel-dir" / "packing-list.newetag1.mine.md").resolve()
    assert saved.exists()
    assert str(tmp_path / "rel-dir" / "packing-list.newetag1.mine.md") in error["message"]


def test_notes_edit_conflict_dir_env_blank_keeps_the_cwd(
    tmp_home, patch_api, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PEPPER_CONFLICT_DIR", "  ")
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    assert cli.main(["notes", "edit", _NID_PACKING]) == 1
    assert (tmp_path / "packing-list.newetag1.mine.md").exists()


def test_notes_edit_conflict_dir_env_uncreatable_falls_back_to_the_temp_dir(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    fallback = tmp_path / "tmpdir"
    fallback.mkdir()
    monkeypatch.setenv("PEPPER_CONFLICT_DIR", str(blocker / "sub"))
    monkeypatch.setattr(note_edit, "conflict_fallback_dir", lambda: str(fallback))
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    assert cli.main(["notes", "edit", _NID_PACKING]) == 1
    saved = fallback / "packing-list.newetag1.mine.md"
    assert saved.read_text(encoding="utf-8") == "mine text\n"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="POSIX-only: Windows expands ~user to a guessed sibling profile dir instead of raising",
)
def test_notes_edit_conflict_dir_env_unknown_user_falls_back_to_the_temp_dir(
    tmp_home, patch_api, monkeypatch, tmp_path
) -> None:
    fallback = tmp_path / "tmpdir"
    fallback.mkdir()
    monkeypatch.setenv("PEPPER_CONFLICT_DIR", "~pepper-no-such-user-xyzzy/copies")
    monkeypatch.setattr(note_edit, "conflict_fallback_dir", lambda: str(fallback))
    _login(tmp_home)
    patch_api(detail=_detail(name="Packing list", body="old\n", etag="stale1"), edit=_conflict())
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: "mine text\n")
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    assert cli.main(["notes", "edit", _NID_PACKING]) == 1
    saved = fallback / "packing-list.newetag1.mine.md"
    assert saved.read_text(encoding="utf-8") == "mine text\n"


# ---------------------------------------------------------------------------
# warnings about pictures readers won't see (#318)

_PIC_IN_ROOM = "11111111-1111-1111-1111-111111111111"
_PIC_MINE = "22222222-2222-2222-2222-222222222222"


def _image_details(picture_id: str) -> api_client.ImageDetails:
    return api_client.ImageDetails(
        id=picture_id, alt_text="", title="", caption="", long_description=""
    )


def test_notes_create_room_note_warns_about_a_picture_saved_elsewhere(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(
        groups=_group_list(_group()),
        create=_create_result(),
        pictures={_PIC_IN_ROOM: _image_details(_PIC_IN_ROOM)},
    )
    body = tmp_path / "note.md"
    body.write_text(f"![a](/artifacts/{_PIC_IN_ROOM}/raw)\n\n![b](/artifacts/{_PIC_MINE}/raw)\n")
    rc = cli.main(
        ["notes", "create", "Packing list", "--room", "Trip planning", "--file", str(body)]
    )
    assert rc == 0
    err = capsys.readouterr().err
    assert f"picture {_PIC_MINE} isn't saved in Trip planning" in err
    assert _PIC_IN_ROOM not in err
    checks = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "get_image_details"]
    assert checks == [
        ("get_image_details", _PIC_IN_ROOM, _GID_TRIP),
        ("get_image_details", _PIC_MINE, _GID_TRIP),
    ]


def test_notes_create_json_lists_warnings_and_still_saves(tmp_home, patch_api, capsys, tmp_path):
    _login(tmp_home)
    patch_api(groups=_group_list(_group()), create=_create_result())
    body = tmp_path / "note.md"
    body.write_text(f"![[chart.svg]]\n\n![](/artifacts/{_PIC_MINE}/raw)\n")
    rc = cli.main(
        [
            "notes",
            "create",
            "Packing list",
            "--room",
            "Trip planning",
            "--file",
            str(body),
            "--json",
        ]
    )
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["id"] == _NID_PACKING
    assert [w["kind"] for w in doc["warnings"]] == ["obsidian_embed", "not_in_room"]
    assert doc["warnings"][0]["reference"] == "![[chart.svg]]"
    assert doc["warnings"][1]["reference"] == f"/artifacts/{_PIC_MINE}/raw"


def test_notes_create_json_has_an_empty_warnings_list_when_all_is_well(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(create=_create_result())
    body = tmp_path / "note.md"
    body.write_text("- sunscreen\n")
    rc = cli.main(["notes", "create", "Packing list", "--file", str(body), "--json"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["warnings"] == []


def test_notes_create_personal_note_does_not_check_pictures(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    """A note in your own notes is read only by you, so where its pictures are
    saved isn't checked; the text checks still run."""
    _login(tmp_home)
    patch_api(create=_create_result())
    body = tmp_path / "note.md"
    body.write_text(f"![](/artifacts/{_PIC_MINE}/raw)\n![](attachments/chart.png)\n")
    rc = cli.main(["notes", "create", "Packing list", "--file", str(body)])
    assert rc == 0
    err = capsys.readouterr().err
    assert "warning:" in err
    assert "points at a file on your computer" in err
    assert not any(c[0] == "get_image_details" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_create_unanswered_picture_check_is_a_warning_not_a_failure(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(
        groups=_group_list(_group()),
        create=_create_result(),
        pictures={_PIC_MINE: api_client.ApiError(status=503, body="", detail="unavailable")},
    )
    body = tmp_path / "note.md"
    body.write_text(f"![](/artifacts/{_PIC_MINE}/raw)\n")
    rc = cli.main(
        ["notes", "create", "Packing list", "--room", "Trip planning", "--file", str(body)]
    )
    assert rc == 0
    assert f"couldn't check whether picture {_PIC_MINE}" in capsys.readouterr().err


def test_notes_edit_warns_after_saving(tmp_home, patch_api, capsys, tmp_path) -> None:
    _login(tmp_home)
    patch_api(
        groups=_group_list(_group()),
        notes=_note_list(_note()),
        detail=_detail(body="old\n", shared=True),
        edit=_detail(body="![[chart.svg|300]]\n", shared=True),
    )
    body = tmp_path / "note.md"
    body.write_text("![[chart.svg|300]]\n")
    rc = cli.main(
        ["notes", "edit", _NID_PACKING, "--room", "Trip planning", "--file", str(body), "--json"]
    )
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["shared"] is True
    assert [w["kind"] for w in doc["warnings"]] == ["obsidian_embed"]
    assert any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


# ---------------------------------------------------------------------------
# notes image (#319)

_PIC = "33333333-3333-3333-3333-333333333333"


class _FakePictureApi(_FakeNotesApi):
    def put_image_details(self, artifact_id, *, principal=None, **values):
        self.calls.append(("put_image_details", artifact_id, principal, values))
        return self._result("put")

    def suggest_image_details(self, artifact_id, *, principal=None, replace_all=False):
        self.calls.append(("suggest_image_details", artifact_id, principal, replace_all))
        return self._result("suggest")


@pytest.fixture
def patch_picture_api(monkeypatch):
    _FakeNotesApi.instances.clear()

    def install(**canned):
        monkeypatch.setattr(
            api_client, "ApiClient", lambda **kwargs: _FakePictureApi(**canned, **kwargs)
        )

    return install


def test_notes_image_show_prints_each_detail(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    details = api_client.ImageDetails(
        id=_PIC,
        alt_text="A bar chart",
        title="",
        caption="Revenue by month",
        long_description="",
        sources={"alt_text": "user", "caption": "model"},
    )
    patch_picture_api(groups=_group_list(_group()), pictures={_PIC: details})
    rc = cli.main(["notes", "image", f"![x](/artifacts/{_PIC.upper()}/raw)", "--room", "trip"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Alt text: A bar chart" in out
    assert "Title: (not set)" in out
    assert "Caption (suggested by Pepper): Revenue by month" in out
    assert ("get_image_details", _PIC, _GID_TRIP) in _FakeNotesApi.instances[-1].calls


def test_notes_image_show_404_points_at_room(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    patch_picture_api()
    rc = cli.main(["notes", "image", _PIC])
    assert rc == 2
    assert "pass --room" in capsys.readouterr().err


def test_notes_image_rejects_a_value_with_no_id(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    patch_picture_api()
    rc = cli.main(["notes", "image", "chart.png"])
    assert rc == 2
    assert not _FakeNotesApi.instances
    assert "PICTURE must be" in capsys.readouterr().err


def test_notes_image_set_sends_only_given_fields_and_empty_clears(
    tmp_home, patch_picture_api, capsys
) -> None:
    _login(tmp_home)
    patch_picture_api(
        put=api_client.ImageDetails(
            id=_PIC, alt_text="Chart", title="", caption="", long_description=""
        )
    )
    rc = cli.main(["notes", "image-set", _PIC, "--alt", "Chart", "--caption", "", "--json"])
    assert rc == 0
    call = next(c for c in _FakeNotesApi.instances[-1].calls if c[0] == "put_image_details")
    assert call[3] == {
        "alt_text": "Chart",
        "title": None,
        "caption": "",
        "long_description": None,
    }
    assert json.loads(capsys.readouterr().out)["alt_text"] == "Chart"


def test_notes_image_set_needs_a_field(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    patch_picture_api()
    rc = cli.main(["notes", "image-set", _PIC])
    assert rc == 2
    assert "at least one of --alt" in capsys.readouterr().err


def test_notes_image_suggest_started(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    patch_picture_api(
        groups=_group_list(_group()),
        suggest=api_client.ImageSuggestion(id=_PIC, started=True, run=3),
    )
    rc = cli.main(["notes", "image-suggest", _PIC, "--room", "trip", "--all"])
    assert rc == 0
    assert ("suggest_image_details", _PIC, _GID_TRIP, True) in _FakeNotesApi.instances[-1].calls
    assert f"pepper notes image {_PIC} --room trip" in capsys.readouterr().err


def test_notes_image_suggest_nothing_new(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    patch_picture_api(suggest=api_client.ImageSuggestion(id=_PIC, started=False))
    rc = cli.main(["notes", "image-suggest", _PIC])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Nothing new to suggest" in captured.err
    assert f"pepper notes image {_PIC}" in captured.out


def test_notes_image_suggest_404_mentions_availability(tmp_home, patch_picture_api, capsys) -> None:
    _login(tmp_home)
    patch_picture_api(suggest=api_client.ApiError(status=404, body="", detail="not found"))
    rc = cli.main(["notes", "image-suggest", _PIC])
    assert rc == 2
    assert "aren't available for your account" in capsys.readouterr().err


def test_notes_create_malformed_picture_check_is_a_warning_not_a_crash(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(
        groups=_group_list(_group()),
        create=_create_result(),
        pictures={_PIC_MINE: ValueError("Expecting value")},
    )
    body = tmp_path / "note.md"
    body.write_text(f"![](/artifacts/{_PIC_MINE}/raw)\n")
    rc = cli.main(
        ["notes", "create", "Packing list", "--room", "Trip planning", "--file", str(body)]
    )
    assert rc == 0
    err = capsys.readouterr().err
    assert "Created 'Packing list'" in err
    assert f"couldn't check whether picture {_PIC_MINE}" in err


def test_notes_edit_json_with_nothing_to_change_still_lists_warnings(
    tmp_home, patch_api, capsys, tmp_path
) -> None:
    _login(tmp_home)
    patch_api(detail=_detail(body="![[chart.svg]]\n"))
    body = tmp_path / "note.md"
    body.write_text("![[chart.svg]]\n")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", str(body), "--json"])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert [w["kind"] for w in doc["warnings"]] == ["obsidian_embed"]
    assert not any(c[0] == "edit_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_edit_rename_after_a_lost_race_warns_about_the_saved_text(
    tmp_home, patch_api, capsys, monkeypatch, tmp_path
) -> None:
    """The warnings scan the body the server saved, not the copy read before the race."""
    monkeypatch.chdir(tmp_path)
    _login(tmp_home)
    patch_api(
        detail=_detail(name="Packing list", body="![[old.png]]\n", etag="stale1"),
        edit=[
            _conflict(body="![[theirs.png]]\n"),
            _detail(name="Renamed", body="![[theirs.png]]\n"),
        ],
    )
    monkeypatch.setattr(cli, "_open_in_editor", lambda initial: initial)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "_prompt", lambda prompt: "o")
    rc = cli.main(["notes", "edit", _NID_PACKING, "--name", "Renamed"])
    assert rc == 0
    err = capsys.readouterr().err
    assert "![[theirs.png]]" in err
    assert "![[old.png]]" not in err


_OTHER_PIC = "11111111-2222-4333-8444-555555555555"


@pytest.mark.parametrize(
    "value",
    [
        f"![Compare /artifacts/{_OTHER_PIC}/raw](/artifacts/{_PIC}/raw)",
        f'![chart](/artifacts/{_PIC}/raw "Title")',
        f"https://pepper.example/artifacts/{_PIC}/raw",
        f"/artifacts/{_PIC}/raw",
        f"<{_PIC}>",
    ],
)
def test_notes_image_takes_the_id_from_the_link_only(
    tmp_home, patch_picture_api, capsys, value
) -> None:
    _login(tmp_home)
    patch_picture_api(pictures={})
    cli.main(["notes", "image", value])
    calls = [c for c in _FakeNotesApi.instances[-1].calls if c[0] == "get_image_details"]
    assert calls == [("get_image_details", _PIC, None)]


@pytest.mark.parametrize("value", [f"{_PIC}-extra", f"/artifacts/{_PIC}/raw/more", f"x {_PIC}"])
def test_notes_image_rejects_an_id_with_more_around_it(
    tmp_home, patch_picture_api, capsys, value
) -> None:
    _login(tmp_home)
    patch_picture_api()
    rc = cli.main(["notes", "image", value])
    assert rc == 2
    assert not _FakeNotesApi.instances


# ---------------------------------------------------------------------------
# --image


def test_notes_create_image_uploads_to_the_room_and_rewrites_the_embed(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chart.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("Intro\n\n![[chart.svg|Revenue]]\n", encoding="utf-8")
    patch_api(groups=_group_list(_group()), create=_create_result())
    argv = ["notes", "create", "Post", "--room", "trip", "--file", "draft.md"]
    rc = cli.main([*argv, "--image", "chart.svg", "--json"])
    assert rc == 0
    calls = _FakeNotesApi.instances[-1].calls
    assert ("upload_artifact", "chart.svg", "image/svg+xml", _GID_TRIP) in calls
    create = next(c for c in calls if c[0] == "create_artifact")
    assert create[2] == "Intro\n\n![Revenue](/artifacts/img-chart.svg/raw)\n"
    payload = json.loads(capsys.readouterr().out)
    assert payload["images"] == [
        {
            "file": "chart.svg",
            "id": "img-chart.svg",
            "markdown": "![](/artifacts/img-chart.svg/raw)",
        }
    ]


def test_notes_create_image_never_named_is_appended(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pic.png").write_bytes(b"\x89PNG")
    (tmp_path / "draft.md").write_text("Just text\n", encoding="utf-8")
    patch_api(create=_create_result())
    rc = cli.main(["notes", "create", "Post", "--file", "draft.md", "--image", "pic.png"])
    assert rc == 0
    create = next(c for c in _FakeNotesApi.instances[-1].calls if c[0] == "create_artifact")
    assert create[2] == "Just text\n\n![](/artifacts/img-pic.png/raw)\n"
    assert "added at the end" in capsys.readouterr().err


def test_notes_image_refuses_a_non_picture_before_any_call(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.pdf").write_bytes(b"%PDF")
    (tmp_path / "draft.md").write_text("x\n", encoding="utf-8")
    patch_api(create=_create_result())
    rc = cli.main(["notes", "create", "Post", "--file", "draft.md", "--image", "a.pdf"])
    assert rc == 2
    assert not _FakeNotesApi.instances
    assert "isn't a picture" in capsys.readouterr().err


def test_notes_edit_image_rewrites_before_sending(
    tmp_home, patch_api, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chart.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("![](attachments/chart.svg)\n", encoding="utf-8")
    patch_api(notes=_note_list(_note()), detail=_detail(), edit=_detail())
    argv = ["notes", "edit", "Packing list", "--file", "draft.md", "--image", "chart.svg"]
    assert cli.main(argv) == 0
    edit = next(c for c in _FakeNotesApi.instances[-1].calls if c[0] == "edit_artifact")
    assert edit[3] == "![](/artifacts/img-chart.svg/raw)\n"


def test_notes_edit_image_on_a_room_note_without_room_refuses_before_uploading(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    """Without --room the picture would land in the editor's own files, which the
    room's other members can't see."""
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chart.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("![[chart.svg]]\n", encoding="utf-8")
    patch_api(detail=_detail(body="old\n", shared=True), edit=_detail())
    rc = cli.main(["notes", "edit", _NID_PACKING, "--file", "draft.md", "--image", "chart.svg"])
    assert rc == 2
    assert "pass --room ROOM" in capsys.readouterr().err
    calls = _FakeNotesApi.instances[-1].calls
    assert not any(c[0] in ("upload_artifact", "edit_artifact") for c in calls)


def test_notes_create_failure_after_upload_names_the_uploaded_pictures(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chart.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("![[chart.svg]]\n", encoding="utf-8")
    patch_api(create=api_client.ApiError(status=500, body="", detail="boom"))
    rc = cli.main(["notes", "create", "Post", "--file", "draft.md", "--image", "chart.svg"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "chart.svg was uploaded before the save failed: /artifacts/img-chart.svg/raw" in err


def test_notes_create_json_failure_lists_uploads_in_the_one_error_line(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chart.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("![[chart.svg]]\n", encoding="utf-8")
    patch_api(create=api_client.ApiError(status=500, body="", detail="boom"))
    argv = ["notes", "create", "Post", "--file", "draft.md", "--image", "chart.svg", "--json"]
    rc = cli.main(argv)
    assert rc == 1
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1
    error = json.loads(lines[0])["error"]
    assert error["uploaded"] == [
        {
            "file": "chart.svg",
            "id": "img-chart.svg",
            "markdown": "![](/artifacts/img-chart.svg/raw)",
        }
    ]


def test_notes_create_failed_second_upload_names_the_first(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.svg").write_bytes(b"<svg/>")
    (tmp_path / "b.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("x\n", encoding="utf-8")
    patch_api(create=_create_result())
    real = _FakeNotesApi.upload_artifact

    def flaky(self, *, filename, **kw):
        if filename == "b.svg":
            raise api_client.ApiError(status=500, body="", detail="boom")
        return real(self, filename=filename, **kw)

    monkeypatch.setattr(_FakeNotesApi, "upload_artifact", flaky)
    argv = ["notes", "create", "Post", "--file", "draft.md", "--image", "a.svg", "--image", "b.svg"]
    rc = cli.main(argv)
    assert rc == 1
    assert "a.svg was uploaded before the save failed" in capsys.readouterr().err
    assert not any(c[0] == "create_artifact" for c in _FakeNotesApi.instances[-1].calls)


def _two_same_named_pictures(tmp_path) -> None:
    (tmp_path / "charts").mkdir()
    (tmp_path / "exports").mkdir()
    (tmp_path / "charts" / "summary.png").write_bytes(b"\x89PNG")
    (tmp_path / "exports" / "summary.png").write_bytes(b"\x89PNG")


def test_notes_create_image_same_name_in_two_folders_maps_by_path(
    tmp_home, patch_api, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    _two_same_named_pictures(tmp_path)
    (tmp_path / "draft.md").write_text(
        "![](charts/summary.png)\n\n![[exports/summary.png]]\n", encoding="utf-8"
    )
    patch_api(create=_create_result())
    ids = iter(["img-charts", "img-exports"])
    real = _FakeNotesApi.upload_artifact

    def distinct_ids(self, *, filename, **kw):
        return {**real(self, filename=filename, **kw), "id": next(ids)}

    monkeypatch.setattr(_FakeNotesApi, "upload_artifact", distinct_ids)
    argv = [
        "notes",
        "create",
        "Post",
        "--file",
        "draft.md",
        "--image",
        "charts/summary.png",
        "--image",
        "exports/summary.png",
    ]
    assert cli.main(argv) == 0
    create = next(c for c in _FakeNotesApi.instances[-1].calls if c[0] == "create_artifact")
    assert create[2] == "![](/artifacts/img-charts/raw)\n\n![](/artifacts/img-exports/raw)\n"


def test_notes_create_image_bare_name_shared_by_two_uploads_is_refused(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    _two_same_named_pictures(tmp_path)
    (tmp_path / "draft.md").write_text("![[summary.png]]\n", encoding="utf-8")
    patch_api(create=_create_result())
    argv = [
        "notes",
        "create",
        "Post",
        "--file",
        "draft.md",
        "--image",
        "charts/summary.png",
        "--image",
        "exports/summary.png",
    ]
    assert cli.main(argv) == 2
    err = capsys.readouterr().err
    assert "matches more than one uploaded picture" in err
    assert "summary.png was uploaded before the save failed" in err
    assert not any(c[0] == "create_artifact" for c in _FakeNotesApi.instances[-1].calls)


def test_notes_create_json_ambiguity_carries_the_uploads_in_the_error(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    _two_same_named_pictures(tmp_path)
    (tmp_path / "draft.md").write_text("![](summary.png)\n", encoding="utf-8")
    patch_api(create=_create_result())
    argv = [
        "notes",
        "create",
        "Post",
        "--file",
        "draft.md",
        "--image",
        "charts/summary.png",
        "--image",
        "exports/summary.png",
        "--json",
    ]
    assert cli.main(argv) == 2
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1
    error = json.loads(lines[0])["error"]
    assert error["code"] == "usage"
    assert [item["file"] for item in error["uploaded"]] == ["summary.png", "summary.png"]


def test_notes_image_refuses_the_same_file_twice(
    tmp_home, patch_api, capsys, tmp_path, monkeypatch
) -> None:
    _login(tmp_home)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chart.svg").write_bytes(b"<svg/>")
    (tmp_path / "draft.md").write_text("x\n", encoding="utf-8")
    patch_api(create=_create_result())
    argv = [
        "notes",
        "create",
        "Post",
        "--file",
        "draft.md",
        "--image",
        "chart.svg",
        "--image",
        "./chart.svg",
    ]
    assert cli.main(argv) == 2
    assert "is the same file as" in capsys.readouterr().err
    assert not _FakeNotesApi.instances
