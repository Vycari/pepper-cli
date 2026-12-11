"""``pepper graph``: render the entity graph's person cards and meeting briefs.

The CLI only fetches and renders. What a card holds, which people rank, and which meetings come
next are the server's (``/api/v1/graph/*``); this module prints what came back.
"""

from __future__ import annotations

from typing import Any

from pepper_cli.render import local_stamp as _stamp
from pepper_cli.render import one_line as _s
from pepper_cli.render import out_line as _line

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


def _note(body: dict[str, Any]) -> None:
    note = _STATUS_NOTE.get(str(body.get("status")))
    if note:
        _line(f"[yellow]{note}[/yellow]")


def people(body: dict[str, Any], *, query: str | None) -> None:
    """A lookup's matches, or the strongest ties."""
    rows = body.get("people") or []
    _note(body)
    if not rows:
        _line(f"[dim](nobody matches {_s(query)!r})[/dim]" if query else "[dim](no people)[/dim]")
        return
    for row in rows:
        card(row)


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
