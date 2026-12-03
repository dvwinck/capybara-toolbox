from datetime import datetime, timedelta, timezone

from helpers import SFCase

ZONE = timezone(timedelta(hours=-3))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def d(y, m, day):
    return datetime(y, m, day, tzinfo=ZONE)


class QueryTests(SFCase):
    def test_words_phrases_filters_and_flags(self):
        q = self.sf.parse_query('cpi "status history" repo:backend is:running has:pr foo:bar', NOW)
        self.assertEqual((q.words, q.phrases), (["cpi", "foo:bar"], ["status history"]))
        self.assertEqual((q.filters, q.flags), ({"repo": "backend"}, {"running", "pr"}))

    def test_a_quoted_filter_value_and_the_other_flags(self):
        q = self.sf.parse_query('branch:"feat/my branch" is:sdk is:other has:ci', NOW)
        self.assertEqual(q.filters, {"branch": "feat/my branch"})
        self.assertEqual((q.words, q.flags), (["is:other", "has:ci"], {"sdk"}))

    def test_an_unbalanced_quote_closes_at_the_end_and_an_empty_filter_is_ignored(self):
        q = self.sf.parse_query('cpi "status hist repo: branch:', NOW)
        self.assertEqual((q.words, q.phrases, q.filters), (["cpi"], ["status hist repo: branch:"], {}))
        q = self.sf.parse_query("repo: branch:  x", NOW)
        self.assertEqual((q.words, q.filters), (["x"], {}))

    def test_a_quoted_date_is_a_phrase_not_a_date(self):
        q = self.sf.parse_query('"@hoje" @hoje', NOW)
        self.assertEqual((q.phrases, q.since), (["@hoje"], d(2026, 12, 2)))

    def test_relative_dates(self):
        self.assertEqual(self.sf.date_range("@hoje", NOW), (d(2026, 12, 2), d(2026, 12, 3)))
        self.assertEqual(self.sf.date_range("@today", NOW), (d(2026, 12, 2), d(2026, 12, 3)))
        self.assertEqual(self.sf.date_range("@yesterday", NOW), (d(2026, 12, 1), d(2026, 12, 2)))
        self.assertEqual(self.sf.date_range("@ontem", NOW), (d(2026, 12, 1), d(2026, 12, 2)))
        self.assertEqual(self.sf.date_range("@7d", NOW), (NOW - timedelta(days=7), NOW))
        self.assertEqual(self.sf.date_range("@2w", NOW), (NOW - timedelta(days=14), NOW))
        self.assertEqual(self.sf.date_range("@2m", NOW), (NOW - timedelta(days=60), NOW))

    def test_months_in_both_languages_resolve_to_the_latest_past_one(self):
        for tok in ("@nov", "@novembro", "@november", "@2026-11", "@NOV"):
            self.assertEqual(self.sf.date_range(tok, NOW), (d(2026, 11, 1), d(2026, 12, 1)), tok)
        self.assertEqual(self.sf.date_range("@dez", NOW), (d(2026, 12, 1), d(2027, 1, 1)))
        self.assertEqual(self.sf.date_range("@set", NOW), (d(2026, 9, 1), d(2026, 10, 1)))
        self.assertEqual(self.sf.date_range("@março", NOW), (d(2026, 3, 1), d(2026, 4, 1)))
        for tok in ("@marco", "@Março", "@march", "@mar"):
            self.assertEqual(self.sf.date_range(tok, NOW), (d(2026, 3, 1), d(2026, 4, 1)), tok)

    def test_a_month_after_this_one_is_last_years(self):
        self.assertEqual(self.sf.date_range("@jan", d(2026, 1, 15)), (d(2026, 1, 1), d(2026, 2, 1)))
        self.assertEqual(self.sf.date_range("@dec", d(2026, 1, 15)), (d(2025, 12, 1), d(2026, 1, 1)))

    def test_every_month_name_in_both_languages(self):
        en = "jan feb mar apr may jun jul aug sep oct nov dec".split()
        pt = "jan fev mar abr mai jun jul ago set out nov dez".split()
        for names in (en, pt):
            for number, name in enumerate(names, 1):
                start = self.sf.date_range("@" + name, datetime(2026, 12, 31, tzinfo=ZONE))[0]
                self.assertEqual(start.month, number, name)

    def test_days_are_day_month_and_ranges_are_inclusive(self):
        self.assertEqual(self.sf.date_range("@26/11", NOW), (d(2026, 11, 26), d(2026, 11, 27)))
        self.assertEqual(self.sf.date_range("@25/12", NOW), (d(2025, 12, 25), d(2025, 12, 26)))
        self.assertEqual(self.sf.date_range("@10/11..20/11", NOW), (d(2026, 11, 10), d(2026, 11, 21)))
        self.assertEqual(self.sf.date_range("@2026-11-26", NOW), (d(2026, 11, 26), d(2026, 11, 27)))
        self.assertEqual(self.sf.date_range("@26/11/2025", NOW), (d(2025, 11, 26), d(2025, 11, 27)))
        self.assertEqual(self.sf.date_range("@2/12", NOW), (d(2026, 12, 2), d(2026, 12, 3)))

    def test_a_day_later_than_today_this_year_is_last_year_and_feb_29_finds_a_leap_year(self):
        self.assertEqual(self.sf.date_range("@3/12", NOW), (d(2025, 12, 3), d(2025, 12, 4)))
        self.assertEqual(self.sf.date_range("@29/02", NOW), (d(2024, 2, 29), d(2024, 3, 1)))

    def test_ranges_mix_months_and_days(self):
        self.assertEqual(self.sf.date_range("@out..nov", NOW), (d(2026, 10, 1), d(2026, 12, 1)))
        self.assertEqual(self.sf.date_range("@2026-10..15/11", NOW), (d(2026, 10, 1), d(2026, 11, 16)))
        self.assertEqual(self.sf.date_range("@10/12..05/01", NOW), (d(2025, 12, 10), d(2026, 1, 6)))
        self.assertEqual(self.sf.date_range("@ontem..hoje", NOW), (d(2026, 12, 1), d(2026, 12, 3)))

    def test_a_range_across_new_year_moves_its_start_back_one_year(self):
        self.assertEqual(self.sf.date_range("@nov..jan", NOW), (d(2025, 11, 1), d(2026, 2, 1)))
        self.assertEqual(self.sf.date_range("@dez..fev", NOW), (d(2025, 12, 1), d(2026, 3, 1)))
        self.assertEqual(self.sf.date_range("@20/12..10/01", NOW), (d(2025, 12, 20), d(2026, 1, 11)))

    def test_a_range_still_backwards_is_not_a_date(self):
        for tok in ("@2026-11..2025-01", "@20/11/2026..10/11/2026", "@2026-11-20..10/11", "@nov..2024-01",
                    "@hoje..ontem", "@20/11..10/11", "@nov..2026-01"):
            self.assertIsNone(self.sf.date_range(tok, NOW), tok)
        q = self.sf.parse_query("cpi @2026-11..2025-01", NOW)
        self.assertEqual((q.since, q.errors), (None, ["not a date: @2026-11..2025-01"]))

    def test_the_later_date_token_wins(self):
        q = self.sf.parse_query("cpi @hoje @nov", NOW)
        self.assertEqual((q.since, q.until), (d(2026, 11, 1), d(2026, 12, 1)))
        q = self.sf.parse_query("@nov @31/02", NOW)
        self.assertEqual((q.since, len(q.errors)), (d(2026, 11, 1), 1))

    def test_a_bad_date_is_reported_and_ignored(self):
        q = self.sf.parse_query("cpi @31/02", NOW)
        self.assertEqual((q.words, q.since, len(q.errors)), (["cpi"], None, 1))
        self.assertEqual(q.errors, [self.sf.say("bad_date", token="@31/02")])

    def test_the_bad_date_message_exists_in_both_languages(self):
        self.assertIn("{token}", self.sf.MSG["en"]["bad_date"])
        self.assertIn("{token}", self.sf.MSG["pt-BR"]["bad_date"])

    def test_the_parser_never_raises_on_hostile_input(self):
        hostile = ['"', '"""', '""', '"" ""', "@", "@@", "@..", "@..@", "@a..b", "@1..2", "@..nov", "@nov..", "@31/02",
                   "@00/00", "@0d", "@0w", "@99999999d", "@99999999999999999999w", "@1000000m", "@9999-12", "@9999-12-31",
                   "@0000-01", "@0001-01-01", "@2026-13", "@2026-02-30", "@٣d", "@d", "@-3d", "@1.5d", "@7d..2w",
                   "repo:", "branch:", 'repo:""', 'branch:"', "is:", "has:", ":", "::", "a:b:c", "\x00", "\x1b[31m @hoje",
                   "@ ", "NEAR(a b) * - ( ' OR", "x" * 100000, "@" + "9" * 5000 + "d", "@" + "n" * 5000]
        for text in hostile:
            for now in (NOW, NOW.replace(tzinfo=None)):
                with self.subTest(text=text[:30], naive=now.tzinfo is None):
                    q = self.sf.parse_query(text, now)
                    self.assertIsInstance(q, self.sf.Query)
