"""The escape matrix, and the caps, for the local filesystem toolset.

The client-tools design puts **all** filesystem enforcement on this
side of the wire — the server sends a tool name and arguments and cannot
check a path on a disk it cannot see. So this file is where the security
argument of the whole feature is either true or not, and each test here is
one row of the escape matrix: ``..``, a symlink pointing out of the root,
an absolute path, and a root-prefix confusion like ``/notes`` versus
``/notes-private``.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from pepper_cli.provider import _winfs
from pepper_cli.provider import fs as provider_fs
from pepper_cli.provider.fs import FilesystemProvider, PathRefused


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    root = tmp_path / "notes"
    (root / "projects").mkdir(parents=True)
    (root / "plan.md").write_text("Ship the thing.\nCall it phase one.\n")
    (root / "projects" / "2026.md").write_text("A plan for 2026.\n")
    return root


# ---------------------------------------------------------------------------
# Containment — the four escapes


def test_dotdot_cannot_climb_out_of_the_root(notes: Path, tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("not yours")
    provider = FilesystemProvider([notes])
    text, is_error = provider.call("fs_read", {"path": "../secret.txt"})
    assert is_error
    assert "not yours" not in text


def test_a_symlink_pointing_out_of_the_root_is_refused(notes: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("not yours")
    (notes / "link.txt").symlink_to(outside)
    provider = FilesystemProvider([notes])
    text, is_error = provider.call("fs_read", {"path": "link.txt"})
    assert is_error, text
    assert "not yours" not in text


def test_an_absolute_path_is_refused_rather_than_joined(notes: Path, tmp_path: Path) -> None:
    """``Path(root) / "/etc/passwd"`` is ``/etc/passwd`` — the join silently
    discards the root, which is why absolute paths are refused before any
    resolution happens rather than sanitized after it."""
    outside = tmp_path / "secret.txt"
    outside.write_text("not yours")
    provider = FilesystemProvider([notes])
    text, is_error = provider.call("fs_read", {"path": str(outside)})
    assert is_error
    assert "absolute" in text.lower()


def test_a_sibling_whose_name_starts_with_the_root_is_not_inside_it(tmp_path: Path) -> None:
    """``"/notes-private".startswith("/notes")`` is True.

    The containment check compares resolved *path components*, so this
    passes; a prefix check would let the whole sibling tree through.
    """
    root = tmp_path / "notes"
    root.mkdir()
    sibling = tmp_path / "notes-private"
    sibling.mkdir()
    (sibling / "diary.md").write_text("not yours")
    provider = FilesystemProvider([root])
    text, is_error = provider.call("fs_read", {"path": "../notes-private/diary.md"})
    assert is_error
    assert "not yours" not in text
    assert not provider_fs._is_within(sibling.resolve(), root.resolve())


def test_a_missing_file_and_an_out_of_root_file_refuse_identically(
    notes: Path, tmp_path: Path
) -> None:
    """Otherwise ``fs_read`` answers "does this exist?" for the whole disk."""
    (tmp_path / "real-but-outside.txt").write_text("x")
    provider = FilesystemProvider([notes])
    missing, _ = provider.call("fs_read", {"path": "nope.md"})
    outside, _ = provider.call("fs_read", {"path": "../real-but-outside.txt"})
    assert missing == outside


def test_grep_does_not_follow_a_symlink_out_of_the_root(notes: Path, tmp_path: Path) -> None:
    """The escape ``fs_read`` closes and ``fs_grep`` nearly did not.

    ``os.walk(followlinks=False)`` refuses to *descend* a symlinked
    directory and says nothing about a symlinked file, so a walked candidate
    reaches the open with no realpath check of its own unless one is applied
    to it — which is how a search would return content from outside the
    grant that a direct read of the same link is refused.
    """
    outside = tmp_path / "outside.md"
    outside.write_text("needle in a file you never shared\n")
    (notes / "link.md").symlink_to(outside)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert "No matches" in text
    assert "never shared" not in text


def test_grep_does_not_descend_a_symlinked_directory_out_of_the_root(
    notes: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("needle in a folder you never shared\n")
    (notes / "linked").symlink_to(outside, target_is_directory=True)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert "No matches" in text


def test_list_does_not_publish_a_symlink_pointing_out_of_the_root(
    notes: Path, tmp_path: Path
) -> None:
    """``stat()`` follows the link, so listing one would leak an external
    file's existence and its size."""
    outside = tmp_path / "outside.md"
    outside.write_text("x" * 4096)
    (notes / "link.md").symlink_to(outside)
    text, _ = FilesystemProvider([notes]).call("fs_list", {})
    assert "link.md" not in text


def test_read_does_not_load_more_than_the_cap(notes: Path, monkeypatch) -> None:
    """The cap has to bound I/O, not just the returned string: slicing
    ``read_bytes()`` loads a multi-gigabyte file in full before trimming it,
    and ``fs_grep`` would do it once per candidate."""
    monkeypatch.setattr(provider_fs, "MAX_READ_BYTES", 8)
    read_sizes: list[int | None] = []
    real_fdopen = os.fdopen

    def spy(*args, **kwargs):
        handle = real_fdopen(*args, **kwargs)
        original = handle.read

        def read(size=-1):
            read_sizes.append(size)
            return original(size)

        handle.read = read
        return handle

    monkeypatch.setattr(provider_fs.os, "fdopen", spy)
    (notes / "long.md").write_text("y" * 100_000)
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "long.md"})
    assert not is_error
    assert "truncated" in text
    # The binary sniff reads its own fixed window; the content read must ask
    # for the cap plus the one byte that distinguishes "ended" from "cut".
    assert provider_fs.MAX_READ_BYTES + 1 in read_sizes
    assert all(size is not None and size > 0 for size in read_sizes)


# ---------------------------------------------------------------------------
# Special files and binaries


def test_a_directory_is_not_a_readable_file(notes: Path) -> None:
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "projects"})
    assert is_error
    assert "file" in text.lower()


# POSIX-only on purpose (#46): ``os.mkfifo`` has no Windows equivalent, and no
# other non-regular file can be created from a test there without elevated
# rights or reserved device names. The ``is_file()`` refusal this exercises is
# platform-neutral and runs on Windows via the directory case above.
@pytest.mark.skipif(sys.platform == "win32", reason="intentionally POSIX-only: no Windows FIFO")
def test_a_fifo_is_refused_rather_than_opened(notes: Path) -> None:
    os.mkfifo(notes / "pipe")
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "pipe"})
    assert is_error
    assert "readable file" in text


def test_a_binary_file_is_refused_by_content_not_only_by_suffix(notes: Path) -> None:
    (notes / "blob.md").write_bytes(b"text\x00more")
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "blob.md"})
    assert is_error
    assert "binary" in text


def test_a_binary_suffix_is_refused_without_reading_it(notes: Path) -> None:
    (notes / "photo.png").write_bytes(b"not actually a png")
    _, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "photo.png"})
    assert is_error


# ---------------------------------------------------------------------------
# Caps


