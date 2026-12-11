#!/usr/bin/env python3
# tab-keeper 0.1.1 - save iTerm2 windows, tabs and panes with the Claude session in each, and reopen them
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Diogo Winck
"""tab-keeper: remembers which Claude Code session runs in which iTerm2 pane, saves the layout of every
window, tab and pane (directory, profile, what is running) on demand, and reopens it later with each
Claude session resumed in its own pane.

Two sources:
- The registry: a SessionStart hook writes one small file per iTerm2 pane that runs Claude
  (`<claude config dir>/tab-keeper/live/<pane id>.json`: the Claude session id and its directory), keyed by
  the ITERM_SESSION_ID that Claude Code inherits from the pane. A SessionEnd hook removes the file when the
  session ends on purpose (/exit, /clear, logout). After iTerm2 crashes or the Mac restarts, the files whose
  pane is gone are the sessions to `recover`. The hooks never call osascript and never print.
- Snapshots: `snapshot` asks iTerm2 (AppleScript through osascript) for every window, tab and pane and saves
  them, joined with the registry, to `<claude config dir>/tab-keeper/snapshots/<date>_<time>[_name].json`.

`restore` and `recover` print the plan and run nothing; with --yes they open new iTerm2 windows and type
`cd <dir>` (and `claude --resume <id>` where Claude was running) into each pane. Other programs that were
running are listed, never restarted. AppleScript does not expose the split geometry, so the pane count and
order are kept and the split layout is approximated from the pane sizes.

Python 3.9+ standard library only; macOS with iTerm2 for everything but the hooks.

Usage:
  python3 -I tab_keeper.py hook start|end            # SessionStart / SessionEnd hooks (stdin: hook payload)
  python3 -I tab_keeper.py status [--json]           # iTerm2, the registry, the snapshots, what is wrong
  python3 -I tab_keeper.py snapshot [--name NAME]    # save every window, tab and pane now
  python3 -I tab_keeper.py list [--json]             # saved snapshots and Claude sessions to recover
  python3 -I tab_keeper.py restore [SNAPSHOT] [--only REFS] [--yes]   # SNAPSHOT: a name from `list`, default the latest
  python3 -I tab_keeper.py recover [--only REFS] [--yes]              # reopen Claude sessions whose pane is gone
  python3 -I tab_keeper.py forget SESSION...|--orphans                # drop registry entries

REFS is a comma-separated list of window or tab numbers from the plan (`1`, `2.3`).
Every command except the hooks takes --lang en|pt-BR (default: CAPYBARA_LANG, then en).

Exit codes: 0 ok, 1 `status` found problems or `restore`/`recover` has nothing to open, 2 usage or iTerm2 error.
"""
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

VERSION = "0.1.1"

LANGS = ("en", "pt-BR")
DEFAULT_LANG = LANGS[0]
ENV_LANG = "CAPYBARA_LANG"  # one shell-wide default for every Capybara Toolbox script
CLI_LANG = DEFAULT_LANG  # set once per run by main()

ENV_CONFIG = "CLAUDE_CONFIG_DIR"
ENV_ITERM = "ITERM_SESSION_ID"  # "w0t4p2:<pane uuid>", set by iTerm2 in every pane and inherited by Claude Code
ENV_SESSION = "CLAUDE_CODE_SESSION_ID"
ITERM_APP = "com.googlecode.iterm2"

ITERM_ID = re.compile(r"w(\d+)t(\d+)p(\d+):([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})")
UUID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
REF = re.compile(r"\d+(\.\d+)?")

# SessionEnd reasons that mean the user ended the session on purpose: the entry goes. Any other reason
# (a signal when the pane or iTerm2 closes) keeps it, so `recover` can offer the session.
DELIBERATE_END = ("clear", "logout", "prompt_input_exit")
REGISTRY_TTL = timedelta(days=30)  # entries not refreshed for this long are pruned when a session starts
SHELLS = ("zsh", "bash", "fish", "sh", "dash", "ksh", "tcsh", "csh", "nu", "login")
SNAPSHOT_FORMAT = 1
OSASCRIPT_TIMEOUT = 120
CELL_RATIO = 2.2  # a terminal cell is about this many times as tall as it is wide
DEFAULT_ASPECT = 3.5  # a window's width over its height in cells, when its bounds are unknown

# The hooks the plugin registers (hooks/hooks.json): event -> subcommands.
PLUGIN_HOOKS = {"SessionStart": ["hook start"], "SessionEnd": ["hook end"]}

