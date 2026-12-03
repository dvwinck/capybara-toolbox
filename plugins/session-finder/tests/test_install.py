import os
import shlex
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from helpers import HAS_FTS5, SCRIPT, SFCase, SID_1, assistant, folder_for, user, write_session

APP = folder_for("/w/app")


class InstallCase(SFCase):
    def setUp(self):
        super().setUp()
        self.bin = self.cdir / "bin"  # never the real ~/.local/bin
        self.launcher = self.bin / "session-finder"
        self.copy = self.cdir / "session-finder" / "session_finder.py"
        self.on_path = mock.patch.dict(os.environ, {"PATH": str(self.bin) + os.pathsep + "/usr/bin"})
        self.on_path.start()
        self.addCleanup(self.on_path.stop)

    def install(self, *more):
        return self.run_cli("install", "--bin-dir", str(self.bin), *more)

    def status(self, *more):
        return self.run_cli("status", "--bin-dir", str(self.bin), *more)

    def uninstall(self, *more):
        return self.run_cli("uninstall", "--bin-dir", str(self.bin), *more)

    def make_index(self):
        write_session(self.cdir, APP, SID_1, [user("alpha beta"), assistant("gamma")])
        self.assertEqual(self.run_cli("index")[0], 0)
        return self.cdir / "session-finder" / "index.sqlite"


