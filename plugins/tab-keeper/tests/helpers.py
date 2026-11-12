import sys

sys.dont_write_bytecode = True  # never leave __pycache__ inside the plugin (it would ship with it)

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.pop("CAPYBARA_LANG", None)  # the defaults the suite pins must not depend on the shell that runs it

ROOT = Path(__file__).resolve().parent.parent  # the plugin directory (plugins/tab-keeper)
SKILL = ROOT / "skills" / "tab-keeper"
SCRIPT = SKILL / "scripts" / "tab_keeper.py"

PANE_A = "0A70F654-27DA-4790-99E0-A3DC199268A2"
PANE_B = "D2A6D8D7-9C18-4CD5-A0F6-534760CDD524"
PANE_C = "C94A5D5F-3716-4D4D-B92C-69CBC2DBA316"
SESSION_1 = "0ec28b5d-7417-4df2-88da-4d3ee816a6a9"
SESSION_2 = "382e4087-fa48-4e10-a3da-f4934e5fa079"
SESSION_3 = "dacdc204-b4d7-4201-b366-31573687259d"


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_tk():
    return load_module(SCRIPT, "tab_keeper")


def load_sync():
    return load_module(ROOT / "tools" / "sync.py", "tab_keeper_sync")


def query_output(windows, version="3.7.7"):
    """What the query AppleScript prints for `windows`: [(window id, bounds, [[pane dict, ...] per tab])]."""
    rs, us = "\x1e", "\x1f"
    out = ["A" + us + version]
    for wid, bounds, tabs in windows:
        out.append(us.join(["W", str(wid)] + [str(b) for b in bounds]))
        for ti, panes in enumerate(tabs, 1):
            out.append("T" + us + str(ti))
            for p in panes:
                out.append(us.join(["S", p["id"], p.get("tty", "/dev/ttys001"), p.get("name", "zsh"), p.get("profile", "Default"),
                                    str(p.get("columns", 80)), str(p.get("rows", 24)), p.get("cwd", ""), p.get("job", "zsh"),
                                    p.get("command", "")]))
    return rs.join(out) + rs


class FakeOsa:
    """Stands in for osascript: answers the "is running" probe and the query, records every restore."""

    def __init__(self, windows=None, running=True):
        self.windows = windows or []
        self.running = running
        self.calls = []

    def __call__(self, script, args=(), timeout=None):
        self.calls.append((script, list(args)))
        if "is running" in script:
            return "true" if self.running else "false"
        if "on clean(v)" in script:
            return query_output(self.windows)
        return "4242"

    @property
    def restores(self):
        return [(s, a) for s, a in self.calls if "on newWindow" in s]


class TabKeeperCase(unittest.TestCase):
    """Every test gets its own Claude config directory (CLAUDE_CONFIG_DIR) and a fake osascript."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("ITERM_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CAPYBARA_LANG"):
            os.environ.pop(var, None)
        self.tk = load_tk()
        self.osa = FakeOsa()
        self.tk.osascript = self.osa
        self.tk.can_osascript = lambda: True

    def hook(self, event, pane, session, cwd="/work/api", window=0, tab=1, index=0, **extra):
        payload = dict({"session_id": session, "cwd": cwd, "transcript_path": "", "source": "startup"}, **extra)
        env = {"ITERM_SESSION_ID": "w%dt%dp%d:%s" % (window, tab, index, pane)}
        self.tk.run_hook(event, json.dumps(payload), env=env)

    def live(self):
        folder = self.home / "tab-keeper" / "live"
        return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")} if folder.is_dir() else {}

    def transcript(self, cwd, session, *titles, custom=None):
        folder = self.tk.project_dir(cwd)
        folder.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps({"type": "user", "message": "hi"})]
        lines += [json.dumps({"type": "ai-title", "aiTitle": t, "sessionId": session}) for t in titles]
        if custom:
            lines.append(json.dumps({"type": "custom-title", "customTitle": custom, "sessionId": session}))
        path = folder / (session + ".jsonl")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def run_cli(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.tk.main(list(argv), stdin=io.StringIO(stdin))
        return rc, out.getvalue(), err.getvalue()
