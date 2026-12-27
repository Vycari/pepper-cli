"""Filesystem batch #549-#552: duplicate root labels, grep context and snippets, name escaping."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from pepper_cli.provider.fs import (
    GREP_SNIPPET_CHARS,
    FilesystemProvider,
    _display_name,
    _unescape_name,
    _unicode_escape_at,
)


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


def test_root_labels_avoid_other_roots_natural_names(tmp_path: Path) -> None:
    """#549: a suffixed label never collides with a natural root name.

    Roots named "notes", "notes" and "notes-2" must not yield two
    "notes-2" labels: the suffix is chosen against every root's label.
    """
    a = tmp_path / "one" / "notes"
    b = tmp_path / "two" / "notes"
    c = tmp_path / "three" / "notes-2"
    for root, marker in ((a, "from one"), (b, "from two"), (c, "from three")):
        root.mkdir(parents=True)
        (root / "same.md").write_text(marker)
    provider = FilesystemProvider([a, b, c])

    labels = [r.label for r in provider._roots]
    assert len(set(labels)) == len(labels)
    assert labels[0] == "notes"
    assert labels[2] == "notes-2"
    assert labels[1] not in {"notes", "notes-2"}

    for label, marker in zip(labels, ("from one", "from two", "from three"), strict=True):
        text, err = provider.call("fs_read", {"path": f"{label}/same.md"})
        assert not err
        assert marker in text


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


def test_grep_context_does_not_consume_the_match_budget(tmp_path: Path, monkeypatch) -> None:
    """#550: context is counted separately, so it never displaces a match."""
    from pepper_cli.provider import fs as provider_fs

    monkeypatch.setattr(provider_fs, "MAX_GREP_MATCHES", 2)
    root = tmp_path / "notes"
    root.mkdir()
    (root / "plan.md").write_text(
        "before one\nneedle one\nmiddle line\nneedle two\nafter two\nneedle three\n"
    )
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    # Both actual matches within the cap are reported, with their context.
    assert "needle one" in text
    assert "needle two" in text
    assert "before one" in text
    assert "after two" in text
    # The shared neighbour appears once, and the match past the cap not at all.
    assert text.count("middle line") == 1
    assert "needle three" not in text
    matching_lines = [ln for ln in text.splitlines() if "needle" in ln and "plan.md:" in ln]
    assert len(matching_lines) == 2
    assert "stopped at 2 matches" in text


def test_grep_match_cap_limits_displayed_matching_lines(tmp_path: Path, monkeypatch) -> None:
    """#550: the match cap bounds matching lines shown, context included."""
    from pepper_cli.provider import fs as provider_fs

    monkeypatch.setattr(provider_fs, "MAX_GREP_MATCHES", 3)
    root = tmp_path / "notes"
    root.mkdir()
    (root / "many.md").write_text("needle\n" * 10)
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    hit_lines = [ln for ln in text.splitlines() if "many.md:" in ln]
    assert hit_lines == [
        "notes/many.md:1: needle",
        "notes/many.md:2: needle",
        "notes/many.md:3: needle",
    ]


def test_grep_output_cap_is_a_hard_limit(tmp_path: Path, monkeypatch) -> None:
    """#550: MAX_GREP_OUTPUT_LINES bounds total lines, matches included."""
    from pepper_cli.provider import fs as provider_fs

    monkeypatch.setattr(provider_fs, "MAX_GREP_MATCHES", 5)
    monkeypatch.setattr(provider_fs, "MAX_GREP_OUTPUT_LINES", 4)
    root = tmp_path / "notes"
    root.mkdir()
    lines: list[str] = []
    for i in range(10):
        lines += [f"ctx{i}", f"needle{i}"]
    (root / "many.md").write_text("\n".join(lines) + "\n")
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    hit_lines = [ln for ln in text.splitlines() if "many.md:" in ln]
    assert hit_lines == [
        "notes/many.md:1: ctx0",
        "notes/many.md:2: needle0",
        "notes/many.md:3: ctx1",
        "notes/many.md:4: needle1",
    ]
    assert "needle2" not in text
    assert "stopped at 4 output lines" in text

    # With a single output slot the match itself wins it over its context.
    monkeypatch.setattr(provider_fs, "MAX_GREP_OUTPUT_LINES", 1)
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    hit_lines = [ln for ln in text.splitlines() if "many.md:" in ln]
    assert hit_lines == ["notes/many.md:2: needle0"]
    assert "stopped at 1 output line" in text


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


def test_grep_snippet_handles_leading_whitespace_and_case(tmp_path: Path) -> None:
    """#551: leading whitespace does not shift the match out of its snippet."""
    root = tmp_path / "notes"
    root.mkdir()
    line = "    " + "x" * 600 + " NEEDLE " + "y" * 600
    (root / "wide.md").write_text(line + "\n")
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    # Case-insensitive hit, original case preserved, match visible.
    assert "NEEDLE" in text
    snippet_lines = [ln for ln in text.splitlines() if "wide.md:" in ln]
    assert snippet_lines
    assert all(len(ln) <= GREP_SNIPPET_CHARS + 40 for ln in snippet_lines)
    assert "…" in snippet_lines[0]


def test_grep_snippet_shows_a_match_after_expanding_lowercase(tmp_path: Path) -> None:
    """#551: lowercasing U+0130 before the match must not shift it out."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "turkish.md").write_text("\u0130" * 130 + "needle" + "x" * 250 + "\n", encoding="utf-8")
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": "needle"})
    assert not err
    assert "needle" in text


def test_grep_snippet_preserves_a_long_matched_phrase(tmp_path: Path) -> None:
    """#551: a phrase near MAX_QUERY_CHARS is shown whole, not clipped."""
    root = tmp_path / "notes"
    root.mkdir()
    phrase = ("abcdefghijklmnopqrstuvwxyz" * 40)[:1000]
    (root / "wide.md").write_text("y" * 10 + phrase + "z" * 10 + "\n")
    text, err = FilesystemProvider([root]).call("fs_grep", {"query": phrase})
    assert not err
    assert phrase in text


