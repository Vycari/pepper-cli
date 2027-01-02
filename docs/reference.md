# `pepper` command reference

The full reference for the `pepper` command-line client: login options, every command and its
flags, JSON output and exit codes. Start with the [README](../README.md) for what the CLI is and
how to install it. `pepper <command> --help` prints the same flags for the version you have
installed.

- [Logging in](#logging-in)
- [Commands](#commands)
- [Implicit chat and the typo guard](#implicit-chat-and-the-typo-guard)
- [`pepper tui`](#pepper-tui)
- [`pepper next`](#pepper-next)

## Logging in

```bash
pepper login                       # defaults to https://pepper.vycari.ai
pepper login --server https://your-host
```

By default this opens your browser for a device-authorization login: the CLI
asks the server to start a login, prints a short code (`XXXX-XXXX`) and a
verification URL, opens that URL in your browser, and polls in the background
until you approve the request there. Once approved, the server has minted a
personal access token (PAT) for this device — the CLI validates it and saves
it for you. No copy-pasting a token required.

If the browser can't reach the server (a self-hosted instance not exposed to
your machine, a headless box you're SSH'd into) or the flow is denied/expires,
just run `pepper login` again. Pass `--no-browser` to get the code and URL
without the CLI trying to auto-open a browser (still handy over SSH with port
forwarding, or to open the link on a different device).

The manual path — minting a token yourself at **`<server>/settings#tokens`**
(shown exactly once — copy it somewhere safe) and pasting it in — still works,
and is the right choice for scripting, CI, or any headless environment with no
browser at all:

```bash
pepper login --manual                                      # prompts for the token (no echo)
pepper login --server https://your-host --token pat_xxx     # fully non-interactive
```

Passing `--token` always skips the browser flow, whether or not `--manual` is
also given.

The server URL is an origin with an optional path prefix
(`https://host[:port]`, or `https://host/pepper` for a server behind a
reverse proxy; no user name, query or fragment), checked at login and again whenever the saved
credentials are read, before the token is sent anywhere. Plain `http://` is
accepted only for this machine (`localhost`, `*.localhost`, `127.0.0.0/8`,
`[::1]`), so `pepper login --server http://localhost:8000` works for local
development. For a self-hosted server on a network you trust that has no
TLS, set `PEPPER_ALLOW_INSECURE_HTTP=1`; the token then crosses that network
in the clear.

Credentials are written to `$XDG_CONFIG_HOME/pepper/credentials.toml` when that
variable is an absolute path, and to `~/.config/pepper/credentials.toml`
otherwise (the default), with strict `0600` permissions. The CLI refuses to read
a world- or group-readable file, a symlinked credentials file, or anything that is
not a regular file.

To hold a second login next to your own — an agent member's `pep_agt_` token,
say — give it a profile. `--profile NAME` goes **before** the subcommand and
stores that login at `$XDG_CONFIG_HOME/pepper/profiles/NAME/credentials.toml`
(same `0600` rule); your default login is never touched:

```bash
pepper --profile claude-code login --manual
pepper --profile claude-code messages post --room <room> --topic <topic> -
pepper --profile claude-code logout
```

`NAME` may use letters, digits, `.`, `_` and `-` (not starting with `-`, and
not `.` or `..`). `--profile` is honored only as the first argument, once, and
spelled in full: an abbreviation (`--prof`), a second `--profile`, or one after
the subcommand is an error (exit 2), never silently ignored. Without
`--profile` everything works exactly as before. `pepper login` with a
`pep_agt_` token refuses unless `--profile` is given, so an agent token can't
overwrite your own login.

Confirm it worked:

```bash
pepper whoami
```

## Commands

### Every command

Every command except the interactive REPL takes `--json`, and also switches to JSON output when the environment variable `PEPPER_JSON` is exactly `1`, so an agent can export it once; `--json` on the command line always wins, any other value (or unset) leaves the human output, and the interactive REPL and `login` ignore it (`login` takes `--json` as a flag only, so an exported `PEPPER_JSON` never changes an interactive login). List commands answer `{"items": [...], "next_before": CURSOR-or-null}` (unpaged lists always have `null`); a failure under `--json` is one line on stderr, `{"error": {"code", "status", "message"}}`, with stdout empty. In JSON mode nothing prompts, opens an editor or opens a browser: pass `--yes` to destructive commands and `--file` to `notes`/`skills` create and edit, or the command exits 2; `login --json` takes the default server when `--server` is missing, refuses `--manual` without `--token` (exit 2), and prints the device flow's code and URL on stderr without opening a browser. Exit 4 means a `--wait` stopped waiting; the work it started goes on.

| Command | What it does |
| --- | --- |
| `pepper` | On a terminal, open the full-screen UI (`pepper tui`). With stdin or stdout piped or redirected, `TERM=dumb`, or `PEPPER_NO_TUI=1`, open the interactive REPL (shorthand for `pepper chat`) as before. |
| `pepper <message>` | Send a one-shot message — multi-word, no quotes needed. |
| `pepper chat ["msg"]` | One-shot with a message, or the REPL with none (the way back to the REPL on a terminal). On a terminal (not `--json`, trace off), a dim spinner on stderr shows what the turn is doing; pipes and `--json` output are unchanged. |
| `pepper chat --root PATH ["msg"]` | Same, but let this session read files under `PATH` (repeatable). |
| `pepper run FILE [ARGS...] [--root PATH] [--json]` | Send a prompt file as one one-shot turn, so a file starting `#!/usr/bin/env -S pepper run` is an executable script. See [Prompt files](#prompt-files-pepper-run). |
| `pepper whoami [--json]` | Print the user behind the current credentials. With an agent member's `pep_agt_` token it prints the agent instead: `person_id`, display name, sponsor, room count and expiry (a server without `GET /api/v1/groups/self` keeps the old 401). `pepper login` with an agent token prints the same identity: `Logged in as NAME (PERSON_ID), sponsored by SPONSOR, in N room(s).` |
| `pepper fortune [--json]` | Print a short fortune from Pepper; `--json` prints `{"fortune"}`. Local and offline: no login, no server call. About one REPL start in fifty also draws a small pepper on stderr (terminals only), and about one `pepper tui` start in fifty opens on a full-screen pepper that any key (or four seconds) closes. A "Couldn't reach" error on a terminal also gets one friendly line under the real cause; set `PEPPER_NO_WHIMSY=1` to turn all three off. |
| `pepper tui` | Full-screen terminal UI: read and post in your rooms, and chat with Pepper. Needs a terminal; bare `pepper` opens it on one. See [`pepper tui`](#pepper-tui). |
| `pepper chat "msg" --json` | One-shot chat; prints one JSON line per event, `{"kind", "payload"}`. The REPL ignores `--json`. |
| `pepper calendar [WINDOW] [--room R] [--json]` | Your calendar, or a room's with `--room` (any window except `schedule`; the room view has no weather, drive or schedule-plan layers). Your own view is the server's reading of your preferences: it leaves out calendars you hid, shows declined events if you turned them on, and `week` follows your week start and days shown unless you give `--start` or `--days`. |
| `pepper calendar publish [show] [--json]` | Whether you are publishing your calendars at a private address another calendar app subscribes to: on or off, the detail level (`busy` or `full`), when the address was made, which of your calendars and follows are published (`[x]` in, `[ ]` out; a calendar someone shared with you that offers the titles switch also says `titles shown` or `titles hidden`), and the meals, workouts and todos switches. It never shows the address: the server keeps only a hash, so a lost address is replaced with `rotate`. |
| `pepper calendar publish on [--consent] [--json]` | Publish your calendars and print the private `https` and `webcal` addresses, once, on stdout. The address is a secret: the CLI writes it nowhere else (no log, no cache). Already publishing answers 409; use `rotate`. A first publish that includes Google calendars needs consent, so the server answers with its disclosure and the calendars it would publish and writes nothing: on a terminal `on` prints both and asks y/N (a no publishes nothing and exits 1); without one it refuses and prints them, and you rerun with `--consent` only after the person has agreed. The consent names the calendars the server listed, and only those are published. `--consent` is never implied (not by `--json`, not by anything else). If the answer to the consented request is lost, `on` says publishing may have started and to check with `show` (and `rotate` for a new address). |
| `pepper calendar publish off [--yes] [--json]` | Stop publishing. The address stops working for good, and anything subscribed to it shows nothing new; publishing again makes a new address. It asks y/N on a terminal (a no exits 1) and needs `--yes` without one. |
| `pepper calendar publish rotate [--yes] [--json]` | Replace the address with a new one and print both forms once. The old one stops working for good, so every calendar app subscribed to it stops updating: it asks y/N on a terminal (a no exits 1) and needs `--yes` without one. Answers 409 when you are not publishing; turn it on first. |
| `pepper hubs list [--json]` | Your hubs, the ones you took and the ones offered to you. A hub gathers rooms you are in and your own notes and files in one view. 404 (shown as "hubs are not turned on for your account") until the `hubs` rollout reaches you. `--json` gives the J3 list envelope; each item has a `standing` of `owner`, `taken` or `offered`. |
| `pepper hubs show HUB [--json]` | One hub: whose it is, what you may do, the rooms of it you are in and your own items. `HUB` is a name or an id everywhere. |
| `pepper hubs create NAME` / `edit HUB --name NAME` / `delete HUB [--yes]` | Make, rename or delete a hub. Deleting touches no room, note or file. `create` prints the new id. |
| `pepper hubs add HUB (--room ROOM \| --item ARTIFACT)` / `remove ... [--yes]` | Put a room you are in, or one of your own notes or files, into a hub, or take it out. |
| `pepper hubs pin HUB` / `unpin HUB` | Focus your chat with Pepper on a hub (yours, or one you took), or clear the focus. |
| `pepper hubs share HUB [--level view\|edit]` / `revoke HUB [--yes]` | Offer a hub to the people in at least two of its rooms, or stop. No `--level` keeps the level already given (else `view`). Needs the `hub-sharing` rollout; `revoke` always works. |
| `pepper hubs take HUB` / `leave HUB [--yes]` | Take a hub you were offered, or give one up (also turns down an offer). |
| `pepper hubs notify HUB --level all\|mentions\|muted [--room ROOM]` | Set your own notification level on the hub's rooms once, or on one of them. Needs the `hub-notifications` rollout. |
| `pepper stickers [--all] [--json]` | Your sticker book from the weekly Wrapped: earned stickers with tier, weeks earned and the latest citation; `--all` adds the unearned ones and how to earn them. Read-only; 404 (shown as "not available for your account yet") until the `achievements` rollout reaches you. `--json` gives the J3 list envelope with `earned` and `total`. |
| `pepper usage [--json]` | Your allowance in days, as the Settings allowance card shows it: days saved of your plan's most, when it is full again and the next nights' refills; when used up, how far behind, what is paused, which scheduled runs were skipped and when you are back above zero; and what used it over the last 7 days by kind (chat, scheduled tasks, voice). Never a price. Read-only; 404 (shown as "not available here yet") until the `allowance-view` rollout reaches you. `--json` gives the server's `UsageResponse` (dates are your local days, `YYYY-MM-DD`). |
| `pepper graph list [--limit N] [--reach-out] [--label LABEL_ID] [--before CURSOR] [--json]` | Your strongest ties from the entity graph, strongest first. Each person shows their addresses, last contact (mail or meeting), tie band (rank among your people, `top 5/15/50/150`) and recent meetings; one never mailed or met is marked `new to you`. With the `people-page` rollout each row also shows its labels, the first open to-do with them (overdue first, with how many more) or else the next meeting, and a `Reach out` line when it has been much longer than usual since you were in touch and nothing is scheduled soon. `--reach-out` keeps only those people, `--label` only the people wearing that label (ids from `pepper graph labels`); both 404 without the `people-page` rollout. `--before` takes the cursor an earlier page printed; a rejected cursor or label id exits 2. Read-only; 404 (shown as "not available for your account") until the `entity-graph` rollout reaches you. `--json` gives the J3 list envelope with the read's `status` (and `outstanding_status` when the server sends it). |
| `pepper graph labels [--json]` | Your people labels by name, each with its colour, id and how many people wear it (`GET /api/v1/graph/labels`). 404 means the `people-page` rollout is off. |
| `pepper graph label-create NAME [--colour COLOUR] [--json]` | Make one of your people labels (`POST /api/v1/graph/labels`); a name is required (at most 200 characters), the colour is optional. 404 means the `people-page` rollout is off; a rejected value exits 2. With `--json` the created label is printed. |
| `pepper graph label-update LABEL_ID [--name NAME] [--colour COLOUR] [--json]` | Rename or recolour a label (`PATCH /api/v1/graph/labels/{id}`); pass `--name` and/or `--colour`, with a blank `--colour` clearing it. 404 means the id is not one of your labels (or the rollout is off); a rejected value exits 2. |
| `pepper graph label-delete LABEL_ID [--yes] [--json]` | Delete a label for good (`DELETE /api/v1/graph/labels/{id}`, 204); asks first unless `--yes`, and `--json` needs `--yes` too. People wearing it keep their other labels. |
| `pepper graph person-labels ID [--label LABEL_ID]... [--json]` | Set the labels a person wears (`PUT /api/v1/graph/people/{id}/labels`); each `--label` repeats (at most 400), and no `--label` clears them all. 404 means the id is not one of your people (or the rollout is off); a rejected label id exits 2. With `--json` the person's labels are printed. |
| `pepper graph birthday ID (--month N --day N [--year YYYY] \| --clear) [--json]` | Set a person's birthday (`PUT /api/v1/graph/people/{id}/birthday`) or clear it (`--clear`, `DELETE .../birthday`); the year is optional. 404 means the id is not one of your people (or the rollout is off); an out-of-range month, day or year exits 2. With `--json` the saved birthday (or `null`) is printed. |
| `pepper graph meeting EVENT_ID [--json]` | One meeting's People section (`GET /api/v1/graph/meetings/people`): each attendee the graph holds, strongest tie first, with tie band, last contact, labels and the to-dos open with them; when everyone here last met; and your notes that name them. A sensitive attendee shows the name only. 404 means the `people-page` rollout is off; a `status` of `error` exits 1. |
| `pepper graph search QUERY [--limit N] [--before CURSOR] [--json]` | One person by exact email address, else by part of a name or address. `--before` takes the cursor a long result prints. |
| `pepper graph show EVENT_ID [--json]` | A card for each attendee of one calendar event the graph holds. An event the graph lacks says so. |
| `pepper graph upcoming [--limit N] [--json]` | The next meetings the graph holds (30 days ahead), each with its attendees' cards. A `status` of `timeout` or `error` means the server returned what it had (often nothing); the read is fail-soft and never a 5xx. |
| `pepper graph person ID [--reveal] [--json]` | One of your people as the People page shows them (`GET /api/v1/graph/people/{id}`): addresses, organisation, tie band and one-line trend, last contact, meetings in the next 30 days, projects, shared rooms, notes that mention them and a pending "same person?" question. It also leads with Where things stand (how often you are usually in touch, how long it has been, what is open) and shows Outstanding to-dos in both directions, labels, birthday, shared Drive files and your note about them. A merged-away id shows the person it became. A person marked sensitive comes back with only the header and upcoming meetings, and a note to pass `--reveal`. 404 means the id is not one of your people or the `entity-graph` or `people-page` rollout is off. A `status` of `timeout` or `error` prints a plain note and exits 1. |
| `pepper graph activity ID [--before CURSOR] [--reveal] [--json]` | Your mail, meetings and room messages with one person, newest first, ten at a time (`GET /api/v1/graph/people/{id}/activity`). Each row's subject or title is read live from your account and is shown as not available when it could not be read in time. `--before` takes the `next_before` an earlier call printed; a cursor the server rejects exits 2. A sensitive person's activity is withheld without `--reveal`. `--json` gives the J3 list envelope with `status`, `withheld` and `titles_status`. |
| `pepper graph entity [--room ROOM] ID [--history] [--json]` | One of your entities: its name and kind, the catalog entry it points at, and its edges grouped by type (follows show their follow ref). A merged-away id shows the entity it became. `--history` adds closed edges, marked with when they closed. 404 means unknown, not yours, or the `entity-graph` rollout is off (one message for all three). A `status` of `timeout` or `error` prints a plain note and exits 1. `--room ROOM` (a name or UUID) reads the room's own page instead (its follows and inferred interest, never yours; `GET /api/v1/graph/rooms/{room}/entities/{id}`): you must be a member and the room on the `entity-graph-rooms` rollout, and a 404 says so (not a member, room off the rollout, id not the room's, or an old server). |
| `pepper graph catalog ID [--history] [--json]` or `pepper graph catalog --scheme S --value V` | A catalog entry (external ids, providers, neighbours) and the entities of yours that link to it. `S` is one of `espn`, `tvmaze`, `feed_url`, `site_host`, `domain`, `feeds_topic`, `wikidata`. Only an entry your own graph links to is readable. Same errors as `graph entity`. |
| `pepper graph stories [--room ROOM] [--mine] [--limit N] [--json]` | News stories (feed items about one event): the ones you opened, ranked by your feed interest and marked `opened` with the score, then active stories in your feeds you have not opened (`--mine` drops these). `--limit` (1 to 50, default 20) bounds each part. `--json` gives the J3 list envelope. `--room ROOM` reads the room's stories (`GET /api/v1/graph/rooms/{room}/stories`). 404 means the `entity-graph` rollout is off, or with `--room` that you are not a member or the room is off `entity-graph-rooms`. |
| `pepper graph story [--room ROOM] STORY_ID [--json]` | One story by any id it had: its items from your feeds, the names it carries (marked `yours` where you have that entity) and your interest. A merged story's old id shows the story it became. 404 means no item of it is in your feeds, plus the `graph stories` reasons. A `status` of `timeout` or `error` prints a plain note and exits 1. |
| `pepper graph merge FROM_ID INTO_ID [--json]` | Merge two of your entities (two people, say) into one. The server picks which keeps its row and the result names it with a merge log id. A refused merge (`different_kind`, `conflicting_person`, `already_merged`, ...) prints `Refused (<reason>): ...` and exits 1. 404 means an id is not yours or the `entity-graph` rollout is off. |
| `pepper graph merges ID [--json]` | The merge history of one entity's merged group, newest first, undone merges included, with each merge's log id and whether it can still be undone. `--json` gives the J3 list envelope. |
| `pepper graph undo LOG_ID [--json]` | Undo one of your merges, last in first out. It also marks the pair as not the same, so no automatic join redoes it. A refusal (`later_merge`, `already_undone`, `not_user_merge`, ...) exits 1. |
| `pepper graph duplicates [--json]` | People who look like the same person, computed when you ask and never stored. Each pair prints the `merge` and `not-same` commands to act on it. `--json` gives the J3 list envelope. |
| `pepper graph not-same A_ID B_ID [--json]` | Say two entities are different people, so they are never joined automatically. Says so when the pair was already marked. |
| `pepper graph suggestions [--entity ID] [--json]` | Pepper's open "same thing?" questions: a name it half-matched to one you already have, kept as its own entity until you answer. Newest first, each with its `decide` command; `--entity` narrows to one entity's. `--json` gives the J3 list envelope. `graph entity` lists the same questions under "Open questions" on your own page. |
| `pepper graph decide SUGGESTION_ID same\|different\|not-sure [--json]` | Answer one question. `same` merges the pair (it prints the merge log id for `graph undo`), `different` closes it for good, `not-sure` asks again in 30 days. A question already answered (`decided`) or whose entity is gone (`gone`) prints `Refused (<reason>)` and exits 1; an unknown question id is a 404 that says so. |
| `pepper graph households [--json]` | Your households (shared addresses kept off every person), each with its addresses and members. `--json` gives the J3 list envelope. |
| `pepper graph household-create NAME ADDRESS [--member ID]... [--json]` | Make a household from an address, so mail to it lands on the household rather than on one person. You are always a member; `--member` (repeatable, up to 20) adds other people. Refusals (`groups_linked`, `already_household`, `invalid_address`, ...) exit 1. |
| `pepper graph household-add HOUSEHOLD_ID ID [--json]` | Add a person to a household. |
| `pepper graph household-remove HOUSEHOLD_ID [--member ID] [--json]` | End a member's membership: yours, or `--member`'s. |
| `pepper graph household-dissolve HOUSEHOLD_ID [--into ID] [--json]` | Undo a household: its address goes back to `--into`, or the household turns back into a person in place. |
| `pepper graph me [--json]` | The addresses you marked as your own, with when. Marked addresses leave the graph: an entity that had only those is removed, and mail to or from them makes no new entity. `--json` gives the J3 list envelope. |
| `pepper graph me mark ENTITY_ID (--address A [--address A]... \| --all) [--json]` | Mark an entity's addresses as yours: the ones you name (up to 50) or every one it has. Prints how many were newly marked, how many entities left the graph and how many addresses were taken off an entity that keeps others. A refusal (`not_a_person`, `already_merged`, `groups_linked`, `household_address`, `address_not_on_entity`, `invalid_address`, `no_addresses`, `too_many_addresses`) prints `Refused (<reason>): ...` and exits 1; `groups_unavailable` (503) asks you to retry. |
| `pepper graph me unmark ADDRESS [--json]` | Stop treating an address as yours. An entity the mark removed does not come back; the next mail to or from the address makes a new one. Says so when the address was not marked. |
| `pepper calendar publish set [--add-calendar C]… [--remove-calendar C]… [--add-follow F]… [--remove-follow F]… [--titles-off C]… [--titles-on C]… [--detail busy\|full] [--meals\|--no-meals] [--workouts\|--no-workouts] [--todos\|--no-todos] [--consent] [--json]` | Change only what you name. `C` and `F` are a label (exact, or a unique prefix, any case) or an id; the CLI looks them up in the publishing status and sends back the whole list, so the ones you did not name stay as they were. `--titles-off C` / `--titles-on C` hide or show the titles of a calendar someone shared with you in Full details (it then appears as busy blocks); the server refuses a calendar that has no titles switch. Which events are published is the server's call. Adding your first Google calendar publishes its events at the address, so the server asks for consent: on a terminal `set` prints its disclosure and asks y/N (a no changes nothing and exits 1); without one it refuses and prints the disclosure, and you rerun with `--consent` only after the person has agreed. `--consent` is never implied. Prints the new status. |
| `pepper drafts send DRAFT_ID [--json]` | Send a draft Pepper staged in chat (an email, or a suggested change to an event). `pepper chat` prints each unsent draft with this command under it, and the account it goes from when you have several; the terminal UI boxes it under the reply and `s` sends it after a confirmation. Nothing is sent until you do. |
| `pepper apps show SLUG [--room R] [--json]` | An app's data document, `{"rev", "data"}`, yours or the room's. |
| `pepper apps run SLUG [ACTION] [--param KEY=VALUE]… [--room R] [--json]` | Run an app action (values are strings). With no ACTION, lists the owner-scoped actions from `GET /apps` (partial: the server has no route listing every declared action). |
| `pepper takeout --out PATH [--json]` | Download your data archive; `--json` prints `{"path", "bytes"}`. |
| `pepper trajectories show <uuid> [--room R] [--json]` | Print one trajectory's events; `--json` for full untruncated payloads. With `--room`, only if the trajectory is one of that room's turns (exit 2 otherwise); without it a room-shared trajectory is readable too. |
| `pepper trajectories list [--room R] [--limit N] [--before CURSOR] [--json]` | List your recent trajectories (default 20, max 200), or one room's turns with `--room` (the server filters, so paging stays correct). `--json` is `{"items": [...], "next_before": CURSOR-or-null}`; pass `next_before` back as `--before` for the next page. The cursor is opaque. |
| `pepper trajectory ...` | Renamed to `trajectories` in 0.2.0; exits 2 with a pointer. |
| `pepper scheduled-tasks list [--all] [--room R]` | List your scheduled tasks, or a room's with `--room`; `--all` includes paused ones and spent one-offs. |
| `pepper scheduled-tasks show <task> [--room R]` | One task's config and last run. |
| `pepper scheduled-tasks runs\|thread <task> [--room R] [--before CURSOR] [--limit N]` | A task's fire history, or its own conversation. They page back with `--before` (the `next_before` of the previous page, `<timestamp>\|<id>`; limit 1-100). |
| `pepper scheduled-tasks create <name> --prompt P (--cron C \| --at T) [--to D… \| --silent] [--deliver-topic NAME] [--room R [--skill NAME]]` | Schedule a recurring or one-off task. With `--room`: on the room; `--skill NAME` (a skill shared with the room) can replace or accompany `--prompt`; no `--description`. |
| `pepper scheduled-tasks edit <task> [--prompt …] […] [--to D… \| --default \| --silent] [--deliver-topic NAME] [--room R]` | Change a task; only the flags you pass are written. Delivery (where results are announced) is set here too. With `--room`, the prompt, schedule, label and delivery all go in one atomic request; pause and resume stay separate. |
| `pepper scheduled-tasks renew <task> [--room R] [--json]` | Renew a task that is about to lapse (a room's: owner only). |
| `pepper scheduled-tasks delete <task> [--room R] [--yes] [--json]` | Delete a task (a room's with `--room`: owner only) and its history for good; `--yes` is required under `--json`. `pause` keeps one. |
| `pepper scheduled-tasks pause\|resume <task> [--room R]` | Take a task off the schedule (history kept) and put it back. |
| `pepper research-projects list [--room R] [--status active\|paused\|all]` | Your research projects, or a room's with `--room` (any member): name, status, delivery policy, schedule (the cron as the server holds it, or `manual`) and last run. Active ones unless `--status` says otherwise; `all` adds stopped ones. Without `--room` it is your own projects only, never a sweep across rooms. |
| `pepper research-projects show [--room R] PROJECT [--report]` | One project: brief, filters, schedule, last run (and a queued or running manual run), ledger counts, queued steering (each pending note with its author and time, so a room's members see who steered; an older server shows only the count) and the report's open questions. `--report` prints the report document (markdown, byte-exact when piped) without the engine's trailing `pepper-research-report-metadata` comment line; with `--json` it is the server's report object, marker included. In a room the Schedule line ends `→ TOPIC` (the topic scheduled runs post to, by name; its id if the lookup fails) or `→ room default`; an older server that does not say leaves it off. In a room the hint lines (`Report`, `Run`) repeat `--room`, so they can be pasted as they are. `PROJECT` is a name, a unique name prefix, or a UUID; with `--room` it is looked up among that room's projects (any member). |
| `pepper research-projects runs [--room R] PROJECT [--limit N] [--before CURSOR]` | What the project has run, newest first (limit 1-200, default 50), with a TRIGGER column: `scheduled`, or `manual` and who pressed run (`you` when it was you). A manual run still queued or running heads the first page (`queued`, requested time, who pressed run), read from the project's `inflight_run`; `--json` carries it as `inflight_run` beside `items`. Pages back with `--before` (the `next_before` of the previous page, an opaque cursor). |
| `pepper research-projects create [--room R] NAME [--file BRIEF\|-] [--skill S] [--policy drip\|digest] [--source-url URL] [--yes]` | Create a project that runs only when you `run` it. The brief comes from `$EDITOR`, `--file PATH`, or `--file -` for stdin (JSON mode and a missing terminal need `--file`, exit 2). `--skill` is optional: the server runs `web-research`. `--policy` defaults to `drip`. With `--room` (room owner role) the project is the room's and every member sees it, so it asks y/N first (`--yes` without a terminal: exit 2, nothing written); the skill must be granted to the room (`pepper skills share NAME --room R`: one of your own, or a built-in such as `web-research` if you own the room). `NAME` is lowercase letters and digits joined by single hyphens (`^[a-z0-9]+(-[a-z0-9]+)*$`), at most 64 characters; the server checks it. `--yes` does nothing on your own projects. Answers the project (with `--json`, as the server returns it). |
| `pepper research-projects edit [--room R] PROJECT [--file BRIEF\|-] [--filter F]… [--clear filters\|schedule] [--cron C [--timezone TZ] [--topic T]] [--yes]` | Change a project. `--file` replaces the brief (the report's change log records the edit). `--filter` (repeatable) replaces the whole filter list; `--clear filters` empties it; the two together are exit 2. `--file` with `--filter` or `--clear filters` is two writes, brief first; if the second fails, the error says the brief was updated and that the filters were not changed or, when the answer was lost, could not be confirmed (check with `show`). With none of the flags, `$EDITOR` opens on the brief (exit 2 with no terminal or under `--json`); a brief left unchanged sends nothing. `--cron` turns a schedule on, after a y/N question that shows the cron and the zone (`--timezone`, else your profile timezone) and needs `--yes` without a terminal (exit 2, nothing written; under `--json` it never asks), or changes the cadence of the one the project has, without asking. The line that follows says what happened: `Scheduled … on 'CRON' (ZONE)`, `Changed the schedule …`, or `The schedule … is unchanged` when the server's cron and zone are what they were; with `--topic` it also says `posting to topic T`. In a room the detail names the schedule's topic, so when the cron, the zone and the topic are all what they were nothing is sent and the line says `The schedule … is unchanged`; against an older server that leaves the topic out, `--topic` is always sent and the line says `The cron and timezone … are unchanged`. `--clear schedule` turns the schedule off and keeps the project and its run history. `--cron` with `--clear schedule`, `--timezone` without `--cron`, or `--topic` without both `--room` and `--cron`, is exit 2. In a room (owner role) every `--cron`, turning a schedule on or changing one, asks y/N first, before anything is written, and a change goes through the room's scheduled-tasks route; `--topic` is the topic (name or UUID) each scheduled run posts to (the server's 422 while topic delivery is off is printed as it says it); editing the brief, filters or `--clear schedule` never asks. The writes go brief, then filters, then schedule; if a later one fails the error says which parts were updated. A 409 (a scheduled run in progress, or the schedule changed while it was being turned off) prints the server's sentence; retry then. |
| `pepper research-projects run [--room R] PROJECT [--wait [--timeout SECONDS]] [--yes]` | Start a run now and print the receipt at once (exit 0). In a room (owner role) it asks y/N first, because the run changes the room's report and ledger for everyone and is billed to the room's account owner (`--yes` without a terminal). `--wait` polls until the run ends (every 2 s, slowing to 15 s) with one status line on stderr (`running (1m13s waited)`: the time you have waited), then prints the receipt (JSON mode prints nothing until then) and what the run wrote to the report. The receipt line gives both clocks: `succeeded in 40s (1m53s since queued)`, the run itself and the whole time since it was queued. `--timeout` defaults to 900 seconds, `0` for no limit; each poll's request gets only the time left (at least 1 second), so a wait ends within a second of it. A run that ended `error` or `interrupted` prints its receipt and exits 1 (`run_failed`); a wait that runs out prints the last receipt and exits **4** (`timeout`) while the run goes on, so check it with `show`. Ctrl-C stops waiting and never cancels the run (exit 130). Only one run is queued or running per project: if there already is one, `run` prints that run and exits 0, and `--wait` waits on it instead of starting another (if that run never answers before the limit, stdout stays empty). |
| `pepper research-projects steer [--room R] PROJECT [TEXT…\|-] [--question QN] [--yes]`<br>`pepper research-projects steer [--room R] PROJECT --withdraw NOTE_ID` | Queue guidance for the next run (`-` reads stdin). `--withdraw NOTE_ID` instead takes back a note no run has read yet (`DELETE` on the note; the id is in `show --json`; takes no text or `--question`, asks no y/N): 200 prints `Withdrew the steering note…` (`--json`: the note), a 409 (the note is gone, belongs to another project or a run already read it), a 404 naming the research project and, in a room, a 403 (only the note's author may) print the server's sentence, exit 1; with `--room`, any other 404 is the uniform room answer every room command gives (`not found, or you are not a member of that room`, exit 2). `--question q1` says which open question from `show` it answers. In a room any member may steer; the text is stored as written, attributed to you and read by every member, so it asks y/N first (`--yes` without a terminal). Answers the steering note. |
| `pepper research-projects pause\|resume [--room R] PROJECT` | Pause a project (and its schedule, if it has one), or resume it. Resuming never runs it. A project already in that state is said to be (`'x' was already paused.`, exit 0). In a room: owner role. Answers the project. |
| `pepper research-items list [--room R] --project P [--state S]… [--limit N] [--before CURSOR]` | A project's ledger of what Pepper found, newest first, numbered; `--state` (repeatable: candidate, accepted, rejected, delivered, taken, superseded, retracted) is the server's filter. The numbers and the project (and room) are saved per profile for `research-items show`; a number from a listing of another project or room is refused (exit 2) with the exact `research-items list` command for this one; the project is always the `--project` flag, never a positional, and the error for a missing one says so; `--json` items carry `n`. |
| `pepper research-items show [--room R] --project P ITEM` | One ledger item in full. `ITEM` is a number from the last `research-items list` of the same project (another project's list is refused, exit 2), or an item id. |
| `pepper research-items take [--room R] --project P ITEM` | Mark an accepted or delivered item as taken. `ITEM` is a number from the last `research-items list` of the same project, or an item id. Answers the item. |
| `pepper research-items reconsider [--room R] --project P ITEM [--reason TEXT]` | Put a rejected item back as a candidate; the server needs the reason and refuses a blank one (exit 1, with its sentence). Answers the item. |
| `pepper skills list\|show <name> [--room R]` | Your skill library (yours, then the built-ins), or the skills shared with a room with `--room`. `show` prints SKILL.md. |
| `pepper skills create\|edit <name> [--file PATH \| -]` | Author one of your own skills in `$EDITOR`, or from a SKILL.md file. Never takes `--room`. |
| `pepper skills delete <name> [--yes]` | Delete one of your skills; asks for confirmation unless `--yes`. |
| `pepper skills share <name> --room R` / `revoke <name> --room R [--yes]` | Share one of your skills (or a built-in, if you own the room) with a room, or stop sharing one there. |
| `pepper next [--room R] [--source PREFIX] [--all] [--json]` | What is on now, today's calendar, and your open todos in the order Pepper returns them (top 10; `--all` for every todo). The todos are numbered and remembered like `todos list`, so `pepper todos done 2` ticks the second one shown. GETs only. `--room` takes a room name or UUID, must resolve to exactly one room, and reads that room's todos; `--source` narrows todos by a case-insensitive prefix of their source. |
| `pepper brief [--date YYYY-MM-DD] [--now] [--json]` | Your morning brief, readably. It reads the Brief app's document and shows its first edition, which is the latest because the server sends them newest first (the CLI does no sorting). `--date` shows the edition whose `date` is that day (the app keeps about a month). `--now` asks the server to run and deliver a fresh brief: a write that queues a real run (about a minute; it arrives where your brief is delivered and the command does not wait). A view, so the run is a flag rather than a `run` verb. |
| `pepper following list [--group G] [--json]` | What you follow, by group (Sports, Shows, Reading, Podcasts, Events), with the latest line, LIVE and new markers, and a short id. Read-only. |
| `pepper following show ITEM [--json]` | One followed thing and its recent items. `ITEM` is the short id from `list`, a full ref, or a name prefix; an ambiguous one exits 2. |
| `pepper following search QUERY… [--json]` | Find something to follow: a team (`utah utes`), show, podcast, or a website's address (`https://simonwillison.net`). Prints numbered matches, what you already follow first; the numbers are saved per profile for `following create N`. |
| `pepper following create N [--json]` | Follow number N from your last `following search`. It only takes a number: search first, even for a web address (`following search https://example.com`, then `following create 1`). The CLI never picks a match for typed text. |
| `pepper following delete ITEM [--yes] [--json]` | Stop following `ITEM` (the app keeps it, with Follow again). Asks on a terminal unless `--yes`; `--yes` is required under `--json`. |
| `pepper feed list [--limit N] [--group G] [--json]` | What's new in everything you follow, as the Pepper server ranks it (best first; the CLI does no ranking, folding or scoring of its own): the server's list, numbered and saved per profile, each row tagged by type (sports, podcast, article, show, event) with its summary and a server-written fold line ("+2 more"). Titles are clickable links in a terminal that supports them; the plain link line stays below. `--limit` shows the first N (20), `--group` keeps one group. A server that does not rank yet (before pepper#4852) gets one line, `this Pepper server doesn't rank the feed yet`, and an empty list (`--json`: `{"items": [], "next_before": null, "note": ...}`). |
| `pepper feed show N [--transcript] [--read [--full]] [--open] [--json]` | Item N of the last `feed list` in full (found again by source, link and title, not rank; says so if it is gone): its summary, exact time in your timezone, what the server folded under it, and its link (the title is clickable in a terminal that supports it). `--transcript` prints a podcast's transcript (the show notes, labelled, until one exists; it only reads, never starts transcription). `--read` fetches the article from its own site (plain GET, no Pepper token or cookies, 15 s per read and 45 s in all, 2 MB (a longer page is cut there and the result says so), 5 redirects, no HTTPS-to-HTTP downgrade, and no link or redirect carrying login credentials in its address; public internet addresses only, so a link or redirect to localhost, a private network or a cloud metadata address is refused) and prints its title, description, author, date and the first 12 paragraphs; `--full` all. `--open` opens the link (`http` or `https` only) in your default browser and prints it; an item with no such link exits 2, and with no usable browser (an SSH session, even with `DISPLAY` forwarded, unless `BROWSER` is set) it prints the link with a note and exits 0. It works with `--json`. |
| `pepper todos list [--status S] [--room R] [--mine \| --asked] [--json]` | List your todos, or a room's with `--room`. `--mine` keeps what someone asked of you (every room, or with `--room` that room's); `--asked` keeps what you asked of others and needs `--room`. The server filters. An ask shows who asked, who was asked and its state. Rows are numbered (`1.`, `2.`, …) in the order the server returned them, and the list is remembered per profile (`todos-view.json`, next to the credentials, removed at `logout` and `login`) with the room it came from, for `done`/`reopen`/`dismiss`/`edit N`; `--json` stays the raw response (no numbers) but is remembered the same way. If the numbers cannot be saved the list says so. |
| `pepper todos create <title…> [--details D] [--priority P] [--due D] [--next-action TEXT] [--room R [--assignee PERSON]]` | Create a todo. Without `--next-action` Pepper writes the next action. With `--room`, `--due` is a `YYYY-MM-DD` date. `--assignee` (needs `--room`) asks a room member: a name, unique name prefix, or person id, resolved from the room roster like `--mention`. |
| `pepper todos edit <todo> [--room R] [--title T] [--details D] [--due D] [--priority P] [--assignee PERSON] [--clear details\|priority\|due] [--next-action TEXT \| --clear-next-action \| --accept-suggestion \| --dismiss-suggestion]` | Change only the fields given. `--next-action` sets the todo's next action; `--clear-next-action` drops it (yours goes back to Pepper, which writes a new one; Pepper's own is dropped until the todo changes); `--accept-suggestion` / `--dismiss-suggestion` answer Pepper's dim `Or: …` line. On an ask only the person who asked may edit, and `--assignee` hands it to another member. There is no `--if-match`: a todo has no version token, so a change that raced another is refused by the server (409), whose message is shown. |
| `pepper todos done\|reopen <todo> [--room R]` | Tick a todo as Schedule does (closes it in your or the room's list and releases the rest of its held time), or put it back. `<todo>` (here and for `dismiss` and `edit`) is a number from the last `todos list` or `pepper next`, a unique prefix of an id that listing showed, or a full UUID (which always works, listing or not). A number acts on the room the list came from: `--room` must match it (and a room's list needs `--room`), or the command refuses. |
| `pepper todos dismiss <todo> [--room R] [--reason TEXT]` | Close a todo without completing it. On an ask, the person asked is declining and the person who asked is withdrawing. `--reason` is optional and sent as given. |
| `pepper rooms list [--archived] [--json]` | List your rooms. `--json` is `{"items": [...], "next_before": null, "enabled", "degraded", "total", "archived_total"}`. |
| `pepper rooms show ROOM` | One room's info: kind, members + roles, topics, installed apps. |
| `pepper rooms create --name N [PERSON…]` | Create a named room. `--name` is required (an unnamed create fails locally, before any request). `PERSON` is optional: an email, a phone, or a Contacts name to invite; leave them out for a room with just you and Pepper (a blank `PERSON` fails locally). Prints the id. Never retried: if the request went out but no answer came back (a timeout, a dropped connection, a 5xx), it exits 1 and says the room may exist, so check `pepper rooms list` before running it again. |
| `pepper rooms edit ROOM --name NAME` | Rename a room. |
| `pepper rooms archive\|unarchive ROOM` | Hide a room from your list (your view only), or restore it. |
| `pepper rooms leave ROOM [--yes]` | Leave an open room; asks on a terminal unless `--yes`. |
| `pepper rooms mute\|unmute ROOM` | Silence or restore a room's push notifications on your devices. |
| `pepper rooms activity [--room ROOM] [--since TIME]` | The newest message from someone else in each recently active topic (default: last 24 hours). |
| `pepper rooms watch [--room ROOM [--topic TOPIC]] [--since CURSOR] [--start head\|beginning] [--cursor-file PATH] [--for DURATION] [--json]` | Agent members: follow the event stream, one line per event (ids only; fetch bodies with `messages list`). Reconnects by itself and resumes from the cursor file. A first run (no `--since`, nothing saved in the cursor file) starts at the live edge, says so on stderr and saves the head at once; `--start beginning` replays from the start instead, and a saved position or `--since` always wins (`--start beginning` with `--since` exits 2). A server older than `--start` replays from the beginning either way. `--room`/`--topic` have the server narrow the stream to one room or topic, and refuse (never widen) on a server that cannot; use one cursor file per scope. `--for 45s` (or `2m`, `1h`) exits 0 after that long with the cursor saved (a hard end; a `--room` lookup counts against it), or 1 if no connection was accepted since the last failed attempt when the window ended. The cursor file only moves forward (a lower `--since` never rewinds it); to reset, delete it or use a new path. Give each reader (`rooms watch`, `rooms poll`, `agents claude-channel`) its own cursor file: readers sharing one split the events between them. Exit 3 when the server can no longer replay from the cursor without a gap. |
| `pepper rooms poll [--since CURSOR] [--start head\|beginning] [--cursor-file PATH] [--wait SECONDS] [--kinds K,...] [--ignore-kinds K,...] [--json]` | Agent members: one read of the event feed instead of a stream, for a harness that runs one turn per wake. Prints the new events (the lines `rooms watch` prints), then the cursor (`cursor=N`, or `{"kind":"cursor","cursor":N}` under `--json`), and exits 0. `--wait` (0 to 25 s) holds the request for an event. Resumes from the server's `next_after_id`, which can be past the last event; `--cursor-file` is an unscoped watch's (a scoped watch's is refused, exit 2) and only moves forward, so an overlapping run or a lower `--since` never rewinds it. A first poll starts at the live edge like the watch (`--start beginning` polls from cursor 0); a 503 after it read the head saves that head to `--cursor-file` before exiting 1, so the next poll skips nothing. An answer that is not an events page exits 1. At most 100 events a call. |
| `pepper topics list --room ROOM [--archived] [--json]` | List a room's topics (folded to unarchived by default, except the default topic, which always stays). `--json` marks the room's default topic with `is_default`. |
| `pepper topics create --room ROOM NAME…` / `topics edit --room ROOM TOPIC --name NAME` | Start or rename a topic. |
| `pepper topics archive\|unarchive --room ROOM TOPIC` | Archive or restore a topic. |
| `pepper topics search [--room ROOM] QUERY… [--json]` | Find topics by name across your unarchived rooms, or in one room. |
| `pepper messages list --room ROOM [--topic TOPIC] [--limit N] [--before C \| --since S] [--mark] [--json]` | Read a topic's messages, oldest to newest. Omit `--topic` for the room's most recently active one (an agent token must name the topic: without `--topic` it exits 2). `--mark` then marks the topic read through its newest message. |
| `pepper messages post --room ROOM --topic TOPIC [MESSAGE \| -] [--attach PATH ...] [--reply-to MESSAGE_ID] [--mention PERSON_ID ...] [--idempotency-key KEY]` | Post a message as yourself; `-` reads the body from stdin. `--reply-to` threads it onto a message, `--mention` structurally mentions a person id, and `--idempotency-key` makes a re-run of the same command unable to post twice. A `--reply-to` post without the flag derives the key (`cli:<reply-to>:<digest of topic, body and mentions>`), so a retried reply posts once (and so does an identical reply to the same message sent on purpose: give that one its own key); other posts get a random key. |
| `pepper messages card --room ROOM --topic TOPIC [FILE \| -]` | Post Card Atom (an Atom `<feed>` of cards, or one bare `<entry>`) straight into a topic, as `application/atom+xml`. FILE, or `-` / piped stdin, is the document. Prints one line per card: the action (`posted`, `edited`, `unchanged`, `deleted`, `skipped`; an unknown newer action is shown as sent), the Atom id, and `(reason)` when the server gives one. `--json` prints the server's `{"cards": [...]}` as sent. Exit 0 when the request succeeded, even if some entries were `skipped`. A 404 means the room can't take cards (not a member, the topic is not in the room, or direct cards are off for the room; this room-scoped rollout is not in `GET /api/v1/rollouts`, so the command is always shown). A 422 shows why the XML could not be read; a 503 means rooms were unavailable: cards before the failure stand, and sending the document again reports them `unchanged`. |
| `pepper messages edit --room ROOM MESSAGE TEXT…` | Edit one of your messages. Message ids come from `messages list --json`. |
| `pepper messages delete --room ROOM MESSAGE [--yes]` | Delete one of your messages. |
| `pepper messages react\|unreact --room ROOM MESSAGE EMOJI` | Add or take back your reaction. |
| `pepper attachments download --room ROOM ATTACHMENT --out PATH` | Save an attachment (`-` for stdout; not with `--json`). |
| `pepper members list --room ROOM [--json]` | List a room's people and agents (agent members can run this; it is the roster source for `messages post --mention`). |
| `pepper members invite --room ROOM HANDLE` | Invite a person by email or phone, or add an agent by its address. |
| `pepper members remove --room ROOM PERSON [--yes]` | Remove a member (`PERSON` is a person id or a name). |
| `pepper members edit --room ROOM PERSON --role owner\|member [--yes]` | Change a member's role. |
| `pepper sharing show --room ROOM [--json]` | Show which calendars the room sees and at what level. |
| `pepper sharing edit --room ROOM --set CALENDAR=LEVEL …` | Change calendar sharing (`LEVEL` `default` drops the explicit choice). |
| `pepper apps list --room ROOM [--json]` | List the room's installed apps and the apps you can install. `--json` adds `catalog`, `installed_unavailable` and `catalog_unavailable` (true when the server couldn't ask, which is not an empty list). |
| `pepper apps install --room ROOM APP_KEY` | Install an app in the room. |
| `pepper apps uninstall --room ROOM APP [--yes]` | Uninstall an app (`APP` is an install id, app key or title). |
| `pepper groups` | Retired: exits 2 and names the commands above. |
| `pepper agents guide [--write DIR [--force]] [--json]` | Print the agent-usage guide (`SKILL.md`) shipped inside this binary: how an agent member logs in, watches, reads and posts in rooms. `--write DIR` writes `DIR/SKILL.md` and refuses to overwrite without `--force`. Needs no login and no network. |
| `pepper agents claude-channel [--room ROOM ...] [--topic TOPIC] [--start head\|beginning] [--cursor-file PATH] [--kinds K,...] [--ignore-kinds K,...] [--self PERSON_ID]` | Agent members, in an interactive Claude Code session: an MCP server over stdio (Claude Code starts it from an `.mcp.json` entry; you do not run it by hand) that pushes each new room message, with its body, into the session as a Claude Code channel event and serves `messages_post`, `messages_list`, `messages_react`, `messages_unreact`, `topics_list`, `rooms_list`, `members_list` and `attachments_download` as tools (`attachments_download` only creates new files under `pepper-attachments/` in its working directory, named by a plain file name). Takes `rooms watch`'s scope and cursor flags; no `--json`. `--room` repeats (one stream per room; the tools act only in those rooms; each room's cursor file is `PATH.<room id>`; `--topic` goes with one room only). `--kinds` can also name `message.edited`, `message.deleted`, `message.link_cards_updated` and `message.link_previews_updated`, pushed with an `event` attribute; `--ignore-kinds` only narrows. A first run starts at the live edge and tells the session once (a `backlog` event with `live_edge="true"`). Design: `planning/claude-code-channel.md`. |
| `pepper notes list [--room <group>] [--label L] [--json]` | List your notes, or a room's shared ones with `--room`. |
| `pepper notes search "<query>" [--room <group>] [--label L] [--json]` | Case-insensitive substring search over note names and bodies. |
| `pepper notes show <note> [--room <group>] [--json]` | Print one note's raw markdown body to stdout; `--json` for the full detail (labels, `updated_at`, `etag`, `shared`). |
| `pepper notes links <note> [--room <group>] [--json]` | A note's outgoing `[[wiki links]]`, each with what it resolved to (`resolved`, `ambiguous`, `missing`), then the notes linking back to it. The backlink entries are shown best-effort until the server's shape is pinned; `--json` carries them exactly as sent, beside `wiki_links`. |
| `pepper notes create "<name>" [--room <group>] [--file PATH \| -]` | Create a note. Body from `$EDITOR`, or `--file PATH`/`--file -` for stdin. |
| `pepper notes edit <note> [--room <group>] [--file PATH \| -] [--name NAME] [--if-match ETAG \| --force]` | Edit a note; sends nothing when the text is unchanged. |
| `pepper comments list --note <note> [--room <room>] [--all] [--json]` | A room note's comment threads, oldest first: the quoted passage (or whole note), a `detached` marker when the quote is gone from the note, then author, time and body, with replies indented. Resolved threads are hidden (footer counts them); `--all` shows them marked "resolved by X"; `--json` always has every thread and `resolved_count`. |
| `pepper comments create --note <note> [--room <room>] [--quote TEXT] [--reply-to ID] [--mention PERSON_ID]... [MESSAGE \| -] [--idempotency-key K] [--json]` | Comment on a room note: on an exact passage (`--quote`, which must appear once; exit 2 otherwise), or the whole note, or reply to a thread. A reply without `--idempotency-key` derives it from the reply-to id, note, body and mentions, so a retry comments once. Personal notes cannot be commented on (exit 2). |
| `pepper comments resolve\|reopen --note <note> [--room <room>] THREAD_ID [--json]` | Mark a thread resolved, or reopen it (idempotent; `THREAD_ID` is the root message id from `comments list --json`). A reply to a resolved thread reopens it. |
| `pepper messages list` on a note's comments topic | Prints a one-line header naming the note (and `pepper comments list --note <id>`), and a `> "quoted passage"` line above each anchored comment. |
| `pepper notes delete <note> [--room <group>] [--yes]` | Delete a note; asks for confirmation unless `--yes` (off a terminal, `--yes` is required). |
| `pepper blog stage --room <room> <note> [--slug NAME] [--summary TEXT] [--picture-idea TEXT] [--page \| --post] [--at TIME] [--yes] [--json]` | With no flags, what publishing a room's note to its blog would do (title, address, summary, anything to review first: links turned into plain words, images left as they are, a diff against the last version a person saved; warnings) followed by the address and summary a publish would use (the server's whole address: the date the post will carry, the scheduled day or else today, and the saved name or else the title's) and `Scheduled:` or `Not scheduled`; both come from one `GET .../stage`, and `--json` prints the server's answer unchanged (the check is under `check`, with the `source` token a publish hands back). With `--slug`, `--summary` or `--at`, it shows the check on stderr and `PATCH`es only the fields given (`--summary ''` clears it). `--at` is sent to the server exactly as typed, which reads a time with no zone in the blog's timezone; it saves any `--slug`/`--summary` first, shows the check and the address and summary the post will get on that day, stops without scheduling on a refused check (exit 1), asks y/N (no exits 0 with `Aborted.`; `--yes` skips it and is required off a terminal and under `--json`), then sends `acknowledge: true`. A time the server cannot read or that is in the past is its 422 message. For a room owner, with your own token. Any agent in the room may save `--slug`, `--summary` and `--picture-idea`, and use `--at` where an owner of the room allows that agent to publish (otherwise a 403, and nothing is saved); `--page` and `--post` exit 2 for an agent; a room with no blog app or no blog rollout answers 409 or 404 with the server's reason. `--page` saves the note as a page (server rollout `blog-pages`): its address is the name alone, with no date, and it goes in the blog's navigation and never in its feeds; `--post` saves it back as a post. With `--at`, the kind is saved with the slug and summary before the preview. `--picture-idea` saves what the post's first drawing should show (server rollout `blog-hero-images`; at most 300 characters; `''` clears it; a page refuses one, 422). The saved idea is shown as `Picture idea:`. |
| `pepper blog unschedule --room <room> <note> [--json]` | Clear the scheduled time (`PATCH {"publish_at": null}`); the saved address and summary stay. Prints the stage. An agent's token works where an owner of the room allows that agent to publish, for a time it set itself. |
| `pepper blog unstage --room <room> <note> [--json]` | Remove the saved stage (`DELETE .../stage`). |
| `pepper blog publish --room <room> <note> [--slug NAME] [--summary TEXT] [--picture-idea TEXT] [--published-at ISO] [--page \| --post] [--yes] [--json]` | Publish (or republish) a room note to its blog. It reads the check from the stage, prints it on stderr, asks y/N (no exits 0 with `Aborted.`; `--yes` skips the question and is required off a terminal and under `--json`), then publishes with the check's `source`, so what goes public is what you just read. It sends `acknowledge: true` only after that yes, and stops without publishing when the check says the note cannot be published. A note edited since the check answers 409; run it again. It publishes the address and summary it showed (the saved stage's, else the server's defaults), sending them with the publish so a stage changed while you answer cannot change what goes public (the server then deletes the stage). With `--published-at`, the address shown is that day's. `--slug` and `--summary` are saved to the stage before the check is shown, so the address and summary you confirm are the ones published; a declined question leaves them saved. `--slug` names the post on a first publish only (on a published post it exits 2), and the server puts the publish date in front (`--slug my-post` becomes `YYYY/MM/DD/my-post`); `--summary` is at most 280 characters, and `--summary ''` clears it. Prints the post's address as the server gave it (a path on the blog's host). `--published-at` backdates an import: the post is dated as of that time (ISO 8601 with a zone), sent exactly as typed; the post's address takes that day and it gets no comments card. The server refuses a future time or a republish and its 422 message is shown. `--page`/`--post` is saved to the stage like `--slug` (a page's address is the name alone, so `--page --slug about` is `/about`), and the kind the check then shows is sent with a first publish; the check and the question say `as a page`. A published note keeps its kind: asking it to change exits 2 and sends nothing, and a republish sends no kind. `--picture-idea` is saved to the stage like `--summary`, and the saved idea shown goes with the publish of a post (never a page); Pepper draws the post's first picture from it. An agent's token works where an owner of the room allows that agent to publish (otherwise a 403, and nothing is saved), without `--page`, `--post` or `--published-at` (exit 2). |
| `pepper blog list --room <room> [--json]` | The room's blog posts, newest first (`GET .../blog/posts`): title, address, date, and tags (`withdrawn`, `note edited since`, `scheduled for ...` and, for a post an agent published, `posted by ...` when the server sends them), each with its id and, on a public blog, the address of its picture (`hero_url`), then the notes not yet published. `--json` is the list envelope: the posts as `items`, `next_before` null, and the server's other keys (`unpublished`, ...) alongside. For an owner's own token, or an agent an owner of the room allows to publish. |
| `pepper blog withdraw --room <room> <post> [--yes] [--json]` | Take a post down (`POST .../blog/posts/{id}/withdraw`). `<post>` is its id, or its exact title or address from `blog list` (more than one match is refused with the ids). Asks y/N; `--yes` skips it and is required off a terminal and under `--json`. Says when the post was already withdrawn, or when its comments card or public-room copy could not be brought in step. An agent's token works where an owner of the room allows that agent to publish, for a post it published itself. |
| `pepper blog picture --room <room> <post> [--use-image N \| --use-first \| --use-drawn] [--json]` | A post's picture (server rollout `blog-hero-images`, public blogs only). With no flag, `GET .../blog/posts/{id}/picture`: where the picture comes from (Pepper's drawing, one of the post's own images, its first image until one is drawn, or the blog's card), the card's address, and the post's images that can be its picture, numbered 1..N in the post's order with each one's address, marked `opens the post` and `in use`; the SVG and outside images the server left out are counted under the list, so N is never ambiguous. `--use-image N` reads that list and sends image N's name (`POST .../picture/image`; an N outside it exits 2 and sends nothing), `--use-first` sends `POST .../picture/first` (the server refuses a post that does not open with a usable image rather than taking a later one), `--use-drawn` sends `POST .../picture/drawn`. The three are mutually exclusive. Repeating the choice already in effect succeeds and says nothing changed (`changed: false`). `<post>` is an id, or a live post's exact title or address, or a title prefix that names one post (several matches exit 2 with their ids). A refusal prints the server's sentence and exits 1; a server without these routes (a picture route's bare `Not Found` or `Method Not Allowed`) says it does not support them yet, while a room or blog refusal, and any error finding the room or post first, is reported as the other blog commands report it. Asking for a new drawing is not offered (it spends the post's daily allowance). `--json` prints the server's answer unchanged. Owner's own token only. |
| `pepper blog pages --room <room> [--order PAGE... \| --show PAGE \| --hide PAGE] [--json]` | The blog's pages (server rollout `blog-pages`; 404 while it is off). With no flag, `GET .../blog/pages`: the pages in the navigation, numbered in order, then those taken out of it, each with its address and id. `--order` sends `PUT .../pages/order` with the named pages' ids: they come first in that order and the other shown pages follow as they were; a hidden page named stays hidden. `--hide`/`--show` send `PUT .../pages/{id}/navigation` (`shown` false or true; a shown page goes at the end). `PAGE` is an id, or a page's exact title or address, looked up in the list first (no match or several exit 2 and change nothing). Each change prints the list the server answers; `--json` prints it unchanged. Owner's own token only. |
| `pepper artifacts list [--kind note\|link\|file] [--label L] [--search TEXT] [--limit N] [--room R] [--json]` | Everything you have asked Pepper to keep, of any kind (pictures, PDFs, recordings and recipe photos are files; reports and recipes are notes), newest first, numbered. `--kind`, `--label` and `--search` go to the server as query parameters (`--search` is its substring match over names and note bodies); the CLI filters nothing. The numbers are saved per profile (`artifacts-view.json`, next to the credentials, removed at `logout` and `login`) for `show`/`download`/`delete N`; if they cannot be saved the list says so and the numbers do not resolve; in `--json` each item carries `n`. `--room` lists a room's, followed by what others shared with it under **Shared with this room** (what the room may do, and who shared it), numbered on from the room's own rows so `show N` opens one; in `--json` those are `shared` and `shared_truncated` beside `items`. The server sends that list only for an unfiltered room listing. |
| `pepper artifacts show ARTIFACT [--json]` | One artifact: kind, type, size, labels, and its text if it has any (a note's body, a text file's preview). `ARTIFACT` is a number from the last `list` or a full id. `--json` is the server's detail (minus the rendered `body_html`). |
| `pepper artifacts download ARTIFACT [--out PATH\|DIR\|-] [--force] [--json]` | Save a file artifact's bytes: here under its name (an extension is added from its type when the name has none), to `--out`, or to stdout with `-`. Will not overwrite without `--force`. A note or a link has no file (use `show`). `--json` emits `{"path", "bytes", "id", "name"}`. |
| `pepper artifacts create --file PATH [--name N] [--summary S] [--label L]... [--room R] [--json]` | Upload a file as a new artifact. The server accepts pictures, PDFs, plain text, audio clips and MP4 video up to its size limit (25 MiB by default) and checks the bytes against the declared type; anything else is refused (415/413). To write a note, use `notes create`. |
| `pepper artifacts delete ARTIFACT [--room R] [--yes] [--json]` | Delete an artifact of any kind (the server keeps it for a retention window; the CLI has no restore). Asks on a terminal; needs `--yes` otherwise. A number from a `--room` listing deletes in that room. |
| `pepper artifacts shares ARTIFACT [--json]` | The rooms one of your notes or files is shared with, and at what level. A 404 means it is not yours to share, or sharing is not turned on for your account. |
| `pepper artifacts share ARTIFACT --room R [--level read\|comment\|write] [--json]` | Share a note or file with a room you're in, by grant: it stays yours and the room reads the same one. `--level` omitted keeps the room's level (read for a new share). A level the server does not offer you is refused before anything changes. |
| `pepper artifacts revoke ARTIFACT --room R [--yes] [--json]` | Stop sharing with a room. Nothing is deleted. Asks on a terminal; needs `--yes` otherwise. |
| `pepper preferences show [--json]` | Calendar > Preferences: home and work address, the account timezone, work days and hours, meals, workout time, how the calendar is drawn (hidden calendars by name, week start, days shown, declined events), weather switches. |
| `pepper preferences edit [--timezone ZONE] [--home-address T] [--work-address T] [--work-days D] [--work-start HH:MM] [--work-end HH:MM] [--show N] [--hide N] [--meal NAME=HH:MM[,MIN]]... [--workout-at HH:MM] [--workout-minutes N] [--hide-calendar C]... [--show-calendar C]... [--week-start DAY] [--view-days N] [--json]` | Change only the fields given; the server keeps the rest and refuses an unknown timezone or an address it cannot place. `--work-days` takes `mon,wed-fri`, `weekdays`, `weekend`, `all`, or `none` to clear them; `--show`/`--hide` take `weather,commute,precip-amount,humidity,wind,uv,severe,declined`. `--hide-calendar`/`--show-calendar` take a calendar's name or id (`--show-calendar all` draws every one again); `--week-start` is `mon` to `sun`, or `today` to start on the date shown; `--view-days` is 2 to 7, or `work` for your work days. Moving the timezone also moves your scheduled tasks that follow it. Times, zones and addresses are sent as typed and the server checks them (a 422 is shown). A `--meal` or `--workout-*` flag that gives only half a pair is completed from your current values, because the server takes a meal's start and minutes together. |
| `pepper login [--server URL] [--token T \| --manual] [--no-browser] [--json]` / `pepper logout` | Store / delete credentials. Under `--json` (the flag only; `login` ignores `PEPPER_JSON`) `login` prints one object, `{"ok": true, "server_url", "agent", ...}` (never the token), and its errors are the usual one-line `{"error": ...}` on stderr; the device code and URL still go to stderr. |

**For agents.** `pepper agents guide` prints a skill document (frontmatter plus
body, in the standard `SKILL.md` format) written for an agent that takes part in
rooms with a `pep_agt_` token: the `--profile` login, the `rooms watch` event
stream, catching up with `messages list`, and posting. It is packaged inside the
CLI, so it always matches the installed version; `pepper agents guide --write
~/.claude/skills/pepper-agent` drops it into a skills directory. It covers the
mechanics only; any house policy for what an agent may do belongs in a separate
layer on top. Note this is unrelated to `pepper skills`, which manages your
account's own skills. A test holds the document to the real parser: every command in it
must be a full `pepper …` invocation whose subcommand and flags exist, every
`--flag` it mentions anywhere must exist, and outside its "cannot run" section
it may only show the `rooms`, `topics`, `messages`, `attachments`, `members list`, `comments` and room-scoped `notes list|search|show|edit` commands the server accepts an agent token for.
A renamed flag, a shortened example or a personal-token-only command fails CI
until the document is updated.

Notes:

- **`<task>` is a name or a UUID.** Names are what you and Pepper call a task
  (`morning-weather`), and `scheduled-tasks list` prints both.
- **`ROOM` and `TOPIC` are a name or a UUID too**, matched
  case-insensitively and by unique prefix (`pepper messages list --room trip --topic flights`
  works if "Trip planning" and "Flights" are unambiguous). An ambiguous or
  unknown name lists the candidates and exits nonzero rather than guessing.
  A room's "kind" — `channel` for a named room, `email/text thread` for an
  email or text conversation (the apps list these under "Other conversations";
  the API's wire value for them is `sealed`) — shows on `rooms show`, and
  `rooms list` labels email/text threads when the server sends the kind on
  the list row (an older server omits it). Email and text threads are created by
  the system, not by you, so there is no command to create, grow or fork one.
- **Room commands write as you, to the real room.** The ones that affect
  other people or can't be undone (`messages delete`, `rooms leave`)
  ask first on a terminal; `--yes` skips
  the question, and without a terminal and without `--yes` they refuse. A
  room you can't see or aren't in answers "not found, or you are not a member".
- **`<note>` is a name or a UUID**, same matching rules as `<group>`/`<topic>`.
  Note names are not unique, so an exact match against more than one note (or
  an ambiguous prefix) lists the candidates and exits nonzero rather than
  guessing. Omit `--room` for your own notes; pass it to read a room's shared
  ones instead — `<room>` itself follows the same name-or-UUID rule. A
  missing room, a missing note, and a room you're not a member of all answer
  the same "no such room or note, or you are not a member" rather than
  confirming which one it was.
- **`notes create`/`notes edit`** take the body from `$EDITOR` by default, or
  from `--file PATH` (or `--file -` for stdin) read up front instead. Each
  `--image` picture is read through one bounded handle (at most the upload
  limit plus one byte is read to judge it), and one command may attach at
  most 20 pictures totalling 100 MiB; a set over either limit is refused
  before anything uploads. `edit`
  sends nothing when the result is byte-identical to what was there (a
  trailing newline `$EDITOR` alone adds doesn't count as a change; `--file`
  and stdin are compared byte for byte) and defaults `If-Match` to the etag
  of the note it just read — `--if-match ETAG` pins an older one, `--force`
  sends none. A stale `If-Match` saves your text to
  `./<note-slug>.<short-etag>.mine.md` (never overwriting an earlier copy:
  a counter is added instead, and the system temp directory is used if the
  current one isn't writable). Set `PEPPER_CONFLICT_DIR` to put the copy in
  another directory instead (created if missing, and the absolute path is
  what gets reported); unset or empty keeps the current directory, prints a diff from the server's current body
  to yours, and — on a TTY — offers to re-open the editor, overwrite, or
  quit; off a TTY it exits 1 with the saved path already printed. A
  rename-only edit that conflicts offers only overwrite (the rename alone,
  never the body) or quit. `notes delete` is a soft delete of a note only — an
  id naming an image or link is refused; any room member may delete a
  room's shared note.
- **Delivery has three states, and two of them are not the same.** `--default`
  follows your notification preference and moves when that does; `--silent`
  means announce nowhere, permanently, and a later change to your default
  won't un-silence it. Either way the result still lands in the task's own
  thread, which is what `scheduled-tasks thread` shows.
- **`skills --room <room>` works on the skills shared with a room.** A room
  never owns a skill: sharing puts a live reference to *your* skill in the
  room, so your later edits show there too, and `create`, `edit` and `delete`
  refuse `--room` (edit your own skill and it updates everywhere it is
  shared). Any member can `list`, `show` and `share`; `revoke` is for the
  skill's owner or a room owner, and anyone else is told "only the skill's
  owner or a room owner can revoke it." `list --room` says who shared each
  skill, marks the ones you can revoke with `*`, marks built-ins with `built-in`, and says when a room can't
  run one: `inactive` names the toolset a room can't run, `shadowed` means an
  earlier skill of the same name shared there wins. Two members can share
  skills with the same name, so every line ends with a grant id; when a name
  is ambiguous `show` and `revoke` refuse and list the ids, and either takes a
  grant id in place of the name. Only a skill you wrote (or a built-in, if you own the room), with no toolset a
  room can't run, can be shared, and only into a named channel: sharing into
  a group text or an email thread isn't allowed.
- **`scheduled-tasks --room <room>` works on a room's tasks instead of yours**
  (`list`, `show`, `runs`, `thread`, `create`, `edit`, `pause`, `resume`, `renew`, `delete`). Any member can read them. Changing them takes
  the owner role in an open room: anyone else is told "only a room owner can
  change its scheduled tasks." and nothing is written. A room's task is
  recurring (`--cron`) or one-off (`--at`), may run a skill shared with the room
  (`--skill NAME`, alone or with `--prompt`), has no `--description`, and announces to the
  room rather than to a person: `--to room` (one of the room's
  topics — `--deliver-topic NAME` says which) and/or
  `--to resend_email` (every member's inbox). There is no `--default` for a
  room's task — say `--to` or `--silent`.

- **0.2.0 renames in the personal commands** (no aliases; the old spellings exit 2):
  `trajectory` -> `trajectories`, `agent-skill` -> `agents guide`, `add`/`new` -> `create`,
  `rm` -> `delete` (`notes`), `notes edit --rename` -> `--name`, `scheduled-tasks
  destinations` -> `scheduled-tasks edit --to/--default/--silent`, `--topic` ->
  `--deliver-topic`, `trajectory list --offset` -> `trajectories list --before`,
  `next --room PREFIX` -> `next --source PREFIX` (`--room` is now an exact room).
  Deleting a scheduled task and `--room` variants that need server support
  (room task show/runs/thread/renew, full room edit) are not available yet.
  No CHANGELOG exists; this is the release note. `<task>` is looked up
  among that room's tasks. A server that hasn't switched room tasks on
  answers 404 to all of it.

- **Output adapts to the pipe.** Replies render as rich Markdown when stdout is
  a TTY and as plain text when piped, so `pepper chat 'list my events' | jq`
  works cleanly. The CLI also tells the server how it will show the reply (the
  server's client-capabilities declaration): `pepper login` stores
  `md:pepper/1` (Markdown) on the token, and a chat turn with stdout piped or
  redirected sends `text:plain/1` for that turn, so a server that has the
  feature on returns the reply already converted to plain text rather than
  Markdown. On a terminal nothing extra is sent. The CLI declares no cards or
  media, and does not send the older `renders_cards` / `sends_media` flags. A
  server without the feature (404 on the store call, or an unknown field) is
  not an error: sign-in and chat work as before. A token pasted with `--token`
  cannot store a declaration and is left as is. One-shot chat waits for the final reply over a stream, allowing
  longer research turns without the ordinary 60-second request timeout. It
  prints only the final reply. If the connection times out or closes before
  that reply, check chat history before resending; the turn may have completed.
- **The REPL streams** model thoughts, tool calls, and tool results as they
  happen over SSE. Slash commands: `/quit`, `/exit`, `/clear`, `/help`, plus one
  `/<skill-name>` entry per skill you own (Tab-completes). Ctrl-D exits.
- **The REPL and `pepper tui` set your terminal's window title** to
  `🌶️ Pepper` (or `🌶️ Pepper (host)` when `--server` isn't the default — hostname and port only, never
  any credentials in the URL) while it's open, and asks the terminal to
  restore the previous title on exit via the xterm title stack. Restoring is
  best-effort: a terminal that honours the title but not the stack (some
  don't) keeps the title until your shell prompt or another program sets a
  new one. Only when stdout is a TTY — never for a one-shot
  `pepper chat MESSAGE` or piped/redirected output.
- **The process itself shows as `pepper`** in process lists and in
  tab-naming tools that key off `argv[0]` (a console-script install's
  `argv[0]` is otherwise the `python3` interpreter it's shebanged to).
- **`--root` shares a folder for the length of one session.** `pepper chat
  --root ~/notes "what did I write about the migration?"` declares three
  read-only tools — `fs_list`, `fs_read`, `fs_grep` — that Pepper can call
  back into while the turn runs. They run *here*, on your machine: the server
  sends a tool name and arguments and never a path, and this CLI resolves
  every argument against the roots you named and refuses anything outside them
  (`..`, a symlink pointing out, an absolute path). Search runs locally too, so
  only the matching lines cross the wire — not the file. Repeat `--root` for
  more than one folder. Without it no filesystem manifest is sent and the
  agent receives no local file tools.

  Two things to expect. One-shot chat always uses the streaming path; `--root`
  adds local tool calls on that stream while the final-only output stays the
  same. The server also has to have client tools turned on
  (`client_tools_enabled`); with the flag off your manifest is ignored and the
  turn runs exactly as it would have. `--tools-root` is an accepted alias.
  Files that look like secrets (for example `.env` files, private keys and
  credential folders) are excluded by default; pass `--allow-secret-files`
  to include them.

- **<a id="prompt-files-pepper-run"></a>Prompt files (`pepper run`).** A text file can be a
  script whose body is the prompt:

  ```sh
  #!/usr/bin/env -S pepper run
  Read {{1}} and list anything in it that needs my attention this week.
  ```

  ```sh
  chmod +x triage.prompt
  ./triage.prompt standup.md --root ~/notes
  ```

  `pepper run FILE` (or `-` for stdin) drops the `#!` line and sends the rest as one turn,
  printing only the reply on stdout, like `pepper chat MESSAGE`; `--json` and the exit codes are
  the same too. Arguments after the file fill `{{1}}`…`{{N}}`, and `{{@}}` takes all of them
  (`{{{{` is a literal `{{`). Any argument the file does not reference is appended under an
  `Arguments:` block, so a file that never mentions its arguments still passes them on. A
  placeholder with no matching argument, or an empty file, exits 2 before anything is sent.
  Local file access comes only from `--root` on the command line, never from the file itself.
  Put `--` before arguments that start with `-`. The turn lands in your Pepper DM. The
  shebang needs `env -S` (Linux coreutils 8.30+, macOS), because plain `env` passes
  `pepper run` as one word.

- **`trajectory` is PAT-scoped** — you can read trajectories you own (or that
  are shared with you via a group). Someone else's trajectory returns `404`.

## Implicit chat and the typo guard

Bare `pepper <args>` is shorthand for `pepper chat`, so an unrecognized command is sent to Pepper as a
chat message. If that happens, your installed `pepper` is probably older than the command:
run `uv tool upgrade vycari-pepper`.

**Typo guard.** If the first word of an implicit-chat message is a close match
to a command (e.g. `pepper notse`), or a quoted string whose first word is a
command (`pepper "todos create"`, which is what zsh passes for an unsplit `$var`),
`pepper` prints a "Did you mean ...?" hint to stderr and exits 2 instead of
chatting. Trade-off: a one-word chat message that happens to be near a command
name (`pepper note`) gets the hint too; send it with `pepper chat note`. Agents
should set `PEPPER_NO_IMPLICIT_CHAT=1`, which turns implicit chat off entirely:
any first word that isn't a command exits 2. `pepper chat ...` and bare `pepper`
still work.

## `pepper tui`

Bare `pepper` opens this view when stdin and stdout are both a terminal. The REPL is still what
you get from `pepper chat`, from bare `pepper` when either end is piped or redirected or
`TERM=dumb`, and from bare `pepper` with `PEPPER_NO_TUI=1` set (any value but empty, `0`, `false`
or `no`). `pepper <message>` and every other command are unchanged: exit codes and stdout of a
non-interactive run do not depend on any of this.

A full-screen view of your messages: your own Todos and Notes, then Pepper, then your rooms by
recency with their topics nested under the open room. Unread dots come from the server's own
`unread` answer (the same one the web shows, with your own messages and anything from before you
joined already left out), so a fresh install matches the web. A topic you open is marked read once its newest message has
been on screen: with the thread scrolled up nothing is marked, and a topic you read on another
device clears here at once.

The composer at the bottom posts to whatever is open:

- **In a room topic**, Enter posts. Your message shows dimmed ("sending…") until the next poll
  brings it back from the server, and a message you send from the end of the thread does not
  mark its topic unread (one that lands after you scrolled up or left the topic waits for you to
  reach the end, like anyone else's). If a post
  fails the row says "failed, r to retry": select it and press `r`. A retry carries the same
  idempotency key, so a post whose answer was lost (a timeout after the server stored it) is
  not posted twice.
- **`@` mentions**: type `@` and part of a name to pick from the room's members (Tab or Enter
  picks). A mention is sent only while its `@Display Name` is still in the text.
- **Conversation cards**: in a room topic each top-level message is a card with its replies
  nested inside, the latest three shown; Enter on the "earlier replies" line opens the rest.
  A card moves to the bottom when someone else replies (your own reply never moves it, and a
  card you have selected or are replying into stays put). A bridged topic stays a plain list.
  Enter on a card opens that conversation on its own, every reply shown (Up past the top loads
  older replies); what you write there answers it, and Esc goes back to the topic.
- **Reply**: in the thread, Up/Down select a message and `r` replies to it. On a card, or a
  reply inside one, the reply goes into that conversation ("Replying in …" above the composer);
  elsewhere it quotes the message. Esc cancels; a second Esc moves focus back to the thread.
- **In the Pepper chat**, Enter sends a turn. What Pepper is doing (thinking, using a tool)
  shows on a dim line above the composer, and the reply lands in the thread. A second message
  waits until the current answer finishes. If the connection drops mid-answer the message is
  never sent again: it shows "connection lost, checking…" and re-reads today's chat for up to
  two minutes until the reply appears.
- **On a selected message** (Up/Down in the thread): `+` opens an emoji picker (picking one
  you already used takes it back), `e` edits your own message in the composer (Enter saves,
  Esc cancels), `d` deletes it after a yes/no, and `o` opens its first link, attachment or app
  card in your browser (http and https only).
- Scrolling up past the first message loads the page before it.
- Bodies that look like Markdown are rendered as such; link previews are one line, and app
  cards are boxed with their summary.
- The sidebar shows the first five topics of a room with a "Show more" row, an archived
  fold, an "Inactive" fold for rooms quiet for a week, and a "New topic" row. Email/text
  threads fold under one "Show other conversations (N)" entry below the regular rooms
  ("Hide other conversations (N)" while it is open).
- Each conversation keeps its own draft while you move around.
- **Mentions**: a topic (or a collapsed room) with unread activity that mentions you shows `@`
  in place of the dot, and the terminal title reads `@ Pepper`. The server says which topics
  have an unread mention, so the TUI reads no messages to find one. In the open topic a message
  that mentions you shows in the accent colour. Set `PEPPER_TUI_BELL=1` to also ring the
  terminal bell when the server first reports an unread mention in another topic; it is off by
  default. A server that does not send unread rows (older than read-state-sync phase 5b) shows
  no unread markers. When the server answers 404 to `GET /api/v1/groups/unread`, the TUI stops asking
  for ten minutes and then tries once more; the room list keeps polling as usual.
  Set `PEPPER_NO_UPDATE_CHECK=1` to disable the background release check on startup.
  Quitting does not wait for an in-flight release check; any remaining fallback lookups are skipped.

`pepper tui --root PATH` (repeatable; `--tools-root` is an alias) lets Pepper read files under
`PATH` during chat turns, exactly as `pepper chat --root` does: read-only, enforced on this
machine, and only for this session. A path that is not a directory exits 2.

| Key | Does |
| --- | --- |
| Up / Down, Enter | Move in the sidebar; open a conversation or expand a room. |
| Right / Left | Expand or collapse a room. |
| Tab / Shift+Tab | Move focus between the sidebar, the thread and the composer. |
| `/` | Focus the composer. |
| Enter | In the composer: send. |
| Alt+Enter or Ctrl+J | In the composer: new line. |
| Up / Down, `r` | In the thread: select a message; quote it (or retry a failed post). |
| `+`, `e`, `d`, `o` | In the thread, on a selected message: react, edit, delete, open link. |
| `i` | Room info (members, topics, apps) for the open room. |
| `a`, or `/todo` / `/notes` in a room's composer | The room's installed apps. Todos and Notes open in place of the thread (re-read every 30 seconds; notes can be written, see below); any other app opens in the browser. A room that lacks the app says so. |
| Up / Down, Enter, Esc | In a Todos or Notes pane: move; open a todo's details, fold Closed, or open a note; back from a note to the list, then out of the pane. |
| `space` or `x`, `d`, `u`, `n` | In a Todos pane: mark the selected todo done; dismiss it; reopen a closed one; add a todo (title, then an optional due date: `YYYY-MM-DD`, or `YYYY-MM-DD HH:MM` in your local zone on your own list, a bare day in a room). In a room's Todos, `n` then offers a member to ask (Esc cancels the add). On your own Todos a row in a room's section writes to that room, and `n` always adds to your own list. The row shows `…` until the server answers, a failure puts it back and says why, and the list is read again after each write. |
| `m`, `r`, `o` | In a pane: only the todos asked of you (Todos); read again; open a todo's source link or a note's first link. |
| `c`, `e`, `D`, Space | In a Notes pane, your own or a room's: `c` writes a new note (the first non-blank line is its title), `e` edits the selected or open note, `D` deletes it after a confirmation, and Space ticks or unticks a checklist line of the open note (a picker when it has several). `c` and `e` hand the terminal to `$VISUAL`/`$EDITOR` (`vi` if neither is set). An edit is saved against the version you read; if the note changed meanwhile, your text is saved to a `.mine.md` file as `pepper notes edit` does, you see the difference, and you choose to re-open the editor, overwrite, or quit. Where the terminal can't be handed over, a notice points at `pepper notes edit`. |
| Enter on **Todos** or **Notes**, or `/todo` / `/notes` in the Pepper chat's composer | Your own Todos or Notes in place of the Pepper chat's thread (re-read every 30 seconds). Your Todos list each of your rooms' open items under your own, in a section per room, and fold every closed item into one Closed list. |
| Composer under your own pane | The Pepper chat's composer stays. A message is an ordinary turn in your Pepper thread that tells Pepper which app (and, over an open note, which note) is on screen; the exchange shows in a strip at the foot of the pane (this one and the one before it), and the list is read again when the turn ends. Tab moves sidebar, pane, composer; Esc in the composer moves to the pane, and Esc on the list returns to the Pepper chat. |
| Ctrl+K | Fuzzy jump to your own Todos or Notes, Pepper, or any room or topic. |
| F10 | When an update is available: confirm to exit and upgrade. |
| Esc | Cancel the quote or edit, then leave the composer. |
| Ctrl+N / Ctrl+P | Jump to the next / previous unread conversation. |
| PgUp / PgDn | Scroll the thread. |
| Ctrl+B | Hide or show the sidebar. |
| Ctrl+Q, or `/quit` in the composer | Quit. |

It needs an interactive terminal on both stdin and stdout: otherwise it prints one line to
stderr and exits 2. A revoked token shows the login hint and exits 1 after a keypress. It follows the
server's live event stream for new messages and read marks, and polls as a fallback whenever the
stream is down (every 3 to 15 seconds depending on activity, faster right after you post) and
pauses while the terminal is unfocused, so it works over a flaky connection (it shows "offline,
retrying" and backs off).

## `pepper next`

What you are doing now, what is on today's calendar, and your open todos. `next` only fetches and
renders: it does no ranking, and the server decides the order. Three sections:

- **Now**: the live calendar event with the time left, and the next upcoming event.
- **Today's calendar**: the rest of today's events that have not ended; one already running
  beside the event in Now is marked `(in progress)`.
- **Todos**: your open todos in the order Pepper returns them: due date soonest first, undated
  last, then creation order. The top 10 show; `--all` lists every todo. Each line shows the
  server's own fields, and a todo with a next action leads with it (the title follows, dim; a
  pending dim `Or: …` sits on a line under it): the due date or time (tagged `(overdue)` once it is behind you; that label
  never changes a todo's position), the priority, and the source when it is not `user`.

The todos come from your open todo list (`GET /api/v1/todos?status=open`), or from a room's own
list with `--room R` (a room name or UUID, resolved to exactly one room). `--source PREFIX` keeps
todos whose `source` (`user`, or a producer name) starts with `PREFIX`, case-insensitively. Both
narrow todos only; Now and the calendar are never filtered.

Today's events come from the schedule plan (`GET /api/v1/calendars/schedule-plan`, `your_day`); when
the plan is unavailable it reads the calendar range instead, and when that fails too it says
`calendar unavailable` under Now and shows the todos alone. A plan or calendar response that can't
be parsed counts as unavailable too.

"Today" and every time shown are in your account's timezone (the plan's `timezone`, else
whoami's), never the machine's. When neither can be read, there is no account timezone: the
calendar is skipped with the note above, timed dues are shown in UTC and labelled `UTC`, and no
todo is tagged `(overdue)`, since "today" isn't known.

Every request is a GET; `next` never calls `schedule-now`. Your token has no scopes, so the server
doesn't enforce this, and a few of those GETs update server-side caches (the requests document, a
Google token refresh).

`--json` prints `{"generated_at", "timezone", "source": "todos", "note", "now", "next_event",
"calendar": [event], "todos": {"count", "items": [todo]}}`. `todos` also carries a `note` when its
numbers could not be saved (the top-level `note` is the calendar's):

- `timezone` is the account's IANA zone name (for example `America/Los_Angeles`), or null when it
  could not be read. `generated_at` carries that zone's current offset.

- `note` is a string when the calendar could not be read, else null. When it is set, `now`,
  `next_event` and `calendar` are empty because nothing was read, not because the day is free.
- `now` is the live event, or null: `{"id", "title", "start", "end", "start_label", "end_label",
  "detail", "minutes_left"}`.
- `next_event` is null, or the next upcoming event: the same fields as `now` with `in_minutes` in
  place of `minutes_left`.
- `calendar` is today's other events that have not ended, including any running at the same time
  as `now` (as `now` without `minutes_left`).
- `todos.count` is the total after `--room` and `--source`; `todos.items` is that list in the order
  Pepper returns it, cut to 10 unless `--all`, each `{"id", "title", "due", "due_is_date_only",
  "remind_at", "priority", "source", "next_action", "next_action_suggestion"}` (the last two are
  `{"text", "by", "updated_at"}` / `{"text", "updated_at"}`, or null). These are a subset of the server's todo fields with values
  passed through unchanged; one is renamed: `due` is the server's `due_date` (a UTC instant;
  midnight UTC on a named day when `due_is_date_only` is true) or null. `pepper todos list --json`
  has the full rows.
