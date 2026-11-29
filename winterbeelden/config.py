"""Webcam configuration and URL-template validation."""

import argparse
import json
import math
from datetime import datetime, time
from pathlib import Path
from string import Formatter
from typing import TypeGuard
from urllib.parse import urlsplit

from winterbeelden.constants import MINUTE_ATTEMPTS
from winterbeelden.models import Area, MediaType, Webcam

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


def _required_text(entry: dict[str, object], key: str, label: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} needs a non-empty {key}")
    return value.strip()


def _required_coordinate(entry: dict[str, object], key: str, label: str) -> float:
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} {key} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{label} {key} must be a finite number")
    return number


def _optional_altitude(entry: dict[str, object], index: int) -> int | None:
    if "altitude_m" not in entry or entry["altitude_m"] is None:
        return None
    value = entry["altitude_m"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"webcams entry {index} altitude_m must be an integer")
    return value


def _logo_path(entry: dict[str, object], label: str, config_path: Path) -> Path | None:
    if "logo" not in entry:
        return None
    logo = entry["logo"]
    if not isinstance(logo, str) or not logo.strip():
        raise ValueError(f"{label} logo must be a non-empty string")
    path = Path(logo.strip())
    if not path.is_absolute():
        path = config_path.parent / path
    return path


def load_areas(config: dict[str, object], config_path: Path) -> dict[str, Area]:
    raw_areas = config.get("areas", [])
    if not isinstance(raw_areas, list):
        raise ValueError("configuration 'areas' must be a list")

    areas: dict[str, Area] = {}
    for index, entry in enumerate(raw_areas, start=1):
        label = f"areas entry {index}"
        if not isinstance(entry, dict):
            raise ValueError(f"{label} must be an object")
        area_id = _required_text(entry, "id", label)
        if area_id in areas:
            raise ValueError(f"duplicate area id: {area_id}")
        areas[area_id] = Area(
            id=area_id,
            name=_required_text(entry, "name", label),
            latitude=_required_coordinate(entry, "latitude", label),
            longitude=_required_coordinate(entry, "longitude", label),
            logo=_logo_path(entry, label, config_path),
        )
    return areas


def _camera_area(entry: dict[str, object], index: int) -> str | None:
    if "area" not in entry or entry["area"] is None:
        return None
    area = entry["area"]
    if not isinstance(area, str) or not area.strip():
        raise ValueError(f"webcams entry {index} area must be a non-empty string")
    return area.strip()


def load_config(config_path: Path) -> tuple[list[Webcam], dict[str, Area]]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read webcam configuration {config_path}: {exc}") from exc

    if not isinstance(config, dict) or not isinstance(config.get("webcams"), list):
        raise ValueError("configuration must contain a top-level 'webcams' list")
    if not config["webcams"]:
        raise ValueError("configuration contains no webcams")

    areas = load_areas(config, config_path)
    webcams: list[Webcam] = []
    for index, entry in enumerate(config["webcams"], start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"webcams entry {index} must be an object")
        name = entry.get("name")
        template = entry.get("url_template")
        media_type = entry.get("type", "jpg")
        search_minutes = entry.get("search_minutes", MINUTE_ATTEMPTS)
        search_step = entry.get("search_step", 1)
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
        if (
            isinstance(search_step, bool)
            or not isinstance(search_step, int)
            or search_step < 1
        ):
            raise ValueError(
                f"webcams entry {index} search_step must be a positive integer"
            )
        validate_url_template(template, require_minute=media_type == "jpg")
        webcams.append(
            Webcam(
                name=name.strip(),
                url_template=template,
                media_type=media_type,
                search_minutes=search_minutes,
                search_step=search_step,
                area=_camera_area(entry, index),
                altitude_m=_optional_altitude(entry, index),
            )
        )
    return webcams, areas


def load_webcams(config_path: Path) -> list[Webcam]:
    webcams, _areas = load_config(config_path)
    return webcams
