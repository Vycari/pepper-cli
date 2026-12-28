"""Secret-bearing files are excluded by default, and included only on opt-in (#557)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pepper_cli import cli, credentials, tui
from pepper_cli.provider import fs as provider_fs
from pepper_cli.provider.fs import FilesystemProvider, _is_secret_name
from pepper_cli.secret import SecretStr


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    root = tmp_path / "notes"
    (root / ".aws").mkdir(parents=True)
    (root / "sub").mkdir()
    (root / "plan.md").write_text("needle ordinary\n")
    (root / ".env").write_text("needle env secret\nTOKEN=topsecret\n")
    (root / ".env.example").write_text("needle env example\n")
    (root / ".env.local").write_text("needle local env secret\n")
    (root / "id_rsa").write_text("needle private key secret\n")
    (root / "cert.pem").write_text("needle pem secret\n")
    (root / "server.key").write_text("needle key secret\n")
    (root / ".aws" / "credentials").write_text("needle aws secret\n")
    (root / "sub" / ".env.local").write_text("needle nested secret\n")
    (root / "sub" / "note.md").write_text("needle nested ordinary\n")
    return root


SECRET_PATHS = (".env", "id_rsa", "cert.pem", "server.key", ".aws/credentials", "sub/.env.local")
SECRET_MARKERS = (
    "env secret",
    "local env secret",
    "private key secret",
    "pem secret",
    "key secret",
    "aws secret",
    "nested secret",
)


def test_secret_name_policy() -> None:
    assert _is_secret_name(".env")
    assert _is_secret_name(".ENV")
    assert _is_secret_name(".env.production")
    assert _is_secret_name(".netrc")
    assert _is_secret_name("credentials")
    assert _is_secret_name("credentials.json")
    assert _is_secret_name(".git-credentials")
    assert _is_secret_name(".npmrc")
    assert _is_secret_name(".pypirc")
    assert _is_secret_name(".aws")
    assert _is_secret_name(".ssh")
    assert _is_secret_name(".gnupg")
    assert _is_secret_name(".kube")
    assert _is_secret_name(".envrc")
    assert _is_secret_name("id_rsa")
    assert _is_secret_name("id_ed25519")
    assert _is_secret_name("cert.PEM")
    assert _is_secret_name("server.key")
    assert _is_secret_name("bundle.p12")
    assert _is_secret_name("bundle.pfx")
    assert not _is_secret_name(".env.example")
    assert not _is_secret_name(".env.sample")
    assert not _is_secret_name(".env.template")
    assert not _is_secret_name(".env.dist")
    assert not _is_secret_name("id_rsa.pub")
    assert not _is_secret_name("plan.md")


def test_default_list_excludes_secret_files(notes: Path) -> None:
    text, err = FilesystemProvider([notes]).call("fs_list", {})
    assert not err
    assert "plan.md" in text
    assert ".env.example" in text
    assert ".env (" not in text
    assert "id_rsa" not in text
    assert "cert.pem" not in text
    assert "server.key" not in text
    assert ".aws" not in text

    nested, err = FilesystemProvider([notes]).call("fs_list", {"path": "sub"})
    assert not err
    assert "note.md" in nested
    assert ".env.local" not in nested


def test_default_read_refuses_secret_files_without_leaking(notes: Path) -> None:
    provider = FilesystemProvider([notes])
    for path in SECRET_PATHS:
        text, err = provider.call("fs_read", {"path": path})
        assert err, path
        assert "secret" in text.lower(), path
        for marker in SECRET_MARKERS:
            assert marker not in text, path
        assert "topsecret" not in text


def test_default_targeted_list_and_grep_refuse_secret_folders(notes: Path) -> None:
    provider = FilesystemProvider([notes])
    text, err = provider.call("fs_list", {"path": ".aws"})
    assert err
    assert "aws secret" not in text

    text, err = provider.call("fs_grep", {"query": "needle", "path": ".aws"})
    assert err
    assert "aws secret" not in text


def test_default_grep_excludes_secret_files(notes: Path) -> None:
    text, err = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert not err
    assert "plan.md" in text
    assert ".env.example" in text
    for marker in SECRET_MARKERS:
        assert marker not in text
    assert "topsecret" not in text


def test_env_example_is_still_readable_by_default(notes: Path) -> None:
    text, err = FilesystemProvider([notes]).call("fs_read", {"path": ".env.example"})
    assert not err
    assert "needle env example" in text


def test_opt_in_restores_list_read_and_grep(notes: Path) -> None:
    provider = FilesystemProvider([notes], allow_secret_files=True)

    listing, err = provider.call("fs_list", {})
    assert not err
    assert ".env (" in listing
    assert "id_rsa" in listing
    assert "cert.pem" in listing
    assert ".aws/" in listing

    body, err = provider.call("fs_read", {"path": ".env"})
    assert not err
    assert "topsecret" in body

    body, err = provider.call("fs_read", {"path": ".aws/credentials"})
    assert not err
    assert "needle aws secret" in body

    hits, err = provider.call("fs_grep", {"query": "needle"})
    assert not err
    assert "env secret" in hits
    assert "private key secret" in hits
    assert "aws secret" in hits
    assert "nested secret" in hits


def test_opt_in_does_not_weaken_containment(notes: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("needle outside secret\n")
    provider = FilesystemProvider([notes], allow_secret_files=True)

    text, err = provider.call("fs_read", {"path": "../outside.txt"})
    assert err
    assert "outside secret" not in text

    text, err = provider.call("fs_read", {"path": str(outside)})
    assert err
    assert "outside secret" not in text


def test_symlink_to_a_secret_file_is_excluded_by_default(notes: Path) -> None:
    (notes / "innocent.txt").symlink_to(notes / ".env")
    provider = FilesystemProvider([notes])

    text, err = provider.call("fs_read", {"path": "innocent.txt"})
    assert err
    assert "topsecret" not in text

    listing, err = provider.call("fs_list", {})
    assert not err
    assert "innocent.txt" not in listing

    hits, err = provider.call("fs_grep", {"query": "env secret"})
    assert not err
    assert hits.startswith("No matches")
    assert "innocent.txt" not in hits


def test_a_root_named_like_a_secret_folder_is_not_refused(tmp_path: Path) -> None:
    root = tmp_path / ".ssh"
    root.mkdir()
    (root / "note.md").write_text("needle ordinary\n")
    provider = FilesystemProvider([root])

    listing, err = provider.call("fs_list", {})
    assert not err
    assert "note.md" in listing

    body, err = provider.call("fs_read", {"path": "note.md"})
    assert not err
    assert "needle ordinary" in body

    hits, err = provider.call("fs_grep", {"query": "needle"})
    assert not err
    assert "note.md" in hits


def test_allow_secret_files_flag_is_on_chat_tui_and_run_parsers() -> None:
    parser = cli._build_parser()[0]

    chat = parser.parse_args(["chat", "--allow-secret-files", "hello"])
    assert chat.allow_secret_files is True
    chat_default = parser.parse_args(["chat", "hello"])
    assert chat_default.allow_secret_files is False

    tui = parser.parse_args(["tui", "--allow-secret-files"])
    assert tui.allow_secret_files is True
    tui_default = parser.parse_args(["tui"])
    assert tui_default.allow_secret_files is False

    run = cli._build_run_parser().parse_intermixed_args(["prompt.md", "--allow-secret-files"])
    assert run.allow_secret_files is True
    run_default = cli._build_run_parser().parse_intermixed_args(["prompt.md"])
    assert run_default.allow_secret_files is False


def test_build_provider_threads_allow_secret_files(notes: Path) -> None:
    default = cli._build_provider([str(notes)])
    assert default is not None
    text, err = default.call("fs_read", {"path": ".env"})
    assert err
    assert "topsecret" not in text

    opted_in = cli._build_provider([str(notes)], allow_secret_files=True)
    assert opted_in is not None
    text, err = opted_in.call("fs_read", {"path": ".env"})
    assert not err
    assert "topsecret" in text


def test_nested_declared_secret_named_root_is_accessible(tmp_path: Path) -> None:
    """An explicitly declared inner root counts in its own right, whatever the order."""
    workspace = tmp_path / "workspace"
    inner = workspace / ".ssh"
    inner.mkdir(parents=True)
    (inner / "config").write_text("Host prod\n")
    (inner / "id_rsa").write_text("PRIVATE KEY\n")
    provider = FilesystemProvider([workspace, inner])

    body, err = provider.call("fs_read", {"path": ".ssh/config"})
    assert not err
    assert "Host prod" in body

    listing, list_err = provider.call("fs_list", {"path": ".ssh"})
    assert not list_err
    assert "config" in listing
    assert "id_rsa" not in listing

    hits, grep_err = provider.call("fs_grep", {"query": "Host"})
    assert not grep_err
    assert "Host prod" in hits

    key_body, key_err = provider.call("fs_read", {"path": ".ssh/id_rsa"})
    assert key_err
    assert "PRIVATE KEY" not in key_body


def test_many_secret_named_files_do_not_unbound_grep_enumeration(notes: Path, monkeypatch) -> None:
    """Secret-skipped entries count toward the grep entry budget."""
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 10)
    pulled = 0

    class _SecretListing:
        def __enter__(self):
            return self

        def __exit__(self, *exc) -> None:
            return None

        def __iter__(self):
            nonlocal pulled
            for i in range(1_000_000):
                pulled += 1
                yield _FakeEntry(f"cert-{i:07}.pem")

    monkeypatch.setattr(provider_fs.os, "scandir", lambda _path: _SecretListing())
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert pulled <= 25
    assert "search incomplete" in text


def test_secret_entries_across_subdirectories_are_budgeted_and_stop_the_walk(
    tmp_path: Path, monkeypatch
) -> None:
    """Secret-skipped entries in every subdirectory share one entry budget.

    Each subdirectory holds more secrets than the budget, and they sit across
    several subdirectories, so a walk that did not charge skipped secrets to
    the budget would keep enumerating every subdirectory. The search must stop
    within the budget and report an incomplete search instead of descending
    into the remaining subdirectories.
    """
    root = tmp_path / "root"
    root.mkdir()
    for i in range(5):
        sub = root / f"d{i}"
        sub.mkdir()
        for j in range(100):
            (sub / f"cert-{j:03}.pem").write_text("needle nothing\n")
    (root / "plain.md").write_text("needle match\n")

    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 10)
    pulled = 0
    real_scandir = provider_fs.os.scandir

    class _Counting:
        def __init__(self, it):
            self.it = it

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def __iter__(self):
            nonlocal pulled
            for entry in self.it:
                pulled += 1
                yield entry

    def spy(path):
        return _Counting(real_scandir(path))

    monkeypatch.setattr(provider_fs.os, "scandir", spy)
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    # At most the budget plus one entry was ever enumerated, and the walk stopped
    # rather than draining every subdirectory of secrets.
    assert pulled <= provider_fs.MAX_GREP_ENTRIES + 1, pulled
    assert "search incomplete" in text


def test_scoped_search_finds_files_under_declared_secret_named_nested_root(
    tmp_path: Path,
) -> None:
    """A scoped grep/list on an outer root still reaches an explicitly declared nested root."""
    workspace = tmp_path / "workspace"
    inner = workspace / ".ssh"
    inner.mkdir(parents=True)
    (inner / "config").write_text("Host prod\n")
    (inner / "id_rsa").write_text("PRIVATE KEY\n")
    provider = FilesystemProvider([workspace, inner])

    hits, err = provider.call("fs_grep", {"query": "Host", "path": "workspace"})
    assert not err
    assert "Host prod" in hits
    # The secret key inside the declared root is still refused.
    assert "PRIVATE KEY" not in hits

    listing, list_err = provider.call("fs_list", {"path": "workspace"})
    assert not list_err
    assert ".ssh/" in listing

    # And the declared root remains directly addressable and only its secrets refused.
    key, key_err = provider.call("fs_read", {"path": ".ssh/id_rsa"})
    assert key_err
    assert "PRIVATE KEY" not in key
    ordinary, ordinary_err = provider.call("fs_read", {"path": ".ssh/config"})
    assert not ordinary_err
    assert "Host prod" in ordinary


class _FakeEntry:
    def __init__(self, name: str) -> None:
        self.name = name

    def is_dir(self) -> bool:
        return False

    def is_symlink(self) -> bool:
        return False


_HAS_PROC_FD = Path("/proc/self/fd").is_dir()


@pytest.fixture
def path_fallback(monkeypatch) -> None:
    """The Windows shape on Linux: no dir_fd, handle located via /proc."""
    if not _HAS_PROC_FD:
        pytest.skip("needs /proc/self/fd to stand in for GetFinalPathNameByHandleW")
    monkeypatch.setattr(provider_fs, "_HAS_DIRFD", False)
    monkeypatch.setattr(
        provider_fs, "_final_path", lambda fd: Path(os.readlink(f"/proc/self/fd/{fd}"))
    )


@pytest.mark.usefixtures("path_fallback")
def test_symlink_swap_to_secret_file_is_refused_on_open(tmp_path: Path, monkeypatch) -> None:
    """A swap to an in-root secret file after pathname checks must not leak."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "plan.md").write_text("ordinary\n")
    (root / ".env").write_text("TOKEN=topsecret\n")
    provider = FilesystemProvider([root])
    resolved = (root / "plan.md").resolve()

    def swapping_resolve(_relative):
        link = root / "plan.md"
        link.unlink()
        link.symlink_to(root / ".env")
        return resolved

    monkeypatch.setattr(provider, "_resolve", swapping_resolve)
    text, err = provider.call("fs_read", {"path": "plan.md"})
    assert err
    assert "topsecret" not in text


