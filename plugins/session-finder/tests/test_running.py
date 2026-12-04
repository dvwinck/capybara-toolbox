import builtins
import json
import os
from pathlib import Path
from unittest import mock

from helpers import SFCase, SID_1, SID_2, SID_3

START = "Thu Nov 26 17:02:00 2026"
START_MS = 1795712520000


class RunningCase(SFCase):
    def entry(self, n, sid=SID_1, name=None, **fields):
        body = {"pid": n, "sessionId": sid, "cwd": "/w/app", "startedAt": START_MS, "procStart": START,
                "kind": "interactive"}
        body.update(fields)
        folder = self.cdir / "sessions"
        folder.mkdir(exist_ok=True)
        path = folder / ((name or str(n)) + ".json")
        path.write_text(json.dumps(body))
        return path

    def run_(self, ps=None, alive=None):
        return self.sf.running_sessions(self.cdir, ps=ps or (lambda pid: START), alive=alive or (lambda pid: True))


class RunningTests(RunningCase):
    def test_a_live_matching_pid_is_running(self):
        self.entry(123)
        info = self.run_()[SID_1]
        self.assertEqual((info.pid, info.cwd, info.kind), (123, "/w/app", "interactive"))
        self.assertEqual(info.started, self.sf.parse_ts(START_MS))

    def test_whitespace_in_the_process_start_does_not_matter(self):
        self.entry(123, procStart="Thu Nov  6 07:02:00 2026")
        self.assertIn(SID_1, self.run_(ps=lambda pid: "Thu Nov 6 07:02:00 2026\n"))

    def test_a_reused_pid_is_not_running(self):
        self.entry(123)
        self.assertEqual(self.run_(ps=lambda pid: "Fri Dec  4 09:00:00 2026"), {})

    def test_a_dead_pid_is_not_running(self):
        self.entry(123)
        asked = []
        self.assertEqual(self.run_(alive=lambda pid: asked.append(pid) or False), {})
        self.assertEqual(asked, [123])

    def test_unknown_when_ps_fails(self):
        self.entry(123)
        self.assertEqual(self.run_(ps=lambda pid: None), {SID_1: None})

    def test_unknown_when_the_pid_belongs_to_another_domain(self):
        other = "linux" if self.sf.sys.platform == "darwin" else "darwin"
        self.entry(123, pidDomain=other)
        self.entry(124, sid=SID_2, pidDomain="darwin" if self.sf.sys.platform == "darwin" else self.sf.sys.platform)
        asked = []
        got = self.run_(alive=lambda pid: asked.append(pid) or True)
        self.assertEqual(got[SID_1], None)
        self.assertIsNotNone(got[SID_2])
        self.assertEqual(asked, [124])  # a pid of another domain is never signalled

    def test_key_files_are_never_opened(self):
        self.entry(123)
        (self.cdir / "sessions" / "secret.key").write_text("hush")
        (self.cdir / "sessions" / "secret.json.key").write_text("hush")
        real_open, real_read = builtins.open, Path.read_text

        def guard_open(file, *a, **k):
            if str(file).endswith(".key"):
                raise AssertionError("opened " + str(file))
            return real_open(file, *a, **k)

        def guard_read(path, *a, **k):
            if str(path).endswith(".key"):
                raise AssertionError("read " + str(path))
            return real_read(path, *a, **k)

        with mock.patch("builtins.open", guard_open), mock.patch.object(Path, "read_text", guard_read):
            self.assertEqual(list(self.run_()), [SID_1])

    def test_symlinks_and_directories_are_not_followed(self):
        outside = self.cdir / "outside.json"
        outside.write_text(json.dumps({"pid": 5, "sessionId": SID_1, "procStart": START, "cwd": "/x", "kind": "bg"}))
        folder = self.cdir / "sessions"
        folder.mkdir()
        os.symlink(outside, folder / "link.json")
        (folder / "dir.json").mkdir()
        self.assertEqual(self.run_(), {})

    def test_bad_json_and_non_uuid_entries_are_skipped(self):
        folder = self.cdir / "sessions"
        folder.mkdir()
        (folder / "bad.json").write_text("{not json")
        (folder / "list.json").write_text("[1, 2]")
        (folder / "binary.json").write_bytes(b"\xff\xfe\x00")
        self.entry(1, sid="not-a-uuid")
        self.entry(2, sid=7)
        self.entry(3, pid="3")
        self.entry(4, pid=True)
        self.entry(5, pid=-5)
        self.entry(6, cwd=None)
        self.entry(7, procStart=None)
        self.entry(8, kind=3)
        self.entry(9, sid=SID_3)
        self.assertEqual(list(self.run_()), [SID_3])

    def test_a_missing_folder_or_a_huge_file_gives_nothing(self):
        self.assertEqual(self.run_(), {})
        folder = self.cdir / "sessions"
        folder.mkdir()
        (folder / "big.json").write_text(json.dumps({"pad": "x" * 2_000_000}))
        self.assertEqual(self.run_(), {})

    def test_a_known_entry_wins_over_an_unknown_one_for_the_same_session(self):
        other = "linux" if self.sf.sys.platform == "darwin" else "darwin"
        self.entry(123, pidDomain=other)  # unknown (None)
        self.entry(124)  # running
        self.assertEqual(self.run_()[SID_1].pid, 124)
        self.entry(125, name="zz-read-last", pidDomain=other)
        self.assertIsNotNone(self.run_()[SID_1])  # whichever order the files are read in

    def test_session_ids_are_lower_case_keys(self):
        sid = "abcdef12-abcd-4bcd-8bcd-abcdef123456"
        self.entry(123, sid=sid.upper())
        self.assertEqual(list(self.run_()), [sid])

    def test_a_missing_started_at_is_none(self):
        self.entry(123, startedAt="garbage")
        self.assertIsNone(self.run_()[SID_1].started)


