import sys

sys.dont_write_bytecode = True  # never leave __pycache__ inside the plugin (it would ship with it)

import contextlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.pop("CAPYBARA_LANG", None)  # the defaults the suite pins must not depend on the shell that runs it

ROOT = Path(__file__).resolve().parent.parent  # the plugin directory (plugins/session-finder)
SKILL = ROOT / "skills" / "session-finder"
SCRIPT = SKILL / "scripts" / "session_finder.py"

SID_1 = "11111111-1111-4111-8111-111111111111"
SID_2 = "22222222-2222-4222-8222-222222222222"
SID_3 = "33333333-3333-4333-8333-333333333333"
TS0 = "2026-11-26T17:02:00.000Z"


def _probe_fts5():
    """Whether this Python's SQLite has FTS5 with the tokenizer the index uses (checked without the script)."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='unicode61 remove_diacritics 2')")
        conn.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, 'row')")
        return True
    except sqlite3.Error:
        return False
    finally:
        conn.close()


HAS_FTS5 = _probe_fts5()


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # a dataclass looks its module up here (Python 3.9 fails without it)
    spec.loader.exec_module(mod)
    return mod


def load_sf():
    return load_module(SCRIPT, "session_finder")


def load_sync():
    return load_module(ROOT / "tools" / "sync.py", "session_finder_sync")


class SFCase(unittest.TestCase):
    """Every test gets a fresh copy of the script and its own Claude config directory (CLAUDE_CONFIG_DIR)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cdir = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.cdir)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CAPYBARA_LANG", None)
        for target in ("os.execv", "os.execvp", "os.chdir"):  # nothing under the suite replaces or moves the process
            guard = mock.patch(target, side_effect=AssertionError("real exec/chdir under the suite"))
            guard.start()
            self.addCleanup(guard.stop)
        # subprocess.run/Popen are not guarded: test_package runs tools/sync.py through it. A test that needs the
        # real one (e.g. the launcher test) may stop its own patcher; one that needs os.chdir does likewise.
        self.sf = load_sf()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.sf.main(list(argv))
        return rc, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------- transcript fixtures (what Claude Code writes)


def folder_for(cwd):
    """The project folder name Claude Code derives from a working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def rec(type, **fields):
    """One transcript record with the fields every record carries."""
    base = {"type": type, "uuid": "u-" + os.urandom(4).hex(), "timestamp": TS0, "sessionId": SID_1,
            "cwd": "/w/app", "gitBranch": "main", "version": "2.1.334"}
    base.update(fields)
    return base


def user(text, ts=TS0, cwd="/w/app", branch="main", **extra):
    """A user record; `extra` merges top-level fields such as isMeta=True or isSidechain=True."""
    return rec("user", timestamp=ts, cwd=cwd, gitBranch=branch,
               message={"role": "user", "content": text}, **extra)


def assistant(blocks_or_text, ts=TS0, model="claude-opus-5-5"):
    """An assistant record; a string becomes one text block, a list is used as the blocks."""
    blocks = [{"type": "text", "text": blocks_or_text}] if isinstance(blocks_or_text, str) else list(blocks_or_text)
    return rec("assistant", timestamp=ts, message={"role": "assistant", "model": model, "content": blocks})


def tool_use(name, input, id):
    """A tool_use block, to put in the list given to assistant()."""
    return {"type": "tool_use", "id": id, "name": name, "input": input}


def tool_result(id, text, ts=TS0):
    """The user record that carries a tool's answer."""
    return rec("user", timestamp=ts,
               message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": id, "content": text}]})


def write_session(cdir, folder, sid, records, raw_tail=b""):
    """Write projects/<folder>/<sid>.jsonl: one JSON per line, then raw_tail bytes (e.g. a half-written line)."""
    path = Path(cdir) / "projects" / folder / (sid + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in records)
    path.write_bytes(data + raw_tail)
    return path


def many_sessions(cdir, count, words=300):
    """`count` sessions in one folder, each with a long prompt and reply of words unique to it: enough pages for an
    index whose middle can be damaged while its first pages (the header, the schema, `info`) stay whole."""
    for n in range(count):
        sid = "%08x-1111-4111-8111-111111111111" % n
        text = " ".join("w%dx%d" % (n, k) for k in range(words))
        write_session(cdir, folder_for("/w/app"), sid, [user("deploy " + text), assistant("done " + text)])


def damage(path, fill=b"\x00", table=None):
    """Overwrite 8 KB in the middle of a file, on a page boundary, or the root page of `table`: what a disk or a
    crash may leave behind, past the first page (which opening reads). Zeros make SQLite report the file as
    malformed; other bytes inside a text value make it undecodable. The root page of `files` is read by every
    update."""
    size = os.path.getsize(path)
    assert size >= 64 * 1024, "too small an index to damage only its middle"
    if table is None:
        at, length = size // 2 // 4096 * 4096, 8192
    else:
        conn = sqlite3.connect(str(path))
        try:
            page = conn.execute("PRAGMA page_size").fetchone()[0]
            root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
        finally:
            conn.close()
        at, length = (root - 1) * page, page
    assert at > 0, "the first page holds the schema: damage there is found on opening"
    with open(path, "r+b") as fh:
        fh.seek(at)
        fh.write((fill * length)[:length])
