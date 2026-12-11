# handoff: session title Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `handoff write --title "<summary>"` saves the note and then names the Claude Code session after it by appending a `custom-title` line to the session's transcript, never over a name the session already has.

**Architecture:** Two new functions in `handoff.py`: `check_title` (validation, before anything is written) and `set_title` (the append, after the note is saved, never raising). `write_note` gains `title=`, and the session label chain takes the title after an existing `/rename` name. The CLI gains `--title` and reports the outcome; the exit code is not affected by it.

**Tech Stack:** Python 3.9+ stdlib, `unittest`.

**Spec:** `docs/refinements/handoff-session-title.md`

## Global Constraints

- Title: after `strip()`, 1 to 60 characters (`TITLE_MAX = 60`, Python `len`), one line, no control character. Invalid: `HandoffError`, exit 2, nothing saved. Never cut.
- Never overwrite: if `transcript_title(session_id)` returns a non-empty string, nothing is appended (status `kept`). No flag overrides it.
- The title never blocks the note and never changes the exit code; every failure is status `skipped` with a reason.
- The append: `os.open(path, O_WRONLY | O_APPEND | O_NOFOLLOW)` (never `O_CREAT`), one `os.write` of `json.dumps({"type": "custom-title", "customTitle": title, "sessionId": sid}, ensure_ascii=False, separators=(",", ":")) + "\n"` encoded UTF-8. Nothing else of Claude Code's data is touched.
- Label chain: `--session-name`, `Session name` row, existing `/rename` name, `--title`, session id.
- Every printed message in `MSG` `en` and `pt-BR`, same keys and placeholders, both plain ASCII.
- Release: housekeeping 0.7.0 (all its scripts carry the plugin's `VERSION`).

## Review Focus

- A transcript Claude Code is writing at that moment (last byte not `\n`): skipped, file unchanged. Test in Task 1.
- A transcript path that is a symbolic link: skipped, the link target unchanged. Test in Task 1.
- `--session-id` different from `CLAUDE_CODE_SESSION_ID`: the title goes to the transcript of the id the note used. Test in Task 1.
- An accented or emoji title of exactly 60 characters: accepted, written raw (not `\u` escaped). Test in Task 1.
- Two handoffs in one session: the second keeps the first title. Test in Task 1.

---

### Task 1: `check_title`, `set_title` and `write_note(title=)`

**Files:**
- Modify: `plugins/housekeeping/skills/handoff/scripts/handoff.py` (constants near `LABEL_MAX`, `MSG`, `transcript_title`, `session_label`, `write_note`)
- Test: `plugins/housekeeping/tests/test_ho_notes.py` (new class `SessionTitleTest(NoteCase)`, same `setUp`/`transcript()` helper as `SessionNameTest`; factor the helper into a shared base `TranscriptCase` if it keeps both short)

**Interfaces:**
- Produces: `TITLE_MAX = 60`; `check_title(title: str | None) -> str | None` (None in, None out; else the stripped title or `HandoffError(say("title_bad", max=TITLE_MAX))`); `transcript_paths(session_id: str) -> list[Path]` (the glob now inside `transcript_title`, which uses it); `set_title(session_id: str, title: str) -> dict` returning `{"value": title, "status": "set" | "kept" | "skipped", "why": str | None}` (`why` is the localized reason for `skipped`, the kept name for `kept`, None for `set`); `write_note(..., title=None)` whose result gains `"title"`: the `set_title` dict, or None without a title.
- New `MSG` keys (en shown; pt-BR accent-free equivalents): `title_bad` "the title must have 1 to {max} characters on one line, with no control characters: nothing was written"; `t_no_session` "no Claude Code session ({env})"; `t_no_transcript` "the session's transcript was not found"; `t_many` "more than one transcript for this session"; `t_not_file` "the transcript is not a regular file"; `t_partial` "the transcript ends mid-line (Claude Code may be writing it)"; `t_failed` "could not append to the transcript: {e}".

- [ ] **Step 1: Write the failing tests** (`SessionTitleTest`, env as in `SessionNameTest`)
  - `test_the_title_is_appended_and_names_the_file`: transcript with only an `ai-title`; `res = self.write(title="Título: revisão do handoff")`; `res["title"]["status"] == "set"`; the transcript's last line `== '{"type":"custom-title","customTitle":"Título: revisão do handoff","sessionId":"%s"}' % SID`; `ho.transcript_title(SID) == "Título: revisão do handoff"`; file name ends `_titulo-revisao-do-handoff.md`.
  - `test_a_name_from_rename_is_kept`: transcript has `custom-title` "meu nome"; status `kept`, `why == "meu nome"`, transcript bytes unchanged, file name `_meu-nome.md`.
  - `test_a_second_handoff_keeps_the_first_title`: two writes with titles "primeiro" then "segundo"; second status `kept`, `transcript_title(SID) == "primeiro"`.
  - `test_an_invalid_title_saves_nothing`: for `""`, `"   "`, `"x" * 61`, `"a\nb"`, `"a\tb"`: `assertRaises(ho.HandoffError)` and `.handoff/` does not exist afterwards; transcript unchanged.
  - `test_sixty_characters_with_accents_and_emoji_are_accepted`: `"é" * 58 + "🦫x"` is set and written raw (the file's bytes contain `"é".encode()`).
  - `test_without_a_title_nothing_is_appended`: `res["title"] is None`, transcript unchanged.
  - `test_the_title_follows_the_session_id_of_the_note`: transcripts for SID and for `"abc-123"`; `write(session_id="abc-123", title="t")` appends only to `abc-123.jsonl`.
  - `test_skips_leave_the_note_saved`: each case asserts the note file exists, `status == "skipped"`, `why` is the `MSG` text, and the transcript (if any) is byte-identical: no `CLAUDE_CODE_SESSION_ID` (`t_no_session`); no transcript (`t_no_transcript`); the same id in two project folders (`t_many`); the transcript is a symlink to a file outside (`t_not_file`, target unchanged); last line without `\n` and an empty file (`t_partial`); `os.write` patched to raise `OSError(EIO)` (`t_failed`).
  - Pin pt-BR: one skip with `lang="pt-BR"` returns the pt-BR `why` (the language of `say` is `CLI_LANG`; use `ho.use_lang("pt-BR")` and restore, as other tests do).

- [ ] **Step 2: Run them to see them fail**
  Run: `python3 -m unittest discover -s plugins/housekeeping/tests -k SessionTitle`
  Expected: errors (`write_note() got an unexpected keyword argument 'title'`).

- [ ] **Step 3: Implement** in `handoff.py`
  - `check_title`: control = `unicodedata.category(ch) == "Cc"` or `ch in "  "`.
  - `set_title`: order of checks: valid session id (`SESSION_ID.fullmatch`) else `t_no_session`; `transcript_paths` empty → `t_no_transcript`, more than one → `t_many`; `transcript_title` non-empty → `kept`; `os.lstat` not a regular file (symlink included) → `t_not_file`; read the last byte through `os.open(..., O_RDONLY | O_NOFOLLOW)` + `os.pread`/`lseek`: size 0 or not `b"\n"` → `t_partial`; then the append per Global Constraints; a short write or any `OSError` → `t_failed` (`e.strerror or e`). Never raises.
  - `write_note`: `title = check_title(title)` before `collect`; resolve the session id once (argument, else env) and pass it to both `session_label` and `set_title`; `session_label` takes `title` and tries it after `transcript_title`; call `set_title` only after `os.close(fd)` succeeded.

- [ ] **Step 4: Run the handoff tests**
  Run: `python3 -m unittest discover -s plugins/housekeeping/tests -k SessionTitle -k SessionName -k LanguageTables`
  Expected: OK.

- [ ] **Step 5: Commit** `feat(handoff): name the session after the note with --title`

### Task 2: `write --title` on the command line

**Files:**
- Modify: `handoff.py` (`parser`, `run_command` write branch, `MSG`)
- Test: `plugins/housekeeping/tests/test_ho_cli.py`

**Interfaces:**
- Consumes: `write_note(..., title=)`, its `"title"` result.
- Produces: `--title` ("session title, at most 60 characters: appended to the session's transcript unless the session already has a name"); text lines after the saved/citations lines: `title_set` "session title set: {title}", `title_kept` "session title kept: {name} (the session already has a name; handoff never renames it)", `title_skipped` "session title not set: {why}"; `--json` gains `"title"` (the dict, or null).

- [ ] **Step 1: Failing tests** (temporary `CLAUDE_CONFIG_DIR` and `CLAUDE_CODE_SESSION_ID` as in Task 1)
  - `test_write_with_a_title_reports_it`: rc 0, stdout contains `session title set: Revisao`; with `--lang pt-BR` the pt-BR line.
  - `test_write_json_has_the_title`: `json.loads(out)["title"] == {"value": "Revisao", "status": "set", "why": None}`; without `--title` it is `None`.
  - `test_a_skipped_title_keeps_exit_code_0`: no transcript, rc 0, stdout has `session title not set:`.
  - `test_an_invalid_title_is_exit_2`: `--title ""`, rc 2, stderr starts `error: the title must have`, no `.handoff/`.
- [ ] **Step 2: Run, see them fail:** `python3 -m unittest discover -s plugins/housekeeping/tests -k title` → FAIL (unrecognized argument).
- [ ] **Step 3: Implement** the flag and the output.
- [ ] **Step 4: Run the whole housekeeping suite:** `python3 -m unittest discover -s plugins/housekeeping/tests` → OK.
- [ ] **Step 5: Commit** `feat(handoff): --title on write`

### Task 3: skill, docs and release 0.7.0

**Files:**
- Modify: `plugins/housekeeping/skills/handoff/SKILL.md`, `plugins/housekeeping/README.md`, `plugins/housekeeping/README.pt-BR.md`, `plugins/housekeeping/CHANGELOG.md`, `README.md`/`README.pt-BR.md` (housekeeping row, if it says handoff writes only `.handoff/`), `CLAUDE.md` (overview sentence "handoff and todo-sweep write only to …" and the handoff paragraph), `site/index.html` (housekeeping version, test counts), every housekeeping script's `VERSION` per `plugins/housekeeping/tools/sync.py`.

- [ ] **Step 1: SKILL.md**: in step 2 the `write` example passes `--title "<summary>"`; rule: always pass it, a summary of the whole session in the user's language, at most 60 characters, no quotes needed inside; the tool never renames a session that already has a name (it says `session title kept`), and the user can still `/rename`; report the `session title …` line to the user. Mention that the title is appended to Claude Code's own transcript, an internal format.
- [ ] **Step 2: READMEs (EN and pt-BR, same heading levels)**: one paragraph on `--title`, the never-overwrite rule, the internal-format caveat; correct any sentence that says handoff writes only to `.handoff/`.
- [ ] **Step 3: Release**: bump `VERSION` to `0.7.0` in every housekeeping script, `## [0.7.0] - 2026-12-11` with an `### Added` entry, run `python3 plugins/housekeeping/tools/sync.py` then `python3 tools/marketplace.py`; update `site/index.html` (version and the housekeeping test count from the suite's output).
- [ ] **Step 4: Verify**: `python3 plugins/housekeeping/tools/sync.py --check`, `python3 tools/marketplace.py --check`, `python3 -m unittest discover -s tests`, `python3 -m unittest discover -s plugins/housekeeping/tests`, `git add` the new docs, then `python3 -I plugins/housekeeping/skills/doc-truth/scripts/doc_truth.py .` → exit 0; `claude plugin validate .`.
- [ ] **Step 5: Commit** `docs(handoff): --title in the skill and READMEs; housekeeping 0.7.0`
