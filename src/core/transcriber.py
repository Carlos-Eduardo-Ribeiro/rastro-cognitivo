"""Transcrição local de voz via faster-whisper (Passo 5) com privacidade RAM-only.

Inclui:
- Patch de compatibilidade da biblioteca PyAV (`metadata_errors`) validado em va2/tec.
- Injeção do vocabulário técnico da AST no `initial_prompt` (brw.md §6c).
- Limpeza imediata dos buffers de áudio em memória RAM após a transcrição (LGPD / flx.md §3).
- Heurística não-punitiva de fluidez natural a partir dos timestamps de fala.
"""

from __future__ import annotations

import io
import statistics
import threading
import time
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from src.core.hardware_profiler import EdgeAIProfile, select_edge_profile

_AV_PATCHED = False


def apply_pyav_patch() -> bool:
    """Aplica o patch de compatibilidade do `av.open` para versões recentes do PyAV."""
    global _AV_PATCHED
    if _AV_PATCHED:
        return True
    try:
        import av  # type: ignore

        original_open = av.open

        def patched_av_open(*args: Any, **kwargs: Any) -> Any:
            kwargs.pop("metadata_errors", None)
            return original_open(*args, **kwargs)

        av.open = patched_av_open
        _AV_PATCHED = True
        return True
    except Exception:
        return False


@dataclass(frozen=True)
class FluencyMetrics:
    """Indicadores não-punitivos de fluidez vocal para detectar leitura mecânica."""

    duration_s: float
    word_count: int
    words_per_minute: float
    pause_count: int
    pause_variance: float
    fluency_score: int  # 0..100
    delivery_flag: str  # "natural" | "possivel_leitura_robotica" | "muito_curta" | "sem_timestamps"


@dataclass(frozen=True)
class TranscriptionResult:
    """Saída da etapa de transcrição local (Passo 5)."""

    text: str
    language: str
    language_probability: float
    latency_s: float
    model_used: str
    initial_prompt_used: str
    audio_wiped_from_ram: bool
    fluency: FluencyMetrics

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_fluency_from_segments(
    segments: list[tuple[float, float, str]],
    full_text: str,
) -> FluencyMetrics:
    """Analisa cadência, pausas e naturalidade sem aplicar punições de cronômetro."""
    words = [w for w in full_text.strip().split() if w]
    word_count = len(words)

    if not segments:
        return FluencyMetrics(
            duration_s=0.0,
            word_count=word_count,
            words_per_minute=0.0,
            pause_count=0,
            pause_variance=0.0,
            fluency_score=75 if word_count >= 8 else 45,
            delivery_flag="sem_timestamps" if word_count >= 5 else "muito_curta",
        )

    start_t = min(s[0] for s in segments)
    end_t = max(s[1] for s in segments)
    duration_s = max(0.1, round(end_t - start_t, 2))
    wpm = round((word_count / duration_s) * 60.0, 1)

    pauses: list[float] = []
    for idx in range(1, len(segments)):
        gap = max(0.0, segments[idx][0] - segments[idx - 1][1])
        pauses.append(gap)

    pause_count = sum(1 for g in pauses if g >= 0.15)
    pause_variance = round(statistics.pvariance(pauses), 4) if len(pauses) >= 2 else 0.0

    # Leitura humana espontânea geralmente fica entre 90–175 WPM e tem variação natural de pausas
    if word_count < 6:
        flag = "muito_curta"
        score = 40
    elif wpm > 195.0 and pause_variance < 0.01 and len(segments) >= 3:
        flag = "possivel_leitura_robotica"
        score = 55
    elif 75.0 <= wpm <= 185.0:
        flag = "natural"
        score = 88 if pause_count >= 1 or duration_s >= 3.0 else 80
    else:
        flag = "natural"
        score = 72

    return FluencyMetrics(
        duration_s=duration_s,
        word_count=word_count,
        words_per_minute=wpm,
        pause_count=pause_count,
        pause_variance=pause_variance,
        fluency_score=score,
        delivery_flag=flag,
    )


def build_whisper_initial_prompt(ast_vocabulary: list[str] | None) -> str:
    """Constrói prompt inicial do Whisper com identificadores reais da AST (brw.md §6c)."""
    base_terms = [
        "arquitetura",
        "Singleton",
        "banco de dados",
        "instância",
        "memória",
        "AST",
        "função",
        "classe",
        "complexidade",
        "recursão",
        "exceção",
    ]
    merged: list[str] = []
    for term in (ast_vocabulary or []) + base_terms:
        clean = term.strip()
        if clean and clean not in merged:
            merged.append(clean)
    return "Termos técnicos do código: " + ", ".join(merged[:35]) + "."


