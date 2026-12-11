# Changelog

All notable changes to the **tab-keeper** plugin are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.1] - 2026-12-11

### Fixed
- A Claude pane without a registry entry is also matched to a transcript by a title that transcript had before, when no transcript has it as its current title. A title set from outside the session, such as housekeeping's `handoff write --title`, changes the transcript and not the open pane, so the pane was saved without its session. A transcript whose current title matches still wins.

## [0.1.0] - 2026-11-12

### Added
- **The registry**: a `SessionStart` hook records which Claude Code session runs in which iTerm2 pane (`<claude config dir>/tab-keeper/live/<pane id>.json`, keyed by `ITERM_SESSION_ID`); a `SessionEnd` hook removes the entry on `/exit`, `/clear` or logout and keeps it, marked as ended, when the pane or iTerm2 closes. The hooks never print, never call `osascript` and do nothing outside iTerm2.
- `snapshot [--name NAME]`: saves every iTerm2 window, tab and pane (bounds, profile, size, directory, the program in front) with the Claude session of each pane, from the registry, a `claude --resume <id>` command line, or the transcript of the pane's project whose title is the tab title (marked as found by the title).
- `restore [SNAPSHOT]` and `recover`: print the plan (one line per pane with its directory and the `claude --resume <id>` to type) and, with `--yes`, open new iTerm2 windows with the tabs and splits and type the commands. `recover` works from the registry alone, for the sessions whose pane is gone. `--only` keeps some windows or tabs; Claude sessions still open in iTerm2 are not resumed twice; other programs are listed and never restarted.
- Hardening: every string reaches AppleScript through argv and the shell through `shlex.quote`; a session id must be a UUID; a directory whose name has a quote, a backslash or a control character is never typed; the query script replaces the record separators inside every value and the parser drops malformed records; a snapshot keeps the name of the program in front, never its command line.
- `list`, `forget SESSION...|--orphans` and `status` (iTerm2, the registry, the snapshots, whether this session is registered).
- Messages in English by default and pt-BR with `--lang pt-BR` or `CAPYBARA_LANG=pt-BR`.
