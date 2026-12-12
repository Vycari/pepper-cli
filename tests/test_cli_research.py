"""``research-projects`` and ``research-items`` read commands against a faked server.

HTTP is mocked at the transport, so these cover the whole path: argument parsing, name and
number resolution, the request that goes out, the human and ``--json`` output, and the exit
code and J8 line for each failure in ``planning/research-projects.md`` §8.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import threading
import time

import httpx
import pytest

from pepper_cli import api_client, cli, credentials, numbered_view, research_view
from pepper_cli.secret import SecretStr

P1 = "00000000-0000-0000-0000-0000000000d1"
P2 = "00000000-0000-0000-0000-0000000000d2"
ME = "00000000-0000-0000-0000-0000000000aa"
CHRIS = "00000000-0000-0000-0000-0000000000bb"
BASE = "/api/v1/research-projects"
#: How the refusal of a number from another project's or room's listing begins.
ANOTHER = "that number is from the last 'research-items list', which was of another"


def _summary(pid: str, name: str, **over) -> dict:
    row = {
        "id": pid,
        "name": name,
        "status": "active",
        "delivery_policy": "digest",
        "brief_snippet": "snippet",
        "skill": "web-research",
        "scheduled_task_id": None,
        "schedule": None,
        "last_iteration": None,
        "inflight_run": None,
        "created_at": "2026-10-01T12:00:00+00:00",
    }
    row.update(over)
    return row


def _detail(pid: str = P1, name: str = "robot-vacuums", **over) -> dict:
    row = _summary(pid, name)
    row.update(
        brief="Robot vacuums under $500\nthat handle pet hair.",
        source_url=None,
        filters=[{"text": "nothing over $500", "author_user_id": None, "author_name": None}],
        pending_steering_count=1,
        item_counts={"candidate": 2, "accepted": 12, "weird": 1},
        report_artifact_id=None,
        open_questions=[{"id": "q1", "text": "Self-emptying base a must?"}],
        owner={"kind": "user", "id": ME},
        brand_new_server_field="ignored",
    )
    row.update(over)
    return row


def _item(n: int, **over) -> dict:
    row = {
        "id": f"{n:08x}-0000-0000-0000-00000000e000",
        "seq": 48000 + n,
        "title": f"Item {n}",
        "state": "candidate",
        "state_reason": None,
        "url": f"https://shop{n}.example.com/x",
        "summary": None,
        "first_seen_at": "2026-10-19T16:00:00+00:00",
        "state_changed_at": "2026-10-19T16:00:00+00:00",
    }
    row.update(over)
    return row


def _iteration(**over) -> dict:
    row = {
        "id": "00000000-0000-0000-0000-00000000f001",
        "occurrence_key": None,
        "trigger": "scheduled",
        "requested_by": None,
        "run_id": None,
        "status": "succeeded",
        "started_at": "2026-10-19T16:00:00+00:00",
        "finished_at": "2026-10-19T16:03:00+00:00",
        "error": None,
        "source_failures": None,
    }
    row.update(over)
    return row


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("PEPPER_JSON", raising=False)
    monkeypatch.chdir(tmp_path)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    requests: list[httpx.Request] = []
    routes: dict[str, httpx.Response] = {
        BASE: httpx.Response(
            200,
            json={
                "items": [_summary(P1, "robot-vacuums"), _summary(P2, "robot-lawnmowers")],
                "next_before": None,
            },
        ),
        "/api/v1/whoami": httpx.Response(
            200, json={"user_id": ME, "display_name": "Me", "timezone": "UTC"}
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        # A write is keyed "POST /path" (a read by its bare path). A list is a script: each
        # request takes the next response, the last one repeating; a callable sees the request.
        for key in (f"{request.method} {request.url.path}", request.url.path):
            if key in routes:
                answer = routes[key]
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                return answer(request) if callable(answer) else answer
        return httpx.Response(404, json={"detail": "nope"})

    real = api_client.ApiClient

    def factory(**kwargs):
        return real(client=httpx.Client(transport=httpx.MockTransport(handler)), **kwargs)

    monkeypatch.setattr(api_client, "ApiClient", factory)
    return type("Server", (), {"requests": requests, "routes": routes})


def _run(argv: list[str], capsys) -> tuple[int, str, str]:
    rc = cli.main(argv)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _json(response_json: object) -> httpx.Response:
    return httpx.Response(200, json=response_json)


def _error(err: str) -> dict:
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1, err
    return json.loads(lines[0])["error"]


# ---------------------------------------------------------------------------
# research-projects list


def test_list_sends_the_default_status_and_prints_a_table(server, capsys) -> None:
    server.routes[BASE] = _json(
        {
            "items": [
                _summary(
                    P1,
                    "robot-vacuums",
                    schedule={
                        "cron": "0 9 * * 0",
                        "timezone": "America/Los_Angeles",
                        "active": True,
                    },
                    last_iteration={
                        "id": "i1",
                        "status": "succeeded",
                        "started_at": "2026-10-19T16:00:00+00:00",
                        "finished_at": None,
                    },
                    inflight_run={
                        "id": "r1",
                        "status": "queued",
                        "requested_at": "2026-10-20T10:00:00+00:00",
                        "requested_by": {"user_id": ME, "name": "Me"},
                    },
                ),
                _summary(P2, "horn-walk", status="paused", delivery_policy="drip"),
            ],
            "next_before": None,
        }
    )
    rc, out, _ = _run(["research-projects", "list"], capsys)
    assert rc == 0
    assert server.requests[-1].url.params["status"] == "active"
    header, first, second = out.splitlines()
    assert header.split() == ["NAME", "STATUS", "POLICY", "SCHEDULE", "LAST", "RUN"]
    assert "robot-vacuums" in first and "0 9 * * 0 (America/Los_Angeles)" in first
    assert "succeeded · queued run" in first
    assert "horn-walk" in second and "manual" in second and "never run" in second


def test_list_all_sends_no_status(server, capsys) -> None:
    rc, _, _ = _run(["research-projects", "list", "--status", "all"], capsys)
    assert rc == 0
    assert "status" not in server.requests[-1].url.params


def test_list_json_is_the_envelope_with_server_fields(server, capsys) -> None:
    rc, out, _ = _run(["research-projects", "list", "--json"], capsys)
    body = json.loads(out)
    assert rc == 0
    assert body["next_before"] is None
    assert [p["name"] for p in body["items"]] == ["robot-vacuums", "robot-lawnmowers"]
    assert body["items"][0]["brief_snippet"] == "snippet"


def test_list_empty(server, capsys) -> None:
    server.routes[BASE] = _json({"items": [], "next_before": None})
    rc, out, _ = _run(["research-projects", "list"], capsys)
    assert (rc, out.strip()) == (0, "(no research projects)")


def test_list_a_bad_status_is_a_usage_error(server, capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["research-projects", "list", "--status", "stopped"])
    assert exc.value.code == 2
    assert not server.requests


# ---------------------------------------------------------------------------
# project references


@pytest.mark.parametrize("ref", ["robot-vacuums", "ROBOT-V", P1])
def test_a_project_resolves_by_name_prefix_or_uuid(server, capsys, ref) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())
    rc, out, _ = _run(["research-projects", "show", ref], capsys)
    assert rc == 0
    assert server.requests[-1].url.path == f"{BASE}/{P1}"
    if ref == P1:  # a UUID goes straight through, with no lookup
        assert [r.url.path for r in server.requests] == [f"{BASE}/{P1}"]
    else:
        assert server.requests[0].url.path == BASE
        assert "status" not in server.requests[0].url.params  # every status is searched
    assert out.startswith("robot-vacuums")


def test_an_ambiguous_prefix_exits_2_and_lists_the_candidates(server, capsys) -> None:
    rc, out, err = _run(["research-projects", "show", "robot", "--json"], capsys)
    assert (rc, out) == (2, "")
    error = _error(err)
    assert error["code"] == "ambiguous"
    assert "robot-vacuums" in error["message"] and "robot-lawnmowers" in error["message"]


def test_an_unknown_name_exits_2_not_found(server, capsys) -> None:
    rc, _, err = _run(["research-projects", "show", "nothing-like-it"], capsys)
    assert rc == 2
    assert "no research project named 'nothing-like-it'" in err


def test_a_project_that_is_not_yours_is_the_servers_404(server, capsys) -> None:
    rc, out, err = _run(["research-projects", "show", P2, "--json"], capsys)
    assert (rc, out) == (1, "")
    assert _error(err)["code"] == "not_found"


# ---------------------------------------------------------------------------
# show


def test_show_prints_the_project(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(
        _detail(
            inflight_run={
                "id": "7f3a-run",
                "status": "running",
                "requested_at": "2026-10-20T10:00:00+00:00",
                "requested_by": {"user_id": ME, "name": "Me"},
            },
            last_iteration={
                "id": "i1",
                "status": "error",
                "started_at": "2026-10-19T16:00:00+00:00",
                "finished_at": None,
            },
            schedule={"cron": "0 9 * * 0", "timezone": "UTC", "active": False},
        )
    )
    rc, out, _ = _run(["research-projects", "show", P1], capsys)
    assert rc == 0
    lines = out.splitlines()
    assert lines[0] == "robot-vacuums   active · digest · skill web-research"
    assert "Brief       Robot vacuums under $500" in lines
    assert "            that handle pet hair." in lines  # a multi-line brief stays aligned
    assert "Filters     1. nothing over $500" in lines
    assert "Schedule    0 9 * * 0 (UTC), off" in lines
    assert "Source      (none)" in lines
    assert any(ln.startswith("Last run    ") and ln.endswith("error") for ln in lines)
    assert "Run         running 7f3a-run (pepper research-projects show robot-vacuums)" in lines
    # The server's ledger order, then states the CLI does not know.
    assert "Ledger      2 candidate · 12 accepted · 1 weird" in lines
    assert "Steering    1 note queued for the next run" in lines
    assert "Open        q1  Self-emptying base a must?" in lines
    assert lines[-1] == "Report      pepper research-projects show robot-vacuums --report"


def _note(text: str, name: str | None = "Chris", **over) -> dict:
    row = {
        "id": "00000000-0000-0000-0000-00000000c001",
        "text": text,
        "question_id": None,
        "author_user_id": CHRIS,
        "author_name": name,
        "created_at": "2026-10-22T09:14:00+00:00",
        "consumed_at": None,
    }
    row.update(over)
    return row


def test_show_lists_each_pending_steering_note_with_its_author(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(
        _detail(
            pending_steering_count=3,
            pending_steering=[
                _note("skip the refurbished ones"),
                _note("also check [bold]noise[/bold]\nin dB", name=None),
                _note("third", name=None, author_user_id=None),
            ],
        )
    )
    rc, out, _ = _run(["research-projects", "show", P1], capsys)
    lines = out.splitlines()
    assert rc == 0
    i = lines.index("Steering    3 notes queued for the next run")
    assert lines[i + 1].startswith("            - Chris, ")
    assert lines[i + 1].endswith(": skip the refurbished ones")
    assert lines[i + 2].startswith("            - 00000000, ")
    assert lines[i + 2].endswith(": also check [bold]noise[/bold]")
    assert lines[i + 3] == "            in dB"
    assert lines[i + 4].startswith("            - unknown, ")


def test_show_an_empty_pending_steering_list_prints_no_steering(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(pending_steering_count=0, pending_steering=[]))
    _, out, _ = _run(["research-projects", "show", P1], capsys)
    assert "Steering" not in out


def test_show_json_passes_pending_steering_through(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(pending_steering=[_note("x")]))
    _, out, _ = _run(["research-projects", "show", P1, "--json"], capsys)
    body = json.loads(out)
    assert body["pending_steering_count"] == 1
    assert body["pending_steering"] == [_note("x")]


def test_show_a_quiet_project_leaves_out_the_optional_lines(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(
        _detail(filters=[], pending_steering_count=0, item_counts={}, open_questions=[], brief="b")
    )
    _, out, _ = _run(["research-projects", "show", P1], capsys)
    assert "Filters" not in out and "Steering" not in out and "Open" not in out
    assert "Ledger      (empty)" in out
    assert "Last run    (never run)" in out


def test_show_json_is_the_detail(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())
    rc, out, _ = _run(["research-projects", "show", P1, "--json"], capsys)
    body = json.loads(out)
    assert rc == 0
    assert body["item_counts"] == {"candidate": 2, "accepted": 12, "weird": 1}
    assert body["open_questions"] == [{"id": "q1", "text": "Self-emptying base a must?"}]


def test_show_neutralises_terminal_controls_in_server_text(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(brief="clean\x1b[31mred\x07 [bold]x[/bold]"))
    _, out, _ = _run(["research-projects", "show", P1], capsys)
    assert "\x1b" not in out and "\x07" not in out
    assert "[bold]x[/bold]" in out  # brackets are text, not markup


REPORT = {
    "artifact_id": None,
    "body": "# robot-vacuums\n\n## Summary\nAll good.\n",
    "summary": "All good.",
    "current_recommendation": "",
    "open_questions": [],
    "changelog": [
        {"day": "2026-10-20", "text": "Two new", "evidence_ids": [], "iteration_id": None}
    ],
    "collapsed_changelog": 0,
    "updated_at": "2026-10-20T10:00:00+00:00",
}


def test_show_report_prints_the_body_byte_exact(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}/report"] = _json(REPORT)
    rc, out, _ = _run(["research-projects", "show", P1, "--report"], capsys)
    assert (rc, out) == (0, REPORT["body"])


def test_show_report_json_is_the_report_object(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}/report"] = _json(REPORT)
    rc, out, _ = _run(["research-projects", "show", P1, "--report", "--json"], capsys)
    body = json.loads(out)
    assert rc == 0
    assert body["body"] == REPORT["body"]
    assert body["changelog"][0]["text"] == "Two new"


# ---------------------------------------------------------------------------
# runs


def test_runs_shows_a_trigger_column_and_who_pressed_run(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())
    server.routes[f"{BASE}/{P1}/iterations"] = _json(
        {
            "items": [
                _iteration(),
                _iteration(
                    trigger="manual",
                    requested_by={"user_id": CHRIS, "name": "Chris"},
                    status="error",
                    error="page fetch failed (source_url 503)",
                ),
                _iteration(trigger="manual", requested_by={"user_id": ME, "name": "Me"}),
                _iteration(source_failures={"arxiv": {}, "hn": {}}),
            ],
            "next_before": "CUR",
        }
    )
    rc, out, _ = _run(["research-projects", "runs", P1], capsys)
    assert rc == 0
    lines = out.splitlines()
    assert lines[0].split() == ["STARTED", "TRIGGER", "STATUS", "NOTE"]
    assert "scheduled" in lines[1] and "succeeded" in lines[1]
    assert "manual · Chris" in lines[2] and "page fetch failed (source_url 503)" in lines[2]
    assert "manual · you" in lines[3]
    assert "sources failed: arxiv, hn" in lines[4]
    assert lines[-1] == "(more — pass --before CUR)"
    sent = next(r for r in server.requests if r.url.path.endswith("/iterations")).url.params
    assert sent["limit"] == "50" and "before" not in sent


_INFLIGHT = {
    "id": "00000000-0000-0000-0000-0000000000c1",
    "status": "queued",
    "requested_at": "2026-10-22T10:00:00+00:00",
    "requested_by": {"user_id": CHRIS, "name": "Chris"},
}


def test_runs_shows_a_queued_run_first(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(inflight_run=_INFLIGHT))
    server.routes[f"{BASE}/{P1}/iterations"] = _json({"items": [_iteration()], "next_before": None})
    rc, out, _ = _run(["research-projects", "runs", P1], capsys)
    lines = out.splitlines()
    assert rc == 0
    assert lines[0].split() == ["STARTED", "TRIGGER", "STATUS", "NOTE"]
    assert "manual · Chris" in lines[1] and "queued" in lines[1]
    assert "requested, not started" in lines[1]
    assert "scheduled" in lines[2]


def test_runs_with_only_a_queued_run_is_not_empty(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(
        _detail(inflight_run={**_INFLIGHT, "requested_by": {"user_id": ME, "name": "Me"}})
    )
    server.routes[f"{BASE}/{P1}/iterations"] = _json({"items": [], "next_before": None})
    _, out, _ = _run(["research-projects", "runs", P1], capsys)
    assert "no runs yet" not in out
    assert "manual · you" in out


def test_runs_lists_a_claimed_run_once(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(inflight_run={**_INFLIGHT, "status": "running"}))
    server.routes[f"{BASE}/{P1}/iterations"] = _json(
        {
            "items": [_iteration(trigger="manual", run_id=_INFLIGHT["id"], status="running")],
            "next_before": None,
        }
    )
    _, out, _ = _run(["research-projects", "runs", P1], capsys)
    assert len(out.splitlines()) == 2


def test_runs_json_carries_the_inflight_run(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(inflight_run=_INFLIGHT))
    server.routes[f"{BASE}/{P1}/iterations"] = _json({"items": [], "next_before": None})
    _, out, _ = _run(["research-projects", "runs", P1, "--json"], capsys)
    body = json.loads(out)
    assert body["items"] == [] and body["inflight_run"]["id"] == _INFLIGHT["id"]
    assert body["inflight_run"]["status"] == "queued"


def test_runs_later_pages_do_not_ask_for_the_inflight_run(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}/iterations"] = _json({"items": [_iteration()], "next_before": None})
    _run(["research-projects", "runs", P1, "--before", "CUR"], capsys)
    assert f"{BASE}/{P1}" not in _paths(server)


def test_runs_pages_back_with_before(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())
    server.routes[f"{BASE}/{P1}/iterations"] = _json({"items": [_iteration()], "next_before": None})
    rc, _, _ = _run(["research-projects", "runs", P1, "--before", "CUR", "--limit", "5"], capsys)
    assert rc == 0
    sent = server.requests[-1].url.params
    assert (sent["before"], sent["limit"]) == ("CUR", "5")


def test_runs_json_is_the_envelope_and_never_asks_who_you_are(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())
    server.routes[f"{BASE}/{P1}/iterations"] = _json(
        {
            "items": [_iteration(trigger="manual", requested_by={"user_id": ME, "name": "Me"})],
            "next_before": "CUR",
        }
    )
    rc, out, _ = _run(["research-projects", "runs", P1, "--json"], capsys)
    body = json.loads(out)
    assert rc == 0
    assert body["next_before"] == "CUR"
    assert body["items"][0]["trigger"] == "manual"
    assert body["items"][0]["requested_by"] == {"user_id": ME, "name": "Me"}
    assert all(r.url.path != "/api/v1/whoami" for r in server.requests)


def test_runs_empty(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())
    server.routes[f"{BASE}/{P1}/iterations"] = _json({"items": [], "next_before": None})
    _, out, _ = _run(["research-projects", "runs", P1], capsys)
    assert out.strip() == "(no runs yet)"


@pytest.mark.parametrize("limit", ["0", "201"])
def test_runs_limit_out_of_range_is_a_usage_error(server, capsys, limit) -> None:
    rc, out, err = _run(["research-projects", "runs", P1, "--limit", limit, "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert not server.requests


# ---------------------------------------------------------------------------
# research-items list


def _items_route(server, items: list[dict], next_before: str | None = None) -> None:
    server.routes[f"{BASE}/{P1}/items"] = _json({"items": items, "next_before": next_before})


def test_items_list_numbers_the_rows_and_filters_by_state(server, capsys) -> None:
    _items_route(
        server,
        [_item(1), _item(2, state="accepted", title="Coway Airmega 150")],
        next_before="SEQ",
    )
    rc, out, _ = _run(
        [
            "research-items", "list", "--project", "robot-vacuums",
            "--state", "candidate", "--state", "accepted", "--limit", "2",
        ],
        capsys,
    )  # fmt: skip
    assert rc == 0
    sent = server.requests[-1].url.params
    assert sent.get_list("state") == ["candidate", "accepted"]
    assert sent["limit"] == "2"
    lines = out.splitlines()
    assert lines[0] == "robot-vacuums — 2 items (states: candidate, accepted)"
    assert lines[1].split()[:3] == ["#", "STATE", "TITLE"]
    assert lines[2].split()[:3] == ["1", "candidate", "Item"]
    assert "shop1.example.com" in lines[2] and "2026-10-19" in lines[2]
    assert lines[3].split()[:2] == ["2", "accepted"]
    assert "48001" not in out  # the global seq is never shown
    assert lines[-1] == "(more — pass --before SEQ)"


def test_items_list_json_numbers_and_keeps_the_envelope(server, capsys) -> None:
    _items_route(server, [_item(1), _item(2)], next_before="SEQ")
    rc, out, _ = _run(["research-items", "list", "--project", P1, "--json"], capsys)
    body = json.loads(out)
    assert rc == 0
    assert body["next_before"] == "SEQ"
    assert [(i["n"], i["title"]) for i in body["items"]] == [(1, "Item 1"), (2, "Item 2")]
    assert body["items"][0]["seq"] == 48001


def test_items_list_before_is_sent_as_given(server, capsys) -> None:
    _items_route(server, [_item(3)])
    rc, _, _ = _run(["research-items", "list", "--project", P1, "--before", "SEQ"], capsys)
    assert rc == 0
    assert server.requests[-1].url.params["before"] == "SEQ"


def test_items_list_requires_a_project(server) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["research-items", "list"])
    assert exc.value.code == 2


def test_items_list_rejects_an_unknown_state_before_any_request(server) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["research-items", "list", "--project", P1, "--state", "maybe"])
    assert exc.value.code == 2
    assert not server.requests


def test_items_list_empty_still_names_the_project(server, capsys) -> None:
    _items_route(server, [])
    _, out, _ = _run(["research-items", "list", "--project", P1], capsys)
    assert out.strip() == f"{P1} — 0 items (states: all)"


def test_items_list_saves_the_project_scope(server, capsys) -> None:
    _items_route(server, [_item(1)])
    _run(["research-items", "list", "--project", "robot-vacuums"], capsys)
    rows, meta = research_view.VIEW.load()  # ty: ignore[not-iterable]
    assert [r["title"] for r in rows] == ["Item 1"]
    assert meta == {"project_id": P1, "room_id": None}


# ---------------------------------------------------------------------------
# research-items show


def _show_route(server, item: dict) -> None:
    server.routes[f"{BASE}/{P1}/items/{item['id']}"] = _json(
        {
            **item,
            "source_type": "web",
            "creator": "Roborock",
            "year": 2026,
            "published_at": "2026-10-20T08:00:00+00:00",
            "citations": [
                {"title": "Review", "url": "https://rev.example.com"},
                "plain text cite",
                {"odd": 1},
            ],
            "superseded_by": None,
        }
    )


def test_items_show_by_number_after_a_list(server, capsys) -> None:
    items = [_item(1), _item(2, state="rejected", state_reason="over budget", summary="Pricey")]
    _items_route(server, items)
    _show_route(server, items[1])
    _run(["research-items", "list", "--project", "robot-vacuums"], capsys)
    rc, out, _ = _run(["research-items", "show", "--project", "robot-vacuums", "2"], capsys)
    assert rc == 0
    lines = out.splitlines()
    assert lines[0] == "Item 2"
    assert "State       rejected — over budget" in lines
    assert "Link        https://shop2.example.com/x" in lines
    assert "Summary     Pricey" in lines
    assert "Source      web · Roborock · 2026" in lines
    assert "Citations   Review — https://rev.example.com" in lines
    assert "            plain text cite" in lines
    assert '            {"odd": 1}' in lines
    assert any(ln.startswith("First seen  ") for ln in lines)
    assert any(ln.startswith("Delivered   ") for ln in lines)


def test_items_show_by_item_id_needs_no_listing(server, capsys) -> None:
    item = _item(7)
    _show_route(server, item)
    rc, out, _ = _run(["research-items", "show", "--project", P1, item["id"], "--json"], capsys)
    assert rc == 0
    assert json.loads(out)["id"] == item["id"]
    assert [r.url.path for r in server.requests] == [f"{BASE}/{P1}/items/{item['id']}"]


def test_items_show_by_id_prefix_of_a_listed_item(server, capsys) -> None:
    items = [_item(1), _item(2)]
    _items_route(server, items)
    _show_route(server, items[1])
    _run(["research-items", "list", "--project", P1], capsys)
    rc, out, _ = _run(["research-items", "show", "--project", P1, items[1]["id"][:8]], capsys)
    assert rc == 0
    assert out.startswith("Item 2")


@pytest.mark.parametrize(
    ("list_ref", "show_ref"), [("robot-vacuums", P1.upper()), (P1, P1.upper()), (P1.upper(), P1)]
)
def test_the_same_project_in_another_case_is_not_another_project(
    server, capsys, list_ref, show_ref
) -> None:
    items = [_item(1, id="0000000a-0000-0000-0000-00000000e000")]
    _items_route(server, items)
    _show_route(server, items[0])
    _run(["research-items", "list", "--project", list_ref], capsys)
    _, meta = research_view.VIEW.load()  # ty: ignore[not-iterable]
    assert meta["project_id"] == P1
    rc, out, _ = _run(["research-items", "show", "--project", show_ref, "1"], capsys)
    assert rc == 0
    assert out.startswith("Item 1")
    assert server.requests[-1].url.path == f"{BASE}/{P1}/items/{items[0]['id']}"


@pytest.mark.parametrize("ref", ["0000000A-0000-0000-0000-00000000E000", "0000000A"])
def test_an_item_id_or_prefix_matches_in_any_case(server, capsys, ref) -> None:
    items = [_item(1, id="0000000a-0000-0000-0000-00000000e000")]
    _items_route(server, items)
    _show_route(server, items[0])
    _run(["research-items", "list", "--project", P1], capsys)
    rc, out, _ = _run(["research-items", "show", "--project", P1, ref], capsys)
    assert rc == 0
    assert out.startswith("Item 1")


def test_a_number_from_another_projects_listing_is_refused(server, capsys) -> None:
    _items_route(server, [_item(1)])
    _run(["research-items", "list", "--project", P1], capsys)
    server.requests.clear()
    rc, out, err = _run(["research-items", "show", "--project", P2, "1", "--json"], capsys)
    assert (rc, out) == (2, "")
    error = _error(err)
    assert error["code"] == "usage"
    assert error["message"] == (
        "that number is from the last 'research-items list', which was of another project — "
        f"run 'pepper research-items list --project {P2}' first and use its numbers"
    )
    assert not server.requests  # nothing was fetched for the wrong ledger


def test_a_listing_saved_mid_show_cannot_move_the_number_to_another_project(
    server, capsys, monkeypatch
) -> None:
    """The scope check and the resolve read the saved list once. If another process lists a
    different project after that read, the number still names the row that was checked."""
    mine, theirs = _item(1), _item(1, id="0000000b-0000-0000-0000-00000000b001")
    _items_route(server, [mine])
    _show_route(server, mine)
    _run(["research-items", "list", "--project", P1], capsys)
    server.requests.clear()
    real_load = numbered_view.NumberedView.load
    reads: list[int] = []

    def load_then_relist(self):
        loaded = real_load(self)
        reads.append(1)
        # Another process lists P2 right after this read.
        research_view.VIEW.save([theirs], {"project_id": P2, "room_id": None})
        return loaded

    monkeypatch.setattr(numbered_view.NumberedView, "load", load_then_relist)
    rc, out, _ = _run(["research-items", "show", "--project", P1, "1", "--json"], capsys)
    assert rc == 0
    assert json.loads(out)["id"] == mine["id"]
    assert [r.url.path for r in server.requests] == [f"{BASE}/{P1}/items/{mine['id']}"]
    assert len(reads) == 1


def test_a_number_with_no_listing_says_to_list_first(server, capsys) -> None:
    rc, _, err = _run(["research-items", "show", "--project", P1, "1"], capsys)
    assert rc == 2
    assert "run 'pepper research-items list" in err


def test_a_number_past_the_listing_is_not_found(server, capsys) -> None:
    _items_route(server, [_item(1)])
    _run(["research-items", "list", "--project", P1], capsys)
    rc, _, err = _run(["research-items", "show", "--project", P1, "5"], capsys)
    assert rc == 2
    assert "no research item 5" in err


def test_something_that_is_not_a_number_or_an_id_is_not_found(server, capsys) -> None:
    rc, _, err = _run(["research-items", "show", "--project", P1, "coway"], capsys)
    assert rc == 2
    assert "no research item 'coway'" in err


def test_logout_forgets_the_listing(server, capsys) -> None:
    _items_route(server, [_item(1)])
    _run(["research-items", "list", "--project", P1], capsys)
    assert research_view.VIEW.state_path().exists()
    cli.main(["logout"])
    assert not research_view.VIEW.state_path().exists()


# ---------------------------------------------------------------------------
# errors (§8)


@pytest.mark.parametrize(
    ("argv", "path"),
    [
        (["research-projects", "list"], BASE),
        (["research-projects", "show", P1], f"{BASE}/{P1}"),
        (["research-projects", "runs", P1], f"{BASE}/{P1}/iterations"),
        (["research-items", "list", "--project", P1], f"{BASE}/{P1}/items"),
    ],
)
@pytest.mark.parametrize("as_json", [False, True])
def test_flag_off_is_forbidden_with_a_clear_message(server, capsys, argv, path, as_json) -> None:
    server.routes[path] = httpx.Response(
        403,
        json={"detail": "research projects are not enabled", "code": "research_projects_disabled"},
    )
    rc, out, err = _run([*argv, *(["--json"] if as_json else [])], capsys)
    assert (rc, out) == (1, "")
    if as_json:
        assert _error(err) == {
            "code": "forbidden",
            "status": 403,
            "message": "Research projects are not enabled on this Pepper server.",
        }
    else:
        assert "Research projects are not enabled on this Pepper server." in err
        assert "Server returned" not in err


def test_room_flag_off_has_its_own_message(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = httpx.Response(
        403, json={"detail": "off", "code": "research_group_projects_disabled"}
    )
    rc, _, err = _run(["research-projects", "show", P1], capsys)
    assert rc == 1
    assert "Research projects in rooms are not enabled on this Pepper server." in err


def test_a_403_without_a_flag_code_keeps_the_servers_detail(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = httpx.Response(403, json={"detail": "Only a room owner can."})
    rc, _, err = _run(["research-projects", "show", P1], capsys)
    assert rc == 1
    assert err == "error: Only a room owner can.\n"


def test_a_bad_cursor_is_the_servers_422(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}/items"] = httpx.Response(422, json={"detail": "bad cursor"})
    rc, _, err = _run(
        ["research-items", "list", "--project", P1, "--before", "x", "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["code"] == "validation"


def test_not_logged_in(tmp_home, capsys, monkeypatch) -> None:
    # A long credentials path would make Rich fold the error line, and where
    # it folds depends on the path length. Pin both the width and the path so
    # the test does not depend on the ambient temp path, then require the
    # command to stay on one line.
    long_home = tmp_home / ("h" * 120)
    long_home.mkdir()
    monkeypatch.setenv("HOME", str(long_home))
    monkeypatch.setenv("USERPROFILE", str(long_home))
    monkeypatch.setenv("COLUMNS", "80")
    rc, _, err = _run(["research-projects", "list"], capsys)
    assert rc == 1
    assert "pepper login" in err
    assert err.rstrip("\n").count("\n") == 0


def _without(row: dict, key: str) -> dict:
    return {k: v for k, v in row.items() if k != key}


@pytest.mark.parametrize(
    ("argv", "path", "body", "missing"),
    [
        (
            ["research-projects", "list"],
            BASE,
            {"items": [_without(_summary(P1, "robot-vacuums"), "name")]},
            "ResearchProjectSummary has no 'name'",
        ),
        (
            ["research-projects", "list"],
            BASE,
            {
                "items": [
                    _summary(
                        P1,
                        "robot-vacuums",
                        last_iteration={"id": "i1", "status": "succeeded", "started_at": None},
                    )
                ]
            },
            "ResearchLastIteration has no 'started_at'",
        ),
        (
            ["research-projects", "show", P1],
            f"{BASE}/{P1}",
            _without(_detail(), "status"),
            "ResearchProjectDetail has no 'status'",
        ),
        (
            ["research-projects", "runs", P1],
            f"{BASE}/{P1}/iterations",
            {"items": [_without(_iteration(), "started_at")]},
            "ResearchIteration has no 'started_at'",
        ),
        (
            ["research-items", "list", "--project", P1],
            f"{BASE}/{P1}/items",
            {"items": [_without(_item(1), "state")]},
            "ResearchItem has no 'state'",
        ),
        (
            ["research-items", "show", "--project", P1, _item(1)["id"]],
            f"{BASE}/{P1}/items/{_item(1)['id']}",
            {**_without(_item(1), "state"), "source_type": "web", "citations": []},
            "ResearchItemDetail has no 'state'",
        ),
    ],
)
@pytest.mark.parametrize("as_json", [False, True])
def test_a_missing_required_field_is_a_clear_error_not_a_crash(
    server, capsys, argv, path, body, missing, as_json
) -> None:
    server.routes[path] = _json(body)
    rc, out, err = _run([*argv, *(["--json"] if as_json else [])], capsys)
    assert (rc, out) == (1, "")
    assert "Traceback" not in err
    message = f"Server returned 200: malformed response: {missing}"
    if as_json:
        assert _error(err)["message"] == message
    else:
        assert message in " ".join(err.split())  # the terminal may wrap the line


# ---------------------------------------------------------------------------
# the write and run commands (personal)

RUN = "00000000-0000-0000-0000-0000000000c1"
OWN = {"user_id": ME, "name": "Me"}


def _post(path: str, status: int = 200, **body) -> httpx.Response:
    return httpx.Response(status, json=body)


def _receipt(status: str = "queued") -> dict:
    return {
        "run_id": RUN,
        "project_id": P1,
        "status": status,
        "requested_at": "2026-10-20T10:00:00+00:00",
    }


def _run_detail(status: str = "running", **over) -> dict:
    row = {
        "id": RUN,
        "status": status,
        "requested_by_user_id": ME,
        "requested_at": "2026-10-20T10:00:00+00:00",
        "started_at": "2026-10-20T10:00:05+00:00",
        "finished_at": None,
        "attempts": 1,
        "error": None,
        "iteration": None,
        "changelog": [],
    }
    row.update(over)
    return row


def _writes(server) -> list[httpx.Request]:
    return [r for r in server.requests if r.method != "GET"]


def _sent(request: httpx.Request) -> dict:
    return json.loads(request.content) if request.content else {}


@pytest.fixture
def tty(monkeypatch):
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)


def _stdin(monkeypatch, text: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def _editor(monkeypatch, returns: str | None):
    seen: list[str] = []

    def fake(initial: str) -> str | None:
        seen.append(initial)
        return returns

    monkeypatch.setattr(cli, "_open_in_editor", fake)
    return seen


# --- create ---------------------------------------------------------------


def test_create_sends_the_brief_and_leaves_the_skill_to_the_server(
    server, capsys, tmp_path
) -> None:
    brief = tmp_path / "brief.md"
    brief.write_text("Robot vacuums under $500.\n", encoding="utf-8")
    server.routes[f"POST {BASE}"] = httpx.Response(201, json=_detail())
    rc, out, err = _run(
        ["research-projects", "create", "robot-vacuums", "--file", str(brief)], capsys
    )
    assert rc == 0
    assert _sent(_writes(server)[0]) == {
        "name": "robot-vacuums",
        "brief": "Robot vacuums under $500.\n",
        "delivery_policy": "drip",
    }
    assert "Created research project 'robot-vacuums'" in err
    assert out.strip() == P1


def test_create_sends_skill_policy_and_source_url_when_given(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "A brief")
    server.routes[f"POST {BASE}"] = httpx.Response(201, json=_detail())
    rc, out, _ = _run(
        [
            "research-projects",
            "create",
            "robot-vacuums",
            "--file",
            "-",
            "--skill",
            "product-research",
            "--policy",
            "digest",
            "--source-url",
            "https://example.com/x",
            "--json",
        ],
        capsys,
    )
    assert rc == 0
    assert _sent(_writes(server)[0]) == {
        "name": "robot-vacuums",
        "brief": "A brief",
        "delivery_policy": "digest",
        "skill_name": "product-research",
        "source_url": "https://example.com/x",
    }
    assert json.loads(out)["id"] == P1  # J5: the object as the server returned it


def test_create_takes_the_brief_from_the_editor_on_a_terminal(
    server, capsys, tty, monkeypatch
) -> None:
    seen = _editor(monkeypatch, "From the editor")
    server.routes[f"POST {BASE}"] = httpx.Response(201, json=_detail())
    rc, _, _ = _run(["research-projects", "create", "robot-vacuums"], capsys)
    assert rc == 0
    assert seen == [""]
    assert _sent(_writes(server)[0])["brief"] == "From the editor"


@pytest.mark.parametrize("as_json", [False, True])
def test_create_without_a_brief_and_no_editor_is_a_usage_error(server, capsys, as_json) -> None:
    argv = ["research-projects", "create", "robot-vacuums", *(["--json"] if as_json else [])]
    rc, out, err = _run(argv, capsys)
    assert (rc, out) == (2, "")
    assert "pass --file" in err
    assert not server.requests


def test_create_an_empty_brief_is_a_usage_error(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "  \n")
    rc, _, err = _run(["research-projects", "create", "x", "--file", "-", "--json"], capsys)
    assert rc == 2
    assert _error(err)["code"] == "usage"
    assert not server.requests


def test_create_a_bad_policy_is_a_usage_error_before_any_request(server) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["research-projects", "create", "x", "--policy", "alert"])
    assert exc.value.code == 2
    assert not server.requests


def test_create_a_taken_name_is_the_servers_conflict(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "brief")
    server.routes[f"POST {BASE}"] = httpx.Response(409, json={"detail": "name already taken"})
    rc, out, err = _run(["research-projects", "create", "x", "--file", "-", "--json"], capsys)
    assert (rc, out) == (1, "")
    assert _error(err) == {
        "code": "conflict",
        "status": 409,
        "message": "name already taken",
    }


def test_create_yes_is_accepted_and_changes_nothing(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "brief")
    server.routes[f"POST {BASE}"] = httpx.Response(201, json=_detail())
    rc, _, _ = _run(["research-projects", "create", "x", "--file", "-", "--yes"], capsys)
    assert rc == 0


# --- edit -----------------------------------------------------------------


def test_edit_file_patches_the_brief_byte_exact(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "New brief\n\n")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="New brief\n\n"))
    rc, out, _ = _run(
        ["research-projects", "edit", "robot-vacuums", "--file", "-", "--json"], capsys
    )
    assert rc == 0
    (write,) = _writes(server)
    assert write.url.path == f"{BASE}/{P1}"
    assert _sent(write) == {"brief": "New brief\n\n"}
    assert json.loads(out)["brief"] == "New brief\n\n"


def test_edit_filters_replace_the_whole_list(server, capsys) -> None:
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail())
    rc, _, err = _run(
        ["research-projects", "edit", P1, "--filter", "nothing over $500", "--filter", "no subs"],
        capsys,
    )
    assert rc == 0
    (write,) = _writes(server)
    assert _sent(write) == {"filters": [{"text": "nothing over $500"}, {"text": "no subs"}]}
    assert "Updated research project 'robot-vacuums'" in err


def test_edit_clear_filters_sends_an_empty_list(server, capsys) -> None:
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail(filters=[]))
    rc, _, _ = _run(["research-projects", "edit", P1, "--clear", "filters"], capsys)
    assert rc == 0
    assert _sent(_writes(server)[0]) == {"filters": []}


def test_edit_brief_and_filters_send_both_and_answer_the_last(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail(brief="B", name="after-filters"))
    rc, out, _ = _run(
        ["research-projects", "edit", P1, "--file", "-", "--filter", "f", "--json"], capsys
    )
    assert rc == 0
    assert [w.method for w in _writes(server)] == ["PATCH", "PUT"]
    assert json.loads(out)["name"] == "after-filters"


@pytest.mark.parametrize("as_json", [True, False])
def test_edit_brief_applied_but_filters_refused_says_which_part_applied(
    server, capsys, monkeypatch, as_json
) -> None:
    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = httpx.Response(422, json={"detail": "Too many."})
    argv = ["research-projects", "edit", P1, "--file", "-", "--filter", "f"]
    rc, out, err = _run([*argv, "--json"] if as_json else argv, capsys)
    assert (rc, out) == (1, "")
    message = _error(err)["message"] if as_json else " ".join(err.split())
    assert "brief was updated" in message
    assert "filters were not changed" in message
    assert "Too many." in message


def test_edit_brief_applied_but_filters_unreachable_says_which_part_applied(
    server, capsys, monkeypatch
) -> None:
    def dropped(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("reset", request=request)

    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = dropped
    rc, out, err = _run(
        ["research-projects", "edit", P1, "--file", "-", "--filter", "f", "--json"], capsys
    )
    assert (rc, out) == (1, "")
    error = _error(err)
    assert error["code"] == "network"
    assert "brief was updated" in error["message"]
    assert "filters were not changed" in error["message"]


@pytest.mark.parametrize(
    "failure",
    [
        lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=request)),
        lambda request: (_ for _ in ()).throw(httpx.RemoteProtocolError("eof", request=request)),
        lambda request: httpx.Response(504, json={"detail": "gateway timeout"}),
    ],
    ids=["read-timeout", "dropped-mid-response", "504"],
)
def test_edit_brief_applied_but_filters_unconfirmed_says_so(
    server, capsys, monkeypatch, failure
) -> None:
    # The PUT may have reached the server and been saved: "not changed" would be a guess.
    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = failure
    rc, out, err = _run(
        ["research-projects", "edit", P1, "--file", "-", "--filter", "f", "--json"], capsys
    )
    assert (rc, out) == (1, "")
    message = _error(err)["message"]
    assert "brief was updated" in message
    assert "filter change could not be confirmed" in message
    assert "not changed" not in message
    assert f"pepper research-projects show {P1}" in message


def test_edit_filter_with_clear_filters_is_a_usage_error(server, capsys) -> None:
    rc, out, err = _run(
        ["research-projects", "edit", P1, "--filter", "x", "--clear", "filters", "--json"], capsys
    )
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert not server.requests


def test_edit_a_blank_filter_is_a_usage_error(server, capsys) -> None:
    rc, _, err = _run(["research-projects", "edit", P1, "--filter", " ", "--json"], capsys)
    assert rc == 2
    assert _error(err)["code"] == "usage"


def test_edit_with_nothing_to_change_opens_the_editor_on_the_brief(
    server, capsys, tty, monkeypatch
) -> None:
    seen = _editor(monkeypatch, "Edited brief")
    server.routes[f"{BASE}/{P1}"] = _json(_detail(brief="Old brief"))
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="Edited brief"))
    rc, _, _ = _run(["research-projects", "edit", P1], capsys)
    assert rc == 0
    assert seen == ["Old brief"]
    assert _sent(_writes(server)[0]) == {"brief": "Edited brief"}


def test_edit_an_unchanged_editor_brief_sends_nothing(server, capsys, tty, monkeypatch) -> None:
    _editor(monkeypatch, "Old brief\n")  # an editor's trailing newline is not a change
    server.routes[f"{BASE}/{P1}"] = _json(_detail(brief="Old brief"))
    rc, _, err = _run(["research-projects", "edit", P1], capsys)
    assert rc == 0
    assert "No changes." in err
    assert not _writes(server)


@pytest.mark.parametrize("as_json", [False, True])
def test_edit_with_nothing_to_change_and_no_terminal_exits_2(server, capsys, as_json) -> None:
    rc, out, err = _run(["research-projects", "edit", P1, *(["--json"] if as_json else [])], capsys)
    assert (rc, out) == (2, "")
    assert "pass --file" in err
    assert not server.requests


def test_edit_a_422_prints_the_servers_sentence(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "same")
    server.routes[f"PATCH {BASE}/{P1}"] = httpx.Response(422, json={"detail": "Nothing changed."})
    rc, _, err = _run(["research-projects", "edit", P1, "--file", "-", "--json"], capsys)
    assert rc == 1
    assert _error(err) == {
        "code": "validation",
        "status": 422,
        "message": "Nothing changed.",
    }


# --- pause and resume ------------------------------------------------------


@pytest.mark.parametrize(("verb", "said"), [("pause", "Paused"), ("resume", "Resumed")])
def test_pause_and_resume_answer_the_project(server, capsys, verb, said) -> None:
    server.routes[f"POST {BASE}/{P1}/{verb}"] = _json(_detail(status="paused"))
    rc, out, err = _run(["research-projects", verb, "robot-vacuums"], capsys)
    assert rc == 0
    assert said in err
    rc, out, _ = _run(["research-projects", verb, "robot-vacuums", "--json"], capsys)
    assert json.loads(out)["status"] == "paused"


def test_resume_says_it_does_not_run_the_project(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/resume"] = _json(_detail())
    _, _, err = _run(["research-projects", "resume", P1], capsys)
    assert "does not run it" in err


def test_pause_a_conflict_is_the_servers_refusal(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/pause"] = httpx.Response(409, json={"detail": "stopped"})
    rc, _, err = _run(["research-projects", "pause", P1, "--json"], capsys)
    assert rc == 1
    assert _error(err)["code"] == "conflict"


# --- steer -----------------------------------------------------------------


def _steering(**over) -> dict:
    row = {
        "id": "00000000-0000-0000-0000-0000000000e1",
        "text": "skip anything refurbished",
        "question_id": None,
        "author_user_id": ME,
        "author_name": "Me",
        "created_at": "2026-10-20T10:00:00+00:00",
        "consumed_at": None,
    }
    row.update(over)
    return row


def test_steer_joins_the_words_and_names_the_question(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/steering"] = httpx.Response(
        201, json=_steering(question_id="q2")
    )
    rc, _out, err = _run(
        ["research-projects", "steer", P1, "skip", "anything", "refurbished", "--question", "q2"],
        capsys,
    )
    assert rc == 0
    assert _sent(_writes(server)[0]) == {"text": "skip anything refurbished", "question_id": "q2"}
    assert "(answering q2)" in err


def test_steer_reads_stdin_for_a_dash_and_emits_the_note(server, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "  long guidance\nover lines\n")
    server.routes[f"POST {BASE}/{P1}/steering"] = httpx.Response(201, json=_steering())
    rc, out, _ = _run(["research-projects", "steer", P1, "-", "--json"], capsys)
    assert rc == 0
    assert _sent(_writes(server)[0]) == {"text": "long guidance\nover lines"}
    assert json.loads(out)["author_name"] == "Me"


def test_steer_without_text_is_a_usage_error(server, capsys) -> None:
    rc, out, err = _run(["research-projects", "steer", P1, "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert not server.requests


def test_steer_yes_is_accepted_and_changes_nothing(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/steering"] = httpx.Response(201, json=_steering())
    rc, _, _ = _run(["research-projects", "steer", P1, "go", "--yes"], capsys)
    assert rc == 0


# --- steer --withdraw ------------------------------------------------------

NOTE = "00000000-0000-0000-0000-0000000000e1"


def _withdraw(server, capsys, status, body, *argv):
    server.routes[f"DELETE {BASE}/{P1}/steering/{NOTE}"] = httpx.Response(status, json=body)
    return _run(["research-projects", "steer", P1, "--withdraw", NOTE, *argv], capsys)


def test_withdraw_sends_the_delete_and_says_so(server, capsys) -> None:
    rc, out, err = _withdraw(server, capsys, 200, _steering())
    assert rc == 0
    assert "Withdrew the steering note" in err
    assert [r.method for r in server.requests][-1] == "DELETE"
    assert str(server.requests[-1].url).endswith(f"/steering/{NOTE}")
    assert out == ""


def test_withdraw_json_emits_the_withdrawn_note(server, capsys) -> None:
    rc, out, _ = _withdraw(server, capsys, 200, _steering(), "--json")
    assert rc == 0
    assert json.loads(out)["id"] == _steering()["id"]


def test_withdraw_409_prints_the_servers_sentence(server, capsys) -> None:
    detail = "A run has already read that note."
    rc, _, err = _withdraw(server, capsys, 409, {"detail": detail}, "--json")
    assert rc == 1
    assert _error(err)["message"] == detail
    assert _error(err)["status"] == 409


def test_withdraw_404_is_no_such_project(server, capsys) -> None:
    rc, _, err = _withdraw(server, capsys, 404, {"detail": "No such research project."}, "--json")
    assert rc == 1
    assert _error(err)["message"] == "No such research project."
    assert _error(err)["status"] == 404


def test_withdraw_403_in_a_personal_project_prints_the_sentence(server, capsys) -> None:
    rc, _, err = _withdraw(server, capsys, 403, {"detail": "Not yours."}, "--json")
    assert rc == 1
    assert _error(err)["message"] == "Not yours."


def test_withdraw_with_text_or_question_is_a_usage_error(server, capsys) -> None:
    for extra in (["words"], ["--question", "q1"]):
        rc, out, err = _run(
            ["research-projects", "steer", P1, *extra, "--withdraw", NOTE, "--json"], capsys
        )
        assert (rc, out) == (2, "")
        assert _error(err)["code"] == "usage"
    assert not server.requests


def test_withdraw_needs_a_uuid(server, capsys) -> None:
    rc, out, err = _run(["research-projects", "steer", P1, "--withdraw", "nope", "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert not server.requests


# --- run, without --wait ---------------------------------------------------


def test_run_prints_the_receipt_and_does_not_wait(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(202, json=_receipt())
    rc, out, err = _run(["research-projects", "run", "robot-vacuums"], capsys)
    assert rc == 0
    assert out.strip() == RUN
    assert f"Queued run {RUN} for robot-vacuums." in err
    assert "pepper research-projects show robot-vacuums" in err
    assert [r.method for r in server.requests].count("POST") == 1


def test_run_json_is_the_receipt(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(202, json=_receipt())
    rc, out, err = _run(["research-projects", "run", P1, "--json"], capsys)
    assert (rc, err) == (0, "")
    assert json.loads(out) == _receipt()


def test_run_while_one_is_in_flight_prints_it_and_exits_0(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(
        409, json={"detail": "a run is already in flight", "run_id": RUN.upper()}
    )
    server.routes[f"{BASE}/{P1}/runs/{RUN}"] = _json(_run_detail("running"))
    rc, out, err = _run(["research-projects", "run", "robot-vacuums"], capsys)
    assert rc == 0
    assert f"A run of robot-vacuums is already running ({RUN}); not starting another." in err
    assert out.strip() == RUN
    rc, out, err = _run(["research-projects", "run", P1, "--json"], capsys)
    assert (rc, err) == (0, "")
    assert json.loads(out)["status"] == "running"
    assert [r.method for r in server.requests].count("POST") == 2  # one per invocation


def test_run_a_409_without_a_run_id_is_a_conflict(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(
        409, json={"detail": "the project is paused"}
    )
    rc, out, err = _run(["research-projects", "run", P1, "--json"], capsys)
    assert (rc, out) == (1, "")
    assert _error(err) == {
        "code": "conflict",
        "status": 409,
        "message": "the project is paused",
    }


def test_run_yes_is_accepted_and_changes_nothing(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(202, json=_receipt())
    rc, _, _ = _run(["research-projects", "run", P1, "--yes"], capsys)
    assert rc == 0


def test_run_a_malformed_receipt_is_a_clear_error(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(
        202, json={k: v for k, v in _receipt().items() if k != "run_id"}
    )
    rc, out, err = _run(["research-projects", "run", P1, "--json"], capsys)
    assert (rc, out) == (1, "")
    assert "ResearchRunReceipt has no 'run_id'" in _error(err)["message"]


@pytest.mark.parametrize(
    "flags",
    [
        ["--timeout", "5"],
        ["--wait", "--timeout", "-1"],
        ["--wait", "--timeout", "nan"],
        ["--wait", "--timeout", "inf"],
        ["--wait", "--timeout", "Infinity"],
    ],
)
def test_run_timeout_needs_wait_and_a_sane_value(server, capsys, flags) -> None:
    rc, out, err = _run(["research-projects", "run", P1, *flags, "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert not server.requests


# --- run --wait ------------------------------------------------------------


class _Clock:
    """A fake clock: ``sleep`` advances it, and the gaps it was asked for are recorded."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def monotonic(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(cli, "_sleep", c.sleep)
    monkeypatch.setattr(cli, "_monotonic", c.monotonic)
    return c


