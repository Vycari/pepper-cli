"""Read-only filesystem tools under one or more declared roots.

Three tools:

- ``fs_list`` — the entries directly under a relative directory;
- ``fs_read`` — one file's text, size-capped with a truncation marker;
- ``fs_grep`` — a literal, case-insensitive search **run here**, returning
  bounded snippets rather than whole files (the search happens on the
  device, so what crosses the wire is strictly less than the file).

Paths are relative to a declared root and are re-resolved with the OS's own
``realpath`` before anything is opened, which is what makes the escape matrix
— ``..``, a symlink pointing out, an absolute path, a root-prefix confusion
like ``/notes`` versus ``/notes-private`` — one check rather than four
string rules. The containment test is on *resolved* path components, never on
string prefixes: ``"/notes-private".startswith("/notes")`` is ``True`` and is
precisely the bug that test matrix exists to catch.

Everything refuses loudly. A refusal is an ``is_error`` result the model
reads as a sentence, not a silent empty answer — a tool that returns nothing
when it meant "you may not look there" teaches the model the folder is empty.
"""

from __future__ import annotations

import errno
import os
import re
import stat
import sys
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import IO, Any

#: Bytes of one file ``fs_read`` will return. Past it the content is cut and
#: a marker says so, because a silently truncated file is one the model will
#: reason about as though it had all of it.
MAX_READ_BYTES = 200_000

#: Entries one ``fs_list`` returns. A directory with 40k files is a listing
#: nobody reads and a prompt nobody can afford.
MAX_LIST_ENTRIES = 500

#: Matches one ``fs_grep`` returns, and the characters of context around
#: each. Both bound the snippets ``fs_grep`` returns. Context lines do not
#: count against the match cap: the cap counts matching lines, so context
#: can never displace a match. The output cap is a separate hard bound on
#: lines shown (one non-matching neighbour on each side of a match at
#: most): a context line never takes the slot reserved for its own match,
#: and once the output cap is full further matches stop with a note.
MAX_GREP_MATCHES = 40
MAX_GREP_OUTPUT_LINES = MAX_GREP_MATCHES * 3
GREP_SNIPPET_CHARS = 240

#: Files ``fs_grep`` will open to read, per search, across every root. The cap
#: counts files actually opened: an ignored name, an external symlink, a
#: binary suffix or a failed open is turned away unread and costs nothing here,
#: so a run of unusable entries cannot hide a readable file behind it. A search
#: that walks a node_modules tree is a search that hangs the turn.
MAX_GREP_FILES = 2_000

#: Directory entries ``fs_grep`` will look at, per search, across every root:
#: files *and* folders, a folder counted before it is descended. The second half
#: of the budget: unusable entries and failed opens are free against
#: :data:`MAX_GREP_FILES`, so something else has to bound the walk itself — and
#: a tree of empty folders is a walk with no files in it at all. It bounds the
#: enumeration, not just the visiting: a folder is read one entry at a time and
#: reading stops once the allowance is spent, so a folder holding millions of
#: entries is never listed in full.
MAX_GREP_ENTRIES = 50_000

#: Longest ``path`` and ``query`` the provider will act on. The advertised
#: schema says "string" and nothing more, and the provider is the boundary
#: that actually enforces it.
MAX_PATH_CHARS = 4_096
MAX_QUERY_CHARS = 1_000

#: Directory and file names skipped by ``fs_list``'s walk and ``fs_grep``'s.
#: Not a security control — containment is — just the difference between a
#: useful answer and a wall of build artifacts.
IGNORED_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".DS_Store",
    }
)

#: Exact (lowercase) names that commonly hold secrets, excluded by default.
#: This is a conservative safeguard on top of containment, not a substitute
#: for it: a declared root is still the boundary, and files outside it are
#: refused even when secret files are allowed. The list is deliberately
#: bounded to well known credential files and folders. Template files such
#: as ``.env.example`` are not secrets and stay readable (see
#: :func:`_is_secret_name`). ``--allow-secret-files`` opts out of this
#: exclusion for the whole invocation.
SECRET_NAMES = frozenset(
    {
        ".env",
        ".envrc",
        ".git-credentials",
        ".gnupg",
        ".kube",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".aws",
        ".ssh",
        "credentials",
        "credentials.json",
    }
)

#: Suffixes (lowercase) that commonly mark private key or certificate
#: material, excluded by default for the same reason as :data:`SECRET_NAMES`.
SECRET_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx"})

#: Final suffixes that mark a ``.env`` file as a template rather than a
#: secret, so ``.env.example`` and friends stay readable by default.
_ENV_TEMPLATE_SUFFIXES = frozenset({"example", "sample", "template", "dist"})

#: Private key file name prefixes, excluding the public half (``.pub``).
_PRIVATE_KEY_PREFIXES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")


def _is_secret_name(name: str) -> bool:
    """Whether one path component looks like it holds a secret.

    The comparison is lowercase, so ``.ENV`` and ``CERT.PEM`` are caught as
    well as their usual spellings. ``.env`` and ``.env.*`` are secrets
    unless the final suffix marks a template (``example``, ``sample``,
    ``template`` or ``dist``). Public key halves (``id_rsa.pub``) are not
    secrets.
    """
    lowered = name.lower()
    if lowered in SECRET_NAMES:
        return True
    if lowered == ".env":
        return True
    if lowered.startswith(".env."):
        final_suffix = lowered.rsplit(".", 1)[-1]
        if final_suffix not in _ENV_TEMPLATE_SUFFIXES:
            return True
    if any(lowered.endswith(suffix) for suffix in SECRET_SUFFIXES):
        return True
    return any(
        lowered.startswith(prefix) for prefix in _PRIVATE_KEY_PREFIXES
    ) and not lowered.endswith(".pub")


#: Suffixes treated as binary without reading them. The NUL-byte sniff below
#: is the real test; this is the cheap one that avoids opening a 2 GB video
#: to discover it is a video.
BINARY_SUFFIXES = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff",
        ".pdf", ".zip", ".gz", ".bz2", ".xz", ".tar", ".7z", ".rar",
        ".mp3", ".mp4", ".mov", ".avi", ".mkv", ".wav", ".flac",
        ".so", ".dylib", ".dll", ".exe", ".bin", ".o", ".a",
        ".woff", ".woff2", ".ttf", ".otf", ".eot",
        ".pyc", ".pyo", ".class", ".jar", ".wasm",
        ".sqlite", ".sqlite3", ".db",
    }
)  # fmt: skip

#: Bytes sniffed for a NUL before deciding a file is binary.
_SNIFF_BYTES = 8_000


_OUTSIDE = "That path isn't inside the folder you shared, or doesn't exist."
_SECRET_REFUSAL = (
    "That path looks like it holds a secret, so it is excluded by default. "
    "Pass --allow-secret-files to include secret files."
)

#: ``errno`` values an ``O_NOFOLLOW`` walk raises when a component that was a
#: plain directory or file at check time is, by open time, a symlink, a
#: different kind of object, or gone: a replacement race, answered with the
#: same refusal as any other out-of-root path.
_RACE_ERRNOS = frozenset({errno.ELOOP, errno.ENOTDIR, errno.ENOENT})

#: Said when the platform can bind neither an open to the checked path nor a
#: check to the open handle, so containment could only be checked by name.
_NO_GUARANTEE = (
    "This system can't confirm a file stays inside the shared folder, so I won't open it."
)

#: Descriptor-relative, no-follow opens need ``O_NOFOLLOW`` and ``dir_fd``
#: support, which Windows lacks; there :func:`_open_file` and friends fall back
#: to opening by path and checking where the *opened handle* lives
#: (:func:`_final_path`), which a rename race cannot fool.
_HAS_DIRFD = hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


def _final_path(fd: int) -> Path | None:
    """Where the object open on ``fd`` lives, asked of the handle; ``None`` if unknowable.

    Only Windows needs (and has) an answer here: everywhere else ``dir_fd`` is
    available and this is never reached. A ``None`` makes the caller refuse.
    """
    if sys.platform == "win32":
        from pepper_cli.provider import _winfs

        return Path(_winfs.final_path(fd))
    return None


def _open_for_check(path: Path, *, directory: bool) -> int:
    """A descriptor for ``path`` (file or directory) that :func:`_final_path` can locate."""
    if sys.platform == "win32":
        from pepper_cli.provider import _winfs

        return _winfs.open_handle(str(path), directory=directory)
    return os.open(path, os.O_RDONLY | _O_NONBLOCK | _O_CLOEXEC)


