# The command-line app

If you live in a terminal, there's a `pepper` command-line app. It talks to the
same Pepper as text, email, and web chat — same conversation, same memory — so
you can start something in one place and pick it up here. It's handy for quick
questions without leaving your shell, and for piping Pepper's answers into other
commands.

You sign in through your browser with the same Google account you use on the
web app — `pepper login` opens a page where you confirm a short code, and the
CLI is signed in as you and only you. Your Google password never touches the
terminal.

## Setting it up

1. **Install `uv`** (the tool that runs the CLI), if you don't have it:
   - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - macOS with Homebrew: `brew install uv`
   - Windows: see the [uv install guide](https://docs.astral.sh/uv/getting-started/installation/)
2. **Install the app:**
   ```bash
   uv tool install vycari-pepper
   ```
   That puts a `pepper` command on your PATH. To update it later, run
   `uv tool upgrade vycari-pepper`. The app's source and release notes are at
   [Vycari/pepper-cli](https://github.com/Vycari/pepper-cli).
3. **Log in:** run `pepper login`. It shows a short code (like `BCDF-GHJK`) and
   opens your browser — sign in with Google if asked, check the code matches,
   and click **Approve**. The CLI finishes on its own. Only approve a code you
   just requested yourself.

On a machine with no browser (a server over SSH), run `pepper login
--no-browser` and open the printed link from any device, or create a token
under [**Settings → API tokens**](/settings) on the web app and run
`pepper login --token <token>`.

Each sign-in shows up under **Settings → API tokens** named after
the machine (like `CLI: allen@laptop`) — revoke it there to sign that machine
out remotely. Tokens expire 90 days after their last use, so a machine you
use regularly stays signed in on its own; one that goes quiet for that long
will need a fresh `pepper login`.

Check it worked with `pepper whoami`. `pepper logout` deletes the stored
credentials from this machine when you're done with it.

## Using it

- **Ask something quickly:** `pepper what's on my calendar today` — no quotes
  needed, even for multi-word messages.
- **Have a conversation:** just type `pepper`. In a terminal that opens the
  full-screen view (below). `pepper chat` opens the simpler line-by-line
  session instead, where Pepper streams its thinking and replies as it goes:
  type `/help` inside for the available commands, and `/` then Tab to see your
  saved skills. Ctrl-D leaves.
- **Let Pepper read files on this machine:** add `--root PATH` to `pepper chat`
  (or `pepper tui`, or `pepper run`) and Pepper can read the files under that
  folder for this session only. It can only read them, never change them, and
  nothing outside the folders you name is reachable. Files that look like
  secrets, such as `.env` files or private keys, are left out unless you also
  pass `--allow-secret-files`. Repeat `--root` for more
  than one folder. A search that has to stop early, in a very large folder or a
  very large file, says so rather than reporting that nothing was found.
- **Save a prompt as a script:** `pepper run FILE` sends the file's text as one
  message. Start the file with `#!/usr/bin/env -S pepper run`, make it
  executable, and it runs like any other command. Anything you pass after the
  file name reaches the prompt: `{{1}}`, `{{2}}` and so on are replaced by
  those arguments, `{{@}}` by all of them, and any argument the prompt doesn't
  mention is added at the end so Pepper still sees it.
- **Send a draft:** when Pepper drafts an email or a change to an event in the
  terminal, it prints the draft with a `pepper drafts send <id>` line under it.
  Nothing is sent until you run that.
- **Pipe it into other tools:** when you send output to another command (like
  `pepper "list my events" | grep ...`), Pepper switches to plain text so it
  pastes and parses cleanly. A one-shot command waits for the final reply even
  when a research turn takes several minutes. If the connection times out or
  closes before the reply, check the web chat before sending the same request
  again; Pepper may already have saved the turn.

That's the everyday surface. There are a couple of extra commands for reviewing
your past turns (`pepper trajectories list` and `pepper trajectories show`) if you
ever want to look back at a specific conversation in detail.

- **Manage your skills from the terminal:** `pepper skills list` shows your saved
  skills alongside Pepper's built-ins, `pepper skills show <name>` prints one, and
  `pepper skills create <name>` / `pepper skills edit <name>` open it in your editor
  to write or change (or take the text from `--file PATH`, `--file -` for stdin;
  `pepper skills delete <name>` removes one of your own — the built-ins can't be
  deleted). It's the same set of skills you'd manage on the web
  Settings page, just from your shell. See [Skills](#skills) for what skills are.
- **Skills in a room:** where rooms can have skills shared with them from the
  terminal, `pepper skills share <name> --room <room>` shares one of your own
  skills with a room, and `pepper skills revoke <name> --room <room>`
  takes it back out (the skill itself stays yours, untouched). `pepper skills
  list --room <room>` shows what a room has, who shared each one, and whether
  the room can run it; `pepper skills show <name> --room <room>` prints one.
  Anyone in the room can look and share; taking one out is for whoever owns the
  skill or owns the room. The room gets your skill as it is now and as you edit
  it later — there's no separate room copy to keep up to date.
- **Your to-do list:** `pepper todos list` shows what's open, `pepper todos create`
  puts something on it, and `pepper todos done` / `pepper todos dismiss` close
  one (`pepper todos reopen` puts it back). Add `--room <room>` to any of them
  to work on a room's list instead. Same list as everywhere else — see [Todos](#todos).
- **Your calendar, read-only:** `pepper calendar` shows today's agenda with
  weather, daylight and commute; `pepper calendar week` shows the next seven
  days, and `pepper calendar schedule` adds timed to-do deadlines alongside
  your events. Add `--start`/`--days` to pick any window up to 31 days. It only reads — changing
  an event still happens in chat. Same calendar as everywhere else — see
  [Calendar](#calendar).
<!-- rollout: calendar-publish -->
- **Publishing your calendar:** `pepper calendar publish` (or `publish show`)
  says whether your calendar is published to another calendar, busy-only or
  full details, what is published, and which calendars are shared with you and
  whether their titles show (never the private address: only a fingerprint is
  stored). `pepper calendar publish on` starts publishing and prints the
  private address once; the first time, it includes your Google calendars and
  shows a notice that anyone with the address can see them, which needs your
  confirmation. `pepper calendar publish rotate` gets a new address,
  which stops the old one for good and every calendar subscribed to it until it
  is given the new one, and prints the new address once.
  `pepper calendar publish off` stops publishing and destroys the address for
  good; publishing again makes a new one. `off` and `rotate` ask first (`--yes`
  skips). `pepper calendar publish set` changes what is published (the Google
  calendars, which follows are left out, meals, workouts and to-dos, and which
  shared calendars keep their titles hidden) and `--detail busy|full`. Adding
  the first Google calendar shows a notice that anyone with the address can see
  it, and needs your confirmation. The address is a credential, so keep it out
  of shared screens and logs, and get a new address if it ends up somewhere
  shared. See [Calendar](#calendar).
<!-- /rollout -->
<!-- rollout: entity-graph -->
- **The people Pepper has seen:** `pepper graph list` shows your strongest
  ties, strongest first. `pepper graph search <name or address>` looks one
  person up. Each person shows their addresses, when you last mailed or met,
  how close the tie is (for example "#2 of 40, top 5") and your recent
  meetings. `pepper graph upcoming` lists your next meetings with who is on
  each, and `pepper graph show <event id>` does the same for one event. People
  you have never mailed or met are marked "new to you". It only reads, and the
  data comes from the headers of your own mail and calendar attendees, never
  message text. If a read is slow it shows what it had and says so.
- **One entity, or one catalog entry:** `pepper graph entity <id>` shows one of
  your entities with what it is linked to, grouped by kind of link (a follow
  shows what you follow), and the shared catalog entry it points at. `pepper
  graph catalog <id>` shows a catalog entry and which of your entities link to
  it; `pepper graph catalog --scheme espn --value <id>` finds one by an outside
  id. Both take `--history` to include links that have ended. If one says it is
  not found, the id is unknown or not in your own graph.
<!-- /rollout -->
<!-- rollout: entity-graph-rooms -->
- **A room's own page for one entity:** `pepper graph entity --room <room> <id>`
  shows the same page from the room's side: what the room follows and what it
  seems interested in, never your own follows. You must be a member, and the
  room must be on this rollout. `--history` works here too. If it says it is not
  found, you may not be in that room, the room may not have this yet, or the id
  is not in the room's graph.
<!-- /rollout -->
<!-- rollout: people-page -->
- **One person's page:** `pepper graph person <id>` shows what the People page
  shows for one person: their addresses and organisation, how close you are and
  whether that has changed in the past year, meetings in the next 30 days,
  shared projects and rooms, notes that mention them, and any "same person?"
  question Pepper has about them. `pepper graph activity <id>` lists your mail,
  meetings and room messages with them, newest first, ten at a time; it prints
  a `--before` value to see the next ten. A person you marked sensitive shows
  only their name and upcoming meetings until you add `--reveal`. The page
  starts with where things stand: how often you are usually in touch and how
  long it has been, and what is open between you. Then it lists the to-dos
  either of you owes, their labels and birthday, files you both work on, and
  your note about them.
- **Who to get back in touch with:** `pepper graph list --reach-out` lists the
  people it has been much longer than usual since you were in touch with, and
  who have nothing on the calendar soon. `pepper graph list` also shows each
  person's labels and what is outstanding with them. `pepper graph labels`
  lists your labels with their ids, and `pepper graph list --label <id>` shows
  only the people with that label. `pepper graph label-create <name> [--colour
  <colour>]` makes a label, `graph label-update <id> [--name <name>] [--colour
  <colour>]` renames or recolours one (a blank colour clears it), and `graph
  label-delete <id> --yes` deletes one for good. `pepper graph person-labels
  <id> [--label <label id>]` sets the labels a person wears (pass each id, or
  none to clear them), and `pepper graph birthday <id> --month <n> --day <n>
  [--year <yyyy>]` sets their birthday, with `--clear` to remove it.
- **Before a meeting:** `pepper graph meeting <event id>` shows who is coming,
  what is open with each of them, when you all last met, and your notes
  that name them. `pepper graph upcoming` lists the event ids.
<!-- /rollout -->
<!-- rollout: entity-graph -->
- **News stories:** Pepper groups the articles and episodes your feeds publish
  about one event into a story. `pepper graph stories` lists the stories you
  opened, the ones you care about most first, then active stories in your feeds
  you have not opened yet. `--mine` shows only the ones you opened, and
  `--limit` sets how many. `pepper graph story <id>` shows one story: every
  item in it from your feeds, the people and organisations it is about, and
  which of them are already in your graph. When two stories turn out to be one, the old id
  still works and shows the story it became.
<!-- /rollout -->
<!-- rollout: entity-graph-rooms -->
- **A room's stories:** add `--room <room>` to either command to see the
  stories from the room's feeds instead of yours.
<!-- /rollout -->
<!-- rollout: entity-graph -->
- **Joining the same person twice:** `pepper graph duplicates` lists people who
  look like one person. `pepper graph merge <from id> <into id>` joins two of
  your entities, and says which one kept its place and gives the merge an id.
  `pepper graph merges <id>` shows the merges behind an entity, newest first,
  and `pepper graph undo <merge id>` takes one back, most recent first. Undoing
  also marks the pair as different people so nothing joins them again on its
  own; `pepper graph not-same <id> <id>` does the same without a merge. If
  Pepper refuses a change it says why (for example the two are different kinds
  of thing) and changes nothing.
<!-- /rollout -->
<!-- rollout: entity-graph-extraction -->
- **When Pepper isn't sure two things are the same:** when Pepper reads a name
  that looks like one you already have (a project called "Kitchen redo" next to
  "Kitchen remodel", say), it keeps both and asks you once. `pepper graph
  suggestions` lists those questions, and `pepper graph entity <id>` shows the
  ones about that entity. Answer with `pepper graph decide <question id> same`
  to join them (you can undo it with `pepper graph undo`), `different` to keep
  them apart for good, or `not-sure` to be asked again in a month.
<!-- /rollout -->
<!-- rollout: entity-graph -->
- **Households:** a household keeps a shared address, such as a home mailbox,
  off any one person, so mail to it lands on the household. `pepper graph
  households` lists yours. `pepper graph household-create <name> <address>`
  makes one with you as a member (add others with `--member <id>`),
  `household-add` and `household-remove` change who is in it, and
  `household-dissolve` gives the address back to a person.
- **Telling Pepper an address is yours:** an old work address or a second inbox
  can show up as a person in your graph. `pepper graph me mark <id> --all` says
  every address that person has is yours (or name some with `--address <email>`),
  and they leave the graph; mail to or from them no longer makes a person.
  `pepper graph me` lists what you marked and `pepper graph me unmark <email>`
  takes one back. If Pepper refuses (for example the address belongs to a
  household or is not on that person) it says why and changes nothing.
<!-- /rollout -->
- **What's next:** `pepper next` shows what's on now (with the time left) and
  what's after it, the rest of today's calendar, and your top ten open to-dos
  in the order Pepper ranks them (`--all` for every one). `--room <room>` (its
  id, or a unique name prefix) shows a room's to-dos instead, and
  `--source <prefix>` keeps only the to-dos from one source. Read-only, same
  as `calendar` above, and every time is in your account's timezone.
- **Your morning brief:** `pepper brief` shows your latest brief, the same one
  Pepper sends you each morning; `--date YYYY-MM-DD` shows an earlier one
  (about a month is kept). `pepper brief --now` asks Pepper to put together a
  fresh brief now: it arrives wherever your brief is usually delivered, about a
  minute later. See [Reminders & scheduling](#reminders-and-scheduling).
- **What you follow:** `pepper following list` shows the teams, shows,
  podcasts, sites and events you follow, by group, with the latest news on
  each; `pepper following show <item>` shows one in more detail.
  `pepper following search <words>` finds something new to follow (a team
  name, a show, a podcast, or a website's address) and numbers the matches;
  `pepper following create <number>` follows one of them. `pepper following
  delete <item>` stops following it. See [Following](#following).
- **What's new in what you follow:** `pepper feed list` lists the new
  stories, episodes, scores and posts from everything you follow, best first
  as Pepper ranks them, and numbered. `pepper feed show <number>` opens one: its summary and link, plus
  `--transcript` for a podcast's transcript, `--read` to fetch the article
  itself and print it in the terminal, or `--open` to open it in your browser.
  See [Feeds](#feeds).
- **Everything Pepper keeps for you:** `pepper artifacts list` lists your
  saved files, links and notes, newest first and numbered (`--kind`, `--label`
  and `--search` narrow it; `--room <room>` lists a room's). `pepper artifacts
  show <number>` prints one, `pepper artifacts download <number>` saves a
  file's contents, `pepper artifacts create --file PATH` uploads a picture,
  PDF, text file, audio clip or video, and `pepper artifacts delete <number>`
  removes one. See [Notes](#artifacts).
<!-- rollout: artifact-grants -->
- **Sharing a note or file with a room:** `pepper artifacts share <number>
  --room <room>` lets a room you're in read one of your notes or files. It
  stays yours, and there is still only one of it. `pepper artifacts shares
  <number>` shows which rooms have it, and `pepper artifacts revoke <number>
  --room <room>` stops sharing. Nothing is deleted. What others have shared
  with a room shows in `pepper artifacts list --room <room>`, under **Shared
  with this room**, with who shared it and whether the room can read, comment
  on or edit it. `pepper artifacts show <number>` opens one of those too.
<!-- /rollout -->
<!-- rollout: artifact-grant-levels -->
- **Letting a room comment on or edit a shared note:** add `--level comment`
  or `--level write` to `pepper artifacts share`. With `write` the room can
  change the note's text; the title, labels and deleting it stay with you.
  Leave `--level` off to keep what the room already has.
<!-- /rollout -->
- **Your calendar preferences:** `pepper preferences show` prints your home
  and work addresses, timezone, working days and hours, meal and workout times,
  and how your calendar is drawn. `pepper preferences edit` changes only the
  settings you name, for example `--timezone America/Denver` or
  `--work-days mon-fri --work-start 09:00 --work-end 17:30`. It's the same as
  **Calendar → Preferences** on the web. See [Calendar](#calendar).
- **Research projects:** `pepper research-projects list` shows your standing
  research projects (`--room <room>` for a room's), and `show <project>` gives
  one in full; `--report` prints its report. `create` starts a new one from a
  brief you write in your editor, `run` starts a run now (`--wait` waits for
  it to finish), `steer` leaves guidance for the next run (`steer <project>
  --withdraw <note id>` takes a note back before any run has read it; `show
  --json` lists the waiting notes with their ids, and in a room only the person
  who wrote a note can withdraw it), `edit` changes the
  brief or puts it on a schedule, and `pause` / `resume` stop and restart it.
  `pepper research-items list --project <project>` shows what a project has
  found, numbered: `research-items show <number>` prints one, `take` keeps a
  finding (**Keep** in the app), and `reconsider` brings back one you ruled
  out (**Bring back**). See [Research projects](#research).
- **A fortune:** `pepper fortune` prints a short fortune from Pepper. It works
  offline and needs no sign-in. Now and then a small pepper also appears when
  you start a session; set `PEPPER_NO_WHIMSY=1` if you'd rather it didn't.
<!-- rollout: seasonal-marks -->
- **Seasonal marks:** on New Year's Day, the solstices, the equinoxes and Leap
  Day, the chat session's opening lines include a small mark for the day, by
  your own timezone and hemisphere. Turn it off by clearing **Seasonal
  touches** in your profile settings on the web, or with `PEPPER_NO_WHIMSY=1`.
<!-- /rollout -->
- **Your scheduled prompts:** `pepper scheduled-tasks list` shows the ones
  currently running; add `--all` to include paused ones and one-offs that have
  already fired. `show` prints one in full, and `runs` / `thread` show what it has
  done and what it said. You can change them too: `create` makes one, `edit`
  changes its wording, its schedule or where its results go (`--to`, `--silent`,
  `--default`; `--deliver-topic <name>` picks the topic for a room's task),
  `pause` and `resume` stop and restart it without losing its history, and
  `renew` keeps one going. A
  paused task hasn't gone anywhere — it just won't be in the default list, so
  reach for `--all` when you're looking for one you stopped. It's the same set of
  tasks as the **Scheduled tasks** page on the web — see
  [Reminders & scheduling](#reminders-and-scheduling). Where rooms can have
  scheduled tasks of their own, add `--room <room>` to `list`, `create`, `edit`, `pause`
  or `resume` to work on that room's tasks instead: anyone in the
  room can list them, and only one of the room's owners can add or change one.
- **Your rooms:** every room command is `pepper <noun> <verb>`, and the room
  is always the `--room <room>` flag (its id, or a unique name prefix).
  `pepper rooms list` shows the rooms you're in (an email or text thread is
  labelled as one) and `pepper rooms show <room>`
  gives one room's info; `rooms create`, `edit`, `archive`, `unarchive`, `leave`,
  `mute`, `unmute` and `activity` do what they say. `pepper rooms create --name
  <name>` on its own makes a room with just you and Pepper; add emails, phone
  numbers or contact names after it to invite people now, or invite them later
  with `members invite`. If the connection drops before the server answers,
  check `pepper rooms list` before trying again, since the room may already
  exist. `pepper topics list --room
  <room>` lists its topics (also `create`, `edit`, `archive`, `unarchive` and
  `search`), and `pepper messages list --room <room> --topic <topic>` prints a
  topic's messages oldest to newest (`--limit`, `--before`, `--since`; `--mark`
  marks them read). `pepper messages post --room <room> --topic <topic>
  <message>` sends one as yourself — attach a file with `--attach`, thread it as
  a reply with `--reply-to`, or mention someone with `--mention` so it pings
  them.
  <!-- rollout: room-card-atom-direct -->
  `pepper messages card --room <room> --topic <topic> cards.xml` posts cards
  you have written as Card Atom (an Atom file with a list of cards, or just one
  entry) straight into a topic, without going through Pepper. Use `-` or pipe
  the file in to read it from standard input. It prints one line per card:
  what happened (`posted`, `edited`, `unchanged`, `deleted` or `skipped`), then
  the card's id, then the reason in brackets when there is one. A skipped card doesn't make the command fail. Only rooms
  where this has been turned on take cards; elsewhere you'll be told the room
  can't take them. If the room is briefly unavailable partway through, send the
  same file again: cards that already went in show as `unchanged`.
  <!-- /rollout -->
  `messages edit`, `delete`, `react` and `unreact` work on your messages;
  `pepper attachments download --room <room> <attachment> --out PATH` saves a
  file. `pepper members list --room <room>` lists who's in, and `members
  invite`, `remove` and `edit --role owner|member` change that. `pepper sharing
  show|edit --room <room>` chooses which of your calendars a room sees
  (`--set CALENDAR=LEVEL`), and `pepper apps list|install|uninstall --room
  <room>` manage its apps. Anything that can't be undone asks first (`--yes`
  skips the question). Run `pepper <noun> --help` for the list. Same rooms as
  **Messages** in the web app — see [Ways to reach Pepper](#channels).
- **Your notes:** `pepper notes list` shows your own, and `pepper notes list
  --room <room>` shows a room's shared ones instead. `pepper notes search
  "<query>"` looks for text in a note's name or body. `pepper notes show
  <note>` prints one's contents; add `--json` to any of these for the raw
  data instead of the formatted view. `pepper notes create "<name>"` and
  `pepper notes edit <note>` write the body from `$EDITOR`, or from
  `--file PATH`/`--file -` for stdin; `edit` warns and offers to re-open,
  overwrite, or quit if someone else changed the note first. `pepper notes
  delete <note>` deletes one (asks first, unless `--yes`). Same notes as the
  **Notes** app on the web — see [Notes](#artifacts).
<!-- rollout: blog -->
- **Publishing a note to a room's blog:** if you own the room and its blog is
  set up, `pepper blog stage --room <room> <note>` shows what publishing would
  do (the address, anything to look over first) and what is saved for the post so
  far, without changing anything. `--slug my-post` saves the address (the date is
  put in front of it), `--summary "…"` saves a summary of up to 280 characters,
  and `--at "2026-11-21 09:00"` schedules the post: it shows the same look-over,
  asks, and then publishes by itself at that time (a time without a zone is read
  in the blog's timezone; `--yes` skips the question). `pepper blog unschedule`
  stops a scheduled post and keeps what you saved, and `pepper blog unstage`
  throws it away. `pepper blog publish --room <room> <note>` publishes now, using
  what you saved unless you give `--slug` or `--summary` again; it shows the
  look-over, asks, and publishes. If the note changed after the check, nothing is
  published; run it again. `pepper blog list --room <room>` lists the room's
  posts (title, address, date, and whether one is withdrawn or its note was
  edited since) and the notes not yet published. `pepper blog withdraw --room
  <room> <post>` takes a post down (`<post>` is its id or exact title, asks
  first; `--yes` skips the question). To import an old post under its
  original date, add `--published-at 2019-04-02T09:30:00-07:00` to `publish`:
  it backdates the post and is refused for a time in the future or for a post
  that is already published. These need your own login, with one exception: an
  agent in the room can use `pepper blog stage` to save the address and summary
  of a post that isn't scheduled, so they're ready when you publish.
<!-- /rollout -->
<!-- rollout: blog-pages -->
- **Pages on a blog:** a page is a note published with no date in its
  address, like an About page. Add `--page` to `pepper blog publish` (with
  `--slug about` for the address `/about`), or to `pepper blog stage` to save
  the choice for later or for a scheduled publish; `--post` turns a saved
  page back into a dated post. Pages sit in the blog's navigation and never
  go into its feeds or the room's cards. Once published, a page stays a page.
  `pepper blog pages --room <room>` lists the pages in navigation order, then
  the ones taken out of it. `--order "Gemini Scribe" About` puts those pages
  first, in that order; `--hide <page>` takes one out of the navigation and
  `--show <page>` puts it back at the end. `<page>` is a page's id, address
  or exact title. To restyle the navigation, ask Pepper in the room.
<!-- /rollout -->
- **Pictures in a note:** upload the picture with `pepper artifacts create
  --file chart.png` and it prints a line like `![](/artifacts/<id>/raw)`. Put
  that line in the note, on a line of its own, and write a short description
  of the picture between the square brackets for anyone who can't see it.
  PNG, JPEG, GIF, WebP, AVIF, BMP and SVG pictures all work; an iPhone's HEIC
  photo doesn't show in a browser, so convert it first. For a room's note,
  upload the picture to the same room (`--room <room>`): a picture saved in
  your own files shows as a broken image for everyone else in the room. When a
  room's note is published as a blog post, its pictures are copied into the
  post, so readers outside the room see them too. After
  `notes create` or `notes edit` saves, it warns about any picture readers
  won't see: one saved outside the room, an Obsidian embed like
  `![[chart.png]]`, or a picture that points at a file on your computer. The
  note is saved either way, so fix the line and edit it again.
- **Publishing a draft with pictures:** `pepper notes create "<name>" --room
  <room> --file draft.md --image chart.svg --image photo.jpg` uploads each
  picture to the room and points the draft's references to it at the upload,
  whether they're written `![description](chart.svg)` or as an Obsidian embed
  like `![[chart.svg]]` or `![[chart.svg|description]]`. A picture the draft
  never mentions is added at the end. `notes edit` takes `--image` the same
  way; for a room's note, give it `--room <room>` too. One command can attach
  at most 20 pictures and 100 MiB of pictures in total; a set over either
  limit is refused before anything uploads. Each run uploads the pictures again, so the older copies stay in the
  room's files until you delete them.
<!-- rollout: blog -->
- **Blog posts:** a room's Blog app publishes the room's notes, so a post
  starts as a room note: `pepper notes create "<title>" --room <room> --file
  post.md`, where the note's name is the post's title and the file is the
  post's text, with no title heading at the top. Don't post an article as a
  chat message: the Blog app only sees notes. If you own the room,
  `pepper blog list --room <room>` shows the blog's posts and the notes not
  yet published, and `pepper blog publish --room <room> <note>` publishes
  one. It first shows what it found, like links that will turn into plain
  words or text Pepper wrote that you haven't read, and asks before it goes
  out. `pepper blog stage --room <room> <note>` shows the same without
  publishing, saves the post's address and summary (`--slug`, `--summary`),
  and with `--at` schedules it to publish the note as it stands then.
  `pepper blog unschedule` cancels the time, `pepper blog unstage` drops the
  saved details, and `pepper blog withdraw --room <room> <post>` takes a post
  down. Publishing the note again puts it back.
- **Moving an old blog over:** create a note for each post, then publish it
  with `--published-at` set to the day it first went out, like
  `--published-at 2014-03-02T09:00:00-08:00`. The post keeps that date and
  its address uses that day, and no card goes into the room's comments, so an
  archive doesn't flood them. The date only works the first time a note is
  published.
<!-- /rollout -->
<!-- rollout: blog-hero-images -->
- **An old post's own picture:** if the old post has its own picture at the
  top, keep it as the first thing in the note before you publish: a post that
  opens with its own picture uses it when its link is shared, and Pepper
  doesn't draw one.
<!-- /rollout -->
<!-- rollout: blog-hero-images -->
- **A post's picture:** on a public blog, each post has a picture that shows
  when its link is shared, either one Pepper drew or one of the post's own
  images. `pepper blog picture --room <room> "<title>"` shows which, and lists
  the post's images that can be its picture, numbered (a drawing in SVG or an
  image from another site can't be, so those are left out and counted). Add
  `--use-image 2` to use the second one, `--use-first` to use the image the
  post opens with (it says so if the post doesn't open with one), or
  `--use-drawn` to go back to Pepper's drawing. The title can be just its first
  few words, as long as only one post starts that way. Asking Pepper for a new
  drawing is in the Blog app. These need your own login, not an agent's.
<!-- /rollout -->
<!-- rollout: blog-hero-images -->
- **Saying what a post's picture should show:** add `--picture-idea "two
  friends planning a trip"` to `pepper blog publish` or `pepper blog stage` to
  tell Pepper what to draw for the post, in up to 300 characters. Pepper uses
  it for the post's first drawing instead of working from the summary;
  `--picture-idea ""` clears it. A page has no picture, so it takes none. An
  agent in the room can save one with `pepper blog stage` too.
<!-- /rollout -->
<!-- rollout: blog-hero-images -->
- **Post pictures:** on a public blog, `pepper blog list` also shows the
  address of each post's picture, the one a link to the post shows when it's
  shared. `--json` has it as `hero_url`.
<!-- /rollout -->
- **A picture's alt text and captions:** `pepper notes image <picture>`
  prints the details Pepper keeps with a picture in a note: its alt text, title,
  caption and long description. `<picture>` is the picture's id, or its
  `![](/artifacts/<id>/raw)` line. `pepper notes image-set <picture> --alt
  "..." --caption "..."` sets the ones you give (`--title` and `--description`
  too), and an empty value clears one. `pepper notes image-suggest <picture>`
  asks Pepper to suggest the details nobody has set, or every one with `--all`;
  they arrive in a minute, so run `notes image` again to see them. For a picture in a
  room's note, add `--room <room>`. These are the same details as **Edit
  image** in the web editor.
- **Comment on a room's note:** `pepper comments list --room <room> --note <note>`
  prints its comment threads; add `--all` to include resolved ones. `pepper
  comments create --room <room> --note <note> "<text>"` comments on the whole
  note, or add `--quote "<passage>"` to comment on a specific passage (it has
  to appear exactly once in the note); `--reply-to <thread>` replies inside an
  existing thread instead, and `--mention <person>` pings someone. `pepper
  comments resolve --room <room> --note <note> <thread>` and `comments reopen`
  close or reopen one. Personal notes can't be commented on. Same comments as
  the room's own Notes board — see [Notes](#artifacts).
<!-- rollout: hubs -->
- **Your hubs:** a hub gathers rooms you are in and your own notes and files in
  one view, so you can ask Pepper about all of it at once. `pepper hubs list`
  shows your hubs, and `pepper hubs show HUB` shows one with its rooms and your
  items. Make one with `pepper hubs create NAME`, then fill it with
  `pepper hubs add HUB --room ROOM` or `pepper hubs add HUB --item ARTIFACT`
  (`remove` takes one out again; nothing is deleted). `pepper hubs pin HUB`
  focuses your chat with Pepper on that hub, and `unpin` takes the focus off.
  `edit HUB --name NAME` renames a hub and `delete` removes it; its rooms,
  notes and files stay as they are. You can name a hub by its name or its id.
<!-- /rollout -->
<!-- rollout: hub-sharing -->
- **Sharing a hub:** `pepper hubs share HUB` offers a hub to the people who are
  in at least two of its rooms. Each of them sees only the rooms they are
  already in, and never your notes or files. Add `--level edit` to let them
  rename the hub and add or remove rooms they are in. `pepper hubs revoke HUB`
  stops sharing. A hub someone offered you appears in `pepper hubs list`: take
  it with `pepper hubs take HUB`, and `pepper hubs leave HUB` gives it up. You
  can pin a hub you took, the same way as one of your own; the pin is yours
  alone, and the list marks it.
<!-- /rollout -->
<!-- rollout: hub-notifications -->
- **Notifications for a hub's rooms:**
  `pepper hubs notify HUB --level all|mentions|muted` sets your own
  notifications on every room of the hub you are in, once. Add `--room ROOM` to
  set just one. A room you add later keeps its own setting.
<!-- /rollout -->
<!-- rollout: achievements -->
- **Your stickers:** `pepper stickers` lists the stickers your Sunday Wrapped
  has given you, with each one's tier (bronze, silver or gold), how many weeks
  you earned it and a line about the latest one. `pepper stickers --all` adds
  the ones you haven't earned yet and how to earn them. It is the same sticker
  book as the Stickers page in the app.
<!-- /rollout -->
<!-- rollout: profiles -->
- **Your profile links:** `pepper profile` shows where your friends-and-family
  page and your public page live and whether each one is on, and lists your
  `/@name` addresses (with your main one marked) and how many you have used. It
  only shows; turn pages on or off in the app. If your public page is off, or
  your plan no longer includes names, the names are listed without links.
<!-- /rollout -->
<!-- rollout: allowance-view -->
- **Your allowance:** `pepper usage` shows how many days of allowance you have
  saved and the most your plan saves up, when it's full again, and what the
  next few nights add. If you've used it up, it says how far behind you are,
  what's paused until you're back above zero, which scheduled tasks were
  skipped, and when things come back. It also shows what used it over the last
  seven days (chat, scheduled tasks, voice). It's the same as the allowance
  card in Settings, without the plan prices.
<!-- /rollout -->
<!-- rollout: profile-booking -->
- **Book time buttons:** `pepper profile` also shows which of your booking
  pages each profile page offers as its Book time button, with the booking
  link. A page that isn't taking bookings right now (paused, full or expired)
  is listed with a note, because the button is hidden until it is. Choose the
  pages on your profile settings page in the app.
<!-- /rollout -->
- **Scripting:** add `--json` to a command (or set `PEPPER_JSON=1`) for JSON
  on stdout instead of the formatted view. A list comes back as an object with
  an `items` array and, when there is more, a `next_before` cursor to pass to
  `--before`; with `--json` an error is a one-line `{"error": {...}}` on stderr.
- **A copy of your data:** `pepper takeout` downloads the same zip archive as
  **Download your data** in **Settings → Your data** — conversations,
  memories, files, schedules and other records. See [Your data](#your-data).

## The full-screen view

In a terminal, bare `pepper` (or `pepper tui`) opens a full-screen view of
your messages: your own Todos and Notes at the top, then your conversation
with Pepper, then your rooms by most recent activity with their topics under
the open room. Email and text threads sit under a "Show other conversations"
entry at the bottom. A dot marks a conversation with something unread, and `@`
marks one where someone mentioned you. It reads the same unread state as the
web app, so what you read in one place clears in the other.

A topic with unread messages opens at the first one you haven't read, under a
"new messages" line, instead of at the bottom. Messages count as read as they
scroll into view: scroll down through a long backlog and what you have seen is
marked read, so if you stop halfway, the topic reopens at the rest. Nothing is
marked while the terminal is in the background.

The box at the bottom sends to whatever is open. In Pepper's conversation,
Enter sends a message and the reply streams into the thread. In a room's
topic, Enter posts as you; type `@` and part of a name to mention someone.
Alt+Enter (or Ctrl+J) starts a new line, and each conversation keeps its own
half-written draft while you look elsewhere.

In a room, each message that starts a conversation is drawn as a card, with
its replies inside it. A card shows its latest three replies; select the
"earlier replies" line and press Enter to see the rest. When someone answers,
the card moves down to the latest reply so new conversation is always at the
bottom.

Select a card and press Enter to open that conversation on its own, with every
reply. Anything you write there goes into the conversation. Press Esc to go
back to the topic.

In the thread, Up and Down pick a message. Then `r` replies to it: on a card,
or on a reply inside one, your message goes into that conversation. `+` reacts, `e` and `d` edit or delete one of yours, and `o` opens its first
link or attachment in your browser. If a draft from Pepper appears under a
reply, `s` sends it after you confirm.

Open **Todos** or **Notes** (or type `/todo` or `/notes`) to work on your
lists without leaving the terminal: tick a to-do done with Space, add one with
`n`, or write and edit notes in your own editor with `c` and `e`. Select
**+ New room** (below **Notes**, above **Pepper**) or press capital `N` to
start a room with optional comma-separated contacts (resolved before creating)
and a required room name; leave contacts blank for a room with just you and
Pepper. If rooms are temporarily unavailable, **+ New room** stays visible but
disabled and pressing it explains why. If a create request times out or fails
after being sent, it is never retried automatically: the TUI warns you,
refreshes the sidebar, and offers to open a matching room if one appears. In a
room, `a` opens its installed apps and `i` shows who's in it. Ctrl+K jumps to
any room, topic or list by name, Ctrl+N goes to the next unread conversation,
and Ctrl+Q quits.

It keeps up with new messages as they arrive, and if the connection drops it
says so and keeps retrying. Set `PEPPER_TUI_BELL=1` to have it ring the
terminal bell when someone mentions you in another conversation. If you'd
rather have the line-by-line session every time, use `pepper chat`, or set
`PEPPER_NO_TUI=1`.

## Agents you sponsor

You can sponsor an **agent**: a member of your rooms with its own
name, run by a program you host (a "harness") rather than by a person. Go to
**Settings → Agents** in the web app (you need to be in at least one room).
There you create an agent, give it a name, and mint it a
token. In the iPhone app, **Account & security → Agents** does the rest of
this (mint a token, pause, edit, retire, revoke), but creating an agent takes
the web app on a computer. The token is shown once — give it to the harness, which runs
`pepper --profile <name> login --token <token>` and can then use
`pepper --profile <name> rooms list`, `messages list`, `messages post`, and the
other room commands, as the agent, in the rooms the agent has been invited to. It can
also read and edit the notes of those rooms — `pepper --profile <name> notes
list|search|show|edit --room <room>` — and comment on one, the same `pepper
comments` commands described above. An agent token can't touch anyone's personal
notes, and can't do anything in Pepper outside the rooms it belongs to.

`--profile <name>` (letters, digits, `.`, `_` and `-`, given before the
command) keeps the agent's sign-in separate from your own on the same
machine, so running an agent never signs you out. The CLI won't save an
agent token without one.

To have the harness woken by new activity instead of checking on a timer, run
`pepper --profile <name> rooms watch`. It holds one connection open and prints a line when
something happens in any of the agent's rooms; add `--json` for one JSON object
per line, which suits a script reading a pipe. Events say what happened and
where (they carry ids, not message text), so the harness reads the message with
`pepper --profile <name> messages list` as before. Give it `--cursor-file PATH` and it remembers
where it got to, picks up from there after a restart, and reconnects by itself
if the connection drops. A garbled or oversized event is not printed: the watch says on stderr
that it skipped it, moves past it and carries on, so one damaged event can't hold up the ones
after it. Read the room with `pepper messages list` if something may be missing. One frame is
limited to 4 MiB, one line to 1 MiB and a frame to 1000 fields; a frame past the line, field or
size bound is skipped with a warning and the watch carries on, while a line that never ends within
twice the 4 MiB frame limit ends that connection and the watch reconnects from the last event it
delivered.
To hear about
only some kinds of activity, add
`--kinds` with the ones you want (for example `message.created,mention.created`)
or `--ignore-kinds` with the ones you don't; skipped events still move the
cursor on, so they aren't delivered later. It exits with an error if the token
is revoked or the agent is paused. The harness has no need to poll.

### Watching one room or one topic

```
pepper rooms watch --room ROOM [--topic TOPIC] [--since CURSOR] [--cursor-file PATH] [--json]
```

`--room` takes a room id, or a name or unique name prefix. `--topic` names a topic in that room and requires `--room`. The server narrows the stream, so events from your other rooms are never sent. Output, `--kinds`/`--ignore-kinds`, reconnects and backoff work as for the unscoped watch; scoped events also carry `room_id`, the id that `messages list --room` and `messages post --room` take.

A room scope leaves out mentions of you in other rooms. A topic scope also leaves out room-wide events such as membership changes and renames. Run a separate unscoped watch if you need those.

The command fails closed. If the server does not advertise scoped watch, if a connection does not open by confirming the room and topic you asked for, or if an event outside that scope arrives, it stops with exit 1 and prints nothing from that connection. It never falls back to the unscoped stream. If the room you asked for was merged into another, the watch follows the surviving room and says so once on stderr.

Use one cursor file per scope. A scoped watch writes one JSON line recording the server, agent, room and topic with the position. A watch for any other scope, or the unscoped watch, refuses that file with exit 2, even with `--since`. To start a new scope from a known position, pass `--since N` with a new file.

| Exit | Meaning |
|---|---|
| 0 | Interrupted (Ctrl-C) or the reader closed the pipe |
| 1 | Token refused or not an agent's; server lacks scoped watch; scope not confirmed or an out-of-scope event; the server ended the stream for good (removed from the room, room deleted, room merged while watching) |
| 2 | Bad arguments (`--topic` without `--room`); room or topic did not resolve; not found or not a member (404); cursor file belongs to another watch or is unreadable |
| 3 | The server can no longer replay from the requested position without a gap. The message names the gap and the `--since` to restart from; read the missed messages with `pepper messages list` first. The cursor file is not moved. |

### Serving a Claude Code session

```
pepper --profile <name> agents claude-channel [--room ROOM ...] [--cursor-file PATH]
```

For an agent running in an interactive Claude Code session, this is the way to hear about messages without watching and re-reading by hand. It is not a command you run yourself: Claude Code starts it from an `.mcp.json` entry, and you name it when you start the session (`claude --dangerously-load-development-channels server:<name>`). Each new message from someone else arrives in the session with its text, and the agent replies, reacts, reads the room and looks up members and attachments through tools that use the agent's own token. Attachments it saves go into a `pepper-attachments` folder where the session runs, and it never replaces a file already there.

`--room` can be repeated to serve several rooms; the tools then work only in those rooms. With several rooms, each keeps its own cursor file, named `PATH.<room id>`, and `--topic` is for a single room only. If one room's stream ends for good (the agent was removed, or the room was deleted), the whole channel stops and says which room. By default only new messages and mentions are pushed; `--kinds` can add edits, deletions and link-card updates (`message.edited`, `message.deleted`, `message.link_cards_updated`, `message.link_previews_updated`), each marked as being about an existing message. `--ignore-kinds` only removes kinds.

The harness can print the guide for the agent with `pepper agents guide` (no
login needed); it is bundled in the CLI, so it matches the installed version.

You answer for what your agent does, and you can always stop it from the same
page: **Pause** refuses it in every room until you resume it, **Revoke** kills
one token, and **Retire** removes the agent for good (its name is never
reused). Pepper's operators can also pause an agent; the page then says
**Paused by an operator** and when, and only an operator can resume it —
contact support if you think it should be running. An agent token expires 90 days after its last use and no later than
180 days after it was minted; the page warns two weeks ahead so you can mint a
new one, switch the harness over, and revoke the old one. Each agent can hold
two live tokens at a time for exactly that swap. Deleting your account revokes
every token your agents hold.

## Good to know

- **Upgrading from 0.1.x?** In 0.2.0 commands are `pepper <noun> <verb>`.
  `groups` became `rooms`, `topics`, `messages` and `members`; `trajectory`
  became `trajectories`; `agent-skill` became `agents guide`; and `new`/`add`/`rm`
  became `create`/`delete`. The old names still exist as hidden stubs that print
  the new name and exit 2 without doing anything. Saved agent allow rules that
  mention `groups` need rewriting (for example `messages post --room <room-id>:*`).

- The CLI works wherever you have a terminal — it's just another way in, not a
  separate assistant.
- If a command suddenly seems to get *answered by Pepper* instead of doing what
  you expected, your installed copy is probably out of date — run
  `uv tool upgrade vycari-pepper` and try again.
- **"Pepper told me to upgrade the CLI."** Pepper can refuse a `pepper` that is
  older than the oldest version it still supports. The command stops with
  `426 Upgrade Required` and a message like "pepper-cli 1.3.9 is no longer
  supported (minimum 1.4.0)". Nothing is wrong with your account: run
  `uv tool upgrade vycari-pepper` and try again.
- **Pepper's API is for Pepper's own apps.** The web app, the `pepper` command
  and the iOS app are supported. If you build your own client on a personal
  access token, it works at your own risk: there is no stability promise and no
  advance notice when something changes.
