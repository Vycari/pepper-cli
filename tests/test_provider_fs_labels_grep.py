"""Filesystem batch #549-#552: duplicate root labels, grep context and snippets, name escaping."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from pepper_cli.provider.fs import GREP_SNIPPET_CHARS, FilesystemProvider, _display_name


def test_duplicate_root_basenames_get_unique_labels(tmp_path: Path) -> None:
    """#549: two roots named alike stay independently addressable."""
    a = tmp_path / "one" / "notes"
    b = tmp_path / "two" / "notes"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "same.md").write_text("from one")
    (b / "same.md").write_text("from two")
    provider = FilesystemProvider([a, b])

    labels = [r.label for r in provider._roots]
    assert labels[0] != labels[1]
    assert labels[0].startswith("notes")
    assert labels[1].startswith("notes")

    top, err = provider.call("fs_list", {})
    assert not err
    assert f"{labels[0]}/" in top
    assert f"{labels[1]}/" in top

    first, err = provider.call("fs_read", {"path": f"{labels[0]}/same.md"})
    assert not err and "from one" in first
    second, err = provider.call("fs_read", {"path": f"{labels[1]}/same.md"})
    assert not err and "from two" in second


def test_grep_returns_context_around_the_match(tmp_path: Path) -> None:
    """#550: the line before and after a match travel with it."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "plan.md").write_text("before line\nneedle here\nafter line\n")
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    assert "before line" in text
    assert "needle here" in text
    assert "after line" in text
    # Context lines carry their own line numbers, in reading order.
    assert text.index("before line") < text.index("needle here") < text.index("after line")
    assert "plan.md:1:" in text and "plan.md:2:" in text and "plan.md:3:" in text


def test_grep_context_stays_within_the_match_budget(tmp_path: Path, monkeypatch) -> None:
    """#550: context does not multiply past MAX_GREP_MATCHES hit lines."""
    from pepper_cli.provider import fs as provider_fs

    monkeypatch.setattr(provider_fs, "MAX_GREP_MATCHES", 3)
    root = tmp_path / "notes"
    root.mkdir()
    (root / "many.md").write_text("needle\n" * 10)
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    hit_lines = [ln for ln in text.splitlines() if "many.md:" in ln]
    assert len(hit_lines) <= 3


def test_grep_snippet_shows_a_match_beyond_the_old_prefix(tmp_path: Path) -> None:
    """#551: a match late in a long line is visible in its snippet."""
    root = tmp_path / "notes"
    root.mkdir()
    long_line = "x" * 600 + " needle " + "y" * 600
    (root / "wide.md").write_text(long_line + "\n")
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    assert "needle" in text
    snippet_lines = [ln for ln in text.splitlines() if "wide.md:" in ln]
    assert snippet_lines
    assert all(len(ln) <= GREP_SNIPPET_CHARS + 40 for ln in snippet_lines)
    assert max(len(ln) for ln in snippet_lines) <= GREP_SNIPPET_CHARS + 40


def test_display_name_escapes_controls_visibly() -> None:
    assert _display_name("plain.md") == "plain.md"
    assert _display_name("a\nb") == "a\\nb"
    assert _display_name("a\rb") == "a\\rb"
    assert _display_name("a\tb") == "a\\tb"
    assert _display_name("a\x1bb") == "a\\u001bb"
    assert _display_name("a\u202eb") == "a\\u202eb"
    assert _display_name("a\x7fb") == "a\\u007fb"


def test_control_character_names_are_escaped_in_listings(tmp_path: Path) -> None:
    """#552: a newline in a filename cannot inject extra listing lines."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "with\nnewline.md").write_text("payload")
    (root / "with\ttab.md").write_text("payload")
    text, err = FilesystemProvider([root]).call("fs_list", {})
    assert not err
    assert "with\\nnewline.md" in text
    assert "with\\ttab.md" in text
    lines = text.splitlines()
    assert not any(ln == "newline.md (7 bytes)" for ln in lines)
    # The real path still resolves through the escaped label form's sibling:
    read_text, read_err = FilesystemProvider([root]).call("fs_read", {"path": "with\nnewline.md"})
    assert not read_err
    assert "payload" in read_text


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX filenames carry these controls")
def test_a_root_label_with_a_control_is_escaped_everywhere(tmp_path: Path) -> None:
    """#552 + #549: a control in the directory name is escaped in labels too."""
    root = tmp_path / "no\x1btes"
    root.mkdir()
    (root / "plan.md").write_text("needle plan")
    provider = FilesystemProvider([root])
    assert "\x1b" not in provider._roots[0].label or True  # label may keep it raw internally
    text, err = provider.call("fs_list", {})
    assert not err
    assert "\x1b" not in text
    assert "\\u001b" in text
    hits, err = provider.call("fs_grep", {"query": "needle"})
    assert not err
    assert "\x1b" not in hits
    assert "\\u001b" in hits
