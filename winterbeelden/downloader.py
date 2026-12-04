"""Download one readable image or video for a webcam."""

import json
import math
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from winterbeelden.config import format_url_template
from winterbeelden.constants import DOWNLOAD_TIMEOUT_SECONDS
from winterbeelden.models import DownloadedMedia, Webcam
from winterbeelden.schedule import candidate_datetimes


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
    if designs and designs[0].startswith("WTP_") and "." in designs[0]:
        headers["Referer"] = f"https://www.{designs[0][4:]}/"
    return headers


def _download_error(exc: URLError | OSError) -> str:
    return f"{type(exc).__name__}: {exc}"


def _unusable(webcam: Webcam) -> str:
    return f"no usable {webcam.media_type} was returned"


def _download_url(url: str, source_path: Path) -> None:
    request = Request(url, headers=request_headers(url))
    with urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        with source_path.open("wb") as output:
            shutil.copyfileobj(response, output)


def _media_from_file(
    webcam: Webcam,
    source_path: Path,
    ffprobe: str,
    attempt: int,
) -> tuple[DownloadedMedia | None, str]:
    media_info = probe_media(source_path, ffprobe)
    if media_info is None:
        source_path.unlink(missing_ok=True)
        return None, f"response was not a readable {webcam.media_type}"

    width, height, duration = media_info
    if webcam.media_type == "mp4" and (duration is None or duration <= 0):
        source_path.unlink(missing_ok=True)
        return None, "video did not have a valid duration"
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


def _archive_image_url(entry: object, image_url_key: str) -> str | None:
    if not isinstance(entry, dict):
        return None
    return _absolute_http_url(entry.get(image_url_key))


def _absolute_http_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return value


def _archive_entries(webcam: Webcam, moment: datetime) -> list[object] | str:
    url = format_url_template(webcam.latest_url or "", moment)
    request = Request(url, headers=request_headers(url))
    try:
        with urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            body = response.read()
    except (URLError, OSError) as exc:
        return _download_error(exc)

    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _unusable(webcam)
    if not isinstance(payload, list):
        return _unusable(webcam)
    return payload


def _download_latest(
    webcam: Webcam,
    anchor: datetime,
    source_path: Path,
    ffprobe: str,
) -> tuple[DownloadedMedia | None, str]:
    if not webcam.latest_url or not webcam.image_url_key:
        return None, _unusable(webcam)

    local_day = anchor.replace(hour=0, minute=0, second=0, microsecond=0)
    for moment in (local_day, local_day - timedelta(days=1)):
        entries = _archive_entries(webcam, moment)
        if isinstance(entries, str):
            return None, entries
        if not entries:
            continue

        newest_url = _archive_image_url(entries[-1], webcam.image_url_key)
        if newest_url is None:
            return None, _unusable(webcam)
        earlier_url = (
            _archive_image_url(entries[-2], webcam.image_url_key)
            if len(entries) > 1
            else None
        )
        fetch_error = _unusable(webcam)
        for image_url in (newest_url, earlier_url):
            if image_url is None:
                break
            try:
                _download_url(image_url, source_path)
            except (URLError, OSError) as exc:
                source_path.unlink(missing_ok=True)
                fetch_error = _download_error(exc)
                continue
            return _media_from_file(webcam, source_path, ffprobe, attempt=1)
        return None, fetch_error

    return None, _unusable(webcam)


def _download_candidates(
    webcam: Webcam,
    anchor: datetime,
    source_path: Path,
    ffprobe: str,
) -> tuple[DownloadedMedia | None, str]:
    candidates = (
        candidate_datetimes(anchor, webcam.search_minutes, webcam.search_step)
        if "{minute}" in webcam.url_template
        else [anchor]
    )
    last_error = _unusable(webcam)
    for attempt, candidate_time in enumerate(candidates, start=1):
        url = format_url_template(webcam.url_template, candidate_time)
        try:
            _download_url(url, source_path)
        except (URLError, OSError) as exc:
            last_error = _download_error(exc)
            source_path.unlink(missing_ok=True)
            continue

        media, error = _media_from_file(webcam, source_path, ffprobe, attempt)
        if media is None:
            last_error = error
            continue
        return media, ""

    return None, last_error


def download_first_available(
    webcam: Webcam,
    anchor: datetime,
    source_path: Path,
    ffprobe: str,
) -> tuple[DownloadedMedia | None, str]:
    if webcam.latest_url:
        return _download_latest(webcam, anchor, source_path, ffprobe)
    return _download_candidates(webcam, anchor, source_path, ffprobe)
