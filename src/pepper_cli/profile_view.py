"""``pepper profile``: render the profile links the server sends.

The CLI only fetches and renders. Which pages a plan offers, whether they are on, and every link
are the server's (``GET /api/v1/profile``); this module prints them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pepper_cli.render import one_line as _s
from pepper_cli.render import out_line as _line

if TYPE_CHECKING:
    from pepper_cli.api_client import ProfileBookingChoice, ProfileResponse


def _state(enabled: bool) -> str:
    return "on" if enabled else "off"


def _booking_line(label: str, choice: ProfileBookingChoice | None) -> None:
    if choice is None:
        _line(f"  {label}: [dim]no button[/dim]")
        return
    if not choice.live:
        _line(f"  {label}: {_s(choice.name)}  [dim](not taking bookings, so no button)[/dim]")
        return
    _line(f"  {label}: {_s(choice.name)}")
    if choice.url:
        _line(f"    {_s(choice.url)}")


def show(profile: ProfileResponse) -> None:
    """The friends page, the public page (when offered), the Book time buttons (when offered),
    then the vanity names (when offered)."""
    friends = profile.friends
    _line(f"[bold]Friends page[/bold]  {_state(friends.enabled)}")
    if friends.url:
        _line(f"  {_s(friends.url)}")

    public = profile.public
    if public.offered:
        _line(f"[bold]Public page[/bold]  {_state(public.enabled)}")
        if public.url:
            _line(f"  {_s(public.url)}")

    booking = profile.booking
    if booking is not None and booking.offered:
        _line("[bold]Book time buttons[/bold]")
        _booking_line("Friends page", booking.friends)
        if public.offered:
            _booking_line("Public page", booking.public)

    vanity = profile.vanity
    if not vanity.offered:
        return
    _line(f"[bold]Vanity names[/bold]  {len(vanity.names)} of {vanity.max} used")
    for name in vanity.names:
        mark = "  [dim](primary)[/dim]" if name.primary else ""
        _line(f"  @{_s(name.name)}{mark}")
        for link in (name.url, name.short_url):
            if link:
                _line(f"    {_s(link)}")
    if vanity.names and not any(n.url for n in vanity.names):
        if not vanity.allowed:
            _line("[dim](Your plan no longer allows vanity names, so these are not live.)[/dim]")
        else:
            _line("[dim](These are not live while your public page is off.)[/dim]")
