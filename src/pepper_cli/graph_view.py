"""``pepper graph``: render the entity graph's person cards and meeting briefs.

The CLI only fetches and renders. What a card holds, which people rank, and which meetings come
next are the server's (``/api/v1/graph/*``); this module prints what came back.
"""

from __future__ import annotations

from typing import Any

from pepper_cli.render import local_stamp as _stamp
from pepper_cli.render import one_line as _s
from pepper_cli.render import out_line as _line

#: How each to-do direction reads.
_DIRECTION = {"you_owe": "you owe", "they_asked": "they asked", "you_asked": "you asked"}

#: Month names for a birthday, which has no year.
_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

#: What ``outstanding_status`` other than ``ok`` means.
_OUTSTANDING_NOTE = {
    "partial": "some of your to-dos could not be read, so this may be missing some",
    "unavailable": "your to-dos could not be read just now",
}

#: What a ``status`` other than ``ok`` means, for a person reading the output.
_STATUS_NOTE = {
    "timeout": "the read timed out; this is what it had so far",
    "error": "the read failed; nothing to show",
}


def _tie(tie: object) -> str:
    if not isinstance(tie, dict):
        return "no tie yet"
    band = tie.get("band")
    where = f"top {band}" if band else "past the top 150"
    return f"#{_s(tie.get('rank'))} of {_s(tie.get('total'))} ({where})"


def card(c: dict[str, Any], *, indent: str = "") -> None:
    """One person: name, handles, last contact, tie, and recent meetings."""
    new = "  [dim](new to you)[/dim]" if c.get("is_new") else ""
    _line(f"{indent}[bold]{_s(c.get('name'))}[/bold]{new}  [dim]{_s(c.get('entity_id'))}[/dim]")
    handles = ", ".join(_s(a.get("value")) for a in c.get("aliases") or [])
    if handles:
        _line(f"{indent}  {handles}")
    last = _stamp(c.get("last_contact")) or "never"
    _line(f"{indent}  last contact: {last}  ·  tie: {_tie(c.get('tie'))}")
    meetings = c.get("meetings") or []
    if meetings:
        shown = ", ".join(_stamp(m.get("occurred_at")) for m in meetings)
        _line(f"{indent}  recent meetings: {shown}")
    labels = _labels(c.get("labels"))
    if labels:
        _line(f"{indent}  labels: {labels}")
    headline = _outstanding_headline(c.get("outstanding"))
    if headline:
        _line(f"{indent}  {headline}")
    if c.get("reach_out"):
        _line(f"{indent}  [yellow]Reach out:[/yellow] longer than usual since you were in touch")


def _labels(rows: object) -> str:
    """``Family, Work`` for a list of ``{id, name, colour}`` labels."""
    if not isinstance(rows, list):
        return ""
    return ", ".join(_s(x.get("name")) for x in rows if isinstance(x, dict))


def _due(t: dict[str, Any]) -> str:
    """A to-do's due date: the calendar day for a date-only due, else the local time."""
    due = t.get("due")
    if not due:
        return ""
    return str(due)[:10] if t.get("due_is_date_only") else _stamp(due)


def _todo_line(t: dict[str, Any]) -> str:
    """``you owe · Send the deck · due 2026-12-14 (overdue)``."""
    direction = _DIRECTION.get(str(t.get("direction")), _s(t.get("direction")))
    due = _due(t)
    when = f" · due {due}" if due else ""
    late = " [red](overdue)[/red]" if t.get("overdue") else ""
    return f"{direction} · {_s(t.get('title'))}{when}{late}"


def _outstanding_headline(o: object) -> str:
    """One line for a list row: the first open to-do (and how many more), else the next meeting."""
    if not isinstance(o, dict):
        return ""
    todos = [t for t in o.get("todos") or [] if isinstance(t, dict)]
    if o.get("kind") == "todo" and todos:
        more = int(o.get("todo_count") or len(todos)) - 1
        extra = f" [dim](+{more} more)[/dim]" if more > 0 else ""
        return f"outstanding: {_todo_line(todos[0])}{extra}"
    meeting = o.get("next_meeting")
    if o.get("kind") == "next" and isinstance(meeting, dict):
        return f"next: {_stamp(meeting.get('starts_at'))}"
    return ""


