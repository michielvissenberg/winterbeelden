import argparse
import json
import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path

from winterbeelden.config import (
    format_url_template,
    load_webcams,
    parse_capture_time,
    validate_url_template,
)
from winterbeelden.models import Webcam


class ConfigTests(unittest.TestCase):
    def test_url_template_uses_zero_padded_local_fields(self) -> None:
        template = "https://example.test/{year}/{month}/{day}/{hour}-{minute}.jpg"

        url = format_url_template(template, datetime(2026, 1, 2, 9, 4))

        self.assertEqual(url, "https://example.test/2026/01/02/09-04.jpg")

    def test_url_template_can_join_hour_and_minute(self) -> None:
        template = "https://example.test/{year}-{month}-{day}_{hour}{minute}.jpg"

        url = format_url_template(template, datetime(2026, 1, 2, 9, 4))

        self.assertEqual(url, "https://example.test/2026-01-02_0904.jpg")

    def test_url_template_allows_optional_date_fields(self) -> None:
        validate_url_template("https://example.test/image-{minute}.jpg")

    def test_url_template_allows_fixed_mp4_url(self) -> None:
        validate_url_template("https://example.test/latest.mp4", require_minute=False)

    def test_url_template_rejects_missing_minute(self) -> None:
        with self.assertRaisesRegex(ValueError, "must include"):
            validate_url_template("https://example.test/{hour}.jpg")

    def test_url_template_rejects_unknown_fields_and_formatting(self) -> None:
        for template in (
            "https://example.test/{second}-{minute}.jpg",
            "https://example.test/{minute:02}-{minute}.jpg",
            "https://example.test/{minute!r}.jpg",
        ):
            with self.subTest(template=template), self.assertRaises(ValueError):
                validate_url_template(template)

    def test_url_template_requires_http_url(self) -> None:
        for template in ("file:///image-{minute}.jpg", "https:///image-{minute}.jpg"):
            with self.subTest(template=template), self.assertRaisesRegex(ValueError, "HTTP"):
                validate_url_template(template)

    def test_capture_time_preserves_strptime_format_behavior(self) -> None:
        self.assertEqual(parse_capture_time("09:04").hour, 9)
        self.assertEqual(parse_capture_time("9:04"), time(9, 4))
        for invalid in ("24:00", "12:60"):
            with self.subTest(value=invalid), self.assertRaises(argparse.ArgumentTypeError):
                parse_capture_time(invalid)

    def test_load_webcams_validates_and_trims_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "webcams": [
                            {
                                "name": "  Mountain  ",
                                "type": "jpg",
                                "url_template": "https://example.test/{minute}.jpg",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            webcams = load_webcams(config_path)

        self.assertEqual(
            webcams,
            [Webcam("Mountain", "https://example.test/{minute}.jpg", "jpg")],
        )

    def test_load_webcams_accepts_fixed_mp4_url(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "webcams": [
                            {
                                "name": "Video camera",
                                "type": "mp4",
                                "url_template": (
                                    "https://example.test/latest.mp4?camera=1"
                                ),
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            webcams = load_webcams(config_path)

        self.assertEqual(
            webcams,
            [
                Webcam(
                    "Video camera",
                    "https://example.test/latest.mp4?camera=1",
                    "mp4",
                )
            ],
        )

    def test_load_webcams_accepts_per_camera_search_window(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "webcams": [
                            {
                                "name": "Bergfex",
                                "type": "jpg",
                                "search_minutes": 60,
                                "url_template": "https://example.test/{minute}.jpg",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            webcams = load_webcams(config_path)

        self.assertEqual(
            webcams,
            [
                Webcam(
                    "Bergfex",
                    "https://example.test/{minute}.jpg",
                    "jpg",
                    60,
                )
            ],
        )

    def test_load_webcams_rejects_empty_and_malformed_configurations(self) -> None:
        invalid_configs = (
            {},
            {"webcams": []},
            {"webcams": ["not an object"]},
            {"webcams": [{"name": " ", "url_template": "https://example.test/{minute}"}]},
            {"webcams": [{"name": "camera", "url_template": " "}]},
            {
                "webcams": [
                    {
                        "name": "camera",
                        "type": "avi",
                        "url_template": "https://example.test/{minute}",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "type": "mp4",
                        "url_template": "https://example.test/{second}.mp4",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "search_minutes": 0,
                        "url_template": "https://example.test/{minute}",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "search_minutes": True,
                        "url_template": "https://example.test/{minute}",
                    }
                ]
            },
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            for config in invalid_configs:
                with self.subTest(config=config):
                    config_path.write_text(json.dumps(config), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        load_webcams(config_path)

    def test_load_webcams_reports_missing_and_invalid_json_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            with self.assertRaisesRegex(ValueError, "cannot read"):
                load_webcams(config_path)
            config_path.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cannot read"):
                load_webcams(config_path)


if __name__ == "__main__":
    unittest.main()
