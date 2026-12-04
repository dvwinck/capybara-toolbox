"""The browser under a pseudo-terminal: what it does with keys, not how it looks (that is checked by hand)."""
import json
import os
import re
import select
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from helpers import (SCRIPT, SFCase, SID_1, SID_2, assistant, damage, folder_for, many_sessions, user,
                     write_session)

try:
    import fcntl
    import pty
    import struct
    import termios
    import curses  # noqa: F401  (the browser needs it; some Pythons are built without it)
except ImportError:  # pragma: no cover - not POSIX, or no curses
    pty = None

ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][0-9A-Za-z]|\x1b[=>]")
F5, F10, ENTER, RIGHT = b"\x1b[15~", b"\x1b[21~", b"\r", b"\x1bOC"  # as xterm sends them with the keypad on
# Keys are sent only once the session's row is on screen: the first frame (footer included) can come before the
# background index has filled the list, and a key read then has no session to act on.
BILLING, REPORT = "deploy the billing", "gerar o relat"  # the start of each title (`?` for the accent under LANG=C)
WAIT = 30.0  # seconds; generous for a slow CI machine, a normal run takes about one


@unittest.skipIf(pty is None, "needs a POSIX pseudo-terminal and curses")
class BrowserUnderATerminalTest(SFCase):
    def setUp(self):
        super().setUp()
        self.work, self.bin = self.cdir / "work", self.cdir / "bin"
        for d in (self.work / "app", self.work / "other", self.bin):
            d.mkdir(parents=True)
        self.app, self.other = str((self.work / "app").resolve()), str((self.work / "other").resolve())
        write_session(self.cdir, folder_for(self.app), SID_1, [
            user("gerar o relatório de vendas", ts="2026-11-26T17:02:00.000Z", cwd=self.app),
            assistant("O relatório está pronto.", ts="2026-11-26T17:05:00.000Z")])
        write_session(self.cdir, folder_for(self.other), SID_2, [
            user("deploy the billing service", ts="2026-11-25T10:02:00.000Z", cwd=self.other),
            assistant("Deployed.", ts="2026-11-25T10:05:00.000Z")])
        try:
            began = subprocess.run(["ps", "-o", "lstart=", "-p", str(os.getpid())], capture_output=True, text=True,
                                   env=dict(os.environ, LC_ALL="C", TZ="UTC"), timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            began = ""
        if not began:
            self.skipTest("ps cannot tell when this process started")
        (self.cdir / "sessions").mkdir()
        (self.cdir / "sessions" / ("%d.json" % os.getpid())).write_text(json.dumps(  # SID_2 is open "elsewhere": here
            {"pid": os.getpid(), "sessionId": SID_2, "cwd": self.other, "procStart": began, "kind": "interactive",
             "startedAt": "2026-11-25T10:00:00.000Z"}))
        self.ran = self.cdir / "claude-ran.txt"
        fake = self.bin / "claude"
        fake.write_text('#!/bin/sh\nprintf "%%s\\n" "$PWD" "$@" > "%s"\n' % self.ran)
        fake.chmod(0o755)

    def start(self, *argv, cols=80, rows=24, **env):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        environ = {"PATH": "%s:/usr/bin:/bin" % self.bin, "HOME": str(self.cdir), "TERM": "xterm-256color",
                   "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "CLAUDE_CONFIG_DIR": str(self.cdir)}
        environ.update(env)
        proc = subprocess.Popen([sys.executable, "-I", str(SCRIPT)] + list(argv), stdin=slave, stdout=slave,
                                stderr=slave, env=environ, cwd=self.app, start_new_session=True, close_fds=True)
        os.close(slave)
        self.addCleanup(self.stop, proc, master)
        self.master, self.proc, self.seen = master, proc, b""
        return proc

    def stop(self, proc, master):
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)

    def read(self, timeout):
        ready, _, _ = select.select([self.master], [], [], timeout)
        if not ready:
            return b""
        try:
            return os.read(self.master, 65536)
        except OSError:  # the other end closed (Linux reports EIO)
            return b""

    def wait_for(self, text):
        """Read the terminal until `text` shows (escape sequences removed); what came after it stays unread."""
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            plain = ANSI.sub(b"", self.seen)
            if text.encode() in plain:
                self.seen = b""
                return
            chunk = self.read(0.1)
            if not chunk and self.proc.poll() is not None:
                break
            self.seen += chunk
        self.fail("%r never showed; the screen had: %r" % (text, ANSI.sub(b"", self.seen)[-800:]))

    def finish(self):
        deadline = time.monotonic() + WAIT
        while self.proc.poll() is None and time.monotonic() < deadline:
            self.seen += self.read(0.1)
        while True:
            chunk = self.read(0)
            if not chunk:
                break
            self.seen += chunk
        self.assertIsNotNone(self.proc.poll(), "the browser did not exit")
        self.assertNotIn(b"Traceback", self.seen)
        return self.proc.returncode

    def ran_with(self):
        return self.ran.read_text().split("\n")[:-1] if self.ran.exists() else None

    def test_a_session_open_elsewhere_is_not_resumed_by_enter(self):
        self.start("--query", "billing")
        self.wait_for(BILLING)
        os.write(self.master, F5)
        self.wait_for("Resume anyway")
        os.write(self.master, ENTER + F10)  # Cancel is the default; then quit (keys are read in order)
        self.assertEqual(self.finish(), 0)
        self.assertIsNone(self.ran_with())

    def test_fork_resumes_a_new_session_from_it(self):
        self.start("--query", "billing")
        self.wait_for(BILLING)
        os.write(self.master, F5)
        self.wait_for("Resume anyway")
        os.write(self.master, RIGHT + ENTER)
        self.assertEqual(self.finish(), 0)
        self.assertEqual(self.ran_with(), [self.other, "--resume", SID_2, "--fork-session"])

    def test_an_ordinary_session_resumes_from_its_directory_in_a_small_window(self):
        self.start("--query", "relatório", cols=40, rows=10, LANG="C", LC_ALL="C", NO_COLOR="1")
        self.wait_for(REPORT)
        os.write(self.master, F5)
        self.assertEqual(self.finish(), 0)
        self.assertEqual(self.ran_with(), [self.app, "--resume", SID_1])

    def test_a_session_whose_state_cannot_be_told_is_confirmed_too(self):
        (self.cdir / "sessions" / "1.json").write_text(json.dumps(  # a process in another pid domain (a container)
            {"pid": 1, "sessionId": SID_1, "cwd": self.app, "procStart": "x", "kind": "interactive",
             "pidDomain": "container"}))
        self.start("--query", "relatório")
        self.wait_for(REPORT)
        os.write(self.master, F5)
        self.wait_for("Resume anyway")
        os.write(self.master, ENTER + F10)
        self.assertEqual(self.finish(), 0)
        self.assertIsNone(self.ran_with())


class BrowserLogicTest(SFCase):
    """The browser's own logic, without curses: a fake screen of 24x80."""

    def app(self, idx, job=None):
        app = self.sf.App(SimpleNamespace(error=Exception), idx, job, self.cdir, "en", "", None)
        app.scr = mock.Mock(getmaxyx=lambda: (24, 80))
        return app

    def index(self):
        idx = self.sf.Index(self.sf.index_path(self.cdir))
        self.addCleanup(lambda: idx.close())
        return idx

    def history_sessions(self, idx, count):
        """`count` sessions straight into the index (writing that many transcripts would be slow), each with one
        message that has the word `deploy`."""
        sf, files, messages = self.sf, [], []
        for n in range(count):
            sid = "%08x-2222-4222-8222-222222222222" % n
            meta = sf.history_meta({"id": sid, "cwds": ["/w/app"], "first_ts": 1.79e9 + n, "last_ts": 1.79e9 + n,
                                    "prompts": 1, "first_prompt": "deploy %d" % n, "last_prompt": "deploy %d" % n})
            files.append((meta["key"], sid, "{}", json.dumps(meta), meta["last_ts"]))
            messages.append((meta["key"], meta["last_ts"], "user", 0, "deploy number %d" % n))
        idx.conn.executemany("INSERT INTO files(key, sid, state, meta, last_ts) VALUES (?, ?, ?, ?, ?)", files)
        idx.conn.executemany("INSERT INTO messages(key, ts, role, offset, text) VALUES (?, ?, ?, ?, ?)", messages)

    def test_the_browser_lists_every_session(self):
        idx = self.index()
        self.history_sessions(idx, 520)
        app = self.app(idx)
        for query in ("", "deploy"):
            with self.subTest(query=query):
                app.query = query
                app.search_now()
                self.assertEqual(len(app.hits), 520)  # no cap: the list is every session it finds
        self.assertEqual(len(self.sf.search(idx, self.sf.parse_query("deploy", self.now()), limit=20)), 20)

    def now(self):
        from datetime import datetime
        return datetime.now().astimezone()

    def test_snippets_are_fetched_for_the_rows_on_screen_only(self):
        idx = self.index()
        self.history_sessions(idx, 60)
        app = self.app(idx)
        app.query = "deploy"
        app.search_now()
        self.assertTrue(all(h.snippet is None for h in app.hits))  # none fetched by the search itself
        snippet_rows = [r for r, row in enumerate(app.rows) if row[0] == "snippet"]
        self.assertEqual(len(snippet_rows), 60)  # each keeps its row, so the list does not move when they come
        app.load_snippets(0, 23)
        shown = {n for kind, n, _ in app.rows[:23] if kind != "day"}
        for n, hit in enumerate(app.hits):
            self.assertEqual(hit.snippet is not None, n in shown)
        n = min(shown)
        self.assertIn(self.sf.HL_ON + "deploy" + self.sf.HL_OFF, app.hits[n].snippet)
        self.assertIn(("snippet", n, app.hits[n].snippet), app.rows)

    def test_the_cli_search_still_fetches_every_snippet(self):
        idx = self.index()
        self.history_sessions(idx, 30)
        hits = self.sf.search(idx, self.sf.parse_query("deploy", self.now()))
        self.assertTrue(all(h.snippet and self.sf.HL_ON in h.snippet for h in hits))

    def test_a_damaged_index_is_rebuilt_by_the_job_and_reopened_by_the_browser(self):
        many_sessions(self.cdir, 24)
        idx = self.index()
        idx.update(self.cdir)
        idx.close()
        damage(self.sf.index_path(self.cdir), table="files")
        idx = self.index()  # the first page is whole: it opens
        self.assertFalse(idx.reset)
        job = self.sf.IndexJob(self.cdir)
        job.start()
        job.thread.join(30)
        done, total, finished, counts, error = job.snapshot()
        self.assertEqual((finished, error, counts.get("reset"), counts["added"]), (True, None, True, 24))
        app = self.app(idx, job)
        app.query = "w3x5"
        self.assertTrue(app.poll())
        self.assertIsNot(app.index, idx)  # its own connection pointed at the file thrown away
        self.addCleanup(app.index.close)
        self.assertEqual(app.notices, [app.t("index_rebuilt")])
        self.assertEqual(len(app.hits), 1)

    def test_damage_found_by_the_browser_search_rebuilds_once(self):
        many_sessions(self.cdir, 24)
        idx = self.index()
        idx.update(self.cdir)
        job = SimpleNamespace(snapshot=lambda: (24, 24, True, {"busy": False}, None), cancel=lambda: None)
        app = self.app(idx, job)
        self.addCleanup(lambda: app.job.cancel())
        broken = mock.Mock(side_effect=self.sf.sqlite3.DatabaseError("database disk image is malformed"))
        with mock.patch.object(self.sf, "search", broken):
            app.search_now()
            self.assertIsInstance(app.job, self.sf.IndexJob)  # a new update runs on the empty index
            self.assertEqual((app.notices, app.hits), ([app.t("index_rebuilt")], []))
            app.job.thread.join(30)
            app.search_now()  # a second failure in the same run is only said
        self.assertEqual(broken.call_count, 2)
        self.assertEqual(app.notices, [app.t("index_rebuilt")])
        self.assertIn("malformed", app.flash)
        app.poll()
        self.assertEqual(len(app.hits), 24)
