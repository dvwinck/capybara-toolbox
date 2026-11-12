import json
import re
import shlex

from helpers import PANE_A, PANE_B, PANE_C, SESSION_1, SESSION_2, SESSION_3, TabKeeperCase


def pane(cwd="/w", columns=80, rows=24, claude=None, **kw):
    return dict({"cwd": cwd, "columns": columns, "rows": rows, "claude": claude, "profile": "Default", "job": "zsh"}, **kw)


def snapshot(*windows):
    return {"tool": "tab-keeper", "windows": [{"bounds": [0, 0, 800, 600], "tabs": [{"panes": t} for t in w]} for w in windows]}


class LayoutTest(TabKeeperCase):
    def sizes(self, *dims, full=(215, 56)):
        return self.tk.column_sizes([{"columns": c, "rows": r} for c, r in dims], full)

    def test_panes_as_tall_as_the_window_sit_side_by_side(self):
        self.assertEqual(self.sizes((71, 56), (71, 56), (71, 56)), [1, 1, 1])

    def test_panes_as_wide_as_the_window_are_stacked(self):
        self.assertEqual(self.sizes((215, 27), (215, 28)), [2])

    def test_four_quarter_panes_are_a_two_by_two_grid(self):
        self.assertEqual(self.sizes((107, 27), (107, 27), (107, 27), (107, 28)), [2, 2])

    def test_without_sizes_up_to_three_panes_sit_side_by_side_and_more_form_a_grid(self):
        self.assertEqual(self.tk.column_sizes([{}] * 3), [1, 1, 1])
        self.assertEqual(self.tk.column_sizes([{}] * 5), [2, 2, 1])
        self.assertEqual(self.tk.column_sizes([{}]), [1])

    def test_slots_split_the_first_row_to_the_right_then_each_column_down(self):
        self.assertEqual(self.tk.slots([2, 2]), [(2, 0, True), (1, 0, False), (3, 2, False)])
        self.assertEqual(self.tk.slots([1, 1, 1]), [(1, 0, True), (2, 1, True)])
        self.assertEqual(self.tk.slots([3]), [(1, 0, False), (2, 1, False)])
        self.assertEqual(self.tk.slots([1]), [])


class PlanTest(TabKeeperCase):
    def test_claude_panes_resume_their_session_in_their_directory(self):
        snap = snapshot([[pane("/work/api", claude={"session": SESSION_1, "cwd": "/work/api", "title": "Sprint", "how": "registry"}),
                          pane("/work/web", program="npm")]])
        plan = self.tk.plan_from_snapshot(snap)
        first, second = plan[0]["tabs"][0]["panes"]
        self.assertEqual(first["text"], "cd /work/api && claude --resume " + SESSION_1)
        self.assertEqual(second["text"], "cd /work/web")
        self.assertEqual(second["notes"], [("plan_was_running", {"command": "npm"})])

    def test_a_session_still_open_is_not_resumed_twice(self):
        snap = snapshot([[pane(claude={"session": SESSION_1, "cwd": "/w", "title": "", "how": "registry"})]])
        item = self.tk.plan_from_snapshot(snap, live_sessions={SESSION_1})[0]["tabs"][0]["panes"][0]
        self.assertEqual(item["text"], "cd /w")
        self.assertEqual(item["notes"][0][0], "plan_live")

    def test_an_unknown_claude_session_only_gets_the_directory(self):
        snap = snapshot([[pane(claude={"session": "", "cwd": "/w", "title": "", "how": ""})]])
        item = self.tk.plan_from_snapshot(snap)[0]["tabs"][0]["panes"][0]
        self.assertEqual((item["text"], item["notes"]), ("cd /w", [("plan_unknown_claude", {})]))

    def test_odd_paths_reach_the_shell_quoted(self):
        cwd = "/tmp/a \"q\" $(touch pwned); `x` & é"
        snap = snapshot([[pane(cwd, claude={"session": SESSION_1, "cwd": cwd, "title": "", "how": "registry"})]])
        text = self.tk.plan_from_snapshot(snap)[0]["tabs"][0]["panes"][0]["text"]
        self.assertEqual(shlex.split(text), ["cd", cwd, "&&", "claude", "--resume", SESSION_1])

    def test_a_directory_a_shell_could_read_differently_is_never_typed(self):
        for cwd in ("/tmp/it's", "/tmp/a\\b", "/tmp/a\ntouch pwned", "/tmp/\x1b]0;x\x07", "/tmp/\x7f"):
            with self.subTest(cwd=cwd):
                snap = snapshot([[pane(cwd, claude={"session": SESSION_1, "cwd": cwd, "title": "", "how": "registry"})]])
                item = self.tk.plan_from_snapshot(snap)[0]["tabs"][0]["panes"][0]
                self.assertEqual(item["text"], "claude --resume " + SESSION_1)
                self.assertIn(("plan_odd_dir", {}), item["notes"])

    def test_a_session_that_is_not_a_uuid_is_never_typed(self):
        for session in ("x; touch pwned", "$(id)", SESSION_1 + " --dangerously-skip-permissions"):
            with self.subTest(session=session):
                snap = snapshot([[pane("/w", claude={"session": session, "cwd": "/w", "title": "", "how": "registry"})]])
                item = self.tk.plan_from_snapshot(snap)[0]["tabs"][0]["panes"][0]
                self.assertEqual((item["text"], item["notes"]), ("cd /w", [("plan_unknown_claude", {})]))

    def test_only_keeps_the_named_windows_and_tabs(self):
        plan = self.tk.plan_from_snapshot(snapshot([[pane()], [pane()]], [[pane()]]))
        self.assertEqual([t["ref"] for w in self.tk.filter_plan(plan, {"1.2", "2"}) for t in w["tabs"]], ["1.2", "2.1"])
        self.assertEqual(self.tk.filter_plan(plan, {"9"}), [])

    def test_a_snapshot_with_bad_bounds_restores_without_them(self):
        snap = snapshot([[pane()]])
        snap["windows"][0]["bounds"] = ["1; do shell script \"x\"", 2, 3, 4]
        self.assertIsNone(self.tk.plan_from_snapshot(snap)[0]["bounds"])


