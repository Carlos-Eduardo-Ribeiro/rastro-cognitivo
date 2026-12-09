"""Testes do Orquestrador em Background (sem travar IDE) e Auditoria LGPD."""

from __future__ import annotations

import email
import email.policy
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from src.config import AppConfig
from src.core.metrics_store import MetricsStore, assert_privacy_safe, pseudonymize_student_id
from src.core.orchestrator import CognitiveTraceOrchestrator


class TestOrchestratorAndPrivacy(unittest.TestCase):
    def test_privacy_guard_rejects_source_code_and_audio_fields(self) -> None:
        with self.assertRaises(ValueError):
            assert_privacy_safe({"source_code": "def secret(): pass"})
        with self.assertRaises(ValueError):
            assert_privacy_safe({"audio_bytes": b"1234"})

    def test_student_id_is_pseudonymized_deterministically(self) -> None:
        h1 = pseudonymize_student_id("carlos@ufrpe.br")
        h2 = pseudonymize_student_id("CARLOS@UFRPE.BR ")
        self.assertEqual(h1, h2)
        self.assertTrue(h1.startswith("ALU-"))
        self.assertNotIn("carlos", h1.lower())

    def test_background_evaluation_returns_immediately_and_preserves_privacy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.db"
            cfg = AppConfig(db_path=db_path)
            orch = CognitiveTraceOrchestrator(config=cfg, prefer_ollama=False)
            try:
                secret_code = "class DatabaseSecret999:\n    _instance = None\n    def __new__(cls):\n        return super().__new__(cls)\n"
                analysis = orch.analyze_change("database.py", "", secret_code)
                self.assertTrue(analysis.is_vital_change)

                t0 = time.perf_counter()
                job = orch.submit_evaluation_async(
                    student_id="carlos_real_name",
                    language=analysis.language,
                    structural_category=analysis.primary_category,
                    ast_summary=analysis.ast_summary,
                    complexity_delta=analysis.complexity_delta,
                    ast_vocabulary=analysis.ast_vocabulary,
                    transcription_text="Usei o padrão Singleton na classe para garantir instância única e evitar estourar memória.",
                )
                submit_elapsed = time.perf_counter() - t0
                # Liberação imediata da IDE (< 0.5s)
                self.assertLess(submit_elapsed, 0.5)

                done = orch.wait_for_job(job.job_id, timeout_s=10.0)
                self.assertIsNotNone(done)
                self.assertEqual(done.status, "completed")
                self.assertEqual(done.evaluation["verdict"], "Passar")

                # Registra também uma evasão
                ev = orch.record_evasion("carlos_real_name", "python", "new_class", 2)
                self.assertGreater(ev["event_id"], 0)

                # Auditoria LGPD direta no arquivo SQLite e exportações:
                # nem nome real, nem código-fonte bruto, nem transcrição crua podem vazar
                conn = sqlite3.connect(str(db_path))
                dump = "\n".join(conn.iterdump())
                conn.close()
                self.assertNotIn("DatabaseSecret999", dump)
                self.assertNotIn("carlos_real_name", dump)

                csv_out = orch.store.export_professor_csv()
                eml_out = orch.store.build_professor_email_artifact("prof@ufrpe.br")
                self.assertNotIn("DatabaseSecret999", csv_out)
                self.assertNotIn("carlos_real_name", csv_out)
                self.assertNotIn("DatabaseSecret999", eml_out)
                parsed_eml = email.message_from_string(eml_out, policy=email.policy.default)
                self.assertIn("Relatório Consolidado", str(parsed_eml["Subject"]))
                body_part = parsed_eml.get_body(preferencelist=("plain",))
                self.assertIsNotNone(body_part)
                self.assertIn("Relatório Consolidado", body_part.get_content())
                attachments = list(parsed_eml.iter_attachments())
                self.assertEqual(len(attachments), 1)
                attached_json = json.loads(attachments[0].get_content().decode("utf-8"))
                self.assertEqual(attached_json["students_count"], 1)
                self.assertNotIn("DatabaseSecret999", json.dumps(attached_json))
            finally:
                orch.shutdown()


if __name__ == "__main__":
    unittest.main()
