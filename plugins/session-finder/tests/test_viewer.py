import json
from datetime import datetime

from helpers import SFCase, SID_1, TS0, assistant, rec, tool_result, tool_use, user, write_session

THINK = {"type": "thinking", "thinking": "plan the change"}


def text_block(text):
    return {"type": "text", "text": text}


class ViewerCase(SFCase):
    def load(self, records, raw_tail=b""):
        path = write_session(self.cdir, "-w-app", SID_1, records, raw_tail)
        return self.sf.load_messages(path), path

    def mixed(self):
        return [
            user("fix the login bug"),
            user("<command-name>/clear</command-name>"),
            user("meta echo", isMeta=True),
            user("sidechain prompt", isSidechain=True),
            assistant([THINK, text_block("Looking at it."),
                       tool_use("Bash", {"command": "git status"}, "t1"),
                       tool_use("Task", {"description": "survey the repo", "prompt": "go"}, "t2")]),
            tool_result("t1", "On branch main"),
            assistant([text_block("Done.")]),
        ]


class LoadMessagesTests(ViewerCase):
    def test_messages_from_a_mixed_transcript(self):
        msgs, path = self.load(self.mixed())
        self.assertEqual([(m.role, m.text) for m in msgs], [
            ("user", "fix the login bug"),
            ("thinking", "plan the change"),
            ("claude", "Looking at it."),
            ("tool", "▸ Bash: git status"),
            ("agent", "▸ Agent: survey the repo"),
            ("claude", "Done."),
        ])
        # the offset is the one the index stores for the same record
        offsets = {r[0] for r in self.sf.iter_records(path)}
        self.assertTrue(all(m.offset in offsets for m in msgs))
        self.assertEqual(msgs[0].offset, 0)
        self.assertEqual(msgs[1].offset, msgs[2].offset)
        self.assertGreater(msgs[1].offset, msgs[0].offset)
        self.assertIsNotNone(msgs[0].ts)

    def test_the_tool_text_is_the_one_the_index_stores(self):
        records = [assistant([tool_use("Bash", {"command": "git status"}, "t1"),
                              tool_use("Read", {"file_path": "/w/app/a.py"}, "t2"),
                              tool_use("Mystery", {"x": 1}, "t3")])]
        msgs, _ = self.load(records)
        indexed = [t for _, t in self.sf.index_entries(records[0])]
        self.assertEqual([m.text for m in msgs], ["▸ " + t for t in indexed])
        self.assertEqual(msgs[2].text, "▸ Mystery")

    def test_tool_result_is_joined_to_its_call(self):
        records = [
            assistant([tool_use("Bash", {"command": "ls"}, "t1"), tool_use("Bash", {"command": "pwd"}, "t2")]),
            assistant("in between"),
            tool_result("t2", "/w/app"),
            rec("user", message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1",
                 "content": [{"type": "text", "text": "a.py"}, {"type": "image"}, {"type": "text", "text": "b.py"}]}]}),
            tool_result("nobody", "an orphan result"),
        ]
        msgs, _ = self.load(records)
        tools = [m for m in msgs if m.role == "tool"]
        self.assertEqual(json.loads(tools[0].detail.split("\n\n")[0]), {"command": "ls"})
        self.assertTrue(tools[0].detail.endswith("\n\na.py\nb.py"))
        self.assertTrue(tools[1].detail.endswith("\n\n/w/app"))
        self.assertEqual(len(msgs), 3)  # the orphan became nothing, a result is never a prompt

    def test_odd_tool_ids_do_not_break_loading(self):
        odd = rec("user", message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": ["x"], "content": "a"},
            {"type": "tool_result", "tool_use_id": {"k": 1}, "content": "b"},
            {"type": "tool_result", "content": "c"}]})
        records = [assistant([{"type": "tool_use", "id": ["t"], "name": "Bash", "input": {"command": "ls"}},
                              {"type": "tool_use", "id": {"k": 1}, "name": "Bash", "input": {"command": "pwd"}},
                              tool_use("Bash", {"command": "id"}, "ok")]),
                   odd, tool_result("ok", "fine")]
        msgs, _ = self.load(records)
        self.assertEqual([m.text for m in msgs], ["\u25b8 Bash: ls", "\u25b8 Bash: pwd", "\u25b8 Bash: id"])
        self.assertTrue(msgs[2].detail.endswith("\n\nfine"))
        self.assertEqual(json.loads(msgs[0].detail), {"command": "ls"})  # no stray result joined to it

    def test_a_crlf_result_keeps_its_line_ends(self):
        msgs, _ = self.load([assistant([tool_use("Bash", {"command": "ls"}, "t1")]),
                             tool_result("t1", "line1\r\nline2\r\n")])
        self.assertTrue(msgs[0].detail.endswith("\n\nline1\nline2\n"))
        self.assertNotIn("\ufffd", msgs[0].detail)
        crlf_input = self.load([assistant([tool_use("Write", {"content": "a\r\nb"}, "t2")])])[0][0]
        self.assertNotIn("\ufffd", crlf_input.detail)

    def test_a_call_without_a_result_has_only_its_input(self):
        msgs, _ = self.load([assistant([tool_use("Bash", {"command": "ls"}, "t1")])])
        self.assertEqual(json.loads(msgs[0].detail), {"command": "ls"})

    def test_details_and_texts_are_capped(self):
        big = "x" * 50000
        msgs, _ = self.load([user(big), assistant([tool_use("Write", {"file_path": "/a", "content": big}, "t1")]),
                             tool_result("t1", big)])
        self.assertEqual(len(msgs[0].text), self.sf.MAX_MESSAGE)
        self.assertTrue(msgs[0].text.endswith("…"))
        self.assertEqual(len(msgs[1].detail), self.sf.MAX_DETAIL)
        self.assertEqual(self.sf.MAX_DETAIL, 4000)
        self.assertTrue(msgs[1].detail.endswith("…"))

    def test_text_is_safe_for_the_screen(self):
        bad = "a" + chr(0x1b) + "[2J" + chr(0x202e) + "b" + chr(0xd800) + "\r\nline two"
        msgs, _ = self.load([user(bad), assistant([tool_use("Bash", {"command": "echo " + chr(7) + "x\ny"}, "t1")])])
        self.assertEqual(msgs[0].text, "a�[2J�b�\nline two")
        self.assertEqual(msgs[1].text, "\u25b8 Bash: echo \ufffdx y")
        self.assertNotIn(chr(7), msgs[1].detail)

    def test_a_missing_file_and_a_half_written_line_are_not_errors(self):
        self.assertEqual(self.sf.load_messages(self.cdir / "nope.jsonl"), [])
        msgs, _ = self.load([user("whole")], raw_tail=b'{"type": "user", "mess')
        self.assertEqual([m.text for m in msgs], ["whole"])


