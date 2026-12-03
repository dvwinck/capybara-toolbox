import json

from helpers import (SFCase, SID_1, SID_2, SID_3, TS0, assistant, folder_for, rec, tool_result, tool_use, user)

TS1 = "2026-11-26T17:05:00.000Z"
TS2 = "2026-11-26T18:00:00.000Z"
TS_LATE = "2026-12-01T00:00:00.000Z"


def build(sf, records, folder=None, sid=SID_1):
    builder = sf.MetaBuilder("k:" + sid, sid, folder or folder_for("/w/app"))
    for record in records:
        builder.feed(record)
    return builder


class MetaTests(SFCase):
    def test_encode_dir_replaces_everything_but_letters_and_digits(self):
        self.assertEqual(self.sf.encode_dir("/w/my app/v1.2"), "-w-my-app-v1-2")

    def test_title_chain_prefers_rename_then_agent_then_ai_then_prompt(self):
        sf = self.sf
        prompt = user("fix the parser in app.py")
        cases = [
            ([prompt, rec("ai-title", aiTitle="Some AI"), rec("agent-name", agentName="Agent"),
              rec("custom-title", customTitle="Renamed")], ("Renamed", "custom")),
            ([prompt, rec("ai-title", aiTitle="Some AI"), rec("agent-name", agentName="Agent")], ("Agent", "agent")),
            ([prompt, rec("ai-title", aiTitle="First AI"), rec("ai-title", aiTitle="Last AI")], ("Last AI", "ai")),
            ([prompt], ("fix the parser in app.py", "prompt")),
            ([assistant("hello")], ("", "none")),
        ]
        for records, expected in cases:
            m = build(sf, records).meta()
            self.assertEqual((m["title"], m["title_source"]), expected)
        long = build(sf, [user("word " * 40)]).meta()
        self.assertEqual(len(long["title"]), 60)
        self.assertTrue(long["title"].endswith("…"))

    def test_the_last_title_wins_and_unsafe_characters_are_replaced(self):
        records = [rec("custom-title", customTitle="Old"), rec("custom-title", customTitle="New\x1b[31m\ntitle")]
        m = build(self.sf, records).meta()
        self.assertEqual(m["title"], "New�[31m title")

    def test_home_is_the_first_cwd_that_encodes_to_the_folder(self):
        sf = self.sf
        records = [user("a", cwd="/w/other"), user("b", cwd="/w/app"), user("c", cwd="/w/app/sub")]
        m = build(sf, records, folder=folder_for("/w/app")).meta()
        self.assertEqual(m["home"], "/w/app")
        self.assertEqual(m["cwds"], ["/w/other", "/w/app", "/w/app/sub"])
        self.assertIsNone(build(sf, records, folder=folder_for("/w/elsewhere")).meta()["home"])

    def test_branch_is_the_last_one_seen_and_branches_keep_first_seen_order(self):
        records = [user("a", branch="main"), user("b", branch="feat"), user("c", branch="main")]
        m = build(self.sf, records).meta()
        self.assertEqual((m["branch"], m["branches"]), ("main", ["main", "feat"]))

    def test_dates_come_from_user_and_assistant_records_only(self):
        sf = self.sf
        records = [assistant("b", ts=TS1), user("a", ts=TS0), rec("cost-state", timestamp=TS_LATE, totalCostUSD=1),
                   rec("ai-title", timestamp=TS_LATE, aiTitle="x")]
        m = build(sf, records).meta()
        self.assertEqual((m["first_ts"], m["last_ts"]), (sf.parse_ts(TS0), sf.parse_ts(TS1)))
        self.assertEqual(build(sf, [rec("ai-title", aiTitle="x")]).meta()["first_ts"], None)
        bad = build(sf, [user("a", ts="garbage"), user("b", ts=TS2)]).meta()
        self.assertEqual((bad["first_ts"], bad["last_ts"]), (sf.parse_ts(TS2),) * 2)

    def test_counts_cost_files_prs_artifacts_chain_tools(self):
        sf = self.sf
        agent = assistant([{"type": "text", "text": "starting"}, tool_use("Agent", {"prompt": "go"}, "t1"),
                           tool_use("Task", {"prompt": "go"}, "t2"), tool_use("Bash", {"command": "ls"}, "t3")])
        records = [
            user("first question", ts=TS0),
            agent,
            tool_result("t1", "done"),
            assistant([tool_use("Read", {"file_path": "/w/app/a.py"}, "t4")], ts=TS1),  # no text block: not a reply
            user("<command-name>/x</command-name>"),
            user("meta", isMeta=True),
            user("second question\n\twith  spaces", ts=TS2, entrypoint="cli"),
            rec("permission-mode", permissionMode="plan"),
            rec("permission-mode", permissionMode="acceptEdits"),
            rec("mode", mode="normal"),
            rec("cost-state", totalCostUSD=1.5, totalAPIDuration=1200, totalLinesAdded=10, totalLinesRemoved=3,
                modelUsage={"claude-opus-5-5": {"inputTokens": 100, "outputTokens": 50, "cacheReadInputTokens": 9}}),
            rec("cost-state", totalCostUSD=2.5, totalAPIDuration=2000, totalLinesAdded=12, totalLinesRemoved=4,
                modelUsage={"claude-opus-5-5": {"inputTokens": 200, "outputTokens": 80},
                            "claude-haiku-5": {"inputTokens": 5, "outputTokens": 1}}),
            rec("file-history-delta", trackingPath="/w/app/a.py"),
            rec("file-history-snapshot", snapshot={"trackedFileBackups": {"/w/app/b.py": {}, "/w/app/a.py": {}}}),
            rec("file-history-delta", trackingPath="/w/app/b.py"),
            rec("pr-link", prRepository="acme/app", prNumber=12),
            rec("pr-link", prRepository="acme/app", prNumber=12),
            rec("pr-link", prRepository="acme/lib", prNumber=3),
            rec("frame-link", title="Design", frameUrl="https://example.test/a"),
            rec("frame-link", title="Design", frameUrl="https://example.test/a"),
            rec("continued-in", continuedInSessionId=SID_2),
            rec("continued-in", continuedInSessionId=SID_3),
            rec("tools-used", tools=["Bash", "Read"]),
            rec("tools-used", tools=["Read", "Edit"]),
        ]
        records[0]["sessionId"] = SID_2  # a record that carries another session id (a resumed or forked file)
        m = build(sf, records).meta()
        self.assertEqual(m["inner_ids"], [SID_2])
        self.assertEqual((m["prompts"], m["replies"], m["subagents"]), (2, 1, 2))
        self.assertEqual(m["first_prompt"], "first question")
        self.assertEqual(m["last_prompt"], "second question with spaces")
        self.assertEqual((m["version"], m["entrypoint"]), ("2.1.334", "cli"))
        self.assertEqual(m["permission_mode"], "acceptEdits")
        self.assertEqual(m["cost"], {"usd": 2.5, "api_ms": 2000, "lines_added": 12, "lines_removed": 4, "models": {
            "claude-opus-5-5": {"input": 200, "output": 80}, "claude-haiku-5": {"input": 5, "output": 1}}})
        self.assertEqual(m["files"], ["/w/app/a.py", "/w/app/b.py"])
        self.assertEqual(m["prs"], ["acme/app#12", "acme/lib#3"])
        self.assertEqual(m["artifacts"], [{"title": "Design", "url": "https://example.test/a"}])
        self.assertEqual(m["continued_in"], SID_3)
        self.assertEqual(m["tools"], ["Bash", "Read", "Edit"])
        self.assertEqual((m["key"], m["id"], m["folder"]), ("k:" + SID_1, SID_1, folder_for("/w/app")))
        self.assertEqual((m["stub"], m["history_only"]), (False, False))
        self.assertEqual(set(m), {
            "key", "id", "folder", "inner_ids", "title", "title_source", "home", "cwds", "branch", "branches",
            "first_ts", "last_ts", "prompts", "replies", "subagents", "version", "entrypoint", "permission_mode",
            "cost", "files", "prs", "artifacts", "continued_in", "tools", "first_prompt", "last_prompt", "stub",
            "history_only"})

    def test_mode_is_the_fallback_for_the_permission_mode_and_a_session_without_cost_has_none(self):
        m = build(self.sf, [user("a"), rec("mode", mode="plan")]).meta()
        self.assertEqual((m["permission_mode"], m["cost"], m["version"]), ("plan", None, "2.1.334"))
        self.assertEqual(build(self.sf, [user("a")]).meta()["permission_mode"], None)

    def test_a_cost_state_without_anything_recognisable_keeps_the_last_real_one(self):
        records = [rec("cost-state", totalCostUSD=2.0), rec("cost-state", note="empty"),
                   rec("cost-state", totalCostUSD="oops", modelUsage={"m": "bad"})]
        cost = build(self.sf, records).meta()["cost"]
        self.assertEqual(cost, {"usd": 0, "api_ms": 0, "lines_added": 0, "lines_removed": 0, "models": {}})
        self.assertEqual(build(self.sf, records[:2]).meta()["cost"]["usd"], 2.0)

    def test_files_are_capped_at_200_in_first_seen_order(self):
        records = [rec("file-history-delta", trackingPath="/f/%03d" % i) for i in range(250)]
        files = build(self.sf, records + [rec("file-history-delta", trackingPath="/f/000")]).meta()["files"]
        self.assertEqual(files, ["/f/%03d" % i for i in range(200)])

    def test_malformed_records_are_ignored(self):
        records = [rec("pr-link", prRepository="acme/app"), rec("pr-link", prNumber=1),
                   rec("frame-link", title="no url"), rec("tools-used", tools="Bash"),
                   rec("file-history-snapshot", snapshot="x"), rec("file-history-snapshot", snapshot={}),
                   rec("custom-title", customTitle=5), rec("continued-in"), {"type": 5}, {}]
        m = build(self.sf, records).meta()
        self.assertEqual((m["prs"], m["artifacts"], m["tools"], m["files"], m["title_source"], m["continued_in"]),
                         ([], [], [], [], "none", None))

    def test_state_round_trip_continues_where_it_stopped(self):
        records = [user("first", ts=TS0, branch="main"), assistant("reply", ts=TS1),
                   rec("custom-title", customTitle="Name"), rec("tools-used", tools=["Bash"]),
                   rec("file-history-delta", trackingPath="/w/app/a.py"),
                   rec("cost-state", totalCostUSD=1.0, modelUsage={"m": {"inputTokens": 1, "outputTokens": 2}}),
                   user("second", ts=TS2, branch="feat", cwd="/w/other"), rec("tools-used", tools=["Bash", "Edit"]),
                   rec("pr-link", prRepository="a/b", prNumber=1), rec("file-history-delta", trackingPath="/w/app/a.py"),
                   assistant([tool_use("Agent", {}, "t")], ts=TS2)]
        whole = build(self.sf, records).meta()
        for k in range(len(records) + 1):
            first = build(self.sf, records[:k])
            resumed = self.sf.MetaBuilder.from_state(json.loads(json.dumps(first.state())))
            for record in records[k:]:
                resumed.feed(record)
            self.assertEqual(resumed.meta(), whole, k)
        state = build(self.sf, records).state()
        self.assertEqual(json.loads(json.dumps(state)), state)

    def test_meta_and_state_are_copies(self):
        builder = build(self.sf, [user("a"), rec("tools-used", tools=["Bash"])])
        builder.meta()["tools"].append("Hacked")
        builder.state()["tools"].append("Hacked")
        self.assertEqual(builder.meta()["tools"], ["Bash"])

    def test_a_file_with_only_an_ai_title_is_a_stub(self):
        m = build(self.sf, [rec("ai-title", aiTitle="Just a title")]).meta()
        self.assertTrue(m["stub"])
        self.assertEqual((m["title"], m["first_ts"], m["last_ts"], m["prompts"]), ("Just a title", None, None, 0))
        self.assertFalse(build(self.sf, [assistant("hi")]).meta()["stub"])
