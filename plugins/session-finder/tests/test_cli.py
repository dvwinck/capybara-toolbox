import ast
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from unittest import mock

from helpers import (SCRIPT, SFCase, SID_1, SID_2, SID_3, assistant, damage, folder_for, many_sessions,
                     rec, tool_use, user, write_session)

# Every function that prints; later tasks add their cmd_* functions here.
PRINTING = ("main", "cmd_search", "cmd_show", "cmd_index", "cmd_purge", "cmd_install", "cmd_uninstall",
            "cmd_status", "run_ui")
PT_WORDS = {"nao", "sessao", "sessoes", "janela", "janelas", "aba", "abas", "painel", "paineis", "registro", "uso",
            "erro", "nenhum", "nenhuma", "plano", "aberto", "fechado", "rodava", "salvo", "titulo", "diretorio", "tudo",
            "certo", "ainda", "esta", "sera", "retomada", "confira", "antes", "restaurar", "rode", "depois", "padrao",
            "busca", "buscar", "conversa", "ajuda", "ou", "aceita", "desconhecido"}


class LanguageTablesTest(SFCase):
    def test_the_tables_agree_in_both_languages_and_are_plain_ascii(self):
        en, pt = self.sf.MSG["en"], self.sf.MSG["pt-BR"]
        self.assertEqual(set(en), set(pt))
        for key in en:
            with self.subTest(key=key):
                self.assertEqual(set(re.findall(r"\{(\w+)\}", en[key])), set(re.findall(r"\{(\w+)\}", pt[key])))
                self.assertTrue(en[key].isascii() and pt[key].isascii(), key)

    def test_no_portuguese_literal_is_left_in_the_functions_that_print(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        found = []
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and (n.name in PRINTING or n.name.startswith("cmd_"))):
            body = fn.body[1:] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body
            for node in (n for stmt in body for n in ast.walk(stmt)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if set(re.split(r"[^a-z]+", node.value.lower())) & PT_WORDS:
                        found.append("%s: %r" % (fn.name, node.value))
        self.assertEqual(found, [], "Portuguese left outside MSG:\n" + "\n".join(found))

    def test_every_message_id_used_exists(self):
        text = SCRIPT.read_text(encoding="utf-8")
        used = set(re.findall(r'(?:\bsay|\.t)\("(\w+)"', text))  # say() in the commands, App.t() in the browser
        self.assertEqual(used - set(self.sf.MSG["en"]), set())


class LanguageTest(SFCase):
    def test_lang_flag_then_capybara_lang_then_english(self):
        self.assertIn("usage: session-finder", self.run_cli("--help")[1])
        self.assertIn("uso: session-finder", self.run_cli("--help", "--lang", "pt-BR")[1])
        with mock.patch.dict(os.environ, {"CAPYBARA_LANG": "pt-BR"}):
            self.assertIn("uso: session-finder", self.run_cli("--help")[1])
            self.assertIn("usage: session-finder", self.run_cli("--help", "--lang=en")[1])
        self.assertIn("usage: session-finder", self.run_cli("--help")[1])  # the language does not leak into the next run

    def test_a_bad_lang_is_a_usage_error(self):
        rc, _, err = self.run_cli("search", "x", "--lang", "fr")
        self.assertEqual(rc, 2)
        self.assertIn("--lang takes en or pt-BR", err)


class CommandLineTest(SFCase):
    def test_unknown_commands_are_a_usage_error_on_one_line(self):
        rc, out, err = self.run_cli("bogus")
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("unknown command", err)

    def test_a_flag_without_its_value_is_a_usage_error(self):
        for argv in (["--claude-dir"], ["--help", "--lang"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*argv)[0], 2)


class PathsTest(SFCase):
    def test_claude_dir_follows_the_flag_then_the_environment(self):
        self.assertEqual(self.sf.claude_dir("/x"), Path("/x"))
        self.assertEqual(self.sf.claude_dir(None), self.cdir)

    def test_without_either_it_is_dot_claude_in_the_home(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAUDE_CONFIG_DIR")
            self.assertEqual(self.sf.claude_dir(None), Path.home() / ".claude")

    def test_the_tool_keeps_its_files_in_one_folder_of_the_claude_dir(self):
        self.assertEqual(self.sf.tool_dir(Path("/x")), Path("/x/session-finder"))


class CommandCase(SFCase):
    """Sessions whose working directories really exist, so that they can be resumed."""

    def setUp(self):
        super().setUp()
        self.work = self.cdir / "work"

    def make(self, name, sid, records_fn, **kwargs):
        """A session in a real directory `work/<name>`; records_fn(cwd) gives its records."""
        cwd = self.work / name
        cwd.mkdir(parents=True, exist_ok=True)
        return write_session(self.cdir, folder_for(str(cwd)), sid, records_fn(str(cwd)), **kwargs)

    def deploy(self, name="app", sid=SID_1, text="deploy the billing service", **kwargs):
        return self.make(name, sid, lambda cwd: [
            user(text, ts="2026-11-26T17:02:00.000Z", cwd=cwd, branch="feat/billing"),
            assistant("The deploy went fine.", ts="2026-11-26T17:05:00.000Z"),
        ], **kwargs)

    def json_run(self, *argv):
        rc, out, err = self.run_cli(*argv, "--json")
        return rc, json.loads(out), err


class SearchCommandTest(CommandCase):
    def test_search_json_envelope_and_exit_codes(self):
        self.deploy()
        rc, body, err = self.json_run("search", "deploy")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(set(body), {"schema", "untrusted", "tested_claude", "sessions"})
        self.assertEqual((body["schema"], body["untrusted"], body["tested_claude"]), (1, True, self.sf.TESTED_CLAUDE))
        (item,) = body["sessions"]
        self.assertEqual(set(item), {"id", "key", "title", "home", "branch", "last_activity", "running", "snippet",
                                     "resume"})
        self.assertEqual(item["id"], SID_1)
        self.assertEqual(item["home"], str(self.work / "app"))
        self.assertEqual(item["branch"], "main")  # the branch of the last record
        self.assertEqual(item["last_activity"], "2026-11-26T17:05:00Z")
        self.assertIs(item["running"], False)
        self.assertIn("deploy", item["snippet"])
        self.assertNotIn(self.sf.HL_ON, item["snippet"])
        self.assertNotIn(self.sf.HL_OFF, item["snippet"])
        self.assertEqual(item["resume"], "cd -- %s && claude --resume %s" % (shlex.quote(str(self.work / "app")), SID_1))
        rc, body, err = self.json_run("search", "zzzzzzqq")
        self.assertEqual((rc, body["sessions"]), (1, []))  # nothing found: exit 1, still parseable
        rc, out, err = self.run_cli("search", "zzzzzzqq")
        self.assertEqual((rc, out), (1, ""))

    def test_running_is_true_null_or_false(self):
        self.deploy()
        self.deploy("web", SID_2)
        self.deploy("lib", SID_3)
        info = self.sf.RunInfo(1, "/x", None, "interactive")
        with mock.patch.object(self.sf, "running_sessions", return_value={SID_1: info, SID_2: None}):
            _, body, _ = self.json_run("search", "deploy")
        self.assertEqual({i["id"]: i["running"] for i in body["sessions"]}, {SID_1: True, SID_2: None, SID_3: False})

    def test_search_text_output_strips_markers_and_controls(self):
        hostile = "deploy " + "\x1b" + "[31mred" + "\u202e" + "gnp.exe" + "\x07 now"
        self.deploy(text=hostile)
        rc, out, err = self.run_cli("search", "deploy")
        self.assertEqual(rc, 0)
        for bad in ("\x1b", "\u202e", "\x07", self.sf.HL_ON, self.sf.HL_OFF):
            self.assertNotIn(bad, out)
        lines = out.splitlines()
        self.assertEqual(len(lines), 2)  # the hit and its snippet
        self.assertTrue(lines[0].startswith("2026-11-2"))
        self.assertIn("app", lines[0])
        self.assertIn("deploy", lines[1])

    def test_all_shows_the_stubs(self):
        self.deploy()
        self.make("stub", SID_2, lambda cwd: [rec("custom-title", customTitle="nothing", cwd=cwd, sessionId=SID_2)])
        self.assertEqual([i["id"] for i in self.json_run("search")[1]["sessions"]], [SID_1])
        self.assertEqual({i["id"] for i in self.json_run("search", "--all")[1]["sessions"]}, {SID_1, SID_2})

    def test_limit_and_order(self):
        self.deploy()
        self.deploy("web", SID_2, text="deploy the web app")
        self.assertEqual(len(self.json_run("search", "deploy", "--limit", "1")[1]["sessions"]), 1)
        self.assertEqual(len(self.json_run("search", "deploy", "--limit=5", "--order", "relevance")[1]["sessions"]), 2)
        for argv in (["--limit", "0"], ["--limit", "9" * 5000], ["--limit", "1" + "0" * 9], ["--limit", "x"], ["--limit", "-3"], ["--limit", "1.5"], ["--order", "size"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_cli("search", "deploy", *argv)
                self.assertEqual((rc, out), (2, ""))
                self.assertEqual(err.count("\n"), 1)

    def test_an_unknown_option_is_a_usage_error_and_double_dash_ends_options(self):
        self.deploy(text="deploy --force")
        rc, out, err = self.run_cli("search", "deploy", "--frobnicate")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("--frobnicate", err)
        rc, out, _ = self.run_cli("search", "--json", "--", "--force")
        self.assertEqual((rc, [i["id"] for i in json.loads(out)["sessions"]]), (0, [SID_1]))

    def test_query_errors_go_to_stderr_and_the_search_still_runs(self):
        self.deploy()
        rc, body, err = self.json_run("search", "deploy", "@31/02")
        self.assertEqual((rc, len(body["sessions"])), (0, 1))
        self.assertEqual(err.strip(), self.sf.say("bad_date", token="@31/02"))

    def test_messages_follow_the_language(self):
        self.deploy()
        rc, out, err = self.run_cli("search", "zzzzzzqq", "--lang", "pt-BR")
        self.assertEqual(rc, 1)
        self.assertIn(self.sf.MSG["pt-BR"]["no_match"], err)
        rc, out, err = self.run_cli("search", "zzzzzzqq")
        self.assertIn(self.sf.MSG["en"]["no_match"], err)

    def test_a_corrupt_index_is_rebuilt_with_the_notice_on_stderr(self):
        self.deploy()
        self.run_cli("index")
        self.sf.index_path(self.cdir).write_bytes(b"this is not a database" * 100)
        rc, body, err = self.json_run("search", "deploy")
        self.assertEqual((rc, len(body["sessions"])), (0, 1))  # stdout stays parseable
        self.assertEqual(err.strip(), self.sf.say("index_rebuilt"))
        rc, out, err = self.run_cli("index")
        self.assertNotIn(self.sf.say("index_rebuilt"), err)  # only the run that rebuilt says so

    def test_no_json_string_exceeds_its_cap(self):
        long_cwd = "/" + "d" * 150
        folder = folder_for(long_cwd)
        write_session(self.cdir, folder, SID_1, [
            user("deploy " + "word " * 400, ts="2026-11-26T17:02:00.000Z", cwd=long_cwd, branch="b" * 1000),
            assistant("deploy " + "reply " * 400, ts="2026-11-26T17:05:00.000Z"),
            rec("custom-title", customTitle="T" * 1000, cwd=long_cwd, gitBranch="b" * 1000),
        ])
        rc, body, _ = self.json_run("search", "deploy", "--all")
        self.assertEqual(rc, 0)
        (item,) = body["sessions"]
        for key, value in item.items():
            if isinstance(value, str):
                with self.subTest(key=key):
                    self.assertLessEqual(len(value), 200 if key == "snippet" else 300)
        self.assertEqual(len(item["branch"]), 300)
        self.assertEqual(len(item["title"]), 300)
        self.assertIsNone(item["resume"])  # the home does not exist, and a command is never cut to fit


class ToolLineTest(CommandCase):
    def test_json_never_carries_a_tool_line(self):
        token = "ghp_" + "x" * 36
        self.make("app", SID_1, lambda cwd: [
            user("please look at the release", ts="2026-11-26T17:02:00.000Z", cwd=cwd),
            assistant([tool_use("Bash", {"command": "curl -H 'Authorization: " + token + "' https://api.example/deploykey"},
                                "t1")], ts="2026-11-26T17:03:00.000Z"),
        ])
        rc, out, _ = self.run_cli("search", "deploykey", "--json")
        self.assertEqual(rc, 0)
        self.assertNotIn(token, out)
        self.assertNotIn("curl", out)
        self.assertNotIn("Authorization", out)
        (item,) = json.loads(out)["sessions"]
        self.assertIsNone(item["snippet"])
        self.assertEqual(item["title"], "please look at the release")  # the session itself is still found
        rc, text, _ = self.run_cli("search", "deploykey")
        self.assertIn(token, text)  # a person at a terminal may see the command

    def test_json_never_carries_a_bash_mode_line_from_the_history(self):
        token = "ghp_" + "y" * 36
        (self.cdir / "history.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
            {"display": "! curl -H 'Authorization: " + token + "' https://api.example/deploykey", "project": "/w/old",
             "sessionId": SID_3, "timestamp": 1795712520000},
            {"display": "migrar a fila", "project": "/w/old", "sessionId": SID_3, "timestamp": 1795712580000},
        )))
        rc, out, _ = self.run_cli("search", "deploykey", "--json")
        self.assertEqual(rc, 0)
        self.assertNotIn(token, out)
        (item,) = json.loads(out)["sessions"]
        self.assertIsNone(item["snippet"])
        self.assertEqual(item["title"], "migrar a fila")  # a bash command is not a prompt, nor a title

    def test_a_snippet_from_a_conversation_message_is_kept(self):
        self.deploy()
        (item,) = self.json_run("search", "deploy")[1]["sessions"]
        self.assertIsInstance(item["snippet"], str)


class ResumeTest(CommandCase):
    def test_resume_command_quotes_every_part(self):
        self.assertEqual(self.sf.resume_command("/a b/c'd", ["claude", "--resume", SID_1]),
                         "cd -- '/a b/c'\"'\"'d' && claude --resume " + SID_1)

    def test_only_a_resumable_session_has_a_command(self):
        self.deploy()
        meta = self.sf.Index(self.sf.index_path(self.cdir))
        self.addCleanup(meta.close)
        meta.update(self.cdir)
        base = meta.sessions()[0]
        hit = lambda **over: self.sf.hit_json(self.sf.Hit(meta=dict(base, **over)), {})
        self.assertIn("claude --resume " + SID_1, hit()["resume"])
        self.assertIsNone(hit(history_only=True)["resume"])
        self.assertIsNone(hit(home=str(self.work / "gone"))["resume"])  # the directory is gone
        self.assertIsNone(hit(home=None)["resume"])
        self.assertIsNone(hit(home="relative/dir")["resume"])
        self.assertIsNone(hit(home=str(self.work / "app") + "\x1b")["resume"])
        self.assertIsNone(hit(home=str(self.work / "app") + "\u202e")["resume"])
        self.assertIsNone(hit(home=str(self.work / "app") + "\n")["resume"])
        self.assertIsNone(hit(id="not-a-uuid")["resume"])
        self.assertIsNone(hit(id=SID_1 + "; rm -rf ~")["resume"])


class ShowCommandTest(CommandCase):
    def setUp(self):
        super().setUp()
        self.deploy(sid="aaaaaaaa-1111-4111-8111-111111111111")
        self.deploy("web", sid="aaaaaaaa-2222-4222-8222-222222222222", text="deploy the web app")
        self.deploy("lib", sid="bbbbbbbb-3333-4333-8333-333333333333", text="deploy the library")

    def test_show_by_prefix_and_ambiguity(self):
        rc, out, err = self.run_cli("show", "bbbbbbbb")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("bbbbbbbb-3333-4333-8333-333333333333", out)
        self.assertIn("deploy the library", out)
        self.assertEqual(self.run_cli("show", "BBBBBBBB-3333")[0], 0)  # case does not matter
        self.assertEqual(self.run_cli("show", "bbbbbbbb-3333-4333-8333-333333333333")[0], 0)
        rc, out, err = self.run_cli("show", "aaaaaaaa")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("aaaaaaaa-1111", err)  # the candidates are named
        self.assertIn("aaaaaaaa-2222", err)
        rc, out, err = self.run_cli("show", "cccccccc")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("cccccccc", err)

    def test_running_is_yes_no_or_unknown(self):
        sid = "bbbbbbbb-3333-4333-8333-333333333333"
        line = lambda out: [l for l in out.splitlines() if l.startswith(self.sf.MSG["en"]["f_running"])][0]
        info = self.sf.RunInfo(1, "/x", None, "interactive")
        for state, want, as_json in ((info, "yes", True), (None, "unknown", None), ("absent", "no", False)):
            with self.subTest(want=want):
                running = {} if state == "absent" else {sid: state}
                with mock.patch.object(self.sf, "running_sessions", return_value=running):
                    rc, out, _ = self.run_cli("show", "bbbbbbbb")
                    body = self.json_run("show", "bbbbbbbb")[1]
                self.assertEqual(rc, 0)
                self.assertEqual(line(out).split(None, 1)[1].strip(), want)
                self.assertIs(body["sessions"][0]["running"], as_json)
        with mock.patch.object(self.sf, "running_sessions", return_value={sid: None}):
            out = self.run_cli("show", "bbbbbbbb", "--lang", "pt-BR")[1]
        self.assertIn(self.sf.MSG["pt-BR"]["running_unknown"], out)

    def test_a_session_in_two_folders_is_told_apart_by_its_key(self):
        sid = "dddddddd-5555-4555-8555-555555555555"
        for name in ("one", "two"):
            self.make(name, sid, lambda cwd: [user("fork of the deploy", ts="2026-11-26T17:02:00.000Z", cwd=cwd)])
        rc, out, err = self.run_cli("show", sid)
        self.assertEqual((rc, out), (2, ""))
        keys = [l.split()[0] for l in err.splitlines()[1:]]
        self.assertEqual(len(keys), 2)
        for key in keys:
            self.assertTrue(key.startswith("projects/") and key.endswith("/%s.jsonl" % sid), key)
        for key in keys:
            rc, out, err = self.run_cli("show", key)
            self.assertEqual((rc, err), (0, ""))
            self.assertIn(key, out)
        self.assertEqual(self.json_run("show", keys[0])[1]["sessions"][0]["key"], keys[0])
        self.assertEqual(self.run_cli("show", "projects/nope/x.jsonl")[0], 2)  # not a key and not an id

    def test_a_short_or_malformed_id_is_a_usage_error(self):
        for arg in ("bbbbbbb", "zzzzzzzz", "bbbbbbbb; rm"):
            with self.subTest(arg=arg):
                rc, out, err = self.run_cli("show", arg)
                self.assertEqual((rc, out), (2, ""))
                self.assertEqual(err.count("\n"), 1)
        self.assertEqual(self.run_cli("show")[0], 2)

    def test_show_prints_labels_from_the_language_table(self):
        out = self.run_cli("show", "bbbbbbbb")[1]
        self.assertIn(self.sf.MSG["en"]["f_last_ts"], out)
        out = self.run_cli("show", "bbbbbbbb", "--lang", "pt-BR")[1]
        self.assertIn(self.sf.MSG["pt-BR"]["f_last_ts"], out)
        self.assertNotIn(self.sf.MSG["en"]["f_last_ts"] + ":", out)

    def test_every_meta_field_shown_has_a_label(self):
        for name in self.sf.SHOW_FIELDS:
            for lang in ("en", "pt-BR"):
                self.assertIn("f_" + name, self.sf.MSG[lang])

    def test_show_json_is_the_envelope_with_one_capped_item(self):
        rc, body, err = self.json_run("show", "bbbbbbbb")
        self.assertEqual((rc, body["schema"], body["untrusted"]), (0, 1, True))
        (item,) = body["sessions"]
        self.assertEqual(item["id"], "bbbbbbbb-3333-4333-8333-333333333333")
        self.assertIs(item["running"], False)

    def test_show_names_the_handoff_notes_the_session_saved(self):
        sid = "dddddddd-5555-4555-8555-555555555555"
        note = str(self.work / "noted" / ".handoff" / "2026-11-26-170500_noted.md")
        self.make("noted", sid, lambda cwd: [
            user("write the handoff", ts="2026-11-26T17:02:00.000Z", cwd=cwd),
            assistant([tool_use("Bash", {"command": "python3 -I handoff.py write ."}, "h1")]),
            rec("user", cwd=cwd, message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "h1", "content": "note saved to %s\n0 citations" % note}]}),
        ])
        rc, out, _ = self.run_cli("show", "dddddddd")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"(?m)^%s +%s$" % (re.escape(self.sf.MSG["en"]["f_handoffs"]), re.escape(note)))
        (item,) = self.json_run("show", "dddddddd")[1]["sessions"]
        self.assertEqual(item["handoffs"], [note])

    def test_show_json_caps_strings_and_lists(self):
        sid = "cccccccc-4444-4444-8444-444444444444"
        self.make("big", sid, lambda cwd: [
            user("x" * 5000, ts="2026-11-26T17:02:00.000Z", cwd=cwd),
            *[rec("file-history-delta", trackingPath="/f/%d" % n, cwd=cwd, sessionId=sid) for n in range(120)],
        ])
        (item,) = self.json_run("show", "cccccccc")[1]["sessions"]
        self.assertEqual(len(item["files"]), 50)
        self.assertLessEqual(len(item["first_prompt"]), 300)

        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, list):
                for v in value:
                    yield from strings(v)
            elif isinstance(value, dict):
                for v in value.values():
                    yield from strings(v)
        self.assertTrue(all(len(t) <= 300 for t in strings(item)))


