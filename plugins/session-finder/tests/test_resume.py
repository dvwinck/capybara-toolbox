import os
import shlex
from unittest import mock

from helpers import SFCase, SID_1, SID_2


class ResumeCase(SFCase):
    def setUp(self):
        super().setUp()
        self.home = self.cdir / "app"
        self.home.mkdir()
        self.meta = {"id": SID_1, "home": str(self.home), "history_only": False}
        self.found = lambda name: "/usr/bin/" + name

    def plan(self, running=None, **kwargs):
        kwargs.setdefault("which", self.found)
        return self.sf.plan_resume(kwargs.pop("meta", self.meta), running or {}, **kwargs)

    def command(self, cwd, *argv):
        return "cd -- %s && %s" % (shlex.quote(cwd), " ".join(shlex.quote(a) for a in argv))


class PlanTest(ResumeCase):
    def test_ok(self):
        plan = self.plan()
        self.assertEqual((plan.status, plan.argv, plan.cwd, plan.run), ("ok", ["claude", "--resume", SID_1],
                                                                       str(self.home), None))
        self.assertEqual(plan.command, self.command(str(self.home), "claude", "--resume", SID_1))

    def test_running(self):
        info = self.sf.RunInfo(7, str(self.home), None, "interactive")
        plan = self.plan({SID_1: info})
        self.assertEqual((plan.status, plan.argv, plan.cwd, plan.run), ("running", ["claude", "--resume", SID_1],
                                                                       str(self.home), info))
        self.assertEqual(plan.command, self.command(str(self.home), "claude", "--resume", SID_1))

    def test_running_keys_are_lower_case_and_an_unknown_state_is_not_running(self):
        upper = dict(self.meta, id=SID_1.upper())
        info = self.sf.RunInfo(7, "/x", None, "interactive")
        self.assertEqual(self.plan({SID_1: info}, meta=upper).status, "running")
        self.assertEqual(self.plan({SID_1: None}).status, "ok")  # `ps` could not tell: nothing to warn about

    def test_home_gone(self):
        gone = dict(self.meta, home=str(self.cdir / "nowhere"))
        plan = self.plan(meta=gone)
        self.assertEqual((plan.status, plan.argv, plan.cwd, plan.command, plan.run),
                         ("home_gone", ["claude", "--resume", SID_1], None, "", None))
        for home in (None, "relative/dir", str(self.home) + "\x1b", str(self.home) + "‮", str(self.home) + "\n",
                     str(self.home) + "\t", ""):
            with self.subTest(home=home):
                self.assertEqual(self.plan(meta=dict(self.meta, home=home)).status, "home_gone")

    def test_history_only_is_decided_before_anything_else(self):
        for meta in (dict(self.meta, history_only=True),
                     {"id": "history:%s" % SID_1, "home": None, "history_only": True}):
            plan = self.plan(meta=meta, which=lambda name: None)
            self.assertEqual((plan.status, plan.argv, plan.cwd, plan.command, plan.run),
                             ("history_only", [], None, "", None))

    def test_no_claude(self):
        plan = self.plan(which=lambda name: None)
        self.assertEqual((plan.status, plan.argv, plan.cwd, plan.command),
                         ("no_claude", ["claude", "--resume", SID_1], None, ""))

    def test_a_relative_claude_is_refused(self):
        for found in ("claude", "./claude", "bin/claude", ""):
            with self.subTest(found=found):
                plan = self.plan(which=lambda name: found)
                self.assertEqual((plan.status, plan.exe, plan.cwd, plan.command), ("no_claude", None, None, ""))
                with self.assertRaises(ValueError):
                    self.sf.exec_resume(plan, chdir=lambda p: self.fail("moved"), execv=lambda f, a: self.fail("ran"))

    def test_which_is_asked_for_claude(self):
        asked = []
        self.plan(which=lambda name: asked.append(name) or "/bin/claude")
        self.assertEqual(asked, ["claude"])

    def test_the_directory_is_checked_through_isdir_on_the_real_path(self):
        seen = []
        self.plan(isdir=lambda p: seen.append(p) or True)
        self.assertEqual(seen, [os.path.realpath(str(self.home))])
        self.assertEqual(self.plan(isdir=lambda p: False).status, "home_gone")

    def test_fork_adds_the_flag(self):
        plan = self.plan(fork=True)
        self.assertEqual((plan.status, plan.argv), ("ok", ["claude", "--resume", SID_1, "--fork-session"]))
        self.assertEqual(plan.command, self.command(str(self.home), "claude", "--resume", SID_1, "--fork-session"))
        info = self.sf.RunInfo(7, str(self.home), None, "interactive")
        forked = self.plan({SID_1: info}, fork=True)  # a fork of a running session is a new session: no warning
        self.assertEqual((forked.status, forked.run), ("ok", info))
        self.assertEqual(forked.argv[-1], "--fork-session")

    def test_here_replaces_a_gone_home(self):
        elsewhere = self.cdir / "elsewhere"
        elsewhere.mkdir()
        gone = dict(self.meta, home=str(self.cdir / "nowhere"))
        plan = self.plan(meta=gone, here=str(elsewhere))
        self.assertEqual((plan.status, plan.cwd), ("ok", str(elsewhere)))
        self.assertEqual(plan.command, self.command(str(elsewhere), "claude", "--resume", SID_1))
        self.assertEqual(self.plan(meta=dict(gone, home=None), here=str(elsewhere)).cwd, str(elsewhere))
        self.assertEqual(self.plan(here=str(elsewhere)).cwd, str(self.home))  # a good home wins
        for bad in (str(self.cdir / "missing"), "relative", str(elsewhere) + "\x1b"):
            with self.subTest(here=bad):
                self.assertEqual(self.plan(meta=gone, here=bad).status, "home_gone")

    def test_a_bad_id_is_refused(self):
        for sid in ("not-a-uuid", SID_1 + "; rm -rf ~", "", None, 7, SID_1[:-1], "--fork-session"):
            with self.subTest(id=sid):
                with self.assertRaises(ValueError):
                    self.plan(meta=dict(self.meta, id=sid))

    def test_command_quotes_hostile_directories(self):
        hostile = str(self.cdir / ("my dir $" + "(touch pwned) it's `x`;"))
        os.mkdir(hostile)
        plan = self.plan(meta=dict(self.meta, home=hostile))
        self.assertEqual(plan.status, "ok")
        parts = shlex.split(plan.command)
        self.assertEqual(parts, ["cd", "--", hostile, "&&", "claude", "--resume", SID_1])
        self.assertEqual(self.sf.resume_command("/a b/c'd", ["claude", "--resume", SID_1]),
                         "cd -- '/a b/c'\"'\"'d' && claude --resume " + SID_1)