class LocalTranscriber:
    """Wrapper local do faster-whisper com carregamento preguiçoso e política RAM-only."""

    def __init__(
        self,
        profile: EdgeAIProfile | None = None,
        local_files_only: bool = True,
        beam_size: int = 1,
        download_root: str | Path | None = None,
    ) -> None:
        self.profile = profile or select_edge_profile()
        self.local_files_only = local_files_only
        self.beam_size = beam_size
        self.download_root = str(Path(download_root)) if download_root else None
        self._model: Any = None
        self._model_lock = threading.Lock()
        self._state: str = "idle"
        self._error: str | None = None

    def status(self) -> dict[str, Any]:
        return {
            "model": self.profile.whisper_model,
            "device": self.profile.whisper_device,
            "compute_type": self.profile.whisper_compute_type,
            "state": self._state,
            "loaded": self._model is not None,
            "error": self._error,
        }

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            warnings.filterwarnings("ignore")
            apply_pyav_patch()
            from faster_whisper import WhisperModel  # type: ignore

            kwargs: dict[str, Any] = {
                "device": self.profile.whisper_device,
                "compute_type": self.profile.whisper_compute_type,
            }
            if self.download_root:
                Path(self.download_root).mkdir(parents=True, exist_ok=True)
                kwargs["download_root"] = self.download_root

            self._state = "loading"
            self._error = None
            try:
                self._model = WhisperModel(
                    self.profile.whisper_model,
                    local_files_only=self.local_files_only,
                    **kwargs,
                )
            except Exception:
                if not self.local_files_only:
                    self._state = "error"
                    raise
                self._state = "downloading"
                self._model = WhisperModel(
                    self.profile.whisper_model,
                    local_files_only=False,
                    **kwargs,
                )
            self._state = "ready"
            return self._model

    def warmup(self) -> bool:
        """Pré-carrega o modelo Whisper na RAM para eliminar latência de cold start."""
        try:
            self._get_model()
            return True
        except Exception:
            return False

    def transcribe_bytes(
        self,
        audio_bytes: bytes,
        ast_vocabulary: list[str] | None = None,
        language: str | None = "pt",
    ) -> TranscriptionResult:
        """Transcreve áudio diretamente da RAM e sobrescreve o buffer imediatamente após."""
        t0 = time.perf_counter()
        prompt = build_whisper_initial_prompt(ast_vocabulary)
        mutable_buf = bytearray(audio_bytes)
        stream = io.BytesIO(mutable_buf)
        wiped = False
        try:
            model = self._get_model()
            raw_segments, info = model.transcribe(
                stream,
                beam_size=self.beam_size,
                language=language,
                initial_prompt=prompt,
            )
            seg_tuples: list[tuple[float, float, str]] = []
            parts: list[str] = []
            for seg in raw_segments:
                txt = seg.text.strip()
                seg_tuples.append((float(seg.start), float(seg.end), txt))
                if txt:
                    parts.append(txt)
            full_text = " ".join(parts).strip()
            detected_lang = getattr(info, "language", language or "pt")
            lang_prob = float(getattr(info, "language_probability", 1.0))
        finally:
            # Garantia explícita de privacidade: zera áudio na RAM e fecha stream
            stream.close()
            for i in range(len(mutable_buf)):
                mutable_buf[i] = 0
            mutable_buf.clear()
            wiped = True

        latency_s = round(time.perf_counter() - t0, 3)
        fluency = compute_fluency_from_segments(seg_tuples, full_text)
        return TranscriptionResult(
            text=full_text,
            language=detected_lang,
            language_probability=round(lang_prob, 4),
            latency_s=latency_s,
            model_used=f"faster-whisper:{self.profile.whisper_model}({self.profile.whisper_device}/{self.profile.whisper_compute_type})",
            initial_prompt_used=prompt,
            audio_wiped_from_ram=wiped,
            fluency=fluency,
        )

    def transcribe_file(
        self,
        audio_path: str | Path,
        ast_vocabulary: list[str] | None = None,
        language: str | None = "pt",
        delete_after: bool = False,
    ) -> TranscriptionResult:
        """Lê um arquivo de áudio para RAM, transcreve e opcionalmente remove o temporário."""
        path = Path(audio_path)
        raw = path.read_bytes()
        try:
            return self.transcribe_bytes(raw, ast_vocabulary=ast_vocabulary, language=language)
        finally:
            del raw
            if delete_after and path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