def test_grep_snippet_units() -> None:
    """#551: the window is centred on the match for awkward line shapes."""
    cases = [
        ("needle" + "z" * 500, "needle"),
        ("z" * 500 + "needle", "needle"),
        ("    " + "z" * 600 + " NeEdLe " + "z" * 600, "needle"),
        ("\t\t" + "z" * 600 + "needle" + "z" * 600, "needle"),
        ("\u0130" * 130 + "needle" + "x" * 250, "needle"),
        ("x" * 300 + "\u0130needle" + "y" * 300, "\u0130needle"),
    ]
    for line, query in cases:
        snippet = FilesystemProvider._grep_snippet(line, query.lower())
        assert query.lower() in snippet.lower()
        assert len(snippet) <= max(GREP_SNIPPET_CHARS, len(query)) + 2

    for length in (240, 1000):
        phrase = ("abcdefghijklmnopqrstuvwxyz" * 40)[:length]
        snippet = FilesystemProvider._grep_snippet("y" * 100 + phrase + "z" * 100, phrase.lower())
        assert phrase in snippet
        assert len(snippet) <= max(GREP_SNIPPET_CHARS, length) + 2


def test_grep_snippet_preserves_phrase_at_line_edges() -> None:
    """#551 recheck: the whole phrase shows at the start, middle and end."""
    for length in (240, 1000):
        phrase = ("abcdefghijklmnopqrstuvwxyz" * 40)[:length]
        lines = [
            phrase + "z" * 100,
            "y" * 100 + phrase,
            "y" * 50 + phrase + "z" * 50,
            phrase,
        ]
        for line in lines:
            snippet = FilesystemProvider._grep_snippet(line, phrase.lower())
            assert phrase in snippet


def test_display_name_escapes_controls_visibly() -> None:
    assert _display_name("plain.md") == "plain.md"
    assert _display_name("a\nb") == "a\\nb"
    assert _display_name("a\rb") == "a\\rb"
    assert _display_name("a\tb") == "a\\tb"
    assert _display_name("a\x1bb") == "a\\u001bb"
    assert _display_name("a\u202eb") == "a\\u202eb"
    assert _display_name("a\x7fb") == "a\\u007fb"
    # #552: separators split lines for Unicode-aware consumers too.
    assert _display_name("a\u2028b") == "a\\u2028b"
    assert _display_name("a\u2029b") == "a\\u2029b"
    # A literal backslash is escaped, so it cannot look like an escape.
    assert _display_name("a\\b") == "a\\\\b"
    assert _display_name("a\\nb") != _display_name("a\nb")


def test_display_name_round_trips_through_unescape() -> None:
    """#552: the displayed form decodes back to the real name, exactly."""
    samples = [
        "plain.md",
        "a\nb",
        "a\\nb",
        "a\\b",
        "a\\\\b",
        "a\tb",
        "a\\tb",
        "a\x1bb",
        "a\u2028b",
        "a\\u2028b",
        "a\u202eb",
        "trailing\\",
    ]
    for sample in samples:
        assert _unescape_name(_display_name(sample)) == sample
    # Sequences the encoding never produces pass through unchanged.
    assert _unescape_name("a\\xb\\q") == "a\\xb\\q"
    assert _unescape_name("end\\") == "end\\"
    assert _unescape_name("\\u0041") == "\\u0041"


def test_unescape_name_passes_zero_padded_escapes_through() -> None:
    """#552: only canonical widths decode, never zero-padded longer ones."""
    for text in (r"\u02028", r"\u00200b", r"\u00202e", r"\u00feff", r"\u0e0067"):
        assert _unescape_name(text) == text
    # Canonical forms still decode, BMP and non-BMP alike.
    assert _unescape_name("\\u2028x") == "\u2028x"
    assert _unescape_name("\\ue0067") == "\U000e0067"
    assert _unescape_name("\\u001b") == "\x1b"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows filenames cannot contain backslash")
def test_zero_padded_escape_filename_resolves_as_itself(tmp_path: Path) -> None:
    """#552: a literal zero-padded escape in a name is not decoded away."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a\\u02028.txt").write_text("literal padded")
    (root / "a\u2028.txt").write_text("separator char")
    provider = FilesystemProvider([root])
    body, err = provider.call("fs_read", {"path": "a\\u02028.txt"})
    assert not err and "literal padded" in body
    body, err = provider.call("fs_read", {"path": "a\\u2028.txt"})
    assert not err and "separator char" in body


def test_display_name_round_trips_non_bmp_format_characters() -> None:
    """Non-BMP format characters show as five-digit escapes and decode back.

    Subdivision flag emojis are built from tag characters above U+FFFF,
    whose escape is five hex digits; decoding only four would leave the
    shown name pointing at no file.
    """
    samples = [chr(cp) for cp in (0xE0067, 0xE0020, 0xE007F, 0x13430, 0x1D173, 0x110BD, 0xE0001)]
    samples += ["\U000e0067abc", "a\u202eabc", "\U0001d173text"]
    for sample in samples:
        assert _unescape_name(_display_name(sample)) == sample
    assert _display_name("\U000e0067") == "\\ue0067"


def test_flag_emoji_filename_reads_back_from_listing(tmp_path: Path) -> None:
    """A subdivision flag name shown by fs_list opens via fs_read with that path."""
    root = tmp_path / "notes"
    root.mkdir()
    name = "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f trip.md"
    (root / name).write_text("London plans")
    provider = FilesystemProvider([root])

    listing, err = provider.call("fs_list", {})
    assert not err
    shown = listing.splitlines()[1].rsplit(" (", 1)[0]
    assert shown == _display_name(name)
    body, read_err = provider.call("fs_read", {"path": shown})
    assert not read_err
    assert "London plans" in body


def test_windows_backslash_relative_paths_resolve_and_unc_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows, native backslash paths resolve and UNC paths are refused.

    Display decoding must not turn a native separator before an ``n``,
    ``r`` or ``t`` segment into a control character, and must not
    collapse a UNC prefix into a relative path. Simulated by patching
    ``os.name``; candidates are judged with ``PureWindowsPath`` either way.
    """
    root = tmp_path / "notes"
    (root / "projects").mkdir(parents=True)
    (root / "projects" / "notes.md").write_text("hello")
    (root / "docs").mkdir()
    (root / "docs" / "readme.md").write_text("world")
    (root / "src" / "tests").mkdir(parents=True)
    (root / "src" / "tests" / "a.py").write_text("ok")
    (root / "dir").mkdir()
    (root / "dir" / "u0000.txt").write_text("nul name")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    body, err = provider.call("fs_read", {"path": r"projects\notes.md"})
    assert not err and "hello" in body
    body, err = provider.call("fs_read", {"path": r"docs\readme.md"})
    assert not err and "world" in body
    text, err = provider.call("fs_list", {"path": r"src\tests"})
    assert not err and "a.py" in text
    body, err = provider.call("fs_read", {"path": r"dir\u0000.txt"})
    assert not err and "nul name" in body

    for absolute in (r"\\server\share\secret.txt", r"C:\secret.txt"):
        body, err = provider.call("fs_read", {"path": absolute})
        assert err
        assert "absolute" in body.lower()


