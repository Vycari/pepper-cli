"""Pictures in a note body: finding local references and pointing them at uploads.

Pure text work, no I/O, so ``notes create --image`` / ``notes edit --image`` can read the
files and talk to the server in ``cli.py`` and leave the rewriting here, where it is tested
on its own.

A note shows a picture written as ``![alt](/artifacts/<id>/raw)``. A draft written
elsewhere refers to the same picture by its file: a markdown image whose target is a local
path (``![alt](attachments/chart.svg)``), or an Obsidian embed (``![[chart.svg]]``,
``![[chart.svg|alt]]``, ``![[chart.svg|300]]``). :func:`rewrite` replaces every reference
whose file name matches an uploaded file, and leaves everything else exactly as written.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote

#: ``![[target]]`` or ``![[target|label]]``. ``target`` may carry a ``#heading`` part,
#: which never applies to a picture and is dropped with it.
_EMBED = re.compile(r"!\[\[([^\]|\n]+?)(?:\|([^\]\n]*))?\]\]")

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
class _ImageRef:
    r"""One Markdown image: its span, alt text, destination and title.

    ``angle`` is whether the destination was angle-bracketed: a bare destination treats
    ``\(`` and ``\)`` as escapes, an angle-bracketed one (like an embed) treats a backslash
    as a path separator, so ``<images\(1).png>`` names the file ``(1).png``.
    """

    start: int
    end: int
    alt: str
    target: str
    title: str
    angle: bool


def _skip_space(text: str, position: int) -> int:
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def _after_escape(text: str, position: int) -> int | None:
    """The position after a backslash escape, or ``None`` when the backslash escapes nothing."""
    if position + 1 >= len(text) or text[position + 1] == "\n":
        return None
    return position + 2


def _parse_image(text: str, start: int) -> _ImageRef | None:
    """The Markdown image starting at ``start``, or ``None`` when it is not one.

    The destination is scanned, not matched by a regular expression, so it may hold balanced
    parentheses at any depth and backslash escapes. An angle-bracketed destination may also
    hold spaces. A title may use double quotes, single quotes or parentheses.
    """
    position = start + 2
    alt_start = position
    while position < len(text):
        char = text[position]
        if char == "\\":
            after = _after_escape(text, position)
            if after is None:
                return None
            position = after
            continue
        if char == "\n":
            return None
        if char == "]":
            break
        position += 1
    if position >= len(text) or text[position] != "]":
        return None
    alt = text[alt_start:position]
    position += 1
    if position >= len(text) or text[position] != "(":
        return None
    position = _skip_space(text, position + 1)
    dest_start = position
    angle = position < len(text) and text[position] == "<"
    if angle:
        position += 1
        dest_start = position
        while position < len(text):
            char = text[position]
            if char == "\\":
                after = _after_escape(text, position)
                if after is None:
                    return None
                position = after
                continue
            if char in "\n>":
                break
            position += 1
        if position >= len(text) or text[position] != ">":
            return None
        target = text[dest_start:position]
        position += 1
    else:
        depth = 0
        while position < len(text):
            char = text[position]
            if char == "\\":
                after = _after_escape(text, position)
                if after is None:
                    return None
                position = after
                continue
            if char.isspace():
                break
            if char == "(":
                depth += 1
            elif char == ")":
                if depth == 0:
                    break
                depth -= 1
            position += 1
        if depth or position == dest_start:
            return None
        target = text[dest_start:position]
    title_start = position
    position = _skip_space(text, position)
    title = ""
    # A title must be separated from the destination by whitespace. Without it, an
    # angle-bracketed destination would swallow a following quoted title and the rewrite
    # would glue that title onto the artifact link, breaking the saved image.
    if position > title_start and position < len(text) and text[position] in "\"'(":
        quote = text[position]
        close = ")" if quote == "(" else quote
        position += 1
        while position < len(text):
            char = text[position]
            if char == "\\":
                after = _after_escape(text, position)
                if after is None:
                    return None
                position = after
                continue
            if char == "\n":
                return None
            # A parenthesised title holds no unescaped parentheses (CommonMark 6.3), so
            # ``(Q3 (final))`` is not a title at all and the image is left as written.
            if quote == "(" and char == "(":
                return None
            if char == close:
                break
            position += 1
        if position >= len(text) or text[position] != close:
            return None
        position += 1
        title = text[title_start:position]
        position = _skip_space(text, position)
    if position >= len(text) or text[position] != ")":
        return None
    return _ImageRef(
        start=start, end=position + 1, alt=alt, target=target, title=title, angle=angle
    )


def _image_refs(text: str, code: _CodeSpans) -> Iterator[_ImageRef]:
    """Every Markdown image in ``text`` outside code and escapes, in order.

    A match that starts inside code or after an escaping backslash is example text, so only
    its prefix is stepped over: a title in that example may span past a real image further
    along the line, and yielding the whole match would swallow the real one.
    """
    position = 0
    while (start := text.find("![", position)) != -1:
        ref = _parse_image(text, start)
        if ref is None or _escaped(text, ref.start) or code.contains(ref.start):
            position = start + 2
            continue
        yield ref
        position = ref.end


@dataclass(frozen=True)
class Uploaded:
    """One local picture after upload: its file name and the link that shows it."""

    filename: str
    artifact_id: str

    @property
    def link(self) -> str:
        return f"/artifacts/{self.artifact_id}/raw"


@dataclass(frozen=True)
class Rewrite:
    """What :func:`rewrite` did: the new body, and the uploads no reference named."""

    body: str
    replaced: int
    unreferenced: tuple[Uploaded, ...]


def _escape_alt(alt: str) -> str:
    return alt.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _local_name(target: str, *, paren_escapes: bool = False) -> str | None:
    r"""The file name a local image target points at, or ``None`` for a URL or a site path.

    ``paren_escapes`` is set only for a bare Markdown destination, where ``\(`` and ``\)``
    are escapes for a parenthesis in the file name. Everywhere else a backslash is a path
    separator, so a Windows path naming a file that starts with a parenthesis
    (``images\(draft).png``) keeps ``\(`` as the separator before ``(draft).png``. Escapes
    are removed from the target as written, before percent-decoding, so an encoded
    backslash (``%5C``) decodes to a separator and never to a Markdown escape.
    """
    target = target.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1]
    if not target or target.startswith(("/", "#")) or _SCHEME.match(target):
        return None
    raw = target.split("#", 1)[0].split("?", 1)[0]
    if paren_escapes:
        raw = raw.replace("\\(", "(").replace("\\)", ")")
    path = unquote(raw)
    name = PurePosixPath(path.replace("\\", "/")).name
    return name or None


def _key(name: str) -> str:
    # Obsidian resolves an embed by file name, case-insensitively on the platforms most
    # vaults live on; match the same way so ``![[Chart.SVG]]`` finds ``chart.svg``.
    return name.casefold()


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


class _CodeSpans:
    """The code spans of one note, ready for a position lookup.

    Spans are sorted and merged once, then a position is found by binary search, so a
    note with many spans and many references does not rescan every span per reference.
    """

    __slots__ = ("_ends", "_starts")

    def __init__(self, spans: list[tuple[int, int]]) -> None:
        merged: list[tuple[int, int]] = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        self._starts = [start for start, _ in merged]
        self._ends = [end for _, end in merged]

    def contains(self, position: int) -> bool:
        index = bisect_right(self._starts, position) - 1
        return index >= 0 and position < self._ends[index]


def _skip(match: re.Match[str], code: _CodeSpans) -> bool:
    """A match inside code, or after an escaping backslash, is text, not a picture."""
    return code.contains(match.start()) or _escaped(match.string, match.start())


def rewrite(body: str, uploads: list[Uploaded]) -> Rewrite:
    """Point every local reference to an uploaded file at its link.

    A markdown image keeps its alt text and title. An embed's label becomes the alt text,
    unless it is a size (``|300``), which is dropped. A reference to a file that was not
    uploaded is left as it is.
    """
    by_name = {_key(u.filename): u for u in uploads}
    code = _CodeSpans(_code_spans(body))
    used: set[str] = set()
    count = 0

    def embed(match: re.Match[str]) -> str:
        nonlocal count
        if _skip(match, code):
            return match.group(0)
        target, label = match.group(1), match.group(2)
        name = _local_name(target.split("#", 1)[0])
        upload = by_name.get(_key(name)) if name else None
        if upload is None:
            return match.group(0)
        alt = "" if label is None or _SIZE.fullmatch(label.strip()) else label.strip()
        used.add(_key(upload.filename))
        count += 1
        return f"![{_escape_alt(alt)}]({upload.link})"

    def images(text: str) -> str:
        nonlocal count
        pieces: list[str] = []
        last = 0
        for ref in _image_refs(text, code):
            name = _local_name(ref.target, paren_escapes=not ref.angle)
            upload = by_name.get(_key(name)) if name else None
            if upload is None:
                continue
            used.add(_key(upload.filename))
            count += 1
            pieces.append(text[last : ref.start])
            pieces.append(f"![{ref.alt}]({upload.link}{ref.title})")
            last = ref.end
        pieces.append(text[last:])
        return "".join(pieces)

    # Embeds first, then images over the result, each against its own text's code
    # spans: an embed's replacement is a different length, so offsets move.
    out = _EMBED.sub(embed, body)
    code = _CodeSpans(_code_spans(out))
    out = images(out)
    missing = tuple(u for u in uploads if _key(u.filename) not in used)
    return Rewrite(body=out, replaced=count, unreferenced=missing)


def append_unreferenced(body: str, uploads: tuple[Uploaded, ...]) -> str:
    """``body`` with a picture line for each upload, each on its own line at the end."""
    if not uploads:
        return body
    lines = "\n\n".join(f"![]({u.link})" for u in uploads)
    stripped = body.rstrip("\n")
    return f"{stripped}\n\n{lines}\n" if stripped else f"{lines}\n"