def ts_of(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()


class RenderCase(ViewerCase):
    def msg(self, role, text, detail="", ts=None, offset=0):
        return self.sf.Message(offset, role, ts, text, detail)

    def plain(self, lines):
        return [(k, t) for _, k, t in lines]


class RenderTests(RenderCase):
    def test_render_wraps_and_collapses_tools(self):
        ts = ts_of("2026-11-26 17:05")
        msgs = [
            self.msg("user", "one two three four five six seven eight", ts=ts),
            self.msg("claude", "ok\n\nsecond paragraph here", ts=ts),
            self.msg("tool", "▸ Bash: git status", detail="{}\n\nout"),
            self.msg("claude", "Done."),
            self.msg("user", "thanks"),
        ]
        lines = self.sf.render(msgs, 19, set(), False, [], "en")
        self.assertEqual(self.plain(lines), [
            ("head", "You  26/11 17:05"),
            ("text", "one two three four"),
            ("text", "five six seven"),
            ("text", "eight"),
            ("blank", ""),
            ("head", "Claude  26/11 17:05"),
            ("text", "ok"),
            ("blank", ""),
            ("text", "second paragraph"),
            ("text", "here"),
            ("tool", "▸ Bash: git status"),
            ("blank", ""),
            ("text", "Done."),
            ("blank", ""),
            ("head", "You"),
            ("text", "thanks"),
        ])
        self.assertEqual([i for i, _, _ in lines], [0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 3, 3, 4, 4, 4])
        self.assertTrue(all(len(t) <= 19 for _, _, t in lines))

    def test_the_head_is_in_the_language_asked_for(self):
        lines = self.sf.render([self.msg("user", "oi")], 40, set(), False, [], "pt-BR")
        self.assertEqual(lines[0][2], "Voce")

    def test_a_tool_line_stays_one_line_whatever_the_width(self):
        long = "▸ Bash: " + "word " * 30
        lines = self.sf.render([self.msg("tool", long)], 20, set(), False, [], "en")
        self.assertEqual([k for _, k, _ in lines].count("tool"), 1)

    def test_a_tool_before_any_claude_text_sits_under_the_claude_head(self):
        msgs = [self.msg("user", "go"), self.msg("tool", "▸ Bash: ls"), self.msg("agent", "▸ Agent: x")]
        kinds = self.plain(self.sf.render(msgs, 40, set(), False, [], "en"))
        self.assertEqual(kinds, [("head", "You"), ("text", "go"), ("blank", ""), ("head", "Claude"),
                                 ("tool", "▸ Bash: ls"), ("tool", "▸ Agent: x")])

    def test_expanded_tool_shows_detail(self):
        msgs = [self.msg("claude", "hi"), self.msg("tool", "▸ Bash: ls", detail='{\n  "command": "ls"\n}\n\na.py b.py')]
        closed = self.sf.render(msgs, 30, set(), False, [], "en")
        opened = self.sf.render(msgs, 30, {1}, False, [], "en")
        self.assertFalse([l for l in closed if l[1] == "detail"])
        details = [l for l in opened if l[1] == "detail"]
        self.assertEqual([(i, t) for i, _, t in details],
                         [(1, '  {'), (1, '    "command": "ls"'), (1, '  }'), (1, ''), (1, '  a.py b.py')])
        self.assertIn("▾ Bash: ls", [t for _, k, t in opened if k == "tool"])  # an open tool says so
        self.assertEqual(len(opened) - len(closed), len(details))
        # a tool with nothing to show is not marked open
        bare = self.sf.render([self.msg("tool", "▸ Mystery")], 30, {0}, False, [], "en")
        self.assertEqual(self.plain(bare)[-1], ("tool", "▸ Mystery"))

    def test_expanded_detail_wraps_to_the_width(self):
        msgs = [self.msg("tool", "▸ Bash: x", detail="word " * 30)]
        lines = self.sf.render(msgs, 24, {0}, False, [], "en")
        details = [t for _, k, t in lines if k == "detail"]
        self.assertGreater(len(details), 3)
        self.assertTrue(all(len(t) <= 24 for t in details))

    def test_thinking_hidden_by_default(self):
        msgs = [self.msg("user", "q"), self.msg("thinking", "secret plan"), self.msg("claude", "answer")]
        hidden = self.sf.render(msgs, 40, set(), False, [], "en")
        self.assertFalse([l for l in hidden if "secret" in l[2]])
        self.assertEqual([i for i, _, _ in hidden if i == 1], [])
        shown = self.sf.render(msgs, 40, set(), True, [], "en")
        got = [t for _, _, t in shown if "secret" in t]
        self.assertEqual(got, ["thinking: secret plan"])
        self.assertEqual([t for _, k, t in shown if k == "head"], ["You", "Claude"])

    def test_text_that_reaches_the_screen_is_safe(self):
        lines = self.sf.render([self.msg("claude", "a" + chr(0x1b) + "b\r\nc")], 40, set(), False, [], "en")
        self.assertEqual([t for _, k, t in lines if k == "text"], ["a�b", "c"])

    def test_a_long_word_is_broken_and_a_tiny_width_does_not_fail(self):
        lines = self.sf.render([self.msg("user", "x" * 100)], 30, set(), False, [], "en")
        self.assertTrue(all(len(t) <= 30 for _, _, t in lines))
        self.assertTrue(self.sf.render([self.msg("user", "hello world")], 0, set(), False, [], "en"))

    def test_the_time_is_local_and_missing_when_the_message_has_none(self):
        self.assertEqual(self.sf.head_time(None), "")
        self.assertEqual(self.sf.head_time(ts_of("2026-03-04 09:07")), "04/03 09:07")
        self.assertEqual(self.sf.head_time(float("nan")), "")


class MatchTests(RenderCase):
    def test_matches_are_marked_and_found(self):
        on, off = self.sf.HL_ON, self.sf.HL_OFF
        msgs = [self.msg("user", "a integração com o banco"), self.msg("claude", "nada aqui"),
                self.msg("claude", "INTEGRACAO falhou\nmais Integração")]
        lines = self.sf.render(msgs, 60, set(), False, ["integracao"], "en")
        texts = [t for _, _, t in lines]
        self.assertIn("a %sintegração%s com o banco" % (on, off), texts)  # the original letters are kept
        self.assertIn("%sINTEGRACAO%s falhou" % (on, off), texts)
        self.assertIn("mais %sIntegração%s" % (on, off), texts)
        found = self.sf.match_lines(lines, ["integracao"])
        self.assertEqual([lines[n][2].replace(on, "").replace(off, "") for n in found],
                         ["a integração com o banco", "INTEGRACAO falhou", "mais Integração"])

    def test_match_lines_works_on_plain_lines_and_ignores_heads(self):
        lines = [(0, "head", "You"), (0, "text", "Voce viu isso"), (1, "tool", "▸ Bash: git"),
                 (1, "detail", "  you"), (1, "blank", "")]
        self.assertEqual(self.sf.match_lines(lines, ["VOCÊ"]), [1])
        self.assertEqual(self.sf.match_lines(lines, ["git", "you"]), [2, 3])
        self.assertEqual(self.sf.match_lines(lines, []), [])
        self.assertEqual(self.sf.match_lines(lines, [""]), [])

    def test_a_tool_line_and_two_terms_are_marked(self):
        on, off = self.sf.HL_ON, self.sf.HL_OFF
        lines = self.sf.render([self.msg("tool", "▸ Bash: git status")], 40, set(), False, ["GIT", "stat"], "en")
        self.assertEqual(lines[-1][2], "▸ Bash: %sgit%s %sstat%sus" % (on, off, on, off))

    def test_overlapping_terms_make_one_mark(self):
        on, off = self.sf.HL_ON, self.sf.HL_OFF
        lines = self.sf.render([self.msg("user", "banana")], 40, set(), False, ["bana", "nana"], "en")
        self.assertEqual(lines[-1][2], on + "banana" + off)

    def test_a_decomposed_accent_is_marked_whole(self):
        on, off = self.sf.HL_ON, self.sf.HL_OFF
        lines = self.sf.render([self.msg("user", "café ok")], 40, set(), False, ["cafe"], "en")
        self.assertEqual(lines[-1][2], "%scafé%s ok" % (on, off))

    def test_first_line_of_a_message(self):
        msgs = [self.msg("user", "q"), self.msg("claude", "a1"), self.msg("claude", "a2"),
                self.msg("thinking", "t"), self.msg("claude", "a3")]
        lines = self.sf.render(msgs, 40, set(), False, [], "en")
        first = lambda i: lines[self.sf.first_line_of(lines, i)]
        self.assertEqual(first(0)[1:], ("head", "You"))
        self.assertEqual(first(1)[1:], ("head", "Claude"))
        self.assertEqual(first(2)[1:], ("text", "a2"))  # never the blank that separates it
        self.assertEqual(first(3)[1:], first(4)[1:])  # a hidden message points at the next one shown
        self.assertEqual(first(4)[1:], ("text", "a3"))
        self.assertEqual(self.sf.first_line_of(lines, 99), len(lines) - 1)
        self.assertEqual(self.sf.first_line_of([], 0), 0)
