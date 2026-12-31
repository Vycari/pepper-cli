"""Tests for the on-disk credentials store.

Mostly POSIX-only behaviors (perm enforcement, file mode after save).
The Windows skip path is exercised by an explicit guard test.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from pepper_cli import credentials
from pepper_cli.secret import SecretStr

# The ctypes structures credentials.py builds, imported so the fake ACL buffer
# uses the real layout.
_Acl = credentials._Acl
_AceHeader = credentials._AceHeader


def test_credentials_path_is_isolated_to_tmp_home(tmp_home: Path) -> None:
    """Ensure Path.home() and credentials path are safely within tmp_home on all platforms."""
    assert Path.home() == tmp_home
    assert str(credentials.credentials_path()).startswith(str(tmp_home))


def test_save_then_load_roundtrip(tmp_home: Path) -> None:
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert path == credentials.credentials_path()
    creds = credentials.load()
    assert creds.server_url == "http://example.com"
    assert creds.token.get_secret_value() == "pep_pat_abc"


def test_save_strips_trailing_slash_on_load(tmp_home: Path) -> None:
    # ``save`` writes whatever it gets; ``load`` strips the trailing
    # slash so the caller doesn't build ``//api/v1/...``.
    credentials.save(server_url="http://example.com/", token=SecretStr("pep_pat_abc"))
    creds = credentials.load()
    assert creds.server_url == "http://example.com"


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_save_writes_0600(tmp_home: Path) -> None:
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    mode = path.stat().st_mode & 0o777
    assert mode == 0o600


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_load_refuses_world_readable(tmp_home: Path) -> None:
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    # Widen perms past 0600 — simulates a leaked dotfile.
    path.chmod(0o644)
    with pytest.raises(credentials.CredentialsError, match="0600"):
        credentials.load()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_load_refuses_group_readable(tmp_home: Path) -> None:
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.chmod(0o640)
    with pytest.raises(credentials.CredentialsError):
        credentials.load()


def test_load_refuses_a_symlinked_credentials_file(tmp_home: Path) -> None:
    """#417: a symlink at the credentials path is refused, never followed."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    target = tmp_home / "elsewhere.toml"
    target.write_text('server_url = "http://example.com"\ntoken = "pep_pat_abcd"\n')
    target.chmod(0o600)
    path.unlink()
    path.symlink_to(target)
    with pytest.raises(credentials.CredentialsError, match="symbolic link"):
        credentials.load()


def test_load_refuses_a_broken_symlink_as_a_symlink(tmp_home: Path) -> None:
    """VR-f04ba5a4: a dangling link is refused as a link, not misreported as missing."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.unlink()
    path.symlink_to(tmp_home / "missing.toml")
    with pytest.raises(credentials.CredentialsError, match="symbolic link"):
        credentials.load()


def test_load_refuses_a_symlink_loop(tmp_home: Path) -> None:
    """VR-f04ba5a4: a self-referential loop is a symlink refusal, not "no credentials"."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.unlink()
    path.symlink_to(path)
    with pytest.raises(credentials.CredentialsError, match="symbolic link"):
        credentials.load()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only directory perms")
def test_load_inaccessible_parent_is_a_credentials_error(tmp_home: Path) -> None:
    """VR-f04ba5a4: an unsearchable parent fails promptly as CredentialsError, not a crash."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.parent.chmod(0o000)
    try:
        with pytest.raises(credentials.CredentialsError, match="Could not read"):
            credentials.load()
    finally:
        path.parent.chmod(0o700)


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="POSIX-only O_NOFOLLOW")
def test_load_refuses_a_symlink_swapped_in_after_lstat(tmp_home: Path, monkeypatch) -> None:
    """Greptile P2 on #495: the symlink exists only after classification, so only
    O_NOFOLLOW at open time can refuse it; without that flag this loads the
    swapped-in external token and the test fails."""
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    external = tmp_home / "external.toml"
    external.write_text('server_url = "http://example.com"\ntoken = "pep_pat_external"\n')
    external.chmod(0o600)
    real_lstat = os.lstat
    swapped: list[bool] = []

    def swapping_lstat(p, *args, **kwargs):
        result = real_lstat(p, *args, **kwargs)
        if not swapped:
            swapped.append(True)
            Path(p).unlink()
            Path(p).symlink_to(external)
        return result

    monkeypatch.setattr(os, "lstat", swapping_lstat)
    with pytest.raises(credentials.CredentialsError, match="symbolic link") as excinfo:
        credentials.load()
    assert swapped
    assert "pep_pat_external" not in str(excinfo.value)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_load_checks_permissions_on_the_opened_file_not_the_swapped_path(
    tmp_home: Path, monkeypatch
) -> None:
    """Greptile P2 on #495: permissions come from the opened fd's fstat, so swapping
    a tightened file in at the path after open cannot launder an unsafe original."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.chmod(0o644)
    real_fstat = os.fstat
    swapped: list[bool] = []

    def swapping_fstat(fd):
        result = real_fstat(fd)
        if not swapped:
            swapped.append(True)
            path.unlink()
            path.write_text('server_url = "http://example.com"\ntoken = "pep_pat_other"\n')
            path.chmod(0o600)
        return result

    monkeypatch.setattr(os, "fstat", swapping_fstat)
    with pytest.raises(credentials.CredentialsError, match="0600"):
        credentials.load()
    assert swapped


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_load_reads_the_opened_file_when_the_path_is_swapped_after_open(
    tmp_home: Path, monkeypatch
) -> None:
    """Greptile P2 on #495, other direction: a tightened original still loads its own
    bytes even when the path is replaced with a looser file after the open."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    real_fstat = os.fstat
    swapped: list[bool] = []

    def swapping_fstat(fd):
        result = real_fstat(fd)
        if not swapped:
            swapped.append(True)
            path.unlink()
            path.write_text('server_url = "http://example.com"\ntoken = "pep_pat_other"\n')
            path.chmod(0o644)
        return result

    monkeypatch.setattr(os, "fstat", swapping_fstat)
    creds = credentials.load()
    assert swapped
    assert creds.token.get_secret_value() == "pep_pat_abc"


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only FIFO")
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX-only FIFO")
def test_load_refuses_a_fifo_promptly(tmp_home: Path) -> None:
    """#428: a FIFO at the credentials path fails at once instead of blocking on read."""
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(path)
    path.chmod(0o600)
    with pytest.raises(credentials.CredentialsError, match="not a regular file"):
        credentials.load()


def test_load_refuses_a_directory(tmp_home: Path) -> None:
    """#428/VR-62ca2105: a directory says so (with removal guidance) on every platform,
    never a misleading permission-denied from trying to open it."""
    path = credentials.credentials_path()
    path.mkdir(parents=True)
    path.chmod(0o700)
    with pytest.raises(credentials.CredentialsError, match="directory, not a regular file"):
        credentials.load()


def test_save_refuses_a_directory_credentials_path(tmp_home: Path) -> None:
    """VR-366ec487: save fails with removal guidance instead of a raw EISDIR."""
    path = credentials.credentials_path()
    path.mkdir(parents=True)
    with pytest.raises(credentials.CredentialsError, match="rmdir"):
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))


