"""Audio capture with self-healing device recovery.

Two independent channels:
  * loopback (WASAPI) -- teacher / system audio
  * microphone        -- my own voice

Design notes (2026-11-07 rewrite):
  Windows replaces the whole default endpoint set when a USB headset is
  plugged/unplugged.  PortAudio does NOT raise on an invalidated WASAPI
  endpoint -- it simply stops feeding frames, so ``read()`` yields nothing
  forever.  The previous implementation treated that as a normal empty
  buffer and spun at 200 Hz, silently, until the app was restarted.

  This module adds:
    * a data-flow watchdog  (no frames for N seconds -> stream is dead)
    * exponential-backoff reopen that NEVER gives up
    * a device probe running in its own thread, so a slow or blocked
      PortAudio enumeration can never stall audio
    * the same self-healing treatment for the microphone channel
"""

import logging
import threading
import queue
import time
import numpy as np
import pyaudiowpatch as pyaudio

log = logging.getLogger("LiveTranslate.Audio")

DEVICE_PROBE_INTERVAL = 2.0   # seconds between default-device probes
STALL_TIMEOUT = 4.0           # loopback: no frames this long -> stream is dead
MIC_STALL_TIMEOUT = 8.0       # mic: same, but more forgiving
REOPEN_BACKOFF_MIN = 0.5
REOPEN_BACKOFF_MAX = 5.0
CLOSE_TIMEOUT = 1.5           # never block forever on stop_stream/close

# The most recently constructed capture, so the settings panel can show live
# status without the two modules having to know about each other.
_active_capture = None


def active_capture():
    return _active_capture


def _wasapi_host_api(pa):
    for i in range(pa.get_host_api_count()):
        info = pa.get_host_api_info_by_index(i)
        if "WASAPI" in info["name"]:
            return info
    return None


def list_output_devices():
    """Return list of WASAPI output (speaker) device names."""
    pa = pyaudio.PyAudio()
    devices = []
    try:
        wasapi = _wasapi_host_api(pa)
        if wasapi is not None:
            for i in range(pa.get_device_count()):
                dev = pa.get_device_info_by_index(i)
                if (
                    dev["hostApi"] == wasapi["index"]
                    and dev["maxOutputChannels"] > 0
                    and not dev.get("isLoopbackDevice", False)
                    and dev["name"] not in devices
                ):
                    devices.append(dev["name"])
    finally:
        try:
            pa.terminate()
        except Exception:
            pass
    return devices


def list_input_devices():
    """Return list of WASAPI input (microphone) device names."""
    pa = pyaudio.PyAudio()
    devices = []
    try:
        wasapi = _wasapi_host_api(pa)
        if wasapi is not None:
            for i in range(pa.get_device_count()):
                dev = pa.get_device_info_by_index(i)
                if (
                    dev["hostApi"] == wasapi["index"]
                    and dev["maxInputChannels"] > 0
                    and not dev.get("isLoopbackDevice", False)
                    and dev["name"] not in devices
                ):
                    devices.append(dev["name"])
    finally:
        try:
            pa.terminate()
        except Exception:
            pass
    return devices


