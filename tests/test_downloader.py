import io
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from winterbeelden.constants import MINUTE_ATTEMPTS
from winterbeelden.downloader import download_first_available, probe_media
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
            "Wide search",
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

    def test_search_step_skips_minutes_between_published_slots(self) -> None:
        webcam = Webcam(
            "Stepped search",
            "https://example.test/{hour}-{minute}.jpg",
            "jpg",
            60,
            15,
        )
        probe_results = [None, (1280, 720, None)]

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
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 1280, 720, 2))
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/10-00.jpg",
                "https://example.test/10-15.jpg",
            ],
        )

    def test_download_uses_dcsdesign_host_as_referrer(self) -> None:
        webcam = Webcam(
            "Design camera",
            "https://example.test/latest.mp4?dcsdesign=WTP_example.test",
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
        self.assertEqual(request.get_header("Referer"), "https://www.example.test/")

    def _archive_camera(self, **overrides: object) -> Webcam:
        webcam = Webcam(
            "Archive camera",
            latest_url="https://example.test/archive?date={year}-{month}-{day}",
            image_url_key="src",
        )
        return replace(webcam, **overrides)

    def test_archive_lookup_uses_the_local_date_and_ignores_the_clock(self) -> None:
        payload = [{"src": "https://cdn.example.test/older.jpg"}, {"src": "https://cdn.example.test/newest.jpg"}]

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=[
                        io.BytesIO(json.dumps(payload).encode()),
                        io.BytesIO(b"image"),
                    ],
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    return_value=(1280, 720, None),
                ),
            ):
                media, error = download_first_available(
                    self._archive_camera(
                        search_minutes=60,
                        search_step=15,
                        url_template="https://example.test/{minute}.jpg",
                    ),
                    datetime(2026, 12, 3, 16, 40),
                    image_path,
                    "ffprobe",
                )
            downloaded = image_path.read_bytes()

        self.assertEqual(error, "")
        self.assertEqual(downloaded, b"image")
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 1280, 720, 1))
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/archive?date=2026-12-03",
                "https://cdn.example.test/newest.jpg",
            ],
        )

    def test_empty_archive_uses_yesterdays_last_image(self) -> None:
        yesterday = [
            {"src": "https://cdn.example.test/older.jpg"},
            {"file": "https://cdn.example.test/newest.jpg"},
        ]

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=[
                        io.BytesIO(b"[]"),
                        io.BytesIO(json.dumps(yesterday).encode()),
                        io.BytesIO(b"image"),
                    ],
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    return_value=(800, 600, None),
                ),
            ):
                media, error = download_first_available(
                    self._archive_camera(image_url_key="file"),
                    datetime(2026, 12, 3, 16, 40),
                    image_path,
                    "ffprobe",
                )
            downloaded = image_path.read_bytes()

        self.assertEqual(error, "")
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 800, 600, 1))
        self.assertEqual(downloaded, b"image")
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/archive?date=2026-12-03",
                "https://example.test/archive?date=2026-12-02",
                "https://cdn.example.test/newest.jpg",
            ],
        )

    def test_empty_archive_on_both_days_skips_the_camera(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with patch(
                "winterbeelden.downloader.urlopen",
                side_effect=[io.BytesIO(b"[]"), io.BytesIO(b"[]")],
            ) as mocked_urlopen:
                media, error = download_first_available(
                    self._archive_camera(),
                    datetime(2026, 12, 3, 16, 40),
                    image_path,
                    "ffprobe",
                )
            self.assertFalse(image_path.exists())

        self.assertIsNone(media)
        self.assertEqual(error, "no usable jpg was returned")
        self.assertEqual(mocked_urlopen.call_count, 2)

    def test_bad_archive_response_skips_without_a_second_request(self) -> None:
        cases = (
            URLError("offline"),
            io.BytesIO(b"not json"),
            io.BytesIO(b'{"src": "https://cdn.example.test/newest.jpg"}'),
        )
        for response in cases:
            with self.subTest(response=response):
                with tempfile.TemporaryDirectory() as temporary_directory:
                    image_path = Path(temporary_directory) / "image.jpg"
                    with patch(
                        "winterbeelden.downloader.urlopen",
                        side_effect=[response],
                    ) as mocked_urlopen:
                        media, error = download_first_available(
                            self._archive_camera(),
                            datetime(2026, 12, 3, 16, 40),
                            image_path,
                            "ffprobe",
                        )

                self.assertIsNone(media)
                self.assertTrue(error)
                self.assertEqual(mocked_urlopen.call_count, 1)
                if isinstance(response, URLError):
                    self.assertIn("URLError", error)

    def test_missing_or_non_http_image_key_skips_without_downloading(self) -> None:
        bodies = (
            b"[{}]",
            b'[{"src": "/relative.jpg"}]',
            b'[{"src": "ftp://example.test/image.jpg"}]',
            b'[{"other": "https://cdn.example.test/newest.jpg"}]',
        )
        for body in bodies:
            with self.subTest(body=body):
                with tempfile.TemporaryDirectory() as temporary_directory:
                    image_path = Path(temporary_directory) / "image.jpg"
                    with patch(
                        "winterbeelden.downloader.urlopen",
                        return_value=io.BytesIO(body),
                    ) as mocked_urlopen:
                        media, error = download_first_available(
                            self._archive_camera(),
                            datetime(2026, 12, 3, 16, 40),
                            image_path,
                            "ffprobe",
                        )

                self.assertIsNone(media)
                self.assertEqual(error, "no usable jpg was returned")
                self.assertEqual(mocked_urlopen.call_count, 1)

    def test_archive_image_fetch_error_uses_the_previous_timestamp(self) -> None:
        payload = [
            {"src": "https://cdn.example.test/older.jpg"},
            {"src": "https://cdn.example.test/newest.jpg"},
        ]

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=[
                        io.BytesIO(json.dumps(payload).encode()),
                        URLError("Backend fetch failed"),
                        io.BytesIO(b"image"),
                    ],
                ) as mocked_urlopen,
                patch(
                    "winterbeelden.downloader.probe_media",
                    return_value=(1280, 720, None),
                ),
            ):
                media, error = download_first_available(
                    self._archive_camera(),
                    datetime(2026, 12, 3, 16, 40),
                    image_path,
                    "ffprobe",
                )
            downloaded = image_path.read_bytes()

        self.assertEqual(error, "")
        self.assertEqual(downloaded, b"image")
        self.assertEqual(media, DownloadedMedia(image_path, "jpg", 1280, 720, 1))
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/archive?date=2026-12-03",
                "https://cdn.example.test/newest.jpg",
                "https://cdn.example.test/older.jpg",
            ],
        )

    def test_archive_image_fetch_error_stops_after_one_earlier_timestamp(self) -> None:
        payload = [
            {"src": "https://cdn.example.test/oldest.jpg"},
            {"src": "https://cdn.example.test/older.jpg"},
            {"src": "https://cdn.example.test/newest.jpg"},
        ]

        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with patch(
                "winterbeelden.downloader.urlopen",
                side_effect=[
                    io.BytesIO(json.dumps(payload).encode()),
                    URLError("newest failed"),
                    URLError("older failed"),
                ],
            ) as mocked_urlopen:
                media, error = download_first_available(
                    self._archive_camera(),
                    datetime(2026, 12, 3, 16, 40),
                    image_path,
                    "ffprobe",
                )
            self.assertFalse(image_path.exists())

        self.assertIsNone(media)
        self.assertIn("URLError", error)
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/archive?date=2026-12-03",
                "https://cdn.example.test/newest.jpg",
                "https://cdn.example.test/older.jpg",
            ],
        )

    def test_unreadable_archive_image_skips_without_another_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "image.jpg"
            with (
                patch(
                    "winterbeelden.downloader.urlopen",
                    side_effect=[
                        io.BytesIO(b'[{"src": "https://cdn.example.test/newest.jpg"}]'),
                        io.BytesIO(b"not an image"),
                    ],
                ) as mocked_urlopen,
                patch("winterbeelden.downloader.probe_media", return_value=None),
            ):
                media, error = download_first_available(
                    self._archive_camera(),
                    datetime(2026, 12, 3, 16, 40),
                    image_path,
                    "ffprobe",
                )
            self.assertFalse(image_path.exists())

        self.assertIsNone(media)
        self.assertEqual(error, "response was not a readable jpg")
        self.assertEqual(
            [call.args[0].full_url for call in mocked_urlopen.call_args_list],
            [
                "https://example.test/archive?date=2026-12-03",
                "https://cdn.example.test/newest.jpg",
            ],
        )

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
