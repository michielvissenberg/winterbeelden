"""Command-line interface and webcam video-generation workflow."""

import argparse
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time
from pathlib import Path

from winterbeelden.config import load_config, parse_capture_time
from winterbeelden.downloader import download_first_available
from winterbeelden.models import Area, DownloadedMedia, ForecastBar, Overlay, Webcam
from winterbeelden.video import combine_clips, render_clip
from winterbeelden.weather import ForecastCache


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_config = Path(__file__).resolve().parents[1] / "webcams.json"
    parser = argparse.ArgumentParser(
        description="Build a slow-pan webcam video from date/time URL templates."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config,
        help=f"webcam JSON file (default: {default_config.name})",
    )
    parser.add_argument(
        "--time",
        type=parse_capture_time,
        default=time(10, 0),
        metavar="HH:MM",
        help="local capture time to search from (default: 10:00)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("videos"),
        help="directory for dated MP4 output (default: videos)",
    )
    return parser.parse_args(argv)


def require_media_tools() -> tuple[str, str]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    missing = [name for name, path in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if path is None]
    if missing:
        missing_list = " and ".join(missing)
        raise RuntimeError(
            f"{missing_list} not found; install FFmpeg (which provides both commands) "
            "and make sure it is on PATH"
        )
    if ffmpeg is None or ffprobe is None:
        raise RuntimeError("could not locate FFmpeg media tools")
    return ffmpeg, ffprobe


def _download_details(webcam: Webcam, media: DownloadedMedia) -> str:
    details = f"{media.width}x{media.height}"
    if media.media_type == "mp4" and media.duration is not None:
        details += f", {media.duration:.1f}s"
    if not webcam.latest_url:
        if "{minute}" in webcam.url_template:
            details += f", candidate {media.attempt}/{webcam.search_minutes}"
        else:
            details += ", direct URL"
    return details


def _download_webcam(
    webcam: Webcam,
    index: int,
    anchor: datetime,
    work_dir: Path,
    ffprobe: str,
) -> tuple[DownloadedMedia | None, str]:
    source_path = work_dir / f"source-{index:03d}.{webcam.media_type}"
    return download_first_available(webcam, anchor, source_path, ffprobe)


def _render_downloaded(
    webcam: Webcam,
    index: int,
    media: DownloadedMedia,
    areas: dict[str, Area],
    forecasts: ForecastCache,
    work_dir: Path,
    ffmpeg: str,
) -> tuple[Path, float]:
    print(f"Downloaded {webcam.name} ({_download_details(webcam, media)})")
    clip_path = work_dir / f"clip-{index:03d}.mp4"
    overlay = build_overlay(webcam, areas, forecasts)
    duration = render_clip(media, clip_path, ffmpeg, overlay)
    media.path.unlink(missing_ok=True)
    return clip_path, duration


def _process_webcam(
    webcam: Webcam,
    index: int,
    anchor: datetime,
    areas: dict[str, Area],
    forecasts: ForecastCache,
    work_dir: Path,
    ffmpeg: str,
    ffprobe: str,
) -> tuple[Path | None, float]:
    media, error = _download_webcam(webcam, index, anchor, work_dir, ffprobe)
    if media is None:
        print(f"SKIP {webcam.name}: {error}")
        return None, 0.0
    return _render_downloaded(webcam, index, media, areas, forecasts, work_dir, ffmpeg)


def forecast_bar_for(
    webcam: Webcam,
    areas: dict[str, Area],
    forecasts: ForecastCache,
) -> ForecastBar | None:
    if webcam.altitude_m is None or webcam.area is None:
        return None
    area = areas.get(webcam.area)
    if area is None:
        return None
    days = forecasts.lookup(area.latitude, area.longitude, webcam.altitude_m)
    if days is None:
        print(
            f"Warning: {webcam.name} weather forecast unavailable; "
            "rendering the area name only"
        )
    return ForecastBar(name=area.name, altitude_m=webcam.altitude_m, days=days)


def build_overlay(
    webcam: Webcam,
    areas: dict[str, Area],
    forecasts: ForecastCache,
) -> Overlay | None:
    logo = logo_for(webcam, areas)
    forecast = forecast_bar_for(webcam, areas, forecasts)
    map_image = map_for(webcam)
    if logo is None and forecast is None and map_image is None:
        return None
    return Overlay(logo=logo, forecast=forecast, map=map_image)


def map_for(webcam: Webcam) -> Path | None:
    path = webcam.map
    if path is None:
        return None
    if not path.is_file():
        print(f"Warning: {webcam.name} map not found at {path}; rendering without a map")
        return None
    if not os.access(path, os.R_OK):
        print(f"Warning: {webcam.name} map could not be read at {path}; rendering without a map")
        return None
    return path


def logo_for(webcam: Webcam, areas: dict[str, Area]) -> Path | None:
    if webcam.area is None:
        return None
    area = areas.get(webcam.area)
    if area is None:
        print(f"Warning: {webcam.name} has unknown area {webcam.area!r}; rendering without a logo")
        return None
    if area.logo is None:
        return None
    if not area.logo.is_file():
        print(f"Warning: {webcam.name} logo not found at {area.logo}; rendering without a logo")
        return None
    return area.logo


def run(args: argparse.Namespace) -> int:
    webcams, areas = load_config(args.config)
    ffmpeg, ffprobe = require_media_tools()
    now = datetime.now()
    anchor = now.replace(
        hour=args.time.hour,
        minute=args.time.minute,
        second=0,
        microsecond=0,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir = args.output_dir.resolve()
    output_path = args.output_dir / f"winterbeelden_{now:%Y-%m-%d}.mp4"
    print(
        f"Checking {len(webcams)} webcams for media from "
        f"{anchor:%Y-%m-%d %H:%M} local time..."
    )

    with tempfile.TemporaryDirectory(
        prefix=".winterbeelden-",
        dir=args.output_dir,
    ) as temporary_directory:
        work_dir = Path(temporary_directory)
        clips: list[Path] = []
        total_seconds = 0.0
        succeeded = 0
        forecasts = ForecastCache()
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending = (
                executor.submit(_download_webcam, webcams[0], 0, anchor, work_dir, ffprobe)
                if webcams
                else None
            )
            for index, webcam in enumerate(webcams):
                if pending is None:
                    raise RuntimeError(f"download for {webcam.name} was not started")
                media, error = pending.result()
                if index + 1 < len(webcams):
                    pending = executor.submit(
                        _download_webcam,
                        webcams[index + 1],
                        index + 1,
                        anchor,
                        work_dir,
                        ffprobe,
                    )
                else:
                    pending = None
                if media is None:
                    print(f"SKIP {webcam.name}: {error}")
                    continue
                clip_path, seconds = _render_downloaded(
                    webcam,
                    index,
                    media,
                    areas,
                    forecasts,
                    work_dir,
                    ffmpeg,
                )
                clips.append(clip_path)
                total_seconds += seconds
                succeeded += 1

        if not clips:
            raise RuntimeError("no usable webcam media were found; no video was created")

        temporary_output = work_dir / "combined.mp4"
        combine_clips(
            clips,
            work_dir / "clips.txt",
            temporary_output,
            ffmpeg,
        )
        temporary_output.replace(output_path)

    print(
        f"Created {output_path} with {succeeded}/{len(webcams)} webcams "
        f"({round(total_seconds) // 60}m {round(total_seconds) % 60:02d}s)."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return run(args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