def _wait_routes(server, *polls: httpx.Response) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(202, json=_receipt())
    server.routes[f"{BASE}/{P1}/runs/{RUN}"] = list(polls)


def _poll(status: str, **over) -> httpx.Response:
    return _json(_run_detail(status, **over))


def test_wait_polls_to_success_and_prints_one_json_document(server, capsys, clock) -> None:
    done = {"finished_at": "2026-10-20T10:03:17+00:00"}
    _wait_routes(server, _poll("queued"), _poll("running"), _poll("succeeded", **done))
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert (rc, err) == (0, "")
    body = json.loads(out)  # exactly one document, nothing before it
    assert body["status"] == "succeeded"
    assert [r.method for r in server.requests].count("POST") == 1


def test_wait_polls_at_2s_growing_by_half_to_15s_and_resets_on_a_change(
    server, capsys, clock
) -> None:
    statuses = ["queued"] * 6 + ["running"] * 2 + ["succeeded"]
    _wait_routes(server, *[_poll(s) for s in statuses])
    rc, _, _ = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert rc == 0
    # Six polls still queued: 2, then x1.5 each time to the 15 s cap. The seventh answers
    # "running" (that change resets the gap), so the next two sleeps are 2 and 3.
    assert clock.slept == pytest.approx([2, 3, 4.5, 6.75, 10.125, 15, 15, 2, 3])


