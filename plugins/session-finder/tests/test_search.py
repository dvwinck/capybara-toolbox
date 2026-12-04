import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from helpers import HAS_FTS5, SFCase, SID_1, SID_2, SID_3, assistant, folder_for, rec, tool_use, user, write_session

ZONE = timezone(timedelta(hours=-3))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)
SID_4 = "44444444-4444-4444-8444-444444444444"
SID_5 = "55555555-5555-4555-8555-555555555555"
SID_6 = "66666666-6666-4666-8666-666666666666"
PT, EN, STUB, SDK = SID_1, SID_2, SID_3, SID_4


class SearchCase(SFCase):
    """Four sessions: a Portuguese one on 26/11, an English one from 17/11 to 19/11, a stub and an sdk-py one with
    a pull request on 20/11."""

    def setUp(self):
        super().setUp()
        write_session(self.cdir, folder_for("/w/backend"), PT, [
            user("A integração devolvida ao CPI está com erro", ts="2026-11-26T17:02:00.000Z", cwd="/w/backend",
                 branch="feat/cpi"),
            assistant("Vou revisar o parser do retorno.", ts="2026-11-26T17:05:00.000Z"),
        ])
        write_session(self.cdir, folder_for("/w/web"), EN, [
            user("show the status history of an order", ts="2026-11-17T12:00:00.000Z", cwd="/w/web"),
            assistant("Done, see the orders table.", ts="2026-11-19T12:00:00.000Z"),
        ])
        write_session(self.cdir, folder_for("/w/app"), STUB, [rec("custom-title", customTitle="nothing here")])
        write_session(self.cdir, folder_for("/w/tools"), SDK, [
            user("check the deploy history", ts="2026-11-20T12:00:00.000Z", cwd="/w/tools", branch="release",
                 entrypoint="sdk-py"),
            assistant("The status is green.", ts="2026-11-20T12:05:00.000Z"),
            rec("pr-link", prRepository="acme/tools", prNumber=7, cwd="/w/tools", gitBranch="release"),
        ])
        self.idx = self.open()

    def open(self, name="index.sqlite", **kwargs):
        idx = self.sf.Index(self.sf.tool_dir(self.cdir) / name, **kwargs)
        self.addCleanup(idx.close)
        idx.update(self.cdir)
        return idx

    def find(self, text, idx=None, **kwargs):
        return self.sf.search(idx or self.idx, self.sf.parse_query(text, NOW), **kwargs)

    def ids(self, text, idx=None, **kwargs):
        return [h.meta["id"] for h in self.find(text, idx, **kwargs)]


