import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from actions.weather_report import facts_for
from core import weather_alerts


_CAP = b'''<?xml version="1.0"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>sample-1</identifier><sent>2026-12-08T10:00:00Z</sent>
  <status>Actual</status><msgType>Alert</msgType><scope>Public</scope>
  <info><category>Met</category><event>Heavy rain</event><headline>Heavy rain warning</headline>
    <description>Heavy rain expected around Asaba.</description><instruction>Stay indoors.</instruction>
    <severity>Severe</severity><urgency>Immediate</urgency>
    <effective>2026-12-08T10:00:00Z</effective><expires>2026-12-09T10:00:00Z</expires>
    <area><areaDesc>Delta State</areaDesc></area>
  </info>
</alert>'''


# The fixture alert is live between 10:00 on 8 December and 10:00 on 9 December.
_NOW = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)


class WeatherAlertTests(unittest.TestCase):
    def setUp(self):
        with weather_alerts._CACHE_LOCK:
            weather_alerts._CACHE = None
        # An alert whose `expires` has passed is correctly dropped, so these
        # tests must not depend on which day they happen to run on.
        clock = patch("core.weather_alerts._now", return_value=_NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def test_non_nigerian_country_is_explicitly_unsupported(self):
        result = weather_alerts.get_weather_alerts("GH", "Accra")
        self.assertEqual(result["status"], "unsupported")

    @patch("core.weather_alerts._fetch_feed", return_value=_CAP)
    def test_active_cap_alert_matches_region_and_is_returned(self, _fetch):
        result = weather_alerts.get_weather_alerts("NG", "Asaba", "Delta State")
        self.assertEqual(result["status"], "active")
        self.assertEqual(result["alerts"][0]["severity"], "Severe")
        self.assertIn("Stay indoors", result["alerts"][0]["instruction"])

    @patch("core.weather_alerts._fetch_feed", return_value=_CAP)
    def test_active_but_unmatched_alert_is_not_reported_as_all_clear(self, _fetch):
        result = weather_alerts.get_weather_alerts("NG", "Lagos", "Lagos State")
        self.assertEqual(result["status"], "no_matching_alerts")
        self.assertIn("not proof", result["message"])

    @patch("core.weather_alerts._now",
           return_value=datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc))
    @patch("core.weather_alerts._fetch_feed", return_value=_CAP)
    def test_an_expired_alert_is_dropped_rather_than_reported(self, _fetch, _now):
        """The expiry rule must still hold once the fixture's date has passed."""
        result = weather_alerts.get_weather_alerts("NG", "Asaba", "Delta State")
        self.assertEqual(result["status"], "none_listed")
        self.assertIn("not a guarantee", result["message"])

    @patch("core.weather_alerts._fetch_feed", return_value=b"<rss><channel><item><title>Flood advisory</title><link>https://cap-sources.s3.amazonaws.com/advisory.xml</link><description>Delta State</description></item></channel></rss>")
    @patch("core.weather_alerts._linked_cap", return_value=[])
    def test_rss_only_items_are_unverified_not_active(self, _linked, _fetch):
        result = weather_alerts.get_weather_alerts("NG", "Asaba", "Delta State")
        self.assertEqual(result["status"], "unverified_items")
        self.assertEqual(result["alerts"], [])

    @patch("core.weather_alerts._fetch_feed", return_value=b"<rss><channel/></rss>")
    def test_reachable_empty_feed_warns_that_this_is_not_a_guarantee(self, _fetch):
        result = weather_alerts.get_weather_alerts("NG", "Asaba", "Delta")
        self.assertEqual(result["status"], "none_listed")
        self.assertIn("not a guarantee", result["message"])

    @patch("core.weather_alerts._fetch_feed", side_effect=TimeoutError)
    def test_feed_failure_is_unknown(self, _fetch):
        self.assertEqual(weather_alerts.get_weather_alerts("NG")["status"], "unknown")

    def test_linked_cap_fetch_rejects_non_allowlisted_hosts(self):
        with patch("core.weather_alerts.urllib.request.urlopen") as fetch:
            self.assertEqual(weather_alerts._linked_cap("https://example.com/a.xml"), [])
            fetch.assert_not_called()

    def test_linked_cap_redirects_cannot_leave_the_allowlisted_host(self):
        handler = weather_alerts._AllowlistedRedirectHandler()
        redirected = handler.redirect_request(None, None, 302, "Found", {}, "https://example.com/redirect")
        self.assertIsNone(redirected)

    @patch("core.weather_alerts.get_weather_alerts", return_value={
        "status": "unknown", "source": "NiMet", "alerts": [],
        "message": "Feed could not be checked."})
    @patch("core.cloud.forecast_days", return_value={
        "place": "Asaba, Delta", "country_code": "NG", "state": "Delta State",
        "source": "MET Norway", "now": {"symbol": "Cloudy", "temp_c": 28,
        "feels_c": 30, "humidity": 70, "wind_kmh": 8, "rain_mm_next_hour": 0},
        "daily": []})
    def test_user_weather_report_includes_alert_integration_status(self, _forecast, _alerts):
        result = facts_for("Asaba")
        self.assertIn("STATUS: unknown", result)
        self.assertIn("Feed could not be checked", result)
        self.assertIn("not proof that no hazard exists", result)


if __name__ == "__main__":
    unittest.main()
