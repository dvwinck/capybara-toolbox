#!/usr/bin/env python3
# session-finder 0.2.0 - find, read and resume any Claude Code session from a two-panel terminal browser
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Diogo Winck
"""session-finder: indexes the transcripts Claude Code keeps under `<claude dir>/projects/` and lets you find
any session by words from its conversation and an approximate date, read it, and resume it with
`claude --resume`, from a two-panel terminal browser in the spirit of Midnight Commander.

It never changes Claude Code's data. Its own files (the index) live in `<claude dir>/session-finder/`.

Python 3.9+ standard library only; no network.

Usage:
  python3 -I session_finder.py [--query TEXT]      # the browser (needs a terminal)
  python3 -I session_finder.py --help [--lang en|pt-BR] [--claude-dir DIR]

Every command takes --lang en|pt-BR (default: CAPYBARA_LANG, then en) and --claude-dir DIR (default:
CLAUDE_CONFIG_DIR, then ~/.claude).

Exit codes: 0 ok, 1 nothing found (or a resume that could not start), 2 usage error or no terminal.
"""
from __future__ import annotations

import copy
import json
import locale
import math
import os
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import textwrap
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

# ---------------------------------------------------------------- constants and messages

VERSION = "0.2.0"

LANGS = ("en", "pt-BR")
DEFAULT_LANG = LANGS[0]
ENV_LANG = "CAPYBARA_LANG"  # one shell-wide default for every Capybara Toolbox script
CLI_LANG = DEFAULT_LANG  # set once per run by main()

ENV_CONFIG = "CLAUDE_CONFIG_DIR"
TESTED_CLAUDE = "2.1.334"  # the Claude Code version the transcript format was checked against
SCHEMA = 2  # version of the index layout; another number means rebuild (2: the meta keeps the handoff notes)
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

MSG = {
    "en": {
        "usage": "usage: session-finder [--lang en|pt-BR] [--claude-dir DIR] [COMMAND]\n"
                 "  (no command) [--query TEXT]   the two-panel browser\n"
                 "  search WORDS... [--json] [--limit N] [--order time|relevance] [--all]\n"
                 "  show ID [--json]\n"
                 "  index [--rebuild]\n"
                 "  purge\n"
                 "  install [--bin-dir DIR]   copy this script and write the `session-finder` launcher (default ~/.local/bin)\n"
                 "  uninstall [--bin-dir DIR] [--purge]\n"
                 "  status [--bin-dir DIR]",
        "error": "error: {e}",
        "bad_flag": "--lang takes en or pt-BR",
        "bad_option": "{option} needs a value",
        "no_claude_dir": "no Claude config directory at {path} (check --claude-dir or CLAUDE_CONFIG_DIR)",
        "bad_command": "unknown command or arguments: {command} (see --help)",
        "bad_date": "not a date: {token}",
        "index_rebuilt": "the index was damaged or from another version and has been rebuilt",
        "bad_limit": "--limit takes a positive integer",
        "bad_order": "--order takes time or relevance",
        "no_match": "no sessions found",
        "untitled": "(untitled)",
        "bad_id": "a session id is 8 to 36 hexadecimal digits and dashes: {id}",
        "show_missing": "no session starts with {id}",
        "show_ambiguous": "{id} matches {count} sessions; give one of these keys:",
        "no": "no",
        "running_unknown": "unknown",
        "index_done": "index: {added} added, {appended} appended, {rebuilt} rebuilt, {removed} removed, {history} from the history",
        "index_progress": "indexing: {done} of {total} files",
        "index_busy": "another session-finder is updating the index; try again in a moment",
        "purged": "removed {count} index files",
        "install_done": "installed: launcher {launcher}, copy {copy}",
        "install_foreign": "{path} is not a session-finder launcher; nothing was changed (move it away or use --bin-dir)",
        "install_path": "{dir} is not on your PATH. Add this line to your shell profile:\n  {line}",
        "uninstall_removed": "removed {path}",
        "uninstall_kept": "kept {path}: it is not a session-finder launcher",
        "uninstall_none": "nothing to remove",
        "st_launcher_ok": "launcher: {path} (on PATH)",
        "st_launcher_nopath": "launcher: {path} (not on PATH)",
        "st_launcher_none": "launcher: not installed ({path})",
        "st_launcher_foreign": "launcher: {path} is not a session-finder launcher",
        "st_copy_ok": "copy: {path} (version {version})",
        "st_copy_stale": "copy: {path} (version {version}, this script is {current}): run install again",
        "st_copy_none": "copy: not installed ({path})",
        "st_copy_unknown": "copy: {path} has no readable version: run install again",
        "st_index": "index: {count} sessions, {size}, FTS5 {fts}",
        "st_index_none": "index: none yet",
        "st_index_bad": "index: unreadable (it is rebuilt on the next run)",
        "yes": "yes",
        "f_key": "Key",
        "f_id": "Id",
        "f_folder": "Folder",
        "f_inner_ids": "Inner ids",
        "f_title": "Title",
        "f_title_source": "Title from",
        "f_home": "Directory",
        "f_cwds": "Directories",
        "f_branch": "Branch",
        "f_branches": "Branches",
        "f_first_ts": "Started",
        "f_last_ts": "Last activity",
        "f_prompts": "Prompts",
        "f_replies": "Replies",
        "f_subagents": "Subagents",
        "f_version": "Version",
        "f_entrypoint": "Entrypoint",
        "f_permission_mode": "Permissions",
        "f_cost": "Cost",
        "f_files": "Files",
        "f_prs": "PRs",
        "f_artifacts": "Artifacts",
        "f_continued_in": "Continued in",
        "f_tools": "Tools",
        "f_first_prompt": "First prompt",
        "f_last_prompt": "Last prompt",
        "f_stub": "Stub",
        "f_history_only": "History only",
        "f_running": "Running",
        "f_handoffs": "Handoff notes",
        "view_you": "You",
        "view_claude": "Claude",
        "view_thinking": "thinking",
        "wd0": "Mon",
        "wd1": "Tue",
        "wd2": "Wed",
        "wd3": "Thu",
        "wd4": "Fri",
        "wd5": "Sat",
        "wd6": "Sun",
        "no_date": "no date",
        "mk_running": "running now",
        "mk_sdk": "started by the SDK",
        "mk_continued": "continued in another session",
        "mk_gone": "directory gone",
        "mk_history": "known only from the prompt history",
        "d_active": "Period",
        "d_other_cwds": "Other directories",
        "d_gone": "gone",
        "d_running": "pid {pid}, {kind}, in {cwd}{since}",
        "d_since": ", since {when}",
        "d_handoff": "Handoff",
        "d_handoff_status": "Status",
        "d_handoff_done": "Done",
        "d_older_notes": "{count} older",
        "d_more_items": "and {count} more",
        "ts_custom": "named by you",
        "ts_agent": "agent name",
        "ts_ai": "generated title",
        "ts_prompt": "first prompt",
        "r_home_gone": "the directory of this session no longer exists",
        "r_history_only": "this session is known only from the prompt history and cannot be resumed",
        "r_no_claude": "the claude command was not found",
        "r_running": "this session is open now",
        "r_running_unknown": "this session may be open somewhere else: whether its process is alive cannot be checked from here",
        "ui_tty": "the browser needs a terminal; use the search or show command to print results",
        "ui_indexing": "indexing {done}/{total}",
        "ui_busy": "another session-finder is updating the index; showing what it has",
        "ui_index_failed": "the index could not be updated: {e}",
        "no_fts": "this SQLite has no FTS5: search is slower and not ranked",
        "ui_count": "{count} sessions",
        "ui_by_time": "by time",
        "ui_by_relevance": "by relevance",
        "ui_hidden": "all",
        "ui_detail": "Detail",
        "ui_loading": "reading the transcript...",
        "ui_copied": "copied: {command}",
        "ui_not_copied": "no clipboard tool was found; the command is:",
        "ui_copied_plain": "the command was copied to the clipboard:",
        "ui_command": "the command:",
        "ui_pid": "pid {pid} ({kind})",
        "ui_where": "directory: {cwd}",
        "ui_since": "since {when}",
        "ui_here": "resume here: {here}",
        "ui_here_warning": "the session will then run with the settings and hooks of that directory",
        "ui_no_here": "the directory this tool started in cannot be used either",
        "ui_match": "match {n}/{total}",
        "ui_no_terms": "no search terms",
        "ui_search_error": "search failed: {e}",
        "ui_resume_failed": "could not resume: {e}",
        "ui_also": "also: {words}",
        "b_ok": "OK",
        "b_cancel": "Cancel",
        "b_fork": "Fork",
        "b_anyway": "Resume anyway",
        "b_here": "Resume here",
        "k_view": "Enter/F3 view",
        "k_resume": "F5 resume",
        "k_copy": "y copy",
        "k_search": "/ search",
        "k_order": "F2 order",
        "k_hidden": "a all",
        "k_panel": "Tab panel",
        "k_quit": "F10 quit",
        "k_match": "n/N match",
        "k_tool": "Enter tool",
        "k_thinking": "t thinking",
        "k_ends": "g/G top/end",
        "k_back": "q back",
    },
    "pt-BR": {
        "usage": "uso: session-finder [--lang en|pt-BR] [--claude-dir DIR] [COMANDO]\n"
                 "  (sem comando) [--query TEXTO]   o navegador de dois paineis\n"
                 "  search PALAVRAS... [--json] [--limit N] [--order time|relevance] [--all]\n"
                 "  show ID [--json]\n"
                 "  index [--rebuild]\n"
                 "  purge\n"
                 "  install [--bin-dir PASTA]   copia este script e escreve o lancador `session-finder` (padrao ~/.local/bin)\n"
                 "  uninstall [--bin-dir PASTA] [--purge]\n"
                 "  status [--bin-dir PASTA]",
        "error": "erro: {e}",
        "bad_flag": "--lang aceita en ou pt-BR",
        "bad_option": "{option} precisa de um valor",
        "no_claude_dir": "nao existe diretorio de configuracao do Claude em {path} (confira --claude-dir ou CLAUDE_CONFIG_DIR)",
        "bad_command": "comando ou argumentos desconhecidos: {command} (veja --help)",
        "bad_date": "data invalida: {token}",
        "index_rebuilt": "o indice estava danificado ou era de outra versao e foi refeito",
        "bad_limit": "--limit aceita um inteiro positivo",
        "bad_order": "--order aceita time ou relevance",
        "no_match": "nenhuma sessao encontrada",
        "untitled": "(sem titulo)",
        "bad_id": "um id de sessao tem de 8 a 36 digitos hexadecimais e tracos: {id}",
        "show_missing": "nenhuma sessao comeca com {id}",
        "show_ambiguous": "{id} corresponde a {count} sessoes; informe uma destas chaves:",
        "no": "nao",
        "running_unknown": "desconhecido",
        "index_done": "indice: {added} novas, {appended} acrescidas, {rebuilt} refeitas, {removed} removidas, {history} do historico",
        "index_progress": "indexando: {done} de {total} arquivos",
        "index_busy": "outro session-finder esta atualizando o indice; tente de novo em instantes",
        "purged": "{count} arquivos do indice removidos",
        "install_done": "instalado: lancador {launcher}, copia {copy}",
        "install_foreign": "{path} nao e um lancador do session-finder; nada foi alterado (mova o arquivo ou use --bin-dir)",
        "install_path": "{dir} nao esta no seu PATH. Acrescente esta linha ao perfil do seu shell:\n  {line}",
        "uninstall_removed": "removido {path}",
        "uninstall_kept": "mantido {path}: nao e um lancador do session-finder",
        "uninstall_none": "nada a remover",
        "st_launcher_ok": "lancador: {path} (no PATH)",
        "st_launcher_nopath": "lancador: {path} (fora do PATH)",
        "st_launcher_none": "lancador: nao instalado ({path})",
        "st_launcher_foreign": "lancador: {path} nao e um lancador do session-finder",
        "st_copy_ok": "copia: {path} (versao {version})",
        "st_copy_stale": "copia: {path} (versao {version}, este script e {current}): rode install de novo",
        "st_copy_none": "copia: nao instalada ({path})",
        "st_copy_unknown": "copia: {path} nao tem versao legivel: rode install de novo",
        "st_index": "indice: {count} sessoes, {size}, FTS5 {fts}",
        "st_index_none": "indice: ainda nao existe",
        "st_index_bad": "indice: ilegivel (e refeito na proxima execucao)",
        "yes": "sim",
        "f_key": "Chave",
        "f_id": "Id",
        "f_folder": "Pasta",
        "f_inner_ids": "Ids internos",
        "f_title": "Titulo",
        "f_title_source": "Titulo de",
        "f_home": "Diretorio",
        "f_cwds": "Diretorios",
        "f_branch": "Branch",
        "f_branches": "Branches",
        "f_first_ts": "Inicio",
        "f_last_ts": "Ultima atividade",
        "f_prompts": "Prompts",
        "f_replies": "Respostas",
        "f_subagents": "Subagentes",
        "f_version": "Versao",
        "f_entrypoint": "Origem",
        "f_permission_mode": "Permissoes",
        "f_cost": "Custo",
        "f_files": "Arquivos",
        "f_prs": "PRs",
        "f_artifacts": "Artefatos",
        "f_continued_in": "Continuada em",
        "f_tools": "Ferramentas",
        "f_first_prompt": "Primeiro prompt",
        "f_last_prompt": "Ultimo prompt",
        "f_stub": "Vazia",
        "f_history_only": "So historico",
        "f_handoffs": "Notas de handoff",
        "f_running": "Ativa",
        "view_you": "Voce",
        "view_claude": "Claude",
        "view_thinking": "pensando",
        "wd0": "seg",
        "wd1": "ter",
        "wd2": "qua",
        "wd3": "qui",
        "wd4": "sex",
        "wd5": "sab",
        "wd6": "dom",
        "no_date": "sem data",
        "mk_running": "ativa agora",
        "mk_sdk": "iniciada pelo SDK",
        "mk_continued": "continuada em outra sessao",
        "mk_gone": "diretorio removido",
        "mk_history": "conhecida so pelo historico de prompts",
        "d_active": "Periodo",
        "d_other_cwds": "Outros diretorios",
        "d_gone": "nao existe mais",
        "d_running": "pid {pid}, {kind}, em {cwd}{since}",
        "d_handoff": "Handoff",
        "d_handoff_status": "Status",
        "d_handoff_done": "Feito",
        "d_older_notes": "mais {count} antigas",
        "d_more_items": "e mais {count}",
        "d_since": ", desde {when}",
        "ts_custom": "nome dado por voce",
        "ts_agent": "nome do agente",
        "ts_ai": "titulo gerado",
        "ts_prompt": "primeiro prompt",
        "r_home_gone": "o diretorio desta sessao nao existe mais",
        "r_history_only": "esta sessao so existe no historico de prompts e nao pode ser retomada",
        "r_no_claude": "o comando claude nao foi encontrado",
        "r_running": "esta sessao esta aberta agora",
        "r_running_unknown": "esta sessao pode estar aberta em outro lugar: daqui nao da para conferir se o processo dela esta vivo",
        "ui_tty": "o navegador precisa de um terminal; use o comando search ou show para imprimir resultados",
        "ui_indexing": "indexando {done}/{total}",
        "ui_busy": "outro session-finder esta atualizando o indice; mostrando o que ele tem",
        "ui_index_failed": "o indice nao pode ser atualizado: {e}",
        "no_fts": "este SQLite nao tem FTS5: a busca e mais lenta e sem ordem de relevancia",
        "ui_count": "{count} sessoes",
        "ui_by_time": "por data",
        "ui_by_relevance": "por relevancia",
        "ui_hidden": "todas",
        "ui_detail": "Detalhe",
        "ui_loading": "lendo a transcricao...",
        "ui_copied": "copiado: {command}",
        "ui_not_copied": "nenhuma ferramenta de area de transferencia foi encontrada; o comando e:",
        "ui_copied_plain": "o comando foi copiado para a area de transferencia:",
        "ui_command": "o comando:",
        "ui_pid": "pid {pid} ({kind})",
        "ui_where": "diretorio: {cwd}",
        "ui_since": "desde {when}",
        "ui_here": "retomar aqui: {here}",
        "ui_here_warning": "a sessao vai rodar com as configuracoes e hooks desse diretorio",
        "ui_no_here": "o diretorio onde esta ferramenta foi aberta tambem nao pode ser usado",
        "ui_match": "ocorrencia {n}/{total}",
        "ui_no_terms": "nenhum termo de busca",
        "ui_search_error": "a busca falhou: {e}",
        "ui_resume_failed": "nao foi possivel retomar: {e}",
        "ui_also": "tambem: {words}",
        "b_ok": "OK",
        "b_cancel": "Cancelar",
        "b_fork": "Fork",
        "b_anyway": "Retomar assim mesmo",
        "b_here": "Retomar aqui",
        "k_view": "Enter/F3 ver",
        "k_resume": "F5 retomar",
        "k_copy": "y copiar",
        "k_search": "/ buscar",
        "k_order": "F2 ordem",
        "k_hidden": "a todas",
        "k_panel": "Tab painel",
        "k_quit": "F10 sair",
        "k_match": "n/N ocorrencia",
        "k_tool": "Enter ferramenta",
        "k_thinking": "t raciocinio",
        "k_ends": "g/G inicio/fim",
        "k_back": "q voltar",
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
_UNSAFE_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200e\u200f\ud800-\udfff]")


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
    """Transcript text as data: control characters (but not newline or tab), the bidirectional overrides and
    lone surrogates (json.loads makes them from the escape of a cut surrogate pair; no encoder takes them) become
    U+FFFD, so that nothing in a transcript can move the cursor, reorder what is shown or fail to encode."""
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
MAX_HANDOFFS = 20  # handoff notes kept per session (first written first)
# A note of housekeeping's handoff is `<yyyy-mm-dd>-<hhmmss>[-<n>][_<session>].md`; its `write` prints where it saved
# it, as `note saved to <path>` (pt-BR `nota gravada em <path>`) or as `"path": "<path>"` with --json
HANDOFF_NAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2}-\d{6})(?:-(\d+))?(?:_[a-z0-9.-]+)?\.md")
HANDOFF_SAVED_RE = re.compile(r'^(?:note saved to|nota gravada em) (/.+\.md)[ \t\r]*$|"path": "(/[^"\n]+\.md)"', re.M)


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

    Display text (titles, branches, files, tool names) goes through safe(); the working directories, the
    artifact URLs and the paths of the handoff notes are kept exactly as written because something acts on them
    (`cd`, opening a link, reading a note), so every reader of those three must treat them as untrusted."""

    def __init__(self, key: str, sid: str, folder: str):
        self.s = {
            "key": key, "id": sid, "folder": folder, "inner_ids": [],
            "custom": None, "agent": None, "ai": None, "first_prompt": None, "last_prompt": None,
            "cwds": [], "branch": None, "branches": [], "first_ts": None, "last_ts": None,
            "messages": 0, "prompts": 0, "replies": 0, "subagents": 0,
            "version": None, "entrypoint": None, "permission_mode": None, "mode": None, "cost": None,
            "files": [], "prs": [], "artifacts": [], "continued_in": None, "tools": [], "handoffs": [],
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
            for block in content_blocks(record):
                if block.get("type") == "tool_result":  # an error too: `write` exits 1 on an unverified citation
                    self._handoffs(_result_text(block))
            return
        blocks = content_blocks(record)
        if any(b.get("type") == "text" for b in blocks):
            s["replies"] += 1
        s["subagents"] += sum(1 for b in blocks if b.get("type") == "tool_use" and b.get("name") in SUBAGENT_TOOLS)

    def _handoffs(self, text: str) -> None:
        """The handoff notes a tool result says were saved. The path is kept exactly as printed, like a working
        directory, because it is opened later: every reader must treat it as untrusted."""
        if "saved to " not in text and "gravada em " not in text and '"path"' not in text:
            return  # cheap filter: most tool results are long and none of these
        for m in HANDOFF_SAVED_RE.finditer(text):
            path = m.group(1)
            if path is None:
                try:
                    path = json.loads('"%s"' % m.group(2))
                except (ValueError, RecursionError):
                    continue
            if isinstance(path, str) and len(path) <= 4096 and HANDOFF_NAME_RE.fullmatch(path.rpartition("/")[2]):
                _add(self.s["handoffs"], path, MAX_HANDOFFS)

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
            "continued_in": s["continued_in"], "tools": list(s["tools"]), "handoffs": list(s["handoffs"]),
            "first_prompt": s["first_prompt"], "last_prompt": s["last_prompt"],
            "stub": s["messages"] == 0, "history_only": False,
        }


# ---------------------------------------------------------------- index

BUSY_TIMEOUT = 2.0  # seconds a writer waits for another one before update() reports busy
TOOL_SUMMARY = 200  # characters kept of a tool call's summary
SUMMARY_FIELDS = ("command", "file_path", "path", "pattern", "url", "description")
HISTORY = "history.jsonl"  # the prompt history, and its key in `info`
HISTORY_KEY = "history:"  # prefix of the key of a session known only from the prompt history
HISTORY_FORMAT = 2  # how history lines are indexed; an index that read the history another way reads it again
# (2: a bash-mode line, `!command`, is a tool line)
_SURROGATE_RE = re.compile("[\ud800-\udfff]")
# what may go wrong with one file's content (a value SQLite cannot bind, a record of an unexpected shape): that
# file is skipped and keeps its row, the rest of the run is committed
FILE_ERRORS = (OSError, ValueError, TypeError, sqlite3.InterfaceError, sqlite3.ProgrammingError, sqlite3.DataError)
_SLASH_RE = re.compile(r"/[A-Za-z0-9][\w:-]*(?:\s|$)")  # `/clear`, `/resume ID`; not a path such as `/tmp/x`

TABLES_SQL = (
    "CREATE TABLE info(k TEXT PRIMARY KEY, v TEXT)",
    "CREATE TABLE files(key TEXT PRIMARY KEY, sid TEXT, inode INTEGER, size INTEGER, mtime_ns INTEGER,"
    " offset INTEGER, state TEXT, meta TEXT, last_ts REAL)",
    "CREATE TABLE messages(id INTEGER PRIMARY KEY, key TEXT, ts REAL, role TEXT, offset INTEGER, text TEXT)",
    "CREATE INDEX messages_key ON messages(key)",
)
FTS_SQL = (  # the external-content table and its triggers, as in the SQLite FTS5 documentation
    "CREATE VIRTUAL TABLE messages_fts USING fts5(text, content='messages', content_rowid='id',"
    " tokenize='unicode61 remove_diacritics 2')",
    "CREATE VIRTUAL TABLE messages_vocab USING fts5vocab(messages_fts, 'row')",
    "CREATE TRIGGER messages_ai AFTER INSERT ON messages BEGIN"
    " INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text); END",
    "CREATE TRIGGER messages_ad AFTER DELETE ON messages BEGIN"
    " INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text); END",
    "CREATE TRIGGER messages_au AFTER UPDATE ON messages BEGIN"
    " INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text);"
    " INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text); END",
)


def index_path(cdir: Path) -> Path:
    return tool_dir(cdir) / "index.sqlite"


def has_fts5(conn) -> bool:
    """True when this SQLite can build the full-text tables the index uses: FTS5 with the unicode61 tokenizer
    that removes diacritics, and fts5vocab. Probed with temporary tables, so the database is not touched."""
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.sf_probe USING fts5(text, tokenize='unicode61 remove_diacritics 2')")
    except sqlite3.Error:
        return False
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.sf_probe_vocab USING fts5vocab(sf_probe, 'row')")
        conn.execute("SELECT count(*) FROM temp.sf_probe_vocab").fetchone()
        return True
    except sqlite3.Error:
        return False
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.sf_probe_vocab")
        conn.execute("DROP TABLE IF EXISTS temp.sf_probe")


def tool_line(block: dict) -> str:
    """`name: summary` for a tool call, the summary being the first present of SUMMARY_FIELDS in its input
    (capped); the bare name when none is."""
    name = block["name"]
    given = block.get("input")
    given = given if isinstance(given, dict) else {}
    summary = next((v for v in (given.get(f) for f in SUMMARY_FIELDS) if _text(v) and v.strip()), None)
    return "%s: %s" % (name, summary[:TOOL_SUMMARY]) if summary else name


def index_entries(record: dict) -> list:
    """The searchable (role, text) pairs of one record: a real prompt ("user"), each text block of a main-chain
    assistant record ("claude") and each of its tool calls ("tool"). Nothing from thinking, tool results,
    attachments, meta or sidechain records."""
    text = prompt_text(record)
    if text is not None:
        return [("user", text)]
    if record.get("type") != "assistant" or record.get("isMeta") or record.get("isSidechain"):
        return []
    entries = []
    for block in content_blocks(record):
        kind = block.get("type")
        if kind == "text" and _text(block.get("text")) and block["text"].strip():
            entries.append(("claude", block["text"]))
        elif kind == "tool_use" and _text(block.get("name")):
            entries.append(("tool", tool_line(block)))
    return entries


def _unchanged(st, inode, size, mtime_ns) -> bool:
    return (st.st_ino, st.st_size, st.st_mtime_ns) == (inode, size, mtime_ns)


def _grown(path, st, inode, size, offset) -> bool:
    """Whether a file only grew since it was read up to `offset`: same inode, not smaller than it was, and the
    byte before the offset still ends a line. Anything else means it was rewritten and is read whole."""
    if None in (inode, size, offset) or st.st_ino != inode or st.st_size < max(size, offset):
        return False
    if offset == 0:
        return True
    try:
        with open(path, "rb") as fh:
            fh.seek(offset - 1)
            return fh.read(1) == b"\n"
    except OSError:
        return False


def scan_transcripts(cdir: Path) -> dict:
    """{key: (path, folder, sid, stat)} for every regular `projects/<folder>/<uuid>.jsonl` (symlinks, whether
    to a folder or to a file, are skipped)."""
    found = {}
    try:
        folders = list(os.scandir(cdir / "projects"))
    except OSError:
        return found
    for folder in folders:
        if _SURROGATE_RE.search(folder.name):
            continue  # a name that is not UTF-8 (os.scandir escapes it): no key SQLite can store maps back to it
        try:
            if not folder.is_dir(follow_symlinks=False):
                continue
            entries = list(os.scandir(folder.path))
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if not name.endswith(".jsonl") or not UUID_RE.fullmatch(name[:-6]):
                continue
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            found["projects/%s/%s" % (folder.name, name)] = (Path(entry.path), folder.name, name[:-6], st)
    return found


class _Stale(Exception):
    """An index file of another schema or full-text layout: it is replaced."""


class Damaged(sqlite3.DatabaseError):
    """A stored value the index never writes (a meta that is not a JSON object): the file is damaged."""


def damaged(exc) -> bool:
    """Whether an error says the index file itself is damaged: SQLite's own word for it (SQLITE_CORRUPT or
    SQLITE_NOTADB, a plain DatabaseError), a stored text that is not UTF-8 (the index only ever stores UTF-8) or
    a stored value of the wrong shape (Damaged). Never a locked, busy, read-only or full database, nor a mistake in
    a statement: those are other errors, and throwing the index away would not cure them."""
    if isinstance(exc, sqlite3.OperationalError):
        return str(exc).startswith("Could not decode to UTF-8")
    return type(exc) in (sqlite3.DatabaseError, Damaged)


def stored_json(text) -> dict:
    """A meta or state the index wrote, parsed: Damaged when it is not a JSON object."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise Damaged("damaged value in the index")
    return value


