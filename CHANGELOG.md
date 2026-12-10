# Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.7.2] — 2026-12-10

### Fixed
- **The Claude Code logo and frames came out in strips in the session's terminal.** xterm.js was
  using its DOM renderer, which takes box-drawing and block characters from the font, and IBM Plex
  Mono lacks the block ones. The terminal now loads `@xterm/addon-webgl` 0.18.0, which draws those
  characters itself, cell-exact; without WebGL (or if the GPU drops the context) it goes back to the
  DOM renderer. It also waits for the font before opening, since xterm measures the cell only once.

## [0.7.1] — 2026-12-10

### Fixed
- **Pressing Enter in “New hive” / “New session” closed the dialog without creating anything.**
  The first submit button of the form was Cancel, and Enter submits with the form's default button
  (the first one in the DOM). Cancel is now `type="button"` and closes the dialog itself, so Enter
  creates the hive or launches the session.

### Changed
- **The page is in Spanish**: every label, toast and tooltip, and the errors the server returns to
  the page (hives, folders, launching, the terminal). The `lienzo` CLI and `/hive` stay in English:
  Claude reads them, and `/hive` relies on “COULD NOT JOIN”.

## [0.7.0] — 2026-12-06

### Added
- **Cards go wherever you drop them.** Inside a hive, cards are no longer laid out in a fixed grid
  sorted by state: grab one anywhere and it follows the pointer (lifted, with its wires following
  along) and stays where you let go. Positions are saved (`c:<session>` in `layout.json`). New cards
  take the first free slot of the grid, so nothing changes until you move something.
- **Resizable hives**: drag the bottom-right corner. A hive is never smaller than the cards it
  holds and grows when you drop a card past its edge; its size is saved with its position.

### Changed
- Cards are dragged with the pointer instead of the browser's native drag and drop: smoother, and
  it works at any zoom. Leaving a hive takes a clear drop away from it (a drop just past its edge
  keeps the card in), so a slightly long drag doesn't throw a session out of its hive.
- Cards inside a hive all have the same size, and no longer reshuffle when a session changes state.

## [0.6.0] — 2026-12-06

### Changed
- **Everything is in English**: code, comments, the page, the CLI, the hook messages and the brief
  sessions receive, and these docs. Concepts are renamed: *colmena* → **hive**, *ficha* → **notes**,
  *cable* → **wire**, *sesión suelta* → **loose session**, *papel* → **board**.
- **CLI commands** are English: `open`, `stop`, `hives`, `new`, `launch`, `join`, `leave`,
  `teammates`, `install`, `hook-all`, `unhook-all`, `server`, `help`.
- **The slash command is `/hive`**. `lienzo install` replaces the old `/colmena` one.
- **Data format 2**: `colmenas/` → `hives/`, `colmena.json` → `hive.json`, `fichas/` → `notes/`,
  `mensajes.jsonl` → `messages.jsonl`, all with English keys. Existing data is migrated
  automatically the first time it is read, and the old paths are kept as symlinks so sessions that
  are already running keep finding their hive and their notes.
- The API is English too (`/api/state`, `/api/events`, `/api/hive`, `/api/launch`, `/api/notes`, …).
- A new README, with a screenshot.
- **Lienzo opens like a desktop app**: `lienzo open` (and the launcher `lienzo install` puts in your
  applications menu and on your desktop) opens the board in its own window — app mode of Chrome,
  Chromium, Brave or Edge — and falls back to your default browser. `lienzo open --tab` for a tab.
  The page has a web app manifest.
- MIT license.

### Removed
- The “no lock” warnings on cards and the “Put the lock on” button. Wires are still enforced by the
  `PreToolUse` hook in every session launched from Lienzo; there's just nothing on screen about it.

## [0.5.0] — 2026-12-06

### Added
- **Live without polling.** The server pushes the state to the page when something changes
  (Server-Sent Events on `/api/events`) instead of the page asking every 2 s. A watcher checks every
  half second whether any Claude or Lienzo file changed and only then recomputes; sessions, jobs,
  notes and messages that didn't change aren't read again. Built for hives of 6–7 sessions.
- **Notes are the session's md.** The brief says it plainly — whatever you ask it to write down
  "in your notes" or "in your md" goes there, not into a new file — and whenever you mention its
  notes, its md or writing something down, the `UserPromptSubmit` hook reminds it of the path.
- **Versioned data.** Hive files and `layout.json` carry a format number; older files are upgraded
  automatically, and files written by a newer Lienzo are never overwritten.
- **Packaging**: `pyproject.toml` and an installable `lienzo` command (`pipx install .`,
  `uv tool install .`). `bin/lienzo` keeps working from the repo.
- **Browser tests** in Chromium (Playwright): rendering, seven sessions, wires, the board, zoom,
  closing, notes and live events. 71 tests.
- **Quality**: ruff and mypy clean (type hints in the main modules) and GitHub Actions CI (lint,
  types, tests on Python 3.10–3.13, the page and the package).

### Changed
- The page is split into ES modules (`lienzo/web/js/`), with no build step.
- The page, templates, hook script and slash command live inside the package. The old
  `hooks/hook.sh` stays for sessions launched earlier; on start the server rewrites every hive's
  settings with the new path.
- Wires between cards in different rows run through the gap between rows instead of across the
  cards, and cards in the same row have the same height.
- `lienzo stop` stops the server by its pid file instead of matching its command line.
- Two sessions with the same name can't be launched into one hive.

