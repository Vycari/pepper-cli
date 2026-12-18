"""Rollout-gated top-level commands: help hides only what the server turns off."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import httpx
import pytest

from pepper_cli import api_client, cli, credentials
from pepper_cli.secret import SecretStr


def _api(
    handler: Callable[[httpx.Request], httpx.Response], *, timeout: float | None = None
) -> api_client.ApiClient:
    return api_client.ApiClient(
        server_url="http://example.com",
        token=SecretStr("pep_pat_abc"),
        timeout=timeout,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


@pytest.fixture
def rollout_server(monkeypatch):
    """Every ``ApiClient`` gets a mock transport; ``server.body``/``server.status`` steer it."""
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    server = SimpleNamespace(status=200, body={"rollouts": []}, seen=[], error=None)

    def handler(request: httpx.Request) -> httpx.Response:
        server.seen.append(request)
        if server.error is not None:
            raise server.error
        body = server.body(request) if callable(server.body) else server.body
        return httpx.Response(server.status, json=body)

    real = api_client.ApiClient

    def make(**kw: object) -> api_client.ApiClient:
        return real(**kw, client=httpx.Client(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(api_client, "ApiClient", make)
    return server


def _root_help(capsys, argv: list[str] | None = None) -> str:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"] if argv is None else argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


def test_rollout_keys_reads_the_list_and_ignores_non_strings() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"rollouts": ["entity-graph", 3, None, "achievements"]})

    with _api(handler) as api:
        assert api.rollout_keys() == frozenset({"entity-graph", "achievements"})


def test_rollout_keys_treats_an_older_servers_404_as_no_keys() -> None:
    with _api(lambda request: httpx.Response(404, json={"detail": "not found"})) as api:
        assert api.rollout_keys() == frozenset()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"rollouts": "entity-graph"}),
        httpx.Response(200, json={}),
        httpx.Response(200, content=b"not json"),
    ],
    ids=["wrong-type", "missing-field", "not-json"],
)
def test_rollout_keys_raises_on_a_body_it_cannot_read(response: httpx.Response) -> None:
    with _api(lambda request: response) as api, pytest.raises(api_client.ApiError):
        api.rollout_keys()


def _lists(help_text: str, command: str) -> bool:
    """Whether root help lists ``command`` as a command (not as a word, e.g. ``--profile``)."""
    return re.search(rf"^\s+{re.escape(command)}\s{{2,}}", help_text, re.MULTILINE) is not None


def test_root_help_hides_the_gated_nouns_the_server_does_not_list(rollout_server, capsys) -> None:
    rollout_server.body = {"rollouts": ["blog"]}
    out = _root_help(capsys)
    assert "graph" not in out
    assert "stickers" not in out
    assert "hubs" in out
    assert [request.url.path for request in rollout_server.seen] == ["/api/v1/rollouts"]


def test_root_help_keeps_the_gated_nouns_the_server_lists(rollout_server, capsys) -> None:
    rollout_server.body = {"rollouts": ["entity-graph", "achievements"]}
    out = _root_help(capsys)
    assert "graph" in out
    assert "stickers" in out


@pytest.mark.parametrize(("command", "key"), sorted(cli._GATED_COMMANDS.items()))
def test_each_gated_noun_is_judged_by_its_own_key(
    command: str, key: str, rollout_server, capsys
) -> None:
    rollout_server.body = {"rollouts": [key]}
    out = _root_help(capsys)
    assert _lists(out, command)
    for other in cli._GATED_COMMANDS:
        if other != command:
            assert not _lists(out, other)


def test_root_help_hides_both_when_an_older_server_has_no_rollout_route(
    rollout_server, capsys
) -> None:
    rollout_server.status = 404
    rollout_server.body = {"detail": "not found"}
    out = _root_help(capsys)
    assert "graph" not in out
    assert "stickers" not in out
    assert "hubs" in out


def test_root_help_shows_everything_when_the_read_fails(rollout_server, capsys) -> None:
    rollout_server.status = 500
    rollout_server.body = {"detail": "boom"}
    out = _root_help(capsys)
    assert "graph" in out
    assert "stickers" in out


def test_root_help_shows_everything_when_the_server_requires_an_upgrade(
    rollout_server, capsys
) -> None:
    rollout_server.status = 426
    rollout_server.body = {"detail": "Upgrade now", "minimum_version": "9.0.0"}
    out = _root_help(capsys)
    assert "graph" in out
    assert "stickers" in out


def test_help_read_stops_at_an_overall_deadline(rollout_server, monkeypatch) -> None:
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def slow(request: httpx.Request) -> dict[str, list[str]]:
        entered.set()
        try:
            release.wait(timeout=2)
            return {"rollouts": ["entity-graph", "achievements"]}
        finally:
            finished.set()

    rollout_server.body = slow
    # Long enough for the worker to start and send on a slow runner (a 20 ms budget ran out
    # before the request on Windows, #510), and well under the handler's 2 s block.
    monkeypatch.setattr(cli, "_HELP_ROLLOUT_TIMEOUT", 0.5)
    started = time.monotonic()
    hidden = cli._hidden_gated_commands()
    elapsed = time.monotonic() - started
    assert entered.wait(timeout=2)
    assert hidden == frozenset()
    assert elapsed < 1.5
    release.set()
    assert finished.wait(timeout=2)


@pytest.mark.parametrize("flag", ["--h", "--he", "--hel"])
def test_shortened_root_help_hides_the_gated_nouns(rollout_server, capsys, flag: str) -> None:
    rollout_server.body = {"rollouts": []}
    out = _root_help(capsys, [flag])
    assert "graph" not in out
    assert "stickers" not in out
    assert "hubs" in out
    assert [request.url.path for request in rollout_server.seen] == ["/api/v1/rollouts"]


@pytest.mark.parametrize("flag", ["--h", "--he", "--hel"])
def test_shortened_graph_help_hides_its_verbs(rollout_server, capsys, flag: str) -> None:
    rollout_server.body = {"rollouts": []}
    out = _noun_help(capsys, ["graph", flag])
    assert "Your strongest ties, strongest first." not in out
    assert [request.url.path for request in rollout_server.seen] == ["/api/v1/rollouts"]


def test_root_help_shows_everything_when_the_host_is_unreachable(rollout_server, capsys) -> None:
    rollout_server.error = httpx.ConnectError("no route to host")
    out = _root_help(capsys)
    assert "graph" in out
    assert "stickers" in out


def test_root_help_shows_everything_without_credentials(monkeypatch, capsys) -> None:
    def no_client(**kw: object) -> None:
        raise AssertionError("help must not build a client without credentials")

    monkeypatch.setattr(api_client, "ApiClient", no_client)
    out = _root_help(capsys)
    assert "graph" in out
    assert "stickers" in out


def test_root_help_reads_the_selected_profiles_rollouts(rollout_server, capsys) -> None:
    credentials.set_profile("work")
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_work"))
    credentials.set_profile(None)

    def body(request: httpx.Request) -> dict[str, list[str]]:
        if request.headers["authorization"] == "Bearer pep_pat_work":
            return {"rollouts": ["entity-graph", "achievements"]}
        return {"rollouts": []}

    rollout_server.body = body

    with pytest.raises(SystemExit):
        cli.main(["--profile", "work", "--help"])
    named = capsys.readouterr().out
    assert "graph" in named
    assert "stickers" in named

    out = _root_help(capsys)
    assert "graph" not in out
    assert "stickers" not in out


def test_a_hidden_noun_is_still_registered_and_dispatches(capsys) -> None:
    parser, names = cli._build_parser(hidden=frozenset({"graph", "stickers"}))
    assert {"graph", "stickers"} <= names
    assert parser.parse_args(["stickers"]).handler is cli.cmd_stickers
    assert parser.parse_args(["graph", "list"]).handler is cli.cmd_graph_people
    parser.print_help()
    out = capsys.readouterr().out
    assert "stickers" not in out
    assert "graph" not in out


@pytest.mark.parametrize(
    "error", [PermissionError("permission denied"), OSError("input/output error")]
)
def test_root_help_prints_when_the_credentials_file_cannot_be_read(
    monkeypatch, capsys, error: OSError
) -> None:
    def boom() -> None:
        raise error

    monkeypatch.setattr(credentials, "load", boom)
    out = _root_help(capsys)
    assert "graph" in out
    assert "stickers" in out


@pytest.mark.parametrize("argv", [["--help", "--profile", "work"], ["--help", "--prof", "work"]])
def test_profile_after_help_is_an_error_not_the_default_logins_help(
    rollout_server, capsys, argv: list[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "was not applied" in captured.err
    assert rollout_server.seen == []


def _noun_help(capsys, argv: list[str]) -> str:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


def test_gated_noun_help_hides_its_verbs_when_the_key_is_absent(rollout_server, capsys) -> None:
    rollout_server.body = {"rollouts": []}
    out = _noun_help(capsys, ["graph", "--help"])
    assert "pepper graph" in out
    assert "Your strongest ties, strongest first." not in out
    assert "Look a person up by email address" not in out
    assert [request.url.path for request in rollout_server.seen] == ["/api/v1/rollouts"]


def test_gated_noun_help_shows_its_verbs_when_the_key_is_listed(rollout_server, capsys) -> None:
    rollout_server.body = {"rollouts": ["entity-graph"]}
    out = _noun_help(capsys, ["graph", "--help"])
    assert "Your strongest ties, strongest first." in out
    assert "Look a person up by email address" in out


def test_gated_leaf_noun_help_still_prints_when_the_key_is_absent(rollout_server, capsys) -> None:
    rollout_server.body = {"rollouts": []}
    out = _noun_help(capsys, ["stickers", "--help"])
    assert "pepper stickers" in out
    assert [request.url.path for request in rollout_server.seen] == ["/api/v1/rollouts"]


def test_ungated_noun_help_does_not_read_rollouts(rollout_server, capsys) -> None:
    out = _noun_help(capsys, ["messages", "--help"])
    assert "pepper messages" in out
    assert rollout_server.seen == []


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--help"], "root"),
        (["-h"], "root"),
        (["--h"], "root"),
        (["--hel"], "root"),
        (["--help=x"], None),
        (["--profile", "p", "--help"], "root"),
        (["--profile=p", "-h"], "root"),
        (["graph", "--help"], "graph"),
        (["graph", "--hel"], "graph"),
        (["graph", "list", "-h"], "graph"),
        (["stickers", "--help"], "stickers"),
        (["messages", "--help"], None),
        (["chat", "--help"], None),
        (["graph"], None),
        ([], None),
        (["--profile"], None),
    ],
)
def test_help_target(argv: list[str], expected: str | None) -> None:
    assert cli._help_target(argv) == expected
