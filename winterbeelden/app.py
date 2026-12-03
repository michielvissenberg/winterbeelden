"""Command-line interface and webcam video-generation workflow."""

import argparse
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time
from pathlib import Path

from winterbeelden.config import load_config, parse_capture_time
from winterbeelden.constants import DOWNLOAD_WORKERS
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


def _download_webcams(
    webcams: list[Webcam],
    anchor: datetime,
    work_dir: Path,
    ffprobe: str,
) -> dict[int, tuple[Webcam, DownloadedMedia | None, str]]:
    results: dict[int, tuple[Webcam, DownloadedMedia | None, str]] = {}
    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as executor:
        future_to_index = {
            executor.submit(
                download_first_available,
                webcam,
                anchor,
                work_dir / f"source-{index:03d}.{webcam.media_type}",
                ffprobe,
            ): index
            for index, webcam in enumerate(webcams)
        }
        for future in as_completed(future_to_index):
            index = future_to_index[future]
            image, error = future.result()
            webcam = webcams[index]
            results[index] = (webcam, image, error)
            if image is None:
                print(f"SKIP {webcam.name}: {error}")
            else:
                details = f"{image.width}x{image.height}"
                if image.media_type == "mp4" and image.duration is not None:
                    details += f", {image.duration:.1f}s"
                if not webcam.latest_url:
                    if "{minute}" in webcam.url_template:
                        details += f", candidate {image.attempt}/{webcam.search_minutes}"
                    else:
                        details += ", direct URL"
                print(f"Downloaded {webcam.name} ({details})")
    return results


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
    if logo is None and forecast is None:
        return None
    return Overlay(logo=logo, forecast=forecast)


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


def _render_webcams(
    webcams: list[Webcam],
    areas: dict[str, Area],
    results: dict[int, tuple[Webcam, DownloadedMedia | None, str]],
    work_dir: Path,
    ffmpeg: str,
) -> tuple[list[Path], float, int]:
    clips: list[Path] = []
    total_seconds = 0.0
    succeeded = 0
    forecasts = ForecastCache()
    for index in range(len(webcams)):
        webcam, media, _ = results[index]
        if media is None:
            continue
        clip_path = work_dir / f"clip-{index:03d}.mp4"
        overlay = build_overlay(webcam, areas, forecasts)
        total_seconds += render_clip(media, clip_path, ffmpeg, overlay)
        clips.append(clip_path)
        succeeded += 1
    return clips, total_seconds, succeeded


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
        results = _download_webcams(webcams, anchor, work_dir, ffprobe)
        clips, total_seconds, succeeded = _render_webcams(
            webcams,
            areas,
            results,
            work_dir,
            ffmpeg,
        )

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
