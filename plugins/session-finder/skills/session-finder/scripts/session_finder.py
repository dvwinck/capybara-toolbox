#!/usr/bin/env python3
# session-finder 0.1.0 - find, read and resume any Claude Code session from a two-panel terminal browser
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Diogo Winck
"""session-finder: indexes the transcripts Claude Code keeps under `<claude dir>/projects/` and lets you find
any session by words from its conversation and an approximate date, read it, and resume it with
`claude --resume`, from a two-panel terminal browser in the spirit of Midnight Commander.

It never changes Claude Code's data. Its own files (the index) live in `<claude dir>/session-finder/`.

Python 3.9+ standard library only; no network.

Usage:
  python3 -I session_finder.py --help [--lang en|pt-BR] [--claude-dir DIR]

Every command takes --lang en|pt-BR (default: CAPYBARA_LANG, then en) and --claude-dir DIR (default:
CLAUDE_CONFIG_DIR, then ~/.claude).

Exit codes: 0 ok, 2 usage error.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- constants and messages

VERSION = "0.1.0"

LANGS = ("en", "pt-BR")
DEFAULT_LANG = LANGS[0]
ENV_LANG = "CAPYBARA_LANG"  # one shell-wide default for every Capybara Toolbox script
CLI_LANG = DEFAULT_LANG  # set once per run by main()

ENV_CONFIG = "CLAUDE_CONFIG_DIR"
TESTED_CLAUDE = "2.1.334"  # the Claude Code version the transcript format was checked against
SCHEMA = 1  # version of the index layout; another number means rebuild
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

MSG = {
    "en": {
        "usage": "usage: session-finder [--lang en|pt-BR] [--claude-dir DIR] [--help]",
        "error": "error: {e}",
        "bad_flag": "--lang takes en or pt-BR",
        "bad_option": "{option} needs a value",
        "bad_command": "unknown command or arguments: {command} (see --help)",
    },
    "pt-BR": {
        "usage": "uso: session-finder [--lang en|pt-BR] [--claude-dir DIR] [--help]",
        "error": "erro: {e}",
        "bad_flag": "--lang aceita en ou pt-BR",
        "bad_option": "{option} precisa de um valor",
        "bad_command": "comando ou argumentos desconhecidos: {command} (veja --help)",
    },
}

# ---------------------------------------------------------------- language and errors


class UsageError(Exception):
    """A problem the user can fix; printed as one line, exit 2."""


def env_lang():
    value = os.environ.get(ENV_LANG)
    return value if value in LANGS else None


def pick_lang(*candidates):
    """The first candidate that is one of LANGS (--lang), then CAPYBARA_LANG, then en."""
    for cand in candidates:
        if isinstance(cand, str) and cand in LANGS:
            return cand
    return env_lang() or DEFAULT_LANG


def say(msg_id, /, **values):
    """One message in the language of this run. The template is ours, the values are data."""
    return MSG[CLI_LANG][msg_id].format(**values)


# ---------------------------------------------------------------- paths


def claude_dir(arg=None):
    """The Claude config directory: --claude-dir, then CLAUDE_CONFIG_DIR, then ~/.claude."""
    return Path(arg or os.environ.get(ENV_CONFIG) or Path.home() / ".claude")


def tool_dir(cdir):
    """The only folder this tool writes to."""
    return cdir / "session-finder"


# ---------------------------------------------------------------- command line


def take_option(args, name):
    """(the value of `name VALUE` or `name=VALUE`, or None when absent; the other arguments). `name` may stand
    anywhere; an `=` form with an empty value, or a name at the end, is a usage error."""
    value, rest, i = None, [], 0
    while i < len(args):
        if args[i] == name:
            if i + 1 >= len(args):
                raise UsageError(say("bad_option", option=name))
            value = args[i + 1]
            i += 2
        elif args[i].startswith(name + "="):
            value = args[i][len(name) + 1:]
            i += 1
        else:
            rest.append(args[i])
            i += 1
    return value, rest


def main(argv):
    """Run one command. The language of its messages is set here (--lang, then CAPYBARA_LANG, then en) and put
    back afterwards, so an in-process caller (the tests) never inherits another run's language."""
    global CLI_LANG
    before = CLI_LANG
    CLI_LANG = pick_lang()
    try:
        flag, args = take_option(list(argv), "--lang")
        if flag is not None and flag not in LANGS:
            raise UsageError(say("bad_flag"))
        CLI_LANG = pick_lang(flag)
        dir_flag, args = take_option(args, "--claude-dir")
        cdir = claude_dir(dir_flag)  # the commands added by later tasks read the Claude data from here
        if args in ([], ["-h"], ["--help"], ["help"]):
            print(say("usage"))
            return 0
        raise UsageError(say("bad_command", command=" ".join(args)))
    except UsageError as exc:
        print(say("error", e=exc), file=sys.stderr)
        return 2
    finally:
        CLI_LANG = before


def utf8_stdio():
    for stream, errors in ((sys.stdin, "replace"), (sys.stdout, "strict"), (sys.stderr, "backslashreplace")):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)


if __name__ == "__main__":
    utf8_stdio()
    sys.exit(main(sys.argv[1:]))
