# tab-keeper

Saves your **iTerm2 windows, tabs and panes with the Claude Code session running in each one**, and reopens them later with every session resumed in its own pane. After iTerm2 crashes or the Mac restarts, it reopens the Claude sessions whose pane is gone, even if you never took a snapshot.

- **Version:** see [CHANGELOG](CHANGELOG.md) · **Requires:** macOS, iTerm2 and `python3` (standard library only). The hooks run anywhere and do nothing outside iTerm2.
- **Languages:** the skill is in English; the CLI messages are English by default and pt-BR on request (`--lang pt-BR` or `CAPYBARA_LANG=pt-BR`); the documentation is in English ([README.pt-BR.md](README.pt-BR.md) is the Portuguese counterpart).

## Why

With many tabs, each one running a Claude session on a different task, a crash or a restart throws away the map of which session lived where. iTerm2 can save the window geometry, and it restores what was on screen, but it does not know which Claude session ran in each pane, so you go back to `claude --resume` and a list of hundreds of sessions.

## Install

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install tab-keeper@capybara-toolbox
```

Restart Claude Code. The plugin registers two hooks by itself (`SessionStart` and `SessionEnd`). Sessions that were already open are not in the registry until they restart, but a snapshot still finds most of them by the tab title.

Without the plugin system, run `./install.sh tab-keeper` from a clone and add the two hooks to `settings.json` yourself, pointing at the copied script:

```json
"hooks": {
  "SessionStart": [{ "hooks": [{ "type": "command", "command": "python3 -I ~/.claude/skills/tab-keeper/scripts/tab_keeper.py hook start", "timeout": 5 }] }],
  "SessionEnd": [{ "hooks": [{ "type": "command", "command": "python3 -I ~/.claude/skills/tab-keeper/scripts/tab_keeper.py hook end", "timeout": 5 }] }]
}
```

## Use

Ask Claude in plain language (*"save my tabs"*, *"iTerm crashed, reopen my sessions"*), call `/tab-keeper:tab-keeper`, or run the script:

```bash
S=plugins/tab-keeper/skills/tab-keeper/scripts/tab_keeper.py
python3 -I $S status                      # iTerm2, the registry, the snapshots, what is wrong
python3 -I $S snapshot --name friday      # save every window, tab and pane now
python3 -I $S list                        # the snapshots, and the Claude sessions to recover
python3 -I $S restore friday              # print the plan, open nothing
python3 -I $S restore friday --yes        # open it
python3 -I $S recover --yes               # reopen the Claude sessions whose pane is gone
python3 -I $S restore --only 1.2 --yes    # only tab 2 of window 1, numbers from the plan
python3 -I $S forget --orphans            # stop offering sessions whose pane is gone
```

A plan looks like this:

```text
Plan from 2026-11-12_155303_friday:
Window 1
  Tab 1.1
    1.1.1  ~/projects/api  claude --resume 0ec28b5d-7417-4df2-88da-4d3ee816a6a9  "Sprint planning"
    1.1.2  ~/projects/api
          was running: npm (not restarted)
Splits are approximate: iTerm2 does not tell AppleScript how the panes are arranged.
Nothing was opened. Run again with --yes to open 1 window(s), 1 tab(s) and 2 pane(s).
```

## How it works

- **The registry.** On `SessionStart` the hook reads `ITERM_SESSION_ID`, which iTerm2 sets in every pane and Claude Code inherits, and writes `<claude config dir>/tab-keeper/live/<pane id>.json` with the Claude session id and its directory. On `SessionEnd`, a deliberate end (`/exit`, `/clear`, logout) removes the file; any other end (the pane or iTerm2 closing) keeps it, marked as ended. Entries whose pane no longer exists are what `recover` offers. A session resumed in another pane moves its entry, and entries untouched for 30 days are pruned.
- **Snapshots.** `snapshot` asks iTerm2 through AppleScript (`osascript`) for every window, tab and pane: directory, profile, size, the program in front (its name only: a command line can carry a password, so it is never saved). Each pane is joined with the registry, then with a `claude --resume <id>` in its command line, and finally with the transcript in that project whose current title is the tab's title, else one that had that title before (a title set from outside the session, such as housekeeping's `handoff write --title`, changes the transcript and not the open tab). The last one is a guess and the plan says so. Snapshots go to `<claude config dir>/tab-keeper/snapshots/`.
- **Restoring.** The plan is printed first and nothing opens without `--yes`. Then a new window opens for each saved window, at the saved position, with its tabs and splits. Each pane gets `cd <dir>`, plus `claude --resume <id>` where Claude was running. Paths and ids reach AppleScript as arguments, never as script text, and reach the shell through `shlex.quote`; a session id must be a UUID, and a directory whose name has a quote, a backslash or a control character gets no `cd` (some shells, such as fish, would read it differently).

## Limits

- **The split layout is approximate.** AppleScript lists the panes of a tab but not how they are split, so tab-keeper keeps their count, order and directories and guesses the arrangement from their sizes (side by side, stacked, or a grid).
- **Other programs are not restarted.** A server or a `tail -f` that was running is listed in the plan, by program name, for you to start by hand.
- **A Claude session started before the hook was active** is found only by its tab title. A tab still called "Claude Code" has no title to match.
- **Only iTerm2 on macOS.** Terminal.app, tmux sessions and other terminals are not supported.

## Develop

```bash
python3 -m unittest discover -s plugins/tab-keeper/tests   # osascript is faked; runs on any OS
python3 plugins/tab-keeper/tools/sync.py --check           # version, manifest, changelog
```