def _note(body: dict[str, Any]) -> None:
    note = _STATUS_NOTE.get(str(body.get("status")))
    if note:
        _line(f"[yellow]{note}[/yellow]")


def people(body: dict[str, Any], *, query: str | None, reach_out: bool = False) -> None:
    """A lookup's matches, or the strongest ties."""
    rows = body.get("people") or []
    _note(body)
    note = _OUTSTANDING_NOTE.get(str(body.get("outstanding_status")))
    if note:
        _line(f"[yellow]{note}[/yellow]")
    if not rows:
        if query:
            _line(f"[dim](nobody matches {_s(query)!r})[/dim]")
        elif reach_out:
            _line("[dim](nobody is due a message)[/dim]")
        else:
            _line("[dim](no people)[/dim]")
    for row in rows:
        card(row)
    nxt = body.get("next_cursor")
    if nxt:
        _line(f"[dim]more: --before {_s(nxt)}[/dim]")


def labels(body: dict[str, Any]) -> None:
    """The caller's labels, each with how many people wear it."""
    rows = [x for x in body.get("labels") or [] if isinstance(x, dict)]
    if not rows:
        _line("[dim](no labels yet)[/dim]")
        return
    for x in rows:
        count = int(x.get("people") or 0)
        who = "person" if count == 1 else "people"
        _line(
            f"[bold]{_s(x.get('name'))}[/bold]  {count} {who}  "
            f"[dim]{_s(x.get('colour'))} · {_s(x.get('id'))}[/dim]"
        )


def meeting_people(body: dict[str, Any]) -> None:
    """The People section of one meeting: attendees, what is open with them, last time, notes."""
    _note(body)
    if not body.get("found"):
        _line(f"[dim](the graph holds no attendees for event {_s(body.get('event_id'))})[/dim]")
        return
    _line(f"[bold]Event[/bold] {_s(body.get('event_id'))}")
    note = _OUTSTANDING_NOTE.get(str(body.get("outstanding_status")))
    if note:
        _line(f"[yellow]{note}[/yellow]")
    for p in body.get("people") or []:
        if not isinstance(p, dict):
            continue
        tie = f"  ·  {_s(p.get('band_label'))}" if p.get("band_label") else ""
        _line(f"  [bold]{_s(p.get('name'))}[/bold]{tie}  [dim]{_s(p.get('entity_id'))}[/dim]")
        if p.get("sensitive"):
            _line("    [dim](marked sensitive: the rest is hidden)[/dim]")
            continue
        last = _stamp(p.get("last_contact_at")) or "never"
        _line(f"    last contact: {last}")
        worn = _labels(p.get("labels"))
        if worn:
            _line(f"    labels: {worn}")
        o = p.get("outstanding")
        todos = [
            t
            for t in (o.get("todos") if isinstance(o, dict) else None) or []
            if isinstance(t, dict)
        ]
        for t in todos:
            _line(f"    {_todo_line(t)}")
        total = int(o.get("todo_count") or 0) if isinstance(o, dict) else 0
        if total > len(todos):
            _line(f"    [dim]and {total - len(todos)} more[/dim]")
    last_time = body.get("last_time")
    if isinstance(last_time, dict):
        title = _s(last_time.get("title")) if last_time.get("title") else "(no title)"
        _line(f"[bold]Last time you all met[/bold]  {_stamp(last_time.get('starts_at'))}  {title}")
    notes = [n for n in body.get("notes") or [] if isinstance(n, dict)]
    if notes:
        _line("[bold]Notes[/bold]")
        for n in notes:
            when = _stamp(n.get("mentioned_at"))
            _line(f"  {_s(n.get('title'))}  [dim]{when} · {_s(n.get('note_id'))}[/dim]")


