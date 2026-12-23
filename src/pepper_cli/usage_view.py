"""``pepper usage``: render the allowance the server sends.

The CLI only fetches and renders. Every figure, date, label and state is the server's
(``GET /api/v1/usage``, the same read model as the Settings allowance card); this module turns
them into the card's words. Days are the unit throughout, and there is never a price.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

from pepper_cli.render import one_line as _s
from pepper_cli.render import out_line as _line

if TYPE_CHECKING:
    from pepper_cli.api_client import UsageBucket, UsageResponse

#: Width of the saved-days meter, in cells.
_BAR = 20


def _day(text: str | None) -> dt.date | None:
    """A ``YYYY-MM-DD`` local day from the server, or ``None`` when absent or unreadable."""
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def days_text(days: float) -> str:
    """``4½ days``, ``1 day``, ``half a day``, ``less than half a day``. ``days`` is a magnitude."""
    if days <= 0:
        return "less than half a day"
    whole = int(days)
    half = "½" if days - whole else ""
    if whole == 0:
        return "half a day"
    unit = "day" if days == 1 else "days"
    return f"{whole}{half} {unit}"


def _amount(days: float) -> str:
    """What a bucket used: ``0 days`` when nothing, else :func:`days_text`."""
    return "0 days" if days <= 0 else days_text(days)


def signed(days: float) -> str:
    """A night's balance: ``5½``, ``−½``, ``0``."""
    mag = abs(days)
    whole = int(mag)
    text = f"{whole if whole or not mag % 1 else ''}{'½' if mag % 1 else ''}"
    return f"−{text}" if days < 0 else text


def _evening(day: str | None, today: dt.date | None) -> str:
    """The evening before ``day``'s midnight: ``tonight``, ``Tuesday night``, or a week or
    more out ``the night of Dec 30``. Empty when either day is unknown."""
    target = _day(day)
    if target is None or today is None:
        return ""
    eve = target - dt.timedelta(days=1)
    if eve <= today:
        return "tonight"
    if (eve - today).days < 7:
        return f"{eve.strftime('%A')} night"
    return f"the night of {eve.strftime('%b')} {eve.day}"


def _night_label(day: str, today: dt.date | None) -> str:
    """``Tonight`` for the next midnight, else the evening's weekday (``Tuesday``)."""
    target = _day(day)
    if target is None:
        return _s(day)
    if today is not None and target == today + dt.timedelta(days=1):
        return "Tonight"
    return (target - dt.timedelta(days=1)).strftime("%A")


def _meter(saved: float, cap: int) -> str:
    filled = 0 if cap <= 0 else round(max(0.0, min(1.0, saved / cap)) * _BAR)
    return f"[green]{'█' * filled}[/green][dim]{'░' * (_BAR - filled)}[/dim]"


def _paused_labels(usage: UsageResponse) -> str:
    return ", ".join(_s(p.label) for p in usage.paused)


def _skipped_by_task(usage: UsageResponse) -> str:
    """``Charisma tips (Sun, Mon), Weekly review (Sun)``, first skip first."""
    days: dict[str, list[str]] = {}
    for run in usage.skipped:
        when = _day(run.day)
        days.setdefault(run.task, []).append(when.strftime("%a") if when else _s(run.day))
    return ", ".join(f"{_s(task)} ({', '.join(d)})" for task, d in days.items())


def _bucket_line(item: UsageBucket, width: int) -> str:
    return f"  {_s(item.label).ljust(width)}  {_amount(item.days)}"


def show(usage: UsageResponse) -> None:
    """The allowance card in the terminal: the figure, the next nights, what is paused while
    behind, and what used it over the last 7 days."""
    if usage.unavailable:
        _line("Your allowance can't be shown right now. Try again in a minute.")
        return
    if not usage.metered:
        _line("Your account isn't metered right now, so nothing you use pauses.")
        return
    today = _day(usage.today)
    if usage.no_refill:
        _show_no_refill(usage, today)
        return
    _show_figure(usage, today)
    if usage.behind:
        _show_right_now(usage)
    _show_used(usage)


