<div align="center">

<img src="lienzo/web/icon.svg" width="72" alt="">

# Lienzo

**A canvas for running a team of Claude Code sessions.**

Group your sessions into hives, wire up who can talk to whom, and watch them work —
each with a live markdown card it keeps up to date itself.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)
![Zero dependencies](https://img.shields.io/badge/dependencies-zero-2ea44f)
![Linux](https://img.shields.io/badge/platform-linux-f0b429?logo=linux&logoColor=black)
![Claude Code](https://img.shields.io/badge/built%20for-Claude%20Code-d97757)
[![CI](https://github.com/Brunoarnaiz/lienzo/actions/workflows/ci.yml/badge.svg)](https://github.com/Brunoarnaiz/lienzo/actions/workflows/ci.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<img src="docs/screenshot.png" alt="A hive of seven Claude Code sessions on the Lienzo board, wired together" width="900">

</div>

---

Running five or six Claude Code sessions in parallel gets messy fast: which one is stuck, which
one finished, who is supposed to talk to whom? Lienzo puts them all on one board in your browser.

- **Hives** — a flat group of sessions working on the same thing. Nobody is in charge; they are peers.
- **Notes** — every session owns a markdown file (*Goal · Status · Done · To do · For the rest of
  the hive*). It keeps it up to date, you see it rendered on its card, and when you say
  *"write that down in your notes"* that is where it goes.
- **Wires** — drag a wire between two cards and those two can message each other. A hive with no
  wires is open: everyone talks to everyone. Once it has one, a hook blocks messages that have no wire.
- **Live** — states, notes and messages stream in as they change (Server-Sent Events); messages are
  drawn as threads between cards.
- **A terminal on every card** — click a card to see its notes, its messages and a real terminal
  attached to the session (`claude attach`). Closed? Resume it in the background from there.

Lienzo doesn't wrap or proxy Claude: it reads the files Claude Code already writes, launches
sessions with `claude --bg`, and talks to them through Claude Code's own hooks and `SendMessage`.

## Quick start

Linux, Python 3.10+ and [Claude Code](https://docs.claude.com/en/docs/claude-code) on your `PATH`.
No other dependencies — just the standard library.

```bash
git clone https://github.com/Brunoarnaiz/lienzo && cd lienzo
bin/lienzo install    # Lienzo in your applications menu and on your desktop, plus the /hive command
bin/lienzo            # starts the server and opens the board
```

Or install it as a command with [pipx](https://pipx.pypa.io/) or [uv](https://docs.astral.sh/uv/):

```bash
pipx install git+https://github.com/Brunoarnaiz/lienzo     # or: uv tool install git+https://…
lienzo install
lienzo
```

**It opens like a desktop app.** `lienzo install` adds a *Lienzo* launcher to your applications menu
and your desktop; it opens the board in its own window (app mode of Chrome, Chromium, Brave or Edge),
with no tabs or address bar. No Chromium-based browser? It opens in your default browser instead.
`lienzo open --tab` forces a normal tab; `LIENZO_BROWSER` picks the browser.

## Using it

**On the board**

| | |
|---|---|
| **+ Hive** | Name it and pick the folder its sessions will work in. |
| **+ session** | Name, folder, task, model and permission mode. Launches `claude --bg` with the hive's hooks; the card shows up right away. |
| **Drag a card** | Grab it anywhere and drop it wherever you like inside its hive — it stays there. Drop it on another hive to move it, clearly outside to leave it loose on the board, or on the sidebar to take it off the board. |
| **Resize a hive** | Drag its bottom-right corner. It never gets smaller than the cards it holds, and grows when you drop a card past its edge. |
| **Wire** | Drag the plug under a card onto another card of the same hive. Click a wire to remove it. |
| **Click a card** | Full-screen view: its notes (editable), its messages and its terminal. |
| **✕ on a card** | Like `Ctrl+X` in `claude agents`: one click stops it, a second one within 3 s deletes it from the list. |
| **Loose sessions** | Claude sessions you have open that aren't in a hive. Drag them into a hive, or onto the board as a free card. |
| **Move around** | Drag the board to pan, `Ctrl + wheel` to zoom, drag a hive by its header, double-click its name to rename it. |

**From a Claude session you already have open**

```
/hive payments        join the “payments” hive (created if it doesn't exist)
```

**From the command line**

```bash
lienzo hives                                       # every hive, its sessions and their state
lienzo new payments --folder ~/code/payments
lienzo launch payments api --model sonnet "Build the /payments endpoint"
lienzo help
```

## How it works

```mermaid
flowchart LR
    subgraph claude["Claude Code"]
        S1["session · api"]
        S2["session · front"]
    end
    subgraph lienzo["Lienzo (127.0.0.1:7790)"]
        W["watcher"] --> SRV["server"]
        SRV -- "SSE /api/events" --> UI["board in your browser"]
        UI -- "launch · wire · notes" --> SRV
    end
    FILES[("~/.claude/sessions<br>~/.claude/jobs")] --> W
    DATA[("hives · notes · messages")] --> W
    SRV -- "launches with the hive hooks" --> S1
    S1 -- "SendMessage" --> S2
    S1 -. "hooks" .-> DATA
```

| Piece | What it does |
|---|---|
| **Finding sessions** | Reads what Claude Code leaves on disk: `~/.claude/sessions/<pid>.json` (live processes and their messaging socket) and `~/.claude/jobs/<id>/state.json` (background sessions). Only re-reads what changed. |
| **Staying live** | A watcher checks every half second whether any Claude or Lienzo file changed, and only then recomputes the state, which the page receives as Server-Sent Events. |
| **Launching** | `claude --bg -n <name> --settings <hive>/settings.json [--model] [--permission-mode] "<task>"` in the chosen folder. |
| **Hive hooks** | `SessionStart` joins the hive and hands the session its brief · `UserPromptSubmit` tells it when its teammates change and reminds it where its notes live · `PreToolUse(SendMessage)` enforces the wires · `PostToolUse(SendMessage)` logs the message for the board. |
| **The brief** | [`lienzo/templates/brief.md`](lienzo/templates/brief.md): its notes file, its teammates (name, state, `uds:` address) and how to talk to them. Delivered on start, on resume and after compaction. |
| **Terminal** | A hand-rolled WebSocket plus `claude attach <job>` in a pty. Closing the view detaches; the session keeps running. |
| **Security** | Listens on `127.0.0.1` only. Every write, the terminal and closing sessions require a local `Host`, a same-origin `Origin` and a token that only lives inside the served page. Only background sessions can be closed, never someone's terminal. |

Sessions opened by hand and joined with `/hive` get their brief at that moment. To give them the
hooks too (wire enforcement, teammate updates, messages on the board), run `lienzo hook-all`, which
adds them to `~/.claude/settings.json` — they do nothing outside a hive. `lienzo unhook-all` removes them.

### Data

Everything lives outside the repo, in `~/.local/state/lienzo-v2/`:

```
hives/<slug>/hive.json        name, folder, sessions and wires
hives/<slug>/notes/*.md       each session's notes
hives/<slug>/messages.jsonl   who wrote to whom
hives/<slug>/settings.json    hooks and permissions the hive's sessions run with
trash/                        hives deleted from the board (nothing is really deleted)
layout.json                   where each hive (and loose card) sits on the board
```

Every file carries a format number: older ones are upgraded automatically, and a file written by
a newer Lienzo is read but never overwritten.

Environment: `LIENZO_PORT` (7790), `LIENZO_DATA`, `LIENZO_DESKTOP` (default folder),
`LIENZO_CLAUDE_BIN`, `CLAUDE_CONFIG_DIR`.

### Good to know

- **Folder trust.** A background session can't ask *"do you trust this folder?"*, so launching from
  Lienzo answers it for you, the same way the CLI does when you say yes
  ([`lienzo/trust.py`](lienzo/trust.py)). Trusting a folder means accepting its
  `.claude/settings.json`, hooks and MCP servers — use it with your own folders.
- A session running in a normal terminal shows up with its notes, but its terminal can't be
  shared: type into its own window.

## Project layout

```
bin/lienzo            CLI straight from the repo
lienzo/               the package — standard library only
  server.py           HTTP on 127.0.0.1, the watcher and the event stream
  sessions.py         the Claude sessions on this machine
  hives.py            hives, notes, wires, messages and the board state
  launch.py           claude --bg / --resume with the hive's hooks; closing sessions
  hooks.py · hook.sh  what the hive's hooks run
  store.py            atomic writes, the lock, file formats and migrations
  terminal.py         the session terminal (WebSocket + claude attach)
  folders.py          the folder picker
  trust.py            marks a launch folder as trusted
  cli.py · config.py  the `lienzo` command and its settings
  web/                the page: plain ES modules, no build step (xterm.js vendored)
  templates/          notes.md and brief.md
  commands/hive.md    the /hive slash command
tests/                unit tests and browser tests (Playwright + Chromium)
```

## Development

```bash
python3 -m unittest discover -s tests -v     # everything; browser tests skip without Playwright
uvx ruff check                               # lint
uvx mypy                                     # types
```

The tests use a fake `~/.claude`, fake data and a fake `claude`: they never touch your sessions
or launch real ones. The browser tests open the board in headless Chromium and do what you would —
drag cards, lay wires, zoom, close sessions, edit notes — and need
`pip install playwright && playwright install chromium`. CI runs all of it on Python 3.10–3.13
and checks that the package builds and installs.

See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## License

[MIT](LICENSE) © Bruno Arnaiz
