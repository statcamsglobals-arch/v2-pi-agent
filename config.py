import os

# ── Device Identity ────────────────────────────────────────────────────────────
DEVICE_ID   = ""
DEVICE_NAME = ""
COURT_FIELD = ""
# ── MQTT ──────────────────────────────────────────────────────────────────────
MQTT_BROKER      = "43.204.227.80"
MQTT_PORT        = 1883
MQTT_KEEPALIVE   = 60

# ── Video Storage ─────────────────────────────────────────────────────────────
VIDEO_DIR        = "/home/pi/videos"
CAMERA_WIDTH     = 1280
CAMERA_HEIGHT    = 720
CAMERA_FRAMERATE = 30
VIDEO_CODEC      = "h264"
VIDEO_BITRATE    = 4000000
MIN_FREE_DISK_MB = 500

# ── S3 Upload ─────────────────────────────────────────────────────────────────
S3_PREFIX        = f"videos/{DEVICE_ID}"
S3_CHUNK_SIZE    = 8 * 1024 * 1024
S3_ROOT_FOLDER   = "StatsCams_Recording"

# ✅ SECURITY FIX: Load AWS credentials from environment variables, NOT hardcoded.
# Set these in /etc/environment or a .env file (never commit credentials to git).
# To set: export AWS_ACCESS_KEY="your_key"  export AWS_SECRET_KEY="your_secret"
AWS_ACCESS_KEY   = os.environ.get("AWS_ACCESS_KEY")
AWS_SECRET_KEY   = os.environ.get("AWS_SECRET_KEY")
AWS_REGION       = os.environ.get("AWS_REGION", "ap-south-1")
AWS_BUCKET       = os.environ.get("AWS_BUCKET", "statslane-newdata")
YOUTUBE_STREAM_KEY = os.environ.get("YOUTUBE_STREAM_KEY", "")


if not AWS_ACCESS_KEY or not AWS_SECRET_KEY:
    raise EnvironmentError(
        "[Config] AWS_ACCESS_KEY and AWS_SECRET_KEY must be set as environment variables. "
        "Never hardcode credentials in config.py."
    )

# ── Upload Behavior ───────────────────────────────────────────────────────────
HEARTBEAT_INTERVAL    = 5
DELETE_AFTER_UPLOAD   = True
DELETE_FAILED_UPLOADS = False
UPLOAD_RETRY_INTERVAL = 60
UPLOAD_QUEUE_FILE     = "/home/pi/pi-agent/upload_queue.json"



