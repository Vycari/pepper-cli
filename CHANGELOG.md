# Changelog

All notable changes to `pepper` (distribution `vycari-pepper`). Newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[SemVer](https://semver.org/) (while 0.x, a minor bump may change flags or output).

## Unreleased

### Added

- An agent's token can run `pepper blog stage` to save a post's address, summary and picture idea.
  Needs a server that allows it.
- An agent that an owner of the room allows to publish its blog can run `pepper blog publish`,
  `blog stage --at`, `blog unschedule`, `blog list`, and `blog withdraw` for its own posts. Without
  that permission they answer 403 and save nothing. Needs the `agent-blog-publish` rollout.
- `pepper blog stage` and `pepper blog publish` show what an agent saved for a post before it goes
  public.

## 0.13.0 — 2026-12-29

More of the blog comes to the terminal: pages (`pepper blog publish --page`, `pepper blog pages`),
choosing a post's picture (`pepper blog picture`) and saying what it should show (`--picture-idea`).
`pepper usage` shows your allowance in days, `pepper graph` can edit labels and birthdays, and
`pepper rooms create` works with just a name. The filesystem tools leave secret files out by default,
and login, takeout, feeds and streams are stricter about bad data. Every PR merged since 0.12.0 is
listed below.

Upgrade notes:

- The filesystem tools in `chat`, `tui` and `run` no longer show files that look like secrets (`.env`
  files, private keys, credential folders). Pass `--allow-secret-files` to include them (#568, closes
  #557).
- One `pepper notes create` or `notes edit` command can attach at most 20 pictures and 100 MiB in total;
  a larger set is refused before anything uploads (#560, fixes #554, #555).
- Commands that need a server rollout: `pepper usage` needs `allowance-view`, the blog pages commands
  `blog-pages`, `pepper blog picture` and `--picture-idea` `blog-hero-images`, and the new `pepper graph`
  writes `people-page`.

### Added

- `--picture-idea TEXT` on `pepper blog publish` and `pepper blog stage` says what a post's first drawing
  should show, in up to 300 characters; `''` clears it, and a page takes none (#576, fixes #574, server
  Vycari/pepper#8249).
- Blog pages: `pepper blog publish --page` (and `blog stage --page`) publishes a note as a page,
  an address with no date (`--slug about` is `/about`) in the blog's navigation and never in its
  feeds; `--post` turns a saved page back into a post, and a published note keeps its kind.
  `pepper blog pages --room ROOM` lists the pages in navigation order; `--order PAGE...`,
  `--show PAGE` and `--hide PAGE` arrange it (#520, server Vycari/pepper#8030).
- `pepper blog picture --room ROOM POST` shows a post's picture and numbers the post's images that
  can be it (SVG and outside images are left out and counted); `--use-image N`, `--use-first` and
  `--use-drawn` choose one, the image the post opens with, or Pepper's drawing again. `POST` is an
  id or a title (a unique prefix is enough). An older server says it does not support it (#515, server
  Vycari/pepper#8034).
- `pepper usage` shows your allowance in days: how many you have saved, when it refills, what is paused
  if you have used it up, and what used it over the last week (#546, refs Vycari/pepper#8111).
- `pepper graph label-create`, `label-update` and `label-delete` manage your people labels,
  `pepper graph person-labels` sets the labels a person wears, and `pepper graph birthday` sets or clears
  a birthday (#548, refs #479).
- Filesystem tools: `grep` returns context around each match and keeps the matched text visible on very
  long lines (#559, refs #549, #550, #551, #552).

### Changed

- `pepper rooms create --name NAME` makes a room with just you and Pepper; people to invite are optional.
  If no answer comes back, it says the room may exist and to check `pepper rooms list` first (#516, fixes
  #486).
- Filesystem tools: shared folders with the same name get unique labels, and control characters in file
  names are escaped (#559).

### Fixed

- `pepper feed show N --read` connects only to the public addresses it checked, and name lookup counts
  toward the 45 second deadline (#522, fixes #387, #416).
- Malformed feed entries no longer crash the feed, shift times by the computer's timezone, misreport
  status flags or produce unsafe links (#538, fixes #526, #527, #528, #532).
- Takeout downloads are checked as a readable ZIP before they replace an earlier backup (#540, fixes #534,
  #535).
- Device login rejects a malformed poll response instead of carrying on, and no token is saved (#536,
  fixes #533).
- The TUI closes a person's event stream as soon as it stops (#565, closes #558), and short-lived
  connections no longer reset the reconnect backoff (#566, closes #556).
- Claude channel: `messages_post` refuses a mention that is not a person id and an idempotency key that
  cannot be sent as a header, before posting (#523, fixes #423, #424), and a long replay no longer keeps a
  timestamp for every skipped message (#539, fixes #529).
- Checking a malformed `NO_PROXY` entry can no longer change the proxy another client picks up (#521,
  fixes #419).

### Maintenance

- Dependency bumps: mcp 2.4.1, pyyaml 6.0.5, ty 1.5.0, ruff 0.17.8, actions/create-github-app-token 3.5.0
  (#542, #543, #544, #573).
- Ten vendored `/api/v1` contract syncs from Vycari/pepper.
- Test timing fixes (#511, #570), DeepWiki badge (#524), review settings (#512, #514, #547).

## 0.12.0 — 2026-12-17

The People page comes to the terminal (`pepper graph person`, `activity`, `labels`, `meeting`,
`list --reach-out`), along with news stories (`pepper graph stories`), Card Atom posting into a room
topic (`pepper messages card`) and withdrawing an unread research steering note. Email and text threads
are labelled in `pepper rooms list` and the TUI, and the article reader, credentials loading and streams
are stricter about hostile input. Every PR merged since 0.11.0 is listed below.

Upgrade notes:

- The credentials file must be a regular file: a symlinked `credentials.toml` is no longer followed, and a
  directory or FIFO at that path is a plain error (#495, fixes #417, #428).
- `$XDG_CONFIG_HOME` is used only when it is an absolute path; a relative, empty or blank value falls back
  to `~/.config` (#445, closes #418).
- `pepper graph person`, `activity`, `labels`, `meeting` and `list --reach-out` need the server's
  `people-page` rollout; `pepper messages card` needs `room-card-atom-direct`.

### Added

- `pepper graph person ID` shows one person's page (addresses, tie and trend, meetings, projects, shared
  rooms, notes), and `pepper graph activity ID` lists your mail, meetings and room messages with them; a
  person marked sensitive shows only the header and meetings until `--reveal` (#462).
- `pepper graph list --reach-out` lists who you are overdue to get back in touch with, rows show labels and
  what is outstanding, `pepper graph person` leads with Where things stand, and `pepper graph labels` and
  `pepper graph meeting EVENT_ID` are new (#480).
- `pepper graph stories` and `pepper graph story`: the news stories you opened, then active ones in your
  feeds, and one story's items and names; both take `--room` (#461).
- `pepper messages card --room ROOM --topic TOPIC [FILE | -]` posts Card Atom (an Atom feed of cards, or
  one entry) straight into a room topic and prints one line per card; the same Atom `id` edits its card
  (#475, server Vycari/pepper#7745).
- `pepper research-projects steer PROJECT --withdraw NOTE_ID` takes back a steering note no run has read
  yet, for personal and room projects. The server's refusals print as its own sentence (#474, fixes #345).
- `pepper blog list` shows each post's picture address on a public blog (#498), and `pepper profile` shows
  the Book time buttons when the server offers them (#501).

### Changed

- `pepper rooms list` labels email and text threads, and `--json` carries `kind`, `dm_label` and
  `inactive` (#482, fixes #481). The TUI sidebar folds them into one "Other conversations (N)" entry
  below the regular rooms (#484, refs #483).
- The TUI hides the `i` (Room info) and `a` (Apps) shortcuts when no room is targeted, such as in the
  Pepper DM or a personal Todos or Notes pane (#503).
- Room features that have shipped to everyone show in the CLI help for every reader (#447).

### Fixed

- `pepper feed show N --read`: a redirect with no usable `Location` is an error, not the article (#439,
  fixes #429); an HTTPS to HTTP redirect is refused (#468, closes #412); a link or redirect carrying
  `user:password@` is refused before any request, so no credentials are sent (#476); and a page cut off at
  the 2 MB cap says so, with `truncated` in `--json` (#494, fixes #411, #430).
- An unexpected 3xx response from the server is an error, not success (#449, fixes #414).
- Streams bound each SSE line, frame and field count as bytes arrive, so an endless line can no longer
  grow without limit (#469).
- Note image references match nested and escaped parentheses in local picture paths (#450, fixes #425),
  and rewriting them no longer does quadratic work on large notes (#448, fixes #421).

### Maintenance

- Dependency bumps: ty 1.4.0, ruff 0.17.7, pytest-xdist, setup-uv 10.4.2 (#451, #452, #496, #497).
- Twenty-eight vendored `/api/v1` contract syncs from Vycari/pepper.
- Article reader inline-text tests (#444), DeepWiki badge (#465), Markdown-only local check scope (#467),
  VR-only review for small PRs (#487).

## 0.11.0 — 2026-12-03

Run a room's blog from the terminal (`pepper blog`), gather rooms in hubs (`pepper hubs`), put pictures
in notes, share artifacts with rooms, and read room topics as conversation cards in the TUI. Login,
streams and the `--root` file tools are stricter about bad input. Every PR merged since 0.10.0 is
listed below.

Upgrade notes:

- `pepper calendar --planning` is gone, with its followed-event, email-suggestion, meal-window and
  suggestion-card output; the server has retired `GET /api/v1/calendars/planning`. Scripts that pass
  `--planning` now get an unknown-option error. `pepper calendar` is otherwise unchanged (#400).
- A server URL over plain `http://` to anything but this machine is refused, at login and for a saved
  login (exit 2), unless `PEPPER_ALLOW_INSECURE_HTTP=1` is set. Loopback needs no opt-in (#346).
- `pepper hubs`, `pepper blog`, `pepper profile`, `pepper stickers` and `pepper graph` need their
  server rollouts. Help leaves `graph` and `stickers` out until theirs is on for the selected login
  (#395), and `profile` too (#401).
- `pepper members invite` sends an agent's handle once; a server that still answers with an
  `agent_pick` reply is an actionable error instead of a retry (#370, fixes #361, Vycari/pepper#6886).

### Added

- `pepper blog list | stage | publish | unschedule | unstage | withdraw --room ROOM` (#339, #337): run a
  room's blog with your own token. `stage` shows what publishing a note would do and saves a slug, summary
  or time (`--at` goes to the server as typed); `publish` shows the check, asks, and publishes exactly what
  it showed, using the saved stage unless a flag overrides it; `--published-at ISO` backdates an imported
  post (the server refuses a future time or a republish). `withdraw` asks first; `--yes` skips the prompts.
- `pepper hubs list | show | create | edit | delete | add | remove | pin | unpin | share | revoke | take |
  leave | notify`: a hub gathers rooms you are in and your own notes and files (#393). `list` and `show`
  include your own pin on a hub someone else shared (#409, fixes #398).
- `pepper artifacts share ARTIFACT --room R [--level read|comment|write]`, `shares` and `revoke` (#391), and
  `pepper artifacts list --room R` shows what others shared with the room (#408).
- `pepper notes create | edit --image FILE` uploads pictures with a note and points the draft's references at
  the uploads (#321, closes #317); both warn about pictures other readers won't see, with a `warnings` list in
  `--json` (#322, closes #318).
- `pepper notes image | image-set | image-suggest`: a picture's alt text, title, caption and description
  (#323, closes #319). `pepper artifacts create` prints the line that shows an uploaded picture in a note,
  and `--json` carries it as `markdown` (#320, closes #315, #316).
- `pepper graph suggestions` and `pepper graph decide ID same|different|not-sure` answer Pepper's "same
  thing?" questions; `graph entity` lists an entity's open ones (#378).
- `pepper profile`: your pages and `/@name` addresses, read-only (#401).
- `pepper stickers [--all]`: the stickers you have earned (#376).
- `pepper agents claude-channel` serves the remaining agent-token tools (unreact, members, rooms, attachment
  download), takes `--room` more than once, and `--kinds` can add edits, deletions and link-card updates
  (#342). One `--room` with the default kinds behaves as before.
- The TUI draws a room topic's replies as conversation cards, with `r` to reply into one (#368), and Enter
  opens one conversation on its own (#369).
- `pepper chat` shows the day's seasonal mark under its banner when the server sends one (#362).

### Changed

- The TUI opens a topic where you stopped reading, under a "new messages" divider, and marks messages read as
  you scroll past them (#343, fixes #132).
- The status line shows the server's friendly label for a tool call (#351) and a thought's title, never its
  raw Markdown; `--trace` drops the marks too (#435).
- `pepper rooms show`, the `notes` help, the agent guide and `pepper apps run` point at the commands that
  drive the Notes and Blog apps (#331, closes #330). The agent guide says an agent member can create a room
  note (#334).
- The README is a front page; the command reference moved to `docs/reference.md` (#396).

### Fixed

- A failed credentials write keeps the last good login, a malformed server URL is refused before a token is
  sent, and device login stops when its code expires (#346, fixes #295, #296, #297, #299). A
  `credentials.toml` that is not UTF-8 is a plain error, not a traceback (#338, closes #294).
- Streams: frames are size-bounded, an unreadable feed frame fails the connection so the watcher reconnects
  from its cursor (#348, fixes #304–#308), and a non-2xx feed response is an error (#327, fixes #303).
- A malformed 200 from the server is an `ApiError` across the typed parsers (#348, #352, fixes #310). The TUI
  skips malformed rows with a warning and a count (#371, fixes #353; #389, fixes #372).
- `--root` file tools bind each open to the object that passed the containment check, validate their
  arguments, and say when `fs_grep` could not search everything (#344, fixes #291, #292, #293, #298, #300).
- Takeout downloads to the same destination no longer share a staging file (#328, fixes #311).
- `pepper feed show N --read` renders a page whose JSON-LD is nested deeply (#394, fixes #388).
- TUI: a late or stale scroll no longer marks unseen messages read (#279, #357; refs #274), and a result or cue
  that lands during teardown no longer crashes it (#341, fixes #324; #356).

### Maintenance

- Dependency bumps: packaging 26.4, pyyaml 6.0.4, ruff 0.17.6, ty 0.0.112, setup-uv 10.4.0,
  create-github-app-token 3.4.0 (#373, #374, #402, #403).
- Thirty vendored `/api/v1` contract syncs from Vycari/pepper, and the groups and artifact-detail routes are
  checked against it (#360).
- Less timing-dependent tests (#355, #358, #386, #406). Docs and tooling: conversation cards design (#366),
  docs-sync auto-merge (#340), foreman opt-in (#314), coverage scripts (#384), merge-queue kick-out
  workflow (#434, #436).

## 0.10.0 — 2026-11-18

The entity graph arrives (`pepper graph`), along with `pepper run FILE` shebang scripts, calendar
publishing, note links, and a tighter first-run boundary for agent feeds. Every PR merged since 0.9.0
is listed below.

Upgrade notes:

- `pepper graph` needs the `entity-graph` rollout; until it reaches you, its commands answer 404.
  `graph entity --room` also needs `entity-graph-rooms` for that room.
- `pepper agents claude-channel` with `--room` now exits 2 when `--self` disagrees with the scope
  frame's agent id (#260).
- `rooms watch` and `agents claude-channel` announce the live edge only on a cursor the server marks
  `head: true`; an older server that ignores `start=head` keeps the first-run cutoff and summary
  (#280).

### Added

- `pepper graph me`, `pepper graph me mark ENTITY_ID (--address A... | --all)` and `pepper graph me unmark
  ADDRESS`: list, mark and unmark the addresses that are yours ("this is me"), so an old work address stops
  showing up as a person in your graph, over `GET | POST | DELETE /api/v1/graph/me` (Vycari/pepper#6542; refs
  Vycari/pepper#6370). A refused mark is a 409 whose reason code is shown as `Refused (<reason>)` with a
  one-line meaning, exit 1; `groups_unavailable` (503) says to retry. 404 until the `entity-graph` rollout
  reaches the caller.
- `pepper graph merge | merges | undo | duplicates | not-same` and `pepper graph households |
  household-create | household-add | household-remove | household-dissolve`: join two entities, read the
  merge log, undo a merge, list likely duplicates, mark a pair as different people, and keep a shared
  address in a household, over `/api/v1/graph/merge*`, `/duplicates`, `/not-same` and `/households*`
  (Vycari/pepper#6465, #6469; closes #269). A refused write is a 409 whose reason code is shown as
  `Refused (<reason>)`, with exit 1. 404 until the `entity-graph` rollout reaches the caller.
- `pepper graph entity ID` and `pepper graph catalog ID | --scheme S --value V`: an entity's page (edges by
  type, follows included, its catalog entry) and a catalog entry with the caller's linked entities, both
  with `--history` and `--json`, over `GET /api/v1/graph/entities/{id}` and `/catalog` (Vycari/pepper#6407;
  refs Vycari/pepper#6365). Needs that server change deployed.
- `pepper graph list | search | show | upcoming`: read-only views of the entity graph (people, ties,
  last contact, past meetings, and attendee briefs for an event or the next meetings), over
  `GET /api/v1/graph/*` (Vycari/pepper#6321). 404 until the `entity-graph` rollout reaches the
  caller. A slow or failed server read comes back as a `status` of `timeout` or `error`.
- `pepper agents claude-channel` serves a `topics_list` tool (#130): every room and topic the
  channel can see, each with `room_id`, `topic_id`, `room_name`, `topic_name`, `is_default`,
  `archived` and `note_id` (a note's comment topic), so a session with no event yet can find the
  ids instead of guessing them. Archived topics are left out, as `pepper topics list` does, except
  a room's default. It reads the topic rail on each call, so a topic made mid-session is listed,
  and stays inside the room named with `--room`.
- `pepper calendar publish [show] | on | off | rotate | set`: publish your calendars at a private
  address another calendar app subscribes to (`GET/POST/PATCH /api/v1/calendars/feed`). `on` and
  `rotate` print the address and the webcal address once and write them nowhere else; `off` and
  `rotate` confirm (`--yes` without a terminal), because stopping is final: the address stops
  working for good and publishing again makes a new one. `set` takes
  calendars and follows by label or id, `--detail busy|full`, and `--meals/--workouts/--todos` with
  their `--no-` forms, and `--titles-off C` / `--titles-on C` to hide or show the titles of a
  calendar someone shared with you in Full details (`show` marks those `titles shown/hidden`). Adding a first Google calendar needs the person's consent: a terminal shows
  the server's disclosure and asks, anything else must pass `--consent`. Declining any of these
  prompts (consent, `off`, `rotate`) exits 1.
- `pepper graph entity ID --room ROOM`: a room member reads the room's own entity page (its follows
  and inferred interest), in the same shape as the personal page, over
  `GET /api/v1/graph/rooms/{room}/entities/{id}` (#289, closes #265). 404 says to check membership
  and the `entity-graph-rooms` rollout.
- `pepper run FILE [ARGS...] [--root PATH] [--json]`: a prompt file that starts with
  `#!/usr/bin/env -S pepper run` is an executable script. `{{1}}`…`{{N}}` and `{{@}}` take the
  arguments, any argument the file does not reference is appended as context, the reply goes to
  stdout, and the turn lands in your DM (#243, fixes #242).
- `pepper notes links NOTE [--room ROOM] [--json]`: a note's outgoing wiki links with what each
  resolved to, then the notes linking back to it (#229, refs #152).
- `pepper rooms list --json` includes each room's `mascot_url` (#241).
- On a terminal, a "Couldn't reach" network error gets a dim second line, "Pepper might be napping,
  or your network is." Never in `--json`, never off a terminal, and `PEPPER_NO_WHIMSY=1` turns it
  off (#288).

### Changed

- `pepper agents claude-channel`: on a `start=head` connection the opening head is the first-run
  boundary for the life of the process, so a live event after it is pushed even when the local
  clock is ahead of the server. A saved cursor, `--start beginning` and a server that sends no
  marked head keep the local cutoff (#268, refs #255).
- The live edge is announced only on a cursor marked `head: true`; a plain cursor is a replay skip
  point. The TUI still catches up once on the first cursor of a connection that named no position
  (#280, fixes #271).
- A resync notice with more than 40 topics says how many of them it lists and points at `topics_list`,
  which now takes `archived` (#258, fixes #253).
- `pepper research-items take` help and README say an accepted item can be taken, not only a
  delivered one (#286, closes #137). No behavior change.
- The CLI help topic no longer says agents are turned on per account (#287).

### Fixed

- A scoped `pepper agents claude-channel` refuses a `--self` that disagrees with the scope frame's
  `agent_person_id`, exit 2, before any message is handled (#260, fixes #254).
- A quiet first run of `agents claude-channel` clears its first-run state when the catch-up
  completes, so a reconnect no longer drops a missed old event as replayed history (#232).
- The TUI keeps the view in place when an older page of messages is measured late, instead of
  jumping to the top on a busy machine (#273).

### Maintenance

- Dependency bumps: pytest-asyncio 1.5.0, ruff 0.17.5, ty 0.0.104 (#233, #234, #281, #282).
- Sixteen vendored `/api/v1` contract syncs from Vycari/pepper.
- Docs: the CLI owns its help topic and pushes it to Pepper's guide (#249); a ping is the replay
  boundary (#250); the first-run cutoff clock limitation is recorded (#261).

## 0.9.0 — 2026-11-08

Agents can ask who they are, event feeds start at the live edge on a first run, a 426 names the
right version to upgrade to, and `pepper fortune` arrives. Every PR merged since 0.8.0 is listed
below.

Upgrade notes:

- `pepper rooms watch` (scoped or not), `pepper rooms poll` and `pepper agents claude-channel` no
  longer replay the whole feed on a first run with no saved cursor: they start at the live edge.
  Pass `--start beginning` for the old behaviour. A saved cursor resumes as before.
- The terminal window title now starts with a pepper emoji, and `pepper tui` sets it too.
- `PEPPER_NO_WHIMSY=1` turns off the rare start-up pepper in the REPL and the TUI.

### Added

- Agent identity (#222, closes #209): `pepper login` and `pepper whoami` with an agent token print
  the agent's person id, name, sponsor, room count and token expiry, from
  `GET /api/v1/groups/self`. A server without that route gets the previous output.
- `--start head|beginning` on `rooms watch`, `rooms poll` and `agents claude-channel` (#222,
  closes #210).
- `pepper fortune` (#226): one short fortune in Pepper's voice, `--json` for `{"fortune"}`; works
  logged out and offline. About 1 start in 50, the REPL draws a small chili and a fortune on
  stderr (terminals only), and `pepper tui` opens on a full-screen pepper that any key or 4
  seconds closes.

### Changed

- The window title is "🌶️ Pepper" (or "🌶️ Pepper (host)" off the default server), and
  `pepper tui` sets it for as long as it runs (#225).

### Fixed

- A 426 Upgrade Required names the server's structured `minimum_version` as the target, rather
  than the version already installed, and an install whose requirement excludes that release is
  treated as pinned (#224, fixes #223).
- A pinned `uv tool install` is no longer offered an upgrade it cannot take on every check; after a
  426, F10 offers it once and says the pin will be removed (#218, refs #127).
- An unscoped `pepper agents claude-channel` restarted from a saved cursor of 0 resumes, pushing
  what was posted while it was down, instead of summarising it away as a first run (#227).
- The TUI no longer arms a poll timer once it has started closing, which could leave a pending
  task at exit (#217, refs #204).

### Maintenance

- A refreshed vendored `/api/v1` snapshot (#220).

## 0.8.0 — 2026-11-07

Agent harnesses get `pepper rooms poll` and `rooms watch --for`, chat turns show the drafts Pepper
stages, `pepper calendar` follows your saved calendar view, and adding an agent to a room is one
step with no profile (remove-agent-profiles, Vycari/groups#325). Every PR merged since 0.7.0 is
listed below.

Upgrade notes:

- Agent profiles are gone from the client: `pepper members list --json` no longer prints
  `agent_profile`, and `pepper members invite` adds an agent by its address in one request on a
  server that has dropped the profile picker. An older server that still answers with a picker is
  handled as in 0.7.0.
- A `--reply-to` post (`messages post`, `comments create`) without `--idempotency-key` now derives
  one from the reply target, topic, body and mentions, so posting the identical reply twice
  posts it once.
- `messages list` with an agent token and no `--topic` exits 2.
- An unusable proxy setting is a one-line error naming the variable (exit 2), not a traceback.

### Added

- `pepper rooms poll` (#216, fixes #206): one `GET /api/v1/groups/events` page instead of a
  stream, for harnesses that run one turn per wake. Prints the events as `rooms watch` does, then
  the cursor, and exits 0. It resumes from the saved cursor (the same forward-only, locked cursor
  file as `rooms watch`) and takes `--since`, `--wait` (0-25), `--kinds`, `--ignore-kinds` and
  `--json`.
- `pepper rooms watch --for DURATION` (#216) exits 0 after the duration with the cursor saved, and
  exits 1 if the window ends with no working stream.
- Chat drafts (#205): a chat turn shows the drafts Pepper stages; `pepper drafts send` sends one,
  and so does `s` in the terminal UI. A draft names its account when you have several.
- Calendar view preferences (#205): the four calendar view settings are in
  `pepper preferences`, and `pepper calendar` asks the server for your saved view. Agenda lines
  mark out of office, focus time, working location and times in your own zone.
- Loading phrases (#203): the TUI status line and `pepper chat` show the server's
  `status_phrase` frames while a turn runs, starting at `Thinking...`. A server that sends none
  works as before, and a phrase never replaces a refusal or failure notice.
- `ChatReply` and `ChatHistoryEntry` mirror the optional `client_message_id` and `replayed`
  fields (#200). The CLI does not send `client_message_id` yet.
- A hidden `pepper agents skill` alias for `pepper agents guide` (#216, fixes #207).

### Changed

- `pepper members invite` adds an agent by its address (#212, then #215): against a server with
  the profile picker it posts again with the server's default profile and fails clearly when there
  is none; against a server without it the first answer is the add.
- `pepper login` honours `--json` / `PEPPER_JSON` for its success and errors, and under JSON it
  never prompts or opens a browser (#216, fixes #208).
- The README installs from PyPI (`uv tool install vycari-pepper`) and keeps installing from `main`
  as a short note (#219).

### Fixed

- The TUI drops a topic poll that lands while its thread is being removed, which fixes an
  intermittent `NoMatches` on Windows (#192, fixes #177).
- The TUI keeps the row-refresh backoff when a stream edit arrives or the app regains focus, and
  clears it when you switch conversations, so a retry armed for one conversation cannot strand
  rows in another (#190, #201; thanks Niladri Das).
- Switching conversations discards a held topic rerun that belonged to the old conversation
  (#201).

### Removed

- `agent_profile` on roster rows and the `member.agent_profile_changed` room event kind
  (remove-agent-profiles phase 1c, #215). A roster row that still carries the key is read as
  before and the key ignored. The `--profile` credential-profile flag is unrelated and unchanged.

### Maintenance

- Vycari Review first-line review (#189), deps-drain enrollment (#213), a refreshed vendored
  `/api/v1` snapshot (#193), two TUI test deflakes (#194, #195), and dependency bumps (#197,
  #198, #199).

## 0.7.0 — 2026-10-30

The terminal UI gets Todos and Notes panes, for a room and for you, with writes; `pepper todos`
commands take the number from the last listing; and the TUI no longer decides what is unread, it
shows the server's `unread` rows (read-state-sync phase 5c, tracked by Vycari/groups#274). Every PR
merged since 0.6.0 is listed below.

Upgrade notes:

- A fresh profile now matches the web: unread markers are what the server counts, with your own
  messages and anything from before you joined left out. Before, the first poll marked every topic
  read as of its last activity.
- A server without `GET /api/v1/groups/unread` (older than read-state-sync phase 5b) shows no
  unread markers at all, where the local rule used to light them.
- `pepper todos list` and `pepper next` now save their numbered rows next to the credentials
  (`todos-view.json`); `logout` and `login` remove the file.
- The TUI checks for a newer `vycari-pepper` in the background (cached for 24 hours). Set
  `PEPPER_NO_UPDATE_CHECK=1` to turn it off.

### Added

- TUI Todos and Notes panes for a room (P1a, #163, design in `planning/tui-room-todos-notes.md`):
  press `a` in a room, or type `/todo` or `/notes` in its composer, and Todos or Notes opens in
  place of the thread, re-read every 30 seconds. Up/Down and Enter open a todo's details, fold the
  Closed list or open a note; Esc goes back. `m` keeps only the todos asked of you, `r` reads
  again, `o` opens a todo's source link or a note's first link. Any other app opens in the
  browser.
- TUI panes for your own Todos and Notes, and the Pepper reply strip (P1b, #167): Todos and Notes
  rows above Pepper in the sidebar (also `/todo` and `/notes` in the Pepper chat's composer, and
  Ctrl+K). Your Todos list each of your rooms' open items in a section per room under your own,
  and fold every closed item into one Closed list. The Pepper composer stays under the pane;
  what you send is an ordinary turn that tells Pepper which app, and which open note, is on
  screen, and the last two exchanges show in a strip at the foot of the pane.
- TUI todo actions (P2, #173): in a Todos pane `space` or `x` marks the selected todo done, `d`
  dismisses it, `u` reopens a closed one, and `n` adds one: a title, then an optional due date
  (`YYYY-MM-DD`, or `YYYY-MM-DD HH:MM` in your local zone on your own list; a bare day in a
  room). In a room's Todos, `n` then offers a member to ask. On your own Todos a row in a room's
  section writes to that room, and `n` always adds to your own list. The row shows `…` until the
  server answers, and a failure puts it back and says why.
- TUI note writes (P3, #180): in a Notes pane, your own or a room's, `c` writes a new note (the
  first non-blank line is its title), `e` edits the selected or open note in `$VISUAL`/`$EDITOR`
  (`vi` if neither is set), `D` deletes after a confirmation, and Space ticks or unticks a
  checklist line of the open note (a picker when there are several). An edit is saved against the
  version you read; if the note changed meanwhile, your text is saved to a `.mine.md` file as
  `pepper notes edit` does, you see the difference, and you choose to re-open the editor,
  overwrite, or quit.
- Numbered todos (#140): `pepper todos list` numbers its rows and remembers them per profile, so
  `pepper todos done|reopen|dismiss|edit 3` acts on the third todo you just saw instead of a
  pasted UUID. `pepper next` saves its numbers too. A bad number exits 2 before any request; a
  full UUID works as before.
- TUI update notification (#80, fixes #79): when PyPI (or, for a git install, GitHub) has a newer
  release, an `F10 Update` action appears in the footer. It asks for confirmation (the default
  answer is No), exits the TUI, and on a `uv tool` install other than on Windows runs
  `uv tool upgrade vycari-pepper`; with `pipx`, `pip` or on Windows it prints the command to run.

- Agent skill: an agent token can also run `notes list|search|show|edit --room <room>` on the
  text notes of a room it belongs to (pepper#5537); the guide now lists seventeen commands, keeps
  personal notes, other artifact kinds and note creation/deletion out of scope, and tells an agent
  to read the whole note with `notes show` before answering a comment.
- Room messages show note comments for agents: `messages list` and `agents claude-channel` events
  print an anchored comment's quoted passage (about 160 chars) above its body and a one-line
  header on a note's comments topic pointing at `comments list --note`; `--json` passes `anchor`,
  `resolved_at`, `resolved_by_name` and the topic's `subject_artifact_id` through. The agent skill
  says to reply under the thread root.
- `pepper comments list|create --note N`: comments on a room note, optionally on a quoted passage;
  `--reply-to`, `--mention`, `--idempotency-key`, `--json`. Prototype against the new
  `/api/v1/artifacts/{id}/comments` routes.
- `pepper comments resolve|reopen --note N THREAD_ID`; `comments list` hides resolved threads
  (`--all` shows them, marked "resolved by X"; `--json` always has every thread plus
  `resolved_count`). `resolve` joins the verb set (IA §3.1).

### Changed

- Unread dots and `@` mention markers come from the server's `unread` rows (`unread_count`,
  `has_unread_mention`). The mention marker no longer reads a topic's newest page of messages to look
  for you. The local read marks are a cache of the server's answer: `read_state.advanced` and the
  poll fallback still update them, and a mark that passes a topic's newest activity clears its row
  until the server's next answer (#145).

- The rail reads every room's unread state with one `GET /api/v1/groups/unread` instead of one
  `GET /api/v1/groups/{gid}/read` per room, and keeps the server's deduped `unread_total` (a
  message listed under a superseded room and its successor counts once). The request is made only
  when a room moved. The vendored API snapshot is refreshed with it (#147).

- The rail drops cached unread rows for topics the server's latest `GET /api/v1/groups/unread`
  answer no longer lists, instead of keeping them until a local read passes them. The rail shows
  dots only; `unread_total` is not displayed (#155).
- A server that answers 404 to `GET /api/v1/groups/unread` is left alone for ten minutes instead of
  being asked on every poll, and the room list's ETag is kept so unchanged polls are 304 again
  (#154).

### Fixed

- The TUI ignores a queued scroll message once the thread is gone, which fixes an intermittent
  `NoMatches: 'ThreadView'` at teardown (#146, fixes #139).
- Error lines no longer hard-wrap at the terminal width, so a long credentials path cannot split
  `Run 'pepper login' first.` and break a copied command (#150, fixes #108).
- Quitting the TUI no longer waits for a slow background release lookup; it stops the remaining
  lookups and drops a late result (#162, fixes #160).
- A Pepper DM turn whose stream dropped now takes the first assistant reply created after its own
  user row and in the same trajectory, instead of any new assistant row, which could be a reply to
  another device or a proactive message. It does not guess when it cannot find that row (#170,
  fixes #168).
- `agents claude-channel serve` waits up to 5 seconds for the worker's exit code after pushing
  `ended`, so a session that closes stdin on `ended` no longer sees 0 where the worker meant 2
  (refused cursor file) or 1 (auth failure) (#172, fixes #159).
- Opening Todos or Notes for a room whose topics are all archived now moves the conversation to
  that room, so the header, the sidebar marker and Esc agree. Esc lands in the room's empty
  thread, and a send there is refused with a notice and keeps the draft (#178, fixes #165).

### Removed

- `ApiClient.get_group_read_state`, `GroupReadState` and the read-mark fetch pool; the poller no
  longer calls `GET /api/v1/groups/{gid}/read` (#147).
- `ReadMarks.seed_first_sight`, the local "activity later than the mark" unread rule, the
  open-topic exception that went with it, and the per-topic mention fetch (`Mentions`) (#145).

### Internal

- The suite runs in parallel with `pytest-xdist` (`pytest -n auto`, in CI and in
  `.claude/maintainerd.json`), cutting a full local run from about 7 minutes to about 1 (#181).
  A parametrized claude-channel test now has fixed ids, since xdist needs every worker to collect
  identical ones; the TUI's worker-to-UI hop no longer raises a cancelled-future error when the
  app closes mid-call.
- The release workflow also creates a GitHub Release with the dist files and generated notes when
  a tag is published (#80).

## 0.6.0 — 2026-10-26

The CLI now declares how it renders replies, and the terminal UI follows the person event stream so
read state and new messages arrive without waiting for a poll. Every PR merged since 0.5.0 is listed
below.

Upgrade notes:

- Piped or redirected `pepper chat` turns now send a `capabilities` object asking for plain text.
  Once the server's `client_capabilities_enabled` flag is on, piped output is converted to plain text
  by the server; before that, nothing changes. Old servers ignore the field.
- Existing logins have no stored declaration until the next `pepper login`; piped turns still
  declare per turn, and a terminal gets Markdown, the server default.
- The TUI marks a topic read only once its newest row has been on screen, and never while the thread
  is scrolled up or the terminal is blurred.

### Added

- Client capabilities (client-capabilities phase 4): sign-in stores `md:pepper/1` with
  `PUT /api/v1/client/capabilities`, and a piped `chat_send` or `chat_send_stream` declares
  `text:plain/1` for that turn. A 404 or 403 from the PUT is silent and never fails a login (#129,
  fixes #128).
- The terminal UI follows `GET /api/v1/groups/events/stream`: a read on another device clears its
  marker at once, and a new message fetches the rail and open topic immediately. Polling stays as the
  fallback and runs at its normal rate whenever the stream is down (#133, fixes #131; read-state sync
  phase 4, Vycari/groups#274).

### Changed

- The TUI marks a topic read only once its newest row has been on screen, and nothing is marked while
  the thread is scrolled up (#133). Opening at the read cursor and progressive marking are tracked in
  #132.

### Fixed

- The TUI ignores background results once shutdown has begun, which fixes the Windows CI flake where
  teardown failed with `NoMatches('#header')` (#136, fixes #76).

### Internal

- A TUI test waits on a recorded notice instead of a toast that expires after 2 seconds (#125, fixes
  #124).

## 0.5.0 — 2026-10-24

`pepper agents claude-channel`: a room agent can now run inside a Claude Code session and have the
room's messages pushed to it, instead of polling with `rooms watch` under Monitor. Room messages
composed in Pepper are labelled, and a room research schedule shows its topic.
Every PR merged since 0.4.0 is listed below.

Upgrade notes:

- For now `claude-channel` needs an interactive Claude Code session started with
  `--dangerously-load-development-channels server:<name>`, where `<name>` is the server's name in
  `.mcp.json`. Claude Code ignores that flag under `claude -p`. Later (P3 in the design), a Team or
  Enterprise admin can allowlist a plugin that carries it, and the dev flag is no longer needed.
  Whether an allowlisted plugin loads under `-p` is untested.
- It negotiates MCP `2025-11-25`, and never `2026-07-28`.
- `mcp>=2.3,<3` is now a core dependency of `vycari-pepper`. Only `claude-channel` imports it, so no
  other command pays for the import, but it adds the SDK's dependencies to the install.
- A reply's default idempotency key is now `claude-channel:<reply_to>:<digest>`, where the digest
  covers the room, topic, parent, text, mentions and `on_behalf_of`. A retry of the same reply is
  deduplicated by the server. A different reply to the same parent posts. An identical reply to the
  same parent is deduplicated, so pass your own `Idempotency-Key` to repeat yourself on purpose.
- `(via Pepper)` on composed messages needs the server to send the field (pepper#5261); until then
  nothing changes on screen. Showing a room schedule's topic and skipping an unchanged edit need
  pepper#5287 on the server. An older server leaves those out, and `edit` falls back to the 0.4.0
  check.

### Added

**Claude Code channel** (`planning/claude-code-channel.md`, tracking #112; designed in #113):

- `pepper agents claude-channel [--room R] [--topic T] [--cursor-file PATH] [--kinds K,…]
  [--ignore-kinds K,…] [--self PERSON_ID]`: an MCP server over stdio that Claude Code starts from an
  `.mcp.json` entry. It follows the event stream of the agent whose `pep_agt_` token you are signed
  in with, and pushes each new message from someone else, with its body, into the session as a
  `claude/channel` event. The flags are `rooms watch`'s, with the same meaning, and there is no
  `--json` or `--since`: stdout carries the protocol and nothing else (#115).
- Tools `messages_post`, `messages_list` and `messages_react`, limited to the room you named with
  `--room`. A post that contains a credential is refused without echoing it (#115).
- The cursor file moves only after an event has been pushed, so a restart resumes where the session
  left off. `backlog`, `resync` and `ended` notices tell the agent what it missed (#115).
- The bundled agent guide (`pepper agents guide`) and README describe the command (#115).

**Rooms:**

- Room messages composed in Pepper show `(via Pepper)` in `messages list` and the TUI, including on
  quoted parents. Bridged output is unchanged (#116).
- `research-projects show --room` names the topic a schedule posts to, or says `room default`
  (#111).

### Changed

- `research-projects edit --cron … --topic T` in a room says "unchanged" and sends nothing when the
  cron, zone and topic already match (#111).

### Fixed

- Fixes to `claude-channel` from the review of #115 (#119):
  - Two different replies to one parent message both post. Before, the second was deduplicated into
    the first (#117).
  - A message whose body keeps failing with a 5xx is pushed as `body="unavailable"` after five
    attempts, and the stream goes on, instead of stalling (#118).
- Fixes to `claude-channel` from its first live run (#121, issue #120):
  - The `backlog` and `resync` notices carry the `room_id` that `messages_list` needs.
  - A first run no longer sends a spurious `resync` for old events in the server's retained window,
    and a `resync` that is sent names what caused it. The wording is safe for a first run.
  - Every message tag carries the agent's own `self_id`, from `--self` or from the scoped stream.

### Docs

- The design for `claude-channel`, `planning/claude-code-channel.md` (#113).

### Internal

- The vendored `/api/v1` contract snapshot was refreshed for the schedule topic (#111).

## 0.4.0 — 2026-10-23

Research projects come to the terminal: `research-projects` and `research-items`, for personal
projects and for rooms, covering reading, writing, running, schedules and steering. Todos gain next actions.
Every PR merged since 0.3.0 is listed below.

Upgrade notes:

- The new commands need a server with the research routes (pepper#5080, #5091, #5113) and the
  research flags on. Pending steering in `show` needs pepper#5175, and built-in room skills need
  pepper#5205. An older server leaves those fields out, and nothing shows.
- Project names must be lowercase words joined by single hyphens, at most 64 characters. The server
  enforces this (pepper#5203). `research-projects create --help` states the rule, and a refused name
  comes back with a suggested name.
- Research commands print the server's error sentence without the `Server returned N:` prefix
  (#99). Other commands are unchanged.

### Added

**Research projects** (`planning/research-projects.md`, tracking #85; designed in #86):

- `pepper research-projects list`, `show` (`--report` for the full report) and `runs`, and
  `pepper research-items list --project P` and `show` (#88).
- `research-projects create`, `edit` (brief and filters), `run` (`--wait` follows the run to the
  end), `steer`, `pause` and `resume`, and `research-items take` and `reconsider` (#90).
- Schedules: `edit --cron C [--timezone TZ]` turns a schedule on or changes it, after one y/N
  question that shows the cron and the zone. `edit --clear schedule` turns it off and keeps the run
  history (#93).
- `--room` on every `research-projects` and `research-items` command, plus `edit --topic` to choose
  where a room schedule posts. In a room, `create`, `run`, `steer` and changing the schedule ask y/N
  first; `--yes` answers it when there is no terminal (#96).
- `show` lists each pending steering note with its author and time. `runs` puts a queued or
  running manual run at the top of the first page (#101, #105).
- `skills list --room` and `skills share --room` handle built-in skills that a room owner has
  granted to the room (#105).

**Todos:**

- Todo next actions. `todos list` shows a "Next:" line for each todo, dimmed when Pepper wrote it,
  and shows Pepper's newer suggestion on a dim "Or:" line. `pepper next` starts each todo with its
  next action. `todos create` and `todos edit` can set or clear the next action, or accept or dismiss
  Pepper's suggestion (#94).

### Fixed

- Fixes from the research smoke test on 2026-10-22 (#99):
  - `show --report` no longer prints the report's metadata marker.
  - `pause` and `resume` on a project that is already in that state say so.
  - A numbered ref from a different project's list says which project that list was, and prints
    the command that lists this one.
  - In a room, `show`'s hints keep `--room`.
  - `run --wait` reports a single duration.
  - Turning on a room schedule names the topic it posts to.
  - `research-items list` without `--project` explains how to name the project.
- Fixes from the research retest on 2026-10-23 (#107):
  - `edit --cron` with an unchanged cron and zone says they are unchanged, also when `--topic` is
    given.
  - The "Grant it with:" hint is on its own line.
  - Built-in room skills are labelled "granted by <name>" and not "shared by".
  - Research and skills command hints are not wrapped mid-command.
- `pepper tui` in macOS Terminal.app: clicks land on the cell under the pointer, so the message bar
  can be clicked again (#82).

### Docs

- The bundled agent guide (`pepper agents guide`) lists `attachments download` as a command an
  agent token can run (#97).

### Internal

- The vendored `/api/v1` contract snapshot was refreshed (#81, #93, #105). The CLI core coverage plan
  is in `planning/` (#61). Dependency bumps: #83, #84.

## 0.3.0 — 2026-10-17

A full-screen terminal UI, which bare `pepper` now opens on a terminal; `pepper next` rebuilt from
the todo list; todo assignees; and new commands for the feed, what you follow, the morning brief,
artifacts and preferences. Every PR merged since 0.2.0 is listed below.

Upgrade notes:

- Scripts that parse `pepper next --json` or pass `--first` must change (see Breaking).
- Bare `pepper` on an interactive terminal opens the TUI instead of the REPL. Scripts and agents
  are unaffected: piped or redirected I/O still gets the REPL, and `PEPPER_NO_TUI=1` or
  `pepper chat` keeps the old behaviour on a terminal.
- New core dependency `textual>=8.2`, which raises the `rich` floor to `>=14.2`.

### Breaking

`pepper next` is rebuilt from the todo list (Vycari/pepper-cli#50, #62). Since pepper#4820 the
schedule plan's `plans` come back empty, so `next` showed an empty Do next, only email deadlines
under Due soon, a Later of 0, and ignored `--first`. Scripts that parse `pepper next --json` must be
updated.

The CLI makes no decisions here: it fetches and renders. It does no ranking, scoring or filtering by
urgency, so every client shows the same order. Ordering belongs to the server.

- `--first urgent|important|fast` is removed; argparse rejects it with exit 2. There are no plans to
  choose between any more.
- The sections changed: Now, Do next, Due soon and Later are now Now, Today's calendar, and Todos.
  Todos are listed in the order Pepper returns them: due date soonest first, undated last, then
  creation order. The top 10 show, and `--all` lists every todo (it used to list every Later item).
  Each line carries the server's own fields as labels: due date or time (tagged `overdue` once it
  is behind you, which never moves the todo), priority, and source when it is not `user`.
  Email-deadline cards from Planning are no longer shown, and todo deadlines and reminders are not
  turned into calendar rows.
- `--room` and `--source` narrow the todos only. `--room` now reads that room's own todo list
  (same server order), and `--source` is a case-insensitive prefix match on the todo's `source`
  field (`user` or a producer name), not a source label or room name.
- The `--json` shape is replaced. It was `{generated_at, source, now: [item], plan, do_next,
  due_soon, later}`. It is now `{generated_at, timezone, source: "todos", note, now,
  next_event, calendar: [event], todos: {count, items: [todo]}}`, where `timezone` is the account's
  IANA zone name (null when unreadable) and every time is shown in it. `now` is one event object or
  null (it was a list), `plan`, `do_next`, `due_soon` and `later` are gone, and `source` is always
  `"todos"` (it was `"schedule-plan"` or `"fallback"`). Each todo item is `{id, title, due,
  due_is_date_only, remind_at, priority, source}`, a subset of the server's todo fields with values
  unchanged (`due` is the server's `due_date`), in the server's order; the README has the details.

### Added

**Terminal UI** (`planning/terminal-ui.md`, tracking #54; built in #60, #64, #67, #69):

- `pepper tui`, a full-screen terminal client built on Textual. A sidebar holds the Pepper chat
  and your rooms and topics; the main pane shows the open conversation. Unread dots come from the
  server's read marks, opening a conversation marks it read, and new messages arrive by polling.
- Posting: room messages go out with an idempotency key, so a retry never double-posts. `@` mentions
  complete from the room roster, `r` on a selected message quote-replies (or retries a failed
  send), and each conversation keeps its own unsent draft.
- Pepper chat: turns stream into the pane the way the REPL streams them. `--root PATH` shares a
  folder with Pepper's turns, as `pepper chat --root` does. The REPL's streaming code moved into a
  shared module that both use; REPL output is unchanged.
- Messages: `+` reacts, `e` edits and `d` deletes your own messages (delete asks first), `o` opens
  a message's link, and moving up past the first message (or reaching the top) loads the page
  before it. Messages render Markdown, link previews and app cards.
- Navigation: Ctrl+N and Ctrl+P jump to the next and previous unread conversation, Ctrl+K opens a
  fuzzy jump to any room or topic, Ctrl+B hides the sidebar, Left and Right fold and unfold a room,
  `/` focuses the composer, `i` shows room info, and Ctrl+Q quits. A "new topic" row in each room
  creates a topic and opens it.
- A topic or collapsed room with unread activity that mentions you shows `@` instead of the dot,
  and the terminal title reads `@ Pepper`. `PEPPER_TUI_BELL=1` also rings the terminal bell when a
  mention is first found (off by default). This reads `person_id` from `/api/v1/whoami`
  (pepper#4868); against an older server the TUI learns it from your own messages instead.

**Todo assignees** (streams-to-pepper-room P2b, Vycari/vycari#143; #75):

- `pepper todos create --room R --assignee PERSON` asks a room member. The name resolves through the
  room roster, the same matcher as `--mention`.
- `pepper todos list --mine` (what was asked of you) and `--asked` (what you asked, needs `--room`).
  Rows show who asked, who was asked and the ask's state.
- `pepper todos edit <id>` changes title, details, due, priority or assignee; `--clear` removes a
  field. A todo has no version token, so there is no `--if-match`; the server's 409 is shown with a
  pointer to `todos list`.
- `pepper todos dismiss --reason TEXT`: an optional reason, sent as given.

**Core coverage** (Vycari/pepper-cli#61; #71, #73). Each command fetches what the server returns and
renders it; none ranks, filters, orders or decides on this side.

- `pepper feed list [--limit N] [--group G] [--json]` and `pepper feed show N [--transcript]
  [--read [--full]] [--open] [--json]`: what is new in everything you follow, in the order the
  server's ranked `data.feed` gives (pepper#4852). `feed` is a noun like `following`, `todos` and
  `artifacts`. Rows carry a coloured type tag; `feed show N` shows one item in full (its summary,
  what the server folded under it, and the game block for a sports entry). `--transcript` uses the
  entry's `episode_id`; `--read` fetches the article's page from its own site and never sends the
  Pepper token. A server that does not rank yet gets one line saying so.
- `pepper feed show N --open` opens the item's link in your default browser and prints it. An item
  with no usable `http(s)` link exits 2; with no usable browser (any SSH session unless `BROWSER`
  is set, or Linux with no `DISPLAY`) it prints the link and a note, and exits 0. It works with
  `--json`.
- Item titles in `feed list` and `feed show` are terminal hyperlinks (OSC 8) to the item's link when
  stdout is a terminal; the plain link line stays for copy-paste, and pipes and `--json` carry no
  escape sequences.
- `pepper following list | show | search | create | delete`: manage what you follow. `create` takes
  only a number from the last `following search` (saved per profile): search first, even for a web
  address, then `following create 1`. It never picks a match for typed text.
- `pepper brief [--date YYYY-MM-DD] [--now] [--json]`: your morning brief, readably. The Brief
  document already lists editions newest first, so the first is the latest and `--date` is a lookup
  by the edition's `date`; `--now` runs `brief.run_now`.
- `pepper artifacts list | show | download | create | delete`: notes, links and files. `list`
  numbers its rows (`show 2`, `download 2`, `delete 2`) and sends `--kind`, `--label`, `--search`
  and `--limit` to the server as query parameters.
- `pepper preferences show | edit`: the Calendar > Preferences values (timezone, addresses, work
  days and hours, meals, workouts, weather switches). `edit` sends only the fields given; the
  server checks the values.

**Other:**

- `PEPPER_CONFLICT_DIR`: when `pepper notes edit` hits a 412 conflict, the `.mine.md` copy of your
  text is written to this directory (created if missing) instead of the current directory. Unset
  or blank behaves as before (#59, Vycari/pepper-cli#56).

### Changed

- Bare `pepper` opens the TUI when stdin and stdout are both a terminal. It still opens the REPL
  when either is piped or redirected, when `TERM=dumb`, or when `PEPPER_NO_TUI=1`; `pepper chat`
  is the explicit way to the REPL. `pepper <message>`, every other command, and the exit codes
  and stdout of non-interactive runs are unchanged (#69).
- `textual>=8.2` is now a core dependency, and the `rich` floor rises to `>=14.2` because Textual
  needs it. Textual is imported only when the TUI starts, so other commands do not pay its
  ~180 ms import (#60).
- `pepper rooms create` now requires `--name`. Without one (or with a blank one) it fails locally,
  exit 2, with a message saying so, and sends nothing. The service answers an unnamed create with
  422 once groups phase 3 lands; this reports it first (#52, groups simplification
  vycari/groups#249 phase 5).
- `pepper rooms show` labels a room whose wire `kind` is `sealed` as `email/text thread`
  (it was `room`). The CLI still parses `sealed`; only the wording changed. The apps list these
  under "Other conversations" (#52).
- Help and README no longer describe an email or text thread as a "sealed room"; no flag or JSON
  field changed (#52).
- `pepper skills share --room` explains a 409 with Pepper's own wording: "Sharing a skill into this
  room isn't allowed. A skill can only be shared into a named channel." Email and text threads are
  refused by design, so the message no longer says "yet" (#58, Vycari/pepper-cli#55).
- `pepper messages list --help` now says that omitting `--topic` picks the most recently active
  unarchived topic (or the most recent topic when all are archived), not "the room's default
  topic". Behaviour is unchanged (#66).
- The vendored `/api/v1` contract is refreshed to pepper f48317b, which adds `person_id` to
  `whoami` (#69, #75).

### Fixed

- `pepper feed show N --read` follows redirects itself: a redirect response's body is never read (it
  used to be read in full, outside the 2 MB cap and the 45 s deadline), at most 5 hops are
  followed, each hop is checked for a public address, and the cap and deadline cover the whole
  fetch (#72).
- `pepper feed show N --transcript` says "the server returned no transcript for this episode" when
  the server's answer is empty, instead of labelling it "no transcript yet" (#72).
- `pepper following list` and `pepper feed list` order groups by the server's `counts.by_group` key
  order instead of a built-in list; a group absent from it comes last, and an older server with no
  `by_group` gives the order the items first appear in. `--group` checks against those names (#72).
- Windows: when `pepper notes edit` cannot write its conflict copy in the working directory, the
  fallback now goes to `%LOCALAPPDATA%\pepper` (a per-user folder) instead of `%TEMP%`, which can
  point at a shared folder. Windows ignores the file's `0o600` mode, so the folder's inherited ACL
  is what keeps the copy private; no ACL is set explicitly (#48).

### Internal

- CI runs the full test suite on `windows-latest` as well as Linux (#44), and the zone-rendering
  tests pin the zone through a seam in `render.py` instead of `time.tzset`, so they run on Windows
  too (#47). The FIFO test stays POSIX-only on purpose.
- The TUI has snapshot tests via the new dev dependency `pytest-textual-snapshot` (#67).

## 0.2.0 — 2026-10-15

One grammar for the whole CLI: `pepper <noun> <verb> [--room ROOM [--topic TOPIC]]`. Commands are
named for the product's own nouns (`rooms`, `topics`, `messages`, `members`, `apps`, ...) instead of
the old `groups` bag, every leaf takes `--json` (or set `PEPPER_JSON=1`), and every list emits one
envelope, `{"items": [...], "next_before": ...}`. The conformance test in
`tests/test_cli_conformance.py` holds the grammar in place, and both `JSON_PENDING` and
`ROOM_PENDING` are empty: every leaf has `--json`, and every room-scoped verb takes `--room`.
Design: `planning/cli-information-architecture.md`.

### Breaking

This is a hard break with no aliases (the CLI is pre-1.0 and its main users are agents whose skills
move in lockstep). Old verbs and flags under a surviving noun fail with argparse's usual
`invalid choice` / `unrecognized arguments` (exit 2), and the message lists the new verbs. The old
nouns `groups`, `trajectory` and `agent-skill` stay registered as hidden stubs: they run nothing,
print one line pointing at the new name, and exit 2, so a stale agent never sends
`pepper groups read ...` to Pepper as a chat message.

Saved agent allow rules that match on prefixes such as `Bash(pepper groups post <id>:*)` or
`groups watch:*` match nothing after the upgrade. Rewrite them, or pin `vycari-pepper<0.2` until
they are.

`--room` on `next` changed meaning: it used to be a name prefix filter, and now resolves strictly
to exactly one room (a UUID or a unique case-insensitive name prefix), like `--room` everywhere
else. The old prefix filter is `--source PREFIX`: `next --room PREFIX` becomes
`next --source PREFIX`.

Old to new, every command that changed:

| 0.1.0 | 0.2.0 |
|---|---|
| `groups list [--archived]` | `rooms list [--archived]` |
| `groups show GROUP` | `rooms show ROOM` |
| `groups new --name PEOPLE` | `rooms create [--name N] PEOPLE...` |
| `groups rename GROUP NAME` | `rooms edit ROOM --name NAME` |
| `groups archive/unarchive GROUP` | `rooms archive/unarchive ROOM` |
| `groups leave GROUP --yes` | `rooms leave ROOM --yes` |
| `groups mute/unmute GROUP` | `rooms mute/unmute ROOM` |
| `groups watch --room --topic` | `rooms watch [--room R]... [--topic T]` |
| `groups activity [GROUP] --since` | `rooms activity [--room R] [--since]` |
| `groups topics GROUP` | `topics list --room R [--archived]` |
| `groups new-topic GROUP NAME` | `topics create --room R NAME` |
| `groups rename-topic GROUP TOPIC NAME` | `topics edit --room R TOPIC --name NAME` |
| `groups archive-topic/unarchive-topic GROUP TOPIC` | `topics archive/unarchive --room R TOPIC` |
| `groups search QUERY` | `topics search [--room R] QUERY` |
| `groups read GROUP [TOPIC]` | `messages list --room R [--topic T] [--limit --before --since --mark]` |
| `groups post GROUP TOPIC [MSG\|-]` | `messages post --room R --topic T [MSG\|-]` |
| `groups edit GROUP MESSAGE TEXT` | `messages edit --room R MESSAGE [TEXT\|-]` |
| `groups delete-message GROUP MESSAGE` | `messages delete --room R MESSAGE --yes` |
| `groups react/unreact GROUP MESSAGE EMOJI` | `messages react/unreact --room R MESSAGE EMOJI` |
| `groups download GROUP ATTACHMENT` | `attachments download --room R ATTACHMENT [--out]` |
| `groups roster GROUP` | `members list --room R` |
| `groups invite GROUP HANDLE` | `members invite --room R HANDLE` |
| `groups remove GROUP PERSON` | `members remove --room R PERSON --yes` |
| `groups role GROUP PERSON ROLE` | `members edit --room R PERSON --role owner\|member --yes` |
| `groups apps GROUP` | `apps list --room R` |
| `groups install-app GROUP KEY` | `apps install --room R KEY` |
| `groups uninstall-app GROUP APP` | `apps uninstall --room R APP --yes` |
| `groups sharing GROUP` | `sharing show --room R` |
| `groups sharing GROUP --set CAL=LEVEL` | `sharing edit --room R --set CAL=LEVEL...` |
| `trajectory show ID` | `trajectories show ID` |
| `trajectory list --limit --offset` | `trajectories list --limit --before` (`--offset` removed) |
| `todos add TITLE` | `todos create TITLE` |
| `scheduled-tasks add NAME` | `scheduled-tasks create NAME` |
| `scheduled-tasks add/destinations --topic NAME` | `--deliver-topic NAME` (`--topic` removed on this noun) |
| `scheduled-tasks destinations TASK` | `scheduled-tasks edit TASK --to/--default/--silent` |
| `skills new NAME` | `skills create NAME [--file]` |
| `notes new NAME` | `notes create NAME` |
| `notes rm NOTE` | `notes delete NOTE --yes` |
| `notes edit --rename` | `notes edit --name` |
| `agent-skill [--write DIR]` | `agents guide [--write DIR]` |
| `next --room PREFIX` | `next [--room R] [--source PREFIX]` (see above) |

Unchanged: `todos list/done/dismiss/reopen`, `scheduled-tasks list/show/runs/thread/edit/pause/resume`,
`skills list/show/edit/delete/share/revoke`, `notes list/search/show/edit`, `calendar`, `chat`,
`login`, `logout`, `whoami`, `takeout`.

List output also changed shape. Every `list`, `search` and `activity` leaf, plus
`scheduled-tasks runs/thread`, now emits `{"items": [...], "next_before": str|null}`, replacing the
0.1.0 shapes (the `groups` key of `groups list`, the `messages` key of `groups read`, and the bare
arrays of `todos list` and `groups topics/roster/apps/activity/search`). `next_before` is always
present, `null` on the last page and on unpaged lists. List-level metadata the server returns sits
beside them as extra top-level keys (`rooms list`: `enabled`, `degraded`, `total`,
`archived_total`; `notes list/search`: `truncated`). `next` and `calendar` are views, not lists,
and keep their 0.1.0 object shapes.

### Added

- `--room ROOM` on room-scoped verbs across `notes`, `skills`, `scheduled-tasks` (including
  `scheduled-tasks delete`), `trajectories`, `apps` and `calendar --planning`. It takes a UUID or
  a unique case-insensitive name prefix, and resolves strictly.
- `--json` on every leaf, and `PEPPER_JSON=1` as the environment switch.
- Pagination: `--before CURSOR` and `--limit` on `trajectories list` and `scheduled-tasks runs`,
  with `next_before` in the envelope and a next-page hint in text output.
- `apps show SLUG [--room R]` (an app's data document) and `apps run SLUG [ACTION] [--room R]
  [--param k=v]...` (with no ACTION, lists the declared actions).
- `trajectories list/show`, replacing `trajectory`, with `--room` to scope to a room's
  trajectories.
- `scheduled-tasks renew TASK [--room R]`, which prints the server's reason when it refuses.
- `scheduled-tasks delete TASK [--room R] --yes`.
- `agents guide [--write DIR]`, the bundled agent skill under its new name.
- `skills create` / `skills edit --file PATH`, and `scheduled-tasks edit --to/--default/--silent`
  in place of `destinations`.

## 0.1.0

Initial release.
