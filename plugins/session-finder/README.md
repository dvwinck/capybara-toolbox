# session-finder

Finds **any Claude Code session, in any project, by words from its conversation and an approximate date**. A two-panel terminal browser in the spirit of Midnight Commander lists every session by day, shows everything the local files say about the selected one, lets you read the conversation, and resumes it with `claude --resume`. Claude can run the same search for you and answer with the resume command.

- **Version:** see [CHANGELOG](CHANGELOG.md) · **Requires:** `python3` 3.9 or later (standard library only, `curses` and `sqlite3`), macOS or Linux. No network.
- **Languages:** the skill is in English; the browser and the CLI messages are English by default and pt-BR on request (`--lang pt-BR` or `CAPYBARA_LANG=pt-BR`); the documentation is in English ([README.pt-BR.md](README.pt-BR.md) is the Portuguese counterpart).

## Why

What you remember about an old session is part of what was said and roughly when, not its id, its directory or its title. Claude Code's own picker (`/resume`, `claude --resume`) works per directory, searches titles, and does not list sessions started with `claude -p` or the SDK. session-finder searches the conversation text of every session of every project at once.

## Install

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install session-finder@capybara-toolbox
```

Restart Claude Code. Asking Claude (*"find the session where we discussed X"*) works from then on. The browser is a full-screen terminal program, so it runs in a normal terminal, not inside Claude Code; ask Claude to install it (*"install the session browser"*), or run the script yourself:

```bash
python3 -I <the plugin's skills/session-finder/scripts>/session_finder.py install
```

`install` copies the script to `<claude config dir>/session-finder/session_finder.py` (the plugin's own folder changes on every update) and writes the launcher `~/.local/bin/session-finder` (`--bin-dir DIR` for another folder). If that folder is not on your `PATH`, it prints the line to add to your shell profile, for example `export PATH=/home/you/.local/bin:"$PATH"`. A file at the launcher's path that session-finder did not write is never replaced (exit `2`). After a plugin update, run `install` again: `status` tells you when the copy is older than the plugin.

Without the plugin system, run `./install.sh session-finder` from a clone, then `python3 -I ~/.claude/skills/session-finder/scripts/session_finder.py install`.

## Use

Ask Claude in plain language (*"which session changed the CPI last week?"*), call `/session-finder:session-finder`, or open the browser in a terminal:

```bash
session-finder                        # the browser
session-finder --query 'cpi @nov'     # the browser, with a search already typed
```

The same script has commands that print instead (with the launcher installed, `session-finder <command>`):

```bash
S=plugins/session-finder/skills/session-finder/scripts/session_finder.py
python3 -I $S search cpi status @nov            # date, repository and title per session, then the snippet
python3 -I $S search cpi --json --limit 5       # the same as JSON (what the skill reads)
python3 -I $S search '"status history"'         # a phrase: the shell must leave the double quotes in
python3 -I $S search migrate --order relevance  # best match first instead of newest first
python3 -I $S show 95cdaf47                     # every field of one session (a UUID or a prefix of 8 or more)
python3 -I $S index                             # bring the index up to date now (--rebuild: from nothing)
python3 -I $S status                            # the launcher, the installed copy and the index
```

Every command takes `--lang en|pt-BR` and `--claude-dir DIR` (default: `CLAUDE_CONFIG_DIR`, else `~/.claude`); a directory that does not exist is a usage error for the browser, `search`, `show`, `index` and `install`, never created. `search` returns 20 sessions unless `--limit N` says otherwise, and `--all` includes the hidden ones (below).

### The screen

```text
/ cpi status @nov                          │ Detail
-- Wed 26/11 ──────────────────────────────│ Title        CPI status history (named by you)
 14:02  api  CPI status history  ●         │ Id           95cdaf47-…
    …only user and the CPI returns the…    │ Running      yes, pid 4242, interactive, in ~/projects/api
