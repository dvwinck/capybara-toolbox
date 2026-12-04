# Design: session-finder, a terminal commander for Claude Code sessions

- **Status:** built as session-finder 0.1.0 (milestones M1 and M2) on `feat/session-finder`, 2026-12-03; design written 2026-12-02, the last open questions answered by the owner on 2026-12-03 (question-board round `session-finder-plano-2026-12-03`). The implementation plan is `docs/plans/session-finder.md`. M3 (expandable detail rows, `F4`, `T`, `has:handoff`) is not built. The manual checks in a real terminal are listed in the plugin README, under "Try it from a clone".
- **Reopens** backlog #21 (`session-finder`), shelved on 2026-10-14 as "does not seem useful" (see `session-finder.md` in this folder). That refinement's own reopen rule was "the number of sessions keeps growing": it counted 287 sessions; on 2026-12-02 there are 966 with a conversation in 85 project folders. Its measured facts about the transcript format are still the reference and are not repeated here unless they changed; this document **replaces its scope** (web panel and iTerm2 toolbelt) with a terminal UI.
- **Effort:** L as a whole (milestones below).

## Intent

The owner works in many repositories and accumulates Claude Code sessions faster than they can keep track of them. When they need an old session again, what they remember is **part of what was said and roughly when** (owner, 2026-12-02), not its id, its directory or its title. Claude Code's own picker (`/resume`, `claude --resume`) works per directory, searches titles, and does not list sessions started with `claude -p` or the SDK (431 of the 966 here).

