from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from trading import macro


class ICalendarTests(unittest.TestCase):
    def test_bls_ics_timezone_and_source_are_preserved(self):
        body = """BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:test-1\r\nDTSTART;TZID=US-Eastern:20261210T083000\r\nSUMMARY:Consumer Price Index\r\nCATEGORIES:IMPORTANT, BLS\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"""
        events = macro.parse_ics(body, "BLS", "USD", macro.SOURCES["bls_ics"])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["starts_at_utc"], "2026-12-10T13:30:00+00:00")
        self.assertEqual(events[0]["currency"], "USD")
        self.assertEqual(events[0]["priority"], "high (JARVIS heuristic)")
        self.assertEqual(events[0]["source_url"], macro.SOURCES["bls_ics"])
        self.assertFalse(events[0]["date_only"])

    def test_ics_with_unknown_timezone_does_not_invent_utc_time(self):
        body = "BEGIN:VEVENT\nDTSTART;TZID=Unknown/Zone:20261210T083000\nSUMMARY:Release\nEND:VEVENT"
        event = macro.parse_ics(body, "Test", "EUR", "https://example.test/feed")[0]
        self.assertTrue(event["date_only"])
        self.assertEqual(event["starts_at_utc"], "2026-12-10")
        self.assertEqual(event["timezone"], "Unknown/Zone")

    def test_eurostat_ics_filters_to_macro_releases(self):
        body = """BEGIN:VEVENT\nUID:eu-1\nDTSTART:20261210T070000Z\nSUMMARY:Euro area inflation release\nX-CATEGORY:Euro indicator release\nEND:VEVENT\nBEGIN:VEVENT\nUID:eu-2\nDTSTART;VALUE=DATE:20261210\nSUMMARY:New publication on tourism\nX-CATEGORY:Publication\nEND:VEVENT"""
        events = macro.parse_eurostat_ics(body, macro.SOURCES["eurostat_ics"])
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["starts_at_utc"], "2026-12-10T07:00:00+00:00")
        self.assertEqual(event["currency"], "EUR")
        self.assertEqual(event["category"], "Euro indicator release")


