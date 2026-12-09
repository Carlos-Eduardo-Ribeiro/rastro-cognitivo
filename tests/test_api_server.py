"""Testes de integração HTTP da API local Starlette e validação cruzada de artefatos E1/E2."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from src.config import RESULTS_DIR, AppConfig
from src.core.audio_recorder import RecordingOutput, pcm_to_wav_bytes
from src.core.orchestrator import CognitiveTraceOrchestrator
from src.core.transcriber import FluencyMetrics, TranscriptionResult
from src.server.api import create_app


class _FakeRecorder:
    def __init__(self) -> None:
        self.recording = False

    def status(self) -> dict:
        return {"available": True, "device_count": 1, "is_recording": self.recording, "elapsed_s": 0.0, "last_error": None}

    def start(self) -> dict:
        self.recording = True
        return self.status()

    def cancel(self) -> None:
        self.recording = False

    def stop(self) -> RecordingOutput:
        self.recording = False
        wav = pcm_to_wav_bytes(b"\x01\x00" * 3200)
        return RecordingOutput(wav_bytes=wav, duration_s=0.2, sample_rate=16000, channels=1, pcm_wiped_from_recorder=True)


class _FakeTranscriber:
    def transcribe_bytes(self, audio_bytes: bytes, ast_vocabulary=None, language="pt") -> TranscriptionResult:
        return TranscriptionResult(
            text="Usei o padrão Singleton na classe Database para evitar múltiplas conexões e estourar a memória.",
            language="pt",
            language_probability=0.99,
            latency_s=0.01,
            model_used="fake-whisper",
            initial_prompt_used="",
            audio_wiped_from_ram=True,
            fluency=FluencyMetrics(3.5, 16, 130.0, 1, 0.05, 88, "natural"),
        )


class TestAPIServerAndArtifacts(unittest.TestCase):
    def test_full_http_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(db_path=Path(tmp) / "api_test.db")
            orch = CognitiveTraceOrchestrator(config=cfg, prefer_ollama=False)
            app = create_app(orchestrator=orch, config=cfg)
            try:
                with TestClient(app) as client:
                    # 1. Health & Hardware Profile
                    r_health = client.get("/health")
                    self.assertEqual(r_health.status_code, 200)
                    health_data = r_health.json()
                    self.assertEqual(health_data["privacy_mode"], "100%_local_edge")
                    self.assertIn("hardware_profile", health_data)

                    # 2. TCLE & Consentimento
                    r_tcle = client.get("/tcle")
                    self.assertEqual(r_tcle.status_code, 200)
                    self.assertIn("LGPD", r_tcle.json()["content"])

                    r_cons = client.post("/consent", json={"student_id": "aluno_api"})
                    self.assertEqual(r_cons.status_code, 201)

                    # 3. Analyze Diff (AST)
                    r_diff = client.post(
                        "/analyze-diff",
                        json={
                            "file_path": "database.py",
                            "before_code": "class Database:\n    pass\n",
                            "after_code": (
                                "class Database:\n"
                                "    _instance = None\n"
                                "    def __new__(cls):\n"
                                "        if cls._instance is None:\n"
                                "            cls._instance = super().__new__(cls)\n"
                                "        return cls._instance\n"
                            ),
                        },
                    )
                    self.assertEqual(r_diff.status_code, 200)
                    diff_data = r_diff.json()
                    self.assertTrue(diff_data["is_vital_change"])

                    # 4. Evaluate Async (202 Accepted) + Poll Job
                    r_eval = client.post(
                        "/evaluate",
                        json={
                            "student_id": "aluno_api",
                            "language": diff_data["language"],
                            "structural_category": diff_data["primary_category"],
                            "ast_summary": diff_data["ast_summary"],
                            "complexity_delta": diff_data["complexity_delta"],
                            "ast_vocabulary": diff_data["ast_vocabulary"],
                            "transcription_text": "Usei Singleton na classe Database para evitar múltiplas conexões e estourar a memória.",
                        },
                    )
                    self.assertEqual(r_eval.status_code, 202)
                    job_id = r_eval.json()["job_id"]
                    done = orch.wait_for_job(job_id, timeout_s=10.0)
                    self.assertEqual(done.status, "completed")

                    r_job = client.get(f"/jobs/{job_id}")
                    self.assertEqual(r_job.status_code, 200)
                    self.assertEqual(r_job.json()["evaluation"]["verdict"], "Passar")

                    # 5. Evasion
                    r_ev = client.post(
                        "/evasion",
                        json={
                            "student_id": "aluno_api",
                            "language": "python",
                            "structural_category": "new_class",
                            "complexity_delta": 3,
                        },
                    )
                    self.assertEqual(r_ev.status_code, 201)

                    # 6. Metrics & Exports
                    r_stu = client.get("/metrics/student/aluno_api")
                    self.assertEqual(r_stu.status_code, 200)
                    self.assertEqual(r_stu.json()["evaluated_count"], 1)
                    self.assertEqual(r_stu.json()["evasion_count"], 1)

                    r_prof = client.get("/metrics/professor")
                    self.assertEqual(r_prof.status_code, 200)
                    self.assertEqual(r_prof.json()["students_count"], 1)

                    r_csv = client.get("/metrics/professor/export?format=csv")
                    self.assertEqual(r_csv.status_code, 200)
                    self.assertIn("student_hash", r_csv.text)

                    r_eml = client.get("/metrics/professor/export?format=eml&to=prof@ufrpe.br")
                    self.assertEqual(r_eml.status_code, 200)
                    self.assertIn("Subject: [Rastro Cognitivo]", r_eml.text)
            finally:
                orch.shutdown()

    def test_native_audio_endpoints_start_stop_and_evaluate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(db_path=Path(tmp) / "audio_api_test.db")
            orch = CognitiveTraceOrchestrator(
                config=cfg,
                transcriber=_FakeTranscriber(),  # type: ignore[arg-type]
                prefer_ollama=False,
            )
            app = create_app(orchestrator=orch, config=cfg, recorder=_FakeRecorder())  # type: ignore[arg-type]
            try:
                with TestClient(app) as client:
                    r_start = client.post("/audio/start")
                    self.assertEqual(r_start.status_code, 200)
                    self.assertTrue(r_start.json()["is_recording"])

                    r_stop = client.post(
                        "/audio/stop-and-evaluate",
                        json={
                            "student_id": "aluno_mic",
                            "language": "python",
                            "structural_category": "pattern_singleton",
                            "ast_summary": "Arquivo=database.py (python) | Padroes=Singleton, Database/Connection | Simbolos=class Database",
                            "complexity_delta": 2,
                            "ast_vocabulary": ["Database", "Singleton"],
                        },
                    )
                    self.assertEqual(r_stop.status_code, 202)
                    job_id = r_stop.json()["job_id"]
                    done = orch.wait_for_job(job_id, timeout_s=10.0)
                    self.assertIsNotNone(done)
                    self.assertEqual(done.status, "completed")
                    self.assertEqual(done.evaluation["verdict"], "Passar")

                    r_cancel = client.post("/audio/cancel")
                    self.assertEqual(r_cancel.status_code, 200)
            finally:
                orch.shutdown()

    def test_local_token_middleware_blocks_unauthenticated_requests_and_disables_wildcard_cors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(db_path=Path(tmp) / "auth_api.db", local_api_token="sessao-secreta-123")
            orch = CognitiveTraceOrchestrator(config=cfg, prefer_ollama=False)
            app = create_app(orchestrator=orch, config=cfg, recorder=_FakeRecorder())  # type: ignore[arg-type]
            try:
                with TestClient(app) as client:
                    # /health aberto e sem CORS wildcard
                    r_h = client.get("/health", headers={"Origin": "https://evil.example"})
                    self.assertEqual(r_h.status_code, 200)
                    self.assertTrue(r_h.json()["auth_required"])
                    self.assertNotIn("access-control-allow-origin", {k.lower() for k in r_h.headers})

                    # Sem token -> 401
                    self.assertEqual(client.post("/audio/start").status_code, 401)
                    self.assertEqual(client.get("/tcle").status_code, 401)

                    # Com token errado -> 401
                    self.assertEqual(client.get("/tcle", headers={"X-Local-Token": "errado"}).status_code, 401)

                    # Com token correto -> 200
                    r_ok = client.get("/tcle", headers={"X-Local-Token": "sessao-secreta-123"})
                    self.assertEqual(r_ok.status_code, 200)
            finally:
                orch.shutdown()

    def test_reproducible_experiment_artifacts_exist_and_are_consistent(self) -> None:
        candidate_dirs = [RESULTS_DIR, RESULTS_DIR.parent.parent / "results"]
        found_dir = next((d for d in candidate_dirs if (d / "e1_results.json").exists()), None)
        if found_dir is None:
            self.skipTest("Artefatos acadêmicos E1/E2 não incluídos no repositório isolado da extensão.")

        e1_path = found_dir / "e1_results.json"
        e2_path = found_dir / "e2_results.json"
        self.assertTrue(e1_path.exists(), "results/e1_results.json deve existir")
        self.assertTrue(e2_path.exists(), "results/e2_results.json deve existir")

        e1 = json.loads(e1_path.read_text(encoding="utf-8"))
        self.assertEqual(e1["test_cases_count"], 30)
        self.assertTrue(e1["t4_context_gate_regression_check"]["blocked_correctly"])
        full_row = e1["summary_table"][0]
        self.assertTrue(full_row["passes_fn_threshold_10pct"])
        self.assertTrue(full_row["passes_latency_threshold_30s"])

        e2 = json.loads(e2_path.read_text(encoding="utf-8"))
        self.assertEqual(e2["data_nature"], "SIMULACAO_PROTOCOLO_PRE_CEP")
        self.assertEqual(e2["participants_count"], 8)
        self.assertTrue(e2["meets_protocol_threshold_30pct"])


if __name__ == "__main__":
    unittest.main()
