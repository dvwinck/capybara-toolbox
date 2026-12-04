import os
from datetime import datetime, timedelta, timezone

from helpers import SFCase, SID_1, SID_2, SID_3

UTC = timezone.utc
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def at(day, hour, minute, month=11):
    return datetime(2026, month, day, hour, minute, tzinfo=UTC).timestamp()


class WidthTest(SFCase):
    def test_cell_width_of_wide_and_combining(self):
        w = self.sf.cell_width
        self.assertEqual(w("abc"), 3)
        self.assertEqual(w("日本"), 4)  # East Asian wide
        self.assertEqual(w("ＡＢ"), 4)  # full-width
        self.assertEqual(w("é"), 1)  # a combining accent takes no cell
        self.assertEqual(w("ação"), 4)
        self.assertEqual(w(""), 0)

    def test_clip_cuts_by_cells(self):
        clip = self.sf.clip
        self.assertEqual(clip("hello", 10), "hello")
        self.assertEqual(clip("hello world", 8), "hello w…")
        self.assertEqual(clip("日本語です", 7), "日本語…")  # 6 cells + the ellipsis; a wide letter is never split
        self.assertEqual(clip("日本語です", 6), "日本…")  # the third letter would end at cell 7
        self.assertEqual(clip("hello", 1), "…")
        self.assertEqual(clip("hello", 0), "")
        self.assertEqual(clip("a\nb\tc", 10), "a b c")  # a row is one line
        self.assertEqual(clip("x\x1b[31my‮z", 10), "x�[31my�z")  # safe() first

    def test_clip_replaces_what_the_encoding_cannot_draw(self):
        self.assertEqual(self.sf.clip("ação ✝", 10, "ascii"), "a??o ?")
        self.assertEqual(self.sf.clip("ação ✝", 10, "latin-1"), "ação ?")
        self.assertEqual(self.sf.clip("ação ✝ and more", 6, "ascii"), "a??o .")  # the ellipsis itself needs drawing