class ScriptTest(TabKeeperCase):
    def plan(self):
        cwd = '/tmp/a"b $(x)'
        return self.tk.plan_from_snapshot(snapshot(
            [[pane(cwd, claude={"session": SESSION_1, "cwd": cwd, "title": "", "how": "registry"}, profile='Evil" & quit'),
              pane("/w", rows=24)],
             [pane("/x", columns=215, rows=27), pane("/y", columns=215, rows=28)]]))

    def test_no_string_from_the_snapshot_appears_in_the_script(self):
        script, args = self.tk.restore_script(self.plan())
        for value in ('Evil" & quit', '/tmp/a"b $(x)', SESSION_1, "/w", "/x"):
            self.assertNotIn(value, script)
        self.assertIn('Evil" & quit', args)
        self.assertIn("cd " + shlex.quote('/tmp/a"b $(x)') + " && claude --resume " + SESSION_1, args)
        for ref in re.findall(r"item (\d+) of argv", script):
            self.assertLessEqual(int(ref), len(args))

    def test_the_script_builds_every_tab_and_split(self):
        script, _ = self.tk.restore_script(self.plan())
        self.assertEqual(script.count("my newWindow("), 1)
        self.assertEqual(script.count("my newTab("), 1)
        self.assertEqual(len(re.findall(r"my splitPane\(s\d+, true", script)), 1)
        self.assertEqual(len(re.findall(r"my splitPane\(s\d+, false", script)), 1)
        self.assertEqual(script.count("my typeText("), 4)
        self.assertIn("my setBounds(w, {0, 0, 800, 600})", script)