def brief(body: dict[str, Any]) -> None:
    """The attendees of one calendar event."""
    _note(body)
    if not body.get("found"):
        _line(f"[dim](the graph holds no attendees for event {_s(body.get('event_id'))})[/dim]")
        return
    _line(f"[bold]Event[/bold] {_s(body.get('event_id'))}")
    for row in body.get("attendees") or []:
        card(row, indent="  ")


def upcoming(body: dict[str, Any]) -> None:
    """The next meetings and who is on each."""
    _note(body)
    rows = body.get("meetings") or []
    if not rows:
        _line("[dim](no upcoming meetings in the graph)[/dim]")
        return
    for m in rows:
        _line(
            f"[bold]{_stamp(m.get('starts_at'))}[/bold]  [dim]event {_s(m.get('event_id'))}[/dim]"
        )
        for row in m.get("attendees") or []:
            card(row, indent="  ")


def _ref(e: object) -> str:
    """``name (kind/subtype)`` for a ``{id, kind, subtype, name}`` entry."""
    if not isinstance(e, dict):
        return "?"
    kind = "/".join(_s(e[k]) for k in ("kind", "subtype") if e.get(k))
    return f"{_s(e.get('name'))} ({kind})" if kind else _s(e.get("name"))


def _edge(e: dict[str, Any], *, history: bool) -> str:
    other = e.get("other")
    if isinstance(other, dict):
        arrow = "<-" if e.get("direction") == "in" else "->"
        who = f"{arrow} {_ref(other)}"
    elif e.get("follow_ref"):
        who = f"follow {_s(e.get('follow_ref'))}"
    else:
        who = "follow"
    bits = [who]
    if e.get("source"):
        bits.append(f"source {_s(e.get('source'))}")
    since = _stamp(e.get("valid_from"))
    if since:
        bits.append(f"since {since}")
    if history and e.get("valid_to"):
        bits.append(f"[red]closed {_stamp(e.get('valid_to'))}[/red]")
    elif history:
        bits.append("open")
    return "  " + "  ·  ".join(bits)


def _edges(edges: list[dict[str, Any]], *, history: bool, indent: str = "") -> None:
    """Edges grouped by type, in the order the server sent them."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for e in edges:
        groups.setdefault(_s(e.get("type")), []).append(e)
    for kind, rows in groups.items():
        _line(f"{indent}[bold]{kind}[/bold]")
        for e in rows:
            _line(f"{indent}{_edge(e, history=history)}")


def _catalog_card(c: dict[str, Any], *, indent: str = "") -> None:
    sensitive = "  [yellow](sensitive)[/yellow]" if c.get("sensitive") else ""
    _line(f"{indent}[bold]{_ref(c)}[/bold]  [dim]{_s(c.get('id'))}[/dim]{sensitive}")
    ids = ", ".join(
        f"{_s(i.get('scheme'))}:{_s(i.get('value'))}" for i in c.get("external_ids") or []
    )
    if ids:
        _line(f"{indent}  external ids: {ids}")
    provs = ", ".join(
        f"{_s(p.get('provider'))}:{_s(p.get('ref'))}" for p in c.get("providers") or []
    )
    if provs:
        _line(f"{indent}  providers: {provs}")
    for n in c.get("neighbours") or []:
        arrow = "<-" if n.get("direction") == "in" else "->"
        _line(f"{indent}  {_s(n.get('type'))} {arrow} {_ref(n.get('entry'))}")


def entity_page(body: dict[str, Any], *, history: bool) -> None:
    """One of the caller's entities: header, catalog card, then its edges by type."""
    page = body.get("entity") or {}
    ent = page.get("entity") or {}
    sens = "  [yellow](sensitive)[/yellow]" if page.get("sensitive") else ""
    _line(f"[bold]{_ref(ent)}[/bold]  [dim]{_s(ent.get('id'))}[/dim]{sens}")
    requested = page.get("requested_id")
    if requested and requested != ent.get("id"):
        _line(f"  [dim]merged: {_s(requested)} is now this entity[/dim]")
    cat = page.get("catalog")
    if isinstance(cat, dict):
        _line(f"  catalog: {_ref(cat)}  [dim]{_s(cat.get('id'))}[/dim]")
        _line(f"  [dim]pepper graph catalog {_s(cat.get('id'))}[/dim]")
    edges = page.get("edges") or []
    if edges:
        _edges(edges, history=history)
    else:
        _line("[dim](no edges)[/dim]")
    asks = page.get("suggestions") or []
    if asks:
        _line("[bold]Open questions[/bold]")
        for q in asks:
            _suggestion(q, indent="  ")