class IndexCommandTest(CommandCase):
    def test_index_reports_counts(self):
        path = self.deploy()
        self.deploy("web", SID_2)
        rc, out, err = self.run_cli("index")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), self.sf.say("index_done", added=2, appended=0, rebuilt=0, removed=0, history=0))
        self.assertEqual(err, "")
        with path.open("a") as handle:
            handle.write(json.dumps(user("more deploy", ts="2026-11-27T10:00:00.000Z", cwd=str(self.work / "app"))) + "\n")
        out = self.run_cli("index")[1]
        self.assertEqual(out.strip(), self.sf.say("index_done", added=0, appended=1, rebuilt=0, removed=0, history=0))
        out = self.run_cli("index", "--rebuild")[1]  # starts from nothing
        self.assertEqual(out.strip(), self.sf.say("index_done", added=2, appended=0, rebuilt=0, removed=0, history=0))
        self.assertEqual(self.json_run("search", "more")[0], 0)

    def test_index_reports_progress_on_stderr(self):
        for n, sid in enumerate((SID_1, SID_2, SID_3)):
            self.deploy("p%d" % n, sid)
        with mock.patch.object(self.sf, "PROGRESS_EVERY", 2):
            rc, out, err = self.run_cli("index")
        self.assertEqual(err.strip(), self.sf.say("index_progress", done=2, total=3))
        self.assertNotIn("index_progress", out)

    def test_an_unknown_argument_is_a_usage_error(self):
        self.assertEqual(self.run_cli("index", "now")[0], 2)
        self.assertEqual(self.run_cli("purge", "now")[0], 2)

    def test_search_says_so_when_another_writer_holds_the_index(self):
        self.deploy()
        self.run_cli("index")
        with mock.patch.object(self.sf.Index, "update", return_value={"busy": True}):
            rc, body, err = self.json_run("search", "deploy")
        self.assertEqual((rc, len(body["sessions"])), (0, 1))  # what the index has, and stdout stays parseable
        self.assertEqual(err.strip(), self.sf.say("index_busy"))

    def test_index_says_so_when_another_writer_holds_it(self):
        with mock.patch.object(self.sf.Index, "update", return_value={"busy": True}):
            rc, out, err = self.run_cli("index")
        self.assertEqual((rc, out), (1, ""))
        self.assertEqual(err.strip(), self.sf.say("index_busy"))


