"""Armazenamento local de métricas e exportador LGPD (Passos 8 e 9).

Política rigorosa de privacidade (`flx.md` §3):
- NUNCA armazena áudio bruto ou código-fonte do aluno.
- Pseudonimiza o identificador do estudante via SHA-256 + salt local.
- Registra apenas métricas de desempenho, lacunas conceituais, latências e
  eventos de evasão (alertas ignorados) para o relatório do aluno e dashboard
  consolidado do professor.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from src.config import DEFAULT_CONFIG, DEFAULT_DB_PATH

FORBIDDEN_PRIVACY_KEYS: frozenset[str] = frozenset(
    {
        "source_code",
        "before_code",
        "after_code",
        "raw_audio",
        "audio_bytes",
        "audio_base64",
        "code_diff",
        "full_code",
    }
)


def pseudonymize_student_id(student_id: str, salt: str = DEFAULT_CONFIG.privacy_salt) -> str:
    """Gera pseudônimo estável (SHA-256 truncado) para o dashboard do professor."""
    digest = hashlib.sha256(f"{salt}:{student_id.strip().lower()}".encode("utf-8")).hexdigest()
    return f"ALU-{digest[:10].upper()}"


def assert_privacy_safe(payload: dict[str, Any]) -> None:
    """Garante em tempo de execução que nenhum payload persistido/exportado vaza código ou áudio."""
    for key in payload:
        if key.lower() in FORBIDDEN_PRIVACY_KEYS:
            raise ValueError(
                f"Violação de privacidade (LGPD): o campo '{key}' não pode ser salvo ou exportado."
            )


class MetricsStore:
    """Repositório SQLite local para métricas do aluno e agregação do professor."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH, salt: str = DEFAULT_CONFIG.privacy_salt) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.salt = salt
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS consents (
                    student_hash TEXT PRIMARY KEY,
                    accepted_at TEXT NOT NULL,
                    tcle_version TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_hash TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,           -- evaluated | evasion
                    language TEXT NOT NULL,
                    structural_category TEXT NOT NULL,
                    complexity_delta INTEGER NOT NULL DEFAULT 0,
                    verdict TEXT NOT NULL,              -- Passar | Barrar | Evasao
                    reason_code TEXT NOT NULL,
                    score_overall INTEGER NOT NULL DEFAULT 0,
                    score_ast INTEGER NOT NULL DEFAULT 0,
                    score_causality INTEGER NOT NULL DEFAULT 0,
                    score_coherence INTEGER NOT NULL DEFAULT 0,
                    score_fluency INTEGER NOT NULL DEFAULT 0,
                    knowledge_gaps_json TEXT NOT NULL DEFAULT '[]',
                    latency_whisper_s REAL NOT NULL DEFAULT 0.0,
                    latency_llm_s REAL NOT NULL DEFAULT 0.0,
                    latency_total_s REAL NOT NULL DEFAULT 0.0,
                    hardware_tier TEXT NOT NULL DEFAULT 'medium',
                    engine_used TEXT NOT NULL DEFAULT 'local'
                );
                """
            )

    def record_consent(self, student_id: str, tcle_version: str = "1.0-CNS510") -> dict[str, Any]:
        student_hash = pseudonymize_student_id(student_id, self.salt)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO consents (student_hash, accepted_at, tcle_version)
                VALUES (?, ?, ?)
                ON CONFLICT(student_hash) DO UPDATE SET accepted_at=excluded.accepted_at, tcle_version=excluded.tcle_version
                """,
                (student_hash, now, tcle_version),
            )
        return {"student_hash": student_hash, "accepted_at": now, "tcle_version": tcle_version}

    def has_consent(self, student_id: str) -> bool:
        student_hash = pseudonymize_student_id(student_id, self.salt)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM consents WHERE student_hash = ?",
                (student_hash,),
            ).fetchone()
        return row is not None

    def record_event(self, record: dict[str, Any]) -> int:
        """Persiste um evento de avaliação ou evasão após validar Privacy Guard."""
        assert_privacy_safe(record)
        student_hash = record.get("student_hash") or pseudonymize_student_id(
            str(record.get("student_id", "anonimo")), self.salt
        )
        now = record.get("timestamp") or datetime.now(timezone.utc).isoformat()
        gaps = record.get("knowledge_gaps", [])
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (
                    student_hash, timestamp, event_type, language, structural_category,
                    complexity_delta, verdict, reason_code,
                    score_overall, score_ast, score_causality, score_coherence, score_fluency,
                    knowledge_gaps_json, latency_whisper_s, latency_llm_s, latency_total_s,
                    hardware_tier, engine_used
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    student_hash,
                    now,
                    str(record.get("event_type", "evaluated")),
                    str(record.get("language", "unknown")),
                    str(record.get("structural_category", "unknown")),
                    int(record.get("complexity_delta", 0)),
                    str(record.get("verdict", "Barrar")),
                    str(record.get("reason_code", "OK")),
                    int(record.get("score_overall", 0)),
                    int(record.get("score_ast", 0)),
                    int(record.get("score_causality", 0)),
                    int(record.get("score_coherence", 0)),
                    int(record.get("score_fluency", 0)),
                    json.dumps(gaps, ensure_ascii=False),
                    float(record.get("latency_whisper_s", 0.0)),
                    float(record.get("latency_llm_s", 0.0)),
                    float(record.get("latency_total_s", 0.0)),
                    str(record.get("hardware_tier", "medium")),
                    str(record.get("engine_used", "local")),
                ),
            )
            return int(cur.lastrowid)

    def list_events(self, student_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if student_id:
                s_hash = (
                    student_id
                    if student_id.startswith("ALU-")
                    else pseudonymize_student_id(student_id, self.salt)
                )
                rows = conn.execute(
                    "SELECT * FROM events WHERE student_hash = ? ORDER BY event_id ASC",
                    (s_hash,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM events ORDER BY event_id ASC").fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["knowledge_gaps"] = json.loads(item.pop("knowledge_gaps_json", "[]"))
            items.append(item)
        return items

    def get_student_report(self, student_id: str) -> dict[str, Any]:
        """Gera o relatório individual de evolução técnica do estudante (Passo 8)."""
        s_hash = (
            student_id
            if student_id.startswith("ALU-")
            else pseudonymize_student_id(student_id, self.salt)
        )
        events = self.list_events(s_hash)
        evaluated = [e for e in events if e["event_type"] == "evaluated"]
        evasions = [e for e in events if e["event_type"] == "evasion"]
        passed = [e for e in evaluated if e["verdict"] == "Passar"]
        failed = [e for e in evaluated if e["verdict"] == "Barrar"]

        gap_counter: Counter[str] = Counter()
        for e in evaluated:
            gap_counter.update(e["knowledge_gaps"])

        avg_overall = round(sum(e["score_overall"] for e in evaluated) / len(evaluated), 1) if evaluated else 0.0
        avg_ast = round(sum(e["score_ast"] for e in evaluated) / len(evaluated), 1) if evaluated else 0.0
        avg_causality = round(sum(e["score_causality"] for e in evaluated) / len(evaluated), 1) if evaluated else 0.0
        avg_coherence = round(sum(e["score_coherence"] for e in evaluated) / len(evaluated), 1) if evaluated else 0.0
        avg_fluency = round(sum(e["score_fluency"] for e in evaluated) / len(evaluated), 1) if evaluated else 0.0

        total_alerts = len(evaluated) + len(evasions)
        evasion_rate = round(len(evasions) / total_alerts, 4) if total_alerts else 0.0
        pass_rate = round(len(passed) / len(evaluated), 4) if evaluated else 0.0

        recommendations = [
            f"Revisar fundamento '{topic}' ({count} ocorrência(s) de lacuna)."
            for topic, count in gap_counter.most_common(4)
        ]
        if evasion_rate > 0.25:
            recommendations.append(
                "Atenção: taxa de alertas ignorados acima de 25%. Responder por voz reforça a retenção."
            )

        return {
            "student_hash": s_hash,
            "total_alerts": total_alerts,
            "evaluated_count": len(evaluated),
            "passed_count": len(passed),
            "failed_count": len(failed),
            "evasion_count": len(evasions),
            "pass_rate": pass_rate,
            "evasion_rate": evasion_rate,
            "average_scores": {
                "overall": avg_overall,
                "alinhamento_ast": avg_ast,
                "causalidade_tecnica": avg_causality,
                "coerencia_semantica": avg_coherence,
                "sinal_fluidez": avg_fluency,
            },
            "top_knowledge_gaps": dict(gap_counter.most_common(10)),
            "study_recommendations": recommendations,
            "timeline": [
                {
                    "event_id": e["event_id"],
                    "timestamp": e["timestamp"],
                    "event_type": e["event_type"],
                    "category": e["structural_category"],
                    "verdict": e["verdict"],
                    "score_overall": e["score_overall"],
                    "latency_total_s": e["latency_total_s"],
                }
                for e in events
            ],
        }

    def get_professor_dashboard_summary(self) -> dict[str, Any]:
        """Consolida métricas pseudonimizadas da turma para o professor (Passo 9)."""
        events = self.list_events()
        evaluated = [e for e in events if e["event_type"] == "evaluated"]
        evasions = [e for e in events if e["event_type"] == "evasion"]
        passed = [e for e in evaluated if e["verdict"] == "Passar"]

        by_student: dict[str, list[dict[str, Any]]] = defaultdict(list)
        gap_counter: Counter[str] = Counter()
        category_counter: Counter[str] = Counter()

        for e in events:
            by_student[e["student_hash"]].append(e)
            category_counter[e["structural_category"]] += 1
            gap_counter.update(e["knowledge_gaps"])

        student_rows: list[dict[str, Any]] = []
        for s_hash, s_events in sorted(by_student.items()):
            s_eval = [e for e in s_events if e["event_type"] == "evaluated"]
            s_evas = [e for e in s_events if e["event_type"] == "evasion"]
            s_pass = [e for e in s_eval if e["verdict"] == "Passar"]
            total = len(s_events)
            student_rows.append(
                {
                    "student_hash": s_hash,
                    "total_alerts": total,
                    "evaluated": len(s_eval),
                    "passed": len(s_pass),
                    "failed": len(s_eval) - len(s_pass),
                    "evasions": len(s_evas),
                    "evasion_rate": round(len(s_evas) / total, 4) if total else 0.0,
                    "pass_rate": round(len(s_pass) / len(s_eval), 4) if s_eval else 0.0,
                    "avg_score": round(sum(e["score_overall"] for e in s_eval) / len(s_eval), 1)
                    if s_eval
                    else 0.0,
                }
            )

        total_alerts = len(events)
        avg_latency = (
            round(sum(e["latency_total_s"] for e in evaluated) / len(evaluated), 2)
            if evaluated
            else 0.0
        )

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "privacy_guarantee": "Apenas métricas pseudonimizadas; áudio e código-fonte nunca saem do PC do aluno.",
            "students_count": len(by_student),
            "total_alerts": total_alerts,
            "evaluated_count": len(evaluated),
            "passed_count": len(passed),
            "failed_count": len(evaluated) - len(passed),
            "evasion_count": len(evasions),
            "class_pass_rate": round(len(passed) / len(evaluated), 4) if evaluated else 0.0,
            "class_evasion_rate": round(len(evasions) / total_alerts, 4) if total_alerts else 0.0,
            "avg_latency_total_s": avg_latency,
            "top_knowledge_gaps": dict(gap_counter.most_common(10)),
            "events_by_category": dict(category_counter.most_common(10)),
            "students": student_rows,
        }

    def export_professor_csv(self) -> str:
        """Exporta resumo pseudonimizado em CSV (sem código nem áudio)."""
        summary = self.get_professor_dashboard_summary()
        output = io.StringIO()
        fieldnames = [
            "student_hash",
            "total_alerts",
            "evaluated",
            "passed",
            "failed",
            "evasions",
            "evasion_rate",
            "pass_rate",
            "avg_score",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in summary["students"]:
            writer.writerow(row)
        return output.getvalue()

    def build_professor_email_artifact(
        self,
        professor_email: str,
        discipline_name: str = "IA for Good / Programação",
    ) -> str:
        """Gera artefato `.eml` pronto para envio ao professor (flx.md §3)."""
        summary = self.get_professor_dashboard_summary()
        msg = EmailMessage()
        msg["Subject"] = f"[Rastro Cognitivo] Relatório Consolidado — {discipline_name}"
        msg["From"] = "rastro-cognitivo-local@edge.local"
        msg["To"] = professor_email

        body = (
            f"Relatório Consolidado — Rastro Cognitivo (Edge AI Edition)\n"
            f"Gerado em: {summary['generated_at']}\n"
            f"Garantia LGPD: {summary['privacy_guarantee']}\n\n"
            f"Alunos monitorados (pseudonimizados): {summary['students_count']}\n"
            f"Total de alertas estruturais: {summary['total_alerts']}\n"
            f"Justificativas avaliadas: {summary['evaluated_count']} "
            f"(Taxa de aprovação: {summary['class_pass_rate']*100:.1f}%)\n"
            f"Alertas ignorados (Evasão): {summary['evasion_count']} "
            f"(Taxa de evasão: {summary['class_evasion_rate']*100:.1f}%)\n"
            f"Latência média local: {summary['avg_latency_total_s']:.2f}s\n\n"
            f"Principais lacunas da turma: {json.dumps(summary['top_knowledge_gaps'], ensure_ascii=False)}\n"
        )
        msg.set_content(body)
        msg.add_attachment(
            json.dumps(summary, ensure_ascii=False, indent=2).encode("utf-8"),
            maintype="application",
            subtype="json",
            filename="rastro_cognitivo_metricas.json",
        )
        return msg.as_string()