def test_read_truncates_at_the_cap_and_says_so(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_READ_BYTES", 16)
    (notes / "long.md").write_text("x" * 200)
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "long.md"})
    assert not is_error
    assert "truncated" in text
    assert text.count("x") == 16


def test_list_truncates_at_the_cap_and_says_so(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 3)
    for i in range(10):
        (notes / f"f{i}.md").write_text("x")
    text, is_error = FilesystemProvider([notes]).call("fs_list", {})
    assert not is_error
    assert "truncated" in text


def test_list_cap_is_not_truncated_by_trailing_secret_files(tmp_path: Path, monkeypatch) -> None:
    """Entries past the cap that are excluded secrets do not fake truncation.

    VR-fe7c4622: the cap must apply to entries that would actually be shown,
    so ordinary entries up to the cap return without a truncation warning and
    a secret sorting after the cap is neither listed nor reported as one.
    """
    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 3)
    root = tmp_path / "root"
    root.mkdir()
    for i in range(3):
        (root / f"a{i}.md").write_text("x")
    (root / "server.key").write_text("secret key\n")  # sorts after the ordinary entries
    text, is_error = FilesystemProvider([root]).call("fs_list", {})
    assert not is_error
    assert "truncated" not in text
    assert "a0.md" in text and "a2.md" in text
    assert "server.key" not in text


def test_list_cap_drops_no_unshowable_notice_for_trailing_names(
    tmp_path: Path, monkeypatch
) -> None:
    """VR-fe7c4622: unshowable names past the cap are still counted in the notice.

    A directory at the cap whose later entry is unshowable must still report
    the unshowable count rather than truncating early and dropping the notice.
    """
    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 2)
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.md").write_text("x")
    (root / "b.md").write_text("x")
    (root / "z.md").write_text("x")
    # Treat the last entry as unshowable (as an undecodable name would be) and
    # assert it is still counted in the notice rather than dropping it or
    # mistaking the cap for truncation.
    real_showable = provider_fs._showable
    monkeypatch.setattr(
        provider_fs,
        "_showable",
        lambda text: False if text == "z.md" else real_showable(text),
    )
    text, is_error = FilesystemProvider([root]).call("fs_list", {})
    assert not is_error
    assert "can't be shown" in text
    assert "truncated" not in text


def test_grep_stops_at_the_match_cap(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_GREP_MATCHES", 2)
    (notes / "many.md").write_text("needle\n" * 10)
    text, is_error = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert not is_error
    assert text.count("needle") <= 4  # two hit lines, each echoing the term
    assert "stopped at" in text


def test_grep_snippets_are_bounded(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "GREP_SNIPPET_CHARS", 10)
    (notes / "wide.md").write_text("needle" + "z" * 5_000)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert max(len(line) for line in text.splitlines()) < 80


def test_grep_skips_ignored_directories(notes: Path) -> None:
    (notes / ".git").mkdir()
    (notes / ".git" / "config.md").write_text("needle in the git dir")
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert "No matches" in text


def test_grep_skips_binaries(notes: Path) -> None:
    (notes / "blob.md").write_bytes(b"needle\x00")
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert "No matches" in text


# ---------------------------------------------------------------------------
# Happy paths and shape


def test_list_read_and_grep_answer(notes: Path) -> None:
    provider = FilesystemProvider([notes])
    listing, err = provider.call("fs_list", {})
    assert not err
    assert "plan.md" in listing
    assert "projects/" in listing

    body, err = provider.call("fs_read", {"path": "plan.md"})
    assert not err
    assert "Ship the thing." in body

    hits, err = provider.call("fs_grep", {"query": "PHASE"})
    assert not err
    assert "plan.md:2" in hits


def test_a_result_never_ships_an_absolute_path(notes: Path) -> None:
    """Labels are rooted at the folder's own name, so a result does not hand
    the server the user's home directory."""
    provider = FilesystemProvider([notes])
    for name, args in (
        ("fs_list", {}),
        ("fs_read", {"path": "plan.md"}),
        ("fs_grep", {"query": "Ship"}),
    ):
        text, _ = provider.call(name, args)
        assert str(notes.parent) not in text


def test_manifest_declares_three_read_only_tools(notes: Path) -> None:
    manifest = FilesystemProvider([notes]).manifest()
    assert [t["name"] for t in manifest] == ["fs_list", "fs_read", "fs_grep"]
    assert all(t["annotations"]["readOnlyHint"] is True for t in manifest)
    # Invariant 1: no tool takes a root, base path or scope argument. The
    # moment one does, the grant moves to the server.
    for tool in manifest:
        assert set(tool["inputSchema"].get("properties", {})) <= {"path", "query"}


def test_an_unknown_tool_name_is_an_error_not_an_exception(notes: Path) -> None:
    text, is_error = FilesystemProvider([notes]).call("fs_delete", {})
    assert is_error
    assert "No such tool" in text


def test_a_non_directory_root_is_refused_at_construction(tmp_path: Path) -> None:
    (tmp_path / "file.txt").write_text("x")
    with pytest.raises(PathRefused):
        FilesystemProvider([tmp_path / "file.txt"])


# ---------------------------------------------------------------------------
# Several roots


def test_several_roots_list_as_folders_and_resolve_by_their_own_name(tmp_path: Path) -> None:
    a = tmp_path / "notes"
    b = tmp_path / "work"
    a.mkdir()
    b.mkdir()
    (a / "one.md").write_text("alpha")
    (b / "two.md").write_text("beta")
    provider = FilesystemProvider([a, b])

    top, _ = provider.call("fs_list", {})
    assert "notes/" in top
    assert "work/" in top

    # A path the model read off a result ("work/two.md") resolves in the
    # root it was labelled with, not as ``notes/work/two.md``.
    body, err = provider.call("fs_read", {"path": "work/two.md"})
    assert not err
    assert "beta" in body


def test_grep_with_no_path_searches_every_root(tmp_path: Path) -> None:
    a = tmp_path / "notes"
    b = tmp_path / "work"
    a.mkdir()
    b.mkdir()
    (b / "two.md").write_text("needle")
    hits, err = FilesystemProvider([a, b]).call("fs_grep", {"query": "needle"})
    assert not err
    assert "work/two.md" in hits


# ---------------------------------------------------------------------------
# Arguments are validated, not coerced (#298)


@pytest.mark.parametrize("bad", [None, 1, 1.5, True, ["a.md"], {"p": "a.md"}])
@pytest.mark.parametrize(
    ("tool", "key"), [("fs_list", "path"), ("fs_read", "path"), ("fs_grep", "path")]
)
def test_a_non_string_path_is_an_input_error(notes: Path, tool: str, key: str, bad) -> None:
    args = {"query": "plan", key: bad} if tool == "fs_grep" else {key: bad}
    text, is_error = FilesystemProvider([notes]).call(tool, args)
    assert is_error
    assert "must be a string" in text


@pytest.mark.parametrize("bad", [None, 7, False, ["plan"], {"q": "plan"}])
def test_a_non_string_query_is_an_input_error(notes: Path, bad) -> None:
    text, is_error = FilesystemProvider([notes]).call("fs_grep", {"query": bad})
    assert is_error
    assert "must be a string" in text


def test_missing_required_values_are_input_errors(notes: Path) -> None:
    provider = FilesystemProvider([notes])
    assert provider.call("fs_read", {}) == ("Which file? `path` is required.", True)
    text, is_error = provider.call("fs_grep", {})
    assert is_error
    assert "`query` is required" in text


def test_oversized_inputs_are_refused_before_any_work(notes: Path) -> None:
    provider = FilesystemProvider([notes])
    text, is_error = provider.call("fs_read", {"path": "a" * (provider_fs.MAX_PATH_CHARS + 1)})
    assert is_error
    assert "too long" in text
    text, is_error = provider.call("fs_grep", {"query": "a" * (provider_fs.MAX_QUERY_CHARS + 1)})
    assert is_error
    assert "too long" in text
    _, is_error = provider.call("fs_grep", {"query": "plan", "path": "p" * 5_000})
    assert is_error


def test_a_nul_in_a_path_is_refused_not_raised(notes: Path) -> None:
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "plan.md\x00"})
    assert is_error
    assert "NUL" in text


