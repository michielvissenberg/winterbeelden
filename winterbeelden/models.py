"""Data structures shared by the Winterbeelden pipeline."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from winterbeelden.constants import MINUTE_ATTEMPTS

MediaType = Literal["jpg", "mp4"]


@dataclass(frozen=True)
class Area:
    id: str
    name: str
    latitude: float
    longitude: float
    logo: Path | None = None


@dataclass(frozen=True)
class ForecastDay:
    weekday: str
    icon: str
    minimum: int
    maximum: int


@dataclass(frozen=True)
class ForecastBar:
    name: str
    altitude_m: int | None = None
    days: tuple[ForecastDay, ...] | None = None


@dataclass(frozen=True)
class Overlay:
    logo: Path | None = None
    forecast: ForecastBar | None = None
    map: Path | None = None


@dataclass(frozen=True)
class Webcam:
    name: str
    url_template: str = ""
    media_type: MediaType = "jpg"
    search_minutes: int = MINUTE_ATTEMPTS
    search_step: int = 1
    area: str | None = None
    altitude_m: int | None = None
    latest_url: str | None = None
    image_url_key: str | None = None
    map: Path | None = None


@dataclass(frozen=True)
class DownloadedMedia:
    path: Path
    media_type: MediaType
    width: int
    height: int
    attempt: int
    duration: float | None = None
