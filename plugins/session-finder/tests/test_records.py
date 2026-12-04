import json

from helpers import SFCase, SID_1, assistant, folder_for, tool_result, tool_use, user, write_session


class RecordTests(SFCase):
    def test_parse_ts_accepts_iso_z_offset_and_epoch_ms(self):
        sf = self.sf
        self.assertEqual(sf.parse_ts("2026-11-26T17:02:00.000Z"), 1795712520.0)
        self.assertEqual(sf.parse_ts("2026-11-26T14:02:00-03:00"), 1795712520.0)
        self.assertEqual(sf.parse_ts(1795712520000), 1795712520.0)
        self.assertEqual(sf.parse_ts("1795712520000"), 1795712520.0)
        self.assertIsNone(sf.parse_ts("yesterday"))
        self.assertIsNone(sf.parse_ts(None))

    def test_parse_ts_rejects_non_finite_and_absurd_values(self):
        sf = self.sf
        for bad in (float("nan"), float("inf"), float("-inf"), 1e300, -5, "-5", "9" * 30, 4e12 + 1):
            self.assertIsNone(sf.parse_ts(bad), bad)
        self.assertIsNone(sf.parse_ts("9999-12-31T23:59:59Z"))  # beyond 4e9 seconds (year 2096)
        self.assertEqual(sf.parse_ts(0), 0.0)
        self.assertEqual(sf.parse_ts(4e12), 4e9)

    def test_iter_records_yields_offsets_and_skips_garbage(self):
        good = [user("one"), user("two"), user("three")]
        path = write_session(self.cdir, folder_for("/w/app"), SID_1, good[:1])
        with path.open("ab") as fh:
            fh.write(b"{this is not json\n")
            fh.write(b'["a", "json", "array"]\n')
            fh.write(b'{"type": "user", "x": "\xff\xfe broken utf-8"}\n')
        with path.open("ab") as fh:
            for r in good[1:]:
                fh.write(json.dumps(r).encode() + b"\n")
        got = list(self.sf.iter_records(path))
        texts = [r["message"]["content"] for _, _, r in got if "message" in r]
        self.assertEqual(texts, ["one", "two", "three"])
        self.assertEqual(len(got), 4)  # the broken-UTF-8 line is a dict too, decoded with replacement
        starts = [a for a, _, _ in got]
        ends = [b for _, b, _ in got]
        self.assertEqual(starts, sorted(set(starts)))
        self.assertTrue(all(a < b for a, b, _ in got))
        self.assertEqual(ends[-1], path.stat().st_size)

    def test_incomplete_last_line_is_left_for_later(self):
        tail = b'{"type":"user"'
        path = write_session(self.cdir, folder_for("/w/app"), SID_1, [user("a"), user("b")], raw_tail=tail)
        got = list(self.sf.iter_records(path))
        self.assertEqual(len(got), 2)
        self.assertEqual(got[-1][1], path.stat().st_size - len(tail))

    def test_start_offset_resumes_after_the_given_byte(self):
        path = write_session(self.cdir, folder_for("/w/app"), SID_1, [user("a"), user("b"), user("c")])
        got = list(self.sf.iter_records(path))
        resumed = list(self.sf.iter_records(path, start=got[0][1]))
        self.assertEqual(resumed, got[1:])
        self.assertEqual(list(self.sf.iter_records(path, start=got[-1][1])), [])

    def test_prompt_text_keeps_only_real_prompts(self):
        sf = self.sf
        self.assertEqual(sf.prompt_text(user("fix the bug")), "fix the bug")
        listed = user("x")
        listed["message"]["content"] = [{"type": "text", "text": "from a list"}]
        self.assertEqual(sf.prompt_text(listed), "from a list")
        self.assertIsNone(sf.prompt_text(user("meta", isMeta=True)))
        self.assertIsNone(sf.prompt_text(user("side", isSidechain=True)))
        self.assertIsNone(sf.prompt_text(user("<command-name>/x</command-name>")))
        self.assertIsNone(sf.prompt_text(user("   ")))
        self.assertIsNone(sf.prompt_text(tool_result("t1", "output")))
        self.assertIsNone(sf.prompt_text(assistant("hello")))

    def test_content_blocks_normalises_content(self):
        sf = self.sf
        self.assertEqual(sf.content_blocks(user("hi")), [{"type": "text", "text": "hi"}])
        mixed = assistant([{"type": "text", "text": "a"}, tool_use("Bash", {"command": "ls"}, "t1")])
        mixed["message"]["content"].append("stray")
        self.assertEqual([b["type"] for b in sf.content_blocks(mixed)], ["text", "tool_use"])
        self.assertEqual(sf.content_blocks({"type": "summary"}), [])
        self.assertEqual(sf.content_blocks({"message": "not a dict"}), [])

    def test_safe_replaces_controls_and_bidi_but_keeps_newlines(self):
        s = "a" + "\x1b" + "[31m" + "‮" + "b\nc\td"
        self.assertEqual(self.sf.safe(s), "a�[31m�b\nc\td")
        self.assertEqual(self.sf.safe("\x85\x9b⁦‏‎"), "�" * 5)

    def test_safe_replaces_lone_surrogates(self):
        # json.loads turns the escape JSON.stringify writes for a cut surrogate pair into a lone surrogate
        text = json.loads('"a\\ud800b\\udc00c"')
        self.assertEqual(self.sf.safe(text), "a�b�c")
        self.assertEqual(self.sf.clean_text(text, 10).encode("utf-8"), "a�b�c".encode("utf-8"))
        self.assertEqual(self.sf.safe("pair \U0001F600 kept"), "pair \U0001F600 kept")

    def test_clean_text_collapses_and_caps(self):
        self.assertEqual(self.sf.clean_text("a \n\n b" + "x" * 100, 10), "a bxxxxxx…")
        self.assertEqual(self.sf.clean_text("short", 10), "short")
