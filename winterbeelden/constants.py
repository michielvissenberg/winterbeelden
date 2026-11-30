"""Shared settings for downloading and rendering webcam images."""

FPS = 30
FRAME_WIDTH = 1280 # 1920
FRAME_HEIGHT = 720 # 1080
PAN_SECONDS = 30
STILL_SECONDS = 5
VIDEO_SECONDS = 60
VIDEO_ENCODER = "libx264"  # GPU: "h264_nvenc"
VIDEO_PRESET = "fast"  # GPU: "p5"
VIDEO_CRF = 18  # GPU: VIDEO_CQ = 19, then use -cq instead of -crf
MINUTE_ATTEMPTS = 15
DOWNLOAD_TIMEOUT_SECONDS = 10
DOWNLOAD_WORKERS = 5
LOGO_BOX_WIDTH = 220
LOGO_BOX_HEIGHT = 110
OVERLAY_MARGIN = 32
RADIO_STATIONS = {
    "radio1": "https://icecast.vrtcdn.be/radio1-high.mp3",
    "klara": "https://icecast.vrtcdn.be/klara-high.mp3",
}
