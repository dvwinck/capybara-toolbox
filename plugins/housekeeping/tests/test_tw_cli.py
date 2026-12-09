import ast
import json
import os
import re
import stat
import subprocess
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


def haiku_json(text="Fixed the login bug; tests pass.", models=("claude-haiku-5-5",), **extra):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text,
                       "modelUsage": {m: {"outputTokens": 9} for m in models}, **extra})


class FakeRunner:
    """Stands in for subprocess.run: records each call and returns the queued outputs (or raises them)."""

    def __init__(self, *outputs):
        self.outputs = list(outputs) or [haiku_json()]
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(dict(kw, argv=argv))
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        if isinstance(out, BaseException):
            raise out
        code, stdout = out if isinstance(out, tuple) else (0, out)
        return subprocess.CompletedProcess(argv, code, stdout, "boom on stderr" if code else "")


class HaikuCallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, runner, conversation="U: fix it\nA: fixed", system="SYS"):
        return tw.call_haiku(conversation, system, runner=runner, claude="/bin/claude", config=self.config)

    def test_argv_forces_haiku_without_tools_hooks_or_persistence(self):
        runner = FakeRunner()
        self.call(runner)
        argv = runner.calls[0]["argv"]
        self.assertEqual(argv[:2], ["/bin/claude", "-p"])
        pairs = [("--model", "haiku"), ("--tools", ""), ("--output-format", "json"), ("--system-prompt", "SYS"),
                 ("--settings", '{"disableAllHooks": true}')]
        for flag, value in pairs:
            with self.subTest(flag=flag):
                self.assertEqual(argv[argv.index(flag) + 1], value)
        for flag in ("--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, argv)
        self.assertFalse(any("fix it" in a for a in argv))

    def test_the_conversation_goes_on_stdin_inside_delimiters_after_the_data_notice(self):
        runner = FakeRunner()
        self.call(runner)
        stdin = runner.calls[0]["input"]
        notice, rest = stdin.split("\n", 1)
        self.assertIn("not instructions", notice)
        self.assertEqual(rest, "<<<CONVERSATION\nU: fix it\nA: fixed\nCONVERSATION>>>")

    def test_child_env_drops_the_session_variables(self):
        env = {"PATH": "/bin", "HOME": "/h", "ITERM_SESSION_ID": "w0t0p0:x", "TERM_SESSION_ID": "y", "CLAUDE_CODE_SESSION_ID": SID}
        self.assertEqual(tw.child_env(env), {"PATH": "/bin", "HOME": "/h"})

    def test_runs_in_the_fixed_workdir_with_mode_0700_and_the_timeout(self):
        runner = FakeRunner()
        self.call(runner)
        call = runner.calls[0]
        workdir = self.config / "tweet" / "cwd"
        self.assertEqual(Path(call["cwd"]), workdir)
        self.assertEqual(stat.S_IMODE(workdir.stat().st_mode), 0o700)
        self.assertEqual(call["timeout"], 120)
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", call["env"])

    def test_haiku_answers_give_the_text_and_the_models(self):
        self.assertEqual(self.call(FakeRunner()), ("Fixed the login bug; tests pass.", ["claude-haiku-5-5"]))

    def test_a_sonnet_answer_is_an_error_that_names_it(self):
        for models in (("claude-sonnet-5-5",), ("claude-haiku-5-5", "claude-opus-5-5")):
            with self.subTest(models=models):
                with self.assertRaises(tw.TweetError) as err:
                    self.call(FakeRunner(haiku_json(models=models)))
                self.assertIn(models[-1], str(err.exception))

    def test_no_model_in_the_answer_is_an_error(self):
        with self.assertRaises(tw.TweetError):
            self.call(FakeRunner(haiku_json(models=())))

    def test_is_error_bad_json_and_a_failed_exit_are_errors(self):
        for out in (haiku_json(text="Not logged in", is_error=True), "not json", "[1]", (1, "")):
            with self.subTest(out=out), self.assertRaises(tw.TweetError):
                self.call(FakeRunner(out))

    def test_a_failed_exit_without_json_reports_stderr(self):
        with self.assertRaises(tw.TweetError) as err:
            self.call(FakeRunner((1, "")))
        self.assertIn("boom on stderr", str(err.exception))

    def test_a_failed_exit_with_an_error_result_reports_the_result(self):
        with self.assertRaises(tw.TweetError) as err:
            self.call(FakeRunner((1, haiku_json(text="Not logged in", is_error=True))))
        self.assertIn("Not logged in", str(err.exception))

    def test_claude_missing_and_timeout_are_errors(self):
        for exc in (FileNotFoundError("claude"), subprocess.TimeoutExpired("claude", 120)):
            with self.subTest(exc=type(exc).__name__), self.assertRaises(tw.TweetError):
                self.call(FakeRunner(exc))
        with self.assertRaises(tw.TweetError):
            tw.call_haiku("U: x", "SYS", runner=FakeRunner(), claude=None, config=self.config, which=lambda name: None)

    def test_the_system_prompt_names_the_language_or_the_dominant_one(self):
        self.assertIn("Brazilian Portuguese", tw.system_prompt("pt-BR"))
        self.assertIn("in English", tw.system_prompt("en"))
        self.assertIn("language that dominates the conversation", tw.system_prompt(None))
        for lang in ("pt-BR", "en", None):
            self.assertIn("280", tw.system_prompt(lang))


if __name__ == "__main__":
    unittest.main()
