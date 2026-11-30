"""FFmpeg helpers for rendering and joining webcam video segments."""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from winterbeelden.constants import (
    FPS,
    FRAME_HEIGHT,
    FRAME_WIDTH,
    LOGO_BOX_HEIGHT,
    LOGO_BOX_WIDTH,
    OVERLAY_MARGIN,
    PAN_SECONDS,
    STILL_SECONDS,
    VIDEO_CRF,
    VIDEO_ENCODER,
    VIDEO_PRESET,
    VIDEO_SECONDS,
)
from winterbeelden.models import DownloadedMedia, ForecastBar, Overlay
from winterbeelden.weather import icon_path

FORECAST_BOX_WIDTH = 340
FORECAST_PAD_X = 18
FORECAST_PAD_TOP = 14
FORECAST_PAD_BOTTOM = 14
FORECAST_NAME_SIZE = 30
FORECAST_NAME_BLOCK = 36
FORECAST_ALT_SIZE = 22
FORECAST_ALT_BLOCK = 28
FORECAST_ROW_SIZE = 26
FORECAST_ROW_BLOCK = 44
FORECAST_ICON_SIZE = 36
FORECAST_HEADER_GAP = 10
FORECAST_TEMP_COLUMN = 76

_FONT_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    Path("/usr/share/fonts/liberation/LiberationSans-Regular.ttf"),
)
_font_warning_printed = False


@dataclass(frozen=True)
class DrawnText:
    text: str
    x: int
    y: int
    size: int
    color: str
    align: str = "left"


@dataclass(frozen=True)
class ForecastLayout:
    box_x: int
    box_y: int
    box_w: int
    box_h: int
    lines: tuple[DrawnText, ...]
    icons: tuple[tuple[str, int, int], ...]
    separator_y: int | None


def forecast_layout(bar: ForecastBar) -> ForecastLayout:
    days = () if bar.days is None else bar.days
    cursor = FORECAST_PAD_TOP + FORECAST_NAME_BLOCK
    altitude_y: int | None = None
    if bar.altitude_m is not None:
        cursor += 2
        altitude_y = cursor
        cursor += FORECAST_ALT_BLOCK
    separator_y: int | None = None
    row_tops: list[int] = []
    if days:
        cursor += FORECAST_HEADER_GAP
        separator_y = cursor
        cursor += 9
        for _day in days:
            row_tops.append(cursor)
            cursor += FORECAST_ROW_BLOCK
    cursor += FORECAST_PAD_BOTTOM
    box_h = cursor
    box_x = FRAME_WIDTH - FORECAST_BOX_WIDTH - OVERLAY_MARGIN
    box_y = FRAME_HEIGHT - box_h - OVERLAY_MARGIN
    lines = [
        DrawnText(
            bar.name,
            box_x + FORECAST_PAD_X,
            box_y + FORECAST_PAD_TOP,
            FORECAST_NAME_SIZE,
            "white",
        )
    ]
    if altitude_y is not None:
        lines.append(
            DrawnText(
                f"{bar.altitude_m} m",
                box_x + FORECAST_PAD_X,
                box_y + altitude_y,
                FORECAST_ALT_SIZE,
                "0xD5DDE6",
            )
        )
    icons: list[tuple[str, int, int]] = []
    right = box_x + FORECAST_BOX_WIDTH - FORECAST_PAD_X
    minimum_right = right - FORECAST_TEMP_COLUMN
    for day, row_top in zip(days, row_tops):
        text_y = box_y + row_top + (FORECAST_ROW_BLOCK - FORECAST_ROW_SIZE) // 2
        lines.append(
            DrawnText(day.weekday, box_x + FORECAST_PAD_X, text_y, FORECAST_ROW_SIZE, "0xF4F7FA")
        )
        lines.append(
            DrawnText(f"{day.minimum}°", minimum_right, text_y, FORECAST_ROW_SIZE, "0xC9D3DE", "right")
        )
        lines.append(DrawnText(f"{day.maximum}°", right, text_y, FORECAST_ROW_SIZE, "white", "right"))
        icons.append(
            (
                day.icon,
                box_x + FORECAST_PAD_X + 46,
                box_y + row_top + (FORECAST_ROW_BLOCK - FORECAST_ICON_SIZE) // 2,
            )
        )
    return ForecastLayout(
        box_x,
        box_y,
        FORECAST_BOX_WIDTH,
        box_h,
        tuple(lines),
        tuple(icons),
        None if separator_y is None else box_y + separator_y,
    )


