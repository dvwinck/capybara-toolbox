import json
import os
import sqlite3
import stat
import unittest
from pathlib import Path
from unittest import mock

from helpers import (HAS_FTS5, SFCase, SID_1, SID_2, SID_3, TS0, assistant, folder_for, rec, tool_result, tool_use,
                     user, write_session)

TS1 = "2026-11-26T17:05:00.000Z"
APP = folder_for("/w/app")
WEB = folder_for("/w/web")
ZERO = {"added": 0, "appended": 0, "rebuilt": 0, "removed": 0, "history": 0, "busy": False}
MS0 = 1795712520000  # 2026-11-26T17:02:00Z in epoch milliseconds, as history.jsonl writes it


def key_of(folder, sid):
    return "projects/%s/%s.jsonl" % (folder, sid)


def lines(records):
    return b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in records)


def append(path, records=(), raw=b""):
    with open(path, "ab") as fh:
        fh.write(lines(records) + raw)


def hist(sid, display, ms, project="/w/app"):
    """One history.jsonl line, as Claude Code writes it."""
    return {"display": display, "pastedContents": {}, "project": project, "sessionId": sid, "timestamp": ms}


def counts(**changed):
    return dict(ZERO, **changed)


class IndexCase(SFCase):
    def open(self, **kwargs):
        idx = self.sf.Index(self.sf.index_path(self.cdir), **kwargs)
        self.addCleanup(idx.close)
        return idx

    def texts(self, idx, key):
        return [tuple(r) for r in idx.conn.execute("SELECT role, text FROM messages WHERE key = ? ORDER BY id", (key,))]

    def fts_count(self, idx, word):
        return idx.conn.execute("SELECT count(*) FROM messages_fts WHERE messages_fts MATCH ?", (word,)).fetchone()[0]

    def tables(self, idx):
        return {r[0] for r in idx.conn.execute("SELECT name FROM sqlite_master")}


class EntryTests(SFCase):
    def test_index_entries_take_prompts_text_and_tool_summaries_only(self):
        records = [
            user("fix the parser"),
            assistant([{"type": "thinking", "thinking": "a private plan"}, {"type": "text", "text": "Looking at it."},
                       tool_use("Bash", {"command": "git status", "description": "Show the status"}, "t1")]),
            tool_result("t1", "On branch main"),
            user("Caveat: the messages below were generated", isMeta=True),
            rec("attachment", attachment={"type": "file", "content": "attached words"}),
        ]
        entries = [e for r in records for e in self.sf.index_entries(r)]
        self.assertEqual(entries, [("user", "fix the parser"), ("claude", "Looking at it."), ("tool", "Bash: git status")])

    def test_tool_summaries_take_the_first_present_field_capped(self):
        sf = self.sf
        blocks = [tool_use("Read", {"file_path": "/w/app/x.py"}, "a"),
                  tool_use("Grep", {"pattern": "TODO", "path": "/w/app"}, "b"),
                  tool_use("Bash", {"command": "x" * 300}, "c"),
                  tool_use("WebFetch", {"url": "https://example.org", "prompt": "read"}, "d"),
                  tool_use("TodoWrite", {"todos": []}, "e")]
        self.assertEqual(sf.index_entries(assistant(blocks)), [
            ("tool", "Read: /w/app/x.py"), ("tool", "Grep: /w/app"), ("tool", "Bash: " + "x" * 200),
            ("tool", "WebFetch: https://example.org"), ("tool", "TodoWrite")])
        side = assistant("from a subagent")
        side["isSidechain"] = True
        self.assertEqual(sf.index_entries(side), [])
        self.assertEqual(sf.index_entries(user("from a subagent", isSidechain=True)), [])