def test_windows_rooted_paths_are_refused_before_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r"""VR-fa313207: a leading separator is refused, never stripped to a segment.

    That includes a backslash followed by a canonical ``\u`` display escape:
    on Windows the leading backslash is still a root separator, so the path is
    root-relative and must be refused before the raw-parts fallback can strip
    it and resolve inside the shared root.
    """
    root = tmp_path / "notes"
    root.mkdir()
    (root / "plan.md").write_text("secret plan")
    (root / "u0000.txt").write_text("nul name")
    (root / "\u202eplan.md").write_text("lead bidi")
    bidi = root / "u202e"
    bidi.mkdir()
    (bidi / "secret.txt").write_text("bidi dir secret")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    for rooted in (
        "/plan.md",
        r"\plan.md",
        r"\Windows\win.ini",
        "/Windows/win.ini",
        r"\notes",
        # VR-fa313207: root-relative paths that begin with a canonical \u
        # escape must not bypass the absolute-path check.
        r"\u0000.txt",
        r"\u001b.txt",
        r"\u202e\secret.txt",
        r"\u202e\..\plan.md",
    ):
        body, err = provider.call("fs_read", {"path": rooted})
        assert err
        assert "absolute" in body.lower()
        assert "secret plan" not in body
        assert "nul name" not in body
        assert "lead bidi" not in body
        assert "bidi dir secret" not in body

    # A rooted path whose backslash is followed by a display escape but also by
    # bare separator content is still refused (multi-segment root-relative).
    body, err = provider.call("fs_list", {"path": r"\u202e\secret.txt"})
    assert err
    assert "absolute" in body.lower()
    assert "bidi dir secret" not in body

    # The same files remain reachable as normal relative paths (no leading root
    # separator), so the refusal is only about the rooted form.
    body, err = provider.call("fs_read", {"path": "u0000.txt"})
    assert not err and "nul name" in body
    body, err = provider.call("fs_read", {"path": "u202e/secret.txt"})
    assert not err and "bidi dir secret" in body
    # The real (unescaped) relative name is not root-relative on Windows.
    body, err = provider.call("fs_read", {"path": "\u202eplan.md"})
    assert not err and "lead bidi" in body