@pytest.mark.usefixtures("path_fallback")
def test_symlink_swap_to_secret_file_is_not_stated_in_listings(tmp_path: Path, monkeypatch) -> None:
    """A swapped-in secret target must not publish its size under an innocent name."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "plan.md").write_text("ordinary\n")
    (root / ".env").write_text("TOKEN=topsecret\n")
    provider = FilesystemProvider([root])
    real_contained = provider._contained

    def swapping_contained(candidate):
        real = real_contained(candidate)
        if real is not None and candidate.name == "plan.md":
            link = root / "plan.md"
            link.unlink()
            link.symlink_to(root / ".env")
        return real

    monkeypatch.setattr(provider, "_contained", swapping_contained)
    listing, err = provider.call("fs_list", {})
    assert not err
    assert "plan.md" not in listing


def test_cmd_chat_forwards_allow_secret_files(notes: Path, monkeypatch) -> None:
    seen: dict[str, object] = {}

    class _Api:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return None

    monkeypatch.setattr(
        cli,
        "_load_or_error",
        lambda *_: credentials.Credentials(server_url="http://test", token=SecretStr("t")),
    )
    monkeypatch.setattr(cli.api_client, "ApiClient", lambda **kw: _Api())
    monkeypatch.setattr(
        cli,
        "_stream_one_turn",
        lambda api, message, *, provider, trace, json_args=None: (
            seen.update(provider=provider) or True
        ),
    )
    args = cli._build_parser()[0].parse_args(
        ["chat", "--root", str(notes), "--allow-secret-files", "hello"]
    )
    assert cli.cmd_chat(args) == 0
    body, err = seen["provider"].call("fs_read", {"path": ".env"})  # type: ignore[attr-defined]
    assert not err
    assert "topsecret" in body


def test_cmd_tui_forwards_allow_secret_files(notes: Path, monkeypatch) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(
        cli,
        "_load_or_error",
        lambda *_: credentials.Credentials(server_url="http://test", token=SecretStr("t")),
    )
    monkeypatch.setattr(tui, "run", lambda **kw: seen.update(kw) or 0)
    assert cli.main(["tui", "--root", str(notes), "--allow-secret-files"]) == 0
    body, err = seen["provider"].call("fs_read", {"path": ".env"})  # type: ignore[attr-defined]
    assert not err
    assert "topsecret" in body


def test_cmd_run_forwards_allow_secret_files(notes: Path, tmp_path: Path, monkeypatch) -> None:
    seen: dict[str, object] = {}
    prompt = tmp_path / "prompt.md"
    prompt.write_text("look\n")
    monkeypatch.setattr(
        cli,
        "_load_or_error",
        lambda *_: credentials.Credentials(server_url="http://test", token=SecretStr("t")),
    )
    monkeypatch.setattr(
        cli,
        "_send_one_shot",
        lambda args, creds, provider, message: seen.update(provider=provider) or 0,
    )
    assert cli.main(["run", str(prompt), "--root", str(notes), "--allow-secret-files"]) == 0
    body, err = seen["provider"].call("fs_read", {"path": ".env"})  # type: ignore[attr-defined]
    assert not err
    assert "topsecret" in body