def test_wait_a_retry_after_overrides_the_gap(server, capsys, clock) -> None:
    _wait_routes(
        server,
        httpx.Response(200, json=_run_detail("running"), headers={"Retry-After": "7"}),
        _poll("succeeded"),
    )
    _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert clock.slept == [2, 7]


def test_wait_a_retry_after_date_is_the_delay_until_then(
    server, capsys, clock, monkeypatch
) -> None:
    now = dt.datetime(2026, 10, 20, 10, 0, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(api_client, "_utcnow", lambda: now)
    _wait_routes(
        server,
        httpx.Response(
            503,
            json={"detail": "busy"},
            headers={"Retry-After": "Tue, 20 Oct 2026 10:00:30 GMT"},
        ),
        _poll("succeeded"),
    )
    rc, _, _ = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert rc == 0
    assert clock.slept == [2, 30]


@pytest.mark.parametrize(
    ("header", "seconds"),
    [
        ("7", 7.0),
        ("0", 0.0),
        ("Tue, 20 Oct 2026 10:01:00 GMT", 60.0),
        ("Tuesday, 20-Oct-26 10:01:00 GMT", 60.0),  # RFC 850, still valid to receive
        ("Tue Oct 20 10:01:00 2026", 60.0),  # asctime
        ("Tue, 20 Oct 2026 09:59:00 GMT", 0.0),  # already past: retry now, never negative
        ("-3", None),
        ("nan", None),
        ("inf", None),
        ("soon", None),
        ("", None),
    ],
)
def test_retry_after_reads_seconds_and_http_dates(monkeypatch, header, seconds) -> None:
    now = dt.datetime(2026, 10, 20, 10, 0, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(api_client, "_utcnow", lambda: now)
    headers = {"Retry-After": header} if header else {}
    assert api_client._retry_after(httpx.Response(503, headers=headers)) == seconds


def test_wait_human_output_has_progress_on_stderr_and_whats_new_on_stdout(
    server, capsys, clock
) -> None:
    iteration_id = "00000000-0000-0000-0000-00000000f001"
    _wait_routes(
        server,
        _poll("running"),
        _poll(
            "succeeded",
            finished_at="2026-10-20T10:03:17+00:00",
            changelog=[
                {
                    "day": "2026-10-20",
                    "text": "Two new candidates under $450",
                    "evidence_ids": [],
                    "iteration_id": iteration_id,
                }
            ],
        ),
    )
    rc, out, err = _run(["research-projects", "run", "robot-vacuums", "--wait"], capsys)
    assert rc == 0
    assert out.splitlines() == [
        f"Run {RUN} succeeded in 3m12s (3m17s since queued).",
        "What's new",
        "  2026-10-20  Two new candidates under $450",
    ]
    lines = err.splitlines()
    assert lines[0].startswith("Queued run")
    assert [ln.split(" ")[0] for ln in lines[1:]] == ["queued", "running"]  # one line per change
    assert all(ln.endswith(" waited)") for ln in lines[1:])  # time since the wait began


def test_wait_without_changelog_entries_points_at_the_report(server, capsys, clock) -> None:
    _wait_routes(server, _poll("succeeded", finished_at="2026-10-20T10:00:45+00:00"))
    _, out, _ = _run(["research-projects", "run", "robot-vacuums", "--wait"], capsys)
    assert out.splitlines() == [
        f"Run {RUN} succeeded in 40s (45s since queued).",
        "Read the report: pepper research-projects show robot-vacuums --report",
    ]


@pytest.mark.parametrize("status", ["error", "interrupted"])
def test_wait_a_failed_run_is_run_failed_with_the_receipt_on_stdout(
    server, capsys, clock, status
) -> None:
    _wait_routes(server, _poll("running"), _poll(status, error="page fetch failed"))
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert rc == 1
    assert json.loads(out)["status"] == status  # the same document as a success
    assert _error(err) == {
        "code": "run_failed",
        "status": None,
        "message": f"run {RUN} ended {status}: page fetch failed",
    }


def test_wait_times_out_with_exit_4_and_the_last_receipt(server, capsys, clock) -> None:
    _wait_routes(server, _poll("queued"), _poll("running"))
    rc, out, err = _run(
        ["research-projects", "run", "robot-vacuums", "--wait", "--timeout", "1", "--json"], capsys
    )
    assert rc == 4
    body = json.loads(out)
    assert (body["id"], body["status"]) == (RUN, "queued")  # the last receipt seen
    error = _error(err)
    assert error["code"] == "timeout"
    assert RUN in error["message"]
    assert "pepper research-projects show robot-vacuums" in error["message"]
    assert "runs robot-vacuums" not in error["message"]  # never `runs` while it is unfinished


def test_wait_timeout_keeps_the_last_status_seen(server, capsys, clock) -> None:
    _wait_routes(server, _poll("running"))
    rc, out, _err = _run(
        ["research-projects", "run", P1, "--wait", "--timeout", "5", "--json"], capsys
    )
    assert rc == 4
    assert json.loads(out)["status"] == "running"
    assert clock.now == 1005.0  # the last sleep was cut to the time left


def test_wait_timeout_in_human_mode(server, capsys, clock) -> None:
    _wait_routes(server, _poll("running"))
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--timeout", "3"], capsys)
    assert rc == 4
    assert out.strip() == f"Run {RUN} is still running."
    assert "stopped waiting after 3s" in err


def test_wait_timeout_0_has_no_bound(server, capsys, clock) -> None:
    _wait_routes(server, *([_poll("running")] * 400), _poll("succeeded"))
    rc, _, _ = _run(["research-projects", "run", P1, "--wait", "--timeout", "0", "--json"], capsys)
    assert rc == 0
    assert sum(clock.slept) > 900  # past the default bound


def test_wait_ctrl_c_stops_waiting_without_cancelling(server, capsys, monkeypatch) -> None:
    _wait_routes(server, _poll("running"))

    def interrupt(_seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_sleep", interrupt)
    rc, out, err = _run(["research-projects", "run", "robot-vacuums", "--wait"], capsys)
    assert (rc, out) == (130, "")
    assert "still running — check 'pepper research-projects show robot-vacuums'" in err
    assert [r.method for r in server.requests].count("POST") == 1
    assert not [r for r in server.requests if r.method in {"DELETE", "PUT", "PATCH"}]


def test_wait_ctrl_c_in_json_mode_is_a_timeout_line_and_empty_stdout(
    server, capsys, monkeypatch
) -> None:
    _wait_routes(server, _poll("running"))
    monkeypatch.setattr(cli, "_sleep", lambda _s: (_ for _ in ()).throw(KeyboardInterrupt))
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert (rc, out) == (130, "")
    assert _error(err)["code"] == "timeout"


def test_wait_retries_a_5xx_and_a_dropped_connection(server, capsys, clock) -> None:
    def dropped(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("reset", request=request)

    _wait_routes(server, httpx.Response(503, json={"detail": "busy"}), dropped, _poll("succeeded"))
    rc, out, _ = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert rc == 0
    assert json.loads(out)["status"] == "succeeded"


@pytest.mark.parametrize("status", [401, 403, 404])
def test_wait_a_client_error_while_polling_ends_through_the_normal_path(
    server, capsys, clock, status
) -> None:
    _wait_routes(server, httpx.Response(status, json={"detail": "nope"}))
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert (rc, out) == (1, "")
    assert _error(err)["status"] == status


def test_wait_attaches_to_a_run_in_flight_without_a_second_post(server, capsys, clock) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(
        409, json={"detail": "in flight", "run_id": RUN}
    )
    server.routes[f"{BASE}/{P1}/runs/{RUN}"] = [
        _poll("running"),  # the lookup after the 409
        _poll("running"),
        _poll("succeeded"),
    ]
    rc, _out, err = _run(["research-projects", "run", "robot-vacuums", "--wait"], capsys)
    assert rc == 0
    assert (
        f"A run of robot-vacuums is already in flight ({RUN}); waiting on it instead of starting "
        "another." in " ".join(err.split())
    )
    assert [r.method for r in server.requests].count("POST") == 1


def test_wait_on_an_attached_run_that_failed_exits_1(server, capsys, clock) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(
        409, json={"detail": "in flight", "run_id": RUN}
    )
    server.routes[f"{BASE}/{P1}/runs/{RUN}"] = _poll("error", error="boom")
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert rc == 1
    assert json.loads(out)["status"] == "error"
    assert _error(err)["code"] == "run_failed"


def _attach_routes(server, *polls) -> None:
    server.routes[f"POST {BASE}/{P1}/runs"] = httpx.Response(
        409, json={"detail": "in flight", "run_id": RUN}
    )
    server.routes[f"{BASE}/{P1}/runs/{RUN}"] = list(polls)


def _dropped(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("reset", request=request)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(503, json={"detail": "busy"}),
        httpx.Response(429, json={"detail": "slow down"}),
        _dropped,
    ],
    ids=["503", "429", "dropped"],
)
def test_wait_retries_the_lookup_of_an_attached_run(server, capsys, clock, failure) -> None:
    _attach_routes(server, failure, _poll("running"), _poll("succeeded"))
    rc, out, err = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert (rc, err) == (0, "")
    assert json.loads(out)["status"] == "succeeded"
    assert [r.method for r in server.requests].count("POST") == 1


def test_wait_honours_retry_after_on_the_lookup_of_an_attached_run(server, capsys, clock) -> None:
    _attach_routes(
        server,
        httpx.Response(200, json=_run_detail("running"), headers={"Retry-After": "7"}),
        _poll("succeeded"),
    )
    rc, _, _ = _run(["research-projects", "run", P1, "--wait", "--json"], capsys)
    assert rc == 0
    assert clock.slept == [7]  # the lookup is not slept before, and its Retry-After wins


def test_wait_an_attached_run_that_never_answers_times_out_with_empty_stdout(
    server, capsys, clock
) -> None:
    _attach_routes(server, httpx.Response(503, json={"detail": "busy"}))
    rc, out, err = _run(
        ["research-projects", "run", P1, "--wait", "--timeout", "5", "--json"], capsys
    )
    assert (rc, out) == (4, "")  # no receipt was ever seen, so there is none to print
    error = _error(err)
    assert error["code"] == "timeout"
    assert RUN in error["message"]


def _timeouts(server) -> list[float]:
    return [
        r.extensions["timeout"]["read"]
        for r in server.requests
        if r.method == "GET" and r.url.path.endswith(f"/runs/{RUN}")
    ]


def test_wait_bounds_each_poll_request_by_the_time_left(server, capsys, clock) -> None:
    _wait_routes(server, _poll("running"))
    rc, _, _ = _run(["research-projects", "run", P1, "--wait", "--timeout", "10", "--json"], capsys)
    assert rc == 4
    # Polls at 2 s, 4 s ("queued" -> "running" reset the gap) and 7 s, then one at the deadline:
    # each request may take only the time left, and the one at the deadline gets the floor.
    assert _timeouts(server) == pytest.approx([8, 6, 3, cli._WAIT_MIN_REQUEST_TIMEOUT])


def test_wait_without_a_bound_polls_with_the_normal_request_timeout(server, capsys, clock) -> None:
    _wait_routes(server, _poll("running"), _poll("succeeded"))
    rc, _, _ = _run(["research-projects", "run", P1, "--wait", "--timeout", "0", "--json"], capsys)
    assert rc == 0
    assert _timeouts(server) == [5.0, 5.0]  # the test client's own (httpx's default)


def test_wait_a_poll_that_times_out_at_the_deadline_is_a_wait_timeout(
    server, capsys, clock
) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        clock.now += request.extensions["timeout"]["read"]
        raise httpx.ReadTimeout("slow", request=request)

    _wait_routes(server, _poll("running"), slow)
    rc, out, err = _run(
        ["research-projects", "run", P1, "--wait", "--timeout", "3", "--json"], capsys
    )
    assert rc == 4
    assert json.loads(out)["status"] == "running"
    assert _error(err)["code"] == "timeout"
    assert clock.now <= 1003.0 + cli._WAIT_MIN_REQUEST_TIMEOUT


def test_wait_bounds_the_whole_poll_not_just_each_phase(server, capsys, clock, monkeypatch) -> None:
    # httpx's timeouts bound each phase (and not DNS at all), so a poll that keeps trickling
    # could outlast them; the wait gives up on the whole call once the time left is gone.
    monkeypatch.setattr(cli, "_WAIT_MIN_REQUEST_TIMEOUT", 0.05)
    release = threading.Event()

    def hung(request: httpx.Request) -> httpx.Response:
        release.wait(10)
        return _json(_run_detail("succeeded"))

    _wait_routes(server, _poll("running"), hung)
    began = time.monotonic()
    try:
        rc, out, err = _run(
            ["research-projects", "run", P1, "--wait", "--timeout", "3", "--json"], capsys
        )
    finally:
        release.set()
    assert time.monotonic() - began < 5  # nowhere near the hung request's 10 s
    assert rc == 4
    assert json.loads(out)["status"] == "running"
    assert _error(err)["code"] == "timeout"


# --- research-items take and reconsider ------------------------------------


def _marked(server, verb: str, item: dict, **over) -> None:
    server.routes[f"POST {BASE}/{P1}/items/{item['id']}/{verb}"] = _json({**item, **over})


def test_take_by_number_marks_the_item(server, capsys) -> None:
    items = [_item(1), _item(2, state="delivered")]
    _items_route(server, items)
    _marked(server, "take", items[1], state="taken")
    _run(["research-items", "list", "--project", P1], capsys)
    rc, out, err = _run(["research-items", "take", "--project", P1, "2"], capsys)
    assert rc == 0
    assert "Marked 'Item 2' taken." in err
    assert _writes(server)[0].url.path == f"{BASE}/{P1}/items/{items[1]['id']}/take"
    rc, out, _ = _run(["research-items", "take", "--project", P1, "2", "--json"], capsys)
    assert json.loads(out)["state"] == "taken"  # J5


def test_reconsider_sends_the_reason_as_given(server, capsys) -> None:
    item = _item(1, state="rejected")
    _items_route(server, [item])
    _marked(server, "reconsider", item, state="candidate")
    _run(["research-items", "list", "--project", P1], capsys)
    rc, _, err = _run(
        ["research-items", "reconsider", "--project", P1, "1", "--reason", "price dropped"], capsys
    )
    assert rc == 0
    assert "'Item 1' is a candidate again." in err
    assert _sent(_writes(server)[0]) == {"reason": "price dropped"}


def test_reconsider_without_a_reason_is_the_servers_refusal(server, capsys) -> None:
    item = _item(1, state="rejected")
    server.routes[f"POST {BASE}/{P1}/items/{item['id']}/reconsider"] = httpx.Response(
        422, json={"detail": "reconsidering a rejection needs a `reason`."}
    )
    rc, out, err = _run(
        ["research-items", "reconsider", "--project", P1, item["id"], "--json"], capsys
    )
    assert (rc, out) == (1, "")
    assert _sent(_writes(server)[0]) == {"reason": ""}
    assert _error(err)["code"] == "validation"


def test_take_a_refused_transition_prints_the_servers_sentence(server, capsys) -> None:
    item = _item(1)
    server.routes[f"POST {BASE}/{P1}/items/{item['id']}/take"] = httpx.Response(
        409, json={"detail": "only a delivered item can be taken"}
    )
    rc, _, err = _run(["research-items", "take", "--project", P1, item["id"], "--json"], capsys)
    assert rc == 1
    assert _error(err)["message"] == "only a delivered item can be taken"


@pytest.mark.parametrize("verb", ["take", "reconsider"])
def test_a_number_from_another_projects_listing_is_refused_by_the_writes(
    server, capsys, verb
) -> None:
    _items_route(server, [_item(1)])
    _run(["research-items", "list", "--project", P1], capsys)
    server.requests.clear()
    rc, out, err = _run(["research-items", verb, "--project", P2, "1", "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["message"].startswith(ANOTHER)
    assert not server.requests  # nothing was written to the wrong ledger


@pytest.mark.parametrize("verb", ["take", "reconsider"])
def test_an_item_id_in_any_case_passes_straight_through_lowercased(server, capsys, verb) -> None:
    item = _item(1, id="0000000a-0000-0000-0000-00000000e000")
    _marked(server, verb, item)
    rc, _, _ = _run(
        ["research-items", verb, "--project", P1.upper(), item["id"].upper(), "--json"], capsys
    )
    assert rc == 0
    assert _writes(server)[0].url.path == f"{BASE}/{P1}/items/{item['id']}/{verb}"


# --- errors shared by the writes -------------------------------------------


_WRITES = [
    (["research-projects", "create", "x", "--file", "-"], "POST", BASE),
    (["research-projects", "edit", P1, "--file", "-"], "PATCH", f"{BASE}/{P1}"),
    (["research-projects", "edit", P1, "--filter", "f"], "PUT", f"{BASE}/{P1}/filters"),
    (["research-projects", "edit", P1, "--clear", "schedule"], "DELETE", f"{BASE}/{P1}/schedule"),
    (["research-projects", "run", P1], "POST", f"{BASE}/{P1}/runs"),
    (["research-projects", "steer", P1, "go"], "POST", f"{BASE}/{P1}/steering"),
    (["research-projects", "pause", P1], "POST", f"{BASE}/{P1}/pause"),
    (["research-projects", "resume", P1], "POST", f"{BASE}/{P1}/resume"),
    (
        ["research-items", "take", "--project", P1, _item(1)["id"]],
        "POST",
        f"{BASE}/{P1}/items/{_item(1)['id']}/take",
    ),
    (
        ["research-items", "reconsider", "--project", P1, _item(1)["id"]],
        "POST",
        f"{BASE}/{P1}/items/{_item(1)['id']}/reconsider",
    ),
]


@pytest.mark.parametrize(("argv", "method", "path"), _WRITES)
@pytest.mark.parametrize("as_json", [False, True])
def test_every_write_says_when_research_projects_are_switched_off(
    server, capsys, monkeypatch, argv, method, path, as_json
) -> None:
    _stdin(monkeypatch, "body")
    server.routes[f"{method} {path}"] = httpx.Response(
        403, json={"detail": "off", "code": "research_projects_disabled"}
    )
    rc, out, err = _run([*argv, *(["--json"] if as_json else [])], capsys)
    assert (rc, out) == (1, "")
    message = "Research projects are not enabled on this Pepper server."
    if as_json:
        assert _error(err) == {"code": "forbidden", "status": 403, "message": message}
    else:
        assert message in err


@pytest.mark.parametrize(("argv", "method", "path"), _WRITES)
def test_every_write_reports_a_project_that_is_not_yours_as_not_found(
    server, capsys, monkeypatch, argv, method, path
) -> None:
    _stdin(monkeypatch, "body")
    server.routes[f"{method} {path}"] = httpx.Response(
        404, json={"detail": "no such research project"}
    )
    rc, out, err = _run([*argv, "--json"], capsys)
    assert (rc, out) == (1, "")
    assert _error(err)["code"] == "not_found"


@pytest.mark.parametrize("argv", [w[0] for w in _WRITES if P1 in w[0] or "--project" in w[0]])
def test_the_writes_resolve_a_project_by_name_prefix_and_say_so_when_it_is_unknown(
    server, capsys, monkeypatch, argv
) -> None:
    _stdin(monkeypatch, "body")
    argv = [("nothing-like-it" if a == P1 else a) for a in argv]
    rc, out, err = _run([*argv, "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "not_found"
    assert not _writes(server)


# ---------------------------------------------------------------------------
# edit: schedules (planning/research-projects.md section 7)

SCHEDULE = f"{BASE}/{P1}/schedule"
TASK = "00000000-0000-0000-0000-0000000000c1"
TASK_PATH = f"/api/v1/scheduled-tasks/{TASK}"
CRON = "0 9 * * 0"


def _scheduled(**over) -> dict:
    schedule = {"cron": CRON, "timezone": "America/Los_Angeles", "active": True}
    return _detail(**{"scheduled_task_id": TASK, "schedule": schedule, **over})


def _manual_only(server) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail())


def _no_editor(monkeypatch) -> None:
    def boom(initial: str) -> str | None:
        raise AssertionError("the editor must not open for a schedule edit")

    monkeypatch.setattr(cli, "_open_in_editor", boom)


def test_enable_confirms_with_the_cron_and_the_zone_then_posts(
    server, capsys, tty, monkeypatch
) -> None:
    _no_editor(monkeypatch)
    _manual_only(server)
    server.routes[f"POST {SCHEDULE}"] = httpx.Response(201, json=_scheduled())
    asked: list[str] = []
    monkeypatch.setattr(cli, "_prompt", lambda text: asked.append(text) or "y")
    rc, _, err = _run(
        [
            "research-projects",
            "edit",
            "robot-vacuums",
            "--cron",
            CRON,
            "--timezone",
            "Europe/Paris",
        ],
        capsys,
    )
    assert rc == 0
    (question,) = asked
    assert "robot-vacuums" in question
    assert f"'{CRON}'" in question
    assert "(Europe/Paris)" in question
    assert question.rstrip().endswith("[y/N]")
    (write,) = _writes(server)
    assert write.url.path == SCHEDULE
    assert _sent(write) == {"cron": CRON, "timezone": "Europe/Paris"}
    # What the server echoes back is what the person is told.
    assert f"'{CRON}' (America/Los_Angeles)" in err


def test_enable_without_a_zone_says_it_is_the_profile_zone_and_sends_none(
    server, capsys, tty, monkeypatch
) -> None:
    _manual_only(server)
    server.routes[f"POST {SCHEDULE}"] = httpx.Response(201, json=_scheduled())
    asked: list[str] = []
    monkeypatch.setattr(cli, "_prompt", lambda text: asked.append(text) or "yes")
    rc, _, _ = _run(["research-projects", "edit", P1, "--cron", CRON], capsys)
    assert rc == 0
    assert "(your profile timezone)" in asked[0]
    assert _sent(_writes(server)[0]) == {"cron": CRON}


def test_enable_declined_sends_nothing(server, capsys, tty, monkeypatch) -> None:
    _manual_only(server)
    monkeypatch.setattr(cli, "_prompt", lambda text: "n")
    rc, _, err = _run(["research-projects", "edit", P1, "--cron", CRON], capsys)
    assert rc == 0
    assert "Aborted." in err
    assert not _writes(server)


def test_a_declined_enable_does_not_apply_the_rest_of_the_edit(
    server, capsys, tty, monkeypatch
) -> None:
    _manual_only(server)
    _stdin(monkeypatch, "New brief")
    monkeypatch.setattr(cli, "_prompt", lambda text: "n")
    rc, _, _ = _run(["research-projects", "edit", P1, "--file", "-", "--cron", CRON], capsys)
    assert rc == 0
    assert not _writes(server)


@pytest.mark.parametrize("as_json", [False, True])
def test_enable_without_a_terminal_or_yes_is_a_usage_error_with_no_write(
    server, capsys, monkeypatch, as_json
) -> None:
    _manual_only(server)
    _stdin(monkeypatch, "New brief")
    argv = ["research-projects", "edit", P1, "--file", "-", "--cron", CRON]
    rc, out, err = _run([*argv, "--json"] if as_json else argv, capsys)
    assert (rc, out) == (2, "")
    assert "pass --yes" in (_error(err)["message"] if as_json else err)
    if as_json:
        assert _error(err)["code"] == "usage"
    assert not _writes(server)


def test_enable_json_never_prompts_even_on_a_terminal(server, capsys, tty, monkeypatch) -> None:
    _manual_only(server)

    def boom(text: str) -> str:
        raise AssertionError("JSON mode never prompts")

    monkeypatch.setattr(cli, "_prompt", boom)
    rc, out, err = _run(["research-projects", "edit", P1, "--cron", CRON, "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert not _writes(server)


def test_enable_with_yes_posts_without_a_terminal_and_answers_the_project(
    server, capsys, monkeypatch
) -> None:
    _no_editor(monkeypatch)
    _manual_only(server)
    server.routes[f"POST {SCHEDULE}"] = httpx.Response(201, json=_scheduled())
    rc, out, _ = _run(["research-projects", "edit", P1, "--cron", CRON, "--yes", "--json"], capsys)
    assert rc == 0
    assert json.loads(out)["schedule"]["timezone"] == "America/Los_Angeles"
    assert [w.method for w in _writes(server)] == ["POST"]


def test_changing_a_schedule_patches_the_task_without_a_prompt(server, capsys, monkeypatch) -> None:
    server.routes[f"{BASE}/{P1}"] = [
        _json(_scheduled()),
        _json(_scheduled(schedule={"cron": "0 7 * * 1", "timezone": "UTC", "active": True})),
    ]
    server.routes[f"PATCH {TASK_PATH}"] = _json({"id": TASK})
    rc, out, _ = _run(
        ["research-projects", "edit", P1, "--cron", "0 7 * * 1", "--timezone", "UTC", "--json"],
        capsys,
    )
    assert rc == 0  # no terminal and no --yes: a change does not prompt (decision D)
    (write,) = _writes(server)
    assert write.url.path == TASK_PATH
    assert _sent(write) == {"cron": "0 7 * * 1", "timezone": "UTC"}
    assert json.loads(out)["schedule"]["cron"] == "0 7 * * 1"  # the project, read back


def test_changing_only_the_cron_sends_no_timezone(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = [  # read before the write, then read back after it
        _json(_scheduled()),
        _json(
            _scheduled(
                schedule={"cron": "0 7 * * 1", "timezone": "America/Los_Angeles", "active": True}
            )
        ),
    ]
    server.routes[f"PATCH {TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(["research-projects", "edit", P1, "--cron", "0 7 * * 1"], capsys)
    assert rc == 0
    assert _sent(_writes(server)[0]) == {"cron": "0 7 * * 1"}
    assert "Changed the schedule" in err


def test_resending_the_same_cron_says_the_schedule_is_unchanged(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_scheduled())
    server.routes[f"PATCH {TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(["research-projects", "edit", P1, "--cron", CRON], capsys)
    assert rc == 0
    assert err == f"The schedule of 'robot-vacuums' is unchanged: '{CRON}' (America/Los_Angeles).\n"


def test_room_resending_cron_with_a_topic_says_cron_and_zone_are_unchanged(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_scheduled())
    room.routes[f"PATCH {ROOM_TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", TOPIC, "--yes"],
        capsys,
    )
    assert rc == 0, err
    assert "Changed the schedule" not in err
    assert "are unchanged" in err
    assert f"'{CRON}' (America/Los_Angeles)" in err


def test_skill_not_granted_hint_is_on_its_own_line(room, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    room.routes[f"POST {RB}"] = httpx.Response(
        422, json={"detail": "a room owner can grant it", "code": "skill_not_granted"}
    )
    rc, _, err = _run(
        ["research-projects", "create", "--room", G, "x", "--file", "-", "--yes"], capsys
    )
    assert rc == 1
    lines = err.splitlines()
    assert any(ln.startswith("Grant it with: pepper skills share web-research") for ln in lines)
    assert "grant it Grant it" not in err


def test_create_run_hint_is_not_wrapped_mid_command(server, capsys, tmp_path) -> None:
    name = "a-very-long-research-project-name-that-pushes-the-hint-past-the-width"
    brief = tmp_path / "brief.md"
    brief.write_text("Robot vacuums.\n", encoding="utf-8")
    server.routes[f"POST {BASE}"] = httpx.Response(201, json=_detail(name=name))
    rc, _, err = _run(["research-projects", "create", name, "--file", str(brief)], capsys)
    assert rc == 0
    assert f"pepper research-projects run {name}" in err


def test_a_refused_cron_is_the_servers_sentence(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_scheduled())
    server.routes[f"PATCH {TASK_PATH}"] = httpx.Response(422, json={"detail": "bad cron: nope"})
    rc, out, err = _run(["research-projects", "edit", P1, "--cron", "nope", "--json"], capsys)
    assert (rc, out) == (1, "")
    assert _error(err)["code"] == "validation"
    assert "bad cron: nope" in _error(err)["message"]


def test_a_lost_race_to_enable_follows_the_pointer_to_the_task(server, capsys, monkeypatch) -> None:
    # Another client scheduled it between the read and the POST: the 409 names the task.
    _manual_only(server)
    server.routes[f"POST {SCHEDULE}"] = httpx.Response(
        409, json={"detail": "already has a schedule", "scheduled_task_id": TASK}
    )
    server.routes[f"PATCH {TASK_PATH}"] = _json({"id": TASK})
    rc, _, _ = _run(["research-projects", "edit", P1, "--cron", CRON, "--yes"], capsys)
    assert rc == 0
    assert [(w.method, w.url.path) for w in _writes(server)] == [
        ("POST", SCHEDULE),
        ("PATCH", TASK_PATH),
    ]
    assert _sent(_writes(server)[1]) == {"cron": CRON}


def test_an_already_scheduled_409_without_a_task_id_is_a_conflict(server, capsys) -> None:
    _manual_only(server)
    server.routes[f"POST {SCHEDULE}"] = httpx.Response(409, json={"detail": "project is paused"})
    rc, out, err = _run(
        ["research-projects", "edit", P1, "--cron", CRON, "--yes", "--json"], capsys
    )
    assert (rc, out) == (1, "")
    assert _error(err)["code"] == "conflict"
    assert "project is paused" in _error(err)["message"]


def test_clear_schedule_deletes_without_a_prompt_and_answers_the_project(
    server, capsys, monkeypatch
) -> None:
    _no_editor(monkeypatch)
    server.routes[f"DELETE {SCHEDULE}"] = _json(_detail())
    rc, out, _ = _run(["research-projects", "edit", P1, "--clear", "schedule", "--json"], capsys)
    assert rc == 0  # stops spend and can be undone: no terminal, no --yes, still fine
    (write,) = _writes(server)
    assert (write.method, write.url.path) == ("DELETE", SCHEDULE)
    assert json.loads(out)["scheduled_task_id"] is None
    assert not [r for r in server.requests if r.method == "GET" and r.url.path == f"{BASE}/{P1}"]


def test_clear_schedule_says_the_history_is_kept(server, capsys) -> None:
    server.routes[f"DELETE {SCHEDULE}"] = _json(_detail())
    rc, _, err = _run(["research-projects", "edit", P1, "--clear", "schedule"], capsys)
    assert rc == 0
    assert "Turned off the schedule" in err
    assert "history is kept" in err


@pytest.mark.parametrize(
    "detail",
    [
        "Nothing changed: a scheduled run is in progress; try again when it finishes.",
        (
            "Nothing changed: the schedule of research project 'robot-vacuums' changed while it "
            "was being detached; read the project again and retry."
        ),
        "Nothing changed: research project 'robot-vacuums' has no schedule.",
    ],
    ids=["lease-running", "changed-while-detaching", "no-schedule"],
)
@pytest.mark.parametrize("as_json", [False, True])
def test_clear_schedule_409s_print_the_servers_sentence(server, capsys, detail, as_json) -> None:
    server.routes[f"DELETE {SCHEDULE}"] = httpx.Response(409, json={"detail": detail})
    argv = ["research-projects", "edit", P1, "--clear", "schedule"]
    rc, out, err = _run([*argv, "--json"] if as_json else argv, capsys)
    assert (rc, out) == (1, "")
    if as_json:
        error = _error(err)
        assert (error["code"], error["status"]) == ("conflict", 409)
        assert detail in error["message"]
    else:
        assert detail in " ".join(err.split())


def test_clear_schedule_with_a_brief_and_filters_is_three_writes_in_order(
    server, capsys, monkeypatch
) -> None:
    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail(brief="B"))
    server.routes[f"DELETE {SCHEDULE}"] = _json(_detail(brief="B", name="after-clear"))
    rc, out, _ = _run(
        [
            "research-projects",
            "edit",
            P1,
            "--file",
            "-",
            "--filter",
            "f",
            "--clear",
            "schedule",
            "--json",
        ],
        capsys,
    )
    assert rc == 0
    assert [w.method for w in _writes(server)] == ["PATCH", "PUT", "DELETE"]
    assert json.loads(out)["name"] == "after-clear"


@pytest.mark.parametrize(
    ("argv", "fragment"),
    [
        (["--timezone", "UTC"], "--timezone needs --cron"),
        (["--cron", CRON, "--clear", "schedule"], "contradict"),
        (["--cron", " "], "--cron needs"),
        (["--cron", CRON, "--timezone", " "], "--timezone needs"),
    ],
    ids=["timezone-alone", "cron-and-clear", "blank-cron", "blank-timezone"],
)
def test_schedule_flag_misuse_is_a_usage_error_before_any_request(
    server, capsys, argv, fragment
) -> None:
    rc, out, err = _run(["research-projects", "edit", P1, *argv, "--yes", "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "usage"
    assert fragment in _error(err)["message"]
    assert not server.requests


def test_filter_with_clear_schedule_is_not_a_contradiction(server, capsys) -> None:
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail())
    server.routes[f"DELETE {SCHEDULE}"] = _json(_detail())
    rc, _, _ = _run(
        ["research-projects", "edit", P1, "--filter", "f", "--clear", "schedule"], capsys
    )
    assert rc == 0


@pytest.mark.parametrize("as_json", [True, False])
def test_brief_applied_but_schedule_refused_says_which_part_applied(
    server, capsys, monkeypatch, as_json
) -> None:
    _stdin(monkeypatch, "B")
    _manual_only(server)
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"POST {SCHEDULE}"] = httpx.Response(422, json={"detail": "bad cron: x"})
    argv = ["research-projects", "edit", P1, "--file", "-", "--cron", "x", "--yes"]
    rc, out, err = _run([*argv, "--json"] if as_json else argv, capsys)
    assert (rc, out) == (1, "")
    message = _error(err)["message"] if as_json else " ".join(err.split())
    assert "brief was updated" in message
    assert "schedule was not changed" in message
    assert "bad cron: x" in message


def test_brief_and_filters_applied_but_schedule_clear_refused_names_both(
    server, capsys, monkeypatch
) -> None:
    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail(brief="B"))
    server.routes[f"DELETE {SCHEDULE}"] = httpx.Response(
        409, json={"detail": "Nothing changed: a scheduled run is in progress; try again."}
    )
    rc, out, err = _run(
        [
            "research-projects",
            "edit",
            P1,
            "--file",
            "-",
            "--filter",
            "f",
            "--clear",
            "schedule",
            "--json",
        ],
        capsys,
    )
    assert (rc, out) == (1, "")
    error = _error(err)
    assert error["code"] == "conflict"
    assert "brief and filters were updated" in error["message"]
    assert "schedule was not changed" in error["message"]
    assert "a scheduled run is in progress" in error["message"]


@pytest.mark.parametrize(
    "failure",
    [
        lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=request)),
        lambda request: httpx.Response(504, json={"detail": "gateway timeout"}),
    ],
    ids=["read-timeout", "504"],
)
def test_brief_applied_but_schedule_unconfirmed_says_so(
    server, capsys, monkeypatch, failure
) -> None:
    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"DELETE {SCHEDULE}"] = failure
    rc, out, err = _run(
        ["research-projects", "edit", P1, "--file", "-", "--clear", "schedule", "--json"], capsys
    )
    assert (rc, out) == (1, "")
    message = _error(err)["message"]
    assert "brief was updated" in message
    assert "schedule change could not be confirmed" in message
    assert "not changed" not in message
    assert f"pepper research-projects show {P1}" in message


def test_brief_applied_but_schedule_unreachable_says_which_part_applied(
    server, capsys, monkeypatch
) -> None:
    def dropped(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("reset", request=request)

    _stdin(monkeypatch, "B")
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"DELETE {SCHEDULE}"] = dropped
    rc, _, err = _run(
        ["research-projects", "edit", P1, "--file", "-", "--clear", "schedule", "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["code"] == "network"
    assert "schedule was not changed" in _error(err)["message"]


def test_a_changed_schedule_whose_read_back_fails_says_it_was_changed(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = [
        _json(_scheduled()),
        httpx.Response(503, json={"detail": "down"}),
    ]
    server.routes[f"PATCH {TASK_PATH}"] = _json({"id": TASK})
    rc, out, err = _run(["research-projects", "edit", P1, "--cron", "0 7 * * 1", "--json"], capsys)
    assert (rc, out) == (1, "")
    message = _error(err)["message"]
    assert "The schedule was updated, but reading the project back failed" in message
    assert f"pepper research-projects show {P1}" in message


@pytest.mark.parametrize("as_json", [True, False])
def test_a_combined_edit_whose_read_back_fails_names_every_saved_part(
    server, capsys, monkeypatch, as_json
) -> None:
    _stdin(monkeypatch, "B")
    server.routes[f"{BASE}/{P1}"] = [
        _json(_scheduled()),
        httpx.Response(503, json={"detail": "down"}),
    ]
    server.routes[f"PATCH {BASE}/{P1}"] = _json(_detail(brief="B"))
    server.routes[f"PUT {BASE}/{P1}/filters"] = _json(_detail(brief="B"))
    server.routes[f"PATCH {TASK_PATH}"] = _json({"id": TASK})
    argv = ["research-projects", "edit", P1, "--file", "-", "--filter", "f", "--cron", "0 7 * * 1"]
    rc, out, err = _run([*argv, "--json"] if as_json else argv, capsys)
    assert (rc, out) == (1, "")
    message = _error(err)["message"] if as_json else " ".join(err.split())
    assert "brief, filters and schedule were updated" in message
    assert "reading the project back failed" in message
    assert "down" in message
    assert f"pepper research-projects show {P1}" in message


@pytest.mark.parametrize("as_json", [False, True])
def test_schedule_writes_say_when_research_projects_are_switched_off(
    server, capsys, as_json
) -> None:
    off = httpx.Response(403, json={"detail": "off", "code": "research_projects_disabled"})
    server.routes[f"DELETE {SCHEDULE}"] = off
    server.routes[f"POST {SCHEDULE}"] = off
    _manual_only(server)
    for flags in (["--clear", "schedule"], ["--cron", CRON, "--yes"]):
        rc, out, err = _run(
            ["research-projects", "edit", P1, *flags, *(["--json"] if as_json else [])], capsys
        )
        assert (rc, out) == (1, "")
        assert "Research projects are not enabled on this Pepper server." in err


# ---------------------------------------------------------------------------
# rooms (planning/research-projects.md §9)

G = "00000000-0000-0000-0000-0000000000a1"
TOPIC = "00000000-0000-0000-0000-0000000000b1"
RB = f"/api/v1/groups/{G}/research-projects"
ROOM_TASK_PATH = f"/api/v1/groups/{G}/scheduled-tasks/{TASK}"
_ROOM_ROW = {
    "group_id": G,
    "display_name": "Trip planning",
    "color": "#ffaa00",
    "sub": "",
    "member_count": 3,
    "archived": False,
    "topics": [
        {"topic_id": TOPIC, "name": "Research", "last_activity_at": "2026-10-01T12:00:00+00:00"}
    ],
}


@pytest.fixture
def room(server):
    """The fake server with a room named 'Trip planning' whose projects are P1 and P2."""
    server.routes["/api/v1/groups"] = _json(
        {"enabled": True, "degraded": False, "total": 1, "archived_total": 0, "groups": [_ROOM_ROW]}
    )
    server.routes[f"/api/v1/groups/{G}/topics"] = _json({"topics": [_ROOM_ROW["topics"][0]]})
    server.routes[RB] = _json(
        {
            "items": [_summary(P1, "robot-vacuums"), _summary(P2, "robot-lawnmowers")],
            "next_before": None,
        }
    )
    return server


def _paths(server) -> list[str]:
    return [r.url.path for r in server.requests]


def test_list_with_room_reads_the_rooms_projects(room, capsys) -> None:
    rc, out, _ = _run(["research-projects", "list", "--room", "trip", "--json"], capsys)
    assert rc == 0
    assert _paths(room)[-1] == RB
    assert BASE not in _paths(room)
    assert [p["name"] for p in json.loads(out)["items"]] == ["robot-vacuums", "robot-lawnmowers"]


def test_a_room_uuid_passes_straight_through(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    rc, out, _ = _run(["research-projects", "show", "--room", G, P1], capsys)
    assert rc == 0
    assert _paths(room) == [f"{RB}/{P1}"]
    assert out.startswith("robot-vacuums")


def test_a_project_name_is_looked_up_in_the_room_only(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    rc, _, _ = _run(["research-projects", "show", "--room", "Trip", "robot-v"], capsys)
    assert rc == 0
    assert BASE not in _paths(room)
    assert _paths(room)[-2:] == [RB, f"{RB}/{P1}"]


def test_a_missing_room_project_name_mentions_the_room(room, capsys) -> None:
    rc, _, err = _run(["research-projects", "show", "--room", G, "nothing-like-it"], capsys)
    assert rc == 2
    assert "no research project named 'nothing-like-it' in that room" in err


def test_an_unknown_room_name_is_not_found_exit_2(room, capsys) -> None:
    rc, out, err = _run(["research-projects", "list", "--room", "nowhere", "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["code"] == "not_found"
    assert RB not in _paths(room)


def test_show_report_and_runs_use_the_room_routes(room, capsys) -> None:
    room.routes[f"{RB}/{P1}/report"] = _json(REPORT)
    room.routes[f"{RB}/{P1}/iterations"] = _json({"items": [_iteration()], "next_before": None})
    room.routes[f"{RB}/{P1}"] = _json(_detail(inflight_run=_INFLIGHT))
    assert _run(["research-projects", "show", "--room", G, P1, "--report"], capsys)[0] == 0
    rc, out, _ = _run(["research-projects", "runs", "--room", G, P1], capsys)
    assert rc == 0 and "queued" in out
    assert _paths(room) == [
        f"{RB}/{P1}/report",
        f"{RB}/{P1}/iterations",
        f"{RB}/{P1}",
        "/api/v1/whoami",
    ]


def test_room_items_are_numbered_per_room_and_project(room, capsys) -> None:
    item = _item(1, state="delivered")
    room.routes[f"{RB}/{P1}/items"] = _json({"items": [item], "next_before": None})
    room.routes[f"POST {RB}/{P1}/items/{item['id']}/take"] = _json({**item, "state": "taken"})
    assert _run(["research-items", "list", "--room", G, "--project", P1], capsys)[0] == 0
    room.requests.clear()
    rc, _, err = _run(["research-items", "take", "--room", G, "--project", P1, "1"], capsys)
    assert rc == 0, err
    assert _writes(room)[0].url.path == f"{RB}/{P1}/items/{item['id']}/take"


@pytest.mark.parametrize("verb", ["show", "take", "reconsider"])
def test_a_number_from_a_personal_listing_is_refused_in_a_room(room, capsys, verb) -> None:
    _items_route(room, [_item(1)])
    _run(["research-items", "list", "--project", P1], capsys)
    room.requests.clear()
    rc, out, err = _run(
        ["research-items", verb, "--room", G, "--project", P1, "1", "--json"], capsys
    )
    assert (rc, out) == (2, "")
    assert _error(err)["message"].startswith(ANOTHER)
    assert not room.requests


def test_a_number_from_a_room_listing_is_refused_without_the_room(room, capsys) -> None:
    room.routes[f"{RB}/{P1}/items"] = _json({"items": [_item(1)], "next_before": None})
    _run(["research-items", "list", "--room", G, "--project", P1], capsys)
    room.requests.clear()
    rc, out, err = _run(["research-items", "take", "--project", P1, "1", "--json"], capsys)
    assert (rc, out) == (2, "")
    assert _error(err)["message"].startswith(ANOTHER)
    assert not room.requests


def _room_listing_then(room, capsys, list_room: str, verb_room: str) -> tuple[int, str]:
    item = _item(1, state="delivered")
    room.routes[f"{RB}/{P1}/items"] = _json({"items": [item], "next_before": None})
    room.routes[f"POST {RB}/{P1}/items/{item['id']}/take"] = _json({**item, "state": "taken"})
    assert _run(["research-items", "list", "--room", list_room, "--project", P1], capsys)[0] == 0
    room.requests.clear()
    rc, _, err = _run(
        ["research-items", "take", "--room", verb_room, "--project", P1, "1", "--json"], capsys
    )
    return rc, err


def test_a_room_uuid_number_matches_whatever_its_case(room, capsys) -> None:
    rc, err = _room_listing_then(room, capsys, G.lower(), G.upper())
    assert rc == 0, err
    assert _writes(room)[0].url.path == f"{RB}/{P1}/items/{_item(1)['id']}/take"


def test_a_number_from_a_room_named_listing_matches_its_uuid(room, capsys) -> None:
    rc, err = _room_listing_then(room, capsys, "trip", G.upper())
    assert rc == 0, err


def test_a_listing_saved_with_an_uppercase_room_id_still_matches(room, capsys) -> None:
    item = _item(1, state="delivered")
    room.routes[f"POST {RB}/{P1}/items/{item['id']}/take"] = _json({**item, "state": "taken"})
    research_view.VIEW.save(
        [research_view.listing_row(item)], {"project_id": P1, "room_id": G.upper()}
    )
    rc, _, err = _run(["research-items", "take", "--room", G, "--project", P1, "1"], capsys)
    assert rc == 0, err


def test_a_number_from_another_room_is_still_refused(room, capsys) -> None:
    other = "00000000-0000-0000-0000-0000000000b2"
    rc, err = _room_listing_then(room, capsys, G, other.upper())
    assert rc == 2
    assert _error(err)["message"].startswith(ANOTHER)
    assert not room.requests


def test_reconsider_in_a_room_sends_the_reason(room, capsys) -> None:
    item = _item(1, state="rejected")
    room.routes[f"POST {RB}/{P1}/items/{item['id']}/reconsider"] = _json(
        {**item, "state": "candidate"}
    )
    rc, _, _ = _run(
        ["research-items", "reconsider", "--room", G, "--project", P1, item["id"], "--reason", "x"],
        capsys,
    )
    assert rc == 0
    assert _sent(_writes(room)[0]) == {"reason": "x"}


# Confirmations (§9.2)


def _expect_prompt(monkeypatch, answer: str = "y") -> list[str]:
    asked: list[str] = []
    monkeypatch.setattr(cli, "_prompt", lambda text: asked.append(text) or answer)
    return asked


def test_room_create_asks_then_posts_to_the_room(room, capsys, tty, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    asked = _expect_prompt(monkeypatch)
    room.routes[f"POST {RB}"] = httpx.Response(201, json=_detail())
    rc, _, err = _run(
        ["research-projects", "create", "--room", G, "robot-vacuums", "--file", "-"], capsys
    )
    assert rc == 0, err
    assert "robot-vacuums" in asked[0] and "every member" in asked[0].lower()
    (write,) = _writes(room)
    assert write.url.path == RB
    assert "--room" in err and "run --room" in err  # the hint finds the same room's project


def test_room_create_declined_sends_nothing(room, capsys, tty, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    _expect_prompt(monkeypatch, "n")
    rc, _, err = _run(
        ["research-projects", "create", "--room", G, "robot-vacuums", "--file", "-"], capsys
    )
    assert rc == 0
    assert "Aborted." in err
    assert not room.requests


def test_a_personal_create_still_does_not_ask(server, capsys, tty, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    monkeypatch.setattr(cli, "_prompt", lambda text: pytest.fail("a personal create asks nothing"))
    server.routes[f"POST {BASE}"] = httpx.Response(201, json=_detail())
    rc, _, _ = _run(["research-projects", "create", "robot-vacuums", "--file", "-"], capsys)
    assert rc == 0


def test_room_create_with_yes_posts_without_a_terminal(room, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    room.routes[f"POST {RB}"] = httpx.Response(201, json=_detail())
    rc, out, _ = _run(
        [
            *["research-projects", "create", "--room", G, "robot-vacuums", "--file", "-", "--yes"],
            *["--skill", "scout", "--json"],
        ],
        capsys,
    )
    assert rc == 0
    assert json.loads(out)["name"] == "robot-vacuums"
    assert _sent(_writes(room)[0])["skill_name"] == "scout"


def test_room_create_skill_not_granted_is_the_servers_sentence(room, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    room.routes[f"POST {RB}"] = httpx.Response(
        422,
        json={"detail": "the room has not been granted that skill", "code": "skill_not_granted"},
    )
    rc, _, err = _run(
        ["research-projects", "create", "--room", G, "x", "--file", "-", "--yes", "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["code"] == "validation"
    assert "the room has not been granted that skill" in _error(err)["message"]


def test_room_create_skill_not_granted_names_the_share_command(room, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    room.routes[f"POST {RB}"] = httpx.Response(
        422,
        json={"detail": "the room has not been granted that skill", "code": "skill_not_granted"},
    )
    rc, _, err = _run(
        ["research-projects", "create", "--room", G, "x", "--file", "-", "--yes", "--json"], capsys
    )
    message = _error(err)["message"]
    assert rc == 1
    assert _error(err)["status"] == 422
    assert message.startswith("the room has not been granted that skill")
    assert f"pepper skills share web-research --room {G}" in message


def test_room_create_skill_not_granted_hint_names_the_chosen_skill(
    room, capsys, monkeypatch
) -> None:
    _stdin(monkeypatch, "Robot vacuums")
    room.routes[f"POST {RB}"] = httpx.Response(
        422, json={"detail": "not granted", "code": "skill_not_granted"}
    )
    args = ["research-projects", "create", "--room", G, "x", "--file", "-", "--yes", "--json"]
    rc, _, err = _run([*args, "--skill", "scout"], capsys)
    assert rc == 1
    assert f"pepper skills share scout --room {G}" in _error(err)["message"]


def test_create_help_states_the_exact_name_rule(capsys) -> None:
    with pytest.raises(SystemExit):
        cli.main(["research-projects", "create", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "^[a-z0-9]+(-[a-z0-9]+)*$" in out
    assert "at most 64 characters" in out
    assert "a built-in if you own the room" in out


def test_room_run_asks_and_names_who_pays(room, capsys, tty, monkeypatch) -> None:
    asked = _expect_prompt(monkeypatch)
    room.routes[f"POST {RB}/{P1}/runs"] = httpx.Response(202, json=_receipt())
    rc, out, err = _run(["research-projects", "run", "--room", G, P1], capsys)
    assert rc == 0, err
    assert "account owner" in asked[0]
    assert out.strip() == RUN
    assert f"--room {G} {P1}" in err  # the check-it hint keeps the room


def test_room_run_in_flight_shows_the_run_like_the_personal_path(room, capsys) -> None:
    room.routes[f"POST {RB}/{P1}/runs"] = httpx.Response(
        409, json={"detail": "a run is already in flight", "run_id": RUN}
    )
    room.routes[f"{RB}/{P1}/runs/{RUN}"] = _json(_run_detail("running"))
    rc, out, err = _run(["research-projects", "run", "--room", G, P1, "--yes"], capsys)
    assert rc == 0
    assert f"already running ({RUN}); not starting another." in err
    assert out.strip() == RUN


def test_room_run_wait_polls_the_rooms_run(room, capsys, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    room.routes[f"POST {RB}/{P1}/runs"] = httpx.Response(202, json=_receipt())
    room.routes[f"{RB}/{P1}/runs/{RUN}"] = [
        _json(_run_detail("running")),
        _json(_run_detail("succeeded")),
    ]
    rc, _, err = _run(["research-projects", "run", "--room", G, P1, "--yes", "--wait"], capsys)
    assert rc == 0, err
    polls = [p for p in _paths(room) if p == f"{RB}/{P1}/runs/{RUN}"]
    assert len(polls) == 2


@pytest.mark.parametrize("as_json", [False, True])
def test_room_run_without_a_terminal_or_yes_is_a_usage_error(room, capsys, as_json) -> None:
    argv = ["research-projects", "run", "--room", G, P1]
    rc, out, err = _run([*argv, "--json"] if as_json else argv, capsys)
    assert (rc, out) == (2, "")
    assert "pass --yes" in (_error(err)["message"] if as_json else err)
    assert not room.requests


def test_room_steer_asks_and_posts_to_the_room(room, capsys, tty, monkeypatch) -> None:
    asked = _expect_prompt(monkeypatch)
    room.routes[f"POST {RB}/{P1}/steering"] = httpx.Response(
        201,
        json={
            "id": RUN,
            "text": "skip",
            "question_id": None,
            "author_user_id": ME,
            "author_name": "Me",
            "created_at": "2026-10-20T10:00:00+00:00",
            "consumed_at": None,
        },
    )
    rc, _, err = _run(["research-projects", "steer", "--room", G, P1, "skip", "x"], capsys)
    assert rc == 0, err
    assert "attributed to you" in asked[0]
    assert _sent(_writes(room)[0]) == {"text": "skip x"}


def test_room_steer_by_any_member_needs_no_role_precheck(room, capsys, monkeypatch) -> None:
    # The CLI never reads roles: it sends the write and lets the server decide (R1).
    room.routes[f"POST {RB}/{P1}/steering"] = httpx.Response(403, json={"detail": "no"})
    rc, _, err = _run(
        ["research-projects", "steer", "--room", G, P1, "go", "--yes", "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["code"] == "forbidden"
    assert "Only a room owner" not in _error(err)["message"]  # steering is a member action


def test_room_withdraw_deletes_on_the_room_route_without_asking(room, capsys, monkeypatch) -> None:
    room.routes[f"DELETE {RB}/{P1}/steering/{NOTE}"] = httpx.Response(200, json=_steering())
    rc, _, err = _run(["research-projects", "steer", "--room", G, P1, "--withdraw", NOTE], capsys)
    assert rc == 0, err
    assert "Withdrew the steering note" in err
    assert room.requests[-1].method == "DELETE"


def test_room_withdraw_403_only_the_author_may(room, capsys) -> None:
    detail = "Only the note's author can withdraw it."
    room.routes[f"DELETE {RB}/{P1}/steering/{NOTE}"] = httpx.Response(403, json={"detail": detail})
    rc, _, err = _run(
        ["research-projects", "steer", "--room", G, P1, "--withdraw", NOTE, "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["message"] == detail
    assert _error(err)["status"] == 403


def test_room_withdraw_404_naming_the_project_prints_the_servers_sentence(room, capsys) -> None:
    detail = "No such research project."
    room.routes[f"DELETE {RB}/{P1}/steering/{NOTE}"] = httpx.Response(404, json={"detail": detail})
    rc, _, err = _run(
        ["research-projects", "steer", "--room", G, P1, "--withdraw", NOTE, "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["message"] == detail
    assert _error(err)["status"] == 404


def test_room_withdraw_other_404_is_the_uniform_room_answer(room, capsys) -> None:
    room.routes[f"DELETE {RB}/{P1}/steering/{NOTE}"] = httpx.Response(
        404, json={"detail": "Not found."}
    )
    rc, _, err = _run(
        ["research-projects", "steer", "--room", G, P1, "--withdraw", NOTE, "--json"], capsys
    )
    assert rc == 2
    assert _error(err)["message"] == "not found, or you are not a member of that room"
    assert _error(err)["status"] == 404


def test_room_withdraw_409_prints_the_servers_sentence(room, capsys) -> None:
    detail = "That note is gone or already read."
    room.routes[f"DELETE {RB}/{P1}/steering/{NOTE}"] = httpx.Response(409, json={"detail": detail})
    rc, _, err = _run(
        ["research-projects", "steer", "--room", G, P1, "--withdraw", NOTE, "--json"], capsys
    )
    assert rc == 1
    assert _error(err)["message"] == detail


# Pause, resume, edit (owner role)


@pytest.mark.parametrize("verb", ["pause", "resume"])
def test_room_pause_and_resume_post_to_the_room(room, capsys, verb) -> None:
    room.routes[f"POST {RB}/{P1}/{verb}"] = _json(_detail())
    rc, _, _ = _run(["research-projects", verb, "--room", G, P1], capsys)
    assert rc == 0
    assert _writes(room)[0].url.path == f"{RB}/{P1}/{verb}"


@pytest.mark.parametrize("verb", ["create", "edit", "run", "pause", "resume"])
@pytest.mark.parametrize("as_json", [False, True])
def test_a_role_403_in_a_room_says_only_an_owner_can(
    room, capsys, monkeypatch, verb, as_json
) -> None:
    detail = "Only an owner of this room can change its research projects."
    _stdin(monkeypatch, "brief")
    owner_writes = [("POST", RB), ("PATCH", f"{RB}/{P1}"), ("POST", f"{RB}/{P1}/runs")]
    owner_writes += [("POST", f"{RB}/{P1}/{v}") for v in ("pause", "resume")]
    for method, path in owner_writes:
        room.routes[f"{method} {path}"] = httpx.Response(403, json={"detail": detail})
    argv = {
        "create": ["create", "--room", G, "x", "--file", "-", "--yes"],
        "edit": ["edit", "--room", G, P1, "--file", "-"],
        "run": ["run", "--room", G, P1, "--yes"],
        "pause": ["pause", "--room", G, P1],
        "resume": ["resume", "--room", G, P1],
    }[verb]
    rc, out, err = _run(["research-projects", *argv, *(["--json"] if as_json else [])], capsys)
    assert (rc, out) == (1, "")
    message = _error(err)["message"] if as_json else " ".join(err.split())
    assert f"Only a room owner can {verb} a room's research project." in message
    assert detail in message
    if as_json:
        assert _error(err)["code"] == "forbidden"


def test_room_flag_off_has_its_own_message_in_a_room(room, capsys) -> None:
    room.routes[RB] = httpx.Response(
        403, json={"detail": "off", "code": "research_group_projects_disabled"}
    )
    rc, _, err = _run(["research-projects", "list", "--room", G, "--json"], capsys)
    assert rc == 1
    assert (
        _error(err)["message"]
        == "Research projects in rooms are not enabled on this Pepper server."
    )


def test_the_room_404_is_not_a_member(room, capsys) -> None:
    room.routes[RB] = httpx.Response(
        404, json={"detail": "Room research projects are not available."}
    )
    rc, _, err = _run(["research-projects", "list", "--room", G, "--json"], capsys)
    assert rc == 2
    assert _error(err)["message"] == "not found, or you are not a member of that room"


def test_a_missing_project_in_a_room_is_the_servers_404(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = httpx.Response(404, json={"detail": "no such research project"})
    rc, _, err = _run(["research-projects", "show", "--room", G, P1, "--json"], capsys)
    assert rc == 1
    assert _error(err) == {
        "code": "not_found",
        "status": 404,
        "message": "no such research project",
    }


def test_room_edit_brief_filters_and_clear_need_no_yes(room, capsys, monkeypatch) -> None:
    _stdin(monkeypatch, "New brief")
    room.routes[f"PATCH {RB}/{P1}"] = _json(_detail(brief="New brief"))
    room.routes[f"PUT {RB}/{P1}/filters"] = _json(_detail())
    room.routes[f"DELETE {RB}/{P1}/schedule"] = _json(_detail())
    rc, _, err = _run(
        [
            *["research-projects", "edit", "--room", G, P1, "--file", "-", "--filter", "f"],
            *["--clear", "schedule"],
        ],
        capsys,
    )
    assert rc == 0, err
    assert [(w.method, w.url.path) for w in _writes(room)] == [
        ("PATCH", f"{RB}/{P1}"),
        ("PUT", f"{RB}/{P1}/filters"),
        ("DELETE", f"{RB}/{P1}/schedule"),
    ]


def test_room_enable_asks_and_posts_the_topic(room, capsys, tty, monkeypatch) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    room.routes[f"POST {RB}/{P1}/schedule"] = httpx.Response(201, json=_scheduled())
    asked = _expect_prompt(monkeypatch)
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", "research"],
        capsys,
    )
    assert rc == 0, err
    assert "Research" not in asked[0] and "'research'" in asked[0]
    assert "account owner" in asked[0]
    (write,) = _writes(room)
    assert write.url.path == f"{RB}/{P1}/schedule"
    assert _sent(write) == {"cron": CRON, "topic_id": TOPIC}


def test_room_enable_without_a_topic_sends_none(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    room.routes[f"POST {RB}/{P1}/schedule"] = httpx.Response(201, json=_scheduled())
    rc, _, _ = _run(["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--yes"], capsys)
    assert rc == 0
    assert _sent(_writes(room)[0]) == {"cron": CRON}


def test_a_topic_uuid_needs_no_lookup(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    room.routes[f"POST {RB}/{P1}/schedule"] = httpx.Response(201, json=_scheduled())
    rc, _, _ = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", TOPIC, "--yes"],
        capsys,
    )
    assert rc == 0
    assert f"/api/v1/groups/{G}/topics" not in _paths(room)
    assert _sent(_writes(room)[0])["topic_id"] == TOPIC


def test_an_unknown_topic_is_not_found_before_any_write(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    rc, _, err = _run(
        [
            *["research-projects", "edit", "--room", G, P1, "--cron", CRON],
            *["--topic", "nope", "--yes", "--json"],
        ],
        capsys,
    )
    assert rc == 2
    assert _error(err)["code"] == "not_found"
    assert not _writes(room)


def test_room_schedule_topic_delivery_off_shows_the_servers_message(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    room.routes[f"POST {RB}/{P1}/schedule"] = httpx.Response(
        422, json={"detail": "Delivering to a topic is not enabled yet."}
    )
    rc, _, err = _run(
        [
            *[
                "research-projects",
                "edit",
                "--room",
                G,
                P1,
                "--cron",
                CRON,
                "--topic",
                TOPIC,
                "--yes",
            ],
            *["--json"],
        ],
        capsys,
    )
    assert rc == 1
    assert _error(err)["code"] == "validation"
    assert "Delivering to a topic is not enabled yet." in _error(err)["message"]


def test_room_schedule_change_asks_every_time_and_patches_the_room_task(
    room, capsys, tty, monkeypatch
) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_scheduled())
    room.routes[f"PATCH {ROOM_TASK_PATH}"] = _json({"id": TASK})
    asked = _expect_prompt(monkeypatch)
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", "0 7 * * 1", "--topic", TOPIC],
        capsys,
    )
    assert rc == 0, err
    assert len(asked) == 1  # a room asks on a change too (decision D)
    (write,) = _writes(room)
    assert write.url.path == ROOM_TASK_PATH
    assert _sent(write) == {
        "cron": "0 7 * * 1",
        "delivery": {"destinations": ["groups_service"], "topic": TOPIC},
    }


def test_room_schedule_change_without_a_terminal_or_yes_is_a_usage_error(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_scheduled())
    rc, _, err = _run(["research-projects", "edit", "--room", G, P1, "--cron", "0 7 * * 1"], capsys)
    assert rc == 2
    assert "pass --yes" in err
    assert not _writes(room)


def test_room_clear_schedule_does_not_ask(room, capsys, tty, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_prompt", lambda text: pytest.fail("clearing asks nothing"))
    room.routes[f"DELETE {RB}/{P1}/schedule"] = _json(_detail())
    rc, _, _ = _run(["research-projects", "edit", "--room", G, P1, "--clear", "schedule"], capsys)
    assert rc == 0


@pytest.mark.parametrize("tail", [["--cron", CRON, "--yes"], ["--clear", "schedule"], []])
def test_topic_without_room_is_a_usage_error(server, capsys, tail) -> None:
    rc, _, err = _run(["research-projects", "edit", P1, "--topic", TOPIC, *tail], capsys)
    assert rc == 2
    assert "--topic needs --room and --cron" in err
    assert not server.requests


def test_topic_with_room_but_no_cron_is_a_usage_error(room, capsys) -> None:
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--clear", "schedule", "--topic", TOPIC],
        capsys,
    )
    assert rc == 2
    assert "--topic needs --room and --cron" in err
    assert not room.requests


# ---------------------------------------------------------------------------
# smoke-test fixes (pepper-cli#98)

MARKER = '<!-- pepper-research-report-metadata:v1 {"iteration": 3, "open_questions": []} -->'


def test_show_report_drops_the_trailing_engine_marker(server, capsys) -> None:
    body = "# robot-vacuums\n\n## Summary\nAll good.  \n\n<!-- a note of mine -->\n"
    server.routes[f"{BASE}/{P1}/report"] = _json({**REPORT, "body": f"{body}{MARKER}\n"})
    rc, out, _ = _run(["research-projects", "show", P1, "--report"], capsys)
    assert (rc, out) == (0, body)  # everything else byte for byte


def test_show_report_json_keeps_the_marker(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}/report"] = _json({**REPORT, "body": f"text\n{MARKER}\n"})
    _, out, _ = _run(["research-projects", "show", P1, "--report", "--json"], capsys)
    assert json.loads(out)["body"] == f"text\n{MARKER}\n"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (f"text\n{MARKER}", "text\n"),
        (f"text\n{MARKER}\n\n", "text\n"),
        (MARKER, ""),
        (f"{MARKER}\ntext\n", f"{MARKER}\ntext\n"),  # only a trailing line goes
        (f"text {MARKER}\n", f"text {MARKER}\n"),  # ... and only a whole line
        ("text\n", "text\n"),
        ("", ""),
    ],
)
def test_strip_report_marker(body, expected) -> None:
    assert research_view.strip_report_marker(body) == expected


@pytest.mark.parametrize(
    ("verb", "before", "after", "said"),
    [
        ("pause", "paused", "paused", "'robot-vacuums' was already paused."),
        ("pause", "active", "paused", "Paused 'robot-vacuums'."),
        ("resume", "active", "active", "'robot-vacuums' was already active."),
        ("resume", "paused", "active", "Resumed 'robot-vacuums'. Resuming does not run it."),
    ],
)
def test_pause_and_resume_say_when_there_was_nothing_to_do(
    server, capsys, verb, before, after, said
) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(status=before))
    server.routes[f"POST {BASE}/{P1}/{verb}"] = _json(_detail(status=after))
    rc, out, err = _run(["research-projects", verb, P1], capsys)
    assert (rc, out, err) == (0, "", said + "\n")
    rc, out, _ = _run(["research-projects", verb, P1, "--json"], capsys)
    assert (rc, json.loads(out)["status"]) == (0, after)


def test_pause_still_posts_when_it_is_already_paused(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_detail(status="paused"))
    server.routes[f"POST {BASE}/{P1}/pause"] = _json(_detail(status="paused"))
    _run(["research-projects", "pause", P1], capsys)
    assert [w.url.path for w in _writes(server)] == [f"{BASE}/{P1}/pause"]


def test_a_failed_pre_read_only_costs_the_wording(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = httpx.Response(500, json={"detail": "boom"})
    server.routes[f"POST {BASE}/{P1}/pause"] = _json(_detail(status="paused"))
    rc, _, err = _run(["research-projects", "pause", P1], capsys)
    assert (rc, err) == (0, "Paused 'robot-vacuums'.\n")


@pytest.mark.parametrize("verb", ["list", "show", "take", "reconsider"])
def test_the_project_given_as_a_positional_is_told_it_is_a_flag(server, capsys, verb) -> None:
    argv = ["research-items", verb, "robot-lawnmowers"]
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "the following arguments are required: --project" in err
    assert f"(the project is a flag here, not a positional: pepper research-items {verb}" in err
    assert not server.requests


def test_a_server_sentence_is_printed_without_the_status_prefix(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/pause"] = httpx.Response(
        409, json={"detail": "It is stopped."}
    )
    rc, out, err = _run(["research-projects", "pause", P1], capsys)
    assert (rc, out, err) == (1, "", "error: It is stopped.\n")


def test_a_refusal_without_a_sentence_and_a_server_fault_keep_the_status(server, capsys) -> None:
    server.routes[f"POST {BASE}/{P1}/pause"] = httpx.Response(409, text="")
    assert _run(["research-projects", "pause", P1], capsys)[2] == "error: Server returned 409.\n"
    server.routes[f"POST {BASE}/{P1}/pause"] = httpx.Response(502, json={"detail": "bad gateway"})
    err = _run(["research-projects", "pause", P1], capsys)[2]
    assert err == "error: Server returned 502: bad gateway\n"


def test_other_commands_keep_the_status_prefix(server, capsys) -> None:
    server.routes["/api/v1/todos"] = httpx.Response(409, json={"detail": "Not so."})
    rc, _, err = _run(["todos", "list"], capsys)
    assert (rc, err) == (1, "error: Server returned 409: Not so.\n")


def test_a_number_from_an_empty_listing_of_another_project_names_the_list_to_run(
    server, capsys
) -> None:
    _items_route(server, [])
    _run(["research-items", "list", "--project", "robot-vacuums"], capsys)
    server.requests.clear()
    rc, out, err = _run(["research-items", "take", "--project", "robot-lawnmowers", "1"], capsys)
    assert (rc, out) == (2, "")
    assert err == (
        "error: that number is from the last 'research-items list', which was of another "
        "project — run 'pepper research-items list --project robot-lawnmowers' first and use "
        "its numbers\n"
    )
    assert not _writes(server)


def test_a_number_with_no_listing_names_this_projects_list_command(server, capsys) -> None:
    rc, _, err = _run(["research-items", "show", "--project", "robot-vacuums", "1"], capsys)
    assert rc == 2
    assert "run 'pepper research-items list --project robot-vacuums' first" in err


def test_a_number_past_the_listing_names_this_projects_list_command(server, capsys) -> None:
    _items_route(server, [_item(1)])
    _run(["research-items", "list", "--project", "robot-vacuums"], capsys)
    rc, _, err = _run(["research-items", "show", "--project", "robot-vacuums", "9"], capsys)
    assert rc == 2
    assert (
        "no research item 9 in the last 'pepper research-items list --project robot-vacuums'" in err
    )


def test_a_number_from_another_room_names_the_room_and_the_list_command(room, capsys) -> None:
    room.routes[f"{RB}/{P1}/items"] = _json({"items": [_item(1)], "next_before": None})
    _run(
        ["research-items", "list", "--room", "Trip planning", "--project", "robot-vacuums"], capsys
    )
    room.requests.clear()
    rc, _, err = _run(["research-items", "take", "--project", "robot-vacuums", "1"], capsys)
    assert rc == 2
    assert err == (
        "error: that number is from the last 'research-items list', which was of another "
        "room — run 'pepper research-items list --project robot-vacuums' first and use its "
        "numbers\n"
    )
    rc, _, err = _run(
        ["research-items", "take", "--room", "Trip planning", "--project", "robot-lawnmowers", "1"],
        capsys,
    )
    assert (
        "run 'pepper research-items list --room 'Trip planning' --project robot-lawnmowers'" in err
    )


def test_the_report_hint_in_a_room_repeats_the_room(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(
        _detail(
            inflight_run={
                "id": RUN,
                "status": "running",
                "requested_at": "2026-10-20T10:00:00+00:00",
                "requested_by": None,
            }
        )
    )
    rc, out, _ = _run(["research-projects", "show", "--room", "Trip planning", P1], capsys)
    assert rc == 0
    lines = out.splitlines()
    show = "pepper research-projects show --room 'Trip planning' robot-vacuums"
    assert lines[-1] == f"Report      {show} --report"
    assert any(ln.startswith("Run ") and ln.endswith(f"({show})") for ln in lines)


def test_an_unknown_project_in_a_room_names_the_room(room, capsys) -> None:
    rc, _, err = _run(["research-projects", "show", "--room", "Trip planning", "nope"], capsys)
    assert rc == 2
    assert "run 'pepper research-projects list --room 'Trip planning' --status all'" in err


def test_the_wait_status_line_says_what_it_counts(server, capsys, clock) -> None:
    done = _poll("succeeded", finished_at="2026-10-20T10:01:53+00:00")
    _wait_routes(server, _poll("running"), done)
    _, out, err = _run(["research-projects", "run", P1, "--wait"], capsys)
    assert all(ln.endswith(" waited)") for ln in err.splitlines()[1:])
    assert out.splitlines()[0] == f"Run {RUN} succeeded in 1m48s (1m53s since queued)."


def test_enabling_a_room_schedule_names_the_topic(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_detail())
    room.routes[f"POST {RB}/{P1}/schedule"] = httpx.Response(201, json=_scheduled())
    rc, _, err = _run(
        [
            "research-projects",
            "edit",
            "--room",
            G,
            P1,
            "--cron",
            CRON,
            "--topic",
            "Research",
            "--yes",
        ],
        capsys,
    )
    assert rc == 0
    assert err == (
        f"Scheduled 'robot-vacuums' on '{CRON}' (America/Los_Angeles), "
        "posting to topic 'Research'.\n"
    )


def test_a_room_schedules_topic_is_still_sent_when_the_cron_is_unchanged(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_scheduled())
    room.routes[f"PATCH {ROOM_TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", TOPIC, "--yes"],
        capsys,
    )
    assert rc == 0
    # The detail does not carry the topic, so only the cron and zone are said to be unchanged.
    assert err.startswith("The cron and timezone of 'robot-vacuums' are unchanged")
    assert f"posting to topic '{TOPIC}'" in err
    assert _sent(_writes(room)[0])["delivery"]["topic"] == TOPIC


# --- a room schedule's delivery topic (#110) --------------------------------------------------


def _topical(topic: str | None, **over) -> dict:
    schedule = {"cron": CRON, "timezone": "America/Los_Angeles", "active": True}
    return _scheduled(schedule={**schedule, "delivery_topic_id": topic}, **over)


def _schedule_line(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("Schedule"))


def test_room_show_names_the_topic_the_schedule_posts_to(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(TOPIC))
    rc, out, err = _run(["research-projects", "show", "--room", G, P1], capsys)
    assert rc == 0, err
    assert _schedule_line(out).endswith(f"{CRON} (America/Los_Angeles) → Research")
    assert _paths(room).count(f"/api/v1/groups/{G}/topics") == 1


def test_room_show_json_makes_no_topics_call(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(TOPIC))
    rc, out, err = _run(["research-projects", "show", "--room", G, P1, "--json"], capsys)
    assert rc == 0, err
    assert json.loads(out)["schedule"]["delivery_topic_id"] == TOPIC
    assert f"/api/v1/groups/{G}/topics" not in _paths(room)


def test_room_show_with_no_topic_says_room_default_and_skips_the_lookup(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(None))
    rc, out, err = _run(["research-projects", "show", "--room", G, P1], capsys)
    assert rc == 0, err
    assert _schedule_line(out).endswith(f"{CRON} (America/Los_Angeles) → room default")
    assert f"/api/v1/groups/{G}/topics" not in _paths(room)


def test_room_show_falls_back_to_the_id_when_the_topic_lookup_fails(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(TOPIC))
    room.routes[f"/api/v1/groups/{G}/topics"] = httpx.Response(500, json={"detail": "boom"})
    rc, out, err = _run(["research-projects", "show", "--room", G, P1], capsys)
    assert rc == 0, err
    assert _schedule_line(out).endswith(f"(America/Los_Angeles) → {TOPIC}")


def test_room_show_leaves_the_arrow_off_when_the_server_omits_the_field(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_scheduled())
    rc, out, _ = _run(["research-projects", "show", "--room", G, P1], capsys)
    assert rc == 0
    assert "→" not in _schedule_line(out)
    assert f"/api/v1/groups/{G}/topics" not in _paths(room)


def test_personal_show_has_no_arrow(server, capsys) -> None:
    server.routes[f"{BASE}/{P1}"] = _json(_topical(None))
    rc, out, _ = _run(["research-projects", "show", P1], capsys)
    assert rc == 0
    assert "→" not in _schedule_line(out)


def test_room_edit_with_the_same_cron_zone_and_topic_is_unchanged_and_writes_nothing(
    room, capsys
) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(TOPIC))
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", TOPIC, "--yes"],
        capsys,
    )
    assert rc == 0, err
    assert _writes(room) == []
    assert err == (
        f"The schedule of 'robot-vacuums' is unchanged: '{CRON}' (America/Los_Angeles), "
        f"posting to topic '{TOPIC}'.\n"
    )


def test_room_edit_to_a_different_topic_still_writes(room, capsys) -> None:
    other = "00000000-0000-0000-0000-0000000000b2"
    room.routes[f"{RB}/{P1}"] = _json(_topical(other))
    room.routes[f"PATCH {ROOM_TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", TOPIC, "--yes"],
        capsys,
    )
    assert rc == 0, err
    assert _sent(_writes(room)[0])["delivery"]["topic"] == TOPIC


def test_room_edit_moving_off_the_default_to_a_topic_still_writes(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(None))
    room.routes[f"PATCH {ROOM_TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(
        ["research-projects", "edit", "--room", G, P1, "--cron", CRON, "--topic", TOPIC, "--yes"],
        capsys,
    )
    assert rc == 0, err
    assert len(_writes(room)) == 1


def test_room_edit_to_a_different_zone_still_writes(room, capsys) -> None:
    room.routes[f"{RB}/{P1}"] = _json(_topical(TOPIC))
    room.routes[f"PATCH {ROOM_TASK_PATH}"] = _json({"id": TASK})
    rc, _, err = _run(
        [
            "research-projects",
            "edit",
            "--room",
            G,
            P1,
            "--cron",
            CRON,
            "--timezone",
            "UTC",
            "--yes",
        ],
        capsys,
    )
    assert rc == 0, err
    assert _sent(_writes(room)[0])["timezone"] == "UTC"


def test_room_edit_of_brief_and_filters_with_an_unchanged_schedule_returns_the_latest_write(
    room, capsys, monkeypatch
) -> None:
    _stdin(monkeypatch, "new brief")
    room.routes[f"{RB}/{P1}"] = _json(_topical(TOPIC))
    room.routes[f"PATCH {RB}/{P1}"] = _json(_topical(TOPIC, brief="new brief"))
    refurbs = {"text": "no refurbs", "author_user_id": None, "author_name": None}
    room.routes[f"PUT {RB}/{P1}/filters"] = _json(
        _topical(TOPIC, brief="new brief", filters=[refurbs])
    )
    rc, out, err = _run(
        [
            "research-projects",
            "edit",
            "--room",
            G,
            P1,
            "--file",
            "-",
            "--filter",
            "no refurbs",
            "--cron",
            CRON,
            "--topic",
            TOPIC,
            "--yes",
            "--json",
        ],
        capsys,
    )
    assert rc == 0, err
    body = json.loads(out)
    assert body["brief"] == "new brief"
    assert [f["text"] for f in body["filters"]] == ["no refurbs"]
    # The schedule itself was a change to nothing, so only the brief and filters were written.
    assert [r.method for r in _writes(room)] == ["PATCH", "PUT"]
