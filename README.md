# Winterbeelden

Winterbeelden builds a quiet, silent panorama video from webcam snapshots and
downloadable webcam videos. You choose and order the cameras in `webcams.json`;
the program downloads what is available, makes one segment per usable camera,
and joins the segments into a dated MP4.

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
The output is 1080p and silent. Running it again for the same date replaces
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
      "name": "Bergfex example",
      "type": "jpg",
      "search_minutes": 60,
      "area": "val-thorens",
      "altitude_m": 2400,
      "url_template": "https://example.test/{year}/{month}/{day}/{hour}{minute}.jpg"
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

Use `"type": "jpg"` and a URL template containing `{minute}`. Templates can
also use `{year}`, `{month}`, `{day}`, and `{hour}`. Date and time values are
zero-padded, so a template such as
`.../{year}/{month}/{day}/{hour}-{minute}.jpg` becomes
`.../2026/11/27/10-00.jpg`.

The program starts at the selected capture time and checks consecutive
minutes, using the first readable image it finds. `search_minutes` controls
how many minutes to check, including the starting minute:

- If omitted, it defaults to 10 (for example, `10:00` through `10:09`).
- Set it to `60` to check the selected minute and the following 59 minutes.

The date comes from the computer's local date. If no image exists within the
search window, that camera is skipped. A 404 usually means that no image is
available at that generated timestamp; try a different `--time` or a wider
`search_minutes` window.

Bergfex archive JPGs can keep a sample URL from any day. The hex suffix
(`801ea6616676539b` for the wide panorama) is a size token, not a date. These
cameras often skip minutes, so the program asks Bergfex which images exist
that day and downloads the first one in the search window, instead of guessing
every minute and collecting 404s.

### MP4 clips

Use `"type": "mp4"`. A fixed, directly downloadable MP4 URL does not need
date/time placeholders. The program downloads the file and uses its first 30
seconds, or the whole clip if it is shorter. If an MP4 URL template includes
`{minute}`, it is checked using the same `search_minutes` rule as a JPG source.

Use direct media URLs, not pages containing an embedded player. Feratel and
Bergfex links with a `dcsdesign` query parameter are requested with the
matching provider referrer automatically.

## How the video is assembled

- Cameras appear in the final video in the order listed in `webcams.json`.
- JPG images wider than 16:9 are cropped and smoothly panned from left to right
  for 30 seconds. Other JPG images are centered for 10 seconds. This timing is
  based on aspect ratio, not image resolution.
- MP4 clips are centered and cropped to fill a 1920x1080 frame. Their audio is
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
