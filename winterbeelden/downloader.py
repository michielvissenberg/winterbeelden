"""Download the first readable image for a webcam."""

import json
import math
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from winterbeelden.config import format_url_template
from winterbeelden.constants import DOWNLOAD_TIMEOUT_SECONDS
from winterbeelden.models import DownloadedMedia, Webcam
from winterbeelden.schedule import candidate_datetimes

REFERERS_BY_DESIGN = {
    "WTP_feratel.com": "https://www.feratel.com/",
    "WTP_bergfex.at": "https://www.bergfex.at/",
}
BERGFEX_REFERER = "https://www.bergfex.at/"
BERGFEX_ARCHIVE_RE = re.compile(
    r"https://vcdn\.bergfex\.at/webcams/archive(?:\.new)?/downsized/\d+/(\d+)/"
)
BERGFEX_SIZE_HASH_RE = re.compile(r"_([0-9a-f]{16})\.jpg(?:\?.*)?$", re.IGNORECASE)
BERGFEX_SIZE_BY_HASH = {
    "bd7bec64e1f0102d": 1,
    "e184b326fa301cc6": 2,
    "801ea6616676539b": 3,
    "c219e96491a50c95": 4,
    "688d47e0ed941b8b": 5,
}
BERGFEX_DEFAULT_SIZE = 3
BERGFEX_ARCHIVE_API = "https://images.bergfex.at/ajax/webcamsarchive/"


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
    host = urlsplit(url).hostname or ""
    if host.endswith("bergfex.at"):
        headers["Referer"] = BERGFEX_REFERER
    return headers


def bergfex_camera_id(template: str) -> str | None:
    match = BERGFEX_ARCHIVE_RE.search(template)
    return match.group(1) if match else None


def bergfex_image_size(template: str) -> int:
    match = BERGFEX_SIZE_HASH_RE.search(template)
    if match is None:
        return BERGFEX_DEFAULT_SIZE
    return BERGFEX_SIZE_BY_HASH.get(match.group(1).lower(), BERGFEX_DEFAULT_SIZE)


def load_bergfex_archive(
    camera_id: str,
    day: datetime,
    size: int,
) -> list[tuple[datetime, str]]:
    query = urlencode(
        {
            "id": camera_id,
            "date": day.strftime("%Y-%m-%d"),
            "size": size,
        }
    )
    url = f"{BERGFEX_ARCHIVE_API}?{query}"
    request = Request(url, headers=request_headers(url))
    with urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, list):
        return []

    slots: list[tuple[datetime, str]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        src = item.get("src")
        hour = item.get("hour")
        minute = item.get("min")
        if not isinstance(src, str) or not src.strip():
            continue
        if not isinstance(hour, int) or not isinstance(minute, int):
            continue
        try:
            moment = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        except ValueError:
            continue
        slots.append((moment, src.strip()))
    slots.sort(key=lambda item: item[0])
    return slots


def candidate_media_urls(
    webcam: Webcam,
    anchor: datetime,
) -> tuple[list[tuple[int, str]], str]:
    camera_id = bergfex_camera_id(webcam.url_template)
    if camera_id is not None:
        try:
            slots = load_bergfex_archive(
                camera_id,
                anchor,
                bergfex_image_size(webcam.url_template),
            )
        except (URLError, OSError, ValueError, json.JSONDecodeError):
            slots = None
        else:
            window_end = anchor + timedelta(minutes=webcam.search_minutes)
            urls = [
                (int((moment - anchor).total_seconds() // 60) + 1, url)
                for moment, url in slots
                if anchor <= moment < window_end
            ]
            if urls:
                return urls, ""
            return [], "no Bergfex archive image in the search window"

    if "{minute}" in webcam.url_template:
        candidates = candidate_datetimes(anchor, webcam.search_minutes)
    else:
        candidates = [anchor]
    return [
        (attempt, format_url_template(webcam.url_template, candidate_time))
        for attempt, candidate_time in enumerate(candidates, start=1)
    ], ""


def download_first_available(
    webcam: Webcam,
    anchor: datetime,
    source_path: Path,
    ffprobe: str,
) -> tuple[DownloadedMedia | None, str]:
    candidates, last_error = candidate_media_urls(webcam, anchor)
    if not candidates:
        return None, last_error or f"no usable {webcam.media_type} was returned"
    last_error = f"no usable {webcam.media_type} was returned"
    for attempt, url in candidates:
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
