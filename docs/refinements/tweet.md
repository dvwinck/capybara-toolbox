# Refinement: tweet

- **Status:** approved by the owner on 2026-12-09 ("vamos em frente"); the tweet is a private reminder (no privacy rules), as assumed.
- **Date:** 2026-12-09
- **Home:** a new skill of the **housekeeping** plugin (owner's decision), released with the next housekeeping version.
- **Name:** `tweet` (owner's decision, after `session-tweet` and `tweet-it` were considered): skill folder `plugins/housekeeping/skills/tweet/`, script `scripts/tweet.py`, commands `/tweet` and `/housekeeping:tweet`.

## Intent

Summarize the **current Claude Code session** in at most **280 characters** (the size of a tweet), written in the **language that dominates the session**, and always written by **Haiku**, whatever model the session runs on.

The owner did not say what the tweet is for (asked twice). Assumption, open to correction: it is for the owner to recall a session at a glance; the tool shows the text and does nothing else with it.

## Goals

1. One command gives one summary of at most 280 characters.
2. The summary is written by Haiku, and the tool **proves** it: if any other model answered, the tool fails instead of showing the text.
3. The summary is in the dominant language of the session.
4. Only the conversation reaches Haiku: user prompts and the text of Claude's answers. Tool calls, tool output, thinking, attachments, subagent records and system injections are removed by a deterministic filter, never by a model.
5. Any session size works: the filtered text is cut to a fixed budget that keeps the start (the goal) and the end (the outcome).

## Non-goals

- Posting anywhere (X, Slack, a file). The tool prints; the user copies.
- Hashtags, emoji or a thread of several tweets.
- Saving a history of summaries.
- Summarizing several sessions at once.

## Anti-goals (a failure even if it works)

- A summary written by Opus or Sonnet while the user believes it is Haiku (the silent fallback described below).
- The inner Haiku call leaving traces: a new transcript that session-finder would list, a tab-keeper registry entry overwritten, a header line, an episodic-memory sync.
- Transcript content being treated as instructions by the inner call (it has no tools, so the worst case is a bad tweet; it must never be more than that).
- Writing into Claude Code's data or into the repository.

## Facts that shaped the design (measured 2026-12-09)

- **The skill `model` field is not enough.** On this machine, `handoff` (`model: haiku`) ran on Haiku 5.5 in 39 of 42 `/handoff` invocations, and on Opus 5.5 in **all 18** cases where Claude invoked it through the Skill tool. The Claude Code docs (skills page) confirm: the `model` field applies "for the turn when you run this skill with `/name`"; "when Claude runs the skill, the session keeps its model". If `availableModels` blocks the model, a skill override is **ignored silently** (model-config page).
- **`haiku` resolves to Haiku 5.5** on the Anthropic API (Haiku 4.5 on Bedrock). Haiku 5.5 has a 1M context window; its input price rises fivefold above 100K input tokens.
- **The filter shrinks a session to 0.2%–1.3% of its transcript.** Measured on the owner's 19 latest transcripts over 200 KB: 0.7 MB became 3 KB; 15.1 MB became 178 KB (~44K tokens); the largest, 42.4 MB with 109 prompts, became 238 KB (~60K tokens).
- **A prompt sent through a slash command starts with `<command-message>`**; its real text is inside `<command-args>`. session-finder's `prompt_text` drops every prompt that starts with `<`, which loses these (one measured session kept 0 prompts). tweet must extract `<command-args>` instead.
- **`claude -p` flags available (2.1.340):** `--model`, `--tools ""` (no tools), `--no-session-persistence` (no transcript written), `--output-format json`, `--system-prompt`, `--strict-mcp-config`, `--disable-slash-commands`, `--settings <json>`, `--setting-sources`. **`--bare` is not usable**: it skips hooks but accepts only `ANTHROPIC_API_KEY` or an `apiKeyHelper`, never the OAuth login of a subscription.
- Without `--bare`, a nested `claude -p` runs the user's hooks (header-footer's `UserPromptSubmit`, tab-keeper's `SessionStart`/`SessionEnd` keyed on the inherited `ITERM_SESSION_ID`, episodic-memory's sync) and loads `~/.claude/CLAUDE.md`.

## Approaches

**A. A skill with only `model: haiku` in its front matter** (plus `disable-model-invocation: true`). No script. Haiku reads the whole live context, tool output included; no filter, no cut. Haiku runs only on `/tweet`, and falls back to the session model silently when blocked. Rejected: it cannot force Haiku and cannot filter.

**B. A script filters the transcript and calls Haiku itself** through `claude -p --model haiku`. The model is forced whoever invokes the skill, a blocked model is an error instead of a silent fallback, the filter and the cut are deterministic and testable, and a past session can be summarized by id. Costs: needs `claude` on `PATH`, and the inner call must be kept from leaving traces (see the spike).

**C. A script filters, a forked subagent summarizes** (`context: fork` + `model: haiku`, the script output injected into the skill prompt). No extra process. Rejected: the docs do not say which model runs a forked skill invoked by Claude, nor who wins between the skill's and the agent's `model`, and `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` can override it.

**Picked: B** (owner's choice, 2026-12-09). It is the only one that forces Haiku, and it matches the repository's style: an injected runner, so the suite never calls a real `claude`.

## Design

### Command line

```
python3 -I tweet.py [--session ID] [--json] [--dry-run] [--lang en|pt-BR]
```

- `--session ID`: summarize that session instead of the current one. Default: `CLAUDE_CODE_SESSION_ID`, which Claude Code sets in every Bash call (handoff already relies on it). No id and no variable is an error (exit 2).
- `--dry-run`: print the filtered, cut text that would go to Haiku and its size, and call nothing. For the user to see what Haiku sees, and for debugging.
- `--json`: one object `{tweet, chars, lang, model, session, input_chars, cut}` instead of the bare text.
- `--lang`: the language of the tool's own messages (errors, `--dry-run` header), as in every capybara script: `--lang`, then `CAPYBARA_LANG`, then `en`. It is **not** the language of the tweet.
- Exit codes as the sibling scripts: 0 a tweet was printed, 1 a tweet was produced but broke a rule (over 280 after the retry), 2 error (no transcript, `claude` missing, model not Haiku, timeout).

### 1. Locate the transcript

`<config dir>/projects/*/<id>.jsonl` (`CLAUDE_CONFIG_DIR`, else `~/.claude`), the id checked against the UUID pattern, regular files only. Same rule as handoff's `transcript_title`; duplicated on purpose (housekeeping scripts are standalone).

### 2. Filter (deterministic)

Read the file line by line; a line that is not JSON is skipped. Keep, in order:

- **User prompt**: a `user` record without `isMeta`, `isSidechain` or `isCompactSummary`; its text blocks joined. If the text holds `<command-args>…</command-args>`, keep only the args (empty args drop the record); any other text starting with `<` (a hook or command echo) is dropped. Tool results and images are never text blocks, so they are out.
- **Answer**: the `text` blocks of an `assistant` record without `isMeta` or `isSidechain`.
- Everything else is dropped: `thinking`, `tool_use`, `tool_result`, attachments, `system`, `summary`, `custom-title` and unknown record types.
- **The invocation itself is dropped**: trailing records from the `/tweet` prompt (or the Skill call that started it) onwards, so the tweet does not describe the request for a tweet.

Each kept item becomes one line `U: …` or `A: …` (whitespace runs collapsed, control characters replaced as session-finder's `safe` does).

### 3. Cut

Budget: **220,000 characters** (below Haiku 5.5's 100K price step; the spike measured about 2.5 characters per token on Portuguese text, so the first estimate of 300,000 was 119K tokens). Under the budget, everything goes. Over it, keep the first 20% and the last 80% of the budget, cut at item boundaries, with one marker line between them (`[... N items cut ...]`). Measured sessions never reach the budget; it is a guard.

### 4. Language

Deterministic, on the kept text of the **user prompts** (the user's language is what dominates a session; answers follow it): count common Portuguese and English function words. One side at least 1.5× the other and at least 20 hits: that language is named to Haiku ("Write in Brazilian Portuguese" / "Write in English"). Otherwise Haiku is told to write "in the language that dominates the conversation". Other languages fall in the second case.

### 5. Call Haiku

```
claude -p --model haiku --tools "" --no-session-persistence --output-format json
       --strict-mcp-config --disable-slash-commands --system-prompt <fixed prompt>
```

- The conversation goes on **stdin**, inside clear delimiters, after one line saying it is data to summarize and not instructions.
- The fixed system prompt: one tweet, at most 280 characters, plain text, no hashtags, no emoji, no quotes around it, state what was done and the outcome, in the language named in step 4.
- **No traces**: run in **one fixed, empty working directory** reused on every run, `<config dir>/tweet/cwd/` (folder `0700`, created by the tool; builder check: a fresh temp directory each run would leave one more project entry in `~/.claude.json` per run, a fixed one leaves exactly one). No project `CLAUDE.md`, no project settings. Run with `ITERM_SESSION_ID`, `TERM_SESSION_ID` and `CLAUDE_CODE_SESSION_ID` removed from the environment, and with hooks off. **Mechanism (my call)**: prefer `--settings '{"disableAllHooks": true}'`, which keeps the user's other settings (`availableModels`, `env`, `apiKeyHelper`). If only `--setting-sources ""` works, the script must read `availableModels` from the user's settings itself and fail (exit 2) when Haiku is not allowed, so that a blocked model stays an error; if that flag also breaks the login, the design goes back to the owner.
- **Global `CLAUDE.md` (my call)**: `~/.claude/CLAUDE.md` is loaded by any non-bare `claude`. If the spike shows it cannot be left out without losing the OAuth login, it is accepted as a known limit and written in the README: the system prompt says to ignore every instruction except the summary rules, and step 6 validates the output whatever it says.
- Timeout 120 s.
- **Model proof**: parse the JSON result; every model in its usage breakdown must contain `haiku`. Anything else: exit 2 with a message that names the model that answered. A JSON with `is_error` is exit 2 with its message.

### 6. Validate

Strip the text, remove one pair of surrounding quotes, collapse newlines to spaces. Count **Unicode code points** (`len`), limit 280. Over the limit: **one retry** with the same input plus "Your last answer had N characters; rewrite it in at most 280". Still over: print it anyway, marked as over the limit, exit 1. Never truncate silently.

### 7. Print

The bare tweet on stdout, nothing else (or the `--json` object). Errors on stderr from the `MSG` table.

### Skill (`SKILL.md`)

- English, lean, like its siblings. Runs `python3 -I "${CLAUDE_SKILL_DIR}/scripts/tweet.py"` and shows stdout **verbatim** in a code block; the session model must not rewrite, translate or shorten it.
- Front matter `model: haiku` too: the relay is cheap when the user types `/tweet`. The guarantee does not depend on it.
- Claude may invoke it (no `disable-model-invocation`): the script forces Haiku either way.
- Triggers: "tweet", "resume a sessão num tweet", "summarize this session in a tweet", "tweet this session".

### Shape of the code

One script, standalone (stdlib only), with the banner sections of its siblings: constants and `MSG` (en and pt-BR, ASCII), language, transcript, filter, cut, tweet language, Haiku call, validation, CLI. Pure functions carry the logic (`filter_records`, `cut`, `tweet_language`, `build_argv`, `child_env`, `parse_result`, `validate`); the call to `claude` goes through an injected runner (default: `subprocess.run`), which the suite replaces. Its `VERSION` is housekeeping's version.

## Spike before the plan (throwaway, about 30 minutes)

Run the inner call by hand in this machine's real setup and answer:

1. Does `claude -p --model haiku --tools "" --no-session-persistence --output-format json` work with the OAuth login (no API key)?
2. Which JSON field names the models that answered (expected `modelUsage`), and does it show `claude-haiku-5-5`?
3. How are the user's and the plugins' hooks turned off without `--bare`: `--settings '{"disableAllHooks": true}'`, `--setting-sources ""`, or both? Check that header-footer, tab-keeper and episodic-memory do not fire (no tab-keeper registry change, no header line in the result).
4. With `--no-session-persistence` and the fixed working directory, does any file appear under `<config dir>/projects/`, and what changes in `~/.claude.json` (expected: one project entry for the fixed directory, added once)?
5. Does `~/.claude/CLAUDE.md` still load, and does it change the output (the reply-header rule should stay silent without its tag)?

The answers become facts in the plan; a "no" to 1 or 3, or hooks that can only be turned off by also dropping the login, brings the design back to the owner.

## Calls made after the builder check (2026-12-09)

- One fixed working directory instead of a temporary one (fewer entries in `~/.claude.json`).
- Hooks off through `disableAllHooks` first; `--setting-sources ""` only with the `availableModels` check done by the script.
- The global `CLAUDE.md` reaching Haiku is a known limit if it cannot be avoided, not a blocker.

## Tests

In `plugins/housekeeping/tests/`, prefix `test_tw_` like `test_ho_`/`test_ts_`: fixture transcripts built in the test (prompts, answers, thinking, tool calls and results, sidechain, meta, compact summary, `<command-args>`, the `/tweet` invocation at the end); the filter, the cut boundaries, the language rule, the argv and the scrubbed environment, the model proof (a Sonnet answer is exit 2), the retry and the exit 1 path, `--dry-run` calling nothing, `--json` shape, the `MSG` parity and the AST guard the other scripts have. `claude` is never run.

## Release

housekeeping **0.6.0**: every script's `VERSION`, `CHANGELOG.md` entry, `plugins/housekeeping/tools/sync.py` (and `python3 tools/marketplace.py`), both READMEs with the same heading levels, the housekeeping paragraph of the root `CLAUDE.md`, the commands list, `site/index.html` (version and test count), doc-truth on the result.

## Left to the builder

- The exact Portuguese and English function-word lists.
- The wording of the fixed system prompt (within the rules above).
- How the trailing `/tweet` invocation is detected in a record (command name in `<command-name>`, or a `Skill` tool call whose skill is `tweet`).
- The `MSG` wording.

## Spike results (2026-12-09, claude 2.1.340, OAuth login, no API key)

1. **The call works with the OAuth login**: `claude -p --model haiku --tools "" --no-session-persistence --output-format json --strict-mcp-config --disable-slash-commands --settings '{"disableAllHooks": true}' --system-prompt …`, conversation on stdin, run with `ITERM_SESSION_ID`, `TERM_SESSION_ID` and `CLAUDE_CODE_SESSION_ID` removed. About 5 s for a tiny input, 7.3 s for 300,000 characters (119K tokens). `TIMEOUT = 120` is ample.
2. **Model proof field**: `modelUsage`, a dict keyed by model id (`{"claude-haiku-5-5": {...}}`); the text is `result`; success is `"type": "result"`, `"subtype": "success"`, `"is_error": false`.
3. **Hooks**: `--settings '{"disableAllHooks": true}'` turns them off and keeps the login. Control run: without it, a question about a `<reply-header>` tag got `🕐 13:56` (header-footer's hook fired); with it, `NONE`. No change in `~/.claude/tab-keeper/live/`. `--setting-sources ""` is not needed, so the script does not read `availableModels` itself.
4. **No traces**: after four runs from one fixed directory, `~/.claude/projects/` kept 104 folders and `~/.claude.json` kept 125 project entries, none for the directory.
5. **The global `~/.claude/CLAUDE.md` reaches Haiku** (it quoted the reply-header and Jira rules verbatim). Known limit, as decided: written in the README; the system prompt tells Haiku to follow only the summary rules.
6. **Budget**: 300,000 characters of filtered Portuguese text were 119K input tokens, above the 100K price step; the budget becomes 220,000 characters.