class DamagedIndexTest(CommandCase):
    """An index damaged after its first pages opens fine and fails later, in the update or in the search."""

    def build(self):
        many_sessions(self.cdir, 24)
        self.assertEqual(self.run_cli("index")[0], 0)
        return self.sf.index_path(self.cdir)

    def test_damage_found_after_opening_is_rebuilt_with_the_notice(self):
        damage(self.build())
        rc, body, err = self.json_run("search", "w", "--limit", "50")  # every message: every page is read
        self.assertEqual((rc, len(body["sessions"])), (0, 24))  # stdout stays parseable
        self.assertEqual(err.strip(), self.sf.say("index_rebuilt"))
        rc, out, err = self.run_cli("index")
        self.assertEqual((rc, err), (0, ""))  # the rebuilt index is whole: no second notice

    def test_damage_found_by_the_index_command_is_rebuilt_too(self):
        damage(self.build(), table="files")
        rc, out, err = self.run_cli("index")
        self.assertEqual(rc, 0)
        self.assertEqual(err.strip(), self.sf.say("index_rebuilt"))
        self.assertIn(self.sf.say("index_done", added=24, appended=0, rebuilt=0, removed=0, history=0), out)
        self.assertEqual(self.run_cli("index")[2], "")

    def test_a_text_that_no_longer_decodes_is_damage(self):
        damage(self.build(), fill=bytes(range(256)))
        rc, body, err = self.json_run("search", "w", "--limit", "50")
        self.assertEqual((rc, len(body["sessions"])), (0, 24))
        self.assertEqual(err.strip(), self.sf.say("index_rebuilt"))

    def test_damage_found_by_the_search_is_rebuilt_and_searched_again(self):
        self.build()
        real, calls = self.sf.search, []

        def search(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise self.sf.sqlite3.DatabaseError("database disk image is malformed")
            return real(*args, **kwargs)
        with mock.patch.object(self.sf, "search", search):
            rc, body, err = self.json_run("search", "w3x5")
        self.assertEqual((rc, len(body["sessions"]), len(calls)), (0, 1, 2))
        self.assertEqual(err.strip(), self.sf.say("index_rebuilt"))

    def test_a_second_failure_is_an_error(self):
        self.build()
        broken = mock.Mock(side_effect=self.sf.sqlite3.DatabaseError("database disk image is malformed"))
        with mock.patch.object(self.sf.Index, "update", broken):
            rc, out, err = self.run_cli("search", "w3x5", "--json")
        self.assertEqual((rc, out, broken.call_count), (2, "", 2))
        self.assertEqual(err.splitlines(), [self.sf.say("index_rebuilt"),
                                            self.sf.say("error", e="database disk image is malformed")])

    def test_a_locked_index_is_not_thrown_away(self):
        path = self.build()
        locked = mock.Mock(side_effect=self.sf.sqlite3.OperationalError("database is locked"))
        with mock.patch.object(self.sf.Index, "update", locked):
            rc, out, err = self.run_cli("search", "w3x5")
        self.assertEqual((rc, locked.call_count), (2, 1))
        self.assertNotIn(self.sf.say("index_rebuilt"), err)
        self.assertEqual(self.json_run("search", "w3x5")[2], "")  # the same file, still whole
        self.assertTrue(path.exists())


class MissingClaudeDirTest(CommandCase):
    def test_a_missing_claude_dir_is_a_usage_error_and_nothing_is_made(self):
        missing = self.cdir / "typo" / ".claude"
        for argv in (["search", "x"], ["search", "x", "--json"], ["show", SID_1], ["index"],
                     ["install", "--bin-dir", str(self.cdir / "bin")], ["--query", "x"], []):
            with self.subTest(argv=argv):
                rc, out, err = self.run_cli("--claude-dir", str(missing), *argv)
                self.assertEqual((rc, out), (2, ""))
                self.assertEqual(err.strip(), self.sf.say("error", e=self.sf.say("no_claude_dir", path=str(missing))))
                self.assertFalse((self.cdir / "typo").exists())
                self.assertFalse((self.cdir / "bin").exists())
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(missing)}):
            self.assertEqual(self.run_cli("index")[0], 2)
        for argv in (["status", "--bin-dir", str(self.cdir / "bin")], ["purge"],
                     ["uninstall", "--bin-dir", str(self.cdir / "bin")]):  # they create nothing: they still answer
            with self.subTest(argv=argv):
                self.assertIn(self.run_cli("--claude-dir", str(missing), *argv)[0], (0, 1))
        self.assertFalse((self.cdir / "typo").exists())

    def test_install_makes_the_tool_folder_inside_an_existing_config_dir(self):
        rc, out, err = self.run_cli("install", "--bin-dir", str(self.cdir / "bin"))
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(self.sf.tool_dir(self.cdir).is_dir())