class ListRowsTest(SFCase):
    def meta(self, sid, title, home, last_ts, **extra):
        base = {"key": "projects/x/%s.jsonl" % sid, "id": sid, "title": title, "home": home, "folder": "-w-x",
                "last_ts": last_ts, "entrypoint": "cli", "continued_in": None, "history_only": False}
        base.update(extra)
        return base

    def hits(self):
        Hit = self.sf.Hit
        return [
            Hit(meta=self.meta(SID_1, "fix login", "/w/app", at(26, 10, 0), entrypoint="sdk-cli"),
                snippet="fix the " + self.sf.HL_ON + "login" + self.sf.HL_OFF + " bug", snippet_role="user",
                match_ts=at(27, 18, 30)),
            Hit(meta=self.meta(SID_2, "other", "/w/app", at(27, 9, 10), continued_in=SID_3)),
            Hit(meta=self.meta(SID_3, "", "/w/gone", at(26, 17, 5))),
        ]

    def rows(self, hits, lang="en", running=None):
        run = {SID_1: self.sf.RunInfo(7, "/w/app", None, "interactive")} if running is None else running
        return self.sf.list_rows(hits, run, NOW, lang, isdir=lambda p: p != "/w/gone")

    def test_day_rows_and_markers(self):
        HL_ON, HL_OFF = self.sf.HL_ON, self.sf.HL_OFF
        self.assertEqual(self.rows(self.hits()), [
            ("day", -1, "Fri 27/11"),
            ("session", 0, "18:30  app  fix login  ● sdk"),  # the day of the matching message, not of the last activity
            ("snippet", 0, "fix the %slogin%s bug" % (HL_ON, HL_OFF)),
            ("session", 1, "09:10  app  other  ↪"),
            ("day", -1, "Thu 26/11"),
            ("session", 2, "17:05  gone  (untitled)  ✝"),
        ])
        self.assertEqual(self.rows(self.hits(), "pt-BR"), [
            ("day", -1, "sex 27/11"),
            ("session", 0, "18:30  app  fix login  ● sdk"),
            ("snippet", 0, "fix the %slogin%s bug" % (HL_ON, HL_OFF)),
            ("session", 1, "09:10  app  other  ↪"),
            ("day", -1, "qui 26/11"),
            ("session", 2, "17:05  gone  (sem titulo)  ✝"),
        ])

    def test_the_day_changes_with_the_date_not_with_the_order(self):
        hits = self.hits()
        rows = self.rows([hits[1], hits[2], hits[0]])  # relevance order: Friday, Thursday, Friday again
        self.assertEqual([r[2] for r in rows if r[0] == "day"], ["Fri 27/11", "Thu 26/11", "Fri 27/11"])

    def test_history_only_hits_and_hits_without_a_time_go_last(self):
        hist = self.sf.Hit(meta=self.meta(SID_3, "from history", "/w/old", at(25, 8, 0), history_only=True))
        nodate = self.sf.Hit(meta=self.meta(SID_2, "timeless", None, None, folder="-w-lost"))
        first = self.hits()[0]
        rows = self.rows([nodate, hist, first], running={})
        self.assertEqual(rows, [
            ("day", -1, "Wed 25/11"),
            ("session", 1, "08:00  old  from history  ⌫"),
            ("day", -1, "Fri 27/11"),
            ("session", 2, "18:30  app  fix login  sdk"),
            ("snippet", 2, "fix the %slogin%s bug" % (self.sf.HL_ON, self.sf.HL_OFF)),
            ("day", -1, "no date"),
            ("session", 0, "--:--  -w-lost  timeless  ✝"),  # no home: the repo is the folder name
        ])
        self.assertEqual(self.rows([nodate], "pt-BR", running={})[0], ("day", -1, "sem data"))

    def test_nothing_shown_is_unsafe_and_the_snippet_keeps_only_our_markers(self):
        evil = "\x1b[2J" + "‮" + "bad\n\ttitle"
        hit = self.sf.Hit(meta=self.meta(SID_1, evil, "/w/" + evil, at(26, 10, 0)),
                          snippet="a\x1b[2J ‮" + self.sf.HL_ON + "hit" + self.sf.HL_OFF + "\nnext   line",
                          snippet_role="claude")
        rows = self.rows([hit], running={})
        for _, _, text in rows:
            plain = text.replace(self.sf.HL_ON, "").replace(self.sf.HL_OFF, "")
            self.assertEqual(plain, self.sf.safe(plain), text)
            self.assertNotIn("\x1b", text)
            self.assertNotIn("‮", text)
            self.assertNotIn("\n", text)
            self.assertNotIn("\t", text)
        self.assertEqual(rows[2][2], "a�[2J �%shit%s next line" % (self.sf.HL_ON, self.sf.HL_OFF))

    def test_a_long_snippet_is_cut_and_never_leaves_a_marker_open(self):
        long = "w" * 400
        hit = self.sf.Hit(meta=self.meta(SID_1, "t", "/w/app", at(26, 10, 0)),
                          snippet="x " + self.sf.HL_ON + long + self.sf.HL_OFF, snippet_role="user")
        text = self.rows([hit], running={})[2][2]
        self.assertTrue(text.startswith("x " + self.sf.HL_ON))
        self.assertEqual(text.count(self.sf.HL_ON), text.count(self.sf.HL_OFF))
        self.assertLessEqual(len(text.replace(self.sf.HL_ON, "").replace(self.sf.HL_OFF, "")), self.sf.MAX_SNIPPET_ROW)

    def test_a_home_the_tool_would_not_resume_never_shows_as_present(self):
        for home in ("relative/dir", "/w/app\x1b", "/w/app\u202e", "/w/a\nb", None):
            with self.subTest(home=home):
                hit = self.sf.Hit(meta=self.meta(SID_1, "t", home, at(26, 10, 0), folder="f"))
                rows = self.sf.list_rows([hit], {}, NOW, "en", isdir=lambda p: True)  # everything "exists"
                self.assertTrue(rows[1][2].endswith("✝"), rows[1][2])

    def test_an_unknown_running_state_is_not_a_marker(self):
        self.assertEqual(self.rows(self.hits()[:1], running={SID_1: None})[1][2], "18:30  app  fix login  sdk")

    def test_the_local_day_follows_the_zone_of_now(self):
        east = timezone(timedelta(hours=9))
        hit = self.sf.Hit(meta=self.meta(SID_1, "t", "/w/app", at(26, 20, 0)))  # 05:00 the next day at +09:00
        rows = self.sf.list_rows([hit], {}, NOW.astimezone(east), "en", isdir=lambda p: True)
        self.assertEqual([r[2] for r in rows], ["Fri 27/11", "05:00  app  t"])