def _scan_fd(fd: int) -> list[tuple[str, bool]]:
    """``(name, is_dir)`` for the directory open on ``fd``, read through the descriptor."""
    if sys.platform == "win32":
        from pepper_cli.provider import _winfs

        return _winfs.list_dir(fd)
    with os.scandir(fd) as it:
        return [(e.name, e.is_dir()) for e in it]


def _require_within(
    root: Path, fd: int, *, secret_check: Callable[[Path], bool] | None = None
) -> None:
    """Refuse unless the object open on ``fd`` lives inside ``root``.

    The check is on the handle, so swapping a name to point outside and back
    again around the open changes nothing: whatever was opened is what is
    judged. Where the handle cannot be located, refuse rather than fall back
    to a pathname check that a swap can race. ``secret_check``, when given,
    also refuses when the opened object's final path names a secret, so a
    swap to an in-root secret file cannot slip past a pathname check.
    """
    where = _final_path(fd)
    if where is None:
        raise PathRefused(_NO_GUARANTEE)
    if not _is_within(where, root):
        raise PathRefused(_OUTSIDE)
    if secret_check is not None and secret_check(where):
        raise PathRefused(_SECRET_REFUSAL)


def _read_capped_info(fh: IO[bytes]) -> tuple[str, bool]:
    """Read at most :data:`MAX_READ_BYTES` from ``fh``; say whether it was cut.

    Reads from the open file rather than slicing ``read_bytes()``, so the cap
    bounds *memory and I/O* and not merely the returned string. The
    difference is not cosmetic: a valid multi-gigabyte text file inside a
    shared folder would otherwise be loaded in full before being trimmed —
    and ``fs_grep`` would do it again for every one of up to
    :data:`MAX_GREP_FILES` candidates.

    One byte past the cap is read deliberately: it is what distinguishes "the
    file ended here" from "this is where we stopped".
    """
    raw = fh.read(MAX_READ_BYTES + 1)
    truncated = len(raw) > MAX_READ_BYTES
    return raw[:MAX_READ_BYTES].decode("utf-8", errors="replace"), truncated


def _read_capped(fh: IO[bytes]) -> str:
    """:func:`_read_capped_info`'s text, plus a marker if the file was cut.

    Only a cut file earns the truncation marker.
    """
    text, truncated = _read_capped_info(fh)
    if truncated:
        text += f"\n…[truncated at {MAX_READ_BYTES} bytes]"
    return text


def _is_binary(fh: IO[bytes], path: Path) -> bool:
    """Binary by suffix, else by a NUL in the first :data:`_SNIFF_BYTES`.

    Leaves ``fh`` at the start, so the content read that follows sees the
    whole file.
    """
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    head = fh.read(_SNIFF_BYTES)
    fh.seek(0)
    return b"\x00" in head


def _open_dir_fd(root: Path, parts: Sequence[str]) -> int:
    """A descriptor for ``root/<parts>``, opened one component at a time.

    Every step is an ``openat`` with ``O_NOFOLLOW`` relative to the previous
    descriptor, so the object reached is the one those names pointed at *as
    each was opened*. ``parts`` come from a path that ``realpath`` already
    resolved, so they hold no symlinks; if one has become a symlink since
    (the replacement race this exists for) the open fails instead of
    following it out of the root.
    """
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | _O_CLOEXEC)
    try:
        for part in parts:
            nxt = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | _O_CLOEXEC,
                dir_fd=fd,
            )
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd


def _race_refusal(exc: OSError) -> PathRefused | None:
    return PathRefused(_OUTSIDE) if exc.errno in _RACE_ERRNOS else None


def _open_file(
    root: Path, real: Path, *, secret_check: Callable[[Path], bool] | None = None
) -> IO[bytes]:
    """``real`` (resolved, inside ``root``) opened for reading, bound to what was opened.

    The file is opened ``O_NOFOLLOW | O_NONBLOCK`` relative to a descriptor for
    its parent, so a swapped-in symlink is refused and a swapped-in fifo cannot
    block; the caller's ``fstat`` check then refuses anything not regular.
    Without ``dir_fd`` support the fallback opens by path and then checks where
    the opened handle lives (:func:`_require_within`), not a fresh lookup by
    name.
    """
    try:
        if not _HAS_DIRFD:
            return _open_file_by_path(root, real, secret_check=secret_check)
        parts = real.relative_to(root).parts
        parent = _open_dir_fd(root, parts[:-1])
        try:
            fd = os.open(
                parts[-1] if parts else ".",
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | _O_CLOEXEC,
                dir_fd=parent,
            )
        finally:
            os.close(parent)
        return _wrap_regular(fd)
    except OSError as exc:
        refusal = _race_refusal(exc)
        if refusal is not None:
            raise refusal from exc
        raise


def _wrap_regular(fd: int) -> IO[bytes]:
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PathRefused("That isn't a readable file.")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _open_file_by_path(
    root: Path, real: Path, *, secret_check: Callable[[Path], bool] | None = None
) -> IO[bytes]:
    # Opening a directory by path raises PermissionError on Windows, which
    # would read as "permission denied"; say "not a file" on every platform.
    if real.is_dir():
        raise PathRefused("That isn't a readable file.")
    fd = os.open(real, os.O_RDONLY | _O_BINARY | _O_NONBLOCK | _O_CLOEXEC)
    try:
        _require_within(root, fd, secret_check=secret_check)
    except BaseException:
        os.close(fd)
        raise
    return _wrap_regular(fd)


def _lstat_within(
    root: Path, real: Path, *, secret_check: Callable[[Path], bool] | None = None
) -> os.stat_result:
    """``lstat`` of ``real`` through its parent's descriptor; a symlink is a race."""
    try:
        if not _HAS_DIRFD:
            return _stat_by_handle(root, real, secret_check=secret_check)
        parts = real.relative_to(root).parts
        parent = _open_dir_fd(root, parts[:-1])
        try:
            result = os.stat(parts[-1] if parts else ".", dir_fd=parent, follow_symlinks=False)
        finally:
            os.close(parent)
    except OSError as exc:
        refusal = _race_refusal(exc)
        if refusal is not None:
            raise refusal from exc
        raise
    if stat.S_ISLNK(result.st_mode):
        raise PathRefused(_OUTSIDE)
    return result


def _stat_by_handle(
    root: Path, real: Path, *, secret_check: Callable[[Path], bool] | None = None
) -> os.stat_result:
    """The no-``dir_fd`` stat: open ``real``, check where the handle lives, ``fstat`` it.

    The open follows links, so the stat describes what the name points at, and
    the containment check is on that same object, which a swap cannot race.
    """
    fd = _open_for_check(real, directory=False)
    try:
        _require_within(root, fd, secret_check=secret_check)
        return os.fstat(fd)
    finally:
        os.close(fd)


def _scan_dir(
    root: Path, real: Path, *, secret_check: Callable[[Path], bool] | None = None
) -> list[tuple[str, bool]]:
    """``(name, is_dir)`` for ``real`` (resolved, inside ``root``), read through a descriptor.

    ``is_dir`` is read while the descriptor is open: a ``DirEntry`` from a
    descriptor scan cannot be asked after it is closed. Without ``dir_fd`` the
    directory is opened by path, checked by where its handle lives, and listed
    through that handle, so the names returned are the checked directory's.
    """
    try:
        if _HAS_DIRFD:
            fd = _open_dir_fd(root, real.relative_to(root).parts)
        else:
            fd = _open_for_check(real, directory=True)
    except OSError as exc:
        refusal = _race_refusal(exc)
        if refusal is not None:
            raise refusal from exc
        raise
    try:
        if not _HAS_DIRFD:
            _require_within(root, fd, secret_check=secret_check)
        return _scan_fd(fd)
    finally:
        os.close(fd)


class PathRefused(Exception):
    """An argument did not resolve to something inside a declared root.

    Carries a model-facing sentence. It deliberately does **not** name the
    resolved path or the root: a refusal that echoes back where it looked
    turns ``fs_read`` into a filesystem oracle for anyone who can make the
    model call it, which on a prompt-injected turn is whoever wrote the file
    it just read.
    """


@dataclass(frozen=True)
class _ResolvedRoot:
    """One ``--root`` the user declared, as an absolute real path."""

    label: str
    path: Path