-- Mon 17/11 ──────────────────────────────│ Directory    ~/projects/api
 09:40  web  Integrations returned         │ Branch       fix-cpi-status
    …integracoes que sao devolvidas…       │ Period       2026-11-26 14:02 -> 2026-11-26 16:40 (2h 38m)
                                           │ Prompts      23
                                                                       2 sessions  by time
```

- **Left, the list:** every session, newest first, under a header for each day, with no cap on how many. A row is the time, the repository (the last part of its directory), the title and its markers; when searching, a second row shows the best snippet with the match highlighted. With words in the query, a session sits on the day and time of the message that matched, so a session resumed later is still found under the month of the conversation.
- **Markers:** `●` open now, `sdk` started by the SDK, `↪` continued in another session, `✝` its directory is gone, `⌫` known only from the prompt history.
- **Right, the detail:** every field the local files hold: title and where it came from (your `/rename`, the agent name, the generated title or the first prompt), id, whether it is open now (yes with the pid, kind, directory and since when; no; or unknown when its process cannot be checked), directory and other directories visited, branch, first and last activity with the duration, the session's handoff note (below), prompts, replies, subagents, Claude Code version, entrypoint, permission mode, cost and lines changed, files edited, pull requests, published artifacts, the session it continued in, tools used, first and last prompt.
- **The handoff note:** when the session saved a note with housekeeping's handoff (the tool printed `note saved to <path>`, pt-BR `nota gravada em <path>`, in its conversation), the detail shows that note's file name, its `Status` row and the items of its "What was done" section (pt-BR "O que foi feito"), up to 12. With several notes it shows the newest that still exists and says how many are older; a note that was deleted is marked gone. The note is only read, from the path the transcript recorded.
- **The status line:** indexing progress, notices, the number of sessions and the order; the line under it lists the main keys.
- Below 80x24 only one panel is drawn, at full width, and `Tab` switches between them. Colours use the terminal's basic eight and `NO_COLOR` turns them off.

### Keys

| In the list | |
| --- | --- |
| `↑` `↓` `j` `k`, `PgUp` `PgDn`, `Home` `End` | move (in the detail panel, scroll it) |
| `/` | edit the search; the list follows after a short pause, `Enter` searches at once, `Esc` or `Tab` leaves the line, `Ctrl-U` clears it |
| `Enter` or `F3` | read the conversation |
| `F5` or `r` | resume the session |
| `y` | copy the resume command (`cd -- <dir> && claude --resume <id>`) |
| `F2` | order by time or by relevance |
| `a` | show or hide the hidden sessions: empty ones (only a title) and background sessions running now |
| `Tab` | move between the list and the detail panel |
| `q` (outside the search line) or `F10` | quit |

| In the conversation | |
| --- | --- |
| `↑` `↓` `j` `k`, `PgUp` `PgDn` | move |
| `g` `G` (or `Home` `End`) | top, end |
| `n` `N` | next and previous match |
| `/` | search inside the conversation (`Enter` to apply, `Esc` to cancel) |
| `Enter` or `F3` | open or close a tool call (its input and the start of its result) |
| `t` | show or hide Claude's thinking |
| `F5` or `r` | resume the session |
| `q`, `Esc` or `F10` | back to the list, with the same selection |

The conversation opens at the message that matched, with the search words highlighted. Each message has a header (`You`, `Claude`), tool calls are folded to one line, and thinking is hidden until `t`. In a dialog, `←` `→` or `Tab` choose a button, `Enter` confirms and `Esc` or `q` cancels.

### Resuming

`F5` leaves the browser, changes to the session's directory and replaces itself with `claude --resume <id>`: the terminal becomes the Claude session, and when it ends you are back in your shell. It asks first when:

- **the session is open now** somewhere else (pid, directory, since when): Cancel, Fork (`--fork-session`, a new session from this one) or Resume anyway. The same question comes when the session is registered as open but its process cannot be checked;
- **its directory is gone:** Cancel or resume from the directory you started the browser in, which then applies that directory's settings and hooks;
- **`claude` is not on your `PATH`:** the command is shown and copied to the clipboard, nothing runs.

A session known only from the prompt history has no transcript and cannot be resumed or read.

### The search language

| Form | Meaning |
| --- | --- |
| `cpi status` | each word somewhere in the session, not necessarily in the same message; case and accents are ignored (`integracao` finds `integração`) and each word also matches as a prefix |
| `"status history"` | the phrase |
| a word with no match | widened to similar words in the index (one letter off, two from 8 letters on, words of 4 letters or more); the detail panel says `also: <words>` |
| `repo:api` | the session's directory or project folder contains `api` |
| `branch:fix-cpi` | one of the session's branches contains `fix-cpi` |
| `is:running`, `is:sdk`, `has:pr` | open now, started by the SDK, has a pull request |

**Dates** start with `@`, in English or Portuguese; with words, the matching message must fall in the range, and with a date alone the session's activity must overlap it. Only the last date of a query counts, and day comes before month in both languages.

| Date | Meaning |
| --- | --- |
| `@today`, `@hoje`, `@yesterday`, `@ontem` | that day |
| `@7d`, `@2w`, `@3m` | the last 7 days, 2 weeks, 3 months of 30 days, up to now |
| `@nov`, `@november`, `@novembro`, `@2026-11` | a month; without a year, the latest one that has started |
| `@26/11`, `@26/11/2026`, `@2026-11-26` | a day; without a year, the latest one that has started |
| `@10/11..20/11`, `@nov..jan`, `@2026-10..2026-11` | from the start of the first to the end of the second; a range written backwards is not a date, except two yearless months or days across New Year (`@nov..jan`, `@20/12..10/01`) |

A date that cannot be read is reported (`not a date: @31/02`) and ignored. `F2` (or `--order relevance`) puts the sessions whose single message matched the most words first, then the best ranked.

### Exit codes

| Command | 0 | 1 | 2 |
| --- | --- | --- | --- |
| the browser (130 after `Ctrl-C`) | quit, or resumed | the resume could not start (the command and the reason are printed) | no terminal, or a usage error |
| `search` | sessions found | nothing found | a usage error, or the index or a folder cannot be read or written |
| `show` | found | no session with that id | ambiguous (the keys are listed), or a usage error |
| `index` | done | another session-finder is updating the index | a usage error, or the index or a folder cannot be read or written |
| `status` | the launcher and the copy are installed and current (a launcher folder missing from `PATH` only prints advice) | the launcher or the copy is missing, is not session-finder's, has no readable version, or the copy is older than the plugin | an error |
| `install`, `uninstall`, `purge` | done | | an error, or a foreign file at the launcher's path |

## What is indexed, and where

- **The index** is `<claude config dir>/session-finder/index.sqlite` (folder `0700`, file `0600`), one per Claude config directory. **It holds a copy of your conversation text**, secrets you pasted included, so it stays private and local. `purge` deletes it; any run rebuilds it.
- **What goes in:** each prompt you typed, each text Claude answered, and each tool call as one line with its name and a short summary of its input (the Bash command, the file path), because commands are memorable. **Not indexed:** thinking, tool results, attachments, meta records and subagent transcripts. Prompts from `<claude config dir>/history.jsonl` whose session no longer has a transcript are indexed too, as history-only sessions; a bash-mode line there (`!command`) is indexed as a tool line.
- **Freshness:** every run looks at the transcripts first. A file that only grew is read from where indexing stopped; one that was rewritten is read again; one Claude Code deleted is removed from the index, so the index never outlives the transcripts. A line still being written is left for the next run. The browser opens at once on the index it has and shows `indexing N/M` while it catches up; the first run indexes everything. Two instances at once are fine: one updates, the other reads (a `search` then says on stderr that another one is updating the index).
- **A damaged index, or one from another version,** is rebuilt with a notice, whether the damage shows when it opens or later, in an update or a search; damage found again in the same run is an error.
- session-finder never writes to Claude Code's data, never opens `sessions/*.key` or a socket, and never uses the network. Everything a transcript says is treated as data: control and bidirectional characters are replaced before display or JSON output, and lengths are capped.
- **What reaches Claude** through the skill is `search --json`: per session the title, id, directory, branch, last activity, whether it is open, the resume command, and a snippet of at most 200 characters from your prompt or Claude's answer. The snippet only ever comes from a prompt or an answer, never from a tool line (a command, a path, a bash-mode `!` line of the prompt history): when only one of those matched, it is `null` and Claude tells you to open the session in the browser. The skill never runs `show` or the text output.

## Limits

- **Local transcripts only.** Sessions on claude.ai or in the cloud are not seen, and a session whose transcript Claude Code has deleted is known only by its prompts in `history.jsonl`, if at all.
- **The transcript format is internal and undocumented.** It was checked with Claude Code 2.1.334; unknown records are ignored and a field that cannot be found is left out, so a newer version may show less until this plugin is updated.
- **Without FTS5** in your Python's SQLite, search works on a plain scan: slower, relevance counts only the words matched, typos are not widened, and the status line says so.
- **Two Pythons that disagree on FTS5** (one SQLite has it, the other does not) and share one Claude config directory rebuild each other's index on every switch: run session-finder with one of them.
- **Not in 0.1.0:** expandable rows in the detail panel (the files, commits and prompts of a session, and opening a handoff note) and `F4` to open a file in your editor. The conversation is rendered whole when it opens, so a very long session takes a moment; each message is cut at 20,000 characters. Subagent conversations are not opened.
- **One launcher serves one Claude config directory.** Running `install` with another `CLAUDE_CONFIG_DIR` points the launcher at that directory's copy; `--claude-dir DIR` reads any directory.
- The clipboard needs `pbcopy`, `wl-copy` or `xclip`; without one, `y` shows the command instead. Windows is not supported (no `curses`).

## Uninstall

```bash
session-finder uninstall            # the launcher (only one session-finder wrote) and the copy
session-finder uninstall --purge    # the same, and the index
```

Then `/plugin uninstall session-finder@capybara-toolbox` inside Claude Code. Claude Code's own data is never touched.

## Develop

```bash
python3 -m unittest discover -s plugins/session-finder/tests   # no real claude, ps or exec runs
python3 plugins/session-finder/tools/sync.py --check           # version, manifest, changelog
```

The `curses` layer is checked by hand in a real terminal (light and dark themes, 80x24 and wide), like the ar-board panel's JavaScript.

### Try it from a clone

In iTerm2 or Terminal.app, not inside Claude Code (the browser takes the whole screen):

```bash
S=plugins/session-finder/skills/session-finder/scripts/session_finder.py
python3 -I $S                    # the browser straight from the clone; the first run indexes everything
python3 -I $S install            # then `session-finder` from any folder
session-finder status
claude --plugin-dir plugins/session-finder   # the skill, before the plugin is in the catalog
```

What to check by hand before a release:

- **Search:** `/`, a few words you remember and a rough date (`cpi status @nov`); the list follows as you type, `F2` switches the order.
- **Read:** `Enter` opens the conversation at the match; `n`/`N`, `t`, `Enter` on a tool call, `q` back to the same selection.
- **Resume:** `F5` leaves the browser and starts `claude --resume` in the session's own directory; on a session open elsewhere it asks first. `y` copies the command.
- **The screen:** a light and a dark theme, a small window (80x24) and a wide one; nothing overlaps or breaks.
- **A long session:** open the largest transcript (`ls -S ~/.claude/projects/*/*.jsonl | head -1`; the file name is the session id, `show <id>` gives its title to search for) and see how long it takes.

`session-finder uninstall --purge` removes the launcher, the copy and the index afterwards.
