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

import copy
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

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


# ---------------------------------------------------------------- reading records

_ISO_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?\s*(Z|[+-]\d{2}:?\d{2})?$")
_UNSAFE_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200e\u200f]")


def parse_ts(value) -> Optional[float]:
    """Epoch seconds from an ISO-8601 string (Z or an offset; no offset means UTC) or from epoch milliseconds
    (an int, a float or a string of digits). None for anything else, and for a result that is not a number or is
    outside 0 to 4e9 seconds (year 2096), so that a corrupt transcript can never break a date calculation."""
    seconds = _parse_ts(value)
    return seconds if seconds is not None and 0 <= seconds <= 4e9 else None


def _parse_ts(value) -> Optional[float]:
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value) / 1000.0
        if not isinstance(value, str):
            return None
        text = value.strip()
        if text.isdigit():
            return int(text) / 1000.0
        m = _ISO_RE.match(text)
        if not m:
            return None
        day, clock, frac, zone = m.groups()
        zone = "+00:00" if zone in (None, "Z") else (zone if ":" in zone else zone[:3] + ":" + zone[3:])
        # fromisoformat of Python 3.9 to 3.10 accepts neither Z nor a fraction that is not 3 or 6 digits
        stamp = "%sT%s.%s%s" % (day, clock, ((frac or "") + "000000")[:6], zone)
        return datetime.fromisoformat(stamp).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def iter_records(path: Path, start: int = 0) -> Iterator[tuple]:
    """(line_offset, next_offset, record) for each complete line of a transcript from byte `start` on. A line
    that is not JSON or not an object is skipped; a last line without its newline is not yielded (Claude Code may
    still be writing it), so the last next_offset stops before it and the next run reads it whole."""
    with open(path, "rb") as fh:
        fh.seek(start)
        offset = start
        while True:
            line = fh.readline()
            if not line.endswith(b"\n"):
                return
            nxt = offset + len(line)
            try:
                record = json.loads(line.decode("utf-8", errors="replace"))
            except (ValueError, RecursionError):
                record = None
            if isinstance(record, dict):
                yield offset, nxt, record
            offset = nxt


def content_blocks(record: dict) -> list:
    """The content blocks of a record's message; a string content is one text block, non-dict items are dropped."""
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    return []


def prompt_text(record: dict) -> Optional[str]:
    """The text of a real prompt: a user record that is not meta and not from a sidechain, whose text blocks
    (never tool results or images) give a non-empty text that does not start with `<` (a command or hook echo)."""
    if record.get("type") != "user" or record.get("isMeta") or record.get("isSidechain"):
        return None
    parts = [b["text"] for b in content_blocks(record) if b.get("type") == "text" and isinstance(b.get("text"), str)]
    text = "\n".join(parts).strip()
    return text if text and not text.startswith("<") else None


def safe(text: str) -> str:
    """Transcript text as data: control characters (but not newline or tab) and the bidirectional overrides
    become U+FFFD, so that nothing in a transcript can move the cursor or reorder what is shown."""
    return _UNSAFE_RE.sub("\ufffd", text)


def clean_text(text: str, limit: int) -> str:
    """One display line: safe(), every run of whitespace as one space, at most `limit` characters, ending in an
    ellipsis when it was cut."""
    one = " ".join(safe(text).split())
    if len(one) <= limit:
        return one
    return one[:max(limit - 1, 0)] + "\u2026" if limit > 0 else ""


# ---------------------------------------------------------------- metadata

MAX_FILES = 200  # files kept per session (first seen first)
SUBAGENT_TOOLS = ("Agent", "Task")  # the tool_use names that start a subagent