def test_unknown_extra_arguments_are_ignored(notes: Path) -> None:
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "plan.md", "extra": [1]})
    assert not is_error
    assert "Ship the thing" in text


# ---------------------------------------------------------------------------
# Per-file read cap is reported, not silent (#292)


def test_grep_finds_nothing_past_the_cap_but_does_not_claim_a_clean_miss(
    notes: Path, monkeypatch
) -> None:
    monkeypatch.setattr(provider_fs, "MAX_READ_BYTES", 100)
    (notes / "big.md").write_text("x" * 500 + "\nneedle after the cap\n")
    text, is_error = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert not is_error
    assert "needle after" not in text
    assert text != "No matches for 'needle'."
    assert "search incomplete" in text
    assert "notes/big.md" in text


def test_grep_reports_a_cut_file_alongside_real_hits(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_READ_BYTES", 100)
    (notes / "big.md").write_text("x" * 500 + "\nneedle late\n")
    (notes / "small.md").write_text("needle early\n")
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert "small.md:1: needle early" in text
    assert "only the first 100 bytes of notes/big.md" in text


def test_grep_of_files_under_the_cap_stays_unqualified(notes: Path) -> None:
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "absent-term"})
    assert text == "No matches for 'absent-term'."


# ---------------------------------------------------------------------------
# The traversal budget (#293, #300)


def test_unusable_entries_do_not_spend_the_file_budget(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    """Ignored names, external symlinks and binary suffixes precede the match.

    Six files are really opened (three NUL-sniffed blobs, ``plan.md``, the
    match, ``projects/2026.md``); the dozen unusable entries ahead of them are
    free, so a budget of exactly six still completes.
    """
    monkeypatch.setattr(provider_fs, "MAX_GREP_FILES", 6)
    outside = tmp_path / "outside.md"
    outside.write_text("needle outside\n")
    for i in range(6):
        (notes / f"a{i}-link.md").symlink_to(outside)
        (notes / f"a{i}-pic.png").write_bytes(b"png")
    for i in range(3):
        (notes / f"b{i}-blob.md").write_bytes(b"needle\x00")
    (notes / ".git").mkdir()
    (notes / ".git" / "x.md").write_text("needle in git\n")
    (notes / "zz-match.md").write_text("needle here\n")
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert "zz-match.md:1: needle here" in text
    assert "search incomplete" not in text


def test_a_search_that_fits_the_budget_exactly_is_complete(notes: Path, monkeypatch) -> None:
    """Three entries: ``plan.md``, the ``projects`` folder and ``projects/2026.md``."""
    monkeypatch.setattr(provider_fs, "MAX_GREP_FILES", 2)
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 3)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "absent-term"})
    assert text == "No matches for 'absent-term'."


def test_file_budget_exhaustion_is_reported_even_with_no_matches(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_GREP_FILES", 1)
    text, is_error = FilesystemProvider([notes]).call("fs_grep", {"query": "2026"})
    assert not is_error
    assert "No matches" in text
    assert "search incomplete" in text
    assert "2026.md" not in text  # the match lives past the budget


def test_entry_budget_stops_a_walk_of_unusable_entries_and_says_so(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 3)
    for i in range(10):
        (notes / f"a{i}.png").write_bytes(b"png")
    (notes / "zz.md").write_text("needle\n")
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
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    # The entry budget bounds how much the walk enumerates however the OS
    # orders the directory, and the search reports that it stopped early.
    assert pulled <= provider_fs.MAX_GREP_ENTRIES + 1, pulled
    assert "search incomplete" in text


def test_grep_does_not_search_past_the_entry_cap(tmp_path: Path, monkeypatch) -> None:
    """VR-2eb2c460: the walk never opens a file past the entry budget.

    With MAX_GREP_ENTRIES = 2 and three matching files, the third must not be
    opened or reported, and the search must say it stopped rather than
    claiming every file was searched.
    """
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 2)
    root = tmp_path / "root"
    root.mkdir()
    for name in ("a.md", "b.md", "c.md"):
        (root / name).write_text("needle\n")
    opened: list[str] = []
    real_open = provider_fs._open_file

    def counting_open(file_root, real, **kwargs):
        opened.append(real.name)
        return real_open(file_root, real, **kwargs)

    monkeypatch.setattr(provider_fs, "_open_file", counting_open)
    text, is_error = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not is_error
    # At most the entry budget was searched; the third file is not opened.
    assert len(opened) <= 2, opened
    assert len({n for n in opened if n.endswith(".md")}) <= 2
    assert "search incomplete" in text


def test_grep_reaches_a_declared_root_beneath_a_secret_named_ancestor(
    tmp_path: Path,
) -> None:
    """A scoped search descends a secret-named folder that holds a declared root.

    VR-cfdcd8f8 narrower case: a declared root nested under a secret-named
    ancestor that is not itself declared must still be reached by a scoped
    grep on the outer root, while unrelated secret folders stay skipped.
    """
    workspace = tmp_path / "workspace"
    secret_ancestor = workspace / ".ssh"
    secret_ancestor.mkdir(parents=True)
    declared = secret_ancestor / "config.d"
    declared.mkdir()
    (declared / "conf").write_text("Host nested\\n")
    (workspace / "plain.md").write_text("Host outer\\n")
    provider = FilesystemProvider([workspace, declared])

    hits, err = provider.call("fs_grep", {"query": "Host", "path": "workspace"})
    assert not err
    assert "Host outer" in hits
    assert "Host nested" in hits


