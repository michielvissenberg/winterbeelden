"""Loop a dated Winterbeelden film with a live VRT radio station."""

from __future__ import annotations

import argparse
import functools
import http.server
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from winterbeelden.constants import RADIO_STATIONS

DEFAULT_VIDEOS_DIR = Path("videos")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
FILM_NAME = re.compile(r"^winterbeelden_(\d{4}-\d{2}-\d{2})\.mp4$")
HTTP_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
STATION_LABELS = {
    "radio1": "Radio 1",
    "klara": "Klara",
}


class HLSRequestHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".m3u8": "application/vnd.apple.mpegurl",
        ".m3u": "audio/x-mpegurl",
        ".ts": "video/mp2t",
    }

    def log_message(self, format: str, *args: object) -> None:
        return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Loop a Winterbeelden film with a live Radio 1 or Klara stream."
    )
    parser.add_argument(
        "--station",
        choices=tuple(RADIO_STATIONS),
        default="radio1",
        help="live station to mix under the picture (default: radio1)",
    )
    parser.add_argument(
        "--video",
        type=Path,
        help="MP4 to loop (default: newest winterbeelden_YYYY-MM-DD.mp4 in videos/)",
    )
    parser.add_argument(
        "--videos-dir",
        type=Path,
        default=DEFAULT_VIDEOS_DIR,
        help="directory to search for dated films when --video is omitted (default: videos)",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"address the HLS server binds (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--advertise-host",
        help=(
            "hostname written into the playlist "
            "(default: --host, or 127.0.0.1 when --host is 0.0.0.0)"
        ),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"port for the HLS server (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--playlist",
        type=Path,
        help="also write the .m3u here and keep it after the stream stops",
    )
    return parser.parse_args(argv)


def require_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError(
            "ffmpeg not found; install FFmpeg and make sure it is on PATH"
        )
    return ffmpeg


def station_url(station_id: str) -> str:
    try:
        return RADIO_STATIONS[station_id]
    except KeyError as exc:
        known = ", ".join(RADIO_STATIONS)
        raise RuntimeError(
            f"unknown station {station_id!r}; expected one of: {known}"
        ) from exc


def station_title(station_id: str) -> str:
    return f"Winterbeelden {STATION_LABELS.get(station_id, station_id)}"


def newest_film(directory: Path) -> Path:
    if not directory.is_dir():
        raise RuntimeError(
            f"no winterbeelden_YYYY-MM-DD.mp4 in {directory}; "
            "render a film first, or pass --video"
        )
    candidates: list[tuple[datetime, float, Path]] = []
    for path in directory.glob("winterbeelden_*.mp4"):
        match = FILM_NAME.match(path.name)
        if match is None:
            continue
        date = datetime.strptime(match.group(1), "%Y-%m-%d")
        candidates.append((date, path.stat().st_mtime, path))
    if not candidates:
        raise RuntimeError(
            f"no winterbeelden_YYYY-MM-DD.mp4 in {directory}; "
            "render a film first, or pass --video"
        )
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]


def resolve_video(video: Path | None, videos_dir: Path) -> Path:
    if video is not None:
        if not video.is_file():
            raise RuntimeError(f"video file not found: {video}")
        return video.resolve()
    return newest_film(videos_dir).resolve()


def m3u_text(title: str, playlist_url: str) -> str:
    return f"#EXTM3U\n#EXTINF:-1,{title}\n{playlist_url}\n"


def public_host(bind_host: str, advertise_host: str | None) -> str:
    if advertise_host:
        return advertise_host
    if bind_host in {"0.0.0.0", "::", "[::]"}:
        return DEFAULT_HOST
    return bind_host


def hls_playlist_url(port: int, host: str = DEFAULT_HOST) -> str:
    return f"http://{host}:{port}/index.m3u8"


def build_ffmpeg_command(
    ffmpeg: str,
    video: Path,
    ice_url: str,
    output_playlist: Path,
) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-re",
        "-stream_loop",
        "-1",
        "-i",
        str(video),
        "-user_agent",
        HTTP_USER_AGENT,
        "-reconnect",
        "1",
        "-reconnect_streamed",
        "1",
        "-reconnect_on_network_error",
        "1",
        "-reconnect_delay_max",
        "10",
        "-i",
        ice_url,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-ac",
        "2",
        "-ar",
        "44100",
        "-f",
        "hls",
        "-hls_time",
        "6",
        "-hls_list_size",
        "5",
        "-hls_flags",
        "delete_segments",
        str(output_playlist),
    ]


def _start_http_server(
    hls_dir: Path, host: str, port: int
) -> http.server.ThreadingHTTPServer:
    handler = functools.partial(HLSRequestHandler, directory=str(hls_dir))
    server = http.server.ThreadingHTTPServer((host, port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _stop_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def run_stream(
    ffmpeg: str,
    video: Path,
    ice_url: str,
    hls_dir: Path,
    stop: threading.Event,
    popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    command = build_ffmpeg_command(ffmpeg, video, ice_url, hls_dir / "index.m3u8")
    while not stop.is_set():
        process = popen(command)
        while process.poll() is None:
            if stop.wait(0.5):
                _stop_process(process)
                return
        if stop.is_set():
            return
        print("FFmpeg exited, restarting the live stream...", file=sys.stderr)
        sleep(1)


def run(args: argparse.Namespace) -> int:
    ffmpeg = require_ffmpeg()
    video = resolve_video(args.video, args.videos_dir)
    ice_url = station_url(args.station)
    title = station_title(args.station)
    playlist_url = hls_playlist_url(
        args.port, public_host(args.host, args.advertise_host)
    )
    hls_dir = Path(tempfile.mkdtemp(prefix="winterbeelden-live-"))
    playlist_text = m3u_text(title, playlist_url)
    playlist_path = hls_dir / "winterbeelden.m3u"
    playlist_path.write_text(playlist_text, encoding="utf-8")
    if args.playlist is not None:
        args.playlist.parent.mkdir(parents=True, exist_ok=True)
        args.playlist.write_text(playlist_text, encoding="utf-8")

    print(f"Looping {video}")
    print(f"Station {STATION_LABELS.get(args.station, args.station)}")
    print(f"Stream {playlist_url}")
    print(f"Open this file in VLC: {playlist_path}")
    if args.playlist is not None:
        print(f"Jellyfin playlist: {args.playlist}")

    stop = threading.Event()

    def handle_signal(_signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    server = _start_http_server(hls_dir, args.host, args.port)
    try:
        run_stream(ffmpeg, video, ice_url, hls_dir, stop)
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(hls_dir, ignore_errors=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return run(args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