class Index:
    """The SQLite index of every session: one `files` row per transcript (or history-only session) with the
    MetaBuilder state and the byte where reading stopped, and one `messages` row per searchable entry.

    One writer at a time (`BEGIN IMMEDIATE`); readers never wait (WAL). A corrupt file or one of another schema
    is deleted and rebuilt (`reset`); damage found later, by a read or an update, is the caller's to see
    (`damaged`) and to cure with `rebuild`. The folder is private (0700) and so are the files (0600). The folder
    is made inside an existing Claude config directory, never the directory itself (FileNotFoundError)."""

    def __init__(self, path: Path, fts: Optional[bool] = None):
        self.path = Path(path)
        self.conn = None
        self.fts = False
        self.reset = False
        self.want_fts = fts
        folder = self.path.parent
        try:
            folder.mkdir(mode=0o700)
            os.chmod(folder, 0o700)
        except FileExistsError:
            pass  # there already, or made meanwhile by another instance
        try:
            self._open(fts)
        except sqlite3.OperationalError:
            raise  # locked, read-only, I/O: not a reason to throw the index away
        except (_Stale, sqlite3.DatabaseError):
            self._discard()
            self._open(fts)
            self.reset = True
        self._private()

    # -- opening

    def _open(self, fts) -> None:
        try:
            os.close(os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        conn = sqlite3.connect(str(self.path), timeout=BUSY_TIMEOUT, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode=WAL").fetchone()
            want = has_fts5(conn) if fts is None else bool(fts)
            if not self._tables(conn):
                self._create(conn, want)
            tables = self._tables(conn)
            row = conn.execute("SELECT v FROM info WHERE k = 'schema'").fetchone() if "info" in tables else None
            if (row is None or row[0] != str(SCHEMA) or not {"files", "messages"} <= tables
                    or ("messages_fts" in tables) != want):
                raise _Stale()
        except BaseException:
            conn.close()
            raise
        self.conn, self.fts = conn, want

    @staticmethod
    def _tables(conn) -> set:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}

    def _create(self, conn, fts: bool) -> None:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if not self._tables(conn):  # another process may have created it meanwhile
                for sql in TABLES_SQL + (FTS_SQL if fts else ()):
                    conn.execute(sql)
                conn.execute("INSERT INTO info(k, v) VALUES ('schema', ?)", (str(SCHEMA),))
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    def rebuild(self) -> None:
        """Throw this index away and open an empty one, as opening does with a file it cannot use (`reset`)."""
        self.close()
        self._discard()
        self._open(self.want_fts)
        self.reset = True
        self._private()

    def _discard(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(str(self.path) + suffix)
            except FileNotFoundError:
                pass

    def _private(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.chmod(str(self.path) + suffix, 0o600)
            except FileNotFoundError:
                pass

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    # -- reading

    def sessions(self) -> list:
        """The meta of every session, the most recent first."""
        rows = self.conn.execute("SELECT meta FROM files ORDER BY last_ts IS NULL, last_ts DESC, key")
        return [stored_json(meta) for (meta,) in rows]

    def session(self, key: str) -> Optional[dict]:
        row = self.conn.execute("SELECT meta FROM files WHERE key = ?", (key,)).fetchone()
        return stored_json(row[0]) if row else None

    # -- updating

    def update(self, cdir: Path, progress=None, should_stop=None) -> dict:
        """Bring the index up to date with `cdir`: new transcripts are read whole, grown ones from where reading
        stopped, rewritten ones again from the start, and vanished ones are dropped; then the prompt history.
        One transaction: when another writer holds the index, nothing changes and `busy` is True; an error rolls
        everything back. `should_stop()`, asked before each transcript, ends the run there: the transcripts
        already read are committed (each is whole) and the rest, the removals and the history wait for the next
        run, which goes on from there."""
        cdir = Path(cdir)
        counts = {"added": 0, "appended": 0, "rebuilt": 0, "removed": 0, "history": 0, "busy": False}
        try:
            self.conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc) or "busy" in str(exc):
                counts["busy"] = True
                return counts
            raise
        try:
            found = scan_transcripts(cdir)
            known = {row[0]: row for row in self.conn.execute(
                "SELECT key, inode, size, mtime_ns, offset, state FROM files WHERE key LIKE 'projects/%'")}
            for done, key in enumerate(sorted(found), 1):
                if should_stop is not None and should_stop():
                    self.conn.execute("COMMIT")
                    self._private()
                    return counts
                kind = self._transcript(key, found[key], known.get(key))
                if kind:
                    counts[kind] += 1
                if progress:
                    progress(done, len(found))
            for key in sorted(set(known) - set(found)):
                self._drop(key)
                counts["removed"] += 1
            # a removed transcript may leave its session known only from the history, whose lines were skipped
            self.conn.execute("SAVEPOINT sf_history")
            try:
                counts["history"] = self._history(cdir / HISTORY, whole=counts["removed"] > 0)
            except FILE_ERRORS:  # the history stays as it was; the next run tries again
                self.conn.execute("ROLLBACK TO sf_history")
            self.conn.execute("RELEASE sf_history")
            self.conn.execute("COMMIT")
        except BaseException:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise
        self._private()
        return counts

    def _drop(self, key: str) -> None:
        self.conn.execute("DELETE FROM messages WHERE key = ?", (key,))
        self.conn.execute("DELETE FROM files WHERE key = ?", (key,))

    def _transcript(self, key: str, found: tuple, row) -> Optional[str]:
        """Index one transcript; the kind of change ("added", "appended", "rebuilt"), or None when nothing was
        read (unchanged, or unreadable or failing with one of FILE_ERRORS: then its row stays as it was)."""
        path, folder, sid, st = found
        builder, start, kind = None, 0, "added"
        if row is not None:
            _, inode, size, mtime_ns, offset, state = row
            if _unchanged(st, inode, size, mtime_ns):
                return None
            kind = "rebuilt"
            if _grown(path, st, inode, size, offset):
                if st.st_size == offset:  # touched: no new bytes
                    self.conn.execute("UPDATE files SET size = ?, mtime_ns = ? WHERE key = ?",
                                      (st.st_size, st.st_mtime_ns, key))
                    return None
                try:
                    builder, start, kind = MetaBuilder.from_state(json.loads(state)), offset, "appended"
                except (ValueError, TypeError, KeyError):
                    builder = None
        if builder is None:
            builder = MetaBuilder(key, sid, folder)
        self.conn.execute("SAVEPOINT sf_file")
        try:
            if kind == "rebuilt":
                self.conn.execute("DELETE FROM messages WHERE key = ?", (key,))
            offset = self._read(key, path, builder, start)
            meta = builder.meta()
            self.conn.execute(
                "INSERT OR REPLACE INTO files(key, sid, inode, size, mtime_ns, offset, state, meta, last_ts)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (key, sid, st.st_ino, max(st.st_size, offset), st.st_mtime_ns, offset,
                 json.dumps(builder.state()), json.dumps(meta), meta["last_ts"]))
        except FILE_ERRORS:
            self.conn.execute("ROLLBACK TO sf_file")
            self.conn.execute("RELEASE sf_file")
            return None
        self.conn.execute("RELEASE sf_file")
        return None if kind == "appended" and offset == start else kind  # only a partial line grew

    def _read(self, key: str, path: Path, builder: MetaBuilder, start: int) -> int:
        """Feed the complete lines from `start` to the builder and store their entries; the byte after the last
        one (never past a line still being written)."""
        offset, rows = start, []
        for line_offset, next_offset, record in iter_records(path, start):
            builder.feed(record)
            ts = parse_ts(record.get("timestamp"))
            rows.extend((key, ts, role, line_offset, text) for role, text in index_entries(record))
            offset = next_offset
            if len(rows) >= 500:
                self._insert(rows)
        self._insert(rows)
        return offset

    def _insert(self, rows: list) -> None:
        """Store message rows. Every indexed text passes here, and a lone surrogate (which SQLite cannot bind)
        becomes U+FFFD. Meta and state are bound as ASCII JSON, and keys come from UUID names and UTF-8 folders."""
        self.conn.executemany("INSERT INTO messages(key, ts, role, offset, text) VALUES (?, ?, ?, ?, ?)",
                              [(key, ts, role, offset, _SURROGATE_RE.sub("\ufffd", text))
                               for key, ts, role, offset, text in rows])
        rows.clear()

    # -- the prompt history

    def _history(self, path: Path, whole: bool) -> int:
        """Index the sessions that `history.jsonl` knows and no transcript does (`history:<id>`), from where the
        last run stopped (the whole file when it shrank or was replaced, when `whole`, or when the last run read it
        in another HISTORY_FORMAT). Slash commands are noise and skipped. Returns how many history-only sessions
        were written."""
        transcripts = {sid for (sid,) in self.conn.execute("SELECT sid FROM files WHERE key LIKE 'projects/%'")}
        for (key, sid) in list(self.conn.execute("SELECT key, sid FROM files WHERE key LIKE 'history:%'")):
            if sid in transcripts:
                self._drop(key)
        try:
            st = os.stat(path)
            if not stat.S_ISREG(st.st_mode):
                raise FileNotFoundError(path)
        except FileNotFoundError:
            self._drop_history()
            return 0
        except OSError:
            return 0
        row = self.conn.execute("SELECT v FROM info WHERE k = ?", (HISTORY,)).fetchone()
        known = None
        try:
            known = json.loads(row[0]) if row else None
            inode, size, mtime_ns, offset = known["inode"], known["size"], known["mtime_ns"], known["offset"]
        except (ValueError, TypeError, KeyError):
            inode = size = mtime_ns = offset = None
        whole = whole or (isinstance(known, dict) and known.get("format") != HISTORY_FORMAT)
        if not whole and _unchanged(st, inode, size, mtime_ns):
            return 0
        start = offset if not whole and _grown(path, st, inode, size, offset) else 0
        groups, offset = {}, start
        try:
            for line_offset, next_offset, record in iter_records(path, start):
                offset = next_offset
                sid, display = record.get("sessionId"), record.get("display")
                if not (isinstance(sid, str) and UUID_RE.fullmatch(sid)) or sid in transcripts:
                    continue
                if not _text(display) or not display.strip() or _SLASH_RE.match(display.strip()):
                    continue
                groups.setdefault(sid, []).append((line_offset, record, display.strip()))
        except OSError:
            return 0  # unreadable now: what the index has stays
        if start == 0:
            self._drop_history()
        for sid, entries in groups.items():
            self._history_session(sid, entries)
        self.conn.execute("INSERT OR REPLACE INTO info(k, v) VALUES (?, ?)", (HISTORY, json.dumps(
            {"inode": st.st_ino, "size": max(st.st_size, offset), "mtime_ns": st.st_mtime_ns, "offset": offset,
             "format": HISTORY_FORMAT})))
        return len(groups)

    def _drop_history(self) -> None:
        self.conn.execute("DELETE FROM messages WHERE key LIKE 'history:%'")
        self.conn.execute("DELETE FROM files WHERE key LIKE 'history:%'")
        self.conn.execute("DELETE FROM info WHERE k = ?", (HISTORY,))

    def _history_session(self, sid: str, entries: list) -> None:
        """Add history lines to a history-only session. A bash-mode line (`!command`, run by Claude Code's `!`
        prefix) is stored as a tool line, as a command in a transcript is: it is searched, but it is never a prompt,
        a title or a snippet a model is handed."""
        key = HISTORY_KEY + sid
        row = self.conn.execute("SELECT state FROM files WHERE key = ?", (key,)).fetchone()
        agg = stored_json(row[0]) if row else {"id": sid, "cwds": [], "first_ts": None, "last_ts": None,
                                              "prompts": 0, "first_prompt": None, "last_prompt": None}
        rows = []
        for line_offset, record, display in entries:
            ts = parse_ts(record.get("timestamp"))
            if ts is not None:
                agg["first_ts"] = ts if agg["first_ts"] is None else min(agg["first_ts"], ts)
                agg["last_ts"] = ts if agg["last_ts"] is None else max(agg["last_ts"], ts)
            if _text(record.get("project")):
                _add(agg["cwds"], record["project"])
            if display.startswith("!"):
                rows.append((key, ts, "tool", line_offset, display))
                continue
            agg["prompts"] += 1
            agg["last_prompt"] = clean_text(display, 1000)
            agg["first_prompt"] = agg["first_prompt"] or agg["last_prompt"]
            rows.append((key, ts, "user", line_offset, display))
        self._insert(rows)
        meta = history_meta(agg)
        self.conn.execute(
            "INSERT OR REPLACE INTO files(key, sid, inode, size, mtime_ns, offset, state, meta, last_ts)"
            " VALUES (?, ?, NULL, NULL, NULL, NULL, ?, ?, ?)", (key, sid, json.dumps(agg), json.dumps(meta), meta["last_ts"]))


def history_meta(agg: dict) -> dict:
    """The meta of a session known only from the prompt history, with the same keys as a transcript's (built
    by a MetaBuilder) so that no reader has to tell them apart by missing keys."""
    builder = MetaBuilder(HISTORY_KEY + agg["id"], agg["id"], None)
    builder.s.update(cwds=list(agg["cwds"]), first_ts=agg["first_ts"], last_ts=agg["last_ts"], prompts=agg["prompts"],
                     messages=agg["prompts"], first_prompt=agg["first_prompt"], last_prompt=agg["last_prompt"])
    meta = builder.meta()
    meta.update(home=agg["cwds"][0] if agg["cwds"] else None, history_only=True)
    return meta


# ---------------------------------------------------------------- query

MONTHS = {}  # month name (lower case, no accents, English and Portuguese) -> 1..12
for _month, _names in enumerate((
        "jan january janeiro", "feb february fev fevereiro", "mar march marco", "apr april abr abril", "may mai maio",
        "jun june junho", "jul july julho", "aug ago august agosto", "sep sept set september setembro",
        "oct out october outubro", "nov november novembro", "dec dez december dezembro"), 1):
    for _name in _names.split():
        MONTHS[_name] = _month
FLAGS = {("is", "running"): "running", ("is", "sdk"): "sdk", ("has", "pr"): "pr"}
FILTERS = ("repo", "branch")
SPAN_UNITS = {"d": 1, "w": 7, "m": 30}  # `@<n>d`, `@<n>w`, `@<n>m` (a month here is 30 days, not a calendar month)
DIGITS = r"[0-9]"
ERROR_TOKEN_LIMIT = 40


@dataclass
class Query:
    """What one search line says. `since` is inclusive and `until` exclusive, both in the zone of `now`;
    `errors` holds messages already formatted in the language of the run, ready to show."""
    words: list = field(default_factory=list)
    phrases: list = field(default_factory=list)
    since: Optional[datetime] = None
    until: Optional[datetime] = None
    filters: dict = field(default_factory=dict)
    flags: set = field(default_factory=set)
    errors: list = field(default_factory=list)


def tokenize(text: str) -> list:
    """[(token, quoted)]: split on whitespace; a double quote groups (and only a double quote does); an
    unbalanced quote closes at the end. `quoted` is true when the token began with a quote (a phrase);
    `repo:"my app"` is one token that is not quoted."""
    tokens, buf, quoted, inside, started = [], [], False, False, False
    for ch in text:
        if ch == '"':
            if not started:
                quoted, started = True, True
            inside = not inside
        elif ch.isspace() and not inside:
            if started:
                tokens.append(("".join(buf), quoted))
            buf, quoted, started = [], False, False
        else:
            buf.append(ch)
            started = True
    if started:
        tokens.append(("".join(buf), quoted))
    return tokens


def parse_query(text: str, now: datetime) -> Query:
    """Split a search line into words, "phrases", `repo:`/`branch:` filters, `is:`/`has:` flags and one `@` date.
    Never raises: anything it cannot use is a plain word, ignored, or (a bad `@date`) added to `errors`.
    An empty `repo:` or `branch:` is ignored; any other `key:value` is a plain word; the last `@` date wins."""
    q = Query()
    for token, quoted in tokenize(text):
        if quoted:
            if token.strip():
                q.phrases.append(token.strip())
        elif token.startswith("@"):
            span = date_range(token, now)
            if span is None:
                q.errors.append(say("bad_date", token=safe(token[:ERROR_TOKEN_LIMIT])))
            else:
                q.since, q.until = span
        elif ":" in token:
            key, _, value = token.partition(":")
            key = key.lower()
            if key in FILTERS:
                if value.strip():
                    q.filters[key] = value.strip()
            elif (key, value.lower()) in FLAGS:
                q.flags.add(FLAGS[(key, value.lower())])
            else:
                q.words.append(token)
        else:
            q.words.append(token)
    return q


def _unaccent(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _midnight(year: int, month: int, day: int, zone) -> datetime:
    return datetime(year, month, day, tzinfo=zone)


def _day_after(start: datetime) -> datetime:
    return (start.replace(tzinfo=None) + timedelta(days=1)).replace(tzinfo=start.tzinfo)


def _month_span(year: int, month: int, zone):
    nxt = (year + 1, 1) if month == 12 else (year, month + 1)
    return _midnight(year, month, 1, zone), _midnight(nxt[0], nxt[1], 1, zone)


def _part_range(part: str, now: datetime):
    """One day or month form (no `@`, no range, no `<n>d`) as (start, end exclusive), or None. Without a year,
    the most recent occurrence that starts no later than `now`."""
    zone, part = now.tzinfo, part.strip().lower()
    if part in ("today", "hoje", "yesterday", "ontem"):
        start = _midnight(now.year, now.month, now.day, zone)
        if part in ("yesterday", "ontem"):
            start = (start.replace(tzinfo=None) - timedelta(days=1)).replace(tzinfo=zone)
        return start, _day_after(start)
    name = _unaccent(part)
    if name in MONTHS:
        month = MONTHS[name]
        return _month_span(now.year if month <= now.month else now.year - 1, month, zone)
    found = re.fullmatch(r"(%s{4})-(%s{1,2})" % (DIGITS, DIGITS), part, re.ASCII)
    if found:
        return _month_span(int(found.group(1)), int(found.group(2)), zone)
    found = re.fullmatch(r"(%s{4})-(%s{1,2})-(%s{1,2})" % (DIGITS, DIGITS, DIGITS), part, re.ASCII)
    if found:
        start = _midnight(int(found.group(1)), int(found.group(2)), int(found.group(3)), zone)
        return start, _day_after(start)
    found = re.fullmatch(r"(%s{1,2})/(%s{1,2})(?:/(%s{4}))?" % (DIGITS, DIGITS, DIGITS), part, re.ASCII)
    if found:
        day, month = int(found.group(1)), int(found.group(2))
        if found.group(3):
            start = _midnight(int(found.group(3)), month, day, zone)
            return start, _day_after(start)
        for year in range(now.year, now.year - 9, -1):  # back far enough to find the previous 29 Feb
            try:
                start = _midnight(year, month, day, zone)
            except ValueError:
                continue
            if start <= now:
                return start, _day_after(start)
    return None


def _yearless_month(part: str) -> Optional[int]:
    """The month of a day or month form that leaves its year to be guessed (a month name or `dd/mm`), else None."""
    part = part.strip().lower()
    if _unaccent(part) in MONTHS:
        return MONTHS[_unaccent(part)]
    found = re.fullmatch(r"%s{1,2}/(%s{1,2})" % (DIGITS, DIGITS), part, re.ASCII)
    return int(found.group(1)) if found else None


def date_range(token: str, now: datetime):
    """The (start inclusive, end exclusive) a date token means, in the zone of `now`, or None when it is not a
    date. Day-month order is dd/mm. `@<n>d|w|m` is a window ending at `now`; `A..B` is from the start of A to
    the end of B. When B ends before A starts, both have no year and A's month is later than B's, the range
    crosses New Year (`@nov..jan` in December) and A is the occurrence before the one guessed (a year back); any
    other backwards range is not a date, never swapped. Never raises."""
    try:
        text = token[1:] if token.startswith("@") else token
        text = text.strip().lower()
        found = re.fullmatch(r"(%s{1,6})([dwm])" % DIGITS, text, re.ASCII)
        if found:
            days = int(found.group(1)) * SPAN_UNITS[found.group(2)]
            return (now - timedelta(days=days), now) if days > 0 else None
        if ".." in text:
            left, _, right = text.partition("..")
            first, last = _part_range(left, now), _part_range(right, now)
            if first is None or last is None:
                return None
            months = _yearless_month(left), _yearless_month(right)
            if last[1] <= first[0] and None not in months and months[0] > months[1]:
                first = _part_range(left, first[0] - timedelta(microseconds=1))
            if first is None or last[1] <= first[0]:
                return None
            return first[0], last[1]
        return _part_range(text, now)
    except (ValueError, OverflowError):
        return None


# ---------------------------------------------------------------- search

HL_ON = "\x01"  # marks the start of a match in a snippet (the presentation turns it into a highlight)
HL_OFF = "\x02"  # and its end
ELLIPSIS = "…"
SNIPPET_TOKENS = 12  # tokens of context in an FTS5 snippet
LIKE_SNIPPET = 80  # characters of context in a snippet without FTS5
MAX_ALTERNATIVES = 5  # vocabulary terms a word with no match is widened to
MIN_EXPAND = 4  # shorter words are never widened (one letter off a 1-3 letter word is almost any short word)


@dataclass
class Hit:
    """One session that matches a query. The snippet is the message that matches the most groups, with HL_ON and
    HL_OFF around each match ("" without one, None until fill_snippets fetches it when the search was asked for
    none); `snippet_role` is that message's role ("user", "claude" or "tool"), None without a match.
    `match_ts` and `match_offset` are that message's; `score` is its bm25 (lower is better; 0.0 without FTS5);
    `also` lists the words a typo was widened to. `mid` (the message's id) and `groups` (the search's
    expressions) are what fetching the snippet later needs."""
    meta: dict
    snippet: Optional[str] = ""
    snippet_role: Optional[str] = None
    match_ts: Optional[float] = None
    match_offset: Optional[int] = None
    score: float = 0.0
    also: list = field(default_factory=list)
    mid: Optional[int] = None
    groups: list = field(default_factory=list, repr=False)


def fold(text) -> str:
    """Text as the search compares it: NFKD, combining marks dropped, lower case."""
    if not isinstance(text, str):
        return ""
    if text.isascii():  # most of a transcript; the LIKE fallback calls this once per message
        return text.lower()
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def within_edit(a: str, b: str, k: int) -> bool:
    """Whether the Levenshtein distance between a and b is at most k (a band of the table, stopping as soon as a
    row has nothing within k)."""
    if abs(len(a) - len(b)) > k:
        return False
    if len(a) > len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i] + [k + 1] * len(b)
        for j in range(max(1, i - k), min(len(b), i + k) + 1):
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != b[j - 1]))
        if min(current) > k:
            return False
        previous = current
    return previous[len(b)] <= k


