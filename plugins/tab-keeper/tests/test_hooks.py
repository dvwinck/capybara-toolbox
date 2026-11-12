import json
import subprocess
import sys
import os
from datetime import datetime, timedelta

from helpers import PANE_A, PANE_B, SCRIPT, SESSION_1, SESSION_2, TabKeeperCase


class HookStartTest(TabKeeperCase):
    def test_a_session_in_an_iterm_pane_is_registered_under_the_pane(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/work/api", window=0, tab=4, index=2)
        entry = self.live()[PANE_A]
        self.assertEqual(entry["claude_session"], SESSION_1)
        self.assertEqual(entry["cwd"], "/work/api")
        self.assertEqual((entry["window"], entry["tab"], entry["pane_index"]), (0, 4, 2))
        self.assertEqual(entry["iterm_id"], "w0t4p2:" + PANE_A)

    def test_outside_iterm_or_with_a_bad_payload_nothing_is_written(self):
        self.tk.run_hook("start", json.dumps({"session_id": SESSION_1}), env={})
        self.tk.run_hook("start", json.dumps({"session_id": SESSION_1}), env={"ITERM_SESSION_ID": "garbage"})
        self.tk.run_hook("start", json.dumps({"session_id": "not-a-uuid"}), env={"ITERM_SESSION_ID": "w0t0p0:" + PANE_A})
        self.tk.run_hook("start", "not json", env={"ITERM_SESSION_ID": "w0t0p0:" + PANE_A})
        self.tk.run_hook("start", "[1, 2]", env={"ITERM_SESSION_ID": "w0t0p0:" + PANE_A})
        self.assertEqual(self.live(), {})

    def test_clear_replaces_the_session_of_the_pane(self):
        self.hook("start", PANE_A, SESSION_1)
        self.hook("end", PANE_A, SESSION_1, reason="clear")
        self.hook("start", PANE_A, SESSION_2, source="clear")
        self.assertEqual(self.live()[PANE_A]["claude_session"], SESSION_2)

    def test_a_session_resumed_in_another_pane_moves_its_entry(self):
        self.hook("start", PANE_A, SESSION_1)
        self.hook("start", PANE_B, SESSION_1, source="resume")
        self.assertEqual(list(self.live()), [PANE_B])

    def test_entries_not_refreshed_for_thirty_days_are_pruned(self):
        old = datetime.now() - timedelta(days=31)
        self.tk.hook_start({"session_id": SESSION_1, "cwd": "/a"}, {"ITERM_SESSION_ID": "w0t0p0:" + PANE_A}, now=old)
        self.hook("start", PANE_B, SESSION_2)
        self.assertEqual(list(self.live()), [PANE_B])

    def test_a_broken_registry_file_is_ignored(self):
        folder = self.home / "tab-keeper" / "live"
        folder.mkdir(parents=True)
        (folder / (PANE_B + ".json")).write_text("{broken", encoding="utf-8")
        (folder / "other.json").write_text(json.dumps({"pane": "x", "claude_session": SESSION_2}), encoding="utf-8")
        self.hook("start", PANE_A, SESSION_1)
        self.assertEqual(list(self.tk.registry_entries()), [PANE_A])


class HookEndTest(TabKeeperCase):
    def test_a_deliberate_end_removes_the_entry(self):
        for reason in ("prompt_input_exit", "logout", "clear"):
            with self.subTest(reason=reason):
                self.hook("start", PANE_A, SESSION_1)
                self.hook("end", PANE_A, SESSION_1, reason=reason)
                self.assertEqual(self.live(), {})

    def test_any_other_end_keeps_the_entry_marked_as_ended(self):
        self.hook("start", PANE_A, SESSION_1)
        self.hook("end", PANE_A, SESSION_1, reason="other")
        self.assertEqual(self.live()[PANE_A]["ended"], "other")

    def test_the_end_of_another_session_leaves_the_pane_alone(self):
        self.hook("start", PANE_A, SESSION_2)
        self.hook("end", PANE_A, SESSION_1, reason="prompt_input_exit")
        self.assertEqual(self.live()[PANE_A]["claude_session"], SESSION_2)


class HookProcessTest(TabKeeperCase):
    def test_the_hook_prints_nothing_and_exits_zero_even_on_garbage(self):
        env = dict(os.environ, ITERM_SESSION_ID="w0t1p0:" + PANE_A, PYTHONDONTWRITEBYTECODE="1")
        for stdin in (json.dumps({"session_id": SESSION_1, "cwd": "/w"}), "garbage", ""):
            for event in ("start", "end", "unknown"):
                with self.subTest(stdin=stdin, event=event):
                    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "hook", event], input=stdin,
                                       capture_output=True, text=True, env=env)
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertIn(PANE_A, self.live())

    def test_an_unwritable_registry_never_fails_the_hook(self):
        (self.home / "tab-keeper").write_text("a file where the folder should be", encoding="utf-8")
        self.hook("start", PANE_A, SESSION_1)  # no exception
        self.assertEqual(self.tk.registry_entries(), {})
