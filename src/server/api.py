"""API REST local (Starlette + Uvicorn) do Rastro Cognitivo (Edge AI Edition).

Executa exclusivamente em 127.0.0.1 (localhost), garantindo que áudio e código
nunca saiam da máquina do aluno.
"""

from __future__ import annotations

import base64
import hmac
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from src import __version__
from src.config import DEFAULT_CONFIG, TCLE_PATH, AppConfig
from src.core.audio_recorder import LocalMicrophoneRecorder
from src.core.orchestrator import CognitiveTraceOrchestrator


class _LocalTokenAuthMiddleware(BaseHTTPMiddleware):
    """Exige `X-Local-Token` em todos os endpoints (exceto /health) quando configurado.

    Bloqueia páginas web externas ou processos locais não autorizados de acessar
    o microfone (`/audio/start`) ou métricas locais.
    """

    def __init__(self, app: Any, expected_token: str) -> None:
        super().__init__(app)
        self.expected_token = expected_token

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if not self.expected_token or request.url.path == "/health":
            return await call_next(request)
        provided = request.headers.get("x-local-token", "").strip()
        if not provided or not hmac.compare_digest(provided, self.expected_token):
            return JSONResponse(
                {"error": "Acesso local não autorizado: header X-Local-Token ausente ou inválido."},
                status_code=401,
            )
        return await call_next(request)


