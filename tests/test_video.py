import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from winterbeelden.constants import (
    FPS,
    FRAME_HEIGHT,
    FRAME_WIDTH,
    OVERLAY_MARGIN,
    PAN_SECONDS,
    STILL_SECONDS,
    VIDEO_CRF,
    VIDEO_ENCODER,
    VIDEO_PRESET,
    VIDEO_SECONDS,
)
from winterbeelden.models import DownloadedMedia, ForecastBar, ForecastDay, Overlay
from winterbeelden.video import (
    combine_clips,
    forecast_layout,
    logo_overlay_graph,
    make_filter,
    make_video_filter,
    render_clip,
    run_ffmpeg,
    segment_seconds,
)


class VideoTests(unittest.TestCase):
    def test_segment_duration_changes_at_16_by_9_boundary(self) -> None:
        self.assertEqual(segment_seconds(1920, 1080), STILL_SECONDS)
        self.assertEqual(segment_seconds(2560, 1440), STILL_SECONDS)
        self.assertEqual(segment_seconds(2561, 1440), PAN_SECONDS)

    def test_pan_filter_sweeps_across_source_width(self) -> None:
        frame_count = PAN_SECONDS * FPS
        video_filter = make_filter(2560, 1080, frame_count)

        self.assertIn(f"scale=-2:{FRAME_HEIGHT}", video_filter)
        self.assertIn(f"(in_w-out_w)*n/{frame_count - 1}", video_filter)
        self.assertIn("(in_h-out_h)/2", video_filter)

    def test_still_filter_centers_image(self) -> None:
        video_filter = make_filter(1920, 1080, 300)

        self.assertIn(f"scale={FRAME_WIDTH}:-2", video_filter)
        self.assertIn("x='(in_w-out_w)/2'", video_filter)
        self.assertIn("y='(in_h-out_h)/2'", video_filter)

    def test_render_clip_uses_expected_frame_count_and_duration(self) -> None:
        image = DownloadedMedia(Path("source.jpg"), "jpg", 2560, 1080, 1)
        with patch("winterbeelden.video.run_ffmpeg") as run_mock:
            duration = render_clip(image, Path("clip.mp4"), "ffmpeg")

        command = run_mock.call_args.args[0]
        self.assertEqual(duration, PAN_SECONDS)
        self.assertEqual(command[command.index("-frames:v") + 1], str(PAN_SECONDS * FPS))
        self.assertIn(VIDEO_ENCODER, command)
        self.assertEqual(command[command.index("-preset") + 1], VIDEO_PRESET)
        self.assertEqual(command[command.index("-crf") + 1], str(VIDEO_CRF))
        self.assertNotIn("-rc", command)
        self.assertNotIn("-cq", command)
        self.assertEqual(command[command.index("-vf") + 1], make_filter(2560, 1080, 900))
        self.assertNotIn("-filter_complex", command)

    def test_render_video_uses_configured_prefix_without_audio(self) -> None:
        video = DownloadedMedia(Path("source.mp4"), "mp4", 2560, 1440, 1, 90.0)
        with patch("winterbeelden.video.run_ffmpeg") as run_mock:
            duration = render_clip(video, Path("clip.mp4"), "ffmpeg")

        command = run_mock.call_args.args[0]
        self.assertEqual(duration, VIDEO_SECONDS)
        self.assertEqual(command[command.index("-frames:v") + 1], str(VIDEO_SECONDS * FPS))
        self.assertEqual(command[command.index("-vf") + 1], make_video_filter())
        self.assertNotIn("-filter_complex", command)
        self.assertIn("-an", command)

    def test_render_clip_fits_logo_in_the_top_right(self) -> None:
        logo = Path("assets/logos/val-thorens.png")
        cases = (
            DownloadedMedia(Path("source.jpg"), "jpg", 2560, 1080, 1),
            DownloadedMedia(Path("source.mp4"), "mp4", 2560, 1440, 1, 45.0),
        )
        for media in cases:
            with self.subTest(media_type=media.media_type):
                with patch("winterbeelden.video.run_ffmpeg") as run_mock:
                    render_clip(media, Path("clip.mp4"), "ffmpeg", Overlay(logo=logo))

                command = run_mock.call_args.args[0]
                logo_index = command.index(str(logo))
                if media.media_type == "jpg":
                    frame_count = segment_seconds(media.width, media.height) * 30
                    video_filter = make_filter(media.width, media.height, frame_count)
                else:
                    video_filter = make_video_filter()
                self.assertEqual(command[logo_index - 1], "-i")
                self.assertEqual(command[logo_index - 2], "1")
                self.assertEqual(command[logo_index - 3], "-loop")
                self.assertNotIn("-vf", command)
                graph = command[command.index("-filter_complex") + 1]
                self.assertEqual(graph, logo_overlay_graph(video_filter))
                self.assertIn("scale=220:110:force_original_aspect_ratio=decrease", graph)
                self.assertIn("overlay=x=main_w-overlay_w-32:y=32", graph)

    def test_render_clip_pins_the_map_to_the_top_left(self) -> None:
        map_path = Path("assets/maps/VT_Tyrolienne.png")
        logo = Path("assets/logos/val-thorens.png")
        cases = (
            DownloadedMedia(Path("source.jpg"), "jpg", 2560, 1080, 1),
            DownloadedMedia(Path("source.mp4"), "mp4", 2560, 1440, 1, 45.0),
        )
        for media in cases:
            with self.subTest(media_type=media.media_type):
                with patch("winterbeelden.video.run_ffmpeg") as run_mock:
                    render_clip(
                        media,
                        Path("clip.mp4"),
                        "ffmpeg",
                        Overlay(logo=logo, map=map_path),
                    )

                command = run_mock.call_args.args[0]
                map_index = command.index(str(map_path))
                logo_index = command.index(str(logo))
                self.assertLess(map_index, logo_index)
                self.assertEqual(command[map_index - 1], "-i")
                self.assertEqual(command[map_index - 2], "1")
                self.assertEqual(command[map_index - 3], "-loop")
                self.assertNotIn("-vf", command)
                graph = command[command.index("-filter_complex") + 1]
                self.assertIn("scale=-1:220:flags=lanczos", graph)
                map_at = graph.index("overlay=x=32:y=32:format=auto")
                logo_at = graph.index("overlay=x=main_w-overlay_w-32:y=32")
                self.assertLess(map_at, logo_at)

    def test_render_video_uses_entire_short_clip(self) -> None:
        video = DownloadedMedia(Path("source.mp4"), "mp4", 1280, 720, 1, 8.5)
        with patch("winterbeelden.video.run_ffmpeg") as run_mock:
            duration = render_clip(video, Path("clip.mp4"), "ffmpeg")

        command = run_mock.call_args.args[0]
        self.assertEqual(duration, 8.5)
        self.assertEqual(command[command.index("-frames:v") + 1], "255")

    def test_run_ffmpeg_reports_missing_binary(self) -> None:
        with patch(
            "winterbeelden.video.subprocess.run",
            side_effect=FileNotFoundError("ffmpeg"),
        ):
            with self.assertRaisesRegex(RuntimeError, "could not run FFmpeg"):
                run_ffmpeg(["ffmpeg"], "rendering a clip")

    def test_run_ffmpeg_includes_failure_details(self) -> None:
        result = subprocess.CompletedProcess(["ffmpeg"], 1, "", "render failed")
        with patch("winterbeelden.video.subprocess.run", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                run_ffmpeg(["ffmpeg"], "rendering a clip")

    def test_forecast_bar_hugs_the_bottom_right(self) -> None:
        days = (
            ForecastDay("za", "snow", -8, -2),
            ForecastDay("zo", "overcast", -6, 1),
            ForecastDay("ma", "clear", -4, 3),
        )
        full = forecast_layout(ForecastBar("Val Thorens", 3200, days))
        without_rows = forecast_layout(ForecastBar("Val Thorens", 3200, None))
        without_altitude = forecast_layout(ForecastBar("Saint-Sorlin-d'Arves", None, days))

        self.assertEqual(full.box_x, FRAME_WIDTH - full.box_w - OVERLAY_MARGIN)
        self.assertEqual(full.box_y, FRAME_HEIGHT - full.box_h - OVERLAY_MARGIN)
        self.assertLess(without_rows.box_h, full.box_h)
        self.assertLess(without_altitude.box_h, full.box_h)
        self.assertFalse(any(line.text.endswith(" m") for line in without_altitude.lines))
        self.assertIn("3200 m", [line.text for line in full.lines])

        image = DownloadedMedia(Path("source.jpg"), "jpg", 1920, 1080, 1)
        font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        with patch("winterbeelden.video.find_font", return_value=font):
            with patch("winterbeelden.video.run_ffmpeg") as run_mock:
                render_clip(image, Path("clip.mp4"), "ffmpeg", Overlay(forecast=ForecastBar("Val Thorens", 3200, days)))

        command = run_mock.call_args.args[0]
        graph = command[command.index("-filter_complex") + 1]
        self.assertNotIn("-vf", command)
        self.assertIn(f"drawbox=x={full.box_x}:y={full.box_y}:w={full.box_w}:h={full.box_h}", graph)
        self.assertIn("text=Val Thorens:", graph)
        self.assertIn("text=3200 m:", graph)
        self.assertIn("text=za:", graph)
        self.assertIn("text=-8°:", graph)
        self.assertIn("text=-2°:", graph)
        self.assertIn("scale=36:36", graph)
        self.assertTrue(any(str(part).endswith("icons/snow.png") for part in command))
        self.assertIn(
            "text=Saint-Sorlin-d\\\\\\'Arves",
            self._graph(ForecastBar("Saint-Sorlin-d'Arves", 2300, days), font),
        )

    def test_missing_font_skips_forecast_text(self) -> None:
        days = (ForecastDay("za", "snow", -8, -2),)
        image = DownloadedMedia(Path("source.jpg"), "jpg", 1920, 1080, 1)
        with (
            patch("winterbeelden.video.find_font", return_value=None),
            patch("winterbeelden.video.run_ffmpeg") as run_mock,
            patch("winterbeelden.video._font_warning_printed", False),
        ):
            render_clip(image, Path("clip.mp4"), "ffmpeg", Overlay(forecast=ForecastBar("Val Thorens", 3200, days)))

        graph = run_mock.call_args.args[0][run_mock.call_args.args[0].index("-filter_complex") + 1]
        self.assertNotIn("drawtext", graph)
        self.assertIn("drawbox=", graph)
        self.assertIn("scale=36:36", graph)

    def _graph(self, bar: ForecastBar, font: Path) -> str:
        image = DownloadedMedia(Path("source.jpg"), "jpg", 1920, 1080, 1)
        with patch("winterbeelden.video.find_font", return_value=font):
            with patch("winterbeelden.video.run_ffmpeg") as run_mock:
                render_clip(image, Path("clip.mp4"), "ffmpeg", Overlay(forecast=bar))
        command = run_mock.call_args.args[0]
        return command[command.index("-filter_complex") + 1]

    def test_combine_clips_writes_ordered_relative_list_and_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            clips = [root / "clip-000.mp4", root / "clip-001.mp4"]
            list_path = root / "clips.txt"
            output_path = root / "output.mp4"
            with patch("winterbeelden.video.run_ffmpeg") as run_mock:
                combine_clips(clips, list_path, output_path, "ffmpeg")

            self.assertEqual(
                list_path.read_text(encoding="utf-8"),
                "file 'clip-000.mp4'\nfile 'clip-001.mp4'\n",
            )
            self.assertEqual(run_mock.call_args.args[0][-1], str(output_path))


if __name__ == "__main__":
    unittest.main()
