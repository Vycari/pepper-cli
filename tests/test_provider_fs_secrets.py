"""Secret-bearing files are excluded by default, and included only on opt-in (#557)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pepper_cli import cli
from pepper_cli.provider.fs import FilesystemProvider, _is_secret_name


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
