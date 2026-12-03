# Changelog

All notable changes to the **session-finder** plugin are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-03

### Added
- **The index**: `<claude config dir>/session-finder/index.sqlite` (folder `0700`, file `0600`), a SQLite FTS5 index of every prompt, every Claude answer and every tool call (its name and a short summary of its input) of the transcripts under `projects/`, plus the prompts in `history.jsonl` whose session has no transcript left. Every run brings it up to date: a transcript that only grew is read from where indexing stopped (a half-written last line is left for later), a rewritten one is read again, a deleted one is removed. A damaged index or one from another version is rebuilt with a notice; without FTS5 the same search runs as a slower plain scan.
- **Session metadata** from the transcript records: title and its source, directory and the others visited, branches, first and last activity, prompts, replies, subagents, Claude Code version, entrypoint, permission mode, cost, files edited, pull requests, artifacts, the session it continued in, tools used, first and last prompt; sessions open now come from `sessions/<pid>.json`, checked against `ps` (never a `*.key` file).
- **The search language**: words that must each appear somewhere in the session (case and accents ignored, prefixes match, a word with no match widened to near spellings), `"phrases"`, `repo:`, `branch:`, `is:running`, `is:sdk`, `has:pr`, and one `@date` in English or Portuguese: `@today`/`@hoje`, `@yesterday`/`@ontem`, `@7d`, `@2w`, `@3m`, a month (`@nov`, `@novembro`, `@2026-11`), a day (`@26/11`, `@26/11/2026`, `@2026-11-26`, day before month) or a range (`@10/11..20/11`). A session sits on the day of the message that matched.
- **The browser** (no command, or `--query TEXT`): a two-panel `curses` screen with the sessions grouped by day and their snippets on the left, every metadata field of the selected one on the right, markers for sessions open now, started by the SDK, continued, with their directory gone or known only from the history; a full-screen viewer of the conversation that opens at the match, with `n`/`N`, `/`, folded tool calls and thinking on `t`; `F5` resumes with `claude --resume` from the session's directory, asking first when it is open elsewhere (Cancel, Fork, Resume anyway) or its directory is gone; `y` copies the resume command.
- **Commands**: `search WORDS... [--json] [--limit N] [--order time|relevance] [--all]`, `show ID [--json]`, `index [--rebuild]`, `purge`. The `--json` envelope is marked untrusted, and a hit's `snippet` is at most 200 characters and never taken from a tool line.
- `install [--bin-dir DIR]`, `uninstall [--bin-dir DIR] [--purge]` and `status [--bin-dir DIR]`: a copy of the script in `<claude config dir>/session-finder/` and the `session-finder` launcher in `~/.local/bin` (a file there that session-finder did not write is never replaced); `status` exits 1 when the launcher or the copy is missing, foreign or out of date.
- **The skill**: finds sessions with `search --json` and answers with up to five candidates and their resume commands; it installs the browser when asked and never resumes a session itself.
- Messages and the browser in English by default and pt-BR with `--lang pt-BR` or `CAPYBARA_LANG=pt-BR`; `--claude-dir DIR` (else `CLAUDE_CONFIG_DIR`, else `~/.claude`).
