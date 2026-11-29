import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from winterbeelden.constants import MINUTE_ATTEMPTS
from winterbeelden.downloader import (
    bergfex_camera_id,
    bergfex_image_size,
    download_first_available,
    probe_media,
)
from winterbeelden.models import DownloadedMedia, Webcam


class DownloaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.webcam = Webcam(
            "Test camera",
            "https://example.test/{year}/{month}/{day}/{hour}-{minute}.jpg",
        )
        self.anchor = datetime(2026, 11, 27, 10, 0)

    def test_download_stops_at_first_valid_candidate(self) -> None:
        responses = [io.BytesIO(b"invalid"), io.BytesIO(b"valid")]

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch("winterbeelden.downloader.urlopen", side_effect=responses) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    side_effect=[None, (2560, 1080, 0.0)],
                ),
            ):
                media, error = download_first_available(
                    self.webcam,
                    self.anchor,
                    image_path,
                    "ffprobe",
                )
            downloaded_bytes = image_path.read_bytes()

        self.assertEqual(error, "")
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 2560, 1080, 2))
        self.assertEqual(downloaded_bytes, b"valid")
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/2026/11/27/10-00.jpg",
                "https://example.test/2026/11/27/10-01.jpg",
            ],
        )
        self.assertTrue(
            all(call.kwargs["timeout"] == 10 for call in mocked_urlopen.call_args_list)
        )

    def test_custom_search_window_stops_at_first_available_minute(self) -> None:
        webcam = Webcam(
            "Bergfex",
            "https://example.test/{hour}-{minute}.jpg",
            "jpg",
            60,
        )
        probe_results = [None] * 11 + [(1280, 720, None)]

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=lambda *args, **kwargs: io.BytesIO(b"image"),
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    side_effect=probe_results,
                ),
            ):
                media, error = download_first_available(
                    webcam,
                    self.anchor,
                    image_path,
                    "ffprobe",
                )

        self.assertEqual(error, "")
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 1280, 720, 12))
        self.assertEqual(mocked_urlopen.call_count, 12)
        self.assertEqual(
            mocked_urlopen.call_args.args[0].full_url,
            "https://example.test/10-11.jpg",
        )

    def test_download_removes_invalid_image_and_reports_last_error(self) -> None:
        def fake_urlopen(request, timeout):
            self.assertTrue(request.full_url.startswith("https://example.test/"))
            self.assertEqual(timeout, 10)
            if fake_urlopen.calls == 0:
                fake_urlopen.calls += 1
                return io.BytesIO(b"bad")
            raise OSError("network down")

        fake_urlopen.calls = 0
        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=fake_urlopen,
                ),
                patch("winterbeelden.downloader.probe_media", return_value=None),
            ):
                media, error = download_first_available(
                    self.webcam,
                    self.anchor,
                    image_path,
                    "ffprobe",
                )

            self.assertIsNone(media)
            self.assertFalse(image_path.exists())
            self.assertIn("OSError: network down", error)

    def test_download_reports_unreadable_responses_after_all_attempts(self) -> None:
        def fake_urlopen(request, timeout):
            self.assertTrue(request.full_url.startswith("https://example.test/"))
            self.assertEqual(timeout, 10)
            return io.BytesIO(b"bad")

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=fake_urlopen,
                ) as mocked_urlopen,
                patch("winterbeelden.downloader.probe_media", return_value=None),
            ):
                media, error = download_first_available(
                    self.webcam,
                    self.anchor,
                    image_path,
                    "ffprobe",
                )

        self.assertIsNone(media)
        self.assertEqual(error, "response was not a readable jpg")
        self.assertFalse(image_path.exists())
        self.assertEqual(mocked_urlopen.call_count, MINUTE_ATTEMPTS)

    def test_downloads_fixed_mp4_once_and_records_duration(self) -> None:
        webcam = Webcam(
            "Video camera",
            "https://example.test/latest.mp4?camera=1&dcsdesign=WTP_feratel.com",
            "mp4",
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            media_path = Path(temporary_directory) / "video.mp4"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    return_value=io.BytesIO(b"video"),
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    return_value=(1920, 1080, 12.5),
                ),
            ):
                media, error = download_first_available(
                    webcam,
                    self.anchor,
                    media_path,
                    "ffprobe",
                )

        self.assertEqual(error, "")
        self.assertEqual(
            media,
            DownloadedMedia(media_path, "mp4", 1920, 1080, 1, 12.5),
        )
        self.assertEqual(mocked_urlopen.call_count, 1)
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Referer"), "https://www.feratel.com/")

    def test_bergfex_sample_url_keeps_camera_id_and_size_hash(self) -> None:
        template = (
            "https://vcdn.bergfex.at/webcams/archive.new/downsized/7/25597/"
            "{year}/{month}/{day}/25597_{year}-{month}-{day}_{hour}{minute}"
            "_801ea6616676539b.jpg"
        )
        self.assertEqual(bergfex_camera_id(template), "25597")
        self.assertEqual(bergfex_image_size(template), 3)

    def test_bergfex_download_uses_archive_listing_instead_of_guessing_minutes(
        self,
    ) -> None:
        webcam = Webcam(
            "Les_karellis_vinouve",
            (
                "https://vcdn.bergfex.at/webcams/archive.new/downsized/7/25597/"
                "{year}/{month}/{day}/25597_{year}-{month}-{day}_{hour}{minute}"
                "_801ea6616676539b.jpg"
            ),
            "jpg",
            60,
        )
        listing = [
            {
                "hour": 9,
                "min": 45,
                "src": "https://vcdn.bergfex.at/too-early.jpg",
            },
            {
                "hour": 10,
                "min": 15,
                "src": "https://vcdn.bergfex.at/vinouve.jpg",
            },
        ]

        def fake_urlopen(request, timeout):
            self.assertEqual(timeout, 10)
            url = request.full_url
            if "webcamsarchive" in url:
                self.assertIn("id=25597", url)
                self.assertIn("date=2026-11-27", url)
                self.assertIn("size=3", url)
                return io.BytesIO(json.dumps(listing).encode())
            self.assertEqual(url, "https://vcdn.bergfex.at/vinouve.jpg")
            return io.BytesIO(b"image")

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=fake_urlopen,
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    return_value=(3293, 720, None),
                ),
            ):
                media, error = download_first_available(
                    webcam,
                    self.anchor,
                    image_path,
                    "ffprobe",
                )

        self.assertEqual(error, "")
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 3293, 720, 16))
        self.assertEqual(mocked_urlopen.call_count, 2)

    def test_bergfex_skips_when_archive_has_no_image_in_the_window(self) -> None:
        webcam = Webcam(
            "Les_karellis_vinouve",
            (
                "https://vcdn.bergfex.at/webcams/archive.new/downsized/7/25597/"
                "{year}/{month}/{day}/25597_{year}-{month}-{day}_{hour}{minute}"
                "_801ea6616676539b.jpg"
            ),
            "jpg",
            60,
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with patch(
                "winterbeelden.downloader.urlopen",
                return_value=io.BytesIO(b"[]"),
            ) as mocked_urlopen:
                media, error = download_first_available(
                    webcam,
                    self.anchor,
                    image_path,
                    "ffprobe",
                )

        self.assertIsNone(media)
        self.assertEqual(error, "no Bergfex archive image in the search window")
        self.assertEqual(mocked_urlopen.call_count, 1)

    def test_download_uses_bergfex_referrer_when_requested(self) -> None:
        webcam = Webcam(
            "Bergfex video camera",
            "https://example.test/latest.mp4?dcsdesign=WTP_bergfex.at",
            "mp4",
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            media_path = Path(temporary_directory) / "video.mp4"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    return_value=io.BytesIO(b"video"),
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    return_value=(1920, 1080, 12.5),
                ),
            ):
                media, error = download_first_available(
                    webcam,
                    self.anchor,
                    media_path,
                    "ffprobe",
                )

        self.assertEqual(error, "")
        self.assertIsNotNone(media)
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Referer"), "https://www.bergfex.at/")

    def test_probe_media_returns_dimensions_and_duration(self) -> None:
        result = type(
            "Result",
            (),
            {
                "returncode": 0,
                "stdout": (
                    '{"streams":[{"width":1280,"height":720}],'
                    '"format":{"duration":"12.5"}}'
                ),
            },
        )
        with patch("winterbeelden.downloader.subprocess.run", return_value=result()):
            media_info = probe_media(Path("video.mp4"), "ffprobe")

        self.assertEqual(media_info, (1280, 720, 12.5))

    def test_probe_media_keeps_image_dimensions_when_duration_is_unavailable(self) -> None:
        result = type(
            "Result",
            (),
            {
                "returncode": 0,
                "stdout": (
                    '{"streams":[{"width":1280,"height":720}],'
                    '"format":{"duration":"N/A"}}'
                ),
            },
        )
        with patch("winterbeelden.downloader.subprocess.run", return_value=result()):
            media_info = probe_media(Path("image.jpg"), "ffprobe")

        self.assertEqual(media_info, (1280, 720, None))

    def test_probe_media_handles_unreadable_or_invalid_streams(self) -> None:
        for returncode, output in (
            (1, ""),
            (0, "not json"),
            (0, '{"streams":[]}'),
            (0, '{"streams":[{"width":0,"height":720}]}'),
        ):
            result = type("Result", (), {"returncode": returncode, "stdout": output})
            with self.subTest(returncode=returncode, output=output):
                with patch("winterbeelden.downloader.subprocess.run", return_value=result()):
                    self.assertIsNone(probe_media(Path("image.jpg"), "ffprobe"))


if __name__ == "__main__":
    unittest.main()
