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

    def test_a_skill_call_after_work_cuts_there_and_keeps_the_turn(self):
        for skill in ("tweet", "housekeeping:tweet"):
            with self.subTest(skill=skill):
                lines = [prompt("build it"), answer(tool_use("Bash", command="make")), tool_result("ok"),
                         answer(text("Built."), tool_use("Skill", skill=skill)), answer(text("after"))]
                self.assertEqual(tw.filter_records(lines), [Item("U", "build it"), Item("A", "Built.")])

    def test_a_skill_call_that_answers_a_plain_request_drops_that_turn(self):
        lines = [prompt("build it"), answer(text("Built.")), prompt("resume a sessao num tweet"),
                 answer(text("Vou resumir.")), answer(tool_use("Skill", skill="tweet"))]
        self.assertEqual(tw.filter_records(lines), [Item("U", "build it"), Item("A", "Built.")])
        self.assertEqual(tw.filter_records(lines[2:]), [])  # a first-turn request leaves nothing to summarize

    def test_an_invocation_followed_by_real_prompts_cuts_nothing(self):
        lines = [prompt("a"), command("/tweet", ""), answer(text("old tweet")), prompt("b"), answer(text("c"))]
        self.assertEqual(tw.filter_records(lines), [Item("U", "a"), Item("A", "old tweet"), Item("U", "b"), Item("A", "c")])

    def test_a_pasted_prompt_keeps_its_text(self):
        whole = prompt('<pasted_content id="ab12">the spec text</pasted_content id="ab12">')
        mixed = prompt('look at this <pasted_content id="1">x\ny</pasted_content id="1"> please')
        self.assertEqual(tw.filter_records([whole, mixed]), [Item("U", "the spec text"), Item("U", "look at this x y please")])

    def test_a_paste_or_a_typed_prompt_that_starts_with_a_tag_is_kept(self):
        xml = prompt('<pasted_content id="1"><?xml version="1.0"?><a>b</a></pasted_content id="1">')
        html = prompt("<div>why is this centered?</div>")
        self.assertEqual(tw.filter_records([xml, html]),
                         [Item("U", '<?xml version="1.0"?><a>b</a>'), Item("U", "<div>why is this centered?</div>")])

    def test_a_paste_in_slash_command_args_is_unwrapped(self):
        line = command("/foo", '<pasted_content id="9">the log</pasted_content id="9">')
        self.assertEqual(tw.filter_records([line]), [Item("U", "the log")])

    def test_another_plugins_tweet_does_not_cut_by_either_path(self):
        lines = [prompt("a"), answer(tool_use("Skill", skill="social:tweet"), text("posted")),
                 command("/social:tweet", "hello")]
        self.assertEqual(tw.filter_records(lines), [Item("U", "a"), Item("A", "posted"), Item("U", "hello")])

    def test_only_the_last_invocation_cuts(self):
        lines = [prompt("a"), command("/tweet", ""), answer(text("old tweet")), prompt("b"), command("/tweet", "")]
        self.assertEqual(tw.filter_records(lines), [Item("U", "a"), Item("A", "old tweet"), Item("U", "b")])

    def test_another_skill_does_not_cut(self):
        lines = [prompt("a"), answer(tool_use("Skill", skill="handoff"), text("noted"))]
        self.assertEqual(tw.filter_records(lines), [Item("U", "a"), Item("A", "noted")])

    def test_claude_codes_own_notices_are_not_answers(self):
        def synthetic(t, **flags):
            return json.dumps({"type": "assistant", "message": {"role": "assistant", "model": "<synthetic>",
                                                                "content": [text(t)]}, **flags})
        lines = [prompt("go"), synthetic("API Error: Your computer went to sleep mid-response.", isApiErrorMessage=True,
                                         error="server_error"),
                 synthetic("You've hit your 5-hour limit", isApiErrorMessage=True, error="rate_limit"),
                 synthetic("No response requested."), answer(text("done"))]
        self.assertEqual(tw.filter_records(lines), [Item("U", "go"), Item("A", "done")])

    def test_the_interruption_markers_are_not_prompts(self):
        lines = [prompt("[Request interrupted by user]"), prompt("[Request interrupted by user for tool use]"), prompt("go")]
        self.assertEqual(tw.filter_records(lines), [Item("U", "go")])

    def test_whitespace_is_collapsed_and_control_characters_replaced(self):
        self.assertEqual(tw.filter_records([prompt("a\n\n b\x1b[2J‮")]), [Item("U", "a b�[2J�")])

    def test_a_half_written_last_line_and_junk_are_skipped(self):
        lines = [prompt("a"), "not json", "[1, 2]", json.dumps({"type": "user", "message": "str"}), '{"type": "user", "mess']
        self.assertEqual(tw.filter_records(lines), [Item("U", "a")])


