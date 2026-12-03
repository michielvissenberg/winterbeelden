import argparse
import json
import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path

from winterbeelden.config import (
    format_url_template,
    load_config,
    load_webcams,
    parse_capture_time,
    validate_url_template,
)
from winterbeelden.models import Area, Webcam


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
                                "name": "Wide search",
                                "type": "jpg",
                                "search_minutes": 60,
                                "search_step": 15,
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
                    "Wide search",
                    "https://example.test/{minute}.jpg",
                    "jpg",
                    60,
                    15,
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
            {
                "webcams": [
                    {
                        "name": "camera",
                        "search_step": 0,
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

    def test_area_with_logo_round_trips_through_the_loader(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            config_path = root / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "areas": [
                            {
                                "id": "val-thorens",
                                "name": "Val Thorens",
                                "logo": "assets/logos/val-thorens.png",
                                "latitude": 45.298,
                                "longitude": 6.58,
                            }
                        ],
                        "webcams": [
                            {
                                "name": "VT_Tyrolienne",
                                "type": "jpg",
                                "url_template": "https://example.test/{minute}.jpg",
                                "area": "val-thorens",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            webcams, areas = load_config(config_path)

        self.assertEqual(
            areas["val-thorens"],
            Area(
                "val-thorens",
                "Val Thorens",
                45.298,
                6.58,
                root / "assets/logos/val-thorens.png",
            ),
        )
        self.assertEqual(webcams[0].area, "val-thorens")

    def test_unknown_area_id_does_not_raise(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "areas": [],
                        "webcams": [
                            {
                                "name": "Orphan",
                                "url_template": "https://example.test/{minute}.jpg",
                                "area": "missing-resort",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            webcams, areas = load_config(config_path)

        self.assertEqual(webcams[0].area, "missing-resort")
        self.assertIsNone(areas.get(webcams[0].area))

    def test_load_areas_rejects_duplicate_ids_and_bad_logos(self) -> None:
        invalid_configs = (
            {
                "areas": [
                    {"id": "same", "name": "One", "latitude": 1, "longitude": 2},
                    {"id": "same", "name": "Two", "latitude": 1, "longitude": 2},
                ],
                "webcams": [
                    {"name": "camera", "url_template": "https://example.test/{minute}.jpg"}
                ],
            },
            {
                "areas": [
                    {
                        "id": "resort",
                        "name": "Resort",
                        "logo": "",
                        "latitude": 1,
                        "longitude": 2,
                    }
                ],
                "webcams": [
                    {"name": "camera", "url_template": "https://example.test/{minute}.jpg"}
                ],
            },
            {
                "areas": [
                    {"id": "resort", "name": "Resort", "logo": 3, "latitude": 1, "longitude": 2}
                ],
                "webcams": [
                    {"name": "camera", "url_template": "https://example.test/{minute}.jpg"}
                ],
            },
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            for config in invalid_configs:
                with self.subTest(config=config):
                    config_path.write_text(json.dumps(config), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        load_config(config_path)

    def test_area_without_logo_key_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "areas": [
                            {
                                "id": "val-thorens",
                                "name": "Val Thorens",
                                "latitude": 45,
                                "longitude": 6,
                            }
                        ],
                        "webcams": [
                            {
                                "name": "camera",
                                "url_template": "https://example.test/{minute}.jpg",
                                "area": "val-thorens",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            _webcams, areas = load_config(config_path)

        self.assertIsNone(areas["val-thorens"].logo)

    def test_altitude_rejects_booleans_and_accepts_null(self) -> None:
        valid_configs = (
            ({}, None),
            ({"altitude_m": None}, None),
            ({"altitude_m": 3200}, 3200),
            ({"altitude_m": 0}, 0),
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            for extra, expected in valid_configs:
                with self.subTest(extra=extra):
                    camera = {
                        "name": "camera",
                        "url_template": "https://example.test/{minute}.jpg",
                    }
                    camera.update(extra)
                    config_path.write_text(
                        json.dumps({"webcams": [camera]}),
                        encoding="utf-8",
                    )
                    webcams = load_webcams(config_path)
                    self.assertEqual(webcams[0].altitude_m, expected)

            for altitude in (True, False, 12.5, "3200"):
                with self.subTest(altitude=altitude):
                    config_path.write_text(
                        json.dumps(
                            {
                                "webcams": [
                                    {
                                        "name": "camera",
                                        "url_template": "https://example.test/{minute}.jpg",
                                        "altitude_m": altitude,
                                    }
                                ]
                            }
                        ),
                        encoding="utf-8",
                    )
                    with self.assertRaisesRegex(ValueError, "altitude_m"):
                        load_webcams(config_path)

    def test_coordinates_must_be_finite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "areas": [
                            {
                                "id": "resort",
                                "name": "Resort",
                                "latitude": 1e309,
                                "longitude": 2,
                            }
                        ],
                        "webcams": [
                            {
                                "name": "camera",
                                "url_template": "https://example.test/{minute}.jpg",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "finite"):
                load_config(config_path)

    def test_latest_url_formats_the_local_date(self) -> None:
        template = "https://example.test/archive?date={year}-{month}-{day}"

        url = format_url_template(template, datetime(2026, 12, 3, 16, 40))

        self.assertEqual(url, "https://example.test/archive?date=2026-12-03")

    def test_load_webcams_accepts_archive_lookup_without_url_template(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "webcams": [
                            {
                                "name": "  Archive camera  ",
                                "type": "jpg",
                                "latest_url": (
                                    " https://example.test/archive"
                                    "?date={year}-{month}-{day} "
                                ),
                                "image_url_key": " src ",
                                "search_minutes": 60,
                                "search_step": 15,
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
                    "Archive camera",
                    "",
                    "jpg",
                    60,
                    15,
                    latest_url="https://example.test/archive?date={year}-{month}-{day}",
                    image_url_key="src",
                )
            ],
        )

    def test_archive_lookup_rejects_unpaired_or_invalid_fields(self) -> None:
        invalid_configs = (
            {
                "webcams": [
                    {
                        "name": "camera",
                        "latest_url": "https://example.test/archive?date={year}-{month}-{day}",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "image_url_key": "src",
                        "url_template": "https://example.test/{minute}.jpg",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "latest_url": "https://example.test/archive?date={hour}",
                        "image_url_key": "src",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "latest_url": "https://example.test/archive?date={minute}",
                        "image_url_key": "src",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "latest_url": "file:///archive-{day}.json",
                        "image_url_key": "src",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "latest_url": " ",
                        "image_url_key": "src",
                    }
                ]
            },
            {
                "webcams": [
                    {
                        "name": "camera",
                        "type": "jpg",
                        "url_template": "https://example.test/fixed.jpg",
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

    def test_map_path_is_optional_and_resolved_beside_the_config(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            config_path = root / "webcams.json"
            config_path.write_text(
                json.dumps(
                    {
                        "webcams": [
                            {
                                "name": "With map",
                                "url_template": "https://example.test/{minute}.jpg",
                                "map": " assets/maps/vt-tyrolienne.png ",
                            },
                            {
                                "name": "Without map",
                                "url_template": "https://example.test/{minute}.jpg",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )

            webcams = load_webcams(config_path)

        self.assertEqual(webcams[0].map, root / "assets/maps/vt-tyrolienne.png")
        self.assertIsNone(webcams[1].map)

    def test_map_rejects_values_that_are_not_a_non_empty_string(self) -> None:
        invalid_maps = (3, "", "  ", True)
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "webcams.json"
            for map_value in invalid_maps:
                with self.subTest(map_value=map_value):
                    config_path.write_text(
                        json.dumps(
                            {
                                "webcams": [
                                    {
                                        "name": "camera",
                                        "url_template": "https://example.test/{minute}.jpg",
                                        "map": map_value,
                                    }
                                ]
                            }
                        ),
                        encoding="utf-8",
                    )
                    with self.assertRaisesRegex(ValueError, "map must be a non-empty string"):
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