def catalog_page(body: dict[str, Any], *, history: bool) -> None:
    """A catalog entry, then the caller's own entities that point at it."""
    page = body.get("page") or {}
    _catalog_card(page.get("catalog") or {})
    rows = page.get("entities") or []
    if not rows:
        _line("[dim](none of your entities link here)[/dim]")
        return
    _line("[bold]Your entities[/bold]")
    for row in rows:
        ent = row.get("entity") or {}
        _line(f"  [bold]{_ref(ent)}[/bold]  [dim]{_s(ent.get('id'))}[/dim]")
        _edges(row.get("edges") or [], history=history, indent="    ")


def _name_id(name: object, entity_id: object) -> str:
    label = _s(name) if name else "(unnamed)"
    return f"[bold]{label}[/bold]  [dim]{_s(entity_id)}[/dim]"


def merged(body: dict[str, Any]) -> None:
    """The result of a merge."""
    _line(f"Merged {_s(body.get('merged_id'))} into {_s(body.get('survivor_id'))}.")
    _line(f"  moved {_s(body.get('aliases'))} alias(es)  ·  log {_s(body.get('log_id'))}")
    _line(f"  [dim]undo with: pepper graph undo {_s(body.get('log_id'))}[/dim]")


def undone(body: dict[str, Any]) -> None:
    """The result of an undo."""
    _line(f"Undid the merge: {_s(body.get('restored_id'))} is its own entity again.")
    _line(
        f"  survivor {_s(body.get('survivor_id'))}  ·  {_s(body.get('aliases'))} alias(es) "
        f"moved back  ·  log {_s(body.get('log_id'))}"
    )


def merges(body: dict[str, Any]) -> None:
    """The merge history of one entity's merged group, newest first."""
    rows = body.get("merges") or []
    if not rows:
        _line("[dim](no merges)[/dim]")
        return
    for m in rows:
        state = (
            f"[red]undone {_stamp(m.get('undone_at'))}[/red]"
            if m.get("undone_at")
            else ("undoable" if m.get("undoable") else "not undoable now")
        )
        _line(
            f"{_stamp(m.get('created_at'))}  {_name_id(m.get('from_name'), m.get('from_id'))}"
            f"  ->  {_name_id(m.get('into_name'), m.get('into_id'))}"
        )
        _line(f"  log {_s(m.get('log_id'))}  ·  {state}")


def duplicates(body: dict[str, Any]) -> None:
    """Likely duplicate people, a pair per entry."""
    rows = body.get("duplicates") or []
    if not rows:
        _line("[dim](no likely duplicates)[/dim]")
        return
    for d in rows:
        a, b = d.get("a") or {}, d.get("b") or {}
        _line(f"{_name_id(a.get('name'), a.get('entity_id'))}")
        _line(f"{_name_id(b.get('name'), b.get('entity_id'))}")
        a_id, b_id = _s(a.get("entity_id")), _s(b.get("entity_id"))
        _line("  same person:")
        _line(f"    [dim]pepper graph merge {a_id} {b_id}[/dim]")
        _line("  different people:")
        _line(f"    [dim]pepper graph not-same {a_id} {b_id}[/dim]")