class DetailRowsTest(SFCase):
    def full(self):
        return {
            "key": "projects/-w-app/%s.jsonl" % SID_1, "id": SID_1, "folder": "-w-app", "inner_ids": [SID_2],
            "title": "Fix login", "title_source": "custom", "home": "/w/app", "cwds": ["/w/app", "/w/lib"],
            "branch": "feat/x", "branches": ["main", "feat/x"],
            "first_ts": at(26, 17, 2), "last_ts": at(26, 18, 7), "prompts": 12, "replies": 30, "subagents": 2,
            "version": "2.1.334", "entrypoint": "cli", "permission_mode": "acceptEdits",
            "cost": {"usd": 1.234, "api_ms": 5, "lines_added": 10, "lines_removed": 2, "models": {}},
            "files": ["a.py", "b.py", "c.py"], "prs": ["org/repo#12", "org/repo#13"],
            "artifacts": [{"title": "Plan", "url": "https://x.example/p"}], "continued_in": SID_3,
            "tools": ["Bash", "Edit"], "first_prompt": "fix the login bug", "last_prompt": "ship it",
            "stub": False, "history_only": False,
        }

    def rows(self, meta, run=None, lang="en", isdir=lambda p: True):
        return self.sf.detail_rows(meta, run, NOW, lang, isdir=isdir)

    def test_detail_rows_in_order_and_skip_empty(self):
        run = self.sf.RunInfo(4242, "/w/app", at(26, 18, 0), "interactive")
        self.assertEqual(self.rows(self.full(), run), [
            ("Title", "Fix login (named by you)"),
            ("Id", SID_1),
            ("Inner ids", SID_2),
            ("Running", "yes, pid 4242, interactive, in /w/app, since 2026-11-26 18:00"),
            ("Directory", "/w/app"),
            ("Other directories", "/w/lib"),
            ("Branch", "feat/x"),
            ("Branches", "main, feat/x"),
            ("Period", "2026-11-26 17:02 -> 2026-11-26 18:07 (1h 05m)"),
            ("Prompts", "12"),
            ("Replies", "30"),
            ("Subagents", "2"),
            ("Version", "2.1.334"),
            ("Entrypoint", "cli"),
            ("Permissions", "acceptEdits"),
            ("Cost", "$1.23, +10 -2"),
            ("Files", "3"),
            ("PRs", "org/repo#12, org/repo#13"),
            ("Artifacts", "Plan https://x.example/p"),
            ("Continued in", SID_3),
            ("Tools", "Bash, Edit"),
            ("First prompt", "fix the login bug"),
            ("Last prompt", "ship it"),
        ])
        bare = {"key": "k", "id": SID_2, "title": "", "title_source": "none", "home": None, "cwds": [], "branch": None,
                "branches": [], "inner_ids": [], "first_ts": None, "last_ts": None, "prompts": 0, "replies": 0,
                "subagents": 0, "version": None, "entrypoint": None, "permission_mode": None, "cost": None,
                "files": [], "prs": [], "artifacts": [], "continued_in": None, "tools": [], "first_prompt": None,
                "last_prompt": None, "stub": True, "history_only": False}
        self.assertEqual(self.rows(bare), [("Title", "(untitled)"), ("Id", SID_2), ("Running", "no")])

    def test_a_gone_directory_and_the_other_language(self):
        rows = dict(self.rows(self.full(), None, "pt-BR", isdir=lambda p: p != "/w/app"))
        self.assertEqual(rows["Diretorio"], "/w/app (nao existe mais)")
        self.assertEqual(rows["Titulo"], "Fix login (nome dado por voce)")
        self.assertEqual(rows["Periodo"], "2026-11-26 17:02 -> 2026-11-26 18:07 (1h 05m)")
        self.assertEqual(rows["Ativa"], "nao")

    def test_running_is_yes_no_or_unknown(self):
        sf = self.sf
        run = sf.RunInfo(4242, "/w/app", None, "interactive")
        for given, en, pt in ((run, "yes, pid 4242, interactive, in /w/app", "sim, pid 4242, interactive, em /w/app"),
                              (None, "no", "nao"), (sf.RUNNING_UNKNOWN, "unknown", "desconhecido")):
            with self.subTest(given=given):
                self.assertEqual(dict(self.rows(self.full(), given))["Running"], en)
                self.assertEqual(dict(self.rows(self.full(), given, "pt-BR"))["Ativa"], pt)

    def test_gone_follows_the_rule_that_resume_uses(self):
        for home in ("relative/dir", "/w/app\x1b", "/w/a\nb"):
            with self.subTest(home=home):
                value = dict(self.rows(dict(self.full(), home=home), isdir=lambda p: True))["Directory"]
                self.assertTrue(value.endswith("(gone)"), value)
        self.assertEqual(dict(self.rows(self.full()))["Directory"], "/w/app")

    def test_durations(self):
        def period(seconds):
            meta = dict(self.full(), first_ts=at(1, 10, 0), last_ts=at(1, 10, 0) + seconds)
            return dict(self.rows(meta))["Period"].split("(")[-1]
        self.assertEqual(period(0), "0m)")
        self.assertEqual(period(59 * 60), "59m)")
        self.assertEqual(period(3 * 3600), "3h 00m)")
        self.assertEqual(period(2 * 86400 + 5 * 3600), "2d 5h)")

    def test_one_end_of_the_period_alone(self):
        meta = dict(self.full(), first_ts=None)
        self.assertEqual(dict(self.rows(meta))["Period"], "2026-11-26 18:07")

    def test_every_value_is_safe_and_long_prompts_are_capped(self):
        evil = "\x1b[31m" + "‮" + "x"
        meta = dict(self.full(), title=evil, branch=evil, home="/w/" + evil, cwds=["/w/" + evil, "/w/o\ni"],
                    first_prompt="p" * 5000, last_prompt="q\n" * 5000, files=[evil], tools=[evil],
                    prs=[evil], artifacts=[{"title": evil, "url": "https://x/" + evil}], version=evil)
        run = self.sf.RunInfo(1, "/w/" + evil + "\n", None, evil)
        rows = self.rows(meta, run, isdir=lambda p: False)
        for label, value in rows:
            for text in (label, value):
                self.assertEqual(text, self.sf.safe(text), text)
                self.assertNotIn("\n", text)
                self.assertNotIn("\x1b", text)
        sizes = dict(rows)
        self.assertLessEqual(len(sizes["First prompt"]), self.sf.MAX_DETAIL_VALUE)
        self.assertTrue(sizes["First prompt"].endswith("…"))
        self.assertLessEqual(len(sizes["Last prompt"]), self.sf.MAX_DETAIL_VALUE)

    def test_the_legend_names_every_marker_in_both_languages(self):
        for lang in ("en", "pt-BR"):
            for _, marker, msg_id in self.sf.MARKERS:
                self.assertIn(msg_id, self.sf.MSG[lang])
                self.assertTrue(marker)


