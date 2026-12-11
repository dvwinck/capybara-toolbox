# housekeeping

Small tools that keep a repository and a work session honest. One plugin, several skills, added one release at a time: **doc-truth** checks that what a repository's documents say actually exists, **handoff** writes an end-of-session note whose git facts and citations are verified, **todo-sweep** triages `TODO` and `FIXME` comments on a local board, and **tweet** sums up the current session in 280 characters, written by Haiku. Everything but tweet works offline with the Python standard library plus `git`, and every tool leaves your tracked files alone: doc-truth writes nothing, and handoff, todo-sweep and tweet write only to their own folders.

- **Version:** see [CHANGELOG](CHANGELOG.md) · **Requires:** `python3` (standard library only) and `git`; tweet needs the `claude` command instead of `git`.
- **Languages:** the skills are in English; the tools' output, the handoff notes, the todo-sweep panel, its cards and its report are in English by default or in pt-BR (`--lang pt-BR` on every command, or `CAPYBARA_LANG`); the documentation is in English ([README.pt-BR.md](README.pt-BR.md) is the Portuguese counterpart).

## Install

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install housekeeping@capybara-toolbox
```

Or copy the skills without the plugin system: `./install.sh housekeeping` from a clone.

## Skills

### doc-truth

Reads every git-tracked `.md` file and checks what it claims against the repository. Ask Claude *"check the docs"* or call `/housekeeping:doc-truth`, or run it yourself:

```bash
S=plugins/housekeeping/skills/doc-truth/scripts
python3 -I $S/doc_truth.py            # this repository
python3 -I $S/doc_truth.py --json     # machine-readable, with a schema field
```

Exit code `0` clean, `1` findings, `2` error (not a git repository, bad config). It never writes, never runs a command a document cites and never uses the network.

| Category | What it checks |
| --- | --- |
| `path` | A path cited in backticks or in a code block exists in the **git tree** (not only on your disk, so a local run and CI agree). Placeholders (`<name>`, `PATH`), URLs, flags, absolute paths, tree diagrams and choices such as `A/R/M` are not paths. |
| `link`, `anchor` | A relative link points to something that exists, and a `#anchor` matches a heading of the target (GitHub's slug rules: accents kept, `-1` for repeats, fenced `#` lines are not headings). |
| `parity` | `<name>.md` and `<name>.pt-BR.md` have the same sequence of heading levels (headings are translated, so the text is not compared), and a `README.md` has a `README.pt-BR.md`. |
| `version`, `plugins` | A version written on the same line as a plugin's name matches that plugin's `plugin.json`, and the root READMEs link every plugin of the catalog. |

Configuration is `.doc-truth.json` at the repository root (an unknown key is an error):

```json
{
  "exclude": ["docs/plans/**", "**/CHANGELOG.md"],
  "ignore_paths": [".ar-board/", "decisions.json"],
  "allow": []
}
```

- `exclude`: documents that are not checked (historical, generated). They stay valid link targets.
- `ignore_paths`: paths that do not exist in the tree on purpose (created at run time, or written as shorthand). A pattern with no `/` matches a name in any folder; with a `/` inside it starts at the repository root, and so does one with a leading `/`, which says "only this shorthand" (`/SKILL.md` silences a citation written `SKILL.md`, never one written with a folder in front that does not exist); `**` crosses folders and `*` does not.
- `allow`: fingerprints of accepted findings. A fingerprint is a hash of the category, the document and the value, never the line, so an edit above an accepted finding does not bring it back.

It is a heuristic: a path in prose that is only an example will be reported, and `ignore_paths` or `allow` is how you say so.

### handoff

An end-of-session note a fresh session can pick up from. Ask Claude *"write a handoff"* or call `/housekeeping:handoff`, or run it yourself:

```bash
S=plugins/housekeeping/skills/handoff/scripts
python3 -I $S/handoff.py collect                          # the git facts only
python3 -I $S/handoff.py write --draft draft.md           # check the citations, save .handoff/<date>-<time>_<session>.md
python3 -I $S/handoff.py write --draft draft.md --title 'Fix the login redirect'   # ...and name the session
python3 -I $S/handoff.py verify draft.md                  # check the citations of any note, never edits it
python3 -I $S/handoff.py resume                           # the newest note, and what changed since
```

The git facts (branch, tip, commits ahead of and behind the base, modified and untracked files, stashes, linked worktrees, the last commits) come from git, not from memory. The note is English by default and pt-BR with `--lang pt-BR`. The agent's draft has four sections (`What was done`, `Decisions and why`, `Next steps`, `What failed or got stuck`; their pt-BR forms count too) and its citations are **typed**: `` `commit:abc1234` ``, `` `branch:feat/x` `` and `` `file:path/to/f.py:42` ``. Only typed spans are checked and an untyped backtick is prose. A citation that does not exist is kept and followed by ` [not verified]` (pt-BR ` [nao verificado]`), once; nothing is ever removed from the draft. The note ends with a machine-readable data block (the facts and the citations as they were), which is how `resume` can tell what drifted: a branch tip that moved, a changed ahead/behind count, files that were modified then and not now, stashes, and every citation again.

Every note starts with a `Session metainfo` (pt-BR `Metainfo da sessao`) table. The agent opens its draft with a `---` block of `Key: Value` lines (`Model`, `Original request`, `Status` (pt-BR `Modelo`, `Pedido original`) and anything else it knows, such as the session name or link), and the tool adds `Written at` and `Repository` (pt-BR `Gravada em`, `Repositorio`) itself and warns about an expected row that is missing. A typed citation is refused in that block: citations belong in the sections, where they are checked. The skill asks for `model: haiku`: writing the note is a short, mechanical summary of work already done, and the tool, not the model, vouches for the facts. The override lasts for that turn only.

