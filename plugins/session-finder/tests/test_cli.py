import ast
import os
import re
from pathlib import Path
from unittest import mock

from helpers import SCRIPT, SFCase

# Every function that prints; later tasks add their cmd_* functions here.
PRINTING = ("main",)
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
        used = set(re.findall(r'say\("(\w+)"', text))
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
