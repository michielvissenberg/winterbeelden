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
LATEST_URL_FIELDS = {"year", "month", "day"}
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


def _template_fields(template: str, allowed: set[str]) -> set[str]:
    fields: set[str] = set()
    try:
        for _, field, format_spec, conversion in Formatter().parse(template):
            if field is None:
                continue
            if field not in allowed or format_spec or conversion:
                raise ValueError(f"unsupported URL template field: {{{field}}}")
            fields.add(field)
    except ValueError as exc:
        raise ValueError(f"invalid URL template {template!r}: {exc}") from exc
    return fields


def _require_http_url(template: str) -> None:
    sample = format_url_template(template, datetime(2000, 1, 2, 3, 4))
    parsed = urlsplit(sample)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"URL template must produce an HTTP(S) URL: {template}")


def validate_url_template(template: str, require_minute: bool = True) -> None:
    fields = _template_fields(template, URL_FIELDS)
    if require_minute and "minute" not in fields:
        raise ValueError(f"URL template must include {{minute}}: {template}")
    _require_http_url(template)


def validate_latest_url(template: str) -> None:
    _template_fields(template, LATEST_URL_FIELDS)
    _require_http_url(template)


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


def _optional_text(entry: dict[str, object], key: str, index: int) -> str | None:
    if key not in entry or entry[key] is None:
        return None
    value = entry[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"webcams entry {index} {key} must be a non-empty string")
    return value.strip()


def _positive_int(entry: dict[str, object], key: str, index: int, default: int) -> int:
    value = entry.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"webcams entry {index} {key} must be a positive integer")
    return value


def _url_template(
    entry: dict[str, object],
    index: int,
    media_type: MediaType,
    has_latest: bool,
) -> str:
    if "url_template" not in entry or entry["url_template"] is None:
        template = None
    else:
        template = entry["url_template"]
        if not isinstance(template, str) or not template.strip():
            raise ValueError(f"webcams entry {index} needs a non-empty url_template")
        template = template.strip()

    if has_latest:
        if template is not None:
            validate_url_template(template, require_minute=False)
        return template or ""

    if template is None:
        raise ValueError(f"webcams entry {index} needs a non-empty url_template")
    validate_url_template(template, require_minute=media_type == "jpg")
    return template


def _map_path(entry: dict[str, object], index: int, config_path: Path) -> Path | None:
    text = _optional_text(entry, "map", index)
    if text is None:
        return None
    path = Path(text)
    if not path.is_absolute():
        path = config_path.parent / path
    return path


def _webcam_from_entry(entry: dict[str, object], index: int, config_path: Path) -> Webcam:
    if not isinstance(entry, dict):
        raise ValueError(f"webcams entry {index} must be an object")
    name = entry.get("name")
    media_type = entry.get("type", "jpg")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"webcams entry {index} needs a non-empty name")
    if not is_media_type(media_type):
        raise ValueError(
            f"webcams entry {index} type must be one of: "
            f"{', '.join(sorted(MEDIA_TYPES))}"
        )

    latest_url = _optional_text(entry, "latest_url", index)
    image_url_key = _optional_text(entry, "image_url_key", index)
    if (latest_url is None) != (image_url_key is None):
        raise ValueError(
            f"webcams entry {index} latest_url and image_url_key are required together"
        )
    if latest_url is not None:
        validate_latest_url(latest_url)

    return Webcam(
        name=name.strip(),
        url_template=_url_template(entry, index, media_type, latest_url is not None),
        media_type=media_type,
        search_minutes=_positive_int(entry, "search_minutes", index, MINUTE_ATTEMPTS),
        search_step=_positive_int(entry, "search_step", index, 1),
        area=_camera_area(entry, index),
        altitude_m=_optional_altitude(entry, index),
        latest_url=latest_url,
        image_url_key=image_url_key,
        map=_map_path(entry, index, config_path),
    )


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
    webcams = [
        _webcam_from_entry(entry, index, config_path)
        for index, entry in enumerate(config["webcams"], start=1)
    ]
    return webcams, areas


def load_webcams(config_path: Path) -> list[Webcam]:
    webcams, _areas = load_config(config_path)
    return webcams