def _is_within(candidate: Path, root: Path) -> bool:
    """Containment by path components, never by string prefix.

    ``Path.is_relative_to`` compares parts, so ``/notes-private`` is not
    inside ``/notes`` — which a ``startswith`` check would get wrong, and
    which is its own row in the escape matrix.

    Both sides are already ``realpath``-resolved by the caller, so a symlink
    inside the root pointing out of it fails here rather than being followed.
    On macOS the comparison is still exact-case: the filesystem is usually
    case-insensitive but ``realpath`` returns the *stored* spelling, so
    ``/Users/x/Notes`` resolving under a root declared as ``/Users/x/notes``
    is caught by the resolve, not by a case-folded compare we would then have
    to get right on three platforms.
    """
    return candidate == root or candidate.is_relative_to(root)


def _showable(text: str) -> bool:
    """Whether ``text`` survives the trip to the server as UTF-8.

    A file name is not always valid Unicode: POSIX hands back undecodable
    bytes as lone surrogates (``surrogateescape``) and NTFS allows a lone
    UTF-16 surrogate outright. The tool result is sent as UTF-8 JSON, which
    cannot carry one, so a single such name would fail the whole answer.
    """
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


#: Unicode categories shown as escapes by :func:`_display_name`: controls
#: and format characters, plus the line and paragraph separators (Zl/Zp),
#: which are split on by ``str.splitlines()`` and Unicode-aware viewers
#: even though they are not ASCII newlines.
_ESCAPED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def _display_name(text: str) -> str:
    r"""``text`` made safe to print: control characters shown as escapes.

    A name can carry a newline, an escape sequence or a bidi control into a
    tool result, where it would read as extra lines or misleading terminal
    text. Escaping them visibly (``\\n``, ``\\x1b``, ``\\u202e``) keeps
    the answer unambiguous and still reveals the name; the real path used
    for filesystem operations is never this string (#552).

    Literal backslashes are escaped too (``\\``), so the encoding is
    injective and reversible: a filename containing an actual newline and
    one containing the two characters ``\n`` display differently, and
    :func:`_unescape_name` turns a displayed name back into the real one.
    """
    out: list[str] = []
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif unicodedata.category(char) in _ESCAPED_CATEGORIES:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(char)
    return "".join(out)


def _unicode_escape_at(text: str, index: int) -> tuple[str, int] | None:
    r"""The decoded character and width of a ``\u`` escape at ``index``.

    Only canonical escapes count: the widths and spelling
    :func:`_display_name` can produce for a code point, with no leading
    zero padding beyond the minimum width and with lowercase hex digits.
    So a five-digit escape must encode at least U+10000 and a six-digit
    one at least U+100000, and the decoded character must be in the
    escaped categories. A zero-padded sequence such as ``\u02028`` or
    ``\u0e0067`` is not a display escape and returns ``None``, leaving a
    raw name containing it to resolve as itself. Widths are tried
    shortest first, so a BMP escape followed by a hex character is not
    swallowed into a longer read.

    Tab, line feed and carriage return are also rejected: display
    encoding emits them as ``\t``, ``\n`` and ``\r``, never as
    ``\u0009``/``\u000a``/``\u000d``, so accepting those non-canonical
    forms would decode a literal filename that happened to contain that
    text.
    """
    if index + 1 >= len(text) or text[index] != "\\" or text[index + 1] != "u":
        return None
    for width in (4, 5, 6):
        digits = text[index + 2 : index + 2 + width]
        if len(digits) < width or not all(c in "0123456789abcdef" for c in digits):
            continue
        value = int(digits, 16)
        if value > 0x10FFFF:
            return None
        if width > 4 and value < 16 ** (width - 1):
            continue
        char = chr(value)
        if char in "\t\n\r":
            return None
        if unicodedata.category(char) in _ESCAPED_CATEGORIES:
            return char, width
    return None


def _unescape_name(text: str) -> str:
    r"""The inverse of :func:`_display_name`, for a copied-back path argument.

    Tool output shows names escaped, so a path read off a listing or a
    result label arrives in that form; decoding it here is what lets the
    displayed name select the file it was shown for, instead of a literal
    backslash lookalike (#552). Only sequences the display encoding can
    produce are decoded (``\\``, ``\n``, ``\r``, ``\t`` and ``\uXXXX`` for
    the escaped categories above, extended to the canonical five or six
    digits for code points above the BMP, since the ``04x`` format is a
    minimum width and never zero-pads a longer escape); anything else,
    including a trailing or unknown escape, passes through unchanged so
    a raw name containing a backslash still resolves as itself.
    """
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char != "\\" or index + 1 >= len(text):
            out.append(char)
            index += 1
            continue
        nxt = text[index + 1]
        if nxt == "\\":
            out.append("\\")
            index += 2
        elif nxt == "n":
            out.append("\n")
            index += 2
        elif nxt == "r":
            out.append("\r")
            index += 2
        elif nxt == "t":
            out.append("\t")
            index += 2
        elif nxt == "u":
            escape = _unicode_escape_at(text, index)
            if escape is not None:
                decoded, width = escape
                out.append(decoded)
                index += 2 + width
            else:
                out.append(char)
                index += 1
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _is_windows_filename_char(char: str) -> bool:
    """True when ``char`` can legally appear in a Windows/NTFS filename.

    C0 controls (U+0000-U+001F) are illegal on Windows; DEL (U+007F) and
    C1 controls (U+0080-U+009F) are legal NTFS filename characters even
    though they are Unicode category Cc. Format and line/paragraph
    separator characters (Cf/Zl/Zp) are also legal.
    """
    cat = unicodedata.category(char)
    if cat in {"Cf", "Zl", "Zp"}:
        return True
    if cat == "Cc":
        code = ord(char)
        return code == 0x7F or 0x80 <= code <= 0x9F
    return False


def _has_canonical_u_escape(value: str) -> bool:
    r"""True when ``value`` contains a canonical ``\u`` display escape.

    A ``\uXXXX``/``\UXXXXXXXX`` escape is unambiguous in copied tool
    output (it names a control/format character). In a hand-typed native
    Windows path the same text can also mean a backslash separator
    followed by a literal ``uXXXX`` name, so callers must not treat a
    path containing one as a literal-segment fallback candidate.
    """
    index = 0
    while index < len(value):
        if value[index] == "\\":
            escape = _unicode_escape_at(value, index)
            if escape is not None and value[index + 1] == "u":
                return True
            index += 2 + escape[1] if escape is not None else 1
            continue
        index += 1
    return False


def _is_display_encoded_path(relative: str) -> bool:
    r"""True when ``relative`` is a display-encoded path, not a rooted Windows path.

    A displayed path copied from ``fs_list``/``fs_grep`` uses ``/`` as a
    separator and uses ``\`` only for display escapes. A real Windows
    root-relative path uses ``\`` as a root marker or separator (for
    example ``\Windows\win.ini`` or ``\u202e\secret.txt``).

    For a rooted-no-drive path, this returns True only when the path
    starts with a canonical ``\u`` escape for a Windows-legal filename
    character and every other backslash is a canonical ``\u`` escape for
    a Windows-legal filename character. That means no backslash acts as
    a Windows root/separator; forward slashes remain ordinary path
    separators in the displayed form. A doubled backslash is a bare
    separator form on Windows (literal backslashes cannot occur in
    Windows filenames), so it is not a display escape here.
    """
    if not relative.startswith("\\"):
        return False
    index = 0
    saw_escape = False
    while index < len(relative):
        if relative[index] != "\\":
            index += 1
            continue
        escape = _unicode_escape_at(relative, index)
        if escape is None or not _is_windows_filename_char(escape[0]):
            return False
        saw_escape = True
        index += 2 + escape[1]
    return saw_escape


def _windows_absolute(relative: str) -> bool:
    r"""True when ``relative`` is absolute in Windows path terms, judged raw.

    The check runs on the argument as passed, before display decoding:
    unescaping first would collapse a UNC prefix (``\\server\share``)
    into a single backslash and lose the drive, letting an absolute path
    slip past the refusal in :meth:`FilesystemProvider._resolve`.

    Drive/UNC paths are unambiguous and always refused. Root-relative paths
    (``\plan.md``, ``/plan.md``) are also refused. The only rooted-no-drive
    form accepted as a relative display path is one whose backslashes are
    only display escapes and whose leading escape is a Windows-legal
    filename character (Cf/Zl/Zp/DEL/C1); normal decode and containment
    checks then resolve it. A bare backslash separator/root marker or a C0
    control escape (illegal Windows filename char, e.g. ``\u0000.txt``)
    keeps the path refused.
    """
    win = PureWindowsPath(relative)
    if win.drive:
        return True
    if not win.root:
        return False
    return not _is_display_encoded_path(relative)