class InstallTest(InstallCase):
    def test_install_writes_copy_and_launcher(self):
        rc, out, err = self.install()
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.copy.read_bytes(), SCRIPT.read_bytes())
        text = self.launcher.read_text(encoding="utf-8")
        self.assertEqual(text, self.sf.launcher_text(self.copy))
        self.assertEqual(text, "#!/bin/sh\n# session-finder launcher (written by `session_finder.py install`)\n"
                               "exec python3 -I %s \"$@\"\n" % shlex.quote(str(self.copy)))
        self.assertEqual(stat.S_IMODE(self.launcher.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(self.copy.parent.stat().st_mode), 0o700)
        self.assertIn(str(self.launcher), out)
        self.assertNotIn("PATH", out)  # the bin dir is on PATH: no advice

    def test_launcher_text_quotes_a_path_with_spaces_and_quotes(self):
        text = self.sf.launcher_text(Path("/a b/it's/session_finder.py"))
        self.assertTrue(text.startswith("#!/bin/sh\n" + self.sf.LAUNCHER_MARK))
        self.assertIn("exec python3 -I '/a b/it'\"'\"'s/session_finder.py' \"$@\"\n", text)

    def test_install_is_repeatable_and_replaces_an_older_copy(self):
        self.install()
        self.copy.write_text("# old\n", encoding="utf-8")
        rc, _, _ = self.install()
        self.assertEqual(rc, 0)
        self.assertEqual(self.copy.read_bytes(), SCRIPT.read_bytes())
        self.assertEqual([p.name for p in self.copy.parent.iterdir()], ["session_finder.py"])  # no temp file left

    def test_install_creates_the_bin_dir(self):
        deep = self.cdir / "a" / "b"
        rc, _, _ = self.run_cli("install", "--bin-dir", str(deep))
        self.assertEqual(rc, 0)
        self.assertTrue((deep / "session-finder").is_file())

    def test_install_refuses_a_foreign_file(self):
        self.bin.mkdir()
        self.launcher.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
        rc, out, err = self.install()
        self.assertEqual((rc, out), (2, ""))
        self.assertIn(str(self.launcher), err)
        self.assertEqual(self.launcher.read_text(encoding="utf-8"), "#!/bin/sh\necho mine\n")
        self.assertFalse(self.copy.exists())  # nothing was written

    def test_install_refuses_a_symlink_and_a_directory_without_following_them(self):
        self.bin.mkdir()
        target = self.cdir / "elsewhere"
        target.write_text("keep\n", encoding="utf-8")
        self.launcher.symlink_to(target)
        self.assertEqual(self.install()[0], 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")
        self.launcher.unlink()
        self.launcher.mkdir()
        self.assertEqual(self.install()[0], 2)
        self.assertTrue(self.launcher.is_dir())

    def test_install_reports_path(self):
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin" + os.pathsep + "/bin"}):
            rc, out, _ = self.install()
        self.assertEqual(rc, 0)
        self.assertIn("PATH", out)
        self.assertIn('export PATH=%s:"$PATH"' % self.bin, out)
        with mock.patch.dict(os.environ, {"PATH": ""}):  # an empty PATH is not the current directory
            self.assertIn("export PATH=", self.install()[1])

    def test_install_in_portuguese(self):
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin"}):
            rc, out, _ = self.install("--lang", "pt-BR")
        self.assertEqual(rc, 0)
        self.assertIn("instalado", out)
        self.assertIn("PATH", out)

    def test_install_takes_no_other_arguments(self):
        self.assertEqual(self.install("extra")[0], 2)
        self.assertEqual(self.run_cli("install", "--bin-dir")[0], 2)
        self.assertEqual(self.run_cli("install", "--bin-dir", "")[0], 2)
        self.assertEqual(self.install("--purge")[0], 2)


class UninstallTest(InstallCase):
    def test_uninstall_removes_the_launcher_and_the_copy_but_not_the_index(self):
        index = self.make_index()
        self.install()
        rc, out, _ = self.uninstall()
        self.assertEqual(rc, 0)
        self.assertFalse(self.launcher.exists())
        self.assertFalse(self.copy.exists())
        self.assertTrue(index.exists())  # the index stays unless --purge

    def test_uninstall_keeps_foreign_files_and_the_index_unless_purge(self):
        index = self.make_index()
        self.bin.mkdir()
        self.launcher.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
        stranger = index.parent / "notes.txt"
        stranger.write_text("not ours\n", encoding="utf-8")
        self.copy.write_bytes(b"# copy\n")
        rc, out, _ = self.uninstall()
        self.assertEqual(rc, 0)
        self.assertEqual(self.launcher.read_text(encoding="utf-8"), "#!/bin/sh\necho mine\n")
        self.assertIn(str(self.launcher), out)  # it says it kept it
        self.assertFalse(self.copy.exists())
        self.assertTrue(index.exists())
        rc, out, _ = self.uninstall("--purge")
        self.assertEqual(rc, 0)
        self.assertFalse(index.exists())
        self.assertEqual(self.launcher.read_text(encoding="utf-8"), "#!/bin/sh\necho mine\n")  # still not ours
        self.assertEqual(stranger.read_text(encoding="utf-8"), "not ours\n")  # purge removes the index files only
        self.assertEqual(sorted(p.name for p in index.parent.iterdir()), ["notes.txt"])

    def test_purge_touches_nothing_outside_the_index_files(self):
        index = self.make_index()
        projects = self.cdir / "projects"
        before = sorted(str(p) for p in projects.rglob("*"))
        self.install()
        self.assertEqual(self.uninstall("--purge")[0], 0)
        self.assertFalse(index.exists())
        self.assertFalse(self.copy.exists())
        self.assertEqual(sorted(str(p) for p in projects.rglob("*")), before)  # Claude Code's data is untouched
        self.assertFalse((self.cdir / "session-finder").exists())  # the emptied folder goes too

    def test_uninstall_with_nothing_installed_is_a_quiet_success(self):
        rc, out, err = self.uninstall()
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("nothing", out)

    def test_uninstall_leaves_a_symlink_alone(self):
        self.bin.mkdir()
        target = self.cdir / "elsewhere"
        target.write_text("keep\n", encoding="utf-8")
        self.launcher.symlink_to(target)
        self.assertEqual(self.uninstall()[0], 0)
        self.assertTrue(self.launcher.is_symlink())
        self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")

    def test_uninstall_takes_only_its_options(self):
        self.assertEqual(self.uninstall("extra")[0], 2)
        self.assertEqual(self.uninstall("--bogus")[0], 2)


class StatusTest(InstallCase):
    def test_status_of_a_fresh_install_is_clean(self):
        self.install()
        rc, out, err = self.status()
        self.assertEqual((rc, err), (0, ""))
        self.assertIn(str(self.launcher), out)
        self.assertIn("on PATH", out)
        self.assertIn(self.sf.VERSION, out)
        self.assertIn("index: none", out)

    def test_status_flags_a_stale_copy(self):
        self.install()
        text = self.copy.read_text(encoding="utf-8").replace('VERSION = "%s"' % self.sf.VERSION, 'VERSION = "0.0.1"', 1)
        self.copy.write_text(text, encoding="utf-8")
        rc, out, _ = self.status()
        self.assertEqual(rc, 1)
        self.assertIn("0.0.1", out)
        self.assertIn(self.sf.VERSION, out)
        self.assertIn("install", out)

    def test_status_flags_a_copy_without_a_version(self):
        self.install()
        self.copy.write_text("print('hi')\n", encoding="utf-8")
        rc, out, _ = self.status()
        self.assertEqual(rc, 1)
        self.assertIn("no readable version", out)

    def test_status_when_nothing_is_installed(self):
        rc, out, _ = self.status()
        self.assertEqual(rc, 1)
        self.assertIn("launcher: not installed", out)
        self.assertIn("copy: not installed", out)

    def test_status_says_when_the_launcher_is_not_on_path(self):
        self.install()
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin"}):
            rc, out, _ = self.status()
        self.assertEqual(rc, 0)  # installed and current; PATH is advice
        self.assertIn("not on PATH", out)

    def test_status_says_when_the_launcher_is_not_ours(self):
        self.bin.mkdir()
        self.launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        rc, out, _ = self.status()
        self.assertEqual(rc, 1)
        self.assertIn("not a session-finder launcher", out)

    def test_status_reports_the_index_without_changing_it(self):
        index = self.make_index()
        before = index.stat().st_mtime_ns
        self.install()
        rc, out, _ = self.status()
        self.assertEqual(rc, 0)
        self.assertIn("index: 1 sessions, ", out)
        self.assertIn("FTS5 " + ("yes" if HAS_FTS5 else "no"), out)
        self.assertEqual(index.stat().st_mtime_ns, before)

    def test_status_does_not_create_the_index_or_its_folder(self):
        self.status()
        self.assertFalse((self.cdir / "session-finder").exists())

    def test_status_of_a_damaged_index_does_not_rebuild_it(self):
        folder = self.cdir / "session-finder"
        folder.mkdir()
        (folder / "index.sqlite").write_bytes(b"this is not a database" * 50)
        rc, out, _ = self.status()
        self.assertIn("unreadable", out)
        self.assertEqual((folder / "index.sqlite").read_bytes(), b"this is not a database" * 50)

    def test_status_in_portuguese(self):
        rc, out, _ = self.status("--lang", "pt-BR")
        self.assertEqual(rc, 1)
        self.assertIn("nao instalado", out)


PYTHON3 = shutil.which("python3")  # looked up with the real PATH, before any test changes it


@unittest.skipIf(os.name != "posix" or not os.path.exists("/bin/sh") or PYTHON3 is None, "POSIX only")
class LauncherTest(InstallCase):
    def run_launcher(self, *argv, cwd=None):
        env = dict(os.environ, PATH=os.pathsep.join([os.path.dirname(PYTHON3), "/usr/bin", "/bin"]))
        return subprocess.run(["/bin/sh", str(self.launcher), *argv], capture_output=True, text=True, cwd=cwd,
                              timeout=60, env=env)

    def test_the_launcher_runs_the_copy(self):
        # A child process, not an exec in this one: the exec guard of SFCase does not apply to it.
        self.install()
        done = self.run_launcher("--help")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("usage: session-finder", done.stdout)
        self.copy.write_text("import os, sys\nprint('COPY', sys.argv[1:], os.getcwd())\n", encoding="utf-8")
        where = self.cdir / "elsewhere"
        where.mkdir()
        done = self.run_launcher("--help", "a b", cwd=where)
        self.assertEqual(done.returncode, 0)
        self.assertIn("COPY ['--help', 'a b']", done.stdout)  # the copy ran, with its arguments intact
        self.assertIn(os.path.realpath(where), os.path.realpath(done.stdout.split("]", 1)[1].strip()))  # no cd

    def test_the_launcher_does_not_need_the_source_file(self):
        self.install()
        done = self.run_launcher("search", "zzzqqq")  # an empty index is built under the temporary config dir
        self.assertEqual(done.returncode, 1)
        self.assertIn("no sessions found", done.stderr)
