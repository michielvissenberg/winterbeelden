# Winterbeelden

Winterbeelden builds a quiet, silent panorama video from webcam snapshots and
downloadable webcam videos. You choose and order the cameras in `webcams.json`;
the program downloads what is available, makes one segment per usable camera,
and joins the segments into a dated MP4. The next camera starts downloading
while the current clip is being encoded.

## Requirements

- Python 3.10 or newer
- FFmpeg, with both `ffmpeg` and `ffprobe` available on your `PATH`

The project uses Python's standard library; no Python packages need to be
installed.

## Make a video

From the project directory, run:

```bash
python3 webcam.py
```

By default, the program uses today's local date and searches from `10:00`.
Choose a different capture time or output directory with:

```bash
python3 webcam.py --time 12:00 --output-dir videos
```

To use a different camera list:

```bash
python3 webcam.py --config my-webcams.json
```

Run `python3 webcam.py --help` to see all options. Each run writes
`winterbeelden_YYYY-MM-DD.mp4` to the output directory (`videos/` by default).
The output is 1280×720 and silent. Running it again for the same date replaces
that day's output.

## Live radio in VLC

Loop the newest dated film and mix a live VRT station under it:

```bash
python3 live_radio.py
python3 live_radio.py --station klara
python3 live_radio.py --station radio1 --video videos/winterbeelden_2026-11-28.mp4
```

The default station is Radio 1. The command serves HLS on `127.0.0.1:8080`
(change the port with `--port`) and prints the path of a small `.m3u` playlist.
Open that file in VLC. Leave the process running while you watch; Ctrl+C stops
the stream and deletes the temporary HLS files.

## Live radio in Jellyfin

This matches a Jellyfin container that uses `network_mode: host` and mounts
`~/jellyfin/config` at `/config`. Leave that Jellyfin file as it is. From this
project directory, with a rendered film in `videos/`, start the stream:

```bash
docker compose up -d --build
```

The live-radio container also uses the host network and listens on
`127.0.0.1:8090`, which Jellyfin can open because it shares that network.
Port `8080` on the host stays free for whatever already uses it. The HLS
segments stay in a temporary directory. The playlist written to
`~/jellyfin/config/iptv/winterbeelden.m3u` is kept when the container stops:

```m3u
#EXTM3U
#EXTINF:-1,Winterbeelden Radio 1
http://127.0.0.1:8090/index.m3u8
```

In the Jellyfin dashboard, add a Live TV M3U tuner and set the playlist file
to `/config/iptv/winterbeelden.m3u`. Leave `iptv/` out of any movie or show
library. Set `WINTERBEELDEN_VIDEOS` if the films are not in `./videos`.

## Choose cameras

Edit the `webcams` array in `webcams.json`. Each entry has a name, a media
type, and a URL or URL template:

```json
{
  "areas": [
    {
      "id": "val-thorens",
      "name": "Val Thorens",
      "logo": "assets/logos/val-thorens.png",
      "latitude": 45.285748,
      "longitude": 6.585093
    }
  ],
  "webcams": [
    {
      "name": "JPG example",
      "type": "jpg",
      "search_minutes": 60,
      "search_step": 15,
      "area": "val-thorens",
      "altitude_m": 2400,
      "url_template": "https://example.test/{year}/{month}/{day}/{hour}{minute}.jpg"
    },
    {
      "name": "Archive example",
      "type": "jpg",
      "area": "val-thorens",
      "altitude_m": 2400,
      "latest_url": "https://example.test/archive?date={year}-{month}-{day}",
      "image_url_key": "src"
    },
    {
      "name": "Feratel example",
      "type": "mp4",
      "url_template": "https://example.test/streams/latest.mp4?dcsdesign=WTP_feratel.com"
    }
  ]
}
```

Cameras without an `area` are rendered as plain video. An `areas` list is
optional; skip it if you do not want logos or a forecast.

### Logos (top right)

Give an area a `logo` path (relative to the JSON file, or absolute) and set
the camera's `area` to that area's `id`. The image is scaled to fit a 220×110
box, keeping its aspect ratio, and placed in the **top-right** corner with a
32-pixel margin.

PNG files with a transparent background work well. If the path is missing, the
area id is unknown, or the file is not found, that camera is rendered without
a logo (a warning is printed).