def _windows_display_parts(relative: str) -> list[str]:
    r"""``relative`` split for a Windows caller, escapes in segments decoded.

    A native backslash-separated path copied together with a displayed
    filename mixes two uses of backslash: separators between segments,
    and the introducer of a ``\uXXXX`` escape inside a segment. Splitting
    blindly on every backslash breaks the filename at its escapes, and
    decoding the whole string first turns a separator before an ``n``,
    ``r`` or ``t`` segment into a control character. So a backslash only
    starts an escape here when it opens a canonical ``\u`` escape for a
    character that is legal in a Windows filename (Cf/Zl/Zp, DEL, C1);
    every other backslash (and every forward slash) is a separator. C0
    control escapes (U+0000-U+001F) are not Windows filename characters,
    so treating them as escapes would misread a literal directory named
    like ``u001b`` as a control char and corrupt the separator. Ambiguous
    strings are settled by the caller trying candidates in order and
    keeping the one that resolves inside a root.
    """
    segments: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(relative):
        char = relative[index]
        if char == "\\":
            escape = _unicode_escape_at(relative, index)
            if escape is not None and _is_windows_filename_char(escape[0]):
                current.append(escape[0])
                index += 2 + escape[1]
                continue
        if char in "\\/":
            segments.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    segments.append("".join(current))
    return [part for part in segments if part not in ("", ".")]


def _windows_parts(relative: str) -> list[str]:
    r"""``relative`` split into segments on either Windows separator.

    The last fallback reading for :meth:`FilesystemProvider._resolve` on
    Windows: a caller there passes ordinary backslash-separated paths
    (``projects\notes.md``), and decoding display escapes first would
    turn the separator before an ``n``, ``r`` or ``t`` segment into a
    control character. Segments are kept raw here; ``..`` stays for the
    containment check to judge.
    """
    return [part for part in re.split(r"[\\/]+", relative) if part not in ("", ".")]


def _label_text(label: str) -> str:
    r"""Root label as shown to callers.

    On Windows, a drive or UNC root has backslashes in its label
    (``C:\\`` or ``\\\\server\\share\\``). Showing it through
    :func:`_display_name` verbatim would double every backslash, so on
    Windows labels are shown with forward slashes (and no trailing
    slash). The stored label is unchanged.

    On POSIX this is the identity: a backslash is a legal filename
    character there, so rewriting it would collide distinct roots (for
    example ``a\b`` and ``a``) and redirect reads between them.
    """
    if os.name != "nt":
        return label
    shown = label.replace("\\", "/")
    if len(shown) > 1:
        shown = shown.rstrip("/") or shown
    return shown


def _shown_root_match(
    relative: str, roots: tuple[_ResolvedRoot, ...]
) -> tuple[_ResolvedRoot, str] | None:
    r"""``(root, rest)`` when ``relative`` starts with a shown drive/UNC label.

    Only roots whose shown label differs from the stored label qualify:
    on Windows that is a drive or UNC root, whose label is the fallback
    ``str(real)`` form. Listings and headers emit that label through
    :func:`_display_name`, so the copied form to match is the displayed
    shown label (``_display_name(_label_text(label))``); the raw shown
    label is accepted too for a hand-typed prefix with no escaped
    characters. The match is on the exact shown prefix plus a
    forward-slash boundary. A rest beginning with a backslash is only
    accepted when it is itself a display-encoded path (its first
    segment starts with a Windows-legal ``\u`` escape), which is the
    form emitted for a top-level name starting with an escaped
    character. Anything else returns ``None`` and is judged by the
    ordinary absolute-path refusal.
    """
    for root in roots:
        shown_label = _label_text(root.label)
        if shown_label == root.label:
            continue
        shown_forms = []
        for shown in (_display_name(shown_label), shown_label):
            if shown not in shown_forms:
                shown_forms.append(shown)
        for shown in shown_forms:
            if relative == shown:
                return root, ""
            prefix = shown + "/"
            if relative.startswith(prefix):
                rest = relative[len(prefix) :]
                if rest.startswith("/"):
                    continue
                if rest.startswith("\\") and not _is_display_encoded_path(rest):
                    continue
                return root, rest
    return None


def _unique_labels(roots: list[_ResolvedRoot]) -> list[_ResolvedRoot]:
    """Roots with duplicate labels made unique, stably, by a numeric suffix.

    Two shared folders with the same basename ("notes" under two parents)
    would otherwise present identical labels in the manifest, listings and
    grep results, and ``<label>/path`` could not tell them apart (#549).
    A suffixed label must also avoid the natural labels of the other roots,
    so the sequence "notes", "notes", "notes-2" yields "notes",
    "notes-3", "notes-2", not a repeated "notes-2".
    """
    taken = {root.label for root in roots}
    used: set[str] = set()
    labels: list[_ResolvedRoot] = []
    for root in roots:
        if root.label not in used:
            label = root.label
        else:
            n = 2
            while f"{root.label}-{n}" in used or f"{root.label}-{n}" in taken:
                n += 1
            label = f"{root.label}-{n}"
        used.add(label)
        labels.append(_ResolvedRoot(label=label, path=root.path))
    return labels


def _text_arg(arguments: dict[str, Any], key: str, limit: int) -> str:
    """``arguments[key]`` as a string, or a refusal; absent means empty.

    The advertised JSON schema says "string", but a caller can send anything,
    and ``str()`` on an array or a number turns a malformed call into a path
    or a search term. Only a missing key is tolerated; ``null`` is not a string.
    """
    value = arguments.get(key, "")
    if not isinstance(value, str):
        raise PathRefused(f"`{key}` must be a string.")
    if len(value) > limit:
        raise PathRefused(f"`{key}` is too long (at most {limit} characters).")
    if "\x00" in value:
        raise PathRefused(f"`{key}` must not contain a NUL character.")
    return value


@dataclass
class _GrepBudget:
    """One search's shared allowance of files opened and entries walked.

    ``exhausted`` is set only when the search wanted more than it was given,
    so a tree that fits exactly in the budget is still a complete search.
    """

    files_left: int = 0
    entries_left: int = 0
    exhausted: bool = False
    #: Files that failed to open or read and folders that failed to list:
    #: each is part of the folder the search did not cover.
    unreadable: int = 0

    def __post_init__(self) -> None:
        self.files_left = MAX_GREP_FILES
        self.entries_left = MAX_GREP_ENTRIES


