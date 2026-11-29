"""Rollout-gated top-level commands: root help hides only what the server turns off."""

from __future__ import annotations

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


def _root_help(capsys) -> str:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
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
    assert command in out
    for other in cli._GATED_COMMANDS:
        if other != command:
            assert other not in out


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
    ("argv", "expected"),
    [
        (["--help"], True),
        (["-h"], True),
        (["--profile", "p", "--help"], True),
        (["--profile=p", "-h"], True),
        ([], False),
        (["graph", "--help"], False),
        (["--profile"], False),
    ],
)
def test_root_help_requested(argv: list[str], expected: bool) -> None:
    assert cli._root_help_requested(argv) is expected
