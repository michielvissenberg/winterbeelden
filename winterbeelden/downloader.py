"""Download the first readable image for a webcam."""

import json
import math
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from winterbeelden.config import format_url_template
from winterbeelden.constants import DOWNLOAD_TIMEOUT_SECONDS
from winterbeelden.models import DownloadedMedia, Webcam
from winterbeelden.schedule import candidate_datetimes

REFERERS_BY_DESIGN = {
    "WTP_feratel.com": "https://www.feratel.com/",
    "WTP_bergfex.at": "https://www.bergfex.at/",
}


def probe_media(path: Path, ffprobe: str) -> tuple[int, int, float | None] | None:
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None

    try:
        probe_result = json.loads(result.stdout)
        streams = probe_result["streams"]
        width = int(streams[0]["width"])
        height = int(streams[0]["height"])
    except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if width <= 0 or height <= 0:
        return None

    duration = None
    format_info = probe_result.get("format")
    if isinstance(format_info, dict):
        duration_value = format_info.get("duration")
        if duration_value is not None:
            try:
                parsed_duration = float(duration_value)
                duration = (
                    parsed_duration if math.isfinite(parsed_duration) else None
                )
            except (TypeError, ValueError):
                duration = None
    return width, height, duration


def request_headers(url: str) -> dict[str, str]:
    headers = {"User-Agent": "Winterbeelden/1.0"}
    designs = parse_qs(urlsplit(url).query).get("dcsdesign", [])
    if designs and designs[0] in REFERERS_BY_DESIGN:
        headers["Referer"] = REFERERS_BY_DESIGN[designs[0]]
    return headers


def download_first_available(
    webcam: Webcam,
    anchor: datetime,
    source_path: Path,
    ffprobe: str,
) -> tuple[DownloadedMedia | None, str]:
    candidates = (
        candidate_datetimes(anchor, webcam.search_minutes)
        if "{minute}" in webcam.url_template
        else [anchor]
    )
    last_error = f"no usable {webcam.media_type} was returned"
    for attempt, candidate_time in enumerate(candidates, start=1):
        url = format_url_template(webcam.url_template, candidate_time)
        request = Request(url, headers=request_headers(url))
        try:
            response = urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        except (URLError, OSError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            source_path.unlink(missing_ok=True)
            continue

        with response:
            with source_path.open("wb") as image_file:
                shutil.copyfileobj(response, image_file)

        media_info = probe_media(source_path, ffprobe)
        if media_info is None:
            last_error = f"response was not a readable {webcam.media_type}"
            source_path.unlink(missing_ok=True)
            continue
        width, height, duration = media_info
        if webcam.media_type == "mp4" and (duration is None or duration <= 0):
            last_error = "video did not have a valid duration"
            source_path.unlink(missing_ok=True)
            continue
        if webcam.media_type == "jpg":
            duration = None
        return (
            DownloadedMedia(
                path=source_path,
                media_type=webcam.media_type,
                width=width,
                height=height,
                attempt=attempt,
                duration=duration,
            ),
            "",
        )

    return None, last_error