class FilesystemProvider:
    """The three tools, bound to the roots one CLI invocation declared."""

    def __init__(
        self, roots: Sequence[str | os.PathLike[str]], *, allow_secret_files: bool = False
    ) -> None:
        self._allow_secret_files = allow_secret_files
        resolved: list[_ResolvedRoot] = []
        seen: set[Path] = set()
        for raw in roots:
            path = Path(raw).expanduser()
            if not path.is_dir():
                raise PathRefused(f"{raw} is not a directory")
            real = path.resolve(strict=True)
            if real in seen:
                continue
            seen.add(real)
            resolved.append(_ResolvedRoot(label=real.name or str(real), path=real))
        if not resolved:
            raise PathRefused("no readable roots")
        self._roots = tuple(_unique_labels(resolved))

    @property
    def roots(self) -> tuple[Path, ...]:
        return tuple(r.path for r in self._roots)

    # -- manifest ------------------------------------------------------

    def manifest(self) -> list[dict[str, Any]]:
        """The ``tools/list``-shaped manifest to declare on a chat request.

        ``readOnlyHint`` is ``True`` on all three and is the truth: nothing
        in this module opens a file for writing. The server would drop a
        tool without it anyway (no write tools are declared), which is the
        conservative default working in the right direction.

        The root *names* appear in the descriptions so the model can say
        "your notes folder" — a label, never a path, and never something the
        server may treat as a guarantee.
        """
        where = ", ".join(_display_name(_label_text(r.label)) for r in self._roots)
        return [
            {
                "name": "fs_list",
                "description": (
                    f"List the files and folders inside {where} on this machine. "
                    "`path` is relative to the folder root; omit it for the top level."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Relative directory, e.g. 'projects/2026'. Optional.",
                        }
                    },
                },
                "annotations": {"readOnlyHint": True},
            },
            {
                "name": "fs_read",
                "description": (
                    f"Read one text file from {where} on this machine. "
                    "`path` is relative to the folder root."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Relative file path, e.g. 'projects/2026/plan.md'.",
                        }
                    },
                    "required": ["path"],
                },
                "annotations": {"readOnlyHint": True},
            },
            {
                "name": "fs_grep",
                "description": (
                    f"Search {where} on this machine for a literal phrase, "
                    "case-insensitively, and return the matching lines with a little "
                    "context. The search runs on the machine — only the matches travel."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Literal text to look for."},
                        "path": {
                            "type": "string",
                            "description": "Relative directory to search under. Optional.",
                        },
                    },
                    "required": ["query"],
                },
                "annotations": {"readOnlyHint": True},
            },
        ]

    # -- dispatch ------------------------------------------------------

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Run one tool. Returns ``(text, is_error)``.

        Never raises for an ordinary refusal or an OS error: both are
        answers, and an exception here would leave the server's call to time
        out twenty seconds later with no reason attached.
        """
        try:
            if name == "fs_list":
                text = self._list(_text_arg(arguments, "path", MAX_PATH_CHARS))
            elif name == "fs_read":
                text = self._read(_text_arg(arguments, "path", MAX_PATH_CHARS))
            elif name == "fs_grep":
                text = self._grep(
                    _text_arg(arguments, "query", MAX_QUERY_CHARS),
                    _text_arg(arguments, "path", MAX_PATH_CHARS),
                )
            else:
                return f"No such tool: {name}.", True
        except PathRefused as exc:
            return str(exc), True
        except OSError as exc:
            # Errno text, not the path: the same oracle argument as
            # ``PathRefused``.
            return f"Couldn't read that: {exc.strerror or 'I/O error'}.", True
        # The listing and the search leave out names they cannot show (and
        # count them); what is left is a label the caller chose, such as a
        # folder reached through a link with an unshowable name. Escaping it
        # keeps the answer deliverable rather than failing the whole call.
        if not _showable(text):
            text = text.encode("utf-8", errors="backslashreplace").decode("utf-8")
        return text, False

    # -- resolution ----------------------------------------------------

    def _resolve(self, relative: str) -> Path:
        r"""Resolve ``relative`` inside exactly one root, or refuse.

        The order is the point. An absolute path is refused *before*
        resolution rather than joined (``Path("/a") / "/etc/passwd"`` is
        ``/etc/passwd`` — the join silently discards the root), and the
        containment check runs on the ``realpath`` so a symlink is followed
        first and judged second.

        The argument is decoded from its displayed form first (#552):
        results show names escaped, so the path a caller copies back
        carries those escapes, and decoding before ``Path`` also keeps an
        escape's backslash from being read as a separator on Windows.
        A decoded NUL is refused here because the raw-argument check in
        ``_text_arg`` cannot see one spelled ``\\u0000``.

        On Windows the raw argument is also judged as a Windows path
        before any decoding, so a UNC, drive or root-relative path is
        refused as absolute instead of being collapsed into a relative
        one by unescaping or by stripping its leading separator. Two
        further readings are then tried in order, because neither global
        decoding nor a raw split can read every copied-back form: the
        escape-aware segment split (native separators, ``\\u`` escapes
        inside segments decoded) for a path joined with Windows
        separators around a displayed filename, and the raw split for a
        native path whose segments are meant literally. A candidate
        whose decoded segment contains a NUL is skipped rather than
        tried, so the literal reading can still resolve.
        """
        if os.name == "nt":
            # A shown drive/UNC root label (for example "C:/plan.md" copied
            # from a header) is not an absolute path to refuse: it names the
            # shared drive root itself. Strip that exact shown prefix and
            # resolve the rest inside that root only, with the same
            # containment check as every other candidate. Any other
            # drive/UNC/rooted form falls through to the refusal below.
            shown_match = _shown_root_match(relative, self._roots)
            if shown_match is not None:
                shown_root, rest = shown_match
                if rest in ("", "."):
                    return shown_root.path.resolve(strict=True)
                rest_candidates: list[Path] = []
                decoded_rest = _unescape_name(rest)
                saw_nul_rest = "\x00" in decoded_rest
                has_u = _has_canonical_u_escape(rest)
                rest_readings = [_windows_display_parts(rest)]
                if not PureWindowsPath(rest).root and not has_u:
                    # Literal-segment fallback for native backslash-separated
                    # paths that contain no canonical \u display escape. A path
                    # with a \u escape is ambiguous (display-escaped control
                    # char vs. separator plus literal uXXXX name), so do not
                    # fall back to literal segments that could expose an
                    # unrelated file.
                    rest_readings.append(_windows_parts(rest))
                # When a \u escape is present, the escape-aware segment reading
                # is the only candidate. The whole-string decode is NOT a
                # fallback: it collapses a native separator plus an escaped
                # name ("sub\\\\u200ealone.md") into a literal "u200ealone.md"
                # segment, so a missing escaped file would silently open the
                # unrelated literal file instead of being refused.
                if has_u:
                    for rest_reading in rest_readings:
                        if not rest_reading or any("\x00" in part for part in rest_reading):
                            continue
                        native_rest = Path(*rest_reading)
                        if native_rest not in rest_candidates:
                            rest_candidates.append(native_rest)
                else:
                    if not saw_nul_rest:
                        rest_candidates.append(Path(decoded_rest))
                    for rest_reading in rest_readings:
                        if not rest_reading or any("\x00" in part for part in rest_reading):
                            continue
                        native_rest = Path(*rest_reading)
                        if native_rest not in rest_candidates:
                            rest_candidates.append(native_rest)
                for rest_candidate in rest_candidates:
                    if (
                        rest_candidate.is_absolute()
                        or getattr(rest_candidate, "drive", "")
                        or getattr(rest_candidate, "root", "")
                    ):
                        continue
                    try:
                        real = (shown_root.path / rest_candidate).resolve(strict=True)
                    except (OSError, RuntimeError):
                        continue
                    if _is_within(real, shown_root.path):
                        return real
                if saw_nul_rest:
                    raise PathRefused("`path` must not contain a NUL character.")
                raise PathRefused("That path isn't inside the folder you shared, or doesn't exist.")
        if os.name == "nt" and _windows_absolute(relative):
            raise PathRefused(
                "Paths must be relative to the shared folder — absolute paths aren't allowed."
            )
        decoded = _unescape_name(relative)
        saw_nul = "\x00" in decoded
        candidates: list[Path] = []
        has_u = os.name == "nt" and _has_canonical_u_escape(relative)
        if os.name == "nt":
            part_readings = [_windows_display_parts(relative)]
            # The raw split strips a leading root separator, so it is only a
            # valid reading for a path that had no Windows root to begin with.
            # A rooted display path admitted above must not fall through to
            # the literal segments it would expose. A path with a canonical
            # \u display escape is ambiguous (display-escaped control char
            # vs. separator plus literal uXXXX name), so do not fall back to
            # literal segments that could expose an unrelated file.
            if not PureWindowsPath(relative).root and not has_u:
                part_readings.append(_windows_parts(relative))
            # When a \u escape is present, the escape-aware segment reading
            # is the only candidate. The whole-string decode is NOT a
            # fallback: it collapses a native separator plus an escaped
            # name ("sub\\\\u200ealone.md") into a literal "u200ealone.md"
            # segment, so a missing escaped file would silently open the
            # unrelated literal file instead of being refused.
            if has_u:
                for parts in part_readings:
                    if not parts or any("\x00" in part for part in parts):
                        continue
                    native = Path(*parts)
                    if native not in candidates:
                        candidates.append(native)
            else:
                if not saw_nul:
                    candidates.append(Path(decoded))
                for parts in part_readings:
                    if not parts or any("\x00" in part for part in parts):
                        continue
                    native = Path(*parts)
                    if native not in candidates:
                        candidates.append(native)
        elif not saw_nul:
            candidates.append(Path(decoded))
        for candidate in candidates:
            if candidate.is_absolute() or (os.name == "nt" and (candidate.drive or candidate.root)):
                raise PathRefused(
                    "Paths must be relative to the shared folder — absolute paths aren't allowed."
                )
            for root, rest in self._candidates(candidate):
                try:
                    real = (root.path / rest).resolve(strict=True)
                except (OSError, RuntimeError):
                    # Missing, or a symlink loop. Try the next root; if none
                    # matches, the refusal below is deliberately the same one an
                    # out-of-root path gets, so "does this file exist" cannot be
                    # answered for anything outside the grant.
                    continue
                if _is_within(real, root.path):
                    return real
        if saw_nul:
            raise PathRefused("`path` must not contain a NUL character.")
        raise PathRefused("That path isn't inside the folder you shared, or doesn't exist.")

    def _candidates(self, relative: Path) -> Iterator[tuple[_ResolvedRoot, Path]]:
        """``(root, path-within-root)`` pairs to try, in order.

        With one root there is one answer. With several, results are labelled
        ``<root-name>/<rest>`` (see :meth:`_label_for`), so a path the model
        read off a previous result starts with a root's own name — try that
        reading first, then fall back to treating the whole thing as relative
        to each root in turn. Without the first reading, ``notes/plan.md``
        would resolve as ``<notes-root>/notes/plan.md`` and a file the model
        had just been shown would come back "not found".
        """
        parts = relative.parts
        if len(self._roots) > 1 and parts:
            for root in self._roots:
                if parts[0] == root.label:
                    yield root, Path(*parts[1:]) if len(parts) > 1 else Path()
        for root in self._roots:
            yield root, relative

    def _contained(self, path: Path) -> Path | None:
        """``path`` re-resolved, if it is still inside a granted root.

        The containment check every *opening* path goes through, not only the
        one a caller named. ``_resolve`` covers an argument; this covers a
        candidate the provider found for itself — which is how ``fs_grep``
        reaches a file, and a walked candidate can be a symlink whose target
        is outside the grant even though the link itself sits inside it
        (``os.walk(followlinks=False)`` stops a symlinked *directory* being
        descended and says nothing about a symlinked file).

        This is a check on a pathname, so it is only half of the guard: what
        it returns is then opened through :func:`_open_file` and friends,
        which re-bind the open to the object that was checked.
        """
        try:
            real = path.resolve(strict=True)
        except (OSError, RuntimeError):
            return None
        return real if any(_is_within(real, r.path) for r in self._roots) else None

    def _root_for(self, real: Path) -> Path:
        for root in self._roots:
            if _is_within(real, root.path):
                return root.path
        raise PathRefused(_OUTSIDE)

    def _has_secret_part(self, real: Path) -> bool:
        """Whether any component of ``real`` below its root is a secret name.

        Only parts below the declared root count, so a root that is itself
        a folder named ``.ssh`` is not refused for its own name. The most
        specific matching root wins: an inner declared root nested inside
        an outer one is judged from the inner root, whatever their order.
        Skipped entirely when secret files are allowed.
        """
        if self._allow_secret_files:
            return False
        matching = [r for r in self._roots if _is_within(real, r.path)]
        if not matching:
            raise PathRefused(_OUTSIDE)
        root = max(matching, key=lambda r: len(r.path.parts))
        rel = real.relative_to(root.path)
        return any(_is_secret_name(part) for part in rel.parts)

    def _is_declared_root(self, real: Path) -> bool:
        """Whether ``real`` is itself one of the folders the user declared.

        A folder with a secret-looking name (``.ssh``, ``.aws``) is still
        listed when it is an explicitly declared root, because the user named
        it on purpose: its contents are judged against the most specific root
        by :meth:`_has_secret_part`, so ordinary files inside it stay readable
        and only genuinely secret files inside it stay refused.
        """
        return any(_is_within(real, root.path) and real == root.path for root in self._roots)

    def _contains_declared_root(self, real: Path) -> bool:
        """Whether a declared root sits somewhere under ``real``.

        A secret-named folder that is not itself declared can still hold an
        explicitly declared root deeper down (for example ``.ssh`` containing
        the declared ``.ssh/config.d``). The walk must descend through such a
        folder to reach that root, while still never descending into a secret
        folder that holds no declared root.
        """
        return any(_is_within(root.path, real) and root.path != real for root in self._roots)

    def _inside_secret_ancestor(self, real: Path) -> bool:
        """Whether ``real`` sits under a secret-named component below its root.

        The most specific declared root wins, so a folder the user declared is
        never an "ancestor secret" for its own contents. When this is true the
        walk must not crawl the folder's unrelated siblings: only entries that
        lead to a declared root may be descended, so an excluded secret subtree
        cannot drain the grep budget or be reported unreadable.
        """
        matching = [r for r in self._roots if _is_within(real, r.path)]
        if not matching:
            return False
        root = max(matching, key=lambda r: len(r.path.parts))
        if real == root.path:
            return False
        rel = real.relative_to(root.path)
        # The folder's own name counts when it is below the root: scanning the
        # contents of a secret-named folder must not crawl its siblings.
        return any(_is_secret_name(part) for part in rel.parts)

    def _refuse_secret(self, real: Path) -> None:
        """Refuse ``real`` if it names a secret file or sits under one."""
        if self._has_secret_part(real):
            raise PathRefused(_SECRET_REFUSAL)

    def _label_for(self, path: Path) -> str:
        """``root-name/relative/path`` — how a result names a file.

        Rooted at the folder's own name rather than at an absolute path so a
        result never ships the user's home directory to the server.
        """
        for root in self._roots:
            if _is_within(path, root.path):
                rel = path.relative_to(root.path)
                rel_text = rel.as_posix()
                shown_label = _label_text(root.label)
                rendered = f"{shown_label}/{rel_text}" if rel_text != "." else shown_label
                return _display_name(rendered)
        return _display_name(path.name)

    # -- tools ---------------------------------------------------------

    def _list(self, relative: str) -> str:
        if not relative and len(self._roots) > 1:
            # More than one ``--root``: the top level is the set of shared
            # folders, not the first one. Falling through to ``_roots[0]``
            # would make the second folder reachable only by a name the
            # model was never shown.
            names = "\n".join(f"{_display_name(_label_text(r.label))}/" for r in self._roots)
            return f"Shared folders:\n{names}"
        target = self._resolve(relative) if relative else self._roots[0].path
        self._refuse_secret(target)
        if not target.is_dir():
            raise PathRefused("That isn't a folder.")
        root = self._root_for(target)
        rows: list[str] = []
        truncated = False
        unshowable = 0
        probes = 0
        entries = sorted(
            _scan_dir(root, target, secret_check=self._has_secret_part),
            key=lambda e: (not e[1], e[0].lower()),
        )
        for name, entry_is_dir in entries:
            if name in IGNORED_NAMES:
                continue
            if not _showable(name):
                unshowable += 1
                continue
            # Once the cap is reached the listing is truncated, but we still have to
            # tell a genuinely hidden leftover (a secret file, a secret-named
            # folder that is not a declared root, or a symlink to one) apart
            # from a declared root that would still be shown: dropping the
            # latter silently or truncating on the former would both be wrong.
            # Each leftover is probed (within a bounded budget) to tell a
            # genuinely hidden entry (a secret file, a symlink to a secret,
            # or a broken link) from one that would still be shown, and a
            # permission error on that probe skips it rather than aborting
            # the listing.
            if len(rows) >= MAX_LIST_ENTRIES:
                # Once truncation is established, only keep counting unshowable
                # names; do not probe any further entries on disk.
                if truncated:
                    continue
                if self._allow_secret_files:
                    truncated = True
                    continue
                if probes >= MAX_LIST_ENTRIES:
                    # The probe budget is spent, so this entry was never
                    # evaluated. Decide from its name alone, with no further
                    # filesystem probes: a non-secret name could be an
                    # ordinary entry that would be shown, and a secret-named
                    # folder could be a declared root (or a symlink to one),
                    # so either sets truncated rather than silently omitting
                    # a showable entry. A secret-named file can be neither
                    # (roots are folders), and unshowable or ignored names
                    # never reach here, so trailing excluded secrets alone
                    # still do not fake truncation.
                    if not _is_secret_name(name) or entry_is_dir:
                        truncated = True
                    continue
                probes += 1
                try:
                    probe = self._contained(target / name)
                except OSError:
                    probe = None
                if probe is None:
                    continue
                if _is_secret_name(name):
                    if self._is_declared_root(probe):
                        truncated = True
                elif not self._has_secret_part(probe):
                    truncated = True
                continue
            # A listing names a symlink's target as if it were a file here,
            # and ``stat()`` follows the link — so an outward link would
            # publish an external file's existence and size. Same containment
            # rule as everything else, applied before the name is printed;
            # the size then comes from the object the checked name still
            # points at, not from a second lookup by pathname.
            real = self._contained(target / name)
            if real is None:
                continue
            # A secret name is hidden by default, but a folder the user
            # declared explicitly stays: its own contents are judged by
            # _has_secret_part below, so ordinary files are still shown and
            # secret files inside it are still refused. An ordinary secret
            # file is refused here, and a secret-named folder that is not a
            # declared root is refused as a whole.
            if (
                not self._allow_secret_files
                and _is_secret_name(name)
                and not self._is_declared_root(real)
            ):
                continue
            if self._has_secret_part(real):
                continue
            try:
                info = _lstat_within(self._root_for(real), real, secret_check=self._has_secret_part)
            except PathRefused:
                # Replaced by a link between the check and the stat: not
                # listed, like any other entry outside the grant.
                continue
            shown = _display_name(name)
            if stat.S_ISDIR(info.st_mode):
                rows.append(f"{shown}/")
            elif stat.S_ISREG(info.st_mode):
                rows.append(f"{shown} ({info.st_size} bytes)")
            # Anything else (fifo, socket, device) is simply not listed:
            # naming it invites the model to read it, and it cannot.
        hidden = (
            f"…[{unshowable} {'entry has a name' if unshowable == 1 else 'entries have names'} "
            "that can't be shown as text, so left out]"
            if unshowable
            else ""
        )
        if not rows:
            if hidden:
                return f"{self._label_for(target)} has nothing to show.\n{hidden}"
            return f"{self._label_for(target)} is empty."
        body = "\n".join(rows)
        if truncated:
            body += f"\n…[truncated: more than {MAX_LIST_ENTRIES} entries; narrow the path]"
        if hidden:
            body += f"\n{hidden}"
        return f"{self._label_for(target)}:\n{body}"

    def _read(self, relative: str) -> str:
        if not relative:
            raise PathRefused("Which file? `path` is required.")
        target = self._resolve(relative)
        self._refuse_secret(target)
        with _open_file(self._root_for(target), target, secret_check=self._has_secret_part) as fh:
            if _is_binary(fh, target):
                raise PathRefused("That file is binary — there's no text to read.")
            text = _read_capped(fh)
        return f"{self._label_for(target)}:\n{text}"

    def _walk(self, start: Path, budget: _GrepBudget) -> Iterator[Path]:
        """Yield candidate files under ``start``, ignoring the usual noise.

        Every yielded file and every subfolder spends one of ``budget``'s
        entries; :meth:`_read_dir` debits each entry it reads, including the
        ones it skips for secrecy, so a folder larger than the allowance is
        cut and ``budget.exhausted`` is set before the walk stops, letting the
        caller tell a search that ran out of walk from one that finished. A
        folder that cannot be listed is counted in ``budget.unreadable`` rather
        than skipped in silence.

        Order is depth-first, files before subfolders, each sorted by name —
        but only within the slice :meth:`_read_dir` read, which is at most the
        remaining allowance plus one. A folder larger than the allowance is
        therefore cut at whatever the OS listed first, not at the first names
        alphabetically; sorting it all would mean reading it all.

        Symlinked folders are neither descended nor yielded (the old
        ``os.walk(followlinks=False)`` behaviour): a cycle would make the
        search unbounded. A symlinked *file* is yielded, and the caller puts
        every candidate through :meth:`_contained` before opening it.
        """
        pending = [start]
        while pending:
            if budget.exhausted:
                return
            dirpath = pending.pop()
            listing = self._read_dir(dirpath, budget)
            files = sorted(name for name, kind in listing if kind == "file")
            for filename in files:
                yield dirpath / filename
            subdirs = sorted(name for name, kind in listing if kind != "file")
            if budget.exhausted:
                return
            descend = {name for name, kind in listing if kind == "dir"}
            pending.extend(dirpath / d for d in reversed(subdirs) if d in descend)

    def _secret_ancestor_children(
        self, dirpath: Path, budget: _GrepBudget
    ) -> list[tuple[str, str]]:
        """Direct child folders of ``dirpath`` that lead to a declared root.

        When ``dirpath`` sits inside an undeclared secret-named ancestor,
        every ordinary sibling inside it is excluded. Stepping straight to the
        child names derived from ``self._roots`` avoids ``os.scandir`` over
        unrelated siblings while keeping traversal toward nested declared roots
        bounded by ``budget``.
        """
        child_names: list[str] = []
        seen: set[str] = set()
        for root in self._roots:
            if _is_within(root.path, dirpath) and root.path != dirpath:
                child_name = root.path.relative_to(dirpath).parts[0]
                if child_name not in seen and child_name not in IGNORED_NAMES:
                    seen.add(child_name)
                    child_names.append(child_name)
        listing: list[tuple[str, str]] = []
        for child_name in child_names:
            try:
                st = (dirpath / child_name).lstat()
            except OSError:
                budget.unreadable += 1
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            budget.entries_left -= 1
            if budget.entries_left < 0:
                budget.exhausted = True
                break
            listing.append((child_name, "dir"))
        return listing

    def _read_dir(self, dirpath: Path, budget: _GrepBudget) -> list[tuple[str, str]]:
        """At most ``entries_left + 1`` ``(name, kind)`` pairs from ``dirpath``.

        ``kind`` is ``"dir"``, ``"link-dir"`` (a symlinked folder, never
        descended) or ``"file"``. Ignored names are dropped as they are read
        and cost nothing; there are only a handful of them, so they cannot
        stretch the read. Every other entry, shown or skipped for being a
        secret name, spends one entry of the shared budget: a secret name
        matches unbounded patterns (every ``*.pem`` in a folder, say), so it
        must not be free. Running out of budget stops the read, marks the
        search exhausted, and lets the walk stop, unless secret files are
        allowed. A listing that fails part way keeps what it read and counts
        the folder as unreadable.
        """
        if not self._allow_secret_files and self._inside_secret_ancestor(dirpath):
            return self._secret_ancestor_children(dirpath, budget)
        listing: list[tuple[str, str]] = []
        try:
            with os.scandir(dirpath) as it:
                for entry in it:
                    if entry.name in IGNORED_NAMES:
                        continue
                    if not self._allow_secret_files and _is_secret_name(entry.name):
                        # A secret name matches unbounded patterns (every
                        # ``*.pem`` in a folder, say), so it must not be free:
                        # it spends the same entry allowance as a shown entry.
                        # But a folder the user declared explicitly is still
                        # walked, so scoped searches reach ordinary files under
                        # a secret-named nested root; only genuinely secret
                        # files inside it stay refused by _has_secret_part.
                        budget.entries_left -= 1
                        if budget.entries_left < 0:
                            budget.exhausted = True
                            break
                        if entry.is_dir() and not entry.is_symlink():
                            candidate = (dirpath / entry.name).resolve(strict=False)
                            # Keep a secret-named folder when it is a declared
                            # root or holds one, so a scoped search reaches the
                            # roots nested beneath a secret-named ancestor.
                            if self._is_declared_root(candidate) or self._contains_declared_root(
                                candidate
                            ):
                                listing.append((entry.name, "dir"))
                            continue
                        continue
                    if entry.is_dir():
                        kind = "link-dir" if entry.is_symlink() else "dir"
                    else:
                        kind = "file"
                    # Debit before appending so the walk never yields past the
                    # entry cap: the entry that would exceed the budget is not
                    # listed (and not searched), and marks the search exhausted.
                    budget.entries_left -= 1
                    if budget.entries_left < 0:
                        budget.exhausted = True
                        break
                    listing.append((entry.name, kind))
        except OSError:
            budget.unreadable += 1
        return listing

    def _walk_all(self, starts: Sequence[Path], budget: _GrepBudget) -> Iterator[Path]:
        """:meth:`_walk` over several trees, sharing one budget."""
        for start in starts:
            yield from self._walk(start, budget)
            if budget.exhausted:
                return

    @staticmethod
    def _match_span(line: str, lowered_needle: str) -> tuple[int, int] | None:
        """``(start, end)`` of the first match in ``line``, in original indexes.

        The search runs on ``line.lower()``, whose indexes are not the
        line's: lowercasing can expand a character (U+0130 becomes two
        code points), shifting every later offset. So the lowered string
        is built character by character with a map back to the index of
        the character each lowered code point came from, and the match is
        translated through it. The lowered text itself is the ordinary
        whole-string ``lower()``, so context-sensitive mappings (final
        sigma) still match exactly as the caller's own search does; only
        the per-character lengths are borrowed for the map.
        """
        offsets: list[int] = []
        for original_index, char in enumerate(line):
            offsets.extend([original_index] * len(char.lower()))
        lowered_line = line.lower()
        if len(offsets) != len(lowered_line):
            # Lowercase expansion is per character in Python (the one
            # context-sensitive mapping, final sigma, is one-to-one), so
            # the lengths agree; if a future mapping broke that, clamp the
            # translated span into the line instead of indexing past it.
            at = lowered_line.find(lowered_needle)
            if at < 0:
                return None
            last = min(at + len(lowered_needle) - 1, len(offsets) - 1)
            return offsets[min(at, last)], offsets[last] + 1
        at = lowered_line.find(lowered_needle)
        if at < 0:
            return None
        return offsets[at], offsets[at + len(lowered_needle) - 1] + 1

    @staticmethod
    def _grep_snippet(line: str, lowered_needle: str) -> str:
        """A bounded window of ``line`` around the match, match always included (#551).

        The window is centred on the match and widened to
        ``GREP_SNIPPET_CHARS`` where the line allows, but never narrower
        than the match itself: a query near ``MAX_QUERY_CHARS`` is shown
        whole, markers and all, rather than clipped to the window. The
        match span is mapped back to original indexes first (#551), and
        an ellipsis only ever replaces a context character or is added
        outside the window, so it cannot eat the first or last character
        of the matched text. A short line is returned whole (stripped),
        as before.
        """
        stripped = line.strip()
        budget = GREP_SNIPPET_CHARS
        span = FilesystemProvider._match_span(line, lowered_needle)
        if span is None:
            return stripped[:budget]
        # Map the span from the unstripped line onto the stripped one.
        offset = len(line) - len(line.lstrip())
        at = max(span[0] - offset, 0)
        span_len = span[1] - span[0]
        window_len = max(budget, span_len)
        if len(stripped) <= window_len:
            return stripped
        start = max(0, min(at - (window_len - span_len) // 2, len(stripped) - window_len))
        end = start + window_len
        window = stripped[start:end]
        if start > 0:
            window = "…" + window[1:] if start < at else "…" + window
        if end < len(stripped):
            window = window[:-1] + "…" if end > at + span_len else window + "…"
        return window

    def _grep(self, query: str, relative: str) -> str:
        needle = query.strip()
        if not needle:
            raise PathRefused("What should I search for? `query` is required.")
        if relative:
            start = self._resolve(relative)
            self._refuse_secret(start)
            if not start.is_dir():
                raise PathRefused("That isn't a folder.")
            starts: tuple[Path, ...] = (start,)
        else:
            # No path given means "everywhere I can see", which with several
            # ``--root``s is all of them — searching only the first would
            # answer "no matches" about a folder it never opened.
            starts = self.roots
        lowered = needle.lower()
        hits: list[str] = []
        match_count = 0
        output_stopped = False
        budget = _GrepBudget()
        cut_files: list[str] = []
        for candidate in self._walk_all(starts, budget):
            if match_count >= MAX_GREP_MATCHES or output_stopped:
                break
            # Containment, before anything is opened. A walked candidate is a
            # path this provider chose, not one the caller named, so it has
            # had no realpath check yet — and a symlink inside a shared root
            # pointing at a readable file outside it is exactly how a search
            # would otherwise return content the user never granted.
            real = self._contained(candidate)
            if real is None or real.suffix.lower() in BINARY_SUFFIXES:
                continue
            # A symlinked file with an innocent name can still resolve to a
            # secret file inside the root, so the candidate is judged on its
            # resolved parts below the root, not only on the name walked to.
            if self._has_secret_part(real):
                continue
            label = self._label_for(real)
            if not _showable(label):
                # A hit here could not be named in the answer, so it is not
                # searched; it counts as unread, and costs no file allowance.
                budget.unreadable += 1
                continue
            if budget.files_left <= 0:
                budget.exhausted = True
                break
            try:
                fh = _open_file(self._root_for(real), real, secret_check=self._has_secret_part)
            except (OSError, PathRefused):
                # One unreadable, non-regular or just-replaced file does not
                # fail a search over a folder, and costs nothing against the
                # file allowance: only an open that succeeded is spent.
                # MAX_GREP_ENTRIES already bounds how many attempts there are.
                # It is still part of the folder left unsearched, so say so.
                budget.unreadable += 1
                continue
            budget.files_left -= 1
            try:
                with fh:
                    if _is_binary(fh, real):
                        continue
                    content, truncated = _read_capped_info(fh)
            except OSError:
                budget.unreadable += 1
                continue
            if truncated:
                cut_files.append(label)
            file_lines = content.splitlines()
            lowered_lines = [line.lower() for line in file_lines]
            is_match = [lowered in lowered_line for lowered_line in lowered_lines]
            # Matches are counted separately from context (#550): the match
            # cap bounds matching lines, context is only a non-matching
            # neighbour deduplicated per file, and the output cap is a
            # hard bound on lines shown. A matching neighbour is shown as
            # a match in its own turn (if the caps allow), never as
            # context, so no matching line past either cap is displayed.
            shown: set[int] = set()
            for index, matched in enumerate(is_match):
                if not matched:
                    continue
                if match_count >= MAX_GREP_MATCHES:
                    break
                if len(hits) >= MAX_GREP_OUTPUT_LINES:
                    output_stopped = True
                    break
                match_count += 1
                neighbours: list[int] = []
                if index > 0 and not is_match[index - 1]:
                    neighbours.append(index - 1)
                neighbours.append(index)
                if index + 1 < len(file_lines) and not is_match[index + 1]:
                    neighbours.append(index + 1)
                for position, shown_index in enumerate(neighbours):
                    if shown_index in shown:
                        continue
                    # Reserve the last output slot for this match itself:
                    # a before-context line (position 0, when present) is
                    # only shown if a slot remains after it for the match.
                    # An after-context line comes after the match, so it
                    # may take that last slot itself.
                    if (
                        shown_index != index
                        and position == 0
                        and len(hits) + 1 >= MAX_GREP_OUTPUT_LINES
                    ):
                        continue
                    if shown_index != index and len(hits) >= MAX_GREP_OUTPUT_LINES:
                        continue
                    shown.add(shown_index)
                    if shown_index == index:
                        snippet = self._grep_snippet(file_lines[index], lowered)
                    else:
                        snippet = file_lines[shown_index].strip()[:GREP_SNIPPET_CHARS]
                    hits.append(f"{label}:{shown_index + 1}: {snippet}")
        notes = self._grep_notes(budget, cut_files)
        if not hits:
            if notes:
                return f"No matches for {needle!r} in the part that was searched.\n{notes}"
            return f"No matches for {needle!r}."
        body = "\n".join(hits)
        if match_count >= MAX_GREP_MATCHES:
            body += f"\n…[stopped at {MAX_GREP_MATCHES} matches; narrow the search]"
        elif output_stopped:
            noun = "line" if MAX_GREP_OUTPUT_LINES == 1 else "lines"
            body += f"\n…[stopped at {MAX_GREP_OUTPUT_LINES} output {noun}; narrow the search]"
        return f"{body}\n{notes}" if notes else body

    @staticmethod
    def _grep_notes(budget: _GrepBudget, cut_files: list[str]) -> str:
        """The partial-result notices: nothing when the search was complete."""
        notes: list[str] = []
        if budget.exhausted:
            notes.append(
                f"…[search incomplete: stopped after {MAX_GREP_FILES} files opened or "
                f"{MAX_GREP_ENTRIES} entries seen, so later files were not searched; "
                "narrow the path]"
            )
        if budget.unreadable:
            # A count, never names: an item that failed may be one the caller
            # never got to see, and the notice must not become an oracle.
            items = "item" if budget.unreadable == 1 else "items"
            notes.append(
                f"…[search incomplete: {budget.unreadable} {items} in the folder could not be "
                "read, so a match there would not show]"
            )
        if cut_files:
            shown = ", ".join(cut_files[:5])
            more = f" and {len(cut_files) - 5} more" if len(cut_files) > 5 else ""
            notes.append(
                f"…[search incomplete: only the first {MAX_READ_BYTES} bytes of {shown}{more} "
                "were searched]"
            )
        return "\n".join(notes)


__all__ = [
    "BINARY_SUFFIXES",
    "GREP_SNIPPET_CHARS",
    "IGNORED_NAMES",
    "MAX_GREP_ENTRIES",
    "MAX_GREP_FILES",
    "MAX_GREP_MATCHES",
    "MAX_GREP_OUTPUT_LINES",
    "MAX_LIST_ENTRIES",
    "MAX_PATH_CHARS",
    "MAX_QUERY_CHARS",
    "MAX_READ_BYTES",
    "SECRET_NAMES",
    "SECRET_SUFFIXES",
    "FilesystemProvider",
    "PathRefused",
]
