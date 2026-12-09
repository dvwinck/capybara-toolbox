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

import os
import re
import sys
from pathlib import Path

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