def test_grep_does_not_crawl_undeclared_siblings_inside_a_secret_ancestor(
    tmp_path: Path, monkeypatch
) -> None:
    """VR-a32874b3 (round 4): a secret ancestor's excluded siblings are not crawled.

    When a declared root sits beneath an undeclared secret-named folder
    (e.g. workspace/.aws/public), a scoped grep must reach it without
    descending into the folder's unrelated sibling subtrees (workspace/.aws/
    cache), which would otherwise drain the budget and be reported unreadable
    before the declared root is reached.
    """
    workspace = tmp_path / "workspace"
    declared = workspace / ".aws" / "public"
    declared.mkdir(parents=True)
    (declared / "note.md").write_text("Host prod\n")
    cache = workspace / ".aws" / "cache"
    cache.mkdir()
    for i in range(50):
        (cache / f"token-{i:02}.json").write_text("token noise\n")
    unreadable = workspace / ".aws" / "private"
    unreadable.mkdir()
    (unreadable / "x").write_text("secret\n")

    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 20)

    real_scandir = provider_fs.os.scandir

    def scandir_denying_private(path):
        if str(path) == str(unreadable):
            raise PermissionError(13, "Permission denied")
        return real_scandir(path)

    monkeypatch.setattr(provider_fs.os, "scandir", scandir_denying_private)

    provider = FilesystemProvider([workspace, declared])
    hits, err = provider.call("fs_grep", {"query": "Host", "path": "workspace"})
    assert not err
    assert "Host prod" in hits
    # The excluded sibling subtree was not crawled, so it neither drained the
    # budget nor produced an unreadable-excluded notice.
    assert "search incomplete" not in hits
    assert "could not be read" not in hits


def test_list_does_not_stat_entries_past_the_cap(tmp_path: Path, monkeypatch) -> None:
    """VR-88007fd8: entries past MAX_LIST_ENTRIES are not resolved or statted.

    A capped listing must not stat every remaining entry (unbounded work, and
    a later permission error must not abort the listing): with a symlink past
    the cap into an execute-only directory, fs_list still returns the capped
    truncated listing and only resolves the entries it shows.
    """
    import os

    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 2)
    root = tmp_path / "root"
    root.mkdir()
    for i in range(4):
        (root / f"a{i}.md").write_text("x")
    restricted = root / "restricted"
    restricted.mkdir()
    (restricted / "f.txt").write_text("x")
    os.chmod(restricted, stat.S_IXUSR)  # execute-only dir: the test's precondition
    (root / "z_link.txt").symlink_to(restricted / "f.txt")

    lstat_calls: list[str] = []
    real_lstat = provider_fs._lstat_within

    def spy_lstat(file_root, real, **kwargs):
        lstat_calls.append(real.name)
        return real_lstat(file_root, real, **kwargs)

    monkeypatch.setattr(provider_fs, "_lstat_within", spy_lstat)

    try:
        text, is_error = FilesystemProvider([root]).call("fs_list", {})
    finally:
        os.chmod(restricted, stat.S_IRWXU)  # restore for teardown
    assert not is_error
    # The capped listing is returned (truncated) and does not stat past-cap
    # entries, so the symlink into the 0o111 directory neither aborts it nor
    # is resolved; only the entries shown before the cap were statted.
    assert "truncated" in text
    assert "z_link.txt" not in text
    assert "z_link.txt" not in lstat_calls
    # Every statted entry is one that was shown before the cap (the directory
    # and the first ordinary file); nothing past the cap is resolved.
    assert len(lstat_calls) <= 2, lstat_calls


def test_list_past_cap_keeps_a_declared_secret_root_and_skips_a_hidden_symlink(
    tmp_path: Path, monkeypatch
) -> None:
    """VR-88007fd8/VR-fe7c4622: the past-cap probe is not blind to secret names.

    A declared secret-named root past the cap still means the listing is
    truncated (it would be shown), while a symlink past the cap that points
    at a secret target does not by itself fake truncation when it is the only
    leftover. The probe distinguishes a declared root from a hidden symlink.
    """
    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 2)
    root = tmp_path / "root"
    root.mkdir()
    # Directories sort before files, so two ordinary directories fill the cap
    # and the declared secret-named root ``credentials/`` lands past it.
    (root / "a").mkdir()
    (root / "b").mkdir()
    (root / "credentials").mkdir()
    (root / "credentials" / "config").write_text("Host prod\n")
    provider = FilesystemProvider([root, root / "credentials"])
    text, is_error = provider.call("fs_list", {"path": root.name})
    assert not is_error
    assert "a/" in text
    assert "b/" in text
    assert "credentials/" not in text
    assert "truncated" in text

    # A hidden symlink past the cap, with nothing else shown past the cap,
    # must not by itself be treated as a shown entry. Cap 2 with two ordinary
    # entries and one symlink to a secret target: the symlink is not shown
    # and the listing must not report truncation.
    root2 = tmp_path / "root2"
    root2.mkdir()
    (root2 / "a.md").write_text("x")
    (root2 / "b.md").write_text("x")
    secret_dir = root2 / ".ssh"
    secret_dir.mkdir()
    (secret_dir / "id_rsa").write_text("PRIVATE KEY\n")
    (root2 / "z_link.txt").symlink_to(secret_dir / "id_rsa")
    provider2 = FilesystemProvider([root2])
    text2, err2 = provider2.call("fs_list", {})
    assert not err2
    assert "z_link.txt" not in text2
    assert "id_rsa" not in text2
    assert "truncated" not in text2


def test_list_stops_probing_once_truncated_is_established(tmp_path: Path, monkeypatch) -> None:
    """VR-88007fd8 / Greptile P2: past-cap probes stop on truncation and stay bounded."""
    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 2)
    root = tmp_path / "root"
    root.mkdir()
    for i in range(20):
        (root / f"a{i:02}.md").write_text("x")
    for i in range(20):
        (root / f"k{i:02}.pem").write_text("SECRET\n")

    provider = FilesystemProvider([root])
    contained_calls: list[str] = []
    real_contained = provider._contained

    def spy_contained(path: Path):
        contained_calls.append(path.name)
        return real_contained(path)

    monkeypatch.setattr(provider, "_contained", spy_contained)
    text, is_error = provider.call("fs_list", {})
    assert not is_error
    assert "truncated" in text
    # Two shown entries + at most one probe to establish truncation.
    assert len(contained_calls) <= 3, contained_calls

    # Declared .ssh root with 2 ordinary files followed by many excluded .pem
    # files: probes past the cap must stay bounded by MAX_LIST_ENTRIES.
    ssh_root = tmp_path / ".ssh"
    ssh_root.mkdir()
    (ssh_root / "a.md").write_text("x")
    (ssh_root / "b.md").write_text("x")
    for i in range(50):
        (ssh_root / f"k{i:02}.pem").write_text("SECRET\n")
    ssh_provider = FilesystemProvider([ssh_root])
    ssh_calls: list[str] = []
    real_ssh_contained = ssh_provider._contained

    def spy_ssh_contained(path: Path):
        ssh_calls.append(path.name)
        return real_ssh_contained(path)

    monkeypatch.setattr(ssh_provider, "_contained", spy_ssh_contained)
    ssh_text, ssh_err = ssh_provider.call("fs_list", {})
    assert not ssh_err
    assert "truncated" not in ssh_text
    assert len(ssh_calls) <= 2 * provider_fs.MAX_LIST_ENTRIES, ssh_calls

    # Ordinary-named symlinks to excluded secrets past the cap: probes stay
    # bounded. Once the budget is spent the remaining symlinks are
    # unevaluated (a non-secret name could be a showable symlink), so the
    # listing fails closed with a truncation marker instead of claiming a
    # completeness it cannot prove. A single hidden symlink within the
    # budget still does not fake truncation (see the test above).
    link_root = tmp_path / "links"
    link_root.mkdir()
    (link_root / "a.md").write_text("x")
    (link_root / "b.md").write_text("x")
    (link_root / "z_secret.pem").write_text("SECRET\n")
    for i in range(50):
        (link_root / f"z{i:02}.txt").symlink_to(link_root / "z_secret.pem")
    link_provider = FilesystemProvider([link_root])
    link_calls: list[str] = []
    real_link_contained = link_provider._contained

    def spy_link_contained(path: Path):
        link_calls.append(path.name)
        return real_link_contained(path)

    monkeypatch.setattr(link_provider, "_contained", spy_link_contained)
    link_text, link_err = link_provider.call("fs_list", {})
    assert not link_err
    assert "truncated" in link_text
    assert len(link_calls) <= 2 * provider_fs.MAX_LIST_ENTRIES, link_calls


