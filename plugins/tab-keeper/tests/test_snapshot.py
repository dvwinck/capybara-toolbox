import json
import os
import time

from helpers import PANE_A, PANE_B, PANE_C, SESSION_1, SESSION_2, SESSION_3, TabKeeperCase, query_output


def pane(pid, **kw):
    return dict({"id": pid}, **kw)


class QueryTest(TabKeeperCase):
    def test_the_query_output_is_parsed_into_windows_tabs_and_panes(self):
        out = query_output([(7, [1, 2, 3, 4], [[pane(PANE_A, cwd="/a b", name='x "y"'), pane(PANE_B)], [pane(PANE_C)]])])
        state = self.tk.parse_query(out)
        self.assertEqual(state["version"], "3.7.7")
        self.assertEqual(state["windows"][0]["bounds"], [1, 2, 3, 4])
        tabs = state["windows"][0]["tabs"]
        self.assertEqual([len(t["panes"]) for t in tabs], [2, 1])
        self.assertEqual(tabs[0]["panes"][0]["cwd"], "/a b")
        self.assertEqual(tabs[0]["panes"][0]["name"], 'x "y"')
        self.assertEqual(tabs[0]["panes"][0]["columns"], 80)

    def test_records_out_of_place_are_skipped(self):
        state = self.tk.parse_query("S\x1fx\x1eT\x1f1\x1eW\x1f1\x1fa\x1fb\x1fc\x1fd\x1e")
        self.assertEqual(state["windows"], [{"id": "1", "bounds": None, "tabs": []}])

    def test_a_record_with_a_wrong_field_count_or_pane_id_is_dropped(self):
        out = query_output([(1, [0, 0, 1, 1], [[pane(PANE_A), pane("not-a-uuid"), pane(PANE_B, name="x\x1fy")]])])
        panes = self.tk.parse_query(out)["windows"][0]["tabs"][0]["panes"]
        self.assertEqual([p["id"] for p in panes], [PANE_A])

    def test_the_query_script_scrubs_the_separators_inside_values(self):
        self.assertIn("character id 30, character id 31", self.tk.QUERY_SCRIPT.split("on run argv")[0])

    def test_iterm_not_running_is_not_launched_by_a_snapshot(self):
        self.osa.running = False
        rc, out, err = self.run_cli("snapshot")
        self.assertEqual(rc, 2)
        self.assertIn("iTerm2 is not running", err)
        self.assertEqual([s for s, _ in self.osa.calls if "on clean(v)" in s], [])