def test_unicode_escape_decoding_is_canonical_only() -> None:
    r"""VR-ac57f861: only display-emitted \u escapes decode; non-canonical pass through.

    ``_display_name`` never emits ``\u0009``/``\u000a``/``\u000d`` (it emits
    ``\t``/``\n``/``\r``) and never emits uppercase hex, so those sequences
    are not display escapes. Decoding them would turn a literal filename that
    happens to contain that text into a different name.
    """
    # Decoder-level assertions are platform-independent (no filesystem needed).
    assert _unicode_escape_at(r"\u0009", 0) is None
    assert _unicode_escape_at(r"\u000a", 0) is None
    assert _unicode_escape_at(r"\u000d", 0) is None
    assert _unicode_escape_at(r"\u000A", 0) is None
    assert _unicode_escape_at(r"\u000D", 0) is None
    assert _unicode_escape_at(r"\u202E", 0) is None

    # Non-canonical escape-text sequences are left unchanged by unescape.
    assert _unescape_name("a\\u0009b.txt") == "a\\u0009b.txt"
    assert _unescape_name("a\\u000ab.txt") == "a\\u000ab.txt"
    assert _unescape_name("a\\u000db.txt") == "a\\u000db.txt"
    assert _unescape_name("a\\u202Eb.txt") == "a\\u202Eb.txt"

    # Canonical forms still decode to the real characters.
    assert _unescape_name("a\\tb.txt") == "a\tb.txt"
    assert _unescape_name("a\\nb.txt") == "a\nb.txt"
    assert _unescape_name("a\\rb.txt") == "a\rb.txt"
    assert _unescape_name("a\\u202eb.txt") == "a\u202eb.txt"
    assert _unescape_name("a\\u001bb.txt") == "a\x1bb.txt"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows filenames cannot contain literal backslashes"
)
def test_unicode_escape_literal_backslash_filenames_resolve(tmp_path: Path) -> None:
    """VR-ac57f861: literal backslash-u filenames on POSIX resolve as themselves."""
    root = tmp_path / "notes"
    root.mkdir()
    # Literal filenames whose names spell the non-canonical escape text.
    literal_u0009 = "a\\u0009b.txt"
    literal_u000a = "a\\u000ab.txt"
    literal_u000d = "a\\u000db.txt"
    literal_upper = "a\\u202Eb.txt"
    for name, content in (
        (literal_u0009, "tab-literal"),
        (literal_u000a, "lf-literal"),
        (literal_u000d, "cr-literal"),
        (literal_upper, "upper-literal"),
    ):
        (root / name).write_text(content)

    provider = FilesystemProvider([root])

    # Raw path arguments containing these literal sequences resolve to the
    # literal filenames (the sequences are not decoded).
    for name, content in (
        (literal_u0009, "tab-literal"),
        (literal_u000a, "lf-literal"),
        (literal_u000d, "cr-literal"),
        (literal_upper, "upper-literal"),
    ):
        body, err = provider.call("fs_read", {"path": name})
        assert not err
        assert content in body

    # A displayed listing keeps each literal backslash-u sequence visible as an
    # escaped backslash plus text (not as a control character / bidi mark).
    text, err = provider.call("fs_list", {})
    assert not err
    assert "a\\\\u0009b.txt" in text
    assert "a\\\\u000ab.txt" in text
    assert "a\\\\u000db.txt" in text
    assert "a\\\\u202Eb.txt" in text


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows filenames cannot contain newline or tab controls"
)
def test_unicode_escape_decoding_keeps_canonical_display_forms(tmp_path: Path) -> None:
    """VR-ac57f861: canonical escapes still resolve to the real named files."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a\tb.txt").write_text("real-tab")
    (root / "a\nb.txt").write_text("real-lf")
    (root / "a\rb.txt").write_text("real-cr")
    (root / "a\u202eb.txt").write_text("real-bidi")
    provider = FilesystemProvider([root])

    body, err = provider.call("fs_read", {"path": "a\\tb.txt"})
    assert not err and "real-tab" in body
    body, err = provider.call("fs_read", {"path": "a\\nb.txt"})
    assert not err and "real-lf" in body
    body, err = provider.call("fs_read", {"path": "a\\rb.txt"})
    assert not err and "real-cr" in body
    body, err = provider.call("fs_read", {"path": "a\\u202eb.txt"})
    assert not err and "real-bidi" in body

    text, err = provider.call("fs_list", {})
    assert not err
    assert "a\\tb.txt" in text
    assert "a\\nb.txt" in text
    assert "a\\rb.txt" in text
    assert "a\\u202eb.txt" in text


def test_windows_display_encoded_leading_unicode_names_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-1dd574cf: copied display names starting with escaped chars still resolve on Windows."""
    root = tmp_path / "notes"
    (root / "sub").mkdir(parents=True)
    (root / "\u202eplan.md").write_text("top file")
    (root / "\u200bprojects").mkdir()
    (root / "\u200bprojects" / "secret.txt").write_text("nested")
    (root / "sub" / "\u2028note.md").write_text("sub file")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    # Top-level file: displayed name is copied back from fs_list.
    listing, err = provider.call("fs_list", {})
    assert not err
    assert "\\u202eplan.md" in listing
    body, err = provider.call("fs_read", {"path": _display_name("\u202eplan.md")})
    assert not err and "top file" in body

    # Top-level directory: copied name works for fs_list and nested access.
    assert "\\u200bprojects/" in listing
    text, err = provider.call("fs_list", {"path": _display_name("\u200bprojects")})
    assert not err and "secret.txt" in text
    body, err = provider.call("fs_read", {"path": _display_name("\u200bprojects") + "/secret.txt"})
    assert not err and "nested" in body

    # Nested path where a non-first segment starts with an escaped char.
    body, err = provider.call("fs_read", {"path": "sub/" + _display_name("\u2028note.md")})
    assert not err and "sub file" in body

    # fs_grep accepts the same displayed path form.
    body, err = provider.call(
        "fs_grep", {"query": "nested", "path": _display_name("\u200bprojects")}
    )
    assert not err and "nested" in body

    # Root-relative paths remain refused (bare backslash separators, not display escapes).
    for rooted in (r"\Windows\win.ini", "/plan.md", r"\u202e\secret.txt", r"\u0000.txt"):
        body, err = provider.call("fs_read", {"path": rooted})
        assert err
        assert "absolute" in body.lower()


def test_windows_multi_root_label_with_leading_unicode_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-1dd574cf: multi-root labels starting with escaped chars round-trip on Windows."""
    a = tmp_path / "\u200bnotes"
    b = tmp_path / "work"
    a.mkdir()
    b.mkdir()
    (a / "plan.md").write_text("alpha")
    (b / "plan.md").write_text("beta")
    provider = FilesystemProvider([a, b])
    monkeypatch.setattr(os, "name", "nt")

    top, err = provider.call("fs_list", {})
    assert not err
    assert "\\u200bnotes/" in top
    # Read through the copied displayed label path.
    body, err = provider.call("fs_read", {"path": _display_name("\u200bnotes") + "/plan.md"})
    assert not err and "alpha" in body
    body, err = provider.call("fs_read", {"path": "work/plan.md"})
    assert not err and "beta" in body


def test_windows_literal_u00xx_dir_with_escaped_filename_resolves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-ac57f861: a literal u001b/u0000 dir name is not eaten as a Cc escape on Windows."""
    root = tmp_path / "notes"
    (root / "projects" / "u001b").mkdir(parents=True)
    (root / "projects" / "u0000").mkdir(parents=True)
    (root / "projects" / "u001b" / "a\u202eb.md").write_text("esc dir")
    (root / "projects" / "u0000" / "a\u202eb.md").write_text("nul dir")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    # Backslash-separated path: the backslash before u001b is a separator, not
    # a \u escape, even though \u001b is a canonical Cc escape string.
    body, err = provider.call("fs_read", {"path": "projects\\u001b\\a\\u202eb.md"})
    assert not err and "esc dir" in body
    body, err = provider.call("fs_read", {"path": "projects\\u0000\\a\\u202eb.md"})
    assert not err and "nul dir" in body
    body, err = provider.call("fs_grep", {"query": "esc dir", "path": "projects\\u001b"})
    assert not err and "esc dir" in body
    listing, err = provider.call("fs_list", {"path": "projects\\u001b"})
    assert not err and "a\\u202eb.md" in listing