def test_delete_refuses_a_directory_credentials_path(tmp_home: Path) -> None:
    """VR-366ec487: logout's delete path refuses a directory the same way."""
    path = credentials.credentials_path()
    path.mkdir(parents=True)
    with pytest.raises(credentials.CredentialsError, match="rmdir"):
        credentials.delete()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only inaccessible target")
def test_save_replaces_a_symlink_to_an_inaccessible_target(tmp_home: Path) -> None:
    """VR-4445c5c1: save replaces the link itself; the locked target is never touched."""
    locked = tmp_home / "locked"
    locked.mkdir()
    secret = locked / "secret.toml"
    secret.write_text('server_url = "http://example.com"\ntoken = "pep_pat_old"\n')
    secret.chmod(0o600)
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(secret)
    locked.chmod(0o000)
    try:
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_new"))
    finally:
        locked.chmod(0o700)
    assert not path.is_symlink()
    assert credentials.load().token.get_secret_value() == "pep_pat_new"
    assert "pep_pat_old" in secret.read_text()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only inaccessible target")
def test_delete_removes_a_symlink_to_an_inaccessible_target(tmp_home: Path) -> None:
    """VR-1a810805: logout removes the link without traversing its locked target."""
    locked = tmp_home / "locked"
    locked.mkdir()
    secret = locked / "secret.toml"
    secret.write_text('server_url = "http://example.com"\ntoken = "pep_pat_old"\n')
    secret.chmod(0o600)
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(secret)
    locked.chmod(0o000)
    try:
        assert credentials.delete() is True
    finally:
        locked.chmod(0o700)
    assert not path.is_symlink() and not path.exists()
    assert secret.exists()


def test_delete_removes_broken_and_looping_symlinks(tmp_home: Path) -> None:
    """VR-1a810805: logout removes dangling and looping links instead of leaving them."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.unlink()
    path.symlink_to(tmp_home / "missing.toml")
    assert credentials.delete() is True
    assert not path.is_symlink()

    path.symlink_to(path)
    assert credentials.delete() is True
    assert not path.is_symlink()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only directory perms")
def test_delete_inaccessible_parent_is_a_credentials_error(tmp_home: Path) -> None:
    """VR-1a810805: an unsearchable parent is a prompt CredentialsError, not a crash."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.parent.chmod(0o000)
    try:
        with pytest.raises(credentials.CredentialsError, match="Could not access"):
            credentials.delete()
    finally:
        path.parent.chmod(0o700)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only directory perms")
def test_delete_in_readonly_parent_is_a_credentials_error(tmp_home: Path) -> None:
    """VR-1a810805: an unlink failure in a read-only parent is a clean refusal."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    path.unlink()
    path.symlink_to(tmp_home / "missing.toml")
    path.parent.chmod(0o500)
    try:
        with pytest.raises(credentials.CredentialsError, match="Could not remove"):
            credentials.delete()
    finally:
        path.parent.chmod(0o700)


def test_delete_race_file_not_found_returns_false(tmp_home: Path, monkeypatch) -> None:
    """VR-1a810805: losing a concurrent-delete race reads as nothing to remove."""
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))

    def gone(self: Path) -> None:
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(Path, "unlink", gone)
    assert credentials.delete() is False


def _fake_link_entry(*, directory: bool) -> SimpleNamespace:
    """A Windows lstat result for a symlink entry: mode says link, and the entry's
    own ``st_file_attributes`` says directory only for a directory symlink."""
    attrs = stat.FILE_ATTRIBUTE_DIRECTORY if directory else 0
    return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_file_attributes=attrs)


def test_is_blocking_directory_reads_the_link_entrys_own_attribute(
    tmp_home: Path, monkeypatch
) -> None:
    """VR-536df7af: detection never follows the target, so the target's state
    (live, dangling, looping, inaccessible, or a regular file) cannot matter,
    and a file symlink pointing at a directory is not blocked."""
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(sys, "platform", "win32")
    for entry, expected in [
        (_fake_link_entry(directory=True), True),
        (_fake_link_entry(directory=False), False),
    ]:
        monkeypatch.setattr(os, "lstat", lambda _p, entry=entry: entry)
        assert credentials.is_blocking_directory(path) is expected


def test_save_refuses_a_windows_directory_link(tmp_home: Path, monkeypatch) -> None:
    """VR-536df7af: a dangling Windows directory symlink blocks save() up front."""
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(tmp_home / "missing_dir", target_is_directory=True)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os, "lstat", lambda _p: _fake_link_entry(directory=True))
    with pytest.raises(credentials.CredentialsError, match="rmdir"):
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX replaces the link itself")
def test_save_replaces_a_symlink_to_a_directory_on_posix(tmp_home: Path) -> None:
    """VR-536df7af: off Windows save() still replaces a directory symlink cleanly."""
    target_dir = tmp_home / "target_dir"
    target_dir.mkdir()
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target_dir, target_is_directory=True)
    assert credentials.is_blocking_directory(path) is False
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert not path.is_symlink()
    assert credentials.load().token.get_secret_value() == "pep_pat_abc"
    assert target_dir.is_dir()


def test_load_missing_file_errors(tmp_home: Path) -> None:
    with pytest.raises(credentials.CredentialsError, match="No credentials"):
        credentials.load()


def _write_raw_creds(content: str | bytes) -> Path:
    path = credentials.credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)
    if sys.platform.startswith("win"):
        credentials._set_private_windows_acl(path)
    else:
        path.chmod(0o600)
    return path


def test_load_malformed_toml_errors(tmp_home: Path) -> None:
    _write_raw_creds("this = is = not = toml\n")
    with pytest.raises(credentials.CredentialsError, match="not valid TOML"):
        credentials.load()


def test_load_invalid_utf8_at_beginning_errors(tmp_home: Path) -> None:
    _write_raw_creds(b"\xff\xffserver_url = 'http://example.com'\n")
    with pytest.raises(credentials.CredentialsError, match="not valid UTF-8") as exc_info:
        credentials.load()
    assert isinstance(exc_info.value.__cause__, UnicodeDecodeError)


def test_load_invalid_utf8_inside_toml_errors(tmp_home: Path) -> None:
    _write_raw_creds(b'server_url = "http://example.com"\ntoken = "secret_\xff_pat"\n')
    with pytest.raises(credentials.CredentialsError, match="not valid UTF-8") as exc_info:
        credentials.load()
    assert isinstance(exc_info.value.__cause__, UnicodeDecodeError)
    assert "secret_" not in str(exc_info.value)


def test_load_missing_keys_errors(tmp_home: Path) -> None:
    _write_raw_creds('server_url = "http://example.com"\n')
    with pytest.raises(credentials.CredentialsError, match="missing 'server_url' and/or 'token'"):
        credentials.load()


def test_delete_removes_file(tmp_home: Path) -> None:
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert credentials.delete() is True
    assert not credentials.credentials_path().exists()
    # Second delete is a no-op (False), not an error.
    assert credentials.delete() is False


def test_save_replaces_existing(tmp_home: Path) -> None:
    credentials.save(server_url="http://old.example.com", token=SecretStr("pep_pat_old"))
    credentials.save(server_url="http://new.example.com", token=SecretStr("pep_pat_new"))
    creds = credentials.load()
    assert creds.server_url == "http://new.example.com"
    assert creds.token.get_secret_value() == "pep_pat_new"


def test_xdg_config_home_honored(tmp_path, monkeypatch) -> None:
    """When ``$XDG_CONFIG_HOME`` is set, credentials live there, not
    in ``~/.config``. Important for users who relocate their config
    tree (and for hermetic CI environments)."""
    xdg = tmp_path / "xdg_config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("HOME", str(tmp_path / "home_should_be_ignored"))
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert credentials.credentials_path() == xdg / "pepper" / "credentials.toml"
    assert credentials.credentials_path().exists()


@pytest.mark.parametrize("value", ["relative/config", "", "   "])
def test_invalid_xdg_config_home_is_ignored_for_reads_writes_logout_and_profiles(
    tmp_path, monkeypatch, tmp_home, value: str
) -> None:
    """An empty or relative ``$XDG_CONFIG_HOME`` must not move credentials
    under the working directory for any credentials operation."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("XDG_CONFIG_HOME", value)
    config = tmp_home / ".config" / "pepper"
    expected = config / "credentials.toml"

    assert credentials.credentials_path() == expected
    saved = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert saved == expected
    assert credentials.load().token.get_secret_value() == "pep_pat_abc"

    credentials.set_profile("agent")
    profile = config / "profiles" / "agent" / "credentials.toml"
    assert credentials.credentials_path() == profile
    profile_saved = credentials.save(
        server_url="https://agent.example", token=SecretStr("pep_agt_abc")
    )
    assert profile_saved == profile
    assert credentials.load().token.get_secret_value() == "pep_agt_abc"
    assert credentials.delete() is True
    assert not profile.exists()

    credentials.set_profile(None)
    assert credentials.load().token.get_secret_value() == "pep_pat_abc"
    assert credentials.delete() is True
    assert not expected.exists()
    assert not (work / "pepper").exists()
    assert not (work / "relative").exists()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_save_special_chars_in_token_round_trip(tmp_home: Path) -> None:
    """Backslash and quote escape paths in the hand-written TOML
    serializer — tokens shouldn't contain these in practice but
    defensive coverage stops a future format change from silently
    corrupting existing tokens."""
    weird = 'pep_pat_with"\\quotes'
    credentials.save(server_url="http://example.com", token=SecretStr(weird))
    creds = credentials.load()
    assert creds.token.get_secret_value() == weird


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_save_creates_parent_dir_with_700(tmp_home: Path) -> None:
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    parent_mode = credentials.credentials_path().parent.stat().st_mode & 0o777
    # Either 0700 (if our chmod succeeded) or whatever umask gave us
    # plus our chmod — the contract is "owner-only or tighter."
    assert parent_mode & stat.S_IRWXG == 0
    assert parent_mode & stat.S_IRWXO == 0


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows-only behavior")
def test_load_does_not_check_perms_on_windows(tmp_home: Path) -> None:
    """On Windows the POSIX perm bits are meaningless — ``_check_perms``
    is a no-op. The test guards against accidentally re-introducing
    the check there."""
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    os.chmod(path, 0o644)  # would fail on POSIX
    creds = credentials.load()  # must succeed
    assert creds.token.get_secret_value() == "pep_pat_abc"


