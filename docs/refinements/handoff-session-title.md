# handoff: name the session after the note (design)

Date: 2026-12-11. Status: proposed, waiting for approval.

## Intent

When `handoff write` saves a note, the Claude Code session also gets a short title (at most 60 characters) that summarises the session, so it can be found by name in `/resume` and in session-finder instead of by an automatic title or an id.

## Approaches

| Approach | Trade-off | Decision |
|---|---|---|
| Append a `custom-title` entry to the session's transcript (`<config dir>/projects/*/<id>.jsonl`), the same line `/rename` writes | Works from the Bash call the skill already makes; the format is internal to Claude Code and may change between versions; the open session probably keeps showing its old title until it is resumed | **Chosen** by the user |
| A `UserPromptSubmit` hook that applies a pending title through `sessionTitle` | The only supported path; the title appears one prompt later; the first hook of housekeeping | Discarded |
| The skill tells the user to type `/rename <title>` | No code; manual | Discarded |

## Decisions

- **Who writes the summary:** the agent, which already writes the draft, passes it as `write --title "<summary>"`, in the user's language. The skill always passes one.
- **Validation:** after trimming, 1 to 60 characters on one line, no control character. A bad title is an error (exit 2) and nothing is saved, like a bad metainfo row. It is never cut.
- **Never overwrite a name (user's decision, option a):** if the transcript already has a `custom-title`, the tool keeps it and prints a warning; no flag overrides this. A title the handoff wrote earlier in the same session is indistinguishable from one set with `/rename`, so a second handoff in that session keeps the first title (my call: it keeps the rule simple).
- **The title never blocks the note:** the note is written first; the title is appended after. No transcript, more than one, a symbolic link, a transcript whose last byte is not a newline (Claude Code may be in the middle of a line), or any write error: the note stays saved, the title is skipped with a warning, and the exit code does not change.
- **How it writes:** `O_WRONLY | O_APPEND | O_NOFOLLOW`, never `O_CREAT`, one `os.write` of `{"type":"custom-title","customTitle":…,"sessionId":…}` plus a newline, compact JSON, `ensure_ascii=False`. Nothing else in Claude Code's data is touched.
- **The note's file name:** the session label chain becomes `--session-name`, the `Session name` row, an existing `/rename` name, `--title`, the session id. The label and the transcript's new title then agree.
- **Output:** the text output adds `session title set: <title>` / `session title kept: <name>` / `session title not set: <why>` (pt-BR in `MSG`, plain ASCII); `--json` adds `title: {"value", "status": "set"|"kept"|"skipped"}`.

## Not verified

The behaviour of a running Claude Code after the append was not tested (the user declined the spike): whether it re-appends its in-memory title later and buries ours, and whether `/resume` shows it. To check by hand in a throwaway session after the change.

## Non-goals

- No hook, no change to session-finder (it already reads `custom-title`).
- `resume` and `verify` do not touch the title.

## Left to the builder

Tests with a temporary `CLAUDE_CONFIG_DIR` (set, kept, each skip reason, pt-BR messages), `SKILL.md`, both READMEs, CHANGELOG, a minor bump of housekeeping (0.7.0) with its sync, `site/index.html` versions and test counts, the handoff line of `CLAUDE.md`, doc-truth.