class HitJsonTest(ResumeCase):
    def test_hit_json_offers_the_command_for_ok_and_running_only(self):
        want = self.command(str(self.home), "claude", "--resume", SID_1)
        hit = lambda meta, running: self.sf.hit_json(self.sf.Hit(meta=dict(self.meta, **meta)), running)
        self.assertEqual(hit({}, {})["resume"], want)
        self.assertEqual(hit({}, {SID_1: self.sf.RunInfo(7, "/x", None, "cli")})["resume"], want)
        self.assertIsNone(hit({"history_only": True}, {})["resume"])
        self.assertIsNone(hit({"id": "not-a-uuid"}, {})["resume"])  # no ValueError out of a listing
        self.assertIsNone(hit({"home": str(self.cdir / "gone")}, {})["resume"])
        self.assertIsNone(hit({"home": str(self.home) + "‮"}, {})["resume"])

    def test_only_a_prompt_or_a_reply_gives_a_snippet(self):
        for role, want in (("user", "the hit"), ("claude", "the hit"), ("tool", None), ("agent", None), (None, None),
                           ("thinking", None), ("", None), ("User", None)):
            with self.subTest(role=role):
                hit = self.sf.Hit(meta=self.meta, snippet="the " + self.sf.HL_ON + "hit" + self.sf.HL_OFF,
                                  snippet_role=role)
                self.assertEqual(self.sf.hit_json(hit, {})["snippet"], want)

    def test_hit_json_does_not_depend_on_claude_being_installed(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(self.sf.plan_resume(self.meta, {}).status, "no_claude")  # the patch does take effect
            item = self.sf.hit_json(self.sf.Hit(meta=self.meta), {})
        self.assertIn("claude --resume " + SID_1, item["resume"])  # it is text for another shell, not run here

    def test_a_command_over_the_limit_is_not_offered(self):
        deep = self.cdir / ("d" * 120) / ("e" * 120) / ("f" * 120)
        deep.mkdir(parents=True)
        self.assertIsNone(self.sf.hit_json(self.sf.Hit(meta=dict(self.meta, home=str(deep))), {})["resume"])


class ExecTest(ResumeCase):
    def test_the_plan_keeps_the_resolved_claude(self):
        self.assertEqual(self.plan(which=lambda name: "/opt/bin/claude").exe, "/opt/bin/claude")
        self.assertIsNone(self.plan(which=lambda name: None).exe)

    def test_exec_resume_changes_directory_then_execs_the_resolved_path(self):
        calls = []
        plan = self.plan(which=lambda name: "/opt/bin/claude")
        self.sf.exec_resume(plan, chdir=lambda p: calls.append(("chdir", p)),
                            execv=lambda f, a: calls.append(("execv", f, a)))
        self.assertEqual(calls, [("chdir", str(self.home)),
                                 ("execv", "/opt/bin/claude", ["claude", "--resume", SID_1])])  # argv[0] stays claude
        calls.clear()
        info = self.sf.RunInfo(7, "/x", None, "cli")
        self.sf.exec_resume(self.plan({SID_1: info}, fork=True), chdir=lambda p: calls.append(p),
                            execv=lambda f, a: calls.append((f, a)))
        self.assertEqual(calls, [str(self.home), ("/usr/bin/claude", ["claude", "--resume", SID_1, "--fork-session"])])

    def test_exec_resume_refuses_a_plan_that_cannot_run(self):
        calls = []
        no_exe = self.plan()
        no_exe.exe = None
        for plan in (self.plan(which=lambda n: None), self.plan(meta=dict(self.meta, history_only=True)),
                     self.plan(meta=dict(self.meta, home=None)), no_exe):
            with self.subTest(status=plan.status):
                with self.assertRaises(ValueError):
                    self.sf.exec_resume(plan, chdir=calls.append, execv=lambda f, a: calls.append(a))
        self.assertEqual(calls, [])

    def test_a_directory_that_cannot_be_entered_execs_nothing(self):
        calls = []

        def no_chdir(path):
            raise PermissionError(path)
        with self.assertRaises(PermissionError):
            self.sf.exec_resume(self.plan(), chdir=no_chdir, execv=lambda f, a: calls.append(a))
        self.assertEqual(calls, [])

    def test_the_real_exec_is_never_reached_under_the_suite(self):
        # the suite-wide guard (SFCase.setUp) makes the real calls raise
        for call in (lambda: os.execv("/bin/true", ["true"]), lambda: os.execvp("true", ["true"]),
                     lambda: os.chdir("/")):
            with self.assertRaisesRegex(AssertionError, "real exec/chdir under the suite"):
                call()
        with self.assertRaisesRegex(AssertionError, "real exec/chdir under the suite"):
            self.sf.exec_resume(self.plan())  # the defaults are looked up when called, so the guard catches them

    def test_the_default_exec_goes_through_os_execv_after_os_chdir(self):
        order = []
        with mock.patch("os.chdir", side_effect=lambda p: order.append(("chdir", p))), \
                mock.patch("os.execv", side_effect=lambda f, a: order.append(("execv", f, a))):
            self.sf.exec_resume(self.plan())
        self.assertEqual(order, [("chdir", str(self.home)), ("execv", "/usr/bin/claude", ["claude", "--resume", SID_1])])


class CopyTest(SFCase):
    def test_copy_text_falls_back_and_reports(self):
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            return mock.Mock(returncode=0)
        only = lambda name: "/usr/bin/" + name if name in found else None
        found = {"wl-copy", "xclip"}
        self.assertTrue(self.sf.copy_text("héllo", which=only, run=run))
        self.assertEqual(calls, [(["/usr/bin/wl-copy"], "héllo".encode("utf-8"))])  # pbcopy is missing: the next one
        calls.clear()
        found = {"xclip"}
        self.assertTrue(self.sf.copy_text("x", which=only, run=run))
        self.assertEqual(calls, [(["/usr/bin/xclip", "-selection", "clipboard"], b"x")])  # the path found is run
        calls.clear()
        found = {"pbcopy", "wl-copy"}
        self.assertTrue(self.sf.copy_text("x", which=only, run=run))
        self.assertEqual([c[0] for c in calls], [["/usr/bin/pbcopy"]])
        calls.clear()
        relative = lambda name: {"pbcopy": "pbcopy", "wl-copy": "./wl-copy", "xclip": "/opt/x/xclip"}[name]
        self.assertTrue(self.sf.copy_text("x", which=relative, run=run))  # a relative hit would be searched again
        self.assertEqual([c[0] for c in calls], [["/opt/x/xclip", "-selection", "clipboard"]])

    def test_copy_text_reports_no_tool_and_a_failing_one(self):
        never = lambda argv, **kw: self.fail("nothing should run")
        self.assertFalse(self.sf.copy_text("x", which=lambda n: None, run=never))
        self.assertFalse(self.sf.copy_text("x", which=lambda n: "/bin/" + n, run=lambda a, **k: mock.Mock(returncode=1)))

        def raises(argv, **kwargs):
            raise OSError("gone")
        self.assertFalse(self.sf.copy_text("x", which=lambda n: "/bin/" + n, run=raises))
        import subprocess

        def slow(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 2)
        self.assertFalse(self.sf.copy_text("x", which=lambda n: "/bin/" + n, run=slow))

    def test_the_defaults_are_looked_up_when_called(self):
        with mock.patch("shutil.which", return_value=None) as which, \
                mock.patch("subprocess.run", side_effect=AssertionError("must not run")):
            self.assertFalse(self.sf.copy_text("x"))
        self.assertEqual([c.args[0] for c in which.call_args_list], ["pbcopy", "wl-copy", "xclip"])
        with mock.patch("shutil.which", return_value="/bin/pbcopy"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as run:
            self.assertTrue(self.sf.copy_text("x"))
        self.assertEqual(run.call_args.args[0], ["/bin/pbcopy"])