class AudioCapture:
    """Capture system audio via WASAPI loopback using pyaudiowpatch."""

    def __init__(self, device=None, sample_rate=16000, chunk_duration=0.5):
        global _active_capture
        _active_capture = self
        self.sample_rate = sample_rate
        self.chunk_duration = chunk_duration
        self.audio_queue = queue.Queue(maxsize=100)
        # Mic (my voice) channel -- kept separate from loopback (teacher voice)
        # so the app can tell who is speaking by audio source.
        self.mic_queue = queue.Queue(maxsize=100)

        # --- loopback state ---
        self._stream = None
        self._running = False
        self._device_name = device          # user choice; None = follow system default
        # Two independent PortAudio instances: rebuilding the loopback one
        # must never disturb the microphone stream.
        self._pa_loop = pyaudio.PyAudio()
        self._pa_mic = pyaudio.PyAudio()
        self._read_thread = None
        self._probe_thread = None
        self._native_channels = 2
        self._native_rate = 44100
        self._current_device_name = None    # actual loopback endpoint in use
        self._target_name = None            # output device we intend to capture
        self._loopback_disabled = False

        # --- recovery state ---
        self._restart_event = threading.Event()
        self._pa_loop_dirty = False         # recreate PyAudio before next open
        self._pa_mic_dirty = False
        self._last_data_ts = time.monotonic()
        self._last_silence_ts = 0.0
        self._reopen_backoff = REOPEN_BACKOFF_MIN
        self._next_reopen_at = 0.0
        self._fallback_warned = False

        # --- microphone state ---
        self._mic_device_name = None
        self._mic_stream = None
        self._mic_native_rate = 44100
        self._mic_native_channels = 1
        self._mic_device_actual = None
        self._mic_restart_event = threading.Event()
        self._mic_buf = np.array([], dtype=np.float32)
        self._mic_last_data_ts = time.monotonic()
        self._mic_backoff = REOPEN_BACKOFF_MIN
        self._mic_next_reopen_at = 0.0

        # --- device probe (own thread) ---
        self._probe_lock = threading.Lock()
        self._probed_default = None         # current system default OUTPUT name

        # --- status for the UI ---
        self._status_lock = threading.Lock()
        self._status = {
            "loopback_state": "idle",       # idle | ok | retrying | disabled
            "loopback_device": None,        # actual endpoint being captured
            "loopback_target": None,        # requested system output
            "mic_state": "idle",
            "mic_device": None,
            "last_error": None,
        }

    # ------------------------------------------------------------------
    # status
    # ------------------------------------------------------------------
    def status(self):
        with self._status_lock:
            return dict(self._status)

    def _set_status(self, **kw):
        with self._status_lock:
            self._status.update(kw)

    # ------------------------------------------------------------------
    # device enumeration helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _get_wasapi_info(pa):
        return _wasapi_host_api(pa)

    @staticmethod
    def _probe_default_output_name():
        """Read the current system default output name with a throw-away instance.

        Only ever called from the probe thread, never from the audio thread.
        """
        pa = pyaudio.PyAudio()
        try:
            wasapi = _wasapi_host_api(pa)
            if wasapi is None:
                return None
            idx = wasapi["defaultOutputDevice"]
            if idx is None or idx < 0:
                return None
            return pa.get_device_info_by_index(idx)["name"]
        finally:
            try:
                pa.terminate()
            except Exception:
                pass

    def _get_probed_default(self):
        with self._probe_lock:
            return self._probed_default

    def _probe_loop(self):
        """Poll the system default output device without ever blocking audio."""
        while self._running:
            try:
                name = self._probe_default_output_name()
                if name:
                    with self._probe_lock:
                        changed = name != self._probed_default
                        self._probed_default = name
                    if changed:
                        log.info(f"System default output: {name}")
            except Exception as e:
                log.debug(f"Device probe failed: {e}")
            for _ in range(int(DEVICE_PROBE_INTERVAL * 10)):
                if not self._running:
                    return
                time.sleep(0.1)

    def _find_loopback_by_name(self, output_name):
        """Find the [Loopback] endpoint that belongs to ``output_name``."""
        wasapi = self._get_wasapi_info(self._pa_loop)
        if wasapi is None:
            raise RuntimeError("WASAPI host API not found")
        for i in range(self._pa_loop.get_device_count()):
            dev = self._pa_loop.get_device_info_by_index(i)
            if dev["hostApi"] != wasapi["index"]:
                continue
            if not dev.get("isLoopbackDevice", False):
                continue
            # pyaudiowpatch names loopback endpoints "<output> [Loopback]"
            if output_name and output_name in dev["name"]:
                return dev
        return None

    def _resolve_loopback(self):
        """Resolve the loopback endpoint to open.

        Returns (device_info, target_output_name, is_fallback).
        Never silently picks an unrelated device: if the requested endpoint is
        gone we fall back to the *current system default* and say so.
        """
        wasapi = self._get_wasapi_info(self._pa_loop)
        if wasapi is None:
            raise RuntimeError("WASAPI host API not found")

        if self._device_name:
            dev = self._find_loopback_by_name(self._device_name)
            if dev is not None:
                return dev, self._device_name, False
            if not self._fallback_warned:
                self._fallback_warned = True
                log.warning(
                    f"请求的采集设备已不存在：{self._device_name}，改用系统默认输出"
                )

        default_name = self._get_probed_default()
        if not default_name:
            idx = wasapi["defaultOutputDevice"]
            if idx is None or idx < 0:
                raise RuntimeError("系统没有可用的默认输出设备")
            default_name = self._pa_loop.get_device_info_by_index(idx)["name"]

        dev = self._find_loopback_by_name(default_name)
        if dev is None:
            raise RuntimeError(f"未找到 {default_name} 的 loopback 端点")
        return dev, default_name, bool(self._device_name)

    def _find_mic_device(self):
        """Find WASAPI input device matching _mic_device_name, or system default."""
        wasapi = self._get_wasapi_info(self._pa_mic)
        if wasapi is None:
            raise RuntimeError("WASAPI host API not found")

        if self._mic_device_name in ("__default__", "default", None):
            idx = wasapi["defaultInputDevice"]
            if idx is None or idx < 0:
                raise RuntimeError("系统没有可用的默认输入设备")
            dev = self._pa_mic.get_device_info_by_index(idx)
            if dev["maxInputChannels"] > 0:
                return dev
            raise RuntimeError("默认输入设备没有输入通道")

        for i in range(self._pa_mic.get_device_count()):
            dev = self._pa_mic.get_device_info_by_index(i)
            if (
                dev["hostApi"] == wasapi["index"]
                and dev["maxInputChannels"] > 0
                and not dev.get("isLoopbackDevice", False)
                and dev["name"] == self._mic_device_name
            ):
                return dev

        # Requested mic is gone (USB headset unplugged) -> fall back to default
        log.warning(f"请求的麦克风已不存在：{self._mic_device_name}，改用系统默认输入")
        idx = wasapi["defaultInputDevice"]
        if idx is None or idx < 0:
            raise RuntimeError("系统没有可用的默认输入设备")
        dev = self._pa_mic.get_device_info_by_index(idx)
        if dev["maxInputChannels"] > 0:
            return dev
        raise RuntimeError("默认输入设备没有输入通道")

    # ------------------------------------------------------------------
    # stream lifecycle
    # ------------------------------------------------------------------
    def _safe_stop_close(self, stream, label):
        """Close a PortAudio stream without ever blocking the audio thread."""
        if stream is None:
            return
        done = threading.Event()

        def _do():
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
            finally:
                done.set()

        threading.Thread(target=_do, daemon=True, name=f"close-{label}").start()
        if not done.wait(CLOSE_TIMEOUT):
            log.warning(f"{label} 流关闭超时，已放弃等待")

    def _open_stream(self):
        """Open the loopback stream for the resolved endpoint."""
        loopback_dev, target, fallback = self._resolve_loopback()
        self._native_channels = loopback_dev["maxInputChannels"]
        self._native_rate = int(loopback_dev["defaultSampleRate"])
        self._current_device_name = loopback_dev["name"]
        self._target_name = target

        native_chunk = int(self._native_rate * self.chunk_duration)
        self._stream = self._pa_loop.open(
            format=pyaudio.paFloat32,
            channels=self._native_channels,
            rate=self._native_rate,
            input=True,
            input_device_index=loopback_dev["index"],
            frames_per_buffer=native_chunk,
        )
        log.info(f"Loopback device: {loopback_dev['name']}")
        log.info(
            f"Native: {self._native_rate}Hz, {self._native_channels}ch -> "
            f"{self.sample_rate}Hz mono"
        )
        if fallback:
            log.warning("已自动回落到系统默认输出（插回原设备会自动切回）")

    def _close_stream(self):
        s = self._stream
        self._stream = None
        self._safe_stop_close(s, "loopback")

    def _open_mic_stream(self):
        dev = self._find_mic_device()
        self._mic_native_channels = dev["maxInputChannels"]
        self._mic_native_rate = int(dev["defaultSampleRate"])
        native_chunk = int(self._mic_native_rate * self.chunk_duration)
        self._mic_stream = self._pa_mic.open(
            format=pyaudio.paFloat32,
            channels=self._mic_native_channels,
            rate=self._mic_native_rate,
            input=True,
            input_device_index=dev["index"],
            frames_per_buffer=native_chunk,
        )
        self._mic_device_actual = dev["name"]
        log.info(
            f"Mic device: {dev['name']} "
            f"({self._mic_native_rate}Hz, {self._mic_native_channels}ch)"
        )

    def _close_mic_stream(self):
        s = self._mic_stream
        self._mic_stream = None
        self._safe_stop_close(s, "mic")

    def _rebuild_pa_loop(self):
        """Recreate the loopback PyAudio instance (device list re-enumeration)."""
        self._close_stream()
        try:
            self._pa_loop.terminate()
        except Exception:
            pass
        self._pa_loop = pyaudio.PyAudio()
        self._pa_loop_dirty = False
        log.info("采集设备列表已重新枚举")

    def _rebuild_pa_mic(self):
        """Recreate the microphone PyAudio instance."""
        self._close_mic_stream()
        try:
            self._pa_mic.terminate()
        except Exception:
            pass
        self._pa_mic = pyaudio.PyAudio()
        self._pa_mic_dirty = False
        log.info("麦克风设备列表已重新枚举")

    # ------------------------------------------------------------------
    # self-healing reopen
    # ------------------------------------------------------------------
    def _reopen_loopback(self, reason, force=False):
        """Rebuild the loopback stream. Backs off on failure, never gives up."""
        if self._loopback_disabled:
            return False
        now = time.monotonic()
        if not force and now < self._next_reopen_at:
            return False

        _log = log.info if reason.startswith("启动") else log.warning
        _log(f"重建采集流（原因：{reason}）")
        self._close_stream()

        # First attempt keeps the current instance; the retry rebuilds it,
        # because a stale cached device list is what usually broke things.
        attempts = [True] if self._pa_loop_dirty else [False, True]
        last_err = None
        for rebuild in attempts:
            if rebuild:
                self._rebuild_pa_loop()
            try:
                self._open_stream()
                self._reopen_backoff = REOPEN_BACKOFF_MIN
                self._next_reopen_at = 0.0
                self._fallback_warned = False
                self._last_data_ts = time.monotonic()
                self._drain(self.audio_queue)
                self._set_status(
                    loopback_state="ok",
                    loopback_device=self._current_device_name,
                    loopback_target=self._target_name,
                    last_error=None,
                )
                log.info(f"采集流已就绪：{self._current_device_name}")
                return True
            except Exception as e:
                last_err = e
                log.warning(
                    f"打开采集流失败（{'重建实例' if rebuild else '复用实例'}）：{e}"
                )

        delay = self._reopen_backoff
        self._next_reopen_at = time.monotonic() + delay
        self._reopen_backoff = min(delay * 2, REOPEN_BACKOFF_MAX)
        self._pa_loop_dirty = True
        self._set_status(
            loopback_state="retrying",
            loopback_device=None,
            last_error=str(last_err) if last_err else None,
        )
        log.error(f"采集流仍不可用：{last_err}（{delay:.1f} 秒后重试）")
        return False

    def _reopen_mic(self, reason):
        if not self._mic_device_name:
            self._close_mic_stream()
            self._set_status(mic_state="disabled", mic_device=None)
            return False
        now = time.monotonic()
        if now < self._mic_next_reopen_at:
            return False

        _log = log.info if reason.startswith("启动") else log.warning
        _log(f"重建麦克风流（原因：{reason}）")
        self._close_mic_stream()
        self._mic_buf = np.array([], dtype=np.float32)
        try:
            if self._pa_mic_dirty:
                self._rebuild_pa_mic()
            self._open_mic_stream()
            self._mic_backoff = REOPEN_BACKOFF_MIN
            self._mic_next_reopen_at = 0.0
            self._mic_last_data_ts = time.monotonic()
            self._set_status(mic_state="ok", mic_device=self._mic_device_actual)
            return True
        except Exception as e:
            self._pa_mic_dirty = True
            delay = self._mic_backoff
            self._mic_next_reopen_at = time.monotonic() + delay
            self._mic_backoff = min(delay * 2, REOPEN_BACKOFF_MAX)
            self._set_status(mic_state="retrying", last_error=f"mic: {e}")
            log.error(f"麦克风不可用：{e}（{delay:.1f} 秒后重试）")
            return False

    @staticmethod
    def _drain(q):
        while True:
            try:
                q.get_nowait()
            except queue.Empty:
                return

    @staticmethod
    def _drain_one(q):
        try:
            q.get_nowait()
        except queue.Empty:
            pass

    # ------------------------------------------------------------------
    # public API (unchanged)
    # ------------------------------------------------------------------
    def set_mic_device(self, device_name):
        """Change mic device at runtime. None = disabled."""
        if device_name == self._mic_device_name:
            return
        log.info(f"Mic device changed: {self._mic_device_name} -> {device_name}")
        self._mic_device_name = device_name
        self._mic_backoff = REOPEN_BACKOFF_MIN
        self._mic_next_reopen_at = 0.0
        if self._running:
            self._mic_restart_event.set()

    def set_device(self, device_name):
        """Change capture device at runtime. None = system default, '__disabled__' = off."""
        if device_name == self._device_name:
            return
        log.info(f"Audio device changed: {self._device_name} -> {device_name}")
        self._device_name = device_name
        self._loopback_disabled = device_name == "__disabled__"
        self._reopen_backoff = REOPEN_BACKOFF_MIN
        self._next_reopen_at = 0.0
        if self._running:
            self._restart_event.set()

    # ------------------------------------------------------------------
    # audio thread
    # ------------------------------------------------------------------
    def _resample_to_mono(self, data, native_channels, native_rate):
        """Convert raw bytes to mono float32 at self.sample_rate."""
        audio = np.frombuffer(data, dtype=np.float32)
        if len(audio) == 0:
            return np.array([], dtype=np.float32)
        if native_channels > 1:
            usable = (len(audio) // native_channels) * native_channels
            audio = audio[:usable].reshape(-1, native_channels).mean(axis=1)
        if native_rate != self.sample_rate and len(audio) > 1:
            ratio = self.sample_rate / native_rate
            n_out = int(len(audio) * ratio)
            indices = np.arange(n_out) / ratio
            indices = np.clip(indices, 0, len(audio) - 1)
            idx_floor = indices.astype(np.int64)
            idx_ceil = np.minimum(idx_floor + 1, len(audio) - 1)
            frac = (indices - idx_floor).astype(np.float32)
            audio = audio[idx_floor] * (1 - frac) + audio[idx_ceil] * frac
        return audio

    def _read_loop(self):
        """Read loopback + mic, with watchdogs that recover from device loss."""
        self._last_data_ts = time.monotonic()
        self._mic_last_data_ts = time.monotonic()
        silence_n = int(self.sample_rate * self.chunk_duration)

        while self._running:
            now = time.monotonic()

            # ---- 1. explicit restart requests (settings changed) ----
            if self._restart_event.is_set():
                self._restart_event.clear()
                if self._loopback_disabled:
                    self._close_stream()
                    self._set_status(loopback_state="disabled", loopback_device=None)
                    log.info("Loopback disabled (mic-only mode)")
                else:
                    self._reopen_loopback("设置变更", force=True)
                continue

            if self._mic_restart_event.is_set():
                self._mic_restart_event.clear()
                self._reopen_mic("设置变更")

            # ---- 2. follow the system default output ----
            if not self._loopback_disabled:
                probed = self._get_probed_default()
                if (
                    probed
                    and self._device_name is None
                    and self._stream is not None
                    and self._target_name
                    and probed != self._target_name
                ):
                    log.info(
                        f"System default output changed: "
                        f"{self._target_name} -> {probed}"
                    )
                    self._reopen_loopback("默认输出变更", force=True)
                    continue

                # ---- 3. watchdog: stream alive but not delivering frames ----
                if self._stream is not None:
                    if now - self._last_data_ts > STALL_TIMEOUT:
                        self._reopen_loopback(
                            f"连续 {STALL_TIMEOUT:.0f} 秒无音频数据", force=True
                        )
                        continue
                elif now >= self._next_reopen_at:
                    self._reopen_loopback("采集流为空")

            # ---- 4. mic watchdog ----
            if self._mic_device_name and self._mic_stream is None:
                self._reopen_mic("麦克风流为空")
            elif self._mic_stream is not None:
                if now - self._mic_last_data_ts > MIC_STALL_TIMEOUT:
                    self._reopen_mic(f"连续 {MIC_STALL_TIMEOUT:.0f} 秒无麦克风数据")

            # ---- 5. read loopback ----
            loopback_audio = None
            if self._loopback_disabled:
                time.sleep(self.chunk_duration)
                loopback_audio = np.zeros(silence_n, dtype=np.float32)
            elif self._stream is None:
                # Stream unavailable: retry quickly, but keep the normal chunk
                # cadence so downstream VAD can flush what it already has.
                time.sleep(0.1)
                if time.monotonic() - self._last_silence_ts >= self.chunk_duration:
                    self._last_silence_ts = time.monotonic()
                    loopback_audio = np.zeros(silence_n, dtype=np.float32)
            else:
                native_chunk = int(self._native_rate * self.chunk_duration)
                try:
                    stream = self._stream
                    data = None
                    if stream.get_read_available() >= native_chunk:
                        data = stream.read(native_chunk, exception_on_overflow=False)
                    if data:
                        self._last_data_ts = time.monotonic()
                        loopback_audio = self._resample_to_mono(
                            data, self._native_channels, self._native_rate
                        )
                    else:
                        time.sleep(0.02)
                except Exception as e:
                    log.warning(f"读取音频失败（设备可能已移除）：{e}")
                    self._close_stream()
                    self._reopen_loopback("读取异常")
                    time.sleep(0.05)
                    continue

            # ---- 6. read microphone ----
            if self._mic_stream:
                try:
                    avail = self._mic_stream.get_read_available()
                    if avail > 0:
                        mic_data = self._mic_stream.read(
                            avail, exception_on_overflow=False
                        )
                        if mic_data:
                            self._mic_last_data_ts = time.monotonic()
                            mic_16k = self._resample_to_mono(
                                mic_data,
                                self._mic_native_channels,
                                self._mic_native_rate,
                            )
                            if len(mic_16k):
                                self._mic_buf = np.concatenate(
                                    [self._mic_buf, mic_16k]
                                )
                except Exception as e:
                    log.warning(f"读取麦克风失败（设备可能已移除）：{e}")
                    self._close_mic_stream()

            if loopback_audio is None:
                continue

            # ---- 7. enqueue ----
            try:
                self.audio_queue.put_nowait((loopback_audio, None, "teacher"))
            except queue.Full:
                self._drain_one(self.audio_queue)
                self.audio_queue.put_nowait((loopback_audio, None, "teacher"))

            n = int(self.sample_rate * self.chunk_duration)
            if n > 0 and len(self._mic_buf) >= n:
                while len(self._mic_buf) >= n:
                    mic_chunk = self._mic_buf[:n]
                    self._mic_buf = self._mic_buf[n:]
                    mic_rms = float(np.sqrt(np.mean(mic_chunk**2)))
                    try:
                        self.mic_queue.put_nowait((mic_chunk, mic_rms, "me"))
                    except queue.Full:
                        self._drain_one(self.mic_queue)
                        self.mic_queue.put_nowait((mic_chunk, mic_rms, "me"))
            # Guard against unbounded growth if the consumer stalls
            if len(self._mic_buf) > self.sample_rate * 10:
                self._mic_buf = self._mic_buf[-self.sample_rate * 5:]

    # ------------------------------------------------------------------
    def start(self):
        self._loopback_disabled = self._device_name == "__disabled__"
        self._last_silence_ts = 0.0
        if not self._loopback_disabled:
            self._reopen_loopback("启动", force=True)
        else:
            log.info("Loopback disabled (mic-only mode)")
            self._set_status(loopback_state="disabled", loopback_device=None)

        if self._mic_device_name:
            self._reopen_mic("启动")
        else:
            self._set_status(mic_state="disabled", mic_device=None)

        self._running = True
        self._probe_thread = threading.Thread(
            target=self._probe_loop, daemon=True, name="audio-probe"
        )
        self._probe_thread.start()
        self._read_thread = threading.Thread(
            target=self._read_loop, daemon=True, name="audio-read"
        )
        self._read_thread.start()
        log.info("Audio capture started")

    def stop(self):
        self._running = False
        if self._read_thread:
            self._read_thread.join(timeout=3)
        if self._probe_thread:
            self._probe_thread.join(timeout=2)
        self._close_stream()
        self._close_mic_stream()
        self._set_status(loopback_state="idle", mic_state="idle")
        log.info("Audio capture stopped")

    def get_audio(self, timeout=1.0):
        try:
            return self.audio_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def get_mic_audio(self, timeout=1.0):
        """Get the next mic (my voice) chunk from the separate mic channel."""
        try:
            return self.mic_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def __del__(self):
        for pa in (getattr(self, "_pa_loop", None), getattr(self, "_pa_mic", None)):
            try:
                if pa:
                    pa.terminate()
            except Exception:
                pass
