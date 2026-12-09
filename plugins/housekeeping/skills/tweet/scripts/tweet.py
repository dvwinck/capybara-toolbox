#!/usr/bin/env python3
# tweet 0.5.1 - resume a sessao atual do Claude Code em ate 280 caracteres, escrito sempre pelo Haiku (somente stdlib)
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Diogo Winck
#
# Uso:
#   tweet.py [--session ID] [--json] [--dry-run] [--lang en|pt-BR]
#     --session ID  resume essa sessao (padrao: CLAUDE_CODE_SESSION_ID, que o Claude Code poe no shell)
#     --dry-run     mostra o texto filtrado que iria ao Haiku e nao chama nada
#     --json        um objeto {tweet, chars, lang, model, session, input_chars, cut}
#     --lang        idioma das mensagens da ferramenta (padrao: CAPYBARA_LANG, depois en); nao o do tweet
# O Haiku roda num `claude -p` separado: sem ferramentas, sem hooks, sem gravar sessao.
# Saida: 0 tweet impresso, 1 tweet acima de 280 caracteres depois da segunda tentativa, 2 erro.
from __future__ import annotations

import json
import os
import re
import sys
from collections import namedtuple
from pathlib import Path
from typing import Iterable, Optional

# ---------------------------------------------------------------- constants and MSG

VERSION = "0.5.1"
LIMIT = 280  # code points of the tweet
BUDGET = 220_000  # characters of filtered conversation sent to Haiku (below its 100K-token price step)
HEAD_SHARE = 0.2  # of the budget kept from the start of the session when it is cut; the rest is its end
TIMEOUT = 120  # seconds for one Haiku call
LANG_RATIO = 1.5  # one language's function words must outnumber the other's by this much...
LANG_MIN = 20  # ...and reach this many, to be named to Haiku
LANGS = ("en", "pt-BR")  # languages of the tool's messages (--lang); the first is the default
DEFAULT_LANG = "en"
ENV_LANG = "CAPYBARA_LANG"  # one shell-wide default for every Capybara Toolbox script
CLI_LANG = DEFAULT_LANG  # the language of this run's messages, set by main()
ENV_SESSION = "CLAUDE_CODE_SESSION_ID"  # set by Claude Code in the shell of every Bash call
ENV_CONFIG = "CLAUDE_CONFIG_DIR"  # where Claude Code keeps its transcripts (default ~/.claude)
SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")  # what may be put in a glob

MSG = {
    "en": {
        "bad_session": "not a session id: {id}",
        "no_transcript": "no transcript for session {id} under {dir}",
    },
    "pt-BR": {
        "bad_session": "nao e um id de sessao: {id}",
        "no_transcript": "nenhuma transcricao da sessao {id} em {dir}",
    },
}


class TweetError(Exception):
    """Something that stops the run (exit code 2); the message is already in the run's language."""


# ---------------------------------------------------------------- language

def env_lang():
    """CAPYBARA_LANG when it is exactly one of LANGS; any other value is ignored, silently."""
    value = os.environ.get(ENV_LANG)
    return value if value in LANGS else None


def pick_lang(*candidates):
    """The first candidate that is one of LANGS (--lang), then CAPYBARA_LANG, then English."""
    for cand in candidates:
        if isinstance(cand, str) and cand in LANGS:
            return cand
    return env_lang() or DEFAULT_LANG


def use_lang(*candidates):
    """Set the language of this run's messages (see pick_lang) and return it."""
    global CLI_LANG
    CLI_LANG = pick_lang(*candidates)
    return CLI_LANG


def say(key, **kw):
    """One message of MSG in the run's language."""
    return MSG[CLI_LANG][key].format(**kw)


# ---------------------------------------------------------------- transcript

def config_dir() -> Path:
    """Claude Code's config directory: CLAUDE_CONFIG_DIR, else ~/.claude."""
    return Path(os.environ.get(ENV_CONFIG) or Path.home() / ".claude")


