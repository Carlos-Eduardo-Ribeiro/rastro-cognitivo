"""Orquestrador Assíncrono em Background do Rastro Cognitivo (Passos 1–9).

Implementa a decisão arquitetural crítica do `sem2.md` Slide 2:
- O aluno grava o áudio e a IDE libera imediatamente (<100ms).
- A inferência local (Whisper + Qwen2.5-Coder) roda em thread separada de background.
- Ao concluir, grava apenas as métricas pseudonimizadas no `MetricsStore` e limpa
  qualquer buffer efêmero de áudio/código.
"""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.config import DEFAULT_CONFIG, AppConfig
from src.core.ast_analyzer import ASTAnalysisResult, analyze_code_change
from src.core.evaluator import EvaluationResult, SemanticEvaluator
from src.core.gguf_runtime import EmbeddedGGUFRuntime
from src.core.hardware_profiler import EdgeAIProfile, select_edge_profile
from src.core.metrics_store import MetricsStore
from src.core.transcriber import FluencyMetrics, LocalTranscriber, TranscriptionResult


@dataclass
class BackgroundJob:
    """Representação do estado de uma avaliação assíncrona em background."""

    job_id: str
    status: str  # "queued" | "processing" | "completed" | "failed"
    created_at: str
    stage: str = "queued"  # "queued" | "transcribing" | "evaluating" | "completed" | "failed"
    completed_at: str | None = None
    transcription_preview: str | None = None
    evaluation: dict[str, Any] | None = None
    event_id: int | None = None
    latency_whisper_s: float = 0.0
    latency_llm_s: float = 0.0
    latency_total_s: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CognitiveTraceOrchestrator:
    """Coordena AST, Whisper, llama.cpp GGUF/Qwen, fila em background e persistência LGPD."""

    def __init__(
        self,
        config: AppConfig = DEFAULT_CONFIG,
        profile: EdgeAIProfile | None = None,
        store: MetricsStore | None = None,
        transcriber: LocalTranscriber | None = None,
        evaluator: SemanticEvaluator | None = None,
        gguf_runtime: EmbeddedGGUFRuntime | None = None,
        prefer_ollama: bool = True,
    ) -> None:
        self.config = config
        self.profile = profile or select_edge_profile(allow_cloud_fallback=config.allow_cloud_fallback)
        self.store = store or MetricsStore(db_path=config.db_path, salt=config.privacy_salt)
        self.transcriber = transcriber or LocalTranscriber(
            profile=self.profile,
            download_root=config.models_dir / "whisper",
        )
        self.gguf_runtime = gguf_runtime or EmbeddedGGUFRuntime(
            profile=self.profile,
            models_dir=config.models_dir,
            auto_download=config.auto_download_gguf,
        )
        self.evaluator = evaluator or SemanticEvaluator(
            model_name=self.profile.llm_model,
            ollama_url=config.ollama_url,
            timeout_s=config.ollama_timeout_s,
            prefer_ollama=prefer_ollama,
            gguf_runtime=self.gguf_runtime,
        )
        self._executor = ThreadPoolExecutor(
            max_workers=config.max_background_workers,
            thread_name_prefix="rastro-edge-worker",
        )
        self._jobs: dict[str, BackgroundJob] = {}
        self._job_completed_monotonic: dict[str, float] = {}
        self._lock = threading.Lock()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True)

    def models_status(self) -> dict[str, Any]:
        return {
            "whisper": self.transcriber.status(),
            "gguf_llama_cpp": self.gguf_runtime.status(),
            "ollama_available": self.evaluator.is_ollama_available(),
        }

    def warmup_async(self, download_gguf: bool | None = None) -> None:
        """Pré-aquece Whisper e (se habilitado) baixa/carrega Qwen GGUF em background."""
        should_dl_gguf = self.config.auto_download_gguf if download_gguf is None else download_gguf

        def _worker() -> None:
            self.transcriber.warmup()
            if self.gguf_runtime.is_library_installed():
                self.gguf_runtime.load(allow_download=should_dl_gguf)

        t = threading.Thread(
            target=_worker,
            name="rastro-models-warmup",
            daemon=True,
        )
        t.start()

    def _purge_expired_transcriptions_locked(self) -> None:
        """Remove `transcription_preview` da RAM após TTL curto (rigor LGPD)."""
        now = time.monotonic()
        ttl = self.config.job_transcription_ttl_s
        for jid, finished_at in list(self._job_completed_monotonic.items()):
            if (now - finished_at) >= ttl:
                job = self._jobs.get(jid)
                if job is not None:
                    job.transcription_preview = None
                self._job_completed_monotonic.pop(jid, None)

    def analyze_change(self, file_path: str, before_code: str, after_code: str) -> ASTAnalysisResult:
        """Executa Passos 2 e 3 (determinísticos, <1s, sem IA)."""
        return analyze_code_change(
            file_path=file_path,
            before_code=before_code,
            after_code=after_code,
            min_paste_lines=self.config.min_paste_lines,
            min_complexity_delta=self.config.min_complexity_delta,
        )

    def record_evasion(
        self,
        student_id: str,
        language: str,
        structural_category: str,
        complexity_delta: int = 0,
    ) -> dict[str, Any]:
        """Registra Passo 4 -> Passo 8 quando o aluno ignora o alerta não-intrusivo."""
        event_id = self.store.record_event(
            {
                "student_id": student_id,
                "event_type": "evasion",
                "language": language,
                "structural_category": structural_category,
                "complexity_delta": complexity_delta,
                "verdict": "Evasao",
                "reason_code": "ALERT_IGNORED",
                "score_overall": 0,
                "score_ast": 0,
                "score_causality": 0,
                "score_coherence": 0,
                "score_fluency": 0,
                "knowledge_gaps": ["evasao_justificativa"],
                "latency_whisper_s": 0.0,
                "latency_llm_s": 0.0,
                "latency_total_s": 0.0,
                "hardware_tier": self.profile.tier,
                "engine_used": "rule_evasion_tracker",
            }
        )
        return {"event_id": event_id, "status": "evasion_recorded"}

    def submit_evaluation_async(
        self,
        student_id: str,
        language: str,
        structural_category: str,
        ast_summary: str,
        complexity_delta: int = 0,
        ast_vocabulary: list[str] | None = None,
        audio_bytes: bytes | None = None,
        transcription_text: str | None = None,
        fluency: FluencyMetrics | None = None,
    ) -> BackgroundJob:
        """Enfileira Passos 5–8 em thread separada e libera a IDE imediatamente."""
        job_id = str(uuid.uuid4())
        job = BackgroundJob(
            job_id=job_id,
            status="queued",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock:
            self._jobs[job_id] = job

        self._executor.submit(
            self._run_job,
            job_id,
            student_id,
            language,
            structural_category,
            ast_summary,
            complexity_delta,
            ast_vocabulary or [],
            audio_bytes,
            transcription_text,
            fluency,
        )
        return job

    def _run_job(
        self,
        job_id: str,
        student_id: str,
        language: str,
        structural_category: str,
        ast_summary: str,
        complexity_delta: int,
        ast_vocabulary: list[str],
        audio_bytes: bytes | None,
        transcription_text: str | None,
        fluency: FluencyMetrics | None,
    ) -> None:
        t0 = time.perf_counter()
        with self._lock:
            self._jobs[job_id].status = "processing"

        try:
            latency_whisper = 0.0
            final_text = transcription_text or ""
            final_fluency = fluency

            # Passo 5: Transcrição local em RAM (se áudio foi fornecido)
            if audio_bytes is not None:
                with self._lock:
                    self._jobs[job_id].stage = "transcribing"
                tr_res: TranscriptionResult = self.transcriber.transcribe_bytes(
                    audio_bytes=audio_bytes,
                    ast_vocabulary=ast_vocabulary,
                    language="pt",
                )
                final_text = tr_res.text
                latency_whisper = tr_res.latency_s
                final_fluency = tr_res.fluency
                # Garante que referência ao áudio local é liberada antes do passo 7
                audio_bytes = None

            # Passos 6 e 7: Context Gate + Rubrica Semântica + Qwen/Fallback
            with self._lock:
                self._jobs[job_id].stage = "evaluating"
            eval_res: EvaluationResult = self.evaluator.evaluate(
                ast_context=ast_summary,
                transcription=final_text,
                fluency=final_fluency,
            )
            latency_total = round(time.perf_counter() - t0, 4)

            # Passo 8: Persiste exclusivamente métricas pseudonimizadas (sem código nem áudio)
            event_id = self.store.record_event(
                {
                    "student_id": student_id,
                    "event_type": "evaluated",
                    "language": language,
                    "structural_category": structural_category,
                    "complexity_delta": complexity_delta,
                    "verdict": eval_res.verdict,
                    "reason_code": eval_res.reason_code,
                    "score_overall": eval_res.scores.overall,
                    "score_ast": eval_res.scores.alinhamento_ast,
                    "score_causality": eval_res.scores.causalidade_tecnica,
                    "score_coherence": eval_res.scores.coerencia_semantica,
                    "score_fluency": eval_res.scores.sinal_fluidez,
                    "knowledge_gaps": eval_res.knowledge_gaps,
                    "latency_whisper_s": latency_whisper,
                    "latency_llm_s": eval_res.latency_s,
                    "latency_total_s": latency_total,
                    "hardware_tier": self.profile.tier,
                    "engine_used": eval_res.engine_used,
                }
            )

            with self._lock:
                job = self._jobs[job_id]
                job.status = "completed"
                job.stage = "completed"
                job.completed_at = datetime.now(timezone.utc).isoformat()
                job.transcription_preview = final_text
                job.evaluation = eval_res.to_dict()
                job.event_id = event_id
                job.latency_whisper_s = latency_whisper
                job.latency_llm_s = eval_res.latency_s
                job.latency_total_s = latency_total
                self._job_completed_monotonic[job_id] = time.monotonic()
                self._purge_expired_transcriptions_locked()
        except Exception as exc:
            with self._lock:
                job = self._jobs[job_id]
                job.status = "failed"
                job.stage = "failed"
                job.completed_at = datetime.now(timezone.utc).isoformat()
                job.error = str(exc)

    def get_job(self, job_id: str) -> BackgroundJob | None:
        with self._lock:
            self._purge_expired_transcriptions_locked()
            return self._jobs.get(job_id)

    def wait_for_job(self, job_id: str, timeout_s: float = 30.0) -> BackgroundJob | None:
        """Utilitário para testes síncronos aguardarem o término de um job em background."""
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            job = self.get_job(job_id)
            if job is None or job.status in {"completed", "failed"}:
                return job
            time.sleep(0.02)
        return self.get_job(job_id)