def test_profile_path_nests_under_profiles(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    default = credentials.credentials_path()
    assert default == tmp_path / "xdg" / "pepper" / "credentials.toml"
    credentials.set_profile("claude-code")
    assert credentials.active_profile() == "claude-code"
    assert (
        credentials.credentials_path()
        == tmp_path / "xdg" / "pepper" / "profiles" / "claude-code" / "credentials.toml"
    )
    credentials.set_profile(None)
    assert credentials.credentials_path() == default


def test_profile_save_load_delete_leave_default_untouched(tmp_home: Path) -> None:
    credentials.save(server_url="http://own.example", token=SecretStr("pep_pat_own"))
    default = credentials.credentials_path()
    credentials.set_profile("agent")
    path = credentials.save(server_url="http://agent.example", token=SecretStr("pep_agt_x"))
    assert path != default
    assert credentials.load().token.get_secret_value() == "pep_agt_x"
    if not sys.platform.startswith("win"):
        assert path.stat().st_mode & 0o777 == 0o600
    assert credentials.delete() is True
    assert not path.exists()
    credentials.set_profile(None)
    assert credentials.load().token.get_secret_value() == "pep_pat_own"


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", "../x", "a/b", "a\\b", "a b", "x\n", "/abs", "é", "-", "-x", "--profile"],
)
def test_invalid_profile_names_rejected(name: str) -> None:
    with pytest.raises(ValueError, match="Invalid profile name"):
        credentials.set_profile(name)
    assert credentials.active_profile() is None


@pytest.mark.parametrize("name", ["claude-code", "a.b", "A_1", "...", ".hidden", "a-", "_-x"])
def test_valid_profile_names_accepted(name: str) -> None:
    credentials.set_profile(name)
    assert credentials.active_profile() == name


# ---------------------------------------------------------------------------
# Atomic replace (#295): a failed write never costs the last good login.


def _old_login_survives() -> None:
    creds = credentials.load()
    assert creds.server_url == "https://old.example.com"
    assert creds.token.get_secret_value() == "pep_pat_old"


def test_save_keeps_old_credentials_when_the_write_fails(tmp_home: Path, monkeypatch) -> None:
    credentials.save(server_url="https://old.example.com", token=SecretStr("pep_pat_old"))

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(credentials, "_serialize", boom)
    with pytest.raises(OSError, match="disk full"):
        credentials.save(server_url="https://new.example.com", token=SecretStr("pep_pat_new"))

    _old_login_survives()
    assert [p.name for p in credentials.credentials_path().parent.iterdir()] == ["credentials.toml"]


def test_save_keeps_old_credentials_when_the_replace_fails(tmp_home: Path, monkeypatch) -> None:
    credentials.save(server_url="https://old.example.com", token=SecretStr("pep_pat_old"))

    def no_replace(src, dst):
        raise OSError("rename refused")

    monkeypatch.setattr(credentials.os, "replace", no_replace)
    with pytest.raises(OSError, match="rename refused"):
        credentials.save(server_url="https://new.example.com", token=SecretStr("pep_pat_new"))

    _old_login_survives()
    assert [p.name for p in credentials.credentials_path().parent.iterdir()] == ["credentials.toml"]


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_save_is_0600_under_a_permissive_umask(tmp_home: Path) -> None:
    old = os.umask(0)
    try:
        path = credentials.save(server_url="https://pepper.example", token=SecretStr("pep_pat_x"))
        path = credentials.save(server_url="https://pepper.example", token=SecretStr("pep_pat_y"))
    finally:
        os.umask(old)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX-only perms check")
def test_save_tightens_a_replaced_world_readable_file(tmp_home: Path) -> None:
    path = credentials.save(server_url="https://pepper.example", token=SecretStr("pep_pat_x"))
    path.chmod(0o644)
    credentials.save(server_url="https://pepper.example", token=SecretStr("pep_pat_y"))
    assert path.stat().st_mode & 0o777 == 0o600


