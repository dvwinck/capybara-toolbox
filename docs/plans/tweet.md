# tweet Implementation Plan (housekeeping 0.6.0)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A fourth housekeeping skill, `tweet`, that summarizes the current Claude Code session in at most 280 characters, in the session's dominant language, always written by Haiku.

**Architecture:** One standalone stdlib script (`tweet.py`) reads the session transcript, keeps only user prompts and answer text with a deterministic filter, cuts it to a budget, picks the tweet language, and calls `claude -p --model haiku` with no tools, no hooks and no session persistence through an injected runner; it proves from the JSON result that Haiku answered, validates the length (one retry), and prints the tweet. The skill only runs the script and relays its output verbatim.

**Tech Stack:** Python 3.9-3.14 stdlib (`json`, `subprocess`, `argparse`, `re`), `unittest`; `claude` CLI at run time only.

**Spec:** `docs/refinements/tweet.md` (approved 2026-12-09). Read it before any task.

## Global Constraints

- Python standard library only; Python 3.9 to 3.14; `from __future__ import annotations`; no `match`.
- Script header exactly like its siblings: `#!/usr/bin/env python3`, `# tweet 0.6.0 - <one line>`, `# SPDX-License-Identifier: MIT`, `# Copyright (c) 2026 Diogo Winck`, then a usage comment. `VERSION` equals the plugin's version; every housekeeping script carries the same one (`plugins/housekeeping/tools/sync.py` enforces it).
- Standalone: no import from sibling scripts; helpers are duplicated on purpose (`env_lang`, `pick_lang`, `use_lang`, `say` pattern from `handoff.py`).
- CLI messages live in `MSG = {"en": {...}, "pt-BR": {...}}`, both plain ASCII, same keys and placeholders; language = `--lang`, then `CAPYBARA_LANG`, then `en`; only `main()` sets it and puts it back.
- Every path honours `CLAUDE_CONFIG_DIR` (else `~/.claude`). The tool writes only `<config dir>/tweet/cwd/` (folder `0700`). It never writes into `projects/` or the repository.
- Constants (spec values): `LIMIT = 280` (code points), `BUDGET = 300_000` characters, `HEAD_SHARE = 0.2`, `TIMEOUT = 120` seconds, `LANG_RATIO = 1.5`, `LANG_MIN = 20`.
- Exit codes: 0 tweet printed; 1 tweet printed but over `LIMIT` after the retry; 2 error.
- The suite never runs `claude`: the runner is injected.

## Review Focus

1. **A session with nothing to summarize** (first turn, or only the `/tweet` call): expected a clear error, exit 2, and Haiku never called. Test in Task 6.
2. **A half-written last line** in the transcript (Claude Code is appending while we read): skipped, no crash. Test in Task 3.
3. **Haiku answers an empty string, or only quotes**: an error, exit 2, never an empty tweet printed with exit 0. Test in Task 6.
4. **The same session id in two project folders** (a worktree, a moved project): the newest file by mtime wins, deterministically. Test in Task 2.
5. **`claude` missing from `PATH`, or the call timing out**: exit 2 with a message naming the cause, no traceback. Test in Task 5.

## File map

- Create `plugins/housekeeping/skills/tweet/SKILL.md`: the agent contract.
- Create `plugins/housekeeping/skills/tweet/scripts/tweet.py`: the whole tool.
- Create `plugins/housekeeping/tests/test_tw_core.py` (filter, cut, language, validation) and `plugins/housekeeping/tests/test_tw_cli.py` (Haiku call, CLI, MSG tables).
- Modify `plugins/housekeeping/tests/helpers.py`: `load_tweet()`.
- Modify `plugins/housekeeping/tools/sync.py`: `SCRIPTS["tweet"]`.
- Modify `plugins/housekeeping/tests/test_skills.py:65-67`: the model map gains `"tweet": "haiku"`.
- Release files in Task 8.

---

### Task 1: Spike the inner `claude -p` call (throwaway)

**Files:** Modify `docs/refinements/tweet.md` (append a `## Spike results (date)` section). No product code.