def _has_word(text: str) -> bool:
    """Whether the text has a letter or a digit, the only characters the full-text index keeps."""
    return any(unicodedata.category(c)[0] in "LN" for c in text)


def _vocab_has_prefix(index: "Index", term: str) -> bool:
    row = index.conn.execute("SELECT term FROM messages_vocab WHERE term >= ? LIMIT 1", (term,)).fetchone()
    return row is not None and row[0].startswith(term)


def expand_word(index: "Index", word: str) -> list:
    """Up to MAX_ALTERNATIVES vocabulary terms within edit distance 1 of the word (2 from 8 letters on), not the
    word itself, the closest first and, at the same distance, the most frequent. Empty without FTS5 and for a
    word shorter than MIN_EXPAND."""
    term = fold(word)
    if not index.fts or len(term) < MIN_EXPAND:
        return []
    k = 2 if len(term) >= 8 else 1
    found = []
    for candidate, docs in index.conn.execute("SELECT term, doc FROM messages_vocab"):
        if candidate == term or abs(len(candidate) - len(term)) > k or not within_edit(term, candidate, k):
            continue
        found.append((1 if k == 1 or within_edit(term, candidate, 1) else 2, -docs, candidate))
    return [candidate for _, _, candidate in sorted(found)[:MAX_ALTERNATIVES]]


def _fts_string(text: str) -> str:
    """An FTS5 string: inside double quotes nothing is syntax, and a double quote is written twice."""
    return '"%s"' % text.replace('"', '""')


def _like_pattern(text: str) -> str:
    needle = fold(text).strip()
    needle = re.sub(r"^\W+|\W+$", "", needle)  # `(cpi` and `cpi,` look for cpi, as the full-text index does
    return "%" + re.sub(r"([\\%_])", r"\\\1", needle) + "%"


def _register_fold(conn) -> None:
    try:
        conn.create_function("fold", 1, fold, deterministic=True)
    except (TypeError, sqlite3.NotSupportedError):  # an SQLite older than 3.8.3
        conn.create_function("fold", 1, fold)


def _groups(index: "Index", query: Query) -> tuple:
    """(groups, alternatives): one FTS5 expression (or, without FTS5, one LIKE pattern) per word and phrase that
    has something to look for, and the words a typo was widened to."""
    groups, also = [], []
    for text, is_word in [(w, True) for w in query.words] + [(p, False) for p in query.phrases]:
        text = safe(text)  # a NUL would end an FTS5 string, and a lone surrogate cannot be bound
        if not _has_word(text):
            continue  # only punctuation: nothing the index could find
        if not index.fts:
            groups.append(_like_pattern(text))
            continue
        expr = _fts_string(text) + ("*" if is_word else "")
        term = fold(text)
        if is_word and term.isalnum() and not _vocab_has_prefix(index, term):
            alternatives = expand_word(index, text)
            expr = " OR ".join([expr] + [_fts_string(a) for a in alternatives])
            also.extend(a for a in alternatives if a not in also)
        groups.append("(%s)" % expr)
    return groups, also


def _matches(index: "Index", groups: list, since: Optional[float], until: Optional[float]) -> dict:
    """{key: [groups matched, is conversation, ts, id, offset, role]} for the best message of each session in
    which every group matches a message (in [since, until) when given). One query per group."""
    if index.fts:
        sql = ("SELECT m.key, m.id, m.role, m.ts, m.offset FROM messages_fts"
               " JOIN messages m ON m.id = messages_fts.rowid WHERE messages_fts MATCH ?")
    else:
        sql = "SELECT key, id, role, ts, offset FROM messages WHERE fold(text) LIKE ? ESCAPE '\\'"
    dated = " AND %sts >= ? AND %sts < ?" % (("m.", "m.") if index.fts else ("", ""))
    keys, rows = None, {}  # {key: {id: the list described above}}
    for group in groups:
        args = (group,) if since is None else (group, since, until)
        seen = {}
        for key, mid, role, ts, offset in index.conn.execute(sql + (dated if since is not None else ""), args):
            if keys is not None and key not in keys:
                continue
            seen.setdefault(key, {})[mid] = (role, ts, offset)
        keys = set(seen) if keys is None else keys & set(seen)
        for key in keys:
            messages = rows.setdefault(key, {})
            for mid, (role, ts, offset) in seen[key].items():
                entry = messages.get(mid)
                if entry is None:
                    messages[mid] = [1, role != "tool", ts if ts is not None else -math.inf, mid, offset, role]
                else:
                    entry[0] += 1
        if not keys:
            return {}
    # most groups, then a conversation message before a tool line, then the latest
    return {key: max(rows[key].values(), key=lambda e: e[:4]) for key in keys}


def _fts_details(index: "Index", groups: list, mids: list, snippets: bool) -> dict:
    """{message id: (bm25, snippet or None)} for the given messages, in one query. The bm25 is the one of all the
    groups together (the sum of each group's). `+rowid` keeps the id list away from FTS5, which would otherwise
    run the whole query once per id (rebuilding each prefix doclist every time); here it runs once."""
    if not mids:
        return {}
    cols = ", snippet(messages_fts, 0, ?, ?, ?, ?)" if snippets else ""
    args = (HL_ON, HL_OFF, ELLIPSIS, SNIPPET_TOKENS) if snippets else ()
    sql = "SELECT rowid, bm25(messages_fts)%s FROM messages_fts WHERE messages_fts MATCH ? AND +rowid IN (%s)" % (
        cols, ",".join(str(int(mid)) for mid in mids))
    return {row[0]: (row[1], row[2] if snippets else None)
            for row in index.conn.execute(sql, args + (" OR ".join(groups),))}


