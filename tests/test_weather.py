import json
import unittest
from datetime import date

from winterbeelden.models import ForecastDay
from winterbeelden.weather import (
    ForecastCache,
    forecast_url,
    icon_for_code,
    icon_path,
    parse_forecast,
    weekday_abbreviation,
)


class _Body:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    def read(self) -> bytes:
        if isinstance(self._payload, bytes):
            return self._payload
        return json.dumps(self._payload).encode()

    def __enter__(self) -> "_Body":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _payload() -> dict[str, object]:
    return {
        "daily": {
            "time": ["2026-11-28", "2026-11-29", "2026-11-30"],
            "weather_code": [71, 2, 95],
            "temperature_2m_min": [-8.2, -5.5, 0.4],
            "temperature_2m_max": [-1.6, 1.5, 3.2],
        }
    }


class WeatherTests(unittest.TestCase):
    def test_weekday_abbreviations_wrap_from_saturday_to_monday(self) -> None:
        self.assertEqual(weekday_abbreviation(date(2026, 11, 28)), "za")
        self.assertEqual(weekday_abbreviation(date(2026, 11, 29)), "zo")
        self.assertEqual(weekday_abbreviation(date(2026, 11, 30)), "ma")
        self.assertEqual(
            [weekday_abbreviation(date(2026, 11, day)) for day in (28, 29, 30)],
            ["za", "zo", "ma"],
        )

    def test_weather_codes_map_to_icon_names(self) -> None:
        groups = {
            0: "clear",
            1: "clear",
            2: "partly-cloudy",
            3: "overcast",
            45: "fog",
            48: "fog",
            51: "drizzle",
            57: "drizzle",
            61: "rain",
            67: "rain",
            71: "snow",
            77: "snow",
            80: "showers",
            82: "showers",
            85: "snow-showers",
            86: "snow-showers",
            95: "thunderstorm",
            99: "thunderstorm",
            4: "overcast",
            50: "overcast",
            100: "overcast",
        }
        for code, name in groups.items():
            with self.subTest(code=code):
                self.assertEqual(icon_for_code(code), name)
                self.assertTrue(icon_path(name).is_file(), name)

    def test_fake_response_becomes_three_rounded_days(self) -> None:
        calls: list[tuple[str, float]] = []

        def opener(request, timeout):
            calls.append((request.full_url, timeout))
            return _Body(_payload())

        days = ForecastCache(opener).lookup(45.298, 6.58, 3200)

        self.assertEqual(
            days,
            (
                ForecastDay("za", "snow", -8, -2),
                ForecastDay("zo", "partly-cloudy", -6, 2),
                ForecastDay("ma", "thunderstorm", 0, 3),
            ),
        )
        self.assertEqual(len(calls), 1)
        url, timeout = calls[0]
        self.assertEqual(timeout, 10)
        self.assertIn("latitude=45.298", url)
        self.assertIn("longitude=6.58", url)
        self.assertIn("elevation=3200", url)
        self.assertIn("forecast_days=3", url)
        self.assertIn("timezone=auto", url)

    def test_timeout_or_short_payload_has_no_forecast(self) -> None:
        def timeout_opener(request, timeout):
            raise TimeoutError("slow")

        self.assertIsNone(ForecastCache(timeout_opener).lookup(1, 2, 3))

        short = _payload()
        short["daily"]["time"] = ["2026-11-28", "2026-11-29"]
        self.assertIsNone(parse_forecast(short))
        self.assertIsNone(parse_forecast({"daily": {"time": []}}))

        def short_opener(request, timeout):
            return _Body(b"not-json")

        self.assertIsNone(ForecastCache(short_opener).lookup(1, 2, None))

    def test_same_location_and_elevation_hits_the_network_once(self) -> None:
        calls: list[str] = []

        def opener(request, timeout):
            calls.append(request.full_url)
            return _Body(_payload())

        cache = ForecastCache(opener)
        first = cache.lookup(45.0, 6.5, 2100)
        second = cache.lookup(45.0, 6.5, 2100)
        other_elevation = cache.lookup(45.0, 6.5, 3200)
        without_elevation = cache.lookup(45.0, 6.5, None)

        self.assertEqual(first, second)
        self.assertEqual(len(calls), 3)
        self.assertIsNotNone(other_elevation)
        self.assertIsNotNone(without_elevation)
        self.assertIn("elevation=2100", calls[0])
        self.assertIn("elevation=3200", calls[1])
        self.assertNotIn("elevation", calls[2])
        self.assertNotIn("elevation", forecast_url(45.0, 6.5, None))

    def test_failed_lookup_is_not_retried(self) -> None:
        calls = {"n": 0}

        def opener(request, timeout):
            calls["n"] += 1
            raise TimeoutError("slow")

        cache = ForecastCache(opener)
        self.assertIsNone(cache.lookup(1.0, 2.0, 300))
        self.assertIsNone(cache.lookup(1.0, 2.0, 300))
        self.assertEqual(calls["n"], 1)


if __name__ == "__main__":
    unittest.main()