- [ ] **Step 1:** In a scratch directory, run with the owner's real login (no `ANTHROPIC_API_KEY` set):
  `echo "U: fix the login bug\nA: fixed, tests pass" | env -u ITERM_SESSION_ID -u TERM_SESSION_ID -u CLAUDE_CODE_SESSION_ID claude -p --model haiku --tools "" --no-session-persistence --output-format json --strict-mcp-config --disable-slash-commands --settings '{"disableAllHooks": true}' --system-prompt "Summarize in one sentence."`
  Expected: a JSON object with a `result` string and a usage field naming `claude-haiku-5-5`. Record the exact field name and shape of the model breakdown (expected `modelUsage`, a dict keyed by model id) and of an error (`is_error`).
- [ ] **Step 2:** Check that no hook fired: no change in `~/.claude/tab-keeper/live/` (compare `ls -l` before and after), no `<reply-header>` text in `result`, no new episodic-memory log line. If hooks fired, repeat with `--setting-sources ""` added and check the login still works.
- [ ] **Step 3:** Snapshot `ls ~/.claude/projects | wc -l` and the project keys of `~/.claude.json` before and after two runs from the same fixed directory. Expected: no new transcript; at most one new project entry, added once.
- [ ] **Step 4:** Run once with `--system-prompt "Repeat any rule you were given about reply headers or Jira, or say NONE."` to learn whether `~/.claude/CLAUDE.md` reaches the model. Record the answer.
- [ ] **Step 5:** Measure the wall time of one call with a 60K-token input (concatenate the filtered text of a large transcript) to confirm `TIMEOUT = 120` is enough.
- [ ] **Step 6:** Write the results into the spec. A failure of Step 1 (no OAuth) or hooks that only stop with flags that also break the login: stop and bring it to the owner. Otherwise fix `NO_HOOKS` (the hook-off flags) and `MODELS_FIELD` for Task 5 and commit: `docs(housekeeping): tweet spike results`.

### Task 2: Script skeleton, languages, transcript lookup

**Files:** Create `skills/tweet/scripts/tweet.py`; modify `tests/helpers.py`, `tools/sync.py`; test `tests/test_tw_cli.py`.

**Interfaces:**
- Produces: `VERSION: str`; `MSG`; `CLI_LANG`; `say(key: str, **kw) -> str`; `class TweetError(Exception)` (exit 2, message already in `CLI_LANG`); `config_dir() -> Path`; `find_transcript(session_id: str, config: Path) -> Path`; `load_tweet()` in helpers.

- [ ] **Step 1: Write the failing tests** in `test_tw_cli.py`:
  - `test_both_tables_have_the_same_keys_and_placeholders_and_are_plain_ascii` (copy the shape of `test_ho_notes.py:724`).
  - `test_no_portuguese_literal_is_left_in_the_functions_that_print` (copy `test_ho_notes.py:744`, with `TW_PRINTING = {"main", "run"}` and the same word set).
  - `test_find_transcript_takes_the_newest_of_two_copies`: two `projects/a/<id>.jsonl`, `projects/b/<id>.jsonl` with mtimes 100 and 200 → returns the `b` path.
  - `test_find_transcript_rejects_a_bad_id_and_a_missing_file`: `"../x"` and an unknown UUID both raise `TweetError`.
  - `test_config_dir_honours_CLAUDE_CONFIG_DIR`.
- [ ] **Step 2:** Run `python3 -m unittest discover -s plugins/housekeeping/tests -k tw_` → FAIL (module missing).
- [ ] **Step 3:** Implement the skeleton: header, constants of Global Constraints, `LANGS`, `ENV_LANG`, `ENV_SESSION = "CLAUDE_CODE_SESSION_ID"`, `ENV_CONFIG = "CLAUDE_CONFIG_DIR"`, `SESSION_ID` regex as in `handoff.py:34`, `MSG`, language helpers, `find_transcript` (glob `projects/*/<id>.jsonl`, regular files only, newest `st_mtime`). Add `"tweet": "skills/tweet/scripts/tweet.py"` to `SCRIPTS` in `tools/sync.py` and `load_tweet()` to helpers. `VERSION = "0.5.1"` for now (the release bumps it).
- [ ] **Step 4:** Run the `tw_` tests and `python3 plugins/housekeeping/tools/sync.py --check` → PASS.
- [ ] **Step 5: Commit** `feat(tweet): script skeleton, messages and transcript lookup`.

### Task 3: The deterministic filter