class MarkedPartsTest(SFCase):
    def test_the_markers_become_parts_and_never_reach_clip(self):
        sf = self.sf
        text = "the " + sf.HL_ON + "cpi" + sf.HL_OFF + " returns"
        self.assertEqual(sf.marked_parts(text, 80), [("the ", False), ("cpi", True), (" returns", False)])
        joined = "".join(part for part, _ in sf.marked_parts(text, 80))
        self.assertNotIn("\ufffd", joined)

    def test_the_parts_fit_the_width_and_the_cut_one_ends_with_an_ellipsis(self):
        sf = self.sf
        text = "ab" + sf.HL_ON + "cdefgh" + sf.HL_OFF + "ij"
        parts = sf.marked_parts(text, 5)
        self.assertEqual(parts, [("ab", False), ("cd" + sf.ELLIPSIS, True)])
        self.assertEqual(sum(sf.cell_width(p) for p, _ in parts), 5)
        self.assertEqual(sf.marked_parts(text, 0), [])

    def test_the_encoding_is_honoured_in_every_part(self):
        sf = self.sf
        parts = sf.marked_parts("a\u00e7" + sf.HL_ON + "\u00e3o" + sf.HL_OFF, 10, encoding="ascii")
        self.assertEqual(parts, [("a?", False), ("?o", True)])

    def test_tail_fit_keeps_the_end_of_a_long_line(self):
        sf = self.sf
        self.assertEqual(sf.tail_fit("abcdef", 4), "cdef")
        self.assertEqual(sf.tail_fit("ab", 4), "ab")
        self.assertEqual(sf.tail_fit("x\u00e7", 4, encoding="ascii"), "x?")