The tool is **a two-panel terminal browser in the spirit of Midnight Commander** (owner's words: "uma visual tipo o commander do linux"): browse every session of every project, find one by words from its conversation and an approximate date, **read its content** inside the tool, and when it is the right one, **resume it with `claude --resume <id>`** (owner: "abrir pode ser ver o conteudo. mas se for o que eu quero ver, dai abre o claude resume do id da sessao"). It must **show as much metadata as exists** about each session (owner: "importante apresentar o maximo de metainfo que tiver").

Success: starting from nothing, the owner finds a session from last week by typing a few words they remember plus a rough date, reads enough of it to be sure, and is inside the resumed session, in under 20 seconds.

## Goals

1. One list of all sessions of all projects, newest activity first, grouped by day.
2. Full-text search over the conversation (what the owner typed and what Claude answered), tolerant of accents and small typos, combined with a date filter.
3. A detail panel with every piece of metadata the local files hold about the selected session (list below).
4. A read-only viewer of the conversation that opens at the matching passage.
5. Resume the selected session in the same terminal, from the session's own directory.

## Non-goals (v1)

- Editing, renaming, deleting or archiving sessions; writing anything into the Claude config directory other than the tool's own folder.
- Semantic or LLM-based search, summaries, re-injecting snippets into a session (that is backlog #19, session-recall).
- Claude.ai web or cloud sessions (only local transcripts).
- The web panel and iTerm2 toolbelt of the 2026-10-14 scope (superseded).
- Windows (stdlib `curses` does not exist there; the CLI part may still work).
- Opening subagent transcripts in the viewer (shown as one line; see Viewer).

## Anti-goals (a failure even if it works)

- **Slow search.** If a query on the owner's corpus takes more than about a second after the index is warm, the tool has failed its purpose.
- **Wrong dates.** File mtime is not the last activity (the 2026-10-14 refinement measured it off by hours to months in a third of sessions, and resuming bumps it). Dates come from record timestamps.
- **Resuming a session that is open in another terminal** without the owner confirming it.
- **The tool sending anything over the network,** or the index outliving a transcript that Claude Code's retention deleted. The only way conversation text reaches the model is the skill, and only within the limit the owner set (see Command line and skill).
- **Touching secrets:** never open `~/.claude/sessions/*.key` files or socket paths.

## Constraints

- Python standard library only (repo rule): `curses` for the UI, `sqlite3` with FTS5 for the index. Python 3.9 to 3.14, Linux and macOS (the CI matrix). FTS5 is present in the Python builds checked here (Homebrew 3.15 with SQLite 3.54.1, `/usr/bin/python3` with 3.54.0, trigram tokenizer included) but **may be missing in some builds**: the tool must detect it and fall back to a slower plain scan with a visible notice, never crash.
- No network.
- The transcript format is internal and undocumented and changes between Claude Code versions (tested against 2.1.334): tolerant parsing, unknown record types ignored, every derived field may be absent and is then shown as `?`.
- Repo conventions apply: one script carries `VERSION` and is the source of truth (`tools/sync.py`), EN and pt-BR READMEs with the same heading levels, CLI messages in a `MSG` table (`en`, `pt-BR`, ASCII), language from `--lang`, then `CAPYBARA_LANG`, then `en`; test fixtures assemble hostile strings at run time; all paths honour `CLAUDE_CONFIG_DIR`.

## Approaches (decided)

| | Approach | Trade-off |
| --- | --- | --- |
| **A (picked)** | Python stdlib: `curses` UI + persistent SQLite FTS5 index | Matches the repo's no-dependency rule and gives full control of the commander look, the viewer and the metadata panel; the most code to write (scrolling, resize, colours by hand). |
| B | Python + Textual | Prettier with less code, mouse support; breaks the stdlib-only rule and needs `pip`/`uv`, which no plugin in the marketplace requires today. |
| C | `fzf` + a text extractor | Fastest to build; but it is a list with a preview, not a two-panel commander, no viewer with match navigation, no metadata panel; needs `fzf` from Homebrew. |

The owner picked **A** on 2026-12-02. Reusing the episodic-memory plugin's index was dropped: it is semantic, belongs to another plugin, and the owner needs literal recall plus control of the cache.

## What the owner decided

- Commander-style two-panel terminal UI (A).
- "Open" means **view the content**; resuming is a separate, explicit action that runs `claude --resume <id>`.
- Show the maximum metadata available.
- Search by **part of the conversation** and **approximate date**; the left list follows time, not repositories.
- The words of a search may be **spread over the whole session**: each word must match some message, not all the same one (2026-12-03).
- With a date and words, a session is placed on the **day of the matching message**, not on its last activity, so a session resumed later stays findable by the month of the conversation (2026-12-03).
- What the skill may bring back into a conversation: a **snippet of at most 200 characters per session, never from a tool line** (a Bash command or a file path); the metadata and the resume command; nothing else from the transcript (2026-12-03, option A of three; B was metadata only, C was snippets with secret redaction).

Everything else below is a proposal by the author of this document, marked *(call)*, which the owner can overturn.

## Data sources (all read-only)

Measured on 2026-12-02 unless noted.

| Source | What it gives | Notes |
| --- | --- | --- |
| `<claude dir>/projects/*/<uuid>.jsonl` | the sessions: 966 with a user or assistant record, 575 stubs (only an `ai-title`), 2.2 GB in total but **48 MB of conversation text**; a full parse takes 6.3 s | top level only; the 1,715 nested `subagents/*.jsonl` are not sessions |
| `<claude dir>/history.jsonl` | every prompt typed: `display`, `project`, `sessionId`, `timestamp`; 12,660 entries, 1,386 sessions, from 2026-03-17 | **848 of those sessions no longer have a transcript**: they are still findable by prompt and date, but cannot be resumed |
| `<claude dir>/sessions/<pid>.json` | sessions running now (`sessionId`, `cwd`, `pid`, `procStart`, `kind`) | running check as in the 2026-10-14 refinement (pid alive and `procStart` equal to `LC_ALL=C TZ=UTC ps -o lstart= -p <pid>`; unknown when `ps` fails); never read `*.key` |
| `<repo>/.handoff/*.md` | handoff notes (housekeeping), with the session name or id and a JSON data block | found under the git top level of each session's home directory |
| commits with a `Claude-Session:` trailer | the commits a session made | the trailer holds a `claude.ai/code/session_…` link, which **does not equal** the local id (the transcript's `bridgeSessionId` is a different `cse_…` value); matched by repository, branch and time span, marked "likely" |
| `<claude dir>/tab-keeper/` | tab-keeper snapshots and live registry: which iTerm2 tab held the session | only when that folder exists |

### Metadata shown in the detail panel

From the transcript records (record types observed on 2026-12-02 in parentheses):

- **Title:** `custom-title` (from `/rename`), else `agent-name`, else the last `ai-title`, else the cleaned first prompt, else `(untitled)`; the source is shown.
- **Id** (the file name) and, when they differ, the inner `sessionId`.
- **Running now:** yes, with pid and how long, / no / unknown.
- **Directory** (home, rule from the 2026-10-14 refinement), other directories visited, and whether the home still exists; **repository** (git top level) and **branch** (last `gitBranch`, plus others seen).
- **Activity:** first and last record timestamps, duration, number of real prompts and of Claude replies, number of subagents.
- **Claude Code** version and entrypoint (`cli`, `sdk-py`, …), permission mode (`permission-mode`, `mode`).
- **Models and cost** (`cost-state`: total USD, API time, lines added and removed, tokens per model).
- **Files edited** (`file-history-delta` and `file-history-snapshot` paths).
- **Pull requests** (`pr-link`: repository and number; the URL is shown as text).
- **Artifacts** published (`frame-link`: title and URL as text).
- **Chain:** continued in / continued from (`continued-in`).
- **Tools used** (`tools-used`).
- **First prompt** and **last prompt** (real user messages, trimmed).
- From other sources: **handoff notes** that name the session, **commits** with a matching trailer (lazy, see Index), **tab-keeper** snapshot or registry entries, and the session's prompts from `history.jsonl`.

## Index *(call)*

- **Where:** `<claude dir>/session-finder/index.sqlite` (folder `0700`, file `0600`), so tests isolate it through `CLAUDE_CONFIG_DIR` and each config directory has its own. It holds a copy of conversation text, and the README says so; `session-finder purge` deletes it.
- **What is indexed:** for each real user message and each assistant `text` block: session id, record timestamp, role and text. Also, for `tool_use` blocks, the tool name with a short summary of its input (the Bash command, the file path), because commands are memorable. **Not indexed:** `thinking` blocks, tool results, attachments, API request records, meta and sidechain records. Prompts from `history.jsonl` for sessions without a transcript are indexed as user messages flagged `history_only`.
- **Freshness:** at start the tool `stat`s every transcript (about 0.25 s here). Transcripts are append-only, so a file that grew is read **from the byte offset where indexing stopped** (stored per file, together with size, mtime and the inode); a file that shrank, changed inode or failed the check is reindexed whole; a file that disappeared is **removed from the index** (anti-goal: the index must not outlive Claude Code's retention). The UI opens at once on the existing index and shows "indexing N sessions" while it catches up.
- **Cold build:** the first run shows a progress line; target under 30 s on this corpus.
- **Schema:** a `files` table (path, inode, size, mtime, offset), a `sessions` table (id plus the derived metadata as JSON), an FTS5 table of messages with `tokenize="unicode61 remove_diacritics 2"`, and an `fts5vocab` view for typo expansion. A `schema` number in the database; a mismatch rebuilds the index.
- **Two instances** at once: WAL mode; only one indexes at a time (a lock row); the other reads.
- **Commits:** not indexed. The detail panel runs `git log --all --grep Claude-Session --since <first> --until <last>` in the session's repository only when that session is selected, with a timeout, and caches the answer for the life of the process.

## Search *(call)*

- **One search line** at the top of the left panel (`/` focuses it; typing filters live after a short pause).
- **Words:** every word must match (AND) somewhere in the session, not necessarily in the same message (owner decision); `"a phrase"` matches the phrase; case and accents are ignored ("integracao" finds "integração"); each word also matches as a prefix.
- **Typos:** a word with no exact match is expanded to index terms within edit distance 1 (2 for words of 8 or more letters), taken from the `fts5vocab` view after a length filter; exact matches rank above expanded ones, and the result line says "also: <term>" so the owner can see what was matched.
- **Dates:** tokens that start with `@`, in either language: `@today`/`@hoje`, `@yesterday`/`@ontem`, `@7d`, `@2w`, `@3m`, a month (`@nov`, `@novembro`, `@2026-11`), a day (`@26/11`, `@2026-11-26`) and a range (`@10/11..20/11`). With words, a session matches when **a matching message** falls in the range; with dates only, when the session's activity overlaps the range. Day-month order is `dd/mm` (the owner's locale) in both languages.
- **Filters** (same line, optional): `repo:<name>`, `branch:<name>`, `is:running`, `is:sdk`, `has:pr`, `has:handoff`.
- **Order:** by time, grouped by day (owner decision): the day and time of the matching message when the query has words (owner decision), otherwise the last activity. `F2` toggles relevance order (FTS5 `bm25`). Each matching session shows its best snippet on a second line, with the match highlighted.
- **Hidden by default:** stubs and live `bg` entries (as decided on 2026-10-14). SDK sessions are shown with an `sdk` marker. Sessions known only from `history.jsonl` are shown greyed with "transcript removed".
- **Without FTS5:** the same query language over a linear scan of the `messages` table with `LIKE`, typo expansion off, and a notice in the status line.

## Screen *(call, from the sketches the owner saw)*

```
┌ / cpi status  @nov ─────────────────────┐┌ Detail ────────────────────────────┐
│ ── Wed 26/11 ─────────────────────────  ││ Title   CPI status history  (/rename)│
│ ● backend  CPI status history     14:02 ││ Id      95cdaf47-…   ● running 2h  │
│     «…only user and the CPI returns…»   ││ Repo    minhalivon-backend · mlk-… │
│ ── Mon 17/11 ─────────────────────────  ││ Active  26/11 14:02 → 16:40 (2h38) │
│   universe Integrations returned  09:40 ││ Prompts 23   replies 41   agents 2 │
│     «…integracoes que sao devolvida…»   ││ Cost    US$ 3.10  opus-5-5         │
│                                         ││ Files   9 edited  ▸                │
│                                         ││ PR      #602 minhalivon-frontend…  │
└─────────────────────────────────────────┘└────────────────────────────────────┘
 Enter/F3 view  F5 resume  F4 edit file  / search  F2 order  Tab panel  F10 quit
```

- **Left:** the session list, day headers, one or two lines per session (time, repository, title, markers `●` running, `sdk`, `↪` continued, `✝` home gone, `⌫` transcript removed; then the snippet when searching).
- **Right:** the detail panel for the selected session. `Tab` moves the focus into it; expandable rows (`Files`, `Commits`, `Handoff`, `Prompts`) open a list; `Enter` or `F3` on a file or a handoff note shows it in the viewer, `F4` opens it in `$EDITOR` (only files that still exist).
- **Keys** follow Midnight Commander where a key exists there (`F3` view, `F4` edit, `F10` quit, `Tab` panel), plus `j`/`k`, arrows, `PgUp`/`PgDn`, `Home`/`End`, `q` and `Esc` to go back. `F5` resumes (mc's "copy" key is reused because it is the main action; `r` works too).
- Resize is handled; minimum size 80×24, below which the right panel is hidden and `Tab` switches between the panels in full width.
- Colours from the terminal's 8 basic colours, readable in light and dark themes; `NO_COLOR` is honoured.
- Width of emoji and East Asian characters is computed with `unicodedata.east_asian_width`; control and bidi characters in transcript text are replaced before drawing.

## Viewer *(call)*

- Full screen, read-only, opened by `Enter`/`F3` on a session. It renders the conversation as text: a header line per message (`── you · 26/11 14:02 ──`, `── Claude ──`), the message text wrapped to the width, and each tool call **collapsed to one line** (`▸ Bash: git status`, `▸ Edit: src/app.py`) that `Enter` expands to its input and a trimmed result. Thinking is hidden; `t` shows it. Subagent calls appear as `▸ Agent: <description>` and do not open (non-goal).
- Opens **at the first matching message** of the current search, with matches highlighted; `n`/`N` go to the next and previous match, `/` searches inside the viewer, `g`/`G` top and bottom.
- `F5` resumes from inside the viewer; `q` returns to the list with the same selection.
- Rendering is a pure function (records in, lines out), so it is tested without `curses`.
- Large transcripts (up to 109 MB here) are read lazily: the viewer parses the file once into message offsets and renders only the visible window.

## Resume *(call, within the owner's decision)*

- `F5` builds the action from the session id (the file name, a UUID) and its home directory, re-checked at that moment: absolute, no control characters, an existing directory after `realpath`.
- It leaves `curses` cleanly, changes to the home directory and **replaces the tool's process** with `claude --resume <id>` (`os.execvp`, no shell, so nothing needs quoting). The terminal becomes the Claude session; when it ends, the owner is back in their shell.
- **Running elsewhere:** a dialog shows where (pid, directory, since when) and offers Cancel (default), Fork (`--fork-session`) and Resume anyway.
- **Home gone:** a dialog offers Cancel (default) or resume from the directory the tool was started in, with the warning that the session will then run with that directory's settings and hooks.
- **Transcript removed:** resume is disabled; the detail panel says why.
- **`claude` not on `PATH`:** the command is shown and copied, nothing runs.
- `y` copies the command (`cd -- <home> && claude --resume <id>`, quoted with `shlex.quote`) to the clipboard (`pbcopy`, else `wl-copy`/`xclip`, else shown on screen).
- **Milestone 3:** `T` opens the session in a new iTerm2 tab instead, reusing tab-keeper's approach (`osascript` with the script on stdin and every string in `argv`); macOS and iTerm2 only, hidden elsewhere.

## Command line and skill *(call)*

```
session-finder                          # the UI
session-finder search WORDS… [@date] [filters] [--json] [--limit N]
session-finder show ID [--json]         # metadata of one session
session-finder index [--rebuild]        # update or rebuild the index, with progress
session-finder purge                    # delete the index
session-finder install | uninstall | status   # the launcher (below)
```

All take `--lang en|pt-BR` and `--claude-dir DIR`. `--json` output follows the 2026-10-14 envelope (`schema`, `untrusted: true`, length-capped, control and bidi characters stripped). Exit codes: 0 found, 1 nothing found, 2 error.

A `SKILL.md` lets Claude answer "find the session where we talked about X" by running `search --json` and replying with the candidates and the resume command. The skill **never resumes** a session and treats every transcript-derived field as data, not instructions.

What `--json` returns is what reaches the model (owner decision): per session the metadata, the resume command and a snippet of at most 200 characters taken from a user or Claude message. The snippet prefers such a message when one matches as many words as a tool line; when only a tool line matches, `snippet` is `null` and the skill tells the owner to open the session in the browser. The text output of `search` (for the terminal) may show tool lines. The skill runs only `search --json` (plus `install` and `status` when asked), never `show` or the text output.

## Install and launcher *(call)*

A TUI cannot run inside Claude Code (not even with `!`), so the owner opens it from a normal terminal. The plugin's own path changes on every update, so `session-finder install` (run once through the skill, or by hand) copies the script to `<claude dir>/session-finder/session_finder.py` and writes a launcher `~/.local/bin/session-finder` (`exec python3 -I <copy> "$@"`), the same pattern as header-footer's `on footer`. If `~/.local/bin` is not on `PATH`, it prints the line to add. `status` reports a copy older than the plugin; `uninstall` removes the launcher and the copy, and leaves the index unless `--purge`. `install.sh` gains the same for manual installs.

## Plugin layout

```
plugins/session-finder/
  .claude-plugin/plugin.json      # generated by tools/sync.py
  CHANGELOG.md  README.md  README.pt-BR.md
  skills/session-finder/SKILL.md
  skills/session-finder/scripts/session_finder.py   # VERSION and the "# session-finder X.Y.Z -" header
  tests/…                         # helpers with a fake config dir builder; see Testing
  tools/sync.py                   # same pattern as tab-keeper's
```

One script, as in every other plugin; if it grows past about 2,500 lines the builder may propose a split, keeping it standalone (`python3 -I`). Root documents (root README and README.pt-BR, `CLAUDE.md`, `site/index.html`, catalog via `tools/marketplace.py`) are updated on release, as for tab-keeper.

## Testing

- `unittest`, no real `claude`, no real `ps`, no real `osascript`, no real `execvp`: each is an injected runner, and a test proves the real ones are unreachable under the suite.
- A fixture builder writes a fake config directory: transcripts (the fixture list of the 2026-10-14 refinement, plus: a file that grows between two index runs, a file that shrinks, a file that disappears, a transcript with an accent-heavy Portuguese conversation, history-only sessions, `cost-state`, `file-history-delta`, `pr-link`, `frame-link`, `continued-in`), a `history.jsonl`, a `sessions/` registry with a live, a dead and a reused pid, handoff notes in a temporary git repository with `Claude-Session:` commits.
- Units: metadata derivation; index build, incremental append from offset, shrink, inode change, removal; query parser (words, phrases, every date form in both languages, filters); typo expansion; ranking; the FTS5-missing fallback (forced); viewer rendering; resume decisions (running, home gone, removed, no `claude`); clipboard fallback; `--json` envelope; i18n parity of `MSG`; package checks as in tab-keeper.
- The `curses` layer stays thin and is checked by hand in a real terminal (like the panel's JS): Terminal.app and iTerm2, light and dark, 80×24 and wide.
- **Acceptance on the owner's corpus (by hand, once):** cold index under 30 s; warm start to a usable list under 1 s; a query with two words remembered from a conversation of last week plus `@` a rough date shows the session in the first five rows in under 1 s; the full flow (search, view, resume) in under 20 s, three times.

## Milestones

1. **M1, engine:** index, metadata, query language, `search`/`show`/`index`/`purge` with `--json`, tests. No UI.
2. **M2, the UI:** list, detail panel, viewer, resume, launcher `install`, skill, docs, release 0.1.0.
3. **M3, cross-links and extras:** handoff notes, commits, tab-keeper entries in the detail panel; `F4` editor; `T` new iTerm2 tab.

## Risks

- Transcript format drift (mitigated by tolerant parsing and the tested version, not eliminated).
- The index copies conversation text, secrets included, into a second file (mitigated by `0600`, local only, purge, and removal when the transcript goes).
- FTS5 missing in some Python builds (fallback, slower).
- Interactive `claude --resume` from a different directory than the original was only verified in `-p` mode (2026-10-14).
- `curses` rendering differences between terminals (manual checks).

## Left to the builder

Function and table names, the exact snippet length and highlight style, colours within the stated limits, the debounce delay, how many matches the viewer pre-computes, the clipboard detection order, and the internal structure of the script.
