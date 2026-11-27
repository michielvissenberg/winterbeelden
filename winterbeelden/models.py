"""Data structures shared by the Winterbeelden pipeline."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from winterbeelden.constants import MINUTE_ATTEMPTS

MediaType = Literal["jpg", "mp4"]


@dataclass(frozen=True)
class Webcam:
    name: str
    url_template: str
    media_type: MediaType = "jpg"
    search_minutes: int = MINUTE_ATTEMPTS


@dataclass(frozen=True)
class DownloadedMedia:
    path: Path
    media_type: MediaType
    width: int
    height: int
    attempt: int
    duration: float | None = None
