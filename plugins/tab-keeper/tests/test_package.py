import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SCRIPT, SKILL, load_sync, load_tk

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
        self.assertTrue(head[1].startswith("# tab-keeper "), head[1])
        self.assertIn("# SPDX-License-Identifier: MIT", head)
        self.assertIn("# Copyright (c) 2026 Diogo Winck", head)

    def test_manifest_points_to_the_repository(self):
        manifest = json.loads((ROOT / sync.PLUGIN).read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "tab-keeper")
        self.assertEqual(manifest["homepage"], "https://github.com/dvwinck/capybara-toolbox")

    def test_the_plugin_hooks_are_the_script_table_and_run_the_shipped_script_in_isolated_mode(self):
        tk = load_tk()
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        prefix = 'python3 -I "${CLAUDE_PLUGIN_ROOT}/' + SCRIPT.relative_to(ROOT).as_posix() + '" '
        found = {}
        for event, groups in hooks.items():
            for group in groups:
                self.assertNotIn("matcher", group)
                for hook in group["hooks"]:
                    self.assertTrue(hook["command"].startswith(prefix), hook["command"])
                    found.setdefault(event, []).append(hook["command"][len(prefix):])
        self.assertEqual(found, tk.PLUGIN_HOOKS)

    def test_the_readmes_show_the_same_hook_commands_as_the_table(self):
        tk = load_tk()
        for readme in ("README.md", "README.pt-BR.md"):
            text = (ROOT / readme).read_text(encoding="utf-8")
            for event, commands in tk.PLUGIN_HOOKS.items():
                for command in commands:
                    self.assertIn('"%s": [{ "hooks": [{ "type": "command", "command": "python3 -I ~/.claude/skills/tab-keeper/scripts/tab_keeper.py %s"' % (event, command), text)

    def test_the_skill_names_itself_and_runs_its_script(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        fm = re.match(r"---\nname: (.*)\ndescription: (.*)\n---\n", text)
        self.assertEqual(fm.group(1), "tab-keeper")
        self.assertIn("/tab-keeper:tab-keeper", fm.group(2))
        self.assertIn('python3 -I "${CLAUDE_SKILL_DIR}/scripts/tab_keeper.py"', text)
        self.assertIn("Base directory for this skill", text)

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
        script.write_text('#!/usr/bin/env python3\n# tab-keeper 0.1.0 - x\nVERSION = "0.1.0"\n', encoding="utf-8")
        (self.root / ".claude-plugin").mkdir()
        (self.root / sync.PLUGIN).write_text(json.dumps({"name": "tab-keeper", "version": "0.1.0"}, indent=2) + "\n", encoding="utf-8")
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
        self.script.write_text(self.script.read_text(encoding="utf-8").replace("# tab-keeper 0.1.0", "# tab-keeper 0.0.9"), encoding="utf-8")
        rc, out = run_sync(["--check"], self.root)
        self.assertEqual(rc, 1)
        self.assertIn("header comment must say 'tab-keeper 0.1.0'", out)


if __name__ == "__main__":
    unittest.main()
