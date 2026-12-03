import contextlib
import io
import tempfile
import threading
import unittest
from datetime import datetime, time
from pathlib import Path
from unittest.mock import patch

from winterbeelden.app import _process_webcam, build_overlay, main, parse_args
from winterbeelden.models import Area, DownloadedMedia, ForecastDay, Webcam
from winterbeelden.weather import ForecastCache


class AppTests(unittest.TestCase):
    def test_parse_args_supports_config_time_and_output_options(self) -> None:
        args = parse_args(["--config", "cameras.json", "--time", "09:05", "--output-dir", "out"])

        self.assertEqual(args.config, Path("cameras.json"))
        self.assertEqual(args.time, time(9, 5))
        self.assertEqual(args.output_dir, Path("out"))

    def test_main_reports_configuration_errors(self) -> None:
        stderr = io.StringIO()
        with (
            patch("winterbeelden.app.load_config", side_effect=ValueError("invalid config")),
            contextlib.redirect_stderr(stderr),
        ):
            result = main(["--config", "missing.json"])

        self.assertEqual(result, 1)
        self.assertIn("Error: invalid config", stderr.getvalue())

    def test_main_renders_successful_cameras_in_config_order(self) -> None:
        webcams = [Webcam("First", "first"), Webcam("Skipped", "skipped"), Webcam("Last", "last")]
        fixed_now = datetime(2026, 11, 27, 11, 12, 13)
        rendered_names: list[str] = []
        combined_clips: list[Path] = []
        rendering_first = threading.Event()
        started_skipped = threading.Event()

        def fake_download(webcam, _anchor, image_path, _ffprobe):
            self.assertEqual(_anchor, fixed_now.replace(hour=10, minute=0, second=0, microsecond=0))
            self.assertEqual(_ffprobe, "ffprobe")
            if webcam.name == "Skipped":
                self.assertTrue((image_path.parent / "source-000.jpg").is_file())
                started_skipped.set()
                self.assertTrue(rendering_first.wait(2))
                return None, "not available"
            if webcam.name == "Last":
                self.assertFalse((image_path.parent / "source-000.jpg").exists())
            image_path.write_bytes(b"jpg")
            return DownloadedMedia(image_path, "jpg", 1920, 1080, 1, 0.0), ""

        def fake_render(image, _clip_path, _ffmpeg, _overlay=None):
            self.assertEqual(
                _clip_path.name,
                image.path.name.replace("source", "clip").replace(".jpg", ".mp4"),
            )
            self.assertEqual(_ffmpeg, "ffmpeg")
            self.assertTrue(image.path.is_file())
            if image.path.name == "source-000.jpg":
                rendering_first.set()
                self.assertTrue(started_skipped.wait(2))
            rendered_names.append(image.path.name)
            return 10

        def fake_combine(clips, _list_path, output_path, _ffmpeg):
            self.assertEqual(_list_path.name, "clips.txt")
            self.assertEqual(_ffmpeg, "ffmpeg")
            combined_clips.extend(clips)
            output_path.write_bytes(b"video")

        with tempfile.TemporaryDirectory() as temporary_directory:
            output_dir = Path(temporary_directory) / "videos"
            with (
                patch("winterbeelden.app.load_config", return_value=(webcams, {})),
                patch("winterbeelden.app.require_media_tools", return_value=("ffmpeg", "ffprobe")),
                patch("winterbeelden.app.datetime") as datetime_mock,
                patch("winterbeelden.app.download_first_available", side_effect=fake_download),
                patch("winterbeelden.app.render_clip", side_effect=fake_render),
                patch("winterbeelden.app.combine_clips", side_effect=fake_combine),
            ):
                datetime_mock.now.return_value = fixed_now
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    result = main(["--output-dir", str(output_dir)])

            output_path = output_dir / "winterbeelden_2026-11-27.mp4"
            self.assertEqual(result, 0)
            self.assertEqual(output_path.read_bytes(), b"video")
            self.assertEqual(rendered_names, ["source-000.jpg", "source-002.jpg"])
            self.assertEqual([path.name for path in combined_clips], ["clip-000.mp4", "clip-002.mp4"])
            self.assertIn("Created", stdout.getvalue())
            self.assertIn("2/3 webcams", stdout.getvalue())
            self.assertNotIn("0.0s", stdout.getvalue())

    def test_main_does_not_create_video_when_no_camera_succeeds(self) -> None:
        webcam = Webcam("Unavailable", "https://example.test/{minute}")
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_dir = Path(temporary_directory) / "videos"
            stderr = io.StringIO()
            with (
                patch("winterbeelden.app.load_config", return_value=([webcam], {})),
                patch("winterbeelden.app.require_media_tools", return_value=("ffmpeg", "ffprobe")),
                patch("winterbeelden.app.download_first_available", return_value=(None, "offline")),
                patch("winterbeelden.app.datetime") as datetime_mock,
                patch("winterbeelden.app.combine_clips") as combine_mock,
                contextlib.redirect_stderr(stderr),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                datetime_mock.now.return_value = datetime(2026, 11, 27, 11, 12)
                result = main(["--output-dir", str(output_dir)])

            self.assertEqual(result, 1)
            self.assertIn("no usable webcam media", stderr.getvalue())
            combine_mock.assert_not_called()
            self.assertEqual(list(output_dir.glob("winterbeelden_*.mp4")), [])

    def test_lookup_camera_omits_the_candidate_counter(self) -> None:
        webcam = Webcam(
            "Archive",
            latest_url="https://example.test/archive?date={year}-{month}-{day}",
            image_url_key="src",
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            media = DownloadedMedia(work_dir / "source-000.jpg", "jpg", 800, 600, 1)
            media.path.write_bytes(b"jpg")
            with (
                patch("winterbeelden.app.download_first_available", return_value=(media, "")),
                patch("winterbeelden.app.render_clip", return_value=1.0),
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                _process_webcam(
                    webcam,
                    0,
                    datetime(2026, 12, 3, 10, 0),
                    {},
                    ForecastCache(),
                    work_dir,
                    "ffmpeg",
                    "ffprobe",
                )

        text = stdout.getvalue()
        self.assertIn("Downloaded Archive (800x600)", text)
        self.assertNotIn("candidate", text)
        self.assertNotIn("direct URL", text)
        self.assertFalse(media.path.exists())

    def test_minute_search_still_reports_the_candidate_counter(self) -> None:
        webcam = Webcam("Slope", "https://example.test/{minute}.jpg", search_minutes=15)
        with tempfile.TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            media = DownloadedMedia(work_dir / "source-000.jpg", "jpg", 800, 600, 3)
            media.path.write_bytes(b"jpg")
            with (
                patch("winterbeelden.app.download_first_available", return_value=(media, "")),
                patch("winterbeelden.app.render_clip", return_value=1.0),
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                _process_webcam(
                    webcam,
                    0,
                    datetime(2026, 12, 3, 10, 0),
                    {},
                    ForecastCache(),
                    work_dir,
                    "ffmpeg",
                    "ffprobe",
                )

        self.assertIn("candidate 3/15", stdout.getvalue())
        self.assertFalse(media.path.exists())

    def test_null_altitude_does_not_request_a_forecast(self) -> None:
        webcam = Webcam(
            "VT_Tyrolienne",
            "https://example.test/{minute}.jpg",
            area="val-thorens",
            altitude_m=None,
        )
        area = Area("val-thorens", "Val Thorens", 45.298, 6.58)
        with patch.object(ForecastCache, "lookup") as lookup:
            overlay = build_overlay(webcam, {"val-thorens": area}, ForecastCache())

        lookup.assert_not_called()
        self.assertIsNone(overlay)

    def test_set_altitude_fetches_one_forecast_for_that_elevation(self) -> None:
        webcam = Webcam(
            "VT_Tyrolienne",
            "https://example.test/{minute}.jpg",
            area="val-thorens",
            altitude_m=3200,
        )
        area = Area("val-thorens", "Val Thorens", 45.298, 6.58)
        days = (
            ForecastDay("za", "snow", -8, -2),
            ForecastDay("zo", "overcast", -6, 1),
            ForecastDay("ma", "clear", -4, 3),
        )
        with patch.object(ForecastCache, "lookup", return_value=days) as lookup:
            overlay = build_overlay(webcam, {"val-thorens": area}, ForecastCache())

        lookup.assert_called_once_with(45.298, 6.58, 3200)
        self.assertIsNotNone(overlay)
        assert overlay is not None
        self.assertIsNone(overlay.logo)
        self.assertEqual(overlay.forecast.name, "Val Thorens")
        self.assertEqual(overlay.forecast.altitude_m, 3200)
        self.assertEqual(overlay.forecast.days, days)

    def test_map_is_kept_when_the_file_can_be_read(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            map_path = Path(temporary_directory) / "map.png"
            map_path.write_bytes(b"png")
            webcam = Webcam("VT_Tyrolienne", "https://example.test/{minute}.jpg", map=map_path)
            overlay = build_overlay(webcam, {}, ForecastCache())

        self.assertIsNotNone(overlay)
        assert overlay is not None
        self.assertEqual(overlay.map, map_path)
        self.assertIsNone(overlay.logo)
        self.assertIsNone(overlay.forecast)

    def test_missing_map_warns_and_is_left_off_the_overlay(self) -> None:
        webcam = Webcam(
            "VT_Tyrolienne",
            "https://example.test/{minute}.jpg",
            map=Path("assets/maps/missing.png"),
        )
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            overlay = build_overlay(webcam, {}, ForecastCache())

        self.assertIsNone(overlay)
        self.assertIn("map not found", stdout.getvalue())
        self.assertIn("assets/maps/missing.png", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