def not_same(body: dict[str, Any]) -> None:
    """The result of marking a pair as different people."""
    if body.get("marked"):
        _line("Marked as different people; they will not be joined automatically.")
    else:
        _line("Already marked as different people; nothing changed.")


#: What a ``graph decide`` answer did, by the status the server returns.
_DECIDED = {
    "accepted": "Joined: they are one entity now.",
    "rejected": "Kept apart: Pepper will not ask about this pair again.",
    "snoozed": "Snoozed: Pepper will ask again in 30 days.",
}


def _suggestion(q: dict[str, Any], *, indent: str = "") -> None:
    a, b = q.get("a") or {}, q.get("b") or {}
    conf = q.get("confidence")
    sure = f"  [dim]{round(conf * 100)}% sure[/dim]" if isinstance(conf, int | float) else ""
    _line(f"{indent}Is [bold]{_ref(a)}[/bold] the same as [bold]{_ref(b)}[/bold]?{sure}")
    _line(
        f"{indent}  [dim]{_s(a.get('entity_id'))}  ·  {_s(b.get('entity_id'))}  ·  asked "
        f"{_stamp(q.get('created_at'))}[/dim]"
    )
    sid = _s(q.get("suggestion_id"))
    _line(f"{indent}  [dim]pepper graph decide {sid} same|different|not-sure[/dim]")


def suggestions(body: dict[str, Any]) -> None:
    """The caller's open "same thing?" questions, newest first."""
    rows = body.get("suggestions") or []
    if not rows:
        _line("[dim](no open questions)[/dim]")
        return
    for q in rows:
        _suggestion(q)


def decided(body: dict[str, Any]) -> None:
    """The result of answering a question; a join names its undo."""
    status = body.get("status")
    _line(_DECIDED.get(str(status), f"Answered ({_s(status)})."))
    log_id = body.get("merge_log_id")
    if log_id:
        _line(f"  survivor {_s(body.get('survivor_id'))}  ·  log {_s(log_id)}")
        _line(f"  [dim]undo with: pepper graph undo {_s(log_id)}[/dim]")


def households(body: dict[str, Any]) -> None:
    """The caller's households with addresses and members."""
    rows = body.get("households") or []
    if not rows:
        _line("[dim](no households)[/dim]")
        return
    for h in rows:
        _line(f"[bold]{_s(h.get('name'))}[/bold]  [dim]{_s(h.get('household_id'))}[/dim]")
        for addr in h.get("addresses") or []:
            _line(f"  {_s(addr)}")
        for m in h.get("members") or []:
            if m.get("entity_id") is None:
                _line("  member: you")
            else:
                _line(f"  member: {_name_id(m.get('name'), m.get('entity_id'))}")


def household_created(body: dict[str, Any]) -> None:
    """The result of creating a household."""
    _line(
        f"Created household {_s(body.get('household_id'))}  ·  {_s(body.get('members'))} member(s)"
    )
    if body.get("rekinded"):
        _line("  [dim]the person the address sat on became the household[/dim]")


def household_changed(body: dict[str, Any], *, done: str, unchanged: str) -> None:
    """The result of adding or removing a member."""
    _line(done if body.get("changed") else unchanged)


def household_dissolved(body: dict[str, Any]) -> None:
    """The result of dissolving a household."""
    _line(
        f"Dissolved household {_s(body.get('household_id'))}; its address went back to "
        f"{_s(body.get('person_id'))}  ·  {_s(body.get('aliases'))} alias(es)"
    )


def me(body: dict[str, Any]) -> None:
    """The addresses marked as the owner's own."""
    rows = body.get("marks") or []
    if not rows:
        _line("[dim](no addresses marked as yours)[/dim]")
        return
    for m in rows:
        _line(f"{_s(m.get('address'))}  [dim]marked {_stamp(m.get('created_at'))}[/dim]")