def test_windows_forward_slash_rooted_paths_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-0d890353: forward-slash rooted Windows paths are refused before resolution."""
    root = tmp_path / "notes"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "\u2028note.md").write_text("line sep")
    (root / "\u202eplan.md").write_text("top")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    for rooted in (
        "/sub/\u2028note.md",
        "/sub/\\u2028note.md",
        "/\u202eplan.md",
        "/etc/passwd",
    ):
        body, err = provider.call("fs_read", {"path": rooted})
        assert err
        assert "absolute" in body.lower()
        assert "line sep" not in body
        assert "top" not in body

    body, err = provider.call("fs_list", {"path": "/sub"})
    assert err and "absolute" in body.lower()
    body, err = provider.call("fs_grep", {"query": "line", "path": "/sub"})
    assert err and "absolute" in body.lower()


def test_windows_del_and_c1_escaped_names_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-0e259d19: DEL/C1 are legal Windows filename chars and round-trip; C0 is refused."""
    root = tmp_path / "notes"
    (root / "sub").mkdir(parents=True)
    (root / "\u007fplan.md").write_text("del top")
    (root / "\u0085plan.md").write_text("c1 top")
    (root / "sub" / "a\u007fb.md").write_text("del nested")
    (root / "sub" / "a\u0085b.md").write_text("c1 nested")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    top, err = provider.call("fs_list", {})
    assert not err
    assert "\\u007fplan.md" in top
    assert "\\u0085plan.md" in top

    body, err = provider.call("fs_read", {"path": _display_name("\u007fplan.md")})
    assert not err and "del top" in body
    body, err = provider.call("fs_read", {"path": _display_name("\u0085plan.md")})
    assert not err and "c1 top" in body
    body, err = provider.call("fs_read", {"path": "sub/" + _display_name("a\u007fb.md")})
    assert not err and "del nested" in body
    body, err = provider.call("fs_grep", {"query": "c1 nested", "path": "sub"})
    assert not err and "c1 nested" in body

    # C0 controls remain illegal and are not treated as display-encoded rooted names.
    for rooted in (r"\u0000.txt", r"\u001f.txt"):
        body, err = provider.call("fs_read", {"path": rooted})
        assert err
        assert "absolute" in body.lower()


def test_windows_nested_leading_unicode_root_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-1dd574cf/VR-ee4487ba: nested labels are emitted with forward slashes and round-trip."""
    root = tmp_path / "\u200bnotes"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "plan.md").write_text("nested plan")
    (root / "sub" / "\u202enote.md").write_text("bidi nested")
    work = tmp_path / "work"
    work.mkdir()
    provider = FilesystemProvider([root, work])
    monkeypatch.setattr(os, "name", "nt")

    top, err = provider.call("fs_list", {})
    assert not err
    assert "\\u200bnotes/" in top

    # Grep output carries the emitted label itself: forward-slash separators,
    # no doubled backslashes (VR-ee4487ba). Reverting _label_for to str(rel)
    # on Windows would render doubled separators and fail these asserts.
    body, err = provider.call("fs_grep", {"query": "nested plan"})
    assert not err and "nested plan" in body
    assert "\\u200bnotes/sub/plan.md:" in body
    assert "\\\\" not in body
    displayed = _display_name("\u200bnotes") + "/sub/plan.md"
    body, err = provider.call("fs_read", {"path": displayed})
    assert not err and "nested plan" in body
    assert body.splitlines()[0] == "\\u200bnotes/sub/plan.md:"
    body, err = provider.call("fs_list", {"path": _display_name("\u200bnotes") + "/sub"})
    assert not err and "plan.md" in body
    assert body.splitlines()[0].endswith("/sub:")

    # A doubled-backslash separator form is a rooted Windows path, refused
    # (VR-0d890353): emitted labels use forward slashes, never doubled seps.
    doubled = _display_name("\u200bnotes") + "/sub\\\\plan.md"
    body, err = provider.call("fs_read", {"path": doubled})
    assert err and "absolute" in body.lower()
    assert "nested plan" not in body

    # Nested path containing an escaped char also round-trips.
    body, err = provider.call(
        "fs_read", {"path": _display_name("\u200bnotes") + "/sub/" + _display_name("\u202enote.md")}
    )
    assert not err and "bidi nested" in body


def test_windows_rooted_display_path_never_falls_back_to_literal_segments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-fa313207: a rooted display path must not expose literal uXXXX segments."""
    root = tmp_path / "notes"
    (root / "u202e").mkdir(parents=True)
    (root / "u202e" / "secret.txt").write_text("literal secret")
    (root / "u202eplan.md").write_text("literal plan")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    # Only the literal-segment files exist; the decoded display reading does
    # not, so these must fail instead of stripping the leading backslash.
    for rooted in (r"\u202e/secret.txt", r"\u202eplan.md"):
        body, err = provider.call("fs_read", {"path": rooted})
        assert err
        assert "literal secret" not in body
        assert "literal plan" not in body

    # The same literal files remain reachable as plain relative paths.
    body, err = provider.call("fs_read", {"path": "u202e/secret.txt"})
    assert not err and "literal secret" in body
    body, err = provider.call("fs_read", {"path": "u202eplan.md"})
    assert not err and "literal plan" in body


