import ast
import os
import re
import tempfile
import unittest
from pathlib import Path

from helpers import load_tweet

tw = load_tweet()

PLACEHOLDER = re.compile(r"\{(\w+)\}")
TW_PRINTING = ("main", "run")
TW_PT_WORDS = {"nao", "encontrado", "encontrada", "sessao", "transcricao", "invalido", "erro", "resposta", "vazia",
               "modelo", "caracteres", "tempo", "esgotado", "conversa", "nada", "resumir", "arquivo", "pasta", "limite",
               "acima", "respondeu", "esperado", "instalado"}
SID = "0f9e8d7c-6b5a-4321-8765-1234567890ab"


class LanguageTablesTest(unittest.TestCase):
    def test_both_tables_have_the_same_keys_and_placeholders_and_are_plain_ascii(self):
        en, pt = tw.MSG["en"], tw.MSG["pt-BR"]
        self.assertEqual(set(en), set(pt))
        for key in en:
            with self.subTest(key=key):
                self.assertEqual(set(PLACEHOLDER.findall(en[key])), set(PLACEHOLDER.findall(pt[key])))
                self.assertTrue(en[key].isascii() and pt[key].isascii(), key)

    def test_no_portuguese_literal_is_left_in_the_functions_that_print(self):
        tree = ast.parse(Path(tw.__file__).read_text(encoding="utf-8"))
        found = []
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in TW_PRINTING):
            body = fn.body[1:] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body
            for node in (n for stmt in body for n in ast.walk(stmt)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if set(re.split(r"[^a-z]+", node.value.lower())) & TW_PT_WORDS:
                        found.append(f"{fn.name}: {node.value!r}")
        self.assertEqual(found, [], "Portuguese left outside MSG:\n" + "\n".join(found))


class TranscriptLookupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, project, mtime):
        path = self.config / "projects" / project / f"{SID}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8")
        os.utime(path, (mtime, mtime))
        return path

    def test_find_transcript_takes_the_newest_of_two_copies(self):
        self.put("a", 100)
        newest = self.put("b", 200)
        self.assertEqual(tw.find_transcript(SID, self.config), newest)

    def test_find_transcript_rejects_a_bad_id_and_a_missing_file(self):
        self.put("a", 100)
        for bad in ("../x", "*", "", "0f9e8d7c-0000-0000-0000-000000000000"):
            with self.subTest(bad=bad), self.assertRaises(tw.TweetError):
                tw.find_transcript(bad, self.config)

    def test_a_directory_with_the_transcript_name_is_not_a_transcript(self):
        (self.config / "projects" / "a" / f"{SID}.jsonl").mkdir(parents=True)
        with self.assertRaises(tw.TweetError):
            tw.find_transcript(SID, self.config)

    def test_config_dir_honours_CLAUDE_CONFIG_DIR(self):
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.config)
        try:
            self.assertEqual(tw.config_dir(), self.config)
        finally:
            del os.environ["CLAUDE_CONFIG_DIR"]
        self.assertEqual(tw.config_dir(), Path.home() / ".claude")


if __name__ == "__main__":
    unittest.main()