def _show_no_refill(usage: UsageResponse, today: dt.date | None) -> None:
    if usage.behind:
        _line("[bold]Used up for now[/bold]")
    line = "Your allowance isn't refilling right now"
    if when := _evening(usage.refill_on, today):
        line += f". It starts again {when}"
    _line(line + ".")
    if not usage.behind:
        _line("What you have saved still works.")
        return
    if usage.paused:
        _line(f"Paused: {_paused_labels(usage)}.")
    if usage.chat_degraded:
        _line("Chat works in a lighter mode.")


def _show_figure(usage: UsageResponse, today: dt.date | None) -> None:
    plan = f"  [dim]{_s(usage.tier_title)} plan[/dim]" if usage.tier_title else ""
    if usage.behind:
        if usage.days_saved < 0:
            figure = f"{days_text(-usage.days_saved)} behind"
        else:
            figure = "Used up for now"
        _line(f"[bold]{figure}[/bold]{plan}")
        _line("You used more than you had saved, so the next nights pay that back first.")
        if usage.paused:
            _line(f"Paused until you're back above zero: {_paused_labels(usage)}.")
        if when := _evening(usage.back_on, today):
            _line(f"You're back above zero {when}.")
    else:
        saved = days_text(usage.days_saved)
        _line(f"[bold]{saved}[/bold] of {usage.cap_days} saved{plan}")
        _line(f"  {_meter(usage.days_saved, usage.cap_days)}")
        line = f"Each night you get one more day, up to {usage.cap_days}."
        if when := _evening(usage.full_on, today):
            line += f" If you use nothing, it's full again {when}."
        elif usage.full:
            line += " It's full."
        _line(line)
    if usage.nights:
        _line("")
        _line("[bold]The next nights[/bold]")
        labels = [_night_label(n.day, today) for n in usage.nights]
        width = max(len(label) for label in labels)
        for label, night in zip(labels, usage.nights, strict=True):
            mark = ", full" if night.full else ""
            _line(f"  {label.ljust(width)}  {signed(night.days)}{mark}")


def _show_right_now(usage: UsageResponse) -> None:
    off = {p.feature for p in usage.paused}
    rows: list[tuple[str, str]] = []
    if usage.brief_free:
        rows.append(("Morning brief", "Still arrives. It never uses your allowance."))
    elif "scheduled" in off:
        rows.append(("Morning brief", "Paused, like other scheduled tasks."))
    rows.append(("Dash", "Still updates. It has its own daily limit."))
    if usage.chat_degraded:
        chat = (
            "Works, in a lighter mode: a faster model and fewer steps per answer, "
            "so long jobs may stop early."
        )
    elif "chat" in off:
        chat = "Paused until you're back above zero."
    else:
        chat = "Works."
    rows.append(("Chat", chat))
    if "scheduled" in off:
        text = "Paused."
        if usage.skipped:
            text += f" Skipped so far: {_skipped_by_task(usage)}."
        rows.append(("Scheduled tasks", text))
    if "voice" in off:
        rows.append(("Voice calls", "Paused."))
    _line("")
    _line("[bold]Right now[/bold]")
    width = max(len(name) for name, _ in rows)
    for name, text in rows:
        _line(f"  {name.ljust(width)}  {text}")
    if (heaviest := usage.heaviest) is not None:
        when = _day(heaviest.day)
        weekday = when.strftime("%A") if when else _s(heaviest.day)
        _line(
            f"{weekday} used {days_text(heaviest.days)}, mostly {_s(heaviest.mostly).lower()}. "
            "Work that has started always finishes, so it can take you below zero."
        )


def _show_used(usage: UsageResponse) -> None:
    _line("")
    _line("[bold]What used it, last 7 days[/bold]")
    if usage.used_7d:
        width = max(len(_s(item.label)) for item in usage.used_7d)
        for item in usage.used_7d:
            _line(_bucket_line(item, width))
    free = "your morning brief, Dash, and" if usage.brief_free else "Dash and"
    _line(f"[dim]Never uses your allowance: {free} Pepper's overnight housekeeping.[/dim]")