def line_len(item):
    return len(f"{item.role}: {item.text}") + 1  # one rendered line and its newline


class CutTest(unittest.TestCase):
    def items(self, n, size=100):
        return [Item("U" if i % 2 == 0 else "A", f"{i:03d}" + "x" * (size - 7)) for i in range(n)]  # 100 chars a line

    def test_under_the_budget_nothing_is_cut(self):
        items = self.items(10)
        self.assertEqual(tw.cut(items, 10_000), (items, [], 0))
        self.assertEqual(tw.render(items), "\n".join(f"{i.role}: {i.text}" for i in items))

    def test_over_the_budget_keeps_the_first_fifth_and_the_last_four_fifths(self):
        items = self.items(100)
        head, tail, n_cut = tw.cut(items, 2_000)
        self.assertTrue(head and tail)
        self.assertLessEqual(sum(map(line_len, head)), 400)
        self.assertLessEqual(sum(map(line_len, tail)), 1_600)
        self.assertEqual(head, items[:len(head)])
        self.assertEqual(tail, items[100 - len(tail):])
        self.assertEqual(len(head) + len(tail) + n_cut, 100)
        out = tw.render(head, tail, n_cut)
        self.assertEqual(out.count(f"[... {n_cut} items cut ...]"), 1)
        self.assertLessEqual(len(out), 2_000 + 40)

    def test_a_single_item_longer_than_the_budget_is_kept_in_the_tail_truncated_to_it(self):
        head, tail, n_cut = tw.cut([Item("U", "y" * 5_000)], 1_000)
        self.assertEqual((head, n_cut), ([], 0))
        self.assertEqual(len(tail), 1)
        self.assertLessEqual(line_len(tail[0]), 800)
        self.assertTrue(tail[0].text.startswith("yyy"))


    def test_a_first_item_longer_than_the_head_share_is_kept_truncated(self):
        items = [Item("U", "goal " + "g" * 5_000)] + self.items(30)
        head, tail, n_cut = tw.cut(items, 2_000)
        self.assertEqual(len(head), 1)
        self.assertTrue(head[0].text.startswith("goal ggg"))
        self.assertLessEqual(line_len(head[0]), 400)
        self.assertEqual(tail, items[len(items) - len(tail):])
        self.assertEqual(1 + len(tail) + n_cut, len(items))

PT = ["Vamos corrigir o bug do login que aparece quando o usuario nao tem senha",
      "Isso esta certo, mas eu acho que a tela ainda precisa de um ajuste para o celular",
      "Pode rodar os testes e depois fazer o commit na branch, por favor, porque eu preciso disso hoje",
      "Sim, pode seguir com essa ideia, e tambem atualize a documentacao em portugues quando terminar"]
EN = ["Let's fix the login bug that shows up when the user has no password",
      "That is right, but I think the screen still needs a tweak for the phone",
      "Please run the tests and then commit on the branch, because I need this today",
      "Yes, go ahead with that idea, and also update the docs in English when you are done"]


class TweetLanguageTest(unittest.TestCase):
    def test_portuguese_prompts_give_pt_BR(self):
        self.assertEqual(tw.tweet_language([Item("U", t) for t in PT]), "pt-BR")

    def test_english_prompts_give_en(self):
        self.assertEqual(tw.tweet_language([Item("U", t) for t in EN]), "en")

    def test_accents_count_as_the_plain_letters(self):
        accented = [t.replace("nao", "não").replace("esta", "está").replace("tambem", "também") for t in PT]
        self.assertEqual(tw.tweet_language([Item("U", t) for t in accented]), "pt-BR")

    def test_mixed_or_short_prompts_give_None(self):
        self.assertIsNone(tw.tweet_language([Item("U", t) for t in PT[:2] + EN[:2]]))
        self.assertIsNone(tw.tweet_language([Item("U", "corrige o bug")]))
        self.assertIsNone(tw.tweet_language([]))

    def test_only_user_prompts_count(self):
        items = [Item("U", t) for t in PT] + [Item("A", " ".join(EN * 5))]
        self.assertEqual(tw.tweet_language(items), "pt-BR")


if __name__ == "__main__":
    unittest.main()
