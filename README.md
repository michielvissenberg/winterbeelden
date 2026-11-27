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

## Choose cameras

Edit the `webcams` array in `webcams.json`. Each entry has a name, a media
type, and a URL or URL template:

```json
{
  "webcams": [
    {
      "name": "Bergfex example",
      "type": "jpg",
      "search_minutes": 60,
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