# ---------------------------------------------------------------------------
# Server URL validation (#296): the token only goes to a canonical origin.


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("https://pepper.example.com", "https://pepper.example.com"),
        ("https://pepper.example.com/", "https://pepper.example.com"),
        ("HTTPS://Pepper.Example.com:8443", "https://pepper.example.com:8443"),
        ("http://localhost:8000", "http://localhost:8000"),
        ("http://app.localhost:8000/", "http://app.localhost:8000"),
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("http://127.1.2.3", "http://127.1.2.3"),
        ("http://[::1]:8000", "http://[::1]:8000"),
        ("https://[2001:db8::1]", "https://[2001:db8::1]"),
        # A server behind a reverse proxy at a path prefix keeps working.
        ("https://example.com/pepper", "https://example.com/pepper"),
        ("https://example.com/pepper/", "https://example.com/pepper"),
        ("https://Example.com/Team/Pepper//", "https://example.com/Team/Pepper"),
    ],
)
def test_validate_server_url_accepts(raw: str, canonical: str, monkeypatch) -> None:
    monkeypatch.delenv(credentials.ALLOW_INSECURE_HTTP_ENV, raising=False)
    assert credentials.validate_server_url(raw) == canonical


@pytest.mark.parametrize(
    ("raw", "why"),
    [
        ("", "empty"),
        ("pepper.example.com", "https://"),
        ("ftp://pepper.example.com", "https://"),
        ("javascript:alert(1)", "https://"),
        ("https://", "no host"),
        ("https:///path", "no host"),
        ("https://alice:hunter2@pepper.example.com", "user name or password"),
        ("https://alice@pepper.example.com", "user name or password"),
        ("https://pepper.example.com?x=1", "query"),
        ("https://pepper.example.com/#frag", "fragment"),
        ("https://pepper.example.com/a//b", "plain prefix"),
        ("https://pepper.example.com/a/../b", "plain prefix"),
        ("https://pepper.example.com/./a", "plain prefix"),
        ("https://pepper.example.com/a/%2E%2E", "plain prefix"),
        ("https://pepper.example.com:notaport", "Invalid server URL"),
        ("https://pepper.example.com:99999", "Invalid server URL"),
        # A parse failure on a URL carrying userinfo must not echo the password (the
        # parser's own message quotes the netloc).
        ("https://alice:hunter2@pepper.example.com\uff1a443", "could not be parsed"),
        ("https://alice:hunter2@pepper.example.com:notaport", "could not be parsed"),
        ("https://alice:hunter2@[::1", "could not be parsed"),
        ("https://pepper.example .com", "spaces"),
        ("https://pepper.example.com\n", "control"),
        ("http://pepper.example.com", "plain http"),
        ("http://192.168.1.10:8000", "plain http"),
        ("http://localhost.evil.example", "plain http"),
    ],
)
def test_validate_server_url_rejects(raw: str, why: str, monkeypatch) -> None:
    monkeypatch.delenv(credentials.ALLOW_INSECURE_HTTP_ENV, raising=False)
    with pytest.raises(ValueError, match=why) as excinfo:
        credentials.validate_server_url(raw)
    assert "hunter2" not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ or excinfo.value.__context__ is None


def test_validate_server_url_plain_http_needs_the_opt_in(monkeypatch) -> None:
    monkeypatch.setenv(credentials.ALLOW_INSECURE_HTTP_ENV, "1")
    assert credentials.validate_server_url("http://pepper.lan:8000/") == "http://pepper.lan:8000"
    # The opt-in relaxes only the scheme rule; the URL must still be a plain address.
    with pytest.raises(ValueError, match="user name or password"):
        credentials.validate_server_url("http://a:b@pepper.lan")


def _write_creds_file(server_url: str) -> None:
    _write_raw_creds(f'server_url = "{server_url}"\ntoken = "pep_pat_supersecret"\n')


@pytest.mark.parametrize(
    "server_url",
    [
        "https://alice:hunter2@pepper.example.com",
        "https://pepper.example.com/?next=evil",
        "file:///etc/passwd",
        "http://pepper.example.com",
    ],
)
def test_load_refuses_an_unsafe_server_url(server_url: str, monkeypatch) -> None:
    monkeypatch.delenv(credentials.ALLOW_INSECURE_HTTP_ENV, raising=False)
    _write_creds_file(server_url)
    with pytest.raises(credentials.CredentialsError) as excinfo:
        credentials.load()
    message = str(excinfo.value)
    assert "pep_pat_supersecret" not in message
    assert "hunter2" not in message


def test_load_accepts_a_self_hosted_https_url(monkeypatch) -> None:
    monkeypatch.delenv(credentials.ALLOW_INSECURE_HTTP_ENV, raising=False)
    _write_creds_file("https://pepper.selfhosted.example:8443/")
    assert credentials.load().server_url == "https://pepper.selfhosted.example:8443"


def test_acl_is_private_only_for_owner_and_system() -> None:
    owner = "S-1-5-21-1-2-3-1001"
    system = credentials._SYSTEM_SID
    assert credentials._acl_is_private(owner, [owner, system])
    assert credentials._acl_is_private(owner, [owner])
    assert not credentials._acl_is_private(owner, [owner, "S-1-5-32-545"])  # Users
    assert not credentials._acl_is_private(owner, [system])
    assert not credentials._acl_is_private(owner, [])


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows ACL only")
def test_save_writes_private_windows_acl(tmp_home: Path) -> None:
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    owner_sid, allowed = credentials._windows_acl_principals(path)
    current_user_sid = credentials._current_windows_user_sid()
    # Owner must be the TokenUser SID, not TokenOwner: an elevated login must
    # not stamp BUILTIN Administrators as owner and lock out normal terminals.
    assert owner_sid == current_user_sid
    assert credentials._acl_is_private(owner_sid, allowed, expected_owner_sid=current_user_sid)
    assert credentials.load().token.get_secret_value() == "pep_pat_abc"


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows ACL only")
def test_load_refuses_when_windows_acl_allows_other_users(tmp_home: Path) -> None:
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    # Grant Everyone generic access on top of the owner entry, then load must refuse.
    credentials._set_windows_dacl(path, "D:P(A;;GA;;;WD)(A;;FA;;;OW)(A;;FA;;;SY)")
    with pytest.raises(credentials.CredentialsError, match="access control"):
        credentials.load()


