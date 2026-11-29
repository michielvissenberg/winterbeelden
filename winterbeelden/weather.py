"""Forecast fetch, cache, and weather-code icons."""

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path

from winterbeelden.models import ForecastDay

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_TIMEOUT_SECONDS = 10
ICON_DIR = Path(__file__).resolve().parent / "icons"

_WEEKDAYS = ("ma", "di", "wo", "do", "vr", "za", "zo")


def weekday_abbreviation(day: date) -> str:
    return _WEEKDAYS[day.weekday()]


def icon_for_code(code: int) -> str:
    if code in (0, 1):
        return "clear"
    if code == 2:
        return "partly-cloudy"
    if code == 3:
        return "overcast"
    if code in (45, 48):
        return "fog"
    if 51 <= code <= 57:
        return "drizzle"
    if 61 <= code <= 67:
        return "rain"
    if 71 <= code <= 77:
        return "snow"
    if 80 <= code <= 82:
        return "showers"
    if code in (85, 86):
        return "snow-showers"
    if 95 <= code <= 99:
        return "thunderstorm"
    return "overcast"


def icon_path(name: str) -> Path:
    return ICON_DIR / f"{name}.png"


def round_temperature(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"temperature must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"temperature must be finite, got {value!r}")
    if number >= 0:
        return int(math.floor(number + 0.5))
    return int(math.ceil(number - 0.5))


def forecast_url(latitude: float, longitude: float, elevation: int | None) -> str:
    params: list[tuple[str, str]] = [
        ("latitude", str(latitude)),
        ("longitude", str(longitude)),
        ("daily", "weather_code,temperature_2m_max,temperature_2m_min"),
        ("forecast_days", "3"),
        ("timezone", "auto"),
    ]
    if elevation is not None:
        params.append(("elevation", str(elevation)))
    return f"{FORECAST_URL}?{urllib.parse.urlencode(params)}"


def parse_forecast(payload: object) -> tuple[ForecastDay, ...] | None:
    if not isinstance(payload, dict):
        return None
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        return None
    times = daily.get("time")
    codes = daily.get("weather_code")
    highs = daily.get("temperature_2m_max")
    lows = daily.get("temperature_2m_min")
    columns = (times, codes, highs, lows)
    if any(not isinstance(column, list) for column in columns):
        return None
    if min(len(column) for column in columns) < 3:
        return None
    days: list[ForecastDay] = []
    for index in range(3):
        try:
            moment = date.fromisoformat(str(times[index]))
            code = int(codes[index])
            minimum = round_temperature(lows[index])
            maximum = round_temperature(highs[index])
        except (TypeError, ValueError):
            return None
        days.append(
            ForecastDay(
                weekday=weekday_abbreviation(moment),
                icon=icon_for_code(code),
                minimum=minimum,
                maximum=maximum,
            )
        )
    return tuple(days)


def fetch_forecast(
    latitude: float,
    longitude: float,
    elevation: int | None,
    opener: Callable[..., object],
    timeout: float,
) -> tuple[ForecastDay, ...] | None:
    request = urllib.request.Request(
        forecast_url(latitude, longitude, elevation),
        headers={"User-Agent": "winterbeelden"},
    )
    try:
        with opener(request, timeout=timeout) as response:
            payload = json.load(response)
    except (OSError, urllib.error.URLError, ValueError, TypeError):
        return None
    return parse_forecast(payload)


class ForecastCache:
    """One Open-Meteo request per latitude, longitude, and elevation."""

    def __init__(
        self,
        opener: Callable[..., object] | None = None,
        timeout: float = FORECAST_TIMEOUT_SECONDS,
    ) -> None:
        self._opener = opener or urllib.request.urlopen
        self._timeout = timeout
        self._cache: dict[tuple[float, float, int | None], tuple[ForecastDay, ...] | None] = {}

    def lookup(
        self,
        latitude: float,
        longitude: float,
        elevation: int | None,
    ) -> tuple[ForecastDay, ...] | None:
        key = (latitude, longitude, elevation)
        if key not in self._cache:
            self._cache[key] = fetch_forecast(
                latitude,
                longitude,
                elevation,
                self._opener,
                self._timeout,
            )
        return self._cache[key]
