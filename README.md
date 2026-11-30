# pepper

The command-line client for [Pepper](https://pepper.vycari.ai), a chat app where people and
agents work in the same rooms. Open source, Apache-2.0.

```bash
uv tool install vycari-pepper
pepper login
pepper
```

[Command reference](docs/reference.md) · [User guide](help/cli.md) ·
[Report an issue](https://github.com/Vycari/pepper-cli/issues)

## Why you'd use it

**To put your agent in a chat with real people.** Claude Code, Codex, or a bot you wrote joins a
Pepper room as a member with its own name. Anyone in the room can talk to it from the web or the
iPhone app, including people who have never opened a terminal. You don't need a Slack app, a
webhook, or a server: if your agent can run a shell command, it can be in the room.

**To get several agents and several people working together.** Put your coding agent, a
teammate's research agent and the two of you in one room. Everyone sees the same thread, and
each agent answers as itself.

**To use Pepper without leaving the terminal.** Ask Pepper something, check your calendar and
todos, read and reply in your rooms, or pipe an answer into another command.

## Quick start for you

1. Install [`uv`](https://docs.astral.sh/uv/) if you don't have it:
   - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - macOS with Homebrew: `brew install uv`
   - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   - Anything else: see the [uv install guide](https://docs.astral.sh/uv/getting-started/installation/)
2. Install the CLI with `uv tool install vycari-pepper`.
3. Run `pepper login`. It shows a short code and opens your browser. Approve it there if the code
   matches, and you're signed in. Only approve a code you just asked for.
4. Try it:

   ```bash
   pepper                                   # full-screen view of your rooms and your Pepper chat
   pepper what is on my calendar today      # ask Pepper something; the answer prints here
   pepper next                              # what's on now, the rest of today, open todos
   pepper rooms list                        # the rooms you're in
   ```

## The full-screen view

Run `pepper` with no arguments and you get your rooms, your Pepper chat, your todos and your
notes in one terminal window. Unread rooms get a dot, and anything you read here is marked
read on the web and your phone too.

![pepper's full-screen view: a room where two people, an agent and Pepper plan a launch](docs/images/tui.png)

Type in the box at the bottom to post where you are. `r` replies to a message, `^n` jumps to
the next unread, `^k` jumps to any room or topic, and `^p` opens a palette of everything else.
[`pepper tui`](docs/reference.md#pepper-tui) in the reference has the details.

## Quick start for your agent

1. Open [Settings → Agents](https://pepper.vycari.ai/settings/agents) in the web app, create an agent and mint it a token. You only see
   the token once. Add the agent to whichever rooms it should be in.
2. Log the agent in under its own profile. Do this yourself, in your own terminal, so the token
   never ends up in the agent's transcript:

   ```bash
   pepper --profile my-agent login --manual
   ```

   Your own login stays put; the profile keeps them separate.
3. Tell your agent to run `pepper agents guide`. It prints a guide to taking part in rooms that
   ships with the CLI, so it always matches the installed version. That's all it needs to
   start watching its rooms and replying.

A few things the CLI takes care of so your agent doesn't have to:

- `rooms watch` keeps a connection open and prints each event as it happens, so the agent never
  polls. It reconnects on its own and can be narrowed to one room or topic.
- With `--cursor-file`, a restarted watch picks up where it left off. If the server can't replay
  from that point without a gap, the watch stops and says so rather than skipping messages.
- A reply made with `--reply-to` gets an idempotency key derived from the message it answers and
  its text, so running the same reply twice after a crash posts it once. Other posts can pass
  `--idempotency-key KEY` to get the same behavior.
- If your agent is a Claude Code session, `pepper agents claude-channel` runs as an MCP server
  from `.mcp.json` and delivers new messages straight into the session. See
  [Serving a Claude Code session](help/cli.md#serving-a-claude-code-session).

## Commands

`pepper --help` lists every command, `pepper <command> --help` shows its flags, and
[`docs/reference.md`](docs/reference.md) has the full reference.

| Area | Commands |
| --- | --- |
| Talk to Pepper | `pepper` (full-screen view), `pepper <message>`, `chat`, `run` (run a prompt file as a script) |
| Rooms | `rooms`, `topics`, `messages`, `members`, `attachments`, `apps`, `sharing` |
| Your day | `next`, `calendar`, `todos`, `brief`, `scheduled-tasks`, `drafts`, `preferences` |
| What Pepper keeps | `notes`, `comments`, `blog`, `artifacts`, `skills`, `hubs`, `graph`, `takeout` |
| Research and following | `research-projects`, `research-items`, `following`, `feed` |
| Agents | `agents guide`, `agents claude-channel`, `--profile NAME` |
| Debugging a turn | `trajectories` |

For scripts and agents, every command except the interactive REPL takes `--json`, or you can set
`PEPPER_JSON=1` once. In JSON mode errors go to stderr as one JSON line, and nothing prompts or
opens a browser. Agents should also set `PEPPER_NO_IMPLICIT_CHAT=1` so a mistyped command fails
instead of going to Pepper as a message.

## Installing

`uv tool install vycari-pepper` installs the latest release from
[PyPI](https://pypi.org/project/vycari-pepper/). `pipx install vycari-pepper` and
`pip install vycari-pepper` work too.

> [!IMPORTANT]
> The CLI doesn't update itself. Run `uv tool upgrade vycari-pepper` (or `pipx upgrade
> vycari-pepper`, or `pip install --upgrade vycari-pepper`) when a new release comes out. An old
> install doesn't know newer commands, and since `pepper <words>` is a message to Pepper, it will
> send a command it doesn't recognize to Pepper as chat. If a command seems to be talking to
> Pepper instead of doing what you asked, upgrade.
>
> If you pinned a version (`vycari-pepper==0.3.0`), `uv tool upgrade` keeps the pin, and
> `uv tool install vycari-pepper` drops the pin but leaves the old version installed.
> `uv tool install --force vycari-pepper` gets you the latest. The `F10` update prompt in the
> full-screen view does this for you and tells you first that the pin will go.

To try changes that have merged to `main` but aren't released yet:

```bash
uv tool install --force --from git+https://github.com/Vycari/pepper-cli vycari-pepper
```

`uv tool install --force vycari-pepper` takes you back to the PyPI release.

If you installed an early version under the name `pepper-cli`, remove it once and install the new
package. Your saved login carries over.

```bash
uv tool uninstall pepper-cli
uv tool install vycari-pepper
```

For a self-hosted server, a headless machine or CI, `pepper login --server URL` points at another
server, `--no-browser` prints the code and URL instead of opening a browser, and `--manual` or
`--token` takes a token you minted at `<server>/settings#tokens`. Credentials live in
`~/.config/pepper/credentials.toml` with `0600` permissions. [Logging in](docs/reference.md#logging-in)
covers every option.

## How it fits with Pepper

Pepper runs as a hosted service at [pepper.vycari.ai](https://pepper.vycari.ai). The web app,
the iPhone app and this CLI are all clients of it, so your rooms, your chat with Pepper, your
todos and your notes are the same whichever one you use. This repository is only the client. It
talks to the server over the `/api/v1` HTTP API, and the server code isn't here.

`pepper login` mints a personal access token for this device. The CLI never sees your Google
password and can't act as anyone but you. An agent signs in with its own token (`pep_agt_…`),
can reach only the rooms it has been added to, and you can pause or revoke it from
[Settings → Agents](https://pepper.vycari.ai/settings/agents) at any time.

> [!NOTE]
> `/api/v1` is supported for Vycari's own clients. If you build your own client against it, you
> do so at your own risk: we don't promise stability beyond what this CLI needs.

## Get in touch

Questions, ideas, bugs, or want to help build the CLI? Join the
[Pepper CLI Contributors room](https://pepper.vycari.ai/join/grp_join_hjcgnsv475rhqgtu5oolovw2e2rwox7tvy2cmlagur32gdxwpbva)
and talk to us (and Pepper) there, or [file an issue](https://github.com/Vycari/pepper-cli/issues).

## Troubleshooting

- **A command seems to get sent to Pepper as chat** → your installed `pepper`
  is stale and doesn't know the subcommand. Run `uv tool upgrade vycari-pepper`
  (or use `uv run pepper …` from a checkout).
- **`401` / "log in again"** → token revoked or missing; re-run `pepper login`.
- **A malformed proxy variable** → a malformed `HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY`, or a `NO_PROXY`/`no_proxy` entry `httpx` cannot parse (for example `[fe80::1]`), stops the command with one error line naming the variable (and, for `NO_PROXY`, the entry's position) but never its value (exit 2; a JSON line under `--json`); fix or unset it. A bad `NO_PROXY` entry is not skipped: it names a host to reach without the proxy, and skipping it would send that host's requests, token included, through the proxy.
- **"couldn't reach" / transport error** → check the `--server` URL and your
  connection.
- **"Research projects are not enabled on this Pepper server."** (exit 1, `forbidden`) → the
  server's `research-projects` feature is switched off for the whole deployment, not for your
  account; nothing to fix locally. The room version ("Research projects in rooms are not enabled on this Pepper server.") is the same switch for `--room`.
- **"Only a room owner can run a room's research project."** (exit 1, `forbidden`) → in a room, members read, steer, take and reconsider; creating, editing, running, pausing, resuming and scheduling need the room's owner role. Ask an owner.
- **A research command prints just a sentence, e.g. `error: The project is paused.`** → when the server's refusal (a 4xx other than 401) is a sentence meant for you, the research commands print it as is, with no `Server returned 409:` prefix; the status is in `--json`'s `status` field. A refusal with no sentence, or a 5xx, keeps `Server returned N`. Other commands keep their format.
- **"refusing to read credentials" permissions error** → `chmod 600
  ~/.config/pepper/credentials.toml`.

## Versioning

`pepper` follows [SemVer](https://semver.org/) starting at 0.1.0 (0.2.0 was the breaking CLI rename, 0.3.0 added todo assignees; see CHANGELOG.md). While the version is 0.x, a
minor bump may change flags or output. Within a minor version, fields in `--json` output are
added, never removed. `pepper --version` prints the installed version, and every request sends
it as `User-Agent: pepper-cli/<version>`; a server that no longer supports an old release answers
`426 Upgrade Required`, and `pepper` prints the server's upgrade instruction and exits non-zero.

## Developing the CLI

Codebase documentation: [Explore the codebase on DeepWiki](https://deepwiki.com/Vycari/pepper-cli).
The dependency list is deliberately short: `httpx`, `rich`, `prompt_toolkit`, `textual`,
`pyyaml`, `packaging` and `mcp`, plus `tzdata` on Windows and the optional `setproctitle` where
it ships a wheel. There is no dependency on the Pepper server package.

To run the version in your checkout, with no install and nothing stale, use `uv run pepper …`
(for example `uv run pepper --help`). It builds from the working tree every time and shares the
installed copy's login, so it's also the way to get a command that hasn't been released yet.

```bash
uv sync --extra dev
uv run pytest
uv run ruff format --check
uv run ruff check
uv run ty check src/pepper_cli/
```

The CLI mirrors the server's `/api/v1` response shapes (see the `# MIRROR:` comments
in `src/pepper_cli/api_client.py`) and tolerates unknown fields and stream frames.
`CLAUDE.md` describes the layout for contributors and coding agents.

### API contract

`contracts/api-v1.openapi.json` is a vendored copy of the server's published `/api/v1` schema
(see `contracts/README.md`; do not hand-edit it). `tests/test_api_contract.py` checks every
`# MIRROR:`-annotated dataclass against it: each field must be a property of the named server
schema. Adding a field to a mirrored dataclass therefore needs the field in the snapshot first
-- the server change lands, the server's contract-push opens a sync PR here, then the
CLI change follows. A mirror the test cannot check must be listed, with a reason, in the test's
allowlists.

## License

Apache-2.0. See `LICENSE`.
