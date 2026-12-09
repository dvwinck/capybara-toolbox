import json
import unittest

from helpers import load_tweet

tw = load_tweet()
Item = tw.Item


def prompt(text, **flags):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}, **flags})


def answer(*blocks, **flags):
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}, **flags})


def text(t):
    return {"type": "text", "text": t}


def tool_use(name, **inp):
    return {"type": "tool_use", "id": "t1", "name": name, "input": inp}


def tool_result(t):
    return json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": t}]}})


def command(name, args):
    return prompt(f"<command-message>{name.lstrip('/')}</command-message>\n<command-name>{name}</command-name>\n<command-args>{args}</command-args>")


class FilterTest(unittest.TestCase):
    def test_keeps_prompts_and_answer_text_only(self):
        lines = [prompt("fix the bug"),
                 answer({"type": "thinking", "thinking": "hmm"}, text("Fixed it."), tool_use("Bash", command="ls")),
                 tool_result("a.py b.py")]
        self.assertEqual(tw.filter_records(lines), [Item("U", "fix the bug"), Item("A", "Fixed it.")])

    def test_a_list_content_prompt_keeps_its_text_blocks(self):
        line = json.dumps({"type": "user", "message": {"content": [text("one"), {"type": "image", "source": {}}, text("two")]}})
        self.assertEqual(tw.filter_records([line]), [Item("U", "one two")])

    def test_drops_meta_sidechain_and_compact_summary(self):
        for flag in ("isMeta", "isSidechain", "isCompactSummary"):
            with self.subTest(flag=flag):
                self.assertEqual(tw.filter_records([prompt("x", **{flag: True}), answer(text("y"), **{flag: True})]), [])

    def test_a_slash_command_keeps_only_its_args(self):
        self.assertEqual(tw.filter_records([command("/foo", "do the thing")]), [Item("U", "do the thing")])
        self.assertEqual(tw.filter_records([command("/foo", "")]), [])

    def test_other_text_starting_with_a_tag_is_dropped(self):
        self.assertEqual(tw.filter_records([prompt("<local-command-stdout>done</local-command-stdout>")]), [])

    def test_the_tweet_invocation_and_what_follows_are_dropped(self):
        before = [prompt("build it"), answer(text("Built."))]
        for name in ("/tweet", "/housekeeping:tweet"):
            with self.subTest(name=name):
                lines = before + [command(name, ""), answer(tool_use("Bash", command="python3 tweet.py"))]
                self.assertEqual(tw.filter_records(lines), [Item("U", "build it"), Item("A", "Built.")])

    def test_a_skill_call_without_a_prompt_cuts_there_too(self):
        for skill in ("tweet", "housekeeping:tweet"):
            with self.subTest(skill=skill):
                lines = [prompt("build it"), answer(text("Built."), tool_use("Skill", skill=skill)), answer(text("after"))]
                self.assertEqual(tw.filter_records(lines), [Item("U", "build it"), Item("A", "Built.")])

    def test_only_the_last_invocation_cuts(self):
        lines = [prompt("a"), command("/tweet", ""), answer(text("old tweet")), prompt("b"), command("/tweet", "")]
        self.assertEqual(tw.filter_records(lines), [Item("U", "a"), Item("A", "old tweet"), Item("U", "b")])

    def test_another_skill_does_not_cut(self):
        lines = [prompt("a"), answer(tool_use("Skill", skill="handoff"), text("noted"))]
        self.assertEqual(tw.filter_records(lines), [Item("U", "a"), Item("A", "noted")])

    def test_whitespace_is_collapsed_and_control_characters_replaced(self):
        self.assertEqual(tw.filter_records([prompt("a\n\n b\x1b[2J‮")]), [Item("U", "a b�[2J�")])

    def test_a_half_written_last_line_and_junk_are_skipped(self):
        lines = [prompt("a"), "not json", "[1, 2]", json.dumps({"type": "user", "message": "str"}), '{"type": "user", "mess']
        self.assertEqual(tw.filter_records(lines), [Item("U", "a")])


if __name__ == "__main__":
    unittest.main()
