"""Webcam configuration and URL-template validation."""

import argparse
import json
from datetime import datetime, time
from pathlib import Path
from string import Formatter
from typing import TypeGuard
from urllib.parse import urlsplit

from winterbeelden.constants import MINUTE_ATTEMPTS
from winterbeelden.models import MediaType, Webcam

URL_FIELDS = {"year", "month", "day", "hour", "minute"}
MEDIA_TYPES = {"jpg", "mp4"}


def is_media_type(value: object) -> TypeGuard[MediaType]:
    return isinstance(value, str) and value in MEDIA_TYPES


def parse_capture_time(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "time must use HH:MM, for example 10:00"
        ) from exc


def validate_url_template(template: str, require_minute: bool = True) -> None:
    fields: set[str] = set()
    try:
        for _, field, format_spec, conversion in Formatter().parse(template):
            if field is None:
                continue
            if field not in URL_FIELDS or format_spec or conversion:
                raise ValueError(f"unsupported URL template field: {{{field}}}")
            fields.add(field)
    except ValueError as exc:
        raise ValueError(f"invalid URL template {template!r}: {exc}") from exc

    if require_minute and "minute" not in fields:
        raise ValueError(f"URL template must include {{minute}}: {template}")

    sample = format_url_template(template, datetime(2000, 1, 2, 3, 4))
    parsed = urlsplit(sample)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"URL template must produce an HTTP(S) URL: {template}")


def format_url_template(template: str, moment: datetime) -> str:
    values = {
        "year": f"{moment.year:04d}",
        "month": f"{moment.month:02d}",
        "day": f"{moment.day:02d}",
        "hour": f"{moment.hour:02d}",
        "minute": f"{moment.minute:02d}",
    }
    return template.format_map(values)


def load_webcams(config_path: Path) -> list[Webcam]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read webcam configuration {config_path}: {exc}") from exc

    if not isinstance(config, dict) or not isinstance(config.get("webcams"), list):
        raise ValueError("configuration must contain a top-level 'webcams' list")
    if not config["webcams"]:
        raise ValueError("configuration contains no webcams")

    webcams: list[Webcam] = []
    for index, entry in enumerate(config["webcams"], start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"webcams entry {index} must be an object")
        name = entry.get("name")
        template = entry.get("url_template")
        media_type = entry.get("type", "jpg")
        search_minutes = entry.get("search_minutes", MINUTE_ATTEMPTS)
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"webcams entry {index} needs a non-empty name")
        if not isinstance(template, str) or not template.strip():
            raise ValueError(f"webcams entry {index} needs a non-empty url_template")
        if not is_media_type(media_type):
            raise ValueError(
                f"webcams entry {index} type must be one of: "
                f"{', '.join(sorted(MEDIA_TYPES))}"
            )
        if (
            isinstance(search_minutes, bool)
            or not isinstance(search_minutes, int)
            or search_minutes < 1
        ):
            raise ValueError(
                f"webcams entry {index} search_minutes must be a positive integer"
            )
        validate_url_template(template, require_minute=media_type == "jpg")
        webcams.append(
            Webcam(
                name=name.strip(),
                url_template=template,
                media_type=media_type,
                search_minutes=search_minutes,
            )
        )
    return webcams
