import os
import time
import json
import signal
import logging
import threading
import subprocess
from datetime import datetime

from camera import detect_camera_binary, check_disk_space, build_record_command
from cleanup import cleanup_old_files
from uploader import upload_file
from config import VIDEO_DIR, DEVICE_ID, CAMERA_FRAMERATE
from state_store import save_state, clear_state

log = logging.getLogger(__name__)

YOUTUBE_RTMP_BASE = "rtmps://a.rtmp.youtube.com/live2"


# =========================================================
# Camera Service  (V1 — record only, unchanged)
# =========================================================

class CameraService:

    def __init__(self):
        self._proc = None
        self._lock = threading.Lock()
        self._start_time = None

    def start(self, output_file):

        with self._lock:

            if self.is_running():
                log.warning("[CameraService] Camera already running")
                return False

            binary = detect_camera_binary()
            cmd = build_record_command(binary, output_file)

            try:

                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE
                )

                self._start_time = time.time()

                # Wait briefly to detect startup crash
                time.sleep(2)

                if self._proc.poll() is not None:
                    log.error("[CameraService] Camera process exited immediately")
                    return False

                log.info("[CameraService] Camera started")
                return True

            except Exception as e:
                log.error(f"[CameraService] Failed to start camera: {e}")
                return False

    def stop(self):

        with self._lock:

            if not self._proc:
                return

            log.info("[CameraService] Stopping camera")

            self._proc.terminate()

            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                log.warning("[CameraService] Force killing camera")
                self._proc.kill()

            self._proc = None

    def is_running(self):
        return self._proc and self._proc.poll() is None

    def start_time(self):
        return self._start_time


# =========================================================
# Stream Pipeline  (V2 — record + stream, RPi4 only)
#
# rpicam-vid stdout
#       └─► tee ──► local .h264 file   (always written, never blocked)
#                └► named FIFO ──► ffmpeg ──► RTMP (YouTube)
#
# A stalled RTMP connection can NEVER stall local recording because
# tee writes to the file directly and the FIFO independently.
# =========================================================

class StreamPipeline:

    def __init__(self):
        self._rpicam_proc = None
        self._tee_proc = None
        self._ffmpeg_proc = None
        self._fifo_path = None
        self._start_time = None
        self._lock = threading.Lock()

    def start(self, h264_file, stream_key):

        with self._lock:

            if self.is_running():
                log.warning("[StreamPipeline] Already running")
                return False

            rtmp_url = f"{YOUTUBE_RTMP_BASE}/{stream_key}"
            fifo_path = h264_file.replace(".h264", ".fifo")

            # Clean up stale fifo if present
            if os.path.exists(fifo_path):
                os.remove(fifo_path)
            os.mkfifo(fifo_path)

            self._fifo_path = fifo_path

            rpicam_cmd = [
                "rpicam-vid",
                "-t", "0",
                "--width", "1920",
                "--height", "1080",
                "--framerate", str(CAMERA_FRAMERATE),
                "--bitrate", "2000000",
                "--intra", "60",
                "--codec", "h264",
                "--level", "4.2",
                "--inline",
                "--denoise", "off",
                "--autofocus-mode", "manual",
                "--lens-position", "0.0",
                "--awb", "auto",
                "--exposure", "normal",
                "--ev", "0",
                "--nopreview",
                "-o", "-",
            ]

            ffmpeg_cmd = [
                "ffmpeg",
                "-nostdin",
                "-fflags", "+genpts",
                "-use_wallclock_as_timestamps", "1",
                "-rw_timeout", "5000000",
                "-f", "h264",
                "-r", str(CAMERA_FRAMERATE),
                "-i", fifo_path,
                # Silent audio track — YouTube requires audio
                "-f", "lavfi",
                "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-c:v", "copy",
                "-r", str(CAMERA_FRAMERATE),
                "-fps_mode", "cfr",
                "-c:a", "aac",
                "-b:a", "128k",
                "-shortest",
                "-f", "flv",
                rtmp_url,
            ]

            try:

                # rpicam-vid → tee → (h264 file + fifo)
                rpicam_proc = subprocess.Popen(
                    rpicam_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE
                )

                tee_proc = subprocess.Popen(
                    ["tee", h264_file, fifo_path],
                    stdin=rpicam_proc.stdout,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )

                # Close our copy of rpicam stdout so tee owns it
                rpicam_proc.stdout.close()

                # ffmpeg reads from fifo → RTMP
                ffmpeg_proc = subprocess.Popen(
                    ffmpeg_cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE
                )

                self._start_time = time.time()

                # Brief wait to detect immediate crash
                time.sleep(2)

                if rpicam_proc.poll() is not None:
                    log.error("[StreamPipeline] rpicam-vid exited immediately")
                    self._force_kill_all(rpicam_proc, tee_proc, ffmpeg_proc)
                    return False

                self._rpicam_proc = rpicam_proc
                self._tee_proc = tee_proc
                self._ffmpeg_proc = ffmpeg_proc

                log.info(f"[StreamPipeline] Started → {rtmp_url}")
                return True

            except Exception as e:
                log.error(f"[StreamPipeline] Failed to start: {e}")
                return False

    def stop(self):

        with self._lock:

            if not self._rpicam_proc:
                return

            log.info("[StreamPipeline] Stopping all processes")

            self._stop_proc(self._rpicam_proc, "rpicam-vid", sig=signal.SIGINT, timeout=10)
            self._stop_proc(self._tee_proc,    "tee",        sig=signal.SIGTERM, timeout=5)
            self._stop_proc(self._ffmpeg_proc, "ffmpeg",     sig=signal.SIGTERM, timeout=15)

            if self._fifo_path and os.path.exists(self._fifo_path):
                try:
                    os.remove(self._fifo_path)
                except Exception as e:
                    log.warning(f"[StreamPipeline] Could not remove fifo: {e}")

            self._rpicam_proc = None
            self._tee_proc = None
            self._ffmpeg_proc = None
            self._fifo_path = None

    def is_running(self):
        return self._rpicam_proc and self._rpicam_proc.poll() is None

    def start_time(self):
        return self._start_time

    def _stop_proc(self, proc, name, sig=signal.SIGTERM, timeout=10):
        if not proc:
            return
        try:
            proc.send_signal(sig)
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            log.warning(f"[StreamPipeline] {name} did not exit — killing")
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        except Exception as e:
            log.warning(f"[StreamPipeline] Error stopping {name}: {e}")

    def _force_kill_all(self, *procs):
        for proc in procs:
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass


