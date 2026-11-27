import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from winterbeelden.models import DownloadedMedia
from winterbeelden.video import (
    combine_clips,
    make_filter,
    make_video_filter,
    render_clip,
    run_ffmpeg,
    segment_seconds,
)


class VideoTests(unittest.TestCase):
    def test_segment_duration_changes_at_16_by_9_boundary(self) -> None:
        self.assertEqual(segment_seconds(1920, 1080), 10)
        self.assertEqual(segment_seconds(2560, 1440), 10)
        self.assertEqual(segment_seconds(2561, 1440), 30)

    def test_pan_filter_sweeps_across_source_width(self) -> None:
        video_filter = make_filter(2560, 1080, 900)

        self.assertIn("scale=-2:1080", video_filter)
        self.assertIn("(in_w-out_w)*n/899", video_filter)
        self.assertIn("(in_h-out_h)/2", video_filter)

    def test_still_filter_centers_image(self) -> None:
        video_filter = make_filter(1920, 1080, 300)

        self.assertIn("scale=1920:-2", video_filter)
        self.assertIn("x='(in_w-out_w)/2'", video_filter)
        self.assertIn("y='(in_h-out_h)/2'", video_filter)

    def test_render_clip_uses_expected_frame_count_and_duration(self) -> None:
        image = DownloadedMedia(Path("source.jpg"), "jpg", 2560, 1080, 1)
        with patch("winterbeelden.video.run_ffmpeg") as run_mock:
            duration = render_clip(image, Path("clip.mp4"), "ffmpeg")

        command = run_mock.call_args.args[0]
        self.assertEqual(duration, 30)
        self.assertEqual(command[command.index("-frames:v") + 1], "900")
        self.assertIn("libx264", command)
        self.assertEqual(command[command.index("-crf") + 1], "18")
        self.assertEqual(command[command.index("-preset") + 1], "medium")

    def test_render_video_uses_first_30_seconds_without_audio(self) -> None:
        video = DownloadedMedia(Path("source.mp4"), "mp4", 2560, 1440, 1, 45.0)
        with patch("winterbeelden.video.run_ffmpeg") as run_mock:
            duration = render_clip(video, Path("clip.mp4"), "ffmpeg")

        command = run_mock.call_args.args[0]
        self.assertEqual(duration, 30)
        self.assertEqual(command[command.index("-frames:v") + 1], "900")
        self.assertEqual(command[command.index("-vf") + 1], make_video_filter())
        self.assertIn("-an", command)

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
