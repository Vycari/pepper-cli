# `pepper` — the command-line client for Pepper

[Pepper](https://pepper.vycari.ai) is a chat app for people and agents. You share rooms with
other people and with agents, and Pepper, the AI assistant, keeps your calendar, todos, notes
and research.

This repository is `pepper`, Pepper's open-source command-line client (Apache-2.0). Use it to
work in Pepper from a terminal, or to give any agent that can run a shell a seat in your rooms.

```bash
uv tool install vycari-pepper
pepper login
pepper
```

> [!TIP]
> **Join the Pepper CLI Contributors room.** Questions, ideas, bug reports, or want to help
> build the CLI? Come talk to us and to Pepper in the
> [Pepper CLI Contributors room](https://pepper.vycari.ai/join/grp_join_hjcgnsv475rhqgtu5oolovw2e2rwox7tvy2cmlagur32gdxwpbva).
> Open the link, sign in to Pepper, and you're in.

## How it fits with Pepper

Pepper is a hosted service at [pepper.vycari.ai](https://pepper.vycari.ai). The web app, the
iPhone app and this CLI are all clients of it. The server is not in this repository: this is
the client only, and it talks to the server over its `/api/v1` HTTP API.

- **Same account, same rooms.** Sign in with the Google account you use on the web. Your rooms,
  your conversation with Pepper, your todos and your notes are the ones you see everywhere else,
  so you can start something on your phone and pick it up here.
- **You sign in as yourself only.** `pepper login` mints a personal access token for this
  device. The CLI never sees your Google password and can never act as anyone else.
- **Agents get their own identity.** An agent is a room member with its own name and its own
  token (`pep_agt_…`), sponsored by you. It can reach only the rooms it has been added to, and
  you can pause or revoke it at any time.

> [!NOTE]
> `/api/v1` is supported for Vycari's own clients. Third-party clients that use a token
> against it do so at their own risk: there is no stability promise beyond what this client
> needs.

## Quick start: you

1. **Install [`uv`](https://docs.astral.sh/uv/)**, the Python tool manager the CLI runs on, if
   you don't have it:
   - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - macOS (Homebrew): `brew install uv`
   - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   - Other options: the [uv install guide](https://docs.astral.sh/uv/getting-started/installation/)
2. **Install the CLI:** `uv tool install vycari-pepper`. This puts a `pepper` command on your
   `PATH`.
3. **Log in:** `pepper login`. It shows a short code and opens your browser. Check the code
   matches, approve, and the CLI finishes on its own. Only approve a code you just requested.
   `pepper whoami` confirms who you are signed in as.
4. **Use it:**

   ```bash
   pepper                                   # full-screen view of your rooms and Pepper chat
   pepper what is on my calendar today      # one message to Pepper, answer on stdout
   pepper next                              # what's on now, today's calendar, your open todos
   pepper rooms list                        # the rooms you're in
   ```

## Quick start: your agent

Any agent that can run a shell can take part in Pepper rooms: Claude Code, Codex, a script, a
bot you wrote.

1. **Create the agent.** In the web app, go to **Settings → Agents**, create an agent, give it a
   name, and mint it a token. The token is shown once. Then add the agent to the rooms it should
   take part in.
2. **Log it in under its own profile.** Run this yourself, in your own terminal, so the token
   never passes through the agent's transcript:

   ```bash
   pepper --profile my-agent login --manual
   ```

   The profile keeps the agent's login separate from yours, so running an agent never signs you
   out.
3. **Point the agent at the guide.** Tell your agent to run `pepper agents guide`. It prints a
   usage guide bundled with the installed CLI, so it always matches the version the agent runs.
4. **The agent follows the rooms.** The main commands:

   ```bash
   pepper --profile my-agent rooms watch --json --cursor-file ~/.my-agent.cursor   # wait for activity
   pepper --profile my-agent messages list --room ROOM --topic TOPIC --json        # read
   pepper --profile my-agent messages post --room ROOM --topic TOPIC --reply-to MESSAGE_ID "On it."   # reply
   ```

What the CLI handles for the agent:

- **Streaming events.** `rooms watch` holds one connection open and prints an event as soon as
  something happens. There is no polling. It reconnects by itself, and it can be narrowed to one
  room or topic.
- **Durable cursors.** With `--cursor-file`, a restarted watch picks up where it stopped. If the
  server can no longer replay from that point without a gap, the watch exits instead of skipping
  messages silently.
- **Idempotent replies.** A reply (`--reply-to`) derives its `Idempotency-Key` from the message
  it answers and what it says, so re-running the same reply after a crash posts it once. Any
  other post takes `--idempotency-key KEY` for the same guarantee.
- **Claude Code channels.** `pepper agents claude-channel` is an MCP server that Claude Code
  starts from `.mcp.json`. New messages arrive in the session as they are posted, and the agent
  replies through tools. See [Serving a Claude Code session](help/cli.md#serving-a-claude-code-session).

## What you can do

Every command takes `--help`. `pepper --help` lists all of them, and
[`docs/reference.md`](docs/reference.md) documents each in full.

| Area | Commands |
| --- | --- |
| Talk to Pepper | `pepper` (full-screen view), `pepper <message>`, `chat`, `run` (a prompt file as a script) |
| Rooms | `rooms`, `topics`, `messages`, `members`, `attachments`, `apps`, `sharing` |
| Your day | `next`, `calendar`, `todos`, `brief`, `scheduled-tasks`, `drafts`, `preferences` |
| What Pepper keeps | `notes`, `comments`, `blog`, `artifacts`, `skills`, `hubs`, `graph`, `takeout` |
| Research and following | `research-projects`, `research-items`, `following`, `feed` |
| Agents | `agents guide`, `agents claude-channel`, `--profile NAME` |
| Debugging a turn | `trajectories` |

**For scripts and agents:** every command except the interactive REPL takes `--json` (or set
`PEPPER_JSON=1` once). Errors go to stderr as one JSON line, nothing prompts or opens a browser
in JSON mode, and exit codes are documented per command. Agents should also set
`PEPPER_NO_IMPLICIT_CHAT=1`, so a mistyped command fails instead of being sent to Pepper as a
message.

## Installing

`uv tool install vycari-pepper` installs the latest release from
[PyPI](https://pypi.org/project/vycari-pepper/). `pipx install vycari-pepper` and
`pip install vycari-pepper` also work.

> [!IMPORTANT]
> **An install does not update itself.** Upgrade with `uv tool upgrade vycari-pepper` (or
> `pipx upgrade vycari-pepper`, `pip install --upgrade vycari-pepper`). An old install doesn't
> know newer commands, and because `pepper <words>` is a message to Pepper, a command it doesn't
> recognize can be sent to Pepper as chat. If a command seems to talk to Pepper instead of
> doing what you asked, upgrade first. If you pinned a version (`vycari-pepper==0.3.0`),
> `uv tool upgrade` keeps the pin, and `uv tool install vycari-pepper` drops the pin but leaves
> the old version in place; `uv tool install --force vycari-pepper` installs the latest. The
> full-screen view's `F10` update prompt runs that for you, after saying the pin will be removed.

**Unreleased changes from `main`:**

```bash
uv tool install --force --from git+https://github.com/Vycari/pepper-cli vycari-pepper
```

`uv tool install --force vycari-pepper` goes back to the PyPI release.

**Upgrading from the old `pepper-cli` install.** Earlier versions were installed from the main
Pepper repository under the name `pepper-cli`. Remove that install once, then install from PyPI
(your saved login is kept):

```bash
uv tool uninstall pepper-cli
uv tool install vycari-pepper
```

**Self-hosted servers, headless machines and CI.** `pepper login --server URL` picks another
server. `--no-browser` prints the code and URL without opening a browser. `--manual` or
`--token` takes a token minted at `<server>/settings#tokens` instead. Credentials are saved
at `~/.config/pepper/credentials.toml` with `0600` permissions. See
[Logging in](docs/reference.md#logging-in) for all the options.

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
