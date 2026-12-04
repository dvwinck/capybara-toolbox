# Changelog

All notable changes to the **session-finder** plugin are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-04

### Added
- **The handoff note in the detail panel**: when a session saved a note with housekeeping's handoff, the right panel shows, after the period, the note's file name, its `Status` row and the items of its "What was done" section (pt-BR "O que foi feito"), up to 12. The index learns the note from the `note saved to <path>` line (pt-BR `nota gravada em <path>`, or the `path` of `--json`) in the session's tool results; with several notes the newest that still exists is shown, with how many are older, and a deleted one is marked gone. The note is only read: a regular file of at most 1 MB, opened without blocking. `show` lists the notes under "Handoff notes".

### Changed
- The index layout is version 2 (the session metadata keeps the handoff notes), so an index built by 0.1.0 is rebuilt once, with the usual notice.

## [0.1.0] - 2026-12-03

### Added
- **The index**: `<claude config dir>/session-finder/index.sqlite` (folder `0700`, file `0600`), a SQLite FTS5 index of every prompt, every Claude answer and every tool call (its name and a short summary of its input) of the transcripts under `projects/`, plus the prompts in `history.jsonl` whose session has no transcript left (a bash-mode `!` line there is a tool line). Every run brings it up to date: a transcript that only grew is read from where indexing stopped (a half-written last line is left for later), a rewritten one is read again, a deleted one is removed. A damaged index or one from another version is rebuilt with a notice, whether the damage shows on opening or later in an update or a search (once per run); without FTS5 the same search runs as a slower plain scan.
- **Session metadata** from the transcript records: title and its source, directory and the others visited, branches, first and last activity, prompts, replies, subagents, Claude Code version, entrypoint, permission mode, cost, files edited, pull requests, artifacts, the session it continued in, tools used, first and last prompt; sessions open now come from `sessions/<pid>.json`, checked against `ps` (never a `*.key` file).
- **The search language**: words that must each appear somewhere in the session (case and accents ignored, prefixes match, a word with no match widened to near spellings), `"phrases"`, `repo:`, `branch:`, `is:running`, `is:sdk`, `has:pr`, and one `@date` in English or Portuguese: `@today`/`@hoje`, `@yesterday`/`@ontem`, `@7d`, `@2w`, `@3m`, a month (`@nov`, `@novembro`, `@2026-11`), a day (`@26/11`, `@26/11/2026`, `@2026-11-26`, day before month) or a range (`@10/11..20/11`). A session sits on the day of the message that matched.
- **The browser** (no command, or `--query TEXT`): a two-panel `curses` screen with every session grouped by day and their snippets on the left (fetched as they come on screen), every metadata field (open now: yes, no or unknown) of the selected one on the right, markers for sessions open now, started by the SDK, continued, with their directory gone or known only from the history; a full-screen viewer of the conversation that opens at the match, with `n`/`N`, `/`, folded tool calls and thinking on `t`; `F5` resumes with `claude --resume` from the session's directory, asking first when it is open elsewhere (Cancel, Fork, Resume anyway) or its directory is gone; `y` copies the resume command.
- **Commands**: `search WORDS... [--json] [--limit N] [--order time|relevance] [--all]`, `show ID [--json]`, `index [--rebuild]`, `purge`. The `--json` envelope is marked untrusted, and a hit's `snippet` is at most 200 characters and only taken from a prompt or an answer, never from a tool line. A `--claude-dir` that does not exist is a usage error, never created.
- `install [--bin-dir DIR]`, `uninstall [--bin-dir DIR] [--purge]` and `status [--bin-dir DIR]`: a copy of the script in `<claude config dir>/session-finder/` and the `session-finder` launcher in `~/.local/bin` (a file there that session-finder did not write is never replaced); `status` exits 1 when the launcher or the copy is missing, foreign or out of date.
- **The skill**: finds sessions with `search --json` and answers with up to five candidates and their resume commands; it installs the browser when asked and never resumes a session itself.
- Messages and the browser in English by default and pt-BR with `--lang pt-BR` or `CAPYBARA_LANG=pt-BR`; `--claude-dir DIR` (else `CLAUDE_CONFIG_DIR`, else `~/.claude`).