class OfficialPageTests(unittest.TestCase):
    def test_fed_meeting_date_remains_date_only(self):
        page = """<h2>2026 FOMC Meetings</h2><b>January</b><p>27-28</p><b>March</b><p>17-18*</p>"""
        rows = macro.parse_fed_calendar(page, macro.SOURCES["fed_calendar"])
        self.assertEqual([row["starts_at_utc"] for row in rows], ["2026-01-28", "2026-03-18"])
        self.assertTrue(all(row["date_only"] for row in rows))
        self.assertTrue(all("time not stated" in row["title"] for row in rows))

    def test_bea_release_index_keeps_only_major_macro_links(self):
        body = """<table><tr><td><a href='/news/2026/gdp-test'>Gross Domestic Product, 3rd Quarter 2026</a></td><td>November 25, 2026</td></tr><tr><td><a href='/news/2026/tourism'>Outdoor Recreation Statistics</a></td><td>November 18, 2026</td></tr></table>"""
        releases = macro.parse_bea_releases(body)
        self.assertEqual(len(releases), 1)
        self.assertEqual(releases[0]["published"], "2026-11-25")
        self.assertTrue(releases[0]["url"].startswith("https://www.bea.gov/news/2026/"))

    def test_bea_article_summary_extracts_fact_bearing_paragraphs(self):
        body = "<h1>Gross Domestic Product</h1><p>Real gross domestic product increased at an annual rate of 4.3 percent in the third quarter.</p><p>Employment was unchanged this paragraph has no key data.</p>"
        summary = macro._bea_article_summary(body, "Gross Domestic Product")
        self.assertIn("increased", summary)
        self.assertIn("4.3 percent", summary)

    def test_bea_schedule_table_converts_explicit_eastern_time_and_keeps_date_only(self):
        page = """<table><tr><th>Year 2026</th><th></th><th>Release</th></tr><tr><td>December 23<br>8:30 AM</td><td>News</td><td>Personal Income and Outlays, November 2026</td></tr><tr><td>December 24</td><td>News</td><td>U.S. data release</td></tr></table>"""
        rows = macro.parse_bea_schedule(page, "https://www.bea.gov/news/schedule")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["starts_at_utc"], "2026-12-23T13:30:00+00:00")
        self.assertFalse(rows[0]["date_only"])
        self.assertEqual(rows[1]["starts_at_utc"], "2026-12-24")
        self.assertTrue(rows[1]["date_only"])

    def test_ecb_calendar_date_title_and_dedupe(self):
        page = """<main><span>17/12/2026</span><p>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</p><span>17/12/2026</span><p>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</p></main>"""
        rows = macro.parse_ecb_calendar(page, macro.SOURCES["ecb_calendar"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["starts_at_utc"], "2026-12-17")
        self.assertTrue(rows[0]["date_only"])
        self.assertEqual(rows[0]["currency"], "EUR")

    def test_snb_calendar_urls_are_discovered_by_year(self):
        body = "<a href='/public/ical/calendar/en/old.ics'>Calendar 2026</a><a href='/public/ical/calendar/en/new.ics'>Calendar 2027</a>"
        links = macro.parse_snb_calendar_links(body, current_year=2026)
        self.assertEqual(links[0]["year"], 2026)
        self.assertEqual(links[1]["year"], 2027)
        self.assertTrue(links[0]["url"].startswith("https://www.snb.ch/"))

    def test_snb_calendar_filters_non_macro_events(self):
        body = "BEGIN:VEVENT\nUID:snb-1\nDTSTART;TZID=Europe/Zurich:20270107T093000\nSUMMARY:Monetary policy assessment\nEND:VEVENT\nBEGIN:VEVENT\nUID:snb-2\nDTSTART;TZID=Europe/Zurich:20270108T090000\nSUMMARY:Speech about museum exhibit\nEND:VEVENT"
        events = macro.parse_snb_ics(body, "https://www.snb.ch/calendar.ics")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["currency"], "CHF")

    def test_rss1_namespaced_items_are_parsed(self):
        body = """<rdf:RDF xmlns:rdf='urn:rdf' xmlns='urn:rss'><channel><title>Official</title></channel><item><title>Policy update</title><link>https://example.org/policy</link><description>Rate unchanged.</description><pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate></item></rdf:RDF>"""
        rows = macro.parse_rss(body, "SNB", "https://example.org/feed")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Policy update")

    def test_rss_links_are_retained_and_xml_text_is_flattened(self):
        rss = """<rss><channel><item><title>Policy notice</title><link>https://www.federalreserve.gov/news.htm</link><pubDate>Tue, 08 Dec 2026 12:00:00 GMT</pubDate><description>&lt;p&gt;Rates update&lt;/p&gt;</description></item></channel></rss>"""
        row = macro.parse_rss(rss, "Fed", macro.SOURCES["fed_rss"])[0]
        self.assertEqual(row["title"], "Policy notice")
        self.assertEqual(row["summary"], "Rates update")
        self.assertIn("2026-12-08", row["published"])
        self.assertEqual(row["url"], "https://www.federalreserve.gov/news.htm")

    def test_unsupported_currency_pair_is_reported_without_scraping_irrelevant_sources(self):
        with patch.object(macro, "_collect") as collect:
            context = macro.get_context("frxNOKSEK")
        collect.assert_not_called()
        self.assertEqual(context["events"], [])
        self.assertIn("NOK, SEK", context["warnings"][0])

    def test_mixed_pair_discloses_partial_currency_coverage(self):
        with patch.object(macro, "_load_cache", return_value={}), \
             patch.object(macro, "_collect", return_value=({}, [])) as collect:
            context = macro.get_context("frxGBPUSD")
        collect.assert_called_once()
        self.assertIn("GBP", context["warnings"][0])

    def test_currency_filtering_excludes_unrelated_synthetic(self):
        self.assertEqual(macro._relevant_currencies("frxEURUSD"), {"EUR", "USD"})
        self.assertEqual(macro._relevant_currencies("R_100"), set())

    @patch("trading.macro._download")
    def test_fresh_cache_prevents_repeated_scrape(self, download):
        now = datetime.now(timezone.utc).timestamp()
        body, cached, age = macro._fetch_cached("fed_rss", {"fed_rss": {"body": "cached", "fetched_at": now}})
        self.assertEqual(body, "cached")
        self.assertTrue(cached)
        self.assertLess(age, macro._CACHE_TTL)
        download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
