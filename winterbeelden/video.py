"""FFmpeg helpers for rendering and joining webcam video segments."""

import subprocess
from pathlib import Path

from winterbeelden.constants import (
    FPS,
    FRAME_HEIGHT,
    FRAME_WIDTH,
    PAN_SECONDS,
    STILL_SECONDS,
    VIDEO_CRF,
    VIDEO_PRESET,
    VIDEO_SECONDS,
)
from winterbeelden.models import DownloadedMedia


def segment_seconds(width: int, height: int) -> int:
    return PAN_SECONDS if width * FRAME_HEIGHT > height * FRAME_WIDTH else STILL_SECONDS


def make_filter(width: int, height: int, frames: int) -> str:
    if width * FRAME_HEIGHT > height * FRAME_WIDTH:
        scale = f"scale=-2:{FRAME_HEIGHT}"
        crop_x = f"(in_w-out_w)*n/{frames - 1}"
        crop_y = "(in_h-out_h)/2"
    else:
        scale = f"scale={FRAME_WIDTH}:-2"
        crop_x = "(in_w-out_w)/2"
        crop_y = "(in_h-out_h)/2"
    return (
        f"{scale},crop={FRAME_WIDTH}:{FRAME_HEIGHT}:"
        f"x='{crop_x}':y='{crop_y}',setsar=1,format=yuv420p"
    )


def make_video_filter() -> str:
    return (
        f"fps={FPS},scale={FRAME_WIDTH}:{FRAME_HEIGHT}:"
        f"force_original_aspect_ratio=increase,crop={FRAME_WIDTH}:{FRAME_HEIGHT},"
        "setsar=1,format=yuv420p"
    )


def run_ffmpeg(command: list[str], description: str) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise RuntimeError(f"could not run FFmpeg while {description}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip()[-2000:] or "no error details provided"
        raise RuntimeError(f"FFmpeg failed while {description}:\n{detail}")


def render_clip(
    media: DownloadedMedia,
    clip_path: Path,
    ffmpeg: str,
) -> float:
    if media.media_type == "jpg":
        duration = segment_seconds(media.width, media.height)
        frame_count = duration * FPS
        video_filter = make_filter(media.width, media.height, frame_count)
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-loop",
            "1",
            "-framerate",
            str(FPS),
            "-i",
            str(media.path),
            "-vf",
            video_filter,
            "-frames:v",
            str(frame_count),
        ]
    else:
        if media.duration is None or media.duration <= 0:
            raise ValueError(f"{media.path.name} has no valid video duration")
        frame_count = max(1, min(VIDEO_SECONDS * FPS, int(media.duration * FPS)))
        duration = frame_count / FPS
        video_filter = make_video_filter()
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(media.path),
            "-vf",
            video_filter,
            "-frames:v",
            str(frame_count),
        ]

    command.extend(
        [
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            VIDEO_PRESET,
            "-crf",
            str(VIDEO_CRF),
            "-pix_fmt",
            "yuv420p",
            str(clip_path),
        ]
    )
    run_ffmpeg(command, f"rendering {clip_path.name}")
    return duration


def combine_clips(clips: list[Path], list_path: Path, output_path: Path, ffmpeg: str) -> None:
    list_path.write_text(
        "".join(f"file '{clip.name}'\n" for clip in clips),
        encoding="utf-8",
    )
    run_ffmpeg(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(list_path),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ],
        "joining webcam segments",
    )