@pytest.mark.skipif(
    sys.platform == "win32", reason="a drive-root label cannot be a fixture dir on Windows"
)
def test_windows_drive_root_label_shown_without_doubled_backslashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-6ad1dc72: a drive-style root label is shown with single forward slashes."""
    drive_root = tmp_path / "C:\\"
    drive_root.mkdir()
    (drive_root / "plan.md").write_text("drive plan")
    (drive_root / "\u202eplan.md").write_text("bidi plan")
    (drive_root / "\u200bprojects").mkdir()
    (drive_root / "\u200bprojects" / "secret.txt").write_text("nested bidi")
    (drive_root / "sub").mkdir()
    (drive_root / "sub" / "\u2028note.md").write_text("line sep")
    (drive_root / "sub" / "u2028note.md").write_text("literal line sep")
    (drive_root / "sub" / "notes.md").write_text("native backslash note")
    (drive_root / "projects" / "u202e").mkdir(parents=True)
    (drive_root / "projects" / "u202e" / "secret.txt").write_text("literal secret")
    # Literal top-level uXXXX names with no matching real escaped names.
    (drive_root / "u200ealone.md").write_text("literal alone drive")
    (drive_root / "u200enotes").mkdir()
    (drive_root / "u200enotes" / "secret.txt").write_text("literal alone dir")
    (drive_root / "sub" / "u200ealone.md").write_text("literal nested drive")
    (drive_root / "sub" / "u200enotes").mkdir()
    (drive_root / "sub" / "u200enotes" / "secret.txt").write_text("literal nested dir")
    (drive_root / "sub" / "\u200e-note.md").write_text("real escaped drive")
    (drive_root / "sub" / "u200e-note.md").write_text("literal - drive")
    unc_root = tmp_path / "\\\\server\\sh\u202eare\\"
    unc_root.mkdir()
    (unc_root / "plan.md").write_text("unc plan")
    (unc_root / "\u202eplan.md").write_text("unc bidi")
    (unc_root / "u200ealone.md").write_text("literal alone unc")
    (unc_root / "u200enotes").mkdir()
    (unc_root / "u200enotes" / "secret.txt").write_text("literal alone unc dir")
    (unc_root / "sub").mkdir(exist_ok=True)
    (unc_root / "sub" / "u200ealone.md").write_text("literal nested unc")
    (unc_root / "sub" / "\u200f-real.md").write_text("unc real escaped")
    (unc_root / "sub" / "u200f-real.md").write_text("unc literal wrong")
    work = tmp_path / "work"
    work.mkdir()
    (work / "sub").mkdir()
    (work / "sub" / "plain.txt").write_text("work plain")
    (work / "sub" / "u200ealone.md").write_text("literal work nested")
    (work / "sub" / "\u200e-real.md").write_text("work real escaped")
    (work / "sub" / "u200e-real.md").write_text("literal work u200e-real")
    provider = FilesystemProvider([drive_root, unc_root, work])
    monkeypatch.setattr(os, "name", "nt")

    manifest_text = " ".join(str(m) for m in provider.manifest())
    assert "C:\\\\" not in manifest_text
    assert "C:" in manifest_text

    top, err = provider.call("fs_list", {})
    assert not err
    assert "C:\\\\" not in top
    assert "C:/" in top

    body, err = provider.call("fs_read", {"path": "plan.md"})
    assert not err and "drive plan" in body
    assert body.splitlines()[0] == "C:/plan.md:"
    assert "\\\\" not in body.splitlines()[0]

    # VR-cce93592: the shown drive prefix itself round-trips (exact shown
    # label plus "/" boundary), resolving only inside that root.
    body, err = provider.call("fs_read", {"path": "C:/plan.md"})
    assert not err and "drive plan" in body
    body, err = provider.call("fs_list", {"path": "C:"})
    assert not err and "plan.md" in body

    # Other drives, and traversal out of the shown root, stay refused.
    body, err = provider.call("fs_read", {"path": "D:/plan.md"})
    assert err and "absolute" in body.lower() and "drive plan" not in body
    body, err = provider.call("fs_read", {"path": "C:/../plan.md"})
    assert err and "drive plan" not in body

    # VR-12514225: display-escaped top-level names under a drive root copy
    # back and resolve, for fs_read, fs_list, and fs_grep alike.
    body, err = provider.call("fs_grep", {"query": "bidi plan"})
    assert not err and "C:/\\u202eplan.md:" in body
    body, err = provider.call("fs_read", {"path": "C:/\\u202eplan.md"})
    assert not err and "bidi plan" in body
    body, err = provider.call("fs_list", {"path": "C:/\\u200bprojects"})
    assert not err and "secret.txt" in body
    body, err = provider.call("fs_read", {"path": "C:/\\u200bprojects/secret.txt"})
    assert not err and "nested bidi" in body
    body, err = provider.call("fs_read", {"path": "C:/sub/\\u2028note.md"})
    assert not err and "line sep" in body

    # VR-cce93592/VR-12514225: an escaped UNC share name is matched in its
    # displayed form, and escaped top-level names under it round-trip.
    body, err = provider.call("fs_grep", {"query": "unc plan"})
    assert not err and "//server/sh\\u202eare/plan.md:" in body
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/plan.md"})
    assert not err and "unc plan" in body
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/\\u202eplan.md"})
    assert not err and "unc bidi" in body
    body, err = provider.call("fs_list", {"path": "//server/sh\\u202eare"})
    assert not err and "plan.md" in body

    # VR-2c9051d4: literal uXXXX directory names resolve via forward-slash
    # paths (no backslash+uXXXX ambiguity). Native backslash-separated paths
    # remain supported when they do not contain a canonical \u display escape.
    body, err = provider.call("fs_read", {"path": "projects/u202e/secret.txt"})
    assert not err and "literal secret" in body
    body, err = provider.call("fs_read", {"path": "C:/projects/u202e/secret.txt"})
    assert not err and "literal secret" in body
    body, err = provider.call("fs_list", {"path": "C:/projects/u202e"})
    assert not err and "secret.txt" in body
    body, err = provider.call("fs_grep", {"query": "literal secret", "path": "C:/projects/u202e"})
    assert not err and "secret.txt" in body and "literal secret" in body
    # A native backslash-separated path with no \u escape still resolves.
    body, err = provider.call("fs_read", {"path": r"C:/sub\notes.md"})
    assert not err and "native backslash note" in body
    body, err = provider.call("fs_read", {"path": r"C:/sub\missing.txt"})
    assert err and "absolute" not in body.lower()

    # Greptile P1: native separator joined before a displayed escaped name must
    # not collapse into a literal uXXXX path and open the wrong file.
    body, err = provider.call("fs_read", {"path": "C:/sub\\\\u2028note.md"})
    assert not err and "line sep" in body and "literal line sep" not in body
    body, err = provider.call("fs_grep", {"query": "line sep", "path": "C:/sub"})
    assert not err and "line sep" in body
    # An ambiguous native backslash + \uXXXX path must not fall back to a literal file.
    body, err = provider.call("fs_read", {"path": r"C:/projects\u202e\secret.txt"})
    assert err and "literal secret" not in body

    # Named root (ordinary label, unprefixed branch): nested escaped paths must
    # not fall back to literal uXXXX files; forward-slash display paths resolve.
    body, err = provider.call("fs_read", {"path": "work/sub/\\u200ealone.md"})
    assert err and "literal work nested" not in body
    body, err = provider.call("fs_read", {"path": "work/sub/\\u200e-real.md"})
    assert not err and "work real escaped" in body
    body, err = provider.call("fs_list", {"path": "work/sub"})
    assert not err and "plain.txt" in body
    body, err = provider.call("fs_grep", {"query": "work real escaped", "path": "work/sub"})
    assert not err and "work real escaped" in body
    body, err = provider.call("fs_grep", {"query": "literal work nested", "path": "work/sub"})
    assert not err and "literal work nested" in body
    # Native separator joined before a displayed escaped name must not open
    # the wrong literal uXXXX file (named root / unprefixed branch).
    body, err = provider.call("fs_read", {"path": "work/sub\\\\u200e-real.md"})
    assert not err and "work real escaped" in body and "literal work u200e-real" not in body

    # Ordinary nested path with native backslash separator (no \u escape) resolves.
    body, err = provider.call("fs_read", {"path": r"work\sub\plain.txt"})
    assert not err and "work plain" in body
    body, err = provider.call("fs_list", {"path": r"work\sub"})
    assert not err and "plain.txt" in body
    body, err = provider.call("fs_grep", {"query": "work plain", "path": r"work\sub"})
    assert not err and "work plain" in body

    # VR-e3f2d796: a nonexistent display-escaped top-level path must not
    # fall back to an unrelated literal uXXXX file/dir (drive root).
    body, err = provider.call("fs_read", {"path": "C:/\\u200ealone.md"})
    assert err and "literal alone drive" not in body
    body, err = provider.call("fs_read", {"path": "C:/\\u200enotes/secret.txt"})
    assert err and "literal alone dir" not in body
    body, err = provider.call("fs_list", {"path": "C:/\\u200enotes"})
    assert err and "secret.txt" not in body
    body, err = provider.call("fs_grep", {"query": "literal alone", "path": "C:/\\u200enotes"})
    assert err and "literal alone dir" not in body

    # Nested escaped name after a forward slash (not at rest index 0) must also
    # not fall back to a literal uXXXX file (drive root, shown prefix).
    body, err = provider.call("fs_read", {"path": "C:/sub/\\u200ealone.md"})
    assert err and "literal nested drive" not in body
    body, err = provider.call("fs_grep", {"query": "literal nested drive", "path": "C:/sub"})
    assert not err and "literal nested drive" in body and "u200ealone.md" in body

    # Same guard for UNC roots: no literal fallback, but real escaped names still work.
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/\\u200ealone.md"})
    assert err and "literal alone unc" not in body
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/\\u200enotes/secret.txt"})
    assert err and "literal alone unc dir" not in body
    body, err = provider.call("fs_list", {"path": "//server/sh\\u202eare/\\u200enotes"})
    assert err and "secret.txt" not in body
    body, err = provider.call(
        "fs_grep", {"query": "literal alone unc", "path": "//server/sh\\u202eare/\\u200enotes"}
    )
    assert err and "literal alone unc dir" not in body
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/sub/\\u200ealone.md"})
    assert err and "literal nested unc" not in body
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/sub/\\\\u200f-real.md"})
    assert not err and "unc real escaped" in body and "unc literal wrong" not in body

    # Greptile P1 residual: a MISSING escaped filename joined with a native
    # separator (double backslash) must not fall through to the literal file.
    body, err = provider.call("fs_read", {"path": "C:/sub\\\\u200ealone.md"})
    assert err and "literal nested drive" not in body
    # fs_list/fs_grep target a literal DIRECTORY here: against a file they
    # refuse with "isn't a folder" either way and would pass vacuously.
    body, err = provider.call("fs_list", {"path": "C:/sub\\\\u200enotes"})
    assert err and "secret.txt" not in body and "isn't a folder" not in body
    body, err = provider.call(
        "fs_grep", {"query": "literal nested dir", "path": "C:/sub\\\\u200enotes"}
    )
    assert err and "literal nested dir" not in body and "isn't a folder" not in body
    body, err = provider.call("fs_read", {"path": "//server/sh\\u202eare/sub/\\\\u200ealone.md"})
    assert err and "literal nested unc" not in body
    body, err = provider.call("fs_read", {"path": "work/sub\\\\u200ealone.md"})
    assert err and "literal work nested" not in body
    # The real escaped file still wins when it exists (both files present).
    body, err = provider.call("fs_read", {"path": "C:/sub\\\\u200e-note.md"})
    assert not err and "real escaped drive" in body and "literal - drive" not in body


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX directory names can contain literal backslashes"
)
def test_posix_backslash_root_labels_stay_distinct_and_resolve(tmp_path: Path) -> None:
    """VR-bbab1421: POSIX backslash root labels are shown and matched intact."""
    ab = tmp_path / "a\\b"
    a = tmp_path / "a"
    ab.mkdir()
    a.mkdir()
    (ab / "plan.md").write_text("from-ab")
    (a / "plan.md").write_text("from-a")
    provider = FilesystemProvider([ab, a])

    top, err = provider.call("fs_list", {})
    assert not err
    assert "a\\\\b/" in top
    assert "a/" in top

    body, err = provider.call("fs_grep", {"query": "from-ab"})
    assert not err and "a\\\\b/plan.md:" in body
    body, err = provider.call("fs_read", {"path": "a\\\\b/plan.md"})
    assert not err and "from-ab" in body
    body, err = provider.call("fs_read", {"path": "a/plan.md"})
    assert not err and "from-a" in body

    trailing = tmp_path / "one" / "foo\\"
    plain = tmp_path / "two" / "foo"
    trailing.mkdir(parents=True)
    plain.mkdir(parents=True)
    (trailing / "same.md").write_text("trailing")
    (plain / "same.md").write_text("plain")
    provider2 = FilesystemProvider([trailing, plain])
    body, err = provider2.call("fs_read", {"path": "foo\\\\/same.md"})
    assert not err and "trailing" in body
    body, err = provider2.call("fs_read", {"path": "foo/same.md"})
    assert not err and "plain" in body


def test_windows_backslash_paths_with_escaped_filenames_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VR-2c9051d4: native separators around a displayed filename resolve.

    The filename is joined to its folder with a single Windows separator
    exactly as a caller holding the listing would build it: global
    decoding would corrupt the separator before a segment starting with
    n, and a raw split would break the filename at its escapes.
    """
    root = tmp_path / "notes"
    sub = root / "projects" / "notes"
    sub.mkdir(parents=True)
    flag = "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f trip.md"
    (sub / flag).write_text("London plans")
    (sub / "a\u202eb.md").write_text("mid bidi")
    (root / "projects" / "\u202eplan.md").write_text("lead bidi")
    provider = FilesystemProvider([root])
    monkeypatch.setattr(os, "name", "nt")

    body, err = provider.call("fs_read", {"path": f"projects\\notes\\{_display_name(flag)}"})
    assert not err and "London plans" in body
    body, err = provider.call(
        "fs_read", {"path": f"projects\\{_display_name(chr(0x202E) + 'plan.md')}"}
    )
    assert not err and "lead bidi" in body
    body, err = provider.call("fs_read", {"path": "projects\\notes\\a\\u202eb.md"})
    assert not err and "mid bidi" in body


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows filenames cannot contain newline or tab controls"
)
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
    # The real path still resolves raw, and the displayed (escaped) form
    # copied back from the listing resolves to the same entry (#552).
    read_text, read_err = FilesystemProvider([root]).call("fs_read", {"path": "with\nnewline.md"})
    assert not read_err
    assert "payload" in read_text
    shown_text, shown_err = FilesystemProvider([root]).call(
        "fs_read", {"path": "with\\nnewline.md"}
    )
    assert not shown_err
    assert "payload" in shown_text
    shown_tab, shown_tab_err = FilesystemProvider([root]).call("fs_read", {"path": "with\\ttab.md"})
    assert not shown_tab_err
    assert "payload" in shown_tab