MSG = {
    "en": {
        "error": "error: {e}",
        "bad_flag": "--lang takes en or pt-BR",
        "bad_command": "unknown command or arguments: {command} (see --help)",
        "not_mac": "tab-keeper talks to iTerm2 through osascript, which needs macOS",
        "not_running": "iTerm2 is not running",
        "osa_failed": "iTerm2 did not answer: {detail}",
        "osa_timeout": "iTerm2 did not answer within {secs} s",
        "bad_name": "--name takes letters, digits and dashes",
        "no_snapshots": "no snapshot saved yet (run snapshot first)",
        "unknown_snapshot": "no snapshot matches '{name}' (see list)",
        "ambiguous_snapshot": "'{name}' matches more than one snapshot: {matches}",
        "bad_snapshot": "{path} is not a tab-keeper snapshot",
        "bad_refs": "--only takes window or tab numbers from the plan, such as 1 or 2.3",
        "forget_usage": "usage: forget SESSION...|--orphans",
        "saved": "saved {path}",
        "counts": "{windows} window(s), {tabs} tab(s), {panes} pane(s), {claude} with a Claude session",
        "unknown_claude": "{count} pane(s) run Claude without a known session: they will not be resumed",
        "list_head": "SNAPSHOTS",
        "list_none": "  none",
        "list_row": "  {name}  {counts}",
        "recover_head": "CLAUDE SESSIONS TO RECOVER (their pane is gone)",
        "recover_none": "  none",
        "recover_row": "  {session}  {cwd}  {title}",
        "plan_head": "Plan from {source}:",
        "plan_window": "Window {ref}",
        "plan_tab": "  Tab {ref}",
        "plan_claude": "    {ref}  {cwd}  claude --resume {session}{title}",
        "plan_cd": "    {ref}  {cwd}",
        "plan_empty_pane": "    {ref}  (no directory)",
        "plan_was_running": "          was running: {command} (not restarted)",
        "plan_odd_dir": "          no cd: the directory name has a quote, a backslash or a control character",
        "plan_unknown_claude": "          Claude was running here, but its session is unknown (not resumed)",
        "plan_live": "          Claude session {session} is still open in iTerm2 (not resumed)",
        "plan_guessed": "          session found by the tab title: check it before restoring",
        "guessed_claude": "{count} session(s) found by the tab title, not by the hook: check them in the plan before restoring",
        "plan_layout": "Splits are approximate: iTerm2 does not tell AppleScript how the panes are arranged.",
        "plan_dry": "Nothing was opened. Run again with --yes to open {windows} window(s), {tabs} tab(s) and {panes} pane(s).",
        "plan_nothing": "Nothing to open.",
        "opened": "opened {windows} window(s), {tabs} tab(s) and {panes} pane(s); {claude} Claude session(s) resumed",
        "source_registry": "the registry (Claude sessions whose pane is gone)",
        "forgot": "removed {count} registry entr(ies)",
        "s_head": "tab-keeper {version}",
        "s_platform": "PLATFORM: {value}",
        "s_iterm": "ITERM2: {value}",
        "s_iterm_running": "running, version {version}",
        "s_iterm_off": "not running",
        "s_iterm_none": "not available (macOS and iTerm2 only)",
        "s_registry": "REGISTRY: {total} entr(ies): {live} open, {orphans} to recover",
        "s_snapshots": "SNAPSHOTS: {count}{latest}",
        "s_latest": ", latest {name}",
        "s_here": "THIS PANE: {value}",
        "s_here_known": "Claude session {session}",
        "s_here_none": "not an iTerm2 pane",
        "s_here_missing": "no registry entry",
        "s_diagnosis": "DIAGNOSIS",
        "s_all_good": "all good",
        "p_not_mac": "this is not macOS: only the hooks run here, and they do nothing outside iTerm2",
        "p_no_iterm": "osascript or iTerm2 is not available",
        "p_hook": "this Claude session runs in an iTerm2 pane but has no registry entry: the SessionStart hook is not active (plugin disabled, or installed after this session started; restart Claude Code)",
        "p_env": "CAPYBARA_LANG={value} is not en or pt-BR: it is ignored",
        "p_unknown_claude": "{count} pane(s) run Claude without a registry entry (started before the hook was active): a snapshot finds their sessions by the tab title when it can; restarting them registers them",
    },
    "pt-BR": {
        "error": "erro: {e}",
        "bad_flag": "--lang aceita en ou pt-BR",
        "bad_command": "comando ou argumentos desconhecidos: {command} (veja --help)",
        "not_mac": "o tab-keeper fala com o iTerm2 pelo osascript, que exige macOS",
        "not_running": "o iTerm2 nao esta aberto",
        "osa_failed": "o iTerm2 nao respondeu: {detail}",
        "osa_timeout": "o iTerm2 nao respondeu em {secs} s",
        "bad_name": "--name aceita letras, digitos e hifens",
        "no_snapshots": "nenhum snapshot salvo ainda (rode snapshot antes)",
        "unknown_snapshot": "nenhum snapshot corresponde a '{name}' (veja list)",
        "ambiguous_snapshot": "'{name}' corresponde a mais de um snapshot: {matches}",
        "bad_snapshot": "{path} nao e um snapshot do tab-keeper",
        "bad_refs": "--only aceita numeros de janela ou aba do plano, como 1 ou 2.3",
        "forget_usage": "uso: forget SESSAO...|--orphans",
        "saved": "salvo {path}",
        "counts": "{windows} janela(s), {tabs} aba(s), {panes} painel(is), {claude} com sessao do Claude",
        "unknown_claude": "{count} painel(is) rodam o Claude sem sessao conhecida: nao serao retomados",
        "list_head": "SNAPSHOTS",
        "list_none": "  nenhum",
        "list_row": "  {name}  {counts}",
        "recover_head": "SESSOES DO CLAUDE PARA RECUPERAR (o painel delas sumiu)",
        "recover_none": "  nenhuma",
        "recover_row": "  {session}  {cwd}  {title}",
        "plan_head": "Plano a partir de {source}:",
        "plan_window": "Janela {ref}",
        "plan_tab": "  Aba {ref}",
        "plan_claude": "    {ref}  {cwd}  claude --resume {session}{title}",
        "plan_cd": "    {ref}  {cwd}",
        "plan_empty_pane": "    {ref}  (sem diretorio)",
        "plan_was_running": "          rodava: {command} (nao sera reiniciado)",
        "plan_odd_dir": "          sem cd: o nome do diretorio tem aspas, barra invertida ou caractere de controle",
        "plan_unknown_claude": "          o Claude rodava aqui, mas a sessao e desconhecida (nao sera retomada)",
        "plan_live": "          a sessao {session} do Claude ainda esta aberta no iTerm2 (nao sera retomada)",
        "plan_guessed": "          sessao encontrada pelo titulo da aba: confira antes de restaurar",
        "guessed_claude": "{count} sessao(oes) encontrada(s) pelo titulo da aba, nao pelo hook: confira no plano antes de restaurar",
        "plan_layout": "Os splits sao aproximados: o iTerm2 nao informa ao AppleScript como os paineis estao dispostos.",
        "plan_dry": "Nada foi aberto. Rode de novo com --yes para abrir {windows} janela(s), {tabs} aba(s) e {panes} painel(is).",
        "plan_nothing": "Nada para abrir.",
        "opened": "abertas {windows} janela(s), {tabs} aba(s) e {panes} painel(is); {claude} sessao(oes) do Claude retomada(s)",
        "source_registry": "o registro (sessoes do Claude cujo painel sumiu)",
        "forgot": "{count} entrada(s) removida(s) do registro",
        "s_head": "tab-keeper {version}",
        "s_platform": "PLATAFORMA: {value}",
        "s_iterm": "ITERM2: {value}",
        "s_iterm_running": "aberto, versao {version}",
        "s_iterm_off": "fechado",
        "s_iterm_none": "indisponivel (so macOS com iTerm2)",
        "s_registry": "REGISTRO: {total} entrada(s): {live} abertas, {orphans} para recuperar",
        "s_snapshots": "SNAPSHOTS: {count}{latest}",
        "s_latest": ", ultimo {name}",
        "s_here": "ESTE PAINEL: {value}",
        "s_here_known": "sessao {session} do Claude",
        "s_here_none": "nao e um painel do iTerm2",
        "s_here_missing": "sem entrada no registro",
        "s_diagnosis": "DIAGNOSTICO",
        "s_all_good": "tudo certo",
        "p_not_mac": "isto nao e macOS: aqui so os hooks rodam, e eles nao fazem nada fora do iTerm2",
        "p_no_iterm": "o osascript ou o iTerm2 nao esta disponivel",
        "p_hook": "esta sessao do Claude roda num painel do iTerm2 mas nao tem entrada no registro: o hook SessionStart nao esta ativo (plugin desligado, ou instalado depois que a sessao comecou; reinicie o Claude Code)",
        "p_env": "CAPYBARA_LANG={value} nao e en nem pt-BR: fica ignorado",
        "p_unknown_claude": "{count} painel(is) rodam o Claude sem entrada no registro (comecaram antes de o hook estar ativo): um snapshot acha a sessao pelo titulo da aba quando consegue; reabri-los registra todos",
    },
}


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