NOTE_PT = """# Handoff - 2026-11-26 17:05 - feat/x

| Metainfo da sessao | |
|---|---|
| Modelo | Claude Opus 5.5 |
| Status | Pronto \\| falta o merge |
| Gravada em | 2026-11-26 17:05 |

## Estado do git

- Branch: feat/x, ponta abc1234

## O que foi feito
- Corrigi o login em `file:app/login.py` com o commit `commit:abc1234`.
- Testes novos
  em duas linhas.

Um paragrafo solto.

## Proximos passos
1. Fazer o merge.

<!-- handoff:data {"schema":1,"meta":[["Modelo","Claude Opus 5.5"],["Status","Pronto | falta o merge"]]} -->
"""

NOTE_EN = """# Handoff - 2026-11-27 09:00 - main

| Session metainfo | |
|---|---|
| Status | Done. |

### What was done
1. First thing.
2) **Second:** `thing`.
"""


class HandoffSummaryTest(SFCase):
    def test_status_and_what_was_done_of_a_pt_br_note(self):
        self.assertEqual(self.sf.handoff_summary(NOTE_PT), {
            "status": "Pronto | falta o merge",
            "done": ["Corrigi o login em app/login.py com o commit abc1234.", "Testes novos em duas linhas.",
                     "Um paragrafo solto."],
            "done_more": 0})

    def test_an_english_note_without_a_data_block_uses_the_header_table(self):
        self.assertEqual(self.sf.handoff_summary(NOTE_EN),
                         {"status": "Done.", "done": ["First thing.", "Second: thing."], "done_more": 0})

    def test_the_table_row_is_unescaped_when_the_data_block_is_damaged(self):
        text = NOTE_PT.replace('"schema":1', '"schema":')
        self.assertEqual(self.sf.handoff_summary(text)["status"], "Pronto | falta o merge")

    def test_a_note_without_the_section_or_status(self):
        self.assertEqual(self.sf.handoff_summary("# Handoff\n\n## Next steps\n- x\n"),
                         {"status": None, "done": [], "done_more": 0})

    def test_items_are_capped_safe_and_one_line(self):
        sf = self.sf
        items = "".join("- item %d \x1b[31m‮\n" % i for i in range(sf.MAX_HANDOFF_ITEMS + 3))
        summary = sf.handoff_summary("## What was done\n" + items + "- " + "w" * 5000 + "\n")
        self.assertEqual(len(summary["done"]), sf.MAX_HANDOFF_ITEMS)
        self.assertEqual(summary["done_more"], 4)
        for text in summary["done"]:
            self.assertEqual(text, sf.safe(text))
        self.assertEqual(summary["done"][0], "item 0 �[31m�")