def find_transcript(session_id: str, config: Path) -> Path:
    """The transcript of a session, `<config>/projects/*/<id>.jsonl`; of several copies (a moved project, a
    worktree), the newest by mtime. Only regular files count: a FIFO would block the read forever."""
    if not session_id or not SESSION_ID.fullmatch(session_id):
        raise TweetError(say("bad_session", id=session_id))
    found = []
    for path in Path(config, "projects").glob("*/" + session_id + ".jsonl"):
        try:
            if path.is_file():
                found.append((path.stat().st_mtime, str(path), path))
        except OSError:
            continue
    if not found:
        raise TweetError(say("no_transcript", id=session_id, dir=Path(config, "projects")))
    return max(found)[2]


# ---------------------------------------------------------------- filter

Item = namedtuple("Item", "role text")  # role "U" (a user prompt) or "A" (the text of an answer)
_UNSAFE_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200e\u200f\ud800-\udfff]")
_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_NAME_RE = re.compile(r"<command-name>\s*(/[^<\s]+)\s*</command-name>")
INVOCATIONS = ("/tweet", "/housekeeping:tweet")  # the command names that start this skill


def safe(text: str) -> str:
    """Transcript text as data: control characters (but not newline or tab), bidirectional overrides and lone
    surrogates become U+FFFD, then every run of whitespace becomes one space (same rule as session-finder)."""
    return " ".join(_UNSAFE_RE.sub("\ufffd", text).split())


def blocks(record: dict) -> list:
    """The content blocks of a record's message; a string content is one text block, non-dict items are dropped."""
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    return []


def _main_chain(record: dict) -> bool:
    return not (record.get("isMeta") or record.get("isSidechain") or record.get("isCompactSummary"))


def _raw_prompt(record: dict) -> Optional[str]:
    """The joined text blocks of a main-chain user record (never tool results or images), or None."""
    if record.get("type") != "user" or not _main_chain(record):
        return None
    parts = [b["text"] for b in blocks(record) if b.get("type") == "text" and isinstance(b.get("text"), str)]
    return "\n".join(parts).strip() or None


def prompt_of(record: dict) -> Optional[str]:
    """The text of a real prompt: a slash command gives its args (none: no prompt), any other text that starts
    with `<` (a hook or command echo) is no prompt."""
    raw = _raw_prompt(record)
    if raw is None:
        return None
    if raw.startswith("<"):
        args = _ARGS_RE.search(raw)
        raw = args.group(1).strip() if args else ""
    return safe(raw) or None


def _invokes(block: dict) -> bool:
    """A Skill tool call for this skill (`tweet` or `<plugin>:tweet`)."""
    if block.get("type") != "tool_use" or block.get("name") != "Skill" or not isinstance(block.get("input"), dict):
        return False
    skill = block["input"].get("skill")
    return isinstance(skill, str) and (skill == "tweet" or skill.endswith(":tweet"))


def _is_invocation(record: dict) -> bool:
    """A `/tweet` prompt, or a main-chain answer that calls the Skill tool for this skill (Claude invoked it)."""
    raw = _raw_prompt(record)
    if raw is not None:
        name = _NAME_RE.search(raw)
        return bool(name) and name.group(1) in INVOCATIONS
    return record.get("type") == "assistant" and _main_chain(record) and any(_invokes(b) for b in blocks(record))


def _answer_items(record: dict) -> list:
    """The text blocks of a main-chain answer, up to a Skill call that invokes this skill."""
    items = []
    for b in blocks(record):
        if _invokes(b):
            break
        if b.get("type") == "text" and isinstance(b.get("text"), str) and safe(b["text"]):
            items.append(Item("A", safe(b["text"])))
    return items


def filter_records(lines: Iterable[str]) -> list:
    """The conversation of a transcript: each real prompt and the text of each answer, in order, up to the last
    invocation of this skill. Thinking, tool calls and results, attachments, meta, sidechain and compact-summary
    records, and lines that are not a JSON object (a half-written last line) are left out."""
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            records.append(record)
    last = max((i for i, r in enumerate(records) if _is_invocation(r)), default=None)
    items = []
    for i, record in enumerate(records[:None if last is None else last + 1]):
        if i == last:
            if record.get("type") == "assistant":
                items += _answer_items(record)  # the text before the Skill call in the same answer
            break
        text = prompt_of(record)
        if text is not None:
            items.append(Item("U", text))
        elif record.get("type") == "assistant" and _main_chain(record):
            items += _answer_items(record)
    return items