class _FakeAdvapi32:
    """Records Windows API calls and simulates the DACL extraction.

    ``GetSecurityDescriptorDacl`` must be called with all four real parameters
    (security descriptor, present, dacl, dacl-defaulted). The fake only
    populates the outputs when it is given the fourth out-parameter, so the
    pre-fix three-argument call is caught: it leaves the descriptor unset and
    the code must still handle the failure without crashing.
    """

    # A minimal readable DACL: one ACCESS_ALLOWED_ACE for the owner SID, in
    # the layout _dacl_principals parses (ACL header + one allow ACE).
    _OWNER_SID_PTR = 0x5000

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.dacl_defaulted_argcount: int | None = None
        self.error_code = 5
        self.last_error = 5
        self.fail_get_dacl = False
        self.fail_set_named = False
        self.fail_get_security_info = False
        self.fail_open_process_token = False
        self.fail_get_ace = False
        self.null_descriptor = False
        self.null_dacl = False
        self.null_ace = False
        # A readable ACL buffer with one allow ACE so _dacl_principals parses
        # one entry; the SID string comes from the mocked ConvertSidToStringSidW.
        import ctypes as _ct

        self._acl_buf = _ct.create_string_buffer(_ct.sizeof(_Acl) + _ct.sizeof(_AceHeader) + 4 + 8)
        acl = _Acl(
            AclRevision=2,
            AclSize=_ct.sizeof(self._acl_buf),
            AceCount=1,
            Sbz2=0,
        )
        _ct.memmove(self._acl_buf, _ct.byref(acl), _ct.sizeof(_Acl))
        ace_off = _ct.sizeof(_Acl)
        _ct.memmove(
            _ct.byref(self._acl_buf, ace_off),
            _ct.byref(_AceHeader(AceType=0, AceFlags=0, AceSize=_ct.sizeof(_AceHeader) + 4 + 8)),
            _ct.sizeof(_AceHeader),
        )
        _ct.memmove(
            _ct.byref(self._acl_buf, ace_off + _ct.sizeof(_AceHeader)),
            (0xF0000000).to_bytes(4, "little"),
            4,
        )
        _ct.memmove(
            _ct.byref(self._acl_buf, ace_off + _ct.sizeof(_AceHeader) + 4),
            _ct.pointer(_ct.c_void_p(self._OWNER_SID_PTR)),
            8,
        )
        self._dacl_ptr = _ct.addressof(self._acl_buf)
        # A valid ACE header the fake GetAce returns, so _dacl_principals can
        # read it without dereferencing an unmapped address.
        self._ace_buf = _ct.create_string_buffer(_ct.sizeof(_AceHeader) + 4 + 8)
        _ct.memmove(
            self._ace_buf,
            _ct.byref(_AceHeader(AceType=0, AceFlags=0, AceSize=_ct.sizeof(_AceHeader) + 4 + 8)),
            _ct.sizeof(_AceHeader),
        )
        _ct.memmove(
            _ct.byref(self._ace_buf, _ct.sizeof(_AceHeader)),
            (0xF0000000).to_bytes(4, "little"),
            4,
        )
        _ct.memmove(
            _ct.byref(self._ace_buf, _ct.sizeof(_AceHeader) + 4),
            _ct.pointer(_ct.c_void_p(self._OWNER_SID_PTR)),
            8,
        )
        self._ace_ptr = _ct.addressof(self._ace_buf)

    def __getattr__(self, name: str) -> Any:
        if name == "GetSecurityDescriptorDacl":
            return self._get_dacl
        if name == "ConvertStringSecurityDescriptorToSecurityDescriptorW":
            return self._convert_sddl
        if name == "SetNamedSecurityInfoW":
            return self._set_named
        if name == "GetNamedSecurityInfoW":
            return self._get_named
        if name == "GetSecurityInfo":
            return self._get_security_info
        if name == "ConvertSidToStringSidW":
            return self._sid_string
        if name == "ConvertStringSidToSidW":
            return self._string_to_sid
        if name == "OpenProcessToken":
            return self._open_process_token
        if name == "GetTokenInformation":
            return self._get_token_information
        if name == "GetAce":
            return self._get_ace
        raise AttributeError(name)

    def _get_dacl(self, descriptor, present, dacl, defaulted=None):
        # The real API takes four arguments. Record how many were passed and
        # whether the fourth out-parameter is a writable pointer we can fill.
        self.calls.append(("GetSecurityDescriptorDacl", (descriptor, present, dacl, defaulted)))
        self.dacl_defaulted_argcount = (
            None if defaulted is None else getattr(getattr(defaulted, "_obj", None), "_type_", None)
        )
        if self.fail_get_dacl:
            self.last_error = self.error_code
            return 0
        # Only publish the DACL when the caller gave us a writable c_void_p.
        # A byref over an initialized c_void_p has _obj.value None, so presence
        # is checked with hasattr, never by testing the current value.
        if (
            not self.null_dacl
            and dacl is not None
            and hasattr(getattr(dacl, "_obj", None), "value")
        ):
            dacl._obj.value = self._dacl_ptr
        if present is not None and hasattr(getattr(present, "_obj", None), "value"):
            present._obj.value = 1
        if defaulted is not None and hasattr(getattr(defaulted, "_obj", None), "value"):
            defaulted._obj.value = 0
        return 1

    def _convert_sddl(self, sddl, revision, descriptor, size):
        self.calls.append(
            (
                "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                (sddl, revision, descriptor, size),
            )
        )
        if (
            not self.null_descriptor
            and descriptor is not None
            and hasattr(getattr(descriptor, "_obj", None), "value")
        ):
            descriptor._obj.value = 0x2000
        return 1

    def _set_named(self, *args):
        self.calls.append(("SetNamedSecurityInfoW", args))
        if self.fail_set_named:
            return self.error_code
        return 0

    def _get_named(self, *args):
        self.calls.append(("GetNamedSecurityInfoW", args))
        # (path, objectType, info, owner*, group*, dacl*, sacl*, sd*)
        owner, dacl, sd = args[3], args[5], args[7]
        if owner is not None and hasattr(getattr(owner, "_obj", None), "value"):
            owner._obj.value = 0x4000
        if (
            not self.null_dacl
            and dacl is not None
            and hasattr(getattr(dacl, "_obj", None), "value")
        ):
            dacl._obj.value = self._dacl_ptr
        if sd is not None and hasattr(getattr(sd, "_obj", None), "value"):
            sd._obj.value = 0x2000
        return 0

    def _get_security_info(self, *args):
        self.calls.append(("GetSecurityInfo", args))
        if self.fail_get_security_info:
            return self.error_code
        # (handle, objectType, info, owner*, group*, dacl*, sacl*, sd*)
        owner, dacl, sd = args[3], args[5], args[7]
        if owner is not None and hasattr(getattr(owner, "_obj", None), "value"):
            owner._obj.value = 0x4000
        if (
            not self.null_dacl
            and dacl is not None
            and hasattr(getattr(dacl, "_obj", None), "value")
        ):
            dacl._obj.value = self._dacl_ptr
        if sd is not None and hasattr(getattr(sd, "_obj", None), "value"):
            sd._obj.value = 0x2000
        return 0

    def _sid_string(self, sid_ptr, text):
        self.calls.append(("ConvertSidToStringSidW", (sid_ptr, text)))
        if text is not None and hasattr(getattr(text, "_obj", None), "value"):
            text._obj.value = "S-1-5-21-1-2-3-1001"
        return 1

    def _string_to_sid(self, sid_str, sid_ptr):
        self.calls.append(("ConvertStringSidToSidW", (sid_str, sid_ptr)))
        if sid_ptr is not None and hasattr(getattr(sid_ptr, "_obj", None), "value"):
            sid_ptr._obj.value = 0x5000
        return 1

    def _open_process_token(self, process, access, token_handle):
        self.calls.append(("OpenProcessToken", (process, access, token_handle)))
        if self.fail_open_process_token:
            self.last_error = self.error_code
            return 0
        if token_handle is not None and hasattr(getattr(token_handle, "_obj", None), "value"):
            token_handle._obj.value = 0x6000
        return 1

    def _get_token_information(self, token, info_class, buf, buf_len, return_len):
        self.calls.append(("GetTokenInformation", (token, info_class, buf, buf_len, return_len)))
        needed = ctypes.sizeof(ctypes.c_void_p)
        if return_len is not None and hasattr(getattr(return_len, "_obj", None), "value"):
            return_len._obj.value = needed
        if buf is None or buf_len < needed:
            self.last_error = 122  # ERROR_INSUFFICIENT_BUFFER
            return 0
        ctypes.memmove(buf, ctypes.byref(ctypes.c_void_p(self._OWNER_SID_PTR)), needed)
        return 1

    def _get_ace(self, dacl, index, ace_ptr):
        self.calls.append(("GetAce", (dacl, index, ace_ptr)))
        if self.fail_get_ace:
            self.last_error = self.error_code
            return 0
        if ace_ptr is not None and hasattr(getattr(ace_ptr, "_obj", None), "value"):
            ace_ptr._obj.value = 0 if self.null_ace else self._ace_ptr
        return 1