def test_list_truncates_when_probe_budget_is_spent_before_a_showable_entry(
    tmp_path: Path, monkeypatch
) -> None:
    """VR-f3d8b657: exhausting past-cap probes must not silently omit entries.

    Secret files spend the probe budget, then an ordinary file follows: the
    ordinary file is never evaluated, so the listing must say it was
    truncated on its name alone, without probing it. The same holds for a
    secret-named symlink to a declared root after secret-named folders spend
    the budget.
    """
    monkeypatch.setattr(provider_fs, "MAX_LIST_ENTRIES", 2)
    root = tmp_path / "root"
    root.mkdir()
    for name in ("a0.md", "a1.md", "b0.pem", "b1.pem", "z_important.md"):
        (root / name).write_text("x")
    provider = FilesystemProvider([root])
    contained_calls: list[str] = []
    real_contained = provider._contained

    def spy_contained(path: Path):
        contained_calls.append(path.name)
        return real_contained(path)

    monkeypatch.setattr(provider, "_contained", spy_contained)
    text, is_error = provider.call("fs_list", {})
    assert not is_error
    assert "a0.md" in text and "a1.md" in text
    assert "z_important.md" not in text
    assert "truncated" in text
    # Two shown entries plus two probes for the secret files; the ordinary
    # file past the spent budget is decided by name, never probed.
    assert "z_important.md" not in contained_calls
    assert len(contained_calls) <= 2 * provider_fs.MAX_LIST_ENTRIES, contained_calls

    # Directories sort before files: a/ and b/ fill the cap, c0.key/ and
    # c1.key/ spend the probe budget, then a secret-named symlink to a
    # declared root follows and must still mark the listing truncated.
    ws = tmp_path / "ws"
    ws.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    for name in ("a", "b", "c0.key", "c1.key"):
        (ws / name).mkdir()
    (ws / "credentials").symlink_to(shared, target_is_directory=True)
    ws_text, ws_err = FilesystemProvider([ws, shared]).call("fs_list", {"path": "ws"})
    assert not ws_err
    assert "a/" in ws_text and "b/" in ws_text
    assert "credentials/" not in ws_text
    assert "truncated" in ws_text


def test_grep_skips_ordinary_entries_inside_a_secret_ancestor(tmp_path: Path, monkeypatch) -> None:
    """Greptile P2 / VR-a32874b3: secret ancestors do not scandir unrelated siblings.

    A scoped grep of an outer root must reach declared roots nested at
    arbitrary depth beneath secret-named ancestors without calling os.scandir
    on those ancestors or enumerating their unrelated files and folders.
    """
    workspace = tmp_path / "workspace"
    declared = workspace / ".aws" / "sub" / "deep" / "public"
    declared.mkdir(parents=True)
    (declared / "note.md").write_text("Host prod\n")
    # Direct ordinary files, secret files, and subdirectories inside both the
    # secret ancestor and an intermediate directory beneath it.
    for i in range(200):
        (workspace / ".aws" / f"sibling-{i:03}.txt").write_text("noise\n")
        (workspace / ".aws" / f"key-{i:03}.pem").write_text("SECRET\n")
        (workspace / ".aws" / "sub" / f"mid-{i:03}.txt").write_text("noise\n")
    noisy = workspace / ".aws" / "cache"
    noisy.mkdir()
    for i in range(200):
        (noisy / f"file-{i:03}.txt").write_text("noise\n")
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 10)

    scandir_paths: list[Path] = []
    real_scandir = provider_fs.os.scandir

    def spy_scandir(path):
        scandir_paths.append(Path(path))
        return real_scandir(path)

    monkeypatch.setattr(provider_fs.os, "scandir", spy_scandir)

    for roots in ([workspace, declared], [declared, workspace]):
        scandir_paths.clear()
        provider = FilesystemProvider(roots)
        hits, err = provider.call("fs_grep", {"query": "Host", "path": "workspace"})
        assert not err
        assert "Host prod" in hits
        assert "search incomplete" not in hits
        assert "sibling-000" not in hits
        assert "mid-000" not in hits
        assert "file-000" not in hits
        assert (workspace / ".aws") not in scandir_paths
        assert (workspace / ".aws" / "sub") not in scandir_paths
        assert (workspace / ".aws" / "sub" / "deep") not in scandir_paths


def test_grep_secret_ancestor_traversal_is_bounded_by_entry_budget(
    tmp_path: Path, monkeypatch
) -> None:
    """Traversal toward many declared roots under a secret ancestor stays bounded.

    The nested declared roots are deliberately empty: no file inside them
    can spend the entry budget through ``_read_dir``, so only the debit in
    ``_secret_ancestor_children`` can bound this traversal. Removing that
    debit would let every nested root be descended and scanned.
    """
    workspace = tmp_path / "workspace"
    roots = [workspace]
    for i in range(10):
        declared = workspace / ".aws" / f"d{i:02}" / "public"
        declared.mkdir(parents=True)
        roots.append(declared)
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 4)

    scandir_paths: list[Path] = []
    real_scandir = provider_fs.os.scandir

    def spy_scandir(path):
        scandir_paths.append(Path(path))
        return real_scandir(path)

    monkeypatch.setattr(provider_fs.os, "scandir", spy_scandir)

    provider = FilesystemProvider(roots)
    text, err = provider.call("fs_grep", {"query": "needle", "path": "workspace"})
    assert not err
    assert "No matches" in text
    assert "search incomplete" in text
    # Without the budget debit in _secret_ancestor_children, all 10 nested
    # roots would be descended and scanned (11 scandir calls in total), and
    # the search would wrongly report itself complete.
    assert len(scandir_paths) <= provider_fs.MAX_GREP_ENTRIES + 1, scandir_paths
    assert not any(path.name == "public" for path in scandir_paths), scandir_paths