def me_marked(body: dict[str, Any]) -> None:
    """The result of marking addresses as the owner's."""
    marked = body.get("marked") or 0
    if not marked:
        _line("Nothing to mark: those addresses were already yours.")
        return
    _line(f"Marked {marked} address(es) as yours.")
    if body.get("deleted"):
        _line(f"  {_s(body.get('deleted'))} entity(ies) left the graph")
    if body.get("stripped"):
        _line(f"  {_s(body.get('stripped'))} address(es) taken off an entity that keeps others")


def label_saved(body: dict[str, Any], *, verb: str) -> None:
    """The result of creating or updating a label."""
    _line(
        f"{verb} label {_s(body.get('name'))}  "
        f"[dim]{_s(body.get('colour'))} · {_s(body.get('id'))}[/dim]"
    )


def person_labels(body: dict[str, Any]) -> None:
    """The labels a person wears after setting them."""
    names = _labels(body.get("labels") or [])
    _line(f"Labels: {names}" if names else "Labels: none")


def birthday_saved(body: dict[str, Any], *, year: int | None = None) -> None:
    """The result of setting or clearing a birthday.

    ``BirthdayOut`` declares no year, so a contract-following server need not
    echo one back; when the response omits it, the year the caller submitted
    is shown instead, so the confirmation names what was accepted."""
    birthday = body.get("birthday")
    if not isinstance(birthday, dict) or not birthday:
        _line("Birthday cleared.")
        return
    month = birthday.get("month")
    day = birthday.get("day")
    # Presence, not truthiness: an explicit year:null is the server saying no
    # year is stored, so the submitted year must not overwrite it.
    shown_year = birthday.get("year", year)
    when = f"{month}/{day}" + (f"/{shown_year}" if shown_year else "")
    source = birthday.get("source")
    suffix = f"  [dim]({_s(source)})[/dim]" if source else ""
    _line(f"Birthday: {_s(when)}{suffix}")


def person_note(body: dict[str, Any]) -> None:
    """The result of getting or creating a person's note."""
    note = body.get("note")
    if not isinstance(note, dict):
        return
    verb = "Created note" if body.get("created") else "Note"
    title = _s(note.get("title") or "Untitled")
    note_id = _s(note.get("id"))
    _line(f"{verb} {title}  [dim]{note_id}[/dim]")


def me_unmarked(body: dict[str, Any]) -> None:
    """The result of unmarking an address."""
    if body.get("unmarked"):
        _line("Unmarked. The next mail to or from it makes a new entity.")
    else:
        _line("That address was not marked; nothing changed.")