With `--title` (at most 60 characters, one line), the note also names the Claude Code session, the way `/rename` does, so it can be found by that name in `/resume` and in session-finder; the skill always passes a one-line summary of the session. It is written only after the note is saved, as a `custom-title` line appended to the session's own transcript (`<claude config dir>/projects/*/<session id>.jsonl`), which is Claude Code's internal format and may change. A session that already has a name (yours, from `/rename`, or an earlier handoff's) is never renamed: the tool says `session title kept`. Anything unexpected (no session, no transcript or more than one, a symbolic link, a transcript that ends mid-line, a failed write, a system such as Windows that cannot append without following links) leaves the title out with a `session title not set` line, never the note, and never changes the exit code. The title also names the note's file when nothing else does. A session that is still open may keep showing its old title until it is resumed, and since Claude Code may list a session by the end of its transcript, a long conversation after the handoff can push the title out of `/resume` (session-finder reads the whole transcript): the handoff is meant to be the last thing of a session.

Exit code `0` when every citation is verified (and, for `resume`, nothing drifted), `1` otherwise, `2` on error; `--json` has a `schema` field. `.handoff/` is not added to `.gitignore` for you: notes can name internal paths, so keep them out of git. Resuming happens only when you ask; there is no hook and no automatic offer.

### todo-sweep

`TODO` and `FIXME` comments as cards on a local board, oldest first. Ask Claude *"triage the TODOs"* or call `/housekeeping:todo-sweep`, or run it yourself:

```bash
S=plugins/housekeeping/skills/todo-sweep/scripts
python3 -I $S/todo_sweep.py scan                                  # find them, measure their age, write .todo-sweep/<batch>/ (--lang pt-BR for Portuguese cards and report)
python3 -I $S/capy_board.py serve .todo-sweep/<batch> --open      # the panel: A Resolve, R Discard, M Keep (pt-BR Resolver, Descartar, Manter)
python3 -I $S/todo_sweep.py report .todo-sweep/<batch>            # report.md and report.json from your decisions
```

`scan` looks inside the comments of tracked text files (markdown, binary files, files over 1 MB and symlinks are skipped) for `TODO` and `FIXME`, upper case, as whole words: a comment that starts the line (`#`, `//`, `--`, `/*`, `*`, `;`) or trails some code. It is a heuristic: a `# TODO` inside a string also counts. The age comes from `git blame` on the line (author time, so it is the age of the line's last change: a reformat resets it); uncommitted lines and the boundary of a shallow clone have no age and say why, and `--max-blame` (default 300) caps how many are measured. The cards are oldest first, 20 per batch (`--limit`).

The decision is only recorded: `report` needs a concluded board for the current round and writes a read-only report, and **no source file is ever edited**. Discard (Descartar) and Keep (Manter) are also remembered in `.todo-sweep/ledger.json` by a hash of the file and the text (never the line), so the next scan offers the next TODOs and not the same ones; Resolve (Resolver) is not remembered, so that TODO stays on the list until it disappears from the code. The panel is a generated byte copy of the ar-board engine (`capy_board.py`), so the skill stays installable on its own.

### tweet

The current session in at most 280 characters, written by Haiku. Ask Claude *"summarize this session in a tweet"* or call `/housekeeping:tweet`, or run it yourself from inside a Claude Code session:

```bash
python3 -I plugins/housekeeping/skills/tweet/scripts/tweet.py              # the tweet (exit 0), over 280 after a second try (1), error (2)
python3 -I plugins/housekeeping/skills/tweet/scripts/tweet.py --dry-run    # what would go to Haiku; calls nothing
python3 -I plugins/housekeeping/skills/tweet/scripts/tweet.py --session ID --json
```

It reads the session's transcript and keeps only your prompts and the text of Claude's answers: tool calls, tool output, thinking and subagents are left out by a fixed filter, which usually shrinks a session to about 1% of its transcript. A very long session is cut to 220,000 characters, keeping its start and its end. The tweet is written in the language your prompts use most.

Haiku is forced even when Claude, not you, invokes the skill: the script calls `claude -p --model haiku` itself, with no tools, no MCP servers, your hooks off and nothing saved, and it shows the tweet only if Haiku and no other model answered. It needs the `claude` command on `PATH`, and it uses your Claude login: **the filtered conversation is sent to Anthropic** to be summarized. Known limit: your global `~/.claude/CLAUDE.md`, and a `CLAUDE.md` in a folder above the Claude config folder such as `~/CLAUDE.md`, still reach Haiku (Claude Code loads them in every call); the instructions tell Haiku to follow only the summary rules.

## Safety

Every tool in this plugin leaves your tracked files alone, none runs a command a document cites, and none but tweet uses the network: tweet sends the filtered conversation to Anthropic through your own `claude` login, and writes only an empty working folder, `<claude config dir>/tweet/cwd`. handoff writes only its notes, in `.handoff/`, plus, with `--title`, one `custom-title` line appended to the current session's Claude Code transcript; todo-sweep only its batches, reports and ledger, in `.todo-sweep/` (keep both out of git: they can quote internal paths and code, and a folder that is a symlink is refused). They do trust the repository's own git configuration (git reads it), so do not run them on a repository you do not trust.

## Development

```bash
python3 -m unittest discover -s plugins/housekeeping/tests   # from the repository root
python3 plugins/housekeeping/tools/sync.py                    # after changing a script: the manifest follows its VERSION
```

Each script carries the plugin's `VERSION` and a release bumps them together; see [CONTRIBUTING](../../CONTRIBUTING.md).