class IndexTests(IndexCase):
    def test_first_update_adds_every_session_and_skips_symlinks_and_bad_names(self):
        sf = self.sf
        p1 = write_session(self.cdir, APP, SID_1, [user("alpha prompt"), assistant("alpha reply")])
        write_session(self.cdir, WEB, SID_2, [user("beta prompt")])
        outside = self.cdir / "elsewhere.jsonl"
        outside.write_bytes(p1.read_bytes())
        os.symlink(outside, p1.parent / (SID_3 + ".jsonl"))
        os.symlink(p1.parent, self.cdir / "projects" / "-linked-folder")
        for name in ("notes.jsonl", SID_3 + ".txt", "agent-" + SID_3 + ".jsonl", SID_3 + ".jsonl.bak"):
            (p1.parent / name).write_bytes(p1.read_bytes())
        (p1.parent / ("44444444-4444-4444-8444-444444444444.jsonl")).mkdir()
        (self.cdir / "projects" / "stray.jsonl").write_bytes(p1.read_bytes())

        idx = self.open()
        self.assertFalse(idx.reset)
        calls = []
        self.assertEqual(idx.update(self.cdir, progress=lambda done, total: calls.append((done, total))), counts(added=2))
        self.assertEqual(calls, [(1, 2), (2, 2)])
        k1, k2 = key_of(APP, SID_1), key_of(WEB, SID_2)
        self.assertEqual(sorted(m["key"] for m in idx.sessions()), [k1, k2])
        m = idx.session(k1)
        self.assertEqual((m["id"], m["folder"], m["home"], m["prompts"], m["history_only"]), (SID_1, APP, "/w/app", 1, False))
        self.assertIsNone(idx.session("projects/nope/" + SID_3 + ".jsonl"))
        first_line = len(lines([json.loads(p1.read_bytes().split(b"\n")[0])]))
        rows = [tuple(r) for r in idx.conn.execute("SELECT role, offset, ts, text FROM messages WHERE key = ? ORDER BY id", (k1,))]
        self.assertEqual(rows, [("user", 0, sf.parse_ts(TS0), "alpha prompt"),
                                ("claude", first_line, sf.parse_ts(TS0), "alpha reply")])
        self.assertEqual(idx.update(self.cdir), ZERO)
        before = idx.sessions()
        idx.close()
        again = self.open()
        self.assertFalse(again.reset)
        self.assertEqual(again.sessions(), before)
        self.assertEqual(again.update(self.cdir), ZERO)

    def test_append_reads_only_the_new_bytes(self):
        sf = self.sf
        path = write_session(self.cdir, APP, SID_1, [user("first prompt"), assistant("first reply")])
        idx = self.open()
        idx.update(self.cdir)
        size = path.stat().st_size
        append(path, [user("second prompt", ts=TS1), assistant("second reply", ts=TS1)])
        starts, real = [], sf.iter_records

        def spy(p, start=0):
            starts.append(start)
            return real(p, start)

        with mock.patch.object(sf, "iter_records", spy):
            self.assertEqual(idx.update(self.cdir), counts(appended=1))
        self.assertEqual(starts, [size])
        key = key_of(APP, SID_1)
        self.assertEqual(self.texts(idx, key), [("user", "first prompt"), ("claude", "first reply"),
                                                ("user", "second prompt"), ("claude", "second reply")])
        m = idx.session(key)
        self.assertEqual((m["prompts"], m["replies"], m["first_prompt"], m["last_prompt"], m["last_ts"]),
                         (2, 2, "first prompt", "second prompt", sf.parse_ts(TS1)))
        offset = idx.conn.execute("SELECT offset FROM files WHERE key = ?", (key,)).fetchone()[0]
        self.assertEqual(offset, path.stat().st_size)

    def test_a_line_completed_later_is_indexed_once(self):
        tail = lines([user("tail prompt with zebra", ts=TS1)])
        path = write_session(self.cdir, APP, SID_1, [user("head prompt")], raw_tail=tail[:20])
        key = key_of(APP, SID_1)
        idx = self.open()
        self.assertEqual(idx.update(self.cdir), counts(added=1))
        self.assertEqual(self.texts(idx, key), [("user", "head prompt")])
        head = path.stat().st_size - 20
        self.assertEqual(idx.conn.execute("SELECT offset FROM files WHERE key = ?", (key,)).fetchone()[0], head)
        self.assertEqual(idx.update(self.cdir), ZERO)
        append(path, raw=tail[20:30])  # still being written
        self.assertEqual(idx.update(self.cdir), ZERO)
        self.assertEqual(self.texts(idx, key), [("user", "head prompt")])
        append(path, raw=tail[30:])
        self.assertEqual(idx.update(self.cdir), counts(appended=1))
        self.assertEqual(idx.update(self.cdir), ZERO)
        self.assertEqual(self.texts(idx, key), [("user", "head prompt"), ("user", "tail prompt with zebra")])
        offsets = [r[0] for r in idx.conn.execute("SELECT offset FROM messages WHERE key = ? ORDER BY id", (key,))]
        self.assertEqual(offsets, [0, head])
        self.assertEqual(idx.session(key)["prompts"], 2)
        if HAS_FTS5:
            self.assertEqual(self.fts_count(idx, "zebra"), 1)

    def test_shrunk_or_replaced_file_is_rebuilt(self):
        key = key_of(APP, SID_1)
        path = write_session(self.cdir, APP, SID_1, [user("old prompt one"), user("old prompt two")])
        idx = self.open()
        idx.update(self.cdir)
        inode = path.stat().st_ino
        write_session(self.cdir, APP, SID_1, [user("new")])  # truncated and rewritten in place
        self.assertEqual(path.stat().st_ino, inode)
        self.assertEqual(idx.update(self.cdir), counts(rebuilt=1))
        self.assertEqual(self.texts(idx, key), [("user", "new")])
        self.assertEqual(idx.session(key)["prompts"], 1)

        old_size = path.stat().st_size  # rewritten in place, longer: the old offset no longer ends a line
        write_session(self.cdir, APP, SID_1, [user("one long rewritten prompt " * 4)])
        self.assertGreater(path.stat().st_size, old_size)
        self.assertEqual(idx.update(self.cdir), counts(rebuilt=1))
        self.assertEqual(self.texts(idx, key), [("user", ("one long rewritten prompt " * 4).strip())])

        tmp = path.with_name("replacement.tmp")
        tmp.write_bytes(lines([user("replaced a"), user("replaced b"), user("replaced c")]) * 2)
        os.replace(tmp, path)
        self.assertNotEqual(path.stat().st_ino, inode)
        self.assertEqual(idx.update(self.cdir), counts(rebuilt=1))
        self.assertEqual([t for _, t in self.texts(idx, key)], ["replaced a", "replaced b", "replaced c"] * 2)
        self.assertEqual(idx.session(key)["prompts"], 6)
        if HAS_FTS5:
            self.assertEqual(self.fts_count(idx, "old"), 0)
            self.assertEqual(self.fts_count(idx, "rewritten"), 0)
            self.assertEqual(self.fts_count(idx, "replaced"), 6)

    def test_a_deleted_transcript_leaves_nothing_behind(self):
        p1 = write_session(self.cdir, APP, SID_1, [user("doomed walrus prompt"), assistant("walrus reply")])
        write_session(self.cdir, APP, SID_2, [user("kept prompt")])
        idx = self.open()
        idx.update(self.cdir)
        p1.unlink()
        self.assertEqual(idx.update(self.cdir), counts(removed=1))
        k1 = key_of(APP, SID_1)
        self.assertEqual(idx.conn.execute("SELECT count(*) FROM messages WHERE key = ?", (k1,)).fetchone()[0], 0)
        self.assertIsNone(idx.session(k1))
        self.assertEqual([m["key"] for m in idx.sessions()], [key_of(APP, SID_2)])
        if HAS_FTS5:
            self.assertEqual(self.fts_count(idx, "walrus"), 0)
            self.assertEqual(idx.conn.execute("SELECT count(*) FROM messages_vocab WHERE term = 'walrus'").fetchone()[0], 0)

    def test_same_id_in_two_folders_is_two_entries(self):
        write_session(self.cdir, APP, SID_1, [user("from app")])
        write_session(self.cdir, WEB, SID_1, [user("from web")])
        idx = self.open()
        self.assertEqual(idx.update(self.cdir), counts(added=2))
        ka, kw = key_of(APP, SID_1), key_of(WEB, SID_1)
        self.assertEqual(sorted(m["key"] for m in idx.sessions()), sorted([ka, kw]))
        self.assertEqual((idx.session(ka)["id"], idx.session(kw)["id"]), (SID_1, SID_1))
        self.assertEqual(self.texts(idx, ka), [("user", "from app")])
        self.assertEqual(self.texts(idx, kw), [("user", "from web")])

    def test_history_only_sessions_are_indexed_until_a_transcript_appears(self):
        sf = self.sf
        k1 = key_of(APP, SID_1)
        write_session(self.cdir, APP, SID_1, [user("transcript prompt")])
        history = self.cdir / "history.jsonl"
        history.write_bytes(lines([
            hist(SID_1, "transcript prompt", MS0),
            hist(SID_2, "first history prompt", MS0 + 1000, project="/w/old"),
            hist(SID_2, "/clear", MS0 + 2000, project="/w/old"),
            hist(SID_2, "/resume " + SID_1, MS0 + 2500, project="/w/old"),
            hist(SID_2, "second history prompt", MS0 + 3000, project="/w/old"),
            hist(SID_3, "/clear", MS0 + 3500),
        ]))
        idx = self.open()
        self.assertEqual(idx.update(self.cdir), counts(added=1, history=1))
        hk = "history:" + SID_2
        m = idx.session(hk)
        self.assertEqual(set(m), set(idx.session(k1)))
        self.assertEqual((m["key"], m["id"], m["folder"], m["history_only"], m["home"], m["stub"]),
                         (hk, SID_2, None, True, "/w/old", False))
        self.assertEqual((m["prompts"], m["first_prompt"], m["last_prompt"], m["title"], m["title_source"]),
                         (2, "first history prompt", "second history prompt", "first history prompt", "prompt"))
        self.assertEqual((m["first_ts"], m["last_ts"]), ((MS0 + 1000) / 1000.0, (MS0 + 3000) / 1000.0))
        self.assertIsNone(idx.session("history:" + SID_1))
        self.assertIsNone(idx.session("history:" + SID_3))  # only slash commands: noise
        self.assertEqual(self.texts(idx, hk), [("user", "first history prompt"), ("user", "second history prompt")])
        self.assertEqual(idx.update(self.cdir), ZERO)

        append(history, [hist(SID_2, "third history prompt", MS0 + 4000, project="/w/old")])
        self.assertEqual(idx.update(self.cdir), counts(history=1))
        m = idx.session(hk)
        self.assertEqual((m["prompts"], m["last_prompt"], m["last_ts"]), (3, "third history prompt", (MS0 + 4000) / 1000.0))
        self.assertEqual(len(self.texts(idx, hk)), 3)

        p2 = write_session(self.cdir, WEB, SID_2, [user("now a transcript")])
        self.assertEqual(idx.update(self.cdir), counts(added=1))
        self.assertIsNone(idx.session(hk))
        self.assertEqual(self.texts(idx, hk), [])

        p2.unlink()  # the transcript went away (Claude Code's cleanup): the history-only entry comes back
        self.assertEqual(idx.update(self.cdir), counts(removed=1, history=1))
        self.assertEqual(idx.session(hk)["prompts"], 3)
        self.assertEqual(len(self.texts(idx, hk)), 3)

        history.write_bytes(lines([hist(SID_3, "the only one now", MS0)]))  # shrunk: read whole
        self.assertEqual(idx.update(self.cdir), counts(history=1))
        self.assertIsNone(idx.session(hk))
        self.assertEqual(self.texts(idx, hk), [])
        self.assertEqual(idx.session("history:" + SID_3)["first_prompt"], "the only one now")
        self.assertEqual(sf.parse_ts(MS0), idx.session("history:" + SID_3)["first_ts"])

    def test_bash_mode_lines_of_the_history_are_tool_lines(self):
        history = self.cdir / "history.jsonl"
        history.write_bytes(lines([
            hist(SID_2, "!git push --force", MS0),
            hist(SID_2, "  ! ls -la ~/secret  ", MS0 + 1000),
            hist(SID_2, "deploy the app", MS0 + 2000),
            hist(SID_2, "what about !this", MS0 + 3000),
        ]))
        idx = self.open()
        self.assertEqual(idx.update(self.cdir), counts(history=1))
        hk = "history:" + SID_2
        self.assertEqual(self.texts(idx, hk), [("tool", "!git push --force"), ("tool", "! ls -la ~/secret"),
                                               ("user", "deploy the app"), ("user", "what about !this")])
        m = idx.session(hk)
        self.assertEqual((m["prompts"], m["first_prompt"], m["last_prompt"], m["title"], m["first_ts"]),
                         (2, "deploy the app", "what about !this", "deploy the app", MS0 / 1000.0))

    def test_an_index_made_before_bash_lines_were_tool_lines_is_corrected(self):
        history = self.cdir / "history.jsonl"
        history.write_bytes(lines([hist(SID_2, "!git push --force", MS0), hist(SID_2, "deploy the app", MS0 + 1000)]))
        idx = self.open()
        idx.update(self.cdir)
        hk = "history:" + SID_2
        row = json.loads(idx.conn.execute("SELECT v FROM info WHERE k = 'history.jsonl'").fetchone()[0])
        row.pop("format")  # as an index written by 0.1.0 before this fix left it
        idx.conn.execute("UPDATE info SET v = ? WHERE k = 'history.jsonl'", (json.dumps(row),))
        idx.conn.execute("UPDATE messages SET role = 'user' WHERE key = ?", (hk,))
        self.assertEqual(idx.update(self.cdir), counts(history=1))  # the history is unchanged, yet read again
        self.assertEqual(self.texts(idx, hk), [("tool", "!git push --force"), ("user", "deploy the app")])
        self.assertEqual(idx.update(self.cdir), counts())  # and only once

    def test_lone_surrogates_never_stop_the_index(self):
        # JavaScript string slicing cuts surrogate pairs; JSON.stringify writes the half as "\ud83d", json.loads
        # turns it into a lone surrogate, which SQLite cannot bind
        bad = json.loads('"cut \\ud83d pair"')
        write_session(self.cdir, APP, SID_1, [user("good prompt")])
        write_session(self.cdir, APP, SID_2, [user(bad), assistant([{"type": "text", "text": bad},
                                                                     tool_use("Bash", {"command": bad}, "t1")])])
        (self.cdir / "history.jsonl").write_bytes(lines([hist(SID_3, json.loads('"hist \\udc00 prompt"'), MS0)]))
        self.assertIn(b"\\ud83d", (self.cdir / "projects" / APP / (SID_2 + ".jsonl")).read_bytes())
        idx = self.open()
        self.assertEqual(idx.update(self.cdir), counts(added=2, history=1))
        self.assertEqual(self.texts(idx, key_of(APP, SID_1)), [("user", "good prompt")])
        self.assertEqual(self.texts(idx, key_of(APP, SID_2)),
                         [("user", "cut � pair"), ("claude", "cut � pair"), ("tool", "Bash: cut � pair")])
        self.assertEqual(self.texts(idx, "history:" + SID_3), [("user", "hist � prompt")])
        self.assertEqual(idx.session(key_of(APP, SID_2))["first_prompt"], "cut � pair")
        self.assertEqual(idx.session("history:" + SID_3)["title"], "hist � prompt")
        self.assertEqual(idx.update(self.cdir), ZERO)
        if HAS_FTS5:
            self.assertEqual(self.fts_count(idx, "pair"), 3)

    def test_a_file_that_fails_is_skipped_and_the_rest_is_indexed(self):
        sf = self.sf
        k1, k2, k3 = key_of(APP, SID_1), key_of(APP, SID_2), key_of(WEB, SID_3)
        p1 = write_session(self.cdir, APP, SID_1, [user("one")])
        p2 = write_session(self.cdir, APP, SID_2, [user("two")])
        idx = self.open()
        idx.update(self.cdir)
        append(p1, [user("boom")])
        append(p2, [user("more")])
        write_session(self.cdir, WEB, SID_3, [user("boom too")])
        (self.cdir / "history.jsonl").write_bytes(lines([hist(SID_3.replace("3", "4"), "from history", MS0)]))
        real = sf.index_entries

        def failing(record):
            if "boom" in (sf.prompt_text(record) or ""):
                raise UnicodeEncodeError("utf-8", "boom", 0, 1, "surrogates not allowed")
            return real(record)

        def no_history(agg):
            raise ValueError("unexpected")

        with mock.patch.object(sf, "index_entries", failing), mock.patch.object(sf, "history_meta", no_history):
            self.assertEqual(idx.update(self.cdir), counts(appended=1))
        self.assertEqual(self.texts(idx, k1), [("user", "one")])
        self.assertEqual(idx.session(k1)["prompts"], 1)
        self.assertIsNone(idx.session(k3))
        self.assertEqual(idx.session(k2)["prompts"], 2)
        self.assertEqual([m["key"] for m in idx.sessions() if m["history_only"]], [])
        self.assertEqual(idx.update(self.cdir), counts(added=1, appended=1, history=1))  # what was skipped is read
        self.assertEqual(self.texts(idx, k1), [("user", "one"), ("user", "boom")])
        self.assertEqual(self.texts(idx, k3), [("user", "boom too")])

    def test_a_folder_name_that_is_not_utf8_is_skipped(self):
        sf = self.sf
        projects = self.cdir / "projects"
        projects.mkdir()
        bad = os.path.join(os.fsencode(projects), b"-w-caf\xe9")
        try:
            os.mkdir(bad)
            simulated = None
        except OSError:  # APFS takes UTF-8 names only: show the scan the name os.scandir gives on Linux
            bad = os.fsencode(projects / "-w-cafe")
            os.mkdir(bad)
            simulated = "-w-caf\udce9"
        with open(os.path.join(bad, (SID_1 + ".jsonl").encode()), "wb") as fh:
            fh.write(lines([user("in a latin-1 folder")]))
        write_session(self.cdir, APP, SID_2, [user("fine")])
        real_scandir = os.scandir

        class Renamed:
            def __init__(self, entry):
                self.entry, self.name, self.path = entry, simulated, entry.path

            def __getattr__(self, attr):
                return getattr(self.entry, attr)

        def scandir(path):
            entries = list(real_scandir(path))
            if simulated and Path(path) == projects:
                return [Renamed(e) if e.name == "-w-cafe" else e for e in entries]
            return entries

        idx = self.open()
        with mock.patch.object(sf.os, "scandir", scandir):
            self.assertEqual(idx.update(self.cdir), counts(added=1))
        self.assertEqual([m["key"] for m in idx.sessions()], [key_of(APP, SID_2)])

    def test_a_corrupt_index_is_rebuilt(self):
        sf = self.sf
        path = sf.index_path(self.cdir)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"this is not a database, only junk bytes\n" * 200)
        write_session(self.cdir, APP, SID_1, [user("hello")])
        idx = sf.Index(path)
        self.assertTrue(idx.reset)
        self.assertEqual(idx.update(self.cdir), counts(added=1))
        idx.close()

        conn = sqlite3.connect(str(path))
        conn.execute("UPDATE info SET v = '0' WHERE k = 'schema'")
        conn.commit()
        conn.close()
        idx = self.open()
        self.assertTrue(idx.reset)
        self.assertEqual(idx.sessions(), [])
        self.assertEqual(idx.update(self.cdir), counts(added=1))
        idx.close()
        self.assertFalse(self.open().reset)

    def test_damage_found_after_opening_is_rebuilt_on_request(self):
        sf = self.sf
        write_session(self.cdir, APP, SID_1, [user("hello")])
        idx = self.open()
        idx.update(self.cdir)
        self.assertFalse(idx.reset)
        idx.rebuild()
        self.assertTrue(idx.reset)
        self.assertEqual(idx.sessions(), [])
        self.assertEqual(idx.update(self.cdir), counts(added=1))
        self.assertEqual(stat.S_IMODE(sf.index_path(self.cdir).stat().st_mode), 0o600)

    def test_which_errors_are_damage(self):
        sf = self.sf
        for exc, want in ((sqlite3.DatabaseError("database disk image is malformed"), True),
                          (sqlite3.DatabaseError("file is not a database"), True),
                          (sqlite3.OperationalError("Could not decode to UTF-8 column 'meta' with text 'x'"), True),
                          (sqlite3.OperationalError("database is locked"), False),
                          (sqlite3.OperationalError("disk I/O error"), False),
                          (sqlite3.OperationalError("attempt to write a readonly database"), False),
                          (sqlite3.ProgrammingError("Cannot operate on a closed database."), False),
                          (sqlite3.IntegrityError("UNIQUE constraint failed"), False),
                          (OSError("no space"), False)):
            with self.subTest(exc=exc):
                self.assertIs(sf.damaged(exc), want)

    def test_the_tool_folder_is_made_only_inside_an_existing_config_dir(self):
        sf = self.sf
        missing = self.cdir / "typo" / ".claude"
        with self.assertRaises(FileNotFoundError):
            sf.Index(sf.index_path(missing))
        self.assertFalse((self.cdir / "typo").exists())
        real = sf.Path.mkdir

        def raced(path, *args, **kwargs):  # another instance makes the folder between the check and the mkdir
            real(path, *args, **kwargs)
            raise FileExistsError(str(path))
        with mock.patch.object(sf.Path, "mkdir", raced):
            self.open().close()
        self.assertTrue(sf.index_path(self.cdir).exists())

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_index_files_are_private(self):
        write_session(self.cdir, APP, SID_1, [user("hello")])
        old = os.umask(0)
        try:
            idx = self.open()
            idx.update(self.cdir)
        finally:
            os.umask(old)
        folder = self.sf.tool_dir(self.cdir)
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        path = self.sf.index_path(self.cdir)
        self.assertEqual(path, folder / "index.sqlite")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        for suffix in ("-wal", "-shm"):
            extra = Path(str(path) + suffix)
            if extra.exists():
                self.assertEqual(stat.S_IMODE(extra.stat().st_mode), 0o600)

    def test_a_second_writer_reports_busy(self):
        write_session(self.cdir, APP, SID_1, [user("hello")])
        first = self.open()
        first.conn.execute("BEGIN IMMEDIATE")
        second = self.open()
        second.conn.execute("PRAGMA busy_timeout = 100")
        self.assertEqual(second.update(self.cdir), counts(busy=True))
        self.assertEqual(second.sessions(), [])
        first.conn.execute("ROLLBACK")
        self.assertEqual(second.update(self.cdir), counts(added=1))

    def test_an_update_stopped_between_files_keeps_what_it_finished(self):
        sids = ["%d%s" % (n, SID_1[1:]) for n in range(1, 6)]
        for n, sid in enumerate(sids):
            write_session(self.cdir, APP, sid, [user("prompt %d" % n), assistant("answer %d" % n, ts=TS1)])
        keys = sorted(key_of(APP, sid) for sid in sids)
        idx = self.open()
        done = []
        result = idx.update(self.cdir, progress=lambda d, t: done.append(d), should_stop=lambda: len(done) >= 2)
        self.assertEqual(result, counts(added=2))
        other = self.open()  # another connection sees it: committed, not pending
        self.assertEqual([r[0] for r in other.conn.execute("SELECT key FROM files ORDER BY key")], keys[:2])
        for key in keys[:2]:
            self.assertEqual(len(self.texts(other, key)), 2)
        self.assertEqual(idx.update(self.cdir), counts(added=3))  # the rest, and nothing twice
        self.assertEqual([r[0] for r in idx.conn.execute("SELECT key FROM files ORDER BY key")], keys)
        for key in keys:
            self.assertEqual(len(self.texts(idx, key)), 2, key)
        self.assertEqual(idx.update(self.cdir), counts())

    def test_a_stop_asked_before_the_first_file_changes_nothing(self):
        write_session(self.cdir, APP, SID_1, [user("prompt")])
        idx = self.open()
        self.assertEqual(idx.update(self.cdir, should_stop=lambda: True), counts())
        self.assertEqual(idx.conn.execute("SELECT count(*) FROM files").fetchone()[0], 0)
        self.assertEqual(idx.update(self.cdir), counts(added=1))

    def test_without_fts5_the_index_still_works(self):
        write_session(self.cdir, APP, SID_1, [user("plain prompt"), assistant("plain reply")])
        idx = self.open(fts=False)
        self.assertFalse(idx.fts)
        self.assertEqual(idx.update(self.cdir), counts(added=1))
        self.assertFalse({"messages_fts", "messages_vocab"} & self.tables(idx))
        self.assertEqual(self.texts(idx, key_of(APP, SID_1)), [("user", "plain prompt"), ("claude", "plain reply")])
        idx.close()
        again = self.open(fts=False)
        self.assertFalse(again.reset)
        self.assertEqual(len(again.sessions()), 1)


