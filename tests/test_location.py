from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

from core.location import approximate_city_from_ip
from actions import weather_report


class LocationConsentTests(unittest.TestCase):
    def test_approximate_location_returns_only_city_label(self):
        payload = json.dumps({
            "city": "Asaba", "region": "Delta", "country_name": "Nigeria",
            "country_code": "NG", "ip": "203.0.113.5", "latitude": 6.2,
        }).encode()

        class Response(io.BytesIO):
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                self.close()

        with patch("urllib.request.urlopen", return_value=Response(payload)) as fetch:
            self.assertEqual(approximate_city_from_ip(), "Asaba, Delta, Nigeria")
            request = fetch.call_args.args[0]
            self.assertEqual(request.full_url, "https://ipapi.co/json/")
        self.assertNotIn("203.0.113.5", approximate_city_from_ip.__doc__ or "")

    def test_no_city_and_no_consent_never_calls_location_or_weather_provider(self):
        class Player:
            def request_location_consent(self):
                return False
        with patch.object(weather_report, "_remembered_city", return_value=""), \
             patch("core.location.approximate_city_from_ip") as lookup, \
             patch.object(weather_report, "facts_for") as facts:
            result = weather_report.weather_action(
                {"use_current_location": True}, player=Player())
        lookup.assert_not_called()
        facts.assert_not_called()
        self.assertIn("status=ask", result)

    def test_location_derived_city_is_not_saved_as_home_or_last_weather_city(self):
        class Player:
            def request_location_consent(self):
                return True
            def write_log(self, _text):
                pass
        with patch.object(weather_report, "_remembered_city", return_value=""), \
             patch("core.location.approximate_city_from_ip", return_value="Asaba, Delta, Nigeria"), \
             patch.object(weather_report, "facts_for", return_value="Weather fixture."), \
             patch.object(weather_report, "remember_asked") as remember, \
             patch("memory.memory_manager.load_memory", return_value={}):
            result = weather_report.weather_action(
                {"use_current_location": True}, player=Player(), session_memory=object())
        self.assertEqual(result, "Weather fixture.")
        remember.assert_not_called()


if __name__ == "__main__":
    unittest.main()