def create_app(
    orchestrator: CognitiveTraceOrchestrator | None = None,
    config: AppConfig = DEFAULT_CONFIG,
    recorder: LocalMicrophoneRecorder | None = None,
) -> Starlette:
    """Fábrica da aplicação Starlette com injeção de dependência para testes."""
    orch = orchestrator or CognitiveTraceOrchestrator(config=config)
    mic = recorder or LocalMicrophoneRecorder()

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "version": __version__,
                "service": "rastro-cognitivo-edge-ai",
                "privacy_mode": "100%_local_edge",
                "auth_required": bool(config.local_api_token),
                "ollama_available": orch.evaluator.is_ollama_available(),
                "models": orch.models_status(),
                "microphone": mic.status(),
                "hardware_profile": orch.profile.to_dict(),
            }
        )

    async def bootstrap_models(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            body = {}
        download_gguf = bool(body.get("download_gguf", True))
        orch.warmup_async(download_gguf=download_gguf)
        return JSONResponse({"status": "warming_up", "models": orch.models_status()}, status_code=202)

    async def get_tcle(_request: Request) -> JSONResponse:
        text = TCLE_PATH.read_text(encoding="utf-8") if Path(TCLE_PATH).exists() else "TCLE não encontrado."
        return JSONResponse({"tcle_version": "1.0-CNS510", "content": text})

    async def post_consent(request: Request) -> JSONResponse:
        body = await request.json()
        student_id = str(body.get("student_id", "")).strip()
        if not student_id:
            return JSONResponse({"error": "Campo 'student_id' é obrigatório."}, status_code=400)
        res = orch.store.record_consent(student_id=student_id, tcle_version=str(body.get("tcle_version", "1.0-CNS510")))
        return JSONResponse(res, status_code=201)

    async def analyze_diff(request: Request) -> JSONResponse:
        body = await request.json()
        file_path = str(body.get("file_path", "untitled.py"))
        before_code = str(body.get("before_code", ""))
        after_code = str(body.get("after_code", ""))
        result = orch.analyze_change(file_path=file_path, before_code=before_code, after_code=after_code)
        return JSONResponse(result.to_dict())

    async def evaluate_async(request: Request) -> JSONResponse:
        body: dict[str, Any] = await request.json()
        student_id = str(body.get("student_id", "aluno_local"))
        language = str(body.get("language", "python"))
        structural_category = str(body.get("structural_category", "unknown"))
        ast_summary = str(body.get("ast_summary", ""))
        complexity_delta = int(body.get("complexity_delta", 0))
        ast_vocabulary = list(body.get("ast_vocabulary", []))
        transcription_text = body.get("transcription_text")
        audio_b64 = body.get("audio_base64")

        audio_bytes: bytes | None = None
        if audio_b64:
            try:
                audio_bytes = base64.b64decode(audio_b64)
            except Exception:
                return JSONResponse({"error": "Campo 'audio_base64' inválido."}, status_code=400)

        job = orch.submit_evaluation_async(
            student_id=student_id,
            language=language,
            structural_category=structural_category,
            ast_summary=ast_summary,
            complexity_delta=complexity_delta,
            ast_vocabulary=ast_vocabulary,
            audio_bytes=audio_bytes,
            transcription_text=str(transcription_text) if transcription_text is not None else None,
        )
        return JSONResponse(job.to_dict(), status_code=202)

    async def get_job(request: Request) -> JSONResponse:
        job_id = request.path_params["job_id"]
        job = orch.get_job(job_id)
        if job is None:
            return JSONResponse({"error": "Job não encontrado."}, status_code=404)
        return JSONResponse(job.to_dict())

    async def post_evasion(request: Request) -> JSONResponse:
        body = await request.json()
        student_id = str(body.get("student_id", "aluno_local"))
        language = str(body.get("language", "unknown"))
        structural_category = str(body.get("structural_category", "unknown"))
        complexity_delta = int(body.get("complexity_delta", 0))
        res = orch.record_evasion(
            student_id=student_id,
            language=language,
            structural_category=structural_category,
            complexity_delta=complexity_delta,
        )
        return JSONResponse(res, status_code=201)

    async def student_metrics(request: Request) -> JSONResponse:
        student_id = request.path_params["student_id"]
        return JSONResponse(orch.store.get_student_report(student_id))

    async def professor_metrics(_request: Request) -> JSONResponse:
        return JSONResponse(orch.store.get_professor_dashboard_summary())

    async def professor_export(request: Request) -> PlainTextResponse:
        fmt = request.query_params.get("format", "csv").lower()
        if fmt == "eml":
            email_to = request.query_params.get("to", "professor@ufrpe.br")
            eml = orch.store.build_professor_email_artifact(professor_email=email_to)
            return PlainTextResponse(eml, media_type="message/rfc822")
        csv_data = orch.store.export_professor_csv()
        return PlainTextResponse(csv_data, media_type="text/csv")

    async def audio_start(_request: Request) -> JSONResponse:
        try:
            st = mic.start()
            return JSONResponse({"status": "recording", **st}, status_code=200)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)

    async def audio_cancel(_request: Request) -> JSONResponse:
        mic.cancel()
        return JSONResponse({"status": "cancelled"}, status_code=200)

    async def audio_stop_and_evaluate(request: Request) -> JSONResponse:
        body: dict[str, Any] = await request.json()
        try:
            rec = mic.stop()
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

        if len(rec.wav_bytes) <= 44:
            return JSONResponse(
                {"error": "Nenhum áudio capturado do microfone. Fale próximo ao microfone e tente novamente."},
                status_code=400,
            )

        job = orch.submit_evaluation_async(
            student_id=str(body.get("student_id", "aluno_local")),
            language=str(body.get("language", "python")),
            structural_category=str(body.get("structural_category", "unknown")),
            ast_summary=str(body.get("ast_summary", "")),
            complexity_delta=int(body.get("complexity_delta", 0)),
            ast_vocabulary=list(body.get("ast_vocabulary", [])),
            audio_bytes=rec.wav_bytes,
            transcription_text=None,
        )
        payload = job.to_dict()
        payload["recorded_duration_s"] = rec.duration_s
        return JSONResponse(payload, status_code=202)

    routes = [
        Route("/health", health, methods=["GET"]),
        Route("/bootstrap", bootstrap_models, methods=["POST"]),
        Route("/tcle", get_tcle, methods=["GET"]),
        Route("/consent", post_consent, methods=["POST"]),
        Route("/analyze-diff", analyze_diff, methods=["POST"]),
        Route("/audio/start", audio_start, methods=["POST"]),
        Route("/audio/cancel", audio_cancel, methods=["POST"]),
        Route("/audio/stop-and-evaluate", audio_stop_and_evaluate, methods=["POST"]),
        Route("/evaluate", evaluate_async, methods=["POST"]),
        Route("/jobs/{job_id}", get_job, methods=["GET"]),
        Route("/evasion", post_evasion, methods=["POST"]),
        Route("/metrics/student/{student_id}", student_metrics, methods=["GET"]),
        Route("/metrics/professor", professor_metrics, methods=["GET"]),
        Route("/metrics/professor/export", professor_export, methods=["GET"]),
    ]

    app = Starlette(debug=False, routes=routes)
    app.state.orchestrator = orch
    app.state.recorder = mic
    # Segurança: NÃO habilita CORS aberto (*); protege endpoints com X-Local-Token quando configurado
    if config.local_api_token:
        app.add_middleware(_LocalTokenAuthMiddleware, expected_token=config.local_api_token)
    return app


app = create_app()
