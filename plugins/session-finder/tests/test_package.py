import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SCRIPT, SKILL, load_sync

sync = load_sync()


def run_sync(argv, root):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = sync.main(argv, root=Path(root))
    return rc, out.getvalue()


class RepositoryStateTest(unittest.TestCase):
    def test_plugin_is_in_sync(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "sync.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_script_carries_its_license_and_version(self):
        head = SCRIPT.read_text(encoding="utf-8").splitlines()[:6]
        self.assertTrue(head[1].startswith("# session-finder "), head[1])
        self.assertIn("# SPDX-License-Identifier: MIT", head)
        self.assertIn("# Copyright (c) 2026 Diogo Winck", head)

    def test_manifest_points_to_the_repository(self):
        manifest = json.loads((ROOT / sync.PLUGIN).read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "session-finder")
        self.assertEqual(manifest["homepage"], "https://github.com/dvwinck/capybara-toolbox")

    def test_the_skill_names_itself_and_runs_its_script(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        fm = re.match(r"---\nname: (.*)\ndescription: (.*)\n---\n", text)
        self.assertEqual(fm.group(1), "session-finder")
        self.assertIn("/session-finder:session-finder", fm.group(2))
        self.assertIn('python3 -I "${CLAUDE_SKILL_DIR}/scripts/session_finder.py"', text)
        self.assertIn("Base directory for this skill", text)

    def test_the_skill_searches_only_with_json_and_quotes_every_word(self):
        # owner decision 2026-12-03: only `search --json` (its 200-character snippet) may bring transcript text here
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("- Run only `search --json`", text)
        self.assertIn("Never run `show`, `search` without `--json`, or the browser", text)
        self.assertNotRegex(text, r"session_finder\.py\" show\b")
        # the shell must hand each word to the script unchanged: single quotes, a phrase as '"..."', dashes after --
        self.assertIn("""'"a phrase"'""", text)
        self.assertIn("after `--`", text)

    def test_the_script_has_no_machine_specific_path(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"/Users/[a-z]|/home/[a-z]|/opt/homebrew")


class SyncToolTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        script = self.root / sync.SCRIPT
        script.parent.mkdir(parents=True)
        script.write_text('#!/usr/bin/env python3\n# session-finder 0.1.0 - x\nVERSION = "0.1.0"\n', encoding="utf-8")
        (self.root / ".claude-plugin").mkdir()
        (self.root / sync.PLUGIN).write_text(json.dumps({"name": "session-finder", "version": "0.1.0"}, indent=2) + "\n", encoding="utf-8")
        (self.root / sync.CHANGELOG).write_text("# Changelog\n\n## [0.1.0] - 2026-11-12\n", encoding="utf-8")
        self.script = script

    def test_a_clean_copy_passes_the_check(self):
        self.assertEqual(run_sync(["--check"], self.root), (0, ""))

    def test_version_bump_propagates_and_requires_the_changelog(self):
        self.script.write_text(self.script.read_text(encoding="utf-8").replace('"0.1.0"', '"0.2.0"').replace(" 0.1.0 ", " 0.2.0 "), encoding="utf-8")
        rc, out = run_sync([], self.root)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads((self.root / sync.PLUGIN).read_text(encoding="utf-8"))["version"], "0.2.0")
        self.assertIn("no '## [0.2.0]' entry", out)

    def test_stale_header_comment_is_reported(self):
        self.script.write_text(self.script.read_text(encoding="utf-8").replace("# session-finder 0.1.0", "# session-finder 0.0.9"), encoding="utf-8")
        rc, out = run_sync(["--check"], self.root)
        self.assertEqual(rc, 1)
        self.assertIn("header comment must say 'session-finder 0.1.0'", out)


if __name__ == "__main__":
    unittest.main()
