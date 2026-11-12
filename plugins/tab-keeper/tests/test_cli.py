import ast
import json
import os
import re
from unittest import mock

from helpers import PANE_A, SCRIPT, SESSION_1, TabKeeperCase

PRINTING = ("cmd_snapshot", "cmd_list", "run_plan", "cmd_restore", "cmd_recover", "cmd_forget", "collect_status",
            "print_status", "render_plan", "pane_plan", "main", "run_command", "parse_refs", "find_snapshot", "osascript")
PT_WORDS = {"nao", "sessao", "sessoes", "janela", "janelas", "aba", "abas", "painel", "paineis", "registro", "uso",
            "erro", "nenhum", "nenhuma", "plano", "aberto", "fechado", "rodava", "salvo", "titulo", "diretorio", "tudo",
            "certo", "ainda", "esta", "sera", "retomada", "confira", "antes", "restaurar", "rode", "depois", "padrao"}


class LanguageTablesTest(TabKeeperCase):
    def test_the_tables_agree_in_both_languages_and_are_plain_ascii(self):
        en, pt = self.tk.MSG["en"], self.tk.MSG["pt-BR"]
        self.assertEqual(set(en), set(pt))
        for key in en:
            with self.subTest(key=key):
                self.assertEqual(set(re.findall(r"\{(\w+)\}", en[key])), set(re.findall(r"\{(\w+)\}", pt[key])))
                self.assertTrue(en[key].isascii() and pt[key].isascii(), key)

    def test_no_portuguese_literal_is_left_in_the_functions_that_print(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        found = []
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in PRINTING):
            body = fn.body[1:] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body
            for node in (n for stmt in body for n in ast.walk(stmt)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if set(re.split(r"[^a-z]+", node.value.lower())) & PT_WORDS:
                        found.append("%s: %r" % (fn.name, node.value))
        self.assertEqual(found, [], "Portuguese left outside MSG:\n" + "\n".join(found))

    def test_every_message_id_used_exists(self):
        text = SCRIPT.read_text(encoding="utf-8")
        used = set(re.findall(r'say\("(\w+)"', text)) | set(re.findall(r'\("(plan_\w+)", \{', text))
        self.assertEqual(used - set(self.tk.MSG["en"]), set())


class LanguageTest(TabKeeperCase):
    def test_lang_flag_then_capybara_lang_then_english(self):
        self.assertIn("Nothing to open.", self.run_cli("recover")[1])
        self.assertIn("Nada para abrir.", self.run_cli("recover", "--lang", "pt-BR")[1])
        with mock.patch.dict(os.environ, {"CAPYBARA_LANG": "pt-BR"}):
            self.assertIn("Nada para abrir.", self.run_cli("recover")[1])
            self.assertIn("Nothing to open.", self.run_cli("recover", "--lang=en")[1])
        self.assertIn("Nothing to open.", self.run_cli("recover")[1])  # the language does not leak into the next run

    def test_a_bad_lang_is_a_usage_error(self):
        rc, _, err = self.run_cli("list", "--lang", "fr")
        self.assertEqual(rc, 2)
        self.assertIn("--lang takes en or pt-BR", err)


class CommandLineTest(TabKeeperCase):
    def test_help_and_unknown_commands(self):
        rc, out, _ = self.run_cli("--help")
        self.assertEqual(rc, 0)
        self.assertIn("Usage:", out)
        for argv in (["bogus"], ["restore", "a", "b"], ["restore", "--bogus"], ["recover", "x"], ["list", "x"],
                     ["snapshot", "--name"], ["restore", "--only", "x.y"], ["forget"], ["forget", "not-a-session"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*argv)[0], 2)

    def test_list_shows_snapshots_and_sessions_to_recover(self):
        self.hook("start", PANE_A, SESSION_1, cwd="/work/api")
        self.osa.running = False
        self.osa.windows = []
        folder = self.home / "tab-keeper" / "snapshots"
        folder.mkdir(parents=True)
        (folder / "2026-11-12_100000_friday.json").write_text(json.dumps(
            {"tool": "tab-keeper", "created": "x", "windows": [{"tabs": [{"panes": [{"cwd": "/w", "claude": None}]}]}]}), encoding="utf-8")
        rc, out, _ = self.run_cli("list")
        self.assertEqual(rc, 0)
        self.assertIn("2026-11-12_100000_friday  1 window(s), 1 tab(s), 1 pane(s), 0 with a Claude session", out)
        self.assertIn(SESSION_1 + "  /work/api", out)
        data = json.loads(self.run_cli("list", "--json")[1])
        self.assertEqual([r["session"] for r in data["recover"]], [SESSION_1])
        self.assertEqual(data["snapshots"][0]["panes"], 1)


class StatusTest(TabKeeperCase):
    def test_a_healthy_setup_reports_all_good(self):
        self.osa.windows = [(1, [0, 0, 1, 1], [[{"id": PANE_A, "job": "zsh"}]])]
        rc, out, _ = self.run_cli("status")
        self.assertEqual(rc, 0, out)
        self.assertIn("ITERM2: running, version 3.7.7", out)
        self.assertIn("all good", out)

    def test_a_claude_session_in_iterm_without_an_entry_means_the_hook_is_off(self):
        with mock.patch.dict(os.environ, {"ITERM_SESSION_ID": "w0t1p0:" + PANE_A, "CLAUDE_CODE_SESSION_ID": SESSION_1}):
            rc, out, _ = self.run_cli("status")
            self.assertEqual(rc, 1)
            self.assertIn("SessionStart hook is not active", out)
            self.hook("start", PANE_A, SESSION_1)
            self.osa.windows = [(1, [0, 0, 1, 1], [[{"id": PANE_A, "job": "claude", "command": "claude"}]])]
            rc, out, _ = self.run_cli("status")
            self.assertEqual(rc, 0, out)
            self.assertIn("THIS PANE: Claude session " + SESSION_1, out)

    def test_claude_panes_started_before_the_hook_are_reported(self):
        self.osa.windows = [(1, [0, 0, 1, 1], [[{"id": PANE_A, "job": "2.1.322", "command": "claude"}]])]
        rc, out, _ = self.run_cli("status")
        self.assertEqual(rc, 1)
        self.assertIn("1 pane(s) run Claude without a registry entry", out)

    def test_off_mac_only_the_hooks_run(self):
        self.tk.can_osascript = lambda: False
        with mock.patch.object(self.tk.sys, "platform", "linux"):
            rc, out, _ = self.run_cli("status", "--json")
        data = json.loads(out)
        self.assertEqual(rc, 1)
        self.assertFalse(data["osascript"])
        self.assertIn("this is not macOS", data["problems"][0])
