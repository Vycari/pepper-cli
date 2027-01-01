"""Command-line entry point for ``pepper``.

Subcommands:

- ``pepper login [--server URL] [--token TOKEN] [--manual] [--no-browser]``
  — store credentials. By default this drives the browser-based
  device-authorization flow: start a device login, print a human code
  + verification URL, open the browser (unless ``--no-browser``), poll
  until approved, then validate the minted token via ``GET
  /api/v1/whoami`` before writing it. ``--token`` (scripting) or
  ``--manual`` (force the prompt) fall back to pasting a PAT minted in
  the web UI — the same manual path this command used to be the only
  way to do. A pasted agent token (``pep_agt_``) is validated against
  ``GET /api/v1/groups`` instead, since it is not a Pepper account.
- ``pepper whoami`` — print the user behind the current credentials.
- ``pepper chat MESSAGE`` — one-shot turn against the server, render
  the reply. ``pepper chat`` with no message (or bare ``pepper``) opens
  the interactive REPL, which streams each turn over SSE.
- ``pepper run FILE [ARGS...] [--root PATH] [--json]`` — send a prompt file as one
  turn, so ``#!/usr/bin/env -S pepper run`` makes it an executable script. A leading
  ``#!`` line is dropped, ``{{1}}``/``{{@}}`` take the arguments, and arguments the
  file does not reference are appended as context (``prompt_file``).
- ``pepper trajectories show <id> | list`` — inspect saved turns; ``--room`` scopes
  to one room's.
- ``pepper calendar [today|week|schedule]`` — read-only agenda.
- ``pepper calendar publish [show] | on | off | rotate | set`` — publish your calendars at a
  private address another calendar app subscribes to (``GET/POST/PATCH /api/v1/calendars/feed``).
- ``pepper next [--room R] [--source PREFIX] [--all] [--json]`` — Now / today's calendar /
  todos, prioritized.
- ``pepper todos list | create | edit | done | dismiss | reopen`` — manage tracked
  action items; ``--room`` acts on a room's todos instead of yours, and ``--assignee``
  asks a room member to do one.
- ``pepper scheduled-tasks list | show | runs | thread | create | edit |
  pause | resume | renew | delete`` — manage recurring and one-off
  scheduled prompts; ``--room`` acts on a room's
  tasks instead of yours — any member reads, only a room owner changes.
  ``edit --to/--default/--silent`` sets where a task announces its results.
- ``pepper skills list | show | create | edit | delete`` — author skills as
  SKILL.md documents in ``$EDITOR`` or ``--file``. ``delete`` asks before deleting
  unless ``--yes``. ``pepper skills share | revoke NAME --room ROOM`` puts one
  of your skills in a room or takes it out, and ``list``/``show`` take
  ``--room`` to read what a room holds — any member reads and shares, the
  skill's owner or a room owner revokes. A room never owns a skill, so
  ``create``/``edit``/``delete`` refuse ``--room``.
- ``pepper rooms list | show | create | edit | archive | unarchive | leave | mute |
  unmute | activity | watch``, ``pepper topics list | create | edit | archive |
  unarchive | search``, ``pepper messages list | post | card | edit | delete | react |
  unreact`` and ``pepper attachments download`` — read and post in your rooms and
  their topics. A room that is the container is ``--room ROOM`` (``rooms show ROOM``
  takes it as the object); a topic is ``--topic``. ``pepper rooms watch [--room ROOM
  [--topic TOPIC]] [--since CURSOR] [--cursor-file PATH] [--json] [--kinds K,...]
  [--ignore-kinds K,...]`` is the agent-member counterpart of polling
  ``messages list``: it consumes the agent's event stream (SSE), one line per
  event, and reconnects from its cursor; ``--room``/``--topic`` have the server
  narrow it to one room or topic (exit 3 when the server can no longer replay
  from the cursor asked for). The destructive ones confirm unless ``--yes``.
  ``pepper messages card --room ROOM --topic TOPIC [FILE | -]`` posts Card Atom
  (an Atom ``<feed>`` of cards, or one bare ``<entry>``) straight into a topic and
  prints one line per card (``posted``/``edited``/``unchanged``/``deleted``/``skipped``).
  Reference client for the groups API — this is the surface a native port
  reproduces, so a shape change here mirrors the server contract, not the
  other way round. ``groups`` is a retired noun (a stub that exits 2).
- ``pepper notes list | search | show | create | edit | delete`` — your text
  artifacts: your own, or a room's shared ones with ``--room``. Reference
  client for the artifacts API — ``show`` writes a note's raw
  markdown body to stdout, byte-exact when piped, so ``show > f.md``
  round-trips through ``notes edit --file f.md``. ``create``/``edit`` take the
  body from ``$EDITOR``, ``--file PATH``, or ``--file -`` for stdin;
  ``edit`` sends nothing when the text is unchanged and runs the
  conflict flow (save + diff + re-open/overwrite/quit) on a stale
  ``If-Match``. ``delete`` asks before deleting unless ``--yes``.
- ``pepper blog list | stage | unschedule | unstage | publish | withdraw | picture | pages``
  ``--room ROOM`` — a room's blog. ``list`` shows its posts; ``stage`` shows the publish check
  and the saved stage, or saves a slug, summary, ``--page``/``--post`` or ``--at`` time;
  ``publish`` shows the check, asks y/N (``--yes`` skips it) and publishes with the check's
  ``source`` token (``--published-at`` backdates an import, ``--page`` publishes a page at an
  undated address);
  ``pages`` lists the blog's pages in navigation order (``--order``, ``--show``, ``--hide``);
  ``withdraw POST`` takes a post down (asks first); ``picture POST`` shows or chooses the
  picture its shares show (``--use-image N``, ``--use-first``, ``--use-drawn``). A person's token
  only.
- ``pepper brief [--date YYYY-MM-DD | --now]`` — your morning brief, read from the server's
  Brief document in the order it sends; ``--now`` runs a fresh one.
- ``pepper feed list | show`` and ``pepper following list | show | search | create | delete`` — the
  server's ranked stream of what you follow (``feed show N`` shows one item in full), and
  managing the follows; ``following create N`` follows a number from the last
  ``following search``.
- ``pepper artifacts list | show | download | create | delete`` — everything you saved: notes,
  links and files. ``create`` uploads a file; to edit a note's text use ``notes``.
- ``pepper research-projects list | show [--report] | runs | create | edit | run [--wait] | steer |
  pause | resume`` and ``pepper research-items list | show | take | reconsider --project P`` —
  your research projects (their brief, report and run history) and each project's ledger
  (numbered; ``show N`` follows the last ``list`` of that project). ``run`` queues a run and
  returns its receipt; ``--wait`` waits for it (exit 4 if it is still going when ``--timeout``
  ends).
- ``pepper preferences show | edit`` — the Calendar > Preferences values.
- ``pepper takeout [--out FILE]`` — download a zip archive of everything
  Pepper holds about your account.
- ``pepper logout`` — delete the credentials file.
- ``pepper agents guide [--write DIR [--force]]`` — print (or write) the
  SKILL.md shipped in this package that teaches an agent member to use the
  CLI in rooms. Reads no credentials and makes no network call.

Each command returns an integer exit code so shells / scripts can
detect failure without parsing stderr.
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import functools
import getpass
import hashlib
import json
import math
import mimetypes
import os
import pathlib
import re
import shlex
import socket
import sys
import threading
import time
import uuid
import webbrowser
from collections import Counter
from collections.abc import Callable, Generator, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import IO, Any, NamedTuple, NoReturn, TypeIs
from urllib.parse import urlparse

import httpx

from pepper_cli import (
    __version__,
    account_render,
    agent_skill,
    api_client,
    article_reader,
    artifacts_view,
    blog_view,
    brief_view,
    calendar_publish_view,
    credentials,
    feed,
    feed_detail_render,
    following_render,
    following_search,
    following_view,
    graph_view,
    hubs_view,
    next_view,
    note_edit,
    note_images,
    note_warnings,
    numbered_view,
    preferences_view,
    proctitle,
    profile_view,
    prompt_file,
    render,
    research_view,
    skill_doc,
    stickers_view,
    todos_view,
    turn,
    usage_view,
    whimsy,
    window_title,
)
from pepper_cli.due import parse_due
from pepper_cli.provider import fs as provider_fs
from pepper_cli.secret import SecretStr
from pepper_cli.terminal_text import sanitize_line

#: Default server URL used by ``pepper login`` when ``--server`` is
#: not provided and the user accepts the prompt default. Production
#: instance — local-dev users pass ``--server http://localhost:8000``
#: explicitly. (No env-var override yet; add one if running against
#: multiple servers becomes routine.)
_DEFAULT_SERVER = "https://pepper.vycari.ai"


def _terminal_title(server_url: str) -> str:
    """Terminal window title for the REPL and the TUI.

    Bare :data:`window_title.APP_TITLE` (``🌶️ Pepper``) against the default
    production server; ``🌶️ Pepper (host)`` otherwise, so a REPL pointed at a local dev server or a
    self-hosted instance never looks indistinguishable from one talking
    to production in your window/tab list.

    Only the hostname (plus a port, when one is given) goes into the title,
    never ``netloc``: a ``--server`` URL may carry ``user:password@``
    userinfo, and a window title is visible to anyone looking at the screen
    and to other processes that can read it. A URL with no parseable host
    falls back to the bare title rather than echoing the raw string.
    """
    if server_url == _DEFAULT_SERVER:
        return window_title.APP_TITLE
    parsed = urlparse(server_url)
    host = parsed.hostname
    if not host:
        return window_title.APP_TITLE
    if ":" in host:  # IPv6 literal: re-bracket so a port suffix stays readable.
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:  # a malformed port; the host alone still identifies it
        port = None
    if port is not None:
        host = f"{host}:{port}"
    return f"{window_title.APP_TITLE} ({host})"


#: Destinations a user may pin a scheduled task to. Mirrors
#: ``pepper.agent.scheduled_tasks.destinations.OFFERED`` — the server
#: rejects anything outside it, so listing them as argparse ``choices``
#: turns a typo into a local usage error instead of a round-trip 422.
#: ``client_api`` is storable server-side but isn't offered in any
#: picker, so it isn't here either.
_DESTINATION_CHOICES = ("main_chat", "resend_email", "twilio_sms", "whatsapp")

#: A room's task speaks a different dialect — the room's topic and every
#: member's inbox, never one person's phone. Mirrors
#: ``pepper.agent.scheduled_tasks.destinations.GROUP_OFFERED``.
_ROOM_DESTINATION_CHOICES = ("groups_service", "resend_email")

#: The CLI's spelling of a room destination is ``room`` (the product says "Delivery",
#: not the service name); the server's enum value is unchanged, so ``room`` is mapped
#: to it just before a request is built. ``groups_service`` stays an accepted, unlisted
#: spelling of the same thing.
_ROOM_DESTINATION_WIRE = {"room": "groups_service"}
_ROOM_DESTINATION_SHOWN = ("room", "resend_email")

#: What ``--to`` accepts at parse time: both dialects, since argparse cannot
#: see ``--room``. :func:`_destination_dialect_error` narrows it afterwards.
_ANY_DESTINATION_CHOICES = (
    *_DESTINATION_CHOICES,
    *(d for d in _ROOM_DESTINATION_CHOICES if d not in _DESTINATION_CHOICES),
    *_ROOM_DESTINATION_WIRE,
)


#: ``--to`` help: every choice before the first full stop (the conformance test reads it so),
#: then which ones a room's task takes.
_TO_CHOICES_TEXT = (
    f"{', '.join(_DESTINATION_CHOICES)}, room (room tasks take only "
    f"{' and '.join(_ROOM_DESTINATION_SHOWN)}, with --room)"
)


def _wire_destinations(to: list[str] | None) -> list[str]:
    """``--to`` values as the server spells them (``room`` -> ``groups_service``)."""
    return [_ROOM_DESTINATION_WIRE.get(d, d) for d in to or []]


#: The one sentence a non-owner gets for any refused room-task write.
_ROOM_TASK_OWNER_ONLY = "only a room owner can change its scheduled tasks."

#: The one sentence anyone else gets for a refused ``skills revoke --room``.
_ROOM_SKILL_REVOKE_FORBIDDEN = "only the skill's owner or a room owner can revoke it."
#: An email or text thread (wire ``kind: "sealed"``) takes no shared skill, by design.
_ROOM_SKILL_SEALED = (
    "Sharing a skill into this room isn't allowed. A skill can only be shared into a named channel."
)

#: ``rooms create`` without a name, refused before any request is sent.
_ROOM_CREATE_NAME_REQUIRED = (
    "a room needs a name: pass --name NAME, as in 'pepper rooms create --name \"Trip\"'. "
    "Anything after it is a person to invite, not the name. "
    "Email and text threads are created by the system, not by you."
)
#: ``rooms create`` with an empty person (an unset shell variable), refused before any request.
_ROOM_CREATE_BLANK_PERSON = (
    "a person to invite can't be blank: leave it out to create a room with just you and "
    "Pepper, or give an email, phone or contact's name."
)
#: ``rooms create`` sent but unanswered: the room may exist, and a re-run makes a second one.
_ROOM_CREATE_UNCONFIRMED = (
    "the room may or may not have been created. Check 'pepper rooms list' before running "
    "this again, or you may end up with two rooms named {name!r}."
)
#: ``skills create|edit|delete --room``: there is no such thing to do.
_ROOM_OWNS_NO_SKILL = (
    "a room never owns a skill, so there is nothing to {verb} there — {verb} your own "
    "skill (without --room) and it updates everywhere it is shared. "
    "'pepper skills share NAME --room ROOM' and 'pepper skills revoke NAME --room ROOM' "
    "put it in a room or take it out."
)
_ROOM_SKILL_ARG_HELP = (
    "Skill name (from ``skills list --room ROOM``) or, when two shared skills "
    "have the same name, the grant id that listing prints."
)

#: Every task-addressing subcommand takes the same argument. The API is
#: keyed by id, but a name is what the user (and the agent) actually calls
#: a task — see :func:`_resolve_task_id`.
_TASK_ARG_HELP = "Task name (from ``scheduled-tasks list``) or its UUID."

#: Every group-addressing subcommand takes the same argument shape: a name
#: (case-insensitive, unique prefix OK — resolved client-side over
#: ``list_groups``/``list_group_topics``, same idiom as ``_resolve_task_id``)
#: or the group's/topic's own UUID.
_TODO_REF_HELP = (
    "A number from the last 'todos list' or 'next', a unique prefix of an id it showed, "
    "or a full todo UUID."
)
_GROUP_ARG_HELP = "Room/channel name (case-insensitive, unique prefix OK) or its UUID."
_TOPIC_ARG_HELP = "Topic name (case-insensitive, unique prefix OK) or its UUID."
_NOTE_ARG_HELP = "Note name (case-insensitive, unique prefix OK) or its UUID."

# MIRROR: src/pepper/agent/artifacts/service.py::INLINE_TEXT — the kind
# value ``pepper notes`` restricts every list/search/show call to. This
# package doesn't depend on pepper-server (see api_client.py's module
# docstring), so the string is hardcoded rather than imported; a rename on
# the server side MUST be matched here.
_NOTES_KIND = "inline_text"

#: Cap passed to the server when resolving a ``<note>`` name to an id.
#: The server's own cap (``list_artifacts_route``: ``limit`` caps at 200),
#: applied to listings already narrowed server-side (exact ``name=``, then
#: ``name_prefix=``); the route has no offset or cursor, so a still-truncated
#: answer is refused rather than resolved inside a page.
_NOTE_RESOLVE_LIMIT = 200


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns a process exit code.

    ``argv`` defaults to ``sys.argv[1:]`` when not provided — tests
    pass a list explicitly to exercise commands without poking
    ``sys.argv``.

    Implicit-chat dispatch: if the first arg isn't a known subcommand
    or a top-level flag, the whole arg list is treated as a single
    chat message — ``pepper what's on my calendar`` shorthand for
    ``pepper chat "what's on my calendar"``. Bare ``pepper`` (no args)
    opens the TUI on a terminal and the REPL otherwise
    (:func:`_bare_opens_tui`). The explicit ``pepper chat ...`` form keeps
    working unchanged.
    """
    # First thing, every subcommand: a console-script's argv[0] is the
    # interpreter, not ``pepper``, so tab-naming tools would otherwise show
    # ``python3``. See ``proctitle`` for why this is best-effort.
    proctitle.set_process_title("pepper")
    argv = list(sys.argv[1:]) if argv is None else list(argv)

    # A leading ``--profile NAME`` is consumed before the implicit-chat
    # decision below, so ``pepper --profile x groups …`` reaches ``groups``
    # and ``pepper --profile x hello`` is still implicit chat. Set on every
    # call (``None`` when absent) so one process never inherits a profile.
    try:
        profile, argv = _consume_profile(argv)
        credentials.set_profile(profile)
    except ValueError as exc:
        print(f"pepper: {exc}", file=sys.stderr)
        return 2
    if misplaced := _misplaced_profile(argv):
        print(f"pepper: {_UNAPPLIED_PROFILE.format(option=misplaced)}", file=sys.stderr)
        raise SystemExit(2)

    # Build the parser before the implicit-chat decision so the set of known
    # subcommand names comes from the same place that registers them. If we
    # hard-coded the names here, a future ``trajectory`` (or whatever) subparser
    # would silently fall into the implicit-chat path until someone remembered to
    # bump the constant. Help for the root or a gated noun asks the server which
    # gated commands this account may see; running a command never waits on that read.
    if _help_target(argv) is not None:
        parser, subcommand_names = _build_parser(hidden=_hidden_gated_commands())
    else:
        parser, subcommand_names = _build_parser()

    if not argv:
        # Bare ``pepper`` opens the full-screen TUI on a real terminal and
        # the REPL (the chat subcommand with no message) everywhere else:
        # piped stdin or stdout, ``TERM=dumb``, or ``PEPPER_NO_TUI=1``
        # (planning/terminal-ui.md §10). Most CLIs print help here, but
        # interactive tools (psql, python, node) open a REPL and that's
        # the natural shape for this one.
        argv = ["tui"] if _bare_opens_tui() else ["chat"]
    elif argv[0] not in subcommand_names and not argv[0].startswith("-"):
        # Implicit chat: anything that isn't a subcommand name and
        # doesn't look like a flag becomes a chat message. We let the
        # chat subparser collect the words via ``nargs="*"`` rather
        # than joining here, so explicit (``pepper chat hi there``)
        # and implicit (``pepper hi there``) forms route through the
        # same path.
        if (rc := _reject_command_typo(argv[0], subcommand_names)) is not None:
            return rc
        argv = ["chat", *argv]
    # Anything starting with ``-`` (``--help``, ``--version``, unknown
    # flags) flows straight to the top-level argparse so flag-style
    # errors and help text stay sensible.

    if argv[:2] == ["calendar", "publish"]:
        # ``calendar`` takes an optional window word, which argparse cannot also split into
        # subcommands, so publish's verbs have a parser of their own.
        parser = _build_calendar_publish_parser()
        argv = argv[2:]
    if argv[:1] == ["run"]:
        # Prompt ARGS may sit on either side of ``--root``/``--json`` (:func:`_build_run_parser`).
        args = _build_run_parser().parse_intermixed_args(argv[1:])
    else:
        args = parser.parse_args(argv)
    if hasattr(args, "json"):
        # Resolve J10 once, here: every leaf that declares ``--json`` reads the
        # result from ``args.json`` below, so ``PEPPER_JSON=1`` reaches all of
        # them. ``chat`` (its REPL path) declares none, so it never sees it.
        args.json = _json_mode(args)
    handler = args.handler
    try:
        return handler(args)
    except api_client.UpgradeRequiredError as exc:
        # A 426 from any request: the server no longer supports this client
        # version. Raised past every per-command ``except ApiError``, so one
        # handler covers all commands (and the REPL) with no traceback.
        if hasattr(args, "json") and args.json:
            _emit_error(args, "upgrade_required", exc.message, status=426)
        else:
            print(exc.message, file=sys.stderr)
        return 1
    except api_client.ProxyEnvironmentError as exc:
        # httpx could not build a client from the proxy environment. Not a
        # ``RequestError``, so no per-command handler sees it; one line, no traceback.
        _emit_error(args if hasattr(args, "json") else None, "usage", str(exc))
        return 2
    except credentials.InvalidServerUrlError as exc:
        # The stored server URL failed ``validate_server_url``; its message never echoes
        # userinfo or the token.
        _emit_error(args if hasattr(args, "json") else None, "usage", str(exc))
        return 2
    except httpx.InvalidURL:
        # Every client is built by ``make_http_client``, which turns a bad proxy
        # environment into the error above, so what reaches here is a request URL:
        # ``--server`` or the stored server URL. The value is not echoed (a URL can
        # carry a password in its userinfo).
        _emit_error(
            args if hasattr(args, "json") else None,
            "usage",
            "The server URL could not be parsed. Check --server, or run `pepper login "
            "--server <url>` again to replace the stored one.",
        )
        return 2
    except KeyboardInterrupt:
        # Ctrl-C inside an interactive prompt or a long-running turn.
        # Print a newline so the next shell prompt isn't pasted onto
        # the same line as the partial output.
        render.info("")
        return 130


#: Error for a ``--profile`` that was not the one leading argument.
_UNAPPLIED_PROFILE = (
    "{option} was not applied: give --profile NAME exactly once, spelled in full, "
    "as the first argument (pepper --profile NAME <command> ...)."
)


def _consume_profile(argv: list[str]) -> tuple[str | None, list[str]]:
    """Strip a leading ``--profile NAME`` / ``--profile=NAME`` from ``argv``.

    Only the leading position counts, so the command text always starts
    ``pepper --profile NAME …`` (what a permission rule matches on). Raises
    ``ValueError`` for a missing or illegal name.
    """
    if not argv:
        return None, argv
    first = argv[0]
    if first == "--profile":
        if len(argv) < 2:
            raise ValueError("--profile requires a profile name.")
        name, rest = argv[1], argv[2:]
    elif first.startswith("--profile="):
        name, rest = first.removeprefix("--profile="), argv[1:]
    else:
        return None, argv
    return credentials.validate_profile(name), rest


class _RejectUnappliedProfile(argparse.Action):
    """Fail closed on any profile option that reaches argparse.

    :func:`_consume_profile` has already taken the single leading
    ``--profile NAME`` by the time the parser runs, so anything argparse
    matches to this option — a prefix abbreviation (``--prof``), a second
    ``--profile``, one placed after another top-level flag — would be accepted
    and then dropped, running the command as the wrong login. Exit 2 instead.
    """

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        del namespace, values
        parser.error(_UNAPPLIED_PROFILE.format(option=option_string or "--profile"))


def _bare_opens_tui() -> bool:
    """Whether bare ``pepper`` opens the TUI rather than the REPL.

    Only an interactive terminal on both stdin and stdout qualifies, and
    ``TERM=dumb`` or a truthy ``PEPPER_NO_TUI`` (the same spellings as
    ``PEPPER_NO_IMPLICIT_CHAT``) keeps the REPL. Anything that is not a
    terminal (a pipe, a redirect, a script) gets the REPL exactly as before.
    """
    if os.environ.get("PEPPER_NO_TUI", "").strip().lower() not in ("", "0", "false", "no"):
        return False
    if os.environ.get("TERM", "").strip().lower() == "dumb":
        return False
    return bool(sys.stdout.isatty() and _stdin_is_tty())


def _reject_command_typo(first: str, subcommand_names: frozenset[str]) -> int | None:
    """Guard implicit chat: return exit code 2 (after a stderr hint) when ``first``
    looks like a mistyped command, or when ``PEPPER_NO_IMPLICIT_CHAT`` is set.

    zsh doesn't word-split ``$var``, so ``pepper "todos create"`` arrives as one
    word; its first token is checked too. Returns ``None`` to let chat proceed.
    """
    # Truthy-looking values only: "0"/"false"/"" leave implicit chat on.
    disabled = os.environ.get("PEPPER_NO_IMPLICIT_CHAT", "").strip().lower() not in (
        "",
        "0",
        "false",
        "no",
    )
    tokens = first.split()
    head = tokens[0] if tokens else first
    guess: str | None = None
    if len(tokens) > 1 and head in subcommand_names:
        guess = head
    elif close := difflib.get_close_matches(head.lower(), sorted(subcommand_names), 1, 0.8):
        guess = close[0]
    if guess is None and not disabled:
        return None
    suggestion = f" Did you mean '{guess}'?" if guess else ""
    print(
        f"pepper: unknown command '{first}'.{suggestion} "
        "To send it to Pepper as a message, use: pepper chat …",
        file=sys.stderr,
    )
    return 2


def _register_account_commands(sub: Any) -> None:
    """``artifacts`` and ``preferences``."""
    # -- artifacts ----------------------------------------------------------
    p_art = sub.add_parser(
        "artifacts",
        help=(
            "Everything you've asked Pepper to keep: notes, links and files (pictures, PDFs, "
            "recordings). ``list``/``show``/``download``/``create`` (uploads a file)/``delete``; "
            "to edit a note's text use ``notes``."
        ),
    )
    sub_art = p_art.add_subparsers(dest="artifacts_action", required=True)

    p = sub_art.add_parser(
        "list",
        help="List your artifacts, numbered (or a room's, with --room).",
        parents=[_json_parent, _room_parent(omitted="Omit for your own artifacts.")],
    )
    p.add_argument("--kind", choices=sorted(artifacts_view.KINDS), help="Only this kind.")
    p.add_argument("--label", help="Only artifacts carrying this label.")
    p.add_argument(
        "--search",
        metavar="TEXT",
        help="Case-insensitive substring match over names and note bodies.",
    )
    p.add_argument(
        "--limit", type=int, metavar="N", help="At most N (1-200; the server's default is 50)."
    )
    p.set_defaults(handler=cmd_artifacts_list)

    p = sub_art.add_parser(
        "show",
        help="One artifact: its details, and its text if it has any (--json: the full detail).",
        parents=[_json_parent],
    )
    p.add_argument("artifact", help=_ARTIFACT_REF_HELP)
    p.set_defaults(handler=cmd_artifacts_show)

    p = sub_art.add_parser(
        "download",
        help="Save a file artifact's bytes (--out PATH, a directory, or - for stdout).",
        parents=[_json_parent],
    )
    p.add_argument("artifact", help=_ARTIFACT_REF_HELP)
    p.add_argument(
        "--out",
        metavar="PATH",
        help="File or directory to write; '-' for stdout. Default: the artifact's name here.",
    )
    p.add_argument("--force", action="store_true", help="Overwrite an existing file.")
    p.set_defaults(handler=cmd_artifacts_download)

    p = sub_art.add_parser(
        "create",
        help=(
            "Upload a file as a new artifact (pictures, PDFs, plain text, audio, MP4 video; "
            "the server refuses other types and large files). For a picture it also prints "
            "the line that shows it in a note (--json: `markdown`); for a room's note, upload "
            "it with the same --room."
        ),
        parents=[_json_parent, _room_parent(omitted="Omit to save into your own artifacts.")],
        epilog=(
            "Pictures in notes: for a PNG, JPEG, GIF, WebP, AVIF, BMP or SVG this prints "
            "![](/artifacts/ID/raw) on stdout, the line that shows it in a note (so "
            "`pepper artifacts create --file chart.svg --room R >> draft.md` appends it). "
            "Write a short description of the picture between the brackets. A room's note "
            "shows only pictures saved in that room."
        ),
    )
    p.add_argument("--file", required=True, metavar="PATH", help="The file to upload.")
    p.add_argument("--name", help="Name for the artifact. Default: the file's name.")
    p.add_argument("--summary", help="A one-line summary.")
    p.add_argument(
        "--label", action="append", metavar="LABEL", help="A label to file it under; repeatable."
    )
    p.set_defaults(handler=cmd_artifacts_create)

    p = sub_art.add_parser(
        "delete",
        help="Delete an artifact of any kind (kept for a while by the server, then gone).",
        parents=[_json_parent, _yes_parent, _room_parent(omitted="Omit for your own.")],
    )
    p.add_argument("artifact", help=_ARTIFACT_REF_HELP)
    p.set_defaults(handler=cmd_artifacts_delete)

    p = sub_art.add_parser(
        "shares",
        help="The rooms one of your notes or files is shared with, and at what level.",
        parents=[_json_parent],
    )
    p.add_argument("artifact", help=_ARTIFACT_REF_HELP)
    p.set_defaults(handler=cmd_artifacts_shares)

    p = sub_art.add_parser(
        "share",
        help=(
            "Share a note or file with a room you're in. It stays yours: the room reads the "
            "same one (and comments on or edits a note, with --level)."
        ),
        parents=[_json_parent, _room_parent(required=True)],
    )
    p.add_argument("artifact", help=_ARTIFACT_REF_HELP)
    p.add_argument(
        "--level",
        choices=_SHARE_LEVELS,
        help=(
            "What the room may do: read, comment (read and comment) or write (read, comment "
            "and edit a note's text). Omit to keep the room's level, or read for a new share."
        ),
    )
    p.set_defaults(handler=cmd_artifacts_share)

    p = sub_art.add_parser(
        "revoke",
        help="Stop sharing a note or file with a room. Nothing is deleted.",
        parents=[_json_parent, _yes_parent, _room_parent(required=True)],
    )
    p.add_argument("artifact", help=_ARTIFACT_REF_HELP)
    p.set_defaults(handler=cmd_artifacts_revoke)

    # -- drafts -------------------------------------------------------------
    p_drafts = sub.add_parser(
        "drafts",
        help="Drafts Pepper staged in chat (an email, or a suggested change to an event). `send`.",
    )
    sub_drafts = p_drafts.add_subparsers(dest="drafts_action", required=True)
    p = sub_drafts.add_parser(
        "send",
        help="Send a draft Pepper staged. Nothing is sent until you run this.",
        parents=[_json_parent],
    )
    p.add_argument("draft_id", metavar="DRAFT_ID", help="The id shown under the draft in chat.")
    p.set_defaults(handler=cmd_drafts_send)

    # -- preferences --------------------------------------------------------
    p_prefs = sub.add_parser(
        "preferences",
        help=(
            "Calendar > Preferences: addresses, the account timezone, work days and hours, "
            "meals, workouts and weather switches. ``show`` / ``edit``."
        ),
    )
    sub_prefs = p_prefs.add_subparsers(dest="preferences_action", required=True)
    p = sub_prefs.add_parser("show", help="Show your preferences.", parents=[_json_parent])
    p.set_defaults(handler=cmd_preferences_show)
    p = sub_prefs.add_parser(
        "edit",
        help="Change only the preferences given.",
        parents=[_json_parent],
        epilog=(
            "Changing the timezone also moves your scheduled tasks that follow the account's "
            "zone. An address the server cannot place is refused."
        ),
    )
    p.add_argument("--timezone", metavar="ZONE", help="An IANA zone name, e.g. America/Chicago.")
    p.add_argument("--home-address", metavar="TEXT", help="Home address ('' clears it).")
    p.add_argument("--work-address", metavar="TEXT", help="Work address ('' clears it).")
    p.add_argument(
        "--work-days",
        metavar="DAYS",
        help="Work days: names (mon,wed-fri) or weekdays, weekend, all; none clears them.",
    )
    p.add_argument("--work-start", metavar="HH:MM", help="Work day starts (24-hour).")
    p.add_argument("--work-end", metavar="HH:MM", help="Work day ends (24-hour).")
    switches = ", ".join(preferences_view.SWITCHES)
    p.add_argument("--show", metavar="NAMES", help=f"Switch on (comma-separated): {switches}.")
    p.add_argument("--hide", metavar="NAMES", help="Switch off (same names as --show).")
    p.add_argument(
        "--meal",
        action="append",
        metavar="NAME=HH:MM[,MIN]",
        help="Set a meal's start and/or length, e.g. lunch=12:30,45; repeatable.",
    )
    p.add_argument("--workout-at", metavar="HH:MM", help="When you usually train.")
    p.add_argument("--workout-minutes", type=int, metavar="MIN", help="Length of a session.")
    p.add_argument("--run-minutes", type=int, metavar="MIN", help="Schedule: minutes of work run.")
    p.add_argument("--break-minutes", type=int, metavar="MIN", help="Schedule: minutes of break.")
    p.add_argument(
        "--hide-calendar",
        action="append",
        metavar="CALENDAR",
        help="Stop drawing a calendar's events in your calendar views (its name or id); "
        "repeatable. Planning and busy time still count it.",
    )
    p.add_argument(
        "--show-calendar",
        action="append",
        metavar="CALENDAR",
        help="Draw a hidden calendar again (its name or id); 'all' shows every one.",
    )
    p.add_argument(
        "--week-start",
        metavar="DAY",
        help="The weekday the week view starts on (mon ... sun), or today to start on the "
        "date shown.",
    )
    p.add_argument(
        "--view-days",
        metavar="N",
        help="Days the week view shows: 2 to 7, or work for your work days only.",
    )
    p.set_defaults(handler=cmd_preferences_edit)


#: Top-level commands hidden from help until the server lists their rollout key.
_GATED_COMMANDS = {
    "graph": "entity-graph",
    "stickers": "achievements",
    "profile": "profiles",
    "usage": "allowance-view",
}

#: Absolute deadline for the help-time rollout read. httpx timeouts are per step,
#: so the read runs on a daemon worker that help waits for at most this long.
#: Help is useful offline, so a slow server costs that account the hiding of a
#: gated noun rather than holding up ``--help``.
_HELP_ROLLOUT_TIMEOUT = 2.0


def _is_help_option(token: str) -> bool:
    """Whether argparse treats this token as ``-h`` / ``--help``.

    argparse accepts unambiguous long-option prefixes, so ``--hel`` prints help too.
    An option with an explicit value (``--help=x``) is an error, not a help request.
    """
    if token == "-h":
        return True
    name, sep, _value = token.partition("=")
    return not sep and len(name) > 2 and "--help".startswith(name)


def _help_target(argv: Sequence[str]) -> str | None:
    """Which parser help this invocation asks for, or ``None`` when it asks for none.

    ``"root"`` is top-level help. A gated noun's name means help for that noun or one of
    its verbs, so the rollout read also runs for ``pepper graph --help`` and
    ``pepper graph list --help``. Help for an ungated noun needs no read.
    """
    rest = list(argv)
    if rest[:1] == ["--profile"]:
        rest = rest[2:]
    elif rest[:1] and rest[0].startswith("--profile="):
        rest = rest[1:]
    asked = False
    for token in rest:
        if token == "--":
            break
        if _is_help_option(token):
            asked = True
            break
    if not asked or not rest:
        return None
    if _is_help_option(rest[0]):
        return "root"
    return rest[0] if rest[0] in _GATED_COMMANDS else None


def _misplaced_profile(argv: Sequence[str]) -> str | None:
    """A ``--profile`` still in ``argv`` after the leading one was consumed.

    argparse's own reject action never sees it when an earlier ``--help`` exits, which
    would otherwise leave the default login's rollout keys deciding the help. Leading
    option abbreviations are checked too, since argparse accepts them.
    """
    leading = True
    for token in argv:
        if token == "--":
            return None
        option = token.split("=", 1)[0]
        if option == "--profile" or (leading and "--profile".startswith(option)):
            return option
        if not token.startswith("-"):
            leading = False
    return None


def _hidden_gated_commands() -> frozenset[str]:
    """Gated top-level commands whose rollout key the server does not list.

    The read happens once per invocation, for help only, and cannot hold help past
    `_HELP_ROLLOUT_TIMEOUT`. A 404 is an answer, not a failure: an older server has
    no rollout endpoint, so no key is on and the gated nouns stay hidden. Any other
    failure (no credentials, an unreadable credentials file, the network, an
    unreadable body, a 426) hides nothing: help must still print, and every command
    stays runnable. A 426 is deliberate here: the shared handler for it wraps a
    command's handler, not the parser build that reads these keys. Real commands
    still raise it and get their upgrade message.
    """
    try:
        creds = credentials.load()
    except (credentials.CredentialsError, OSError):
        # ``load`` catches the file-format problems itself; a permission or I/O error
        # from ``exists``/``stat``/``open`` arrives as ``OSError``.
        return frozenset()

    # An httpx timeout is per connect/read/write, so a slow drip can hold a request
    # open past any fixed limit. Run the read on a daemon worker and wait only until
    # one absolute deadline; the request also gets the remaining budget as its
    # timeout so the worker winds down on its own. Nothing here can stop help.
    deadline = time.monotonic() + _HELP_ROLLOUT_TIMEOUT
    enabled: frozenset[str] | None = None

    def read() -> None:
        nonlocal enabled
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            with api_client.ApiClient(
                server_url=creds.server_url, token=creds.token, timeout=remaining
            ) as api:
                enabled = api.rollout_keys()
        except (
            api_client.ApiError,
            api_client.UpgradeRequiredError,
            api_client.ProxyEnvironmentError,
            httpx.RequestError,
            OSError,
        ):
            return

    worker = threading.Thread(target=read, name="pepper-help-rollouts", daemon=True)
    worker.start()
    worker.join(max(deadline - time.monotonic(), 0.0))
    if worker.is_alive() or enabled is None:
        return frozenset()
    return frozenset(name for name, key in _GATED_COMMANDS.items() if key not in enabled)


def _add_gated_subparser(
    sub: Any,
    name: str,
    *,
    hidden: frozenset[str],
    help_text: str,
    description: str,
    parents: Sequence[argparse.ArgumentParser] = (),
) -> argparse.ArgumentParser:
    """Register a gated noun, leaving its help line out when it is hidden.

    Leaving the ``help`` keyword out creates no ``_ChoicesPseudoAction``, so the noun is
    absent from the parent's help list. Passing ``help=argparse.SUPPRESS`` does not:
    Python 3.13's formatter prints the pseudo-action with ``==SUPPRESS==`` as its text.
    ``add_parser`` still registers the noun either way, so it stays runnable.
    """
    if name in hidden:
        return sub.add_parser(name, description=description, parents=parents)
    return sub.add_parser(name, help=help_text, description=description, parents=parents)


def _build_parser(
    *, hidden: frozenset[str] = frozenset()
) -> tuple[argparse.ArgumentParser, frozenset[str]]:
    """Construct the argparse parser and return it alongside the
    frozen set of subcommand names registered on it.

    Returning the set here (rather than maintaining a separate
    ``_SUBCOMMANDS`` constant) keeps the implicit-chat dispatch in
    :func:`main` in sync with whatever subparsers we declare — new
    commands added to this function are automatically excluded from
    the chat fallback without a second edit.

    ``hidden`` names gated commands to leave out of help. They stay registered and
    parseable: a person who knows the command can still run it and get the server's
    answer, and only the noun list stops advertising it.
    """
    parser = argparse.ArgumentParser(
        prog="pepper",
        description=(
            "Pepper CLI — talk to your agent and read what it holds for you. "
            "Bare `pepper` opens the full-screen TUI on a terminal (the REPL when stdin or "
            "stdout is piped; `pepper chat` always opens the REPL); `pepper <message>` is "
            "shorthand for `pepper chat <message>`. Use a subcommand for everything else."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    # :func:`main` consumes the one leading ``--profile`` before parsing (it
    # must precede implicit-chat dispatch). It is declared here so ``--help``
    # documents it, with an action that refuses: whatever argparse still
    # resolves to this option was not applied, and must not be ignored.
    parser.add_argument(
        "--profile",
        action=_RejectUnappliedProfile,
        default=argparse.SUPPRESS,
        metavar="NAME",
        help=(
            "Use a separate login stored under <config>/pepper/profiles/NAME/ "
            "(e.g. an agent token). Must come before the subcommand."
        ),
    )
    # ``metavar`` keeps the retired-noun stubs (no ``help=``) out of the usage brace list.
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p_login = sub.add_parser(
        "login", help="Store credentials for a Pepper server.", parents=[_json_parent]
    )
    p_login.add_argument(
        "--server",
        help=f"Server base URL (default: {_DEFAULT_SERVER}). Stored in the credentials file.",
    )
    p_login.add_argument(
        "--token",
        help=(
            "Personal access token — skips the browser device-login flow entirely "
            "(scripting / CI). Mint one at <server>/settings#tokens."
        ),
    )
    p_login.add_argument(
        "--manual",
        action="store_true",
        help=(
            "Force the interactive manual-token prompt instead of the browser "
            "device-login flow (reads without echoing)."
        ),
    )
    p_login.add_argument(
        "--no-browser",
        action="store_true",
        help=(
            "Device-login flow only: don't automatically open the verification URL "
            "in a browser (it's still printed)."
        ),
    )
    # J1/J10: login takes --json as a flag but ignores PEPPER_JSON, so an exported
    # PEPPER_JSON never turns a person's interactive login into a non-prompting one.
    p_login.set_defaults(handler=cmd_login, ignores_pepper_json=True)

    p_whoami = sub.add_parser(
        "whoami", help="Print the user behind the current credentials.", parents=[_json_parent]
    )
    p_whoami.set_defaults(handler=cmd_whoami)

    p_fortune = sub.add_parser(
        "fortune",
        help="Print a short fortune from Pepper. Offline: needs no login.",
        parents=[_json_parent],
    )
    p_fortune.set_defaults(handler=cmd_fortune)

    p_tui = sub.add_parser(
        "tui",
        help="Open the full-screen terminal UI for your rooms and Pepper chat (needs a terminal).",
    )
    # The same grant as ``pepper chat --root``, for the Pepper DM turns sent from the UI:
    # read-only, enforced here, for the length of this session.
    p_tui.add_argument(
        "--root",
        "--tools-root",
        action="append",
        dest="root",
        metavar="PATH",
        help=(
            "Let Pepper read files under PATH on this machine during DM turns (repeatable). "
            "Read-only; the search runs here and only matches are sent."
        ),
    )
    p_tui.add_argument(
        "--allow-secret-files",
        action="store_true",
        dest="allow_secret_files",
        help="Include secret files (for example .env or private keys), excluded by default.",
    )
    p_tui.set_defaults(handler=cmd_tui)

    p_chat = sub.add_parser(
        "chat",
        help="Send one message (one-shot) or open the interactive REPL when no message is given.",
    )
    # ``nargs="*"`` so ``pepper chat hi there`` (unquoted) joins
    # cleanly into a single message — same shape the implicit-chat
    # dispatch in :func:`main` produces. An empty list (``pepper`` or
    # ``pepper chat``) drops into the REPL.
    p_chat.add_argument(
        "message",
        nargs="*",
        help="Message to send. Multi-word OK without quotes. Omit to open the interactive REPL.",
    )
    # Client-provided tools. Repeatable:
    # ``--root ~/notes --root ~/work``. Each one grants read-only access to
    # that folder **for the length of this invocation**, enforced here rather
    # than on the server — the server never learns what a root is, and a
    # tool takes no root argument, so the grant cannot be widened from the
    # other end.
    #
    # ``--tools-root`` is an accepted alias for ``--root``: both work rather
    # than picking one and stranding whoever read the other.
    p_chat.add_argument(
        "--root",
        "--tools-root",
        action="append",
        dest="root",
        metavar="PATH",
        help=(
            "Let this turn read files under PATH on this machine (repeatable). "
            "Read-only; the search runs here and only matches are sent."
        ),
    )
    p_chat.add_argument(
        "--allow-secret-files",
        action="store_true",
        dest="allow_secret_files",
        help="Include secret files (for example .env or private keys), excluded by default.",
    )
    p_chat.set_defaults(handler=cmd_chat)
    p_chat.add_argument(
        "--json",
        action="store_true",
        help="One-shot only: emit one JSON line per streamed event on stdout, the reply last "
        "(also on when PEPPER_JSON=1). The REPL ignores it.",
    )

    # The subparser is what ``--help`` and the noun list see; ``main`` parses ``run`` with
    # :func:`_build_run_parser` instead, so prompt ARGS may sit on either side of options.
    _add_run_arguments(sub.add_parser("run", help=_RUN_HELP, description=_RUN_DESCRIPTION))

    p_traj = sub.add_parser(
        "trajectories",
        help=(
            "Inspect saved trajectories you own (or share via a room). "
            "Use ``show <id>`` for one turn, ``list`` for recent turns."
        ),
    )
    # Nested subparser: ``pepper trajectories show ...`` / ``... list``.
    # ``required=True`` so ``pepper trajectories`` alone prints help rather
    # than silently doing nothing.
    sub_traj = p_traj.add_subparsers(dest="trajectory_action", required=True)
    p_traj_show = sub_traj.add_parser(
        "show",
        help="Print one trajectory's events. With --room, only if it is that room's.",
        parents=[
            _room_parent(
                omitted="Given, the trajectory must be one of that room's turns "
                "(a room-shared turn is readable without it)."
            ),
            _json_parent,
        ],
    )
    p_traj_show.add_argument("trajectory_id", help="Trajectory UUID.")
    p_traj_show.set_defaults(handler=cmd_trajectory_show)
    p_traj_list = sub_traj.add_parser(
        "list",
        help="List your recent trajectories, or one room's with --room.",
        parents=[
            _room_parent(omitted="Omit for your own, plus the rooms you share."),
            _json_parent,
        ],
    )
    p_traj_list.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Number of rows (default 20, max 200).",
    )
    p_traj_list.add_argument(
        "--before",
        metavar="CURSOR",
        help="Older than this cursor (a next_before value an earlier call printed).",
    )
    p_traj_list.set_defaults(handler=cmd_trajectory_list)
    _add_renamed_stub(sub, "trajectory", "see 'pepper trajectories --help'")

    p_brief = sub.add_parser(
        "brief",
        help="Your morning brief: the latest, or an older day. --now runs a fresh one.",
        description=(
            "Print the latest edition of your brief readably (dateline, lede, the day's events, "
            "feeds). --date YYYY-MM-DD reads an older one (the app keeps about a month). "
            "--now asks the server to run and deliver a fresh brief, which takes about a minute "
            "and arrives where your brief is delivered; it prints the server's answer and does "
            "not wait."
        ),
        parents=[_json_parent],
    )
    p_brief.add_argument("--date", metavar="YYYY-MM-DD", help="An older edition.")
    p_brief.add_argument(
        "--now",
        action="store_true",
        help="Run and deliver a fresh brief now (a write; not with --date).",
    )
    p_brief.set_defaults(handler=cmd_brief)

    p_cal = sub.add_parser(
        "calendar",
        help="Read-only agenda: today, a week, or any window.",
        description=(
            "Show your calendar as a per-day agenda with weather, daylight and commute. "
            "today (the default), week and schedule are shortcuts; --start/--days pick any "
            "window (1-31 days). --room reads a room's calendar instead. "
            "`pepper calendar publish --help` covers publishing your calendars at a private "
            "address (show, on, off, rotate, set)."
        ),
        parents=[_room_parent(omitted="Omit for your own calendar."), _json_parent],
    )
    p_cal.add_argument(
        "window",
        nargs="?",
        choices=["today", "week", "schedule"],
        help="today (default), week, or schedule (events plus timed todo deadlines).",
    )
    p_cal.add_argument("--start", help="First day, YYYY-MM-DD (default: today).")
    p_cal.add_argument("--days", type=int, help="Number of days, 1-31 (default: 1; week = 7).")
    p_cal.set_defaults(handler=cmd_calendar)

    p_next = sub.add_parser(
        "next",
        help="What is on now, today's calendar, your open todos in Pepper's order (read-only).",
        description=(
            "Now (the live event and the next upcoming event), today's calendar, and your open "
            "todos in the order Pepper returns them. Reads only; the CLI does no ranking."
        ),
    )
    p_next.add_argument(
        "--room",
        metavar="ROOM",
        help="Only this room's todos: its UUID, or a case-insensitive unique name prefix.",
    )
    p_next.add_argument(
        "--source",
        metavar="PREFIX",
        help="Only todos whose source (user, or a producer name) starts with this "
        "(case-insensitive).",
    )
    p_next.add_argument("--all", action="store_true", help="List every todo, not just the top 10.")
    p_next.add_argument("--json", action="store_true", help="Emit the assembled result as JSON.")
    p_next.set_defaults(handler=cmd_next)

    p_following = sub.add_parser(
        "following",
        help="Teams, shows, podcasts and websites you follow: search, follow, unfollow.",
        description=(
            "Following is two steps: 'following search QUERY' lists numbered matches, then "
            "'following create N' follows number N. 'create' only takes a number; it never "
            "picks a match for typed text. For a website, search its address, then create "
            "from the result (e.g. 'following search https://simonwillison.net', then "
            "'following create 1'); for a team, search its name (e.g. 'following search utah "
            "utes') and pick the sport. 'following delete' stops following."
        ),
    )
    sub_following = p_following.add_subparsers(dest="following_action", required=True)
    p = sub_following.add_parser(
        "list",
        parents=[_json_parent],
        help="List what you follow, by group, with each one's latest line.",
    )
    p.add_argument(
        "--group",
        metavar="GROUP",
        help="Only this group (a name or prefix, as `pepper following list` shows it).",
    )
    p.set_defaults(handler=cmd_following_list)
    p = sub_following.add_parser(
        "show", parents=[_json_parent], help="One followed thing and its recent items."
    )
    p.add_argument("item", metavar="ITEM", help="Its id from `following list`, or a name prefix.")
    p.set_defaults(handler=cmd_following_show)

    p = sub_following.add_parser(
        "search",
        parents=[_json_parent],
        help="Find something to follow: a team, show, podcast, or a website's address. "
        "Prints numbered matches for 'following create N'.",
    )
    p.add_argument(
        "query",
        nargs="+",
        metavar="QUERY",
        help="A name (e.g. 'utah utes', 'the moth') or a web address.",
    )
    p.set_defaults(handler=cmd_following_search)
    p = sub_following.add_parser(
        "create",
        parents=[_json_parent],
        help="Follow number N from your last 'following search' (search first, even for a "
        "web address).",
    )
    p.add_argument(
        "number",
        metavar="N",
        help="A number from the last 'following search'.",
    )
    p.set_defaults(handler=cmd_following_create)
    p = sub_following.add_parser(
        "delete",
        parents=[_json_parent, _yes_parent],
        help="Stop following something (the app keeps it, with Follow again). Asks first.",
    )
    p.add_argument("item", metavar="ITEM", help="Its id from `following list`, or a name prefix.")
    p.set_defaults(handler=cmd_following_delete)

    p_feed = sub.add_parser(
        "feed",
        help="What's new in everything you follow, as the server ranks it: list, show.",
        description=(
            "The Pepper server's ranked list of the recent items of everything you follow "
            "(best first). 'feed list' prints it numbered; 'feed show N' shows item N of the "
            "last list in full. The CLI does no ranking of its own. Read-only; manage what you "
            "follow with 'following'."
        ),
    )
    sub_feed = p_feed.add_subparsers(dest="feed_action", required=True)
    p = sub_feed.add_parser(
        "list",
        parents=[_json_parent],
        help="The server's ranked list, numbered (for 'feed show N').",
    )
    p.add_argument("--limit", type=int, default=20, metavar="N", help="At most N items (20).")
    p.add_argument(
        "--group",
        metavar="GROUP",
        help="Only this group (a name or prefix, as `pepper following list` shows it).",
    )
    p.set_defaults(handler=cmd_feed_list)
    p = sub_feed.add_parser(
        "show", parents=[_json_parent], help="Item N of the last 'feed list' in full."
    )
    p.add_argument("item", metavar="N", help="A number from the last 'feed list' (up to 4 digits).")
    p.add_argument(
        "--transcript",
        action="store_true",
        help="A podcast episode's transcript (its show notes until one exists).",
    )
    p.add_argument(
        "--read",
        action="store_true",
        help="Fetch the article's page from its own site and print its readable text.",
    )
    p.add_argument(
        "--full", action="store_true", help="With --read: every paragraph, not the first twelve."
    )
    p.add_argument(
        "--open",
        action="store_true",
        help="Open the item's link in your default browser (the link is printed too).",
    )
    p.set_defaults(handler=cmd_feed_show)

    p = _add_gated_subparser(
        sub,
        "stickers",
        hidden=hidden,
        help_text="Your sticker book: the stickers Pepper's weekly Wrapped has awarded you.",
        description=(
            "List the stickers you have earned in the Sunday Wrapped, with each one's tier and how "
            "many weeks you earned it. --all adds the ones you have not earned yet and how to earn "
            "them. Only available once stickers are turned on for your account."
        ),
        parents=[_json_parent],
    )
    p.add_argument(
        "--all", action="store_true", help="Also list the stickers you have not earned yet."
    )
    p.set_defaults(handler=cmd_stickers)

    p = _add_gated_subparser(
        sub,
        "profile",
        hidden=hidden,
        help_text="Your profile links: friends page, public page and vanity names.",
        description=(
            "Show your friends-and-family page, your public page and your vanity /@name "
            "addresses, with their links. Read-only. Only available once profiles are turned on "
            "for your account."
        ),
        parents=[_json_parent],
    )
    p.set_defaults(handler=cmd_profile)

    p = _add_gated_subparser(
        sub,
        "usage",
        hidden=hidden,
        help_text="Your allowance: days saved, when it refills and what used it.",
        description=(
            "Show your allowance in days: how many you have saved (or how far behind you are), "
            "the next nights' refills, what is paused while it is used up, and what used it over "
            "the last 7 days. Read-only. Only available once the allowance view is turned on "
            "for your account."
        ),
        parents=[_json_parent],
    )
    p.set_defaults(handler=cmd_usage)

    p_hubs = sub.add_parser(
        "hubs",
        help="Your hubs: several rooms and your own notes and files gathered in one view.",
        description=(
            "A hub gathers rooms you are in and your own notes and files in one place, so you can "
            "ask Pepper about all of it at once. A hub moves nothing and shows nobody anything "
            "new: each person sees only the rooms they are in and their own items. Only "
            "available once hubs are turned on for your account."
        ),
    )
    sub_hubs = p_hubs.add_subparsers(dest="hubs_action", required=True)
    _hub_help = "Hub: its name, or its id (from ``hubs list``)."

    p = sub_hubs.add_parser(
        "list",
        help="List your hubs, the ones you took and the ones offered to you.",
        parents=[_json_parent],
    )
    p.set_defaults(handler=cmd_hubs_list)

    p = sub_hubs.add_parser(
        "show", help="Show one hub: its rooms and your items.", parents=[_json_parent]
    )
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_show)

    p = sub_hubs.add_parser("create", help="Make a new, empty hub.", parents=[_json_parent])
    p.add_argument("name", help="The hub's name.")
    p.set_defaults(handler=cmd_hubs_create)

    p = sub_hubs.add_parser("edit", help="Rename a hub.", parents=[_json_parent])
    p.add_argument("hub", help=_hub_help)
    p.add_argument("--name", required=True, help="The new name.")
    p.set_defaults(handler=cmd_hubs_edit)

    p = sub_hubs.add_parser(
        "delete",
        help="Delete one of your hubs. Its rooms, notes and files are not touched.",
        parents=[_json_parent, _yes_parent],
    )
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_delete)

    for verb, handler, text in (
        (
            "add",
            cmd_hubs_add,
            "Add a room you are in, or one of your own notes or files, to a hub.",
        ),
        ("remove", cmd_hubs_remove, "Take a room or one of your items out of a hub."),
    ):
        p = sub_hubs.add_parser(
            verb,
            help=text,
            parents=[_json_parent, *([_yes_parent] if verb == "remove" else [])],
        )
        p.add_argument("hub", help=_hub_help)
        what = p.add_mutually_exclusive_group(required=True)
        what.add_argument(
            "--room",
            metavar="ROOM",
            help="Room: its UUID, or a case-insensitive unique name prefix.",
        )
        what.add_argument(
            "--item",
            metavar="ARTIFACT",
            help="One of your notes or files: its number from 'artifacts list', or its id.",
        )
        p.set_defaults(handler=handler)

    p = sub_hubs.add_parser(
        "pin",
        help="Focus your chat with Pepper on one of your hubs.",
        parents=[_json_parent],
    )
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_pin)

    p = sub_hubs.add_parser("unpin", help="Take the chat focus off a hub.", parents=[_json_parent])
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_unpin)

    p = sub_hubs.add_parser(
        "share",
        help="Offer one of your hubs to the people who are in at least two of its rooms.",
        description=(
            "Offer the hub to the people in its rooms. A person sees the offer only while they "
            "are in at least two of the hub's rooms, and then only the rooms they are in. "
            "Sharing again changes the level."
        ),
        parents=[_json_parent],
    )
    p.add_argument("hub", help=_hub_help)
    p.add_argument(
        "--level",
        choices=("view", "edit"),
        help="What they may do. Choices: view, edit (rename it, add and remove rooms they are "
        "in). Omit to keep the level it is already shared at, or view.",
    )
    p.set_defaults(handler=cmd_hubs_share)

    p = sub_hubs.add_parser(
        "revoke",
        help="Stop sharing one of your hubs. Everyone who took it loses it.",
        parents=[_json_parent, _yes_parent],
    )
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_revoke)

    p = sub_hubs.add_parser("take", help="Take a hub someone offered you.", parents=[_json_parent])
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_take)

    p = sub_hubs.add_parser(
        "leave",
        help="Leave a hub you took, or turn down one you were offered.",
        parents=[_json_parent, _yes_parent],
    )
    p.add_argument("hub", help=_hub_help)
    p.set_defaults(handler=cmd_hubs_leave)

    p = sub_hubs.add_parser(
        "notify",
        help="Set your own notifications for the rooms of a hub, once.",
        description=(
            "Set your own notification level on every room of the hub you are in, or on one of "
            "them with --room. It is applied once: a room added later keeps its own setting."
        ),
        parents=[_json_parent],
    )
    p.add_argument("hub", help=_hub_help)
    p.add_argument(
        "--level",
        required=True,
        choices=("all", "mentions", "muted"),
        help="Choices: all (every message), mentions (@mentions only), muted.",
    )
    p.add_argument(
        "--room",
        metavar="ROOM",
        help="Only this room of the hub: its UUID, or a case-insensitive unique name prefix. "
        "Omit for every room of the hub you are in.",
    )
    p.set_defaults(handler=cmd_hubs_notify)

    p_graph = _add_gated_subparser(
        sub,
        "graph",
        hidden=hidden,
        help_text="Inspect the people Pepper has seen in your mail and meetings; merge duplicates.",
        description=(
            "Read what Pepper's entity graph holds: who someone is to you, when you last spoke, "
            "how close the tie is and your past meetings. The graph is built from mail headers and "
            "calendar attendees, and is only available once it is turned on for your account. "
            "Reads are read-only; merge, undo, not-same and household change the graph."
        ),
    )
    if "graph" in hidden:
        sub_graph = p_graph.add_subparsers(
            dest="graph_action", required=True, metavar="GRAPH_ACTION"
        )
    else:
        sub_graph = p_graph.add_subparsers(dest="graph_action", required=True)

    def add_graph_verb(sub: Any, name: str, **kwargs: Any) -> argparse.ArgumentParser:
        """Register a graph verb, leaving its help line out when the noun is hidden.

        Same reason as :func:`_add_gated_subparser`: omitting ``help`` creates no
        ``_ChoicesPseudoAction``, so the verb is absent from the help list, while
        ``argparse.SUPPRESS`` would print ``==SUPPRESS==``. The verb still parses and
        reaches its handler.
        """
        if "graph" in hidden:
            kwargs.pop("help", None)
        return sub.add_parser(name, **kwargs)

    p = add_graph_verb(
        sub_graph,
        "list",
        help="Your strongest ties, strongest first.",
        description=(
            "Your people, strongest tie first. With the people-page rollout each row also shows "
            "its labels, what is outstanding with them, and whether they are due a message."
        ),
        parents=[_json_parent, _before_parent],
    )
    p.add_argument(
        "--limit", type=int, default=10, metavar="N", help="How many people (default 10, max 50)."
    )
    p.add_argument(
        "--reach-out",
        action="store_true",
        help=(
            "Only the people it has been much longer than usual since you were in touch with, "
            "and with nothing scheduled soon. Needs the people-page rollout."
        ),
    )
    p.add_argument(
        "--label",
        metavar="LABEL_ID",
        help=(
            "Only the people wearing this label (see 'graph labels'). Needs the people-page "
            "rollout."
        ),
    )
    p.set_defaults(handler=cmd_graph_people)
    p = add_graph_verb(
        sub_graph,
        "labels",
        help="Your people labels, each with how many people wear it.",
        description="Your people labels by name, with each one's id for 'graph list --label'.",
        parents=[_json_parent],
    )
    p.set_defaults(handler=cmd_graph_labels)
    p = add_graph_verb(
        sub_graph,
        "label-create",
        help="Make a label for your people.",
        description=(
            "Make a people label (Family, Work, ...). It starts worn by nobody; put it on "
            "someone with 'graph person-labels'. Needs the people-page rollout."
        ),
        parents=[_json_parent],
    )
    p.add_argument("name", metavar="NAME", help="The label's name.")
    p.add_argument("--colour", metavar="COLOUR", help="The label's colour (optional).")
    p.set_defaults(handler=cmd_graph_label_create)
    p = add_graph_verb(
        sub_graph,
        "label-update",
        help="Rename a label or change its colour.",
        description=(
            "Rename a label or recolour it; pass at least one of --name or --colour. "
            "--colour '' clears the colour. Needs the people-page rollout."
        ),
        parents=[_json_parent],
    )
    p.add_argument("label_id", metavar="LABEL_ID", help="A label id (see 'graph labels').")
    p.add_argument("--name", metavar="NAME", help="The label's new name.")
    p.add_argument(
        "--colour",
        metavar="COLOUR",
        help="The label's new colour (an empty value clears it).",
    )
    p.set_defaults(handler=cmd_graph_label_update)
    p = add_graph_verb(
        sub_graph,
        "label-delete",
        help="Delete a label you made.",
        description=(
            "Delete a label for good. People wearing it keep the rest of their labels; "
            "the label itself cannot be brought back. Needs the people-page rollout."
        ),
        parents=[_json_parent, _yes_parent],
    )
    p.add_argument("label_id", metavar="LABEL_ID", help="A label id (see 'graph labels').")
    p.set_defaults(handler=cmd_graph_label_delete)
    p = add_graph_verb(
        sub_graph,
        "person-labels",
        help="Set the labels a person wears.",
        description=(
            "Replace a person's labels wholesale: pass each label id with --label "
            "(repeatable), or no --label to clear them all. Needs the people-page rollout."
        ),
        parents=[_json_parent],
    )
    p.add_argument("entity_id", metavar="ID", help="A person's id (see 'graph list').")
    p.add_argument(
        "--label",
        action="append",
        default=[],
        metavar="LABEL_ID",
        help="A label id to set (repeatable, up to 400); omit to clear all labels.",
    )
    p.set_defaults(handler=cmd_graph_person_labels)
    p = add_graph_verb(
        sub_graph,
        "birthday",
        help="Set or clear a person's birthday.",
        description=(
            "Set a person's birthday with --month and --day (and --year when known), or "
            "clear it with --clear. Needs the people-page rollout."
        ),
        parents=[_json_parent],
    )
    p.add_argument("entity_id", metavar="ID", help="A person's id (see 'graph list').")
    p.add_argument("--month", type=int, metavar="N", help="The month, 1 to 12.")
    p.add_argument("--day", type=int, metavar="N", help="The day of the month, 1 to 31.")
    p.add_argument("--year", type=int, metavar="YYYY", help="The year, 1 to 9999 (optional).")
    clear = p.add_mutually_exclusive_group()
    clear.add_argument(
        "--clear", action="store_true", help="Clear the birthday instead of setting it."
    )
    p.set_defaults(handler=cmd_graph_birthday)
    p = add_graph_verb(
        sub_graph,
        "meeting",
        help="The People section of one meeting: who is coming and what is open with them.",
        description=(
            "Each attendee the graph holds, strongest tie first, with their labels and the to-dos "
            "open with them; when you all last met; and your notes that name them. Needs the "
            "people-page rollout."
        ),
        parents=[_json_parent],
    )
    p.add_argument("event", metavar="EVENT_ID", help="A calendar event id (see 'graph upcoming').")
    p.set_defaults(handler=cmd_graph_meeting)
    p = add_graph_verb(
        sub_graph,
        "search",
        help="Look a person up by email address or part of a name.",
        description="An exact email address, else part of a name or address.",
        parents=[_json_parent, _before_parent],
    )
    p.add_argument("query", metavar="QUERY", help="An email address or part of a name.")
    p.add_argument(
        "--limit", type=int, default=10, metavar="N", help="How many people (default 10, max 50)."
    )
    p.set_defaults(handler=cmd_graph_people)
    p = add_graph_verb(
        sub_graph,
        "show",
        help="The attendees of one calendar event, as cards.",
        parents=[_json_parent],
    )
    p.add_argument("event", metavar="EVENT_ID", help="A calendar event id (see 'graph upcoming').")
    p.set_defaults(handler=cmd_graph_brief)
    p = add_graph_verb(
        sub_graph,
        "upcoming",
        help="Your next meetings the graph knows, with each attendee's card.",
        parents=[_json_parent],
    )
    p.add_argument(
        "--limit", type=int, default=5, metavar="N", help="How many meetings (default 5, max 50)."
    )
    p.set_defaults(handler=cmd_graph_upcoming)
    p = add_graph_verb(
        sub_graph,
        "person",
        help="One of your people: addresses, tie, upcoming meetings, projects, rooms and notes.",
        description=(
            "A person's page, the same one the People page shows. A sensitive person shows only "
            "the header and upcoming meetings unless you pass --reveal. Needs the people-page "
            "rollout."
        ),
        parents=[_json_parent],
    )
    p.add_argument("entity_id", metavar="ID", help="A person's id (see 'graph list').")
    p.add_argument(
        "--reveal", action="store_true", help="Show the rest of a person marked sensitive."
    )
    p.set_defaults(handler=cmd_graph_person)
    p = add_graph_verb(
        sub_graph,
        "activity",
        help="A person's mail, meetings and room messages, newest first, ten at a time.",
        description=(
            "Your mail, meetings and room messages with one person, newest first, ten at a time. "
            "Subjects and titles are read live from your accounts and are blank when they could "
            "not be read in time. Needs the people-page rollout."
        ),
        parents=[_json_parent, _before_parent],
    )
    p.add_argument("entity_id", metavar="ID", help="A person's id (see 'graph list').")
    p.add_argument(
        "--reveal", action="store_true", help="Show the activity of a person marked sensitive."
    )
    p.set_defaults(handler=cmd_graph_activity)
    p = add_graph_verb(
        sub_graph,
        "entity",
        help="One of your entities: its edges by type, and its catalog entry.",
        description=(
            "An entity page: the entity, the shared catalog entry it points at, and its edges "
            "listed by type (follows included). A merged-away id shows the entity it became."
        ),
        parents=[_json_parent],
    )
    p.add_argument(
        "--room",
        metavar="ROOM",
        help=(
            "Read the room's own entity page (its follows and inferred interest) instead of "
            "yours. " + _ROOM_ARG_HELP + " Needs the room to be on the entity-graph-rooms "
            "rollout."
        ),
    )
    p.add_argument("entity_id", metavar="ID", help="An entity id (see 'graph list').")
    p.add_argument(
        "--history", action="store_true", help="Include closed edges, marked with when they closed."
    )
    p.set_defaults(handler=cmd_graph_entity)
    p = add_graph_verb(
        sub_graph,
        "stories",
        help="News stories: the ones you opened, then active ones in your feeds.",
        description=(
            "The news stories you opened, ranked by your interest in them, then the active "
            "stories in your feeds you have not opened. A story collects the items different "
            "feeds published about one event."
        ),
        parents=[_json_parent],
    )
    p.add_argument(
        "--room",
        metavar="ROOM",
        help=(
            "Read the room's stories (from its feeds and its own graph) instead of yours. "
            + _ROOM_ARG_HELP
            + " Needs the room to be on the entity-graph-rooms rollout."
        ),
    )
    p.add_argument("--mine", action="store_true", help="Only the stories you opened.")
    p.add_argument(
        "--limit",
        type=int,
        default=20,
        metavar="N",
        help="How many of each part (default 20, max 50).",
    )
    p.set_defaults(handler=cmd_graph_stories)
    p = add_graph_verb(
        sub_graph,
        "story",
        help="One news story: its items, the names it carries and your interest.",
        description=(
            "A story page by any id it had. A merged story's old id shows the story it became."
        ),
        parents=[_json_parent],
    )
    p.add_argument(
        "--room",
        metavar="ROOM",
        help="Read the room's page for the story. " + _ROOM_ARG_HELP,
    )
    p.add_argument("story_id", metavar="STORY_ID", help="A story id (see 'graph stories').")
    p.set_defaults(handler=cmd_graph_story)
    p = add_graph_verb(
        sub_graph,
        "catalog",
        help="A catalog entry and the entities of yours that link to it.",
        description=(
            "A catalog page by id, or by one external id with --scheme and --value. Only an "
            "entry your own graph links to is readable."
        ),
        parents=[_json_parent],
    )
    p.add_argument("catalog_id", nargs="?", metavar="ID", help="A catalog entry id.")
    p.add_argument("--scheme", choices=_GRAPH_SCHEMES, help="Look up by this kind of external id.")
    p.add_argument("--value", help="The external id to look up (with --scheme).")
    p.add_argument(
        "--history", action="store_true", help="Include closed edges, marked with when they closed."
    )
    p.set_defaults(handler=cmd_graph_catalog)
    p = add_graph_verb(
        sub_graph,
        "merge",
        help="Merge two of your entities into one.",
        description=(
            "Merge FROM_ID into INTO_ID. The server decides which of the two keeps its row; the "
            "result names it. A refusal (different kind, two linked people, already merged) is "
            "shown with its reason and exits 1."
        ),
        parents=[_json_parent],
    )
    p.add_argument("from_id", metavar="FROM_ID", help="The entity to merge away.")
    p.add_argument("into_id", metavar="INTO_ID", help="The entity to merge it into.")
    p.set_defaults(handler=cmd_graph_merge)
    p = add_graph_verb(
        sub_graph,
        "merges",
        help="The merge history of one entity (undone merges included).",
        parents=[_json_parent],
    )
    p.add_argument("entity_id", metavar="ID", help="An entity id (see 'graph list').")
    p.set_defaults(handler=cmd_graph_merges)
    p = add_graph_verb(
        sub_graph,
        "undo",
        help="Undo one of your merges (last in, first out).",
        description=(
            "Undo the merge with this log id (see 'graph merges'). Undoing also marks the pair "
            "as not the same, so no automatic join redoes it."
        ),
        parents=[_json_parent],
    )
    p.add_argument("log_id", metavar="LOG_ID", help="A merge log id (see 'graph merges').")
    p.set_defaults(handler=cmd_graph_undo)
    p = add_graph_verb(
        sub_graph,
        "duplicates",
        help="People who look like the same person.",
        description="Likely duplicates, computed now. Act with 'graph merge' or 'graph not-same'.",
        parents=[_json_parent],
    )
    p.set_defaults(handler=cmd_graph_duplicates)
    p = add_graph_verb(
        sub_graph,
        "not-same",
        help="Say two entities are different people.",
        description="Mark a pair as different people so they are not joined automatically.",
        parents=[_json_parent],
    )
    p.add_argument("a_id", metavar="A_ID", help="One entity id.")
    p.add_argument("b_id", metavar="B_ID", help="The other entity id.")
    p.set_defaults(handler=cmd_graph_not_same)
    p = add_graph_verb(
        sub_graph,
        "suggestions",
        help='Pepper\'s open "same thing?" questions about your entities.',
        description=(
            "Pairs Pepper half-matched (a new name that looks like one you already have), "
            "newest first. Answer one with 'graph decide'."
        ),
        parents=[_json_parent],
    )
    p.add_argument("--entity", metavar="ID", help="Only the questions about this entity.")
    p.set_defaults(handler=cmd_graph_suggestions)
    p = add_graph_verb(
        sub_graph,
        "decide",
        help='Answer one "same thing?" question.',
        description=(
            "same joins the pair (undo it with 'graph undo'), different keeps them apart for "
            "good, and not-sure asks again in 30 days."
        ),
        parents=[_json_parent],
    )
    p.add_argument(
        "suggestion_id", metavar="SUGGESTION_ID", help="A question id (see 'graph suggestions')."
    )
    p.add_argument("answer", choices=_GRAPH_ANSWERS, help="Your answer.")
    p.set_defaults(handler=cmd_graph_decide)
    p = add_graph_verb(
        sub_graph,
        "households",
        help="Your households: shared addresses kept off every person.",
        parents=[_json_parent],
    )
    p.set_defaults(handler=cmd_graph_households)
    p = add_graph_verb(
        sub_graph,
        "household-create",
        help="Make a household from an address.",
        description=(
            "A household holds a shared address (a home mailbox) so mail to it lands on the "
            "household rather than on one person. You are always a member; add others with "
            "--member."
        ),
        parents=[_json_parent],
    )
    p.add_argument("name", metavar="NAME", help="The household's name.")
    p.add_argument("address", metavar="ADDRESS", help="The shared address (an email address).")
    p.add_argument(
        "--member",
        action="append",
        default=[],
        metavar="ID",
        help="Another member's person entity id (repeatable, up to 20).",
    )
    p.set_defaults(handler=cmd_graph_household_create)
    p = add_graph_verb(
        sub_graph, "household-add", help="Add a person to a household.", parents=[_json_parent]
    )
    p.add_argument("household_id", metavar="HOUSEHOLD_ID", help="A household id.")
    p.add_argument("entity_id", metavar="ID", help="The person entity to add.")
    p.set_defaults(handler=cmd_graph_household_add)
    p = add_graph_verb(
        sub_graph,
        "household-remove",
        help="Remove a member from a household (you, unless --member is given).",
        parents=[_json_parent],
    )
    p.add_argument("household_id", metavar="HOUSEHOLD_ID", help="A household id.")
    p.add_argument("--member", metavar="ID", help="The person entity to remove (default: you).")
    p.set_defaults(handler=cmd_graph_household_remove)
    p = add_graph_verb(
        sub_graph,
        "household-dissolve",
        help="Undo a household: its address goes back to a person.",
        parents=[_json_parent],
    )
    p.add_argument("household_id", metavar="HOUSEHOLD_ID", help="A household id.")
    p.add_argument(
        "--into",
        metavar="ID",
        help="The person entity the address goes back to (default: the household becomes one).",
    )
    p.set_defaults(handler=cmd_graph_household_dissolve)
    p = add_graph_verb(
        sub_graph,
        "me",
        help="List the addresses you marked as your own; 'me mark' and 'me unmark' change them.",
        description=(
            "Addresses you mark as yours (an old work address, a second inbox) leave the graph: "
            "an entity that had only those goes away, and mail to or from them makes no new "
            "entity. Bare 'graph me' lists them."
        ),
    )
    # ``--json`` may come before the verb or after it; the verbs' copy defaults to SUPPRESS so it
    # cannot overwrite a flag given first (as in ``calendar publish``).
    p.add_argument("--json", action="store_true", default=False, help="JSON out.")
    p.set_defaults(handler=cmd_graph_me)
    me_json = argparse.ArgumentParser(add_help=False)
    me_json.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit JSON on stdout instead of text (also on when PEPPER_JSON=1).",
    )
    sub_me = p.add_subparsers(
        dest="graph_me_action",
        metavar="ME_ACTION" if "graph" in hidden else "{mark,unmark}",
    )
    p = add_graph_verb(
        sub_me,
        "mark",
        help="Mark an entity's addresses as yours.",
        description=(
            "Mark ENTITY_ID's email addresses as yours: --address (repeatable, up to 50) for "
            "the ones you name, or --all for every one it has. An entity left with none of its "
            "own addresses leaves the graph. A refusal prints its reason and exits 1."
        ),
        parents=[me_json],
    )
    p.add_argument("entity_id", metavar="ENTITY_ID", help="A person entity id (see 'graph list').")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument(
        "--address",
        action="append",
        metavar="ADDRESS",
        help="An email address the entity has (repeatable, up to 50).",
    )
    which.add_argument("--all", action="store_true", help="Every email address the entity has.")
    p.set_defaults(handler=cmd_graph_me_mark)
    p = add_graph_verb(
        sub_me,
        "unmark",
        help="Take one address off your marks.",
        description=(
            "Stop treating ADDRESS as yours. An entity the mark removed does not come back; the "
            "next mail to or from the address makes a new one."
        ),
        parents=[me_json],
    )
    p.add_argument("address", metavar="ADDRESS", help="The email address to unmark.")
    p.set_defaults(handler=cmd_graph_me_unmark)

    p_todos = sub.add_parser(
        "todos",
        help=(
            "Your tracked action items. ``list`` to see them, ``create`` to add one, "
            "``done``/``dismiss`` to close one."
        ),
    )
    # Nested subparser: ``pepper todos list`` / ``add`` / ``done`` /
    # ``dismiss``. ``required=True`` so bare ``pepper todos`` prints help.
    sub_todos = p_todos.add_subparsers(dest="todos_action", required=True)

    p_todos_list = sub_todos.add_parser("list", help="List your todos (open by default).")
    p_todos_list.add_argument(
        "--status",
        choices=("open", "done", "dismissed", "all"),
        default="open",
        help="Which todos to show (default: open).",
    )
    p_todos_list.add_argument("--json", action="store_true", help="Emit the raw JSON response.")
    list_scope = p_todos_list.add_mutually_exclusive_group()
    list_scope.add_argument(
        "--mine",
        action="store_true",
        help="Only what someone asked of you (any room; with --room, that room's).",
    )
    list_scope.add_argument(
        "--asked",
        action="store_true",
        help="Only what you asked of someone else (needs --room).",
    )
    p_todos_list.set_defaults(handler=cmd_todo_list)

    p_todos_add = sub_todos.add_parser("create", help="Create a todo.", parents=[_json_parent])
    # ``nargs="+"`` so ``pepper todos create buy milk`` joins unquoted words
    # into one title, mirroring ``pepper chat``'s message handling.
    p_todos_add.add_argument("title", nargs="+", help="The todo title. Multi-word OK.")
    p_todos_add.add_argument("--details", help="Optional longer description.")
    p_todos_add.add_argument(
        "--due",
        help="Soft deadline: 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' (your local time; "
        "with --room, 'YYYY-MM-DD' only).",
    )
    p_todos_add.add_argument("--priority", help="Free-form priority label, e.g. high.")
    p_todos_add.add_argument(
        "--next-action",
        metavar="TEXT",
        help="The next concrete step. Left off, Pepper writes one.",
    )
    p_todos_add.add_argument(
        "--assignee",
        metavar="PERSON",
        help="Ask this room member to do it (needs --room): a name or unique name prefix, "
        "or a person id from 'pepper members list'.",
    )
    p_todos_add.set_defaults(handler=cmd_todo_create)

    p_todos_edit = sub_todos.add_parser(
        "edit",
        help="Change a todo's title, details, due date, priority, next action or assignee.",
        parents=[_json_parent],
    )
    p_todos_edit.add_argument("todo_id", help=_TODO_REF_HELP)
    p_todos_edit.add_argument("--title", help="New title.")
    p_todos_edit.add_argument("--details", help="New details.")
    p_todos_edit.add_argument(
        "--due",
        help="New soft deadline: 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' (your local time; "
        "with --room, 'YYYY-MM-DD' only).",
    )
    p_todos_edit.add_argument("--priority", help="New priority label.")
    edit_next = p_todos_edit.add_mutually_exclusive_group()
    edit_next.add_argument("--next-action", metavar="TEXT", help="Set the next action.")
    edit_next.add_argument(
        "--clear-next-action",
        action="store_true",
        help=(
            "Drop the next action. Yours goes back to Pepper; "
            "Pepper's own stays gone until the todo changes."
        ),
    )
    edit_next.add_argument(
        "--accept-suggestion",
        action="store_true",
        help="Make Pepper's suggested next action the next action.",
    )
    edit_next.add_argument(
        "--dismiss-suggestion",
        action="store_true",
        help="Dismiss Pepper's suggested next action.",
    )
    p_todos_edit.add_argument(
        "--assignee",
        metavar="PERSON",
        help="Ask this room member to do it, or hand an ask to them (needs --room).",
    )
    p_todos_edit.add_argument(
        "--clear",
        action="append",
        choices=("details", "priority", "due"),
        default=[],
        help="Remove that field. Repeat to remove several.",
    )
    p_todos_edit.set_defaults(handler=cmd_todo_edit)

    for name, handler, text in (
        ("done", cmd_todo_done, "Mark a todo done, as ticking it on Schedule does."),
        ("dismiss", cmd_todo_dismiss, "Dismiss a todo (close without completing)."),
        ("reopen", cmd_todo_reopen, "Put a done or dismissed todo back on the list."),
    ):
        p_todo = sub_todos.add_parser(name, help=text, parents=[_json_parent])
        p_todo.add_argument("todo_id", help=_TODO_REF_HELP)
        p_todo.set_defaults(handler=handler)
    sub_todos.choices["dismiss"].add_argument(
        "--reason",
        help="Optional. Why you are dismissing it, sent with the dismissal as given.",
    )
    for name in ("list", "create", "edit", "done", "dismiss", "reopen"):
        sub_todos.choices[name].add_argument(
            "--room", help=_GROUP_ARG_HELP + " Acts on the room's todos instead of yours."
        )

    p_tasks = sub.add_parser(
        "scheduled-tasks",
        help=(
            "Your scheduled prompts. ``list``/``show``/``runs``/``thread`` to "
            "inspect, ``create``/``edit`` to change one, ``pause``/``resume`` to "
            "take it off and put it back on the schedule, ``renew`` to keep "
            "one going, ``delete`` to remove one of yours for good."
        ),
    )
    sub_tasks = p_tasks.add_subparsers(dest="scheduled_tasks_action", required=True)

    p_tasks_list = sub_tasks.add_parser(
        "list", help="List your scheduled tasks (active only).", parents=[_json_parent]
    )
    p_tasks_list.add_argument(
        "--all",
        action="store_true",
        help="Include paused tasks and spent one-offs.",
    )
    p_tasks_list.set_defaults(handler=cmd_scheduled_task_list)

    p_tasks_show = sub_tasks.add_parser(
        "show", help="Show one task's config and its last run.", parents=[_json_parent]
    )
    p_tasks_show.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_show.set_defaults(handler=cmd_scheduled_task_show)

    p_tasks_runs = sub_tasks.add_parser(
        "runs",
        help="A task's fire history, newest first.",
        parents=[_json_parent, _before_parent],
    )
    p_tasks_runs.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_runs.add_argument(
        "--limit", type=int, default=20, help="Number of runs (default 20, max 100)."
    )
    p_tasks_runs.set_defaults(handler=cmd_scheduled_task_runs)

    p_tasks_thread = sub_tasks.add_parser(
        "thread",
        help="A task's own conversation (its results and your replies).",
        parents=[_json_parent, _before_parent],
    )
    p_tasks_thread.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_thread.add_argument(
        "--limit", type=int, default=20, help="Number of messages (default 20, max 100)."
    )
    p_tasks_thread.set_defaults(handler=cmd_scheduled_task_thread)

    p_tasks_add = sub_tasks.add_parser(
        "create",
        help="Schedule a new task. Pass exactly one of --cron or --at, and --prompt.",
        parents=[_json_parent],
    )
    p_tasks_add.add_argument(
        "name", help="Slug for the task (lowercase letters, digits, hyphens; 1-64 chars)."
    )
    p_tasks_add.add_argument(
        "--prompt",
        help=(
            "What the agent should do when it fires, written as if you were "
            "asking at that moment. Don't include delivery instructions — "
            "that's --to's job. Required, except with --room and --skill."
        ),
    )
    p_tasks_add.add_argument(
        "--skill",
        metavar="NAME",
        help=(
            "With --room: run a skill shared with that room when it fires "
            "(alone, or alongside --prompt). Not for personal tasks."
        ),
    )
    p_tasks_add.add_argument("--cron", help="Five-field cron for a recurring task ('0 8 * * 1-5').")
    p_tasks_add.add_argument(
        "--at",
        help=(
            "One-off fire time: 'YYYY-MM-DD HH:MM' in your local time. "
            "Mutually exclusive with --cron."
        ),
    )
    p_tasks_add.add_argument(
        "--timezone",
        help="IANA zone the cron fires in, pinned (default: your profile zone). Cron tasks only.",
    )
    p_tasks_add.add_argument("--description", help="Short label shown in listings.")
    p_tasks_add.add_argument(
        "--to",
        action="append",
        choices=_ANY_DESTINATION_CHOICES,
        metavar="DEST",
        help=(
            "Where to announce the result; repeatable. "
            f"Choices: {_TO_CHOICES_TEXT}. Omit to use your default "
            "notification channel (with --room, to let the server pick the room's delivery)."
        ),
    )
    p_tasks_add.add_argument(
        "--silent",
        action="store_true",
        help="Announce nowhere — the result still lands in the task's own thread.",
    )
    p_tasks_add.set_defaults(handler=cmd_scheduled_task_create)

    p_tasks_edit = sub_tasks.add_parser(
        "edit",
        help="Change an existing task. Only the flags you pass are written.",
        parents=[_json_parent],
    )
    p_tasks_edit.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_edit.add_argument("--prompt", help="Replace what the agent does when it fires.")
    p_tasks_edit.add_argument("--cron", help="New cron (recurring tasks only).")
    p_tasks_edit.add_argument("--at", help="New fire time, local (one-off tasks only).")
    p_tasks_edit.add_argument("--timezone", help="New pinned zone (recurring tasks only).")
    p_tasks_edit.add_argument("--description", help="Replace the label.")
    p_tasks_edit.add_argument(
        "--clear-description",
        action="store_true",
        help="Remove the label entirely (distinct from leaving it alone).",
    )
    p_tasks_edit.add_argument(
        "--to",
        action="append",
        choices=_ANY_DESTINATION_CHOICES,
        metavar="DEST",
        help=(
            "Where to announce the result, replacing the whole set; repeatable. "
            f"Choices: {_TO_CHOICES_TEXT}."
        ),
    )
    p_tasks_edit.add_argument(
        "--default",
        action="store_true",
        dest="use_default",
        help="Follow your notification preference instead of a pinned set. Not with --room.",
    )
    p_tasks_edit.add_argument(
        "--silent",
        action="store_true",
        help="Announce nowhere. Distinct from --default: a later change to your "
        "notification preference won't un-silence it.",
    )
    p_tasks_edit.add_argument(
        "--deliver-topic",
        metavar="NAME",
        help="With --room and --to room: the name of the room topic the result is posted into.",
    )
    p_tasks_edit.set_defaults(handler=cmd_scheduled_task_edit)

    p_tasks_delete = sub_tasks.add_parser(
        "delete",
        help="Delete a task for good, with its history. Pause keeps it.",
        parents=[_json_parent, _yes_parent],
    )
    p_tasks_delete.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_delete.set_defaults(handler=cmd_scheduled_task_delete)

    p_tasks_pause = sub_tasks.add_parser(
        "pause",
        help="Take a task off the schedule. Its history is kept and it can be resumed.",
        parents=[_json_parent],
    )
    p_tasks_pause.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_pause.set_defaults(handler=cmd_scheduled_task_pause)

    p_tasks_resume = sub_tasks.add_parser(
        "resume",
        help="Put a paused task back on the schedule, next fire re-derived.",
        parents=[_json_parent],
    )
    p_tasks_resume.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_resume.set_defaults(handler=cmd_scheduled_task_resume)

    p_tasks_renew = sub_tasks.add_parser(
        "renew",
        help="Keep a task going past its renewal warning. Prints the server's reason if refused.",
        parents=[_json_parent],
    )
    p_tasks_renew.add_argument("task", help=_TASK_ARG_HELP)
    p_tasks_renew.set_defaults(handler=cmd_scheduled_task_renew)

    for name in ("show", "runs", "thread", "renew", "delete"):
        sub_tasks.choices[name].add_argument(
            "--room",
            metavar="ROOM",
            help=(
                _ROOM_ARG_HELP
                + (
                    " Any member can read a room's tasks."
                    if name not in ("renew", "delete")
                    else f" Only a room owner can {name} one."
                )
            ),
        )
    for name in ("list", "create", "pause", "resume"):
        sub_tasks.choices[name].add_argument(
            "--room",
            help=(
                _GROUP_ARG_HELP + " Acts on the room's scheduled tasks instead of yours. "
                "Any member can list them; only a room owner can change them."
            ),
        )
    sub_tasks.choices["edit"].add_argument(
        "--room",
        metavar="ROOM",
        help=(
            f"{_ROOM_ARG_HELP} Edits the room's task instead of yours: prompt, schedule, "
            "label and delivery in one atomic request. Only a room owner can. "
            "To pause or resume it use those commands."
        ),
    )
    sub_tasks.choices["create"].add_argument(
        "--deliver-topic",
        metavar="NAME",
        help="With --room and --to room: the name of the room topic the result is posted into.",
    )

    p_skills = sub.add_parser(
        "skills",
        help=(
            "Your skill library. ``list``/``show`` to inspect, ``create``/``edit`` "
            "to author in $EDITOR or from --file, ``delete`` to remove one of yours. "
            "``share``/``revoke`` with --room put one in a room or take it out."
        ),
    )
    sub_skills = p_skills.add_subparsers(dest="skills_action", required=True)

    p_skills_list = sub_skills.add_parser(
        "list", help="List your skills and Pepper's built-ins.", parents=[_json_parent]
    )
    p_skills_list.set_defaults(handler=cmd_skills_list)

    p_skills_show = sub_skills.add_parser(
        "show", help="Print one skill as SKILL.md.", parents=[_json_parent]
    )
    p_skills_show.add_argument("name", help="Skill name (from ``skills list``).")
    p_skills_show.set_defaults(handler=cmd_skills_show)

    p_skills_new = sub_skills.add_parser(
        "create",
        help="Author a new skill in $EDITOR (or from --file) and save it.",
        parents=[_json_parent],
    )
    p_skills_new.add_argument("name", help="Slug name for the new skill.")
    p_skills_new.add_argument(
        "--file",
        metavar="PATH",
        help="Read the SKILL.md document from this path, or '-' for stdin, instead of $EDITOR.",
    )
    p_skills_new.set_defaults(handler=cmd_skills_create)

    p_skills_edit = sub_skills.add_parser(
        "edit",
        help=(
            "Edit a skill in $EDITOR. Editing a built-in creates a shadowing "
            "override on your account."
        ),
        parents=[_json_parent],
    )
    p_skills_edit.add_argument("name", help="Skill name (from ``skills list``).")
    p_skills_edit.add_argument(
        "--file",
        metavar="PATH",
        help="Read the new SKILL.md document from this path, or '-' for stdin, instead of $EDITOR.",
    )
    p_skills_edit.set_defaults(handler=cmd_skills_edit)

    p_skills_delete = sub_skills.add_parser(
        "delete",
        help="Delete one of YOUR skills (built-ins can't be deleted).",
        parents=[_yes_parent, _json_parent],
    )
    p_skills_delete.add_argument("name", help="Skill name (from ``skills list``).")
    p_skills_delete.set_defaults(handler=cmd_skills_delete)

    p_skills_share = sub_skills.add_parser(
        "share",
        help=(
            "Share one of YOUR skills with a room, or a built-in one if you own the room. "
            "The room gets a live reference, not a copy: your later edits show there too."
        ),
        parents=[_json_parent],
    )
    p_skills_share.add_argument(
        "name", help="Name of one of your own skills, or a built-in if you own the room."
    )
    p_skills_share.add_argument("--room", required=True, help=_GROUP_ARG_HELP)
    p_skills_share.set_defaults(handler=cmd_skills_share)

    p_skills_revoke = sub_skills.add_parser(
        "revoke",
        help=(
            "Stop sharing a skill with a room. The skill itself is untouched. "
            "Its owner can always do this; a room owner can in a channel."
        ),
        parents=[_yes_parent, _json_parent],
    )
    p_skills_revoke.add_argument("name", help=_ROOM_SKILL_ARG_HELP)
    p_skills_revoke.add_argument("--room", required=True, help=_GROUP_ARG_HELP)
    p_skills_revoke.set_defaults(handler=cmd_skills_revoke)

    for name in ("list", "show"):
        sub_skills.choices[name].add_argument(
            "--room",
            help=(
                _GROUP_ARG_HELP + " Reads the skills shared with the room instead of "
                "your own library. Any member can."
            ),
        )
    for name in ("create", "edit", "delete"):
        # Accepted so the refusal can explain itself (exit 2) instead of
        # argparse's "unrecognized arguments".
        sub_skills.choices[name].add_argument(
            "--room",
            help="Not available: a room never owns a skill. See ``skills share``.",
        )

    # --- rooms, topics, messages, attachments (§4) ---------------------------------------
    # ``groups`` is a retired noun (§7); its leaves live under the nouns below and
    # ``members``, ``sharing`` and ``apps``.
    _add_renamed_stub(
        sub,
        "groups",
        "use 'pepper rooms', 'topics', 'messages', 'attachments', 'members', 'sharing' "
        "or 'apps' (run 'pepper --help')",
    )

    p_rooms = sub.add_parser(
        "rooms",
        help=(
            "Your rooms. ``list``/``show`` to inspect, ``create``/``edit`` to change, "
            "``watch`` to follow events."
        ),
    )
    sub_rooms = p_rooms.add_subparsers(dest="rooms_action", required=True)

    p = sub_rooms.add_parser(
        "list", parents=[_json_parent], help="List your rooms (unarchived by default)."
    )
    p.add_argument(
        "--archived", action="store_true", help="List only archived rooms, instead of the default."
    )
    p.set_defaults(handler=cmd_rooms_list)

    p = sub_rooms.add_parser(
        "show",
        parents=[_json_parent],
        help="One room's info: kind, members + roles, topics, installed apps.",
    )
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.set_defaults(handler=cmd_rooms_show)

    p = sub_rooms.add_parser(
        "create",
        parents=[_json_parent],
        # ``--name`` is checked in the handler (so a missing one is a J8 usage error under
        # --json), which leaves argparse thinking it is optional: say it is required here.
        usage="%(prog)s [-h] [--json] --name NAME [PERSON ...]",
        help="Create a named room, optionally inviting people (--name is required).",
    )
    p.add_argument(
        "--name",
        help="Room name. Required: email and text threads are created by the system, not here.",
    )
    p.add_argument(
        "people",
        nargs="*",
        metavar="PERSON",
        help=(
            "Email, phone, or a contact's name (looked up in your Contacts). Optional: leave "
            "them out to create a room with just you and Pepper."
        ),
    )
    p.set_defaults(handler=cmd_rooms_create)

    p = sub_rooms.add_parser("edit", parents=[_json_parent], help="Change a room (its name).")
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.add_argument("--name", required=True, help="The new room name.")
    p.set_defaults(handler=cmd_rooms_edit)

    p = sub_rooms.add_parser(
        "archive", parents=[_json_parent], help="Archive a room (your view only)."
    )
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.add_argument(
        "--yes", action="store_true", help="Accepted and ignored: archiving asks nothing."
    )
    p.set_defaults(handler=cmd_rooms_archive)
    p = sub_rooms.add_parser("unarchive", parents=[_json_parent], help="Unarchive a room.")
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.set_defaults(handler=cmd_rooms_unarchive)
    p = sub_rooms.add_parser(
        "leave", parents=[_json_parent, _yes_parent], help="Leave an open room."
    )
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.set_defaults(handler=cmd_rooms_leave)
    p = sub_rooms.add_parser(
        "mute",
        parents=[_json_parent],
        help="Stop push notifications from a room (your devices only).",
    )
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.set_defaults(handler=cmd_rooms_mute)
    p = sub_rooms.add_parser(
        "unmute", parents=[_json_parent], help="Resume push notifications from a room."
    )
    p.add_argument("room", help=_ROOM_ARG_HELP)
    p.set_defaults(handler=cmd_rooms_unmute)

    p = sub_rooms.add_parser(
        "activity",
        parents=[_room_parent(omitted="Omit for all your rooms."), _json_parent],
        help="Newest messages from others in your rooms' topics.",
    )
    p.add_argument(
        "--since",
        metavar="TIME",
        help="ISO-8601 time (the route takes a time, not a cursor). Default: 24 hours ago.",
    )
    p.set_defaults(handler=cmd_rooms_activity)

    p_rooms_watch = sub_rooms.add_parser(
        "watch",
        help="Stream your rooms' events as an agent member (one line per event).",
        description=(
            "Follow the event stream of the agent whose token you are signed in with "
            "(a pep_agt_ token). Prints one line per event, reconnecting from the last "
            "cursor with backoff when the stream drops, and exits non-zero if the "
            "token is revoked. Events carry ids, not message bodies: read a body "
            "with 'messages list'. --room (and --topic) narrow the stream on the server "
            "to one room, or one topic in it; a server that cannot do that is an "
            "error, never a wider stream. Under --room, a mention of you in another "
            "room is not shown; under --topic, room-wide events (membership, room "
            "renames) are not shown either."
        ),
    )
    p_rooms_watch.add_argument(
        "--room",
        default=None,
        metavar="ROOM",
        help="Only this room's events (an id, or a name or unique name prefix). "
        "Exit 2 if it does not resolve or you are not a member.",
    )
    p_rooms_watch.add_argument(
        "--topic",
        default=None,
        metavar="TOPIC",
        help="Only this topic's events, within --room (required). Without it, every "
        "topic in the room.",
    )
    p_rooms_watch.add_argument(
        "--since",
        type=int,
        default=None,
        metavar="CURSOR",
        help="Resume after this cursor (an event id, or a cursor frame's value). "
        "Default: the cursor file's, else the live edge (see --start).",
    )
    _add_start_arg(p_rooms_watch)
    p_rooms_watch.add_argument(
        "--cursor-file",
        default=None,
        metavar="PATH",
        help="Persist the cursor here (atomically, after each event is printed) and "
        "start from it when --since is not given. Use one file per scope: a scoped "
        "watch's file records its room and topic, and a file from another scope is "
        "refused (exit 2).",
    )
    p_rooms_watch.add_argument(
        "--json",
        action="store_true",
        help='One JSON object per line: the event\'s fields plus "cursor"; a cursor '
        'frame is {"kind": "cursor", "cursor": N}.',
    )
    p_rooms_watch.add_argument(
        "--kinds",
        type=_kind_list,
        default=None,
        metavar="KIND[,KIND...]",
        help="Only print events of these kinds (comma-separated, e.g. "
        "message.created,mention.created); every other event is skipped but the "
        "cursor still moves past it. Default: all kinds.",
    )
    p_rooms_watch.add_argument(
        "--ignore-kinds",
        type=_kind_list,
        default=None,
        metavar="KIND[,KIND...]",
        help="Skip events of these kinds (comma-separated, e.g. "
        "message.link_cards_updated); the cursor still moves past them. Kinds not "
        "listed, including ones added later, still print. Combines with --kinds.",
    )
    p_rooms_watch.add_argument(
        "--for",
        dest="for_seconds",
        type=_duration_seconds,
        default=None,
        metavar="DURATION",
        help="Exit 0 after this long (e.g. 45s, 2m, 1h; a bare number is seconds), with the "
        "cursor saved. Default: run until interrupted.",
    )
    p_rooms_watch.set_defaults(handler=cmd_rooms_watch)

    p_rooms_poll = sub_rooms.add_parser(
        "poll",
        help="Read your rooms' new events once and exit (for a harness that runs one turn "
        "per wake).",
        description=(
            "One read of the event feed of the agent whose token you are signed in with (a "
            "pep_agt_ token): prints the new events (the lines 'rooms watch' prints), then "
            "the new cursor, and exits 0. With --wait it holds the request up to that long "
            "for an event, so a quiet feed costs one call and returns empty. At most 100 "
            "events a call; call again from the cursor for more. Resumes after the cursor "
            "the server returns, which can be past the last event's id: save the cursor, "
            "not the last event. Events carry ids, not message bodies: read a body with "
            "'messages list'. The cursor file is the unscoped watch's; a scoped watch's is "
            "refused."
        ),
    )
    p_rooms_poll.add_argument(
        "--since",
        type=int,
        default=None,
        metavar="CURSOR",
        help="Read events after this cursor. Default: the cursor file's, else the live edge "
        "(see --start).",
    )
    _add_start_arg(p_rooms_poll)
    p_rooms_poll.add_argument(
        "--cursor-file",
        default=None,
        metavar="PATH",
        help="Read the start from this file and write the new cursor to it (atomically, "
        "after the events are printed). Shared with 'rooms watch' (unscoped); a scoped "
        "watch's file is refused (exit 2).",
    )
    p_rooms_poll.add_argument(
        "--wait",
        type=_poll_wait,
        default=0,
        metavar="SECONDS",
        help="Hold the request up to this long (0 to 25) for an event; 0 (default) returns "
        "at once.",
    )
    p_rooms_poll.add_argument(
        "--kinds",
        type=_kind_list,
        default=None,
        metavar="KIND[,KIND...]",
        help="Only print events of these kinds (comma-separated); every other event is "
        "skipped but the cursor still moves past it. Default: all kinds.",
    )
    p_rooms_poll.add_argument(
        "--ignore-kinds",
        type=_kind_list,
        default=None,
        metavar="KIND[,KIND...]",
        help="Skip events of these kinds; the cursor still moves past them. Combines with --kinds.",
    )
    p_rooms_poll.add_argument(
        "--json",
        action="store_true",
        help='One JSON object per line: each event\'s fields plus "cursor", then '
        '{"kind": "cursor", "cursor": N}. Also on when PEPPER_JSON=1.',
    )
    p_rooms_poll.set_defaults(handler=cmd_rooms_poll)

    p_topics = sub.add_parser(
        "topics",
        help="A room's topics. ``list``/``search`` to find one, ``create``/``edit`` to change.",
    )
    sub_topics = p_topics.add_subparsers(dest="topics_action", required=True)
    _topic_arg = "Topic: its UUID, or a case-insensitive unique name prefix."

    p = sub_topics.add_parser(
        "list", parents=[_room_parent(required=True), _json_parent], help="List a room's topics."
    )
    p.add_argument(
        "--archived", action="store_true", help="Include archived topics (folded by default)."
    )
    p.set_defaults(handler=cmd_topics_list)
    p = sub_topics.add_parser(
        "create",
        parents=[_room_parent(required=True), _json_parent],
        help="Start a topic in a room.",
    )
    p.add_argument("name", nargs="+", help="The topic name. Multi-word OK without quotes.")
    p.set_defaults(handler=cmd_topics_create)
    p = sub_topics.add_parser(
        "edit",
        parents=[_room_parent(required=True), _json_parent],
        help="Change a topic (its name).",
    )
    p.add_argument("topic", help=_topic_arg)
    p.add_argument("--name", required=True, help="The new topic name.")
    p.set_defaults(handler=cmd_topics_edit)
    p = sub_topics.add_parser(
        "archive", parents=[_room_parent(required=True), _json_parent], help="Archive a topic."
    )
    p.add_argument("topic", help=_topic_arg)
    p.set_defaults(handler=cmd_topics_archive)
    p = sub_topics.add_parser(
        "unarchive", parents=[_room_parent(required=True), _json_parent], help="Unarchive a topic."
    )
    p.add_argument("topic", help=_topic_arg)
    p.set_defaults(handler=cmd_topics_unarchive)
    p = sub_topics.add_parser(
        "search",
        parents=[_room_parent(omitted="Omit to search all your rooms."), _json_parent],
        help="Find topics by name (topic names only) across your unarchived rooms.",
    )
    p.add_argument("query", nargs="+", help="Search text. Multi-word OK without quotes.")
    p.set_defaults(handler=cmd_topics_search)

    p_messages = sub.add_parser(
        "messages",
        help="A topic's messages. ``list`` to read, ``post`` to send, ``edit``/``react``.",
    )
    sub_messages = p_messages.add_subparsers(dest="messages_action", required=True)
    _mid = "Message id (from 'messages list --json')."
    _room_req = _room_parent(required=True)

    p = sub_messages.add_parser(
        "list",
        parents=[_room_req, _topic_parent(), _page_parent, _json_parent],
        help="Read a topic's messages, oldest to newest.",
    )
    p.add_argument(
        "--mark", action="store_true", help="Then mark the topic read through its newest message."
    )
    p.set_defaults(handler=cmd_messages_list)

    p = sub_messages.add_parser(
        "post",
        parents=[_room_req, _topic_parent(required=True), _json_parent],
        help="Post a message into a topic, as yourself.",
    )
    p.add_argument(
        "message",
        nargs="*",
        help=(
            "Message text. Multi-word OK without quotes. "
            "Pass '-' alone to read the body from stdin."
        ),
    )
    p.add_argument(
        "--attach",
        action="append",
        metavar="PATH",
        help="Attach a file; repeatable. Uploaded before the message is posted.",
    )
    p.add_argument(
        "--reply-to",
        metavar="MESSAGE_ID",
        help="Thread the post onto this message (its id, from 'messages list --json').",
    )
    p.add_argument(
        "--mention",
        action="append",
        metavar="PERSON_ID",
        help=(
            "Structurally mention this person id (from 'members list'); repeatable. "
            "Keep their '@Display Name' in the message text."
        ),
    )
    p.add_argument(
        "--on-behalf-of",
        metavar="PERSON_ID",
        help=(
            "Agent tokens only: post as answering this person id, so the room shows "
            "the reply 'for' them. Needs --reply-to naming their message."
        ),
    )
    p.add_argument(
        "--idempotency-key",
        metavar="KEY",
        help=(
            "Send this Idempotency-Key instead of the default, so re-running the same "
            "command cannot post twice. The default for a --reply-to post is derived from "
            "the reply-to id, topic, body and mentions (a retried reply posts once); "
            "any other post gets a fresh random key."
        ),
    )
    p.set_defaults(handler=cmd_messages_post)

    p = sub_messages.add_parser(
        "card",
        parents=[_room_req, _topic_parent(required=True), _json_parent],
        help="Post Card Atom (an Atom feed of cards, or one entry) into a topic.",
    )
    p.add_argument(
        "file",
        nargs="?",
        metavar="FILE",
        help=(
            "The Atom XML document: a <feed> of cards or one bare <entry>. "
            "'-' (or omitted, with input piped in) reads it from stdin."
        ),
    )
    p.set_defaults(handler=cmd_messages_card)

    p = sub_messages.add_parser(
        "edit", parents=[_room_req, _json_parent], help="Edit one of your messages."
    )
    p.add_argument("message", help=_mid)
    p.add_argument(
        "text",
        nargs="*",
        help="The new message text. Multi-word OK without quotes. Pass '-' alone to read stdin.",
    )
    p.set_defaults(handler=cmd_messages_edit)
    p = sub_messages.add_parser(
        "delete",
        parents=[_room_req, _json_parent, _yes_parent],
        help="Delete one of your messages.",
    )
    p.add_argument("message", help=_mid)
    p.set_defaults(handler=cmd_messages_delete)
    p = sub_messages.add_parser(
        "react", parents=[_room_req, _json_parent], help="React to a message."
    )
    p.add_argument("message", help=_mid)
    p.add_argument("emoji", help="The emoji.")
    p.set_defaults(handler=cmd_messages_react)
    p = sub_messages.add_parser(
        "unreact", parents=[_room_req, _json_parent], help="Take your reaction back."
    )
    p.add_argument("message", help=_mid)
    p.add_argument("emoji", help="The emoji.")
    p.set_defaults(handler=cmd_messages_unreact)

    p_attachments = sub.add_parser("attachments", help="A message's attachments. ``download`` one.")
    sub_attachments = p_attachments.add_subparsers(dest="attachments_action", required=True)
    p = sub_attachments.add_parser(
        "download",
        parents=[_room_parent(required=True), _json_parent],
        help="Download a message attachment.",
    )
    p.add_argument("attachment", help="Attachment id (from 'messages list --json').")
    p.add_argument(
        "--out",
        required=True,
        metavar="PATH",
        help="Where to write it; '-' for stdout (not under --json).",
    )
    p.set_defaults(handler=cmd_attachments_download)

    # --- members, sharing, apps (§4) -------------------------------------------------------
    p_members = sub.add_parser(
        "members",
        help="A room's people. ``list`` who is in it, ``invite``/``remove`` them, ``edit --role``.",
    )
    sub_members = p_members.add_subparsers(dest="members_action", required=True)
    _person_arg = "A member's name (unique prefix OK) or person id (from 'members list')."

    p = sub_members.add_parser(
        "list",
        parents=[_room_parent(required=True), _json_parent],
        help="List a room's members, Pepper first, with the person id a --mention takes.",
    )
    p.set_defaults(handler=cmd_members_list)
    p = sub_members.add_parser(
        "invite",
        parents=[_room_parent(required=True), _json_parent],
        help="Invite someone to an open room.",
    )
    p.add_argument("handle", help="Email, phone or agent address.")
    p.set_defaults(handler=cmd_members_invite)
    p = sub_members.add_parser(
        "remove",
        parents=[_room_parent(required=True), _json_parent, _yes_parent],
        help="Remove a member from a room.",
    )
    p.add_argument("person", help=_person_arg)
    p.set_defaults(handler=cmd_members_remove)
    p = sub_members.add_parser(
        "edit",
        parents=[_room_parent(required=True), _json_parent, _yes_parent],
        help="Change a member (their role: owner or plain member).",
    )
    p.add_argument("person", help=_person_arg)
    p.add_argument("--role", required=True, choices=("owner", "member"), help="The new role.")
    p.set_defaults(handler=cmd_members_edit)

    p_sharing = sub.add_parser(
        "sharing",
        help="Which of your calendars a room sees. ``show`` the levels, ``edit`` them.",
    )
    sub_sharing = p_sharing.add_subparsers(dest="sharing_action", required=True)
    p = sub_sharing.add_parser(
        "show",
        parents=[_room_parent(required=True), _json_parent],
        help="Which of your calendars this room sees, and at what level.",
    )
    p.set_defaults(handler=cmd_sharing_show)
    p = sub_sharing.add_parser(
        "edit",
        parents=[_room_parent(required=True), _json_parent],
        help="Set the level at which this room sees a calendar of yours.",
    )
    p.add_argument(
        "--set",
        action="append",
        required=True,
        metavar="CALENDAR=LEVEL",
        help="Set a calendar (name or id) to a level, or 'default'; repeatable. "
        "Calendars not named keep theirs.",
    )
    p.set_defaults(handler=cmd_sharing_edit)

    p_apps = sub.add_parser(
        "apps",
        help=(
            "A room's apps: ``list`` them and the installable ones, ``install``/``uninstall``. "
            "``show`` an app's data, ``run`` one of its actions."
        ),
    )
    sub_apps = p_apps.add_subparsers(dest="apps_action", required=True)
    p = sub_apps.add_parser(
        "list",
        parents=[_room_parent(required=True), _json_parent],
        help="A room's installed apps (launcher tiles), and the ones you can install.",
    )
    p.set_defaults(handler=cmd_apps_list)
    p = sub_apps.add_parser(
        "install",
        parents=[_room_parent(required=True), _json_parent],
        help="Install an app in a room.",
    )
    p.add_argument("app_key", help="App key (see 'apps list').")
    p.set_defaults(handler=cmd_apps_install)
    p = sub_apps.add_parser(
        "uninstall",
        parents=[_room_parent(required=True), _json_parent, _yes_parent],
        help="Uninstall an app from a room.",
    )
    p.add_argument("app", help="Installed app's key, title or install id.")
    p.set_defaults(handler=cmd_apps_uninstall)
    p = sub_apps.add_parser(
        "show",
        parents=[_room_parent(omitted="Omit for your own data."), _json_parent],
        help="An app's data document, yours or a room's.",
    )
    p.add_argument("slug", help="App slug (for example 'notes').")
    p.set_defaults(handler=cmd_apps_show)
    p = sub_apps.add_parser(
        "run",
        parents=[_room_parent(omitted="Omit to act on your own data."), _json_parent],
        help="Run an app action. With no ACTION, list the owner-scoped actions the server names.",
    )
    p.add_argument("slug", help="App slug (for example 'notes').")
    p.add_argument("action", nargs="?", help="Action name. Omit to list the ones the server names.")
    p.add_argument(
        "--param",
        action="append",
        metavar="KEY=VALUE",
        help="An action parameter, sent as a string; repeatable.",
    )
    p.set_defaults(handler=cmd_apps_run)

    note_images_epilog = (
        "Pictures: a note shows one written as ![description](/artifacts/ID/raw) on a line "
        "of its own. Upload the file with `pepper artifacts create --file PATH` (add the "
        "note's --room for a room's note, or other members see a broken image); it prints "
        "that line. PNG, JPEG, GIF, WebP, AVIF, BMP and SVG all work. Or pass --image PATH "
        "here: the file is uploaded to the same place as the note and the body's references "
        "to it are rewritten, Obsidian ![[embeds]] included. Each run uploads again."
    )
    notes_help = (
        "Your text artifacts. ``list``/``search`` to find one, ``show`` "
        "to print it, ``create``/``edit``/``delete`` to write it. ``--room`` "
        "scopes to a room's shared notes instead of your own. A room's Notes and Blog "
        "apps are built on its notes: a blog post is a room note an owner publishes."
    )
    p_notes = sub.add_parser("notes", help=notes_help, description=notes_help)
    sub_notes = p_notes.add_subparsers(dest="notes_action", required=True)

    p_notes_list = sub_notes.add_parser(
        "list", help="List your notes (or a room's, with --room).", parents=[_json_parent]
    )
    p_notes_list.add_argument("--room", help=_GROUP_ARG_HELP + " Omit for your own notes.")
    p_notes_list.add_argument("--label", help="Only notes carrying this label.")
    p_notes_list.set_defaults(handler=cmd_notes_list)

    p_notes_search = sub_notes.add_parser(
        "search",
        help="Case-insensitive substring search over note names and bodies.",
        parents=[_json_parent],
    )
    p_notes_search.add_argument(
        "query", nargs="+", help="Search text. Multi-word OK without quotes."
    )
    p_notes_search.add_argument("--room", help=_GROUP_ARG_HELP + " Omit for your own notes.")
    p_notes_search.add_argument("--label", help="Only notes carrying this label.")
    p_notes_search.set_defaults(handler=cmd_notes_search)

    p_notes_show = sub_notes.add_parser(
        "show",
        help="Print one note's markdown body to stdout (--json: the full detail).",
        parents=[_json_parent],
    )
    p_notes_show.add_argument("note", help=_NOTE_ARG_HELP)
    p_notes_show.add_argument("--room", help=_GROUP_ARG_HELP + " Omit for your own notes.")
    p_notes_show.set_defaults(handler=cmd_notes_show)

    p_notes_links = sub_notes.add_parser(
        "links",
        help="List one note's outgoing wiki links and its backlinks.",
        parents=[_json_parent],
    )
    p_notes_links.add_argument("note", help=_NOTE_ARG_HELP)
    p_notes_links.add_argument("--room", help=_GROUP_ARG_HELP + " Omit for your own notes.")
    p_notes_links.set_defaults(handler=cmd_notes_links)

    p_notes_new = sub_notes.add_parser(
        "create",
        help="Create a note. Body from $EDITOR, --file PATH, or --file - for stdin.",
        parents=[_json_parent],
        epilog=note_images_epilog,
    )
    p_notes_new.add_argument("name", help="The new note's name.")
    p_notes_new.add_argument(
        "--room", help=_GROUP_ARG_HELP + " Save into a room's shared notes instead of your own."
    )
    p_notes_new.add_argument(
        "--file", help="Read the body from this path, or '-' to read stdin, instead of $EDITOR."
    )
    p_notes_new.add_argument(
        "--image",
        action="append",
        metavar="PATH",
        help=(
            "Upload this picture with the note and point the body's references to it "
            "(![alt](PATH), ![[NAME]] or ![[NAME|alt]], matched by file name) at the "
            "upload; added at the end if the body never names it. Repeatable."
        ),
    )
    p_notes_new.set_defaults(handler=cmd_notes_create)

    p_notes_edit = sub_notes.add_parser(
        "edit",
        help="Edit a note. Body from $EDITOR, --file PATH, or --file - for stdin.",
        parents=[_json_parent],
        epilog=note_images_epilog,
    )
    p_notes_edit.add_argument("note", help=_NOTE_ARG_HELP)
    p_notes_edit.add_argument("--room", help=_GROUP_ARG_HELP + " Omit for your own notes.")
    p_notes_edit.add_argument(
        "--file",
        help="Read the new body from this path, or '-' to read stdin, instead of $EDITOR.",
    )
    p_notes_edit.add_argument("--name", metavar="NAME", help="Rename the note to NAME.")
    p_notes_edit_precondition = p_notes_edit.add_mutually_exclusive_group()
    p_notes_edit_precondition.add_argument(
        "--if-match",
        metavar="ETAG",
        help="Send this etag as If-Match instead of one freshly read from the server.",
    )
    p_notes_edit_precondition.add_argument(
        "--force", action="store_true", help="Send no If-Match — last write wins."
    )
    p_notes_edit.add_argument(
        "--image",
        action="append",
        metavar="PATH",
        help=(
            "Upload this picture with the note and point the body's references to it "
            "(![alt](PATH), ![[NAME]] or ![[NAME|alt]], matched by file name) at the "
            "upload; added at the end if the body never names it. Repeatable."
        ),
    )
    p_notes_edit.set_defaults(handler=cmd_notes_edit)

    p_notes_rm = sub_notes.add_parser(
        "delete", help="Delete a note.", parents=[_yes_parent, _json_parent]
    )
    p_notes_rm.add_argument("note", help=_NOTE_ARG_HELP)
    p_notes_rm.add_argument("--room", help=_GROUP_ARG_HELP + " Omit for your own notes.")
    p_notes_rm.set_defaults(handler=cmd_notes_delete)

    _picture_help = "The picture's id, or its ![](/artifacts/<id>/raw) line."
    _picture_room_help = _ROOM_ARG_HELP + " Omit for a picture in your own notes."

    p_ni_show = sub_notes.add_parser(
        "image",
        help="A picture's alt text, title, caption and long description.",
        description=(
            "Print the details Pepper keeps with a picture in a note: its alt text (for anyone "
            "who can't see it), title, caption and long description. 'image-set' changes them "
            "and 'image-suggest' asks Pepper to suggest them."
        ),
        parents=[_json_parent],
    )
    p_ni_show.add_argument("picture", metavar="PICTURE", help=_picture_help)
    p_ni_show.add_argument("--room", help=_picture_room_help)
    p_ni_show.set_defaults(handler=cmd_notes_image_show)

    p_ni_set = sub_notes.add_parser(
        "image-set",
        help="Set some of a picture's details. An empty value clears one.",
        parents=[_json_parent],
    )
    p_ni_set.add_argument("picture", metavar="PICTURE", help=_picture_help)
    p_ni_set.add_argument("--room", help=_picture_room_help)
    p_ni_set.add_argument("--alt", metavar="TEXT", help="Alt text (up to 250 characters).")
    p_ni_set.add_argument("--title", metavar="TEXT", help="Title (up to 120 characters).")
    p_ni_set.add_argument("--caption", metavar="TEXT", help="Caption (up to 500 characters).")
    p_ni_set.add_argument(
        "--description", metavar="TEXT", help="Long description (up to 4000 characters)."
    )
    p_ni_set.set_defaults(handler=cmd_notes_image_set)

    p_ni_suggest = sub_notes.add_parser(
        "image-suggest",
        help="Ask Pepper to suggest the blank details (--all to replace every one).",
        parents=[_json_parent],
    )
    p_ni_suggest.add_argument("picture", metavar="PICTURE", help=_picture_help)
    p_ni_suggest.add_argument("--room", help=_picture_room_help)
    p_ni_suggest.add_argument(
        "--all",
        action="store_true",
        dest="replace_all",
        help="Replace every detail, including ones you set yourself.",
    )
    p_ni_suggest.set_defaults(handler=cmd_notes_image_suggest)
    p_blog = sub.add_parser(
        "blog",
        help="Publish a room note to the room's blog. ``stage`` it, then ``publish``.",
        description=(
            "Publish a note of a room you own to that room's blog, list its posts and withdraw "
            "one. `stage` shows what publishing would do and what to review first, and saves the "
            "address, summary and a time to "
            "publish; `publish` shows the check, asks, and publishes exactly what it showed. "
            "Needs your own token, the blog app installed in the room, and the blog rollout. An "
            "agent's token can only `stage` a slug, summary and picture idea."
        ),
    )
    sub_blog = p_blog.add_subparsers(dest="blog_action", required=True)

    p_blog_stage = sub_blog.add_parser(
        "stage",
        help="Show a room note's publish check and saved stage, or save a slug, summary or time.",
        parents=[_yes_parent, _json_parent],
    )
    p_blog_stage.add_argument("note", help=_NOTE_ARG_HELP)
    p_blog_stage.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    p_blog_stage.add_argument("--slug", metavar="NAME", help="Save the post's address.")
    p_blog_stage.add_argument(
        "--summary", metavar="TEXT", help="Save the post's summary (--summary '' clears it)."
    )
    p_blog_stage.add_argument(
        "--picture-idea",
        metavar="TEXT",
        help=(
            "Save what the post's picture should show, at most 300 characters, e.g. "
            "--picture-idea 'two friends planning a trip'. Pepper uses it for the first drawing "
            "(--picture-idea '' clears it). A page has no picture, so it takes none."
        ),
    )
    _add_blog_kind_flags(p_blog_stage)
    p_blog_stage.add_argument(
        "--at",
        metavar="TIME",
        help=(
            "Schedule the post, e.g. --at '2026-11-21 09:00'. Sent to the server exactly as "
            "typed; it reads a time without a zone in the blog's timezone. Shows the check and "
            "asks first (--yes skips the question)."
        ),
    )
    p_blog_stage.set_defaults(handler=cmd_blog_stage)

    p_blog_unschedule = sub_blog.add_parser(
        "unschedule",
        help="Stop a room note from publishing at its scheduled time (the stage is kept).",
        parents=[_json_parent],
    )
    p_blog_unschedule.add_argument("note", help=_NOTE_ARG_HELP)
    p_blog_unschedule.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    p_blog_unschedule.set_defaults(handler=cmd_blog_unschedule)

    p_blog_unstage = sub_blog.add_parser(
        "unstage",
        help="Remove a room note's saved stage (address, summary and time).",
        parents=[_json_parent],
    )
    p_blog_unstage.add_argument("note", help=_NOTE_ARG_HELP)
    p_blog_unstage.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    p_blog_unstage.set_defaults(handler=cmd_blog_unstage)

    p_blog_publish = sub_blog.add_parser(
        "publish",
        help="Publish (or republish) a room note to its blog, after showing the check.",
        parents=[_yes_parent, _json_parent],
    )
    p_blog_publish.add_argument("note", help=_NOTE_ARG_HELP)
    p_blog_publish.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    p_blog_publish.add_argument(
        "--slug",
        metavar="NAME",
        help=(
            "The post's address, on a first publish only (on a published post it exits 2: the "
            "address is kept). Saved to the stage before the preview, so the address shown is the "
            "one used. The server puts the publish date in front, so --slug my-post becomes "
            "YYYY/MM/DD/my-post; a page's address is the name alone (--page --slug about is "
            "/about). Omitted, the saved stage's address, else one made from the title."
        ),
    )
    p_blog_publish.add_argument(
        "--summary",
        metavar="TEXT",
        help=(
            "The post's summary, at most 280 characters (the server checks), saved to the stage "
            "before the preview. Omitted, the saved "
            "stage's summary, else the post keeps its own; --summary '' publishes with none, so "
            "readers get an excerpt."
        ),
    )
    p_blog_publish.add_argument(
        "--picture-idea",
        metavar="TEXT",
        help=(
            "What the post's picture should show, at most 300 characters, saved to the stage "
            "before the preview; Pepper uses it for the post's first drawing. Omitted, the saved "
            "stage's idea, else Pepper works from the summary. A page takes none."
        ),
    )
    p_blog_publish.add_argument(
        "--published-at",
        metavar="ISO",
        help=(
            "Backdate an import: date the post as of this time, e.g. 2019-04-02T09:30:00-07:00 "
            "(ISO 8601 with a zone), sent as typed. The post's address takes that day and it "
            "gets no comments card. The server refuses a time in the future and a republish "
            "(a post keeps the date it was first published under), and says so."
        ),
    )
    _add_blog_kind_flags(p_blog_publish)
    p_blog_publish.set_defaults(handler=cmd_blog_publish)

    p_blog_list = sub_blog.add_parser(
        "list",
        help="List the room's blog posts and the notes not yet published.",
        parents=[_json_parent],
    )
    p_blog_list.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    p_blog_list.set_defaults(handler=cmd_blog_list)

    p_blog_withdraw = sub_blog.add_parser(
        "withdraw",
        help="Take a published post down from the blog (asks first).",
        parents=[_yes_parent, _json_parent],
    )
    p_blog_withdraw.add_argument(
        "post",
        metavar="POST",
        help="The post's id, or its exact title or address (as 'blog list' shows them).",
    )
    p_blog_withdraw.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    p_blog_withdraw.set_defaults(handler=cmd_blog_withdraw)

    p_blog_picture = sub_blog.add_parser(
        "picture",
        help="Show or choose the picture a post's shares show (its own image, or Pepper's).",
        description=(
            "Show a post's picture and the post's own images that can be it, numbered. With a "
            "--use flag, choose one: an image by its number, the image the post opens with, or "
            "Pepper's drawing. Choosing what is already in use changes nothing. A new drawing "
            "is not asked for from here. Needs your own token and a public blog."
        ),
        parents=[_json_parent],
    )
    p_blog_picture.add_argument(
        "post",
        metavar="POST",
        help="The post's id, or its title (a prefix that names one post is enough).",
    )
    p_blog_picture.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    use = p_blog_picture.add_mutually_exclusive_group()
    use.add_argument(
        "--use-image",
        type=int,
        metavar="N",
        help="Use image N of the list this command shows.",
    )
    use.add_argument(
        "--use-first",
        action="store_true",
        help="Use the image the post opens with; refused if it doesn't open with one.",
    )
    use.add_argument("--use-drawn", action="store_true", help="Go back to the picture Pepper drew.")
    p_blog_picture.set_defaults(handler=cmd_blog_picture)

    p_blog_pages = sub_blog.add_parser(
        "pages",
        help="List the blog's pages in navigation order, reorder them, or show or hide one.",
        description=(
            "A page is a note published with 'blog publish --page': it has an address with no "
            "date, sits in the blog's navigation and never goes into the feeds. With no flag, "
            "list the pages: those in the navigation in order, then those taken out of it. "
            "PAGE is a page's id, address or exact title. Needs your own token, a room you own "
            "and the room's blog-pages rollout."
        ),
        parents=[_json_parent],
    )
    p_blog_pages.add_argument("--room", required=True, help=_ROOM_ARG_HELP)
    pages_change = p_blog_pages.add_mutually_exclusive_group()
    pages_change.add_argument(
        "--order",
        nargs="+",
        metavar="PAGE",
        help=(
            "Put these pages first in the navigation, in this order; the other shown pages "
            "follow in their current order. A hidden page named here stays hidden."
        ),
    )
    pages_change.add_argument("--show", metavar="PAGE", help="Put a page back in the navigation.")
    pages_change.add_argument("--hide", metavar="PAGE", help="Take a page out of the navigation.")
    p_blog_pages.set_defaults(handler=cmd_blog_pages)

    p_comments = sub.add_parser(
        "comments",
        help=(
            "Comments on a room note, optionally on a quoted passage of it. ``list`` the "
            "threads, ``create`` a comment or a reply, ``resolve``/``reopen`` a thread. Every "
            "command takes --note (with "
            "--room, a note of that room). Personal notes cannot be commented on."
        ),
    )
    sub_comments: Any = p_comments.add_subparsers(
        dest="comments_action", required=True, parser_class=_NoteFlagParser
    )
    p = sub_comments.add_parser(
        "list",
        help="List a note's comment threads, oldest first; resolved ones are hidden.",
        parents=[_comments_room(), _note_parent(), _json_parent],
    )
    p.add_argument(
        "--all",
        action="store_true",
        help="Also show resolved threads (human output only; --json always has every thread).",
    )
    p.set_defaults(handler=cmd_comments_list)
    for verb, handler, text in (
        ("resolve", cmd_comments_resolve, "Mark a comment thread resolved."),
        ("reopen", cmd_comments_reopen, "Reopen a resolved comment thread."),
    ):
        p = sub_comments.add_parser(
            verb, help=text, parents=[_comments_room(), _note_parent(), _json_parent]
        )
        p.add_argument(
            "thread_id",
            metavar="THREAD_ID",
            help="The thread's root message id (from 'comments list --json').",
        )
        p.set_defaults(handler=handler)
    p = sub_comments.add_parser(
        "create",
        help="Comment on a note: on a quoted passage (--quote), the whole note, or a reply.",
        parents=[_comments_room(), _note_parent(), _json_parent],
    )
    p.add_argument(
        "message",
        nargs="*",
        help="Comment text. Multi-word OK without quotes. Pass '-' alone to read stdin.",
    )
    p.add_argument(
        "--quote",
        metavar="TEXT",
        help=(
            "Comment on this exact passage of the note (the server finds it; it must appear "
            "once). Omit to comment on the whole note."
        ),
    )
    p.add_argument(
        "--reply-to",
        metavar="ID",
        help="Reply in the thread whose root message has this id (from 'comments list --json').",
    )
    p.add_argument(
        "--mention",
        action="append",
        metavar="PERSON_ID",
        help=(
            "Structurally mention this person id (from 'members list'); repeatable. "
            "Keep their '@Display Name' in the text."
        ),
    )
    p.add_argument(
        "--idempotency-key",
        metavar="KEY",
        help=(
            "Send this Idempotency-Key instead of the default. A --reply-to comment derives "
            "its key from the reply-to id, note, body and mentions, so a retry posts once; "
            "any other comment gets a fresh random key."
        ),
    )
    p.set_defaults(handler=cmd_comments_create)

    p_takeout = sub.add_parser(
        "takeout",
        help="Download a zip archive of everything Pepper holds about your account.",
        parents=[_json_parent],
    )
    p_takeout.add_argument(
        "--out",
        help=(
            "Output file path (default: the server-suggested filename, "
            "e.g. pepper-takeout-<you>-<timestamp>.zip)."
        ),
    )
    p_takeout.set_defaults(handler=cmd_takeout)

    p_logout = sub.add_parser("logout", help="Delete the credentials file.", parents=[_json_parent])
    p_logout.set_defaults(handler=cmd_logout)

    p_agents = sub.add_parser(
        "agents",
        help="Agent members: ``guide`` prints the usage guide for taking part in rooms.",
    )
    # An explicit metavar keeps the hidden ``skill`` alias out of the usage brace list.
    sub_agents = p_agents.add_subparsers(
        dest="agents_action", required=True, metavar="{guide,claude-channel}"
    )
    p_agents_guide = sub_agents.add_parser(
        "guide",
        help="Print the agent-usage guide (SKILL.md) for taking part in rooms as an agent member.",
        description=(
            "Print the SKILL.md that tells an agent member how to use this CLI in Pepper "
            "rooms. It is shipped inside this binary, so it describes this version. Needs no "
            "login and makes no network call. (Not 'pepper skills', which manages your "
            "account's own skills.)"
        ),
        parents=[_json_parent],
    )
    p_agents_guide.add_argument(
        "--write",
        metavar="DIR",
        help="Write DIR/SKILL.md (creating DIR) instead of printing; refuses to overwrite.",
    )
    p_agents_guide.add_argument(
        "--force", action="store_true", help="With --write: overwrite an existing SKILL.md."
    )
    p_agents_guide.set_defaults(handler=cmd_agents_guide)
    # ``skill`` is the name a person or an agent guesses for the guide. No ``help=``, so it is
    # listed nowhere; it takes the same flags and runs the same handler.
    p_agents_skill = sub_agents.add_parser("skill", parents=[_json_parent])
    p_agents_skill.add_argument("--write", metavar="DIR")
    p_agents_skill.add_argument("--force", action="store_true")
    p_agents_skill.set_defaults(handler=cmd_agents_guide)
    p_agents_channel = sub_agents.add_parser(
        "claude-channel",
        help=(
            "Serve this agent's room events to a Claude Code session as a Claude Code channel, "
            "over stdio (an MCP server; Claude Code starts it, not you)."
        ),
        description=(
            "An MCP server over stdio that Claude Code starts from an .mcp.json entry. It "
            "follows the event stream of the agent whose token you are signed in with (a "
            "pep_agt_ token) and pushes each new message from someone else, with its body, "
            "into the session, and serves tools for posting, reading, reacting and looking up "
            "rooms, topics, members and attachments. The flags are rooms watch's, with the same "
            "meaning. stdout carries the protocol and nothing else, so there is no --json and no "
            "--since; a first run starts at the live edge (see --start). Run it by "
            "naming it in the session: claude --dangerously-load-development-channels "
            "server:<name>."
        ),
    )
    p_agents_channel.add_argument(
        "--room",
        action="append",
        default=None,
        metavar="ROOM",
        help="Only this room's events (an id, or a name or unique name prefix), and the only "
        "room the tools may act in. Repeat it to serve several rooms, one stream each. Exit 2 "
        "if one does not resolve or you are not a member.",
    )
    p_agents_channel.add_argument(
        "--topic",
        default=None,
        metavar="TOPIC",
        help="Only this topic's events, within --room (required; not with several --room).",
    )
    p_agents_channel.add_argument(
        "--cursor-file",
        default=None,
        metavar="PATH",
        help="Persist the cursor here (atomically, after each event is pushed) and resume from "
        "it. Use one file per scope, and not one a rooms watch wrote. With several --room, each "
        "room keeps its own file, PATH.<room id>.",
    )
    _add_start_arg(p_agents_channel)
    p_agents_channel.add_argument(
        "--kinds",
        type=_kind_list,
        default=None,
        metavar="KIND[,KIND...]",
        help="Push only these kinds; every other event is skipped but the cursor still moves past "
        "it. Besides the default message.created and mention.created, it can name "
        "message.edited, message.deleted, message.link_cards_updated and "
        "message.link_previews_updated, which are pushed with an event attribute saying so.",
    )
    p_agents_channel.add_argument(
        "--ignore-kinds",
        type=_kind_list,
        default=None,
        metavar="KIND[,KIND...]",
        help="Do not push events of these kinds; the cursor still moves past them.",
    )
    p_agents_channel.add_argument(
        "--self",
        dest="self_id",
        default=None,
        metavar="PERSON_ID",
        help="This agent's person id, so its own posts are dropped before any fetch. Default: "
        "the id a scoped stream reports, else a post is dropped after it is read.",
    )
    p_agents_channel.set_defaults(handler=cmd_agents_claude_channel)
    _register_account_commands(sub)
    _register_research_commands(sub)
    _add_renamed_stub(sub, "agent-skill", "see 'pepper agents guide'")

    # ``sub.choices`` is the public mapping of subparser name → parser
    # that argparse exposes (``argparse.SubParsersAction.choices``).
    # Freeze the keys so callers can't mutate the dispatch table by
    # accident.
    return parser, frozenset(sub.choices)


# ---------------------------------------------------------------------------
# Command handlers
# Each handler accepts an ``argparse.Namespace`` and returns an exit code.


def _declare_capabilities(api: api_client.ApiClient) -> None:
    """Store this client's render declaration on the freshly validated token.

    Best-effort and quiet: sign-in has already succeeded and nothing here may fail
    it. A 404 means the server does not offer the endpoint (older, or
    ``client_capabilities_enabled`` off), and a 403 means a token not minted by the
    device flow, which cannot store one; both are normal and print nothing. Anything
    else, including an unexpected exception such as an unreadable body, gets one
    stderr line. Per-turn declarations (piped output) still work either way, and the
    call is not retried.
    """
    try:
        api.put_client_capabilities()
    except api_client.ApiError as exc:
        if exc.status != 403:
            render.info(f"Could not store client capabilities ({exc.status}); continuing without.")
    except httpx.RequestError:
        render.info("Could not store client capabilities (server unreachable); continuing without.")
    except Exception as exc:  # best-effort: a declaration never fails sign-in
        render.info(
            f"Could not store client capabilities ({type(exc).__name__}); continuing without."
        )


def cmd_login(args: argparse.Namespace) -> int:
    """Resolve the server URL, then dispatch to the device-login flow
    (the default) or the manual paste-a-PAT flow (``--token`` /
    ``--manual``)."""
    # JSON mode (``--json`` only: login ignores PEPPER_JSON, J10) never prompts (J2) and never
    # opens a browser: a missing --server is the default server, a missing --token is a usage
    # error, and the device flow prints its code and URL on stderr for a person to open.
    as_json = bool(args.json)
    if as_json:
        server_url = args.server or _DEFAULT_SERVER
    else:
        server_url = args.server or _prompt(f"Server URL [{_DEFAULT_SERVER}]: ") or _DEFAULT_SERVER
    # Checked before any request: the token (or the device code that becomes one) only ever
    # goes to a canonical https origin, or plain http on this machine (or with the opt-in).
    try:
        server_url = credentials.validate_server_url(server_url.strip())
    except ValueError as exc:
        _emit_error(args, "usage", str(exc), soft_wrap=True)
        return 2
    # A directory at the credentials path can never be replaced by save(), so refuse
    # before prompting or minting a token that would then have nowhere to go.
    cred_path = credentials.credentials_path()
    if credentials.is_blocking_directory(cred_path):
        _emit_error(
            args,
            "usage",
            f"Refusing to log in: {cred_path} is a directory or a symlink to one, "
            "not a credentials file. "
            f"Remove it (rmdir {cred_path}) and run 'pepper login' again.",
            soft_wrap=True,
        )
        return 2

    if args.token or args.manual:
        if as_json and not args.token:
            _emit_error(
                args,
                "usage",
                "JSON mode never prompts, so `login --manual --json` cannot ask for the token. "
                "Run it without --json in a terminal, or pass --token.",
                soft_wrap=True,
            )
            return 2
        return _login_manual(args, server_url, args.token)
    return _login_device(args, server_url, open_browser=not args.no_browser and not as_json)


def _save_login(args: argparse.Namespace, server_url: str, token: SecretStr) -> pathlib.Path | None:
    """Save the validated token, or report why it could not be saved (a read-only or full
    config directory) as the usual error line, JSON under ``--json``, and return ``None``.
    The message names the file, never the token."""
    try:
        return credentials.save(server_url=server_url, token=token)
    except (OSError, credentials.CredentialsError) as exc:
        _emit_error(args, "server", f"Couldn't save the credentials: {exc}")
        return None


def _login_saved_person(
    args: argparse.Namespace, server_url: str, token: SecretStr, who: api_client.Whoami
) -> int:
    """Save a validated personal token and report the login (text on stderr, or one JSON
    object on stdout under ``--json``). The token itself is never part of either."""
    path = _save_login(args, server_url, token)
    if path is None:
        return 1
    _forget_listings()

    def human() -> None:
        render.info(
            render.styled(
                "Logged in as ",
                (sanitize_line(who.display_name), "bold"),
                f" ({sanitize_line(who.email or 'no email')}).",
            )
        )
        render.info(f"Credentials written to {path}.")

    _emit(
        {
            "ok": True,
            "server_url": server_url,
            "agent": False,
            "user_id": who.user_id,
            "display_name": who.display_name,
            "email": who.email,
            "credentials_path": str(path),
        },
        args,
        human,
    )
    return 0


def _login_manual(args: argparse.Namespace, server_url: str, raw_token: str | None) -> int:
    """Manual paste-a-PAT login: prompt if not given, validate, save.

    This is the whole of ``cmd_login`` before the device-login flow
    existed — kept verbatim as the ``--token`` (scripting) / ``--manual``
    (force-prompt) fallback. A typo'd token fails loudly here rather
    than silently breaking the next ``chat``.
    """
    raw_token = raw_token or _prompt_secret("Token (pep_pat_...): ")
    if not raw_token:
        _emit_error(
            args,
            "usage",
            "No token provided. Mint one at <server>/settings#tokens and try again.",
        )
        return 2
    # Wrap at the boundary: the raw string lives only inside this
    # local until it's into the SecretStr, after which the unwrap
    # path is grep-able via ``.get_secret_value()`` call sites.
    token = SecretStr(raw_token)
    is_agent = raw_token.startswith(AGENT_TOKEN_PREFIX)
    del raw_token
    if is_agent and credentials.active_profile() is None:
        # Saving it would overwrite the person's own login in the default file.
        _emit_error(
            args,
            "usage",
            "Agent tokens (pep_agt_) must not replace your own login. "
            "Re-run with a profile: pepper --profile <name> login ...",
        )
        return 2
    if is_agent:
        return _login_agent(args, server_url, token)

    # Validate before saving — a typo'd token should fail loudly here,
    # not silently break the next ``chat``. We close the client right
    # away (no reuse: ``login`` is one-shot).
    try:
        with api_client.ApiClient(server_url=server_url, token=token) as api:
            who = api.whoami()
            _declare_capabilities(api)
    except api_client.ApiError as exc:
        if exc.status == 401:
            _emit_error(
                args, "auth", "Token rejected (401). Double-check what you pasted.", status=401
            )
        else:
            _emit_error(
                args,
                _error_code_for_status(exc.status),
                f"Server rejected the token: {exc}",
                status=exc.status,
            )
        return 1
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {server_url}: {exc}")
        return 1

    return _login_saved_person(args, server_url, token, who)


#: An agent member's token. It authenticates as the agent, not a Pepper account, so it reaches
#: only the room routes; ``whoami`` answers for it from ``/api/v1/groups/self``.
AGENT_TOKEN_PREFIX = api_client.AGENT_TOKEN_PREFIX


def _login_agent(args: argparse.Namespace, server_url: str, token: SecretStr) -> int:
    """Validate and save an agent token.

    ``whoami`` answers only a Pepper account, so an agent token is checked
    against ``GET /api/v1/groups`` instead — the one read every agent may
    make — and saved the same way a PAT is. ``groups`` commands then work
    as the agent; everything else answers 401.
    """
    me: api_client.AgentSelf | None = None
    try:
        with api_client.ApiClient(server_url=server_url, token=token) as api:
            rooms = api.list_groups()
            if rooms.enabled and not rooms.degraded:
                try:
                    me = api.get_agent_self()
                except api_client.ApiError as exc:
                    # Who the agent is, as a courtesy: only a refused token ends the login. A
                    # server without the route (None above) or a hiccup keeps today's output.
                    if exc.status == 401:
                        raise
                except httpx.RequestError:
                    # The token was already accepted by list_groups: a timeout or a dropped
                    # connection on this optional read must not fail the login.
                    me = None
    except api_client.ApiError as exc:
        if exc.status == 401:
            _emit_error(
                args,
                "auth",
                "Agent token rejected (401). It may be revoked or expired.",
                status=401,
            )
        else:
            _emit_error(
                args,
                _error_code_for_status(exc.status),
                f"Server rejected the token: {exc}",
                status=exc.status,
            )
        return 1
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {server_url}: {exc}")
        return 1
    # A 200 can still say the rooms surface is off or unreadable for this
    # person; saving the token then would report a login that cannot work.
    if not rooms.enabled:
        _emit_error(args, "forbidden", "Groups is not enabled on this server for that agent.")
        return 1
    if rooms.degraded:
        _emit_error(
            args,
            "server",
            "The groups service could not read this agent's rooms. Try again shortly.",
        )
        return 1

    path = _save_login(args, server_url, token)
    if path is None:
        return 1
    _forget_listings()

    def human() -> None:
        if me is None:
            render.info(f"Logged in as an agent member of {rooms.total} room(s).")
        else:
            sponsor = (
                f", sponsored by {sanitize_line(me.sponsor_display_name)}"
                if me.sponsor_display_name
                else ""
            )
            render.info(
                f"Logged in as {sanitize_line(me.display_name)} ({sanitize_line(me.person_id)})"
                f"{sponsor}, in {me.room_count} room(s).",
                soft_wrap=True,
            )
        render.info(f"Credentials written to {path}.")

    result: dict[str, object] = {
        "ok": True,
        "server_url": server_url,
        "agent": True,
        "rooms": me.room_count if me is not None else rooms.total,
        "credentials_path": str(path),
    }
    if me is not None:
        result.update(
            person_id=me.person_id,
            display_name=me.display_name,
            sponsor_display_name=me.sponsor_display_name,
            expires_at=me.expires_at,
        )
    _emit(result, args, human)
    return 0


def _login_device(args: argparse.Namespace, server_url: str, *, open_browser: bool) -> int:
    """Browser-based device-authorization login (the default path).

    Starts a device-authorization grant, prints the human code and
    verification URL, opens the browser (unless suppressed), then polls
    until the human approves/denies on the web page or the code expires.
    Ctrl-C during the wait propagates as ``KeyboardInterrupt`` — caught
    by :func:`main`, which prints a newline and returns 130, same as
    everywhere else in the CLI.

    On approval the server has already minted a PAT bound to this
    device; it's validated via ``whoami()`` exactly like
    :func:`_login_manual` before being saved, so a hiccup between mint
    and poll-return is still caught here rather than landing silently
    in the credentials file.
    """
    device_name = f"{getpass.getuser()}@{socket.gethostname()}"[:80]
    try:
        start = api_client.device_start(server_url, device_name)
    except api_client.ApiError as exc:
        if exc.status < 400:  # a 2xx whose body failed validation (device_start)
            _emit_error(
                args, "server", f"The server's device-login response was unusable: {exc.detail}"
            )
            return 1
        _emit_error(
            args,
            _error_code_for_status(exc.status),
            f"Server rejected the device-login request: {exc}",
            status=exc.status,
        )
        return 1
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {server_url}: {exc}")
        return 1

    render.info(
        render.styled(
            "Confirm this code in your browser: ", (sanitize_line(start.user_code), "bold")
        )
    )
    render.info(start.verification_url)
    if open_browser:
        # Best-effort only — a headless box / no default browser must
        # never make the login fail; the URL is already printed above
        # for the human to open by hand.
        with contextlib.suppress(Exception):
            webbrowser.open(start.verification_url)

    # ``device_start`` has already bounded both values (1..DEVICE_MAX_INTERVAL, 1..3600 s).
    interval = start.interval
    deadline = time.monotonic() + start.expires_in

    while True:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            # Never sleep past the authorization's lifetime: a long or grown interval would
            # otherwise hold the CLI asleep well after the code has expired.
            time.sleep(min(interval, remaining))
        if time.monotonic() >= deadline:
            _emit_error(
                args,
                "timeout",
                "Login expired before it was approved. Run 'pepper login' to try again.",
            )
            return 1
        try:
            poll = api_client.device_poll(server_url, start.device_code)
        except api_client.ApiError as exc:
            if exc.status < 400:  # a 2xx whose body failed validation (device_poll)
                _emit_error(
                    args,
                    "server",
                    f"The server's device-login poll response was unusable: {exc.detail}",
                )
                return 1
            _emit_error(
                args,
                _error_code_for_status(exc.status),
                f"Server error while polling for login: {exc}",
                status=exc.status,
            )
            return 1
        except httpx.RequestError as exc:
            _emit_error(args, "network", f"Couldn't reach {server_url}: {exc}")
            return 1

        if poll.status == "pending":
            continue
        if poll.status == "slow_down":
            # Back off: grow the CLI's own poll interval rather than
            # trusting the server's suggested one blindly — a
            # monotonically increasing local interval can't oscillate
            # even if a buggy/mocked server sends inconsistent values. Capped, so repeated
            # slow_downs cannot stretch one wait without limit.
            interval = min(interval + 5, api_client.DEVICE_MAX_INTERVAL)
            continue
        if poll.status == "denied":
            _emit_error(args, "forbidden", "Login was denied.")
            return 1
        if poll.status == "expired":
            _emit_error(
                args,
                "timeout",
                "Login expired before it was approved. Run 'pepper login' to try again.",
            )
            return 1
        if poll.status == "approved":
            break
        _emit_error(args, "server", f"Unexpected response from server (status={poll.status!r}).")
        return 1

    assert poll.token is not None  # "approved" always carries a token
    token = poll.token

    try:
        with api_client.ApiClient(server_url=server_url, token=token) as api:
            who = api.whoami()
            _declare_capabilities(api)
    except api_client.ApiError as exc:
        if exc.status == 401:
            _emit_error(
                args,
                "auth",
                "Token rejected (401) right after approval — run 'pepper login' again.",
                status=401,
            )
        else:
            _emit_error(
                args,
                _error_code_for_status(exc.status),
                f"Server rejected the token: {exc}",
                status=exc.status,
            )
        return 1
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {server_url}: {exc}")
        return 1

    return _login_saved_person(args, server_url, token, who)


def cmd_whoami(args: argparse.Namespace) -> int:
    """``pepper whoami [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        if api.is_agent_token:
            # An agent token is not a Pepper account, so /whoami refuses it. The groups route
            # says who it is; a server without that route (None) keeps the earlier answer.
            me = api.get_agent_self()
            if me is not None:
                _emit(me, args, lambda: _print_agent_self(me))
                return 0
        who = api.whoami()

        def human() -> None:
            # Plain print to stdout — scriptable. Each value is server text on one
            # line, so it is cleaned of terminal controls and line breaks.
            print(f"user_id: {sanitize_line(who.user_id)}")
            print(f"display_name: {sanitize_line(who.display_name)}")
            print(f"email: {sanitize_line(who.email or '')}")
            print(f"timezone: {sanitize_line(who.timezone or '')}")

        _emit(who, args, human)
        return 0

    return _run_personal(args, run)


def _print_agent_self(me: api_client.AgentSelf) -> None:
    """The plain ``whoami`` lines for an agent token (server text, cleaned to one line each)."""
    print(f"person_id: {sanitize_line(me.person_id)}")
    print(f"display_name: {sanitize_line(me.display_name)}")
    print(f"sponsor: {sanitize_line(me.sponsor_display_name or '')}")
    print(f"rooms: {me.room_count}")
    print(f"expires_at: {sanitize_line(me.expires_at or '')}")


def cmd_fortune(args: argparse.Namespace) -> int:
    """``pepper fortune [--json]``: one local fortune. No server, no credentials."""
    fortune = whimsy.pick_fortune()
    _emit({"fortune": fortune}, args, lambda: print(fortune))
    return 0


def cmd_tui(args: argparse.Namespace) -> int:
    """``pepper tui``: the full-screen terminal UI.

    Exit codes (``planning/terminal-ui.md`` §10): 0 on a normal quit, 1 for an auth or
    unexpected error, 2 when it was not started on a terminal or a ``--root`` is refused.
    The terminal check comes first, before credentials or Textual are touched, so a script
    gets one line and a 2.
    """
    if not (sys.stdout.isatty() and _stdin_is_tty()):
        _emit_error(None, "usage", "pepper tui needs an interactive terminal (stdin and stdout)")
        return 2
    creds = _load_or_error(None)
    if creds is None:
        return 1
    try:
        provider = _build_provider(
            getattr(args, "root", None),
            allow_secret_files=getattr(args, "allow_secret_files", False),
        )
    except provider_fs.PathRefused as exc:
        _emit_error(None, "usage", f"--root: {exc}")
        return 2
    # Imported here so no other command pays for Textual (a test pins that).
    from pepper_cli import tui

    try:
        with window_title.window_title(_terminal_title(creds.server_url)):
            return tui.run(server_url=creds.server_url, token=creds.token, provider=provider)
    except httpx.RequestError as exc:
        _emit_error(None, "network", f"Couldn't reach {creds.server_url}: {exc}")
        return 1


def cmd_chat(args: argparse.Namespace) -> int:
    """Dispatch between one-shot ``chat MESSAGE`` and the REPL.

    ``args.message`` is a list (``nargs="*"``) so both the explicit
    (``pepper chat hi there``) and implicit (``pepper hi there``,
    via :func:`main`'s preprocessing) forms route here identically.
    An empty list opens the REPL; anything else joins to a single
    message string for one-shot dispatch.
    """
    message_parts = args.message or []
    # The REPL is exempt from JSON mode (J1): it never emits JSON, errors included.
    # Clearing ``args.json`` keeps ``main``'s 426 handler on text; the startup error
    # paths get ``None`` because ``_emit_error`` re-reads ``PEPPER_JSON`` from ``args``.
    error_args: argparse.Namespace | None = args
    if not message_parts:
        args.json = False
        error_args = None
    creds = _load_or_error(error_args)
    if creds is None:
        return 1
    try:
        provider = _build_provider(
            getattr(args, "root", None),
            allow_secret_files=getattr(args, "allow_secret_files", False),
        )
    except provider_fs.PathRefused as exc:
        _emit_error(error_args, "usage", f"--root: {exc}")
        return 2
    if not message_parts:
        return _run_repl(creds, provider=provider)
    message = " ".join(message_parts).strip()
    if not message:
        _emit_error(args, "usage", "Empty message — nothing to send.")
        return 2
    return _send_one_shot(args, creds, provider, message)


def _send_one_shot(
    args: argparse.Namespace,
    creds: credentials.Credentials,
    provider: provider_fs.FilesystemProvider | None,
    message: str,
) -> int:
    """Stream one turn and print its reply: the shared tail of ``chat MESSAGE`` and ``run``."""
    try:
        with api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api:
            # Stream one-shot turns too: a long turn can exceed the unary
            # request timeout. trace=False keeps stdout to the final reply;
            # provider=None sends no filesystem manifest or local tools.
            ok = _stream_one_turn(
                api,
                message,
                provider=provider,
                trace=False,
                json_args=args if _json_mode(args) else None,
            )
            return 0 if ok else 1
    except api_client.ApiError as exc:
        return _report_api_error(exc, args)
    except httpx.ReadTimeout:
        _emit_error(
            args,
            "network",
            "Timed out waiting for Pepper's reply. The turn may still be running "
            "or saved; check the web chat before sending the message again.",
        )
        return 1
    except httpx.RequestError as exc:
        _emit_error(
            args,
            "network",
            f"Chat connection to {creds.server_url} failed: {exc}. "
            "The turn may have been saved; check the web chat before retrying.",
        )
        return 1


def cmd_run(args: argparse.Namespace) -> int:
    """``pepper run FILE [ARGS...]``: a prompt file as one one-shot turn.

    Everything local (reading the file, building the prompt, checking ``--root``) happens
    before credentials or the network, so a bad file or a missing argument exits 2
    without sending anything.
    """
    text = _read_file_or_stdin(args.file, args)
    if text is None:
        return 2
    try:
        message = prompt_file.build_prompt(text, args.prompt_args)
    except prompt_file.PromptFileError as exc:
        _emit_error(args, "usage", f"{args.file}: {exc}")
        return 2
    try:
        provider = _build_provider(
            args.root, allow_secret_files=getattr(args, "allow_secret_files", False)
        )
    except provider_fs.PathRefused as exc:
        _emit_error(args, "usage", f"--root: {exc}")
        return 2
    creds = _load_or_error(args)
    if creds is None:
        return 1
    return _send_one_shot(args, creds, provider, message)


def _build_provider(
    roots: list[str] | None, allow_secret_files: bool = False
) -> provider_fs.FilesystemProvider | None:
    """The filesystem provider for this invocation, or ``None``.

    ``None`` is the whole no-``--root`` contract: no manifest is sent, the
    request body is byte-identical to what it was before this feature, and
    ``pepper chat`` behaves exactly as it always has.
    """
    if not roots:
        return None
    return provider_fs.FilesystemProvider(roots, allow_secret_files=allow_secret_files)


#: Static slash commands the REPL recognizes regardless of skill
#: state. Kept as a module constant so the completer and the
#: dispatch loop can't drift.
_STATIC_SLASH_COMMANDS: tuple[str, ...] = ("/quit", "/exit", "/clear", "/help")


class _SlashCompleter:
    """prompt_toolkit completer that fires only on ``/`` prefixes.

    Behavior:

    - Buffer starts with ``/`` (or is exactly ``/``): emit static
      commands and one entry per skill (``/<name>``), prefix-matched
      against whatever the user has typed after the slash.
    - Otherwise: no completions. Free-form chat input should never
      pop a completion menu, and we don't want completion to fight
      with the user's typing speed.

    The skill display includes the description as ``meta`` text so
    the completion menu shows what each skill does without the user
    having to commit to a guess.

    Implemented as a class rather than reusing ``WordCompleter`` so
    we can scope completions to the slash-prefix case and inject the
    per-skill meta text in one place.
    """

    def __init__(self, skills: list[api_client.SkillSummary]) -> None:
        # Resolve the full word list once at construction. The skill
        # list is fetched once at REPL startup (see ``_run_repl``)
        # so there's no advantage to lazy evaluation here.
        self._entries: list[tuple[str, str]] = [
            (cmd, "built-in command") for cmd in _STATIC_SLASH_COMMANDS
        ]
        for skill in skills:
            # Surface the description (truncated) as completion-menu
            # meta. Long descriptions get clipped so the menu stays
            # navigable — the full text is in the skill body which
            # the model loads anyway.
            meta = skill.description[:60] + ("…" if len(skill.description) > 60 else "")
            self._entries.append((f"/{skill.name}", meta))

    def get_completions(self, document, complete_event):
        """Yield prefix-matched ``Completion`` objects.

        Imported lazily so the type isn't pulled at module import
        time when the REPL isn't run.
        """
        from prompt_toolkit.completion import Completion

        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        # ``start_position`` of ``-len(text)`` tells prompt_toolkit to
        # replace the whole slash-prefix on commit, not just append —
        # so typing ``/m<Tab>`` and selecting ``/morning-brief``
        # replaces the buffer rather than producing ``/m/morning-brief``.
        for word, meta in self._entries:
            if word.startswith(text):
                yield Completion(word, start_position=-len(text), display_meta=meta)

    async def get_completions_async(self, document, complete_event):
        """Async surface required by prompt_toolkit's buffer.

        ``prompt_toolkit.buffer.Buffer.async_completer`` calls
        ``get_completions_async`` directly via ``async for``. The
        Completer base class supplies a default that wraps the sync
        ``get_completions``; duck-typed completers (like this one,
        kept lightweight to avoid an eager ``prompt_toolkit`` import
        at module load) must implement the async surface themselves
        or the buffer raises ``AttributeError`` at first Tab press.
        """
        for completion in self.get_completions(document, complete_event):
            yield completion


#: How long the REPL banner waits for today's seasonal mark. It is decoration, so a slow
#: server costs the banner its glyph rather than holding up the first prompt.
_SEASON_LOOKUP_TIMEOUT = 3.0


def _repl_season_line(api: api_client.ApiClient) -> str | None:
    """Today's seasonal mark for the REPL banner (``☀️ Summer solstice``), or ``None``.

    Asks ``whoami`` only on a terminal with whimsy on, so scripts and ``PEPPER_NO_WHIMSY``
    cost no request. Any failure is silent: a seasonal glyph never stops the REPL opening.
    """
    is_tty = sys.stderr.isatty()
    if not is_tty or whimsy.whimsy_disabled():
        return None
    try:
        mark = api.whoami(timeout=_SEASON_LOOKUP_TIMEOUT).season
    except (api_client.ApiError, httpx.RequestError, KeyError, ValueError):
        return None
    return whimsy.season_line(mark, is_tty=is_tty)


def _run_repl(
    creds: credentials.Credentials,
    *,
    provider: provider_fs.FilesystemProvider | None = None,
) -> int:
    """Interactive chat REPL.

    Reads one line per prompt via prompt_toolkit (history persists in
    ``history`` beside the credentials file), dispatches each non-empty
    line to ``chat_send_stream`` so the user sees model thoughts /
    tool calls as they happen, then prints the final reply via
    :func:`render.render_reply`.

    Slash commands:

    - ``/quit`` or ``/exit`` — clean exit (rc=0). Ctrl-D does the same.
    - ``/clear`` — clear the terminal.
    - ``/help`` — list these commands.
    - ``/<skill-name>`` — submit ``"Run the <skill-name> skill."`` to
      the agent, which loads the skill via its contextual mechanism
      and acts on it. Tab-completion lists all of the calling user's
      skills (fetched once at REPL startup).

    The REPL is intentionally minimal — Pepper is "one persistent
    conversation per user" on the server side, so there's no
    ``/new-thread`` / ``/branch`` / etc. Keeping the command surface
    small mirrors that.
    """
    # Import lazily so tests that don't exercise the REPL aren't
    # paying for prompt_toolkit's import overhead. Also keeps
    # ``pepper --help`` snappy.
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory

    history_path = credentials.credentials_path().parent / "history"
    history_path.parent.mkdir(parents=True, exist_ok=True)

    with (
        window_title.window_title(_terminal_title(creds.server_url)),
        api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api,
    ):
        # Fetch the skill list once at startup. A 401 here means the
        # token is bad and every subsequent turn would also 401, so
        # bail loudly. Anything else (network blip, 5xx) degrades to
        # static-only completion — a REPL with no skill autocomplete
        # is still useful, a REPL that refuses to open is not.
        skills: list[api_client.SkillSummary] = []
        try:
            skills = api.list_skills()
        except api_client.ApiError as exc:
            if exc.status == 401:
                return _report_api_error(exc)
            render.info(
                render.styled(
                    ("warning:", "yellow"),
                    f" couldn't load skills (HTTP {exc.status}); "
                    "completion will only cover built-in commands.",
                )
            )
        except httpx.RequestError as exc:
            render.info(
                render.styled(
                    ("warning:", "yellow"),
                    f" couldn't load skills ({exc}); completion will only cover built-in commands.",
                )
            )

        completer = _SlashCompleter(skills)
        repl_session: PromptSession = PromptSession(
            history=FileHistory(str(history_path)),
            completer=completer,  # ty:ignore[invalid-argument-type]
            complete_while_typing=False,
        )

        render.info(
            render.styled(
                "Pepper REPL — connected to ",
                (creds.server_url, "bold"),
                ". Type / + Tab for commands, Ctrl-D to exit. Run ",
                ("pepper --help", "bold"),
                " for non-chat subcommands (login / whoami / logout).",
            )
        )
        # The rare pepper (about one start in fifty, never off a terminal, off with
        # PEPPER_NO_WHIMSY=1). On stderr with the rest of the banner, so it never
        # reaches anything piped from stdout.
        if (art := whimsy.startup_pepper(is_tty=sys.stderr.isatty())) is not None:
            render.info(render.styled((art, "green")))
        if (season := _repl_season_line(api)) is not None:
            render.info(season)
        skill_names = {s.name for s in skills}

        while True:
            try:
                line = repl_session.prompt("pepper> ")
            except EOFError:
                # Ctrl-D — clean exit. Print a newline so the next
                # shell prompt doesn't paste onto the prompt arrow.
                render.info("")
                return 0
            except KeyboardInterrupt:
                # Ctrl-C inside the prompt cancels the current line,
                # not the REPL. Loop and re-prompt.
                continue

            line = line.strip()
            if not line:
                continue
            if line in {"/quit", "/exit"}:
                return 0
            if line == "/clear":
                # Stick with raw ANSI rather than dragging in
                # ``shutil.get_terminal_size`` or click — the escape
                # is widely supported and we already require a TTY
                # for the REPL.
                sys.stdout.write("\x1b[2J\x1b[H")
                sys.stdout.flush()
                continue
            if line == "/help":
                render.info(
                    "Commands:\n  /quit, /exit – leave\n  /clear – clear screen\n"
                    "  /help – this\n  /<skill> – ask the agent to run a skill "
                    "(Tab-complete)"
                )
                continue
            if line.startswith("/"):
                # ``/<skill-name>`` — translate into a hint message
                # that the agent's skill-loading mechanism picks up.
                # Keeping the phrasing stable matters: the model uses
                # it to decide which skill to load.
                skill_name = line[1:]
                if skill_name in skill_names:
                    message = f"Run the {skill_name} skill."
                    try:
                        _stream_one_turn(api, message, provider=provider)
                    except api_client.ApiError as exc:
                        if exc.status == 401:
                            _report_api_error(exc)
                            return 1
                        _report_api_error(exc)
                    except httpx.RequestError as exc:
                        render.error(f"Couldn't reach {creds.server_url}: {exc}")
                    continue
                render.error(f"Unknown command: {line}. Type /help for the list.")
                continue

            try:
                _stream_one_turn(api, line, provider=provider)
            except api_client.ApiError as exc:
                # Don't return — the user can keep chatting after a
                # one-off API error (e.g. transient 502). 401 is the
                # exception: a revoked / invalidated token means
                # every subsequent turn will also fail, so bail out
                # of the REPL and tell the user to log in again.
                if exc.status == 401:
                    _report_api_error(exc)
                    return 1
                _report_api_error(exc)
            except httpx.RequestError as exc:
                render.error(f"Couldn't reach {creds.server_url}: {exc}")


def _stream_one_turn(
    api: api_client.ApiClient,
    message: str,
    *,
    provider: provider_fs.FilesystemProvider | None = None,
    trace: bool = True,
    json_args: argparse.Namespace | None = None,
) -> bool:
    """Drive one streamed turn: dispatch each SSE event to a renderer.

    Pulled into a helper so the REPL loop reads as a flat dispatcher
    and so tests can drive a single turn without spinning up the
    whole prompt_toolkit machinery.

    ``provider`` is the local filesystem toolset ``--root`` declared, if
    any. Its manifest rides on the request; its ``client_tool_call`` frames
    are served inline, in this loop, **synchronously** — the answer is
    posted before the next frame is read. That is not a limitation worth
    engineering around: the server runs one client call at a time (each
    costs the turn a tool round), and doing the work between two reads of
    the same stream keeps the whole feature free of threads.

    ``trace`` off suppresses the thought/tool chatter so the one-shot
    ``pepper chat --root … "…"`` prints exactly what it printed before —
    the reply. Tool *calls* are still served either way; only the drawing
    of them changes.

    Return whether the server sent a terminal reply. An error frame or a
    closed stream without a terminal frame must not count as a successful
    one-shot command, and neither path resubmits the message.

    ``json_args`` (the one-shot ``chat MESSAGE --json`` call) switches the output to
    JSON lines (J6): one ``{"kind", "payload"}`` object per streamed event as it
    arrives, the ``reply`` event last; nothing is drawn, and a failure is the J8 line
    on stderr.
    """
    sink: turn.TurnSink
    wait: render.WaitStatus | None = None
    if json_args is not None:
        sink = _JsonTurnSink(api, provider=provider, json_args=json_args)
    else:
        # The waiting spinner: only for a person at a terminal. Pipes, scripts, ``--json`` and
        # trace output never get it, so their bytes are unchanged.
        wait = render.WaitStatus() if not trace and render.wait_status_enabled() else None
        sink = _ReplTurnSink(api, provider=provider, trace=trace, wait=wait)
    if wait is not None:
        wait.start()
    try:
        outcome = turn.run_turn(api, message, sink, provider=provider)
    finally:
        # Also on an error and on Ctrl-C: never leave the line dangling.
        if wait is not None:
            wait.stop()
    if outcome == "reply":
        return True
    if outcome == "ended":
        _emit_error(
            json_args,
            "server",
            "Chat stream ended without a reply. Check the web chat before sending again.",
        )
    return False


class _ReplTurnSink(turn.TurnSink):
    """Draws a turn in the REPL: thoughts as paragraphs, tools as one line each.

    Thought fragments stream onto one line and the block ends it, so a thought reads as a
    paragraph on every backend rather than one word per line on the token-level ones.
    """

    def __init__(
        self,
        api: api_client.ApiClient,
        *,
        provider: provider_fs.FilesystemProvider | None,
        trace: bool,
        wait: render.WaitStatus | None = None,
    ) -> None:
        self.api = api
        self.provider = provider
        self.trace = trace
        #: The waiting spinner, only when stderr is a terminal and nothing else is drawn
        #: (``_stream_one_turn`` decides). It starts and stops around the turn there; this sink
        #: updates its line and pauses it for anything that prints.
        self.wait = wait
        #: Labelled ``tool_call``s still waiting on their result, counted by tool name. Each
        #: such result leaves the line alone and uses up one count, so interleaved parallel
        #: calls never bring a labelled tool's raw name back, and any other result (an
        #: unlabelled call, a local tool, a later unlabelled call of the same tool) shows.
        self._labelled: Counter[str] = Counter()

    def _status(self, text: str) -> None:
        if self.wait is not None:
            self.wait.set(text)

    def _pause(self) -> None:
        if self.wait is not None:
            self.wait.stop()

    def thought_delta(self, text: str, *, first: bool, title: str | None = None) -> None:
        if self.trace:
            render.render_thought_delta(text, first=first)
        elif title:
            self._status(f"{title}…")

    def thought_block(self, text: str, *, streamed: str, title: str | None = None) -> None:
        if self.trace:
            render.end_thought(text, streamed=streamed)
        elif title:
            self._status(f"{title}…")
        elif (plain := render.plain_thought(text)).strip():
            self._status(render.status_tail(plain))

    def retry(self, *, streamed: str) -> None:
        # The abandoned attempt's fragments stay on screen; end their line so the retry's
        # start fresh. The common retry lands before any fragment, and then there is no
        # line to end.
        if self.trace and streamed:
            render.discard_thought()
        self._status("Retrying…")

    def status_phrase(self, text: str) -> None:
        self._status(text)

    def tool_call(self, payload: dict) -> None:
        if self.trace:
            render.render_tool_call(payload)
        if turn.tool_label(payload) is not None:
            self._labelled[str(payload.get("name"))] += 1
        self._status(turn.tool_call_status(payload))

    def tool_result(self, payload: dict) -> None:
        if self.trace:
            render.render_tool_result(payload)
        # A friendly label stays up until the next real status; the raw name and outcome
        # would undo it the moment the tool returned.
        name = str(payload.get("name"))
        if self._labelled[name] > 0:
            self._labelled[name] -= 1
        else:
            self._status(turn.tool_result_status(payload))

    def client_tools(self, payload: dict) -> None:
        if self.trace:
            _render_client_tools_ack(payload)

    def client_tool_call(self, payload: dict) -> None:
        # A local tool may print or prompt: clear the line first, and bring it back after.
        # The pre-tool line is stale by then, so it returns as the idle "Thinking…" until
        # the next phrase or thought replaces it.
        self._pause()
        try:
            _serve_client_tool_call(self.api, payload, provider=self.provider, trace=self.trace)
        finally:
            if self.wait is not None:
                self.wait.set(self.wait.IDLE)
                self.wait.start()

    def reply(self, payload: dict) -> None:
        self._pause()
        render.render_reply(payload.get("reply") or "")
        drafts, skipped = api_client.parse_draft_cards(payload.get("drafts"))
        render.render_drafts(drafts)
        if skipped:
            # The reply itself was delivered; a bad draft card must not fail the turn.
            render.warning(
                f"{skipped} draft(s) from this reply could not be read and are not shown; "
                "nothing was sent."
            )

    def error(self, payload: dict) -> None:
        self._pause()
        render.error(payload.get("message") or "model service unavailable")


class _JsonTurnSink(turn.TurnSink):
    """``chat MESSAGE --json`` (J6): one ``{"kind", "payload"}`` line per frame, nothing drawn."""

    def __init__(
        self,
        api: api_client.ApiClient,
        *,
        provider: provider_fs.FilesystemProvider | None,
        json_args: argparse.Namespace,
    ) -> None:
        self.api = api
        self.provider = provider
        self.json_args = json_args

    def frame(self, event: api_client.StreamEvent) -> None:
        sys.stdout.write(
            json.dumps({"kind": event.kind, "payload": event.payload}, default=str) + "\n"
        )
        sys.stdout.flush()

    def client_tool_call(self, payload: dict) -> None:
        _serve_client_tool_call(
            self.api, payload, provider=self.provider, trace=False, json_args=self.json_args
        )

    def error(self, payload: dict) -> None:
        _emit_error(
            self.json_args,
            "server",
            str(payload.get("message") or "model service unavailable"),
        )


def _render_client_tools_ack(payload: dict) -> None:
    """Say which declared tools the server refused, and why.

    Silent on the happy path. A dropped tool is worth one line because the
    alternative is a model that never calls a tool the user thinks they
    shared, with nothing anywhere saying why.
    """
    reason = payload.get("manifest_reason")
    if reason:
        render.error(f"The server rejected the whole tool manifest: {reason}.")
        return
    for entry in payload.get("rejected") or []:
        render.info(
            render.styled(
                ("note:", "yellow"),
                f" the server dropped {entry.get('name')!r} "
                f"({sanitize_line(str(entry.get('reason')))}).",
            )
        )


def _serve_client_tool_call(
    api: api_client.ApiClient,
    payload: dict,
    *,
    provider: provider_fs.FilesystemProvider | None,
    trace: bool,
    json_args: argparse.Namespace | None = None,
) -> None:
    """Run one tool locally and post the answer back.

    Answers even when there is no provider: a call for a tool this process
    never declared still has a ``call_id`` the server is waiting on, and
    saying so immediately is strictly better than letting it burn the turn's
    whole twenty-second budget on a question already answered.

    Every failure to *post* is swallowed with a note, deliberately. The
    result route's 404 means the call is already gone — timed out, or the
    turn moved on — and there is nothing to recover; raising here would
    abort a stream whose reply is still coming. With ``json_args`` (a JSON-mode
    ``chat``) the note is a J8 line on stderr instead of text, so stderr stays
    parseable; the turn's exit code still says whether the command succeeded.
    """
    answer = turn.answer_client_tool_call(api, payload, provider=provider)
    if answer is None:
        return
    name = answer.name
    if trace:
        render.render_tool_call({"name": name, "args": payload.get("arguments") or {}})
    exc = answer.post_error
    if exc is not None:
        if json_args is not None:
            if isinstance(exc, api_client.ApiError):
                code, status = _error_code_for_status(exc.status), exc.status
            else:
                code, status = "network", None
            _emit_error(
                json_args, code, f"couldn't return {name!r} to the server ({exc}).", status=status
            )
            return
        render.info(
            render.styled(
                ("note:", "yellow"),
                f" couldn't return {name!r} to the server ({exc}).",
            )
        )


def cmd_trajectory_show(args: argparse.Namespace) -> int:
    """``pepper trajectories show <id> [--room ROOM] [--json]``.

    Default mode prints a header and then one line per event (see
    :func:`render.render_trajectory` for the exact shape, which is kept
    stable for tools that parse it). ``--json`` dumps the raw body to
    stdout for ``jq``-able re-querying.

    Exit codes:
      0 — success
      1 — auth failure (revoked / missing token), other API errors
      2 — invalid trajectory id format
    """
    # Validate the UUID shape locally before splatting it into a URL —
    # gives a friendlier error than the server's 422.
    if not _valid_uuid(args.trajectory_id):
        _emit_error(args, "usage", f"trajectory id must be a UUID (got: {args.trajectory_id})")
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        if args.json:
            # The raw wire body, passed through unchanged (J7).
            body = api.trajectory_get_raw(args.trajectory_id)
            if group_id and not _raw_trajectory_in_room(body, group_id):
                return _not_in_room(args)
            _print_json(body)
        else:
            detail = api.trajectory_get(args.trajectory_id)
            if group_id and detail.trajectory.user_id != group_id:
                return _not_in_room(args)
            render.render_trajectory(detail)
        return 0

    return _with_api(run, _report_api_error, args)


def _raw_trajectory_in_room(body: Any, group_id: str) -> bool:
    """Whether a raw ``/trajectories/{id}`` body is this room's turn (its ``user_id``)."""
    header = body.get("trajectory") if isinstance(body, dict) else None
    return isinstance(header, dict) and header.get("user_id") == group_id


def _not_in_room(args: argparse.Namespace) -> int:
    """``trajectories show --room`` on a trajectory that is not that room's: exit 2."""
    _emit_error(args, "not_found", "that trajectory isn't one of this room's turns")
    return 2


def _offset_cursor(value: str | None) -> int | None:
    """Decode a ``trajectories list --before`` cursor (the next offset); ``None`` if malformed.

    The server pages by offset only, so the cursor is that offset as text. It is
    opaque to callers: they pass back whatever ``next_before`` printed.
    """
    if value is None:
        return 0
    return int(value) if value.isdecimal() else None


def cmd_trajectory_list(args: argparse.Namespace) -> int:
    """``pepper trajectories list [--room ROOM] [--limit N] [--before CURSOR] [--json]``.

    Renders newest-first. Each row shows seq + channel + created time
    + a snippet of the first user message — same shape as the web
    list page, condensed for terminal output. ``--json`` is the J3
    envelope; ``next_before`` is set when a full page came back (there may be more).
    """
    offset = _offset_cursor(args.before)
    if offset is None:
        _emit_error(
            args, "usage", f"--before expects a cursor from a previous call (got: {args.before})"
        )
        return 2
    if args.limit < 1:
        _emit_error(args, "usage", "--limit must be at least 1")
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        rows = api.trajectory_list(limit=args.limit, offset=offset, principal=group_id)
        more = str(offset + len(rows)) if len(rows) >= args.limit else None

        def human() -> None:
            render.render_trajectory_list(rows)
            if more is not None:
                # The resolved id, not the typed name: a multi-word name would
                # print unquoted and break the copy-pasted next-page command.
                room = f" --room {group_id}" if group_id else ""
                render.info(
                    f"More: pepper trajectories list{room} --limit {args.limit} --before {more}",
                    soft_wrap=True,
                )

        _emit_list(rows, args, human, next_before=more)
        return 0

    return _with_api(run, _report_room_error if args.room else _report_api_error, args)


def _add_calendar_extras(api: Any, payload: dict[str, Any], *, schedule: bool) -> None:
    """Fold the optional read-only layers into the range payload, in place.

    ``environment`` (weather, daylight), drive ``facts`` on each commute leg in
    ``days[].travel`` and, for ``schedule``, ``schedule_plan``. Each one is best-effort: a
    server that lacks it (404) or fails leaves the plain agenda unchanged.
    """

    def tolerate(call: Any) -> Any:
        try:
            return call()
        except (api_client.ApiError, httpx.RequestError):
            return None

    dates = [w["date"] for w in payload.get("window") or []]
    if dates and len(dates) <= 14:
        payload["environment"] = tolerate(
            lambda: api.calendar_environment(dates=dates, focus=dates[0])
        )
    legs = [leg for day in payload.get("days") or [] for leg in day.get("travel") or []]
    for leg in legs[:_MAX_COMMUTE_LEGS]:
        leg["facts"] = tolerate(lambda leg=leg: api.calendar_travel(leg["token"]))
    if schedule:
        payload["schedule_plan"] = tolerate(api.calendar_schedule_plan)


#: Each leg costs the server a (cached) Maps route lookup, so a month view stays bounded.
_MAX_COMMUTE_LEGS = 12


def cmd_calendar(args: argparse.Namespace) -> int:
    """``pepper calendar [today|week|schedule] [--start D] [--days N] [--room R]
    [--json]``.

    ``--room`` reads the room's calendar view (``principal=<room id>`` on the range and
    planning routes). The weather, drive-time and schedule-plan layers are the caller's
    own, so a room view carries none of them.
    """
    import datetime as dt

    days = args.days if args.days is not None else (7 if args.window == "week" else 1)
    if not 1 <= days <= 31:
        _emit_error(args, "usage", "--days must be between 1 and 31")
        return 2
    try:
        if args.start:
            dt.date.fromisoformat(args.start)
    except ValueError:
        _emit_error(args, "usage", "--start must be YYYY-MM-DD")
        return 2
    if args.room and args.window == "schedule":
        _emit_error(args, "usage", "the schedule view is your own; --room does not apply to it")
        return 2

    def run(api: api_client.ApiClient) -> int:
        principal = None
        if args.room:
            room = _resolve_room_strict(api, args, args.room)
            if isinstance(room, int):
                return room
            principal = room
        # "Today" is the account's date, not the host's: the server reads start in user's zone.
        today = next_view.user_now(api).date()
        start, span = args.start or today.isoformat(), days
        # Your own calendar under your view settings, which the server applies; a room has none.
        week = args.window == "week" and args.days is None and not args.start
        view = None if principal else "week" if week else "saved"
        payload = api.calendar_range(start=start, days=span, principal=principal, view=view)
        today_left_out = False
        if view == "week" and (dates := [str(w.get("date")) for w in payload.get("window") or []]):
            # The server chose the dates; the rest of this read follows them.
            start = dates[0]
            span = (dt.date.fromisoformat(dates[-1]) - dt.date.fromisoformat(start)).days + 1
            today_left_out = today.isoformat() not in dates
        if principal is None:
            _add_calendar_extras(api, payload, schedule=args.window == "schedule")
        mode = "schedule" if args.window == "schedule" else "calendar"

        def show() -> None:
            render.render_calendar(payload, mode=mode)
            if today_left_out:
                render.info("Today isn't in this view. Run pepper calendar to see it.")

        _emit(payload, args, show)
        return 0

    return _run_personal(args, run)


def _resolve_room_strict(
    api: api_client.ApiClient, args: argparse.Namespace, value: str
) -> str | int:
    """Resolve ``--room`` to a room id, else report why (J8 under ``--json``) and return
    the exit code.

    A UUID must be the id of one of your rooms; a name matches exactly, else as a unique
    prefix, on one of their names (archived rooms too). An unknown or ambiguous room is
    exit 2, never a silent empty result: ``next`` filters locally, so an id nobody
    checked would read as an empty room. A rooms list the server could not produce
    (groups off, or degraded) is exit 1 and says so, rather than "no such room" — the
    input may be fine.
    """
    for archived in (False, True):
        gl = api.list_groups(archived=archived)
        if not gl.enabled:
            # Worded and coded as the rooms leaves report it (``_with_room_api``).
            _emit_error(args, "forbidden", "Rooms are not enabled for your account.")
            return 1
        if gl.degraded:
            _emit_error(
                args, "server", "The rooms service could not read your rooms. Try again shortly."
            )
            return 1
        if _valid_uuid(value):
            hit = next((g for g in gl.groups if g.group_id.lower() == value.lower()), None)
            if hit is not None:
                return hit.group_id
            continue
        match, candidates = _match_by_name(value, gl.groups, name_of=lambda g: g.display_name)
        if match is not None:
            return match.group_id
        if candidates:
            listing = ", ".join(f"{g.display_name!r} ({g.group_id})" for g in candidates)
            _emit_error(args, "ambiguous", f"{value!r} matches more than one room: {listing}")
            return 2
    what = "id" if _valid_uuid(value) else "named"
    _emit_error(args, "not_found", f"no room {what} {value!r} — run 'pepper rooms list'")
    return 2


def cmd_next(args: argparse.Namespace) -> int:
    """``pepper next [--room R] [--source PREFIX] [--all] [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        room_id = None
        if args.room:
            room = _resolve_room_strict(api, args, args.room)
            if isinstance(room, int):
                return room
            room_id = room
        scope = next_view.Scope(room_id=room_id, source=args.source)
        result = next_view.assemble(api, scope=scope, show_all=args.all)
        # What is shown is what gets numbered, in the listing ``todos done N`` reads.
        problem = todos_view.VIEW.save(
            todos_view.listing_rows(result["todos"]["items"]), todos_view.meta(room_id)
        )
        if _listing_unusable(args, problem):
            return 1
        if args.json:
            # Under ``todos``: the top-level ``note`` is the calendar's.
            result["todos"].update(_unsaved_meta(problem))
            _print_json(result)
        else:
            render.render_next(result)
        _warn_unsaved(args, problem)
        return 0

    return _run_personal(args, run)


def cmd_todo_list(args: argparse.Namespace) -> int:
    """``pepper todos list [--status S] [--room ROOM] [--mine | --asked] [--json]``.

    Numbers what it prints and remembers them (``todos-view.json`` next to the credentials, with
    the room it came from) for ``done``/``reopen``/``dismiss``/``edit N``; ``--json`` saves the
    same list but stays the raw rows, with no numbers.

    ``--mine`` is what was asked of you (every room, or with ``--room`` that room's);
    ``--asked`` is what you asked of others, so it needs a room. The server filters."""
    if args.asked and not args.room:
        _emit_error(args, "usage", "--asked needs --room: say which room's asks to list")
        return 2

    def run(api: api_client.ApiClient) -> int:
        extra: dict[str, bool] = {}
        if args.mine:
            extra["mine"] = True
        if args.asked:
            extra["asked"] = True
        group_id = _opt_group(api, args.room, args=args)
        rows = api.list_todos(status=args.status, group_id=group_id, **extra)
        problem = todos_view.VIEW.save(todos_view.listing_rows(rows), todos_view.meta(group_id))
        if _listing_unusable(args, problem):
            return 1
        # The server's order, numbered in the text view; --json stays the raw rows.
        _emit_list(
            rows,
            args,
            lambda: render.render_todo_list(rows, numbered=True),
            **_unsaved_meta(problem),
        )
        _warn_unsaved(args, problem)
        return 0

    return _with_api(run, _report_api_error, args)


def cmd_todo_create(args: argparse.Namespace) -> int:
    """``pepper todos create <title...> [--details D] [--due DATE] [--priority P]
    [--next-action TEXT] [--room ROOM [--assignee PERSON]]``.

    A room's todo takes the same fields, but its ``--due`` is a ``YYYY-MM-DD`` day only.
    ``--assignee`` asks a member of that room: the CLI resolves the name to a roster person
    id (the matcher ``--mention`` uses) and the server checks everything else. Exit codes:
    0 ok · 1 auth/API/transport · 2 bad input (blank title / blank ``--next-action`` /
    unparseable ``--due`` / ``--assignee`` without ``--room`` / an unknown or ambiguous person).
    """
    title = " ".join(args.title).strip()
    if not title:
        _emit_error(args, "usage", "todo title cannot be empty")
        return 2
    next_action = args.next_action.strip() if args.next_action is not None else None
    if next_action == "":
        _emit_error(
            args, "usage", "next action cannot be empty (leave it off and Pepper writes one)"
        )
        return 2
    if args.assignee and not args.room:
        _emit_error(args, "usage", "--assignee needs --room: asks are made in a room")
        return 2
    due_iso, due_day, bad_due = _todo_due_args(args)
    if bad_due:
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        assignee_id = (
            _need_person(api, group_id, args.assignee, args=args)
            if args.assignee and group_id
            else None
        )
        todo = api.create_todo(
            title=title,
            details=args.details,
            priority=args.priority,
            due_date=due_iso,
            due=due_day,
            group_id=group_id,
            **({"assignee_person_id": assignee_id} if assignee_id else {}),
            **({"next_action": next_action} if next_action else {}),
        )

        def human() -> None:
            render.info(f"Added todo {todo.id}")
            if todo.assignee is not None:
                render.info(f"Asked {render.person_label(todo.assignee)}.")
            if not args.room:
                render.render_todo_list([todo])

        _emit(todo, args, human)
        return 0

    return _with_api(run, _report_api_error, args)


def cmd_todo_done(args: argparse.Namespace) -> int:
    """``pepper todos done <id> [--room ROOM]``."""
    return _tick_todo(args, reopen=False)


def cmd_todo_reopen(args: argparse.Namespace) -> int:
    """``pepper todos reopen <id> [--room ROOM]``."""
    return _tick_todo(args, reopen=True)


class _TodoRef(NamedTuple):
    """A todo ref resolved: the id to send, and how the last listing scoped it (``held`` is
    False for an id that listing never held, which is passed on as given)."""

    id: str
    held: bool
    meta: dict[str, Any]


def _todo_ref(args: argparse.Namespace) -> _TodoRef | None:
    """The todo ``args.todo_id`` names: a number from the last ``todos list`` / ``next``, a
    unique prefix of an id it held, or a full UUID (passed on as given). ``None`` after the
    error is reported (exit 2); nothing here touches the network."""
    try:
        todo_id, row, meta = todos_view.VIEW.resolve(args.todo_id)
    except numbered_view.RefError as exc:
        _emit_error(args, exc.code, str(exc), soft_wrap=True)
        return None
    if row is None and not _valid_uuid(todo_id):
        _emit_error(
            args,
            "usage",
            f"todo id must be a UUID, a number from 'pepper todos list', or a prefix of an id "
            f"it showed (got: {args.todo_id})",
            soft_wrap=True,
        )
        return None
    return _TodoRef(todo_id, row is not None, meta)


def _todo_room_matches(args: argparse.Namespace, found: _TodoRef, group_id: str | None) -> bool:
    """False, after the error is reported, when the listing a number or prefix came from was
    another room's (or yours, against ``--room``): the number would name a different todo
    than the one shown. A full UUID names its todo outright and is never checked."""
    if not found.held or _valid_uuid(args.todo_id.strip()):
        return True
    saved = found.meta.get("room_id")
    if todos_view.same_room(saved, group_id):
        return True
    if saved is None:
        why = "the last 'pepper todos list' (or 'pepper next') was your own todos, not a room's"
        fix = "drop --room, or list that room's todos first"
    elif group_id is None:
        why = "the last 'pepper todos list' (or 'pepper next') was a room's todos, not yours"
        fix = "pass --room, or list your own todos first"
    else:
        why = "the last 'pepper todos list' (or 'pepper next') was another room's todos"
        fix = "list this room's todos first"
    _emit_error(
        args,
        "usage",
        f"{why}, so {args.todo_id} would name a different todo: {fix}",
        soft_wrap=True,
    )
    return False


def _tick_todo(args: argparse.Namespace, *, reopen: bool) -> int:
    """``done`` / ``reopen``. A tick also releases the rest of the todo's held time, as
    ticking it on Schedule does. A wrong id or room is the server's one uniform answer;
    there is no fall-through to other rooms."""
    found = _todo_ref(args)
    if found is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        if not _todo_room_matches(args, found, group_id):
            return 2
        change = api.reopen_todo if reopen else api.complete_todo
        todo = change(found.id, group_id=group_id)
        _emit(
            todo,
            args,
            lambda: render.info(f"{'Reopened' if reopen else 'Marked done'}: {found.id}"),
        )
        return 0

    return _with_api(run, _report_api_error, args)


def cmd_todo_dismiss(args: argparse.Namespace) -> int:
    """``pepper todos dismiss <id> [--room ROOM] [--reason TEXT]``.

    On an ask, the person asked dismissing it is declining and the person who asked is
    withdrawing. ``--reason`` is optional and sent when given; any refusal from the
    server is shown as it came."""
    found = _todo_ref(args)
    if found is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        extra = {"reason": args.reason} if args.reason is not None else {}
        group_id = _opt_group(api, args.room, args=args)
        if not _todo_room_matches(args, found, group_id):
            return 2
        todo = api.dismiss_todo(found.id, group_id=group_id, **extra)
        _emit(todo, args, lambda: render.info(f"Dismissed: {todo.title}"))
        return 0

    return _with_api(run, _report_todo_error, args)


def _todo_due_args(args: argparse.Namespace) -> tuple[str | None, str | None, bool]:
    """``(due_date ISO, due day, bad)`` from ``--due``: a room's takes a bare day only.

    ``bad`` is True once the error has been printed (exit 2)."""
    if not args.due:
        return None, None, False
    if args.room:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.due):
            _emit_error(args, "usage", "with --room, --due must be 'YYYY-MM-DD'")
            return None, None, True
        return None, args.due, False
    due_iso, err = parse_due(args.due)
    if err is not None:
        _emit_error(args, "usage", err)
        return None, None, True
    return due_iso, None, False


def cmd_todo_edit(args: argparse.Namespace) -> int:
    """``pepper todos edit <id> [--room ROOM] [--title T] [--details D] [--due DATE]
    [--priority P] [--assignee PERSON] [--clear details|priority|due] [--next-action TEXT |
    --clear-next-action | --accept-suggestion | --dismiss-suggestion]``.

    Sends only what was given. On an ask only the person who asked may edit, and both
    copies follow; ``--assignee`` hands it to another member. There is no ``--if-match``:
    a todo has no version token, and the server refuses a change that raced another
    (409), which this prints with the server's own words. Exit codes: 0 ok · 1 refused
    or transport · 2 bad input (nothing to change / a clash / an unknown person).
    """
    found = _todo_ref(args)
    if found is None:
        return 2
    if args.assignee and not args.room:
        _emit_error(args, "usage", "--assignee needs --room: asks are made in a room")
        return 2
    given = {
        "title": args.title,
        "details": args.details,
        "priority": args.priority,
        "due": args.due,
    }
    for field in args.clear:
        if given[field] is not None:
            _emit_error(args, "usage", f"--{field} and --clear {field} contradict each other")
            return 2
    if args.title is not None and not args.title.strip():
        _emit_error(args, "usage", "todo title cannot be empty")
        return 2
    if args.next_action is not None and not args.next_action.strip():
        _emit_error(args, "usage", "next action cannot be empty (--clear-next-action drops it)")
        return 2
    next_given = (
        args.next_action is not None
        or args.clear_next_action
        or args.accept_suggestion
        or args.dismiss_suggestion
    )
    if (
        all(v is None for v in given.values())
        and not args.clear
        and not args.assignee
        and not next_given
    ):
        _emit_error(
            args,
            "usage",
            "nothing to change: give --title, --details, --due, --priority, --next-action, "
            "--assignee or --clear",
        )
        return 2
    due_iso, due_day, bad_due = _todo_due_args(args)
    if bad_due:
        return 2

    fields: dict[str, Any] = {}
    if args.title is not None:
        fields["title"] = args.title.strip()
    if args.details is not None:
        fields["details"] = args.details
    if args.priority is not None:
        fields["priority"] = args.priority
    if due_iso is not None:
        fields["due_date"] = due_iso
    if due_day is not None:
        fields["due"] = due_day
    for field in args.clear:
        fields["due" if field == "due" else field] = None
    if args.next_action is not None:
        fields["next_action"] = args.next_action.strip()
    elif args.clear_next_action:
        fields["next_action"] = None
    elif args.accept_suggestion:
        fields["next_action_suggestion"] = "accept"
    elif args.dismiss_suggestion:
        fields["next_action_suggestion"] = "dismiss"

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        if not _todo_room_matches(args, found, group_id):
            return 2
        body = dict(fields)
        if args.assignee and group_id:
            body["assignee_person_id"] = _need_person(api, group_id, args.assignee, args=args)
        todo = api.edit_todo(found.id, body, group_id=group_id)

        def human() -> None:
            render.info(f"Updated todo {todo.id}")
            if todo.assignee is not None:
                render.info(f"Asked {render.person_label(todo.assignee)}.")

        _emit(todo, args, human)
        return 0

    return _with_api(run, _report_todo_error, args)


def _report_todo_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """:func:`_report_api_error`, with a pointer after a 409.

    A 409 on a todo is the server saying the todo (or the ask behind it) is not as it was
    when you looked, or is not in a state that takes this change. Its text is shown as it
    came; the CLI adds only what to do next. 403 and 422 texts (not your ask, a title that
    is too long) need no addition. In JSON mode the pointer is left out, so stderr stays the
    one J8 error document."""
    code = _report_api_error(exc, args)
    if exc.status == 409 and not (args is not None and _json_mode(args)):
        render.info("Run 'pepper todos list' to see it as it is now, then try again.")
    return code


def _resolve_task_id(
    api: api_client.ApiClient,
    task: str,
    *,
    group_id: str | None = None,
    args: argparse.Namespace | None = None,
) -> str | None:
    """Turn a task name into its id, passing a UUID straight through.

    The API is keyed by id, but a name is the handle every other surface
    uses — the agent cancels by name, the listing prints names — so making
    the CLI id-only would be the one place a user has to paste a UUID to
    do what they can say in a sentence.

    Paused tasks are included in the lookup: ``resume`` is the command
    most likely to be reached by name, and it only ever targets one.
    Returns ``None`` (after printing the error) when no task matches.

    With ``group_id`` the name is looked up among that room's tasks — a
    room's names are its own namespace, so yours never answer for it. A
    UUID still passes straight through: the server refuses one that is not
    this room's task.

    With ``args`` the miss is reported through :func:`_emit_error` (J8 under
    ``--json``) instead of plain text.
    """

    def say(message: str) -> None:
        if args is None:
            render.error(message)
        else:
            _emit_error(args, "not_found", message)

    if _valid_uuid(task):
        return task
    if group_id:
        rows = api.list_scheduled_tasks(include_inactive=True, group_id=group_id)
    else:
        rows = api.list_scheduled_tasks(include_inactive=True)
    for row in rows:
        if row.name == task:
            return row.id
    if group_id:
        say(
            f"no scheduled task named {task!r} in that room — "
            "run 'pepper scheduled-tasks list --all --room ROOM'"
        )
    else:
        say(f"no scheduled task named {task!r} — run 'pepper scheduled-tasks list --all'")
    return None


def _report_room_task_error(
    exc: api_client.ApiError, args: argparse.Namespace | None = None
) -> int:
    """A room-task command's errors: 403 is the owner gate, said in one fixed
    sentence; everything else carries the server's own ``detail`` (no such
    room, no such task, a taken name, a full budget), which is written to be
    read."""
    if exc.status == 403:
        _emit_error(args, "forbidden", _ROOM_TASK_OWNER_ONLY, status=403)
        return 1
    return _report_api_error(exc, args)


def _destination_dialect_error(
    to: list[str] | None, *, room: str | None, topic: str | None
) -> str | None:
    """Why this ``--to`` / ``--topic`` combination cannot be sent, or ``None``.

    Argparse accepts both dialects; this is where ``--room`` decides which
    one applies, so a wrong pairing is a usage error (exit 2) rather than a
    round-trip 422.
    """
    chosen = _wire_destinations(to)
    if room:
        wrong = [d for d in to or [] if _wire_destinations([d])[0] not in _ROOM_DESTINATION_CHOICES]
        if wrong:
            return (
                f"--to {wrong[0]} isn't available with --room — a room's task "
                f"announces to: {', '.join(_ROOM_DESTINATION_SHOWN)}"
            )
        if topic is not None and "groups_service" not in chosen:
            return "--deliver-topic picks the topic for --to room; pass that too"
        return None
    if topic is not None:
        return "--deliver-topic is only available with --room"
    wrong = [d for d in to or [] if d not in _DESTINATION_CHOICES]
    if wrong:
        return f"--to {wrong[0]} is only available with --room"
    return None


def _task_report(args: argparse.Namespace) -> Callable[[api_client.ApiError, Any], int]:
    """The error reporter for a scheduled-tasks leaf: the owner gate under ``--room``."""
    return _report_room_task_error if getattr(args, "room", None) else _report_api_error


def cmd_scheduled_task_list(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks list [--all] [--room ROOM] [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        if args.room:
            group_id = _need_group(api, args.room, args=args)
            rows = api.list_scheduled_tasks(include_inactive=args.all, group_id=group_id)
        else:
            rows = api.list_scheduled_tasks(include_inactive=args.all)
        _emit_list(rows, args, lambda: render.render_scheduled_task_list(rows))
        return 0

    return _with_api(run, _task_report(args), args)


def cmd_scheduled_task_show(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks show <task> [--room ROOM] [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        detail = api.get_scheduled_task(task_id, group_id=group_id)
        _emit(detail, args, lambda: render.render_scheduled_task(detail))
        return 0

    return _with_api(run, _task_report(args), args)


#: Separates the timestamp from the row id inside a ``runs``/``thread`` cursor.
_KEYSET_SEP = "|"


def _keyset_cursor(timestamp: str, row_id: str) -> str:
    """The ``next_before`` of a keyset page: the boundary row's time and id, as one string."""
    return f"{timestamp}{_KEYSET_SEP}{row_id}"


def _keyset_parts(cursor: str | None) -> tuple[str | None, str | None]:
    """Split a ``--before`` cursor into the server's ``(before, before_id)``.

    A bare timestamp (no id) is accepted too: it pages by time alone.
    """
    if not cursor:
        return None, None
    before, sep, before_id = cursor.partition(_KEYSET_SEP)
    return before, (before_id if sep and before_id else None)


def _page_limit_ok(args: argparse.Namespace) -> bool:
    """A usage error (reported) when ``--limit`` is outside the server's 1..100."""
    if args.limit is not None and not 1 <= args.limit <= 100:
        _emit_error(args, "usage", "--limit must be between 1 and 100")
        return False
    return True


def cmd_scheduled_task_runs(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks runs <task> [--room ROOM] [--limit N] [--before C] [--json]``."""
    if not _page_limit_ok(args):
        return 2
    before, before_id = _keyset_parts(args.before)

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        rows = api.list_scheduled_task_runs(
            task_id, limit=args.limit, before=before, before_id=before_id, group_id=group_id
        )
        # Newest first: the last row bounds the next (older) page. A short page is the end.
        more = bool(rows) and len(rows) >= args.limit
        cursor = _keyset_cursor(rows[-1].fired_at, rows[-1].id) if more else None
        _emit_list(rows, args, lambda: render.render_scheduled_task_runs(rows), cursor)
        return 0

    return _with_api(run, _task_report(args), args)


def cmd_scheduled_task_thread(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks thread <task> [--room ROOM] [--limit N] [--before C] [--json]``.

    Read-only. To reply into the thread, chat normally — the server
    routes a reply by conversation, not through this command.
    """
    if not _page_limit_ok(args):
        return 2
    before, before_id = _keyset_parts(args.before)

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        rows = api.get_scheduled_task_thread(
            task_id, limit=args.limit, before=before, before_id=before_id, group_id=group_id
        )
        # Oldest first within the page: the first row bounds the next (older) page.
        more = bool(rows) and len(rows) >= args.limit
        cursor = _keyset_cursor(rows[0].created_at, rows[0].id) if more else None
        _emit_list(rows, args, lambda: render.render_scheduled_task_thread(rows), cursor)
        return 0

    return _with_api(run, _task_report(args), args)


def cmd_scheduled_task_create(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks create <name> --prompt P (--cron C | --at T) ...``.

    Exit codes: 0 ok · 1 auth/API/transport · 2 bad input (neither or both
    of --cron/--at, no --prompt, --to alongside --silent, unparseable --at).

    With ``--room`` the task is the room's: ``--cron`` or ``--at``, a
    ``--prompt`` and/or a ``--skill`` the room has been granted, no
    ``--description``, and ``--to`` in the room's dialect. A flag the room
    form lacks is exit 2; a non-owner is refused by the server (exit 1).
    """
    dialect_err = _destination_dialect_error(args.to, room=args.room, topic=args.deliver_topic)
    if dialect_err is not None:
        _emit_error(args, "usage", dialect_err)
        return 2
    if args.room:
        return _create_room_scheduled_task(args)
    if args.skill is not None:
        _emit_error(args, "usage", "--skill is only available with --room")
        return 2
    if args.prompt is None:
        _emit_error(args, "usage", "--prompt is required")
        return 2
    if (args.cron is None) == (args.at is None):
        _emit_error(args, "usage", "pass exactly one of --cron (recurring) or --at (one-off)")
        return 2
    if args.to and args.silent:
        _emit_error(
            args, "usage", "--silent means announce nowhere; it can't be combined with --to"
        )
        return 2
    run_at: str | None = None
    if args.at:
        run_at, err = parse_due(args.at, flag="--at")
        if err is not None:
            _emit_error(args, "usage", err)
            return 2
    # Three states on the wire, and only one of them is "don't send the
    # key": omitting inherits the user's notification preference, ``[]``
    # is the silent task, a list pins those.
    destinations: list[str] | None = None
    if args.silent:
        destinations = []
    elif args.to:
        destinations = _wire_destinations(args.to)

    def run(api: api_client.ApiClient) -> int:
        task = api.create_scheduled_task(
            name=args.name,
            prompt=args.prompt,
            cron=args.cron,
            run_at=run_at,
            timezone=args.timezone,
            description=args.description,
            destinations=destinations,
        )

        def human() -> None:
            render.info(f"Scheduled {task.name!r}.")
            render.render_scheduled_task_list([task])

        _emit(task, args, human)
        return 0

    return _with_api(run, _report_api_error, args)


def _create_room_scheduled_task(args: argparse.Namespace) -> int:
    """``scheduled-tasks create --room``. The dialect is already checked."""
    if args.description is not None:
        _emit_error(args, "usage", "--description isn't available with --room")
        return 2
    if args.prompt is None and args.skill is None:
        _emit_error(args, "usage", "with --room, pass --prompt, --skill, or both")
        return 2
    if (args.cron is None) == (args.at is None):
        _emit_error(args, "usage", "pass exactly one of --cron (recurring) or --at (one-off)")
        return 2
    run_at: str | None = None
    if args.at:
        run_at, err = parse_due(args.at, flag="--at")
        if err is not None:
            _emit_error(args, "usage", err)
            return 2
    if args.to and args.silent:
        _emit_error(
            args, "usage", "--silent means announce nowhere; it can't be combined with --to"
        )
        return 2
    # Omitted leaves the delivery to the server (what it picks depends on
    # the deployment); ``[]`` is silent, a list pins those.
    destinations: list[str] | None = None
    if args.silent:
        destinations = []
    elif args.to:
        destinations = _wire_destinations(args.to)

    def run(api: api_client.ApiClient) -> int:
        task = api.create_scheduled_task(
            name=args.name,
            prompt=args.prompt,
            skill=args.skill,
            cron=args.cron,
            run_at=run_at,
            timezone=args.timezone,
            destinations=destinations,
            group_id=_need_group(api, args.room, args=args),
            topic=args.deliver_topic,
        )

        def human() -> None:
            render.info(f"Scheduled {task.name!r} on the room.")
            render.render_scheduled_task_list([task])

        _emit(task, args, human)
        return 0

    return _with_api(run, _report_room_task_error, args)


#: ``scheduled-tasks edit``'s field keys as the flags that set them, for messages.
_EDIT_FLAG_NAMES = {
    "prompt": "--prompt",
    "cron": "--cron",
    "run_at": "--at",
    "timezone": "--timezone",
    "description": "--description",
}


def _saved_flags(edits: dict[str, object]) -> str:
    """The flags of the field edits that landed, for the partial-save message."""
    return ", ".join(
        "--clear-description" if k == "description" and v is None else _EDIT_FLAG_NAMES.get(k, k)
        for k, v in edits.items()
    )


def cmd_scheduled_task_edit(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks edit <task> [field flags] [--to D... | --default | --silent]``.

    Only the flags actually passed are sent, so the server can tell "leave
    this alone" from "set it to this" — which is why the edits dict is
    built key by key rather than from a namespace dump.

    The delivery flags replace the whole set, so exactly one of ``--to``
    (repeatable), ``--default`` and ``--silent`` may be given: a command with
    no choice on it would have to guess between inherit and silent, which are
    opposite answers. Field flags and delivery are two requests (the server
    takes them separately), so every check that can run locally runs before
    either is sent; field changes go first, and if the delivery request then
    fails the error says the field changes were saved.

    With ``--room`` the room's task is edited, fields and delivery together in
    ONE request (the server applies it atomically, so there is no partial
    save): ``--to`` in the room's dialect or ``--silent``, no ``--default`` (a
    room has no notification preference of its own to follow). Pausing and
    resuming stay ``pause`` / ``resume``: the server takes ``active`` alone.
    """
    if args.description is not None and args.clear_description:
        _emit_error(args, "usage", "pass either --description or --clear-description, not both")
        return 2
    edits: dict[str, object] = {}
    if args.prompt is not None:
        edits["prompt"] = args.prompt
    if args.cron is not None:
        edits["cron"] = args.cron
    if args.at is not None:
        run_at, err = parse_due(args.at, flag="--at")
        if err is not None:
            _emit_error(args, "usage", err)
            return 2
        edits["run_at"] = run_at
    if args.timezone is not None:
        edits["timezone"] = args.timezone
    if args.description is not None:
        edits["description"] = args.description
    elif args.clear_description:
        edits["description"] = None
    if sum([bool(args.to), args.use_default, args.silent]) > 1:
        _emit_error(args, "usage", "pass only one of --to (repeatable), --default, or --silent")
        return 2
    has_delivery = bool(args.to) or args.use_default or args.silent
    if not edits and not has_delivery and args.deliver_topic is None:
        _emit_error(args, "usage", "nothing to change — pass at least one field to edit")
        return 2
    if args.room and args.use_default:
        _emit_error(args, "usage", "--default isn't available with --room — pass --to or --silent")
        return 2
    if args.room and not edits and not has_delivery:
        _emit_error(args, "usage", "nothing to change — pass a field to edit, --to or --silent")
        return 2
    dialect_err = _destination_dialect_error(args.to, room=args.room, topic=args.deliver_topic)
    if dialect_err is not None:
        _emit_error(args, "usage", dialect_err)
        return 2
    destinations: list[str] | None = None if args.use_default else _wire_destinations(args.to)

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args) if args.room else None
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        if group_id:
            room_task = api.update_room_scheduled_task(
                group_id,
                task_id,
                edits=edits,
                destinations=destinations if has_delivery else None,
                topic=args.deliver_topic,
            )
            _emit(room_task, args, lambda: _edited_human(room_task))
            return 0
        task = api.update_scheduled_task(task_id, edits=edits) if edits else None
        if has_delivery or task is None:  # no field edits means delivery was asked for
            saved = task
            try:
                task = api.set_scheduled_task_destinations(
                    task_id, destinations=destinations, group_id=group_id, topic=args.deliver_topic
                )
            except (api_client.ApiError, httpx.RequestError) as exc:
                if saved is not None:
                    # The field PATCH already landed; say so with the cause.
                    note = (
                        f"saved {_saved_flags(edits)} on {saved.name!r}, "
                        "but changing its delivery failed"
                    )
                    if _json_mode(args):
                        status = exc.status if isinstance(exc, api_client.ApiError) else None
                        cause = (
                            (exc.detail or f"Server returned {exc.status}.")
                            if isinstance(exc, api_client.ApiError)
                            else str(exc)
                        )
                        _emit_error(
                            args, _error_code_for_status(status), f"{note}: {cause}", status=status
                        )
                        raise _UnavailableError from exc
                    render.error(f"{note}:", soft_wrap=True)
                raise
        _emit(task, args, lambda: _edited_human(task))
        return 0

    return _with_api(run, _task_report(args), args)


def _edited_human(task: api_client.ScheduledTaskSummary) -> None:
    render.info(f"Updated {task.name!r}.")
    render.render_scheduled_task_list([task])


def cmd_scheduled_task_renew(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks renew <task>`` — keep a task going past its renewal warning.

    A refusal (422) prints the server's own reason as is. With ``--room`` the room's
    task is renewed (a room owner's write).
    """

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        task = api.renew_scheduled_task(task_id, group_id=group_id)

        def human() -> None:
            render.info(f"Renewed {task.name!r}.")
            render.render_scheduled_task_list([task])

        _emit(task, args, human)
        return 0

    return _with_api(run, _task_report(args), args)


def cmd_scheduled_task_delete(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks delete <task> [--room ROOM] [--yes]`` — remove a task for good.

    Confirms before deleting unless ``--yes`` (required under ``--json``). The
    task goes with its run history; ``pause`` is the reversible version. With
    ``--room`` it is the room's task (a room owner's write; 403 otherwise).
    """
    whose = "the room's" if args.room else "your"
    if (
        code := _confirm_destructive(
            args,
            f"Delete {whose} scheduled task {args.task!r} and its history? This cannot be undone.",
            yes=args.yes,
        )
    ) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        if group_id:
            api.delete_scheduled_task(task_id, group_id=group_id)
        else:
            api.delete_scheduled_task(task_id)
        _emit(
            _mutation_result(None, task_id),
            args,
            lambda: render.info(f"Deleted scheduled task {args.task!r}."),
        )
        return 0

    return _with_api(run, _task_report(args), args)


def cmd_scheduled_task_pause(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks pause <task> [--room ROOM]`` — soft delete, resumable."""
    return _flip_scheduled_task(args, resume=False)


def cmd_scheduled_task_resume(args: argparse.Namespace) -> int:
    """``pepper scheduled-tasks resume <task> [--room ROOM]``."""
    return _flip_scheduled_task(args, resume=True)


def _flip_scheduled_task(args: argparse.Namespace, *, resume: bool) -> int:
    """Shared body for ``pause`` / ``resume``.

    A 422 on resume is the server saying the row exists but can't go back
    on the schedule (a one-off whose moment has passed) — its ``detail``
    is written for the user, so :func:`_report_api_error` prints it as is.

    With ``--room`` the task is looked up among, and flipped on, that room.
    """

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args) if args.room else None
        task_id = _resolve_task_id(api, args.task, group_id=group_id, args=args)
        if task_id is None:
            return 2
        flip = api.resume_scheduled_task if resume else api.cancel_scheduled_task
        row = flip(task_id, group_id=group_id) if group_id else flip(task_id)

        def human() -> None:
            render.info(f"{'Resumed' if resume else 'Paused'}: {row.name}")
            render.render_scheduled_task_list([row])

        _emit(row, args, human)
        return 0

    return _with_api(run, _task_report(args), args)


def _room_skill_shared_by(row: api_client.RoomSkill) -> str:
    """Who shared it, as the listing says it."""
    if row.owner_is_you:
        return "you"
    return row.granted_by or "someone no longer here"


def _room_skill_attribution(row: api_client.RoomSkill) -> str:
    """``shared by X`` for a member's skill, ``granted by X`` for a built-in (it has no owner:
    someone granted it). ``owner_is_you`` is never true for a built-in and the listing names
    the granter by display name only, so the viewer is not recognised here: ``granted by`` the
    name, even when the name is yours."""
    if row.builtin:
        return f"granted by {row.granted_by or 'someone no longer here'}"
    return f"shared by {_room_skill_shared_by(row)}"


def _room_skill_state_note(row: api_client.RoomSkill) -> str | None:
    """Why a room turn cannot run this one, or ``None`` when it can."""
    if row.state == "inactive":
        toolsets = ", ".join(row.ungrantable_toolsets) or "one of its toolsets"
        return f"inactive: a room can't run {toolsets}"
    if row.state == "shadowed":
        return f"shadowed: an earlier {row.name!r} shared here wins"
    if row.state != "active":
        return row.state
    return None


def _room_skill_line(row: api_client.RoomSkill) -> str:
    notes = ["built-in"] if row.builtin else []
    notes.append(_room_skill_attribution(row))
    state = _room_skill_state_note(row)
    if state:
        notes.append(state)
    marker = "*" if row.can_revoke else " "
    # Written straight to stdout, not through rich: one line of server text.
    return sanitize_line(
        f"{marker} {row.name} — {row.description}  [{' · '.join(notes)}]  {row.id}"
    )


def _resolve_room_skill(
    api: api_client.ApiClient,
    value: str,
    group_id: str,
    args: argparse.Namespace | None = None,
) -> str:
    """Turn a shared skill's name into its **grant id**, or exit 2.

    The API is keyed by grant id because a name does not pick a row: two
    members can each share a skill called the same thing into one room. A
    UUID passes straight through (the server 404s one that is not this
    room's). One match is the answer; none or several is reported and
    raises :class:`_BadInputError` — never a guess at which was meant.
    """
    if _valid_uuid(value):
        return value
    matches = [row for row in api.list_room_skills(group_id) if row.name == value]
    if len(matches) == 1:
        return matches[0].id
    if not matches:
        _emit_error(
            args,
            "not_found",
            f"no skill named {value!r} is shared with that room — "
            "run 'pepper skills list --room ROOM'",
            soft_wrap=True,
        )
        raise _BadInputError
    lines = [
        sanitize_line(f"{row.id}  {_room_skill_attribution(row)} ({row.state})") for row in matches
    ]
    head = (
        f"{len(matches)} skills named {value!r} are shared with that room — "
        "pass the grant id in place of the name:"
    )
    if args is not None and _json_mode(args):
        _emit_error(args, "ambiguous", f"{head} {'; '.join(lines)}")
    else:
        render.error(head, soft_wrap=True)
        for line in lines:
            sys.stderr.write(f"  {line}\n")
    raise _BadInputError


def _report_room_skill_share_error(
    exc: api_client.ApiError, args: argparse.Namespace | None = None
) -> int:
    """``skills share --room``: 409 is the email/text-thread refusal, said in one
    fixed sentence; everything else carries the server's own ``detail`` (no
    such skill of yours, a toolset a room can't run, the room unavailable),
    which is written to be read."""
    if exc.status == 409:
        _emit_error(args, "conflict", _ROOM_SKILL_SEALED, status=409)
        return 1
    return _report_api_error(exc, args)


def _report_room_skill_revoke_error(
    exc: api_client.ApiError, args: argparse.Namespace | None = None
) -> int:
    """``skills revoke --room``: 403 is the who-may-revoke gate, said in one
    fixed sentence; everything else carries the server's ``detail``."""
    if exc.status == 403:
        _emit_error(args, "forbidden", _ROOM_SKILL_REVOKE_FORBIDDEN, status=403)
        return 1
    return _report_api_error(exc, args)


def _refuse_room_for_owned_skill(args: argparse.Namespace, verb: str) -> bool:
    """True (after saying why) when ``--room`` was passed to a command that
    only ever acts on the caller's own library."""
    if getattr(args, "room", None):
        _emit_error(args, "usage", _ROOM_OWNS_NO_SKILL.format(verb=verb), soft_wrap=True)
        return True
    return False


def _cmd_room_skills_list(args: argparse.Namespace) -> int:
    def run(api: api_client.ApiClient) -> int:
        rows = api.list_room_skills(_need_group(api, args.room, args=args))

        def human() -> None:
            # Primary output → stdout, plain and grep-able like the own-library
            # listing; the grant id ends every line because it is what tells two
            # same-named rows apart.
            if not rows:
                sys.stdout.write(
                    "(no skills shared with this room — "
                    "try `pepper skills share NAME --room ROOM`)\n"
                )
                return
            for row in rows:
                sys.stdout.write(_room_skill_line(row) + "\n")
            if any(row.can_revoke for row in rows):
                render.info(
                    "* you can revoke it: pepper skills revoke NAME --room ROOM", soft_wrap=True
                )

        _emit_list(rows, args, human)
        return 0

    return _with_api(run, _report_api_error, args)


def _cmd_room_skills_show(args: argparse.Namespace) -> int:
    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        detail = api.get_room_skill(group_id, _resolve_room_skill(api, args.name, group_id, args))

        def human() -> None:
            kind = "built-in skill, " if detail.row.builtin else ""
            how = "granted to this room by" if detail.row.builtin else "shared with this room by"
            note = f"({kind}{how} {_room_skill_shared_by(detail.row)}"
            state = _room_skill_state_note(detail.row)
            render.info(f"{note} — {state})" if state else f"{note})")
            render.write_document(skill_doc.compose_skill_md(_fields_from_detail(detail.skill)))

        _emit(detail, args, human)
        return 0

    return _with_api(run, _report_api_error, args)


def cmd_skills_share(args: argparse.Namespace) -> int:
    """``pepper skills share NAME --room ROOM`` — share one of YOUR skills.

    Sharing one the room already holds changes nothing and says the same.
    Exit codes: 0 ok · 1 auth/API/transport, or the room refused · 2 no such room.
    """

    def run(api: api_client.ApiClient) -> int:
        row = api.share_room_skill(_need_group(api, args.room, args=args), args.name)

        def human() -> None:
            render.info(f"Shared {row.name!r} with the room.")
            state = _room_skill_state_note(row)
            if state:
                render.info(f"It is {state}.")

        _emit(row, args, human)
        return 0

    return _with_api(run, _report_room_skill_share_error, args)


def cmd_skills_revoke(args: argparse.Namespace) -> int:
    """``pepper skills revoke NAME --room ROOM`` — stop sharing it there.

    ``NAME`` is resolved among the room's shared skills; a grant id is taken
    as is. Removes the room's reference only — the skill stays its owner's.
    Exit codes: 0 ok · 1 auth/API/transport, or not yours to revoke ·
    2 no such room, no such shared skill, or an ambiguous name.
    """
    if (
        code := _confirm_destructive(
            args, f"Stop sharing {args.name!r} with that room?", yes=args.yes
        )
    ) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        grant_id = _resolve_room_skill(api, args.name, group_id, args)
        api.revoke_room_skill(group_id, grant_id)
        what = "that skill" if _valid_uuid(args.name) else repr(args.name)
        _emit(
            _mutation_result(None, grant_id),
            args,
            lambda: render.info(
                f"Stopped sharing {what} with the room. The skill itself is untouched."
            ),
        )
        return 0

    return _with_api(run, _report_room_skill_revoke_error, args)


def cmd_skills_list(args: argparse.Namespace) -> int:
    """``pepper skills list [--room ROOM] [--json]`` — yours first, then Pepper's
    built-ins; with ``--room``, the skills shared with that room."""
    if getattr(args, "room", None):
        return _cmd_room_skills_list(args)

    def run(api: api_client.ApiClient) -> int:
        rows = api.list_skills()

        def human() -> None:
            yours = [r for r in rows if not r.builtin]
            builtin = [r for r in rows if r.builtin]
            # The listing is primary output → stdout (pipeable); render.info is
            # stderr chrome, reserved for status lines around commands.
            if yours:
                sys.stdout.write("Yours:\n")
                for row in yours:
                    sys.stdout.write(sanitize_line(f"  {row.name} — {row.description}") + "\n")
            else:
                sys.stdout.write("Yours: (none yet — try `pepper skills create <name>`)\n")
            if builtin:
                sys.stdout.write("Built-in (edit creates an override on your account):\n")
                for row in builtin:
                    sys.stdout.write(sanitize_line(f"  {row.name} — {row.description}") + "\n")

        _emit_list(rows, args, human)
        return 0

    return _run_personal(args, run)


def cmd_skills_show(args: argparse.Namespace) -> int:
    """``pepper skills show <name> [--room ROOM] [--json]`` — print the skill as SKILL.md.

    With ``--room``, one of the skills shared with that room (a grant id is
    accepted in place of the name)."""
    if getattr(args, "room", None):
        return _cmd_room_skills_show(args)

    def run(api: api_client.ApiClient) -> int:
        detail = api.get_skill(args.name)

        def human() -> None:
            if detail.builtin:
                render.info(
                    "(built-in — ``pepper skills edit`` creates an override on your account)"
                )
            render.write_document(skill_doc.compose_skill_md(_fields_from_detail(detail)))

        _emit(detail, args, human)
        return 0

    return _run_personal(args, run)


def _skill_document_from_file(
    path: str, args: argparse.Namespace | None = None
) -> skill_doc.SkillFields | None:
    """Parse a SKILL.md read from ``path`` (``-`` = stdin); report why and return ``None``
    when it can't be read or parsed."""
    text = _read_file_or_stdin(path, args)
    if text is None:
        return None
    fields, err = skill_doc.parse_skill_md(text)
    if fields is None:
        _emit_error(args, "usage", f"couldn't parse the document: {err}")
    return fields


def _skill_editor_refused(args: argparse.Namespace) -> bool:
    """True (after saying why) in JSON mode without ``--file``: JSON mode never opens an
    editor or prompts (J2), so the document has to come from ``--file``."""
    if _json_mode(args) and not args.file:
        _emit_error(args, "usage", "JSON mode does not open an editor; pass --file PATH (or -)")
        return True
    return False


def cmd_skills_create(args: argparse.Namespace) -> int:
    """``pepper skills create <name> [--file PATH|-]`` — template → $EDITOR (or file) → POST.

    Exit codes: 0 ok · 1 auth/API/transport · 2 bad document / aborted / ``--room``.
    """
    if _refuse_room_for_owned_skill(args, "write") or _skill_editor_refused(args):
        return 2
    template = skill_doc.SkillFields(
        name=args.name,
        description="One line: when should Pepper activate this skill?",
        body=(
            "Write the playbook here — concrete steps, exact tool names and\n"
            "arguments, the output format, and the don'ts.\n"
        ),
    )
    if args.file:
        fields = _skill_document_from_file(args.file, args)
    else:
        fields = _edit_skill_document(skill_doc.compose_skill_md(template))
    if fields is None:
        return 2
    if fields.name != args.name:
        _emit_error(
            args,
            "usage",
            f"the document renamed the skill ({args.name!r} → {fields.name!r}) — "
            "keep the name; it's the identifier you asked to create",
        )
        return 2

    def run(api: api_client.ApiClient) -> int:
        created = api.create_skill(
            name=fields.name,
            description=fields.description,
            body=fields.body,
            model=fields.model,
            toolsets=list(fields.toolsets),
            max_tool_rounds=fields.max_tool_rounds,
        )
        _emit(created, args, lambda: render.info(f"Created skill {fields.name!r}."))
        return 0

    return _run_personal(args, run)


def cmd_skills_edit(args: argparse.Namespace) -> int:
    """``pepper skills edit <name> [--file PATH|-]`` — fetch → $EDITOR (or file) → PUT (or
    POST override).

    Editing a built-in never touches the shared row: after confirmation
    the edited document is saved as YOUR same-named skill, which shadows
    the built-in on your account only.
    """
    if _refuse_room_for_owned_skill(args, "edit") or _skill_editor_refused(args):
        return 2

    fetched: list[api_client.SkillDetail] = []

    def fetch(api: api_client.ApiClient) -> int:
        fetched.append(api.get_skill(args.name))
        return 0

    if (code := _run_personal(args, fetch)) != 0:
        return code
    detail = fetched[0]

    if detail.builtin and not args.file:
        answer = _prompt(
            f"{args.name!r} is a built-in skill. Editing creates an override on "
            "your account (the shared version is untouched). Continue? [y/N] "
        )
        if answer.lower() not in ("y", "yes"):
            render.info("Aborted — built-in left as is.")
            return 0

    if args.file:
        fields = _skill_document_from_file(args.file, args)
    else:
        fields = _edit_skill_document(skill_doc.compose_skill_md(_fields_from_detail(detail)))
    if fields is None:
        return 2
    if fields.name != detail.name:
        _emit_error(
            args,
            "usage",
            f"the document renamed the skill ({detail.name!r} → {fields.name!r}) — "
            "names are immutable (rename = delete + create)",
        )
        return 2

    def save(api: api_client.ApiClient) -> int:
        if detail.builtin:
            saved = api.create_skill(
                name=fields.name,
                description=fields.description,
                body=fields.body,
                model=fields.model,
                toolsets=list(fields.toolsets),
                max_tool_rounds=fields.max_tool_rounds,
            )
            said = (
                f"Created your override of {fields.name!r} — it shadows the "
                "built-in on your account."
            )
        else:
            saved = api.update_skill(
                name=fields.name,
                description=fields.description,
                body=fields.body,
                model=fields.model,
                toolsets=list(fields.toolsets),
                max_tool_rounds=fields.max_tool_rounds,
            )
            said = f"Updated skill {fields.name!r}."
        _emit(saved, args, lambda: render.info(said))
        return 0

    return _run_personal(args, save)


def cmd_skills_delete(args: argparse.Namespace) -> int:
    """``pepper skills delete <name> [--yes]`` — confirm, then delete YOUR row.

    Confirms before deleting unless ``--yes``.
    """
    if _refuse_room_for_owned_skill(args, "delete"):
        return 2
    if (
        code := _confirm_destructive(
            args, f"Delete your skill {args.name!r}? This cannot be undone.", yes=args.yes
        )
    ) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        api.delete_skill(args.name)
        _emit(
            _mutation_result(None, args.name),
            args,
            lambda: render.info(f"Deleted skill {args.name!r}."),
        )
        return 0

    return _run_personal(args, run)


def _fields_from_detail(detail: api_client.SkillDetail) -> skill_doc.SkillFields:
    return skill_doc.SkillFields(
        name=detail.name,
        description=detail.description,
        body=detail.body,
        model=detail.model,
        toolsets=detail.toolsets,
        max_tool_rounds=detail.max_tool_rounds,
    )


def _edit_skill_document(initial: str) -> skill_doc.SkillFields | None:
    """Open ``initial`` in $EDITOR and parse the result, reprompting on
    shape errors so a typo doesn't throw the edit away.

    Returns ``None`` when the user aborts (editor failed, no changes on
    a reprompt decline). Value-level validation is the server's job.
    """
    text = initial
    while True:
        edited = _open_in_editor(text)
        if edited is None:
            # _open_in_editor already reported the specific failure
            # (bad $EDITOR, launch error, or nonzero exit).
            render.error("aborting without saving")
            return None
        fields, err = skill_doc.parse_skill_md(edited)
        if fields is not None:
            return fields
        render.error(f"couldn't parse the document: {err}")
        answer = _prompt("Re-open the editor to fix it? [Y/n] ")
        if answer.lower() in ("n", "no"):
            return None
        text = edited


def _open_in_editor(initial: str) -> str | None:
    """Edit ``initial`` in $VISUAL/$EDITOR (:func:`note_edit.open_in_editor`), reporting a
    failure through ``render.error``; ``None`` when there is no edited text."""
    edited, error = note_edit.open_in_editor(initial, prefix="pepper-skill-")
    if error is not None:
        render.error(error)
    return edited


def _to_plain(value: object) -> object:
    """A dataclass instance as a plain dict (recursively); anything else unchanged."""
    import dataclasses

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    return value


def _write_json(data: object) -> None:
    """The one place JSON documents reach stdout: indented, newline-terminated."""
    sys.stdout.write(json.dumps(data, indent=2, default=str))
    sys.stdout.write("\n")


def _print_json(obj: object) -> None:
    """Serialize a dataclass (or a plain list/dict of them) to stdout as JSON.

    ``dataclasses.asdict`` recurses through nested dataclasses (e.g.
    ``GroupSummary.topics``), which covers every ``--json`` call site here
    except one shape it doesn't reach on its own: a *top-level* plain
    ``list`` of dataclass instances (``topics list --json`` — the
    endpoint has no wrapping dataclass of its own), so that case is
    converted element-wise. ``default=str`` is defensive, not load-bearing
    — every field on these wire shapes is already JSON-safe.
    """
    _write_json([_to_plain(v) for v in obj] if isinstance(obj, list) else _to_plain(obj))


# ---------------------------------------------------------------------------
# Shared flags, JSON mode, output and error helpers
#
# The building blocks of the CLI contract in ``planning/cli-information-
# architecture.md`` (§5). Phase 1 only builds them; the commands that adopt
# them move over in the phases that rename those commands, because attaching a
# parent parser changes a leaf's ``--help`` and a list/error shape is a
# breaking change (invariant 4).
# ---------------------------------------------------------------------------

#: ``PEPPER_JSON`` switches JSON mode on only when it is exactly this (J10).
_PEPPER_JSON_ON = "1"


def _json_mode(args: argparse.Namespace) -> bool:
    """Is this invocation in JSON mode (J10)?

    ``--json`` on the command line always wins; otherwise ``PEPPER_JSON`` set to
    exactly ``1``. Any other value, or unset, is off — there is no ``--no-json``;
    ``PEPPER_JSON= pepper …`` switches it off for one command. Only leaves that
    accept ``--json`` call this (the REPL never does, which is the J1
    exemption), so a leaf without the flag never reaches the ``getattr`` default.
    """
    if getattr(args, "ignores_pepper_json", False):
        # ``login`` (J1/J10): only the explicit flag counts.
        return bool(getattr(args, "json", False))
    return bool(getattr(args, "json", False)) or os.environ.get("PEPPER_JSON") == _PEPPER_JSON_ON


def _build_json_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON on stdout instead of text (also on when PEPPER_JSON=1).",
    )
    return parent


def _topic_parent(*, required: bool = False) -> argparse.ArgumentParser:
    """``--topic TOPIC`` parent: required where the verb acts on one topic's messages."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--topic",
        metavar="TOPIC",
        required=required,
        help="Topic: its UUID, or a case-insensitive unique name prefix (needs --room)."
        + (
            ""
            if required
            else " Omit for the most recently active unarchived topic,"
            " or the most recent topic if all are archived."
        ),
    )
    return parent


def _build_yes_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt (required when there is no terminal).",
    )
    return parent


#: ``--wait`` (IA §3.5): the default bound, and the polling schedule (first gap, growth per
#: poll, cap), all in seconds.
_WAIT_DEFAULT_TIMEOUT = 900.0
_WAIT_FIRST_INTERVAL = 2.0
_WAIT_GROWTH = 1.5
_WAIT_MAX_INTERVAL = 15.0
#: The shortest a ``--wait`` poll's request may take: one sent at the deadline gets this much
#: rather than none, so a bounded wait ends at most this long after ``--timeout``.
_WAIT_MIN_REQUEST_TIMEOUT = 1.0


def _build_wait_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--wait",
        action="store_true",
        help="Wait for the work to finish instead of returning its receipt at once.",
    )
    parent.add_argument(
        "--timeout",
        type=float,
        metavar="SECONDS",
        help=(
            f"With --wait: stop waiting after this long (default {_WAIT_DEFAULT_TIMEOUT:g}, "
            "0 = no limit). The work goes on; exit 4."
        ),
    )
    return parent


def _build_page_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--limit", type=int, metavar="N", help="At most N items.")
    parent.add_argument(
        "--before",
        metavar="CURSOR",
        help="Older than this cursor (a next_before value an earlier call printed).",
    )
    parent.add_argument("--since", metavar="CURSOR", help="Newer than this cursor.")
    return parent


#: Built once, attached with ``parents=[...]`` (each has ``add_help=False``).
_json_parent = _build_json_parent()
_yes_parent = _build_yes_parent()
_wait_parent = _build_wait_parent()
_page_parent = _build_page_parent()


def _build_before_parent() -> argparse.ArgumentParser:
    """``--before CURSOR`` alone, for keyset lists that page backwards only (§5.3)."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--before",
        metavar="CURSOR",
        help="Older than this cursor (a next_before value an earlier call printed).",
    )
    return parent


_before_parent = _build_before_parent()


def _room_parent(
    *, required: bool = False, omitted: str = "Omit to act on your own."
) -> argparse.ArgumentParser:
    """``--room ROOM`` parent: required where the verb acts inside a room (§6)."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--room",
        metavar="ROOM",
        required=required,
        help="Room: its UUID, or a case-insensitive unique name prefix."
        + ("" if required else f" {omitted}"),
    )
    return parent


def _emit(obj: object, args: argparse.Namespace, human: Callable[[], None]) -> None:
    """Write ``obj`` as one JSON document in JSON mode, else call ``human()``.

    ``human`` is the existing ``render.py`` formatter, closed over its inputs, so
    JSON mode never runs it and no colour, prose or progress reaches stdout (J2).
    """
    if _json_mode(args):
        _print_json(obj)
    else:
        human()


def _list_envelope(
    items: Sequence[object], next_before: str | None = None, **meta: object
) -> dict[str, object]:
    """The J3 list envelope: ``{"items": [...], "next_before": str|null, **meta}``.

    ``next_before`` is always present (``None`` on the last page and on unpaged
    lists). Server list-level metadata rides beside the two keys as ``meta``.
    """
    return {"items": [_to_plain(item) for item in items], "next_before": next_before, **meta}


def _emit_list(
    items: Sequence[object],
    args: argparse.Namespace,
    human: Callable[[], None],
    next_before: str | None = None,
    **meta: object,
) -> None:
    """Emit a list: the J3 envelope in JSON mode, else ``human()``."""
    if _json_mode(args):
        _write_json(_list_envelope(items, next_before, **meta))
    else:
        human()


#: The J8 ``error.code`` vocabulary.
_ERROR_CODES = frozenset(
    {
        "auth",
        "forbidden",
        "not_found",
        "conflict",
        "validation",
        "ambiguous",
        "usage",
        "upgrade_required",
        "server",
        "network",
        "gap",
        # ``--wait`` only (IA §3.5): the wait ran out, or the run it waited on failed.
        "timeout",
        "run_failed",
    }
)

_ERROR_CODE_BY_STATUS = {
    401: "auth",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    412: "conflict",
    426: "upgrade_required",
}


def _error_code_for_status(status: int | None) -> str:
    """Map an HTTP status (``None`` = no response) to a J8 ``code``."""
    if status is None:
        return "network"
    if status in _ERROR_CODE_BY_STATUS:
        return _ERROR_CODE_BY_STATUS[status]
    return "server" if status >= 500 else "validation"


def _emit_error(
    args: argparse.Namespace | None,
    code: str,
    message: str,
    *,
    status: int | None = None,
    soft_wrap: bool = True,
) -> None:
    """Report an error: one J8 JSON line on stderr in JSON mode, else the usual text line.

    stdout is left empty either way. The caller still returns the exit code (J9).
    ``message`` must never carry a token. ``args=None`` is a caller that has no
    ``--json`` (another command family sharing a helper): always the text line.
    Text errors soft-wrap by default so a command or path in the message stays
    on one line; see :func:`render.error`.
    """
    if code not in _ERROR_CODES:
        raise ValueError(f"unknown error code {code!r}")
    if args is not None and _json_mode(args):
        error: dict[str, object] = {"code": code, "status": status, "message": message}
        # ``notes create/edit --image``: pictures uploaded before the save failed ride in
        # the one error object rather than as text lines beside it.
        if uploaded := getattr(args, "uploaded_pictures", None):
            error["uploaded"] = uploaded
        line = json.dumps({"error": error})
        sys.stderr.write(line + "\n")
    else:
        render.error(message, soft_wrap=soft_wrap)
        if code == "network" and (hint := whimsy.network_hint(is_tty=sys.stderr.isatty())):
            render.info(render.styled((hint, "dim")))


def _creds_or_fail(args: argparse.Namespace) -> credentials.Credentials | None:
    """:func:`_load_or_error` with the J8 error shape in JSON mode."""
    try:
        return credentials.load()
    except credentials.InvalidServerUrlError:
        raise  # a usage error, reported by ``main`` with exit 2
    except credentials.CredentialsError as exc:
        _emit_error(args, "auth", str(exc))
        return None


def _fail_api(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """:func:`_report_api_error` with the J8 error shape in JSON mode (exit 1)."""
    if exc.status == 401:
        message = "Authentication failed (401). Run 'pepper login' to refresh your token."
    elif exc.detail:
        message = f"Server returned {exc.status}: {exc.detail}"
    else:
        message = f"Server returned {exc.status}."
    _emit_error(args, _error_code_for_status(exc.status), message, status=exc.status)
    return 1


def _run_personal(
    args: argparse.Namespace,
    run: Callable[[api_client.ApiClient], int],
    report: Callable[[argparse.Namespace, api_client.ApiError], int] = _fail_api,
) -> int:
    """Open a client for ``run`` and map the failures every personal command shares.

    Errors follow J8 under ``--json`` (one JSON line on stderr), else the usual text.
    """
    creds = _creds_or_fail(args)
    if creds is None:
        return 1
    try:
        with api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api:
            return run(api)
    except api_client.ApiError as exc:
        return report(args, exc)
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {creds.server_url}: {exc}")
        return 1


def _confirm_destructive(
    args: argparse.Namespace,
    prompt: str,
    *,
    yes: bool,
    refusal: str = "this deletes for good; pass --yes to run it without a prompt",
    declined: int = 0,
) -> int | None:
    """Gate a destructive personal command: ``None`` to go ahead, else the exit code.

    ``--yes`` skips it; a terminal gets a y/N question, and a no exits ``declined``; with no
    terminal (or under JSON mode, which never prompts) it refuses with exit 2 and ``refusal``,
    since a script must say ``--yes`` out loud.
    """
    if yes:
        return None
    if _json_mode(args) or not _stdin_is_tty():
        _emit_error(args, "usage", refusal)
        return 2
    if _prompt(f"{prompt} [y/N] ").lower() not in ("y", "yes"):
        render.info("Aborted.")
        return declined
    return None


class _RenamedStubParser(argparse.ArgumentParser):
    """Parser for a retired noun: accepts any argument tail without looking at it.

    ``REMAINDER`` alone is not enough, because an option-looking first token
    (``pepper groups --json``, ``pepper groups -h``) would still be rejected as
    unrecognized before the handler ran.
    """

    def __init__(self, prog: str, handler: Callable[[argparse.Namespace], int]) -> None:
        super().__init__(prog=prog, add_help=False)
        self._stub_handler = handler

    def parse_known_args(
        self, args: Iterable[str] | None = None, namespace: Any = None
    ) -> tuple[Any, list[str]]:
        del args
        out = namespace if namespace is not None else argparse.Namespace()
        out.handler = self._stub_handler
        return out, []


def _renamed_stub_handler(old: str, hint: str) -> Callable[[argparse.Namespace], int]:
    def run(args: argparse.Namespace) -> int:
        del args
        print(f"pepper: '{old}' was renamed in 0.2.0 — {hint}", file=sys.stderr)
        return 2

    return run


def _add_renamed_stub(
    sub: Any,  # the object ``ArgumentParser.add_subparsers`` returns
    old: str,
    hint: str,
) -> argparse.ArgumentParser:
    """Register ``old`` as a retired noun (§7): it names its replacement and exits 2.

    The name must stay registered so the implicit-chat fallback never sends
    ``pepper <old> …`` to Pepper as a message. The stub runs nothing (no
    credentials, no network) and swallows whatever follows, options included, so
    the exit is the same whatever the old command line was. It is left out of the
    subcommand help listing (no ``help=``).
    """
    stub = _RenamedStubParser(f"pepper {old}", _renamed_stub_handler(old, hint))
    sub.choices[old] = stub
    return stub


def _match_by_name[T](
    value: str, items: Sequence[T], *, name_of: Callable[[T], str]
) -> tuple[T | None, list[T]]:
    """Case-insensitive name resolution shared by group/topic lookups.

    An exact (case-insensitive) name match wins outright even if it is also
    a prefix of other names. Failing that, a *unique* case-insensitive
    prefix match wins. Returns ``(None, candidates)`` on no match (empty
    ``candidates``) or an ambiguous one (``len(candidates) > 1``) so the
    caller can print a "which one?" error without a second pass over
    ``items``.
    """
    lowered = value.lower()
    exact = [it for it in items if name_of(it).lower() == lowered]
    if len(exact) == 1:
        return exact[0], exact
    if len(exact) > 1:
        return None, exact
    prefix = [it for it in items if name_of(it).lower().startswith(lowered)]
    if len(prefix) == 1:
        return prefix[0], prefix
    return None, prefix


class _GroupsDisabledError(Exception):
    """Raised when the groups capability signal says the surface is off.

    Kept distinct from "not found" / "ambiguous" (which return ``None``
    from the resolvers below and exit 2, a bad-input code) because "not
    enabled for your account" is an availability fact, not something the
    user typed wrong — every ``groups`` command handler catches this
    alongside :class:`api_client.ApiError` and exits 1, the same code
    ``_report_api_error`` uses for a 401.
    """


def _group_list_or_error(
    api: api_client.ApiClient, *, archived: bool = False
) -> api_client.GroupList:
    """Fetch the groups list, checking the capability signal first.

    ``enabled=False`` means this deployment has no groups service
    configured — there is no per-user flag, so this is the one place a
    client can tell (``GroupList``'s docstring calls it out as exactly
    that: the capability signal for the surface). Every ``groups``
    subcommand that needs a name→id lookup routes through here so the
    "not enabled" message is worded the same way everywhere. Raises
    :class:`_GroupsDisabledError` rather than returning ``None`` — see its
    docstring for why that exit code has to be distinct.
    """
    gl = api.list_groups(archived=archived)
    if not gl.enabled:
        raise _GroupsDisabledError
    return gl


def _resolve_group(
    api: api_client.ApiClient,
    value: str,
    *,
    rooms: api_client.GroupList | None = None,
    args: argparse.Namespace | None = None,
) -> str | None:
    """Resolve ``<group>`` to its id.

    A UUID passes straight through untouched — same contract as
    ``_resolve_task_id``: the server 404s a wrong one, which is cheaper
    than a client-side existence check nobody asked for. Otherwise matches
    by name against the caller's unarchived rooms first, falling back to
    the archived ones so an archived room's name still resolves without
    ``--archived`` on the enclosing command (only ``groups list``/``topics``
    have a reason to distinguish the two folds). ``rooms`` is the
    unarchived list when the caller has already fetched it.
    """
    if _valid_uuid(value):
        return value
    gl = rooms if rooms is not None else _group_list_or_error(api)
    match, candidates = _match_by_name(value, gl.groups, name_of=lambda g: g.display_name)
    if match is None and not candidates:
        archived = api.list_groups(archived=True)
        match, candidates = _match_by_name(value, archived.groups, name_of=lambda g: g.display_name)
    if match is not None:
        return match.group_id
    if candidates:
        listing = ", ".join(f"{g.display_name!r} ({g.group_id})" for g in candidates)
        _emit_error(
            args, "ambiguous", f"{value!r} matches more than one room: {listing}", soft_wrap=True
        )
    else:
        _emit_error(args, "not_found", f"no room named {value!r} — run 'pepper rooms list'")
    return None


def _default_topic_id(
    api: api_client.ApiClient, group_id: str, *, args: argparse.Namespace | None = None
) -> str | None:
    """The room's default topic, mirroring the web door's own rule
    (``pepper.features.groups.room``: open a room to its most-recently-active
    non-archived topic, or ``topics[0]`` if every topic is archived).

    ``list_group_topics`` already answers most-recently-active first
    (``pepper.features.groups.contract.topics_payload``), so "first
    non-archived" here is exactly that rule applied client-side — there is
    no need to read the wire's ``is_default`` instead: that marks the room's
    *service-side* default topic (where an unprompted post lands), a different
    question from which topic a person's view opens on.
    """
    topics = api.list_group_topics(group_id)
    if not topics:
        _emit_error(args, "not_found", "this room has no topics")
        return None
    default = next((t for t in topics if t.archived_at is None), topics[0])
    return default.topic_id


def _resolve_topic(
    api: api_client.ApiClient,
    group_id: str,
    value: str | None,
    *,
    args: argparse.Namespace | None = None,
) -> str | None:
    """Resolve ``<topic>`` to its id, or the room's default when omitted.

    Same name-or-UUID contract as :func:`_resolve_group`, scoped to one
    room's topics (:meth:`api_client.ApiClient.list_group_topics` — archived
    included, so a topic name still resolves without ``--archived`` on the
    caller's own listing).
    """
    if value is None:
        return _default_topic_id(api, group_id, args=args)
    if _valid_uuid(value):
        return value
    topics = api.list_group_topics(group_id)
    match, candidates = _match_by_name(value, topics, name_of=lambda t: t.name)
    if match is not None:
        return match.topic_id
    if candidates:
        listing = ", ".join(f"{t.name!r} ({t.topic_id})" for t in candidates)
        _emit_error(
            args, "ambiguous", f"{value!r} matches more than one topic: {listing}", soft_wrap=True
        )
    else:
        choices = ", ".join(t.name for t in topics) or "(no topics)"
        _emit_error(
            args, "not_found", f"no topic named {value!r} in this room — choices: {choices}"
        )
    return None


class _BadInputError(Exception):
    """A name that didn't resolve (already reported); the command exits 2."""


class _UnavailableError(Exception):
    """The server said it couldn't ask (already reported); the command exits 1."""


def _need_group(
    api: api_client.ApiClient, value: str, *, args: argparse.Namespace | None = None
) -> str:
    group_id = _resolve_group(api, value, args=args)
    if group_id is None:
        raise _BadInputError
    return group_id


def _opt_group(
    api: api_client.ApiClient, value: str | None, *, args: argparse.Namespace | None = None
) -> str | None:
    return _need_group(api, value, args=args) if value else None


def _need_topic(
    api: api_client.ApiClient,
    group_id: str,
    value: str | None,
    *,
    args: argparse.Namespace | None = None,
) -> str:
    topic_id = _resolve_topic(api, group_id, value, args=args)
    if topic_id is None:
        raise _BadInputError
    return topic_id


def _report_room_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """One line for the statuses room commands meet: 404 is the server's uniform
    "no such room/topic/message/todo, or you are not a member"; 403 is not allowed."""
    if exc.status == 404:
        _emit_error(
            args, "not_found", "not found, or you are not a member of that room", status=404
        )
        return 2
    if exc.status == 403:
        _emit_error(
            args,
            "forbidden",
            f"not allowed: {exc.detail or 'the room does not permit this'}",
            status=403,
        )
        return 1
    return _report_api_error(exc, args)


def _with_api(
    run: Callable[[api_client.ApiClient], int],
    report: Callable[[api_client.ApiError, argparse.Namespace | None], int] = _report_room_error,
    args: argparse.Namespace | None = None,
) -> int:
    """Load credentials, open a client and map the errors every room command shares.

    With ``args`` (a leaf that takes ``--json``) every failure goes through
    :func:`_emit_error`, so JSON mode gets the J8 line; ``report`` is called as
    ``report(exc, args)``.
    """
    creds = _load_or_error(args)
    if creds is None:
        return 1
    try:
        with api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api:
            return run(api)
    except _BadInputError:
        return 2
    except _UnavailableError:
        return 1
    except _GroupsDisabledError:
        _emit_error(args, "forbidden", "Rooms are not enabled for your account.")
        return 1
    except api_client.ApiError as exc:
        return report(exc, args)
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {creds.server_url}: {exc}")
        return 1


def _with_room_api(args: argparse.Namespace, run: Callable[[api_client.ApiClient], int]) -> int:
    """:func:`_with_api` for the ``rooms``/``topics``/``messages``/``attachments`` leaves:
    every failure goes through :func:`_emit_error`, so ``--json`` gets the J8 line."""
    creds = _load_or_error(args)
    if creds is None:
        return 1
    try:
        with api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api:
            return run(api)
    except _BadInputError:
        return 2
    except _UnavailableError:
        return 1
    except _GroupsDisabledError:
        _emit_error(args, "forbidden", "Rooms are not enabled for your account.")
        return 1
    except api_client.ApiError as exc:
        return _report_room_error(exc, args)
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {creds.server_url}: {exc}")
        return 1


def _confirm(prompt: str, *, yes: bool, args: argparse.Namespace | None = None) -> int | None:
    """Gate a destructive command: ``None`` to go ahead, else the exit code to return.

    ``--yes`` skips it; a terminal gets a y/N question; anything else refuses,
    since a script must say ``--yes`` out loud. Under JSON mode a prompt never
    happens (J2), so it refuses too."""
    if yes:
        return None
    if (args is not None and _json_mode(args)) or not _stdin_is_tty():
        _emit_error(
            args,
            "usage",
            "this changes the room for everyone; pass --yes to run it without a terminal",
            soft_wrap=True,
        )
        return 2
    if _prompt(f"{prompt} [y/N] ").lower() not in ("y", "yes"):
        render.info("Aborted.")
        return 0
    return None


#: Help for a leaf whose positional is the room it acts on (``rooms show ROOM``).
_START_CHOICES = ("head", "beginning")


def _add_start_arg(parser: argparse.ArgumentParser) -> None:
    """``--start head|beginning``: where a first run (no cursor file position, no ``--since``)
    begins. The default, ``head``, is the live edge."""
    parser.add_argument(
        "--start",
        choices=_START_CHOICES,
        default=None,
        metavar="{head,beginning}",
        help="Where a first run begins, when there is no --since and no position in the "
        "cursor file. head (default): the live edge, skipping what is already there. "
        "beginning: replay the feed from its start. A saved position or --since always "
        "wins; --start beginning with --since is an error (exit 2). A server older than "
        "'head' replays from the beginning either way.",
    )


_ROOM_ARG_HELP = "Room: its UUID, or a case-insensitive unique name prefix."


def _mutation_result(result: object, object_id: str) -> object:
    """J5: the object the server returned, else ``{"ok": true, "id": ...}`` for a 204 route.

    A reaction route answers the list of reactions, which rides under ``reactions``.
    """
    if isinstance(result, dict) and result:
        return result
    if isinstance(result, list):
        return {"reactions": result}
    return {"ok": True, "id": object_id}


def _room_act(
    args: argparse.Namespace,
    call: Callable[[api_client.ApiClient, str], tuple[object, str]],
    done: str,
    *,
    confirm: str | None = None,
) -> int:
    """Confirm if the act is destructive, resolve ``args.room``, run ``call``, say ``done``.

    ``call`` returns the server's answer and the id of the object it acted on. Human
    mode prints ``done`` on stderr; JSON mode prints the J5 mutation object.
    """
    if confirm is not None and (code := _confirm(confirm, yes=args.yes, args=args)) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        result, object_id = call(api, _need_group(api, args.room, args=args))
        _emit(_mutation_result(result, object_id), args, lambda: render.info(done))
        return 0

    return _with_room_api(args, run)


def cmd_rooms_list(args: argparse.Namespace) -> int:
    """``pepper rooms list [--archived] [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        result = _group_list_or_error(api, archived=args.archived)
        _emit_list(
            result.groups,
            args,
            lambda: render.render_group_list(result),
            enabled=result.enabled,
            degraded=result.degraded,
            total=result.total,
            archived_total=result.archived_total,
            features=list(result.features),
        )
        return 0

    return _with_room_api(args, run)


def cmd_rooms_show(args: argparse.Namespace) -> int:
    """``pepper rooms show ROOM [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        detail = api.get_group(_need_group(api, args.room, args=args))
        _emit(detail, args, lambda: render.render_group_detail(detail))
        return 0

    return _with_room_api(args, run)


def cmd_rooms_create(args: argparse.Namespace) -> int:
    """``pepper rooms create --name N [PERSON...] [--json]``; prints the room's id.

    A name is required. The check is local, so an unnamed create never reaches the service
    (which answers 422 for it). People are optional: none makes a room with just the caller
    and Pepper (``people: []``), and a blank one (an unset shell variable) is refused locally.

    The create is never retried, because the service makes a new room on every call. When
    the request went out but no answer came back (a timeout, a dropped connection, a 5xx),
    the room may exist, so the error says to check ``rooms list`` before running it again.
    A connection that never opened sent nothing and keeps the usual "Couldn't reach" line.
    """
    if not (args.name or "").strip():
        _emit_error(args, "usage", _ROOM_CREATE_NAME_REQUIRED)
        return 2
    if any(not p.strip() for p in args.people):
        _emit_error(args, "usage", _ROOM_CREATE_BLANK_PERSON)
        return 2

    def run(api: api_client.ApiClient) -> int:
        people = [_handle_of(api, p, args=args) for p in args.people]
        try:
            made = api.create_group(people=people, name=args.name)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError):
            raise  # nothing reached the service: the shared "Couldn't reach" line is right
        except httpx.RequestError as exc:
            unconfirmed = _ROOM_CREATE_UNCONFIRMED.format(name=args.name)
            _emit_error(args, "network", f"No answer from the server ({exc}): {unconfirmed}")
            return 1
        except api_client.ApiError as exc:
            # A 2xx here is an unreadable success body: the room was made, the reply was not.
            if exc.status < 500 and not 200 <= exc.status < 300:
                raise
            unconfirmed = _ROOM_CREATE_UNCONFIRMED.format(name=args.name)
            _emit_error(
                args,
                "server",
                f"Server returned {exc.status}: {unconfirmed}",
                status=exc.status,
            )
            return 1
        room_id = made.get("group_id") if isinstance(made, dict) else None
        if not isinstance(room_id, str) or not sanitize_line(room_id).strip():
            unconfirmed = _ROOM_CREATE_UNCONFIRMED.format(name=args.name)
            _emit_error(args, "server", f"The server's reply had no room id: {unconfirmed}")
            return 1

        def human() -> None:
            if not made.get("created", True):
                render.info("That conversation already existed.")
            print(sanitize_line(str(made["group_id"])))

        _emit(made, args, human)
        return 0

    return _with_room_api(args, run)


def cmd_rooms_edit(args: argparse.Namespace) -> int:
    """``pepper rooms edit ROOM --name NAME``."""
    return _room_act(
        args,
        lambda api, g: (api.rename_group(g, name=args.name), g),
        f"Renamed to {args.name!r}.",
    )


def cmd_rooms_archive(args: argparse.Namespace) -> int:
    """``pepper rooms archive ROOM``: hides the room from your list only (not destructive)."""
    return _room_act(
        args, lambda api, g: (api.set_group_archived(g, archived=True), g), "Archived."
    )


def cmd_rooms_unarchive(args: argparse.Namespace) -> int:
    """``pepper rooms unarchive ROOM``."""
    return _room_act(
        args, lambda api, g: (api.set_group_archived(g, archived=False), g), "Unarchived."
    )


def cmd_rooms_leave(args: argparse.Namespace) -> int:
    """``pepper rooms leave ROOM [--yes]`` (open rooms only)."""
    return _room_act(
        args,
        lambda api, g: (api.leave_group(g), g),
        "Left the room.",
        confirm=f"Leave {args.room!r}? You'll need an invite to come back.",
    )


def cmd_rooms_mute(args: argparse.Namespace) -> int:
    """``pepper rooms mute ROOM``."""
    return _room_act(args, lambda api, g: (api.set_group_muted(g, muted=True), g), "Muted.")


def cmd_rooms_unmute(args: argparse.Namespace) -> int:
    """``pepper rooms unmute ROOM``."""
    return _room_act(args, lambda api, g: (api.set_group_muted(g, muted=False), g), "Unmuted.")


def cmd_rooms_activity(args: argparse.Namespace) -> int:
    """``pepper rooms activity [--room R] [--since TIME] [--json]``.

    The feed needs its candidate topics named, so this names the 50 most
    recently active unarchived topics of the room (or of all your rooms).
    """
    from datetime import UTC, datetime, timedelta

    since = args.since or (datetime.now(UTC) - timedelta(hours=24)).isoformat()

    def run(api: api_client.ApiClient) -> int:
        if args.room:
            room_ids = [_need_group(api, args.room, args=args)]
        else:
            room_ids = [r.group_id for r in _group_list_or_error(api).groups]
        topics = sorted(
            (t for gid in room_ids for t in api.list_group_topics(gid) if t.archived_at is None),
            key=lambda t: t.last_activity_at,
            reverse=True,
        )
        rows = api.group_activity(since=since, topic_ids=[t.topic_id for t in topics[:50]])

        def human() -> None:
            for r in rows:
                line = f"{r['group_label']} / {r['topic_label']}  {r['author']}: {r['excerpt']}"
                render.info(sanitize_line(line))

        _emit_list(rows, args, human)
        return 0

    return _with_room_api(args, run)


def cmd_topics_list(args: argparse.Namespace) -> int:
    """``pepper topics list --room R [--archived] [--json]``.

    ``list_group_topics`` always answers every topic, archived included
    (the contract's own fold: "hiding them is the client's fold over one
    full answer"). Default view here is the folded one; ``--archived``
    unfolds it.
    """

    def run(api: api_client.ApiClient) -> int:
        topics = api.list_group_topics(_need_group(api, args.room, args=args))
        if not args.archived:
            # The room's default topic stays even when archived, so ``--json``
            # always lets a caller identify it (``is_default``); the archived tag
            # still shows in the text view.
            topics = [t for t in topics if t.archived_at is None or t.is_default]
        _emit_list(topics, args, lambda: render.render_group_topics(topics))
        return 0

    return _with_room_api(args, run)


def cmd_topics_create(args: argparse.Namespace) -> int:
    """``pepper topics create --room R NAME...``; prints the new topic's id."""

    def run(api: api_client.ApiClient) -> int:
        topic = api.create_group_topic(
            _need_group(api, args.room, args=args), name=" ".join(args.name)
        )
        _emit(
            topic, args, lambda: print(sanitize_line(str(topic.get("topic_id") or topic.get("id"))))
        )
        return 0

    return _with_room_api(args, run)


def cmd_topics_edit(args: argparse.Namespace) -> int:
    """``pepper topics edit --room R TOPIC --name NAME``."""

    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        topic_id = _need_topic(api, g, args.topic, args=args)
        return api.rename_group_topic(g, topic_id, name=args.name), topic_id

    return _room_act(args, call, f"Renamed to {args.name!r}.")


def _topic_archive(args: argparse.Namespace, *, archived: bool) -> int:
    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        topic_id = _need_topic(api, g, args.topic, args=args)
        return api.set_group_topic_archived(g, topic_id, archived=archived), topic_id

    return _room_act(args, call, "Archived." if archived else "Unarchived.")


def cmd_topics_archive(args: argparse.Namespace) -> int:
    """``pepper topics archive --room R TOPIC``."""
    return _topic_archive(args, archived=True)


def cmd_topics_unarchive(args: argparse.Namespace) -> int:
    """``pepper topics unarchive --room R TOPIC``."""
    return _topic_archive(args, archived=False)


def cmd_topics_search(args: argparse.Namespace) -> int:
    """``pepper topics search [--room R] QUERY...``: topics by name across your rooms.

    The server route has no room filter and its rows name the room by display name
    only, so ``--room`` filters client-side on that name (two rooms sharing a name
    both match).
    """

    def run(api: api_client.ApiClient) -> int:
        rows = api.search_group_topics(" ".join(args.query))
        if args.room:
            room_id = _need_group(api, args.room, args=args)
            names = {
                g.display_name
                for g in _group_list_or_error(api).groups
                if _same_id(g.group_id, room_id)
            }
            rows = [r for r in rows if r.get("group_name") in names]

        def human() -> None:
            for r in rows:
                print(sanitize_line(f"{r['group_name']} / {r['name']}  {r['topic_id']}"))

        _emit_list(rows, args, human)
        return 0

    return _with_room_api(args, run)


def cmd_messages_list(args: argparse.Namespace) -> int:
    """``pepper messages list --room R [--topic T] [--limit N] [--before C | --since S]
    [--mark] [--json]``."""
    if args.before is not None and args.since is not None:
        _emit_error(args, "usage", "--before and --since cannot be used together")
        return 2

    def run(api: api_client.ApiClient) -> int:
        if args.topic is None and api.is_agent_token:
            # The default topic is the room's most recently active one, which can change
            # between two calls: an agent's post is permanent, so it must name the topic.
            _emit_error(
                args,
                "usage",
                "An agent token must name the topic: pass --topic TOPIC "
                "('topics list --room ROOM' shows them).",
            )
            return 2
        group_id = _need_group(api, args.room, args=args)
        topic_id = _need_topic(api, group_id, args.topic, args=args)
        page = api.list_group_messages(
            group_id, topic_id, since=args.since, before=args.before, limit=args.limit
        )
        # A note's comments topic gets a header line. Best effort and human output only: the
        # lookup failing (an HTTP error or a transport one) must not stop the messages printing.
        note_id = None
        if not _json_mode(args):
            try:
                note_id = next(
                    (
                        t.subject_artifact_id
                        for t in api.list_group_topics(group_id)
                        if t.topic_id == topic_id
                    ),
                    None,
                )
            except (api_client.ApiError, httpx.RequestError):
                note_id = None
        # Mark before printing: a failed mark exits non-zero with nothing on stdout.
        if args.mark and page.messages:
            newest = max(m.created_at for m in page.messages)
            api.set_group_read_mark(group_id, topic_id, read_through=newest)
        _emit_list(
            page.messages,
            args,
            lambda: render.render_group_messages(page, note_id),
            next_before=page.next_before,
        )
        return 0

    return _with_room_api(args, run)


def _read_attachment(
    path: str, args: argparse.Namespace | None = None
) -> tuple[bytes, str, str] | None:
    """Read a local file for ``messages post --attach``.

    Returns ``(content, filename, content_type)``, or ``None`` after
    printing the error (missing file, permissions) so the caller can bail
    with exit code 2 before any network call — same shape as the other
    local-validation-before-any-call checks in this module.
    """
    from pathlib import Path

    p = Path(path)
    try:
        content = p.read_bytes()
    except OSError as exc:
        _emit_error(args, "usage", f"couldn't read attachment {path!r}: {exc}")
        return None
    content_type, _ = mimetypes.guess_type(p.name)
    return content, p.name, content_type or "application/octet-stream"


def _default_idempotency_key(
    reply_to: str | None,
    scope_id: str,
    text: str,
    mentions: Sequence[str] | None,
    **extra: object,
) -> str:
    """The ``Idempotency-Key`` a post sends when ``--idempotency-key`` is not given.

    A reply (``reply_to`` set) derives it, ``cli:<reply_to>:<sha256 hex[:32]>``, over a canonical
    encoding of the topic (or note) id, the body and the sorted mentions, so a retried command
    posts once and a different reply to the same parent posts as a new message (the same rule
    as ``claude_channel._reply_key``). ``extra`` joins the digest only when it is set (the
    requester a post is on behalf of, the content digests of its attachments), because the
    server would otherwise replay the first post for a retry that sends something else. Without
    ``reply_to`` there is no parent to anchor the key to, so it stays a fresh random one:
    two identical top-level posts are two posts.
    """
    if reply_to is None:
        return str(uuid.uuid4())
    payload: dict[str, object] = {
        "topic_id": scope_id,
        "body": text,
        "mentions": sorted(mentions or []),
    }
    payload.update({key: value for key, value in extra.items() if value})
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return f"cli:{reply_to}:{hashlib.sha256(encoded).hexdigest()[:32]}"


def cmd_messages_post(args: argparse.Namespace) -> int:
    """``pepper messages post --room R --topic T [MESSAGE | -] [--attach PATH ...]
    [--reply-to MESSAGE_ID] [--mention PERSON_ID ...] [--on-behalf-of PERSON_ID]
    [--idempotency-key KEY] [--json]``.

    ``--json`` prints the created message as one JSON object instead of
    ``Posted.`` and the bare id: the same fields ``messages list --json`` gives
    a message, plus ``topic_id``, so an agent gets the id and ``created_at``
    of its own post without a second read.

    Attachments upload first (``upload_group_attachment``), in the order
    given, and their ids ride the message create — so a message never posts
    without the attachments it referenced. A fresh idempotency key is
    minted per invocation (not per retry): a retried command is a new
    process, so this alone doesn't prevent a double-post from re-running
    the command by hand, but it does mean the server's own retry/transport
    layer can't double it — see ``post_group_message``'s ``Idempotency-Key``.
    ``--idempotency-key`` replaces the fresh key with the caller's own, for a
    script that must not double-post when it re-runs the same command after
    a crash (the agent-member watcher keys it on the message it answers).
    A reply (``--reply-to``) without the flag derives its key from the topic,
    body and mentions instead (:func:`_default_idempotency_key`), so re-running
    it posts once; a post that is not a reply keeps the fresh random key.

    ``--reply-to`` and ``--mention`` pass straight through as the post's
    ``parent_message_id`` and ``mentions`` (bare person ids, from
    ``members list``). Neither is validated here: the service owns both
    checks, and a bad id is its 4xx, reported like any other.
    ``--on-behalf-of`` likewise passes through as ``on_behalf_of_person_id``;
    the server accepts it only from an agent token.

    Exit codes: 0 ok · 1 auth/API/transport · 2 bad input (empty message,
    ambiguous/unknown room or topic, unreadable attachment).
    """
    # A flag given with an empty value is a caller bug (typically an unset
    # shell variable), not a request for the default. For --idempotency-key
    # the default is a fresh key, which would silently drop the caller's
    # retry safety — so refuse rather than fall through. Checked before the
    # body, so a bad flag never blocks on reading a '-' stdin body.
    for flag, value in (
        ("--idempotency-key", args.idempotency_key),
        ("--reply-to", args.reply_to),
        ("--on-behalf-of", args.on_behalf_of),
        *(("--mention", m) for m in args.mention or []),
    ):
        if value is not None and not value.strip():
            _emit_error(args, "usage", f"{flag} cannot be empty")
            return 2
    # The service accepts a requester only on a reply whose parent the
    # requester wrote, so a bare --on-behalf-of is a
    # post it must reject — refuse it here, before any upload.
    if args.on_behalf_of is not None and args.reply_to is None:
        _emit_error(args, "usage", "--on-behalf-of needs --reply-to (the requester's message)")
        return 2

    message_parts = args.message or []
    text = sys.stdin.read().strip() if message_parts == ["-"] else " ".join(message_parts).strip()
    if not text:
        _emit_error(
            args,
            "usage",
            "message body cannot be empty (pass text, or '-' to read it from stdin)",
        )
        return 2

    # Read every --attach path up front, before any upload starts. Reading
    # them one at a time interleaved with uploads would let an unreadable
    # *later* path abort the command after earlier attachments had already
    # landed in the groups service with nothing ever referencing them —
    # orphaned uploads the command's own failure gave no sign of.
    attachments: list[tuple[bytes, str, str]] = []
    for path in args.attach or []:
        read = _read_attachment(path, args)
        if read is None:
            return 2
        attachments.append(read)

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        topic_id = _need_topic(api, group_id, args.topic, args=args)
        attachment_ids: list[str] = []
        for content, filename, content_type in attachments:
            uploaded = api.upload_group_attachment(
                group_id, filename=filename, content=content, content_type=content_type
            )
            attachment_ids.append(uploaded["id"])
        created = api.post_group_message(
            group_id,
            topic_id,
            message=text,
            attachment_ids=attachment_ids or None,
            mentions=args.mention or None,
            parent_message_id=args.reply_to,
            idempotency_key=args.idempotency_key
            or _default_idempotency_key(
                args.reply_to,
                topic_id,
                text,
                args.mention,
                on_behalf_of=args.on_behalf_of,
                attachments=[hashlib.sha256(content).hexdigest() for content, _, _ in attachments],
            ),
            on_behalf_of_person_id=args.on_behalf_of,
        )

        def human() -> None:
            render.info("Posted.")
            print(sanitize_line(str(created["id"])))

        if _json_mode(args):
            import dataclasses

            message = api_client.group_message_from_dict(created)
            _print_json({**dataclasses.asdict(message), "topic_id": topic_id})
        else:
            human()
        return 0

    return _with_room_api(args, run)


def _read_card_atom(args: argparse.Namespace) -> bytes | None:
    """The Atom bytes for ``messages card``: FILE, or stdin for ``-`` / no FILE on a pipe.

    ``None`` after printing the error (unreadable file, nothing to read, empty input) so
    the caller exits 2 before any network call."""
    from pathlib import Path

    source = args.file
    if source is None and _stdin_is_tty():
        _emit_error(
            args,
            "usage",
            "no Card Atom given (pass a FILE, or '-' / pipe it in to read stdin)",
        )
        return None
    if source in (None, "-"):
        buffer = getattr(sys.stdin, "buffer", None)
        try:
            data = buffer.read() if buffer is not None else sys.stdin.read().encode()
        except (OSError, UnicodeError) as exc:
            _emit_error(args, "usage", f"couldn't read standard input: {exc}")
            return None
    else:
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            _emit_error(args, "usage", f"couldn't read {source!r}: {exc}")
            return None
    if not data.strip():
        _emit_error(args, "usage", "the Card Atom document is empty")
        return None
    return data


def _report_cards_error(exc: api_client.ApiError, args: argparse.Namespace) -> int:
    """The statuses ``messages card`` can meet, said in terms of cards; the rest are the
    usual room errors."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "this room can't take cards (not a member, wrong topic, or direct cards "
            "aren't on for this room)",
            status=404,
        )
        return 2
    if exc.status == 415:
        _emit_error(
            args,
            "validation",
            "the server doesn't accept that content type; send an Atom XML document",
            status=415,
        )
        return 1
    if exc.status == 413:
        _emit_error(
            args,
            "validation",
            "the document is over the server's 1 MiB limit; send the cards in smaller parts",
            status=413,
        )
        return 1
    if exc.status == 422:
        detail = exc.detail or "the document could not be read"
        _emit_error(args, "validation", f"couldn't read the Card Atom: {detail}", status=422)
        return 1
    if exc.status == 503:
        _emit_error(
            args,
            "server",
            "rooms are unavailable right now. Cards sent before the failure stand; "
            "send the same document again and they report as unchanged",
            status=503,
        )
        return 1
    return _report_room_error(exc, args)


def cmd_messages_card(args: argparse.Namespace) -> int:
    """``pepper messages card --room R --topic T [FILE | -] [--json]``.

    Posts Card Atom (an Atom ``<feed>`` of cards, or one bare ``<entry>``) straight into a
    topic. ``--topic`` is required, as for ``messages post``. Prints one line per card:
    the action (``posted``, ``edited``, ``unchanged``, ``deleted``, ``skipped``, or whatever
    newer action the server sends), the Atom id, and the reason when there is one.
    ``--json`` prints the server's answer as sent.

    Exit codes: 0 the request succeeded (even when some entries were ``skipped``; they are
    shown) · 1 auth/API/transport · 2 bad input (no document, unreadable file, ambiguous or
    unknown room or topic, or the server's 404).
    """
    atom = _read_card_atom(args)
    if atom is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        topic_id = _need_topic(api, group_id, args.topic, args=args)
        try:
            answer = api.post_group_cards(group_id, topic_id, atom=atom)
        except api_client.ApiError as exc:
            return _report_cards_error(exc, args)
        # Parsed before either output, so a malformed answer fails the same way with --json.
        parsed = api_client.direct_cards_response_from_dict(answer)
        if _json_mode(args):
            _print_json(answer)
            return 0
        for card in parsed.cards:
            line = f"{card.action}  {card.atom_id}"
            if card.reason:
                line += f"  ({card.reason})"
            print(sanitize_line(line))
        return 0

    return _with_room_api(args, run)


def cmd_messages_edit(args: argparse.Namespace) -> int:
    """``pepper messages edit --room R MESSAGE [TEXT... | -]`` (your own messages only).

    The text is required for now: there is no single-message read to open in
    ``$EDITOR`` (design §3.3), so a bare ``messages edit`` is a usage error.
    """
    parts = args.text or []
    body = sys.stdin.read().strip() if parts == ["-"] else " ".join(parts).strip()
    if not body:
        _emit_error(
            args,
            "usage",
            "the new message text cannot be empty (pass text, or '-' to read it from stdin)",
        )
        return 2
    return _room_act(
        args,
        lambda api, g: (api.edit_group_message(g, args.message, body=body), args.message),
        "Edited.",
    )


def cmd_messages_delete(args: argparse.Namespace) -> int:
    """``pepper messages delete --room R MESSAGE [--yes]``."""
    return _room_act(
        args,
        lambda api, g: (api.delete_group_message(g, args.message), args.message),
        "Deleted.",
        confirm=f"Delete message {args.message} for everyone in the room?",
    )


def cmd_messages_react(args: argparse.Namespace) -> int:
    """``pepper messages react --room R MESSAGE EMOJI``."""
    return _room_act(
        args,
        lambda api, g: (
            api.react_to_group_message(g, args.message, emoji=args.emoji),
            args.message,
        ),
        "Reacted.",
    )


def cmd_messages_unreact(args: argparse.Namespace) -> int:
    """``pepper messages unreact --room R MESSAGE EMOJI``."""
    return _room_act(
        args,
        lambda api, g: (
            api.clear_group_reaction(g, args.message, emoji=args.emoji),
            args.message,
        ),
        "Done.",
    )


def _need_person(
    api: api_client.ApiClient, group_id: str, value: str, *, args: argparse.Namespace
) -> str:
    """A member's person id from a name (roster match) or the id itself."""
    if _valid_uuid(value):
        return value
    roster = api.group_roster(group_id)
    match, found = _match_by_name(value, roster, name_of=lambda m: m.display_name)
    if match is not None:
        return match.person_id
    names = ", ".join(f"{m.display_name!r} ({m.person_id})" for m in found)
    _emit_error(
        args,
        "ambiguous" if found else "not_found",
        f"{value!r} matches {names or 'no member'} — run 'pepper members list'",
        soft_wrap=True,
    )
    raise _BadInputError


def cmd_members_list(args: argparse.Namespace) -> int:
    """``pepper members list --room R [--json]``: the ``@``-mention roster, Pepper first."""

    def run(api: api_client.ApiClient) -> int:
        roster = api.group_roster(_need_group(api, args.room, args=args))
        _emit_list(roster, args, lambda: render.render_group_roster(roster))
        return 0

    return _with_room_api(args, run)


def cmd_members_invite(args: argparse.Namespace) -> int:
    """``pepper members invite --room R HANDLE`` (open rooms only)."""

    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        result = api.invite_to_group(g, handle=args.handle)
        if "agent_pick" in result:  # the server did not add the agent
            _emit_error(
                args, "server", "The server didn't add this agent. Ask its sponsor to add it."
            )
            raise _UnavailableError
        return result, g

    return _room_act(args, call, "Invited.")


def cmd_members_remove(args: argparse.Namespace) -> int:
    """``pepper members remove --room R PERSON [--yes]``."""

    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        person_id = _need_person(api, g, args.person, args=args)
        return api.remove_group_member(g, person_id), person_id

    return _room_act(args, call, "Removed.", confirm=f"Remove {args.person!r} from {args.room!r}?")


def cmd_members_edit(args: argparse.Namespace) -> int:
    """``pepper members edit --room R PERSON --role owner|member [--yes]``."""

    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        person_id = _need_person(api, g, args.person, args=args)
        return api.set_group_member_role(g, person_id, role=args.role), person_id

    return _room_act(
        args,
        call,
        f"Now {args.role}.",
        confirm=f"Make {args.person!r} {args.role} of {args.room!r}?",
    )


def _cal_name(calendar: dict[str, Any]) -> str:
    return calendar.get("summary") or calendar.get("name") or calendar["calendar_id"]


def _render_sharing(info: dict[str, Any]) -> None:
    """One line per calendar: its name and the level the room sees it at."""
    chosen = (info.get("calendar") or {}).get("calendars") or {}
    defaults = info.get("default_levels") or {}
    for c in info.get("available_calendars") or []:
        level = (
            chosen.get(c["calendar_id"]) or f"{defaults.get(c['calendar_id'], 'none')} (default)"
        )
        print(sanitize_line(f"{_cal_name(c)}  {level}"))


def cmd_sharing_show(args: argparse.Namespace) -> int:
    """``pepper sharing show --room R [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        info = api.get_group_sharing(_need_group(api, args.room, args=args))
        _emit(info, args, lambda: _render_sharing(info))
        return 0

    return _with_room_api(args, run)


def cmd_sharing_edit(args: argparse.Namespace) -> int:
    """``pepper sharing edit --room R --set CALENDAR=LEVEL ... [--json]``.

    Changes the named calendars and re-sends the rest as they are, because the
    server replaces the whole record. ``LEVEL`` ``default`` drops the explicit choice.
    Each ``--set`` must name a calendar before its ``=``: an empty name would be a
    prefix of every calendar, so ``--set busy`` with one calendar would change it.
    """
    for item in args.set:
        name, sep, level = item.rpartition("=")
        if not sep or not name.strip() or not level:
            _emit_error(args, "usage", f"--set takes CALENDAR=LEVEL, got {item!r}")
            return 2

    def run(api: api_client.ApiClient) -> int:
        gid = _need_group(api, args.room, args=args)
        info = api.get_group_sharing(gid)
        cals = info.get("available_calendars") or []
        levels = info.get("available_levels") or []
        chosen = dict((info.get("calendar") or {}).get("calendars") or {})
        for item in args.set:
            name, _, level = item.rpartition("=")
            exact = [c for c in cals if c["calendar_id"] == name]
            match = exact[0] if exact else _match_by_name(name, cals, name_of=_cal_name)[0]
            if match is not None and level == "default":
                chosen.pop(match["calendar_id"], None)
                continue
            if match is None or level not in levels:
                _emit_error(
                    args,
                    "usage",
                    f"can't set {item!r}: levels are default, {', '.join(levels)}; "
                    f"calendars are {', '.join(_cal_name(c) for c in cals)}",
                    soft_wrap=True,
                )
                raise _BadInputError
            chosen[match["calendar_id"]] = level
        info = api.set_group_sharing(gid, calendars=chosen)
        _emit(info, args, lambda: _render_sharing(info))
        return 0

    return _with_room_api(args, run)


def cmd_apps_list(args: argparse.Namespace) -> int:
    """``pepper apps list --room R [--json]``: the launcher tiles, and what is installable."""

    def run(api: api_client.ApiClient) -> int:
        gid = _need_group(api, args.room, args=args)
        tiles, unavailable = api.group_app_launcher(gid)
        apps = api.get_group(gid).get("apps") or {}
        catalog = apps.get("catalog") or []
        catalog_unavailable = bool(apps.get("catalog_unavailable"))

        def human() -> None:
            for t in tiles:
                print(sanitize_line(f"{t.title}  {t.app_key}"))
            if unavailable:
                render.info("(installed apps unavailable right now)")
            elif not tiles:
                print("(no apps installed)")
            if catalog_unavailable:
                render.info("(installable apps unavailable right now)")
            elif catalog:
                keys = ", ".join(sanitize_line(a["app_key"]) for a in catalog)
                render.info("installable: " + keys)

        _emit_list(
            tiles,
            args,
            human,
            installed_unavailable=unavailable,
            catalog=catalog,
            catalog_unavailable=catalog_unavailable,
        )
        return 0

    return _with_room_api(args, run)


def _room_principal(api: api_client.ApiClient, args: argparse.Namespace) -> str | int | None:
    """``--room`` resolved strictly to a room id, ``None`` when not given, else the exit code."""
    if not args.room:
        return None
    return _resolve_room_strict(api, args, args.room)


def _print_pretty_json(obj: object) -> None:
    """Human view of an app's document or action result: indented JSON.

    ``json.dumps`` escapes control characters, so server text cannot reach the terminal raw.
    """
    print(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True))


def cmd_apps_show(args: argparse.Namespace) -> int:
    """``pepper apps show SLUG [--room R] [--json]``: the app's data document
    (``GET /apps/{slug}/data``), yours or the room's. ``--json`` answers ``{"rev", "data"}``."""

    def run(api: api_client.ApiClient) -> int:
        principal = _room_principal(api, args)
        if isinstance(principal, int):
            return principal
        doc = api.get_app_data(args.slug, principal=principal)

        def human() -> None:
            print(f"App {args.slug!r} data (rev {doc.get('rev')}):")
            _print_pretty_json(doc.get("data"))

        _emit(doc, args, human)
        return 0

    return _run_personal(args, run)


def _parse_params(args: argparse.Namespace) -> dict[str, str] | None:
    """``--param k=v`` pairs as a dict of strings, else a usage error (``None``).

    Values are always sent as strings: the CLI cannot know an action's parameter types, and
    guessing (``"007"`` to an integer) would corrupt ids and codes.
    """
    params: dict[str, str] = {}
    for raw in args.param or []:
        key, sep, value = raw.partition("=")
        if not sep or not key:
            _emit_error(args, "usage", f"--param expects KEY=VALUE, got {raw!r}")
            return None
        if key in params:
            _emit_error(args, "usage", f"--param {key!r} given twice")
            return None
        params[key] = value
    return params


def cmd_apps_run(args: argparse.Namespace) -> int:
    """``pepper apps run SLUG [ACTION] [--room R] [--param k=v]... [--json]``.

    With ACTION: ``POST /apps/{slug}/actions/{action}``, answering the server's
    ``{"result": ...}``. With ``--room`` the action writes to the room's data, which a human
    run says on stderr before sending.

    Without ACTION: the actions the server will name for the app. ``GET /apps`` lists only an
    app's ``owner_scoped_actions``, so the answer is partial and says so.
    """
    params = _parse_params(args)
    if params is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        if args.action is None:
            summary = next((a for a in api.list_apps() if a.get("slug") == args.slug), None)
            if summary is None:
                _emit_error(args, "not_found", f"no app {args.slug!r}")
                return 2
            names = [str(n) for n in summary.get("owner_scoped_actions") or []]

            def human() -> None:
                for name in names:
                    print(sanitize_line(name))
                if names:
                    render.info(
                        "(owner-scoped actions only: the server does not list the rest; "
                        "name an action to run it)"
                    )
                else:
                    render.info(
                        f"(the server names no actions for {args.slug!r}. It lists only "
                        "owner-scoped ones, and some apps, like Blog, have none the CLI "
                        "can run: don't guess a name)"
                    )

            _emit({"slug": args.slug, "owner_scoped_actions": names}, args, human)
            return 0
        principal = _room_principal(api, args)
        if isinstance(principal, int):
            return principal
        if principal is not None and not _json_mode(args):
            render.info(f"Running {args.action!r} writes to the room's {args.slug!r} data.")
        result = api.run_app_action(args.slug, args.action, params, principal=principal)

        def human() -> None:
            print(f"Ran {args.action!r} on {args.slug!r}.")
            _print_pretty_json(result.get("result", result))

        _emit(result, args, human)
        return 0

    return _run_personal(args, run)


def cmd_apps_install(args: argparse.Namespace) -> int:
    """``pepper apps install --room R APP_KEY``."""

    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        return api.install_group_app(g, app_key=args.app_key), args.app_key

    return _room_act(args, call, "Installed.")


def cmd_apps_uninstall(args: argparse.Namespace) -> int:
    """``pepper apps uninstall --room R APP [--yes]`` (``APP``: key, title or install id)."""

    def call(api: api_client.ApiClient, g: str) -> tuple[object, str]:
        apps = api.get_group(g).get("apps") or {}
        if apps.get("unavailable"):
            # Couldn't ask is not "not installed": a retry may find it.
            _emit_error(args, "server", "installed apps unavailable right now, try again")
            raise _UnavailableError
        installed = apps.get("installed") or []
        want = args.app.lower()
        hits = [a for a in installed if want in (a["install_id"], a["app_key"], a["title"].lower())]
        if len(hits) != 1:
            _emit_error(
                args,
                "ambiguous" if hits else "not_found",
                f"{args.app!r} isn't one installed app here — run 'pepper apps list'",
            )
            raise _BadInputError
        install_id = hits[0]["install_id"]
        return api.uninstall_group_app(g, install_id), install_id

    return _room_act(
        args, call, "Uninstalled.", confirm=f"Uninstall {args.app!r} from {args.room!r}?"
    )


def cmd_attachments_download(args: argparse.Namespace) -> int:
    """``pepper attachments download --room R ATTACHMENT --out PATH`` (``-`` for stdout).

    ``--json`` emits ``{"path", "bytes"}``; it cannot share stdout with the file bytes,
    so ``--out -`` is a usage error under it.
    """
    from pathlib import Path

    if args.out == "-" and _json_mode(args):
        _emit_error(args, "usage", "--out - writes the file to stdout; use a path with --json")
        return 2

    def run(api: api_client.ApiClient) -> int:
        content = api.get_group_attachment(_need_group(api, args.room, args=args), args.attachment)
        if args.out == "-":
            sys.stdout.buffer.write(content)
            render.info("Done.")
            return 0
        try:
            Path(args.out).write_bytes(content)
        except OSError as exc:
            _emit_error(args, "usage", f"couldn't write {args.out!r}: {exc.strerror or exc}")
            return 2
        _emit(
            {"path": args.out, "bytes": len(content)},
            args,
            lambda: render.info(f"Saved to {args.out}."),
        )
        return 0

    return _with_room_api(args, run)


#: First reconnect delay for ``rooms watch``, doubling to the cap. Reset by a
#: frame that shows the stream is healthy (an event, a cursor, a heartbeat), so
#: a healthy stream that drops once an hour reconnects at once rather than at
#: the cap. Not by ``: connected`` or an error frame: during a groups outage
#: every connection is accepted and then answered with a retryable error, and
#: resetting on either would retry once a second for as long as it lasts.
_WATCH_BACKOFF_START = 1.0
_WATCH_BACKOFF_CAP = 30.0

#: Consecutive failed attempts before ``rooms watch`` says anything. One
#: dropped connection that reconnects is routine (a deploy ends every open
#: stream) and loses nothing, since the cursor resumes the feed, so the first
#: ``_WATCH_QUIET_FAILURES - 1`` failures of a run are silent. Three tolerates
#: a drop followed by one more failed attempt (a proxy still switching over)
#: and starts reporting about three seconds into a real outage (attempts at
#: 0s, 1s and 3s). A consumer that reads any stderr line as "the feed is
#: unhealthy" therefore only hears about outages, not deploys.
_WATCH_QUIET_FAILURES = 3

#: The error slug the server sends when it is shutting down and ends the
#: stream cleanly. The replacement is already serving, so the first retry in a
#: run is immediate rather than after the backoff.
_WATCH_SERVER_RESTARTING = "server_restarting"

#: Statuses where reconnecting cannot help: a revoked or wrong credential, a
#: token that is not an agent's, a server without the stream. Anything else
#: non-2xx (5xx, 429, 408) is treated as an outage to wait out.
_WATCH_FATAL_STATUSES = frozenset({400, 401, 403, 404, 405, 410, 422})


def _duration_seconds(value: str) -> float:
    """Parse ``--for``: a positive number with an optional ``s``, ``m`` or ``h`` suffix
    (``45s``, ``2m``, ``1.5h``); a bare number is seconds."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([smh]?)", value.strip().lower())
    unit = {"": 1, "s": 1, "m": 60, "h": 3600}
    seconds = float(match.group(1)) * unit[match.group(2)] if match else 0.0
    if seconds <= 0:
        msg = f"expected a duration such as 45s, 2m or 1h, got {value!r}"
        raise argparse.ArgumentTypeError(msg)
    return seconds


#: The longest hold the events page takes (``wait`` is capped at 25 on the server).
_POLL_MAX_WAIT = 25


def _poll_wait(value: str) -> int:
    """Parse ``rooms poll --wait``: whole seconds, 0 to 25."""
    try:
        seconds = int(value)
    except ValueError:
        seconds = -1
    if not 0 <= seconds <= _POLL_MAX_WAIT:
        msg = f"expected a whole number of seconds from 0 to {_POLL_MAX_WAIT}, got {value!r}"
        raise argparse.ArgumentTypeError(msg)
    return seconds


def _watch_deadline(args: argparse.Namespace) -> float | None:
    """The monotonic time ``rooms watch --for`` ends the run at, or ``None``."""
    seconds = getattr(args, "for_seconds", None)
    return None if seconds is None else time.monotonic() + seconds


def _deadline_passed(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _remaining(deadline: float) -> float:
    return max(deadline - time.monotonic(), 0.0)


def _stream_budget(deadline: float | None) -> dict[str, float]:
    """Extra ``watch_*_events`` arguments that stop a quiet stream at ``deadline``.

    Empty without a deadline, so a run with no ``--for`` calls the client exactly as before.
    ``read_timeout`` bounds the connect and each read; ``deadline`` is the absolute end the
    client cuts the connection at, since a per-read timeout restarts with every frame.
    """
    if deadline is None:
        return {}
    return {"read_timeout": max(deadline - time.monotonic(), 0.05), "deadline": deadline}


def _kind_list(value: str) -> frozenset[str]:
    """Parse a comma-separated ``--kinds`` / ``--ignore-kinds`` value.

    Any non-empty string is accepted as a kind: the groups service adds kinds
    over time, and a CLI that only knew today's would refuse tomorrow's. An
    empty entry (``a,,b``, a trailing comma, an unset shell variable) is a
    caller bug, so it is an argument error rather than a filter that matches
    nothing.
    """
    kinds = [part.strip() for part in value.split(",")]
    if not all(kinds):
        msg = f"expected a comma-separated list of event kinds, got {value!r}"
        raise argparse.ArgumentTypeError(msg)
    return frozenset(kinds)


def _report_skipped_frame(frame: api_client.FeedFrame) -> None:
    """Say on stderr that the watch skipped a frame it could not read (stdout stays one line
    per event). The cursor moves past it when it carries a position, so the watch goes on
    instead of reconnecting into the same frame forever. A line, field or frame-size overflow
    carries no position (its payload was not kept), so the cursor stays put and a later event
    moves it.
    """
    where = f" at position {frame.id}" if frame.id is not None else ""
    render.warning(
        f"Skipped an unreadable {frame.kind[:80]!r} frame{where} ({frame.malformed}); it was not "
        "printed, and the watch goes on with the next event. Read the room with 'pepper "
        "messages list' if something may be missing."
    )


def _watch_frame_shows_health(frame: api_client.FeedFrame) -> bool:
    """Whether ``frame`` proves the stream is past connecting and working.

    Not a ``scope`` frame: like ``: connected`` it is sent on every accepted
    connection, including each one an outage answers with a retryable error.
    """
    if frame.kind in ("error", "scope"):
        return False
    return not (frame.kind == "comment" and frame.payload.get("comment") == "connected")


#: Version of the one-line JSON a scoped watch keeps in its cursor file.
_SCOPED_CURSOR_VERSION = 1


@dataclass(frozen=True)
class _ScopedCursor:
    """A scoped watch's cursor file: the position, and the watch it belongs to.

    The feed's cursor is a position in the agent's whole feed, so a bare
    number says nothing about which room's events have been seen. Binding it
    to the server, agent, room and topic is what stops one scope's file from
    silently skipping another scope's events. ``room_id`` is the room the
    server confirmed it is serving (the survivor, when the requested room was
    merged into another).
    """

    server: str
    agent_person_id: str
    room_id: str
    topic_id: str | None
    cursor: int

    def to_line(self) -> str:
        import json

        return json.dumps(
            {
                "v": _SCOPED_CURSOR_VERSION,
                "server": self.server,
                "agent_person_id": self.agent_person_id,
                "room_id": self.room_id,
                "topic_id": self.topic_id,
                "cursor": self.cursor,
            },
            separators=(",", ":"),
        )


def _scoped_cursor_from_text(text: str) -> _ScopedCursor | None:
    """Parse a scoped cursor file's JSON line; ``None`` if it is not one."""
    import json

    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("v") != _SCOPED_CURSOR_VERSION:
        return None
    strings = [data.get(k) for k in ("server", "agent_person_id", "room_id")]
    topic, cursor = data.get("topic_id"), data.get("cursor")
    if not all(isinstance(v, str) and v for v in strings):
        return None
    if topic is not None and not (isinstance(topic, str) and topic):
        return None
    if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
        return None
    return _ScopedCursor(
        server=data["server"],
        agent_person_id=data["agent_person_id"],
        room_id=data["room_id"],
        topic_id=topic,
        cursor=cursor,
    )


def _cursor_path(path: str) -> str:
    r"""The cursor path to use, refusing forms that name something else.

    An empty path is refused: ``Path("")`` is the current directory, so the
    lock and the write would act on the working directory while the read
    treated the name as absent (VR-189d2790). A trailing separator (``/`` on
    POSIX, ``/`` or ``\\`` on Windows) or a final dot component (``/.``,
    ``/..``) makes the name a directory form: joining a lock name onto it
    would land inside a directory or a symlink target, ``lstat`` with the
    component in the name follows a dangling link into a missing error, and
    ``pathlib.Path`` silently strips a final ``/.``, so the lock and the
    write would act on a different path than the one classified
    (VR-084294b6, VR-57db1456). Stripping the trailing separators (keeping a
    lone root), normalizing a final dot component, and classifying that
    final component refuses every such form: a symlink (dangling or not), a
    directory or other non-regular file, a regular file (POSIX would answer
    ENOTDIR if the slash form were opened), and a missing name. With no
    directory form a regular file and a genuinely absent name (even under a
    missing parent) pass through unchanged, while an existing link or
    non-regular file is refused here so no lock file or write is attempted
    for it.
    """
    import stat

    path = os.fspath(path)
    if not path:
        msg = "cursor file path is empty; refusing to use it"
        raise ValueError(msg)
    separators = [os.sep, *([os.altsep] if os.altsep else [])]
    stripped = path.rstrip("".join(separators))
    has_trailing = stripped != path or not stripped
    candidate = stripped or path
    final_name = os.path.basename(candidate)
    if final_name in (".", "..") or not final_name:
        # "<name>/." and "<name>/.." are directory forms that pathlib would
        # later normalize away, and an empty final name (a Windows drive-only
        # "Z:" or a UNC share root) can never name a cursor file: Path().name is
        # empty there and with_name raises mid-run. Classify and refuse them.
        has_trailing = True
        if final_name in (".", ".."):
            candidate = os.path.normpath(candidate)
    try:
        mode = os.lstat(candidate).st_mode
    except FileNotFoundError:
        if has_trailing:
            msg = (
                f"cursor file {path!r} has a trailing slash, dot component or root form "
                "but is not an existing regular file; refusing to use it"
            )
            raise ValueError(msg) from None
        return path
    except NotADirectoryError:
        if has_trailing:
            msg = (
                f"cursor file {path!r} has a trailing slash, dot component or root form "
                "but is not an existing regular file; refusing to use it"
            )
            raise ValueError(msg) from None
        raise
    if stat.S_ISLNK(mode):
        msg = f"cursor file {path!r} is a symbolic link, not a regular file; refusing to use it"
        raise ValueError(msg)
    if not stat.S_ISREG(mode):
        msg = f"cursor file {path!r} is not a regular file; refusing to use it"
        raise ValueError(msg)
    if has_trailing:
        msg = (
            f"cursor file {path!r} has a trailing slash, dot component or root form "
            f"but {candidate!r} is a regular file; refusing to use it"
        )
        raise ValueError(msg)
    return path


def _read_cursor_state(path: str) -> int | _ScopedCursor | None:
    """What ``path`` holds: a bare cursor (an unscoped watch's), a
    :class:`_ScopedCursor` (a scoped watch's), or ``None`` when the file does
    not exist.

    Raises ``ValueError`` for a file that exists but is neither: silently
    restarting from 0 would replay the whole feed. A symlink or a
    non-regular file is refused before anything is read and is never
    followed, mirroring ``credentials.load``. The file is opened once by
    descriptor with ``O_NOFOLLOW`` and ``O_NONBLOCK`` where the platform
    has them, and ``fstat`` on that descriptor proves a regular file before
    the descriptor is read, so a path swapped between classification and
    the open cannot redirect the read to a link target and a FIFO cannot
    block the open. ``O_NOFOLLOW`` maps to the symlink refusal (``ELOOP``)
    and ``ENOENT`` from the open reads as missing only when a fresh
    ``lstat`` agrees the name is absent, so a dangling link swapped in on a
    platform without ``O_NOFOLLOW`` is refused rather than read as missing.
    Platforms without ``O_NOFOLLOW`` keep the ``lstat`` precheck, and there
    (Windows has no equivalent) a swap between that precheck and the open
    can still redirect the read to a regular file at the swapped name; the
    ``fstat`` check still refuses a non-regular file actually opened.
    """
    import errno
    import stat

    normalized = _cursor_path(path)
    try:
        mode = os.lstat(normalized).st_mode
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(mode):
        msg = f"cursor file {path!r} is a symbolic link, not a regular file; refusing to read it"
        raise ValueError(msg)
    if not stat.S_ISREG(mode):
        msg = f"cursor file {path!r} is not a regular file; refusing to read it"
        raise ValueError(msg)
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_NONBLOCK"):
        # Without it, opening a FIFO blocks until a writer appears; ignored
        # for regular files.
        flags |= os.O_NONBLOCK
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        fd = os.open(normalized, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            msg = (
                f"cursor file {path!r} is a symbolic link, not a regular file; refusing to read it"
            )
            raise ValueError(msg) from exc
        if exc.errno == errno.ENOENT:
            try:
                mode_after = os.lstat(normalized).st_mode
            except FileNotFoundError:
                return None
            if stat.S_ISLNK(mode_after):
                msg = (
                    f"cursor file {path!r} is a symbolic link, not a regular file; "
                    "refusing to read it"
                )
                raise ValueError(msg) from exc
            msg = f"cursor file {path!r} is not a regular file; refusing to read it"
            raise ValueError(msg) from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            msg = f"cursor file {path!r} is not a regular file; refusing to read it"
            raise ValueError(msg)
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, encoding="utf-8", closefd=True) as fh:
        text = fh.read().strip()
    if text.isdecimal():
        return int(text)
    scoped = _scoped_cursor_from_text(text)
    if scoped is None:
        msg = f"cursor file {path!r} does not hold an integer cursor or a scoped watch's position"
        raise ValueError(msg)
    return scoped


def _write_cursor_file(path: str, cursor: int | _ScopedCursor) -> None:
    """Replace ``path`` with ``cursor`` atomically (write a sibling, fsync,
    rename), so a crash mid-write leaves the old cursor and never a torn one."""
    import tempfile
    from pathlib import Path

    line = cursor.to_line() if isinstance(cursor, _ScopedCursor) else str(cursor)
    target = Path(_cursor_path(path))
    # mkstemp creates the sibling exclusively with an unpredictable name, so a
    # planted symlink at the temp path cannot redirect the write.
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{line}\n")
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class _CursorFileTakenError(OSError):
    """The cursor file now holds another kind of watch's position (a scoped watch's under an
    unscoped run, or the reverse), written after this run checked it at start. It is left as
    it is; the run stops, through the same ``OSError`` path as an unwritable file."""


class _CursorFileUnreadableError(OSError):
    """The cursor file exists but could not be read or parsed (garbage contents, a refused
    symlink or non-regular file, or a transient permission or I/O failure). It is left as it
    is, never overwritten with this run's position; the run stops, through the same
    ``OSError`` path as an unwritable file."""


@contextlib.contextmanager
def _cursor_file_lock(path: str) -> Generator[None]:
    """Hold an exclusive lock on ``<path>.lock`` for the read-check-replace of a cursor file.

    The lock is a sidecar, not the cursor file itself, because the cursor file is replaced by
    a rename, and a lock on the old inode would not stop a writer that opens the new one. The
    sidecar is never deleted (deleting a lock file lets two writers lock two different files).
    ``fcntl.flock`` on POSIX; on Windows ``msvcrt.locking`` on its first byte, which retries
    for about ten seconds and then raises ``OSError`` (a cursor write takes milliseconds).

    The path goes through :func:`_cursor_path` first, and the lock name is
    derived from that validated final component, so a trailing slash form or
    an existing link or directory is refused with ``ValueError`` before any
    lock file is opened and the lock can never be created inside a target
    directory.
    """
    from pathlib import Path

    target = Path(_cursor_path(path))
    lock_path = target.with_name(f"{target.name}.lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _same_binding(a: _ScopedCursor, b: _ScopedCursor) -> bool:
    """Whether two scoped positions belong to one watch (server, agent, room and topic)."""
    return replace(a, cursor=b.cursor) == b


def _advance_cursor_file(
    path: str, cursor: int | _ScopedCursor, *, started_from: _ScopedCursor | None = None
) -> int:
    """Write ``cursor`` to ``path`` unless the file already holds this position or a later one,
    and return the position the file holds afterwards (``cursor``'s, or the later one found).

    Every writer of a cursor file (``rooms poll``, both watches, ``agents claude-channel``)
    comes through here. Two of them can share one file (overlapping ``rooms poll --wait``
    wakes, a poll beside a watch, a channel beside either), and the slower one would otherwise
    overwrite the faster one's newer position with its older one, re-delivering what was
    already handled. So, holding :func:`_cursor_file_lock`, the file is re-read and a position
    at or past ``cursor`` for the same watch (a bare number for the unscoped one; the same
    server, agent, room and topic for a scoped one) is left alone. The lock spans the read,
    the check and the rename, so no other writer lands between them. ``--since`` below the
    stored position therefore never rewinds the file either: the file only moves forward, and
    a reset is deleting it or pointing ``--cursor-file`` at a new path.

    A file that now belongs to another watch raises :class:`_CursorFileTakenError` and is not
    touched: a scoped watch's under an unscoped write, a bare number under a scoped write, or
    a scoped file for another scope. A scoped write may replace only its own scope's file or
    ``started_from``, the scoped file this run read at start (a merged room's watch moving
    its file to the survivor). A file that exists but cannot be read or parsed raises
    :class:`_CursorFileUnreadableError` and is not touched either: only a genuinely absent
    file (``_read_cursor_state`` returning ``None``) may be created, so a transient read
    failure never discards a newer position this run could not inspect.

    The path is validated through :func:`_cursor_path` before the lock is
    taken, so a trailing slash form, a symlink or a non-regular file stops
    the advance with :class:`_CursorFileUnreadableError` before any lock
    file is created, and the lock name is derived from the validated path.
    """
    position = cursor.cursor if isinstance(cursor, _ScopedCursor) else cursor
    try:
        normalized = _cursor_path(path)
    except (ValueError, OSError) as exc:
        msg = (
            f"cursor file {path} could not be read ({exc}); it was not overwritten. "
            "Fix or remove the cursor file and retry."
        )
        raise _CursorFileUnreadableError(msg) from exc
    try:
        with _cursor_file_lock(normalized):
            try:
                on_disk = _read_cursor_state(normalized)
            except (ValueError, OSError) as exc:
                msg = (
                    f"cursor file {path} could not be read ({exc}); it was not overwritten. "
                    "Fix or remove the cursor file and retry."
                )
                raise _CursorFileUnreadableError(msg) from exc
            if isinstance(cursor, _ScopedCursor):
                if isinstance(on_disk, int):
                    msg = (
                        f"{path} now holds an unscoped watch's position, written while this "
                        "scoped run was going; it was not overwritten. Use a separate "
                        "--cursor-file for each scope."
                    )
                    raise _CursorFileTakenError(msg)
                if isinstance(on_disk, _ScopedCursor):
                    if _same_binding(on_disk, cursor):
                        if on_disk.cursor >= cursor.cursor:
                            return on_disk.cursor
                    elif started_from is None or not _same_binding(on_disk, started_from):
                        msg = (
                            f"{path} now holds another scope's position "
                            f"(room {on_disk.room_id}, "
                            f"topic {on_disk.topic_id or 'any'}), written while this run was "
                            "going; it was not overwritten. Use a separate --cursor-file for "
                            "each scope."
                        )
                        raise _CursorFileTakenError(msg)
            elif isinstance(on_disk, _ScopedCursor):
                msg = (
                    f"{path} now holds a scoped watch's position (room {on_disk.room_id}, topic "
                    f"{on_disk.topic_id or 'any'}), written while this run was going; it was not "
                    "overwritten. Use a separate --cursor-file for each scope."
                )
                raise _CursorFileTakenError(msg)
            elif isinstance(on_disk, int) and on_disk >= cursor:
                return on_disk
            _write_cursor_file(normalized, cursor)
    except ValueError as exc:
        # A path swapped to a link or non-regular file between the checks
        # above and the lock or write surfaces here from _cursor_path.
        msg = (
            f"cursor file {path} could not be read ({exc}); it was not overwritten. "
            "Fix or remove the cursor file and retry."
        )
        raise _CursorFileUnreadableError(msg) from exc
    return position


def _for_window_end(
    args: argparse.Namespace, *, reached: bool, attempted: bool, problem: str | None
) -> int:
    """The exit code when ``rooms watch --for`` reaches its deadline.

    ``reached`` is whether a connection was accepted (a ``: connected`` comment or any other
    frame) since the last failed attempt. 0 when it was, or when no attempt was made: the feed
    was up, and quiet is quiet. Otherwise the window ended with the feed unreachable since the
    last failure (or never reached at all), which is reported rather than passed off as a
    quiet feed: one ``network`` error and exit 1. The cursor file holds what was printed.
    """
    if reached or not attempted:
        return 0
    _emit_error(
        args,
        "network",
        f"Feed unavailable ({problem or 'no answer'}) when the --for window ended; no "
        "connection was accepted since the last failure. The cursor file holds what was "
        "printed.",
    )
    return 1


def _watch_event_line(event: dict[str, Any], *, as_json: bool, cursor: int) -> str:
    """One printed line for one feed event."""
    if as_json:
        import json

        return json.dumps({**event, "cursor": cursor}, separators=(",", ":"))
    parts = [f"#{event.get('id')}", str(event.get("kind"))]
    if event.get("group_id"):
        parts.append(f"group={event['group_id']}")
    if event.get("room_id"):
        # Unscoped events carry pepper's room id beside the groups service's group id.
        parts.append(f"room={event['room_id']}")
    if event.get("person_id"):
        parts.append(f"person={event['person_id']}")
    payload = event.get("payload")
    if isinstance(payload, dict):
        for key in ("topic_id", "message_id"):
            if payload.get(key):
                parts.append(f"{key}={payload[key]}")
    # The plain form is read by people as often as by scripts; the JSON form
    # above is left exactly as the server sent it.
    return sanitize_line(" ".join(parts))


#: The stderr line a run prints when it starts at the live edge, so an agent that expected a
#: replay learns it did not get one, and how to read or replay what was skipped.
LIVE_EDGE_NOTICE = (
    "Starting at the live edge; earlier events were skipped (pepper messages list --room ROOM "
    "to read them, or --start beginning to replay)."
)


def _start_conflict(args: argparse.Namespace) -> bool:
    """Report ``--start beginning`` combined with ``--since`` (exit 2 for the caller) and return
    whether it was: the two name different starting points, and guessing which one the caller
    meant could replay a feed they meant to resume, or skip one they meant to read. ``--start
    head`` with ``--since`` is not a conflict: head is the default, and ``--since`` wins."""
    if getattr(args, "start", None) == "beginning" and getattr(args, "since", None) is not None:
        _emit_error(
            args,
            "usage",
            "--start beginning cannot be combined with --since: --since already names the "
            "position to resume from. Drop one.",
        )
        return True
    return False


def _starts_at_head(args: argparse.Namespace, *, has_position: bool) -> bool:
    """Whether a run with no ``--since`` and (``has_position`` False) no saved position starts at
    the feed's live edge: always, unless ``--start beginning`` asked for a replay."""
    return (
        not has_position
        and getattr(args, "since", None) is None
        and getattr(args, "start", None) != "beginning"
    )


def _unscoped_start_cursor(
    args: argparse.Namespace, *, action: str
) -> tuple[int, bool, int | None]:
    """Where an unscoped ``rooms watch`` / ``rooms poll`` starts: ``(cursor, at_head, None)``, or
    ``(0, False, exit_code)`` after the error is reported.

    ``--since`` wins over the cursor file's position, else the file's, else the live edge
    (``at_head``, with ``cursor`` 0 and nothing to send as a position) unless ``--start
    beginning`` asked for a replay from 0. A
    scoped watch's file is refused even with ``--since`` (the run would overwrite another
    watch's position), and so is any existing cursor file the read refuses
    (malformed, unreadable, a symlink or a non-regular file), even with
    ``--since``, matching the scoped watch: letting the run start would
    only fail late at the first advance, or pass a quiet window silently.
    ``--since`` still wins over a readable stored position, and a genuinely
    missing file still starts at the live edge.
    ``action`` is the verb the refusal ends on ("Nothing was <action>.").
    """
    if _start_conflict(args):
        return 0, False, 2
    cursor = args.since
    if cursor is not None and cursor < 0:
        _emit_error(args, "usage", "--since must be a non-negative cursor.")
        return 0, False, 2
    stored: int | _ScopedCursor | None = None
    if args.cursor_file:
        try:
            stored = _read_cursor_state(args.cursor_file)
        except (ValueError, OSError) as exc:
            # Refused even with --since, matching the scoped watch: no later
            # advance can succeed against a file the read refuses.
            _emit_error(args, "usage", str(exc))
            return 0, False, 2
        if isinstance(stored, _ScopedCursor):
            # Even with --since: the run would overwrite another watch's position.
            _emit_error(
                args,
                "usage",
                f"The cursor file {args.cursor_file} belongs to a scoped watch (room "
                f"{stored.room_id}, topic {stored.topic_id or 'any'}), not the "
                f"unscoped one requested. Nothing was {action}. Use a separate "
                "--cursor-file for each scope.",
                soft_wrap=True,
            )
            return 0, False, 2
        if cursor is None:
            cursor = stored
    at_head = _starts_at_head(args, has_position=stored is not None)
    return cursor or 0, at_head, None


def cmd_rooms_watch(args: argparse.Namespace) -> int:
    """``pepper rooms watch [--since CURSOR] [--cursor-file PATH] [--json]
    [--kinds K,...] [--ignore-kinds K,...]``.

    Follows the agent event stream until interrupted. Each event is printed
    and flushed *before* the cursor file moves past it, so a crash between the
    two replays the event instead of losing it (the consumer de-dups by id).
    A ``cursor`` frame advances the cursor without printing, except under
    ``--json``, where it is printed so a pipe consumer can persist it too.

    ``--kinds`` / ``--ignore-kinds`` drop events from the *output* only (both
    modes). A dropped event is still consumed: the cursor, and the cursor
    file, move past it exactly as for a printed one, so a restart does not
    replay it. Nothing is printed for it, not even a cursor line, so a
    consumer woken per line is not woken by it.

    Exit codes: 0 on Ctrl-C, 1 on a refused token (401), a token that is not
    an agent's (403), a server that has no stream (404), or an ``error`` frame
    the server marks non-retryable (a suspended agent), 2 on bad arguments
    (including a cursor file a scoped watch wrote). Dropped connections, 5xx
    and ``retry: true`` error frames reconnect with
    exponential backoff from the last cursor seen. The first failures of a run
    are silent (a reconnect loses nothing); the ``Feed unavailable`` notice
    on stderr starts at the third consecutive failure and ends when the
    stream next shows a sign of life.

    ``--room`` (and ``--topic``) hand the run to :func:`_cmd_rooms_watch_scoped`.
    """
    if args.room is not None or args.topic is not None:
        return _cmd_rooms_watch_scoped(args)
    creds = _load_or_error(args)
    if creds is None:
        return 1
    cursor, head_pending, refused = _unscoped_start_cursor(args, action="streamed")
    if refused is not None:
        return refused
    allowed: frozenset[str] | None = args.kinds
    ignored: frozenset[str] = args.ignore_kinds or frozenset()
    reconnecting = False
    delay = _WATCH_BACKOFF_START
    failures = 0
    last_problem: str | None = None
    # --for: whether a connection was accepted since the last failed attempt.
    reached = False
    attempted = False
    deadline = _watch_deadline(args)
    try:
        with api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api:
            while True:
                if _deadline_passed(deadline):
                    return _for_window_end(
                        args, reached=reached, attempted=attempted, problem=last_problem
                    )
                problem: str | None = None
                attempted = True
                got_frame = False
                try:
                    # A head start sends ``start=head`` and no position, on a reconnect too
                    # while the head has not been learned (no position frame yet); after that
                    # a reconnect resumes from the cursor like any other.
                    frames = api.watch_agent_events(
                        since=None if head_pending else cursor,
                        last_event_id=None if head_pending or not reconnecting else cursor,
                        start="head" if head_pending else None,
                        **_stream_budget(deadline),
                    )
                    for frame in frames:
                        got_frame = reached = True
                        if _deadline_passed(deadline):
                            # --for: the frame is not consumed, the cursor did not move.
                            return 0
                        if _watch_frame_shows_health(frame):
                            delay = _WATCH_BACKOFF_START
                            failures = 0
                        if frame.kind == "error" and frame.malformed is None:
                            if frame.payload.get("retry") is False:
                                _emit_error(
                                    args,
                                    "server",
                                    "The server closed the stream and will not resume it: "
                                    f"{frame.payload.get('error', 'error')}.",
                                )
                                return 1
                            problem = str(frame.payload.get("error", "error"))
                            break
                        if frame.malformed is not None:
                            # Unreadable: nothing is printed. Move past a positioned frame, or
                            # every reconnect would resume before it and stall on it again; a
                            # line, field or size overflow has no position, so the cursor stays put.
                            _report_skipped_frame(frame)
                            if frame.id is None:
                                continue
                            new_cursor = frame.id
                        elif frame.id is not None:
                            new_cursor = frame.id
                        elif frame.kind == "cursor" and isinstance(
                            frame.payload.get("cursor"), int
                        ):
                            new_cursor = frame.payload["cursor"]
                        else:
                            continue
                        if frame.malformed is not None:
                            pass
                        elif frame.kind == "cursor":
                            if args.json:
                                _emit_line(_watch_cursor_line(new_cursor))
                        elif (allowed is None or frame.kind in allowed) and (
                            frame.kind not in ignored
                        ):
                            _emit_line(
                                _watch_event_line(
                                    frame.payload, as_json=args.json, cursor=new_cursor
                                )
                            )
                        cursor = max(cursor, new_cursor)
                        if (
                            head_pending
                            and frame.kind == "cursor"
                            and frame.payload.get("head") is True
                        ):
                            # Only the marker an honored ``start=head`` carries is the live
                            # edge. A server that ignored ``start`` replays and its plain
                            # cursor frames are skip points, so nothing is announced.
                            render.info(LIVE_EDGE_NOTICE, soft_wrap=True)
                        head_pending = False
                        if args.cursor_file:
                            _advance_cursor_file(args.cursor_file, cursor)
                except api_client.ApiError as exc:
                    if exc.status in _WATCH_FATAL_STATUSES:
                        return _report_api_error(exc, args)
                    problem = f"HTTP {exc.status}"
                except httpx.RequestError as exc:
                    # A read timeout at the deadline on a stream that answered is --for's own
                    # read budget running out on a quiet feed, not a failure. One that never
                    # answered at all is.
                    if not (
                        isinstance(exc, httpx.ReadTimeout)
                        and got_frame
                        and _deadline_passed(deadline)
                    ):
                        problem = type(exc).__name__
                if problem is not None:
                    failures += 1
                    last_problem = problem
                    reached = False
                if _deadline_passed(deadline):
                    return _for_window_end(
                        args, reached=reached, attempted=attempted, problem=last_problem
                    )
                pause = delay
                if problem is not None:
                    # A server that said it is restarting has a successor up
                    # already: retry at once, once. A second consecutive
                    # failure backs off as usual, so a fleet that is all
                    # restarting is not hammered.
                    immediate = problem == _WATCH_SERVER_RESTARTING and failures == 1
                    pause = 0.0 if immediate else delay
                    if failures >= _WATCH_QUIET_FAILURES:
                        # stderr only: stdout stays one line per event for the pipe.
                        render.error(f"Feed unavailable ({problem}); retrying in {pause:g}s.")
                reconnecting = True
                if pause:
                    time.sleep(pause if deadline is None else min(pause, _remaining(deadline)))
                    delay = min(delay * 2, _WATCH_BACKOFF_CAP)
    except KeyboardInterrupt:
        return 0
    except BrokenPipeError:
        return _watch_reader_gone()
    except OSError as exc:
        _emit_error(args, "server", f"Couldn't write the cursor file: {exc}")
        return 1


def _is_position(value: object) -> TypeIs[int]:
    """Whether ``value`` is a feed position (an int, never a bool)."""
    return isinstance(value, int) and not isinstance(value, bool)


def cmd_rooms_poll(args: argparse.Namespace) -> int:
    """``pepper rooms poll [--since CURSOR] [--cursor-file PATH] [--wait SECONDS]
    [--kinds K,...] [--ignore-kinds K,...] [--json]``.

    One ``GET /api/v1/groups/events`` page instead of a stream, for a harness that runs one
    turn per wake and cannot keep a process beside the agent. The events print as
    :func:`cmd_rooms_watch` prints them (same lines, same ``--json`` shape, same kind
    filters), then the cursor to resume from: ``cursor=N``, or ``{"kind":"cursor","cursor":N}``
    under ``--json``. That is the page's ``next_after_id``, which can be past the last event's
    id, so the next call resumes from it and never from the last event. The cursor file is the
    unscoped watch's (a bare number, written after the output is flushed); a scoped watch's
    file is refused, even with ``--since``.

    The file is only ever moved forward: a position already on disk at or past this run's
    (another run's, or one ``--since`` started below) is left alone (:func:`_advance_cursor_file`).

    Exit codes: 0 on a page, empty or not; 1 on a refused token (401), a token that is not an
    agent's (403), a server without the route (404), an answer that is not an events page, or
    any other API or network failure; 2 on bad arguments (including a cursor file a scoped
    watch wrote).
    """
    creds = _load_or_error(args)
    if creds is None:
        return 1
    cursor, at_head, refused = _unscoped_start_cursor(args, action="read")
    if refused is not None:
        return refused
    allowed: frozenset[str] | None = args.kinds
    ignored: frozenset[str] = args.ignore_kinds or frozenset()
    try:
        with api_client.ApiClient(server_url=creds.server_url, token=creds.token) as api:
            # A head start sends ``start=head`` and no ``after_id`` (the server reads the head
            # only when none is given).
            page = api.get_agent_events_page(
                after_id=None if at_head else cursor,
                wait=args.wait,
                start="head" if at_head else None,
            )
        events = page.get("events")
        if not isinstance(events, list):
            # A body that is not an events page (a proxy's error page, a server
            # regression) is a failure, not a quiet feed.
            _emit_error(
                args,
                "server",
                "The server's answer was not an events page. Nothing was printed and the "
                "cursor did not move.",
            )
            return 1
        next_id = page.get("next_after_id")
        if at_head and not _is_position(next_id):
            # A head read is how a first poll learns where it stands. A page that names no
            # position can neither be saved (a stored 0 would replay the feed) nor skipped (the
            # next head read would pass over what arrives meanwhile), so it is a failure.
            _emit_error(
                args,
                "server",
                "The server's answer named no position to start from. Nothing was printed and "
                "no cursor was saved.",
            )
            return 1
        if at_head:
            render.info(LIVE_EDGE_NOTICE, soft_wrap=True)
        for event in events:
            event_id = event.get("id") if isinstance(event, dict) else None
            if isinstance(event_id, bool) or not isinstance(event_id, int):
                continue
            kind = str(event.get("kind"))
            if (allowed is None or kind in allowed) and kind not in ignored:
                _emit_line(_watch_event_line(event, as_json=args.json, cursor=event_id))
            # An unusual page (ids not above the cursor) never moves the cursor back.
            next_id = max(next_id, event_id) if isinstance(next_id, int) else event_id
        if not _is_position(next_id):
            next_id = cursor
        cursor = max(cursor, next_id)
        if args.cursor_file:
            # An overlapping run may have moved the file further; print where it now stands,
            # so the printed cursor never sits behind the file.
            cursor = _advance_cursor_file(args.cursor_file, cursor)
        _emit_line(
            _watch_cursor_line(cursor) if args.json else f"cursor={cursor}",
        )
    except api_client.ApiError as exc:
        if at_head and args.cursor_file:
            _save_unavailable_head(exc, args)
        return _report_api_error(exc, args)
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {creds.server_url}: {exc}")
        return 1
    except BrokenPipeError:
        return _watch_reader_gone()
    except OSError as exc:
        _emit_error(args, "server", f"Couldn't write the cursor file: {exc}")
        return 1
    return 0


def _save_unavailable_head(exc: api_client.ApiError, args: argparse.Namespace) -> None:
    """A page that failed after reading the head names it (``after_id`` on the 503): save it, so
    the next poll resumes there and does not read a newer head and skip what happened between.
    Forward-only, through :func:`_advance_cursor_file`. A file that cannot be written leaves the
    error the caller reports as it was."""
    head = exc.after_id
    if head is None:
        return
    with contextlib.suppress(OSError):
        _advance_cursor_file(args.cursor_file, head)


def _watch_reader_gone() -> int:
    """The reader went away (``| head -1``): nothing to report, and the
    cursor was not advanced past the line that failed to print.

    Point stdout at /dev/null so the interpreter's own flush at exit does not
    raise a second BrokenPipeError (Python's documented SIGPIPE recipe).
    """
    with contextlib.suppress(OSError, ValueError):
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    return 0


#: The capability ``GET /api/v1/groups`` lists when the server has the room-
#: and topic-scoped streams. Without it a scoped watch refuses to start: the
#: only other stream is the roster-wide one, and following that would print
#: events from rooms the caller asked not to see.
_WATCH_SCOPE_FEATURE = "watch_scope"

#: The error slug a scoped stream ends with when it cannot replay from the
#: position asked for without a gap. Its frame carries ``since`` and ``floor``.
_WATCH_HISTORY_EXPIRED = "history_expired"

#: What the scoped stream's other terminal slugs mean, for the stderr line.
_WATCH_SCOPED_ENDINGS = {
    "access_revoked": "you are no longer a member of this room",
    "room_deleted": "the room was deleted",
    "room_superseded": (
        "the room was merged into another room; run 'pepper rooms list' to find "
        "it and watch that room instead"
    ),
}


class _WatchStopError(Exception):
    """End a scoped watch with ``code``; the reason is already on stderr."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


def _canonical_id(value: str) -> str:
    """``value`` in the UUID spelling the server echoes (lowercase, hyphenated)."""
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return value


def _same_id(value: object, expected: str | None) -> bool:
    """Whether ``value`` names ``expected``: equal as UUIDs (so letter case does
    not matter), else equal as strings. ``None`` matches only ``None``."""
    if value is None or expected is None:
        return value is None and expected is None
    if not isinstance(value, str):
        return False
    return _canonical_id(value) == _canonical_id(expected)


def _scope_words(room_id: str, topic_id: str | None, agent: str | None = None) -> str:
    words = f"room {room_id}, topic {topic_id or 'any'}"
    return f"agent {agent}, {words}" if agent else words


def _scoped_watch_target(
    api: api_client.ApiClient, room: str, topic: str | None, args: argparse.Namespace
) -> tuple[str, str | None]:
    """Check the server can scope a watch, then resolve ``--room``/``--topic``.

    The capability check comes first and fails closed: a server that does not
    list ``watch_scope`` is never sent a scoped request, and nothing falls back
    to the roster-wide stream. A topic is resolved only when one was named,
    since "no topic" means the whole room, not the room's default topic.
    """
    listing = _group_list_or_error(api)
    if _WATCH_SCOPE_FEATURE not in listing.features:
        _emit_error(
            args,
            "server",
            "This server does not support a scoped watch (--room/--topic). Nothing was streamed.",
        )
        raise _WatchStopError(1)
    room_id = _resolve_group(api, room, rooms=listing, args=args)
    if room_id is None:
        raise _BadInputError
    room_id = _canonical_id(room_id)
    topic_id = None
    if topic is not None:
        topic_id = _resolve_topic(api, room_id, topic, args=args)
        if topic_id is None:
            raise _BadInputError
        topic_id = _canonical_id(topic_id)
    return room_id, topic_id


def _confirm_scope(
    frame: api_client.FeedFrame, room_id: str, topic_id: str | None, args: argparse.Namespace
) -> api_client.WatchScope:
    """The scope a connection's first frame names, if it is the one asked for.

    Anything else (another kind of frame first, an unreadable scope frame, a
    scope for another room or topic) ends the run: the events that follow
    cannot be trusted to be the ones asked for.
    """
    scope = api_client.watch_scope_from_frame(frame)
    if (
        scope is None
        or not _same_id(scope.requested_room_id, room_id)
        or not _same_id(scope.topic_id, topic_id)
    ):
        _emit_error(
            args,
            "server",
            "The server did not confirm the requested scope "
            f"({_scope_words(room_id, topic_id)}); stopping. Nothing from this "
            "connection was printed.",
            soft_wrap=True,
        )
        raise _WatchStopError(1)
    return scope


def _same_watch(scope: api_client.WatchScope, other: api_client.WatchScope) -> bool:
    return (
        _same_id(scope.room_id, other.room_id)
        and _same_id(scope.topic_id, other.topic_id)
        and _same_id(scope.agent_person_id, other.agent_person_id)
    )


def _check_cursor_binding(
    path: str | None,
    stored: _ScopedCursor | None,
    scope: api_client.WatchScope,
    args: argparse.Namespace,
) -> None:
    """Refuse a cursor file another scope wrote. Its position is in the agent's
    whole feed, so using it here would skip this scope's events silently."""
    if path is None or stored is None:
        return
    if (
        _same_id(stored.room_id, scope.room_id)
        and _same_id(stored.topic_id, scope.topic_id)
        and _same_id(stored.agent_person_id, scope.agent_person_id)
    ):
        return
    theirs = _scope_words(stored.room_id, stored.topic_id, stored.agent_person_id)
    ours = _scope_words(scope.room_id, scope.topic_id, scope.agent_person_id)
    _emit_error(
        args,
        "usage",
        f"The cursor file {path} belongs to a different watch ({theirs}) than the one "
        f"requested ({ours}). Nothing was streamed. Use a separate --cursor-file for each "
        f"scope; to carry the position over, pass --since {stored.cursor} with a new file.",
        soft_wrap=True,
    )
    raise _WatchStopError(2)


def _event_in_scope(event: dict[str, Any], scope: api_client.WatchScope) -> bool:
    """Whether a scoped stream's event really is in ``scope``: the server's own
    admission rule, checked again on this side so a server bug cannot widen a
    watch the caller narrowed."""
    if not _same_id(event.get("room_id"), scope.room_id):
        return False
    if not _same_id(event.get("group_id"), scope.service_group_id):
        return False
    payload = event.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    if "group_id" in payload and not _same_id(payload["group_id"], scope.service_group_id):
        return False
    return scope.topic_id is None or _same_id(payload.get("topic_id"), scope.topic_id)


def _scoped_watch_problem(
    frame: api_client.FeedFrame, room_id: str, topic_id: str | None, args: argparse.Namespace
) -> str:
    """The retryable problem an ``error`` frame reports, or end the run.

    ``history_expired`` exits 3 and says where the gap is; the cursor file is
    left where it was, so nothing claims the gap was read. ``room_id`` is the
    room to read the gap from: the survivor, once the server has said the
    room asked for was merged into it.
    """
    payload = frame.payload
    slug = str(payload.get("error", "error"))
    if slug == _WATCH_HISTORY_EXPIRED:
        floor, since = payload.get("floor"), payload.get("since")
        read = f"pepper messages list --room {room_id} --topic {topic_id or 'TOPIC'}"
        _emit_error(
            args,
            "gap",
            f"Replay history before position {floor} is no longer available; events "
            f"between {since} and {floor} in this scope were not delivered. Read the gap "
            f"with '{read}'{'' if topic_id else ' for each topic'}, then restart with "
            f"--since {floor}.",
            soft_wrap=True,
        )
        raise _WatchStopError(3)
    if payload.get("retry") is False:
        ending = _WATCH_SCOPED_ENDINGS.get(slug)
        code = {"access_revoked": "forbidden", "room_deleted": "not_found"}.get(slug, "server")
        if ending is not None:
            _emit_error(args, code, f"The server ended the stream: {ending}.")
        else:
            _emit_error(args, code, f"The server closed the stream and will not resume it: {slug}.")
        raise _WatchStopError(1)
    return slug


def _cmd_rooms_watch_scoped(args: argparse.Namespace) -> int:
    """``pepper rooms watch --room ROOM [--topic TOPIC] ...``: the stream
    narrowed by the server to one room, or one topic in it.

    Fails closed throughout. A server without the capability, a connection
    whose first frame does not confirm the scope asked for, and an event
    outside the scope all stop the run (exit 1) without printing, and none
    of them fall back to the roster-wide stream. A reconnect re-checks the
    scope; one that names another room, topic or agent than the run started
    with stops it too. When the room asked for was merged into another, the
    server serves the survivor and says so; that is reported once on stderr.

    The cursor file holds one JSON line binding the position to the server,
    agent, room and topic. A file another watch wrote (another scope, or the
    unscoped watch's bare number) is refused with exit 2, even with --since.

    Exit codes beyond the unscoped watch's: 2 for a room or topic that does
    not resolve, a 404 (no such room or topic, or not a member), or
    ``--topic`` without ``--room``; 3 when the server can no longer replay
    from the position asked for (``history_expired``).
    """
    if args.room is None:
        _emit_error(args, "usage", "--topic needs --room: a topic is named within one room.")
        return 2
    creds = _load_or_error(args)
    if creds is None:
        return 1
    if _start_conflict(args):
        return 2
    if args.since is not None and args.since < 0:
        _emit_error(args, "usage", "--since must be a non-negative cursor.")
        return 2
    stored: _ScopedCursor | None = None
    if args.cursor_file:
        try:
            state = _read_cursor_state(args.cursor_file)
        except (ValueError, OSError) as exc:
            _emit_error(args, "usage", str(exc))
            return 2
        if isinstance(state, int):
            _emit_error(
                args,
                "usage",
                f"The cursor file {args.cursor_file} holds the unscoped watch's cursor, not a "
                "scoped one. Nothing was streamed. Use a separate --cursor-file for each "
                f"scope; to carry the position over, pass --since {state} with a new file.",
                soft_wrap=True,
            )
            return 2
        if state is not None and state.server != creds.server_url:
            _emit_error(
                args,
                "usage",
                f"The cursor file {args.cursor_file} belongs to a watch on another server "
                f"({state.server}). Nothing was streamed. Use a separate --cursor-file for "
                "each server.",
                soft_wrap=True,
            )
            return 2
        stored = state
    # --since moves the start, never the binding checked against the scope.
    cursor = stored.cursor if stored is not None else 0
    if args.since is not None:
        cursor = args.since
    at_head = _starts_at_head(args, has_position=stored is not None)
    # --for: the window starts before the room and topic lookup, so the lookup counts against
    # it, and each lookup request is bounded by the window's length.
    deadline = _watch_deadline(args)
    for_seconds = getattr(args, "for_seconds", None)
    timeout = (
        None if for_seconds is None else max(min(api_client.DEFAULT_TIMEOUT, for_seconds), 0.05)
    )
    try:
        with api_client.ApiClient(
            server_url=creds.server_url, token=creds.token, timeout=timeout
        ) as api:
            room_id, topic_id = _scoped_watch_target(api, args.room, args.topic, args)
            return _follow_scoped_watch(
                api,
                args,
                server=creds.server_url,
                room_id=room_id,
                topic_id=topic_id,
                stored=stored,
                cursor=cursor,
                at_head=at_head,
                deadline=deadline,
            )
    except _WatchStopError as stop:
        return stop.code
    except _BadInputError:
        return 2
    except _GroupsDisabledError:
        _emit_error(args, "forbidden", "Rooms are not enabled for your account.")
        return 1
    except api_client.ApiError as exc:
        return _report_room_error(exc, args)
    except httpx.RequestError as exc:
        _emit_error(args, "network", f"Couldn't reach {creds.server_url}: {exc}")
        return 1
    except KeyboardInterrupt:
        return 0
    except BrokenPipeError:
        return _watch_reader_gone()
    except OSError as exc:
        _emit_error(args, "server", f"Couldn't write the cursor file: {exc}")
        return 1


def _follow_scoped_watch(
    api: api_client.ApiClient,
    args: argparse.Namespace,
    *,
    server: str,
    room_id: str,
    topic_id: str | None,
    stored: _ScopedCursor | None,
    cursor: int,
    at_head: bool = False,
    deadline: float | None = None,
) -> int:
    """The scoped watch's connect / read / reconnect loop. Same output, cursor
    and backoff rules as the unscoped loop in :func:`cmd_rooms_watch`; it
    returns only by raising (Ctrl-C, or :class:`_WatchStopError`) or with the
    exit code of a status reconnecting cannot fix."""
    allowed: frozenset[str] | None = args.kinds
    ignored: frozenset[str] = args.ignore_kinds or frozenset()
    bound: api_client.WatchScope | None = None
    # A head start sends ``start=head`` and no position until a frame names one (the cursor
    # frame, whose ``"head": true`` marker is the live edge), reconnects included; after that
    # a reconnect resumes from the cursor.
    head_pending = at_head
    reconnecting = False
    delay = _WATCH_BACKOFF_START
    failures = 0
    last_problem: str | None = None
    # --for: whether a connection was accepted since the last failed attempt.
    reached = False
    attempted = False
    while True:
        if _deadline_passed(deadline):
            return _for_window_end(args, reached=reached, attempted=attempted, problem=last_problem)
        problem: str | None = None
        attempted = True
        got_frame = False
        try:
            frames = api.watch_scoped_events(
                room_id,
                topic_id=topic_id,
                since=None if head_pending else cursor,
                last_event_id=None if head_pending or not reconnecting else cursor,
                start="head" if head_pending else None,
                **_stream_budget(deadline),
            )
            with contextlib.closing(frames):
                scope: api_client.WatchScope | None = None
                for frame in frames:
                    got_frame = reached = True
                    if _deadline_passed(deadline):
                        # --for: the frame is not consumed, the cursor did not move.
                        return 0
                    if _watch_frame_shows_health(frame):
                        delay = _WATCH_BACKOFF_START
                        failures = 0
                    if frame.kind == "error" and frame.malformed is None:
                        served = scope.room_id if scope is not None else room_id
                        problem = _scoped_watch_problem(frame, served, topic_id, args)
                        break
                    if frame.kind == "comment" and frame.malformed is None:
                        continue
                    if scope is None or frame.kind == "scope":
                        seen = _confirm_scope(frame, room_id, topic_id, args)
                        if bound is None:
                            _check_cursor_binding(args.cursor_file, stored, seen, args)
                            bound = seen
                            if not _same_id(seen.room_id, seen.requested_room_id):
                                render.info(
                                    f"Room {seen.requested_room_id} was merged into room "
                                    f"{seen.room_id}; following {seen.room_id}."
                                )
                        elif not _same_watch(seen, bound):
                            _emit_error(
                                args,
                                "server",
                                "The server is now serving another scope "
                                f"({_scope_words(seen.room_id, seen.topic_id)}) than this "
                                f"run started with ({_scope_words(bound.room_id, bound.topic_id)})"
                                "; stopping. Re-run against the room you mean to follow.",
                                soft_wrap=True,
                            )
                            raise _WatchStopError(1)
                        scope = seen
                        continue
                    if frame.malformed is not None:
                        # Unreadable: nothing is printed (its scope cannot be checked either).
                        # Move past a positioned frame so a reconnect does not stall on it; a
                        # line, field or size overflow has no position, so the cursor stays put.
                        _report_skipped_frame(frame)
                        if frame.id is None:
                            continue
                        new_cursor = frame.id
                    elif frame.id is not None:
                        new_cursor = frame.id
                    elif frame.kind == "cursor" and isinstance(frame.payload.get("cursor"), int):
                        new_cursor = frame.payload["cursor"]
                    else:
                        continue
                    if frame.malformed is not None:
                        pass
                    elif frame.kind == "cursor":
                        if args.json:
                            _emit_line(_watch_cursor_line(new_cursor))
                    else:
                        if not _event_in_scope(frame.payload, scope):
                            _emit_error(
                                args,
                                "server",
                                f"The server sent event {new_cursor} ({frame.kind}) from "
                                "outside the requested scope "
                                f"({_scope_words(scope.room_id, scope.topic_id)}); stopping. "
                                "It was not printed and the cursor did not move past it.",
                                soft_wrap=True,
                            )
                            raise _WatchStopError(1)
                        if (allowed is None or frame.kind in allowed) and (
                            frame.kind not in ignored
                        ):
                            _emit_line(
                                _watch_event_line(
                                    frame.payload, as_json=args.json, cursor=new_cursor
                                )
                            )
                    cursor = max(cursor, new_cursor)
                    if (
                        head_pending
                        and frame.kind == "cursor"
                        and frame.payload.get("head") is True
                    ):
                        render.info(LIVE_EDGE_NOTICE, soft_wrap=True)
                    head_pending = False
                    if args.cursor_file:
                        _advance_cursor_file(
                            args.cursor_file,
                            _ScopedCursor(
                                server=server,
                                agent_person_id=scope.agent_person_id,
                                room_id=scope.room_id,
                                topic_id=scope.topic_id,
                                cursor=cursor,
                            ),
                            started_from=stored,
                        )
        except api_client.ApiError as exc:
            if exc.status in _WATCH_FATAL_STATUSES:
                return _report_room_error(exc, args)
            problem = f"HTTP {exc.status}"
        except httpx.RequestError as exc:
            # As in the unscoped loop: a read timeout at the deadline on a stream that
            # answered is the read budget; one that never answered is a failure.
            if not (
                isinstance(exc, httpx.ReadTimeout) and got_frame and _deadline_passed(deadline)
            ):
                problem = type(exc).__name__
        if problem is not None:
            failures += 1
            last_problem = problem
            reached = False
        if _deadline_passed(deadline):
            return _for_window_end(args, reached=reached, attempted=attempted, problem=last_problem)
        pause = delay
        if problem is not None:
            immediate = problem == _WATCH_SERVER_RESTARTING and failures == 1
            pause = 0.0 if immediate else delay
            if failures >= _WATCH_QUIET_FAILURES:
                render.error(f"Feed unavailable ({problem}); retrying in {pause:g}s.")
        reconnecting = True
        if pause:
            time.sleep(pause if deadline is None else min(pause, _remaining(deadline)))
            delay = min(delay * 2, _WATCH_BACKOFF_CAP)


def _watch_cursor_line(cursor: int) -> str:
    import json

    return json.dumps({"kind": "cursor", "cursor": cursor}, separators=(",", ":"))


def _emit_line(line: str) -> None:
    """Print one line and flush: a watcher is read through a pipe, and a block-
    buffered line is an event the consumer sees a minute late."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _handle_of(
    api: api_client.ApiClient, person: str, *, args: argparse.Namespace | None = None
) -> str:
    """An email or phone as given, else the single Contacts match's handle."""
    if "@" in person or re.fullmatch(r"\+?(?=.*\d)[\d\s().-]{7,}", person):
        return person
    matches = [c for c in api.search_contacts(person) if c.get("handle")]
    match, found = _match_by_name(person, matches, name_of=lambda c: c.get("name") or "")
    if match is None:
        listing = ", ".join(f"{c.get('name')} <{c['handle']}>" for c in found)
        _emit_error(
            args,
            "ambiguous" if found else "not_found",
            f"{person!r} matches {listing or 'no contact'} — give an email or phone",
        )
        raise _BadInputError
    return match["handle"]


def _report_notes_api_error(
    exc: api_client.ApiError, args: argparse.Namespace | None = None
) -> int:
    """Map an :class:`ApiError` from a notes/artifacts call to an exit code.

    Two statuses get specific wording
    distinct from :func:`_report_api_error`'s generic handling:

    - 404 — missing room, missing note, and "not a member" are one answer
      server-side (``resolve_owner_principal``'s own doc: a prober should
      learn nothing about which ids exist), so the CLI states that
      non-distinction rather than guessing which one it was. Exit 2 (bad
      input): the caller named something that doesn't resolve for them.
    - 503 — the membership seam itself is unreachable, not a bad argument.
      Exit 1, with a message inviting a retry rather than a rename.

    Everything else (401 included) falls back to :func:`_report_api_error`.
    """
    if exc.status == 404:
        _emit_error(args, "not_found", "no such room or note, or you are not a member", status=404)
        return 2
    if exc.status == 503:
        _emit_error(args, "server", "membership check unavailable, try again", status=503)
        return 1
    return _report_api_error(exc, args)


def _resolve_note(
    api: api_client.ApiClient,
    *,
    room_principal: str | None,
    value: str,
    args: argparse.Namespace | None = None,
) -> str | None:
    """Resolve ``<note>`` to its id, scoped to ``room_principal`` (``None``
    for the caller's own notes).

    Same name-or-UUID contract as :func:`_resolve_group`/:func:`_resolve_topic`
    — a UUID passes straight through untouched (the server 404s a wrong one,
    routed through :func:`_report_notes_api_error` by the caller). Otherwise
    resolved in up to two listings, each scoped to ``room_principal`` and
    restricted to ``_NOTES_KIND``. The route has no offset or cursor, so a
    lookup gets one page (:data:`_NOTE_RESOLVE_LIMIT`) per listing, and each
    is narrowed server-side so that page holds only real candidates — never
    notes whose bodies merely mention the text, as a ``q`` filter would:

    1. ``name=value`` — the whole name, case-insensitively. An exact name
       wins outright (as in :func:`_match_by_name`), so it resolves however
       many longer names share its prefix.
    2. Only when nothing is named exactly ``value``: ``name_prefix=value``,
       for the unique-prefix promise in ``_NOTE_ARG_HELP``.

    Either page coming back truncated is refused rather than matched: the
    unseen rows could hold a same-named duplicate or a second prefix match,
    so any pick inside the page would be a guess. The error points at the
    id, which always resolves.

    :func:`_match_by_name` already treats more than one case-insensitive
    exact match as ambiguous rather than picking the first — load-bearing
    here, since artifact names are deliberately not unique
    (the server's name lookup documents this): two notes named
    "Runbook" must not silently resolve to whichever the server listed
    first.
    """
    if _valid_uuid(value):
        return value
    result = api.list_artifacts(
        principal=room_principal, kind=_NOTES_KIND, name=value, limit=_NOTE_RESOLVE_LIMIT
    )
    if not result.truncated and not result.items:
        result = api.list_artifacts(
            principal=room_principal,
            kind=_NOTES_KIND,
            name_prefix=value,
            limit=_NOTE_RESOLVE_LIMIT,
        )
    if result.truncated:
        _emit_error(
            args,
            "ambiguous",
            f"too many notes match {value!r} to resolve it by name; "
            "use the note's id (pepper notes search shows it)",
            soft_wrap=True,
        )
        return None
    match, candidates = _match_by_name(value, result.items, name_of=lambda n: n.name)
    if match is not None:
        return match.id
    if candidates:
        listing = ", ".join(f"{n.name!r} ({n.id})" for n in candidates)
        _emit_error(
            args, "ambiguous", f"{value!r} matches more than one note: {listing}", soft_wrap=True
        )
    else:
        where = "in that room" if room_principal else "of yours"
        _emit_error(args, "not_found", f"no note named {value!r} {where}")
    return None


class _NoteFlagParser(argparse.ArgumentParser):
    """A ``comments`` leaf: a missing ``--note`` says it is a flag (IA §3 rule 2)."""

    def error(self, message: str) -> NoReturn:
        if "--note" in message:
            message += f" (the note is a flag here, not a positional: {self.prog} --note NAME)"
        super().error(message)


def _note_parent() -> argparse.ArgumentParser:
    """``--note NOTE``, required: the container flag of ``comments``."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--note",
        metavar="NOTE",
        required=True,
        help=_NOTE_ARG_HELP + " Always this flag, never a positional.",
    )
    return parent


def _comments_room() -> argparse.ArgumentParser:
    """``--room ROOM`` for ``comments``: scopes note-name resolution to that room's notes."""
    return _room_parent(omitted="Scopes the note name to that room's shared notes.")


def _report_comments_api_error(exc: api_client.ApiError, args: argparse.Namespace | None) -> int:
    """:func:`_report_notes_api_error` plus the comment routes' own refusals (all exit 2):
    409 for a personal note, 422 ``quote_not_found`` / ``quote_ambiguous`` / ``quote_mismatch``."""
    error: object = None
    count: object = None
    try:
        payload = json.loads(exc.body)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        detail = payload.get("detail")
        found = detail if isinstance(detail, dict) else payload
        error, count = found.get("error"), found.get("count")
    if exc.status == 422 and error == "quote_not_found":
        _emit_error(
            args,
            "validation",
            "that quote does not appear in the note; copy it exactly as it reads",
            status=422,
        )
        return 2
    if exc.status == 422 and error == "quote_ambiguous":
        _emit_error(
            args,
            "ambiguous",
            f"that quote appears {count if isinstance(count, int) else 'more than once'} "
            "times in the note; quote a longer, unique passage",
            status=422,
        )
        return 2
    if exc.status == 422 and error == "quote_mismatch":
        _emit_error(args, "validation", "the quote does not match the note text", status=422)
        return 2
    if exc.status == 409:
        _emit_error(
            args,
            "conflict",
            "personal notes cannot be commented on; copy the note into a room"
            if error == "personal_note" or not exc.detail
            else exc.detail,
            status=409,
        )
        return 2
    return _report_notes_api_error(exc, args)


def _comments_note(api: api_client.ApiClient, args: argparse.Namespace) -> str | None:
    """The note ``--note`` names. A note name resolves through ``GET /api/v1/artifacts``,
    which an agent token may call only with the room named (``?principal=``); without
    ``--room`` the server would refuse it, so say what to pass instead of reporting that."""
    if args.room is None and not _valid_uuid(args.note) and api.is_agent_token:
        _emit_error(
            args,
            "usage",
            "an agent finds a note by name only within a room: add --room ROOM, "
            "or give the note's id",
        )
        return None
    room_principal = _opt_group(api, args.room, args=args)
    return _resolve_note(api, room_principal=room_principal, value=args.note, args=args)


def cmd_comments_list(args: argparse.Namespace) -> int:
    """``pepper comments list --note N [--room R] [--json]``.

    ``--json`` is the J3 envelope: ``items`` are the threads (``message``, ``position``,
    ``detached``, ``replies``), with ``artifact_id``, ``group_id``, ``topic_id``, ``etag`` and
    ``resolved_count`` beside them. ``--all`` is a display filter of the human output only: the
    server returns every thread, and ``--json`` passes them all through.
    """

    def run(api: api_client.ApiClient) -> int:
        note_id = _comments_note(api, args)
        if note_id is None:
            return 2
        result = api.list_note_comments(note_id)
        _emit_list(
            result.threads,
            args,
            lambda: render.render_note_comments(result, show_resolved=args.all),
            artifact_id=result.artifact_id,
            group_id=result.group_id,
            topic_id=result.topic_id,
            etag=result.etag,
            resolved_count=result.resolved_count,
        )
        return 0

    return _with_api(run, _report_comments_api_error, args)


def _cmd_comments_set_resolved(args: argparse.Namespace, *, resolve: bool) -> int:
    thread_id = args.thread_id.strip()
    if not thread_id:
        _emit_error(args, "usage", "THREAD_ID cannot be empty")
        return 2

    def run(api: api_client.ApiClient) -> int:
        note_id = _comments_note(api, args)
        if note_id is None:
            return 2
        call = api.resolve_note_thread if resolve else api.reopen_note_thread
        thread = call(note_id, thread_id)

        def human() -> None:
            render.info("Resolved." if resolve else "Reopened.")
            print(sanitize_line(thread.message.id))

        _emit(thread, args, human)
        return 0

    return _with_api(run, _report_comments_api_error, args)


def cmd_comments_resolve(args: argparse.Namespace) -> int:
    """``pepper comments resolve --note N [--room R] THREAD_ID [--json]``: idempotent. A thread
    id that is not a top-level comment of the note is a 404 (exit 1, as elsewhere)."""
    return _cmd_comments_set_resolved(args, resolve=True)


def cmd_comments_reopen(args: argparse.Namespace) -> int:
    """``pepper comments reopen --note N [--room R] THREAD_ID [--json]``: idempotent."""
    return _cmd_comments_set_resolved(args, resolve=False)


def cmd_comments_create(args: argparse.Namespace) -> int:
    """``pepper comments create --note N [--room R] [--quote Q] [--reply-to ID]
    [--mention PERSON_ID ...] [MESSAGE | -] [--idempotency-key K] [--json]``.

    The server finds ``--quote`` in the note, builds the anchor and creates the note's topic on
    the first comment; the CLI sends the text through. ``--json`` prints the server's answer
    (``thread_root_id``, ``message``, ``topic_id``). Exit 2 for bad input: an empty body, a quote
    that is missing or ambiguous, a personal note, an unknown note.
    """
    for flag, value in (
        ("--idempotency-key", args.idempotency_key),
        ("--reply-to", args.reply_to),
        ("--quote", args.quote),
        *(("--mention", m) for m in args.mention or []),
    ):
        if value is not None and not value.strip():
            _emit_error(args, "usage", f"{flag} cannot be empty")
            return 2
    if args.quote is not None and args.reply_to is not None:
        _emit_error(args, "usage", "--quote and --reply-to are exclusive: a reply has no quote")
        return 2
    parts = args.message or []
    text = sys.stdin.read().strip() if parts == ["-"] else " ".join(parts).strip()
    if not text:
        _emit_error(
            args, "usage", "comment text cannot be empty (pass text, or '-' to read it from stdin)"
        )
        return 2

    def run(api: api_client.ApiClient) -> int:
        note_id = _comments_note(api, args)
        if note_id is None:
            return 2
        created = api.create_note_comment(
            note_id,
            body=text,
            quote=args.quote,
            reply_to=args.reply_to,
            mentions=args.mention or None,
            idempotency_key=args.idempotency_key
            or _default_idempotency_key(args.reply_to, note_id, text, args.mention),
        )

        def human() -> None:
            render.info("Commented.")
            print(sanitize_line(str(created.get("thread_root_id") or "")))

        _emit(created, args, human)
        return 0

    return _with_api(run, _report_comments_api_error, args)


def _note_not_found(args: argparse.Namespace | None) -> None:
    _emit_error(args, "not_found", "no such room or note, or you are not a member", status=404)


def _notes_listing(args: argparse.Namespace, *, q: str | None = None) -> int:
    """Shared body of ``notes list`` / ``notes search``: one J3 envelope, unpaged."""

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        result = api.list_artifacts(
            principal=room_principal, kind=_NOTES_KIND, q=q, label=args.label
        )
        _emit_list(
            result.items,
            args,
            lambda: render.render_note_list(result),
            truncated=result.truncated,
        )
        return 0

    return _with_api(run, _report_notes_api_error, args)


def cmd_notes_list(args: argparse.Namespace) -> int:
    """``pepper notes list [--room ROOM] [--label LABEL] [--json]``."""
    return _notes_listing(args)


def cmd_notes_search(args: argparse.Namespace) -> int:
    """``pepper notes search QUERY [--room ROOM] [--label LABEL] [--json]``."""
    query = " ".join(args.query).strip()
    if not query:
        _emit_error(args, "usage", "search text cannot be empty")
        return 2
    return _notes_listing(args, q=query)


def cmd_notes_show(args: argparse.Namespace) -> int:
    """``pepper notes show <note> [--room ROOM] [--json]``.

    Non-JSON output is the note's raw markdown body on stdout, and nothing
    else — no name/labels header — so ``show > f.md`` captures exactly the
    stored body (:func:`render.render_markdown`'s byte-exactness). ``--json``
    answers the full detail instead: name, labels, ``updated_at``, ``etag``,
    ``shared``, and the body.

    The detail read itself is viewer-scoped server-side and takes no
    ``--room``-derived principal (:meth:`api_client.ApiClient.get_artifact_detail`'s
    own docstring) — ``--room`` here only scopes *name* resolution to that
    room's notes; a bare UUID resolves the same regardless of ``--room``.
    """

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        note_id = _resolve_note(api, room_principal=room_principal, value=args.note, args=args)
        if note_id is None:
            return 2
        detail = api.get_artifact_detail(note_id)
        if detail.kind != _NOTES_KIND:
            # A raw UUID that resolves to a real artifact of some other
            # kind (an image, a link) is not a note as far as this
            # surface is concerned — the same "doesn't exist for you"
            # answer a 404 would give, not a confusing partial read.
            _note_not_found(args)
            return 2
        _emit(detail, args, lambda: render.render_markdown(detail.body or ""))
        return 0

    return _with_api(run, _report_notes_api_error, args)


def cmd_notes_links(args: argparse.Namespace) -> int:
    """``pepper notes links <note> [--room ROOM] [--json]``.

    Lists the note's outgoing ``[[wiki links]]`` with what each resolved to,
    then the notes that link to it. ``--json`` is the whole ``NoteLinks``
    shape: ``artifact_id``, ``wiki_links`` (typed) and ``backlinks``
    (passed through exactly as the server sent them).

    The read takes the same viewer-scoped ``/detail`` route as ``show``, so
    the ``--room``/UUID resolution rules are identical
    (:func:`cmd_notes_show`): ``--room`` scopes *name* resolution only. The
    same read carries the kind, for the check ``show`` and ``delete`` make: a
    file or saved link's UUID would otherwise print as a note with no links
    instead of being refused.
    """

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        note_id = _resolve_note(api, room_principal=room_principal, value=args.note, args=args)
        if note_id is None:
            return 2
        links = api.get_note_links(note_id)
        if links is None:
            # Same refusal as ``show``/``delete``: a UUID for a file or
            # saved link is "doesn't exist for you", never a note whose
            # links happen to be empty.
            _note_not_found(args)
            return 2
        _emit(links, args, lambda: render.render_note_links(links))
        return 0

    return _with_api(run, _report_notes_api_error, args)


def _stdin_is_tty() -> bool:
    """Wraps ``sys.stdin.isatty()`` so the conflict prompt's branch is
    monkeypatchable directly — pytest's own stdin capture isn't a TTY,
    same reasoning as ``window_title._stdout_is_tty``."""
    return sys.stdin.isatty()


def _read_file_or_stdin(path: str, args: argparse.Namespace | None = None) -> str | None:
    """Read a note body from ``path``, or stdin when ``path`` is ``'-'``.

    Mirrors :func:`_read_attachment`'s "read local input before any network
    call" shape, but returns decoded text — a note body is never binary —
    and no normalization: ``render.render_markdown``'s byte-exact promise
    for ``--file``/stdin means whatever is read here is exactly what gets
    sent. Prints its own error and returns ``None`` on failure — an
    unreadable path or input that isn't valid UTF-8 (``UnicodeDecodeError``
    is a ``ValueError``, not an ``OSError``) — so the caller can bail with
    exit code 2 before touching the API.
    """
    from pathlib import Path

    label = "stdin" if path == "-" else repr(path)
    try:
        if path == "-":
            return sys.stdin.read()
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _emit_error(args, "usage", f"couldn't read {label}: {exc}")
        return None


_texts_match = note_edit.texts_match
_save_conflict_copy = note_edit.save_conflict_copy


def _print_note_diff(current_body: str, mine: str) -> None:
    """The conflict diff, straight to stderr (not ``render.error``: Rich would misread a
    note's literal ``[``/``]``). See :func:`note_edit.note_diff`."""
    sys.stderr.write(note_edit.note_diff(current_body, mine))


def _notes_editor_refused(args: argparse.Namespace) -> bool:
    """True (after the J8 usage error) when JSON mode would need to open ``$EDITOR`` (J2)."""
    if _json_mode(args):
        _emit_error(args, "usage", "JSON mode does not open an editor; pass --file PATH (or -)")
        return True
    return False


def _note_picture_warnings(
    api: api_client.ApiClient,
    body: str | None,
    *,
    room_principal: str | None,
    room_label: str | None,
) -> list[note_warnings.NoteWarning]:
    """Each picture reference in a saved note that readers won't see (#318).

    The text checks come from :func:`note_warnings.scan`. A room note also
    asks the server about each picture link, owner-scoped to the room: a 404
    means the picture is saved somewhere else (usually your own notes), so
    the room's other members see a broken image. A check the server can't
    answer becomes an ``unchecked`` warning; the note is already saved, so
    nothing here fails the command.
    """
    if not body:
        return []
    found = note_warnings.scan(body)
    warnings = list(found.warnings)
    if room_principal is None:
        return warnings
    for picture_id in found.picture_ids:
        try:
            api.get_image_details(picture_id, principal=room_principal)
        except api_client.ApiError as exc:
            if exc.status == 404:
                warnings.append(note_warnings.not_in_room(picture_id, room_label))
            else:
                warnings.append(note_warnings.unchecked(picture_id))
        except (httpx.RequestError, ValueError, KeyError, TypeError):
            # A transport failure, or a 200 that isn't the details shape (a proxy page,
            # say): the note is saved, so this stays a warning rather than a crash.
            warnings.append(note_warnings.unchecked(picture_id))
    return warnings


def _emit_saved_note(
    result: object,
    args: argparse.Namespace,
    message: str,
    warnings: list[note_warnings.NoteWarning],
    *,
    human_extra: Callable[[], None] | None = None,
) -> None:
    """Answer a saved note: under ``--json`` the note plus a ``warnings`` list
    (empty when there is nothing to say), else the info line, anything
    ``human_extra`` prints, and one ``warning:`` line per warning on stderr."""
    if _json_mode(args):
        plain = _to_plain(result)
        doc = dict(plain) if isinstance(plain, dict) else {"result": plain}
        doc["warnings"] = [_to_plain(w) for w in warnings]
        _write_json(doc)
        return
    render.info(message)
    if human_extra is not None:
        human_extra()
    for warning in warnings:
        render.warning(warning.message)


def _read_note_images(args: argparse.Namespace) -> list[tuple[str, bytearray, str]] | None:
    """Read every ``--image`` file before any network call: ``(filename, bytes, mime)``.

    Refuses (``None``, exit 2) a file that can't be read, is empty, is far over the upload
    limit, or isn't a picture a note can show, so a typo never leaves half the pictures
    uploaded and the note unwritten. The count and aggregate budgets (#554) are
    refused here too, before a single upload starts: the count from the argument
    list alone, the aggregate projected from each opened handle's size and then
    enforced on the bytes actually read (#555).
    """
    from pathlib import Path

    image_args = getattr(args, "image", None) or []
    if len(image_args) > _MAX_NOTE_IMAGES:
        _emit_error(
            args,
            "usage",
            f"too many --image files ({len(image_args)}) for one note; at most {_MAX_NOTE_IMAGES}",
        )
        return None
    out: list[tuple[str, bytearray, str]] = []
    seen: set[str] = set()
    total = 0
    for raw in image_args:
        path = Path(raw)
        mime = artifacts_view.guess_mime(path.name)
        if artifacts_view.note_image_markdown("x", mime) is None:
            _emit_error(
                args,
                "usage",
                f"{raw!r} isn't a picture a note can show (PNG, JPEG, GIF, WebP, AVIF, BMP or SVG)",
            )
            return None
        if path.name.casefold() in seen:
            _emit_error(args, "usage", f"two --image files are named {path.name!r}")
            return None
        try:
            with path.open("rb") as handle:
                size = os.fstat(handle.fileno()).st_size
                if size > _UPLOAD_READ_LIMIT:
                    _emit_error(args, "usage", f"{raw!r} is far over the upload limit")
                    return None
                if total + size > _UPLOAD_AGGREGATE_LIMIT:
                    _emit_error(
                        args,
                        "usage",
                        f"the --image files together are at least {total + size} bytes, "
                        f"over the {_UPLOAD_AGGREGATE_LIMIT} byte aggregate limit",
                    )
                    return None
                try:
                    content = _read_bounded(
                        handle, min(_UPLOAD_READ_LIMIT, _UPLOAD_AGGREGATE_LIMIT - total)
                    )
                except _UploadTooLarge as exc:
                    _emit_error(
                        args,
                        "usage",
                        f"the --image files together are at least {total + exc.size} bytes, "
                        f"over the {_UPLOAD_AGGREGATE_LIMIT} byte aggregate limit",
                    )
                    return None
        except OSError as exc:
            _emit_error(args, "usage", f"couldn't read {raw!r}: {exc.strerror or exc}")
            return None
        if not content:
            _emit_error(args, "usage", f"{raw!r} is empty")
            return None
        seen.add(path.name.casefold())
        total += len(content)
        out.append((path.name, content, mime))
    return out


def _upload_note_images(
    api: api_client.ApiClient,
    images: list[tuple[str, bytearray, str]],
    *,
    principal: str | None,
    args: argparse.Namespace,
) -> list[note_images.Uploaded]:
    """Upload each ``--image`` file to the note's own place (the room, with ``--room``)."""
    uploads: list[note_images.Uploaded] = []
    for filename, content, mime in images:
        try:
            result = api.upload_artifact(
                filename=filename, content=content, content_type=mime, principal=principal
            )
        except (api_client.ApiError, httpx.RequestError):
            # The ones already uploaded would otherwise be left with no word of them.
            _report_orphaned_uploads(uploads, args)
            raise
        uploads.append(note_images.Uploaded(filename=filename, artifact_id=str(result["id"])))
    return uploads


def _report_orphaned_uploads(uploads: list[note_images.Uploaded], args: argparse.Namespace) -> None:
    """Name the pictures a failed save already uploaded, so they can be reused or deleted.

    In JSON mode they go into the error object the failure is about to print (an
    ``uploaded`` list), so stderr stays one J8 line; otherwise one info line each.
    """
    if not uploads:
        return
    if _json_mode(args):
        args.uploaded_pictures = [
            {"file": u.filename, "id": u.artifact_id, "markdown": f"![]({u.link})"} for u in uploads
        ]
        return
    for upload in uploads:
        render.info(
            f"{upload.filename} was uploaded before the save failed: {upload.link}",
            soft_wrap=True,
        )


def _apply_note_images(
    body: str, uploads: list[note_images.Uploaded], args: argparse.Namespace
) -> str:
    """``body`` with its references to ``uploads`` rewritten, and any unnamed one appended."""
    if not uploads:
        return body
    done = note_images.rewrite(body, uploads)
    if not _json_mode(args):
        for upload in uploads:
            if upload not in done.unreferenced:
                render.info(f"Uploaded {upload.filename!r} and linked it.", soft_wrap=True)
        for upload in done.unreferenced:
            render.info(
                f"Uploaded {upload.filename!r}; the note never named it, so it is added at "
                "the end.",
                soft_wrap=True,
            )
    return note_images.append_unreferenced(done.body, done.unreferenced)


def _with_note_images(result: object, uploads: list[note_images.Uploaded]) -> object:
    """The ``--json`` answer: the note, plus ``images`` when ``--image`` uploaded any."""
    if not uploads:
        return result
    plain = _to_plain(result)
    if not isinstance(plain, dict):
        return result
    return {
        **plain,
        "images": [
            {"file": u.filename, "id": u.artifact_id, "markdown": f"![]({u.link})"} for u in uploads
        ],
    }


def cmd_notes_create(args: argparse.Namespace) -> int:
    """``pepper notes create <name> [--room ROOM] [--file PATH|-] [--json]``.

    Body comes from ``$EDITOR`` by default, or from ``--file`` (a path, or
    ``-`` for stdin) read up front, before any network call — same shape as
    ``messages post --attach``. ``--room`` is resolved before the editor
    opens, so a bad room name fails before the user writes anything. Under
    ``--json`` there is no editor (J2): without ``--file`` it is a usage
    error. ``--json`` answers the created note.

    Exit codes: 0 ok · 1 auth/API/transport/membership-seam-down · 2 bad
    input (empty body, aborted editor, unreadable ``--file``).
    """
    file_body: str | None = None
    if args.file is not None:
        file_body = _read_file_or_stdin(args.file, args)
        if file_body is None:
            return 2
    elif _notes_editor_refused(args):
        return 2
    images = _read_note_images(args)
    if images is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        if file_body is not None:
            body = file_body
        else:
            edited = _open_in_editor("")
            if edited is None:
                return 2
            body = edited
        if not body.strip():
            _emit_error(args, "usage", "note body is empty — aborting")
            return 2
        uploads = _upload_note_images(api, images, principal=room_principal, args=args)
        body = _apply_note_images(body, uploads, args)
        try:
            result = api.create_artifact(name=args.name, body=body, principal=room_principal)
        except (api_client.ApiError, httpx.RequestError):
            _report_orphaned_uploads(uploads, args)
            raise
        warnings = _note_picture_warnings(
            api, body, room_principal=room_principal, room_label=args.room
        )
        _emit_saved_note(
            _with_note_images(result, uploads),
            args,
            f"Created {result.name!r}.",
            warnings,
            human_extra=lambda: print(sanitize_line(result.id)),
        )
        return 0

    return _with_api(run, _report_notes_api_error, args)


def _edit_conflict_json(
    args: argparse.Namespace, name: str, etag: str | None, text: str | None
) -> int:
    """JSON-mode answer to a stale ``If-Match``: one J8 ``conflict`` line, exit 1.

    No diff and no prompt (J2); the user's text is still saved beside the cwd and the
    path named, so a script can recover it.
    """
    saved, save_error = _save_conflict_copy(name, etag, text) if text is not None else (None, None)
    if saved:
        suffix = f" — your text is saved at {saved}"
    elif save_error:
        suffix = f" — {save_error}"
    else:
        suffix = ""
    _emit_error(args, "conflict", f"that note has changed since you read it{suffix}", status=412)
    return 1


def cmd_notes_edit(args: argparse.Namespace) -> int:
    """``pepper notes edit <note> [--room ROOM] [--file PATH|-] [--name NAME]
    [--if-match ETAG | --force] [--json]``.

    Fetches the note's current detail first: it seeds ``$EDITOR`` with the
    current body (skipped when ``--file``/stdin supplies one directly) and
    is the "fresh show" the default ``If-Match`` comes from — the same
    read serves both, so ``--file`` gets a precondition just as current as
    the editor path's. Sends no ``body`` when the text is unchanged —
    byte-identical for ``--file``/stdin, or up to one trailing newline for
    ``$EDITOR`` (:func:`_texts_match`) — and sends nothing at all when no
    ``--rename`` was given either. An empty result aborts with exit 2,
    matching the server's own blank-body refusal, before any network call.

    A stale ``If-Match`` raises :class:`api_client.ArtifactConflictError`
    (412): the user's text is saved to
    ``./<note-slug>.<short-etag>.mine.md``, a unified diff from the
    server's current body to that text is printed, and then — on a TTY —
    the user picks ``[r]e-open`` the editor (seeded with their own text,
    the new etag becomes the precondition), ``[o]verwrite`` (resend the
    same text against the new etag), or ``[q]uit``. Off a TTY, or on any
    other answer, this exits 1 with the saved path already printed. A
    rename-only edit has no text of the user's to save, diff, or re-open,
    so its conflict offers only ``[o]verwrite`` (resend the rename alone,
    never the body) or ``[q]uit``.

    Under ``--json`` there is no editor and no prompt (J2): without
    ``--file`` it is a usage error, a conflict is one J8 ``conflict`` line
    (exit 1), and success answers the updated note — or, when nothing
    changed, the note as it stands.

    Exit codes: 0 ok · 1 auth/API/transport/membership-seam-down/conflict
    left unresolved · 2 bad input (no such note, empty body, aborted
    editor, unreadable ``--file``).
    """
    file_body: str | None = None
    if args.file is not None:
        file_body = _read_file_or_stdin(args.file, args)
        if file_body is None:
            return 2
    elif _notes_editor_refused(args):
        return 2
    images = _read_note_images(args)
    if images is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        note_id = _resolve_note(api, room_principal=room_principal, value=args.note, args=args)
        if note_id is None:
            return 2
        current = api.get_artifact_detail(note_id)
        if current.kind != _NOTES_KIND:
            _note_not_found(args)
            return 2
        if images and current.shared and room_principal is None:
            # A room's note read by its id: without --room the pictures would
            # be saved in the editor's own files, which the room can't show.
            _emit_error(
                args,
                "usage",
                "this is a room's note; pass --room ROOM so its pictures are saved in that room",
            )
            return 2

        if file_body is not None:
            new_body = file_body
        else:
            edited = _open_in_editor(current.body or "")
            if edited is None:
                return 2
            new_body = edited
        uploads = _upload_note_images(api, images, principal=room_principal, args=args)
        new_body = _apply_note_images(new_body, uploads, args)

        # The trailing-newline tolerance is for editors that append one
        # on save; ``--file``/stdin is byte-exact (the ``show > f.md``
        # round trip), so a one-newline change there is a real change.
        if file_body is not None:
            unchanged = new_body == (current.body or "")
        else:
            unchanged = _texts_match(current.body or "", new_body)
        rename = args.name if args.name and args.name != current.name else None
        if unchanged and rename is None:
            warnings = _note_picture_warnings(
                api, current.body, room_principal=room_principal, room_label=args.room
            )
            _emit_saved_note(current, args, "Nothing to change.", warnings)
            return 0
        body_to_send = None if unchanged else new_body
        if body_to_send is not None and not body_to_send.strip():
            _emit_error(args, "usage", "note body is empty — aborting")
            return 2
        if args.force:
            if_match: str | None = None
        elif args.if_match:
            if_match = args.if_match
        else:
            if_match = current.etag

        while True:
            try:
                updated = api.edit_artifact(
                    note_id,
                    name=rename,
                    body=body_to_send,
                    principal=room_principal,
                    if_match=if_match,
                )
            except api_client.ArtifactConflictError as exc:
                if _json_mode(args):
                    return _edit_conflict_json(args, current.name, exc.current_etag, body_to_send)
                if body_to_send is None:
                    # Rename only: the user wrote no text, so there is
                    # nothing to save or diff, and nothing to re-open —
                    # overwriting resends the rename alone and leaves
                    # the other writer's body as it is.
                    render.error("that note has changed since you read it")
                    if not _stdin_is_tty():
                        return 1
                    choice = _prompt("[o]verwrite the name, or [q]uit? ").lower()
                    if choice in ("o", "overwrite"):
                        if_match = exc.current_etag
                        continue
                    render.info("Aborted.")
                    return 1
                saved_path, save_error = _save_conflict_copy(
                    current.name, exc.current_etag, new_body
                )
                if save_error is not None:
                    render.error(save_error)
                _print_note_diff(exc.current_body or "", new_body)
                if saved_path is not None:
                    render.error(
                        f"that note has changed — your text is saved at {saved_path}",
                        soft_wrap=True,
                    )
                else:
                    render.error("that note has changed — your text is in the diff above")
                if not _stdin_is_tty():
                    return 1
                choice = _prompt("[r]e-open the editor, [o]verwrite, or [q]uit? ").lower()
                if choice in ("o", "overwrite"):
                    if_match = exc.current_etag
                    continue
                if choice in ("r", "reopen", "re-open"):
                    reopened = _open_in_editor(new_body)
                    if reopened is None:
                        return 2
                    if not reopened.strip():
                        render.error("note body is empty — aborting")
                        return 2
                    new_body = reopened
                    body_to_send = new_body
                    if_match = exc.current_etag
                    continue
                render.info("Aborted.")
                return 1
            except (api_client.ApiError, httpx.RequestError):
                _report_orphaned_uploads(uploads, args)
                raise
            else:
                break
        # The saved note's own body: after a lost race the text may be another writer's.
        saved_body = updated.body
        if saved_body is None:
            saved_body = body_to_send if body_to_send is not None else current.body
        warnings = _note_picture_warnings(
            api, saved_body, room_principal=room_principal, room_label=args.room
        )
        _emit_saved_note(
            _with_note_images(updated, uploads), args, f"Updated {updated.name!r}.", warnings
        )
        return 0

    return _with_api(run, _report_notes_api_error, args)


_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
#: A picture's link: its id, its ``/artifacts/<id>/raw`` path (with or without the site), or
#: either in angle brackets. Matched whole, so nothing but the link can pick the picture.
_PICTURE_LINK = re.compile(rf"<?(?:(?:https?://[^/\s]+)?/artifacts/)?({_UUID})(?:/raw)?>?")
#: A note's picture line: the link is the target in the parentheses, never the description.
#: The title forms are the ones ``note_images.rewrite`` preserves: double-quoted (with
#: escapes), single-quoted or parenthesised, each separated from the link by whitespace.
_PICTURE_TITLE = r"(?:\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|\((?:\\.|[^()\\\n])*\))"
_PICTURE_LINE = re.compile(rf"!\[(?:\\.|[^\]\\\n])*\]\(\s*(\S+?)(?:\s+{_PICTURE_TITLE})?\s*\)")

#: The detail fields in display order: the API's name, the label shown, the ``set`` flag.
_PICTURE_FIELDS = (
    ("alt_text", "Alt text", "alt"),
    ("title", "Title", "title"),
    ("caption", "Caption", "caption"),
    ("long_description", "Description", "description"),
)


def _picture_id(args: argparse.Namespace) -> str | None:
    """The picture id in ``args.picture``: a bare id, a ``/artifacts/<id>/raw`` path or a
    note's picture line. ``None`` (after a usage error) when there is no id in it."""
    value = args.picture.strip()
    line = _PICTURE_LINE.fullmatch(value)
    if line is not None:
        value = line.group(1)
    match = _PICTURE_LINK.fullmatch(value)
    if match is None:
        _emit_error(
            args,
            "usage",
            "PICTURE must be a picture's id or its ![](/artifacts/<id>/raw) line",
        )
        return None
    return match.group(1).lower()


def _report_picture_error(exc: api_client.ApiError, args: argparse.Namespace | None) -> int:
    """404 is one answer for a missing picture, one saved somewhere else, a room you are not
    in and an artifact that isn't a picture; say all of it, and point at --room."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "no such picture here: check the id, and pass --room for a picture in a room's note",
            status=404,
        )
        return 2
    return _report_notes_api_error(exc, args)


def _render_image_details(details: api_client.ImageDetails) -> None:
    for key, label, _flag in _PICTURE_FIELDS:
        value = getattr(details, key)
        if not value:
            print(f"{label}: (not set)")
            continue
        by = " (suggested by Pepper)" if details.sources.get(key) == "model" else ""
        print(f"{label}{by}: {sanitize_line(value)}")


def cmd_notes_image_show(args: argparse.Namespace) -> int:
    """``pepper notes image PICTURE [--room ROOM] [--json]``: a picture's details.

    Exit codes: 0 ok · 1 auth/API/transport · 2 bad input (not a picture id, or no such
    picture here).
    """
    picture_id = _picture_id(args)
    if picture_id is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        try:
            details = api.get_image_details(picture_id, principal=room_principal)
        except api_client.ApiError as exc:
            return _report_picture_error(exc, args)
        _emit(details, args, lambda: _render_image_details(details))
        return 0

    return _with_api(run, _report_notes_api_error, args)


def cmd_notes_image_set(args: argparse.Namespace) -> int:
    """``pepper notes image-set PICTURE [--room ROOM] [--alt T] [--title T] [--caption T]
    [--description T] [--json]``: set the details given, leave the rest.

    An empty value (``--caption ""``) clears that detail. Answers the picture's details as
    they now stand. Exit codes as for ``image``, plus 2 when no detail flag is given.
    """
    values = {key: getattr(args, flag) for key, _label, flag in _PICTURE_FIELDS}
    if all(value is None for value in values.values()):
        _emit_error(args, "usage", "give at least one of --alt, --title, --caption, --description")
        return 2
    picture_id = _picture_id(args)
    if picture_id is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        try:
            details = api.put_image_details(picture_id, principal=room_principal, **values)
        except api_client.ApiError as exc:
            return _report_picture_error(exc, args)

        def human() -> None:
            render.info("Saved the picture's details.")
            _render_image_details(details)

        _emit(details, args, human)
        return 0

    return _with_api(run, _report_notes_api_error, args)


def cmd_notes_image_suggest(args: argparse.Namespace) -> int:
    """``pepper notes image-suggest PICTURE [--room ROOM] [--all] [--json]``.

    Asks Pepper to write suggestions for the details nobody has set (``--all``: every
    detail). The suggestions arrive in the background; ``image`` reads them. A 404 also
    covers an account without picture suggestions.

    Exit codes: 0 ok · 1 auth/API/transport, the usage limit, or suggestions unavailable ·
    2 bad input.
    """
    picture_id = _picture_id(args)
    if picture_id is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        try:
            result = api.suggest_image_details(
                picture_id, principal=room_principal, replace_all=args.replace_all
            )
        except api_client.ApiError as exc:
            if exc.status == 404:
                _emit_error(
                    args,
                    "not_found",
                    "no such picture here (pass --room for a picture in a room's note), or "
                    "picture suggestions aren't available for your account",
                    status=404,
                )
                return 2
            return _report_api_error(exc, args)
        room_flag = f" --room {shlex.quote(args.room)}" if args.room else ""
        show = f"pepper notes image {picture_id}{room_flag}"

        def human() -> None:
            if result.started:
                render.info(
                    f"Pepper is writing suggestions. Run '{show}' in a minute to see them.",
                    soft_wrap=True,
                )
            else:
                render.info(
                    "Nothing new to suggest: the details are already set, or Pepper is "
                    "already writing them. Add --all to replace set details. See them with:",
                    soft_wrap=True,
                )
                print(show)

        _emit(result, args, human)
        return 0

    return _with_api(run, _report_notes_api_error, args)


def cmd_notes_delete(args: argparse.Namespace) -> int:
    """``pepper notes delete <note> [--room ROOM] [--yes] [--json]``.

    Confirms before deleting unless ``--yes`` (JSON mode never prompts, so it
    needs ``--yes``). The delete itself
    (``POST /api/v1/apps/notes/actions/delete``) is a soft delete — any
    room member may delete a room note — recorded with the acting
    user; there is no ``pepper notes restore`` yet, so this is the
    only undo there is until the retention window closes. ``--json``
    answers ``{"ok": true, "id": ...}``.

    Reads the detail first, for the same kind check ``show``/``edit`` make:
    the delete action itself deletes any artifact kind, so a raw UUID of an
    image or a link must be refused here, not passed through. The detail
    read is viewer-scoped, so it can succeed where the owner-scoped delete
    still refuses — a ``--room`` with the UUID of one of your own notes, or
    a note deleted between the read and the delete. The action answers
    those with 422 ("isn't in your collection"), which this maps to the
    same uniform missing-note answer as a 404; nothing else the CLI sends
    (a well-formed UUID) can draw a 422.

    Exit codes: 0 ok · 1 auth/API/transport/membership-seam-down · 2 bad
    input (no such note, or not a note).
    """

    def run(api: api_client.ApiClient) -> int:
        room_principal = _opt_group(api, args.room, args=args)
        note_id = _resolve_note(api, room_principal=room_principal, value=args.note, args=args)
        if note_id is None:
            return 2
        detail = api.get_artifact_detail(note_id)
        if detail.kind != _NOTES_KIND:
            _note_not_found(args)
            return 2
        if (
            code := _confirm_destructive(
                args, f"Delete {detail.name!r}? This cannot be undone.", yes=args.yes
            )
        ) is not None:
            return code
        try:
            name = api.delete_artifact(note_id, principal=room_principal)
        except api_client.ApiError as exc:
            if exc.status != 422:
                raise
            _note_not_found(args)
            return 2
        _emit(
            _mutation_result(None, note_id),
            args,
            lambda: render.info(f"Deleted {name!r}."),
        )
        return 0

    return _with_api(run, _report_notes_api_error, args)


def _add_blog_kind_flags(parser: argparse.ArgumentParser) -> None:
    """``--page`` / ``--post``: what the note goes out as, saved to its stage (the server
    refuses ``page`` unless the room's ``blog-pages`` rollout is on). Fixed at first publish."""
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument(
        "--page",
        dest="kind",
        action="store_const",
        const="page",
        help=(
            "Publish it as a page: an address with no date, a place in the blog's navigation, "
            "and never in the feeds. Saved to the stage; first publish only."
        ),
    )
    kind.add_argument(
        "--post",
        dest="kind",
        action="store_const",
        const="post",
        help="Publish it as a dated post (the default), undoing a saved --page.",
    )


def _blog_kind_kept(check: dict[str, Any], args: argparse.Namespace) -> bool:
    """False, after a usage error, when ``--page``/``--post`` asks a published note to change
    kind: a post stays a post and a page a page."""
    wanted = getattr(args, "kind", None)
    # A server that names no kind has only posts.
    published = check.get("kind") or "post"
    if wanted is None or not check.get("republish") or published == wanted:
        return True
    _emit_error(
        args,
        "usage",
        f"this note is published as a {published}; it keeps that kind on a republish",
    )
    return False


def _blog_kind_differs(check: dict[str, Any], kind: str | None, args: argparse.Namespace) -> bool:
    """True, after a conflict error, when a first publish asked for ``kind`` but the check read
    back from the stage says otherwise (another owner changed it, or the server did not save
    it). The kind is fixed at first publish, so nothing goes out on a mismatch."""
    if kind is None or check.get("republish") or check.get("kind") == kind:
        return False
    _emit_error(
        args,
        "conflict",
        f"the saved stage does not say {kind}; nothing was published or scheduled. Run it again.",
        status=409,
    )
    return True


def _report_blog_api_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """One line for the statuses ``blog stage``/``blog publish`` meet.

    401 is the person's token: an agent token is refused with it by everything but ``blog stage``
    (and by that on a server that predates it), so the line says so. 404 is the server's "no such
    room or note, or you are not a member" and also its "publishing is not available yet", so the
    server's own words are shown (exit 2).
    A 422 from request validation carries a list instead of a string; its first message is
    shown. Everything else (403 not an owner, 409 changed since the check or not acknowledged,
    400 for a bad slug or summary) is the generic ``Server returned N: detail`` (exit 1).
    """
    if exc.status == 401:
        _emit_error(
            args,
            "auth",
            "Authentication failed (401). Blog commands need your own token, not an agent's "
            "(an agent can only save a post's details with 'blog stage'); "
            "run 'pepper login' to refresh it.",
            status=401,
        )
        return 1
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            exc.detail or "no such room or note, or you are not a member",
            status=404,
        )
        return 2
    if exc.status == 422 and not exc.detail:
        try:
            body = json.loads(exc.body)
            first = body["detail"][0]
            message = f"{first['msg']} ({'.'.join(str(p) for p in first['loc'])})"
        except (ValueError, KeyError, IndexError, TypeError):
            message = ""
        _emit_error(
            args,
            "validation",
            f"Server returned 422: {message}" if message else "Server returned 422.",
            status=422,
        )
        return 1
    return _report_api_error(exc, args)


def _blog_note(api: api_client.ApiClient, args: argparse.Namespace) -> tuple[str, str] | None:
    """The room's id and the note's id for a blog command; ``None`` once a name did not resolve."""
    group_id = _need_group(api, args.room, args=args)
    note_id = _resolve_note(api, room_principal=group_id, value=args.note, args=args)
    if note_id is None:
        return None
    return group_id, note_id


def _print_blog_stage(stage: dict[str, Any], args: argparse.Namespace) -> None:
    """The saved stage as text, or the server's stage unchanged under ``--json``."""

    def human() -> None:
        for line in blog_view.stage_lines(stage):
            render.out_text(line, soft_wrap=True)

    _emit(stage, args, human)


def cmd_blog_stage(args: argparse.Namespace) -> int:
    """``pepper blog stage --room ROOM NOTE [--slug S] [--summary T] [--page | --post] [--at TIME]
    [--yes] [--json]``.

    No flags: ``GET .../stage``, which carries the publish check, and print the check followed by
    the saved stage (a read; nothing changes). With flags: the same read, the check shown on
    stderr, then ``PATCH .../stage`` with only the flags given. ``--at`` is sent exactly as typed;
    the server parses it. Scheduling is a public act, so ``--at`` first saves any slug, summary or
    kind given, shows the check and the address and summary the post will get on that day (the stage
    read with ``publish_at``), stops on a refused check (exit 1, no time saved), asks y/N
    (``--yes`` skips it; required off a terminal and under ``--json``) and sends
    ``acknowledge: true`` only after that yes. A declined question exits 0 with ``Aborted.``.
    Exit 0 ok, 1 auth/API (409 refusal, 422 bad time), 2 bad input.
    """
    changes: dict[str, Any] = {}
    if args.slug is not None:
        changes["slug"] = args.slug
    if args.summary is not None:
        changes["summary"] = args.summary
    if args.picture_idea is not None:
        changes["picture_idea"] = args.picture_idea
    if args.kind is not None:
        changes["kind"] = args.kind
    if args.at is not None:
        changes["publish_at"] = args.at

    def run(api: api_client.ApiClient) -> int:
        if api.is_agent_token and (args.at is not None or args.kind is not None):
            # The server refuses these to an agent, but only after --at has saved the words below.
            _emit_error(
                args,
                "usage",
                "an agent cannot use --at, --page or --post: a room owner schedules a post and "
                "chooses its kind. Nothing was saved.",
            )
            return 2
        target = _blog_note(api, args)
        if target is None:
            return 2
        # With --at the stage is read below, after any slug or summary is saved, at that time; with
        # --page/--post it is read first too, so a published note of the other kind is refused
        # before anything is saved.
        read_first = args.at is None or args.kind is not None
        stage: dict[str, Any] = api.get_blog_stage(*target) if read_first else {}
        check = stage.get("check")
        if args.kind is not None and not _blog_kind_kept(
            check if isinstance(check, dict) else {}, args
        ):
            return 2
        if not changes:
            if _json_mode(args):
                _emit(stage, args, lambda: None)
                return 0
            if isinstance(check, dict):
                for line in blog_view.check_lines(check, with_address=False):
                    render.out_text(line, soft_wrap=True)
            _print_blog_stage(stage, args)
            return 0
        if args.at is not None:
            # Slug, summary and kind first, then the stage read at that time, so the address and
            # summary shown before the question are the server's for what is being scheduled.
            words = {
                k: v for k, v in changes.items() if k in ("slug", "summary", "picture_idea", "kind")
            }
            if words:
                api.update_blog_stage(*target, words)
            stage = api.get_blog_stage(*target, publish_at=args.at)
            check = stage.get("check")
        if isinstance(check, dict) and not _json_mode(args):
            for line in blog_view.check_lines(check, with_address=False):
                render.info(line, soft_wrap=True)
            if args.at is not None:
                for line in blog_view.stage_lines(stage, with_schedule=False):
                    render.info(line, soft_wrap=True)
        if args.at is not None:
            if isinstance(check, dict) and check.get("refusal"):
                _emit_error(args, "conflict", str(check["refusal"]), status=409)
                return 1
            shown: dict[str, Any] = check if isinstance(check, dict) else {}
            if not _blog_kind_kept(shown, args):
                return 2
            if _blog_kind_differs(shown, args.kind, args):
                return 1
            # The kind the preview showed is sent with the time, so a stage another owner changes
            # while the question is open cannot schedule the other kind.
            if not shown.get("republish") and shown.get("kind") in ("post", "page"):
                changes["kind"] = shown["kind"]
            if (
                code := _confirm_destructive(
                    args,
                    f"Schedule this {_blog_kind_word(stage)} to go public at that time?",
                    yes=args.yes,
                    refusal="scheduling a public post; pass --yes to schedule without a prompt",
                )
            ) is not None:
                return code
            changes["acknowledge"] = True
            # What an agent saved is scheduled only with the check that showed it. Sent only when
            # there is some, so a server that does not know the field is never sent it.
            if shown.get("agent_saved") and isinstance(shown.get("source"), str):
                changes["source"] = shown["source"]
        _print_blog_stage(api.update_blog_stage(*target, changes), args)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def cmd_blog_unschedule(args: argparse.Namespace) -> int:
    """``pepper blog unschedule --room ROOM NOTE``: ``PATCH .../stage`` ``{"publish_at": null}``."""

    def run(api: api_client.ApiClient) -> int:
        target = _blog_note(api, args)
        if target is None:
            return 2
        _print_blog_stage(api.update_blog_stage(*target, {"publish_at": None}), args)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def cmd_blog_unstage(args: argparse.Namespace) -> int:
    """``pepper blog unstage --room ROOM NOTE``: ``DELETE .../stage``."""

    def run(api: api_client.ApiClient) -> int:
        target = _blog_note(api, args)
        if target is None:
            return 2
        api.delete_blog_stage(*target)

        def human() -> None:
            render.out_text("Stage removed.", soft_wrap=True)

        _emit({"removed": True}, args, human)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def cmd_blog_publish(args: argparse.Namespace) -> int:
    """``pepper blog publish --room ROOM NOTE [--slug NAME] [--summary TEXT] [--page | --post]
    [--yes] [--json]``.

    Runs the check, shows it (on stderr, so stdout stays the result), asks y/N, then publishes
    with the ``source`` the check returned, so what goes public is what the person just read.
    ``--slug`` / ``--summary`` are saved to the stage before the preview, so the address and
    summary shown are the server's for those values and the ones the publish uses (a declined
    question leaves them saved). The stage's slug and summary that were shown are sent with the
    publish. ``--slug`` on a published post exits 2: its address is kept. ``--page``/``--post`` is
    saved to the stage like ``--slug``, and the kind the check then shows is sent with a first
    publish; asking a published note to change kind exits 2.
    ``--yes`` skips the question; without a terminal, or under ``--json``, it is required.
    ``acknowledge: true`` is sent only after that confirmation (a question answered yes, or
    ``--yes``), whether or not the check had findings; the server decides when it matters. A
    check the server marks refused is shown and the command stops without publishing. A declined
    question exits 0 with ``Aborted.``, like ``notes delete``. ``--json`` prints the server's
    publish answer unchanged. Exit 0 ok, 1 auth/API (409 when the note changed since the check),
    2 bad input (no such room or note, no ``--yes`` where it is needed).
    """

    def run(api: api_client.ApiClient) -> int:
        if api.is_agent_token:
            # Refused before the stage is touched: the words below are saved first, and an agent
            # may save those.
            _emit_error(
                args,
                "usage",
                "an agent cannot publish: a room owner publishes on their own login. "
                "Nothing was saved.",
            )
            return 2
        target = _blog_note(api, args)
        if target is None:
            return 2
        stage = api.get_blog_stage(*target, published_at=args.published_at)
        check = stage.get("check")
        if not isinstance(check, dict):
            _emit_error(args, "server", "the server's stage carried no check to publish")
            return 1
        if args.slug is not None and check.get("republish"):
            _emit_error(
                args,
                "usage",
                "a published post keeps its address; --slug applies to a first publish only",
            )
            return 2
        if not _blog_kind_kept(check, args):
            return 2
        # A republish keeps its kind (checked just above), so nothing about the kind is saved.
        kind = None if check.get("republish") else args.kind
        changes = {
            key: value
            for key, value in (
                ("slug", args.slug),
                ("summary", args.summary),
                ("picture_idea", args.picture_idea),
                ("kind", kind),
            )
            if value is not None
        }
        if changes:
            # Saved to the stage first, so the preview below is the server's own address and
            # summary for these values, and the publish then uses exactly what was shown.
            api.update_blog_stage(*target, changes)
            # Read back with the backdate, if any, so the address shown is the one it will get.
            stage = api.get_blog_stage(*target, published_at=args.published_at)
            check = stage.get("check")
            if not isinstance(check, dict):
                _emit_error(args, "server", "the server's stage carried no check to publish")
                return 1
            # Published meanwhile (by another owner, or its schedule) as the other kind: stop.
            if not _blog_kind_kept(check, args):
                return 2
        if not _json_mode(args):
            for line in blog_view.check_lines(check, with_address=False):
                render.info(line, soft_wrap=True)
            for line in blog_view.stage_lines(stage):
                render.info(line, soft_wrap=True)
        if check.get("refusal"):
            _emit_error(args, "conflict", str(check["refusal"]), status=409)
            return 1
        if _blog_kind_differs(check, kind, args):
            return 1
        source = check.get("source")
        if not isinstance(source, str) or not source:
            _emit_error(args, "server", "the server's check carried no source to publish")
            return 1
        title = sanitize_line(str(check.get("title") or "this note"))
        verb = "Republish" if check.get("republish") else "Publish"
        what = "as a page " if check.get("kind") == "page" else ""
        if (
            code := _confirm_destructive(
                args,
                f"{verb} {title!r} {what}to the blog? Anyone who can read the blog will see it.",
                yes=args.yes,
                refusal="publishing is public; pass --yes to publish without a prompt",
            )
        ) is not None:
            return code
        # The slug and summary shown go with the publish, so a stage another owner changes while
        # the question is open cannot change what goes public. A republish keeps its address.
        # With nothing saved, what was shown is the server's own default (the name at the end of
        # its address, the check's summary), and that is what is sent.
        shown_slug: str | None = None
        # The kind the check showed goes with a first publish too (a republish keeps its own).
        shown_kind = check.get("kind") if check.get("kind") in ("post", "page") else None
        if not check.get("republish"):
            saved_slug = stage.get("slug")
            address = stage.get("address")
            if isinstance(saved_slug, str) and saved_slug:
                shown_slug = saved_slug
            elif isinstance(address, str) and address:
                shown_slug = address.rsplit("/", 1)[-1]
        saved_summary = stage.get("summary")
        shown_summary = (
            saved_summary if isinstance(saved_summary, str) else str(check.get("summary") or "")
        )
        # The picture idea shown goes with it too, for a post (a page takes none). A cleared
        # idea is sent as "" so a republish clears the post's own, not keeps it (VR-85672c08).
        saved_idea = stage.get("picture_idea")
        if not isinstance(saved_idea, str):
            # Only a blank --picture-idea is a clear; a stage gone missing meanwhile (another
            # owner's unstage) clears nothing (VR-ab94f97d).
            asked_clear = args.picture_idea is not None and not args.picture_idea.strip()
            saved_idea = "" if asked_clear else None
        shown_idea = saved_idea if check.get("kind") != "page" else None
        result = api.publish_blog_note(
            *target,
            source=source,
            acknowledge=True,
            slug=shown_slug,
            summary=shown_summary,
            picture_idea=shown_idea,
            published_at=args.published_at,
            kind=None if check.get("republish") else shown_kind,
        )

        def human() -> None:
            for line in blog_view.published_lines(result):
                render.out_text(line, soft_wrap=True)

        _emit(result, args, human)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def cmd_blog_list(args: argparse.Namespace) -> int:
    """``pepper blog list --room ROOM [--json]``: ``GET .../blog/posts``. ``--json`` is the list
    envelope: the server's ``posts`` as ``items``, and its other keys (``unpublished``, ...)
    alongside."""

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        payload = api.list_blog_posts(group_id)

        def human() -> None:
            for line in blog_view.posts_lines(payload):
                render.out_text(line, soft_wrap=True)

        posts = payload.get("posts")
        meta = {k: v for k, v in payload.items() if k != "posts"}
        _emit_list(posts if isinstance(posts, list) else [], args, human, **meta)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def _blog_kind_word(stage: dict[str, Any]) -> str:
    check = stage.get("check")
    kind = (check if isinstance(check, dict) else {}).get("kind") or stage.get("kind")
    return "page" if kind == "page" else "post"


def cmd_blog_pages(args: argparse.Namespace) -> int:
    """``pepper blog pages --room ROOM [--order PAGE... | --show PAGE | --hide PAGE] [--json]``.

    No flag: ``GET .../blog/pages``. ``--order``: ``PUT .../pages/order`` with those pages' ids;
    ``--show``/``--hide``: ``PUT .../pages/{id}/navigation``. Each PAGE is resolved in the list
    first (an id, or one exact address or title), and every change answers the new list, which
    is printed. ``--json`` prints the server's answer unchanged. Exit 0 ok, 1 auth/API, 2 bad
    input (no such room or page, or the rollout is off: the server's 404).
    """

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        payload = api.list_blog_pages(group_id)
        given = args.show if args.show is not None else args.hide
        names = args.order or ([given] if given is not None else [])
        if names:
            pages = payload.get("pages")
            rows = pages if isinstance(pages, list) else []
            ids: list[str] = []
            for name in names:
                page = _resolve_blog_post(rows, name, args, noun="page", listing="blog pages")
                if page is None:
                    return 2
                ids.append(str(page.get("id")))
            if args.order:
                payload = api.order_blog_pages(group_id, ids)
            else:
                payload = api.set_blog_page_navigation(
                    group_id, ids[0], shown=args.show is not None
                )

        def human() -> None:
            for line in blog_view.pages_lines(payload):
                render.out_text(line, soft_wrap=True)

        _emit(payload, args, human)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def _resolve_blog_post(
    posts: list[Any],
    value: str,
    args: argparse.Namespace,
    *,
    noun: str = "post",
    listing: str = "blog list",
) -> dict[str, Any] | None:
    """The post named by ``value``: its id, else its one exact title or address (any case).

    More than one post by that title (a withdrawn one and its replacement, say) is ambiguous and
    refused with the ids, rather than picking one to take down.
    """
    rows = [p for p in posts if isinstance(p, dict)]
    by_id = [p for p in rows if str(p.get("id")) == value]
    if by_id:
        return by_id[0]
    wanted = value.strip().casefold()
    # The listing prints a page's ``url`` (``/blog/<room>/about``), and a page's address is
    # written ``/about``: either names it. An empty name (``''``, ``/``) names nothing, rather
    # than every row with an empty field.
    bare = wanted.lstrip("/")

    def names(p: dict[str, Any]) -> bool:
        fields = {k: str(p.get(k) or "").strip().casefold() for k in ("title", "slug")}
        links = [str(p.get(k) or "").casefold() for k in ("address", "url")]
        slug = bool(bare) and bare == fields["slug"]
        return wanted in fields.values() or slug or wanted in links

    found = [p for p in rows if wanted and names(p)]
    if len(found) == 1:
        return found[0]
    if found:
        ids = ", ".join(str(p.get("id")) for p in found)
        _emit_error(
            args, "ambiguous", f"more than one {noun} matches {value!r}; use its id ({ids})"
        )
    else:
        _emit_error(args, "not_found", f"no {noun} {value!r} in this room's blog (see '{listing}')")
    return None


def cmd_blog_withdraw(args: argparse.Namespace) -> int:
    """``pepper blog withdraw --room ROOM POST [--yes] [--json]``: ``POST .../posts/{id}/withdraw``.

    POST is an id (sent as given, the server 404s a wrong one) or an exact title or address
    found in ``GET .../posts``. Taking a public post down asks y/N; ``--yes`` skips it and it is
    required without a terminal or under ``--json``. A declined question exits 0 with
    ``Aborted.``. ``--json`` prints the server's answer unchanged.
    """

    def run(api: api_client.ApiClient) -> int:
        group_id = _need_group(api, args.room, args=args)
        if _valid_uuid(args.post):
            post_id, title = args.post, args.post
        else:
            post = _resolve_blog_post(
                api.list_blog_posts(group_id).get("posts") or [], args.post, args
            )
            if post is None:
                return 2
            post_id = str(post.get("id"))
            title = sanitize_line(str(post.get("title") or post_id))
        if (
            code := _confirm_destructive(
                args,
                f"Withdraw {title!r} from the blog? It stops being shown to readers.",
                yes=args.yes,
                refusal="withdrawing takes a post down; pass --yes to withdraw without a prompt",
            )
        ) is not None:
            return code
        result = api.withdraw_blog_post(group_id, post_id)

        def human() -> None:
            for line in blog_view.withdrawn_lines(result):
                render.out_text(line, soft_wrap=True)

        _emit(result, args, human)
        return 0

    return _with_api(run, _report_blog_api_error, args)


def _resolve_blog_post_prefix(
    posts: list[Any], value: str, args: argparse.Namespace
) -> dict[str, Any] | None:
    """A live post named by ``value``: its id, its exact title or address (any case), else the
    one live post whose title starts with it. Withdrawn posts have no picture to change."""
    rows = [p for p in posts if isinstance(p, dict) and not p.get("withdrawn")]
    by_id = [p for p in rows if str(p.get("id")) == value]
    if by_id:
        return by_id[0]
    wanted = " ".join(value.split()).casefold()
    if not wanted:
        _emit_error(args, "not_found", "name the post: its title, address or id (see 'blog list')")
        return None

    def title(p: dict[str, Any]) -> str:
        return " ".join(str(p.get("title") or "").split()).casefold()

    found = [
        p
        for p in rows
        if wanted in (title(p), str(p.get("slug") or "").casefold())
        or wanted == str(p.get("address") or "").casefold()
    ]
    if not found:
        found = [p for p in rows if title(p).startswith(wanted)]
    if len(found) == 1:
        return found[0]
    if found:
        listed = "; ".join(
            f"{sanitize_line(str(p.get('title') or ''))} ({p.get('id')})" for p in found
        )
        _emit_error(args, "ambiguous", f"more than one post matches {value!r}: {listed}")
    else:
        _emit_error(
            args, "not_found", f"no live post {value!r} in this room's blog (see 'blog list')"
        )
    return None


_PICTURE_UNSUPPORTED = (
    "This Pepper server doesn't support choosing a post's picture from the command line yet. "
    "Use the Blog app's post menu instead."
)


def _report_blog_picture_error(
    exc: api_client.ApiError,
    args: argparse.Namespace | None = None,
    *,
    from_picture_route: bool = True,
) -> int:
    """A refusal from the picture routes carries ``reason`` and a sentence: print the sentence.

    A bare 404 or 405 from a picture route (the framework's "Not Found") is a server older than
    the routes. Anything else, including every error from finding the room and the post first,
    is the blog commands' usual reporting.
    """
    try:
        body = json.loads(exc.body)
    except ValueError:
        body = None
    reason = body.get("reason") if isinstance(body, dict) else None
    if not from_picture_route:
        return _report_blog_api_error(exc, args)
    if isinstance(reason, str) and exc.detail:
        _emit_error(args, _error_code_for_status(exc.status), exc.detail, status=exc.status)
        return 1
    # A route the server doesn't have answers with the framework's own words; a room or blog
    # refusal on a route it does have says what is wrong, and is reported as such.
    if exc.status in (404, 405) and (exc.detail or "") in ("", "Not Found", "Method Not Allowed"):
        _emit_error(args, "not_found", _PICTURE_UNSUPPORTED, status=exc.status)
        return 1
    return _report_blog_api_error(exc, args)


def cmd_blog_picture(args: argparse.Namespace) -> int:
    """``pepper blog picture --room ROOM POST [--use-image N | --use-first | --use-drawn]
    [--json]``: ``GET .../posts/{id}/picture``, then ``POST .../picture/image|first|drawn``.

    N numbers only the images the server says can be the picture (``images``), so it is never
    ambiguous; the SVG and external images left out are counted under the list. ``--json``
    prints the server's answer unchanged (``{"picture": ...}``, plus ``changed`` after a choice).
    A refusal prints the server's sentence and exits 1.
    """
    reached_picture = False

    def run(api: api_client.ApiClient) -> int:
        nonlocal reached_picture
        group_id = _need_group(api, args.room, args=args)
        if _valid_uuid(args.post):
            post_id = args.post
        else:
            post = _resolve_blog_post_prefix(
                api.list_blog_posts(group_id).get("posts") or [], args.post, args
            )
            if post is None:
                return 2
            post_id = str(post.get("id"))
        reached_picture = True
        if args.use_first:
            result = api.set_blog_post_picture(group_id, post_id, use="first")
        elif args.use_drawn:
            result = api.set_blog_post_picture(group_id, post_id, use="drawn")
        elif args.use_image is not None:
            shown = api.get_blog_post_picture(group_id, post_id)
            images = blog_view.picture_images(shown.get("picture"))
            if not 1 <= args.use_image <= len(images):
                count = len(images)
                _emit_error(
                    args,
                    "usage",
                    f"there is no image {args.use_image}: the post has {count} image"
                    f"{'' if count == 1 else 's'} that can be its picture (run 'pepper blog "
                    "picture' without --use-image to see them)",
                )
                return 2
            name = str(images[args.use_image - 1].get("name"))
            result = api.set_blog_post_picture(group_id, post_id, use="image", image=name)
        else:
            shown = api.get_blog_post_picture(group_id, post_id)

            def show() -> None:
                for line in blog_view.picture_lines(shown.get("picture")):
                    render.out_text(line, soft_wrap=True)

            _emit(shown, args, show)
            return 0

        def human() -> None:
            for line in blog_view.picture_chosen_lines(result):
                render.out_text(line, soft_wrap=True)

        _emit(result, args, human)
        return 0

    def report(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
        return _report_blog_picture_error(exc, args, from_picture_route=reached_picture)

    return _with_api(run, report, args)


def cmd_takeout(args: argparse.Namespace) -> int:
    """``pepper takeout [--out FILE]``.

    Downloads a zip archive of your Pepper data — conversations,
    trajectories, memories, artifacts. Carries no credentials: connected
    accounts are listed in the manifest for reconnecting, not exported.
    Streams straight to disk so a large archive never sits fully in
    memory. Open to every account; it only ever exports the token's own
    user.
    """

    def run(api: api_client.ApiClient) -> int:
        out_path = api.download_takeout(out_path=args.out)
        _emit(
            {"path": str(out_path), "bytes": os.path.getsize(out_path)},
            args,
            lambda: render.info(f"Wrote takeout archive to {out_path}"),
        )
        return 0

    return _run_personal(args, run)


def cmd_agents_claude_channel(args: argparse.Namespace) -> int:
    """``pepper agents claude-channel [--room ROOM ... [--topic TOPIC]] [--cursor-file PATH]
    [--kinds K,...] [--ignore-kinds K,...] [--self PERSON_ID]``.

    An MCP server on stdio for Claude Code (``planning/claude-code-channel.md``). The server
    module is imported here, not at the top, so no other command pays for the ``mcp`` import.
    Exit codes are J9's: 0 when the session closes stdin or on interrupt, 1 for auth, API,
    network and terminal stream conditions, 2 for usage and resolution errors.
    """
    from pepper_cli import claude_channel

    return claude_channel.run(args)


def cmd_agents_guide(args: argparse.Namespace) -> int:
    """``pepper agents guide [--write DIR [--force]] [--json]``.

    Reads packaged data only: no credentials, no network, so it behaves the
    same under any ``--profile`` and with no login at all. Exit codes: 0 ok ·
    1 ``--write`` refused or failed (existing file without ``--force``, OS
    error) · 2 ``--force`` without ``--write``.
    """
    if args.write is None:
        if args.force:
            _emit_error(args, "usage", "--force only applies with --write DIR")
            return 2
        if _json_mode(args):
            _print_json({"markdown": agent_skill.render()})
        else:
            sys.stdout.write(agent_skill.render())
        return 0
    from pathlib import Path

    try:
        target = agent_skill.write_to(Path(args.write), force=args.force)
    except FileExistsError:
        _emit_error(
            args,
            "conflict",
            f"{Path(args.write) / 'SKILL.md'} already exists; pass --force to overwrite it.",
        )
        return 1
    except OSError as exc:
        _emit_error(args, "gap", f"couldn't write {args.write!r}: {exc.strerror or exc}")
        return 1
    if _json_mode(args):
        _print_json({"path": str(target)})
    else:
        render.info(f"Wrote {target}.")
    return 0


def cmd_logout(args: argparse.Namespace) -> int:
    path = credentials.credentials_path()
    try:
        removed = credentials.delete()
    except credentials.CredentialsError as exc:
        _emit_error(args, "server", str(exc))
        return 1
    _forget_listings()
    message = (
        f"Removed credentials at {path}."
        if removed
        else f"No credentials at {path} — nothing to remove."
    )
    _emit({"ok": True}, args, lambda: render.info(message))
    return 0


# ---------------------------------------------------------------------------
# Helpers


def _valid_uuid(value: str) -> bool:
    """True if ``value`` is a canonical UUID string.

    Local pre-check so ``todos done``/``dismiss`` give a friendly error
    instead of splatting a malformed id into a URL and getting the
    server's 422.
    """
    return bool(
        re.fullmatch(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
            value,
        )
    )


def _load_or_error(args: argparse.Namespace | None = None) -> credentials.Credentials | None:
    """Load credentials or print the error and return ``None``.

    Pulled out so every command shares the "not logged in" message
    shape — keeps the affordance consistent across ``whoami`` /
    ``chat`` / future commands.
    """
    try:
        return credentials.load()
    except credentials.InvalidServerUrlError:
        raise  # a usage error, reported by ``main`` with exit 2
    except credentials.CredentialsError as exc:
        _emit_error(args, "auth", str(exc))
        return None


def _report_api_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """Map an :class:`ApiError` to a CLI exit code + error message.

    401 gets the bespoke "log in again" hint because that's the
    overwhelmingly likely cause (revoked token, server-side reset,
    typo on login). Other statuses get the server's ``detail`` if
    it provided one, else the bare HTTP status.
    """
    code = _error_code_for_status(exc.status)
    if exc.status == 401:
        _emit_error(
            args,
            code,
            "Authentication failed (401). Run 'pepper login' to refresh your token.",
            status=401,
        )
        return 1
    if exc.detail:
        _emit_error(args, code, f"Server returned {exc.status}: {exc.detail}", status=exc.status)
    else:
        _emit_error(args, code, f"Server returned {exc.status}.", status=exc.status)
    return 1


def _prompt(prompt: str) -> str:
    """``input``-with-prompt that returns an empty string on EOF.

    EOF is reasonable for the server URL prompt (user accepts the
    default by hitting Ctrl-D); the token prompt has its own EOF
    handling because we want a clear "no token" error there.
    """
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _prompt_secret(prompt: str) -> str:
    """``getpass`` with EOF coerced to empty. Like :func:`_prompt`
    but no echo — paste-in tokens don't show on screen, so a stray
    ``screen`` recording of the login doesn't leak the credential."""
    try:
        return getpass.getpass(prompt).strip()
    except EOFError:
        return ""


def cmd_brief(args: argparse.Namespace) -> int:
    """``pepper brief [--date YYYY-MM-DD | --now] [--json]``.

    Renders the Brief document's first edition (the server orders them newest first) or the one
    whose ``date`` field equals ``--date``. ``--now`` runs the owner-scoped ``brief.run_now``
    action, which queues a real delivery; it is the only write here.
    """
    if args.now and args.date:
        _emit_error(args, "usage", "--now runs a fresh brief; it takes no --date.")
        return 2
    date = args.date.strip() if args.date else None

    def run(api: api_client.ApiClient) -> int:
        if args.now:
            result = api.run_app_action("brief", "run_now", {}).get("result") or {}
            _emit(
                result,
                args,
                lambda: render.info(
                    sanitize_line(str(result.get("message") or "Asked for a fresh brief."))
                ),
            )
            return 0 if result.get("started", True) else 1
        try:
            brief = brief_view.pick(api.get_app_data("brief"), date)
        except brief_view.BriefError as exc:
            _emit_error(args, exc.code, str(exc))
            return 1
        _emit(brief, args, lambda: brief_view.render_brief(brief))
        return 0

    return _run_personal(args, run)


def _following_items(
    api: api_client.ApiClient, args: argparse.Namespace
) -> tuple[dict[str, Any], list[dict[str, Any]]] | int:
    """The Following document and its items (narrowed by ``--group``), or an exit code."""
    data = following_view.data_of(api.get_app_data("following"))
    items = following_view.items_of(data)
    try:
        group = following_view.resolve_group(data, args.group) if args.group else None
    except following_view.LookupFailure as exc:
        _emit_error(args, exc.code, exc.message)
        return 2
    return data, following_view.filter_group(items, group)


def cmd_following_list(args: argparse.Namespace) -> int:
    """``pepper following list [--group G] [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        got = _following_items(api, args)
        if isinstance(got, int):
            return got
        data, items = got
        counts = data.get("counts") or {}
        _emit_list(
            items,
            args,
            lambda: following_render.render_following_list(items, counts),
            counts=counts,
        )
        return 0

    return _run_personal(args, run)


def cmd_following_show(args: argparse.Namespace) -> int:
    """``pepper following show ITEM [--json]``: ITEM is an id, ref, or name prefix."""

    def run(api: api_client.ApiClient) -> int:
        items = following_view.items_of(following_view.data_of(api.get_app_data("following")))
        try:
            item = following_view.resolve_item(items, args.item)
        except following_view.LookupFailure as exc:
            _emit_error(args, exc.code, exc.message)
            return 2
        _emit(item, args, lambda: following_render.render_following_show(item))
        return 0

    return _run_personal(args, run)


def _following_action(
    api: api_client.ApiClient, action: str, params: dict[str, Any]
) -> dict[str, Any]:
    """Run one Following action over the PAT route; its ``{"result": ...}`` body's result."""
    result = api.run_app_action("following", action, params).get("result")
    return result if isinstance(result, dict) else {}


def _listing_unusable(args: argparse.Namespace, problem: numbered_view.SaveProblem | None) -> bool:
    """After saving a numbered listing: True when an older listing is still on disk and would
    answer for these numbers, so the listing must not be shown (the error is reported here)."""
    if problem is None or not problem.stale:
        return False
    _emit_error(
        args,
        "usage",
        f"{problem.message}. Its numbers would answer for this list, so it is not shown; "
        "remove that file or fix the folder's permissions.",
        soft_wrap=True,
    )
    return True


def _warn_unsaved(args: argparse.Namespace, problem: numbered_view.SaveProblem | None) -> None:
    """Say, after a listing is shown, that its numbers were not saved (and so won't resolve)."""
    if problem is not None and not _json_mode(args):
        render.error(
            f"{problem.message}; numbers from this list won't work in later commands.",
            soft_wrap=True,
        )


def _unsaved_meta(problem: numbered_view.SaveProblem | None) -> dict[str, str]:
    """The ``--json`` list envelope's note when the numbers were not saved."""
    return {} if problem is None else {"note": f"{problem.message}; numbers were not saved"}


def _forget_listings() -> None:
    """Drop this profile's saved numbered listings, so another sign-in never resolves them."""
    for path in (
        feed.VIEW.state_path(),
        artifacts_view.VIEW.state_path(),
        research_view.VIEW.state_path(),
        todos_view.VIEW.state_path(),
        following_search.state_path(),
    ):
        numbered_view.forget(path)


def cmd_following_search(args: argparse.Namespace) -> int:
    """``pepper following search QUERY… [--json]``: numbered candidates, saved for ``create N``."""
    query = " ".join(args.query)

    def run(api: api_client.ApiClient) -> int:
        found = following_search.numbered(_following_action(api, "search", {"q": query}))
        problem = following_search.save(query, found)
        if _listing_unusable(args, problem):
            return 1
        _emit_list(
            found, args, lambda: following_render.render_candidates(found), **_unsaved_meta(problem)
        )
        _warn_unsaved(args, problem)
        return 0

    return _run_personal(args, run)


def cmd_following_create(args: argparse.Namespace) -> int:
    """``pepper following create N [--json]``: follow candidate N of the last ``following search``.

    The CLI never chooses a result for typed text: the person picks the number, and the Following
    app's ``follow`` action is sent that candidate's own ``ref`` and ``payload``.
    """
    if not args.number.isdigit():
        _emit_error(
            args,
            "usage",
            f"create takes a number from `pepper following search`, not {args.number!r}. "
            "Search first (a name or a web address), then `pepper following create N`.",
        )
        return 2
    n = int(args.number)

    def run(api: api_client.ApiClient) -> int:
        saved = following_search.load()
        chosen = following_search.pick(saved[1], n) if saved else None
        if chosen is None:
            _emit_error(
                args,
                "not_found",
                f"No candidate {n} in the last search; run `pepper following search QUERY` first.",
            )
            return 2
        result = _following_action(
            api, "follow", {"ref": chosen["ref"], "payload": chosen.get("payload") or {}}
        )
        _emit(result, args, lambda: render.info(str(result.get("message") or "Followed.")))
        return 0

    return _run_personal(args, run)


def cmd_following_delete(args: argparse.Namespace) -> int:
    """``pepper following delete ITEM [--yes] [--json]``: the app's ``unfollow`` for one follow."""

    def run(api: api_client.ApiClient) -> int:
        items = following_view.items_of(following_view.data_of(api.get_app_data("following")))
        try:
            item = following_view.resolve_item(items, args.item)
        except following_view.LookupFailure as exc:
            _emit_error(args, exc.code, exc.message)
            return 2
        if (
            rc := _confirm_destructive(args, f"Stop following {item.get('name')}?", yes=args.yes)
        ) is not None:
            return rc
        result = _following_action(api, "unfollow", {"ref": item["ref"]})
        _emit(result, args, lambda: render.info(str(result.get("message") or "Unfollowed.")))
        return 0

    return _run_personal(args, run)


def _feed_unranked(args: argparse.Namespace) -> int:
    """The server sent no ``data.feed``: say so; never rank on this side."""
    note = feed.NOT_RANKED_NOTE
    if _json_mode(args):
        _write_json({"items": [], "next_before": None, "note": note})
    else:
        following_render.render_feed([], note=note)
    return 0


def cmd_feed_list(args: argparse.Namespace) -> int:
    """``pepper feed list [--limit N] [--group G] [--json]``.

    The server's ranked ``data.feed`` in the server's order, numbered; the items' identities are
    remembered (``feed-view.json`` next to the credentials) for ``feed show N``. The server
    ranks and folds; this only fetches and renders.
    """
    if args.limit < 1:
        _emit_error(args, "usage", "--limit must be at least 1")
        return 2

    def run(api: api_client.ApiClient) -> int:
        data = following_view.data_of(api.get_app_data("following"))
        entries = feed.server_feed(data)
        if entries is None:
            return _feed_unranked(args)
        try:
            group = following_view.resolve_group(data, args.group, entries) if args.group else None
        except following_view.LookupFailure as exc:
            _emit_error(args, exc.code, exc.message)
            return 2
        shown = feed.only_group(entries, group)[: args.limit]
        problem = feed.VIEW.save([feed.identity(e) for e in shown], {"group": args.group})
        if _listing_unusable(args, problem):
            return 1
        _emit_list(
            numbered_view.number(shown),
            args,
            lambda: following_render.render_feed(shown),
            **_unsaved_meta(problem),
        )
        _warn_unsaved(args, problem)
        return 0

    return _run_personal(args, run)


def cmd_feed_show(args: argparse.Namespace) -> int:
    """``pepper feed show N [--transcript] [--read [--full]] [--open] [--json]``: item N of the
    last ``feed list`` in full."""
    if args.full and not args.read:
        _emit_error(args, "usage", "--full goes with --read")
        return 2
    if not numbered_view.NumberedView.is_number(args.item):
        _emit_error(
            args,
            "usage",
            f"feed show takes an item number from `pepper feed list`, not {args.item!r}",
        )
        return 2
    try:
        _, row, _meta = feed.VIEW.resolve(args.item)
    except numbered_view.RefError as exc:
        _emit_error(args, exc.code, str(exc))
        return 2
    if row is None:  # a number always resolves to a row; only a bare id would not
        _emit_error(args, "usage", "feed show takes an item number from `pepper feed list`")
        return 2

    def run(api: api_client.ApiClient) -> int:
        data = following_view.data_of(api.get_app_data("following"))
        entries = feed.server_feed(data)
        if entries is None:
            return _feed_unranked(args)
        entry = feed.find(entries, row)
        if entry is None:
            _emit_error(
                args,
                "not_found",
                f"item {args.item} of the last `pepper feed list` ({row.get('title')!r}) is gone: "
                "the server no longer lists it. Run `pepper feed list` again.",
            )
            return 2
        open_url = following_render.web_link(entry.get("url")) if args.open else None
        if args.open and open_url is None:
            _emit_error(args, "not_found", f"item {args.item} has no web link to open")
            return 2
        moment = feed.exact_time(entry, next_view.user_now(api).tzinfo)
        detail: dict[str, Any] = {
            "n": int(args.item),
            **entry,
            "when": moment.isoformat() if moment else None,
            "when_zone": moment.tzname() if moment else None,
        }
        if args.transcript:
            detail["transcript"] = _feed_transcript(api, detail)
        if args.read:
            detail["article"] = _feed_article(detail, full=args.full)
        _emit(detail, args, lambda: feed_detail_render.render_detail(detail))
        if open_url is not None:
            if feed.open_browser(open_url):
                render.info(f"opened {open_url}")
            else:
                render.info(f"no browser could be opened here; the link is {open_url}")
        return 0

    return _run_personal(args, run)


def _feed_transcript(api: api_client.ApiClient, detail: dict[str, Any]) -> dict[str, Any]:
    """The Following app's ``episode_transcript`` for a podcast entry, by the ``episode_id`` the
    server puts on it. It is a pure read on the server (it never starts a transcription), and
    it answers with the show notes, labelled, while no transcript exists.

    No matching or joining here: a podcast entry without ``episode_id`` came from a server too
    old to send it."""
    if detail.get("kind") != "podcast":
        return {"error": "this item has no podcast episode, so there is no transcript."}
    if not detail.get("episode_id"):
        return {"error": "the transcript needs a newer server (this entry carries no episode_id)."}
    try:
        result = _following_action(
            api, "episode_transcript", {"ref": detail["ref"], "item_id": detail["episode_id"]}
        )
    except api_client.ApiError as exc:
        return {"error": f"the transcript is not available ({exc.detail or exc.status})."}
    keep = ("kind", "status", "text", "note")
    if not (result.get("text") or result.get("note")):
        # the server's own kind and status stay in the answer (a script can tell "pending")
        return {
            "kind": result.get("kind"),
            "status": result.get("status"),
            "error": "the server returned no transcript for this episode.",
        }
    return {k: result.get(k) for k in keep}


def _feed_article(detail: dict[str, Any], *, full: bool) -> dict[str, Any]:
    """The item's page, fetched from its own site (no Pepper credentials go there)."""
    url = detail.get("url")
    if not url:
        return {"url": None, "error": "this item has no link to read.", "paragraphs": []}
    art = article_reader.fetch(str(url))
    return art.as_json(limit=None if full else article_reader.DEFAULT_PARAGRAPHS)


# artifacts / preferences (the account commands)

_ARTIFACT_REF_HELP = "Number from the last 'artifacts list', or an artifact id (or unique prefix)."
#: A file this big is refused before it is read; the server's own cap is lower
#: (``artifact_max_blob_bytes``, 25 MiB by default) and its 413 is the real answer.
_UPLOAD_READ_LIMIT = 100 * 1024 * 1024
#: Aggregate budget for one note's pictures: every ``--image`` file is read into
#: memory before the first upload starts, so the retained total is bounded here
#: as well as per file (#554). A picture projected to take the total over this
#: budget is refused before its bytes are read, and the bounded read of each
#: file stops at the remaining budget, so growth after the size check cannot
#: push the retained total past it either.
_UPLOAD_AGGREGATE_LIMIT = 100 * 1024 * 1024
#: Most pictures one ``notes create``/``notes edit`` may attach with ``--image``.
#: Checked from the argument list alone, before any file is read (#554).
_MAX_NOTE_IMAGES = 20


class _UploadTooLarge(Exception):
    """A bounded upload read passed its limit.

    ``size`` is the byte count seen when the refusal triggered: the size from
    the opened handle, or one past the limit when the read itself crossed it.
    """

    def __init__(self, size: int) -> None:
        super().__init__(size)
        self.size = size


def _read_bounded(handle: IO[bytes], limit: int) -> bytearray:
    """Read from an already-open ``handle`` at most ``limit`` bytes (#555).

    Reads at most ``limit + 1`` bytes and raises :class:`_UploadTooLarge`
    past ``limit``, so the bytes actually read, not a stat taken earlier on
    the pathname, are what the limit judges: a file that grows after its size
    check is refused on what arrived. The caller owns the handle and its size
    check; this is the read that makes that check honest.

    Chunks are accumulated into one ``bytearray``, which is returned as-is:
    collecting them in a list and joining would hold a second full-size copy
    of the file alongside the chunks during the join. Short reads are handled
    by the loop, which keeps reading until the limit-plus-one probe or EOF.
    """
    buffer = bytearray()
    total = 0
    while total <= limit:
        chunk = handle.read(min(1024 * 1024, limit + 1 - total))
        if not chunk:
            break
        buffer.extend(chunk)
        total += len(chunk)
    if total > limit:
        raise _UploadTooLarge(total)
    return buffer


def _report_artifacts_error(
    exc: api_client.ApiError, args: argparse.Namespace | None = None
) -> int:
    """404 is the server's uniform "missing, deleted or not yours"; 415/413/400 are an
    upload it refused; the rest is :func:`_report_api_error`."""
    if exc.status == 404:
        _emit_error(args, "not_found", "no such artifact, or you cannot see it", status=404)
        return 2
    if exc.status == 503:
        _emit_error(args, "server", "membership check unavailable, try again", status=503)
        return 1
    if exc.status in (400, 413, 415, 422):
        hint = f" Pepper accepts {artifacts_view.UPLOAD_TYPES_HINT}." if exc.status == 415 else ""
        _emit_error(
            args,
            "validation",
            f"the server refused that: {exc.detail or exc.status}.{hint}",
            status=exc.status,
        )
        return 1
    return _report_api_error(exc, args)


def _artifact_ref(
    args: argparse.Namespace,
) -> tuple[str, dict[str, Any] | None, dict[str, Any]] | None:
    try:
        found = artifacts_view.VIEW.resolve(args.artifact)
    except numbered_view.RefError as exc:
        _emit_error(args, exc.code, str(exc))
        return None
    if found[1] is None and not _valid_uuid(found[0]):
        _emit_error(
            args,
            "not_found",
            f"no artifact {args.artifact!r} in the last 'pepper artifacts list'; "
            "use its number or its full id",
        )
        return None
    return found


def cmd_artifacts_list(args: argparse.Namespace) -> int:
    """``pepper artifacts list [--kind K] [--label L] [--search Q] [--room R] [--limit N]``.

    Numbers what it prints and remembers them (``artifacts-view.json`` next to the credentials)
    for ``show``/``download``/``delete N``; JSON items carry ``n``.
    """
    import dataclasses

    # --kind, --label and --search go to the server as query params (kind, label, q); nothing is
    # filtered here. --kind only translates the CLI's word to the stored value the route takes.
    kind = artifacts_view.KINDS[args.kind] if args.kind else None

    def run(api: api_client.ApiClient) -> int:
        principal = _opt_group(api, args.room, args=args)
        result = api.list_artifacts(
            principal=principal, kind=kind, q=args.search, label=args.label, limit=args.limit
        )
        rows = [dataclasses.asdict(item) for item in result.items]
        # What others lent the room is numbered on from the room's own rows, so ``show N``
        # opens one too. ``items`` stays the room's own; the lent rows ride beside it.
        lent = [dataclasses.asdict(item) for item in result.shared]
        problem = artifacts_view.VIEW.save(
            [artifacts_view.listing_row(r) for r in [*rows, *lent]], {"principal": principal}
        )
        if _listing_unusable(args, problem):
            return 1
        every = numbered_view.number([*rows, *lent])
        numbered, shared = every[: len(rows)], every[len(rows) :]
        _emit_list(
            numbered,
            args,
            lambda: account_render.artifacts_list(
                numbered,
                truncated=result.truncated,
                shared=shared,
                shared_truncated=result.shared_truncated,
            ),
            truncated=result.truncated,
            shared=shared,
            shared_truncated=result.shared_truncated,
            **_unsaved_meta(problem),
        )
        _warn_unsaved(args, problem)
        return 0

    return _with_api(run, _report_artifacts_error, args)


def cmd_artifacts_show(args: argparse.Namespace) -> int:
    """``pepper artifacts show ARTIFACT [--json]``: metadata, and the text of a note or a text
    file. ``--json`` is the server's detail (minus ``body_html``, the rendered duplicate of
    ``body``)."""
    ref = _artifact_ref(args)
    if ref is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        detail = api.get_artifact_detail_raw(ref[0])
        detail.pop("body_html", None)
        _emit(detail, args, lambda: account_render.artifact_detail(detail))
        return 0

    return _with_api(run, _report_artifacts_error, args)


def cmd_artifacts_download(args: argparse.Namespace) -> int:
    """``pepper artifacts download ARTIFACT [--out PATH] [--force] [--json]``: a file's bytes.

    ``--out`` is a file, a directory (the artifact's name goes inside), or ``-`` for stdout.
    Without it the file is written here under the artifact's name. An existing file is not
    overwritten without ``--force``. ``--json`` emits ``{"path", "bytes", "id", "name"}``.
    """
    from pathlib import Path

    if args.out == "-" and _json_mode(args):
        _emit_error(args, "usage", "--out - writes the file to stdout; use a path with --json")
        return 2
    ref = _artifact_ref(args)
    if ref is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        detail = api.get_artifact_detail_raw(ref[0])
        if detail.get("kind") != "blob":
            what = artifacts_view.kind_label(str(detail.get("kind")))
            _emit_error(
                args,
                "usage",
                f"a {what.lower()} has no file to download; 'pepper artifacts show' prints it",
            )
            return 2
        content = api.download_artifact(ref[0])
        name = artifacts_view.download_name(detail.get("name"), detail.get("mime_type"))
        if args.out == "-":
            sys.stdout.buffer.write(content)
            return 0
        target = Path(args.out) if args.out else Path.cwd()
        if args.out is None or target.is_dir():
            target = target / name
        if target.exists() and not args.force:
            _emit_error(args, "usage", f"{str(target)!r} already exists; use --force to overwrite")
            return 2
        try:
            artifacts_view.write_download(target, content, force=args.force)
        except FileExistsError:
            _emit_error(args, "usage", f"{str(target)!r} already exists; use --force to overwrite")
            return 2
        except OSError as exc:
            _emit_error(args, "usage", f"couldn't write {str(target)!r}: {exc.strerror or exc}")
            return 2
        _emit(
            {
                "path": str(target),
                "bytes": len(content),
                "id": detail.get("id"),
                "name": detail.get("name"),
            },
            args,
            lambda: render.info(f"Saved {len(content)} bytes to {target}."),
        )
        return 0

    return _with_api(run, _report_artifacts_error, args)


def cmd_artifacts_create(args: argparse.Namespace) -> int:
    """``pepper artifacts create --file PATH [--name N] [--summary S] [--label L]… [--room R]``.

    Uploads one file as a file artifact (``POST /api/v1/artifacts/upload``). The server accepts
    pictures, PDFs, plain text, audio and MP4 video up to ``artifact_max_blob_bytes``, checks
    the bytes against the declared type, and answers ``{id, name, mime_type, byte_size}``.
    """
    from pathlib import Path

    path = Path(args.file)
    try:
        with path.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if size > _UPLOAD_READ_LIMIT:
                _emit_error(
                    args, "usage", f"{args.file!r} is {size} bytes; far over the upload limit"
                )
                return 2
            content = _read_bounded(handle, _UPLOAD_READ_LIMIT)
    except _UploadTooLarge:
        _emit_error(args, "usage", f"{args.file!r} grew past the upload limit while reading")
        return 2
    except OSError as exc:
        _emit_error(args, "usage", f"couldn't read {args.file!r}: {exc.strerror or exc}")
        return 2
    if not content:
        _emit_error(args, "usage", f"{args.file!r} is empty")
        return 2
    content_type = artifacts_view.guess_mime(path.name)

    def run(api: api_client.ApiClient) -> int:
        principal = _opt_group(api, args.room, args=args)
        result = api.upload_artifact(
            filename=path.name,
            content=content,
            content_type=content_type,
            name=args.name or "",
            summary=args.summary or "",
            labels=",".join(args.label or []),
            principal=principal,
        )
        markdown = artifacts_view.note_image_markdown(
            str(result.get("id") or ""), result.get("mime_type")
        )
        if markdown is not None:
            result = {**result, "markdown": markdown}

        def human() -> None:
            render.info(
                f"Uploaded {result.get('name')!r} ({result.get('mime_type')}, "
                f"{result.get('byte_size')} bytes): {result.get('id')}",
                soft_wrap=True,
            )
            if markdown is not None:
                where = "this room's notes" if args.room else "your own notes"
                render.info(
                    f"To show it in a note, add this line (it shows in {where}; "
                    "describe the picture between the brackets):",
                    soft_wrap=True,
                )
                # On stdout, alone, so ``artifacts create … >> draft.md`` appends just it.
                render.write_document(markdown + "\n")

        _emit(result, args, human)
        return 0

    return _with_api(run, _report_artifacts_error, args)


def cmd_artifacts_delete(args: argparse.Namespace) -> int:
    """``pepper artifacts delete ARTIFACT [--room R] [--yes] [--json]``: any kind.

    The server soft-deletes (``artifacts`` app ``delete``) and keeps the row for a retention
    window; there is no CLI restore. A number from a ``--room`` listing deletes in that room.
    """
    ref = _artifact_ref(args)
    if ref is None:
        return 2
    artifact_id, _row, meta = ref

    def run(api: api_client.ApiClient) -> int:
        principal = _opt_group(api, args.room, args=args) or meta.get("principal")
        detail = api.get_artifact_detail_raw(artifact_id)
        label = artifacts_view.kind_label(str(detail.get("kind"))).lower()
        gate = _confirm_destructive(
            args, f"Delete the {label} {detail.get('name')!r}?", yes=args.yes
        )
        if gate is not None:
            return gate
        try:
            name = api.delete_artifact(artifact_id, principal=principal, app="artifacts")
        except api_client.ApiError as exc:
            if exc.status != 422:  # 422: not in that owner's collection
                raise
            _emit_error(args, "not_found", "no such artifact in that collection", status=422)
            return 2
        _emit(
            _mutation_result(None, artifact_id),
            args,
            lambda: render.info(f"Deleted {name or detail.get('name')!r}."),
        )
        return 0

    return _with_api(run, _report_artifacts_error, args)


_SHARE_LEVELS = ("read", "comment", "write")
_SHARE_LEVEL_WORDS = {
    "read": "can read",
    "comment": "can read and comment",
    "write": "can read, comment and edit",
}


def _report_share_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """The share routes' own statuses in plain words; the rest is the artifacts handler.

    A 404 covers an artifact that is missing or not the caller's to share, and an account
    sharing is not turned on for (or an older server): the server does not tell them apart.
    """
    said = {
        404: (
            "not_found",
            "no such note or file you can share, or sharing is not turned on for your account",
        ),
        403: ("forbidden", "you are not in that room"),
        409: ("conflict", "that room already owns it"),
    }
    if exc.status in said:
        code, message = said[exc.status]
        _emit_error(args, code, message, status=exc.status)
        return 2 if exc.status == 404 else 1
    return _report_artifacts_error(exc, args)


def _render_shares(shares: api_client.ArtifactShares) -> None:
    if not shares.shares:
        print(f"{sanitize_line(shares.name)} is not shared with any room.")
        return
    for share in shares.shares:
        words = _SHARE_LEVEL_WORDS.get(share.level, sanitize_line(share.level))
        print(f"{sanitize_line(share.room_name)} ({words})")


def cmd_artifacts_shares(args: argparse.Namespace) -> int:
    """``pepper artifacts shares ARTIFACT [--json]``: the rooms it is shared with."""
    ref = _artifact_ref(args)
    if ref is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        shares = api.list_artifact_shares(ref[0])
        _emit(shares, args, lambda: _render_shares(shares))
        return 0

    return _with_api(run, _report_share_error, args)


def cmd_artifacts_share(args: argparse.Namespace) -> int:
    """``pepper artifacts share ARTIFACT --room R [--level L] [--json]``.

    The server decides which levels the caller may share at; a level it does not offer is
    refused here with the ones it does, before anything is changed.
    """
    ref = _artifact_ref(args)
    if ref is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_id = _need_group(api, args.room, args=args)
        if args.level is not None:
            offered = api.list_artifact_shares(ref[0]).levels
            if args.level not in offered:
                _emit_error(
                    args,
                    "validation",
                    f"you can't share at {args.level!r} yet; available: {', '.join(offered)}",
                )
                return 1
        shares = api.share_artifact(ref[0], room_id, level=args.level)
        # A room id typed in capitals still names the room the server answers in lower case.
        now = next((s for s in shares.shares if s.room_id.lower() == room_id.lower()), None)
        if now is None:
            # Never guess a level the answer did not state.
            line = f"Shared {shares.name!r} with {sanitize_line(args.room)}."
        else:
            words = sanitize_line(_SHARE_LEVEL_WORDS.get(now.level, now.level))
            line = f"Shared {shares.name!r} with {sanitize_line(now.room_name)}: {words}."
        _emit(shares, args, lambda: render.info(line))
        return 0

    return _with_api(run, _report_share_error, args)


def cmd_artifacts_revoke(args: argparse.Namespace) -> int:
    """``pepper artifacts revoke ARTIFACT --room R [--yes] [--json]``: stop sharing with a room.

    Nothing is deleted, but the room loses the note or file (and its members their way to
    read it), so it asks like the other verbs that take something away.
    """
    ref = _artifact_ref(args)
    if ref is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_id = _need_group(api, args.room, args=args)
        gate = _confirm_destructive(
            args,
            "Stop sharing it with that room?",
            yes=args.yes,
            refusal="this takes it away from the room; pass --yes to run it without a prompt",
        )
        if gate is not None:
            return gate
        shares = api.unshare_artifact(ref[0], room_id)
        _emit(
            shares,
            args,
            lambda: render.info(f"Stopped sharing {shares.name!r} with that room."),
        )
        return 0

    return _with_api(run, _report_share_error, args)


def _report_account_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """:func:`_fail_api`, but a 400/422 is the server declining the value: say why."""
    if exc.status in (400, 422):
        _emit_error(args, "validation", exc.detail or "the server refused that", status=exc.status)
        return 1
    return _fail_api(args, exc)


def _report_draft_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """:func:`_fail_api`, but with the reason a draft was not sent in plain words."""
    said = {
        404: "That is not a draft Pepper staged for you.",
        409: exc.detail or "That draft is being sent from another window, or changed since.",
    }
    if exc.status in said:
        _emit_error(args, _error_code_for_status(exc.status), f"Not sent. {said[exc.status]}")
        return 1
    return _fail_api(args, exc)


def cmd_drafts_send(args: argparse.Namespace) -> int:
    """``pepper drafts send DRAFT_ID [--json]``: ``POST /api/v1/chat/drafts/send``."""

    def run(api: api_client.ApiClient) -> int:
        api.send_draft(args.draft_id.strip())
        _emit(
            {"draft_id": args.draft_id.strip(), "sent": True},
            args,
            lambda: render.info("Sent."),
        )
        return 0

    return _run_personal(args, run, _report_draft_error)


_RUN_HELP = (
    "Send a prompt file as one turn (one-shot). With "
    "`#!/usr/bin/env -S pepper run` the file is an executable script."
)
_RUN_DESCRIPTION = (
    "Read FILE (or '-' for stdin), drop a leading #! line, and send the rest as one "
    "message, printing the reply on stdout. In the file, {{1}}..{{N}} become the "
    "positional ARGS and {{@}} all of them; {{{{ is a literal {{. ARGS the file does "
    "not reference are appended as context. Options may come before, between or after "
    "ARGS; put '--' before ARGS that start with '-'."
)


def _add_run_arguments(p_run: argparse.ArgumentParser) -> None:
    """``pepper run``'s arguments, shared by its subparser and :func:`_build_run_parser`."""
    p_run.add_argument("file", metavar="FILE", help="The prompt file, or '-' to read stdin.")
    p_run.add_argument(
        "prompt_args",
        nargs="*",
        metavar="ARGS",
        help="Arguments for the prompt: substituted for {{N}}, or appended as context.",
    )
    # The same read-only grant as ``chat --root``, and only from the command line: a
    # prompt file cannot give itself access to this machine's files.
    p_run.add_argument(
        "--root",
        "--tools-root",
        action="append",
        dest="root",
        metavar="PATH",
        help=(
            "Let this turn read files under PATH on this machine (repeatable). "
            "Read-only; the search runs here and only matches are sent."
        ),
    )
    p_run.add_argument(
        "--allow-secret-files",
        action="store_true",
        dest="allow_secret_files",
        help="Include secret files (for example .env or private keys), excluded by default.",
    )
    p_run.add_argument(
        "--json",
        action="store_true",
        help="Emit one JSON line per streamed event on stdout, the reply last "
        "(also on when PEPPER_JSON=1).",
    )
    p_run.set_defaults(handler=cmd_run)


def _build_run_parser() -> argparse.ArgumentParser:
    """A standalone ``pepper run`` parser, parsed with ``parse_intermixed_args``.

    Through the subcommand parser, ``nargs="*"`` stops at the first option, so
    ``run FILE a --json b`` would reject ``b``. A shebang script's caller writes
    arguments and flags in any order, so ``run`` gets a parser of its own.
    """
    parser = argparse.ArgumentParser(prog="pepper run", description=_RUN_DESCRIPTION)
    _add_run_arguments(parser)
    return parser


def _build_calendar_publish_parser() -> argparse.ArgumentParser:
    """``pepper calendar publish [show|on|off|rotate|set]``; bare is ``show``."""
    parser = argparse.ArgumentParser(
        prog="pepper calendar publish",
        description=(
            "Publish your calendars at a private address another calendar app subscribes to. "
            "The address is a secret and is shown only when it is made (on, rotate); it cannot "
            "be shown again. The server decides what is published. Stopping is final: the "
            "address stops working for good and publishing again makes a new one. Bare "
            "`pepper calendar publish` is `show`."
        ),
    )
    # ``--json`` may come before the verb (``publish --json off``) or after it. The verbs'
    # copy defaults to SUPPRESS so it cannot overwrite a flag given before them, and the
    # root's ``False`` gives bare ``publish`` the attribute that lets PEPPER_JSON=1 reach it.
    parser.add_argument("--json", action="store_true", default=False, help="JSON out.")
    parser.set_defaults(handler=cmd_calendar_publish_show)
    json_verb = argparse.ArgumentParser(add_help=False)
    json_verb.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit JSON on stdout instead of text (also on when PEPPER_JSON=1).",
    )
    sub = parser.add_subparsers(dest="publish_action", metavar="{show,on,off,rotate,set}")
    p = sub.add_parser(
        "show",
        help="Whether you are publishing, its detail level and sources (never the address).",
        parents=[json_verb],
    )
    p.set_defaults(handler=cmd_calendar_publish_show)
    p = sub.add_parser(
        "on",
        help="Publish your calendars and print the private address once.",
        description=(
            "Publish your calendars and print the private address once. A first publish "
            "that includes Google calendars needs consent: a terminal shows the server's "
            "disclosure and the calendars it names and asks, anything else must pass "
            "--consent after showing the person the disclosure."
        ),
        parents=[json_verb],
    )
    p.add_argument(
        "--consent",
        action="store_true",
        help="The person has agreed to publish their Google calendars at the address. Never "
        "assume this; without it a terminal is asked and anything else is refused.",
    )
    p.set_defaults(handler=cmd_calendar_publish_on)
    p = sub.add_parser(
        "off",
        help="Stop publishing. The address stops working for good; publishing again makes a "
        "new one.",
        parents=[json_verb, _yes_parent],
    )
    p.set_defaults(handler=cmd_calendar_publish_off)
    p = sub.add_parser(
        "rotate",
        help="Replace the address with a new one; the old one stops working for good.",
        parents=[json_verb, _yes_parent],
    )
    p.set_defaults(handler=cmd_calendar_publish_rotate)
    p = sub.add_parser(
        "set",
        help="Change what is published: calendars, follows, titles, detail, meals, workouts, "
        "todos.",
        description=(
            "Change only what you name. Calendars and follows are given by label or id (a "
            "unique label prefix works); the rest of your list is sent back unchanged. "
            "--titles-off / --titles-on hide or show the titles of a calendar someone shared "
            "with you in Full details (only those that offer the switch). Adding "
            "your first Google calendar publishes its events at the address, so the server asks "
            "for consent: a terminal shows its disclosure and asks, anything else must pass "
            "--consent after showing the person the disclosure."
        ),
        parents=[json_verb],
    )
    p.add_argument("--add-calendar", action="append", default=[], metavar="CALENDAR")
    p.add_argument("--remove-calendar", action="append", default=[], metavar="CALENDAR")
    p.add_argument("--add-follow", action="append", default=[], metavar="FOLLOW")
    p.add_argument("--remove-follow", action="append", default=[], metavar="FOLLOW")
    p.add_argument(
        "--titles-off",
        action="append",
        default=[],
        metavar="CALENDAR",
        help="Hide this shared calendar's titles in Full details (busy blocks instead).",
    )
    p.add_argument(
        "--titles-on",
        action="append",
        default=[],
        metavar="CALENDAR",
        help="Show this shared calendar's titles in Full details again.",
    )
    p.add_argument("--detail", choices=["busy", "full"], help="Busy blocks only, or full events.")
    for name in ("meals", "workouts", "todos"):
        p.add_argument(
            f"--{name}",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=f"Publish {name} too (--no-{name} takes them out).",
        )
    p.add_argument(
        "--consent",
        action="store_true",
        help="The person has agreed to publish their Google calendars at the address. Never "
        "assume this; without it a terminal is asked and anything else is refused.",
    )
    p.set_defaults(handler=cmd_calendar_publish_set)
    return parser


def _report_feed_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """:func:`_fail_api`, but an unknown-source 422 names the sources the server refused."""
    body = _feed_error_body(exc)
    if exc.status == 422 and body.get("code") == "unknown_sources":
        titles = [str(t) for t in body.get("titles_off") or []]
        names = [*(body.get("calendars") or []), *(body.get("follows") or [])]
        if titles and not names:
            _emit_error(
                args,
                "validation",
                "these calendars have no titles switch (it is offered only for calendars "
                f"shared with you that are not busy-only): {', '.join(titles)}",
                status=422,
            )
            return 1
        names += [f"{t} (no titles switch)" for t in titles]
        _emit_error(
            args,
            "validation",
            f"the server does not know these sources: {', '.join(map(str, names))}",
            status=422,
        )
        return 1
    return _fail_api(args, exc)


def _feed_error_body(exc: api_client.ApiError) -> dict[str, Any]:
    """The structured ``detail`` of a feed error (``consent_required``, ``unknown_sources``),
    or ``{}`` when the server sent a string or nothing."""
    try:
        detail = json.loads(exc.body).get("detail")
    except (ValueError, AttributeError):
        return {}
    return detail if isinstance(detail, dict) else {}


def _report_hub_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """One line for the statuses the hub routes answer.

    A 404 is a hub that does not exist, one the caller may not see, or hubs not being on for
    their account: the server does not tell those apart, so neither does this.
    """
    said = sanitize_line(exc.detail) if exc.detail else ""
    if exc.status == 404:
        # ``hubs add/remove --item``: the same 404 is also an item that is not the caller's own.
        hub = "No such hub, or no such item of your own," if getattr(args, "item", None) else ""
        _emit_error(
            args,
            "not_found",
            f"{hub or 'No such hub,'} or hubs are not turned on for your account "
            "(or this server is too old).",
            status=404,
        )
        return 2
    if exc.status == 403:
        _emit_error(args, "forbidden", said or "That isn't a room you are in.", status=403)
        return 1
    if exc.status == 409:
        _emit_error(args, "conflict", said or "The hub could not take that.", status=409)
        return 1
    if exc.status == 503:
        _emit_error(
            args,
            "server",
            said or "Pepper couldn't check your rooms just now. Try again in a minute.",
            status=503,
        )
        return 1
    return _report_api_error(exc, args)


def _need_hub(api: api_client.ApiClient, value: str, args: argparse.Namespace) -> str:
    """The id of the hub ``value`` names: an id as it is, else an exact name (any case) among
    the caller's own hubs, the ones they took and the ones on offer."""
    if _valid_uuid(value.lower()):
        return value.lower()
    wanted = value.strip().casefold()
    listed = api.list_hubs()
    found = [row for row in hubs_view.rows(listed) if row["name"].casefold() == wanted]
    if not listed.rooms_complete:
        # A short list may be missing another hub of the same name, so one match proves nothing.
        _emit_error(
            args,
            "ambiguous",
            "Pepper couldn't check all of your rooms just now, so a hub's name may not be "
            "enough to tell it apart; use its id (pepper hubs list --json) or try again",
        )
        raise _BadInputError
    if len(found) == 1:
        return str(found[0]["id"])
    if not found:
        _emit_error(args, "not_found", f"no hub named {value!r}; see 'pepper hubs list'")
    else:
        ids = ", ".join(sanitize_line(str(row["id"])) for row in found)
        _emit_error(args, "ambiguous", f"more than one hub is named {value!r}; use an id: {ids}")
    raise _BadInputError


def _hub_item_id(value: str, args: argparse.Namespace) -> str:
    """The artifact ``--item`` names: a number from the last ``artifacts list``, or an id."""
    try:
        found = artifacts_view.VIEW.resolve(value)
    except numbered_view.RefError as exc:
        _emit_error(args, exc.code, str(exc))
        raise _BadInputError from exc
    if found[1] is None and not _valid_uuid(found[0]):
        _emit_error(
            args,
            "not_found",
            f"no artifact {value!r} in the last 'pepper artifacts list'; "
            "use its number or its full id",
        )
        raise _BadInputError
    return found[0]


def _hub_act(
    args: argparse.Namespace,
    call: Callable[[api_client.ApiClient, str], api_client.HubDetail | None],
    done: Callable[[api_client.HubDetail | None], str],
    *,
    confirm: str | None = None,
) -> int:
    """Confirm if asked, resolve ``args.hub``, run ``call`` and say what happened.

    Human mode prints one line on stderr; JSON mode prints the hub the server answered, or
    ``{"ok": true, "id": ...}`` for a route that answers nothing.
    """
    if confirm is not None:
        refusal = "pass --yes to run it without a prompt"
        code = _confirm_destructive(args, confirm, yes=args.yes, refusal=refusal)
        if code is not None:
            return code

    def run(api: api_client.ApiClient) -> int:
        hub_id = _need_hub(api, args.hub, args)
        hub = call(api, hub_id)
        body = _to_plain(hub) if hub is not None else {"ok": True, "id": hub_id}
        _emit(body, args, lambda: render.info(done(hub)))
        return 0

    return _with_api(run, _report_hub_error, args)


def cmd_hubs_list(args: argparse.Namespace) -> int:
    """``pepper hubs list [--json]``: ``GET /api/v1/hubs``."""

    def run(api: api_client.ApiClient) -> int:
        result = api.list_hubs()
        _emit_list(
            hubs_view.rows(result),
            args,
            lambda: hubs_view.listing(result),
            rooms_complete=result.rooms_complete,
        )
        return 0

    return _with_api(run, _report_hub_error, args)


def cmd_hubs_show(args: argparse.Namespace) -> int:
    """``pepper hubs show HUB [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        hub = api.get_hub(_need_hub(api, args.hub, args))
        _emit(hub, args, lambda: hubs_view.detail(hub))
        return 0

    return _with_api(run, _report_hub_error, args)


def cmd_hubs_create(args: argparse.Namespace) -> int:
    """``pepper hubs create NAME [--json]``; prints the new hub's id."""
    if not args.name.strip():
        _emit_error(args, "usage", "a hub needs a name")
        return 2

    def run(api: api_client.ApiClient) -> int:
        hub = api.create_hub(args.name.strip())

        def human() -> None:
            render.info(f"Made the hub {hub.name!r}.")
            print(sanitize_line(hub.id))

        _emit(hub, args, human)
        return 0

    return _with_api(run, _report_hub_error, args)


def cmd_hubs_edit(args: argparse.Namespace) -> int:
    """``pepper hubs edit HUB --name NAME``."""
    if not args.name.strip():
        _emit_error(args, "usage", "a hub needs a name")
        return 2
    return _hub_act(
        args,
        lambda api, hub_id: api.rename_hub(hub_id, args.name.strip()),
        lambda hub: f"Renamed to {_hub_name(hub)}.",
    )


def _hub_name(hub: api_client.HubDetail | None) -> str:
    return repr(sanitize_line(hub.name)) if hub is not None else "the hub"


def cmd_hubs_delete(args: argparse.Namespace) -> int:
    """``pepper hubs delete HUB [--yes]`` (your own hubs only)."""

    def call(api: api_client.ApiClient, hub_id: str) -> None:
        api.delete_hub(hub_id)

    return _hub_act(
        args,
        call,
        lambda _hub: "Deleted the hub. Its rooms, notes and files are untouched.",
        confirm=f"Delete the hub {args.hub!r}? Its rooms, notes and files stay as they are.",
    )


def _hub_change(args: argparse.Namespace, *, present: bool) -> int:
    """``hubs add``/``hubs remove``: one room (``--room``) or one of your items (``--item``)."""
    item = _hub_item_id(args.item, args) if args.item is not None else None
    if item is None and not (args.room or "").strip():
        _emit_error(args, "usage", "--room needs a room's name or id")
        raise _BadInputError

    def call(api: api_client.ApiClient, hub_id: str) -> api_client.HubDetail:
        if item is not None:
            return api.set_hub_item(hub_id, item, present=present)
        return api.set_hub_room(hub_id, _need_group(api, args.room, args=args), present=present)

    what = "the item" if item is not None else "the room"

    def done(hub: api_client.HubDetail | None) -> str:
        if present:
            return f"Added {what} to {_hub_name(hub)}."
        return f"Took {what} out of {_hub_name(hub)}."

    confirm = None if present else f"Take {what} out of the hub {args.hub!r}?"
    return _hub_act(args, call, done, confirm=confirm)


def cmd_hubs_add(args: argparse.Namespace) -> int:
    """``pepper hubs add HUB (--room ROOM | --item ARTIFACT)``."""
    try:
        return _hub_change(args, present=True)
    except _BadInputError:
        return 2


def cmd_hubs_remove(args: argparse.Namespace) -> int:
    """``pepper hubs remove HUB (--room ROOM | --item ARTIFACT) [--yes]``. Nothing is deleted:
    the room or the item only leaves the hub."""
    try:
        return _hub_change(args, present=False)
    except _BadInputError:
        return 2


def cmd_hubs_pin(args: argparse.Namespace) -> int:
    """``pepper hubs pin HUB``: focus your chat with Pepper on the hub."""
    return _hub_act(
        args,
        lambda api, hub_id: api.set_hub_pinned(hub_id, pinned=True),
        lambda hub: f"Pinned: your chat with Pepper is focused on {_hub_name(hub)}.",
    )


def cmd_hubs_unpin(args: argparse.Namespace) -> int:
    """``pepper hubs unpin HUB``."""
    return _hub_act(
        args,
        lambda api, hub_id: api.set_hub_pinned(hub_id, pinned=False),
        lambda hub: f"Unpinned {_hub_name(hub)}.",
    )


def cmd_hubs_share(args: argparse.Namespace) -> int:
    """``pepper hubs share HUB [--level view|edit]``; no level keeps the one already given."""

    def done(hub: api_client.HubDetail | None) -> str:
        level = (hub.shared_level if hub is not None else None) or args.level or "view"
        words = sanitize_line(hubs_view.SHARE_WORDS.get(level, level))
        return f"Shared {_hub_name(hub)}: the people in at least two of its rooms {words}."

    def call(api: api_client.ApiClient, hub_id: str) -> api_client.HubDetail:
        if args.level:
            return api.share_hub(hub_id, args.level)
        # Sharing again with no level must not lower one already given, so a hub that is
        # already shared is left as it is: nothing is written that could undo a newer level.
        hub = api.get_hub(hub_id)
        return hub if hub.shared_level else api.share_hub(hub_id, "view")

    return _hub_act(args, call, done)


def cmd_hubs_revoke(args: argparse.Namespace) -> int:
    """``pepper hubs revoke HUB [--yes]``: stop sharing. Works whatever is turned on."""

    def call(api: api_client.ApiClient, hub_id: str) -> None:
        api.unshare_hub(hub_id)

    return _hub_act(
        args,
        call,
        lambda _hub: "Stopped sharing the hub.",
        confirm=f"Stop sharing the hub {args.hub!r}? Everyone who took it loses it.",
    )


def cmd_hubs_take(args: argparse.Namespace) -> int:
    """``pepper hubs take HUB``: take a hub you were offered."""
    return _hub_act(
        args,
        lambda api, hub_id: api.take_hub(hub_id),
        lambda hub: f"Took {_hub_name(hub)}. It is in 'pepper hubs list' now.",
    )


def cmd_hubs_leave(args: argparse.Namespace) -> int:
    """``pepper hubs leave HUB [--yes]``: leave a hub you took, or turn down an offer."""

    def call(api: api_client.ApiClient, hub_id: str) -> None:
        api.leave_hub(hub_id)

    return _hub_act(
        args,
        call,
        lambda _hub: "Left the hub.",
        confirm=f"Leave the hub {args.hub!r}? You keep your rooms, notes and files.",
    )


def cmd_hubs_notify(args: argparse.Namespace) -> int:
    """``pepper hubs notify HUB --level all|mentions|muted [--room ROOM]``."""
    words = hubs_view.NOTIFY_WORDS[args.level]
    one_room = args.room is not None
    if one_room and not args.room.strip():
        # An empty --room (an unset shell variable) must never widen to every room.
        _emit_error(args, "usage", "--room needs a room's name or id")
        return 2

    def call(api: api_client.ApiClient, hub_id: str) -> api_client.HubDetail:
        room_id = _need_group(api, args.room, args=args) if one_room else None
        return api.set_hub_notifications(hub_id, args.level, room_id=room_id)

    def done(hub: api_client.HubDetail | None) -> str:
        where = "that room" if one_room else f"your rooms in {_hub_name(hub)}"
        return f"Set {where} to {words}."

    return _hub_act(args, call, done)


def _report_stickers_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A 404 means the ``achievements`` rollout does not reach this account (or an older server
    has no such route); say so rather than printing a bare "Not Found"."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Stickers are not available for your account yet (or this server is too old).",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def cmd_stickers(args: argparse.Namespace) -> int:
    """``pepper stickers [--all] [--json]``: ``GET /api/v1/achievements``."""

    def run(api: api_client.ApiClient) -> int:
        body = api.achievements()
        rows = body.get("stickers") or []
        shown = rows if args.all else [r for r in rows if r.get("earned")]
        envelope = _list_envelope(shown, earned=body.get("earned"), total=body.get("total"))
        _emit(envelope, args, lambda: stickers_view.book(body, show_all=args.all))
        return 0

    return _run_personal(args, run, _report_stickers_error)


def _report_profile_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A 404 means the ``profiles`` rollout does not reach this account (or an older server has
    no such route); say so rather than printing a bare "Not Found"."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Profile links are not available for your account yet (or this server is too old).",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def cmd_profile(args: argparse.Namespace) -> int:
    """``pepper profile [--json]``: ``GET /api/v1/profile``."""

    def run(api: api_client.ApiClient) -> int:
        result = api.profile()
        _emit(result, args, lambda: profile_view.show(result))
        return 0

    return _run_personal(args, run, _report_profile_error)


def _report_usage_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A 404 means the ``allowance-view`` rollout does not reach this account (or an older
    server has no such route); say so rather than printing a bare "Not Found"."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Your allowance is not available here yet (or this server is too old).",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def cmd_usage(args: argparse.Namespace) -> int:
    """``pepper usage [--json]``: ``GET /api/v1/usage``."""

    def run(api: api_client.ApiClient) -> int:
        result = api.usage()
        _emit(result, args, lambda: usage_view.show(result))
        return 0

    return _run_personal(args, run, _report_usage_error)


def _report_graph_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A 404 means the ``entity-graph`` rollout does not reach this account (or an older server
    has no such route); say so rather than printing a bare "Not Found"."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: the entity or catalog entry is unknown, is not in your graph, or the "
            "entity graph is not available for your account (or this server is too old).",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def _graph_limit(args: argparse.Namespace) -> int | None:
    """``--limit`` when it is 1 to 50, else report it and return ``None``."""
    if 1 <= args.limit <= 50:
        return int(args.limit)
    _emit_error(args, "usage", "--limit must be between 1 and 50.")
    return None


def cmd_graph_people(args: argparse.Namespace) -> int:
    """``pepper graph list|search QUERY [--limit N] [--json]``: ``GET /api/v1/graph/people``."""
    if (limit := _graph_limit(args)) is None:
        return 2
    query: str | None = None
    if hasattr(args, "query"):  # `graph search`; `graph list` has no QUERY
        query = args.query.strip()
        if not query:
            _emit_error(args, "usage", "QUERY must not be blank.")
            return 2

    cursor: str | None = None
    if getattr(args, "before", None) is not None:
        cursor = args.before.strip()
        if not cursor:
            _emit_error(args, "usage", "--before must not be blank.")
            return 2
    label: str | None = None
    if getattr(args, "label", None) is not None:
        label = args.label.strip()
        if not label:
            _emit_error(args, "usage", "--label must not be blank.")
            return 2
    reach_out = bool(getattr(args, "reach_out", False))

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_people(query, limit=limit, cursor=cursor, label=label, reach_out=reach_out)
        envelope = _list_envelope(
            body.get("people") or [],
            body.get("next_cursor"),
            status=body.get("status"),
            **(
                {"outstanding_status": body["outstanding_status"]}
                if body.get("outstanding_status")
                else {}
            ),
        )
        _emit(envelope, args, lambda: graph_view.people(body, query=query, reach_out=reach_out))
        return 0

    report = _report_graph_filter_error if (label or reach_out or cursor) else _report_graph_error
    return _run_personal(args, run, report)


def _report_graph_filter_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """``graph list`` with a filter or a cursor: 404 is a label that is not yours or the People
    page not reaching the account; 422 is a cursor or label id the server rejects."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: that label is not one of yours, the People page is not available for "
            "your account, or this server is too old.",
            status=404,
        )
        return 1
    if exc.status == 422:
        _emit_error(
            args, "usage", "The server rejected the --before cursor or --label id.", status=422
        )
        return 2
    return _fail_api(args, exc)


def _validation_reason(exc: api_client.ApiError) -> str:
    """The reason a 422 validation response carries, for display.

    FastAPI's standard validation error puts a list of per-field objects in
    ``detail``, which ``ApiError.detail`` leaves as ``None`` (it only carries a
    string detail), so parse the body the way ``_report_blog_api_error`` does:
    the first entry's message and its location. Falls back to a string detail,
    then to a generic line, so a reason is never ``None``.
    """
    if exc.detail:
        return exc.detail
    try:
        body = json.loads(exc.body)
        first = body["detail"][0]
        return f"{first['msg']} ({'.'.join(str(part) for part in first['loc'])})"
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return "the server did not say why"


def _report_people_write_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A People page write: 404 means the id is not the caller's person or label, or the
    rollout is off; 422 means the server rejected a value (a blank or over-long name, a
    bad month or day, a label id that is not yours). A FastAPI 422 carries its reason as
    a list in ``detail``, which arrives here as ``exc.detail=None``; show the first
    entry's message and location instead of ``None``."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: that id is not one of your people or labels, the People page is "
            "not available for your account, or this server is too old.",
            status=404,
        )
        return 1
    if exc.status == 422:
        _emit_error(
            args, "usage", f"The server rejected that value: {_validation_reason(exc)}", status=422
        )
        return 2
    return _fail_api(args, exc)


def cmd_graph_label_create(args: argparse.Namespace) -> int:
    """``pepper graph label-create NAME [--colour COLOUR] [--json]``:
    ``POST /api/v1/graph/labels``."""
    name = args.name.strip()
    if not name:
        _emit_error(args, "usage", "NAME must not be blank.")
        return 2
    if len(name) > 200:
        _emit_error(args, "usage", "NAME must be at most 200 characters.")
        return 2
    colour = args.colour.strip() if args.colour is not None else None
    if colour == "":
        _emit_error(args, "usage", "--colour must not be blank; omit it for no colour.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_label_create(name=name, colour=colour)
        _emit(body, args, lambda: graph_view.label_saved(body, verb="Created"))
        return 0

    return _run_personal(args, run, _report_people_write_error)


def cmd_graph_label_update(args: argparse.Namespace) -> int:
    """``pepper graph label-update LABEL_ID [--name NAME] [--colour COLOUR] [--json]``:
    ``PATCH /api/v1/graph/labels/{id}``."""
    if (ids := _graph_ids(args, "label_id")) is None:
        return 2
    name = args.name.strip() if args.name is not None else None
    paint = args.colour.strip() if args.colour is not None else None
    if name is None and paint is None:
        _emit_error(args, "usage", "Pass --name and/or --colour: nothing to change.")
        return 2
    if name == "":
        _emit_error(args, "usage", "--name must not be blank.")
        return 2
    if name is not None and len(name) > 200:
        _emit_error(args, "usage", "--name must be at most 200 characters.")
        return 2
    # A blank --colour is the clear form (sent as null by the client).
    colour_field: str | None = paint

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_label_update(ids[0], name=name, colour=colour_field)
        _emit(body, args, lambda: graph_view.label_saved(body, verb="Updated"))
        return 0

    return _run_personal(args, run, _report_people_write_error)


def cmd_graph_label_delete(args: argparse.Namespace) -> int:
    """``pepper graph label-delete LABEL_ID [--yes] [--json]``:
    ``DELETE /api/v1/graph/labels/{id}``."""
    if (ids := _graph_ids(args, "label_id")) is None:
        return 2
    if (
        code := _confirm_destructive(
            args, f"Delete label {ids[0]}? This cannot be undone.", yes=args.yes
        )
    ) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        api.graph_label_delete(ids[0])
        _emit(
            _mutation_result(None, ids[0]),
            args,
            lambda: render.info(f"Deleted label {ids[0]}."),
        )
        return 0

    return _run_personal(args, run, _report_people_write_error)


def cmd_graph_person_labels(args: argparse.Namespace) -> int:
    """``pepper graph person-labels ID [--label LABEL_ID]... [--json]``:
    ``PUT /api/v1/graph/people/{id}/labels``."""
    if (ids := _graph_ids(args, "entity_id")) is None:
        return 2
    label_ids = [item.strip() for item in args.label]
    if not all(label_ids):
        _emit_error(args, "usage", "--label must not be blank.")
        return 2
    if len(label_ids) > 400:
        _emit_error(args, "usage", "Too many labels: at most 400.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_person_labels_set(ids[0], label_ids)
        _emit(body, args, lambda: graph_view.person_labels(body))
        return 0

    return _run_personal(args, run, _report_people_write_error)


def cmd_graph_birthday(args: argparse.Namespace) -> int:
    """``pepper graph birthday ID (--month M --day D [--year Y] | --clear) [--json]``:
    ``PUT|DELETE /api/v1/graph/people/{id}/birthday``."""
    if (ids := _graph_ids(args, "entity_id")) is None:
        return 2
    if args.clear:
        if args.month is not None or args.day is not None or args.year is not None:
            _emit_error(args, "usage", "--clear takes no --month, --day or --year.")
            return 2

        def clear_run(api: api_client.ApiClient) -> int:
            body = api.graph_person_birthday_clear(ids[0])
            _emit(body, args, lambda: graph_view.birthday_saved(body))
            return 0

        return _run_personal(args, clear_run, _report_people_write_error)
    if args.month is None or args.day is None:
        _emit_error(args, "usage", "Pass --month and --day, or --clear.")
        return 2
    if not 1 <= args.month <= 12:
        _emit_error(args, "usage", "--month must be between 1 and 12.")
        return 2
    if not 1 <= args.day <= 31:
        _emit_error(args, "usage", "--day must be between 1 and 31.")
        return 2
    if args.year is not None and not 1 <= args.year <= 9999:
        _emit_error(args, "usage", "--year must be between 1 and 9999.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_person_birthday_set(ids[0], month=args.month, day=args.day, year=args.year)
        # --json passes the server response through verbatim (BirthdayOut
        # declares no year); the submitted year is echoed only in the human
        # confirmation below, never injected into the wire object.
        _emit(body, args, lambda: graph_view.birthday_saved(body, year=args.year))
        return 0

    return _run_personal(args, run, _report_people_write_error)


def cmd_graph_labels(args: argparse.Namespace) -> int:
    """``pepper graph labels [--json]``: ``GET /api/v1/graph/labels``."""

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_labels()
        _emit_list(body.get("labels") or [], args, lambda: graph_view.labels(body))
        return 0

    return _run_personal(args, run, _report_people_page_error)


def cmd_graph_meeting(args: argparse.Namespace) -> int:
    """``pepper graph meeting EVENT_ID [--json]``: ``GET /api/v1/graph/meetings/people``."""
    event = args.event.strip()
    if not event:
        _emit_error(args, "usage", "EVENT_ID must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_meeting_people(event)
        if body.get("status") == "error":
            if _json_mode(args):
                _print_json(body)
            _emit_error(args, "server", "The graph read failed; nothing to show. Try again.")
            return 1
        _emit(body, args, lambda: graph_view.meeting_people(body))
        return 0

    return _run_personal(args, run, _report_people_page_error)


def _report_people_page_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A People page read with no id of its own 404s only when the ``people-page`` rollout does
    not reach the account, or the server is too old to have the route."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: the People page is not available for your account, or this server is "
            "too old.",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def _report_graph_person_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A person read 404s for an id that is not one of your people, the ``entity-graph`` or
    ``people-page`` rollout not reaching the account, or an older server; 422 is a bad cursor."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: that id is not one of your people, the People page is not available "
            "for your account, or this server is too old.",
            status=404,
        )
        return 1
    if exc.status == 422:
        if getattr(args, "before", None):
            message = (
                "The server rejected that ID or cursor: an ID is a person's id from 'graph list', "
                "and --before takes a next_before value an earlier call printed."
            )
        else:
            message = "That is not a person's id; see 'graph list' or 'graph search'."
        _emit_error(args, "usage", message, status=422)
        return 2
    return _fail_api(args, exc)


def _graph_person_id(args: argparse.Namespace) -> str | None:
    """``ID`` stripped, or ``None`` after reporting a blank one (the caller exits 2)."""
    entity_id = args.entity_id.strip()
    if not entity_id:
        _emit_error(args, "usage", "ID must not be blank.")
        return None
    return entity_id


def cmd_graph_person(args: argparse.Namespace) -> int:
    """``pepper graph person ID [--reveal] [--json]``: ``GET /api/v1/graph/people/{id}``."""
    if (entity_id := _graph_person_id(args)) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_person(entity_id, reveal=args.reveal)
        return _graph_page(args, body, "person", lambda: graph_view.person_page(body))

    return _run_personal(args, run, _report_graph_person_error)


def cmd_graph_activity(args: argparse.Namespace) -> int:
    """``pepper graph activity ID [--before CURSOR] [--reveal] [--json]``:
    ``GET /api/v1/graph/people/{id}/activity``."""
    if (entity_id := _graph_person_id(args)) is None:
        return 2
    cursor: str | None = None
    if args.before is not None:
        cursor = args.before.strip()
        if not cursor:
            _emit_error(args, "usage", "--before must not be blank.")
            return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_person_activity(entity_id, cursor=cursor, reveal=args.reveal)
        rows = body.get("rows") or []
        _emit_list(
            rows,
            args,
            lambda: graph_view.activity(body),
            body.get("next_cursor"),
            status=body.get("status"),
            withheld=bool(body.get("withheld")),
            titles_status=body.get("titles_status"),
        )
        return 0

    return _run_personal(args, run, _report_graph_person_error)


def cmd_graph_brief(args: argparse.Namespace) -> int:
    """``pepper graph show EVENT_ID [--json]``: ``GET /api/v1/graph/meetings/brief``."""
    event = args.event.strip()
    if not event:
        _emit_error(args, "usage", "EVENT_ID must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_event_brief(event)
        _emit(body, args, lambda: graph_view.brief(body))
        return 0

    return _run_personal(args, run, _report_graph_error)


#: The external-id schemes ``GET /api/v1/graph/catalog`` accepts.
_GRAPH_SCHEMES = ("espn", "tvmaze", "feed_url", "site_host", "domain", "feeds_topic", "wikidata")


def _graph_page(
    args: argparse.Namespace, body: dict[str, Any], key: str, human: Callable[[], None]
) -> int:
    """Print a page read, or say plainly that a fail-soft read gave nothing (exit 1)."""
    status = body.get("status")
    if status != "ok" or not isinstance(body.get(key), dict):
        what = "timed out" if status == "timeout" else "failed"
        if _json_mode(args):
            _print_json(body)
        _emit_error(args, "server", f"The graph read {what}; nothing to show. Try again.")
        return 1
    _emit(body, args, human)
    return 0


def _report_graph_room_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A room entity page 404s for a non-member, a room off the ``entity-graph-rooms`` rollout,
    an id that is not the room's, or an older server; say which to check."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: you are not a member of that room, the room is not on the entity "
            "graph rollout, the entity is not in the room's graph, or this server is too old.",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def cmd_graph_entity(args: argparse.Namespace) -> int:
    """``pepper graph entity ID [--room R] [--history] [--json]``:
    ``GET /api/v1/graph/entities/{id}``, or the room's page at
    ``GET /api/v1/graph/rooms/{room}/entities/{id}`` with ``--room``."""
    entity_id = args.entity_id.strip()
    if not entity_id:
        _emit_error(args, "usage", "ID must not be blank.")
        return 2
    room = (args.room or "").strip()
    if args.room is not None and not room:
        _emit_error(args, "usage", "--room must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        if not room:
            body = api.graph_entity(entity_id, history=args.history)
        else:
            room_id: str | int = room
            if not _valid_uuid(room):
                # A UUID goes straight to the server so a non-member gets its 404 message.
                room_id = _resolve_room_strict(api, args, room)
                if isinstance(room_id, int):
                    return room_id
            body = api.graph_room_entity(room_id, entity_id, history=args.history)
        return _graph_page(
            args, body, "entity", lambda: graph_view.entity_page(body, history=args.history)
        )

    return _run_personal(args, run, _report_graph_room_error if room else _report_graph_error)


def _report_graph_story_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A story read 404s for a story with no item you can see, the ``entity-graph`` rollout not
    reaching the account (or, with ``--room``, not being a member or the room being off
    ``entity-graph-rooms``), or an older server."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: no item of that story is in your feeds (or the room's), you are not a "
            "member of that room, the entity graph is not available here, or this server is too "
            "old.",
            status=404,
        )
        return 1
    return _fail_api(args, exc)


def _graph_room_arg(args: argparse.Namespace) -> str | None:
    """``--room`` stripped, or ``None`` after reporting a blank one (the caller exits 2)."""
    room = (args.room or "").strip()
    if args.room is not None and not room:
        _emit_error(args, "usage", "--room must not be blank.")
        return None
    return room


def _graph_room_id(api: api_client.ApiClient, args: argparse.Namespace, room: str) -> str | int:
    """A room's id for a graph read, or an exit code when the name does not resolve."""
    if _valid_uuid(room):
        # A UUID goes straight to the server so a non-member gets its 404 message.
        return room
    return _resolve_room_strict(api, args, room)


def cmd_graph_stories(args: argparse.Namespace) -> int:
    """``pepper graph stories [--room R] [--mine] [--limit N] [--json]``:
    ``GET /api/v1/graph/stories``, or the room's at ``/api/v1/graph/rooms/{room}/stories``."""
    if (limit := _graph_limit(args)) is None:
        return 2
    if (room := _graph_room_arg(args)) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_id: str | None = None
        if room:
            resolved = _graph_room_id(api, args, room)
            if isinstance(resolved, int):
                return resolved
            room_id = resolved
        body = api.graph_stories(room_id=room_id, mine_only=args.mine, limit=limit)
        envelope = _list_envelope(body.get("stories") or [], status=body.get("status"))
        _emit(envelope, args, lambda: graph_view.stories(body))
        return 0

    return _run_personal(args, run, _report_graph_story_error)


def cmd_graph_story(args: argparse.Namespace) -> int:
    """``pepper graph story STORY_ID [--room R] [--json]``: ``GET /api/v1/graph/stories/{id}``,
    or the room's page at ``/api/v1/graph/rooms/{room}/stories/{id}``."""
    story_id = args.story_id.strip()
    if not story_id:
        _emit_error(args, "usage", "STORY_ID must not be blank.")
        return 2
    if (room := _graph_room_arg(args)) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        room_id: str | None = None
        if room:
            resolved = _graph_room_id(api, args, room)
            if isinstance(resolved, int):
                return resolved
            room_id = resolved
        body = api.graph_story(story_id, room_id=room_id)
        return _graph_page(
            args, body, "story", lambda: graph_view.story_page(body, room=bool(room_id))
        )

    return _run_personal(args, run, _report_graph_story_error)


def cmd_graph_catalog(args: argparse.Namespace) -> int:
    """``pepper graph catalog ID | --scheme S --value V [--history] [--json]``."""
    catalog_id = (args.catalog_id or "").strip()
    scheme, value = args.scheme, (args.value or "").strip()
    if catalog_id and (scheme or args.value is not None):
        _emit_error(args, "usage", "Give a catalog ID, or --scheme with --value, not both.")
        return 2
    if not catalog_id and not (scheme and value):
        _emit_error(args, "usage", "Give a catalog ID, or both --scheme and --value.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        if catalog_id:
            body = api.graph_catalog(catalog_id, history=args.history)
        else:
            body = api.graph_catalog_lookup(scheme, value, history=args.history)
        return _graph_page(
            args, body, "page", lambda: graph_view.catalog_page(body, history=args.history)
        )

    return _run_personal(args, run, _report_graph_error)


def cmd_graph_upcoming(args: argparse.Namespace) -> int:
    """``pepper graph upcoming [--limit N] [--json]``: ``GET /api/v1/graph/meetings/upcoming``."""
    if (limit := _graph_limit(args)) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_upcoming(limit=limit)
        _emit(body, args, lambda: graph_view.upcoming(body))
        return 0

    return _run_personal(args, run, _report_graph_error)


#: What each reason code in a refused graph write (409 ``detail``) means.
_GRAPH_REASONS = {
    "same_entity": "those are the same entity",
    "already_merged": "an entity involved is already merged into another",
    "different_kind": "they are different kinds of entity",
    "conflicting_person": "both are linked to a person elsewhere, so they cannot be joined",
    "refused": "the server refused the merge",
    "not_user_merge": "that merge was not made by you, so it cannot be undone here",
    "already_undone": "that merge is already undone",
    "not_live": "that merge is no longer in effect",
    "later_merge": "a later merge covers the survivor; undo that one first",
    "no_aliases": "that merge moved no aliases, so there is nothing to undo",
    "invalid_address": "that is not a usable address for a household",
    "not_a_person": "that entity is not a person",
    "already_household": "that address is already a household",
    "groups_linked": "the entity is linked to a person elsewhere, so it cannot be one",
    "member_is_household": "a member is itself a household",
    "not_a_household": "that id is not a household",
    "too_many_members": "a household has too many members",
    "no_target": "there is no person to give the address back to; pass --into",
    "member_of_household": "the address sits on a member of a household, so it cannot become one",
    "merge_undoable": "the address came in a merge that can still be undone; undo that first",
    "decided": "that question is already answered",
    "gone": "an entity in that question no longer exists",
}

#: ``graph decide`` answers, as typed, and the wire value each one sends.
_GRAPH_ANSWER_WIRE = {"same": "same", "different": "different", "not-sure": "not_sure"}
_GRAPH_ANSWERS = tuple(_GRAPH_ANSWER_WIRE)


def _report_graph_write_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """A 409 is the server refusing a write with a reason code in ``detail``: show the code and
    what it means, and exit 1. Everything else is :func:`_report_graph_error`."""
    if exc.status == 409:
        code = (exc.detail or "").strip()
        meaning = _GRAPH_REASONS.get(code)
        message = f"Refused ({code}): {meaning}." if meaning else f"Refused: {code or 'conflict'}."
        _emit_error(args, "conflict", message, status=409)
        return 1
    return _report_graph_error(args, exc)


def _graph_ids(args: argparse.Namespace, *names: str) -> list[str] | None:
    """The stripped id arguments named ``names``, or ``None`` after reporting a blank one."""
    ids = [str(getattr(args, n) or "").strip() for n in names]
    if not all(ids):
        _emit_error(args, "usage", f"{' and '.join(n.upper() for n in names)} must not be blank.")
        return None
    return ids


def cmd_graph_merge(args: argparse.Namespace) -> int:
    """``pepper graph merge FROM_ID INTO_ID [--json]``: ``POST /api/v1/graph/merge``."""
    if (ids := _graph_ids(args, "from_id", "into_id")) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_merge(ids[0], ids[1])
        _emit(body, args, lambda: graph_view.merged(body))
        return 0

    return _run_personal(args, run, _report_graph_write_error)


def cmd_graph_merges(args: argparse.Namespace) -> int:
    """``pepper graph merges ID [--json]``: ``GET /api/v1/graph/merges?entity_id=``."""
    if (ids := _graph_ids(args, "entity_id")) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_merges(ids[0])
        envelope = _list_envelope(body.get("merges") or [])
        _emit(envelope, args, lambda: graph_view.merges(body))
        return 0

    return _run_personal(args, run, _report_graph_error)


def cmd_graph_undo(args: argparse.Namespace) -> int:
    """``pepper graph undo LOG_ID [--json]``: ``POST /api/v1/graph/merges/{id}/undo``."""
    if (ids := _graph_ids(args, "log_id")) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_undo_merge(ids[0])
        _emit(body, args, lambda: graph_view.undone(body))
        return 0

    return _run_personal(args, run, _report_graph_write_error)


def cmd_graph_duplicates(args: argparse.Namespace) -> int:
    """``pepper graph duplicates [--json]``: ``GET /api/v1/graph/duplicates``."""

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_duplicates()
        envelope = _list_envelope(body.get("duplicates") or [])
        _emit(envelope, args, lambda: graph_view.duplicates(body))
        return 0

    return _run_personal(args, run, _report_graph_error)


def cmd_graph_not_same(args: argparse.Namespace) -> int:
    """``pepper graph not-same A_ID B_ID [--json]``: ``POST /api/v1/graph/not-same``."""
    if (ids := _graph_ids(args, "a_id", "b_id")) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_not_same(ids[0], ids[1])
        _emit(body, args, lambda: graph_view.not_same(body))
        return 0

    return _run_personal(args, run, _report_graph_write_error)


def cmd_graph_suggestions(args: argparse.Namespace) -> int:
    """``pepper graph suggestions [--entity ID] [--json]``: ``GET /api/v1/graph/suggestions``."""
    entity = str(args.entity or "").strip() or None
    if args.entity is not None and entity is None:
        _emit_error(args, "usage", "--entity must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_suggestions(entity)
        envelope = _list_envelope(body.get("suggestions") or [])
        _emit(envelope, args, lambda: graph_view.suggestions(body))
        return 0

    return _run_personal(args, run, _report_graph_error)


def cmd_graph_decide(args: argparse.Namespace) -> int:
    """``pepper graph decide SUGGESTION_ID ANSWER [--json]``:
    ``POST /api/v1/graph/suggestions/{id}/decide``."""
    if (ids := _graph_ids(args, "suggestion_id")) is None:
        return 2
    answer = _GRAPH_ANSWER_WIRE[args.answer]

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_decide(ids[0], answer)
        _emit(body, args, lambda: graph_view.decided(body))
        return 0

    return _run_personal(args, run, _report_decide_error)


def _report_decide_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """The server answers a question that is unknown or not yours with a bare 404, the same as
    an account the graph is off for, so name the question first. A 409 is a refusal with a
    reason, as for every other graph write."""
    if exc.status == 404:
        _emit_error(
            args,
            "not_found",
            "Not found: there is no such question for you (see 'pepper graph suggestions'), or "
            "the entity graph is not available for your account (or this server is too old).",
            status=404,
        )
        return 1
    return _report_graph_write_error(args, exc)


def cmd_graph_households(args: argparse.Namespace) -> int:
    """``pepper graph households [--json]``: ``GET /api/v1/graph/households``."""

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_households()
        envelope = _list_envelope(body.get("households") or [])
        _emit(envelope, args, lambda: graph_view.households(body))
        return 0

    return _run_personal(args, run, _report_graph_error)


def cmd_graph_household_create(args: argparse.Namespace) -> int:
    """``pepper graph household-create NAME ADDRESS [--member ID]... [--json]``."""
    if (ids := _graph_ids(args, "name", "address")) is None:
        return 2
    members = [m.strip() for m in args.member]
    if not all(members):
        _emit_error(args, "usage", "--member must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_household_create(ids[0], ids[1], members)
        _emit(body, args, lambda: graph_view.household_created(body))
        return 0

    return _run_personal(args, run, _report_graph_write_error)


def cmd_graph_household_add(args: argparse.Namespace) -> int:
    """``pepper graph household-add HOUSEHOLD_ID ID [--json]``."""
    if (ids := _graph_ids(args, "household_id", "entity_id")) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_household_add(ids[0], ids[1])
        _emit(
            body,
            args,
            lambda: graph_view.household_changed(
                body, done="Added to the household.", unchanged="Already a member; nothing changed."
            ),
        )
        return 0

    return _run_personal(args, run, _report_graph_write_error)


def cmd_graph_household_remove(args: argparse.Namespace) -> int:
    """``pepper graph household-remove HOUSEHOLD_ID [--member ID] [--json]``."""
    if (ids := _graph_ids(args, "household_id")) is None:
        return 2
    member = args.member.strip() if args.member is not None else None
    if member == "":
        _emit_error(args, "usage", "--member must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_household_remove(ids[0], member)
        _emit(
            body,
            args,
            lambda: graph_view.household_changed(
                body,
                done="Removed from the household.",
                unchanged="Not a member; nothing changed.",
            ),
        )
        return 0

    return _run_personal(args, run, _report_graph_write_error)


def cmd_graph_household_dissolve(args: argparse.Namespace) -> int:
    """``pepper graph household-dissolve HOUSEHOLD_ID [--into ID] [--json]``."""
    if (ids := _graph_ids(args, "household_id")) is None:
        return 2
    into = args.into.strip() if args.into is not None else None
    if into == "":
        _emit_error(args, "usage", "--into must not be blank.")
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_household_dissolve(ids[0], into)
        _emit(body, args, lambda: graph_view.household_dissolved(body))
        return 0

    return _run_personal(args, run, _report_graph_write_error)


#: What each reason code in a refused ``graph me`` mark (409 ``detail``) means.
_GRAPH_ME_REASONS = {
    "not_a_person": "that entity is not a person",
    "already_merged": "that entity is already merged into another; use the one it became",
    "groups_linked": "that entity is linked to a person elsewhere, so it cannot be marked as you",
    "household_address": "an address is a household's, shared with others, so it cannot be yours",
    "address_not_on_entity": "an address you named is not on that entity",
    "invalid_address": "that is not a usable email address",
    "no_addresses": "that entity has no email address to mark",
    "too_many_addresses": "too many addresses; mark up to 50 at a time",
}


def _report_graph_me_error(args: argparse.Namespace, exc: api_client.ApiError) -> int:
    """409: a reason code with its meaning. 503 ``groups_unavailable``: say to retry. The rest is
    :func:`_report_graph_error`."""
    code = (exc.detail or "").strip()
    if exc.status == 409:
        meaning = _GRAPH_ME_REASONS.get(code)
        message = f"Refused ({code}): {meaning}." if meaning else f"Refused: {code or 'conflict'}."
        _emit_error(args, "conflict", message, status=409)
        return 1
    if exc.status == 503 and code == "groups_unavailable":
        _emit_error(
            args,
            "server",
            "Refused (groups_unavailable): the service that links people could not be reached "
            "to check that entity. Try again in a moment.",
            status=503,
        )
        return 1
    return _report_graph_error(args, exc)


def cmd_graph_me(args: argparse.Namespace) -> int:
    """``pepper graph me [--json]``: ``GET /api/v1/graph/me``."""

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_me()
        envelope = _list_envelope(body.get("marks") or [])
        _emit(envelope, args, lambda: graph_view.me(body))
        return 0

    return _run_personal(args, run, _report_graph_me_error)


def cmd_graph_me_mark(args: argparse.Namespace) -> int:
    """``pepper graph me mark ENTITY_ID (--address A ... | --all) [--json]``."""
    if (ids := _graph_ids(args, "entity_id")) is None:
        return 2
    addresses = None
    if not args.all:
        addresses = [a.strip() for a in args.address]
        if not all(addresses):
            _emit_error(args, "usage", "--address must not be blank.")
            return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_me_mark(ids[0], addresses, every=args.all)
        _emit(body, args, lambda: graph_view.me_marked(body))
        return 0

    return _run_personal(args, run, _report_graph_me_error)


def cmd_graph_me_unmark(args: argparse.Namespace) -> int:
    """``pepper graph me unmark ADDRESS [--json]``: ``DELETE /api/v1/graph/me``."""
    if (ids := _graph_ids(args, "address")) is None:
        return 2

    def run(api: api_client.ApiClient) -> int:
        body = api.graph_me_unmark(ids[0])
        _emit(body, args, lambda: graph_view.me_unmarked(body))
        return 0

    return _run_personal(args, run, _report_graph_me_error)


def cmd_calendar_publish_show(args: argparse.Namespace) -> int:
    """``pepper calendar publish [show] [--json]``: ``GET /api/v1/calendars/feed``."""

    def run(api: api_client.ApiClient) -> int:
        body = api.calendar_feed()
        _emit(body, args, lambda: calendar_publish_view.status(body))
        return 0

    return _run_personal(args, run, _report_feed_error)


def _emit_link(body: dict[str, Any], args: argparse.Namespace, *, rotated: bool) -> None:
    """Print the one-time address. It is a credential: stdout only, never a log or a cache."""
    _emit(body, args, lambda: calendar_publish_view.link(body, rotated=rotated))
    if not _json_mode(args):
        render.info("Copy it now: the address can't be shown again. 'pepper calendar publish")
        render.info("rotate' makes a new one, and the old one stops working for good.")


def _feed_consent_gate(
    args: argparse.Namespace, detail: dict[str, Any], declined: str
) -> int | None:
    """The shared consent step of ``publish on`` and ``publish set``, for a 409
    ``consent_required``: ``None`` once a person on a terminal agreed (the caller retries with
    consent), else the exit code. Anything but a terminal is refused with the disclosure and
    never prompted; a "no" prints ``declined`` and exits 1, since nothing was done. Consent is
    never assumed."""
    disclosure = str(detail.get("disclosure") or detail.get("message") or "")
    named = [
        str(c.get("label") or c.get("id"))
        for c in detail.get("calendars") or []
        if isinstance(c, dict)
    ]
    if _json_mode(args) or not _stdin_is_tty():
        which = f" Calendars: {', '.join(named)}." if named else ""
        _emit_error(
            args,
            "usage",
            f"consent is needed: {disclosure}{which} Show this to the person, and only if "
            "they agree run the command again with --consent.",
            status=409,
        )
        return 2
    render.info(disclosure)
    if named:
        render.info("Calendars that would be published:")
        for label in named:
            render.info(f"  - {label}")
    question = "Publish your Google calendar events at the private address? [y/N] "
    if _prompt(question).lower() not in ("y", "yes"):
        render.info(declined)
        return 1
    return None


def cmd_calendar_publish_on(args: argparse.Namespace) -> int:
    """``pepper calendar publish on [--consent] [--json]``: ``POST /api/v1/calendars/feed/enable``.

    A first publish that includes Google calendars answers 409 ``consent_required`` with the
    disclosure and the calendars; a terminal sees both and is asked, otherwise the command
    refuses unless ``--consent`` was given (same step as ``publish set``). Nothing is published
    until consent is sent, and the consent names the calendars that answer listed, so the
    server publishes no calendar the person was not shown. ``--consent`` agrees to the
    calendars the server names on this run, without asking."""

    def run(api: api_client.ApiClient) -> int:
        try:
            body = api.calendar_feed_enable()
        except api_client.ApiError as exc:
            detail = _feed_error_body(exc)
            if exc.status != 409 or detail.get("code") != "consent_required":
                raise
            if not args.consent:
                code = _feed_consent_gate(args, detail, "Aborted. Nothing was published.")
                if code is not None:
                    return code
            named = [
                str(c["id"])
                for c in detail.get("calendars") or []
                if isinstance(c, dict) and c.get("id")
            ]
            try:
                body = api.calendar_feed_enable(consent_to=named)
            except httpx.RequestError as lost:
                # The server may have published and the one-time address is lost with the
                # answer; "couldn't reach" alone would send the person to rerun `on`, which
                # then only says it is already on (VR-b2a76a64).
                _emit_error(
                    args,
                    "network",
                    f"The answer was lost ({lost}), so publishing may have started without "
                    "showing the address. Check with `pepper calendar publish show`; if it is "
                    "on, `pepper calendar publish rotate` makes a new address.",
                )
                return 1
        _emit_link(body, args, rotated=False)
        return 0

    return _run_personal(args, run, _report_feed_error)


def cmd_calendar_publish_off(args: argparse.Namespace) -> int:
    """``pepper calendar publish off [--yes] [--json]``: ``POST /api/v1/calendars/feed/disable``.

    Confirms first (``--yes`` without a terminal; a no exits 1, like a declined consent): stopping
    is final, the address stops working for good and anything subscribed to it shows nothing
    new."""
    if (
        code := _confirm_destructive(
            args,
            "Stop publishing? The address stops working for good, and anything subscribed to "
            "it shows nothing new.",
            yes=args.yes,
            refusal="stopping is final and breaks every existing subscription; pass --yes to "
            "run it without a prompt",
            declined=1,
        )
    ) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        body = api.calendar_feed_disable()
        _emit(body, args, lambda: render.info("Publishing is off. The address no longer works."))
        return 0

    return _run_personal(args, run, _report_feed_error)


def cmd_calendar_publish_rotate(args: argparse.Namespace) -> int:
    """``pepper calendar publish rotate [--yes] [--json]``: ``POST /api/v1/calendars/feed/rotate``.

    Confirms first (``--yes`` without a terminal; a no exits 1, like a declined consent): every
    calendar app subscribed to the old address stops getting updates."""
    if (
        code := _confirm_destructive(
            args,
            "Rotating makes a new address; every subscription to the old one stops working. Go on?",
            yes=args.yes,
            refusal="rotating breaks every existing subscription; pass --yes to run it without "
            "a prompt",
            declined=1,
        )
    ) is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        _emit_link(api.calendar_feed_rotate(), args, rotated=True)
        return 0

    return _run_personal(args, run, _report_feed_error)


_FEED_ID_FLAGS: tuple[tuple[str, str, str], ...] = (
    ("add_calendar", "calendars", "calendar"),
    ("remove_calendar", "calendars", "calendar"),
    ("add_follow", "follows", "follow"),
    ("remove_follow", "follows", "follow"),
    ("titles_on", "calendars", "calendar"),
    ("titles_off", "calendars", "calendar"),
)


def _feed_ids(args: argparse.Namespace, current: dict[str, Any]) -> dict[str, list[str]]:
    """The ids the ``set`` flags name, looked up once in the status ``current``: a retry after
    the consent prompt keeps these, so a calendar renamed meanwhile cannot make a name match
    one the person was not shown."""
    view = calendar_publish_view
    ids = {
        flag: [
            view.resolve(name, list(current.get(rows) or []), kind) for name in getattr(args, flag)
        ]
        for flag, rows, kind in _FEED_ID_FLAGS
    }
    switchable = {str(c["id"]) for c in current.get("calendars") or [] if c.get("titles_switch")}
    for name, cid in zip(args.titles_on, ids["titles_on"], strict=True):
        if cid not in switchable:
            # Not in the hidden list either, so the server would never see it: say so here
            # rather than send an unchanged list and report success.
            raise view.SourceError(f"--titles-on: {name!r} has no titles switch")
    return ids


def _feed_changes(
    args: argparse.Namespace, current: dict[str, Any], ids: dict[str, list[str]]
) -> dict[str, Any]:
    """The PATCH body for ``set``: the flags given as ``ids``, with the full replacement lists
    worked out from the status ``current`` (the lists are whole). An id no longer in
    ``current`` (removed since it was looked up) stops the command."""
    cals, follows = list(current.get("calendars") or []), list(current.get("follows") or [])
    present = {
        "calendars": {str(c["id"]) for c in cals},
        "follows": {str(f["id"]) for f in follows},
    }
    for flag, rows, kind in _FEED_ID_FLAGS:
        if gone := [i for i in ids[flag] if i not in present[rows]]:
            raise calendar_publish_view.SourceError(f"that {kind} is gone ({', '.join(gone)})")
    changes: dict[str, Any] = {}
    if ids["add_calendar"] or ids["remove_calendar"]:
        chosen = [str(c["id"]) for c in cals if c.get("included")]
        chosen = [i for i in chosen if i not in ids["remove_calendar"]]
        chosen += [i for i in dict.fromkeys(ids["add_calendar"]) if i not in chosen]
        changes["calendars"] = chosen
    if ids["add_follow"] or ids["remove_follow"]:
        off = [str(f["id"]) for f in follows if not f.get("included")]
        off = [i for i in off if i not in ids["add_follow"]]
        off += [i for i in dict.fromkeys(ids["remove_follow"]) if i not in off]
        changes["follows_off"] = off
    if ids["titles_on"] or ids["titles_off"]:
        hidden = [str(c["id"]) for c in cals if c.get("titles_switch") and not c.get("titles")]
        hidden = [i for i in hidden if i not in ids["titles_on"]]
        hidden += [i for i in dict.fromkeys(ids["titles_off"]) if i not in hidden]
        changes["titles_off"] = hidden
    for key in ("detail", "meals", "workouts", "todos"):
        if getattr(args, key) is not None:
            changes[key] = getattr(args, key)
    return changes


def cmd_calendar_publish_set(args: argparse.Namespace) -> int:
    """``pepper calendar publish set [--add-calendar C]… [--remove-calendar C]… [--add-follow F]…
    [--remove-follow F]… [--titles-off C]… [--titles-on C]… [--detail busy|full]
    [--meals|--no-meals] [--workouts|--no-workouts] [--todos|--no-todos] [--consent] [--json]``:
    ``PATCH /api/v1/calendars/feed/sources``.

    Reads the status once to turn labels into ids and to send whole replacement lists, then
    sends only what changed. On ``consent_required`` a terminal sees the server's disclosure and
    is asked; otherwise the command refuses unless ``--consent`` was given. Consent is never
    assumed."""
    given = (
        args.add_calendar
        or args.remove_calendar
        or args.add_follow
        or args.remove_follow
        or args.titles_off
        or args.titles_on
        or any(getattr(args, k) is not None for k in ("detail", "meals", "workouts", "todos"))
    )
    if not given:
        _emit_error(args, "usage", "nothing to change: give at least one flag (see --help)")
        return 2

    def run(api: api_client.ApiClient) -> int:
        try:
            current = api.calendar_feed()
            ids = _feed_ids(args, current)
            changes = _feed_changes(args, current, ids)
        except calendar_publish_view.SourceError as exc:
            _emit_error(args, "usage", str(exc))
            return 2
        if args.consent:
            changes["consent"] = True
        try:
            body = api.calendar_feed_sources(changes)
        except api_client.ApiError as exc:
            detail = _feed_error_body(exc)
            if exc.status != 409 or detail.get("code") != "consent_required":
                raise
            code = _feed_consent_gate(args, detail, "Aborted. Nothing changed.")
            if code is not None:
                return code
            # The prompt can stay open for minutes: rebuild the lists from a fresh read, so
            # a change made on the page meanwhile is not undone (VR-28a942d3), keeping the
            # ids looked up before the prompt, the ones the person was shown.
            try:
                changes = _feed_changes(args, api.calendar_feed(), ids)
            except calendar_publish_view.SourceError as stale:
                _emit_error(args, "usage", f"{stale}; nothing changed")
                return 2
            body = api.calendar_feed_sources({**changes, "consent": True})
        _emit(body, args, lambda: calendar_publish_view.status(body))
        return 0

    return _run_personal(args, run, _report_feed_error)


def cmd_preferences_show(args: argparse.Namespace) -> int:
    """``pepper preferences show [--json]``: ``GET /api/v1/calendars/preferences`` without the
    page's own ``timezones`` menu and ``maps`` flag."""

    def run(api: api_client.ApiClient) -> int:
        prefs = preferences_view.public(api.get_calendar_preferences())
        known = _known_calendars(api) if prefs.get("hidden_calendar_ids") else []
        _emit(prefs, args, lambda: account_render.preferences(prefs, known))
        return 0

    return _run_personal(args, run, _report_account_error)


def _names(value: str | None, flag: str) -> list[str]:
    names = [n.strip().lower() for n in (value or "").split(",") if n.strip()]
    unknown = [n for n in names if n not in preferences_view.SWITCHES]
    if unknown:
        raise preferences_view.PrefsError(
            f"{flag}: unknown {', '.join(unknown)}; use {', '.join(preferences_view.SWITCHES)}"
        )
    return names


def _known_calendars(api: api_client.ApiClient) -> list[dict[str, Any]]:
    """The caller's calendars (``id``, ``name``) as the range read lists them; none when the
    read fails."""
    try:
        start = next_view.user_now(api).date().isoformat()
        return list(api.calendar_range(start=start, days=1).get("calendars") or [])
    except (api_client.ApiError, httpx.RequestError):
        return []


def _hidden_after(
    api: api_client.ApiClient, current: dict[str, Any], hide: list[str], show: list[str]
) -> list[str]:
    """The hidden-calendar ids once ``hide`` is added to and ``show`` taken from the stored
    list; ``show`` of ``all`` empties it."""
    show_all = [s.lower() for s in show] == ["all"]
    named = hide + ([] if show_all else show)
    known = _known_calendars(api) if named else []
    if named and not known:
        raise preferences_view.PrefsError(
            "Could not read your calendars to check that name, so nothing changed. Try again."
        )
    hidden = list(current.get("hidden_calendar_ids") or [])
    if show_all:
        hidden = []
    else:
        hidden = [i for i in hidden if i not in preferences_view.resolve_calendars(show, known)]
    added = preferences_view.resolve_calendars(hide, known)
    return hidden + [i for i in added if i not in hidden]


def cmd_preferences_edit(args: argparse.Namespace) -> int:
    """``pepper preferences edit [--timezone Z] [--home-address T] [--work-address T]
    [--work-days D] [--work-start T] [--work-end T] [--show N] [--hide N] [--meal M]…
    [--workout-at T] [--workout-minutes N] [--hide-calendar C]… [--show-calendar C]…
    [--week-start D] [--view-days N] [--json]``: ``POST /api/v1/calendars/preferences``
    with only the fields given (the server keeps the rest). Answers the saved preferences.
    Times, zones and addresses are sent as typed; the server checks them and its 422 is shown."""
    pv = preferences_view
    try:
        parsed: dict[str, Any] = {
            "timezone": args.timezone,
            "home_address": args.home_address,
            "work_address": args.work_address,
            "work_days": pv.parse_days(args.work_days) if args.work_days is not None else None,
            "work_start": args.work_start,
            "work_end": args.work_end,
            "show": _names(args.show, "--show"),
            "hide": _names(args.hide, "--hide"),
            "meals": [pv.parse_meal(m) for m in args.meal or []],
            "workout_at": args.workout_at,
            "workout_minutes": args.workout_minutes,
            "run_minutes": args.run_minutes,
            "break_minutes": args.break_minutes,
            "week_start": (
                pv.parse_week_start(args.week_start) if args.week_start is not None else pv.KEEP
            ),
            "view_days": pv.parse_view_days(args.view_days) if args.view_days is not None else None,
        }
        both = set(parsed["show"]) & set(parsed["hide"])
        if both:
            raise pv.PrefsError(f"--show and --hide both name {', '.join(sorted(both))}")
    except pv.PrefsError as exc:
        _emit_error(args, "usage", str(exc))
        return 2
    # An empty list from --show/--hide/--meal means the flag was not given; --work-days none
    # is an empty list too, and it is a change (clear the work days), so only None counts there.
    hide_cal, show_cal = args.hide_calendar or [], args.show_calendar or []
    if (
        parsed["work_days"] is None
        and not (hide_cal or show_cal or args.week_start)
        and all(v is None or v in ([], pv.KEEP) for v in parsed.values())
    ):
        _emit_error(args, "usage", "nothing to change: give at least one flag (see --help)")
        return 2

    def run(api: api_client.ApiClient) -> int:
        needs_current = (
            bool(parsed["meals"])
            or parsed["workout_at"] is not None
            or parsed["workout_minutes"] is not None
        )
        by_calendar = bool(hide_cal or show_cal)
        current = api.get_calendar_preferences() if needs_current or by_calendar else {}
        try:
            if by_calendar:
                parsed["hidden_calendars"] = _hidden_after(api, current, hide_cal, show_cal)
            changes = pv.build_changes(current, **parsed)
        except pv.PrefsError as exc:
            _emit_error(args, "usage", str(exc))
            return 2
        saved = pv.public(api.set_calendar_preferences(changes))
        known = _known_calendars(api) if saved.get("hidden_calendar_ids") else []
        _emit(saved, args, lambda: account_render.preferences(saved, known))
        return 0

    return _run_personal(args, run, _report_account_error)


# ---------------------------------------------------------------------------
# research-projects and research-items (planning/research-projects.md), read side


class _ContainerFlagParser(argparse.ArgumentParser):
    """A ``research-items`` leaf: a missing ``--project`` says how to pass it.

    The IA keeps a container a flag, required on every verb of the child noun, never a
    positional (IA §3 rule 2: it has no "yours" default, and a positional would make
    ``research-items show 3`` ambiguous between a project and an item). A person who types the
    project where the flag goes (``research-items list monitor-research``) otherwise gets only
    "the following arguments are required: --project"."""

    def error(self, message: str) -> NoReturn:
        if "--project" in message:
            message += (
                f" (the project is a flag here, not a positional: {self.prog} --project NAME)"
            )
        super().error(message)


def _project_parent() -> argparse.ArgumentParser:
    """``--project PROJECT``, required: the container flag of a noun that exists only inside a
    research project (IA §3 rule 2)."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--project",
        metavar="PROJECT",
        required=True,
        help="Research project: its name, a unique name prefix, or its UUID (always this flag, "
        "never a positional).",
    )
    return parent


def _research_room() -> argparse.ArgumentParser:
    """``--room ROOM`` for the research leaves (optional: without it, your own projects only)."""
    return _room_parent(omitted="Omit to act on your own research projects.")


_RESEARCH_LIMIT_MAX = 200
_RESEARCH_PROJECT_HELP = "Research project: its name, a unique name prefix, or its UUID."


def _register_research_commands(sub: Any) -> None:
    """``research-projects`` and ``research-items``: reads, then the personal write and run
    commands (rooms follow, ``planning/research-projects.md`` §12)."""
    p_proj = sub.add_parser(
        "research-projects",
        help=(
            "Your research projects, or a room's with --room: a brief, a ledger of what Pepper "
            "found and a report. ``list``/``show`` (``--report`` for the report)/``runs`` to "
            "read them; ``create``, ``edit``, ``run`` (``--wait``), ``steer``, ``pause`` and "
            "``resume`` to work them. In a room any member reads and steers; the owner role "
            "creates, edits, runs, pauses and resumes."
        ),
    )
    sub_proj = p_proj.add_subparsers(dest="research_projects_action", required=True)

    p = sub_proj.add_parser(
        "list",
        help=(
            "List your research projects, or a room's with --room (active ones unless --status "
            "says otherwise). Any room member."
        ),
        parents=[_research_room(), _json_parent],
    )
    p.add_argument(
        "--status",
        choices=research_view.LIST_STATUSES,
        default="active",
        help="Which projects: active (default), paused, or all (also stopped ones).",
    )
    p.set_defaults(handler=cmd_research_projects_list)

    p = sub_proj.add_parser(
        "show",
        help=(
            "One project: brief, schedule, last run, ledger counts and open questions. "
            "Any room member."
        ),
        parents=[_research_room(), _json_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.add_argument(
        "--report",
        action="store_true",
        help="Print the project's report (markdown) instead of its summary.",
    )
    p.set_defaults(handler=cmd_research_projects_show)

    p = sub_proj.add_parser(
        "runs",
        help=(
            "What a project has run, newest first, with what started each one (scheduled, "
            "or manual and who pressed run). Any room member."
        ),
        parents=[_research_room(), _json_parent, _before_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.add_argument(
        "--limit",
        type=int,
        default=50,
        metavar="N",
        help=f"Number of runs (default 50, max {_RESEARCH_LIMIT_MAX}).",
    )
    p.set_defaults(handler=cmd_research_projects_runs)

    p = sub_proj.add_parser(
        "create",
        help=(
            "Create a research project that runs only when you say so. The brief comes from "
            "$EDITOR, --file PATH, or --file - for stdin. With --room it is a room owner's, "
            "every member sees it, and it asks y/N (--yes without a terminal)."
        ),
        parents=[_research_room(), _json_parent, _yes_parent],
    )
    p.add_argument(
        "name",
        metavar="NAME",
        help=(
            "Lowercase letters and digits joined by single hyphens, at most 64 characters "
            "(^[a-z0-9]+(-[a-z0-9]+)*$); unique among your projects (or the room's)."
        ),
    )
    p.add_argument(
        "--file",
        metavar="BRIEF",
        help="Read the brief from this path, or '-' to read stdin, instead of $EDITOR.",
    )
    p.add_argument(
        "--skill",
        metavar="SKILL",
        help=(
            "The skill each run follows (default: the server's web-research). In a room it "
            "must be granted to the room: one of your own skills, or a built-in if you own "
            "the room (pepper skills share NAME --room ROOM)."
        ),
    )
    p.add_argument(
        "--policy",
        choices=research_view.POLICIES,
        default=research_view.DEFAULT_POLICY,
        help=(
            "How findings are delivered: drip (a few at a time, the default) or digest "
            "(together, in one go)."
        ),
    )
    p.add_argument(
        "--source-url", metavar="URL", help="A page the runs should start from (optional)."
    )
    p.set_defaults(handler=cmd_research_projects_create)

    p = sub_proj.add_parser(
        "edit",
        help=(
            "Change a project: its brief ($EDITOR when no other flag is given, or --file PATH, "
            "or --file - for stdin), its filters (--filter, repeatable, replaces the whole "
            "list; --clear filters empties it) and its schedule (--cron turns one on, after "
            "a y/N question that needs --yes without a terminal, or changes the one it has; "
            "--clear schedule turns it off and keeps the run history). In a room: owner role "
            "only, --cron asks y/N every time (--yes without a terminal), and --topic picks the "
            "topic scheduled runs post to."
        ),
        parents=[_research_room(), _json_parent, _yes_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.add_argument(
        "--file",
        metavar="BRIEF",
        help="Read the new brief from this path, or '-' to read stdin, instead of $EDITOR.",
    )
    p.add_argument(
        "--filter",
        action="append",
        metavar="FILTER",
        help="A standing rule for every run. Repeat for several; they replace the current list.",
    )
    p.add_argument(
        "--clear",
        choices=research_view.CLEARABLE,
        help=(
            "filters: empty the project's filters. schedule: turn the schedule off; the project "
            "stays and keeps its run history, and --cron turns it on again."
        ),
    )
    p.add_argument(
        "--cron",
        metavar="CRON",
        help=(
            "Run on this schedule, for example '0 9 * * 0' (Sundays at 09:00). Turning a "
            "schedule on commits to recurring runs, so it asks y/N on a terminal and needs "
            "--yes otherwise; changing one that exists does not ask, except in a room, where "
            "every change asks."
        ),
    )
    p.add_argument(
        "--timezone",
        metavar="TZ",
        help=(
            "The zone --cron is read in, for example America/Los_Angeles. Only with --cron; "
            "the default is your profile timezone."
        ),
    )
    p.add_argument(
        "--topic",
        metavar="TOPIC",
        help=(
            "With --room and --cron: the topic of the room each scheduled run posts to (its "
            "name or UUID; default the room's own delivery). The server refuses while topic "
            "delivery is off."
        ),
    )
    p.set_defaults(handler=cmd_research_projects_edit)

    p = sub_proj.add_parser(
        "run",
        help=(
            "Start a run now. Returns the receipt at once; --wait waits for the run to end "
            "(exit 4 if --timeout runs out first; the run goes on). A run already queued or "
            "running is attached to, not repeated. In a room: owner role, asks y/N "
            "(--yes without a terminal); the room's account owner pays."
        ),
        parents=[_research_room(), _json_parent, _wait_parent, _yes_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.set_defaults(handler=cmd_research_projects_run)

    p = sub_proj.add_parser(
        "steer",
        help=(
            "Give the project's next run guidance. TEXT is the words after PROJECT, or '-' to "
            "read stdin. --question QN answers one of the report's open questions. In a room any "
            "member may; the text is attributed to you, read by every member, and asks y/N "
            "(--yes without a terminal)."
        ),
        parents=[_research_room(), _json_parent, _yes_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.add_argument("text", nargs="*", metavar="TEXT", help="The guidance; '-' reads stdin.")
    p.add_argument(
        "--question",
        metavar="QN",
        help="The open question (q1, q2, ...) this answers, as 'show' lists them.",
    )
    p.add_argument(
        "--withdraw",
        metavar="NOTE_ID",
        help=(
            "Take back a steering note no run has read yet, instead of adding one. NOTE_ID is "
            "the note's id from 'show --json'. In a room only the note's author may."
        ),
    )
    p.set_defaults(handler=cmd_research_projects_steer)

    p = sub_proj.add_parser(
        "pause",
        help=(
            "Pause a project (and its schedule, if it has one). Already paused is fine. "
            "In a room: owner role."
        ),
        parents=[_research_room(), _json_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.set_defaults(handler=cmd_research_projects_pause)

    p = sub_proj.add_parser(
        "resume",
        help="Resume a paused project. It does not run the project. In a room: owner role.",
        parents=[_research_room(), _json_parent],
    )
    p.add_argument("project", metavar="PROJECT", help=_RESEARCH_PROJECT_HELP)
    p.set_defaults(handler=cmd_research_projects_resume)

    p_items = sub.add_parser(
        "research-items",
        help=(
            "The ledger of one research project: what Pepper found. ``list`` it (numbered), "
            "then ``show``, ``take`` or ``reconsider`` one by number. Every command takes "
            "--project (with --room, a project of that room). Any room member."
        ),
    )
    sub_items = p_items.add_subparsers(
        dest="research_items_action", required=True, parser_class=_ContainerFlagParser
    )

    p = sub_items.add_parser(
        "list",
        help="List a project's ledger, numbered, newest first.",
        parents=[_research_room(), _project_parent(), _json_parent, _before_parent],
    )
    p.add_argument(
        "--state",
        action="append",
        choices=research_view.ITEM_STATES,
        metavar="STATE",
        help=(
            "Only items in this state (repeat for several): "
            f"{', '.join(research_view.ITEM_STATES)}."
        ),
    )
    p.add_argument(
        "--limit",
        type=int,
        default=50,
        metavar="N",
        help=f"Number of items (default 50, max {_RESEARCH_LIMIT_MAX}).",
    )
    p.set_defaults(handler=cmd_research_items_list)

    item_help = "A number from the last 'research-items list' of this project, or an item id."
    p = sub_items.add_parser(
        "show",
        help="One ledger item in full.",
        parents=[_research_room(), _project_parent(), _json_parent],
    )
    p.add_argument("item", metavar="ITEM", help=item_help)
    p.set_defaults(handler=cmd_research_items_show)

    p = sub_items.add_parser(
        "take",
        help=(
            "Mark an accepted or delivered item as taken (you went with it). Already taken is fine."
        ),
        parents=[_research_room(), _project_parent(), _json_parent],
    )
    p.add_argument("item", metavar="ITEM", help=item_help)
    p.set_defaults(handler=cmd_research_items_take)

    p = sub_items.add_parser(
        "reconsider",
        help="Put a rejected item back as a candidate, with a reason it deserves another look.",
        parents=[_research_room(), _project_parent(), _json_parent],
    )
    p.add_argument("item", metavar="ITEM", help=item_help)
    p.add_argument(
        "--reason",
        metavar="TEXT",
        help="Why it deserves another look (the server refuses a blank one).",
    )
    p.set_defaults(handler=cmd_research_items_reconsider)


#: The research leaves that need the room's owner role (``planning/research-projects.md`` §9.3).
_RESEARCH_OWNER_VERBS = frozenset({"create", "edit", "run", "pause", "resume"})


def _report_research_api_error(
    exc: api_client.ApiError, args: argparse.Namespace | None = None
) -> int:
    """:func:`_report_api_error` for the research leaves, with one difference: a 4xx refusal
    (other than 401) whose detail is the server's own sentence for the person ("the project is
    paused", "no such research project") is printed as that sentence, without the
    ``Server returned 409:`` prefix (``planning/research-projects.md`` §8). The status stays in
    the J8 ``status`` field. Without a detail, or for any other status, the shared format
    stands. The shared helper is not changed: other commands keep their prefix."""
    if exc.detail and 400 <= exc.status < 500 and exc.status != 401:
        _emit_error(
            args,
            _error_code_for_status(exc.status),
            exc.detail,
            status=exc.status,
            soft_wrap=True,
        )
        return 1
    return _report_api_error(exc, args)


def _report_research_error(exc: api_client.ApiError, args: argparse.Namespace | None = None) -> int:
    """The research leaves' reporter (``planning/research-projects.md`` §8).

    A 403 whose ``code`` says the feature is switched off is a fact about the server, said in
    one sentence. Any other 403 under ``--room`` on an owner-role leaf is the role gate. A 404
    under ``--room`` is the uniform room 404 (no such room, or you are not in it) unless the
    server names a research project, item or run, which is reported as the server says it.
    Every other failure is :func:`_report_research_api_error`."""
    room = getattr(args, "room", None)
    if exc.status == 403:
        code = api_client.error_code(exc)
        if code == "research_projects_disabled":
            message = "Research projects are not enabled on this Pepper server."
        elif code == "research_group_projects_disabled":
            message = "Research projects in rooms are not enabled on this Pepper server."
        else:
            verb = getattr(args, "research_projects_action", None)
            if room and verb in _RESEARCH_OWNER_VERBS and code is None:
                message = f"Only a room owner can {verb} a room's research project."
                if exc.detail:
                    message += f" {exc.detail}"
                _emit_error(args, "forbidden", message, status=403, soft_wrap=True)
                return 1
            return _report_research_api_error(exc, args)
        _emit_error(args, "forbidden", message, status=403)
        return 1
    if room and exc.status == 422 and api_client.error_code(exc) == "skill_not_granted":
        skill = shlex.quote(getattr(args, "skill", None) or "web-research")
        hint = f"Grant it with: pepper skills share {skill} --room {shlex.quote(room)}"
        message = f"{exc.detail}\n{hint}" if exc.detail else hint
        _emit_error(args, "validation", message, status=422, soft_wrap=True)
        return 1
    if room and exc.status == 404 and not (exc.detail or "").lower().startswith("no such research"):
        return _report_room_error(exc, args)
    return _report_research_api_error(exc, args)


def _research_limit_ok(args: argparse.Namespace) -> bool:
    if not 1 <= args.limit <= _RESEARCH_LIMIT_MAX:
        _emit_error(args, "usage", f"--limit must be between 1 and {_RESEARCH_LIMIT_MAX}")
        return False
    return True


def _resolve_research_project(
    api: api_client.ApiClient,
    ref: str,
    *,
    args: argparse.Namespace,
    group_id: str | None = None,
) -> str | None:
    """A project's id from a name, a unique case-insensitive name prefix or a UUID (which passes
    straight through; the server refuses one that is not in scope). The lookup lists the
    projects of every status of your own, or of the room ``group_id`` names. ``None`` after the
    error is reported (exit 2).

    A UUID comes back in its canonical lowercase form, the form the server's ids take, so the
    project a listing is saved under compares equal however the id was typed."""
    if _valid_uuid(ref):
        return ref.lower()
    match, candidates = _match_by_name(
        ref, api.list_research_projects(group_id=group_id).items, name_of=lambda p: p.name
    )
    if match is not None:
        return match.id
    if candidates:
        listing = ", ".join(f"{p.name!r} ({p.id})" for p in candidates)
        _emit_error(
            args,
            "ambiguous",
            f"{ref!r} matches more than one research project: {listing}",
            soft_wrap=True,
        )
    elif group_id is not None:
        _emit_error(
            args,
            "not_found",
            f"no research project named {ref!r} in that room — "
            f"run 'pepper research-projects list --room {shlex.quote(args.room or 'ROOM')} "
            "--status all'",
            soft_wrap=True,
        )
    else:
        _emit_error(
            args,
            "not_found",
            f"no research project named {ref!r} — run 'pepper research-projects list --status all'",
            soft_wrap=True,
        )
    return None


def _research_target(
    api: api_client.ApiClient, args: argparse.Namespace
) -> tuple[str | None, str | None]:
    """``(room id or None, project id or None)`` for a leaf with ``--room`` and a project.

    The room is resolved as every other ``--room`` is (:func:`_opt_group`); the project is
    then looked up among that room's projects, or yours without ``--room``. The project is
    ``None`` after the error is reported (exit 2).

    The room id comes back in its canonical lowercase form, as the project's does, so a listing
    saved under a room compares equal whether the room was named, or its UUID typed in either
    case."""
    group_id = _opt_group(api, args.room, args=args)
    group_id = group_id.lower() if group_id is not None else None
    return group_id, _resolve_research_project(api, args.project, args=args, group_id=group_id)


def cmd_research_projects_list(args: argparse.Namespace) -> int:
    """``pepper research-projects list [--room R] [--status active|paused|all] [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        page = api.list_research_projects(
            status=None if args.status == "all" else args.status, group_id=group_id
        )
        _emit_list(
            page.items,
            args,
            lambda: render.render_research_project_list(page.items),
            page.next_before,
        )
        return 0

    return _with_api(run, _report_research_error, args)


def cmd_research_projects_show(args: argparse.Namespace) -> int:
    """``pepper research-projects show PROJECT [--report] [--json]``.

    ``--report`` prints the report document's markdown as it is stored (as ``notes show`` does)
    minus the engine's trailing metadata marker line, or under ``--json`` the server's report
    object, marker and all.
    """

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        if args.report:
            report = api.get_research_report(project_id, group_id=group_id)
            _emit(
                report,
                args,
                lambda: render.render_markdown(
                    research_view.strip_report_marker(report.body or "")
                ),
            )
            return 0
        detail = api.get_research_project(project_id, group_id=group_id)

        def human() -> None:
            # Only the human view names the topic, so --json makes no topics call.
            topic_name = _research_delivery_topic_name(api, group_id, detail)
            render.render_research_project(detail, room=args.room, topic_name=topic_name)

        _emit(detail, args, human)
        return 0

    return _with_api(run, _report_research_error, args)


def _research_delivery_topic_name(
    api: api_client.ApiClient, group_id: str | None, detail: api_client.ResearchProjectDetail
) -> str | None:
    """The name of the room topic a schedule posts to, for ``show --room``. One extra call,
    only when the schedule names a topic; a failed lookup leaves the id to be shown."""
    schedule = detail.schedule
    if group_id is None or schedule is None or schedule.delivery_topic_id is None:
        return None
    try:
        topics = api.list_group_topics(group_id)
    except (api_client.ApiError, httpx.RequestError):
        return None
    return next((t.name for t in topics if t.topic_id == schedule.delivery_topic_id), None)


def cmd_research_projects_runs(args: argparse.Namespace) -> int:
    """``pepper research-projects runs PROJECT [--limit N] [--before CURSOR] [--json]``: the
    project's iterations (what actually executed), newest first. On the first page a queued or
    running manual run heads the list: it has no iteration until a worker claims it, so it is
    read from the project detail's ``inflight_run``."""
    if not _research_limit_ok(args):
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        page = api.list_research_iterations(
            project_id, limit=args.limit, before=args.before, group_id=group_id
        )
        inflight = None
        if args.before is None:
            inflight = api.get_research_project(project_id, group_id=group_id).inflight_run
            # Once a worker claims the run its iteration row exists: list it once.
            if inflight is not None and any(r.run_id == inflight.id for r in page.items):
                inflight = None
        # "you" on a manual row needs the caller's id; skip the call when no row has one.
        you = (
            api.whoami().user_id
            if not _json_mode(args)
            and (any(r.requested_by for r in page.items) or (inflight and inflight.requested_by))
            else None
        )
        _emit_list(
            page.items,
            args,
            lambda: render.render_research_runs(
                page.items, page.next_before, you=you, inflight=inflight
            ),
            page.next_before,
            inflight_run=_to_plain(inflight) if inflight is not None else None,
        )
        return 0

    return _with_api(run, _report_research_error, args)


def cmd_research_items_list(args: argparse.Namespace) -> int:
    """``pepper research-items list --project P [--state S]… [--limit N] [--before C] [--json]``.

    Numbers what it prints and remembers them (``research-items.json`` next to the credentials)
    for ``show N``, along with the project they belong to. JSON items carry ``n``.
    """
    import dataclasses

    if not _research_limit_ok(args):
        return 2

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        page = api.list_research_items(
            project_id, states=args.state, limit=args.limit, before=args.before, group_id=group_id
        )
        rows = [dataclasses.asdict(item) for item in page.items]
        problem = research_view.VIEW.save(
            [research_view.listing_row(r) for r in rows],
            {"project_id": project_id, "room_id": group_id},
        )
        if _listing_unusable(args, problem):
            return 1
        numbered = numbered_view.number(rows)
        _emit_list(
            numbered,
            args,
            lambda: render.render_research_item_list(
                numbered, page.next_before, project=args.project, states=args.state
            ),
            page.next_before,
            **_unsaved_meta(problem),
        )
        _warn_unsaved(args, problem)
        return 0

    return _with_api(run, _report_research_error, args)


def _research_item_id(
    args: argparse.Namespace, project_id: str, group_id: str | None = None
) -> str | None:
    """The item id ``ITEM`` names, or ``None`` after the error is reported (exit 2).

    A number resolves only against a listing of this very project (and the same room, or none),
    so it never lands on another ledger. An id, or a prefix of one the listing held, is passed on:
    the server refuses an item that is not in the project. Ids are hex, so ``ITEM`` is matched
    in lowercase, the form the listing saved them in."""
    command = research_view.list_command(args.project, args.room)
    view = numbered_view.NumberedView(
        research_view.VIEW.state_name, research_view.VIEW.noun, command
    )
    # One read of the saved list serves both the scope check and the resolve, so a listing of
    # another project saved in between cannot slip a number past the check.
    loaded = view.load()
    if numbered_view.NumberedView.is_number(args.item):
        # Whose list this is comes before whether the number is in it: a number from another
        # ledger is not "out of range", it is the wrong list.
        meta = loaded[1] if loaded is not None else {}
        saved_room = meta.get("room_id")
        project_differs = meta.get("project_id") != project_id
        room_differs = (saved_room.lower() if isinstance(saved_room, str) else saved_room) != (
            group_id.lower() if group_id is not None else None
        )
        if loaded is not None and (project_differs or room_differs):
            _emit_error(
                args,
                "usage",
                research_view.another_ledger(
                    args.project, args.room, project_differs=project_differs
                ),
                soft_wrap=True,
            )
            return None
    try:
        item_id, _row, _meta = view.resolve(args.item.lower(), snapshot=loaded)
    except numbered_view.RefError as exc:
        _emit_error(args, exc.code, str(exc), soft_wrap=True)
        return None
    if not _valid_uuid(item_id):
        _emit_error(
            args,
            "not_found",
            f"no research item {args.item!r} — use a number from '{command}', or an item id",
            soft_wrap=True,
        )
        return None
    return item_id


def cmd_research_items_show(args: argparse.Namespace) -> int:
    """``pepper research-items show --project P ITEM [--json]``."""

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        item_id = _research_item_id(args, project_id, group_id)
        if item_id is None:
            return 2
        detail = api.get_research_item(project_id, item_id, group_id=group_id)
        _emit(detail, args, lambda: render.render_research_item(detail))
        return 0

    return _with_api(run, _report_research_error, args)


# ---------------------------------------------------------------------------
# research-projects and research-items, write and run side (personal)


def _research_brief_in(args: argparse.Namespace) -> tuple[bool, str | None]:
    """The brief named by ``--file`` (path, or ``-`` for stdin), read before any network call.

    ``(ok, text)``: ``ok`` is ``False`` after the error is reported (exit 2); ``text`` is
    ``None`` when no ``--file`` was given, meaning the brief comes from ``$EDITOR``."""
    if args.file is None:
        return True, None
    body = _read_file_or_stdin(args.file, args)
    return body is not None, body


def _research_editor_refused(args: argparse.Namespace, why: str) -> bool:
    """True (after the J8 usage error) when ``$EDITOR`` would have to open and cannot: JSON
    mode never opens one (J2), and with no terminal there is nobody to type."""
    if _json_mode(args) or not _stdin_is_tty():
        _emit_error(args, "usage", f"{why}; there is no editor here, so pass --file PATH (or -)")
        return True
    return False


def _research_ref(args: argparse.Namespace, project: str | None = None) -> str:
    """``[--room R ]PROJECT`` quoted for a command line a message suggests running, so the hint
    finds the same project in the same room."""
    name = shlex.quote(args.project if project is None else project)
    return f"--room {shlex.quote(args.room)} {name}" if args.room else name


def _research_room_confirm(args: argparse.Namespace, prompt: str) -> int | None:
    """The room-write gate of ``create``, ``run``, ``steer`` and a schedule on or changed
    (``planning/research-projects.md`` §9.2): ``None`` to go ahead, else the exit code. It
    runs before any network call, so a refusal sends nothing. Without ``--room`` nothing
    asks: ``--yes`` is then a no-op."""
    if not args.room:
        return None
    return _confirm(prompt, yes=args.yes, args=args)


def cmd_research_projects_create(args: argparse.Namespace) -> int:
    """``pepper research-projects create NAME [--file BRIEF|-] [--skill S] [--policy drip|digest]
    [--source-url URL] [--json]``.

    A manual-only project: it runs when you ``run`` it. The brief is read before any network
    call. With ``--room`` it is the room's (owner role), every member sees it, and it asks
    y/N first; ``--yes`` is a no-op on a personal project (§9.2).
    """
    ok, brief = _research_brief_in(args)
    if not ok:
        return 2
    if brief is None and _research_editor_refused(args, "the brief is the project's body"):
        return 2
    if brief is None:
        brief = _open_in_editor("")
        if brief is None:
            return 2
    if not brief.strip():
        _emit_error(args, "usage", "the brief is empty — aborting")
        return 2
    code = _research_room_confirm(
        args,
        f"Create research project {sanitize_line(args.name)!r} in room "
        f"{sanitize_line(args.room or '')}? Every member of the room will see it.",
    )
    if code is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        group_id = _opt_group(api, args.room, args=args)
        detail = api.create_research_project(
            name=args.name,
            brief=brief,
            delivery_policy=args.policy,
            skill_name=args.skill,
            source_url=args.source_url,
            group_id=group_id,
        )

        def human() -> None:
            ref = _research_ref(args, detail.name)
            render.info(
                f"Created research project {detail.name!r}. Run it with: "
                f"pepper research-projects run {ref}",
                soft_wrap=True,
            )
            print(sanitize_line(detail.id))

        _emit(detail, args, human)
        return 0

    return _with_api(run, _report_research_error, args)


def _research_failure(
    exc: api_client.ApiError | httpx.RequestError,
) -> tuple[str, int | None, str, bool]:
    """``(J8 code, status, cause, unsent)`` for a failed write. ``unsent`` is True when the
    server cannot have applied it: a 4xx, or a failure before the request left. A 5xx (a
    gateway's 504 included) or a lost response may follow a saved write."""
    if isinstance(exc, api_client.ApiError):
        cause = f"server returned {exc.status}" + (f": {exc.detail}" if exc.detail else "")
        return _error_code_for_status(exc.status), exc.status, cause, exc.status < 500
    return (
        "network",
        None,
        f"couldn't reach the server: {exc}",
        isinstance(exc, _UNSENT_REQUEST_ERRORS),
    )


def _research_partial_failure(
    args: argparse.Namespace,
    exc: api_client.ApiError | httpx.RequestError,
    *,
    applied: list[str],
    failed: str,
) -> int:
    """Report a write that failed after earlier writes of the same ``edit`` had applied.

    ``applied`` names the parts already saved (``["brief", "filters"]``); ``failed`` is the
    part that did not go through (``"filters"`` or ``"schedule"``), or ``"read-back"`` when
    every write went through and only reading the project back failed. Two sentences, as for
    any two-call edit: the part was not changed, or, when the answer may have been lost, that
    it could not be confirmed and how to check."""
    code, status, cause, unsent = _research_failure(exc)
    parts = (", ".join(applied[:-1]) + " and " + applied[-1]) if len(applied) > 1 else applied[0]
    done = parts + (" was updated" if len(applied) == 1 else " were updated")
    if failed == "read-back":
        message = (
            f"The {done}, but reading the project back failed ({cause}); check with: "
            f"pepper research-projects show {_research_ref(args)}"
        )
    elif unsent:
        verb = "was" if failed == "schedule" else "were"
        message = f"The {done}, but the {failed} {verb} not changed ({cause})."
    else:
        noun = "filter change" if failed == "filters" else "schedule change"
        message = (
            f"The {done}, but the {noun} could not be confirmed ({cause}); check with: "
            f"pepper research-projects show {_research_ref(args)}"
        )
    _emit_error(args, code, message, status=status, soft_wrap=True)
    return 1


def cmd_research_projects_edit(args: argparse.Namespace) -> int:
    """``pepper research-projects edit [--room R] PROJECT [--file BRIEF|-] [--filter F]…
    [--clear filters] [--cron C [--timezone TZ] [--topic T]] [--clear schedule] [--yes] [--json]``.

    ``--file`` replaces the brief. ``--filter`` (repeatable) or ``--clear filters`` replaces
    the whole filter list. ``--cron`` turns the schedule on (asking y/N first, before anything
    is written; ``--yes`` without a terminal) or, when the project already has one, changes it
    on the scheduled-tasks route without asking. ``--clear schedule`` turns it off and keeps
    the run history. In a room (owner role) ``--cron`` asks every time, enabling or changing,
    before anything is written, and ``--topic`` names the topic scheduled runs post to; a room
    schedule change goes on the room's scheduled-tasks route. Writes go brief, filters,
    schedule. With none of these flags, ``$EDITOR`` opens on the brief; with no terminal that
    is exit 2. A brief left unchanged sends nothing. Answers the project.
    """
    if args.filter and args.clear == "filters":
        _emit_error(args, "usage", "--filter and --clear filters contradict each other; pass one")
        return 2
    if args.filter and any(not f.strip() for f in args.filter):
        _emit_error(args, "usage", "--filter needs some text")
        return 2
    if args.timezone is not None and args.cron is None:
        _emit_error(args, "usage", "--timezone needs --cron")
        return 2
    if args.topic is not None and (args.cron is None or not args.room):
        _emit_error(args, "usage", "--topic needs --room and --cron")
        return 2
    if args.topic is not None and not args.topic.strip():
        _emit_error(args, "usage", "--topic needs a topic name or id")
        return 2
    if args.cron is not None and args.clear == "schedule":
        _emit_error(args, "usage", "--cron and --clear schedule contradict each other; pass one")
        return 2
    if args.cron is not None and not args.cron.strip():
        _emit_error(args, "usage", "--cron needs a schedule, for example '0 9 * * 0'")
        return 2
    if args.timezone is not None and not args.timezone.strip():
        _emit_error(args, "usage", "--timezone needs a zone, for example America/Los_Angeles")
        return 2
    cron = args.cron.strip() if args.cron is not None else None
    zone = args.timezone.strip() if args.timezone is not None else None
    ok, brief = _research_brief_in(args)
    if not ok:
        return 2
    filters: list[str] | None = [f.strip() for f in args.filter] if args.filter else None
    if args.clear == "filters":
        filters = []
    clear_schedule = args.clear == "schedule"
    use_editor = brief is None and filters is None and cron is None and not clear_schedule
    if use_editor and _research_editor_refused(args, "nothing to change was given"):
        return 2
    if brief is not None and not brief.strip():
        _emit_error(args, "usage", "the brief is empty — aborting")
        return 2
    if cron is not None:
        # In a room every enable or change asks, so it asks before any network call. A
        # personal project asks only to enable, once the server says it has no schedule.
        where = f"({zone})" if zone is not None else "(your profile timezone)"
        posts = f" and post to topic {sanitize_line(args.topic)!r}" if args.topic else ""
        code = _research_room_confirm(
            args,
            f"Run {sanitize_line(args.project)!r} in room {sanitize_line(args.room or '')} every "
            f"time {cron!r} matches {where}{posts}? Each run changes the room's report and "
            "ledger for everyone, and uses Pepper on the room's account owner's account.",
        )
        if code is not None:
            return code

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        new_brief = brief
        current: api_client.ResearchProjectDetail | None = None
        if use_editor:
            current = api.get_research_project(project_id, group_id=group_id)
            edited = _open_in_editor(current.brief)
            if edited is None:
                return 2
            if not edited.strip():
                _emit_error(args, "usage", "the brief is empty — aborting")
                return 2
            new_brief = None if _texts_match(current.brief, edited) else edited
            if new_brief is None:
                _emit(current, args, lambda: render.info("No changes."))
                return 0
        # Whether the project has a schedule is read from the server, never remembered. The
        # question comes before the first write, so a "no" leaves the brief alone too.
        scheduled_task_id: str | None = None
        topic_id: str | None = None
        before: api_client.ResearchProjectDetail | None = None
        if cron is not None:
            before = api.get_research_project(project_id, group_id=group_id)
            scheduled_task_id = before.scheduled_task_id
            if group_id is not None and args.topic is not None:
                topic_id = _need_topic(api, group_id, args.topic, args=args)
            if scheduled_task_id is None and group_id is None:
                where = f"({zone})" if zone is not None else "(your profile timezone)"
                code = _confirm_destructive(
                    args,
                    f"Run {sanitize_line(before.name)} every time {cron!r} matches {where}? "
                    "Each run uses Pepper on your account.",
                    yes=args.yes,
                    refusal="this turns on recurring runs; pass --yes to confirm without a prompt",
                )
                if code is not None:
                    return code
        result = current
        applied: list[str] = []
        if new_brief is not None:
            result = api.edit_research_project(project_id, brief=new_brief, group_id=group_id)
            applied.append("brief")
        if filters is not None:
            try:
                result = api.set_research_filters(project_id, filters, group_id=group_id)
            except (api_client.ApiError, httpx.RequestError) as exc:
                if not applied:
                    raise
                return _research_partial_failure(args, exc, applied=applied, failed="filters")
            applied.append("filters")
        notes: list[str] = []
        if cron is not None or clear_schedule:
            try:
                result, note = _research_schedule_step(
                    api,
                    project_id,
                    scheduled_task_id,
                    cron,
                    zone,
                    clear_schedule,
                    group_id,
                    topic_id,
                    before=before,
                    latest=result,
                    topic_name=args.topic,
                )
            except (api_client.ApiError, httpx.RequestError) as exc:
                if not applied:
                    raise
                return _research_partial_failure(args, exc, applied=applied, failed="schedule")
            except _ScheduleChangedReadFailed as exc:
                return _research_partial_failure(
                    args, exc.cause, applied=[*applied, "schedule"], failed="read-back"
                )
            notes.append(note)
            applied.append("schedule")
        assert result is not None  # something was sent
        project = result

        def human() -> None:
            for note in notes:
                render.info(note, soft_wrap=True)
            if set(applied) - {"schedule"}:
                render.info(f"Updated research project {project.name!r}.")

        _emit(result, args, human)
        return 0

    return _with_api(run, _report_research_error, args)


class _ScheduleChangedReadFailed(Exception):
    """The schedule PATCH went through but reading the project back did not."""

    def __init__(self, cause: api_client.ApiError | httpx.RequestError) -> None:
        super().__init__(str(cause))
        self.cause = cause


def _schedule_words(detail: api_client.ResearchProjectDetail) -> str:
    """``'CRON' (ZONE)`` from what the server echoed back, for the success line."""
    schedule = detail.schedule
    if schedule is None or schedule.cron is None:
        return "its schedule"
    zone = f" ({schedule.timezone})" if schedule.timezone else ""
    return f"{schedule.cron!r}{zone}"


def _room_schedule_matches(
    before: api_client.ResearchProjectDetail, cron: str, zone: str | None, topic_id: str | None
) -> bool:
    """Whether a room schedule already has this cron, zone and topic. A zone or topic not given
    is not being changed. False against an older server that does not report the topic."""
    old = before.schedule
    if old is None or not old.active or not old.delivery_topic_reported:
        return False
    return (
        old.cron == cron
        and (zone is None or old.timezone == zone)
        and (topic_id is None or old.delivery_topic_id == topic_id)
    )


def _research_schedule_step(
    api: api_client.ApiClient,
    project_id: str,
    scheduled_task_id: str | None,
    cron: str | None,
    zone: str | None,
    clear_schedule: bool,
    group_id: str | None,
    topic_id: str | None,
    *,
    before: api_client.ResearchProjectDetail | None = None,
    latest: api_client.ResearchProjectDetail | None = None,
    topic_name: str | None = None,
) -> tuple[api_client.ResearchProjectDetail, str]:
    """The schedule write of ``edit``: ``(the project, a line saying what happened)``.

    ``before`` is the project as read before the write and ``topic_name`` the ``--topic`` as
    given: the line names the topic scheduled runs post to, and says "unchanged" when a change
    leaves the cron and zone as they were. In a room whose server reports the schedule's topic a
    change to nothing is not sent at all; an older server leaves the topic unknown, so with a
    ``--topic`` only the cron and zone are said to be unchanged. ``latest`` is the response of
    an earlier write in the same edit (the brief or filters); a change to nothing returns it
    rather than ``before``, which was read before that write."""
    posting = f", posting to topic {sanitize_line(topic_name)!r}" if topic_name else ""
    if clear_schedule:
        detail = api.detach_research_schedule(project_id, group_id=group_id)
        name = sanitize_line(detail.name)
        return detail, f"Turned off the schedule of {name!r}; its run history is kept."
    assert cron is not None
    if scheduled_task_id is None:
        try:
            detail = api.enable_research_schedule(
                project_id, cron=cron, timezone=zone, topic_id=topic_id, group_id=group_id
            )
        except api_client.ResearchAlreadyScheduledError as exc:
            # Scheduled by another client since the read: the 409 names the task, and a change
            # to an existing schedule goes through the scheduled-tasks route.
            scheduled_task_id = exc.scheduled_task_id
        else:
            return (
                detail,
                f"Scheduled {sanitize_line(detail.name)!r} on {_schedule_words(detail)}{posting}.",
            )
    if (
        group_id is not None
        and before is not None
        and _room_schedule_matches(before, cron, zone, topic_id)
    ):
        # The detail names the topic, so a change to nothing is known before it is sent.
        name = sanitize_line(before.name)
        project = latest if latest is not None else before
        return (
            project,
            f"The schedule of {name!r} is unchanged: {_schedule_words(before)}{posting}.",
        )
    api.change_research_schedule(
        scheduled_task_id, cron=cron, timezone=zone, topic_id=topic_id, group_id=group_id
    )
    try:
        detail = api.get_research_project(project_id, group_id=group_id)
    except (api_client.ApiError, httpx.RequestError) as exc:
        raise _ScheduleChangedReadFailed(exc) from exc
    name = sanitize_line(detail.name)
    old, new = (before.schedule if before else None), detail.schedule
    if old is not None and new is not None and (old.cron, old.timezone) == (new.cron, new.timezone):
        if topic_name:
            # The detail does not say which topic runs post to, so only the cron and zone are
            # known to be unchanged.
            words = _schedule_words(detail)
            return detail, f"The cron and timezone of {name!r} are unchanged: {words}{posting}."
        return detail, f"The schedule of {name!r} is unchanged: {_schedule_words(detail)}."
    return detail, f"Changed the schedule of {name!r} to {_schedule_words(detail)}{posting}."


#: Transport failures that happen before a request is sent, so the server never saw it.
_UNSENT_REQUEST_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _research_run_id(run: object) -> str:
    """A run's id: a receipt calls it ``run_id``, a detail ``id``."""
    return getattr(run, "run_id", None) or getattr(run, "id")  # noqa: B009


def cmd_research_projects_run(args: argparse.Namespace) -> int:
    """``pepper research-projects run [--room R] PROJECT [--wait [--timeout SECONDS]] [--json]``.

    Queues one run and prints its receipt (J5). A run already queued or running is the answer,
    not a failure: without ``--wait`` it is printed and the exit is 0, with ``--wait`` it is
    waited on instead of starting another (§6.2). With ``--room`` (owner role) it asks y/N first,
    since the run changes the room's report and ledger for everyone and is billed to the room's
    account owner; ``--yes`` is a no-op on a personal project (§9.2).

    Exit codes: 0 ok · 1 failed (a run that ended ``error``/``interrupted`` is ``run_failed``) ·
    2 bad input · 4 ``--wait`` stopped waiting; the run goes on · 130 interrupted.
    """
    if args.timeout is not None and not args.wait:
        _emit_error(args, "usage", "--timeout only means something with --wait")
        return 2
    if args.timeout is not None and not (math.isfinite(args.timeout) and args.timeout >= 0):
        _emit_error(args, "usage", "--timeout must be 0 (no limit) or more seconds")
        return 2
    code = _research_room_confirm(
        args,
        f"Run research project {sanitize_line(args.project)!r} in room "
        f"{sanitize_line(args.room or '')}? It changes the room's report and ledger for "
        "everyone, and is billed to the room's account owner.",
    )
    if code is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        ref = _research_ref(args)
        receipt: api_client.ResearchRunReceipt | api_client.ResearchRunDetail | None
        try:
            receipt = api.run_research_project(project_id, group_id=group_id)
        except api_client.ResearchRunInFlightError as exc:
            if args.wait:
                # The lookup is the wait's first poll, under its retries and Retry-After.
                if not _json_mode(args):
                    render.info(
                        f"A run of {args.project} is already in flight ({exc.run_id}); "
                        "waiting on it instead of starting another.",
                        soft_wrap=True,
                    )
                return _wait_for_research_run(api, args, project_id, exc.run_id, None, group_id)
            receipt = api.get_research_run(project_id, exc.run_id, group_id=group_id)
            note = (
                f"A run of {args.project} is already {receipt.status} "
                f"({exc.run_id}); not starting another."
            )
        else:
            note = (
                f"Queued run {receipt.run_id} for {args.project}. "
                f"Check it with: pepper research-projects show {ref}"
            )
        run_id = _research_run_id(receipt)
        if not args.wait:

            def human() -> None:
                render.info(note, soft_wrap=True)
                print(sanitize_line(run_id))

            _emit(receipt, args, human)
            return 0
        if not _json_mode(args):
            render.info(note, soft_wrap=True)
        return _wait_for_research_run(api, args, project_id, run_id, receipt, group_id)

    return _with_api(run, _report_research_error, args)


def _sleep(seconds: float) -> None:
    """``time.sleep``, a seam for the ``--wait`` tests."""
    time.sleep(seconds)


def _monotonic() -> float:
    """``time.monotonic``, a seam for the ``--wait`` tests."""
    return time.monotonic()


class _PollDeadlineError(Exception):
    """A ``--wait`` poll still running when the time it was given ran out."""


def _call_within[T](fn: Callable[[], T], seconds: float) -> T:
    """``fn()`` given at most ``seconds`` of wall time in all, or :class:`_PollDeadlineError`.

    httpx's timeouts bound each phase of a request (connect, write, each read, pool) and not
    the name lookup, so they add up and a response that trickles in can outlast them. The
    call runs on a daemon thread that is abandoned if it overruns; its own httpx timeout
    ends it soon after, and being a daemon it never holds the process open.
    """
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # handed to the caller's thread below
            box["error"] = exc

    worker = threading.Thread(target=target, name="pepper-wait-poll", daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        raise _PollDeadlineError
    if "error" in box:
        raise box["error"]
    return box["value"]


def _wait_progress(args: argparse.Namespace, status: str, elapsed: float, *, rewrite: bool) -> None:
    """One status line on stderr (human mode only): rewritten in place on a terminal, one line
    per change otherwise. ``rewrite`` is the terminal case."""
    if _json_mode(args):
        return
    line = f"{status} ({render.format_duration(elapsed)} waited)"
    if rewrite:
        sys.stderr.write(f"\r\x1b[K{line}")
    else:
        sys.stderr.write(line + "\n")
    sys.stderr.flush()


def _wait_for_research_run(
    api: api_client.ApiClient,
    args: argparse.Namespace,
    project_id: str,
    run_id: str,
    first: api_client.ResearchRunReceipt | api_client.ResearchRunDetail | None,
    group_id: str | None = None,
) -> int:
    """Poll one run to its end under the IA §3.5 rules and exit accordingly.

    Polls at 2 s, x1.5 a poll to a 15 s cap, back to 2 s when the status changes; a server
    ``Retry-After`` replaces the next gap. A network error, a 5xx or a 429 is retried inside
    the bound; any other error ends the wait through the leaf's error path. ``--timeout``
    bounds it (default 900 s, 0 = no bound), and each poll as a whole is bounded by the
    time left (at least :data:`_WAIT_MIN_REQUEST_TIMEOUT`, see :func:`_call_within`); on
    expiry the run is left going (exit 4). ``first`` is ``None`` for a run joined after a
    409: the first poll then goes out at once, as the lookup, under the same retries.
    """
    timeout = _WAIT_DEFAULT_TIMEOUT if args.timeout is None else args.timeout
    ref = _research_ref(args)
    start = _monotonic()
    deadline = None if timeout == 0 else start + timeout
    last = first
    interval = _WAIT_FIRST_INTERVAL
    hint: float | None = None
    rewrite = sys.stderr.isatty()
    shown_status: str | None = None
    polled = first is not None  # a joined run's lookup is a poll with no sleep before it
    expired = False  # a poll used up the time left

    def unfinished_hint() -> str:
        return f"still running — check 'pepper research-projects show {ref}'"

    try:
        while True:
            if last is not None and last.status in api_client.RESEARCH_RUN_TERMINAL:
                break
            if last is not None and last.status != shown_status:
                shown_status = last.status
                _wait_progress(args, last.status, _monotonic() - start, rewrite=rewrite)
            now = _monotonic()
            if deadline is not None and (expired or now >= deadline):
                if rewrite and not _json_mode(args) and shown_status is not None:
                    sys.stderr.write("\n")
                waited = render.format_duration(timeout)
                if last is None:  # the run never answered: there is no receipt to print
                    _emit_error(
                        args,
                        "timeout",
                        f"stopped waiting after {waited}; run {run_id} did not answer — "
                        f"check 'pepper research-projects show {ref}'",
                        soft_wrap=True,
                    )
                    return 4
                _emit(
                    last,
                    args,
                    functools.partial(render.render_research_run_unfinished, run_id, last.status),
                )
                _emit_error(
                    args,
                    "timeout",
                    f"stopped waiting after {waited}; run {run_id} is "
                    f"still {last.status} — check 'pepper research-projects show {ref}'",
                    soft_wrap=True,
                )
                return 4
            if polled:
                delay = interval if hint is None else hint
                if deadline is not None:
                    delay = min(delay, deadline - now)
                _sleep(max(delay, 0.0))
            polled = True
            hint = None
            try:
                if deadline is None:
                    detail, hint = api.poll_research_run(project_id, run_id, group_id=group_id)
                else:
                    # The whole poll gets the time left (at least the floor), not just each
                    # phase of it; one that overruns that ends the wait as a timeout.
                    left = deadline - _monotonic()
                    bound = min(max(left, _WAIT_MIN_REQUEST_TIMEOUT), api_client.DEFAULT_TIMEOUT)
                    detail, hint = _call_within(
                        functools.partial(
                            api.poll_research_run,
                            project_id,
                            run_id,
                            timeout=bound,
                            group_id=group_id,
                        ),
                        bound,
                    )
            except _PollDeadlineError:
                if bound < api_client.DEFAULT_TIMEOUT:
                    expired = True  # the deadline was the bound: the wait is over
                interval = min(interval * _WAIT_GROWTH, _WAIT_MAX_INTERVAL)
                continue
            except api_client.ApiError as exc:
                if exc.status < 500 and exc.status != 429:
                    raise
                hint = exc.retry_after
                interval = min(interval * _WAIT_GROWTH, _WAIT_MAX_INTERVAL)
                continue
            except httpx.RequestError:
                # A request cut off at the deadline lands here too: the check above ends it.
                interval = min(interval * _WAIT_GROWTH, _WAIT_MAX_INTERVAL)
                continue
            if last is None or detail.status != last.status:
                interval = _WAIT_FIRST_INTERVAL
            else:
                interval = min(interval * _WAIT_GROWTH, _WAIT_MAX_INTERVAL)
            last = detail
            if rewrite and not _json_mode(args) and last.status == shown_status:
                _wait_progress(args, last.status, _monotonic() - start, rewrite=True)
    except KeyboardInterrupt:
        if rewrite and not _json_mode(args):
            sys.stderr.write("\n")
        if _json_mode(args):
            _emit_error(args, "timeout", unfinished_hint())
        else:
            render.info(f"pepper: {unfinished_hint()}", soft_wrap=True)
        return 130
    if rewrite and not _json_mode(args):
        sys.stderr.write("\n")
    final = last
    assert isinstance(final, api_client.ResearchRunDetail)  # a terminal status came from a poll
    _emit(final, args, lambda: render.render_research_run_end(final, project=ref))
    if final.status == "succeeded":
        return 0
    reason = f": {final.error}" if final.error else ""
    _emit_error(args, "run_failed", f"run {run_id} ended {final.status}{reason}")
    return 1


_STEER_TEXT_STDIN = "-"


def cmd_research_projects_steer(args: argparse.Namespace) -> int:
    """``pepper research-projects steer [--room R] PROJECT [TEXT…|-] [--question QN] [--json]``.

    Queues guidance the next run reads; ``--question`` says which open question it answers.
    ``TEXT`` is the words given (joined by single spaces) or ``-`` for stdin. Any room member
    may steer; with ``--room`` it asks y/N first, since the text is stored as written,
    attributed to you and read by the run that writes the report every member sees (§9.2).
    ``--yes`` is a no-op on a personal project.

    ``--withdraw NOTE_ID`` takes back a note no run has read yet (``DELETE`` on the note);
    it takes no text and no ``--question``, and asks nothing, since it only removes your own
    guidance.
    """
    if args.withdraw is not None:
        return _research_steer_withdraw(args)
    if args.text == [_STEER_TEXT_STDIN]:
        text = _read_file_or_stdin("-", args)
        if text is None:
            return 2
    else:
        text = " ".join(args.text)
    if not text.strip():
        _emit_error(args, "usage", "steer needs the guidance: words after PROJECT, or - for stdin")
        return 2
    code = _research_room_confirm(
        args,
        f"Steer research project {sanitize_line(args.project)!r} in room "
        f"{sanitize_line(args.room or '')}? Your text is stored as written, attributed to you, "
        "and read by the next run; every member of the room sees it.",
    )
    if code is not None:
        return code

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        note = api.steer_research_project(
            project_id, text=text.strip(), question_id=args.question, group_id=group_id
        )

        def human() -> None:
            about = f" (answering {note.question_id})" if note.question_id else ""
            render.info(
                f"Steering queued for {args.project}{about}. The next run reads it.",
                soft_wrap=True,
            )

        _emit(note, args, human)
        return 0

    return _with_api(run, _report_research_error, args)


def _research_steer_withdraw(args: argparse.Namespace) -> int:
    """``steer --withdraw NOTE_ID``: take back an unread steering note (200 answers it).

    409 (gone, another project's, or already claimed by a run) and a room 403 (only the author
    may) print the server's own sentence through :func:`_report_research_error`."""
    if args.text or args.question is not None:
        _emit_error(args, "usage", "--withdraw takes a note id, not guidance text or --question")
        return 2
    if not _valid_uuid(args.withdraw):
        _emit_error(
            args,
            "usage",
            "--withdraw needs the note's id (a UUID); 'pepper research-projects show "
            "PROJECT --json' lists the pending notes with their ids",
        )
        return 2
    note_id = args.withdraw.lower()

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        note = api.withdraw_research_steering(project_id, note_id, group_id=group_id)
        _emit(
            note,
            args,
            lambda: render.info(
                f"Withdrew the steering note for {args.project}. No run will read it.",
                soft_wrap=True,
            ),
        )
        return 0

    return _with_api(run, _report_research_error, args)


def _research_pause_resume(args: argparse.Namespace, *, pause: bool) -> int:
    """Pause or resume. The server answers the project as it is after the call, and a repeat is
    a plain 200, so the response cannot say whether anything changed. The status is read first;
    the write is still sent (it is idempotent, and the server stays the judge of who may do it),
    and the line says "already" when the project was in that state to begin with. A read that
    fails only costs that wording; the write then reports the failure."""

    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        try:
            was: str | None = api.get_research_project(project_id, group_id=group_id).status
        except (api_client.ApiError, httpx.RequestError):
            was = None  # only decides the wording; the write below reports a real failure
        detail = (
            api.pause_research_project(project_id, group_id=group_id)
            if pause
            else api.resume_research_project(project_id, group_id=group_id)
        )
        already = was == ("paused" if pause else "active")
        name = sanitize_line(detail.name)

        def human() -> None:
            if pause:
                render.info(f"{name!r} was already paused." if already else f"Paused {name!r}.")
            elif already:
                render.info(f"{name!r} was already active.")
            else:
                render.info(f"Resumed {name!r}. Resuming does not run it.")

        _emit(detail, args, human)
        return 0

    return _with_api(run, _report_research_error, args)


def cmd_research_projects_pause(args: argparse.Namespace) -> int:
    """``pepper research-projects pause PROJECT [--json]``: answers the project."""
    return _research_pause_resume(args, pause=True)


def cmd_research_projects_resume(args: argparse.Namespace) -> int:
    """``pepper research-projects resume PROJECT [--json]``: answers the project. Never runs it."""
    return _research_pause_resume(args, pause=False)


def _research_item_mark(args: argparse.Namespace, *, take: bool) -> int:
    def run(api: api_client.ApiClient) -> int:
        group_id, project_id = _research_target(api, args)
        if project_id is None:
            return 2
        item_id = _research_item_id(args, project_id, group_id)
        if item_id is None:
            return 2
        if take:
            item = api.take_research_item(project_id, item_id, group_id=group_id)
        else:
            item = api.reconsider_research_item(
                project_id, item_id, reason=args.reason or "", group_id=group_id
            )

        def human() -> None:
            if take:
                render.info(f"Marked {item.title!r} taken.")
            else:
                render.info(f"{item.title!r} is a candidate again.")

        _emit(item, args, human)
        return 0

    return _with_api(run, _report_research_error, args)


def cmd_research_items_take(args: argparse.Namespace) -> int:
    """``pepper research-items take --project P ITEM [--json]``: an accepted or delivered
    item you went with. Answers the item. A number is checked against the last listing of this
    project first."""
    return _research_item_mark(args, take=True)


def cmd_research_items_reconsider(args: argparse.Namespace) -> int:
    """``pepper research-items reconsider --project P ITEM [--reason TEXT] [--json]``: a rejected
    item back as a candidate. ``--reason`` goes as given; the server refuses a blank one."""
    return _research_item_mark(args, take=False)


if __name__ == "__main__":
    sys.exit(main())