def encode_dir(cwd: str) -> str:
    """The project folder name Claude Code derives from a working directory (every character that is not a
    letter or a digit becomes a dash)."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _text(value) -> Optional[str]:
    """A non-empty string, or None."""
    return value if isinstance(value, str) and value else None


def _number(value):
    """A finite number (not a bool), else 0."""
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return value if ok else 0


def _add(items: list, value, limit: Optional[int] = None) -> None:
    """Append `value` to `items` unless it is there or the list is full (first-seen order)."""
    if value not in items and (limit is None or len(items) < limit):
        items.append(value)


class MetaBuilder:
    """The facts about one session, built record by record. `state()` is plain JSON (the index keeps it) and
    `from_state()` continues from it, so a transcript that grew is read from the byte where it stopped.

    Display text (titles, branches, files, tool names) goes through safe(); the working directories and the
    artifact URLs are kept exactly as written because something acts on them (`cd`, opening a link), so every
    reader of those two must treat them as untrusted."""

    def __init__(self, key: str, sid: str, folder: str):
        self.s = {
            "key": key, "id": sid, "folder": folder, "inner_ids": [],
            "custom": None, "agent": None, "ai": None, "first_prompt": None, "last_prompt": None,
            "cwds": [], "branch": None, "branches": [], "first_ts": None, "last_ts": None,
            "messages": 0, "prompts": 0, "replies": 0, "subagents": 0,
            "version": None, "entrypoint": None, "permission_mode": None, "mode": None, "cost": None,
            "files": [], "prs": [], "artifacts": [], "continued_in": None, "tools": [],
        }

    @classmethod
    def from_state(cls, state: dict) -> "MetaBuilder":
        builder = cls(state["key"], state["id"], state["folder"])
        builder.s.update(copy.deepcopy(state))
        return builder

    def state(self) -> dict:
        return copy.deepcopy(self.s)

    # -- feeding

    def feed(self, record: dict) -> None:
        s = self.s
        kind = record.get("type")
        cwd, branch = _text(record.get("cwd")), _text(record.get("gitBranch"))
        if cwd:
            _add(s["cwds"], cwd)
        if branch:
            s["branch"] = safe(branch)
            _add(s["branches"], s["branch"])
        if kind in ("user", "assistant"):
            self._message(record, kind)
            return
        if kind == "custom-title":
            self._title("custom", record.get("customTitle"))
        elif kind == "agent-name":
            self._title("agent", record.get("agentName"))
        elif kind == "ai-title":
            self._title("ai", record.get("aiTitle"))
        elif kind == "permission-mode":
            s["permission_mode"] = _text(record.get("permissionMode")) or s["permission_mode"]
        elif kind == "mode":
            s["mode"] = _text(record.get("mode")) or s["mode"]
        elif kind == "cost-state":
            self._cost(record)
        elif kind == "file-history-delta":
            self._file(record.get("trackingPath"))
        elif kind == "file-history-snapshot":
            snapshot = record.get("snapshot")
            backups = snapshot.get("trackedFileBackups") if isinstance(snapshot, dict) else None
            for path in (backups if isinstance(backups, dict) else ()):
                self._file(path)
        elif kind == "pr-link":
            repo, number = _text(record.get("prRepository")), record.get("prNumber")
            if repo and (isinstance(number, int) and not isinstance(number, bool) or _text(number)):
                _add(s["prs"], "%s#%s" % (safe(repo), safe(str(number))))
        elif kind == "frame-link":
            url = _text(record.get("frameUrl"))
            if url:
                _add(s["artifacts"], {"title": safe(_text(record.get("title")) or ""), "url": url})
        elif kind == "continued-in":
            s["continued_in"] = _text(record.get("continuedInSessionId")) or s["continued_in"]
        elif kind == "tools-used":
            tools = record.get("tools")
            for name in (tools if isinstance(tools, list) else ()):
                if _text(name):
                    _add(s["tools"], safe(name))

    def _title(self, source: str, value) -> None:
        if _text(value):
            self.s[source] = clean_text(value, 300)

    def _file(self, path) -> None:
        if _text(path):
            _add(self.s["files"], safe(path), MAX_FILES)

    def _cost(self, record: dict) -> None:
        usage = record.get("modelUsage")
        totals = ("totalCostUSD", "totalAPIDuration", "totalLinesAdded", "totalLinesRemoved")
        if not isinstance(usage, dict) and not any(k in record for k in totals):
            return  # nothing recognisable: keep the last real cost-state
        models = {}
        for name, used in (usage.items() if isinstance(usage, dict) else ()):
            if isinstance(used, dict):
                models[safe(str(name))] = {"input": _number(used.get("inputTokens")),
                                           "output": _number(used.get("outputTokens"))}
        self.s["cost"] = {"usd": _number(record.get("totalCostUSD")), "api_ms": _number(record.get("totalAPIDuration")),
                          "lines_added": _number(record.get("totalLinesAdded")),
                          "lines_removed": _number(record.get("totalLinesRemoved")), "models": models}

    def _message(self, record: dict, kind: str) -> None:
        s = self.s
        s["messages"] += 1
        ts = parse_ts(record.get("timestamp"))
        if ts is not None:
            s["first_ts"] = ts if s["first_ts"] is None else min(s["first_ts"], ts)
            s["last_ts"] = ts if s["last_ts"] is None else max(s["last_ts"], ts)
        for field in ("version", "entrypoint"):
            if s[field] is None:
                s[field] = _text(record.get(field))
        inner = _text(record.get("sessionId"))
        if inner and inner != s["id"]:
            _add(s["inner_ids"], inner)
        if kind == "user":
            text = prompt_text(record)
            if text is not None:
                s["prompts"] += 1
                s["last_prompt"] = clean_text(text, 1000)
                if s["first_prompt"] is None:
                    s["first_prompt"] = s["last_prompt"]
            return
        blocks = content_blocks(record)
        if any(b.get("type") == "text" for b in blocks):
            s["replies"] += 1
        s["subagents"] += sum(1 for b in blocks if b.get("type") == "tool_use" and b.get("name") in SUBAGENT_TOOLS)

    # -- reading

    def meta(self) -> dict:
        s = self.s
        for source in ("custom", "agent", "ai"):
            if s[source]:
                title, title_source = s[source], source
                break
        else:
            if s["first_prompt"]:
                title, title_source = clean_text(s["first_prompt"], 60), "prompt"
            else:
                title, title_source = "", "none"
        return {
            "key": s["key"], "id": s["id"], "folder": s["folder"], "inner_ids": list(s["inner_ids"]),
            "title": title, "title_source": title_source,
            "home": next((c for c in s["cwds"] if encode_dir(c) == s["folder"]), None),
            "cwds": list(s["cwds"]), "branch": s["branch"],
            "branches": list(s["branches"]), "first_ts": s["first_ts"], "last_ts": s["last_ts"],
            "prompts": s["prompts"], "replies": s["replies"], "subagents": s["subagents"],
            "version": s["version"], "entrypoint": s["entrypoint"],
            "permission_mode": s["permission_mode"] or s["mode"], "cost": copy.deepcopy(s["cost"]),
            "files": list(s["files"]), "prs": list(s["prs"]), "artifacts": copy.deepcopy(s["artifacts"]),
            "continued_in": s["continued_in"], "tools": list(s["tools"]),
            "first_prompt": s["first_prompt"], "last_prompt": s["last_prompt"],
            "stub": s["messages"] == 0, "history_only": False,
        }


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