@pytest.mark.skipif(sys.platform == "win32", reason="Windows filenames cannot contain them")
def test_backslash_and_newline_names_display_and_resolve_distinctly(tmp_path: Path) -> None:
    """#552: an actual newline and a literal backslash-n never look alike."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "with\nnewline.md").write_text("newline!")
    (root / "with\\nnewline.md").write_text("literal!")
    provider = FilesystemProvider([root])
    text, err = provider.call("fs_list", {})
    assert not err
    assert "with\\nnewline.md (8 bytes)" in text
    assert "with\\\\nnewline.md (8 bytes)" in text

    shown_newline, err1 = provider.call("fs_read", {"path": "with\\nnewline.md"})
    shown_literal, err2 = provider.call("fs_read", {"path": "with\\\\nnewline.md"})
    assert not err1 and "newline!" in shown_newline
    assert not err2 and "literal!" in shown_literal


def test_line_separator_names_are_escaped_in_listings(tmp_path: Path) -> None:
    """#552: U+2028/U+2029 in a name cannot forge extra listing lines."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "with\u2028newline.md").write_text("payload")
    (root / "with\u2029para.md").write_text("payload")
    provider = FilesystemProvider([root])
    text, err = provider.call("fs_list", {})
    assert not err
    assert "\u2028" not in text
    assert "\u2029" not in text
    assert "with\\u2028newline.md" in text
    assert "with\\u2029para.md" in text
    lines = text.splitlines()
    assert not any(ln == "newline.md (7 bytes)" for ln in lines)
    assert not any(ln == "para.md (7 bytes)" for ln in lines)

    shown, shown_err = provider.call("fs_read", {"path": "with\\u2028newline.md"})
    assert not shown_err
    assert "payload" in shown


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX filenames carry these controls")
def test_a_root_label_with_a_control_is_escaped_everywhere(tmp_path: Path) -> None:
    """#552 + #549: a control in the directory name is escaped in labels too."""
    root = tmp_path / "no\x1btes"
    root.mkdir()
    (root / "plan.md").write_text("needle plan")
    provider = FilesystemProvider([root])
    text, err = provider.call("fs_list", {})
    assert not err
    assert "\x1b" not in text
    assert "\\u001b" in text
    hits, err = provider.call("fs_grep", {"query": "needle"})
    assert not err
    assert "\x1b" not in hits
    assert "\\u001b" in hits
