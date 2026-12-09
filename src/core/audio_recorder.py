"""Captura nativa de áudio do microfone 100% em memória RAM (Windows, macOS e Linux).

Por que existe este módulo?
Webviews do VS Code rodam em iframes sandboxed do Electron que bloqueiam
`navigator.mediaDevices.getUserMedia` com `NotAllowedError: Permission denied`.
Estratégia multiplataforma (sempre 100% RAM-only, sem gravar áudio em disco):
- Windows: API nativa `winmm.dll` (waveIn*), zero dependências externas.
- macOS / Linux: `sounddevice` (PortAudio) se disponível, ou pipe PCM em stdout
  de `rec` (SoX) / `arecord` (ALSA) / `ffmpeg` lido diretamente na RAM.
"""

from __future__ import annotations

import ctypes
import io
import platform
import shutil
import subprocess
import threading
import time
import wave
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_NULL = 0
WHDR_DONE = 0x00000001


class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_char_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_void_p),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_void_p),
    ]


def pcm_to_wav_bytes(
    pcm_data: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """Empacota PCM bruto em container WAV na memória RAM (formato ideal do Whisper)."""
    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return out.getvalue()


@dataclass(frozen=True)
class RecordingOutput:
    """Resultado em memória de uma gravação concluída."""

    wav_bytes: bytes
    duration_s: float
    sample_rate: int
    channels: int
    pcm_wiped_from_recorder: bool


class LocalMicrophoneRecorder:
    """Gravador nativo de microfone 100% em RAM via Windows Multimedia API (winmm)."""

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
        bits_per_sample: int = 16,
        max_duration_s: float = 60.0,
        chunk_ms: int = 250,
    ) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.bits_per_sample = bits_per_sample
        self.max_duration_s = max_duration_s
        self.chunk_ms = chunk_ms

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._chunks: list[bytearray] = []
        self._started_at: float | None = None
        self._is_recording = False
        self._last_error: str | None = None

    @staticmethod
    def detect_backend() -> str:
        """Identifica o backend de captura nativo disponível no sistema operacional."""
        system = platform.system()
        if system == "Windows":
            try:
                if int(ctypes.windll.winmm.waveInGetNumDevs()) > 0:
                    return "winmm"
            except Exception:
                pass
            return "none"

        # macOS e Linux: prioriza sounddevice (embutido no binário standalone)
        try:
            import sounddevice as sd  # type: ignore

            devices = sd.query_devices()
            if any(d.get("max_input_channels", 0) > 0 for d in devices):
                return "sounddevice"
        except Exception:
            pass

        if shutil.which("rec"):
            return "sox_rec"
        if system == "Linux" and shutil.which("arecord"):
            return "arecord"
        return "none"

    @staticmethod
    def get_device_count() -> int:
        system = platform.system()
        if system == "Windows":
            try:
                return int(ctypes.windll.winmm.waveInGetNumDevs())
            except Exception:
                return 0
        try:
            import sounddevice as sd  # type: ignore

            return sum(1 for d in sd.query_devices() if d.get("max_input_channels", 0) > 0)
        except Exception:
            return 1 if LocalMicrophoneRecorder.detect_backend() in {"sox_rec", "arecord"} else 0

    def is_available(self) -> bool:
        return self.detect_backend() != "none"

    def status(self) -> dict[str, Any]:
        with self._lock:
            elapsed = round(time.perf_counter() - self._started_at, 2) if self._is_recording and self._started_at else 0.0
            return {
                "available": self.is_available(),
                "backend": self.detect_backend(),
                "os": platform.system(),
                "device_count": self.get_device_count(),
                "is_recording": self._is_recording,
                "elapsed_s": elapsed,
                "last_error": self._last_error,
            }

    def start(self) -> dict[str, Any]:
        """Inicia captura contínua em RAM em uma thread dedicada."""
        if not self.is_available():
            raise RuntimeError("Nenhum microfone disponível detectado pelo sistema operacional.")

        with self._lock:
            if self._is_recording:
                return self.status()
            self._wipe_chunks_locked()
            self._last_error = None
            self._stop_event.clear()
            self._started_at = time.perf_counter()
            self._is_recording = True
            self._thread = threading.Thread(
                target=self._capture_loop,
                name="rastro-mic-capture",
                daemon=True,
            )
            self._thread.start()

        return self.status()

    def stop(self) -> RecordingOutput:
        """Finaliza captura, retorna bytes WAV na RAM e zera os buffers internos."""
        with self._lock:
            thread = self._thread
            started_at = self._started_at
            self._stop_event.set()

        if thread is not None:
            thread.join(timeout=3.0)

        with self._lock:
            self._is_recording = False
            self._thread = None
            self._started_at = None
            if self._last_error:
                err = self._last_error
                self._wipe_chunks_locked()
                raise RuntimeError(f"Erro na captura do microfone: {err}")

            raw_pcm = b"".join(bytes(c) for c in self._chunks)
            self._wipe_chunks_locked()

        bytes_per_sec = self.sample_rate * self.channels * (self.bits_per_sample // 8)
        if len(raw_pcm) > 0:
            duration_s = round(len(raw_pcm) / bytes_per_sec, 2)
        elif started_at is not None:
            duration_s = round(max(0.0, time.perf_counter() - started_at), 2)
        else:
            duration_s = 0.0

        wav_bytes = pcm_to_wav_bytes(
            raw_pcm,
            sample_rate=self.sample_rate,
            channels=self.channels,
            sample_width=self.bits_per_sample // 8,
        )
        return RecordingOutput(
            wav_bytes=wav_bytes,
            duration_s=duration_s,
            sample_rate=self.sample_rate,
            channels=self.channels,
            pcm_wiped_from_recorder=True,
        )

    def cancel(self) -> None:
        """Cancela a gravação em andamento e zera qualquer dado na RAM."""
        with self._lock:
            thread = self._thread
            self._stop_event.set()
        if thread is not None:
            thread.join(timeout=3.0)
        with self._lock:
            self._is_recording = False
            self._thread = None
            self._started_at = None
            self._wipe_chunks_locked()

    def _wipe_chunks_locked(self) -> None:
        for chunk in self._chunks:
            for idx in range(len(chunk)):
                chunk[idx] = 0
            chunk.clear()
        self._chunks.clear()

    def _capture_loop(self) -> None:
        backend = self.detect_backend()
        if backend == "winmm":
            self._capture_loop_winmm()
        elif backend == "sounddevice":
            self._capture_loop_sounddevice()
        elif backend in {"sox_rec", "arecord"}:
            self._capture_loop_pipe(backend)
        else:
            with self._lock:
                self._last_error = "Nenhum backend de microfone disponível neste sistema operacional."
                self._is_recording = False

    def _capture_loop_sounddevice(self) -> None:
        try:
            import sounddevice as sd  # type: ignore

            def callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
                if not self._stop_event.is_set():
                    with self._lock:
                        self._chunks.append(bytearray(indata.tobytes()))

            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                callback=callback,
            ):
                deadline = time.perf_counter() + self.max_duration_s
                while not self._stop_event.is_set() and time.perf_counter() < deadline:
                    time.sleep(0.05)
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
        finally:
            with self._lock:
                self._is_recording = False

    def _capture_loop_pipe(self, backend: str) -> None:
        cmd = (
            [
                "rec",
                "-q",
                "-t",
                "raw",
                "-b",
                str(self.bits_per_sample),
                "-e",
                "signed-integer",
                "-r",
                str(self.sample_rate),
                "-c",
                str(self.channels),
                "-",
            ]
            if backend == "sox_rec"
            else [
                "arecord",
                "-q",
                "-t",
                "raw",
                "-f",
                "S16_LE",
                "-r",
                str(self.sample_rate),
                "-c",
                str(self.channels),
            ]
        )
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            deadline = time.perf_counter() + self.max_duration_s
            while not self._stop_event.is_set() and time.perf_counter() < deadline:
                if proc.stdout is None:
                    break
                data = proc.stdout.read(4096)
                if not data:
                    break
                with self._lock:
                    self._chunks.append(bytearray(data))
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            with self._lock:
                self._is_recording = False

    def _capture_loop_winmm(self) -> None:
        winmm = ctypes.windll.winmm
        block_align = self.channels * (self.bits_per_sample // 8)
        avg_bps = self.sample_rate * block_align
        wfx = _WAVEFORMATEX(
            WAVE_FORMAT_PCM,
            self.channels,
            self.sample_rate,
            avg_bps,
            block_align,
            self.bits_per_sample,
            0,
        )
        hwi = wintypes.HANDLE()
        rc = winmm.waveInOpen(ctypes.byref(hwi), WAVE_MAPPER, ctypes.byref(wfx), 0, 0, CALLBACK_NULL)
        if rc != 0:
            with self._lock:
                self._last_error = f"waveInOpen retornou código {rc}"
                self._is_recording = False
            return

        chunk_bytes = int(avg_bps * (self.chunk_ms / 1000.0))
        num_buffers = 4
        buffers = [ctypes.create_string_buffer(chunk_bytes) for _ in range(num_buffers)]
        headers = [
            _WAVEHDR(ctypes.cast(buf, ctypes.c_char_p), chunk_bytes, 0, 0, 0, 0, 0, 0)
            for buf in buffers
        ]

        try:
            for hdr in headers:
                winmm.waveInPrepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
                winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))

            rc_start = winmm.waveInStart(hwi)
            if rc_start != 0:
                with self._lock:
                    self._last_error = f"waveInStart retornou código {rc_start}"
                return

            deadline = time.perf_counter() + self.max_duration_s
            while not self._stop_event.is_set() and time.perf_counter() < deadline:
                for buf, hdr in zip(buffers, headers):
                    if hdr.dwFlags & WHDR_DONE:
                        recorded = int(hdr.dwBytesRecorded)
                        if recorded > 0:
                            with self._lock:
                                self._chunks.append(bytearray(buf.raw[:recorded]))
                        hdr.dwBytesRecorded = 0
                        hdr.dwFlags &= ~WHDR_DONE
                        winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
                time.sleep(0.03)

            winmm.waveInStop(hwi)
            winmm.waveInReset(hwi)

            # Coleta qualquer áudio parcial restante nos buffers antes de fechar
            for buf, hdr in zip(buffers, headers):
                recorded = int(hdr.dwBytesRecorded)
                if recorded > 0:
                    with self._lock:
                        self._chunks.append(bytearray(buf.raw[:recorded]))
                ctypes.memset(buf, 0, chunk_bytes)
                winmm.waveInUnprepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
        finally:
            winmm.waveInClose(hwi)
            with self._lock:
                self._is_recording = False
