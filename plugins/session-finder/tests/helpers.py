import sys

sys.dont_write_bytecode = True  # never leave __pycache__ inside the plugin (it would ship with it)

import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.pop("CAPYBARA_LANG", None)  # the defaults the suite pins must not depend on the shell that runs it

ROOT = Path(__file__).resolve().parent.parent  # the plugin directory (plugins/session-finder)
SKILL = ROOT / "skills" / "session-finder"
SCRIPT = SKILL / "scripts" / "session_finder.py"


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_sf():
    return load_module(SCRIPT, "session_finder")


def load_sync():
    return load_module(ROOT / "tools" / "sync.py", "session_finder_sync")


class SFCase(unittest.TestCase):
    """Every test gets a fresh copy of the script and its own Claude config directory (CLAUDE_CONFIG_DIR)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cdir = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.cdir)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CAPYBARA_LANG", None)
        self.sf = load_sf()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.sf.main(list(argv))
        return rc, out.getvalue(), err.getvalue()