class _FakeKernel32:
    def __init__(self, fake: _FakeAdvapi32) -> None:
        self.fake = fake
        self.local_free_calls: list[int] = []
        self.create_file_calls: list[tuple[Any, ...]] = []
        self.close_handle_calls: list[Any] = []
        self.open_file_handles: set[int] = set()
        self.fail_create_file = False

    def LocalFree(self, pointer):
        val = pointer.value if hasattr(pointer, "value") else pointer
        self.local_free_calls.append(val)

    def GetCurrentProcess(self):
        return 0x1000

    def CreateFileW(self, path, access, share_mode, security_attrs, creation_disp, flags, template):
        self.create_file_calls.append(
            (path, access, share_mode, security_attrs, creation_disp, flags, template)
        )
        if self.fail_create_file:
            self.fake.last_error = self.fake.error_code
            return ctypes.c_void_p(-1).value
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            self.fake.last_error = 80
            return ctypes.c_void_p(-1).value
        self.open_file_handles.add(fd)
        return fd

    def CloseHandle(self, handle):
        self.close_handle_calls.append(handle)
        if isinstance(handle, int) and handle in self.open_file_handles:
            self.open_file_handles.discard(handle)
            with contextlib.suppress(OSError):
                os.close(handle)
        return 1


def _make_fn(handler):
    def call(*args, **kwargs):
        return handler(*args, **kwargs)

    call.argtypes = None  # type: ignore[attr-defined]
    call.restype = None  # type: ignore[attr-defined]
    return call


def _install_windows_mocks(
    monkeypatch, fake: _FakeAdvapi32 | None = None
) -> tuple[_FakeAdvapi32, _FakeKernel32]:
    fake = fake if fake is not None else _FakeAdvapi32()
    fake.last_error = fake.error_code
    kernel = _FakeKernel32(fake)
    # The real advapi32/kernel32 expose each API as a ctypes function that
    # carries .argtypes/.restype; the code assigns those.
    advapi_ns = {
        name: _make_fn(getattr(fake, name))
        for name in (
            "GetSecurityDescriptorDacl",
            "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            "SetNamedSecurityInfoW",
            "GetNamedSecurityInfoW",
            "GetSecurityInfo",
            "ConvertSidToStringSidW",
            "ConvertStringSidToSidW",
            "OpenProcessToken",
            "GetTokenInformation",
            "GetAce",
        )
    }
    kernel_ns = {
        name: _make_fn(getattr(kernel, name))
        for name in ("LocalFree", "GetCurrentProcess", "CreateFileW", "CloseHandle")
    }
    fake_advapi = SimpleNamespace(**advapi_ns)
    fake_kernel = SimpleNamespace(**kernel_ns)
    win_dll_calls: list[tuple[str, bool]] = []

    def fake_win_dll(name: str, use_last_error: bool = False):
        win_dll_calls.append((name, use_last_error))
        if name == "advapi32":
            return fake_advapi
        if name == "kernel32":
            return fake_kernel
        raise ValueError(f"Unexpected DLL: {name}")

    fake.win_dll_calls = win_dll_calls
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "get_last_error", lambda: fake.last_error, raising=False)
    # load() on Windows checks the opened handle via msvcrt.get_osfhandle;
    # provide it so the fd-based ACL read is exercisable off Windows.
    if "msvcrt" not in sys.modules:
        monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: fd))
    monkeypatch.setattr(credentials, "_open_osfhandle", lambda handle: handle)
    monkeypatch.setattr(ctypes, "WinDLL", fake_win_dll, raising=False)
    # Production must reach advapi32/kernel32 only through the WinDLL
    # accessors with use_last_error=True. Nulling ctypes.windll makes any
    # leftover ctypes.windll call site fail here, even on a Windows host
    # where the attribute exists for real.
    monkeypatch.setattr(ctypes, "windll", None, raising=False)
    return fake, kernel


def test_get_security_descriptor_dacl_takes_four_arguments(monkeypatch) -> None:
    """The production _set_windows_dacl declares all four real parameters."""
    fake, _kernel = _install_windows_mocks(monkeypatch)
    target = credentials.credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("server_url = 'http://example.com'\ntoken = 'x'\n")
    credentials._set_windows_dacl(target, "D:P(A;;FA;;;OW)(A;;FA;;;SY)")
    # The production code sets argtypes on the mocked callable before calling.
    argtypes = ctypes.WinDLL("advapi32", use_last_error=True).GetSecurityDescriptorDacl.argtypes
    assert len(argtypes) == 4, argtypes
    # The fourth parameter must be a pointer to the defaulted flag.
    assert argtypes[3] == ctypes.POINTER(ctypes.c_int), argtypes
    dacl_calls = [c for c in fake.calls if c[0] == "GetSecurityDescriptorDacl"]
    assert dacl_calls, "GetSecurityDescriptorDacl was never called"
    args = dacl_calls[0][1]
    assert len(args) == 4, f"expected 4 args, got {len(args)}: {args}"
    # The fourth argument is a byref over a c_int (the defaulted out-flag).
    assert getattr(getattr(args[3], "_obj", None), "_type_", None) == ctypes.c_int._type_, args[3]


def test_set_windows_dacl_passes_the_defaulted_out_parameter(monkeypatch) -> None:
    """_set_windows_dacl must supply the fourth argument or the call overruns."""
    fake, _kernel = _install_windows_mocks(monkeypatch)
    target = credentials.credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("server_url = 'http://example.com'\ntoken = 'x'\n")
    credentials._set_windows_dacl(target, "D:P(A;;FA;;;OW)(A;;FA;;;SY)")
    dacl_calls = [c for c in fake.calls if c[0] == "GetSecurityDescriptorDacl"]
    assert dacl_calls, "GetSecurityDescriptorDacl was never called"
    args = dacl_calls[0][1]
    assert len(args) == 4, f"expected 4 args, got {len(args)}: {args}"
    # The fourth argument is a writable pointer to the defaulted flag.
    assert getattr(getattr(args[3], "_obj", None), "_type_", None) == ctypes.c_int._type_, args[3]


def test_set_windows_dacl_raises_cleanly_when_the_api_fails(monkeypatch) -> None:
    """A failing GetSecurityDescriptorDacl becomes OSError, not a crash."""
    fake, _kernel = _install_windows_mocks(monkeypatch)
    fake.fail_get_dacl = True
    target = credentials.credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(OSError, match="GetSecurityDescriptorDacl failed"):
        credentials._set_windows_dacl(target, "D:P(A;;FA;;;OW)(A;;FA;;;SY)")


