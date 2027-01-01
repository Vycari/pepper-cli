# Optional people in `pepper rooms create` (issue #486)

- **Author:** Jayaditya G (JayadityaGit), with the "When the server goes down" section added
  in review
- **Status:** Implemented
- **Date:** 2026-12-17

## Overview

`pepper rooms create --name "Trip"` makes a room with just you and Pepper, as the web app's
"Start a conversation" form does: a name is required and people to invite are optional. The
maintainers chose making `people` optional (`nargs="*"`) over a new flag or command (issue #486).

## Problems

1. `pepper rooms create --name "Trip"` failed in argparse (`required: people`), so a room for
   just you and Pepper needed the web app or a dummy invitee.
2. `pepper rooms create` with no arguments failed on `people` rather than saying `--name` is
   required. With `people` optional, argparse's usage line would show `[--name NAME]` as if it
   were optional too, and `pepper rooms create "Trip"` (the name as a positional) needs a
   message that points at `--name`.
3. An empty shell variable (`""`, `"   "`) passed as a person would start a Contacts search or
   reach the server as a junk handle, and a digit-free run of punctuation (`"( - - )"`) matched
   the phone pattern.

## Goals

- `pepper rooms create --name "<name>"` with no people sends `people: []` and prints the new
  room id (the full `{group_id, topic_id, display_name, created}` object under `--json`).
- `--name` stays required locally (non-empty after trimming): exit 2 and the J8 `usage` error
  under `--json`, before any request, including with no arguments at all.
- `--help` shows `--name NAME [PERSON ...]`, and the missing-name error gives an example and says
  that positionals are people, not the name.
- A blank person fails locally with exit 2; the phone pattern needs at least one digit.
- `docs/reference.md`, `help/cli.md` and section 9 of the bundled `SKILL.md` describe the new
  form.

## Non-goals

- TUI room creation.
- Server changes, or edits to the vendored contract: `CreateGroupRequest.people` is already an
  array with no minimum length, and the server accepts an empty list with a name.
- Unpacking FastAPI 422 list `detail` bodies. (A 2xx reply without a usable `group_id` is
  handled, as part of the server-down cases below.)

## Design

All changes are in `src/pepper_cli/cli.py`; `ApiClient.create_group` already sends
`{"people": people, "name": name}`.

```text
pepper rooms create [--json] --name NAME [PERSON ...]
  name blank?            -> usage error, exit 2, no request
  any PERSON blank?      -> usage error, exit 2, no request
  each PERSON            -> email/phone as given, else one Contacts match (else exit 2)
  POST /api/v1/groups {"people": [...], "name": NAME}
                         -> print group_id (or JSON), exit 0
```

- **Parser.** `people` becomes `nargs="*"`, `metavar="PERSON"`, with help saying it is optional.
  `--name` is still not `required=True` in argparse: that would print argparse's own plain-text
  error before the handler runs, so `--json` would lose its J8 line and `--name "   "` would get
  through. An explicit `usage=` string shows it as required instead.
- **Missing-name message.** `_ROOM_CREATE_NAME_REQUIRED` adds the example
  `pepper rooms create --name "Trip"` and says that anything after it is a person to invite.
- **Blank people and phones.** The handler refuses a blank person before opening a client, and
  `_handle_of`'s phone pattern becomes `\+?(?=.*\d)[\d\s().-]{7,}`.

## When the server goes down

This was the open question in the draft. Creating a room is not safe to repeat: the server makes
a new room on every call (it is never find-or-create for a person), and the request carries no
idempotency key. So the CLI never retries it, and what it tells the person depends on whether the
request could have reached the server.

| What happened | Could the room exist? | What the CLI does |
| --- | --- | --- |
| Down during the Contacts lookup for a name | No, nothing was created yet | The usual "Couldn't reach" or server-error line, exit 1 |
| Connection never opened (refused, DNS, connect timeout, proxy) | No, nothing was sent | The usual "Couldn't reach &lt;server&gt;" line, exit 1; safe to run again |
| Sent, but no answer (read timeout, dropped connection) | Maybe | Exit 1, `network` error saying the room may or may not have been created and to check `pepper rooms list` before running it again |
| The server or a proxy in front of it answered 5xx | Maybe (a 500 can come after the write; a 502 or 503 usually means it never arrived, but the CLI can't tell) | Exit 1, `server` error with the same advice |
| A 2xx whose body is unreadable or has no room id | Yes, most likely | Exit 1, `server` error with the same advice |
| 4xx (403, 422, ...) | No | The usual room error |

The advice names the room, so a person who sees it twice knows which duplicate to archive.

A real fix for duplicates would be an `Idempotency-Key` on `POST /api/v1/groups`, which the
server already supports on some other writes. That is a server change and out of scope here.

## Tests

- `tests/test_cli_room_commands.py`: name-only create (text and `--json`) sends `people: []` and
  makes no Contacts search; no arguments and `--json` alone ask for `--name` with no request; a
  blank person fails with no request; digit-free punctuation goes to the Contacts search rather
  than being taken for a phone; `--help` shows `--name NAME [PERSON ...]`; a read timeout, a
  dropped connection and each of 500/502/503/504 give the "may exist" advice with exactly one
  create call; a connect failure keeps the usual line; a 403 keeps its usual report.
- `tests/test_api_client_groups.py`: `create_group(people=[], name="Trip")` sends
  `{"people": [], "name": "Trip"}`.