### Weather forecast (bottom right)

A forecast card is drawn in the **bottom-right** corner when a camera has both
an `area` and an integer `altitude_m`. The card shows:

- the area `name`
- the camera altitude (`2400 m`)
- a three-day outlook: Dutch weekday (`ma`–`zo`), a weather icon, and min/max
  temperature in °C

Coordinates come from the area (`latitude`, `longitude`). Altitude is sent as
elevation so the forecast matches the camera height, not sea level. Data is
fetched from [Open-Meteo](https://open-meteo.com/) (one request per unique
location and elevation per run). Identical cameras reuse that result.

If the forecast cannot be fetched, the card still shows the area name and
altitude. Labels need DejaVu Sans or Liberation Sans on the system; without
those fonts, names and temperatures are skipped and only icons are drawn when
available.

### JPG snapshots

Use `"type": "jpg"` with either an archive lookup or a URL template containing
`{minute}`. Templates can also use `{year}`, `{month}`, `{day}`, and `{hour}`.
Date and time values are zero-padded, so a template such as
`.../{year}/{month}/{day}/{hour}-{minute}.jpg` becomes
`.../2026/11/27/10-00.jpg`.

The program starts at the selected capture time and checks minutes inside a
window, using the first readable image it finds. `search_minutes` is the
window length, including the starting minute:

- If omitted, it defaults to 15 (for example, `10:00` through `10:14`).
- Set it to `60` to search from the selected minute through the next 59.

`search_step` (default `1`) is how many minutes to skip between tries. Use
`15` when a source only publishes on the quarter hour, so `10:00`, `10:15`,
`10:30`, and `10:45` are checked instead of every missing minute.

The date comes from the computer's local date. If no image exists within the
search window, that camera is skipped. A 404 usually means that no image is
available at that generated timestamp; try a different `--time`, a wider
`search_minutes` window, or a matching `search_step`.

### Archive lookup

Set `latest_url` and `image_url_key` together when a JPG source publishes the
day's pictures as a JSON array. `url_template` can be left out. `search_minutes`,
`search_step`, and `--time` are not used for that camera.

`latest_url` may contain `{year}`, `{month}`, and `{day}`:

```text
https://example.test/archive?date={year}-{month}-{day}
```

The program requests that URL for the computer's local date and ignores the
hour and minute. The body must be a JSON array. It downloads the value of
`image_url_key` on the last object (for the example above, `src`). That value
must be an absolute `http` or `https` URL, and it is requested once.

An empty array is tried again for the previous local date. The camera is
skipped when that list is empty too, or when the lookup cannot be used: an
HTTP error, a body that is not a JSON array, a missing or non-HTTP image URL,
or a file that is not a readable image. An earlier item in the list is not
tried, and the program does not fall back to the minute search.

A JPG without `latest_url` still needs `{minute}` in `url_template`.

### MP4 clips

Use `"type": "mp4"`. A fixed, directly downloadable MP4 URL does not need
date/time placeholders. The program downloads the file and uses its first 60
seconds, or the whole clip if it is shorter. If an MP4 URL template includes
`{minute}`, it is checked using the same `search_minutes` rule as a JPG source.

Use direct media URLs, not pages containing an embedded player. If a URL has
a `dcsdesign=WTP_` query parameter, the request sends `Referer` for the host
named after `WTP_`.

## How the video is assembled

- Cameras appear in the final video in the order listed in `webcams.json`.
- JPG images wider than 16:9 are cropped and smoothly panned from left to right
  for 30 seconds. Other JPG images are centered for 5 seconds. This timing is
  based on aspect ratio, not image resolution.
- MP4 clips are centered and cropped to fill a 1280x720 frame. Their audio is
  discarded.
- Segments are encoded with H.264 at a high quality setting and combined
  without adding transitions. Total runtime depends on which sources succeed;
  unavailable sources are skipped with a `SKIP` message.
- When configured, the area logo is composited in the top-right corner and the
  weather card in the bottom-right corner of each clip.
- The program checks that downloads are readable but does not judge visual
  quality. Choose camera sources manually and use the highest-resolution URL
  pattern available.

If no source can be used, the program reports an error and does not create an
output video.

## Tests

Run the unit tests with:

```bash
python3 -m unittest discover -s tests -v
```