def test_save_on_windows_uses_the_fixed_four_argument_path(monkeypatch, tmp_home: Path) -> None:
    """save() on Windows completes and verifies the DACL with the corrected call."""
    fake, _kernel = _install_windows_mocks(monkeypatch)
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert path.exists()
    dacl_calls = [c for c in fake.calls if c[0] == "GetSecurityDescriptorDacl"]
    assert dacl_calls, "save() did not call GetSecurityDescriptorDacl"
    for _name, args in dacl_calls:
        assert len(args) == 4, args
    # The written file must still round-trip.
    assert credentials.load().token.get_secret_value() == "pep_pat_abc"


def test_save_sets_a_protected_owner_and_system_dacl_on_the_temp_file(
    monkeypatch, tmp_home: Path
) -> None:
    """save() creates the temp file with a private owner+SYSTEM DACL from birth.

    Mock-order proof: CreateFileW receives a non-null protected security descriptor
    for owner+SYSTEM with exclusive share mode (0) and CREATE_NEW (1), the opened
    handle's ACL is verified while size is 0 before writing the token, and a second
    verification runs after the token bytes are written and before replace.
    """
    fake = _FakeAdvapi32()
    _fake, kernel = _install_windows_mocks(monkeypatch, fake)
    tmp_sizes_at_verify: list[int] = []
    orig_get_info = fake._get_security_info
    orig_get_named = fake._get_named

    def record_handle_verify_size(*args):
        if kernel.create_file_calls:
            tmp_path = Path(kernel.create_file_calls[0][0])
            if tmp_path.exists():
                tmp_sizes_at_verify.append(tmp_path.stat().st_size)
        return orig_get_info(*args)

    def record_named_verify_size(*args):
        if str(args[0]).endswith(".tmp"):
            tmp_sizes_at_verify.append(Path(args[0]).stat().st_size)
        return orig_get_named(*args)

    monkeypatch.setattr(
        ctypes.WinDLL("advapi32", use_last_error=True),
        "GetSecurityInfo",
        record_handle_verify_size,
    )
    monkeypatch.setattr(
        ctypes.WinDLL("advapi32", use_last_error=True),
        "GetNamedSecurityInfoW",
        record_named_verify_size,
    )
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert path.exists()
    assert tmp_sizes_at_verify[0] == 0, tmp_sizes_at_verify
    assert tmp_sizes_at_verify[-1] > 0, tmp_sizes_at_verify
    sddl_calls = [
        c for c in fake.calls if c[0] == "ConvertStringSecurityDescriptorToSecurityDescriptorW"
    ]
    assert sddl_calls == [
        (
            "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            (
                "O:S-1-5-21-1-2-3-1001D:P(A;;FA;;;S-1-5-21-1-2-3-1001)(A;;FA;;;S-1-5-18)",
                1,
                sddl_calls[0][1][2],
                None,
            ),
        )
    ]
    assert len(kernel.create_file_calls) == 1, kernel.create_file_calls
    cf_args = kernel.create_file_calls[0]
    assert str(cf_args[0]).endswith(".tmp"), cf_args[0]
    assert cf_args[2] == 0, cf_args  # dwShareMode=0 (exclusive)
    assert cf_args[3] is not None, cf_args  # lpSecurityAttributes
    sa = cf_args[3]._obj
    assert sa.lpSecurityDescriptor == 0x2000, sa.lpSecurityDescriptor
    assert cf_args[4] == 1, cf_args  # CREATE_NEW
    # Descriptor (0x2000) must be freed.
    assert 0x2000 in kernel.local_free_calls
    # Every WinDLL load must enable use_last_error=True.
    assert all(use_err for _name, use_err in fake.win_dll_calls), fake.win_dll_calls
    # The final file must round-trip and load.
    assert credentials.load().token.get_secret_value() == "pep_pat_abc"


def test_save_blocks_inherited_aces_via_protected_dacl_flag(monkeypatch, tmp_home: Path) -> None:
    """save() includes D:P in the SDDL at CreateFileW and _set_windows_dacl sets 0x80000000."""
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    protected = False
    orig_set_named = fake._set_named

    def track_set_named(*args):
        nonlocal protected
        protected = bool(args[2] & 0x80000000)
        return orig_set_named(*args)

    monkeypatch.setattr(
        ctypes.WinDLL("advapi32", use_last_error=True),
        "SetNamedSecurityInfoW",
        track_set_named,
    )
    path = credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert path.exists()
    sddl_calls = [
        c for c in fake.calls if c[0] == "ConvertStringSecurityDescriptorToSecurityDescriptorW"
    ]
    assert "D:P(" in sddl_calls[0][1][0]
    credentials._set_private_windows_acl(path)
    assert protected is True


def _set_fake_ace_type(fake: _FakeAdvapi32, ace_type: int) -> None:
    """Rewrite the fake ACE header returned by GetAce to ``ace_type``."""
    ctypes.memmove(
        fake._ace_buf,
        ctypes.byref(credentials._AceHeader(AceType=ace_type, AceFlags=0, AceSize=20)),
        ctypes.sizeof(credentials._AceHeader),
    )


def test_dacl_principals_rejects_non_zero_allow_ace_and_handles_null_dacl(monkeypatch) -> None:
    """_dacl_principals fails closed on every non-zero allow ACE type and on null inputs.

    Allow variants 4 (compound), 5 (object), 9 (callback conditional) and
    11 (callback object) grant access like type 0 and must never be skipped.
    Unknown types also refuse. Deny types may be ignored because they grant
    nothing, but a deny-only DACL still fails the private check downstream
    because no allow principal is recorded.
    """
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    assert credentials._dacl_principals(0x4000, 0) == ("S-1-5-21-1-2-3-1001", [])
    with pytest.raises(credentials.CredentialsError, match="no owner SID"):
        credentials._dacl_principals(0, fake._dacl_ptr)

    for ace_type in (4, 5, 9, 11, 2, 3, 7, 13):
        _set_fake_ace_type(fake, ace_type)
        with pytest.raises(
            credentials.CredentialsError, match=f"Unsupported Windows ACE type {ace_type}"
        ):
            credentials._dacl_principals(0x4000, fake._dacl_ptr)

    for ace_type in (1, 6, 10, 12):
        _set_fake_ace_type(fake, ace_type)
        assert credentials._dacl_principals(0x4000, fake._dacl_ptr) == (
            "S-1-5-21-1-2-3-1001",
            [],
        )

    _set_fake_ace_type(fake, 0)
    fake.null_ace = True
    with pytest.raises(credentials.CredentialsError, match="null ACE"):
        credentials._dacl_principals(0x4000, fake._dacl_ptr)


def test_save_refuses_when_dacl_contains_a_conditional_allow_ace(
    monkeypatch, tmp_home: Path
) -> None:
    """End to end: a type 9 ACE in the verified DACL stops save() before replace."""
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    _set_fake_ace_type(fake, 9)
    with pytest.raises(credentials.CredentialsError, match="Unsupported Windows ACE type 9"):
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert not credentials.credentials_path().exists()
    assert not list(credentials.credentials_path().parent.glob("*.tmp"))