def person_page(body: dict[str, Any]) -> None:
    """One person as the People page shows them: header, tie, meetings, projects, rooms, notes."""
    p = body.get("person") or {}
    _note(body)
    new = "  [dim](new to you)[/dim]" if p.get("is_new") else ""
    _line(f"[bold]{_s(p.get('name'))}[/bold]{new}  [dim]{_s(p.get('entity_id'))}[/dim]")
    requested = p.get("requested_id")
    if requested and requested != p.get("entity_id"):
        _line(f"  [dim]merged: {_s(requested)} is now this person[/dim]")
    if p.get("organisation"):
        _line(f"  {_s(p.get('organisation'))}")
    addresses = ", ".join(
        _s(a.get("value")) for a in p.get("addresses") or [] if isinstance(a, dict)
    )
    if addresses:
        _line(f"  {addresses}")
    last = _stamp(p.get("last_contact"))
    via = (
        f" ({_s(p.get('last_contact_channel'))})" if last and p.get("last_contact_channel") else ""
    )
    tie = _s(p.get("band_label")) or "past the top 150"
    trend = f"  ·  {_s(p.get('trend'))}" if p.get("trend") else ""
    _line(f"  last contact: {last or 'never'}{via}  ·  tie: {tie}{trend}")
    worn = _labels(p.get("labels"))
    if worn:
        _line(f"  labels: {worn}")
    birthday = p.get("birthday")
    if isinstance(birthday, dict) and 1 <= int(birthday.get("month") or 0) <= 12:
        month = _MONTHS[int(birthday["month"]) - 1]
        _line(f"  birthday: {month} {_s(birthday.get('day'))}")
    _stand(p.get("where_things_stand"))
    _outstanding(p)
    meetings = p.get("upcoming") or []
    if meetings:
        _line("[bold]Upcoming[/bold]")
        for m in meetings:
            title = _s(m.get("title")) if m.get("title") else "(no title)"
            _line(f"  {_stamp(m.get('starts_at'))}  {title}")
    if p.get("withheld"):
        _line("[yellow]Marked sensitive: the rest is hidden. Pass --reveal to see it.[/yellow]")
        return
    projects = p.get("projects") or []
    if projects:
        _line("[bold]Projects[/bold]")
        for pr in projects:
            _line(f"  {_s(pr.get('name'))}  [dim]{_s(pr.get('entity_id'))}[/dim]")
    rooms = p.get("rooms") or []
    if p.get("rooms_status") == "unavailable":
        _line("[bold]Rooms[/bold]")
        _line("  [dim](rooms could not be read just now)[/dim]")
    elif rooms:
        _line("[bold]Rooms[/bold]")
        for r in rooms:
            _line(f"  {_s(r.get('name'))}  [dim]{_s(r.get('room_id'))}[/dim]")
    files = [f for f in p.get("shared_work") or [] if isinstance(f, dict)]
    if p.get("shared_work_status") == "unavailable":
        _line("[bold]Shared work[/bold]")
        _line("  [dim](shared files could not be read just now)[/dim]")
    elif files:
        _line("[bold]Shared work[/bold]")
        for f in files:
            when = _stamp(f.get("modified_at"))
            link = f.get("web_link")
            tail = f"  [dim]{when}{' · ' + _s(link) if link else ''}[/dim]"
            _line(f"  {_s(f.get('title'))}{tail}")
    note = p.get("note")
    if isinstance(note, dict):
        _line(f"[bold]Your note[/bold] {_s(note.get('title'))}  [dim]{_s(note.get('id'))}[/dim]")
    notes = p.get("mentioned_in") or []
    if notes:
        _line("[bold]Mentioned in[/bold]")
        for n in notes:
            when = _stamp(n.get("mentioned_at"))
            _line(f"  {_s(n.get('title'))}  [dim]{when} · {_s(n.get('note_id'))}[/dim]")
    q = p.get("suggestion")
    if isinstance(q, dict):
        _line(
            f"[bold]Same person?[/bold] {_s(q.get('other_name'))}  "
            f"[dim]{_s(q.get('other_entity_id'))} · question {_s(q.get('suggestion_id'))}[/dim]"
        )


def _stand(stand: object) -> None:
    """Where things stand: the server's lines as written, and where they came from."""
    if not isinstance(stand, dict):
        return
    lines = [x for x in stand.get("lines") or [] if isinstance(x, dict)]
    if not lines:
        return
    _line("[bold]Where things stand[/bold]")
    for x in lines:
        _line(f"  {_s(x.get('text'))}")
    if stand.get("footer"):
        _line(f"  [dim]{_s(stand.get('footer'))}[/dim]")


def _outstanding(p: dict[str, Any]) -> None:
    """A person's open to-dos with you, overdue first, and how many more there are."""
    status = p.get("outstanding_status")
    o = p.get("outstanding")
    if status in (None, "withheld") and not isinstance(o, dict):
        return
    todos = [
        t for t in (o.get("todos") if isinstance(o, dict) else None) or [] if isinstance(t, dict)
    ]
    note = _OUTSTANDING_NOTE.get(str(status))
    if not todos and not note:
        return
    _line("[bold]Outstanding[/bold]")
    for t in todos:
        _line(f"  {_todo_line(t)}")
    total = int(o.get("todo_count") or 0) if isinstance(o, dict) else 0
    if total > len(todos):
        _line(f"  [dim]and {total - len(todos)} more[/dim]")
    if note:
        _line(f"  [yellow]{note}[/yellow]")


