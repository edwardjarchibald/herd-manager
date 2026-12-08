# herd-manager

**Named [herdr](https://herdr.dev)-backed Terminal.app sessions with auto-tiling, a session manager and csshx-style live broadcast, for macOS.**

Each session is a persistent herdr terminal with a readable name (`dev-1`, `dev-2`, or `mr-42` for an issue worktree) shown in its own
plain Terminal.app window. Windows tile into an even grid; a narrow manager column lists every session.
Because sessions live in the background herdr server, you (or a script or AI agent) can read and type
into any session by name, and closing a window never kills the session.

> Screenshot: _coming soon_ (manager column on the left, session windows in a 3×2 grid).

## Requirements

- macOS with Terminal.app
- [herdr](https://herdr.dev) (0.9.x) with its background server
- python3 (the Xcode Command Line Tools one is fine; stdlib only)
- optional: `swiftc` (Xcode Command Line Tools) for the window outlines

No window manager and no Accessibility permission are needed. herd talks to Terminal through its
AppleScript dictionary, so macOS asks once for permission to control Terminal.

## Install

```sh
git clone https://github.com/edwardjarchibald/herd-manager.git
cd herd-manager
./install.sh
```

The installer symlinks `bin/herd` into `~/.local/bin` (it warns if that isn't on your `PATH`), builds
**Herd Terminal.app** and **Herd Manager.app** into `~/Applications`, and offers to set herdr's
`[ui] mouse_capture = false` (see [Copy and paste](#copy-and-paste)). Drag the apps to the Dock.
`./uninstall.sh` removes the symlink and the apps; sessions and config are left alone.

## Usage

### Dock apps

- **Herd Terminal**: opens the manager if it isn't open, then a new session window, and retiles.
- **Herd Manager**: opens the manager window, or brings it to the front.

### Commands

| Command | What it does |
|---|---|
| `herd new [DIR\|NAME] [-C DIR]` | Create a session with cwd DIR (`~` expanded, relative to your cwd; default `~`) and an automatic name (ee-<issue> in a worktree, otherwise dev-N). A non-path argument is a manual NAME. Prints name, terminal id, pane id |
| `herd ls` | List sessions: name, terminal id, pane id, cwd, program (agent name or program basename; never the full command line) |
| `herd open <name>` | Open (or focus) a tiled Terminal window attached to the session |
| `herd attach <name>` | What each window runs: attach, then clean up and retile on exit |
| `herd detach <name>` | Close the session's window but keep the session running |
| `herd zoom <name>` | Toggle zoom on the session's window |
| `herd kill <name>` | Kill a session and close its window. If it was in a linked git worktree, asks whether to remove that worktree (on a terminal; otherwise prints a hint) |
| `herd killall [GLOB…]` | Kill **all** herdr sessions, or only names matching any glob (`'dev*'`). No confirmation |
| `herd tile` | Retile herd windows now (`--all`: also pull windows that were dragged to other displays back) |
| `herd manager [--window]` | Run the manager TUI (`--window`: open/focus its window) |
| `herd broadcast '<text>'` | Run text + Enter in every session that has an open window |
| `herd cleanclip` | Strip trailing padding spaces from the clipboard |
| `herd copy <name>` / `herd paste <name>` | Copy a session's whole output to the clipboard / paste the clipboard into it (no Enter) |
| `herd id <name>` | Print the herdr pane id |
| `herd rename <old> <new>` | Rename a session manually (the name sticks) |
| `herd rename --auto <name>` | Return a session to automatic naming |
| `herd names [--dry-run]` | Run one automatic-naming pass now |
| `herd app` | What Herd Terminal runs: manager (if needed) + new session |

### Dock area

With the dock on (the default), the left panel is max(30% of the tiled width, `dock_min_width`): the manager on top (exactly one
row of a 3-row grid) and the dock below it. Terminals tile adaptively in the area to the right:

```
+---------+------+------+------+
| manager |  t1  |  t4  |  t7  |      terminals (rows of cells):
+---------+------+------+------+        1 = full    2 = 2 columns   3 = 2 + 1 (full width)
|         |  t2  |  t5  |  t8  |        4 = 2x2     5 = 2 + 2 + 1   6 = 3 rows x 2
|  dock   +------+------+------+        7+ = 3 rows, a new column per 3 terminals, filled top to
|         |  t3  |  t6  |  t9  |        bottom; a partly filled last column's cells share its height
+---------+------+------+------+        (9 shown; more: columns while cells stay >= min_cell_width, then rows)
```

Z zooms to 80% of the terminal area, centered. The manager lists one line per session and picks the
largest font (Monaco, up to 16) that fits all of them plus the divider and broadcast line.

- The empty dock shows a faint dashed outline while Terminal is active.
- Drag any app window (e.g. Grok Bot) so its center is over the dock. The outline turns bright with
  "docking activated". Let go, and that window is moved and resized to fill the dock.
- Drag it out again (center leaves the dock) to undock it.
- The docked window stays above the herd group, including after retiles and F. F never pushes it behind.
- Only the one window you drop in is ever moved. Herd reads other windows' bounds only to notice a drag.
- Resizing needs Accessibility for Terminal (System Settings > Privacy & Security > Accessibility).
- State is kept in `~/.config/herd/dock.json` and the area in `~/.config/herd/dock-area.json` (written by `herd tile`).
- Only windows of regular apps (not Terminal) dragged while their app is frontmost count. Every dock/undock attempt is logged to `~/.cache/herd/dock.log`.

### Webhook notifications (optional)

When a session agent enters **working**, **done**, or **blocked**, the manager can POST JSON to a
webhook URL (for Elephant Dev, scripts, or the bundled receiver below). A focused session finishes
as **working → idle** rather than **done**; that transition is posted as a finish too. **done → idle**
is a finished session being viewed and is not posted.

#### Bundled receiver (`herd-webhook-server`)

This repo includes a small stdlib HTTP server that stores events, logs JSONL, and (on macOS) shows a
notification for **done** / **blocked**.

One-time setup on a Mac:

```sh
cd /path/to/herd-manager
./install.sh                    # symlinks herd + herd-webhook-server into ~/.local/bin
herd-webhook-server install     # secret, ~/.config/herd/webhook.json + webhook-server.json, LaunchAgent
herd-webhook-server status
herd-webhook-server probe
```

- **POST** `http://127.0.0.1:18765/hooks/herd` with the manager JSON body; `Authorization: Bearer <secret>`.
- **GET** `/health` — liveness.
- **GET** `/events/recent.json` — last events (requires the same Bearer token).
- Event log: `~/.cache/herd/webhook-events.jsonl`.
- Optional forward: after a local accept, **done**, **blocked**, and a **working → idle** finish are POSTed again to `forward_url` in `~/.config/herd/webhook-server.json`, with `Authorization: Bearer <forward_secret>`. The idle finish is forwarded with `previous_status` `working` and `new_status` `idle`. **done → idle** is not forwarded. **working** is logged and not forwarded. If `forward_url` or `forward_secret` is missing, empty, or the secret is still `REPLACE_WITH_ROUTINE_SECRET`, nothing is forwarded and nothing is queued for later. A failed forward is logged (never the secret or the Authorization header) and retried until the forward URL acknowledges it. The pending forward is stored in `~/.cache/herd/webhook-delivery.json` and survives a webhook-server restart. The manager's POST still succeeds once the event is stored. A second POST of the same `event_id` is acknowledged and does not notify or forward again.

Server config: `~/.config/herd/webhook-server.json` (example in `config/webhook-server.example.json`).
Manager client config: `~/.config/herd/webhook.json` (written by `install` if missing).

On **pachyderm** (or another host): copy the repo, run `herd-webhook-server install`, set
`listen` to `0.0.0.0:18765` (or a Tailscale IP) in `webhook-server.json`, open the port if needed, and
point **frog**'s `webhook.json` at `http://pachyderm.local:18765/hooks/herd` with the same secret. Keep
secrets only under `~/.config/herd/`, never in git.

#### Manager client only

To use your own endpoint instead, create `~/.config/herd/webhook.json` **outside the repo**:

```json
{
  "url": "https://example.com/herd-status",
  "secret": "your-bearer-token"
}
```

- `url` is required. `secret` is optional; when set, herd sends `Authorization: Bearer <secret>`.
- If the file is missing, empty, or unreadable, the notifier does nothing (no error, no log spam).
- The herd manager posts **only on live transitions** into `working`, `done`, or `blocked`, and on
  `working` → `idle` (a focused finish). `done` → `idle` is not posted. Repeats of the same status are not
  sent twice, using the same herdr `state_change_seq` / attention key as the manager UI. Only the **first snapshot after manager start** is a quiet baseline. Later structural
  snapshots (pane changes, cwd refresh, and the like) compare against the last observed status so a
  change is still posted even if a status event was discarded; herdr reconnect uses the same diff.
  Local `done:L*` / `blocked:L*` keys refining to a real `state_change_seq` do not double-post.
- POSTs run on a background thread with a short timeout and are kept in `~/.cache/herd/webhook-outbox.json` until the server acknowledges them, so a manager reload or restart does not lose a waiting event. Failures are logged to `~/.cache/herd/focus.log` and retried. They never block drawing or crash the manager. Each event includes `event_id`. A missing, empty, or unreadable webhook config queues nothing.
- JSON body fields: `event_id`, `host`, `session`, `pane_id`, `workspace_id`, `agent_kind`, `previous_status`,
  `new_status`, `sequence`, `timestamp`. Only sessions the manager already tracks; plain shells with no
  agent are skipped.

Tests can point at a file with `HERD_WEBHOOK_CONFIG` (see test hooks in `bin/herd`).

### Configuration

`~/.config/herd/config.json` is plain JSON. It lists every key. Since JSON has no comments, the `_doc`
object holds a one-line description of each key and is ignored when reading. Missing keys use the
defaults; env vars, where listed, override the file. Changes apply on the next retile or manager start.

| Key | Default | Env override | Meaning |
|---|---|---|---|
| `dock` | `true` | | Dock area under the manager (`false` = classic layout) |
| `dock_min_width` | `920` | | Minimum width (px) of the dock-mode left panel (manager + dock) |
| `dock_panel_fraction` | `0.3` | | Dock-mode left panel width as a fraction of the tiled width |
| `zoom_dim` | `0.85` | `HERD_ZOOM_DIM` | Opacity of the dark scrim under a zoomed window (0 = off) |
| `attention_highlight` | `true` | | herdr-state colours: blocked = whole row dark on orange + orange window outline; working/busy = whole row dark on teal + teal outline on the selected/zoomed window; done/idle = plain (green name, gray row). A selected row keeps its state colour (old name `attention_flash` accepted) |
| `zoom_on_select` | `true` | | Zoom the selected session's window automatically (250 ms debounce); Z unzooms until the selection changes |
| `zoom_scale` | `0.8` | | Zoomed window size as a fraction of the terminal area |
| `max_terminals` | `0` | | Max sessions; 0 = automatic (rows the manager shows at `manager_font_min`) |
| `min_cell_width` | `360` | | Dock mode: narrowest cell before the grid adds a row instead of a column |
| `gap` | `8` | | Gap (px) between tiled windows |
| `manager_width` | `520` | | Manager column width in dock-off mode |
| `manager_font_max` / `manager_font_min` | `16` / `9` | | Font range the dock-mode manager fits all sessions into |
| `working_color_256` | `37` | | Busy-row background (xterm-256 index; 37 = #00afaf teal) |
| `blocked_color_256` | `208` | | Blocked-row background (xterm-256 index; 208 = #ff8700 orange) |
| `blocked_outline_rgb` | `"255 135 0"` | | Outline colour of blocked sessions' windows (replaces `attention_outline_rgb`, no longer read) |
| `working_outline_rgb` | `"0 175 175"` | | Outline colour of the selected/zoomed window while its session is busy |
| `sort_sessions` | `"name"` | | Manager row order. `name`: alphabetical by display name, case-insensitive and natural (`dev-2` before `dev-10`), ties by herdr workspace id; re-sorted after an `R` rename and as sessions come and go, the selection stays on the same session. `herdr`: herdr's own workspace order (creation) |
| `wheel_select` | `"front"` | | Mouse wheel over the manager list. `front`: moves the selection only while the manager is the key window (checked with one read-only osascript, cached 1 s); `always`: always (before 0.6.36); `off`: never |
| `outline` | `true` | `HERD_NO_OUTLINE=1` disables | Outline around the selected session's window |
| `offer_worktree_removal_on_kill` | `true` | | After `K` / `herd kill`, offer to remove the killed session's linked git worktree (see *Worktree removal after a kill*) |
| `outline_rgb` | `"255 255 255"` | `HERD_OUTLINE_RGB` | Selection outline colour (white) |
| `outline_px` | `6` | `HERD_OUTLINE_PX` | Outline thickness |
| `outline_radius` | `16` (10 before macOS 26) | `HERD_OUTLINE_RADIUS` | Outline corner radius |

The `HERD_TEST_*` variables are headless test hooks. `HERD_MGR_SEL` and `HERD_MGR_HELP` are internal
state carried across manager reloads. None of them are settings.

### Manager keys

Sessions are listed alphabetically (natural, case-insensitive; config `sort_sessions`). Commands are uppercase on purpose; lowercase letters do nothing except `j`/`k`, plus `?` for the help overlay. The manager has no header or permanent hints: just the session list, a divider and one broadcast/status line. In dock mode its window gets the largest font up to 16 that fits every session on one line.

| Key | Action |
|---|---|
| `↑`/`↓`, `j`/`k`, wheel | Move the selection. The wheel moves it only while the manager is the key window (Terminal frontmost, manager its front window), so scrolling over it while you work elsewhere changes nothing (config `wheel_select`) |
| paste / dictation | Text pasted into the manager (⌘V, Wispr Flow and other dictation apps, which paste) is typed into the **selected** session as one block, exactly as pasted but without a trailing Enter (same as `herd paste`); the status line shows `pasted N chars into <session>`. A paste is never read as command keys. In the `R` field it is inserted (newlines dropped); at the `A` prompt it is ignored. Detected by bracketed paste, with a fallback for any 3+ characters arriving within 10 ms of each other (2 such characters are ignored) |
| click | Select a session |
| `O` | Toggle: open the session's window (tiled, without activating Terminal; the manager keeps focus), or, if it has one, detach and close it (the session keeps running) |
| `N` | New session and window (also without activating Terminal) |
| `Z` | Zoom toggle: raise the selected window (without activating Terminal) and size it to ~80% of the grid area, centered. Retiles keep it zoomed; Z again, or Z on another session, unzooms |
| `R` | Rename the selected session: its row turns into a text field prefilled with the current name, shown selected (reverse video): the first character typed replaces the whole name, Backspace/Delete clear it, ←/→/Home/End deselect it and keep it for editing. Enter saves (Enter with no edit = unchanged), Esc cancels; while the field is open every key is text (no commands). The name becomes the session's display name everywhere herd shows it (manager row, window title, `herd ls`, commands that take a name) and sticks like `herd rename`. An empty name returns the session to its automatic name. Editing: ←/→, Home/End (Ctrl-A/E), Backspace/Delete, Ctrl-U/Ctrl-K |
| `K` | Kill the selected session (no prompt; a single deliberate press only: never from a paste, ignored if repeated within 0.5 s, as are `O`, `Q` and `A`). If the session was in a linked git worktree, the bottom line then offers to remove that worktree (see *Worktree removal after a kill*) |
| `A` | Kill **all** sessions (asks: type `y` and Enter; a paste never confirms) |
| `?` | Toggle the help overlay (Esc also closes it) |
| `H` | Toggle hide: hide all herd session windows (not the manager, not other apps' windows) to see what's under them; H again shows them and re-snaps every herd window to its assigned rect, even one you moved by hand or dragged to another display (zoom kept). O/N/Z unhide first |
| `F` | Focus toggle for the whole herd group (manager + every herd-tracked Terminal window, never other Terminal windows). First press: raises them all above other apps, manager frontmost with keyboard focus. Second press: re-activates every app that was in front of the group, in their original order, so the original top app is on top again and their windows cover the group (log: `~/.cache/herd/focus.log`). Nothing is minimized or hidden; click the manager to get it back. The outline hides while the group is behind |
| `Q` | Quit the manager (sessions keep running) |
| click `> click for broadcast` (bottom line) | Live broadcast: every keystroke goes to all sessions with an open window (drive vi in all of them at once); nothing is echoed |
| click the list | End live broadcast (`(click list to end)` in yellow at the right of the bottom line) |

The manager reloads itself when `bin/herd` changes, keeping the selection.

Colours: blocked = orange, busy = teal, done/idle = plain; there is no blue and no red. The selected row is
marked by an underline across all of the row's text (padding included) and keeps its state colour (a selected done/idle row
is drawn in the default text colour so its underline is white; on blocked/busy rows the underline follows the dark text colour, because Terminal.app cannot colour an underline separately). The selected (or
zoomed) session's own Terminal window gets a 6px white outline; if that session is blocked its window shows the
orange outline, if busy the teal one, with the white selection ring just outside it (a zoomed window always has
an outline). Other blocked windows keep their orange outline. The outlines are drawn hugging the window's rounded corners (16pt on macOS 26, 10pt before;
override with `HERD_OUTLINE_PX`, `HERD_OUTLINE_RADIUS`, `HERD_OUTLINE_RGB`), drawn by a tiny helper
(`helper/herd-outline.swift`, compiled with `swiftc` into `~/.cache/herd` on first use; skipped if
swiftc isn't available). It's a borderless, click-through, non-activating overlay at the normal window level, kept directly
above the selected Terminal window (apps in front of that window also cover the outline). Selecting a
session also raises its window within Terminal (behind the manager) without stealing focus. It needs
no Accessibility permission. It follows the window's bounds about once a second, hides
when that window isn't on screen (another Space, minimized, under a fullscreen app), and exits with the
manager. Set `HERD_NO_OUTLINE=1` to disable it.

## Worktree removal after a kill

When `K` in the manager or `herd kill <name>` closes a session, herd looks at that session's live working
directory (herdr `foreground_cwd`, else `cwd`, read just before the kill). If it is inside a **linked** git
worktree (`--git-dir` differs from `--git-common-dir`, so never a main checkout) that still exists and is
registered, herd checks it for pending work and asks whether to remove the worktree directory. Sessions
outside a linked worktree, and worktrees already removed, behave exactly as before. Config
`offer_worktree_removal_on_kill` (default `true`) turns this off.

- The session is killed **first**, then the check runs, so the agent in it has stopped writing before the
  worktree is inspected and removed.
- No offer (a status note instead) when another live session is still in the same worktree, or when the
  worktree is locked.
- **Clean**: no uncommitted or untracked changes (`git status --porcelain`; ignored files don't count), no
  unpushed commits, not a detached HEAD without a branch or tag. The prompt is
  `killed <name>. Remove worktree <path> (branch X)? [Y/n]`: **Enter** or `y` removes it, `n` or Esc keeps it.
- **Unpushed commits**: with an upstream, commits ahead of it; without one, commits not in `origin/main`
  (or `origin/master` / `origin/HEAD`). With no remote at all, commits on a local branch are not pending,
  because the branch is kept.
- **Pending work**: the prompt lists it and defaults to keeping the worktree:
  `… has pending work: 2 changed files, 1 untracked file; 1 commit not pushed to origin/x. Remove it anyway? [y/N]`.
  If there are uncommitted/untracked files (or a detached HEAD no branch or tag holds), answering `y` asks a
  second time, again defaulting to keep, and only a second `y` runs `git worktree remove --force`.
  Unpushed commits alone need no `--force`, so one `y` removes the worktree directory.
- Removal is `git worktree remove [--force] <path>` followed by `git worktree prune`. The **branch is never
  deleted**.
- Keys: one-key answers (`y` / `n` / Enter); a paste or key burst is ignored and can never answer.
- Manager only (0.6.38): the bottom line shows just the question, no path or branch: `Remove worktree? (Y/n)`
  when clean, `Pending changes. Remove worktree? (y/N)` when there is pending work, and
  `Really force remove? (y/N)` for the second confirmation. Afterwards it shows `Worktree removed`,
  `Worktree kept`, `Worktree in use, kept` or `Worktree locked, kept`. The path and the pending-work details
  are written to `~/.cache/herd/focus.log`. `herd kill` keeps the detailed prompts below.
- `herd kill` without a terminal (scripts, agents) never removes a worktree; it prints
  `worktree <path> (branch X) kept (clean); remove it with: git worktree remove <path>`.
- `herd killall` is unchanged and never offers removal.

## Session names

Names follow each session's working directory automatically. The manager updates on herdr's events, and because herdr sends none for a shell `cd` or an in-place `git checkout`, it also rechecks every session's cwd in the background every 3 s (config `cwd_refresh_s`, one `herdr pane list`; the repo/branch detail every 5th time, ~15 s). A row is redrawn only when something changed:

- In a linked git worktree whose branch (or folder) carries an issue number: `<prefix>-<issue>`,
  e.g. `bh-6` for BlackHole issue 6. The prefix is a 2-4 letter abbreviation of the repo name
  (origin remote name, else the main worktree folder); override it in `~/.config/herd/prefixes.json`
  (`{"MyRepo": "mr"}`).
- Everything else: `dev-<N>` (lowest free number). A dev-N name stays stable; it isn't renumbered.
- Manual names (`herd new <name>`, `herd rename`, `R` in the manager) stick until `herd rename --auto <name>`
  (or `R` with an empty name). A name is the session's herdr workspace label, so herdr itself keeps it
  across manager restarts; `~/.config/herd/names.json` (keyed by herdr workspace id) only marks it manual
  so automatic naming leaves it alone. Names can contain spaces but not quotes, `$`, `` ` ``, backslashes
  or control characters (max 120 characters).

The detail line in the manager (and the CWD column of `herd ls`) shows `<repo>/<branch>` inside git
(main repo folder name, also for worktrees; short hash when detached), else the cwd with `~`.
Commands that take a name also accept a unique prefix; quote names with spaces.

A Terminal window counts as a session's window only if it actually runs that session's attach
(`herd attach <workspace id>` / `herdr terminal attach <terminal id>` on the window's tty). `herd open`
(and the manager's O/N) adopts an unrecorded window titled with the session's name only after that check,
so a leftover plain shell with the same title is never taken over: a fresh attached window opens instead.
A record whose window turns out to be a plain shell (checked on open/detach/kill and every 30 s by the
manager) is dropped; that window is left alone (never closed) and can be closed by hand.

## Tiling

- The manager is a 520px column at the left of the display; session windows share the rest in an even
  grid (1 full, 2–3 columns, 2×2, then 3 columns; a partial last row widens to fill).
- **Only windows herd created are ever moved or closed.** They're tracked by Terminal window id in
  `~/.config/herd/windows.json`; other Terminal windows are never touched.
- Spaces: herd sets window bounds only and can't move windows between Spaces. A herd window on another
  Space but the same display still takes a grid slot. Using herd on its own Space works best.
- Tip: disable *System Settings → Desktop & Dock → "When switching to an application, switch to a Space
  with open windows for the application"* if clicking herd windows keeps jumping Spaces.

## Copy and paste

- Each window runs `herdr terminal attach`, which by default turns on mouse reporting, so Terminal's
  drag-select doesn't work. Set `[ui] mouse_capture = false` in `~/.config/herdr/config.toml` (the
  installer offers this), then reopen windows. Option-drag (rectangular selection) works either way.
- herdr's renderer pads every row with spaces, so a normal drag-select copy has full-width lines (extra
  blank lines when pasted into a terminal). Run `herd cleanclip` after ⌘C, or use Option-drag.
- `herd copy <name>` copies a session's whole retained scrollback cleanly.

## Scripting and agents

Sessions are addressable by name through herdr:

```sh
P=$(herd id mr-42)
herdr pane read "$P" --source recent --lines 50   # read output
herdr pane run "$P" 'make test'                   # type a command + Enter
herdr pane send-text "$P" 'partial'               # type without Enter
herdr pane send-keys "$P" ctrl+c                  # send keys
```

## Troubleshooting

- **Nothing happens on click / "not allowed to send keystrokes"**: allow the app under *System Settings →
  Privacy & Security → Automation → Terminal*.
- **Keys go to a session instead of the manager**: the session window has focus (after O or a
  Dock click). Click the manager window.
- **Windows didn't re-fit**: run `herd tile`.
- **Closed window left a stale slot**: `herd tile` prunes ids of windows that no longer exist.
- **herdr errors**: check `herdr status` and that the herdr server is running.

## Contributing

Issues and pull requests are welcome. `bin/herd` is a single stdlib-only Python file. The manager has
headless test hooks (`HERD_TEST_SANDBOX` and friends, documented at the top of `bin/herd`) so you can
drive it in a pty without touching real sessions or windows. Please run `shellcheck` on the scripts
`python3 -m py_compile bin/herd`, and `python3 -m unittest discover -s tests -v` before sending changes.

## License

MIT © 2026 Edward Archibald
