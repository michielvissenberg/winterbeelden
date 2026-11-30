import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from winterbeelden.constants import RADIO_STATIONS
from winterbeelden.live_radio import (
    build_ffmpeg_command,
    hls_playlist_url,
    main,
    m3u_text,
    newest_film,
    parse_args,
    public_host,
    resolve_video,
    run_stream,
    station_title,
    station_url,
)


class LiveRadioTests(unittest.TestCase):
    def test_parse_args_defaults_to_radio1(self) -> None:
        args = parse_args([])

        self.assertEqual(args.station, "radio1")
        self.assertIsNone(args.video)
        self.assertEqual(args.videos_dir, Path("videos"))
        self.assertEqual(args.host, "127.0.0.1")
        self.assertIsNone(args.advertise_host)
        self.assertEqual(args.port, 8080)
        self.assertIsNone(args.playlist)

    def test_parse_args_accepts_klara_and_video(self) -> None:
        args = parse_args(
            ["--station", "klara", "--video", "film.mp4", "--port", "9000"]
        )

        self.assertEqual(args.station, "klara")
        self.assertEqual(args.video, Path("film.mp4"))
        self.assertEqual(args.port, 9000)

    def test_parse_args_rejects_unknown_station(self) -> None:
        stderr = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(stderr):
            parse_args(["--station", "stubru"])

    def test_station_url_and_title(self) -> None:
        self.assertEqual(station_url("radio1"), RADIO_STATIONS["radio1"])
        self.assertEqual(station_url("klara"), RADIO_STATIONS["klara"])
        self.assertEqual(station_title("radio1"), "Winterbeelden Radio 1")
        self.assertEqual(station_title("klara"), "Winterbeelden Klara")

    def test_station_url_rejects_unknown_station(self) -> None:
        with self.assertRaises(RuntimeError) as raised:
            station_url("stubru")
        self.assertIn("unknown station", str(raised.exception))

    def test_newest_film_picks_latest_date_over_mtime(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            older_date = directory / "winterbeelden_2026-11-27.mp4"
            newer_date = directory / "winterbeelden_2026-11-28.mp4"
            older_date.write_bytes(b"a")
            newer_date.write_bytes(b"b")
            older_date.touch()
            (directory / "other.mp4").write_bytes(b"ignored")
            (directory / "winterbeelden_not-a-date.mp4").write_bytes(b"no")

            self.assertEqual(newest_film(directory), newer_date)

    def test_newest_film_errors_when_empty(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with self.assertRaises(RuntimeError) as raised:
                newest_film(directory)
            self.assertIn("render a film first", str(raised.exception))

    def test_resolve_video_uses_explicit_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            video = directory / "custom.mp4"
            video.write_bytes(b"x")
            self.assertEqual(resolve_video(video, directory), video.resolve())

    def test_resolve_video_errors_when_explicit_path_missing(self) -> None:
        with self.assertRaises(RuntimeError) as raised:
            resolve_video(Path("missing.mp4"), Path("videos"))
        self.assertIn("video file not found", str(raised.exception))

    def test_public_host_uses_bind_host_for_local_playback(self) -> None:
        self.assertEqual(public_host("127.0.0.1", None), "127.0.0.1")
        self.assertEqual(public_host("0.0.0.0", None), "127.0.0.1")
        self.assertEqual(public_host("0.0.0.0", "winterbeelden"), "winterbeelden")

    def test_parse_args_accepts_jellyfin_playlist_target(self) -> None:
        args = parse_args(
            [
                "--host",
                "0.0.0.0",
                "--advertise-host",
                "winterbeelden",
                "--port",
                "8090",
                "--playlist",
                "/iptv/winterbeelden.m3u",
            ]
        )

        self.assertEqual(args.host, "0.0.0.0")
        self.assertEqual(args.advertise_host, "winterbeelden")
        self.assertEqual(args.port, 8090)
        self.assertEqual(args.playlist, Path("/iptv/winterbeelden.m3u"))

    def test_m3u_contains_playlist_url_and_title(self) -> None:
        text = m3u_text("Winterbeelden Radio 1", hls_playlist_url(8080))
        self.assertIn("#EXTM3U", text)
        self.assertIn("Winterbeelden Radio 1", text)
        self.assertIn("http://127.0.0.1:8080/index.m3u8", text)
        jellyfin = m3u_text("Winterbeelden Radio 1", hls_playlist_url(8090, "winterbeelden"))
        self.assertIn("http://winterbeelden:8090/index.m3u8", jellyfin)

    def test_ffmpeg_command_loops_video_and_maps_radio_audio(self) -> None:
        command = build_ffmpeg_command(
            "ffmpeg",
            Path("videos/winterbeelden_2026-11-28.mp4"),
            RADIO_STATIONS["radio1"],
            Path("/tmp/index.m3u8"),
        )

        self.assertEqual(command[0], "ffmpeg")
        self.assertIn("-stream_loop", command)
        self.assertEqual(command[command.index("-stream_loop") + 1], "-1")
        self.assertIn("-re", command)
        video_index = command.index("-i")
        self.assertEqual(
            command[video_index + 1],
            "videos/winterbeelden_2026-11-28.mp4",
        )
        audio_index = command.index("-i", video_index + 1)
        self.assertEqual(command[audio_index + 1], RADIO_STATIONS["radio1"])
        self.assertIn("-c:v", command)
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        map_indexes = [index for index, value in enumerate(command) if value == "-map"]
        self.assertEqual(command[map_indexes[0] + 1], "0:v:0")
        self.assertEqual(command[map_indexes[1] + 1], "1:a:0")
        self.assertIn("hls", command)
        self.assertEqual(command[-1], "/tmp/index.m3u8")

    def test_run_stream_restarts_when_ffmpeg_exits(self) -> None:
        stop = __import__("threading").Event()
        calls = {"count": 0}

        class FakeProcess:
            def __init__(self) -> None:
                self._polls = 0

            def poll(self) -> int | None:
                self._polls += 1
                return 1 if self._polls > 1 else None

        def fake_popen(_command: list[str]) -> FakeProcess:
            calls["count"] += 1
            if calls["count"] >= 2:
                stop.set()
            return FakeProcess()

        with contextlib.redirect_stderr(io.StringIO()):
            run_stream(
                "ffmpeg",
                Path("film.mp4"),
                RADIO_STATIONS["radio1"],
                Path("/tmp"),
                stop,
                popen=fake_popen,
                sleep=lambda _seconds: None,
            )
        self.assertGreaterEqual(calls["count"], 2)

    def test_main_reports_missing_video(self) -> None:
        stderr = io.StringIO()
        with (
            patch("winterbeelden.live_radio.require_ffmpeg", return_value="ffmpeg"),
            patch("sys.stderr", stderr),
        ):
            result = main(["--video", "missing.mp4"])

        self.assertEqual(result, 1)
        self.assertIn("Error:", stderr.getvalue())
        self.assertIn("video file not found", stderr.getvalue())