class SnapshotTest(TabKeeperCase):
    def setUp(self):
        super().setUp()
        self.osa.windows = [(1, [0, 0, 800, 600], [
            [pane(PANE_A, cwd="/work/api", job="2.1.322", command="claude", name="Sprint (claude)", columns=71, rows=56),
             pane(PANE_B, cwd="/work/web", job="node", command="npm run dev", columns=71, rows=56)],
            [pane(PANE_C, cwd="/work/api", job="claude", command="claude --resume " + SESSION_3, name="x", columns=143, rows=56)],
        ])]

    def snap(self):
        rc, out, err = self.run_cli("snapshot", "--name", "friday")
        self.assertEqual(rc, 0, err)
        files = list((self.home / "tab-keeper" / "snapshots").glob("*_friday.json"))
        self.assertEqual(len(files), 1)
        return json.loads(files[0].read_text(encoding="utf-8")), out

    def test_a_registered_pane_gets_its_session_from_the_registry(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/work/api")
        self.transcript("/work/api", SESSION_1, "auto", custom="Sprint")
        snap, out = self.snap()
        claude = snap["windows"][0]["tabs"][0]["panes"][0]["claude"]
        self.assertEqual((claude["session"], claude["how"], claude["title"]), (SESSION_1, "registry", "Sprint"))
        self.assertIn("1 window(s), 2 tab(s), 3 pane(s), 2 with a Claude session", out)

    def test_a_resume_on_the_command_line_names_the_session(self):
        snap, _ = self.snap()
        claude = snap["windows"][0]["tabs"][1]["panes"][0]["claude"]
        self.assertEqual((claude["session"], claude["how"]), (SESSION_3, "command"))

    def test_an_unregistered_claude_pane_is_found_by_its_tab_title(self):
        self.transcript("/work/api", SESSION_2, "Older", "Sprint")
        self.transcript("/work/api", SESSION_1, "Sprint", "Renamed since")
        snap, out = self.snap()
        claude = snap["windows"][0]["tabs"][0]["panes"][0]["claude"]
        self.assertEqual((claude["session"], claude["how"]), (SESSION_2, "title"))
        self.assertIn("1 session(s) found by the tab title", out)

    def test_a_session_already_registered_elsewhere_is_never_guessed(self):
        self.hook("start", PANE_C, SESSION_2, cwd="/work/api")
        self.transcript("/work/api", SESSION_2, "Sprint")
        snap, out = self.snap()
        self.assertEqual(snap["windows"][0]["tabs"][0]["panes"][0]["claude"]["session"], "")
        self.assertIn("1 pane(s) run Claude without a known session", out)

    def test_a_non_claude_pane_keeps_only_the_name_of_its_program(self):
        self.osa.windows[0][2][0][1]["command"] = "mysql -pS3cret --host db"
        snap, _ = self.snap()
        web = snap["windows"][0]["tabs"][0]["panes"][1]
        self.assertIsNone(web["claude"])
        self.assertEqual(web["program"], "mysql")
        text = json.dumps(snap)
        self.assertNotIn("S3cret", text)
        panes = [p for w in snap["windows"] for t in w["tabs"] for p in t["panes"]]
        self.assertEqual([p for p in panes if "command" in p or "job" in p], [])
        self.assertEqual(snap["windows"][0]["tabs"][1]["panes"][0]["program"], "claude")

    def test_two_snapshots_in_the_same_second_do_not_overwrite_each_other(self):
        now = self.tk.datetime(2026, 11, 12, 15, 0, 0)
        first = self.tk.save_snapshot({"tool": "tab-keeper", "windows": []}, now=now)
        second = self.tk.save_snapshot({"tool": "tab-keeper", "windows": []}, now=now)
        self.assertNotEqual(first, second)
        self.assertEqual(second.name, "2026-11-12_150000-2.json")

    def test_a_bad_name_is_refused(self):
        for name in ("../x", "a b", "-x", "x" * 41):
            with self.subTest(name=name):
                rc, _, err = self.run_cli("snapshot", "--name", name)
                self.assertEqual(rc, 2)


class PaneTitleTest(TabKeeperCase):
    def test_the_title_is_taken_out_of_the_pane_name(self):
        self.assertEqual(self.tk.pane_title("Sprint planning (claude)"), "Sprint planning")
        self.assertEqual(self.tk.pane_title("✳ Fix the parser (2.1.322)"), "Fix the parser")
        self.assertEqual(self.tk.pane_title("MLK-4787 Jira issue (claude)"), "MLK-4787 Jira issue")
        self.assertEqual(self.tk.pane_title('"quoted" (claude)'), '"quoted"')

    def test_the_default_title_never_matches(self):
        self.transcript("/w", SESSION_1, "Claude Code")
        self.assertEqual(self.tk.TitleIndex().find("/w", "Claude Code"), "")

    def test_a_pane_still_showing_an_earlier_title_is_found(self):
        """A title set from outside (handoff's --title) changes the transcript, not the open pane's title."""
        self.transcript("/w", SESSION_1, "Fix the parser", custom="Handoff names the session")
        self.assertEqual(self.tk.TitleIndex().find("/w", "Fix the parser"), SESSION_1)
        self.assertEqual(self.tk.TitleIndex().find("/w", "Handoff names the session"), SESSION_1)

    def test_the_current_title_wins_over_an_earlier_one(self):
        older = self.transcript("/w", SESSION_2, "Fix the parser")
        newer = self.transcript("/w", SESSION_1, "Fix the parser", "Parser and lexer")
        now = time.time()
        os.utime(older, (now - 60, now - 60))
        os.utime(newer, (now, now))  # the newer transcript is read first, yet its "Fix the parser" is history
        index = self.tk.TitleIndex()
        self.assertEqual(index.find("/w", "Fix the parser"), SESSION_2)
        self.assertEqual(index.find("/w", "Fix the parser"), SESSION_1)  # SESSION_2 is taken: the earlier title counts
        self.assertEqual(index.find("/w", "Fix the parser"), "")

    def test_the_project_folder_follows_claude_code_naming(self):
        self.assertEqual(self.tk.project_dir("/Users/me/projects/livon.universe").name, "-Users-me-projects-livon-universe")