def _like_snippet(index: "Index", groups: list, mid: int) -> str:
    """LIKE_SNIPPET characters around the first match in the message, with the match marked."""
    row = index.conn.execute("SELECT text FROM messages WHERE id = ?", (mid,)).fetchone()
    text = row[0] if row and isinstance(row[0], str) else ""
    folded, origin = [], []  # the folded text, and for each of its characters the index in `text`
    for i, ch in enumerate(text):
        piece = fold(ch)
        folded.append(piece)
        origin.extend([i] * len(piece))
    folded = "".join(folded)
    needles = [re.sub(r"\\([\\%_])", r"\1", g[1:-1]) for g in groups]
    spots = [(folded.find(n), n) for n in needles if n and folded.find(n) >= 0]
    if not spots:
        return text[:LIKE_SNIPPET]
    at, needle = min(spots)
    start, end = origin[at], origin[at + len(needle) - 1] + 1
    left = max(0, min(start - (LIKE_SNIPPET - (end - start)) // 2, len(text) - LIKE_SNIPPET))
    right = min(len(text), max(left + LIKE_SNIPPET, end))
    return "".join((ELLIPSIS if left > 0 else "", text[left:start], HL_ON, text[start:end], HL_OFF, text[end:right],
                    ELLIPSIS if right < len(text) else ""))


def _visible(meta: dict, query: Query, show_hidden: bool, running: Optional[dict]) -> bool:
    run = running or {}
    sid = str(meta.get("id")).lower()  # running_sessions keys are lower case
    if not show_hidden and (meta.get("stub") or getattr(run.get(sid), "kind", None) == "bg"):
        return False
    repo = query.filters.get("repo")
    if repo and not any(repo.lower() in place.lower() for place in (meta.get("home"), meta.get("folder")) if place):
        return False
    branch = query.filters.get("branch")
    if branch and not any(branch in b for b in meta.get("branches") or ()):
        return False
    if "running" in query.flags and sid not in run:
        return False
    if "sdk" in query.flags and not (meta.get("entrypoint") or "").startswith("sdk-"):
        return False
    return not ("pr" in query.flags and not meta.get("prs"))


def _epoch(moment: Optional[datetime]) -> Optional[float]:
    return None if moment is None else moment.timestamp()


def search(index: "Index", query: Query, order: str = "time", limit: Optional[int] = None, show_hidden: bool = False,
           running: Optional[dict] = None, snippets: bool = True) -> list:
    """The sessions a query finds, as Hits, at most `limit` (None: every one). With words or phrases a session
    matches when each of them is in at least one of its messages (all inside the date range when there is one) and
    is placed at the best message; with a date alone, when its activity span overlaps the range; with nothing,
    every session. Stubs and background sessions (`running`) are left out unless `show_hidden`. Order "time" is
    the most recent match (or activity) first; "relevance" is the most groups in one message first, then the best
    bm25. Snippets are the costly part: without `snippets` they are left for fill_snippets (None), so that the
    browser pays only for the ones on screen."""
    if not index.fts:
        _register_fold(index.conn)
    groups, also = _groups(index, query)
    since, until = _epoch(query.since), _epoch(query.until)
    metas = {key: stored_json(meta) for key, meta in index.conn.execute("SELECT key, meta FROM files")}
    best = {}
    if groups:
        best = _matches(index, groups, since, until)
        candidates = [metas[key] for key in best if key in metas]
    elif since is not None:
        candidates = [m for m in metas.values() if m.get("first_ts") is not None and m.get("last_ts") is not None
                      and m["first_ts"] < until and m["last_ts"] >= since]
    else:
        candidates = list(metas.values())
    found = []  # (hit, groups matched by its best message, that message's id)
    for meta in candidates:
        if not _visible(meta, query, show_hidden, running):
            continue
        entry = best.get(meta["key"])
        if entry is None:
            found.append((Hit(meta=meta), 0, None))
            continue
        count, _, ts, mid, offset, role = entry
        hit = Hit(meta=meta, snippet_role=role, match_ts=None if ts == -math.inf else ts, match_offset=offset,
                  also=list(also))
        found.append((hit, count, mid))

    def when(item):
        hit = item[0]
        moment = hit.match_ts if hit.match_ts is not None else hit.meta.get("last_ts")
        return -math.inf if moment is None else moment

    found.sort(key=lambda item: item[0].meta["key"])
    found.sort(key=when, reverse=True)
    if order == "relevance" and groups:
        if index.fts:  # the score of every candidate is needed before the cut
            scores = _fts_details(index, groups, [mid for _, _, mid in found], snippets=False)
            for hit, _, mid in found:
                hit.score = float(scores.get(mid, (0.0,))[0])
        found.sort(key=lambda item: (-item[1], item[0].score))
    found = found if limit is None else found[:max(limit, 0)]
    for hit, _, mid in found:
        if mid is not None:
            hit.mid, hit.groups, hit.snippet = mid, groups, None
    hits = [hit for hit, _, _ in found]
    if snippets:
        fill_snippets(index, hits)
    return hits


def fill_snippets(index: "Index", hits: list) -> None:
    """Fetch the snippets still missing (None) of these hits of one search, in one query (with FTS5), with their
    bm25. They are "" first, so a failure (an sqlite3.Error, the caller's) leaves them empty, never asked again."""
    todo = [hit for hit in hits if hit.snippet is None]
    for hit in todo:
        hit.snippet = ""
    todo = [hit for hit in todo if hit.mid is not None and hit.groups]
    if not todo:
        return
    if not index.fts:
        for hit in todo:
            hit.snippet = _like_snippet(index, hit.groups, hit.mid)
        return
    details = _fts_details(index, todo[0].groups, [hit.mid for hit in todo], snippets=True)
    for hit in todo:
        if hit.mid in details:
            hit.score, hit.snippet = float(details[hit.mid][0]), details[hit.mid][1] or ""


# ---------------------------------------------------------------- running

MAX_SESSION_FILE = 65536  # bytes; a sessions/<pid>.json entry is a few hundred


@dataclass
class RunInfo:
    pid: int
    cwd: str
    started: Optional[float]
    kind: str


def ps_lstart(pid: int) -> Optional[str]:
    """When `ps` says process `pid` started (`lstart`, in the C locale and UTC), or None for any failure. The `ps`
    found on PATH is run by its absolute path (none, or a relative hit, is a failure)."""
    try:
        exe = shutil.which("ps")
        if not isinstance(exe, str) or not os.path.isabs(exe):
            return None
        done = subprocess.run([exe, "-o", "lstart=", "-p", str(pid)], env=dict(os.environ, LC_ALL="C", TZ="UTC"),
                              timeout=2, capture_output=True, text=True)
    except Exception:
        return None
    return done.stdout if done.returncode == 0 and done.stdout.strip() else None


def pid_alive(pid: int) -> bool:
    """Whether a process with this pid exists (signal 0; a process of another user counts as alive)."""
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        return False
    return True


def _session_entries(folder: Path) -> Iterator[dict]:
    """The usable `sessions/*.json` entries: regular files only (never `*.key`, a socket or a link), each field
    checked for its type, because the folder is not ours."""
    try:
        with os.scandir(folder) as scan:
            names = sorted(e.name for e in scan if e.name.endswith(".json") and e.is_file(follow_symlinks=False))
    except OSError:
        return
    for name in names:
        try:
            with open(folder / name, "rb") as handle:
                raw = handle.read(MAX_SESSION_FILE + 1)
            data = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_SESSION_FILE else None
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        pid, sid, cwd, proc = data.get("pid"), data.get("sessionId"), data.get("cwd"), data.get("procStart")
        kind, domain = data.get("kind", ""), data.get("pidDomain")
        if (not isinstance(pid, int) or isinstance(pid, bool) or pid < 1 or not isinstance(sid, str)
                or not UUID_RE.fullmatch(sid) or not isinstance(cwd, str) or not isinstance(proc, str)
                or not isinstance(kind, str) or not (domain is None or isinstance(domain, str))):
            continue
        yield {"pid": pid, "id": sid, "cwd": cwd, "proc": proc, "kind": kind, "domain": domain,
               "started": parse_ts(data.get("startedAt"))}


def running_sessions(cdir: Path, ps=ps_lstart, alive=pid_alive) -> dict:
    """session id -> RunInfo for every session open now, or None when that cannot be told here (`ps` fails, or the
    pid belongs to another pid domain, e.g. a container). An entry counts when its pid is alive and the process
    start time `ps` reports equals the entry's `procStart` (a reused pid starts at another time); a dead or
    reused pid is left out. Reads only `<claude dir>/sessions/*.json`."""
    here = "darwin" if sys.platform == "darwin" else sys.platform
    found: dict = {}

    def note(sid, info):
        sid = sid.lower()
        if info is not None or sid not in found:  # a known process wins over an unknown one for the same session
            found[sid] = info

    for entry in _session_entries(Path(cdir) / "sessions"):
        if entry["domain"] is not None and entry["domain"] != here:
            note(entry["id"], None)
        elif alive(entry["pid"]):
            began = ps(entry["pid"])
            if began is None:
                note(entry["id"], None)
            elif " ".join(began.split()) == " ".join(entry["proc"].split()):
                note(entry["id"], RunInfo(entry["pid"], entry["cwd"], entry["started"], entry["kind"]))
    return found


# ---------------------------------------------------------------- viewer

MAX_MESSAGE = 20000  # characters kept of a message's text, so that a pasted log cannot make render wrap millions of lines
MAX_DETAIL = 4000  # characters kept of a tool call's detail (its input, then its result)
TOOL_MARK, TOOL_OPEN = "▸", "▾"  # a tool line collapsed, and expanded (its detail follows)
DETAIL_INDENT = "  "
MIN_WIDTH = 10  # render never wraps narrower than this


@dataclass
class Message:
    """One thing said in a conversation. `role` is "user" (a prompt), "claude" (a text block), "thinking", "tool"
    (a call: `text` is `▸ name: summary`, `detail` its input and its result) or "agent" (a subagent call).
    `offset` is the record's line offset in the transcript, the value the index keeps in `messages.offset`."""
    offset: int
    role: str
    ts: Optional[float]
    text: str
    detail: str = ""


def _cap(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + ELLIPSIS


def _screen(text: str) -> str:
    """Text for the screen: line ends as \\n, then safe()."""
    return safe(text.replace("\r\n", "\n"))


def _body(text) -> str:
    return _screen(_cap(text, MAX_MESSAGE)) if isinstance(text, str) else ""


def _result_text(block: dict) -> str:
    """The text of a tool_result block: its content as a string, or the text blocks of a list."""
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b["text"] for b in content
                         if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def _tool_message(offset: int, ts, block: dict) -> Message:
    agent = block["name"] in SUBAGENT_TOOLS
    line = tool_line(dict(block, name="Agent") if agent else block)  # the summary rule of the index
    try:
        detail = json.dumps(block.get("input"), indent=2, ensure_ascii=False)
    except (ValueError, TypeError, RecursionError):
        detail = ""
    return Message(offset, "agent" if agent else "tool", ts, "%s %s" % (TOOL_MARK, clean_text(line, TOOL_SUMMARY + 60)),
                   _screen(_cap(detail, MAX_DETAIL)))


def load_messages(path: Path) -> list:
    """The conversation of a transcript, in order: a Message per real prompt, per text block and per thinking
    block of the main chain, and per tool call, with the call's result (which may come many records later)
    joined to its detail. Streamed with iter_records, so a large transcript is never held as one string; a file
    that cannot be read gives what was read so far."""
    messages, calls = [], {}
    try:
        for offset, _, record in iter_records(path):
            if record.get("isMeta") or record.get("isSidechain"):
                continue
            ts = parse_ts(record.get("timestamp"))
            kind = record.get("type")
            if kind == "user":
                text = prompt_text(record)
                if text is not None:
                    messages.append(Message(offset, "user", ts, _body(text)))
                for block in content_blocks(record):
                    wanted = block.get("tool_use_id") if block.get("type") == "tool_result" else None
                    call = calls.pop(wanted, None) if isinstance(wanted, str) else None
                    if call is not None:
                        both = (call.detail + "\n\n" if call.detail else "") + _result_text(block)
                        call.detail = _screen(_cap(both, MAX_DETAIL))
            elif kind == "assistant":
                for block in content_blocks(record):
                    btype = block.get("type")
                    if btype == "text" and isinstance(block.get("text"), str) and block["text"].strip():
                        messages.append(Message(offset, "claude", ts, _body(block["text"].strip())))
                    elif btype == "thinking" and isinstance(block.get("thinking"), str) and block["thinking"].strip():
                        messages.append(Message(offset, "thinking", ts, _body(block["thinking"].strip())))
                    elif btype == "tool_use" and _text(block.get("name")):
                        call = _tool_message(offset, ts, block)
                        messages.append(call)
                        if isinstance(block.get("id"), str):
                            calls[block["id"]] = call
    except OSError:
        pass
    return messages


Line = tuple  # (message index, kind "head" | "text" | "tool" | "detail" | "blank", text)


def head_time(ts) -> str:
    """`dd/mm HH:MM` in the local zone, or "" for a message without a time."""
    try:
        return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _origins(text: str) -> list:
    """For each character of fold(text), the index in `text` of the character it came from, so that a match in the
    folded text can be marked on the original letters (a fold may drop characters)."""
    sizes, origin = {}, []
    for k, ch in enumerate(text):
        size = sizes.get(ch)
        if size is None:
            size = sizes[ch] = len(fold(ch))
        origin.extend([k] * size)
    return origin


def highlight(text: str, terms: list) -> str:
    """`text` with HL_ON and HL_OFF around every occurrence of a term, compared as search does (accents and case
    ignored); occurrences that overlap or touch become one mark. `terms` are already folded."""
    if not terms or not text:
        return text
    folded = fold(text)
    if not any(term in folded for term in terms):
        return text
    origin = None if text.isascii() else _origins(text)
    spans = []
    for term in terms:
        start = folded.find(term)
        while start >= 0:
            end = start + len(term)
            if origin is None:
                spans.append((start, end))
            else:
                last = origin[end - 1] + 1
                while last < len(text) and unicodedata.combining(text[last]):
                    last += 1  # the accent of the last letter belongs to the mark
                spans.append((origin[start], last))
            start = folded.find(term, end)
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    out, pos = [], 0
    for start, end in merged:
        out.append(text[pos:start] + HL_ON + text[start:end] + HL_OFF)
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _folded_terms(terms) -> list:
    return [f for f in (fold(t) for t in terms or ()) if f]


def _wrapped(text: str, width: int, first: str = "", rest: str = "") -> list:
    """`text` as physical lines no wider than `width`: each of its lines wrapped on its own, blank lines kept."""
    out = []
    for n, line in enumerate(text.split("\n")):
        pieces = textwrap.wrap(line, width=max(width, MIN_WIDTH), initial_indent=first if n == 0 else rest,
                               subsequent_indent=rest, break_on_hyphens=False, replace_whitespace=False)
        out.extend(pieces or [""])
    return out


def render(messages: list, width: int, expanded: set, show_thinking: bool, terms: list, lang: str) -> list:
    """The conversation as Lines. A head line (who, and when) opens each run of user or Claude messages; tool
    calls and thinking count as Claude's, so a call that comes first has its head too. Text is wrapped to
    `width`, a tool is one line (open, with its detail beneath, when its index is in `expanded`), thinking is
    shown only with `show_thinking`. Terms are marked with HL_ON and HL_OFF where they occur."""
    names = MSG[pick_lang(lang)]
    folded = _folded_terms(terms)
    lines, group = [], None
    for i, m in enumerate(messages):
        if m.role == "thinking" and not show_thinking:
            continue
        who = "user" if m.role == "user" else "claude"
        if who != group:
            if lines:
                lines.append((i, "blank", ""))
            when = head_time(m.ts)
            lines.append((i, "head", names["view_you" if who == "user" else "view_claude"] + ("  " + when if when else "")))
            group = who
        elif m.role in ("user", "claude", "thinking"):
            lines.append((i, "blank", ""))
        if m.role in ("tool", "agent"):
            text = _screen(m.text)
            if m.detail and i in expanded and text.startswith(TOOL_MARK):
                text = TOOL_OPEN + text[len(TOOL_MARK):]
            lines.append((i, "tool", highlight(text, folded)))
            if m.detail and i in expanded:
                for piece in _wrapped(_screen(m.detail), width, DETAIL_INDENT, DETAIL_INDENT):
                    lines.append((i, "detail", highlight(piece, folded)))
        elif m.role == "thinking":
            for piece in _wrapped(_screen(m.text), width, names["view_thinking"] + ": ", DETAIL_INDENT):
                lines.append((i, "text", highlight(piece, folded)))
        else:
            for piece in _wrapped(_screen(m.text), width):
                lines.append((i, "text" if piece else "blank", highlight(piece, folded)))
    return lines


def match_lines(lines: list, terms: list) -> list:
    """The numbers of the lines (text, tool and detail ones) that contain a term, compared as search does."""
    folded = _folded_terms(terms)
    if not folded:
        return []
    found = []
    for n, (_, kind, text) in enumerate(lines):
        if kind in ("text", "tool", "detail"):
            flat = fold(text.replace(HL_ON, "").replace(HL_OFF, ""))
            if any(t in flat for t in folded):
                found.append(n)
    return found


def first_line_of(lines: list, message_index: int) -> int:
    """The number of the first line of a message (its head when it has one, never the blank before it); for a
    message with no lines (thinking that is hidden) that of the next one shown; the last line when there is none;
    0 for no lines at all."""
    for n, (i, kind, _) in enumerate(lines):
        if kind != "blank" and i >= message_index:
            return n
    return max(len(lines) - 1, 0)


# ---------------------------------------------------------------- handoff notes

MAX_HANDOFF_BYTES = 1 << 20  # a note bigger than this is not read
MAX_HANDOFF_ITEMS = 12  # items of "What was done" shown
HANDOFF_DONE = ("what was done", "o que foi feito")  # that section's heading, in the two languages of a note
_HANDOFF_DATA_RE = re.compile(r"<!-- handoff:data (\{.*\}) -->\s*\Z", re.S)
_HANDOFF_STATUS_RE = re.compile(r"^\|[ \t]*status[ \t]*\|[ \t]*(.*?)[ \t]*\|[ \t]*$", re.I)
_HEADING_RE = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*$")
_ITEM_RE = re.compile(r"^(?:[-*+]|\d+[.)])[ \t]+")
_CITATION_RE = re.compile(r"`(?:commit|branch|file):([^`\n]+)`")


def read_handoff(path: str) -> Optional[str]:
    """The text of a handoff note, or None when it is gone, not a regular file, bigger than MAX_HANDOFF_BYTES or
    unreadable. The path comes from a transcript: it is only read (non-blocking, so a FIFO cannot hang the
    screen), and its text is data."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except (OSError, ValueError, TypeError):
        return None
    try:
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_HANDOFF_BYTES:
                return None
            return fh.read(MAX_HANDOFF_BYTES + 1).decode("utf-8", errors="replace")
    except OSError:
        return None


def _handoff_item(text: str) -> str:
    """One item as plain text: a typed citation (`commit:abc`) shows its value, other backticks and bold marks go."""
    return clean_text(_CITATION_RE.sub(r"\1", text).replace("`", "").replace("**", ""), MAX_DETAIL_VALUE)


def handoff_summary(text: str) -> dict:
    """The summary of a note: {"status": the `Status` metainfo row or None, "done": the items of the "What was
    done" section (pt-BR "O que foi feito"), "done_more": how many items were left out}. The Status comes from
    the note's data block, else from its header table (a note written before the data block kept the header)."""
    status = None
    m = _HANDOFF_DATA_RE.search(text)
    body = text[:m.start()] if m else text
    if m:
        try:
            data = json.loads(m.group(1))
        except (ValueError, RecursionError):
            data = None
        rows = data.get("meta") if isinstance(data, dict) else None
        for row in rows if isinstance(rows, list) else ():
            if (isinstance(row, list) and len(row) == 2 and all(isinstance(x, str) for x in row)
                    and row[0].strip().lower() == "status"):
                status = row[1]
                break
    items, inside, blank = [], False, True
    for line in body.splitlines():
        heading = _HEADING_RE.match(line)
        if heading:
            inside = heading.group(1).lower() in HANDOFF_DONE
            continue
        if status is None:
            row = _HANDOFF_STATUS_RE.match(line)
            if row:
                status = row.group(1).replace("\\|", "|")
        if not inside:
            continue
        line = line.strip()
        if not line:
            blank = True
            continue
        if _ITEM_RE.match(line) or blank or not items:
            items.append(_ITEM_RE.sub("", line, count=1))
        else:  # a continuation line of the item above
            items[-1] += " " + line
        blank = False
    done = [t for t in (_handoff_item(i) for i in items) if t]
    return {"status": _handoff_item(status) if status else None, "done": done[:MAX_HANDOFF_ITEMS],
            "done_more": max(len(done) - MAX_HANDOFF_ITEMS, 0)}


def _note_order(path: str) -> tuple:
    """Newest last: the time in the file name, then the collision number (1 is written without `-1`)."""
    m = HANDOFF_NAME_RE.fullmatch(path.rpartition("/")[2])
    return (m.group(1), int(m.group(2) or 1)) if m else ("", 0)


def handoff_info(paths, read=read_handoff) -> Optional[dict]:
    """What the detail panel shows of the handoff notes a session wrote: the newest one that can still be read,
    as {"name": its file name, "older": how many other notes the session wrote, "gone": True when none can be
    read (then "name" is the newest), plus handoff_summary()}. None when the session wrote no note."""
    notes = [p for p in paths if isinstance(p, str) and p] if isinstance(paths, list) else []
    if not notes:
        return None
    notes.sort(key=_note_order, reverse=True)
    info = {"name": notes[0].rpartition("/")[2], "older": len(notes) - 1, "gone": True, "status": None, "done": [],
            "done_more": 0}
    for path in notes:
        text = read(path)
        if text is not None:
            info.update(handoff_summary(text), name=path.rpartition("/")[2], gone=False)
            break
    return info


# ---------------------------------------------------------------- presentation

MAX_SNIPPET_ROW = 300  # characters of a snippet row (the markers do not count)
MAX_DETAIL_VALUE = 600  # characters of one value in the detail panel
NO_TIME = "--:--"
RUNNING_UNKNOWN = "unknown"  # the `run` of detail_rows for a session that may be open: whether it is cannot be told
MARKERS = (("running", "●", "mk_running"), ("sdk", "sdk", "mk_sdk"), ("continued", "↪", "mk_continued"),
           ("gone", "✝", "mk_gone"), ("history", "⌫", "mk_history"))  # (name, what a row shows, its MSG legend id)
_MARKER = {name: shown for name, shown, _ in MARKERS}
_SPACES = str.maketrans({"\n": " ", "\r": " ", "\t": " ", "\v": " ", "\f": " "})


def cell_width(text: str) -> int:
    """Terminal cells `text` takes: a wide or full-width East Asian letter 2, a combining or format mark 0."""
    total = 0
    for ch in text:
        if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        total += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return total


def _drawable(text: str, encoding: str) -> str:
    """`text` with every character `encoding` cannot encode replaced by `?`."""
    try:
        text.encode(encoding)
        return text
    except (UnicodeEncodeError, LookupError):
        pass
    out = []
    for ch in text:
        try:
            ch.encode(encoding)
            out.append(ch)
        except (UnicodeEncodeError, LookupError):
            out.append("?")
    return "".join(out)


def clip(text: str, width: int, encoding: str = "utf-8") -> str:
    """`text` as one safe line of at most `width` cells, cut with an ellipsis; a character `encoding` cannot
    draw becomes `?` (the ellipsis becomes `.`), and a wide letter is never split."""
    if width <= 0:
        return ""
    text = _drawable(safe(text).translate(_SPACES), encoding)
    if cell_width(text) <= width:
        return text
    ellipsis = ELLIPSIS if _drawable(ELLIPSIS, encoding) == ELLIPSIS else "."
    used, out = 0, []
    for ch in text:
        step = cell_width(ch)
        if used + step > width - 1:
            break
        used += step
        out.append(ch)
    return "".join(out) + ellipsis


Row = tuple  # (kind "day" | "session" | "snippet", index of the hit or -1, text)


def _marked_line(text: str, limit: int) -> str:
    """A snippet as one safe line that keeps HL_ON and HL_OFF: at most `limit` characters besides them
    (the ellipsis that says it was cut included), and a match left open by the cut is closed."""
    pieces = re.split("([%s%s])" % (HL_ON, HL_OFF), text)
    plain = [p if p in (HL_ON, HL_OFF) else safe(p).translate(_SPACES) for p in pieces]
    visible = sum(len(p) for p in plain if p not in (HL_ON, HL_OFF))
    room = limit if visible <= limit else limit - 1
    out, shown, open_, space = [], 0, False, True
    for part in plain:
        if part in (HL_ON, HL_OFF):
            if (part == HL_ON) != open_:  # a marker that does not alternate is dropped
                out.append(part)
                open_ = part == HL_ON
            continue
        for ch in part:
            if ch == " " and space:
                continue
            if shown >= room:
                break
            out.append(ch)
            shown += 1
            space = ch == " "
    if visible > limit:
        out.append(ELLIPSIS)
    if open_:
        out.append(HL_OFF)
    return re.sub(" +(%s?)$" % HL_OFF, r"\1", "".join(out))


def _msg(lang: str, msg_id: str) -> str:
    return MSG.get(lang, MSG[DEFAULT_LANG])[msg_id]


def _when(ts, now: datetime) -> Optional[datetime]:
    """The moment `ts` in the zone of `now` (the local zone when `now` has none), or None when it is not a time."""
    try:
        return datetime.fromtimestamp(ts, now.tzinfo)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _stamp(ts, now: datetime) -> str:
    moment = _when(ts, now)
    return moment.strftime("%Y-%m-%d %H:%M") if moment else "-"


def list_rows(hits: list, running: dict, now: datetime, lang: str, isdir=os.path.isdir) -> list:
    """The rows of the left list. `hits` arrive in the order the search gave them; a `day` row (weekday and
    `dd/mm`, from MSG) comes whenever the local date changes. A hit sits on the day of the message that
    matched (`match_ts`), else of its last activity; one with neither goes last, under a "no date" row. A
    `session` row is `HH:MM  repo  title  markers`; a `snippet` row follows it when the hit has one and keeps
    HL_ON and HL_OFF (an empty one when its snippet is not fetched yet: the browser fills it with snippet_line
    once it is on screen, and the rows never move). Everything shown has passed safe()."""
    dated, undated = [], []
    for n, hit in enumerate(hits):
        meta = hit.meta
        moment = _when(hit.match_ts if hit.match_ts is not None else meta.get("last_ts"), now)
        (undated if moment is None else dated).append((n, hit, moment))
    rows: list = []
    day, no_date_said = None, False
    for n, hit, moment in dated + undated:
        if moment is not None and moment.date() != day:
            day = moment.date()
            rows.append(("day", -1, "%s %02d/%02d" % (_msg(lang, "wd%d" % moment.weekday()), day.day, day.month)))
        elif moment is None and not no_date_said:
            no_date_said = True
            rows.append(("day", -1, _msg(lang, "no_date")))
        rows.append(("session", n, _session_text(hit, moment, running, lang, isdir)))
        if hit.snippet is None:
            rows.append(("snippet", n, ""))
        elif hit.snippet:
            line = snippet_line(hit.snippet)
            if line:
                rows.append(("snippet", n, line))
    return rows


def snippet_line(snippet: str) -> str:
    """The text of a snippet row: one safe line with HL_ON and HL_OFF, "" when nothing but the markers is left."""
    line = _marked_line(snippet or "", MAX_SNIPPET_ROW)
    return line if line.replace(HL_ON, "").replace(HL_OFF, "") else ""


def _session_text(hit: Hit, moment: Optional[datetime], running: dict, lang: str, isdir) -> str:
    meta = hit.meta
    home = meta.get("home") if isinstance(meta.get("home"), str) else None
    repo = os.path.basename(home.rstrip("/")) if home else ""
    repo = repo or (meta.get("folder") if isinstance(meta.get("folder"), str) else "") or "-"
    title = meta.get("title") if isinstance(meta.get("title"), str) else ""
    shown = []
    if running.get(str(meta.get("id")).lower()) is not None:
        shown.append("running")
    if str(meta.get("entrypoint") or "").startswith("sdk-"):
        shown.append("sdk")
    if meta.get("continued_in"):
        shown.append("continued")
    if meta.get("history_only"):
        shown.append("history")
    elif not usable_dir(home, isdir):
        shown.append("gone")
    parts = [moment.strftime("%H:%M") if moment else NO_TIME, clean_text(repo, 40),
             clean_text(title, 200) or _msg(lang, "untitled")]
    parts += [" ".join(_MARKER[name] for name in shown)] if shown else []
    return "  ".join(parts)


def _duration(seconds: float) -> str:
    minutes = max(int(seconds // 60), 0)
    if minutes >= 1440:
        return "%dd %dh" % (minutes // 1440, minutes % 1440 // 60)
    if minutes >= 60:
        return "%dh %02dm" % (minutes // 60, minutes % 60)
    return "%dm" % minutes


def detail_rows(meta: dict, run, now: datetime, lang: str, isdir=os.path.isdir, handoff: Optional[dict] = None) -> list:
    """The right panel: (label, value) for every non-empty field of the meta, in the order a person asks
    about it. `run` is the session's RunInfo when it is open now, RUNNING_UNKNOWN when that cannot be told, else
    None; the Running row says yes (with where and since when), unknown or no. `handoff` is handoff_info() of
    the session's notes: the note, its Status and what was done follow the period. Every string has passed
    safe() (a working directory and an artifact URL are raw in the meta), and a long value is cut."""
    rows: list = []

    def one(value, limit=MAX_DETAIL_VALUE):
        return clean_text(str(value), limit)

    def add(field, value):
        if value not in (None, "", [], {}, 0):
            rows.append((_msg(lang, field), value))

    def text_of(name):
        value = meta.get(name)
        return one(value) if isinstance(value, str) else ""

    def items(name):
        value = meta.get(name)
        return [x for x in value if isinstance(x, str) and x] if isinstance(value, list) else []

    source = meta.get("title_source")
    title = text_of("title") or _msg(lang, "untitled")
    add("f_title", "%s (%s)" % (title, _msg(lang, "ts_" + source)) if source in ("custom", "agent", "ai", "prompt")
        else title)
    add("f_id", text_of("id"))
    add("f_inner_ids", one(", ".join(items("inner_ids"))))
    if isinstance(run, RunInfo):
        since = _msg(lang, "d_since").format(when=_stamp(run.started, now)) if run.started is not None else ""
        add("f_running", "%s, %s" % (_msg(lang, "yes"), _msg(lang, "d_running").format(
            pid=one(run.pid, 20), kind=one(run.kind, 30) or "-", cwd=one(run.cwd, 300), since=since)))
    else:
        add("f_running", _msg(lang, "running_unknown" if run == RUNNING_UNKNOWN else "no"))
    home = meta.get("home") if isinstance(meta.get("home"), str) and meta.get("home") else None
    if home:
        gone = " (%s)" % _msg(lang, "d_gone") if not usable_dir(home, isdir) else ""
        add("f_home", one(home, 300) + gone)
    add("d_other_cwds", one(", ".join(c for c in items("cwds") if c != home), 1000))
    add("f_branch", text_of("branch"))
    branches = items("branches")
    add("f_branches", one(", ".join(branches)) if len(branches) > 1 else "")
    first, last = meta.get("first_ts"), meta.get("last_ts")
    if first is not None and last is not None:
        add("d_active", "%s -> %s (%s)" % (_stamp(first, now), _stamp(last, now), _duration(last - first)))
    elif first is not None or last is not None:
        add("d_active", _stamp(first if first is not None else last, now))
    if handoff:
        notes = [_msg(lang, "d_gone")] if handoff.get("gone") else []
        if handoff.get("older"):
            notes.append(_msg(lang, "d_older_notes").format(count=handoff["older"]))
        add("d_handoff", one(handoff.get("name") or "", 200) + (" (%s)" % ", ".join(notes) if notes else ""))
        add("d_handoff_status", one(handoff.get("status") or ""))
        for k, item in enumerate(handoff.get("done") or []):
            rows.append((_msg(lang, "d_handoff_done") if k == 0 else "", one(item)))
        if handoff.get("done_more"):
            rows.append(("", _msg(lang, "d_more_items").format(count=handoff["done_more"])))
    for name in ("prompts", "replies", "subagents"):
        add("f_" + name, one(meta.get(name) or ""))
    add("f_version", text_of("version"))
    add("f_entrypoint", text_of("entrypoint"))
    add("f_permission_mode", text_of("permission_mode"))
    if isinstance(meta.get("cost"), dict):
        add("f_cost", one(show_value("cost", meta["cost"])))
    add("f_files", str(len(items("files"))) if items("files") else "")
    add("f_prs", one(", ".join(items("prs"))))
    arts = [a for a in (meta.get("artifacts") or []) if isinstance(a, dict)]
    add("f_artifacts", one("; ".join(" ".join(str(a.get(k) or "") for k in ("title", "url")).strip() for a in arts),
                           1000))
    add("f_continued_in", text_of("continued_in"))
    add("f_tools", one(", ".join(items("tools"))))
    add("f_first_prompt", text_of("first_prompt"))
    add("f_last_prompt", text_of("last_prompt"))
    return rows


# ---------------------------------------------------------------- resume

MAX_COMMAND = 300  # characters; a longer resume command is not offered
CLIPBOARD = (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"])  # tried in this order


@dataclass
class ResumePlan:
    """What resuming a session would do. `status` is "ok", "running" (it is open now: `run` says where),
    "home_gone" (no directory to resume from), "history_only" or "no_claude"; `argv`, `cwd` and `exe` are only a
    plan to run when the status is "ok" or "running", and `command` is the same thing as one shell line."""
    status: str
    argv: list
    cwd: Optional[str]
    command: str
    run: Optional[RunInfo]
    exe: Optional[str] = None  # the `claude` found on PATH when the plan was made; what exec_resume runs


def resume_command(cwd: str, argv: list) -> str:
    """The shell line that resumes a session: `cd` into its directory, then run `argv`, every part quoted."""
    return "cd -- " + shlex.quote(cwd) + " && " + " ".join(map(shlex.quote, argv))


def usable_dir(path, isdir=os.path.isdir) -> bool:
    """A directory it is safe to `cd` into and to show: an absolute path with no control or bidirectional
    character (safe() would change it) and no newline or tab, which exists once links are followed."""
    if not isinstance(path, str) or not path or not os.path.isabs(path):
        return False
    return safe(path) == path and "\n" not in path and "\t" not in path and isdir(os.path.realpath(path))


def resumable_home(meta: dict, isdir=os.path.isdir) -> Optional[str]:
    """The directory to resume the session from, or None: a transcript session (not history-only) with a UUID
    id and a usable home directory."""
    home, sid = meta.get("home"), meta.get("id")
    if meta.get("history_only") or not isinstance(sid, str) or not UUID_RE.fullmatch(sid):
        return None
    return home if usable_dir(home, isdir) else None


def plan_resume(meta: dict, running: dict, fork: bool = False, here: Optional[str] = None, which=None,
                isdir=os.path.isdir) -> ResumePlan:
    """How to resume a session. Checked in this order: history only, then `claude` missing, then a home
    directory that is not usable (`home_gone`, unless `here` is a usable directory: then it is used), then
    open now (`running`, unless `fork`, which starts a new session from it). Raises ValueError for an id that
    is not a UUID, because the id ends up in a command. `which` (default shutil.which, looked up when called)
    finds `claude` once, here, so that nothing searches PATH again from the session's directory."""
    sid = meta.get("id")
    if meta.get("history_only"):
        return ResumePlan("history_only", [], None, "", None)
    if not isinstance(sid, str) or not UUID_RE.fullmatch(sid):
        raise ValueError("not a session id")
    argv = ["claude", "--resume", sid] + (["--fork-session"] if fork else [])
    exe = (which or shutil.which)("claude")
    if not isinstance(exe, str) or not os.path.isabs(exe):  # a relative hit (`.` or an empty PATH entry) would
        exe = None  # be resolved again after the chdir, against the project
    if exe is None:
        return ResumePlan("no_claude", argv, None, "", None)
    cwd = resumable_home(meta, isdir)
    if cwd is None:
        cwd = here if usable_dir(here, isdir) else None
    if cwd is None:
        return ResumePlan("home_gone", argv, None, "", None)
    run = (running or {}).get(sid.lower())
    run = run if isinstance(run, RunInfo) else None
    status = "running" if run is not None and not fork else "ok"
    return ResumePlan(status, argv, cwd, resume_command(cwd, argv), run, exe)


def exec_resume(plan: ResumePlan, chdir=None, execv=None) -> None:
    """Replace this process by `claude`, from the plan's directory, running the path found when the plan was
    made (`execv`, never a PATH search from inside the project, where a `./claude` could sit). Only a plan that
    is "ok" or "running" with an `exe` can be run (ValueError otherwise); nothing is run when the directory
    cannot be entered. Does not return. The defaults are looked up when called."""
    if plan.status not in ("ok", "running") or not plan.cwd or not plan.argv or not plan.exe:
        raise ValueError("this plan cannot be run: " + plan.status)
    (chdir or os.chdir)(plan.cwd)
    (execv or os.execv)(plan.exe, plan.argv)


def copy_text(text: str, which=None, run=None) -> bool:
    """Put `text` on the clipboard with the first tool of CLIPBOARD found; False when there is none or it fails.
    The tool runs by the absolute path `which` found (a relative hit is skipped: it would be searched again).
    `which` and `run` default to shutil.which and subprocess.run, looked up when called."""
    which, run = which or shutil.which, run or subprocess.run
    for argv in CLIPBOARD:
        exe = which(argv[0])
        if isinstance(exe, str) and os.path.isabs(exe):
            try:
                done = run([exe] + argv[1:], input=text.encode("utf-8", "replace"), stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=2)
            except (OSError, subprocess.SubprocessError):
                return False
            return done.returncode == 0
    return False


# ---------------------------------------------------------------- install

LAUNCHER_MARK = "# session-finder launcher"  # the second line of a launcher this tool wrote: what it may replace or remove
LAUNCHER_NAME = "session-finder"
COPY_NAME = "session_finder.py"
VERSION_RE = re.compile(r'^VERSION = "([^"\n]*)"$', re.M)


def launcher_text(copy: Path) -> str:
    """The launcher: it runs the installed copy and changes nothing else (no `cd`: the browser's "resume here"
    is the directory it was started from)."""
    return ("#!/bin/sh\n" + LAUNCHER_MARK + " (written by `session_finder.py install`)\nexec python3 -I "
            + shlex.quote(str(copy)) + ' "$@"\n')


def default_bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


def bin_dir_option(value) -> Path:
    """The folder of the launcher: --bin-dir (made absolute) or ~/.local/bin."""
    if value is None:
        return default_bin_dir()
    if not value:
        raise UsageError(say("bad_option", option="--bin-dir"))
    return Path(os.path.abspath(os.path.expanduser(value)))


def launcher_state(path: Path) -> str:
    """"none" (nothing there), "ours" (a regular file whose second line is LAUNCHER_MARK) or "foreign" (any
    other file, a symlink and a directory included: they are never replaced or removed)."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "none"
    if not stat.S_ISREG(info.st_mode):
        return "foreign"
    try:
        with open(path, "rb") as fh:
            head = fh.read(1024)
    except OSError:
        return "foreign"
    lines = head.decode("utf-8", "replace").split("\n")
    return "ours" if len(lines) > 1 and lines[1].startswith(LAUNCHER_MARK) else "foreign"


def on_path(folder: Path) -> bool:
    """Whether `folder` is one of the PATH entries (an empty entry is the current directory, not `folder`)."""
    want = os.path.realpath(folder)
    return any(entry and os.path.realpath(os.path.expanduser(entry)) == want
               for entry in os.environ.get("PATH", "").split(os.pathsep))


def write_file(dest: Path, data: bytes, mode: int) -> None:
    """Write `dest` through a private temporary file in its folder and `os.replace`, so a reader never sees half
    of it and a symlink at `dest` is replaced, never followed."""
    tmp = dest.with_name("%s.tmp%d" % (dest.name, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(str(tmp), mode)  # the umask must not decide it
        os.replace(str(tmp), str(dest))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise


def copy_path(cdir: Path) -> Path:
    return Path(os.path.abspath(tool_dir(cdir))) / COPY_NAME


def install(cdir: Path, folder: Path) -> tuple:
    """Copy the running script into the tool folder and write the launcher in `folder`; (launcher, copy).
    A foreign file at the launcher's path is a UsageError and nothing is written."""
    launcher, copy = folder / LAUNCHER_NAME, copy_path(cdir)
    if launcher_state(launcher) == "foreign":
        raise UsageError(say("install_foreign", path=safe(str(launcher))))
    data = Path(__file__).resolve().read_bytes()
    tool = copy.parent
    tool.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(tool, 0o700)
    folder.mkdir(parents=True, exist_ok=True)
    write_file(copy, data, 0o644)
    write_file(launcher, launcher_text(copy).encode("utf-8"), 0o755)
    return launcher, copy


def copy_version(copy: Path) -> Optional[str]:
    """The VERSION a script file declares, read as text (the copy is never imported or run); None when it has none."""
    try:
        found = VERSION_RE.search(copy.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return found.group(1) if found else None


def human_size(count: int) -> str:
    size = float(count)
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return "%d %s" % (size, unit) if unit == "B" else "%.1f %s" % (size, unit)
        size /= 1024
    return "%.1f GB" % size


def index_summary(cdir: Path):
    """None when there is no index, False when it cannot be read, else (sessions, bytes, has FTS5). The index is
    opened read-only: looking at it never creates, repairs or rebuilds anything."""
    path = index_path(cdir)
    if not os.path.lexists(path):
        return None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=BUSY_TIMEOUT)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
            row = conn.execute("SELECT v FROM info WHERE k = 'schema'").fetchone() if "info" in tables else None
            if row is None or row[0] != str(SCHEMA) or "files" not in tables:
                return False
            count = conn.execute("SELECT count(*) FROM files").fetchone()[0]
        finally:
            conn.close()
        return count, os.path.getsize(path), "messages_fts" in tables
    except (sqlite3.Error, OSError):
        return False


def cmd_install(args, cdir) -> int:
    """`install [--bin-dir DIR]`: put a copy of this script in the tool folder and the launcher in DIR (default
    ~/.local/bin); a file there that is not a launcher of ours is never replaced (exit 2)."""
    _, values, rest = take_args(args, (), ("--bin-dir",))
    if rest:
        raise UsageError(say("bad_command", command="install " + " ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in rest)))
    folder = bin_dir_option(values["--bin-dir"])
    launcher, copy = install(cdir, folder)
    print(say("install_done", launcher=safe(str(launcher)), copy=safe(str(copy))))
    if not on_path(folder):
        print(say("install_path", dir=safe(str(folder)), line='export PATH=%s:"$PATH"' % shlex.quote(safe(str(folder)))))
    return 0


def cmd_uninstall(args, cdir) -> int:
    """`uninstall [--bin-dir DIR] [--purge]`: remove the launcher (only one of ours) and the copy; --purge also
    deletes the index (its files in the tool folder, nothing else). Claude Code's data is never touched."""
    flags, values, rest = take_args(args, ("--purge",), ("--bin-dir",))
    if rest:
        raise UsageError(say("bad_command", command="uninstall " + " ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in rest)))
    launcher = bin_dir_option(values["--bin-dir"]) / LAUNCHER_NAME
    state, copy, acted = launcher_state(launcher), copy_path(cdir), False
    if state == "ours":
        os.unlink(launcher)
        print(say("uninstall_removed", path=safe(str(launcher))))
        acted = True
    elif state == "foreign":
        print(say("uninstall_kept", path=safe(str(launcher))))
        acted = True
    if os.path.lexists(copy):
        os.unlink(copy)
        print(say("uninstall_removed", path=safe(str(copy))))
        acted = True
    if "--purge" in flags:
        print(say("purged", count=purge_index(cdir)))
        acted = True
    try:
        os.rmdir(tool_dir(cdir))  # only an empty folder goes; the index or anything else in it stays
    except OSError:
        pass
    if not acted:
        print(say("uninstall_none"))
    return 0


def cmd_status(args, cdir) -> int:
    """`status [--bin-dir DIR]`: the launcher, the installed copy against this script's version, and the index.
    Exit 0 when launcher and copy are installed and current, else 1. It changes nothing."""
    _, values, rest = take_args(args, (), ("--bin-dir",))
    if rest:
        raise UsageError(say("bad_command", command="status " + " ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in rest)))
    folder = bin_dir_option(values["--bin-dir"])
    launcher, copy, healthy = folder / LAUNCHER_NAME, copy_path(cdir), True
    state, shown = launcher_state(launcher), safe(str(launcher))
    if state == "ours":
        print(say("st_launcher_ok" if on_path(folder) else "st_launcher_nopath", path=shown))
    else:
        healthy = False
        print(say("st_launcher_none" if state == "none" else "st_launcher_foreign", path=shown))
    if not os.path.lexists(copy):
        healthy = False
        print(say("st_copy_none", path=safe(str(copy))))
    else:
        version = copy_version(copy)
        if version is None:
            healthy = False
            print(say("st_copy_unknown", path=safe(str(copy))))
        elif version != VERSION:
            healthy = False
            print(say("st_copy_stale", path=safe(str(copy)), version=safe(version), current=VERSION))
        else:
            print(say("st_copy_ok", path=safe(str(copy)), version=version))
    summary = index_summary(cdir)
    if summary is None:
        print(say("st_index_none"))
    elif summary is False:
        print(say("st_index_bad"))
    else:
        count, size, fts = summary
        print(say("st_index", count=count, size=human_size(size), fts=say("yes" if fts else "no")))
    return 0 if healthy else 1


# ---------------------------------------------------------------- UI

SEARCH_DELAY = 0.25  # seconds without a key before the query being typed runs
TICK_MS = 100  # the main loop wakes this often to see the indexing and the search delay
MIN_COLS, MIN_ROWS = 80, 24  # below this only the focused panel is drawn, at full width
LIST_SHARE = 0.55  # of the width, for the list
DETAIL_LINES = 6  # physical lines one detail value may take
ESC_DELAY_MS = 25
KEYS = {  # action -> the MSG id of its footer label
    "view": "k_view", "resume": "k_resume", "copy": "k_copy", "search": "k_search", "order": "k_order",
    "hidden": "k_hidden", "panel": "k_panel", "quit": "k_quit", "match": "k_match", "tool": "k_tool",
    "thinking": "k_thinking", "ends": "k_ends", "back": "k_back",
}
# most important first: a narrow terminal cuts the footer from the right (both fit in 80 columns up to `quit`/`back`)
LIST_FOOTER = ("view", "resume", "copy", "search", "order", "panel", "quit", "hidden")
VIEW_FOOTER = ("match", "search", "tool", "thinking", "resume", "back", "ends")


def marked_parts(text: str, width: int, encoding: str = "utf-8") -> list:
    """[(part, highlighted)]: a line with HL_ON/HL_OFF split at the markers, each part clipped on its own (clip
    would turn a marker into U+FFFD), all of them together at most `width` cells; the part that is cut ends
    with the ellipsis and nothing follows it."""
    out, room, on = [], width, False
    for piece in re.split("([%s%s])" % (HL_ON, HL_OFF), text):
        if piece in (HL_ON, HL_OFF):
            on = piece == HL_ON
            continue
        if not piece or room <= 0:
            continue
        shown = clip(piece, room, encoding)
        out.append((shown, on))
        room = 0 if shown != _drawable(safe(piece).translate(_SPACES), encoding) else room - cell_width(shown)
    return out


def tail_fit(text: str, width: int, encoding: str = "utf-8") -> str:
    """The end of `text` that fits in `width` cells (a line being typed shows where the typing is)."""
    text = _drawable(safe(text).translate(_SPACES), encoding)
    while text and cell_width(text) > max(width, 0):
        text = text[1:]
    return text


class IndexJob:
    """`Index.update` in a thread of its own, with its own Index (a SQLite connection belongs to the thread
    that opened it). It never touches curses; the main loop reads `snapshot()`. An index it finds damaged is
    rebuilt and updated again, once; then the counts carry `reset`, and the browser must open the index again
    (its own connection still reads the file thrown away)."""

    def __init__(self, cdir: Path):
        self.cdir = Path(cdir)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = (0, 0, False, None, None)  # (done, total, finished, counts, error)
        self.thread = threading.Thread(target=self._run, name="session-finder-index", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def snapshot(self) -> tuple:
        with self.lock:
            return self.state

    def cancel(self, wait: float = BUSY_TIMEOUT + 1) -> None:
        """Ask the update to stop after the transcript it is reading (what it finished is kept) and wait a moment
        for it; a thread still reading one huge file is left to the end of the process."""
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join(wait)

    def _progress(self, done: int, total: int) -> None:
        with self.lock:
            self.state = (done, total, False, None, None)

    def _run(self) -> None:
        counts, error = None, None
        try:
            idx = Index(index_path(self.cdir))
            try:
                try:
                    counts = idx.update(self.cdir, self._progress, should_stop=self.stop.is_set)
                except sqlite3.Error as exc:
                    if idx.reset or not damaged(exc):
                        raise
                    idx.rebuild()
                    counts = idx.update(self.cdir, self._progress, should_stop=self.stop.is_set)
                if idx.reset:
                    counts = dict(counts, reset=True)
            finally:
                idx.close()
        except Exception as exc:  # a thread must not print over the screen: the main loop shows it
            error = safe(str(exc))[:ERROR_TOKEN_LIMIT * 4]
        with self.lock:
            self.state = (self.state[0], self.state[1], True, counts, error)


class App:
    """The two-panel browser. `curses` is handed in (the module never imports it at load time); `run` is what
    curses.wrapper calls, and returns the ResumePlan to run once the terminal is back, or None."""

    def __init__(self, curses, index: Index, job: IndexJob, cdir: Path, lang: str, query: str, here: Optional[str]):
        self.c, self.index, self.job, self.cdir, self.lang = curses, index, job, Path(cdir), lang
        self.query, self.here = query, here
        self.editing = False
        self.focus = "list"  # or "detail"
        self.order, self.show_hidden = "time", False
        self.hits, self.rows, self.row_of, self.end_of = [], [], {}, {}
        self.sel = self.top = self.detail_top = 0
        self.terms: list = []
        self.notices: list = []  # stay until the browser closes
        self.flash = ""  # until the next key
        self.errors: list = []  # of the query
        self.due = None  # when the query being typed runs
        self.indexing = ""
        self.rebuilt = False  # a damaged index is rebuilt once per run; after that, damage is only said
        self.running = running_sessions(self.cdir)
        self.handoffs: dict = {}  # handoff_info() per list of note paths: a note is never rewritten
        self.scr = None
        self.enc = "utf-8"
        self.attr: dict = {}
        self.key_names: dict = {}

    # -- small helpers

    def t(self, msg_id: str, **values) -> str:
        text = _msg(self.lang, msg_id)
        return text.format(**values) if values else text

    def size(self) -> tuple:
        return self.scr.getmaxyx()

    def put(self, y: int, x: int, text: str, width: int, attr: int = 0, fill: bool = False) -> int:
        """Draw `text` clipped to `width` cells (padded when `fill`); the cells used. Never raises for the
        edges of the screen."""
        if width <= 0 or y < 0 or x < 0:
            return 0
        shown = clip(text, width, self.enc)
        used = cell_width(shown)
        if fill and used < width:
            shown, used = shown + " " * (width - used), width
        try:
            self.scr.addstr(y, x, shown, attr)
        except self.c.error:
            pass  # the bottom-right cell, or a screen that shrank meanwhile
        return used

    def put_marked(self, y: int, x: int, text: str, width: int, attr: int = 0, fill: bool = False) -> None:
        used = 0
        for part, on in marked_parts(text, width, self.enc):
            used += self.put(y, x + used, part, width - used, (attr ^ self.c.A_REVERSE) | self.c.A_BOLD if on else attr)
        if fill and used < width:
            self.put(y, x + used, " " * (width - used), width - used, attr)

    def setup(self, stdscr) -> None:
        c = self.c
        self.scr = stdscr
        self.enc = getattr(stdscr, "encoding", None) or locale.getpreferredencoding(False)
        for call in (lambda: c.curs_set(0), lambda: c.set_escdelay(ESC_DELAY_MS)):
            try:
                call()
            except (c.error, AttributeError):  # set_escdelay is Python 3.9+, curs_set may be unsupported
                pass
        stdscr.keypad(True)
        stdscr.timeout(TICK_MS)
        self.key_names = {c.KEY_UP: "up", c.KEY_DOWN: "down", c.KEY_LEFT: "left", c.KEY_RIGHT: "right",
                          c.KEY_PPAGE: "pgup", c.KEY_NPAGE: "pgdn", c.KEY_HOME: "home", c.KEY_END: "end",
                          c.KEY_ENTER: "enter", c.KEY_BACKSPACE: "backspace", c.KEY_RESIZE: "resize",
                          c.KEY_BTAB: "btab"}
        self.key_names.update({c.KEY_F0 + n: "f%d" % n for n in range(1, 13)})
        bold = c.A_BOLD
        self.attr = {"day": bold, "head": bold, "tool": 0, "note": bold, "detail_label": bold}
        if not c.has_colors():
            return
        try:  # curses.wrapper has called start_color(), which paints white on black: give the terminal its own back
            c.use_default_colors()
        except c.error:
            return
        if os.environ.get("NO_COLOR", "") != "":
            return
        try:
            for n, colour in enumerate((c.COLOR_CYAN, c.COLOR_MAGENTA, c.COLOR_RED, c.COLOR_GREEN), 1):
                c.init_pair(n, colour, -1)
        except c.error:
            return
        self.attr.update(day=bold | c.color_pair(1), head=bold | c.color_pair(1), tool=c.color_pair(2),
                         note=bold | c.color_pair(3), detail_label=bold | c.color_pair(4))

    def read_key(self) -> Optional[str]:
        """The next key as a name ("up", "f5", "enter", "esc"...) or the character typed; None after TICK_MS."""
        try:
            key = self.scr.get_wch()
        except self.c.error:
            return None
        if isinstance(key, int):
            return self.key_names.get(key, "")
        return {"\n": "enter", "\r": "enter", "\t": "tab", "\x1b": "esc", "\x7f": "backspace", "\b": "backspace",
                "\x15": "ctrl-u"}.get(key, key)

    # -- the list

    def selected(self) -> Optional[Hit]:
        return self.hits[self.sel] if 0 <= self.sel < len(self.hits) else None

    def search_now(self) -> None:
        self.due = None
        now = datetime.now().astimezone()
        query = parse_query(self.query, now)
        self.errors = query.errors
        keep = self.selected().meta.get("key") if self.selected() else None
        try:  # every session it finds, without a cap; the snippets come as their rows come on screen
            hits = search(self.index, query, order=self.order, show_hidden=self.show_hidden, running=self.running,
                          snippets=False)
        except sqlite3.Error as exc:
            if damaged(exc) and not self.rebuilt and self.job.snapshot()[2]:
                self.rebuild_index()
                return
            self.flash = self.t("ui_search_error", e=safe(str(exc)))
            return
        self.hits = hits
        also = hits[0].also if hits else []
        self.terms = list(query.words) + list(query.phrases) + list(also)
        self.rows = list_rows(hits, self.running, now, self.lang)
        self.row_of, self.end_of = {}, {}
        for r, (_, n, _) in enumerate(self.rows):
            if n >= 0:
                self.row_of.setdefault(n, r)
                self.end_of[n] = r
        keys = [h.meta.get("key") for h in hits]
        self.sel = keys.index(keep) if keep in keys else 0
        self.top = self.detail_top = 0
        self.scroll_list()

    def load_snippets(self, first: int, last: int) -> None:
        """Fetch the snippets of the rows first..last-1 that are not fetched yet, in one query, into their rows."""
        wanted = {r: n for r, (kind, n, _) in enumerate(self.rows[max(first, 0):max(last, 0)], max(first, 0))
                  if kind == "snippet" and self.hits[n].snippet is None}
        if not wanted:
            return
        try:
            fill_snippets(self.index, [self.hits[n] for n in wanted.values()])
        except sqlite3.Error:
            pass  # they stay empty
        for r, n in wanted.items():
            self.rows[r] = ("snippet", n, snippet_line(self.hits[n].snippet))

    def rebuild_index(self) -> None:
        """The search found the index damaged: throw it away, say so, and index again from nothing."""
        self.rebuilt = True
        self.hits, self.rows, self.row_of, self.end_of = [], [], {}, {}
        self.sel = self.top = self.detail_top = 0
        try:
            self.index.rebuild()
        except (sqlite3.Error, OSError) as exc:
            self.notices.append(self.t("ui_index_failed", e=safe(str(exc))))
            return
        self.say_rebuilt()
        self.job = IndexJob(self.cdir)
        self.job.start()
        self.indexing = ""

    def say_rebuilt(self) -> None:
        if self.t("index_rebuilt") not in self.notices:
            self.notices.append(self.t("index_rebuilt"))

    def list_height(self) -> int:
        return max(self.panel_height() - 1, 1)

    def panel_height(self) -> int:
        height, _ = self.size()
        return max(height - (2 if height >= 4 else 1 if height >= 3 else 0), 1)

    def scroll_list(self) -> None:
        if not self.hits:
            self.top = 0
            return
        first, last, room = self.row_of[self.sel], self.end_of[self.sel], self.list_height()
        if first > 0 and self.rows[first - 1][0] == "day":
            first -= 1  # the day of the first session of a day comes into view with it
        if first < self.top:
            self.top = first
        if last >= self.top + room:
            self.top = max(last - room + 1, 0)
        self.top = min(self.top, max(len(self.rows) - 1, 0))

    def move(self, step: int) -> None:
        if self.hits:
            self.sel = min(max(self.sel + step, 0), len(self.hits) - 1)
            self.detail_top = 0
            self.scroll_list()

    # -- polling the background update

    def poll(self) -> bool:
        """Read the background update; True when the screen must change."""
        done, total, finished, counts, error = self.job.snapshot()
        if not finished:
            text = self.t("ui_indexing", done=done, total=total) if total else self.t("ui_indexing", done="-", total="-")
            changed, self.indexing = text != self.indexing, text
            return changed
        if self.indexing is None:
            return False
        self.indexing = None
        if error:
            self.notices.append(self.t("ui_index_failed", e=error))
        elif counts and counts.get("busy"):
            self.notices.append(self.t("ui_busy"))
        if counts and counts.get("reset"):  # the update threw a damaged file away: read the new one
            self.rebuilt = True
            self.say_rebuilt()
            try:
                fresh = Index(index_path(self.cdir))
            except (sqlite3.Error, OSError) as exc:
                self.notices.append(self.t("ui_index_failed", e=safe(str(exc))))
            else:
                self.index.close()
                self.index = fresh
        self.search_now()
        return True

    # -- drawing

    def wide(self) -> bool:
        height, width = self.size()
        return width >= MIN_COLS and height >= MIN_ROWS

    def draw(self, refresh: bool = True) -> None:
        c = self.c
        scr = self.scr
        scr.erase()
        height, width = self.size()
        ph = self.panel_height()
        if self.wide():
            lw = int(width * LIST_SHARE)
            self.draw_list(0, lw - 1, ph)
            try:
                scr.vline(0, lw - 1, c.ACS_VLINE, ph)
            except c.error:
                pass
            self.draw_detail(lw, width - lw, ph)
        elif self.focus == "detail":
            self.draw_detail(0, width, ph)
        else:
            self.draw_list(0, width, ph)
        if height >= 4:
            self.draw_status(height - 2, width)
        if height >= 3:
            self.put(height - 1, 0, "  ".join(self.t(KEYS[a]) for a in LIST_FOOTER), width, c.A_REVERSE, fill=True)
        cursor = 0
        if self.editing and (self.wide() or self.focus == "list"):
            shown = tail_fit(self.query, (int(width * LIST_SHARE) - 1 if self.wide() else width) - 3, self.enc)
            try:
                scr.move(0, min(2 + cell_width(shown), width - 1))
                cursor = 1
            except c.error:
                pass
        try:
            c.curs_set(cursor)
        except c.error:
            pass
        if refresh:
            scr.refresh()

    def draw_list(self, x: int, width: int, height: int) -> None:
        c = self.c
        line_attr = c.A_BOLD if self.editing else 0
        shown = tail_fit(self.query, width - 3, self.enc)
        self.put(0, x, "/ " + shown, width, line_attr | (c.A_UNDERLINE if self.editing else 0), fill=self.editing)
        if not self.hits and not self.editing and self.indexing is None:
            self.put(2, x + 1, self.t("no_match"), width - 1, self.attr["note"])
        self.load_snippets(self.top, self.top + height - 1)
        for k, (kind, n, text) in enumerate(self.rows[self.top:self.top + height - 1]):
            y = k + 1
            mine = n == self.sel and kind != "day"
            base = (c.A_REVERSE if self.focus == "list" or not self.wide() else c.A_BOLD) if mine else 0
            if kind == "day":
                used = self.put(y, x, "-- " + text + " ", width, self.attr["day"])
                try:
                    self.scr.hline(y, x + used, c.ACS_HLINE, max(width - used, 0))
                except c.error:
                    pass
            elif kind == "snippet":
                self.put(y, x, "    ", width, base)
                self.put_marked(y, x + 4, text, width - 4, base, fill=True)
            else:
                self.put(y, x, " " + text, width, base, fill=True)

    def detail_lines(self, width: int) -> list:
        """(label, value line) for the selected session, every value wrapped to the room it has."""
        hit = self.selected()
        if hit is None:
            return []
        now = datetime.now().astimezone()
        sid = str(hit.meta.get("id")).lower()
        run = self.running.get(sid)  # running_sessions: absent when not open, None when that cannot be told
        run = run if isinstance(run, RunInfo) else RUNNING_UNKNOWN if sid in self.running else None
        rows = detail_rows(hit.meta, run, now, self.lang, handoff=self.handoff_of(hit.meta))
        if hit.meta.get("history_only"):
            rows.append((self.t("f_history_only"), self.t("r_history_only")))
        if hit.also:
            rows.append(("", self.t("ui_also", words=", ".join(hit.also))))
        label_w = min(max((cell_width(label) for label, _ in rows), default=0), 18)
        room = max(width - label_w - 3, 8)
        out = []
        for label, value in rows:
            pieces = textwrap.wrap(clean_text(str(value), MAX_DETAIL_VALUE), room) or [""]
            for k, piece in enumerate(pieces[:DETAIL_LINES]):
                out.append((label if k == 0 else "", piece, label_w))
        return out

    def handoff_of(self, meta: dict) -> Optional[dict]:
        """handoff_info() of a session's notes, read once per list of notes (the list grows when the index sees a
        new note). A note that could not be read is asked again, since it may only have been away for a moment."""
        paths = meta.get("handoffs")
        key = tuple(p for p in paths if isinstance(p, str)) if isinstance(paths, list) else ()
        if not key:
            return None
        info = self.handoffs.get(key)
        if info is None or info["gone"]:
            info = self.handoffs[key] = handoff_info(list(key))
        return info

    def draw_detail(self, x: int, width: int, height: int) -> None:
        c = self.c
        title_attr = c.A_REVERSE if self.focus == "detail" else c.A_BOLD
        self.put(0, x, " " + self.t("ui_detail"), width, title_attr, fill=True)
        lines = self.detail_lines(width)
        self.detail_top = min(self.detail_top, max(len(lines) - (height - 1), 0))
        for k, (label, value, label_w) in enumerate(lines[self.detail_top:self.detail_top + height - 1]):
            self.put(k + 1, x + 1, label, label_w, self.attr["detail_label"])
            self.put(k + 1, x + label_w + 3, value, width - label_w - 3)

    def draw_status(self, y: int, width: int) -> None:
        right = [self.t("ui_count", count=len(self.hits)),
                 self.t("ui_by_relevance" if self.order == "relevance" else "ui_by_time")]
        if self.show_hidden:
            right.append(self.t("ui_hidden"))
        right_text = clip("  ".join(right), max(width // 2, 1), self.enc)
        left = [p for p in [self.indexing or "", self.flash] + self.errors + self.notices if p]
        room = width - cell_width(right_text) - 2
        self.put(y, 0, "  ".join(left), room, self.attr["note"])
        self.put(y, max(width - cell_width(right_text) - 1, 0), right_text, cell_width(right_text))

    # -- dialogs

    def dialog(self, lines: list, buttons: list, backdrop) -> int:
        """A box over the screen with `lines` and a row of `buttons`; the index chosen, 0 (the first, Cancel or
        OK) for Esc or q. Nothing in it acts by itself. `backdrop(refresh)` draws what is behind it."""
        choice, redraw = 0, True
        while True:
            if redraw:
                self.draw_dialog(lines, buttons, choice, backdrop)
            key = self.read_key()
            redraw = key is not None
            if key in ("left", "btab", "h"):
                choice = (choice - 1) % len(buttons)
            elif key in ("right", "tab", "l"):
                choice = (choice + 1) % len(buttons)
            elif key == "enter":
                return choice
            elif key in ("esc", "q", "f10"):
                return 0

    def draw_dialog(self, lines: list, buttons: list, choice: int, backdrop) -> None:
        c = self.c
        backdrop(False)
        try:
            c.curs_set(0)
        except c.error:
            pass
        height, width = self.size()
        box_w = max(min(width - 2, 72), 1)
        text = []
        for line in lines:
            text.extend(textwrap.wrap(line, max(box_w - 4, 1)) or [""])
        box_h = min(len(text) + 4, height)
        top, left = max((height - box_h) // 2, 0), max((width - box_w) // 2, 0)
        if box_h >= 3 and box_w >= 4:
            for y in range(box_h):
                self.put(top + y, left, "", box_w, 0, fill=True)
            for y, line in enumerate(text[:box_h - 3]):
                self.put(top + 1 + y, left + 2, line, box_w - 4)
            x = left + 2
            for k, name in enumerate(buttons):
                x += self.put(top + box_h - 2, x, "[ %s ]" % name, left + box_w - 2 - x,
                              c.A_REVERSE if k == choice else 0) + 2
            self.border(top, left, box_h, box_w)
        self.scr.refresh()

    def border(self, top: int, left: int, height: int, width: int) -> None:
        c, scr = self.c, self.scr
        try:
            scr.hline(top, left + 1, c.ACS_HLINE, width - 2)
            scr.hline(top + height - 1, left + 1, c.ACS_HLINE, width - 2)
            scr.vline(top + 1, left, c.ACS_VLINE, height - 2)
            scr.vline(top + 1, left + width - 1, c.ACS_VLINE, height - 2)
            scr.addch(top, left, c.ACS_ULCORNER)
            scr.addch(top, left + width - 1, c.ACS_URCORNER)
            scr.addch(top + height - 1, left, c.ACS_LLCORNER)
            scr.addch(top + height - 1, left + width - 1, c.ACS_LRCORNER)  # raises in the screen's last cell
        except c.error:
            pass

    def resume(self, hit: Hit, backdrop) -> Optional[ResumePlan]:
        """The plan to run after a confirmed choice, or None. Whether the session is open is asked again now."""
        meta = hit.meta
        running = running_sessions(self.cdir)
        ok = [self.t("b_ok")]
        try:
            plan = plan_resume(meta, running)
        except ValueError:
            self.dialog([self.t("r_history_only")], ok, backdrop)
            return None
        here_used, fork, unknown = None, False, str(meta.get("id")).lower() in running
        while True:
            if plan.status == "ok" and unknown and not fork:  # in `running` without a RunInfo: it may be open
                choice = self.dialog([self.t("r_running_unknown")],
                                     [self.t("b_cancel"), self.t("b_fork"), self.t("b_anyway")], backdrop)
                if choice == 1:
                    fork = True
                    plan = plan_resume(meta, running, fork=True, here=here_used)
                    continue
                return plan if choice == 2 else None
            if plan.status == "ok":
                return plan
            if plan.status == "history_only":
                self.dialog([self.t("r_history_only")], ok, backdrop)
                return None
            if plan.status == "no_claude":
                home = resumable_home(meta)
                command = resume_command(home, plan.argv) if home else " ".join(plan.argv)
                said = "ui_copied_plain" if copy_text(command) else "ui_not_copied"
                self.dialog([self.t("r_no_claude"), self.t(said), command], ok, backdrop)
                return None
            if plan.status == "home_gone":
                if here_used is not None or not usable_dir(self.here):
                    self.dialog([self.t("r_home_gone"), self.t("ui_no_here")], ok, backdrop)
                    return None
                lines = [self.t("r_home_gone"), self.t("ui_here", here=self.here), self.t("ui_here_warning")]
                if self.dialog(lines, [self.t("b_cancel"), self.t("b_here")], backdrop) != 1:
                    return None
                here_used = self.here
                plan = plan_resume(meta, running, fork=fork, here=here_used)
                continue
            if plan.status == "running":
                run = plan.run
                when = _stamp(run.started, datetime.now().astimezone()) if run.started is not None else ""
                lines = [self.t("r_running"), self.t("ui_pid", pid=run.pid, kind=run.kind or "-"),
                         self.t("ui_where", cwd=clip(run.cwd, 300, self.enc))]
                if when:
                    lines.append(self.t("ui_since", when=when))
                choice = self.dialog(lines, [self.t("b_cancel"), self.t("b_fork"), self.t("b_anyway")], backdrop)
                if choice == 1:  # a new session from this one: nothing is shared with the open one
                    fork = True
                    plan = plan_resume(meta, running, fork=True, here=here_used)
                    continue
                return plan if choice == 2 else None
            return None

    def copy(self, hit: Hit) -> None:
        meta = hit.meta
        home = resumable_home(meta)
        if home is None:
            self.flash = self.t("r_history_only" if meta.get("history_only") else "r_home_gone")
            return
        command = resume_command(home, ["claude", "--resume", meta["id"]])
        if copy_text(command):
            self.flash = self.t("ui_copied", command=command)
        else:
            self.dialog([self.t("ui_not_copied"), command], [self.t("b_ok")], self.draw)

    # -- the loop

    def run(self, stdscr) -> Optional[ResumePlan]:
        self.setup(stdscr)
        if self.index.reset:
            self.say_rebuilt()
        if not self.index.fts:
            self.notices.append(self.t("no_fts"))
        self.search_now()
        dirty = True
        while True:
            dirty = self.poll() or dirty
            if self.due is not None and time.monotonic() >= self.due:
                self.search_now()
                dirty = True
            if dirty:
                self.draw()
                dirty = False
            key = self.read_key()
            if key is None:
                continue
            dirty = True
            self.flash = ""
            result = self.on_key(key)
            if result == "quit":
                return None
            if isinstance(result, ResumePlan):
                return result

    def on_key(self, key: str):
        hit = self.selected()
        if key in ("f10",) or (key == "q" and not self.editing):
            return "quit"
        if key == "resize":
            self.scroll_list()
            return None
        if self.editing:
            if key in ("esc", "enter", "tab"):
                self.editing = False
                if self.due is not None or key == "enter":
                    self.search_now()
                return None
            if key == "backspace":
                self.query = self.query[:-1]
            elif key == "ctrl-u":
                self.query = ""
            elif len(key) == 1 and key.isprintable():
                self.query += key
            else:
                return self.on_command(key, hit)
            self.due = time.monotonic() + SEARCH_DELAY
            return None
        return self.on_command(key, hit)

    def on_command(self, key: str, hit: Optional[Hit]):
        page = max(self.list_height() // 2, 1)
        if self.focus == "detail" and key in ("up", "k", "down", "j", "pgup", "pgdn", "home", "end"):
            step = {"up": -1, "k": -1, "down": 1, "j": 1, "pgup": -page, "pgdn": page, "home": -10 ** 6,
                    "end": 10 ** 6}[key]
            self.detail_top = max(self.detail_top + step, 0)
            return None
        moves = {"up": -1, "k": -1, "down": 1, "j": 1, "pgup": -page, "pgdn": page, "home": -10 ** 9, "end": 10 ** 9}
        if key in moves:
            self.move(moves[key])
        elif key == "/":
            self.editing, self.focus = True, "list"
        elif key in ("tab", "btab"):
            self.focus = "detail" if self.focus == "list" else "list"
        elif key == "f2":
            self.order = "relevance" if self.order == "time" else "time"
            self.search_now()
        elif key == "a":
            self.show_hidden = not self.show_hidden
            self.search_now()
        elif hit is None:
            return None
        elif key in ("enter", "f3"):
            return self.view(hit)
        elif key in ("f5", "r"):
            return self.resume(hit, self.draw)
        elif key == "y":
            self.copy(hit)
        return None

    def view(self, hit: Hit):
        meta = hit.meta
        key = meta.get("key")
        if meta.get("history_only") or not isinstance(key, str) or not key.startswith("projects/"):
            self.dialog([self.t("r_history_only")], [self.t("b_ok")], self.draw)
            return None
        self.flash = self.t("ui_loading")
        self.draw()
        self.flash = ""
        viewer = Viewer(self, hit, load_messages(self.cdir / key))
        return viewer.run()


class Viewer:
    """The conversation of one session, full screen and read-only."""

    def __init__(self, app: App, hit: Hit, messages: list):
        self.app, self.hit, self.messages = app, hit, messages
        self.expanded: set = set()
        self.thinking = False
        self.terms = list(app.terms)
        self.width = None
        self.lines: list = []
        self.matches: list = []
        self.cur = self.top = 0
        self.prompt = None  # the text typed after `/`, while it is typed
        self.flash = ""
        start = None
        if hit.match_offset is not None:
            for i, m in enumerate(messages):
                if m.offset == hit.match_offset:
                    start = i if start is None else start
                    if m.role in ("tool", "agent") and m.detail and hit.snippet_role == "tool":
                        self.expanded.add(i)
        self.layout()
        if start is not None:
            first = first_line_of(self.lines, start)
            mine = [n for n in self.matches if n >= first and self.lines[n][0] == self.lines[first][0]]
            self.top, self.cur = first, (mine[0] if mine else first)
            self.scroll()

    def layout(self, keep: Optional[int] = None) -> None:
        """Render for the screen's width; `keep` is the message the cursor stays on."""
        _, width = self.app.size()
        if keep is None and self.lines:
            keep = self.lines[min(self.cur, len(self.lines) - 1)][0]
        self.width = width
        self.lines = render(self.messages, max(width - 2, 1), self.expanded, self.thinking, self.terms, self.app.lang)
        self.matches = match_lines(self.lines, self.terms)
        if keep is not None:
            self.cur = first_line_of(self.lines, keep)
            for n, (i, kind, _) in enumerate(self.lines):
                if i == keep and kind == "tool":
                    self.cur = n
                    break
        self.cur = min(self.cur, max(len(self.lines) - 1, 0))
        self.scroll()

    def body_height(self) -> int:
        height, _ = self.app.size()
        return max(height - 2, 1)

    def scroll(self) -> None:
        room = self.body_height()
        if self.cur < self.top:
            self.top = self.cur
        if self.cur >= self.top + room:
            self.top = self.cur - room + 1
        self.top = max(min(self.top, max(len(self.lines) - room, 0)), 0)

    def draw(self, refresh: bool = True) -> None:
        app, c = self.app, self.app.c
        app.scr.erase()
        height, width = app.size()
        meta = self.hit.meta
        right = ""
        if self.matches:
            at = sum(1 for n in self.matches if n <= self.cur)
            right = app.t("ui_match", n=at, total=len(self.matches))
        right = clip(right, max(width // 3, 0), app.enc)
        title = meta.get("title") if isinstance(meta.get("title"), str) and meta.get("title") else app.t("untitled")
        app.put(0, 0, " " + title, width - cell_width(right) - 1, c.A_REVERSE, fill=True)
        app.put(0, width - cell_width(right) - 1, right + " ", cell_width(right) + 1, c.A_REVERSE)
        for k, (i, kind, text) in enumerate(self.lines[self.top:self.top + self.body_height()]):
            n, y = self.top + k, k + 1
            if y >= height - 1:
                break
            attr = {"head": app.attr["head"], "tool": app.attr["tool"]}.get(kind, 0)
            app.put(y, 0, "> " if n == self.cur else "  ", 2, c.A_BOLD)
            app.put_marked(y, 2, text, width - 2, attr)
        if height >= 3:
            if self.prompt is not None:
                app.put(height - 1, 0, "/ " + tail_fit(self.prompt, width - 3, app.enc), width, c.A_BOLD, fill=True)
            elif self.flash:
                app.put(height - 1, 0, self.flash, width, app.attr["note"], fill=True)
            else:
                app.put(height - 1, 0, "  ".join(app.t(KEYS[a]) for a in VIEW_FOOTER), width, c.A_REVERSE, fill=True)
        if refresh:
            app.scr.refresh()

    def run(self):
        dirty = True
        while True:
            dirty = self.app.poll() or dirty
            if self.width != self.app.size()[1]:
                self.layout()
                dirty = True
            if dirty:
                self.draw()
                dirty = False
            key = self.app.read_key()
            if key is None:
                continue
            dirty = True
            self.flash = ""
            if self.prompt is not None:
                self.on_prompt(key)
                continue
            if key in ("q", "esc", "f10"):
                return None
            if key in ("f5", "r"):
                plan = self.app.resume(self.hit, self.draw)
                if plan is not None:
                    return plan
                continue
            self.on_key(key)

    def on_prompt(self, key: str) -> None:
        if key == "esc":
            self.prompt = None
        elif key == "enter":
            text, self.prompt = self.prompt, None
            self.terms = [token for token, _ in tokenize(text) if token.strip()]
            self.layout()
            self.next_match(1, inclusive=True)
        elif key == "backspace":
            self.prompt = self.prompt[:-1]
        elif key == "ctrl-u":
            self.prompt = ""
        elif len(key) == 1 and key.isprintable():
            self.prompt += key
        elif key == "resize":
            self.layout()

    def next_match(self, step: int, inclusive: bool = False) -> None:
        if not self.matches:
            self.flash = self.app.t("ui_no_terms" if not self.terms else "no_match")
            return
        if step > 0:
            after = [n for n in self.matches if n > self.cur or (inclusive and n == self.cur)]
            self.cur = after[0] if after else self.matches[0]
        else:
            before = [n for n in self.matches if n < self.cur]
            self.cur = before[-1] if before else self.matches[-1]
        self.scroll()

    def on_key(self, key: str) -> None:
        page = max(self.body_height() - 1, 1)
        moves = {"up": -1, "k": -1, "down": 1, "j": 1, "pgup": -page, "pgdn": page, "home": -10 ** 9,
                 "g": -10 ** 9, "end": 10 ** 9, "G": 10 ** 9}
        if key in moves:
            self.cur = min(max(self.cur + moves[key], 0), max(len(self.lines) - 1, 0))
            self.scroll()
        elif key == "n":
            self.next_match(1)
        elif key == "N":
            self.next_match(-1)
        elif key == "/":
            self.prompt = ""
        elif key == "t":
            self.thinking = not self.thinking
            self.layout()
        elif key in ("enter", "f3") and self.lines:
            i, kind, _ = self.lines[self.cur]
            if kind in ("tool", "detail") and self.messages[i].detail:
                self.expanded ^= {i}
                self.layout(keep=i)
        elif key == "resize":
            self.layout()


def run_ui(cdir: Path, lang: str, query: str = "") -> int:
    """The two-panel browser. Without a terminal it says so and returns 2. A session chosen for resuming is run
    only after curses has given the terminal back (`exec_resume` replaces this process); when that fails, the
    command and the reason are printed and 1 is returned."""
    lang = pick_lang(lang)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(_msg(lang, "ui_tty"), file=sys.stderr)
        return 2
    import curses  # only here: the commands that print never load it

    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass  # an unknown LANG: the C locale, where clip() turns what it cannot draw into `?`
    try:
        here = os.getcwd()
    except OSError:
        here = None
    index = Index(index_path(cdir))
    job = IndexJob(cdir)
    app = None
    try:
        job.start()
        app = App(curses, index, job, cdir, lang, query, here)
        plan = curses.wrapper(app.run)
    except curses.error as exc:
        print(_msg(lang, "error").format(e=safe(str(exc))), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    finally:  # the browser may have started another update, or opened the index again, after a rebuild
        (app.job if app is not None else job).cancel()
        (app.index if app is not None else index).close()
    if plan is None:
        return 0
    try:
        exec_resume(plan)
    except (OSError, ValueError) as exc:
        print(plan.command or " ".join(plan.argv))
        print(_msg(lang, "ui_resume_failed").format(e=safe(str(exc))), file=sys.stderr)
        return 1
    return 0  # not reached: exec_resume does not return


# ---------------------------------------------------------------- command line


MAX_LIMIT_DIGITS = 9  # a longer --limit is a usage error (a huge number is not a number of sessions)
DEFAULT_LIMIT = 20  # sessions `search` returns unless --limit says otherwise
PROGRESS_EVERY = 50  # `index` reports on stderr after this many files
JSON_TEXT = 300  # characters of any string in the JSON output
JSON_SNIPPET = 200  # characters of the snippet in the JSON output
JSON_ITEMS = 50  # items of a list in the JSON output of `show`
SHOW_FIELDS = ("title", "title_source", "id", "key", "folder", "inner_ids", "home", "cwds", "branch", "branches",
               "first_ts", "last_ts", "prompts", "replies", "subagents", "version", "entrypoint", "permission_mode",
               "cost", "files", "prs", "artifacts", "handoffs", "continued_in", "tools", "first_prompt", "last_prompt",
               "stub", "history_only")  # the meta fields `show` prints (each has an `f_<name>` label in MSG), in this order
ID_RE = re.compile(r"[0-9a-fA-F-]{8,36}")


def take_args(args, flags=(), values=()):
    """(the flags present as a set, {value option: its value or None}, the other arguments). `--` ends the
    options: what follows it is data (a word that starts with dashes). Any other `--option` is a usage error."""
    head, tail = list(args), []
    if "--" in head:
        cut = head.index("--")
        head, tail = head[:cut], head[cut + 1:]
    given, found = set(), {}
    for name in values:
        found[name], head = take_option(head, name)
    rest = []
    for arg in head:
        if arg in flags:
            given.add(arg)
        elif arg.startswith("--"):
            raise UsageError(say("bad_command", command=safe(arg[:ERROR_TOKEN_LIMIT])))
        else:
            rest.append(arg)
    return given, found, rest + tail


def utc_stamp(ts) -> Optional[str]:
    """`2026-11-26T17:05:00Z` for an epoch time, or None when it has none or is out of range."""
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def local_stamp(ts, with_seconds=False) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S" if with_seconds else "%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return "-"


def purge_index(cdir: Path) -> int:
    """Delete the index and its WAL files; how many existed. Nothing else in the folder is touched."""
    removed = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(str(index_path(cdir)) + suffix)
            removed += 1
        except FileNotFoundError:
            pass
    return removed


def with_index(cdir: Path, work, progress=None):
    """work(index, what the update did) on the index opened and brought up to date; what it returns. A damaged
    index, found on opening, by the update or by `work`, is rebuilt and said so on stderr, never on stdout (a
    --json run must stay parseable); once per run: damage found again is an error. `work` prints nothing, since
    it may run twice."""
    idx = Index(index_path(cdir))
    try:
        if idx.reset:
            print(say("index_rebuilt"), file=sys.stderr)
        while True:
            try:
                return work(idx, idx.update(cdir, progress))
            except sqlite3.Error as exc:
                if idx.reset or not damaged(exc):
                    raise
            idx.rebuild()
            print(say("index_rebuilt"), file=sys.stderr)
    finally:
        idx.close()


def label(name: str) -> str:
    """The label of a meta field in the language of this run."""
    return MSG[CLI_LANG]["f_" + name]


def running_state(running: dict, sid) -> Optional[bool]:
    """True when the session is open now, None when that cannot be told here, False when it is not."""
    key = str(sid).lower()
    if key not in running:
        return False
    return None if running[key] is None else True


def envelope(items: list) -> dict:
    """The JSON a model may be handed: marked as untrusted data, with the version it was checked against."""
    return {"schema": 1, "untrusted": True, "tested_claude": TESTED_CLAUDE, "sessions": items}


def unmarked(text: str) -> str:
    return text.replace(HL_ON, "").replace(HL_OFF, "")


def hit_json(hit: Hit, running: dict) -> dict:
    """One search result for `--json`. Owner decision: what is here is what reaches a model, so only a prompt or a
    reply gives a snippet; a message that matched in a tool call (a command, a path, a bash-mode line of the
    history) or anything else never does: its snippet is null."""
    meta = hit.meta

    def one(value, limit=JSON_TEXT):
        return clean_text(value, limit) if isinstance(value, str) else None

    snippet = None
    if hit.snippet_role in ("user", "claude") and hit.snippet:
        snippet = one(unmarked(hit.snippet), JSON_SNIPPET) or None
    try:  # the command is text for another shell, so a missing `claude` here does not withhold it
        plan = plan_resume(meta, running, which=lambda name: "/usr/bin/" + name)
    except ValueError:  # an id that is not a UUID
        plan = None
    resume = plan.command if plan is not None and plan.status in ("ok", "running") else None
    return {"id": one(meta.get("id")), "key": one(meta.get("key")), "title": one(meta.get("title")),
            "home": one(meta.get("home")), "branch": one(meta.get("branch")),
            "last_activity": utc_stamp(meta.get("last_ts")), "running": running_state(running, meta.get("id")),
            "snippet": snippet, "resume": resume if resume and len(resume) <= MAX_COMMAND else None}


def json_safe(value):
    """Any meta value for `--json`: strings as one capped line, lists capped, keys and numbers kept."""
    if isinstance(value, str):
        return clean_text(value, JSON_TEXT)
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value[:JSON_ITEMS]]
    if isinstance(value, dict):
        return {clean_text(str(k), JSON_TEXT): json_safe(v) for k, v in value.items()}
    return value


def hit_line(hit: Hit) -> str:
    meta = hit.meta
    moment = hit.match_ts if hit.match_ts is not None else meta.get("last_ts")
    home = meta.get("home") or meta.get("folder") or ""
    repo = os.path.basename(home.rstrip("/")) or home or "-"
    title = meta.get("title") or say("untitled")
    return "%s  %-20s  %s" % (local_stamp(moment), clean_text(repo, 20), clean_text(title, 80))


def cmd_search(args, cdir) -> int:
    """`search WORDS... [--json] [--limit N] [--order time|relevance] [--all]`: exit 0 with results, 1 without."""
    flags, values, words = take_args(args, ("--json", "--all"), ("--limit", "--order"))
    limit = DEFAULT_LIMIT
    if values["--limit"] is not None:
        text = values["--limit"]
        if not (text.isascii() and text.isdigit() and len(text) <= MAX_LIMIT_DIGITS and int(text) > 0):
            raise UsageError(say("bad_limit"))
        limit = int(text)
    order = values["--order"] or "time"
    if order not in ("time", "relevance"):
        raise UsageError(say("bad_order"))
    query = parse_query(" ".join(words), datetime.now().astimezone())
    running = running_sessions(cdir)
    counts, hits = with_index(cdir, lambda idx, counts: (counts, search(
        idx, query, order=order, limit=limit, show_hidden="--all" in flags, running=running)))
    for message in query.errors:
        print(message, file=sys.stderr)
    if counts.get("busy"):  # another instance is writing: what the index had before it
        print(say("index_busy"), file=sys.stderr)
    if "--json" in flags:
        print(json.dumps(envelope([hit_json(h, running) for h in hits]), ensure_ascii=False))
    else:
        for hit in hits:
            print(hit_line(hit))
            if hit.snippet:
                print("    " + clean_text(unmarked(hit.snippet), 160))
        if not hits:
            print(say("no_match"), file=sys.stderr)
    return 0 if hits else 1


def show_value(name: str, value) -> str:
    """A meta value as one line for a person; every string in it is transcript data."""
    if value is True:
        return say("yes")
    if name in ("first_ts", "last_ts"):
        return local_stamp(value, with_seconds=True)
    if name == "cost" and isinstance(value, dict):
        return "$%.2f, +%s -%s" % (value.get("usd") or 0, value.get("lines_added", 0), value.get("lines_removed", 0))
    if isinstance(value, (list, tuple)):
        shown = [show_value(name, v) for v in value[:JSON_ITEMS]]
        return ", ".join(shown + (["..."] if len(value) > JSON_ITEMS else []))
    if isinstance(value, dict):
        return " ".join(show_value(name, value[k]) for k in ("title", "url") if k in value)
    return clean_text(str(value), 1000)


def cmd_show(args, cdir) -> int:
    """`show ID [--json]`: every non-empty field of one session; ID is a full UUID, a prefix of at least 8
    characters or an exact key (`projects/<folder>/<id>.jsonl`, for an id found in two folders). Exit 0, 1 when
    not found, 2 when ambiguous."""
    flags, _, rest = take_args(args, ("--json",))
    if len(rest) != 1:
        raise UsageError(say("bad_command", command="show " + " ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in rest)))
    needle = rest[0]
    by_id = ID_RE.fullmatch(needle) is not None

    def find(idx, _):
        if by_id:
            return [m for m in idx.sessions() if str(m.get("id")).lower().startswith(needle.lower())]
        return [m for m in [idx.session(needle)] if m]
    found = with_index(cdir, find)
    if not by_id and not found:
        raise UsageError(say("bad_id", id=safe(needle[:ERROR_TOKEN_LIMIT])))
    if len(found) > 1:
        print(say("show_ambiguous", id=needle, count=len(found)), file=sys.stderr)
        for meta in found:
            print("  %s  %s" % (clean_text(str(meta.get("key")), 500), clean_text(meta.get("title") or "", 60)),
                  file=sys.stderr)
        return 2
    running = running_sessions(cdir)
    if not found:
        print(say("show_missing", id=needle), file=sys.stderr)
        if "--json" in flags:
            print(json.dumps(envelope([]), ensure_ascii=False))
        return 1
    meta = found[0]
    state = running_state(running, meta.get("id"))
    if "--json" in flags:
        print(json.dumps(envelope([dict(json_safe(meta), running=state)]), ensure_ascii=False))
        return 0
    rows = [(name, meta.get(name)) for name in SHOW_FIELDS if meta.get(name) not in (None, "", [], {}, False, 0)]
    rows = [(name, show_value(name, value)) for name, value in rows]
    rows.append(("running", say("running_unknown" if state is None else "yes" if state else "no")))
    width = max(len(label(name)) for name, _ in rows)
    for name, text in rows:
        print("%-*s  %s" % (width, label(name), text))
    return 0


def cmd_index(args, cdir) -> int:
    """`index [--rebuild]`: bring the index up to date (from nothing with --rebuild); progress on stderr."""
    flags, _, rest = take_args(args, ("--rebuild",))
    if rest:
        raise UsageError(say("bad_command", command="index " + " ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in rest)))
    if "--rebuild" in flags:
        purge_index(cdir)

    def progress(done, total):
        if done % PROGRESS_EVERY == 0:
            print(say("index_progress", done=done, total=total), file=sys.stderr)

    counts = with_index(cdir, lambda idx, counts: counts, progress)
    if counts["busy"]:
        print(say("index_busy"), file=sys.stderr)
        return 1
    print(say("index_done", **{k: counts[k] for k in ("added", "appended", "rebuilt", "removed", "history")}))
    return 0


def cmd_purge(args, cdir) -> int:
    """`purge`: delete the index and its WAL files (Claude Code's own data is never touched)."""
    if args:
        raise UsageError(say("bad_command", command="purge " + " ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in args)))
    print(say("purged", count=purge_index(cdir)))
    return 0


COMMANDS = {"search": cmd_search, "show": cmd_show, "index": cmd_index, "purge": cmd_purge,
            "install": cmd_install, "uninstall": cmd_uninstall, "status": cmd_status}
# the commands that write into the Claude config directory (the browser too): they need one that exists, so that
# a mistyped --claude-dir is said, never made; status, purge and uninstall make nothing and answer anyway
NEEDS_CLAUDE_DIR = ("search", "show", "index", "install")


def existing_claude_dir(cdir: Path) -> Path:
    if not cdir.is_dir():
        raise UsageError(say("no_claude_dir", path=safe(str(cdir))))
    return cdir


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
        cdir = claude_dir(dir_flag)
        if args in (["-h"], ["--help"], ["help"]):
            print(say("usage"))
            return 0
        if args and args[0] in COMMANDS:
            if args[0] in NEEDS_CLAUDE_DIR:
                existing_claude_dir(cdir)
            return COMMANDS[args[0]](args[1:], cdir)
        query, rest = take_option(args, "--query")
        if rest:
            raise UsageError(say("bad_command", command=" ".join(safe(a[:ERROR_TOKEN_LIMIT]) for a in rest)))
        return run_ui(existing_claude_dir(cdir), CLI_LANG, query or "")
    except UsageError as exc:
        print(say("error", e=exc), file=sys.stderr)
        return 2
    except (sqlite3.Error, OSError) as exc:  # an index that is locked or a folder that cannot be written
        print(say("error", e=safe(str(exc))), file=sys.stderr)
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