class SearchTests(SearchCase):
    def test_accents_and_case_are_ignored(self):
        self.assertEqual(self.ids("INTEGRACAO cpi"), [PT])
        self.assertEqual(self.ids("integração"), [PT])

    def test_words_may_be_in_different_messages_of_one_session(self):
        texts = [t for (t,) in self.idx.conn.execute("SELECT text FROM messages")]
        self.assertFalse([t for t in texts if "integra" in t and "parser" in t])  # no single message has both
        self.assertEqual(self.ids("integração parser"), [PT])
        self.assertEqual(self.ids("integração orders"), [])

    def test_prefix_matches(self):
        self.assertEqual(self.ids("integ"), [PT])
        self.assertEqual(self.ids("devolv retor"), [PT])

    @unittest.skipUnless(HAS_FTS5, "needs FTS5")
    def test_a_typo_is_expanded_and_reported(self):
        self.assertEqual(self.sf.expand_word(self.idx, "integracap"), ["integracao"])
        hits = self.find("integracap cpi")
        self.assertEqual([h.meta["id"] for h in hits], [PT])
        self.assertIn("integracao", hits[0].also)
        self.assertEqual(self.find("integração cpi")[0].also, [])  # a word that exists is not widened

    def test_date_range_applies_to_the_matching_message(self):
        self.assertEqual(self.ids("cpi @17/11"), [])
        hits = self.find("cpi @nov")
        self.assertEqual([h.meta["id"] for h in hits], [PT])
        self.assertEqual(hits[0].match_ts, datetime(2026, 11, 26, 17, 2, tzinfo=timezone.utc).timestamp())
        hits = self.find("history @17/11")  # the deploy history (20/11) is out of range, the status history is in
        self.assertEqual([h.meta["id"] for h in hits], [EN])
        self.assertEqual(hits[0].match_offset, 0)

    def test_dates_alone_use_the_activity_span(self):
        self.assertEqual(self.ids("@18/11"), [EN])  # no message that day, but the session spans it
        self.assertEqual(self.ids("@26/11"), [PT])
        self.assertEqual(set(self.ids("@20/11..26/11")), {PT, SDK})
        self.assertEqual(self.ids("@2026-10"), [])
        hit = self.find("@18/11")[0]
        self.assertEqual((hit.snippet, hit.snippet_role, hit.match_ts, hit.match_offset), ("", None, None, None))

    def test_filters_and_flags(self):
        self.assertEqual(self.ids("repo:BACKEND"), [PT])
        self.assertEqual(self.ids("repo:w-web"), [EN])  # the project folder counts too
        self.assertEqual(self.ids("branch:feat"), [PT])
        self.assertEqual(self.ids("history branch:release"), [SDK])
        self.assertEqual(self.ids("has:pr"), [SDK])
        self.assertEqual(self.ids("is:sdk"), [SDK])
        self.assertEqual(self.ids("is:running"), [])
        running = {EN: SimpleNamespace(kind="interactive")}
        self.assertEqual(self.ids("is:running", running=running), [EN])
        self.assertEqual(self.ids("is:running status", running=running), [EN])

    def test_stubs_and_bg_are_hidden_unless_asked(self):
        self.assertEqual(set(self.ids("")), {PT, EN, SDK})
        self.assertEqual(set(self.ids("", show_hidden=True)), {PT, EN, STUB, SDK})
        running = {EN: SimpleNamespace(kind="bg"), SDK: None}
        self.assertEqual(set(self.ids("", running=running)), {PT, SDK})
        self.assertEqual(self.ids("status history", running=running), [SDK])
        self.assertEqual(set(self.ids("", running=running, show_hidden=True)), {PT, EN, STUB, SDK})

    def test_time_and_relevance_orders(self):
        self.assertEqual(self.ids(""), [PT, SDK, EN])
        self.assertEqual(self.ids("status history"), [SDK, EN])  # the deploy session's match is the latest
        hits = self.find("status history", order="relevance")
        self.assertEqual([h.meta["id"] for h in hits], [EN, SDK])  # both words in one message beats one each
        self.assertEqual(self.ids("", order="relevance"), [PT, SDK, EN])
        self.assertEqual(self.ids("", limit=2), [PT, SDK])
        if self.idx.fts:
            self.assertLess(hits[0].score, 0.0)

    def test_snippet_marks_the_match(self):
        hit = self.find("integração")[0]
        self.assertIn(self.sf.HL_ON + "integração" + self.sf.HL_OFF, hit.snippet)
        self.assertEqual(hit.snippet_role, "user")

    def test_snippet_prefers_a_conversation_message_over_a_tool_line(self):
        write_session(self.cdir, folder_for("/w/x"), SID_5, [
            user("run it again", ts="2026-11-25T10:00:00.000Z", cwd="/w/x"),
            assistant("I will rerun the cpi export.", ts="2026-11-25T10:01:00.000Z"),
            assistant([tool_use("Bash", {"command": "cpi-export --all"}, "t1")], ts="2026-11-25T10:02:00.000Z"),
        ])
        write_session(self.cdir, folder_for("/w/y"), SID_6, [
            user("run the export", ts="2026-11-24T10:00:00.000Z", cwd="/w/y"),
            assistant([tool_use("Bash", {"command": "cpi-export --dry-run"}, "t2")], ts="2026-11-24T10:01:00.000Z"),
        ])
        self.idx.update(self.cdir)
        hits = {h.meta["id"]: h for h in self.find("cpi")}
        self.assertEqual(hits[SID_5].snippet_role, "claude")
        self.assertIn(self.sf.HL_ON + "cpi" + self.sf.HL_OFF, hits[SID_5].snippet)
        self.assertEqual(hits[SID_6].snippet_role, "tool")
        self.assertIn("Bash", hits[SID_6].snippet)

    def test_fts_syntax_in_the_query_is_searched_as_text(self):
        for text in ('"', "a*", "-x", "(cpi", "NEAR cpi", "AND", "'", 'cpi "', "OR", "cpi NOT x", '"a""b"',
                     "col:cpi", "^cpi", "cpi + x", "{text}:cpi"):
            for idx in (self.idx, self.open("plain.sqlite", fts=False)):
                with self.subTest(text=text, fts=idx.fts):
                    self.assertIsInstance(self.find(text, idx), list)
        self.assertEqual(self.ids("(cpi"), [PT])
        self.assertEqual(self.ids("NEAR cpi"), [])  # NEAR is a word to find, and no session has it

    def test_control_characters_and_lone_surrogates_in_the_query_are_data(self):
        nul, surrogate = "cpi" + chr(0), "cpi" + chr(0xDCFF)  # a curses Ctrl-@, a non-UTF-8 byte from argv
        for text in (nul, surrogate, '"%s"' % nul, '"%s"' % surrogate, chr(0), chr(0xDCFF)):
            for idx in (self.idx, self.open("plain.sqlite", fts=False)):
                with self.subTest(text=ascii(text), fts=idx.fts):
                    self.assertIsInstance(self.find(text, idx), list)
        for idx in (self.idx, self.open("plain.sqlite", fts=False)):
            for text in (nul, surrogate):
                with self.subTest(text=ascii(text), fts=idx.fts):
                    self.assertEqual(self.ids(text, idx), [PT])

    @unittest.skipUnless(HAS_FTS5, "needs FTS5")
    def test_a_word_shorter_than_four_letters_is_not_widened(self):
        self.assertEqual(self.sf.expand_word(self.idx, "cpx"), [])
        self.assertEqual(self.ids("cpx"), [])
        self.assertEqual(self.ids("\u03a3"), [])  # a Greek capital sigma used to match every session through "a"
        self.assertEqual(self.sf.expand_word(self.idx, "erra"), ["erro"])

    def test_the_like_fallback_gives_the_same_sessions(self):
        plain = self.open("plain.sqlite", fts=False)
        self.assertFalse(plain.fts)
        for text in ("INTEGRACAO cpi", "integração parser", "integ", "status history", "cpi @nov", "100%"):
            with self.subTest(text=text):
                self.assertEqual(self.ids(text, plain), self.ids(text))
        hit = self.find("integração", plain)[0]
        self.assertIn(self.sf.HL_ON + "integração" + self.sf.HL_OFF, hit.snippet)
        self.assertEqual((hit.snippet_role, hit.score, hit.also), ("user", 0.0, []))

    def test_like_wildcards_in_a_word_are_literal(self):
        plain = self.open("plain.sqlite", fts=False)
        self.assertEqual(self.ids("st_tus", plain), [])
        self.assertEqual(self.ids("st%us", plain), [])
        self.assertEqual(self.ids("status", plain), [SDK, EN])

    def test_history_only_sessions_are_searched_too(self):
        (self.cdir / "history.jsonl").write_text(
            '{"display": "migrar a fila de faturas", "project": "/w/old", "sessionId": "%s", "timestamp": %d}\n'
            % (SID_6, 1795712520000))
        self.idx.update(self.cdir)
        hits = self.find("faturas")
        self.assertEqual([(h.meta["id"], h.meta["history_only"], h.snippet_role) for h in hits], [(SID_6, True, "user")])
        self.assertEqual(self.ids("faturas repo:old"), [SID_6])


class HelperTests(SFCase):
    def test_within_edit(self):
        self.assertTrue(self.sf.within_edit("integracao", "integracap", 1))
        self.assertFalse(self.sf.within_edit("abc", "abd", 0))
        self.assertFalse(self.sf.within_edit("abc", "abcde", 1))
        self.assertTrue(self.sf.within_edit("abc", "abc", 0))
        self.assertTrue(self.sf.within_edit("abc", "acb", 2))
        self.assertFalse(self.sf.within_edit("abc", "acb", 1))
        self.assertTrue(self.sf.within_edit("", "ab", 2))

    def test_fold(self):
        self.assertEqual(self.sf.fold("Integração ÁRVORE"), "integracao arvore")


if __name__ == "__main__":
    unittest.main()