def activity(body: dict[str, Any]) -> None:
    """A page of a person's mail, meetings and room messages, newest first."""
    _note(body)
    if body.get("withheld"):
        _line("[yellow]Marked sensitive: activity is hidden. Pass --reveal to see it.[/yellow]")
        return
    rows = body.get("rows") or []
    if not rows:
        _line("[dim](no activity)[/dim]")
    for r in rows:
        direction = f" ({_s(r.get('direction'))})" if r.get("direction") else ""
        title = _s(r.get("title")) if r.get("title") else "[dim](title not available)[/dim]"
        _line(f"{_stamp(r.get('occurred_at'))}  {_s(r.get('label'))}{direction}  {title}")
        if r.get("url"):
            _line(f"  [dim]{_s(r.get('url'))}[/dim]")
    nxt = body.get("next_cursor")
    if nxt:
        _line(f"[dim]more: --before {_s(nxt)}[/dim]")


def _interest(rows: object) -> str:
    if not isinstance(rows, list):
        return ""
    return ", ".join(
        f"{_s(i.get('channel'))} {float(i.get('score') or 0):.2f}"
        for i in rows
        if isinstance(i, dict)
    )


def _story_line(row: dict[str, Any]) -> str:
    label = _s(row.get("label")) if row.get("label") else "(untitled)"
    counts = f"{row.get('item_count', 0)} items, {row.get('feed_count', 0)} feeds"
    last = _stamp(row.get("last_item_at"))
    when = f", last {last}" if last else ""
    return f"[bold]{label}[/bold]  [dim]{counts}{when} · {_s(row.get('state'))}[/dim]"


def stories(body: dict[str, Any]) -> None:
    """The stories the caller opened (marked with their interest), then the unopened active ones."""
    rows = body.get("stories") or []
    _note(body)
    if not rows:
        _line("[dim](no stories)[/dim]")
        return
    for row in rows:
        mine = row.get("entity_id")
        score = row.get("score")
        mark = f"  [green]opened {float(score):.2f}[/green]" if mine and score is not None else ""
        mark = mark or ("  [green]opened[/green]" if mine else "")
        _line(_story_line(row) + mark)
        _line(f"  [dim]{_s(row.get('story_id'))}[/dim]")


def story_page(body: dict[str, Any], *, room: bool = False) -> None:
    """One story: its header, the owner's interest, the names it carries, then its items.

    ``room`` is a room's page: the matched entities are the room's, never the caller's."""
    page = body.get("story") or {}
    _line(_story_line(page))
    _line(f"  [dim]{_s(page.get('story_id'))}[/dim]")
    requested = page.get("requested_id")
    if requested and requested != page.get("story_id"):
        _line(f"  [dim]merged: {_s(requested)} is now this story[/dim]")
    interest = _interest(page.get("interest"))
    if page.get("entity_id"):
        _line(f"  opened: {interest or 'yes'}  [dim]{_s(page.get('entity_id'))}[/dim]")
    names = page.get("entities") or []
    if names:
        _line("[bold]Names[/bold]")
        for e in names:
            own = e.get("entity") if isinstance(e.get("entity"), dict) else None
            whose = "the room's" if room else "yours"
            yours = f"  [green]{whose}: {_ref(own)}[/green]" if own else ""
            _line(f"  {_s(e.get('kind'))}: {_s(e.get('name'))}{yours}")
    items = page.get("items") or []
    _line("[bold]Items[/bold]")
    if not items:
        _line("  [dim](no items)[/dim]")
    for item in items:
        when = _stamp(item.get("published_at"))
        source = _s(item.get("feed_title")) if item.get("feed_title") else ""
        meta = " · ".join(x for x in (source, when) if x)
        title = _s(item.get("title")) if item.get("title") else "(untitled)"
        _line(f"  {title}  [dim]{meta}[/dim]")
        if item.get("url"):
            _line(f"    [dim]{_s(item.get('url'))}[/dim]")