class RestoreCommandTest(TabKeeperCase):
    def write_snapshot(self, name, snap):
        folder = self.home / "tab-keeper" / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (name + ".json")).write_text(json.dumps(snap), encoding="utf-8")

    def test_restore_prints_the_plan_and_opens_nothing_without_yes(self):
        self.write_snapshot("2026-11-12_100000_friday", snapshot([[pane("/w", claude={"session": SESSION_1, "cwd": "/w", "title": "Sprint", "how": "title"})]]))
        rc, out, err = self.run_cli("restore", "friday")
        self.assertEqual(rc, 0, err)
        self.assertIn("claude --resume " + SESSION_1 + '  "Sprint"', out)
        self.assertIn("found by the tab title", out)
        self.assertIn("Run again with --yes", out)
        self.assertEqual(self.osa.restores, [])

    def test_restore_yes_runs_the_script_once(self):
        self.write_snapshot("2026-11-12_100000", snapshot([[pane("/w")]]))
        rc, out, err = self.run_cli("restore", "--yes")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.osa.restores), 1)
        self.assertIn("opened 1 window(s), 1 tab(s) and 1 pane(s)", out)

    def test_restore_defaults_to_the_latest_snapshot(self):
        self.write_snapshot("2026-11-11_100000", snapshot([[pane("/old")]]))
        self.write_snapshot("2026-11-12_100000", snapshot([[pane("/new")]]))
        _, out, _ = self.run_cli("restore")
        self.assertIn("/new", out)
        self.assertNotIn("/old", out)

    def test_unknown_ambiguous_and_broken_snapshots_are_errors(self):
        rc, _, err = self.run_cli("restore")
        self.assertEqual(rc, 2)
        self.assertIn("no snapshot saved yet", err)
        self.write_snapshot("2026-11-12_100000_a", snapshot([[pane()]]))
        self.write_snapshot("2026-11-12_110000_ab", snapshot([[pane()]]))
        self.write_snapshot("2026-11-12_120000_broken", {"tool": "other"})
        self.assertIn("no snapshot matches", self.run_cli("restore", "zzz")[2])
        self.assertIn("more than one snapshot", self.run_cli("restore", "2026-11-12_1")[2])
        self.assertEqual(self.run_cli("restore", "2026-11-12_100000_a")[0], 0)  # an exact name wins over partial ones
        self.assertIn("is not a tab-keeper snapshot", self.run_cli("restore", "broken")[2])

    def test_a_session_open_now_is_not_resumed_again(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/w")
        self.osa.windows = [(1, [0, 0, 1, 1], [[{"id": PANE_A, "cwd": "/w", "job": "claude", "command": "claude"}]])]
        self.write_snapshot("2026-11-12_100000", snapshot([[pane("/w", claude={"session": SESSION_1, "cwd": "/w", "title": "", "how": "registry"})]]))
        _, out, _ = self.run_cli("restore")
        self.assertIn("is still open in iTerm2", out)
        self.assertNotIn("claude --resume", out)


class RecoverTest(TabKeeperCase):
    def test_sessions_whose_pane_is_gone_are_grouped_by_their_old_window_and_tab(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/a", window=0, tab=1, index=0)
        self.hook("start", PANE_B, SESSION_2, cwd="/b", window=0, tab=1, index=1)
        self.hook("start", PANE_C, SESSION_3, cwd="/c", window=0, tab=3, index=0)
        self.osa.running = False  # iTerm2 crashed: every pane is gone
        rc, out, err = self.run_cli("recover")
        self.assertEqual(rc, 0, err)
        self.assertIn("Tab 1.1", out)
        self.assertIn("Tab 1.2", out)
        self.assertIn("1.1.2  /b  claude --resume " + SESSION_2, out)
        self.assertEqual(self.osa.restores, [])

    def test_a_pane_still_open_is_not_recovered(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/a")
        self.hook("start", PANE_B, SESSION_2, cwd="/b")
        self.osa.windows = [(1, [0, 0, 1, 1], [[{"id": PANE_A}]])]
        _, out, _ = self.run_cli("recover")
        self.assertNotIn(SESSION_1, out)
        self.assertIn(SESSION_2, out)

    def test_nothing_to_recover_exits_one(self):
        rc, out, _ = self.run_cli("recover", "--yes")
        self.assertEqual((rc, out.strip()), (1, "Nothing to open."))
        self.assertEqual(self.osa.restores, [])

    def test_recover_yes_opens_and_forget_drops(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/a")
        self.osa.running = False
        rc, out, _ = self.run_cli("recover", "--yes")
        self.assertEqual((rc, len(self.osa.restores)), (0, 1))
        self.assertEqual(self.run_cli("forget", SESSION_1)[1].strip(), "removed 1 registry entr(ies)")
        self.assertEqual(self.live(), {})

    def test_forget_orphans_keeps_open_panes(self):
        self.hook("start", PANE_A, SESSION_1)
        self.hook("start", PANE_B, SESSION_2)
        self.osa.windows = [(1, [0, 0, 1, 1], [[{"id": PANE_A}]])]
        self.run_cli("forget", "--orphans")
        self.assertEqual(list(self.live()), [PANE_A])


class AmbiguousLayoutTest(TabKeeperCase):
    def test_a_tab_that_is_its_own_reference_is_arranged_by_the_window_aspect(self):
        stacked = [{"columns": 215, "rows": 27}, {"columns": 215, "rows": 28}]
        self.assertEqual(self.tk.column_sizes(stacked, (215, 28), aspect=3.5), [2])
        side = [{"columns": 71, "rows": 56}] * 3
        self.assertEqual(self.tk.column_sizes(side, (71, 56), aspect=3.5), [1, 1, 1])
        grid = [{"columns": 107, "rows": 27}] * 4
        self.assertEqual(self.tk.column_sizes(grid, (107, 27), aspect=3.8), [2, 2])

    def test_the_window_aspect_comes_from_its_bounds(self):
        self.assertAlmostEqual(self.tk.window_aspect([0, 0, 1000, 500]), 2 * self.tk.CELL_RATIO)
        self.assertEqual(self.tk.window_aspect(None), self.tk.DEFAULT_ASPECT)
        self.assertEqual(self.tk.window_aspect([5, 5, 5, 5]), self.tk.DEFAULT_ASPECT)