# ---------------------------------------------------------------- storage


def home_dir():
    return Path(os.environ.get(ENV_CONFIG) or Path.home() / ".claude") / "tab-keeper"


def live_dir():
    return home_dir() / "live"


def snapshots_dir():
    return home_dir() / "snapshots"


def now_iso(now=None):
    return (now or datetime.now()).astimezone().isoformat(timespec="seconds")


def parse_iso(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def atomic_write(path, text):
    """Write through a private temporary file and os.replace, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def dump_json(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- registry (the hooks)


def parse_iterm_id(value):
    """ITERM_SESSION_ID -> (window, tab, pane, pane uuid), or None for anything else."""
    m = ITERM_ID.fullmatch((value or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4).upper()


def registry_entries():
    """Every valid registry entry, keyed by pane uuid."""
    out = {}
    folder = live_dir()
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        entry = read_json(path)
        if (isinstance(entry, dict) and isinstance(entry.get("pane"), str) and entry["pane"] == path.stem
                and isinstance(entry.get("claude_session"), str) and UUID.fullmatch(entry["claude_session"])):
            out[entry["pane"]] = entry
    return out


def remove_entry(pane):
    try:
        (live_dir() / (pane + ".json")).unlink()
        return True
    except OSError:
        return False


def hook_start(payload, env, now=None):
    """SessionStart: remember that this pane runs this Claude session. Drops any other entry of the same
    session (it was resumed here from another pane) and entries not refreshed for REGISTRY_TTL."""
    where = parse_iterm_id(env.get(ENV_ITERM))
    session = payload.get("session_id")
    if not where or not isinstance(session, str) or not UUID.fullmatch(session):
        return
    window, tab, pane_index, pane = where
    now = now or datetime.now()
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    transcript = payload.get("transcript_path") if isinstance(payload.get("transcript_path"), str) else ""
    for other, entry in registry_entries().items():
        updated = parse_iso(entry.get("updated"))
        stale = updated is None or now.astimezone() - updated.astimezone() > REGISTRY_TTL
        if other != pane and (entry["claude_session"] == session or stale):
            remove_entry(other)
    entry = {
        "pane": pane, "iterm_id": env.get(ENV_ITERM).strip(), "window": window, "tab": tab, "pane_index": pane_index,
        "claude_session": session, "cwd": cwd, "transcript": transcript,
        "source": payload.get("source") if isinstance(payload.get("source"), str) else "",
        "updated": now_iso(now),
    }
    atomic_write(live_dir() / (pane + ".json"), dump_json(entry))


def hook_end(payload, env, now=None):
    """SessionEnd: a deliberate end (/exit, /clear, logout) removes the entry; any other reason marks it ended
    and keeps it, so a session killed with its pane or with iTerm2 can still be recovered."""
    where = parse_iterm_id(env.get(ENV_ITERM))
    session = payload.get("session_id")
    if not where or not isinstance(session, str):
        return
    pane = where[3]
    entry = registry_entries().get(pane)
    if not entry or entry["claude_session"] != session:
        return
    reason = payload.get("reason") if isinstance(payload.get("reason"), str) else "other"
    if reason in DELIBERATE_END:
        remove_entry(pane)
        return
    entry["ended"] = reason
    entry["updated"] = now_iso(now)
    atomic_write(live_dir() / (pane + ".json"), dump_json(entry))


def run_hook(event, stdin_text, env=None):
    """The hooks never fail and never print: a hook error must not get in the way of a Claude session."""
    try:
        payload = json.loads(stdin_text or "{}")
        if not isinstance(payload, dict):
            return
        if event == "start":
            hook_start(payload, env if env is not None else os.environ)
        elif event == "end":
            hook_end(payload, env if env is not None else os.environ)
    except Exception:  # noqa: BLE001 - see the docstring
        pass


def claude_dir():
    return Path(os.environ.get(ENV_CONFIG) or Path.home() / ".claude")


def last_titles(path, every=None):
    """(last custom-title, last ai-title) of a transcript; empty strings when absent or unreadable. Every title
    met on the way is added to the set `every`, when one is given."""
    custom = ai = ""
    try:
        with open(path, "rb") as fh:
            for line in fh:
                if b'-title"' not in line:  # cheap filter: a transcript can be many megabytes
                    continue
                try:
                    item = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "custom-title" and isinstance(item.get("customTitle"), str):
                    custom = item["customTitle"]
                    if every is not None:
                        every.add(custom)
                elif item.get("type") == "ai-title" and isinstance(item.get("aiTitle"), str):
                    ai = item["aiTitle"]
                    if every is not None:
                        every.add(ai)
    except OSError:
        pass
    return custom, ai


def transcript_title(entry):
    """The session's title as Claude Code shows it: the name given with /rename (the last `custom-title` of its
    transcript), else the automatic one (the last `ai-title`)."""
    session = entry.get("claude_session", "")
    if entry.get("transcript"):
        paths = [Path(entry["transcript"])]
    else:
        try:
            paths = sorted(claude_dir().glob("projects/*/" + session + ".jsonl"))
        except OSError:
            return ""
    for path in paths:
        custom, ai = last_titles(path)
        if custom or ai:
            return custom or ai
    return ""


def project_dir(cwd):
    """Where Claude Code keeps the transcripts of sessions started in `cwd`."""
    return claude_dir() / "projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd)


def pane_title(name):
    """The session title inside an iTerm2 pane name such as "✳ Fix the parser (claude)"."""
    name = re.sub(r"\s*\((claude|\d+(\.\d+)+)\)\s*$", "", name or "")
    return re.sub(r"^[^\w\"'(\[]+", "", name).strip()


class TitleIndex:
    """Finds the session a pane runs from the pane's title, for Claude sessions started before the hook was
    active: the most recently written transcript of the pane's project whose current title is that title, else
    one that had that title before (a title set from outside the session, such as housekeeping's `handoff write
    --title`, changes the transcript and not the open pane). Transcripts untouched for REGISTRY_TTL are left out;
    each project folder is read once."""

    def __init__(self, taken=()):
        self.projects = {}
        self.taken = set(taken)

    def titles(self, cwd):
        if cwd not in self.projects:
            rows = []
            folder = project_dir(cwd)
            limit = datetime.now().timestamp() - REGISTRY_TTL.total_seconds()
            try:
                files = [(f.stat().st_mtime, f) for f in folder.glob("*.jsonl")]
            except OSError:
                files = []
            for mtime, f in sorted(files, reverse=True):
                if mtime < limit or not UUID.fullmatch(f.stem):
                    continue
                every = set()
                custom, ai = last_titles(f, every)
                rows.append((f.stem, custom or ai, every))
            self.projects[cwd] = rows
        return self.projects[cwd]

    def find(self, cwd, title):
        if not cwd or not title or title == "Claude Code":
            return ""
        rows = self.titles(cwd)
        for match in (lambda current, every: current == title, lambda current, every: title in every):
            for session, current, every in rows:
                if match(current, every) and session not in self.taken:
                    self.taken.add(session)
                    return session
        return ""


# ---------------------------------------------------------------- iTerm2 through osascript

RS, US = "\x1e", "\x1f"  # record and unit separators; the query script replaces them inside every value

QUERY_SCRIPT = """
on clean(v)
	if v is missing value then return ""
	set t to v as text
	set saved to AppleScript's text item delimiters
	repeat with sep in {character id 30, character id 31}
		set AppleScript's text item delimiters to sep
		set parts to text items of t
		set AppleScript's text item delimiters to " "
		set t to parts as text
	end repeat
	set AppleScript's text item delimiters to saved
	return t
end clean

on run argv
	set RS to character id 30
	set US to character id 31
	tell application id "%(app)s"
		set out to "A" & US & (version as text) & RS
		repeat with w in windows
			set b to bounds of w
			set out to out & "W" & US & ((id of w) as text) & US & ((item 1 of b) as text) & US & ((item 2 of b) as text) & US & ((item 3 of b) as text) & US & ((item 4 of b) as text) & RS
			repeat with ti from 1 to (count of tabs of w)
				set t to tab ti of w
				set out to out & "T" & US & (ti as text) & RS
				repeat with s in sessions of t
					tell s
						set vId to unique ID
						set vTty to tty
						set vName to name
						set vProfile to profile name
						set vCols to columns
						set vRows to rows
						set vPath to variable named "path"
						set vJob to variable named "jobName"
						set vCmd to variable named "commandLine"
					end tell
					set out to out & "S" & US & my clean(vId) & US & my clean(vTty) & US & my clean(vName) & US & my clean(vProfile) & US & (vCols as text) & US & (vRows as text) & US & my clean(vPath) & US & my clean(vJob) & US & my clean(vCmd) & RS
				end repeat
			end repeat
		end repeat
	end tell
	return out
end run
""" % {"app": ITERM_APP}

RESTORE_HANDLERS = """
on newWindow(p)
	tell application id "%(app)s"
		if p is not "" then
			try
				return (create window with profile p)
			end try
		end if
		return (create window with default profile)
	end tell
end newWindow

on newTab(w, p)
	tell application id "%(app)s"
		tell w
			if p is not "" then
				try
					return (create tab with profile p)
				end try
			end if
			return (create tab with default profile)
		end tell
	end tell
end newTab

on splitPane(s, vertical, p)
	tell application id "%(app)s"
		tell s
			if vertical then
				if p is not "" then
					try
						return (split vertically with profile p)
					end try
				end if
				return (split vertically with same profile)
			end if
			if p is not "" then
				try
					return (split horizontally with profile p)
				end try
			end if
			return (split horizontally with same profile)
		end tell
	end tell
end splitPane

on setBounds(w, b)
	try
		tell application id "%(app)s" to set bounds of w to b
	end try
end setBounds

on typeText(s, txt)
	if txt is "" then return
	tell application id "%(app)s"
		tell s to write text txt
	end tell
end typeText
""" % {"app": ITERM_APP}


def can_osascript():
    return sys.platform == "darwin" and shutil.which("osascript") is not None


def osascript(script, args=(), timeout=OSASCRIPT_TIMEOUT):
    """Run an AppleScript read from stdin with `args` as its argv. Data never goes into the script text."""
    if not can_osascript():
        raise UsageError(say("not_mac"))
    try:
        r = subprocess.run(["osascript", "-", *args], input=script, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise UsageError(say("osa_timeout", secs=timeout))
    if r.returncode != 0:
        raise UsageError(say("osa_failed", detail=(r.stderr or r.stdout).strip()[-300:]))
    return r.stdout.rstrip("\n")


def iterm_running():
    if not can_osascript():
        return False
    try:
        return osascript('return application id "%s" is running' % ITERM_APP, timeout=10) == "true"
    except UsageError:
        return False


def to_int(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def parse_query(out):
    """The query script's output -> {"version", "windows": [{"id", "bounds", "tabs": [{"panes": [...]}]}]}."""
    state = {"version": "", "windows": []}
    for record in out.split(RS):
        record = record.strip("\r\n")
        if not record:
            continue
        kind, *fields = record.split(US)
        if kind == "A" and fields:
            state["version"] = fields[0]
        elif kind == "W" and len(fields) == 5:
            bounds = [to_int(f) for f in fields[1:5]]
            state["windows"].append({"id": fields[0], "bounds": bounds if None not in bounds else None, "tabs": []})
        elif kind == "T" and state["windows"]:
            state["windows"][-1]["tabs"].append({"panes": []})
        elif kind == "S" and state["windows"] and state["windows"][-1]["tabs"] and len(fields) == 9:
            pane_id, tty, name, profile, cols, rows, path, job, command = fields
            if not UUID.fullmatch(pane_id):
                continue
            state["windows"][-1]["tabs"][-1]["panes"].append({
                "id": pane_id.upper(), "tty": tty, "name": name, "profile": profile,
                "columns": to_int(cols), "rows": to_int(rows), "cwd": path, "job": job, "command": command,
            })
    return state


def query_iterm(launch=False):
    """The current windows, tabs and panes, or None when iTerm2 is not running and `launch` is false."""
    if not launch and not iterm_running():
        return None
    return parse_query(osascript(QUERY_SCRIPT))


def pane_ids(state):
    if not state:
        return set()
    return {p["id"] for w in state["windows"] for t in w["tabs"] for p in t["panes"]}


# ---------------------------------------------------------------- snapshots


def command_word(command):
    try:
        words = shlex.split(command or "")
    except ValueError:
        words = (command or "").split()
    return os.path.basename(words[0]) if words else ""


def is_claude(pane):
    return command_word(pane.get("command")) == "claude" or pane.get("job") == "claude"


def resumed_session(command):
    """The session id in `claude --resume <id>` / `claude -r <id>`, or None."""
    try:
        words = shlex.split(command or "")
    except ValueError:
        return None
    for i, word in enumerate(words[:-1]):
        if word in ("--resume", "-r") and UUID.fullmatch(words[i + 1]):
            return words[i + 1]
    return None


def is_shell(pane):
    job = (pane.get("job") or "").lstrip("-")
    return not job or job in SHELLS


def attach_claude(pane, entries, index):
    """Join a pane with the Claude session running in it: the registry first, then a `--resume <id>` in its
    command line, then a transcript of its project whose title is the pane's title (`guessed`)."""
    entry = entries.get(pane["id"])
    if entry and not entry.get("ended"):
        return {"session": entry["claude_session"], "cwd": entry.get("cwd") or pane.get("cwd", ""),
                "title": transcript_title(entry), "how": "registry"}
    if not is_claude(pane):
        return None
    cwd = pane.get("cwd", "")
    session = resumed_session(pane.get("command"))
    if session:
        return {"session": session, "cwd": cwd, "title": transcript_title({"claude_session": session}), "how": "command"}
    title = pane_title(pane.get("name"))
    session = index.find(cwd, title)
    if session:
        return {"session": session, "cwd": cwd, "title": title, "how": "title"}
    return {"session": "", "cwd": cwd, "title": "", "how": ""}


def build_snapshot(state, entries, name="", now=None):
    """The snapshot of `state`. A pane keeps the name of the program in front, never its command line, which
    may carry a password or a token; the Claude session is resolved here, while the command line is at hand."""
    index = TitleIndex(e["claude_session"] for e in entries.values() if not e.get("ended"))
    windows = []
    for w in state["windows"]:
        tabs = []
        for t in w["tabs"]:
            panes = []
            for p in t["panes"]:
                pane = {k: v for k, v in p.items() if k not in ("command", "job")}
                pane["program"] = "" if is_shell(p) else (command_word(p.get("command")) or p.get("job") or "")
                pane["claude"] = attach_claude(p, entries, index)
                panes.append(pane)
            tabs.append({"panes": panes})
        windows.append({"bounds": w["bounds"], "tabs": tabs})
    return {"tool": "tab-keeper", "format": SNAPSHOT_FORMAT, "version": VERSION, "created": now_iso(now),
            "name": name, "iterm_version": state.get("version", ""), "windows": windows}


def snapshot_counts(snap):
    tabs = [t for w in snap.get("windows", []) for t in w.get("tabs", [])]
    panes = [p for t in tabs for p in t.get("panes", [])]
    claude = [p for p in panes if (p.get("claude") or {}).get("session")]
    unknown = [p for p in panes if p.get("claude") and not p["claude"].get("session")]
    guessed = [p for p in claude if p["claude"].get("how") == "title"]
    return {"windows": len(snap.get("windows", [])), "tabs": len(tabs), "panes": len(panes),
            "claude": len(claude), "unknown": len(unknown), "guessed": len(guessed)}


def save_snapshot(snap, name="", now=None):
    now = now or datetime.now()
    stem = now.strftime("%Y-%m-%d_%H%M%S") + ("_" + name if name else "")
    folder = snapshots_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path, n = folder / (stem + ".json"), 2
    while path.exists():
        path, n = folder / ("%s-%d.json" % (stem, n)), n + 1
    atomic_write(path, dump_json(snap))
    return path


def list_snapshots():
    folder = snapshots_dir()
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.glob("*.json") if not p.name.startswith(".")), key=lambda p: p.name, reverse=True)


def valid_snapshot(snap):
    return (isinstance(snap, dict) and snap.get("tool") == "tab-keeper" and isinstance(snap.get("windows"), list)
            and all(isinstance(w, dict) and isinstance(w.get("tabs"), list) for w in snap["windows"])
            and all(isinstance(t, dict) and isinstance(t.get("panes"), list) for w in snap["windows"] for t in w["tabs"])
            and all(isinstance(p, dict) for w in snap["windows"] for t in w["tabs"] for p in t["panes"]))


def find_snapshot(name):
    """`name` may be the file name, the file name without .json, or any part of it that matches one file."""
    snaps = list_snapshots()
    if not snaps:
        raise UsageError(say("no_snapshots"))
    if not name or name == "latest":
        path = snaps[0]
    else:
        exact = [p for p in snaps if name in (p.name, p.stem)]
        partial = exact or [p for p in snaps if name in p.name]
        if not partial:
            raise UsageError(say("unknown_snapshot", name=name))
        if len(partial) > 1:
            raise UsageError(say("ambiguous_snapshot", name=name, matches=", ".join(p.stem for p in partial[:5])))
        path = partial[0]
    snap = read_json(path)
    if not valid_snapshot(snap):
        raise UsageError(say("bad_snapshot", path=path))
    return path, snap


# ---------------------------------------------------------------- plans


def column_sizes(panes, full=None, aspect=DEFAULT_ASPECT):
    """How many panes go in each column of a tab, column by column. AppleScript does not expose the split tree,
    so the layout is guessed from the pane sizes against the largest pane of the window (`full`, columns and
    rows): panes as tall as the window sit side by side, panes as wide as it are stacked, anything else is a
    grid with as many columns as fit across. When the tab is its own reference (every pane both as tall and as
    wide as `full`), the column count is the one whose whole grid is closest to `aspect`, the window's width
    over its height in character cells."""
    n = len(panes)
    if n <= 1:
        return [n] if n else []
    sizes = [(p.get("columns"), p.get("rows")) for p in panes]
    if full and all(isinstance(c, int) and isinstance(r, int) and c > 0 and r > 0 for c, r in sizes):
        width, height = full
        tall = all(r >= height - 1 for _, r in sizes)
        wide = all(c >= width - 1 for c, _ in sizes)
        cols = sorted(c for c, _ in sizes)[n // 2]
        rows = sorted(r for _, r in sizes)[n // 2]
        if tall and not wide:
            return [1] * n
        if wide and not tall:
            return [n]
        if tall and wide:
            def distance(count):
                total = (count * (cols + 1) - 1) / (math.ceil(n / count) * (rows + 1) - 1)
                return abs(math.log(total / aspect))
            count = min(range(1, n + 1), key=distance)
        else:
            count = max(1, min(n, round((width + 1) / (cols + 1))))
    elif n <= 3:
        return [1] * n
    else:
        count = math.ceil(math.sqrt(n))
    base, extra = divmod(n, count)
    return [base + 1 if j < extra else base for j in range(count)]


def window_aspect(bounds):
    """The window's width over its height in character cells, from its bounds in points (a cell is about
    CELL_RATIO times as tall as it is wide)."""
    if bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
        return (bounds[2] - bounds[0]) / (bounds[3] - bounds[1]) * CELL_RATIO
    return DEFAULT_ASPECT


def typeable(path):
    """Whether `cd <shlex-quoted path>` reads the same in every shell: a control character would end or bend
    the line, and fish reads a backslash or a single quote inside single quotes differently from sh."""
    return isinstance(path, str) and not any(ord(c) < 32 or ord(c) == 127 or c in "\\'" for c in path)


def pane_plan(ref, pane, live_sessions):
    cwd = pane.get("cwd") or ""
    claude = pane.get("claude") or None
    item = {"ref": ref, "cwd": cwd, "profile": pane.get("profile") or "", "session": "", "title": "",
            "notes": [], "text": ""}
    if claude and claude.get("session") and not UUID.fullmatch(str(claude["session"])):
        claude = dict(claude, session="")
    if claude and claude.get("session"):
        cwd = claude.get("cwd") or cwd
        item["cwd"] = cwd
        if claude["session"] in live_sessions:
            item["notes"].append(("plan_live", {"session": claude["session"]}))
        else:
            item["session"], item["title"] = claude["session"], claude.get("title") or ""
            if claude.get("how") == "title":
                item["notes"].append(("plan_guessed", {}))
    elif claude:
        item["notes"].append(("plan_unknown_claude", {}))
    elif pane.get("program"):
        item["notes"].append(("plan_was_running", {"command": pane["program"]}))
    parts = []
    if cwd and not typeable(cwd):
        item["notes"].append(("plan_odd_dir", {}))
    elif cwd:
        parts.append("cd " + shlex.quote(cwd))
    if item["session"]:
        parts.append("claude --resume " + shlex.quote(item["session"]))
    item["text"] = " && ".join(parts)
    return item


def plan_from_snapshot(snap, live_sessions=()):
    plan = []
    for wi, w in enumerate(snap["windows"], 1):
        bounds = w.get("bounds")
        if not (isinstance(bounds, list) and len(bounds) == 4 and all(isinstance(b, int) for b in bounds)):
            bounds = None
        all_panes = [p for t in w["tabs"] for p in t["panes"]]
        sized = [(p.get("columns"), p.get("rows")) for p in all_panes
                 if isinstance(p.get("columns"), int) and isinstance(p.get("rows"), int)]
        full = (max(c for c, _ in sized), max(r for _, r in sized)) if sized else None
        tabs = []
        for ti, t in enumerate(w["tabs"], 1):
            if not t["panes"]:
                continue
            panes = [pane_plan("%d.%d.%d" % (wi, ti, pi), p, live_sessions) for pi, p in enumerate(t["panes"], 1)]
            tabs.append({"ref": "%d.%d" % (wi, ti), "panes": panes,
                         "columns": column_sizes(t["panes"], full, window_aspect(bounds))})
        if tabs:
            plan.append({"ref": str(wi), "bounds": bounds, "tabs": tabs})
    return plan


def orphans(entries, current_panes):
    """Registry entries whose pane is gone, oldest window first, in their original window/tab/pane order."""
    found = [e for pane, e in entries.items() if pane not in current_panes]
    return sorted(found, key=lambda e: (e.get("window", 0), e.get("tab", 0), e.get("pane_index", 0), e.get("updated", "")))


def plan_from_registry(found):
    """Group the orphaned sessions by the window and tab they had (from ITERM_SESSION_ID)."""
    windows = {}
    for e in found:
        windows.setdefault(e.get("window", 0), {}).setdefault(e.get("tab", 0), []).append(e)
    plan = []
    for wi, wkey in enumerate(sorted(windows), 1):
        tabs = []
        for ti, tkey in enumerate(sorted(windows[wkey]), 1):
            group = windows[wkey][tkey]
            panes = []
            for pi, e in enumerate(group, 1):
                pane = {"cwd": e.get("cwd", ""), "claude": {"session": e["claude_session"], "cwd": e.get("cwd", ""),
                                                             "title": transcript_title(e)}}
                panes.append(pane_plan("%d.%d.%d" % (wi, ti, pi), pane, ()))
            tabs.append({"ref": "%d.%d" % (wi, ti), "panes": panes, "columns": column_sizes(group)})
        plan.append({"ref": str(wi), "bounds": None, "tabs": tabs})
    return plan


def filter_plan(plan, refs):
    """Keep only the windows and tabs named in `refs` ("1", "2.3")."""
    if not refs:
        return plan
    out = []
    for w in plan:
        if w["ref"] in refs:
            out.append(w)
            continue
        tabs = [t for t in w["tabs"] if t["ref"] in refs]
        if tabs:
            out.append(dict(w, tabs=tabs))
    return out


def parse_refs(raw):
    refs = [r.strip() for r in (raw or "").split(",") if r.strip()]
    if not refs or not all(REF.fullmatch(r) for r in refs):
        raise UsageError(say("bad_refs"))
    return set(refs)


def plan_counts(plan):
    tabs = [t for w in plan for t in w["tabs"]]
    panes = [p for t in tabs for p in t["panes"]]
    return {"windows": len(plan), "tabs": len(tabs), "panes": len(panes), "claude": sum(1 for p in panes if p["session"])}


def tilde(path):
    home = str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def render_plan(plan, source):
    lines = [say("plan_head", source=source)]
    for w in plan:
        lines.append(say("plan_window", ref=w["ref"]))
        for t in w["tabs"]:
            lines.append(say("plan_tab", ref=t["ref"]))
            for p in t["panes"]:
                cwd = tilde(p["cwd"]) if p["cwd"] else ""
                if p["session"]:
                    title = '  "%s"' % p["title"] if p["title"] else ""
                    lines.append(say("plan_claude", ref=p["ref"], cwd=cwd, session=p["session"], title=title))
                elif cwd:
                    lines.append(say("plan_cd", ref=p["ref"], cwd=cwd))
                else:
                    lines.append(say("plan_empty_pane", ref=p["ref"]))
                for msg_id, values in p["notes"]:
                    lines.append(say(msg_id, **values))
    return lines


# ---------------------------------------------------------------- restoring


def slots(columns):
    """The creation order of a tab's panes for `columns` (panes per column): [(slot, from_slot, vertical)].
    Slot 0 is the tab's first pane; the first row is split to the right, then each column downwards. Slots are
    numbered column by column, which is the order the plan's panes are given in."""
    ops, starts, k = [], [], 0
    for size in columns:
        starts.append(k)
        k += size
    for j in range(1, len(columns)):
        ops.append((starts[j], starts[j - 1], True))
    for j, size in enumerate(columns):
        for i in range(1, size):
            ops.append((starts[j] + i, starts[j] + i - 1, False))
    return ops


def restore_script(plan):
    """(AppleScript text, argv). Every string from the plan (profiles, commands) travels in argv; the script holds
    only our own code and integers, so nothing in a snapshot can change what the script does."""
    args = []

    def arg(value):
        args.append(value)
        return "item %d of argv" % len(args)

    body = ["on run argv", '\ttell application id "%s" to activate' % ITERM_APP, "\tset opened to {}"]
    for w in plan:
        first = w["tabs"][0]["panes"][0]
        body.append("\tset w to my newWindow(%s)" % arg(first["profile"]))
        body.append("\tset end of opened to (id of w)")
        if w["bounds"]:
            body.append("\tmy setBounds(w, {%s})" % ", ".join(str(int(b)) for b in w["bounds"]))
        for ti, t in enumerate(w["tabs"]):
            if ti == 0:
                body.append('\ttell application id "%s" to set s0 to current session of current tab of w' % ITERM_APP)
            else:
                body.append("\tset t to my newTab(w, %s)" % arg(t["panes"][0]["profile"]))
                body.append('\ttell application id "%s" to set s0 to current session of t' % ITERM_APP)
            for slot, source, vertical in slots(t["columns"]):
                body.append("\tset s%d to my splitPane(s%d, %s, %s)" % (slot, source, "true" if vertical else "false",
                                                                        arg(t["panes"][slot]["profile"])))
            for slot, p in enumerate(t["panes"]):
                if p["text"]:
                    body.append("\tmy typeText(s%d, %s)" % (slot, arg(p["text"])))
    body += ["\treturn opened", "end run"]
    return RESTORE_HANDLERS + "\n" + "\n".join(body) + "\n", args


def execute_plan(plan):
    script, args = restore_script(plan)
    return osascript(script, args)


# ---------------------------------------------------------------- commands


def live_claude_sessions(entries, current):
    return {e["claude_session"] for pane, e in entries.items() if pane in current and not e.get("ended")}


def cmd_snapshot(name):
    if name and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}", name):
        raise UsageError(say("bad_name"))
    state = query_iterm()
    if state is None:
        raise UsageError(say("not_running"))
    snap = build_snapshot(state, registry_entries(), name=name)
    path = save_snapshot(snap, name=name)
    counts = snapshot_counts(snap)
    print(say("saved", path=tilde(str(path))))
    print(say("counts", **counts))
    if counts["guessed"]:
        print(say("guessed_claude", count=counts["guessed"]))
    if counts["unknown"]:
        print(say("unknown_claude", count=counts["unknown"]))
    return 0


def current_orphans():
    entries = registry_entries()
    state = query_iterm() if can_osascript() else None
    return orphans(entries, pane_ids(state)), entries, state


def cmd_list(as_json):
    found, _, _ = current_orphans()
    snaps = []
    for path in list_snapshots():
        snap = read_json(path)
        if valid_snapshot(snap):
            snaps.append({"name": path.stem, "path": str(path), "created": snap.get("created", ""), **snapshot_counts(snap)})
    recover = [{"session": e["claude_session"], "cwd": e.get("cwd", ""), "title": transcript_title(e),
                "iterm_id": e.get("iterm_id", ""), "updated": e.get("updated", ""), "ended": e.get("ended", "")} for e in found]
    if as_json:
        print(dump_json({"snapshots": snaps, "recover": recover}), end="")
        return 0
    print(say("list_head"))
    if not snaps:
        print(say("list_none"))
    for s in snaps:
        print(say("list_row", name=s["name"], counts=say("counts", **{k: s[k] for k in ("windows", "tabs", "panes", "claude")})))
    print()
    print(say("recover_head"))
    if not recover:
        print(say("recover_none"))
    for r in recover:
        print(say("recover_row", session=r["session"], cwd=tilde(r["cwd"]), title=r["title"]).rstrip())
    return 0


def run_plan(plan, source, yes):
    if not plan:
        print(say("plan_nothing"))
        return 1
    for line in render_plan(plan, source):
        print(line)
    counts = plan_counts(plan)
    if any(len(t["panes"]) > 1 for w in plan for t in w["tabs"]):
        print(say("plan_layout"))
    if not yes:
        print(say("plan_dry", **counts))
        return 0
    execute_plan(plan)
    print(say("opened", **counts))
    return 0


def cmd_restore(name, refs, yes):
    path, snap = find_snapshot(name)
    entries = registry_entries()
    state = query_iterm() if can_osascript() else None
    plan = filter_plan(plan_from_snapshot(snap, live_claude_sessions(entries, pane_ids(state))), refs)
    return run_plan(plan, path.stem, yes)


def cmd_recover(refs, yes):
    found, _, _ = current_orphans()
    plan = filter_plan(plan_from_registry(found), refs)
    return run_plan(plan, say("source_registry"), yes)


def cmd_forget(args):
    if args == ["--orphans"]:
        found, _, _ = current_orphans()
        panes = [e["pane"] for e in found]
    elif args and all(UUID.fullmatch(a) for a in args):
        wanted = {a.lower() for a in args}
        panes = [pane for pane, e in registry_entries().items() if e["claude_session"].lower() in wanted]
    else:
        raise UsageError(say("forget_usage"))
    count = sum(1 for pane in panes if remove_entry(pane))
    print(say("forgot", count=count))
    return 0


def collect_status():
    problems = []
    mac = can_osascript()
    entries = registry_entries()
    state = None
    if mac:
        try:
            state = query_iterm()
        except UsageError:
            state = None
    current = pane_ids(state)
    found = orphans(entries, current)
    snaps = list_snapshots()
    here = parse_iterm_id(os.environ.get(ENV_ITERM))
    here_entry = entries.get(here[3]) if here else None
    if not mac:
        problems.append(say("p_not_mac") if sys.platform != "darwin" else say("p_no_iterm"))
    if here and os.environ.get(ENV_SESSION) and not here_entry:
        problems.append(say("p_hook"))
    unknown = 0
    if state:
        for w in state["windows"]:
            for t in w["tabs"]:
                for p in t["panes"]:
                    if is_claude(p) and p["id"] not in entries:
                        unknown += 1
    if unknown:
        problems.append(say("p_unknown_claude", count=unknown))
    raw_env = os.environ.get(ENV_LANG)
    if raw_env and raw_env not in LANGS:
        problems.append(say("p_env", value=raw_env))
    return {
        "version": VERSION, "platform": sys.platform, "osascript": mac,
        "iterm": {"running": state is not None, "version": state["version"] if state else ""},
        "registry": {"total": len(entries), "open": len(entries) - len(found), "recover": len(found)},
        "snapshots": {"count": len(snaps), "latest": snaps[0].stem if snaps else ""},
        "this_pane": {"iterm": bool(here), "claude_session": here_entry["claude_session"] if here_entry else ""},
        "problems": problems,
    }


def print_status(st):
    print(say("s_head", version=st["version"]))
    print(say("s_platform", value=st["platform"]))
    if not st["osascript"]:
        iterm = say("s_iterm_none")
    elif st["iterm"]["running"]:
        iterm = say("s_iterm_running", version=st["iterm"]["version"])
    else:
        iterm = say("s_iterm_off")
    print(say("s_iterm", value=iterm))
    reg = st["registry"]
    print(say("s_registry", total=reg["total"], live=reg["open"], orphans=reg["recover"]))
    latest = say("s_latest", name=st["snapshots"]["latest"]) if st["snapshots"]["latest"] else ""
    print(say("s_snapshots", count=st["snapshots"]["count"], latest=latest))
    here = st["this_pane"]
    if not here["iterm"]:
        value = say("s_here_none")
    elif here["claude_session"]:
        value = say("s_here_known", session=here["claude_session"])
    else:
        value = say("s_here_missing")
    print(say("s_here", value=value))
    print()
    print(say("s_diagnosis"))
    for p in st["problems"] or [say("s_all_good")]:
        print("  - " + p)


def split_lang(args):
    """(the value of --lang or None, the other arguments). `--lang X` and `--lang=X` may stand anywhere."""
    flag, rest, i = None, [], 0
    while i < len(args):
        if args[i] == "--lang":
            flag = args[i + 1] if i + 1 < len(args) else ""
            i += 2
            continue
        if args[i].startswith("--lang="):
            flag = args[i][len("--lang="):]
        else:
            rest.append(args[i])
        i += 1
    return flag, rest


def take_option(args, name):
    """(the value of `name VALUE` or None, the other arguments)."""
    if name not in args:
        return None, args
    i = args.index(name)
    if i + 1 >= len(args):
        raise UsageError(say("bad_command", command=name))
    return args[i + 1], args[:i] + args[i + 2:]


def main(argv, stdin=None):
    """Run one command. The language of its messages is set here (--lang, then CAPYBARA_LANG, then en) and put
    back afterwards, so an in-process caller (the tests) never inherits another run's language."""
    global CLI_LANG
    stdin = stdin if stdin is not None else sys.stdin
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    before = CLI_LANG
    try:
        return run_command(argv, stdin)
    finally:
        CLI_LANG = before


def run_command(argv, stdin):
    global CLI_LANG
    cmd, (flag, args) = argv[0], split_lang(argv[1:])
    if cmd == "hook":
        if len(args) == 1:
            run_hook(args[0], stdin.read())
        return 0
    CLI_LANG = pick_lang(flag)
    try:
        if flag is not None and flag not in LANGS:
            raise UsageError(say("bad_flag"))
        if cmd == "status" and set(args) <= {"--json"}:
            st = collect_status()
            if "--json" in args:
                print(dump_json(st), end="")
            else:
                print_status(st)
            return 1 if st["problems"] else 0
        if cmd == "snapshot":
            name, rest = take_option(args, "--name")
            if rest:
                raise UsageError(say("bad_command", command=" ".join(argv)))
            return cmd_snapshot(name or "")
        if cmd == "list" and set(args) <= {"--json"}:
            return cmd_list("--json" in args)
        if cmd in ("restore", "recover"):
            only, rest = take_option(args, "--only")
            refs = parse_refs(only) if only is not None else None
            yes = "--yes" in rest
            rest = [a for a in rest if a != "--yes"]
            if cmd == "recover" and not rest:
                return cmd_recover(refs, yes)
            if cmd == "restore" and len(rest) <= 1 and not any(a.startswith("-") for a in rest):
                return cmd_restore(rest[0] if rest else "", refs, yes)
        if cmd == "forget":
            return cmd_forget(args)
        raise UsageError(say("bad_command", command=" ".join(argv)))
    except UsageError as exc:
        print(say("error", e=exc), file=sys.stderr)
        return 2


def utf8_stdio():
    for stream, errors in ((sys.stdin, "replace"), (sys.stdout, "strict"), (sys.stderr, "backslashreplace")):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)


if __name__ == "__main__":
    utf8_stdio()
    sys.exit(main(sys.argv[1:]))