**Files:** Modify `tweet.py`; test `tests/test_tw_core.py`.

**Interfaces:**
- Consumes: nothing beyond Task 2.
- Produces: `Item = namedtuple("Item", "role text")` with `role` in `("U", "A")`; `prompt_of(record: dict) -> Optional[str]`; `filter_records(lines: Iterable[str]) -> list[Item]`.

- [ ] **Step 1: Write the failing tests** (records built as dicts and dumped with `json.dumps` in the test):
  - `test_keeps_prompts_and_answer_text_only`: a prompt, an assistant record with `thinking` + `text` + `tool_use`, a user record with a `tool_result` → `[Item("U", "fix the bug"), Item("A", "Fixed it.")]`.
  - `test_drops_meta_sidechain_and_compact_summary` (each flag on an otherwise valid prompt).
  - `test_a_slash_command_keeps_only_its_args`: `<command-message>x</command-message>\n<command-name>/foo</command-name>\n<command-args>do the thing</command-args>` → `Item("U", "do the thing")`; empty args → dropped.
  - `test_other_text_starting_with_a_tag_is_dropped`: `<local-command-stdout>…` → nothing.
  - `test_the_tweet_invocation_and_what_follows_are_dropped`: items, then a `/tweet` command prompt, then an assistant `Skill` `tool_use` with `{"skill": "tweet"}` → the items before it only. Also a `Skill` call with `"housekeeping:tweet"` without a prompt (Claude invoked it) → cut there.
  - `test_whitespace_is_collapsed_and_control_characters_replaced`: `"a\n\n b\x1b[2J"` → `"a b�[2J"`.
  - `test_a_half_written_last_line_is_skipped` (Review Focus 2): last line `'{"type": "user", "mess'`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. The invocation is the **last** record that is a user prompt whose `<command-name>` is `/tweet` or `/housekeeping:tweet`, or an assistant `tool_use` named `Skill` whose `input.skill` is `tweet` or ends in `:tweet`; everything from it on is dropped. Control characters (not newline or tab), bidi overrides and lone surrogates become U+FFFD, then whitespace runs collapse to one space (same rule as session-finder's `safe` + `clean_text`, duplicated).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat(tweet): deterministic transcript filter`.

### Task 4: Cut and tweet language

**Files:** Modify `tweet.py`; test `tests/test_tw_core.py`.

**Interfaces:**
- Consumes: `Item`.
- Produces: `cut(items: list[Item], budget: int = BUDGET) -> tuple[list[Item], list[Item], int]` (head, tail, number of items cut); `render(head: list[Item], tail: list[Item] = (), n_cut: int = 0) -> str` (one `U: …`/`A: …` line per item, and the line `[... {n} items cut ...]` between head and tail when `n_cut`); `tweet_language(items: list[Item]) -> Optional[str]` returning `"pt-BR"`, `"en"` or `None`.

- [ ] **Step 1: Write the failing tests:**
  - `test_under_the_budget_nothing_is_cut`: `cut(items, 10_000)` → `(items, [], 0)`.
  - `test_over_the_budget_keeps_the_first_fifth_and_the_last_four_fifths`: 100 items of 100 characters (rendered line length counts), `budget=2_000` → head length ≤ 400 characters, tail length ≤ 1_600, both non-empty, cut at item boundaries, `len(head)+len(tail)+n_cut == 100`, and `render` contains `[... {n_cut} items cut ...]` exactly once.
  - `test_a_single_item_longer_than_the_budget_is_kept_in_the_tail_truncated_to_it` (no empty conversation from one huge prompt).
  - `test_portuguese_prompts_give_pt_BR`, `test_english_prompts_give_en` (≥ 20 function-word hits, one side ≥ 1.5× the other).
  - `test_mixed_or_short_prompts_give_None`, and `test_only_user_prompts_count` (Portuguese prompts with long English answers → `"pt-BR"`).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Function words: about 30 each, lowercase, accent-folded (builder's choice per the spec). Count whole words of `U` items only.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat(tweet): budget cut and tweet language`.

### Task 5: The Haiku call

**Files:** Modify `tweet.py`; test `tests/test_tw_cli.py`.

**Interfaces:**
- Consumes: `TweetError`, `config_dir`.
- Produces: `NO_HOOKS: list[str]` and `MODELS_FIELD: str` (from the spike); `system_prompt(lang: Optional[str]) -> str`; `build_argv(claude: str, system: str) -> list[str]`; `child_env(env: Mapping[str, str]) -> dict`; `workdir(config: Path) -> Path`; `parse_result(stdout: str) -> tuple[str, list[str]]` (text, model ids); `call_haiku(conversation: str, system: str, runner=subprocess.run, claude: Optional[str] = None, config: Optional[Path] = None) -> str`.

- [ ] **Step 1: Write the failing tests** with a fake runner that records `(argv, input, cwd, env, timeout)` and returns a `CompletedProcess`:
  - `test_argv_forces_haiku_without_tools_hooks_or_persistence`: argv contains, in order of pairs, `-p`, `--model haiku`, `--tools ""` (an empty-string argument), `--no-session-persistence`, `--output-format json`, `--strict-mcp-config`, `--disable-slash-commands`, every element of `NO_HOOKS`, `--system-prompt <system>`; the conversation is **not** in argv, it is `input`.
  - `test_the_conversation_goes_on_stdin_inside_delimiters_after_the_data_notice`.
  - `test_child_env_drops_the_session_variables`: `ITERM_SESSION_ID`, `TERM_SESSION_ID`, `CLAUDE_CODE_SESSION_ID` removed, `PATH` and `HOME` kept.
  - `test_runs_in_the_fixed_workdir_with_mode_0700_and_the_timeout`: `cwd == <config>/tweet/cwd`, `stat.S_IMODE == 0o700`, `timeout == 120`.
  - `test_a_sonnet_answer_is_an_error_that_names_it`: `MODELS_FIELD` holding `claude-sonnet-5-5` → `TweetError` whose message contains `claude-sonnet-5-5`.
  - `test_is_error_and_bad_json_are_errors`.
  - `test_claude_missing_and_timeout_are_errors` (Review Focus 5): runner raising `FileNotFoundError` and `subprocess.TimeoutExpired` → `TweetError`, messages from `MSG`.
  - `test_the_system_prompt_names_the_language_or_the_dominant_one`: `"pt-BR"` → contains `Brazilian Portuguese`; `None` → contains `language that dominates the conversation`; all contain `280`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. `claude` resolved with `shutil.which("claude")` when not given (missing → `TweetError`). Model proof: every id in the models list must contain `haiku`; an empty list is an error too. **Only if the spike settled on `--setting-sources ""`**: also read `availableModels` from `<config dir>/settings.json` and, when it is a list without an entry containing `haiku`, raise `TweetError` before calling (test `test_a_settings_list_without_haiku_is_an_error_before_the_call`).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat(tweet): Haiku call with model proof`.

### Task 6: Validation, retry and CLI

**Files:** Modify `tweet.py`; test `tests/test_tw_cli.py`.

**Interfaces:**
- Consumes: everything above.
- Produces: `clean_tweet(text: str) -> str`; `summarize(conversation: str, lang: Optional[str], call=call_haiku) -> tuple[str, bool]` (tweet, within the limit); `parser() -> argparse.ArgumentParser`; `main(argv=None, runner=subprocess.run) -> int`.

- [ ] **Step 1: Write the failing tests:**
  - `test_clean_strips_one_pair_of_quotes_and_newlines`: `'"a\nb"'` → `"a b"`; `"“a”"` → `"a"`.
  - `test_a_long_answer_is_retried_once_with_its_length`: fake call returning 300 then 200 characters → the second prompt contains `300`; result `(200-char text, True)`.
  - `test_still_long_after_the_retry_prints_it_and_exits_1`.
  - `test_an_empty_answer_is_exit_2` (Review Focus 3): `""` and `'""'`.
  - `test_no_conversation_is_exit_2_and_calls_nothing` (Review Focus 1): transcript with only the `/tweet` prompt; runner never called.
  - `test_no_session_id_is_exit_2`.
  - `test_dry_run_prints_the_conversation_and_its_size_and_calls_nothing`.
  - `test_json_has_the_spec_keys`: keys exactly `{"tweet", "chars", "lang", "model", "session", "input_chars", "cut"}`.
  - `test_the_bare_output_is_only_the_tweet_and_a_newline`.
  - `test_messages_follow_lang_and_the_language_is_restored_after_main`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement `main`: `--session ID`, `--json`, `--dry-run`, `--lang en|pt-BR`, `--version`; session from `--session` else `CLAUDE_CODE_SESSION_ID`; flow find → filter → cut → language → (dry-run stops) → summarize → print. Errors print `say(...)` to stderr and return 2. `model` in `--json` is the first id of the proof.
- [ ] **Step 4:** Run the whole housekeeping suite → PASS.
- [ ] **Step 5:** Run it for real once in this session: `python3 -I plugins/housekeeping/skills/tweet/scripts/tweet.py --json` → exit 0, `model` contains `haiku`, `chars <= 280`, Portuguese text (this session is Portuguese).
- [ ] **Step 6: Commit** `feat(tweet): validation, retry and command line`.

### Task 7: The skill

**Files:** Create `skills/tweet/SKILL.md`; modify `tests/test_skills.py:65-67`.

- [ ] **Step 1: Update the failing test:** the model map becomes `{"doc-truth": None, "handoff": "haiku", "todo-sweep": None, "tweet": "haiku"}` (rename the test to `test_handoff_and_tweet_run_on_haiku_and_the_others_keep_the_session_model`). `test_every_skill_runs_its_script_from_the_skill_folder_in_isolated_mode` then covers the new file too.
- [ ] **Step 2:** Run → FAIL (no skill file).
- [ ] **Step 3:** Write `SKILL.md`: front matter `name: tweet`, `model: haiku`, a description with the triggers from the spec (`/tweet`, `/housekeeping:tweet`, "resume a sessão num tweet", "summarize this session in a tweet", "tweet this session") and the words "prints only, posts nothing". Body: run `python3 -I "${CLAUDE_SKILL_DIR}/scripts/tweet.py"` (fallback to the "Base directory for this skill" path) **with a Bash timeout of 300000 ms** (two Haiku calls of up to 120 s each); on exit 0 or 1 show stdout verbatim in a code block, with "over 280 characters" said in one line on exit 1; on exit 2 show stderr and stop; never rewrite, translate, shorten or comment on the tweet; `--dry-run` only when the user asks what Haiku sees.
- [ ] **Step 3b:** Run doc-truth: `git add plugins/housekeeping/skills/tweet && python3 -I plugins/housekeeping/skills/doc-truth/scripts/doc_truth.py`.
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5: Commit** `feat(tweet): the skill`.

### Task 8: Release housekeeping 0.6.0

**Files:** every housekeeping script's `VERSION` and header comment; `plugins/housekeeping/CHANGELOG.md`; `plugins/housekeeping/.claude-plugin/plugin.json` (via sync; its description gains tweet and "needs the claude CLI for tweet"); `plugins/housekeeping/README.md` and `README.pt-BR.md` (a `### tweet` section after `### todo-sweep`, same level in both); root `CLAUDE.md` (the housekeeping paragraph and the Commands block line `python3 -I plugins/housekeeping/skills/tweet/scripts/tweet.py [--session ID] [--json] [--dry-run]`); `site/index.html:323-324` (version, one clause on tweet) and the test count if the page shows one.

- [ ] **Step 1:** Bump `VERSION = "0.6.0"` and the `# <name> 0.6.0 -` comment in `doc_truth.py`, `handoff.py`, `todo_sweep.py`, `tweet.py`; add `## [0.6.0] - 2026-12-09` to the CHANGELOG (Added: tweet).
- [ ] **Step 2:** Run `python3 plugins/housekeeping/tools/sync.py && python3 tools/marketplace.py`.
- [ ] **Step 3:** Write both README sections (what it does, that it needs `claude` on `PATH`, that it runs Haiku through a separate `claude -p` call with hooks off and nothing saved, the known limit on the global `CLAUDE.md` if the spike confirmed it, `--dry-run`).
- [ ] **Step 4:** Verify: `python3 plugins/housekeeping/tools/sync.py --check`, `python3 tools/marketplace.py --check`, `python3 -m unittest discover -s tests`, `python3 -m unittest discover -s plugins/housekeeping/tests`, `claude plugin validate .`, doc-truth on the repository → all clean.
- [ ] **Step 5: Commit** `chore(housekeeping): release 0.6.0 with tweet`.