### Fixed
- `lienzo hook-all` didn't install the `PreToolUse` hook, so sessions opened by hand didn't respect wires.
- A message sent by a name shared by several sessions could slip through to one with no wire.
- A resumed session has two jobs (the new one and the old, stopped one), and its state could
  flicker between them. The job of the live process now wins.
- Dragging a hive while a new state arrived snapped it back halfway.

## [0.4.0] — 2026-12-05

### Added
- **Wires between sessions of the same hive.** Every card has a plug at the bottom: drag it onto
  another session of the hive to hang a wire between them; click the wire to remove it. Sessions
  of different hives, or loose ones, can't be wired.
  - A hive with no wires stays open (everyone talks to everyone). Once it has one, each session
    only talks to the sessions it's wired to: that's the teammate list it gets (and it's told when
    it changes), and a `PreToolUse` hook on `SendMessage` blocks — with the reason — messages to a
    hive teammate it has no wire with. Anyone outside the hive (subagents, your other sessions) is
    left alone.
  - Wires live in the hive file and follow a session when it leaves or moves to another hive.
  - The session view says who each session talks to, and the hive header how many wires it has.
- **Loose sessions on the board.** A session can sit on the board without being in any hive: drag
  it from the sidebar onto the board, pick “The board, no hive” when clicking it, or drag its card
  out of a hive. Drop it on a hive to join, on the sidebar to take it off the board. Its position
  is saved in `layout.json` (`s:<session>`).
- 49 tests.

### Changed
- Sessions launched or resumed from Lienzo get one more hook (`PreToolUse` on `SendMessage`).
  Sessions already open pick it up when resumed.

## [0.3.2] — 2026-12-05

### Fixed
- Blurry text when zooming into a hive. The board had a permanent `will-change: transform`, so
  Chrome painted it once and then stretched that bitmap. Now it only has it while you pan or zoom,
  and 150 ms after you stop it repaints sharp at its real size. Panning also snaps to whole pixels,
  and hives no longer use `backdrop-filter` (which also turned them into stretched layers).

## [0.3.1] — 2026-12-05

### Fixed
- “Request not allowed” when changing anything from a tab opened before restarting Lienzo: every
  start minted a new token and the tab kept the old one. The token is now stored in `token`
  (mode 600) and survives restarts; if it still changes, the page fetches the current one and
  retries once.
- When Lienzo is updated, an open tab reloads itself to pick up the new version — unless you are in
  the middle of something (editing notes, a dialog open, the terminal), in which case it tells you.
- 43 tests.

## [0.3.0] — 2026-12-05

### Added
- **Close sessions from the board**, like `Ctrl+X` in `claude agents`: a ✕ on each card (on hover)
  and “Close session” in its view. The first click stops it (`claude stop`: the conversation is
  saved, it stays in the list and can be resumed). A second click within 3 s deletes it from the
  list (`claude rm`) and takes it out of its hive (its notes are kept in `notes/loose`). It uses the
  careful `rm`: if the session's worktree has uncommitted changes, Claude refuses and Lienzo says
  why. Sessions in a normal terminal can't be closed from here.
- A **“stopped”** state for sessions closed this way.
- 42 tests.

## [0.2.1] — 2026-12-05

### Changed
- **Launch without a task**: leave the task empty and the session opens without any message,
  idle and spending nothing, until you write to it. Its brief still arrives through the start hook.
- A freshly opened session with no message shows as “idle”, not “needs you”.
- 37 tests.

## [0.2.0] — 2026-12-05

### Added
- **Folder picker** in “+ Hive” and “+ session”: no more typing paths. Shortcuts (Desktop, Home,
  Documents, Downloads), breadcrumbs, git repos marked as projects and “+ New folder”.
- **Automatic folder trust**: launching or resuming from Lienzo marks the folder (and its git root)
  as trusted in `~/.claude.json`, exactly like answering "yes" in the CLI. Before, a background
  session in a new folder wouldn't start (“Workspace not trusted”). The write is atomic and leaves
  the rest of the file alone; if the file can't be read, it isn't touched.

### Changed
- **The Desktop is the default folder** for new hives (detected with `xdg-user-dir`, in any
  language); new sessions default to their hive's folder.
- **Readable paths** everywhere: “Desktop › payments” instead of `/home/<user>/Desktop/payments`.
- 35 tests.

## [0.1.0] — 2026-12-05

First release: flat hives of Claude Code sessions on a canvas.

### Added
- **Flat hives**: groups of Claude sessions with no hierarchy. A session is in at most one hive;
  adding it to another moves it, notes included.
- **Notes per session** (`.md`): Goal · Status · Done · To do · For the rest of the hive. The
  session keeps it up to date; Lienzo renders it on the card and full screen, and you can edit it.
- **Messages between sessions** through `SendMessage`: each session gets its teammates with their
  `uds:` address and notes; a hook logs every message and the board draws it as a thread between
  cards and in the hive's conversation.
- **Launch sessions** from the board (`+ session`) or the CLI (`lienzo launch`): `claude --bg` with
  name, folder, task, model and permission mode, plus the hive's hooks.
- **`/hive <name>`** puts any open session into a hive (creating it if needed).
- **A terminal in the session view**: `claude attach` over WebSocket; closed sessions are resumed
  in the background with their hive's hooks.
- **Loose sessions** in the sidebar, draggable into a hive.
- **The `bin/lienzo` CLI** and a “Lienzo V2” desktop launcher (`lienzo install`).
- Deleting a hive moves it to `trash/`; taking a session out keeps its notes in `notes/loose/`.
- 28 tests (`python3 -m unittest discover -s tests`).