def find_font() -> Path | None:
    for path in _FONT_CANDIDATES:
        if path.is_file():
            return path
    fc_match = shutil.which("fc-match")
    if fc_match is None:
        return None
    for query, prefix in (
        ("DejaVu Sans:style=Book", "dejavusans"),
        ("Liberation Sans:style=Regular", "liberationsans"),
    ):
        result = subprocess.run(
            [fc_match, "-f", "%{file}", query],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            continue
        path = Path(result.stdout.strip())
        name = path.name.lower().replace("-", "")
        if not path.is_file() or not name.startswith(prefix):
            continue
        if "mono" in name or "condensed" in name or "narrow" in name:
            continue
        return path
    return None


def warn_missing_font() -> None:
    global _font_warning_printed
    if _font_warning_printed:
        return
    _font_warning_printed = True
    print("Warning: DejaVu Sans and Liberation Sans were not found; forecast labels were skipped")


def escape_filter_value(value: str) -> str:
    """Escape text for a filtergraph passed as one FFmpeg argument."""
    option = "".join(f"\\{char}" if char in "\\':" else char for char in value)
    return "".join(f"\\{char}" if char in "\\'[],;" else char for char in option)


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


def logo_overlay_graph(video_filter: str) -> str:
    return (
        f"[0:v]{video_filter}[base];"
        f"[1:v]scale={LOGO_BOX_WIDTH}:{LOGO_BOX_HEIGHT}:"
        "force_original_aspect_ratio=decrease[logo];"
        f"[base][logo]overlay=x=main_w-overlay_w-{OVERLAY_MARGIN}:y={OVERLAY_MARGIN}[v]"
    )


def _drawtext(line: DrawnText, font: Path) -> str:
    x_expr = str(line.x) if line.align == "left" else f"{line.x}-text_w"
    return (
        "drawtext="
        f"fontfile={escape_filter_value(str(font))}:"
        f"text={escape_filter_value(line.text)}:"
        f"fontsize={line.size}:fontcolor={line.color}:"
        f"x={x_expr}:y={line.y}:expansion=none"
    )


def _forecast_chain(
    layout: ForecastLayout,
    font: Path | None,
    icon_indexes: list[int | None],
) -> tuple[str, str]:
    filters = [
        (
            f"drawbox=x={layout.box_x}:y={layout.box_y}:w={layout.box_w}:h={layout.box_h}:"
            "color=0x0E141B@0.82:t=fill"
        ),
        (
            f"drawbox=x={layout.box_x}:y={layout.box_y}:w={layout.box_w}:h={layout.box_h}:"
            "color=white@0.20:t=1"
        ),
    ]
    if layout.separator_y is not None:
        filters.append(
            f"drawbox=x={layout.box_x + 16}:y={layout.separator_y}:w={layout.box_w - 32}:h=1:"
            "color=white@0.22:t=fill"
        )
    if font is not None:
        filters.extend(_drawtext(line, font) for line in layout.lines)
    chain = "[base]" + ",".join(filters) + "[card]"
    current = "card"
    icon_slot = 0
    for icon_index, (_name, icon_x, icon_y) in zip(icon_indexes, layout.icons):
        if icon_index is None:
            continue
        chain += (
            f";[{icon_index}:v]scale={FORECAST_ICON_SIZE}:{FORECAST_ICON_SIZE}:flags=lanczos,"
            f"format=rgba[icon{icon_slot}];"
            f"[{current}][icon{icon_slot}]overlay={icon_x}:{icon_y}:format=auto[row{icon_slot}]"
        )
        current = f"row{icon_slot}"
        icon_slot += 1
    return chain, current


def overlay_inputs_and_graph(
    video_filter: str,
    overlay: Overlay | None,
) -> tuple[list[str], str | None]:
    if overlay is None:
        return [], None
    font = find_font() if overlay.forecast is not None else None
    layout = None
    if overlay.forecast is not None:
        if font is None:
            warn_missing_font()
        if font is not None or overlay.forecast.days:
            layout = forecast_layout(overlay.forecast)
    if layout is None:
        if overlay.logo is None:
            return [], None
        return ["-loop", "1", "-i", str(overlay.logo)], logo_overlay_graph(video_filter)

    extra: list[str] = []
    next_index = 1
    logo_index: int | None = None
    if overlay.logo is not None:
        extra.extend(["-loop", "1", "-i", str(overlay.logo)])
        logo_index = next_index
        next_index += 1
    icon_indexes: list[int | None] = []
    seen_missing: set[str] = set()
    for icon_name, _x, _y in layout.icons:
        path = icon_path(icon_name)
        if not path.is_file():
            if icon_name not in seen_missing:
                print(f"Warning: weather icon {icon_name} is missing; that symbol was skipped")
                seen_missing.add(icon_name)
            icon_indexes.append(None)
            continue
        extra.extend(["-loop", "1", "-i", str(path)])
        icon_indexes.append(next_index)
        next_index += 1

    if font is None and not any(index is not None for index in icon_indexes):
        if overlay.logo is None:
            return [], None
        return ["-loop", "1", "-i", str(overlay.logo)], logo_overlay_graph(video_filter)

    forecast_chain, current = _forecast_chain(layout, font, icon_indexes)
    if logo_index is None:
        label = f"[{current}]"
        forecast_chain = forecast_chain[: forecast_chain.rfind(label)] + "[v]"
        return extra, f"[0:v]{video_filter}[base];{forecast_chain}"

    graph = (
        f"[0:v]{video_filter}[base];{forecast_chain};"
        f"[{logo_index}:v]scale={LOGO_BOX_WIDTH}:{LOGO_BOX_HEIGHT}:"
        "force_original_aspect_ratio=decrease[logo];"
        f"[{current}][logo]overlay=x=main_w-overlay_w-{OVERLAY_MARGIN}:y={OVERLAY_MARGIN}[v]"
    )
    return extra, graph


def run_ffmpeg(command: list[str], description: str) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise RuntimeError(f"could not run FFmpeg while {description}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip()[-2000:] or "no error details provided"
        raise RuntimeError(f"FFmpeg failed while {description}:\n{detail}")


def _append_video_filter(command: list[str], video_filter: str, overlay: Overlay | None) -> None:
    extra, graph = overlay_inputs_and_graph(video_filter, overlay)
    if graph is None:
        command.extend(["-vf", video_filter])
        return
    command.extend(extra)
    command.extend(["-filter_complex", graph, "-map", "[v]"])


def render_clip(
    media: DownloadedMedia,
    clip_path: Path,
    ffmpeg: str,
    overlay: Overlay | None = None,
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
        ]

    _append_video_filter(command, video_filter, overlay)
    command.extend(["-frames:v", str(frame_count)])

    command.extend(
        [
            "-an",
            "-c:v",
            VIDEO_ENCODER,
            "-preset",
            VIDEO_PRESET,
            "-crf",
            str(VIDEO_CRF),
            # GPU (h264_nvenc): drop -crf and use
            # "-tune", "hq", "-rc", "vbr", "-cq", "19", "-b:v", "0",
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
