"""Pictures in a note body: finding local references and pointing them at uploads.

Pure text work, no I/O, so ``notes create --image`` / ``notes edit --image`` can read the
files and talk to the server in ``cli.py`` and leave the rewriting here, where it is tested
on its own.

A note shows a picture written as ``![alt](/artifacts/<id>/raw)``. A draft written
elsewhere refers to the same picture by its file: a markdown image whose target is a local
path (``![alt](attachments/chart.svg)``), or an Obsidian embed (``![[chart.svg]]``,
``![[chart.svg|alt]]``, ``![[chart.svg|300]]``). :func:`rewrite` replaces every reference
whose file name matches an uploaded file, and leaves everything else exactly as written.

Two uploads can share a file name (``charts/summary.png`` and ``exports/summary.png``).
A reference with a directory resolves against the uploads' own paths; a bare name that
matches more than one upload is ambiguous, so it is left alone and reported in
:attr:`Rewrite.ambiguous` rather than silently pointed at the wrong picture.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote

#: ``![[target]]`` or ``![[target|label]]``. ``target`` may carry a ``#heading`` part,
#: which never applies to a picture and is dropped with it.
_EMBED = re.compile(r"!\[\[([^\]|\n]+?)(?:\|([^\]\n]*))?\]\]")

#: ``![alt](target)`` or ``![alt](target "title")``, with an optional ``<...>`` around a
#: target holding spaces. Only a target with no scheme and no leading ``/`` is local.
_IMAGE = re.compile(
    r"!\[(?P<alt>(?:\\.|[^\]\\\n])*)\]"
    r"\(\s*(?P<target><[^>\n]+>|(?:[^\s()\\]|\\.|\([^\s()]*\))+)"
    r"(?P<title>\s+\"[^\"\n]*\")?\s*\)"
)

#: Fenced blocks (closed by the same fence, or running to the end) and inline code spans.
#: A reference inside code is an example, so :func:`rewrite` leaves it alone.
_FENCE = re.compile(
    r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z)", re.MULTILINE | re.DOTALL
)
#: A code span never crosses a blank line (a paragraph break ends it).
_INLINE_CODE = re.compile(r"(`+)(?!`)(?:(?!\n[ \t]*\n).)+?(?<!`)\1(?!`)", re.DOTALL)

#: An Obsidian embed's ``|300`` or ``|300x200`` is a display size, not alt text.
_SIZE = re.compile(r"\d+(?:x\d+)?")

_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


@dataclass(frozen=True)
class Uploaded:
    """One local picture after upload: its file name and the link that shows it.

    ``path`` is the local file the user named, when the caller knows it. It lets a
    reference that carries a directory pick between uploads sharing a file name.
    """

    filename: str
    artifact_id: str
    path: str | None = None

    @property
    def link(self) -> str:
        return f"/artifacts/{self.artifact_id}/raw"


@dataclass(frozen=True)
class Rewrite:
    """What :func:`rewrite` did: the new body, the uploads no reference named, and the
    references left alone because more than one upload could be meant."""

    body: str
    replaced: int
    unreferenced: tuple[Uploaded, ...]
    ambiguous: tuple[str, ...] = ()


def _escape_alt(alt: str) -> str:
    return alt.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _reference_parts(target: str) -> tuple[str, ...] | None:
    """The path parts a local note reference names, or ``None`` for a URL or a site path.

    This parses a note target, not a file path: a URL query or fragment is dropped and
    percent escapes are decoded, because that is how a note writes a link. A raw upload
    path is parsed by :func:`_upload_parts` instead.
    """
    target = target.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1]
    if not target or target.startswith(("/", "#")) or _SCHEME.match(target):
        return None
    path = unquote(target.split("#", 1)[0].split("?", 1)[0])
    parts = tuple(
        part for part in PurePosixPath(path.replace("\\", "/")).parts if part and part != "."
    )
    return parts or None


def _key(name: str) -> str:
    # Obsidian resolves an embed by file name, case-insensitively on the platforms most
    # vaults live on; match the same way so ``![[Chart.SVG]]`` finds ``chart.svg``.
    return name.casefold()


def _upload_parts(path: str) -> tuple[str, ...]:
    """The parts of a raw upload path, case-folded.

    This is a local file path, not a URL: nothing is percent-decoded and ``#`` and
    ``?`` are ordinary name characters. A leading ``/`` adds no part and a Windows
    drive stays one, so a relative reference still matches the tail of an absolute
    path.
    """
    return tuple(_key(part) for part in path.replace("\\", "/").split("/") if part and part != ".")


def _resolve(
    by_name: dict[str, list[Uploaded]], parts: tuple[str, ...]
) -> tuple[Uploaded | None, bool]:
    """The upload ``parts`` names, and whether it could mean more than one.

    A name shared by several uploads is decided by path: the reference's parts must be
    the tail of exactly one upload's own path (``charts/summary.png`` picks the upload
    from ``charts/``). With no such single match the reference is ambiguous.
    """
    candidates = by_name.get(_key(parts[-1]))
    if not candidates:
        return None, False
    if len(candidates) == 1:
        return candidates[0], False
    wanted = tuple(_key(part) for part in parts)
    if len(wanted) > 1:
        matches = [
            u for u in candidates if _upload_parts(u.path or u.filename)[-len(wanted) :] == wanted
        ]
        if len(matches) == 1:
            return matches[0], False
    return None, True


def _escaped(text: str, position: int) -> bool:
    """Whether the character at ``position`` follows an odd run of backslashes."""
    run = 0
    while position - run > 0 and text[position - run - 1] == "\\":
        run += 1
    return run % 2 == 1


def _code_spans(text: str) -> list[tuple[int, int]]:
    spans = [m.span() for m in _FENCE.finditer(text)]
    rest = _FENCE.sub(lambda m: " " * len(m.group(0)), text)
    # An escaped backtick opens no span; look again one character on.
    position = 0
    while (match := _INLINE_CODE.search(rest, position)) is not None:
        if _escaped(rest, match.start()):
            position = match.start() + 1
            continue
        spans.append(match.span())
        position = match.end()
    return spans


def _skip(match: re.Match[str], code: list[tuple[int, int]]) -> bool:
    """A match inside code, or after an escaping backslash, is text, not a picture."""
    return _in_code(match.start(), code) or _escaped(match.string, match.start())


def _in_code(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


def rewrite(body: str, uploads: list[Uploaded]) -> Rewrite:
    """Point every local reference to an uploaded file at its link.

    A markdown image keeps its alt text and title. An embed's label becomes the alt text,
    unless it is a size (``|300``), which is dropped. A reference to a file that was not
    uploaded is left as it is.
    """
    by_name: dict[str, list[Uploaded]] = {}
    for upload in uploads:
        by_name.setdefault(_key(upload.filename), []).append(upload)
    code = _code_spans(body)
    used: set[Uploaded] = set()
    ambiguous: list[str] = []
    count = 0

    def embed(match: re.Match[str]) -> str:
        nonlocal count
        if _skip(match, code):
            return match.group(0)
        target, label = match.group(1), match.group(2)
        parts = _reference_parts(target.split("#", 1)[0])
        upload, unclear = _resolve(by_name, parts) if parts else (None, False)
        if unclear:
            ambiguous.append(target)
            return match.group(0)
        if upload is None:
            return match.group(0)
        alt = "" if label is None or _SIZE.fullmatch(label.strip()) else label.strip()
        used.add(upload)
        count += 1
        return f"![{_escape_alt(alt)}]({upload.link})"

    def image(match: re.Match[str]) -> str:
        nonlocal count
        if _skip(match, code):
            return match.group(0)
        target = match.group("target")
        parts = _reference_parts(target)
        upload, unclear = _resolve(by_name, parts) if parts else (None, False)
        if unclear:
            ambiguous.append(target)
            return match.group(0)
        if upload is None:
            return match.group(0)
        used.add(upload)
        count += 1
        return f"![{match.group('alt')}]({upload.link}{match.group('title') or ''})"

    # Embeds first, then images over the result, each against its own text's code
    # spans: an embed's replacement is a different length, so offsets move.
    out = _EMBED.sub(embed, body)
    code = _code_spans(out)
    out = _IMAGE.sub(image, out)
    missing = tuple(u for u in uploads if u not in used)
    return Rewrite(body=out, replaced=count, unreferenced=missing, ambiguous=tuple(ambiguous))


def append_unreferenced(body: str, uploads: tuple[Uploaded, ...]) -> str:
    """``body`` with a picture line for each upload, each on its own line at the end."""
    if not uploads:
        return body
    lines = "\n\n".join(f"![]({u.link})" for u in uploads)
    stripped = body.rstrip("\n")
    return f"{stripped}\n\n{lines}\n" if stripped else f"{lines}\n"