def test_require_private_windows_acl_rejects_group_owner(monkeypatch, tmp_home: Path) -> None:
    """_require_private_windows_acl refuses files owned by a group SID instead of TokenUser.

    The mock TokenUser is S-1-5-21-1-2-3-1001. BUILTIN Administrators,
    BUILTIN Users and Everyone as file owner must all refuse, even when the
    DACL grants only that group owner and SYSTEM.
    """
    _install_windows_mocks(monkeypatch)
    for group_sid in ("S-1-5-32-544", "S-1-5-32-545", "S-1-1-0"):
        monkeypatch.setattr(
            credentials,
            "_windows_acl_principals",
            lambda _path, group_sid=group_sid: (group_sid, [group_sid, "S-1-5-18"]),
        )
        with pytest.raises(credentials.CredentialsError, match="lets other users read it"):
            credentials._require_private_windows_acl(credentials.credentials_path())


def test_acl_is_private_requires_the_expected_current_user_owner() -> None:
    """expected_owner_sid pins the owner to TokenUser, not to whatever owns the file."""
    user = "S-1-5-21-1-2-3-1001"
    system = credentials._SYSTEM_SID
    assert credentials._acl_is_private(user, [user, system], expected_owner_sid=user)
    for group_sid in ("S-1-5-32-544", "S-1-5-32-545", "S-1-1-0"):
        assert not credentials._acl_is_private(
            group_sid, [group_sid, system], expected_owner_sid=user
        )
    # A user-owned file still refuses when the caller expects someone else.
    assert not credentials._acl_is_private(
        user, [user, system], expected_owner_sid="S-1-5-21-9-9-9-2002"
    )


def test_windows_save_and_load_error_cleanup_paths(monkeypatch, tmp_home: Path) -> None:
    """Windows ACL failures during save() clean up the temp file, and load() fails closed."""
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    fake.fail_get_dacl = True
    with pytest.raises(
        credentials.CredentialsError, match="could not create temporary file with private Windows"
    ):
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    # No leftover .tmp files, and no token bytes left anywhere in the config dir.
    config_dir = credentials.credentials_path().parent
    assert not list(config_dir.glob("*.tmp"))
    assert not credentials.credentials_path().exists()
    for leftover in config_dir.iterdir():
        assert "pep_pat_abc" not in leftover.read_text()

    fake.fail_get_dacl = False
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    fake.fail_get_security_info = True
    with pytest.raises(credentials.CredentialsError, match="GetSecurityInfo failed"):
        credentials.load()


def test_windows_save_refuses_when_create_file_or_set_named_fails(
    monkeypatch, tmp_home: Path
) -> None:
    """CreateFileW failure in save() and SetNamedSecurityInfoW failure both abort cleanly."""
    fake = _FakeAdvapi32()
    _fake, kernel = _install_windows_mocks(monkeypatch, fake)
    kernel.fail_create_file = True
    with pytest.raises(
        credentials.CredentialsError, match="could not create temporary file with private Windows"
    ):
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    assert not credentials.credentials_path().exists()
    assert not list(credentials.credentials_path().parent.glob("*.tmp"))

    kernel.fail_create_file = False
    fake.fail_set_named = True
    with pytest.raises(OSError, match="SetNamedSecurityInfoW failed"):
        credentials._set_private_windows_acl(credentials.credentials_path())


def test_windows_create_temp_closes_handle_if_open_osfhandle_fails(
    monkeypatch, tmp_home: Path
) -> None:
    """If _open_osfhandle raises, the Win32 HANDLE is closed and descriptor freed."""
    fake = _FakeAdvapi32()
    _fake, kernel = _install_windows_mocks(monkeypatch, fake)
    monkeypatch.setattr(
        credentials,
        "_open_osfhandle",
        lambda _handle: (_ for _ in ()).throw(OSError("open_osfhandle failed")),
    )
    parent = credentials.credentials_path().parent
    parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(OSError, match="open_osfhandle failed"):
        credentials._create_private_windows_temp(parent, prefix=".credentials.", suffix=".tmp")
    assert not kernel.open_file_handles
    assert not list(parent.glob("*.tmp"))
    assert 0x2000 in kernel.local_free_calls


def test_windows_load_refuses_a_null_dacl(monkeypatch, tmp_home: Path) -> None:
    """A NULL DACL grants everyone in Windows, so load() must refuse it."""
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    fake.null_dacl = True
    with pytest.raises(credentials.CredentialsError, match="access control"):
        credentials.load()


def test_set_windows_dacl_never_passes_a_null_dacl_or_descriptor(monkeypatch) -> None:
    """Null descriptor and null DACL from the SDDL conversion refuse before SetNamed call."""
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    target = credentials.credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("server_url = 'http://example.com'\ntoken = 'x'\n")

    fake.null_descriptor = True
    with pytest.raises(OSError, match="returned no descriptor"):
        credentials._set_windows_dacl(target, "D:P(A;;FA;;;OW)(A;;FA;;;SY)")
    assert not [c for c in fake.calls if c[0] == "SetNamedSecurityInfoW"]

    fake.null_descriptor = False
    fake.null_dacl = True
    fake.calls.clear()
    with pytest.raises(OSError, match="SDDL described no DACL"):
        credentials._set_windows_dacl(target, "D:P(A;;FA;;;OW)(A;;FA;;;SY)")
    assert not [c for c in fake.calls if c[0] == "SetNamedSecurityInfoW"]


def test_windows_load_refuses_when_the_current_user_token_cannot_be_read(
    monkeypatch, tmp_home: Path
) -> None:
    """TokenUser lookup failure fails load() closed instead of trusting the file owner."""
    fake = _FakeAdvapi32()
    _install_windows_mocks(monkeypatch, fake)
    credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    fake.fail_open_process_token = True
    with pytest.raises(credentials.CredentialsError, match="could not verify") as excinfo:
        credentials.load()
    assert "OpenProcessToken failed" in str(excinfo.value)


def test_windows_acl_error_codes_propagate_through_use_last_error(
    monkeypatch, tmp_home: Path
) -> None:
    """Every WinDLL load uses use_last_error=True and the real error code reaches the caller."""
    fake = _FakeAdvapi32()
    fake.error_code = 1314
    _install_windows_mocks(monkeypatch, fake)
    fake.fail_get_dacl = True
    with pytest.raises(
        credentials.CredentialsError, match="could not create temporary file with private Windows"
    ) as excinfo:
        credentials.save(server_url="http://example.com", token=SecretStr("pep_pat_abc"))
    cause = excinfo.value.__cause__
    assert isinstance(cause, OSError)
    assert cause.errno == 1314
    assert fake.win_dll_calls, "no WinDLL load was recorded"
    assert all(use_err for _name, use_err in fake.win_dll_calls), fake.win_dll_calls
    assert {name for name, _use_err in fake.win_dll_calls} == {"advapi32", "kernel32"}


def test_acl_is_private_refuses_an_extra_principal() -> None:
    """_acl_is_private refuses any ALLOW principal beyond owner and SYSTEM."""
    owner = "S-1-5-21-1-2-3-1001"
    # Owner + SYSTEM only: private.
    assert credentials._acl_is_private(owner, [owner, "S-1-5-18"])
    # An extra inherited group ACE: not private.
    assert not credentials._acl_is_private(owner, [owner, "S-1-5-18", "S-1-5-32-545"])
    # Missing the owner: not private.
    assert not credentials._acl_is_private(owner, ["S-1-5-18"])
    # Empty: not private (fails closed).
    assert not credentials._acl_is_private(owner, [])