class PurgeCommandTest(CommandCase):
    def test_purge_removes_the_files(self):
        self.deploy()
        self.run_cli("index")
        base = self.sf.index_path(self.cdir)
        for suffix in ("-wal", "-shm"):
            Path(str(base) + suffix).write_bytes(b"")
        keep = base.parent / "launcher.sh"
        keep.write_text("#!/bin/sh\n")
        rc, out, err = self.run_cli("purge")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), self.sf.say("purged", count=3))
        self.assertEqual([p.name for p in base.parent.iterdir()], ["launcher.sh"])
        rc, out, err = self.run_cli("purge")  # nothing left: still fine
        self.assertEqual((rc, out.strip()), (0, self.sf.say("purged", count=0)))
        self.assertEqual(self.json_run("search", "deploy")[0], 0)  # and the next search rebuilds it


class TerminalUITest(SFCase):
    def test_importing_the_script_does_not_import_curses(self):
        code = ("import importlib.util, sys\n"
                "spec = importlib.util.spec_from_file_location('sf', sys.argv[1])\n"
                "mod = importlib.util.module_from_spec(spec)\n"
                "sys.modules['sf'] = mod\n"
                "spec.loader.exec_module(mod)\n"
                "print(sorted(m for m in ('curses', '_curses') if m in sys.modules))\n")
        done = subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPT)], capture_output=True, text=True,
                              timeout=60, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "[]"), done.stderr)

    def test_every_key_label_exists_in_both_languages(self):
        keys = self.sf.KEYS
        self.assertTrue(keys)
        for action, msg_id in keys.items():
            for lang in self.sf.LANGS:
                with self.subTest(action=action, lang=lang):
                    self.assertIn(msg_id, self.sf.MSG[lang])
        for footer in (self.sf.LIST_FOOTER, self.sf.VIEW_FOOTER):
            self.assertLessEqual(set(footer), set(keys))

    def test_without_a_terminal_the_browser_says_so_and_exits_2(self):
        for argv in ([], ["--query", "deploy"], ["--lang", "pt-BR"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_cli(*argv)
                self.assertEqual((rc, out), (2, ""))
                self.assertEqual(err.count("\n"), 1)
        self.assertIn(self.sf.MSG["pt-BR"]["ui_tty"], self.run_cli("--lang", "pt-BR")[2])
        self.assertFalse(self.sf.index_path(self.cdir).exists())  # nothing was opened

    def test_help_still_prints_the_usage_and_query_takes_no_command(self):
        rc, out, _ = self.run_cli("--help")
        self.assertEqual(rc, 0)
        self.assertIn("--query", out)
        self.assertEqual(self.run_cli("--query", "x", "bogus")[0], 2)