# =========================================================
# Mux Service  (shared by both pipelines)
# =========================================================

class MuxService:

    def convert(self, h264_file, mp4_file):

        cmd = [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-fflags", "+genpts",
            "-r", str(CAMERA_FRAMERATE),
            "-i", h264_file,
            "-c:v", "copy",
            "-movflags", "+faststart",
            mp4_file
        ]

        log.info("[MuxService] Converting to mp4")

        result = subprocess.run(cmd, capture_output=True)

        if result.returncode != 0:
            log.error("[MuxService] FFmpeg conversion failed")
            return False

        log.info("[MuxService] Conversion complete")
        return True


# =========================================================
# Recording Manager
# =========================================================

class RecordingManager:

    def __init__(self):

        self.camera = CameraService()
        self.stream = StreamPipeline()
        self.mux = MuxService()

        self._recording_id = None
        self._temp_file = None
        self._final_file = None
        self._duration = None
        self._streaming = False         # True when stream pipeline is active

        self._lock = threading.Lock()

    # --------------------------------------------------
    # Public state
    # --------------------------------------------------

    def is_recording(self):
        return self.camera.is_running() or self.stream.is_running()

    def get_status(self):
        if self.stream.is_running():
            return "streaming"
        if self.camera.is_running():
            return "recording"
        return "standby"

    def get_remaining_time(self):

        if not self.is_recording():
            return 0

        start = (
            self.stream.start_time()
            if self._streaming
            else self.camera.start_time()
        )

        if not start:
            return 0

        elapsed = int(time.time() - start)
        return max(0, self._duration - elapsed)

    # --------------------------------------------------
    # Start
    # --------------------------------------------------

    def start(self, mqtt_client, recording_id, duration=3600, stream_key=None):

        with self._lock:

            if self.is_recording():
                log.warning("[RecordingManager] Already recording")
                return False

            os.makedirs(VIDEO_DIR, exist_ok=True)
            cleanup_old_files()

            if not check_disk_space():
                log.error("[RecordingManager] Low disk space")
                self._publish_status(mqtt_client, recording_id, "failed")
                return False

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            base = f"GM_{DEVICE_ID}_{recording_id}_{timestamp}"

            self._temp_file  = os.path.join(VIDEO_DIR, base + ".h264")
            self._final_file = os.path.join(VIDEO_DIR, base + ".mp4")
            self._recording_id = recording_id
            self._duration = duration
            self._streaming = bool(stream_key)

            if stream_key:
                # V2 path — stream + record
                success = self.stream.start(self._temp_file, stream_key)
                status_label = "streaming"
            else:
                # V1 path — record only
                success = self.camera.start(self._temp_file)
                status_label = "recording"

            if not success:
                log.error("[RecordingManager] Pipeline failed to start")
                self._publish_status(mqtt_client, recording_id, "failed")
                return False

            log.info(
                f"[RecordingManager] Started → "
                f"{'stream+record' if stream_key else 'record-only'} "
                f"| file: {self._temp_file}"
            )

            self._publish_status(mqtt_client, recording_id, status_label)

            threading.Thread(
                target=self._auto_stop,
                args=(mqtt_client,),
                daemon=True
            ).start()

            return True

    # --------------------------------------------------
    # Stop
    # --------------------------------------------------

    def stop(self, mqtt_client, manual_stop=False):

        with self._lock:

            if not self.is_recording():
                log.warning("[RecordingManager] Stop called but not recording")
                return

            recording_id = self._recording_id
            temp_file    = self._temp_file
            final_file   = self._final_file
            streaming    = self._streaming

        if streaming:
            self.stream.stop()
        else:
            self.camera.stop()

        if manual_stop:
            self._publish_status(mqtt_client, recording_id, "stopped")
        else:
            self._publish_status(mqtt_client, recording_id, "processing")

        threading.Thread(
            target=self._post_process,
            args=(mqtt_client, recording_id, temp_file, final_file),
            daemon=True
        ).start()

    # --------------------------------------------------
    # Auto stop (duration-based)
    # --------------------------------------------------

    def _auto_stop(self, mqtt_client):

        time.sleep(self._duration)

        if self.is_recording():
            log.info("[RecordingManager] Auto stop triggered")
            self.stop(mqtt_client, manual_stop=False)

    # --------------------------------------------------
    # Post-process (shared — mux → upload)
    # --------------------------------------------------

    def _post_process(self, mqtt_client, recording_id, temp_file, final_file):

        if not os.path.exists(temp_file) or os.path.getsize(temp_file) == 0:
            log.error("[RecordingManager] Recording file missing or empty")
            self._publish_status(mqtt_client, recording_id, "failed")
            self._reset_state()
            return

        success = self.mux.convert(temp_file, final_file)

        if not success:
            self._publish_status(mqtt_client, recording_id, "failed")
            self._reset_state()
            return

        # Clean up raw files
        try:
            os.remove(temp_file)
        except Exception as e:
            log.warning(f"[RecordingManager] Could not remove h264: {e}")

        pts_file = temp_file.replace(".h264", ".pts")
        if os.path.exists(pts_file):
            try:
                os.remove(pts_file)
            except Exception:
                pass

        log.info("[RecordingManager] Uploading file")

        save_state({
            "recordingId": recording_id,
            "finalFile": final_file
        })

        try:

            success = upload_file(final_file, mqtt_client, recording_id)

            if success:
                clear_state()
            else:
                log.error("[RecordingManager] Upload failed — state preserved for recovery")

        except Exception as e:
            log.error(f"[RecordingManager] Upload crashed: {e}")

        self._reset_state()

    # --------------------------------------------------
    # Helpers
    # --------------------------------------------------

    def _publish_status(self, mqtt_client, recording_id, status):

        if not mqtt_client or not recording_id:
            return

        mqtt_client.publish(
            f"pi/{DEVICE_ID}/film_status",
            json.dumps({
                "status": status,
                "recordingId": recording_id
            }),
            qos=1
        )

    def _reset_state(self):
        self._recording_id = None
        self._temp_file    = None
        self._final_file   = None
        self._duration     = None
        self._streaming    = False


# =========================================================
# Singleton + module-level API (unchanged callers)
# =========================================================

_manager = RecordingManager()


def start_recording(mqtt_client, recording_id, duration=3600, stream_key=None):
    return _manager.start(mqtt_client, recording_id, duration, stream_key)


def stop_recording(mqtt_client, manual_stop=True):
    _manager.stop(mqtt_client, manual_stop)


def is_recording():
    return _manager.is_recording()


def get_status():
    return _manager.get_status()


def get_remaining_time():
    return _manager.get_remaining_time()