def test_entry_budget_counts_folders_and_stops_before_descending_past_it(
    tmp_path: Path, monkeypatch
) -> None:
    """A tree of empty folders opens no file, so only the entry budget can stop it."""
    root = tmp_path / "tree"
    root.mkdir()
    for i in range(30):
        (root / f"d{i:02}" / "inner").mkdir(parents=True)
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 5)
    visited: list[str] = []
    real_scandir = provider_fs.os.scandir

    def spy_scandir(path):
        visited.append(str(path))
        return real_scandir(path)

    monkeypatch.setattr(provider_fs.os, "scandir", spy_scandir)
    text, is_error = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not is_error
    assert "No matches" in text
    assert "search incomplete" in text
    # The budget is shared across entries, so the root's 30 subfolders exhaust
    # it in one read and the walk stops there: nothing past the budget is
    # descended, and the number of directories read stays bounded by the budget
    # plus one, however large the tree is.
    assert len(visited) <= provider_fs.MAX_GREP_ENTRIES + 1
    assert not any(v.endswith("inner") for v in visited)


def test_a_tree_of_folders_that_fits_the_entry_budget_is_complete(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "tree"
    (root / "a" / "b").mkdir(parents=True)
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 2)
    text, _ = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert text == "No matches for 'needle'."