@unittest.skipUnless(HAS_FTS5, "no FTS5")
class FtsTests(IndexCase):
    def test_the_full_text_index_follows_every_change(self):
        key = key_of(APP, SID_1)
        path = write_session(self.cdir, APP, SID_1, [user("gamma prompt")])
        idx = self.open()
        self.assertTrue(idx.fts)
        self.assertTrue({"messages_fts", "messages_vocab"} <= self.tables(idx))
        idx.update(self.cdir)
        self.assertEqual(self.fts_count(idx, "gamma"), 1)
        append(path, [assistant("delta reply")])
        idx.update(self.cdir)
        self.assertEqual((self.fts_count(idx, "gamma"), self.fts_count(idx, "delta")), (1, 1))
        write_session(self.cdir, APP, SID_1, [user("eps")])
        self.assertEqual(idx.update(self.cdir), counts(rebuilt=1))
        self.assertEqual((self.fts_count(idx, "gamma"), self.fts_count(idx, "delta"), self.fts_count(idx, "eps")), (0, 0, 1))
        write_session(self.cdir, APP, SID_2, [user("ação rápida")])
        idx.update(self.cdir)
        self.assertEqual(self.fts_count(idx, "acao"), 1)
        rowid = idx.conn.execute("SELECT rowid FROM messages_fts WHERE messages_fts MATCH 'eps'").fetchone()[0]
        self.assertEqual(idx.conn.execute("SELECT key FROM messages WHERE id = ?", (rowid,)).fetchone()[0], key)
        path.unlink()
        idx.update(self.cdir)
        self.assertEqual(self.fts_count(idx, "eps"), 0)
        terms = [r[0] for r in idx.conn.execute("SELECT term FROM messages_vocab")]
        self.assertEqual(sorted(terms), ["acao", "rapida"])

    def test_a_change_of_full_text_layout_rebuilds(self):
        write_session(self.cdir, APP, SID_1, [user("hello")])
        idx = self.open(fts=False)
        idx.update(self.cdir)
        idx.close()
        again = self.open()
        self.assertTrue(again.reset)
        self.assertTrue(again.fts)
        self.assertEqual(again.update(self.cdir), counts(added=1))