class HandoffInfoTest(SFCase):
    def test_the_newest_readable_note_with_the_count_of_the_others(self):
        texts = {"/r/.handoff/2026-11-26-170500_a.md": NOTE_PT, "/r/.handoff/2026-11-26-170500-2_a.md": NOTE_EN}
        paths = list(texts) + ["/r/.handoff/2026-11-27-080000.md"]  # the newest, deleted
        info = self.sf.handoff_info(paths, read=texts.get)
        self.assertEqual((info["name"], info["older"], info["gone"], info["status"]),
                         ("2026-11-26-170500-2_a.md", 2, False, "Done."))

    def test_no_note_and_every_note_gone(self):
        sf = self.sf
        self.assertIsNone(sf.handoff_info([]))
        self.assertIsNone(sf.handoff_info(None))
        info = sf.handoff_info(["/r/.handoff/2026-11-26-170500.md", "/r/.handoff/2026-11-27-080000.md"],
                               read=lambda p: None)
        self.assertEqual(info, {"name": "2026-11-27-080000.md", "older": 1, "gone": True, "status": None, "done": [],
                                "done_more": 0})

    def test_read_handoff_reads_only_a_regular_file_that_is_not_too_big(self):
        sf = self.sf
        folder = self.cdir / "notes"
        folder.mkdir()
        note = folder / "2026-11-26-170500.md"
        note.write_text("ação\n", encoding="utf-8")
        self.assertEqual(sf.read_handoff(str(note)), "ação\n")
        self.assertIsNone(sf.read_handoff(str(folder)))
        self.assertIsNone(sf.read_handoff(str(folder / "missing.md")))
        self.assertIsNone(sf.read_handoff("bad\x00path"))
        big = folder / "2026-11-26-170501.md"
        big.write_bytes(b"x" * (sf.MAX_HANDOFF_BYTES + 1))
        self.assertIsNone(sf.read_handoff(str(big)))
        if hasattr(os, "mkfifo"):
            fifo = folder / "2026-11-26-170502.md"
            os.mkfifo(str(fifo))
            self.assertIsNone(sf.read_handoff(str(fifo)))  # returns at once: a FIFO is never waited on


class HandoffRowsTest(SFCase):
    full = DetailRowsTest.full

    def test_the_note_status_and_what_was_done_follow_the_period(self):
        info = {"name": "2026-11-26-170500_fix.md", "older": 1, "gone": False, "status": "Ready",
                "done": ["one", "two"], "done_more": 3}
        rows = self.sf.detail_rows(self.full(), None, NOW, "en", isdir=lambda p: True, handoff=info)
        start = [label for label, _ in rows].index("Period") + 1
        self.assertEqual(rows[start:start + 5], [
            ("Handoff", "2026-11-26-170500_fix.md (1 older)"), ("Status", "Ready"), ("Done", "one"), ("", "two"),
            ("", "and 3 more")])
        self.assertEqual(rows[start + 5][0], "Prompts")

    def test_a_gone_note_in_portuguese(self):
        info = {"name": "2026-11-26-170500.md", "older": 0, "gone": True, "status": None, "done": [], "done_more": 0}
        rows = self.sf.detail_rows(self.full(), None, NOW, "pt-BR", isdir=lambda p: True, handoff=info)
        self.assertIn(("Handoff", "2026-11-26-170500.md (nao existe mais)"), rows)
        self.assertNotIn("Status", dict(rows))
        info.update(gone=False, older=2, status="Pronto", done=["a"])
        rows = self.sf.detail_rows(self.full(), None, NOW, "pt-BR", isdir=lambda p: True, handoff=info)
        self.assertIn(("Handoff", "2026-11-26-170500.md (mais 2 antigas)"), rows)
        self.assertIn(("Feito", "a"), rows)