def test_files_that_fail_to_open_do_not_spend_the_file_budget(notes: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_GREP_FILES", 1)
    for i in range(5):
        (notes / f"a{i}-locked.md").write_text("needle locked\n")
    (notes / "plan.md").unlink()
    (notes / "projects" / "2026.md").unlink()
    (notes / "zz.md").write_text("needle here\n")
    real_open_file = provider_fs._open_file

    def refuse_locked(root: Path, real: Path, **kwargs):
        if "locked" in real.name:
            raise PermissionError(13, "Permission denied")
        return real_open_file(root, real, **kwargs)

    monkeypatch.setattr(provider_fs, "_open_file", refuse_locked)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    # The file allowance of one went to zz.md, not to the five refused opens…
    assert "zz.md:1: needle here" in text
    assert "stopped after" not in text
    # …but the refused files are still part of the folder that went unsearched.
    assert "5 items in the folder could not be read" in text
    assert "locked" not in text


def test_a_clean_miss_is_not_claimed_when_a_file_could_not_be_opened(
    notes: Path, monkeypatch
) -> None:
    (notes / "locked.md").write_text("needle\n")
    real_open_file = provider_fs._open_file

    def refuse_locked(root: Path, real: Path, **kwargs):
        if real.name == "locked.md":
            raise PermissionError(13, "Permission denied")
        return real_open_file(root, real, **kwargs)

    monkeypatch.setattr(provider_fs, "_open_file", refuse_locked)
    text, is_error = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert not is_error
    assert text.startswith("No matches for 'needle' in the part that was searched.")
    assert "1 item in the folder could not be read" in text
    assert "locked" not in text


def test_an_unreadable_folder_is_reported_not_silently_pruned(notes: Path, monkeypatch) -> None:
    """Tests may run as root, where ``chmod 000`` blocks nothing, so refuse the listing."""
    (notes / "private").mkdir()
    (notes / "private" / "a.md").write_text("needle\n")
    real_scandir = provider_fs.os.scandir

    def refuse_private(path):
        if Path(path).name == "private":
            raise PermissionError(13, "Permission denied")
        return real_scandir(path)

    monkeypatch.setattr(provider_fs.os, "scandir", refuse_private)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert text.startswith("No matches for 'needle' in the part that was searched.")
    assert "1 item in the folder could not be read" in text
    assert "private" not in text


class _FakeEntry:
    def __init__(self, name: str) -> None:
        self.name = name

    def is_dir(self) -> bool:
        return False

    def is_symlink(self) -> bool:
        return False


def test_a_huge_folder_is_read_only_as_far_as_the_entry_budget(notes: Path, monkeypatch) -> None:
    """The budget bounds how many names are pulled from the OS, not just visited."""
    monkeypatch.setattr(provider_fs, "MAX_GREP_ENTRIES", 10)
    pulled = 0

    class _HugeListing:
        def __enter__(self):
            return self

        def __exit__(self, *exc) -> None:
            return None

        def __iter__(self):
            nonlocal pulled
            for i in range(1_000_000):
                pulled += 1
                yield _FakeEntry(f"f{i:07}.png")

    monkeypatch.setattr(provider_fs.os, "scandir", lambda _path: _HugeListing())
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert pulled == 11  # the allowance, plus the one that says there was more
    assert "search incomplete" in text


def test_a_symlinked_folder_inside_the_root_is_not_descended(notes: Path) -> None:
    (notes / "loop").symlink_to(notes, target_is_directory=True)
    text, _ = FilesystemProvider([notes]).call("fs_grep", {"query": "phase one"})
    # Exact output (#550 context line included): the match once, its
    # before-context once, and nothing repeated from descending the loop.
    assert text == "notes/plan.md:1: Ship the thing.\nnotes/plan.md:2: Call it phase one."


def test_one_budget_is_shared_across_roots(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(provider_fs, "MAX_GREP_FILES", 2)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "1.md").write_text("x\n")
    (a / "2.md").write_text("x\n")
    (b / "3.md").write_text("needle\n")
    text, _ = FilesystemProvider([a, b]).call("fs_grep", {"query": "needle"})
    assert "3.md" not in text
    assert "search incomplete" in text


# ---------------------------------------------------------------------------
# The open is bound to what was checked (#291)

posix_only = pytest.mark.skipif(
    not provider_fs._HAS_DIRFD,
    reason="descriptor-relative opens need dir_fd and O_NOFOLLOW",
)


@posix_only
def test_a_component_swapped_for_a_symlink_after_the_check_is_not_followed(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    """Replace ``projects`` with a link out of the root *between* the
    containment check and the open: the open must refuse, not follow it."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "2026.md").write_text("secret outside the grant\n")
    provider = FilesystemProvider([notes])
    real_resolve = provider._resolve

    def resolve_then_swap(relative: str) -> Path:
        real = real_resolve(relative)
        (notes / "projects" / "2026.md").unlink()
        (notes / "projects").rmdir()
        (notes / "projects").symlink_to(outside, target_is_directory=True)
        return real

    monkeypatch.setattr(provider, "_resolve", resolve_then_swap)
    text, is_error = provider.call("fs_read", {"path": "projects/2026.md"})
    assert is_error
    assert "secret" not in text
    assert text == "That path isn't inside the folder you shared, or doesn't exist."


@posix_only
def test_a_file_swapped_for_a_symlink_after_the_check_is_not_followed(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("secret outside the grant\n")
    provider = FilesystemProvider([notes])
    real_resolve = provider._resolve

    def resolve_then_swap(relative: str) -> Path:
        real = real_resolve(relative)
        real.unlink()
        real.symlink_to(outside)
        return real

    monkeypatch.setattr(provider, "_resolve", resolve_then_swap)
    text, is_error = provider.call("fs_read", {"path": "plan.md"})
    assert is_error
    assert "secret" not in text


@posix_only
def test_a_file_swapped_for_a_fifo_after_the_check_does_not_block(notes: Path, monkeypatch) -> None:
    provider = FilesystemProvider([notes])
    real_resolve = provider._resolve

    def resolve_then_swap(relative: str) -> Path:
        real = real_resolve(relative)
        real.unlink()
        os.mkfifo(real)
        return real

    monkeypatch.setattr(provider, "_resolve", resolve_then_swap)
    text, is_error = provider.call("fs_read", {"path": "plan.md"})
    assert is_error
    assert "readable file" in text


@posix_only
def test_grep_does_not_read_a_candidate_swapped_for_an_outward_link(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("needle outside the grant\n")
    provider = FilesystemProvider([notes])
    real_contained = provider._contained

    def contained_then_swap(path: Path) -> Path | None:
        real = real_contained(path)
        if real is not None and real.name == "plan.md":
            real.unlink()
            real.symlink_to(outside)
        return real

    monkeypatch.setattr(provider, "_contained", contained_then_swap)
    text, _ = provider.call("fs_grep", {"query": "needle"})
    assert "outside the grant" not in text


@posix_only
def test_list_does_not_report_the_size_of_a_swapped_in_outward_link(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("x" * 4096)
    provider = FilesystemProvider([notes])
    real_contained = provider._contained

    def contained_then_swap(path: Path) -> Path | None:
        real = real_contained(path)
        if real is not None and real.name == "plan.md":
            real.unlink()
            real.symlink_to(outside)
        return real

    monkeypatch.setattr(provider, "_contained", contained_then_swap)
    text, is_error = provider.call("fs_list", {})
    assert not is_error
    assert "4096" not in text
    assert "plan.md" not in text


@posix_only
def test_list_refuses_a_directory_swapped_for_a_link_after_the_check(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.md").write_text("x")
    provider = FilesystemProvider([notes])
    real_resolve = provider._resolve

    def resolve_then_swap(relative: str) -> Path:
        real = real_resolve(relative)
        (real / "2026.md").unlink()
        real.rmdir()
        real.symlink_to(outside, target_is_directory=True)
        return real

    monkeypatch.setattr(provider, "_resolve", resolve_then_swap)
    text, is_error = provider.call("fs_list", {"path": "projects"})
    assert is_error
    assert "leak.md" not in text


def test_symlinks_that_stay_inside_the_root_still_work(notes: Path) -> None:
    (notes / "alias.md").symlink_to(notes / "plan.md")
    (notes / "palias").symlink_to(notes / "projects", target_is_directory=True)
    provider = FilesystemProvider([notes])
    text, is_error = provider.call("fs_read", {"path": "alias.md"})
    assert not is_error
    assert "Ship the thing" in text
    text, is_error = provider.call("fs_read", {"path": "palias/2026.md"})
    assert not is_error
    listing, _ = provider.call("fs_list", {})
    assert "alias.md (" in listing
    assert "palias/" in listing


_HAS_PROC_FD = Path("/proc/self/fd").is_dir()


@pytest.fixture
def path_fallback(monkeypatch) -> None:
    """The Windows shape on Linux: no ``dir_fd``, and the handle located via ``/proc``.

    ``/proc/self/fd/N`` names the object open on ``N`` the way
    ``GetFinalPathNameByHandleW`` does on Windows, so the containment check
    sees what was opened, not what a name points at now.
    """
    if not _HAS_PROC_FD:
        pytest.skip("needs /proc/self/fd to stand in for GetFinalPathNameByHandleW")
    monkeypatch.setattr(provider_fs, "_HAS_DIRFD", False)
    monkeypatch.setattr(
        provider_fs, "_final_path", lambda fd: Path(os.readlink(f"/proc/self/fd/{fd}"))
    )


@pytest.mark.usefixtures("path_fallback")
def test_the_path_fallback_without_dir_fd_still_reads_and_refuses(
    notes: Path, tmp_path: Path
) -> None:
    """The Windows path: no ``dir_fd``, so open by path and check the opened handle."""
    provider = FilesystemProvider([notes])
    text, is_error = provider.call("fs_read", {"path": "plan.md"})
    assert not is_error
    assert "Ship the thing" in text
    listing, _ = provider.call("fs_list", {"path": "projects"})
    assert "2026.md (" in listing
    listing, _ = provider.call("fs_list", {})
    assert "projects/" in listing
    assert "plan.md (" in listing
    grep, _ = provider.call("fs_grep", {"query": "phase one"})
    assert "plan.md:2" in grep
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n")
    (notes / "link.md").symlink_to(outside)
    _, is_error = provider.call("fs_read", {"path": "link.md"})
    assert is_error


@pytest.mark.usefixtures("path_fallback")
def test_the_path_fallback_judges_the_opened_file_not_a_restored_name(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    """Greptile's race on #344: point the name outside for the open, restore it after.

    The old fallback re-resolved the *name* (inside again) and compared it with
    ``samestat``, which a third swap defeats; that third swap is modelled by
    making ``samestat`` agree. The check on the opened handle sees the outside
    file whatever the name says afterwards.
    """
    outside = tmp_path / "outside.md"
    outside.write_text("secret outside the grant\n")
    target = notes / "plan.md"
    provider = FilesystemProvider([notes])
    real_resolve = provider._resolve
    real_open = provider_fs.os.open

    def resolve_then_swap(relative: str) -> Path:
        real = real_resolve(relative)
        real.unlink()
        real.symlink_to(outside)
        return real

    def open_then_restore(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if Path(path) == target and target.is_symlink():
            target.unlink()
            target.write_text("Ship the thing.\n")
        return fd

    monkeypatch.setattr(provider, "_resolve", resolve_then_swap)
    monkeypatch.setattr(provider_fs.os, "open", open_then_restore)
    monkeypatch.setattr(provider_fs.os.path, "samestat", lambda _a, _b: True)
    text, is_error = provider.call("fs_read", {"path": "plan.md"})
    assert is_error
    assert "secret" not in text
    assert text == "That path isn't inside the folder you shared, or doesn't exist."


@pytest.mark.usefixtures("path_fallback")
def test_the_path_fallback_reads_what_it_opened_when_the_name_moves_after(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    """A swap after the open cannot redirect the read: the descriptor is the file checked."""
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n")
    real_fstat = os.fstat

    def fstat_then_swap(fd):
        result = real_fstat(fd)
        target = notes / "plan.md"
        if target.exists() and not target.is_symlink():
            target.unlink()
            target.symlink_to(outside)
        return result

    monkeypatch.setattr(provider_fs.os, "fstat", fstat_then_swap)
    text, _ = FilesystemProvider([notes]).call("fs_read", {"path": "plan.md"})
    assert "secret" not in text
    assert "Ship the thing" in text


@pytest.mark.usefixtures("path_fallback")
def test_the_path_fallback_refuses_a_directory_as_not_a_file(notes: Path) -> None:
    """Windows raises PermissionError opening a directory; the answer must not depend on it."""
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "projects"})
    assert is_error
    assert "readable file" in text


@pytest.mark.usefixtures("path_fallback")
def test_the_path_fallback_does_not_list_a_directory_swapped_for_an_outward_link(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.md").write_text("x")
    provider = FilesystemProvider([notes])
    real_resolve = provider._resolve

    def resolve_then_swap(relative: str) -> Path:
        real = real_resolve(relative)
        (real / "2026.md").unlink()
        real.rmdir()
        real.symlink_to(outside, target_is_directory=True)
        return real

    monkeypatch.setattr(provider, "_resolve", resolve_then_swap)
    text, is_error = provider.call("fs_list", {"path": "projects"})
    assert is_error
    assert "leak.md" not in text


@pytest.mark.usefixtures("path_fallback")
def test_the_path_fallback_does_not_size_an_entry_swapped_for_an_outward_link(
    notes: Path, tmp_path: Path, monkeypatch
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("x" * 4096)
    provider = FilesystemProvider([notes])
    real_contained = provider._contained

    def contained_then_swap(path: Path) -> Path | None:
        real = real_contained(path)
        if real is not None and real.name == "plan.md":
            real.unlink()
            real.symlink_to(outside)
        return real

    monkeypatch.setattr(provider, "_contained", contained_then_swap)
    text, is_error = provider.call("fs_list", {})
    assert not is_error
    assert "4096" not in text
    assert "plan.md" not in text
    assert "projects/" in text


def test_without_dir_fd_or_a_locatable_handle_the_provider_refuses(
    notes: Path, monkeypatch
) -> None:
    """No ``openat`` and no way to ask a handle where it is: refuse, don't check by name."""
    monkeypatch.setattr(provider_fs, "_HAS_DIRFD", False)
    monkeypatch.setattr(provider_fs, "_final_path", lambda _fd: None)
    provider = FilesystemProvider([notes])
    for tool, args in (("fs_read", {"path": "plan.md"}), ("fs_list", {"path": "projects"})):
        text, is_error = provider.call(tool, args)
        assert is_error, tool
        assert "can't confirm" in text
        assert "Ship the thing" not in text


@pytest.mark.skipif(sys.platform == "win32", reason="the stub only exists off Windows")
def test_final_path_is_unknowable_off_windows() -> None:
    assert provider_fs._final_path(0) is None


# ---------------------------------------------------------------------------
# The Windows handle helpers' pure halves


def test_extended_prefixes_are_stripped_to_realpath_spelling() -> None:
    assert _winfs.strip_extended_prefix("\\\\?\\C:\\Users\\x") == "C:\\Users\\x"
    assert _winfs.strip_extended_prefix("\\\\?\\UNC\\srv\\share\\x") == "\\\\srv\\share\\x"
    assert _winfs.strip_extended_prefix("C:\\plain") == "C:\\plain"


def _dir_record(name: str, attributes: int, *, last: bool) -> bytes:
    encoded = name.encode("utf-16-le")
    size = _winfs._FULL_DIR_INFO.size + len(encoded)
    padded = (size + 7) // 8 * 8
    header = _winfs._FULL_DIR_INFO.pack(
        0 if last else padded, 0, 0, 0, 0, 0, 0, 0, attributes, len(encoded), 0
    )
    return (header + encoded).ljust(padded, b"\x00")


def test_directory_records_parse_to_names_and_kinds() -> None:
    buf = (
        _dir_record(".", 0x10, last=False)
        + _dir_record("..", 0x10, last=False)
        + _dir_record("notes", 0x10, last=False)
        + _dir_record("plan.md", 0x20, last=False)
        + _dir_record("caf\u00e9.txt", 0x20, last=True)
    )
    assert _winfs.parse_full_dir_info(buf + b"\x00" * 64) == [
        ("notes", True),
        ("plan.md", False),
        ("caf\u00e9.txt", False),
    ]


def test_a_lone_surrogate_in_a_directory_record_is_kept_not_fatal() -> None:
    """NTFS allows an unpaired UTF-16 surrogate in a name; one must not fail the listing."""
    lone = "bad\ud800.md"
    record = _winfs._FULL_DIR_INFO.pack(0, 0, 0, 0, 0, 0, 0, 0, 0x20, 2 * len(lone), 0)
    encoded = lone.encode("utf-16-le", errors="surrogatepass")
    buf = _dir_record("ok.md", 0x20, last=False) + record + encoded
    assert _winfs.parse_full_dir_info(buf) == [("ok.md", False), (lone, False)]


# ---------------------------------------------------------------------------
# Names that are not valid Unicode (POSIX undecodable bytes, NTFS lone surrogates)


def _assert_deliverable(text: str) -> None:
    """The tool result goes out as UTF-8 JSON (httpx: ensure_ascii=False)."""
    json.dumps({"content": text}, ensure_ascii=False).encode("utf-8")


def _unshowable_name(notes: Path) -> Path | None:
    try:
        target = Path(os.fsdecode(os.fsencode(notes) + b"/bad\xff.md"))
        target.write_text("needle in a badly named file\n")
    except (OSError, UnicodeError):
        return None
    return target


def test_list_leaves_out_and_counts_a_name_that_cannot_be_sent(notes: Path) -> None:
    if _unshowable_name(notes) is None:
        pytest.skip("this filesystem refuses undecodable names")
    text, is_error = FilesystemProvider([notes]).call("fs_list", {})
    assert not is_error
    _assert_deliverable(text)
    assert "plan.md (" in text
    assert "1 entry has a name that can't be shown as text" in text


def test_list_of_only_unshowable_names_says_so(tmp_path: Path) -> None:
    root = tmp_path / "odd"
    root.mkdir()
    if _unshowable_name(root) is None:
        pytest.skip("this filesystem refuses undecodable names")
    text, _ = FilesystemProvider([root]).call("fs_list", {})
    _assert_deliverable(text)
    assert text.startswith("odd has nothing to show.")


def test_grep_counts_a_file_it_cannot_name_as_unread(notes: Path) -> None:
    if _unshowable_name(notes) is None:
        pytest.skip("this filesystem refuses undecodable names")
    text, is_error = FilesystemProvider([notes]).call("fs_grep", {"query": "needle"})
    assert not is_error
    _assert_deliverable(text)
    assert "1 item in the folder could not be read" in text


def test_a_read_through_a_link_to_an_unshowable_name_is_escaped_not_fatal(notes: Path) -> None:
    target = _unshowable_name(notes)
    if target is None:
        pytest.skip("this filesystem refuses undecodable names")
    (notes / "alias.md").symlink_to(target)
    text, is_error = FilesystemProvider([notes]).call("fs_read", {"path": "alias.md"})
    assert not is_error
    _assert_deliverable(text)
    assert "needle in a badly named file" in text
    assert "\\udcff" in text