class PsTests(RunningCase):
    def test_ps_is_asked_in_the_c_locale_and_utc(self):
        done = mock.Mock(returncode=0, stdout=START + "\n")
        with mock.patch.object(self.sf.subprocess, "run", return_value=done) as run, \
                mock.patch.object(self.sf.shutil, "which", return_value="/bin/ps") as which:
            self.assertEqual(self.sf.ps_lstart(42).strip(), START)
        which.assert_called_once_with("ps")
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["/bin/ps", "-o", "lstart=", "-p", "42"])  # the path found, never a second search
        self.assertEqual((kwargs["env"]["LC_ALL"], kwargs["env"]["TZ"], kwargs["timeout"]), ("C", "UTC", 2))
        self.assertTrue(kwargs["capture_output"] and kwargs["text"])

    def test_a_ps_not_found_or_relative_is_none(self):
        for found in (None, "ps", "./ps", ""):
            with self.subTest(found=found), mock.patch.object(self.sf.shutil, "which", return_value=found), \
                    mock.patch.object(self.sf.subprocess, "run") as run:
                self.assertIsNone(self.sf.ps_lstart(42))
                run.assert_not_called()

    def test_ps_failures_are_none(self):
        for boom in (OSError("no ps"), self.sf.subprocess.TimeoutExpired("ps", 2)):
            with mock.patch.object(self.sf.subprocess, "run", side_effect=boom):
                self.assertIsNone(self.sf.ps_lstart(42))
        for done in (mock.Mock(returncode=1, stdout=""), mock.Mock(returncode=0, stdout="  \n")):
            with mock.patch.object(self.sf.subprocess, "run", return_value=done):
                self.assertIsNone(self.sf.ps_lstart(42))


class PidAliveTests(RunningCase):
    def test_alive_dead_and_foreign_pids(self):
        with mock.patch.object(self.sf.os, "kill") as kill:
            self.assertTrue(self.sf.pid_alive(7))
            kill.assert_called_with(7, 0)
            kill.side_effect = PermissionError
            self.assertTrue(self.sf.pid_alive(7))
            kill.side_effect = ProcessLookupError
            self.assertFalse(self.sf.pid_alive(7))
            kill.side_effect = OSError
            self.assertFalse(self.sf.pid_alive(7))
