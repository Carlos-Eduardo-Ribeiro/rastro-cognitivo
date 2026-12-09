"""Testes unitários do Avaliador Semântico, Context Gate (T4) e Ablação Regex."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from src.core.ast_analyzer import analyze_code_change
from src.core.evaluator import (
    KeywordBaselineEvaluator,
    SemanticEvaluator,
    build_strict_rubric_prompt,
    is_valid_ast_context,
    normalize_text,
)


class TestEvaluator(unittest.TestCase):
    def setUp(self) -> None:
        self.evaluator = SemanticEvaluator(prefer_ollama=False)

    def test_phonetic_normalization_handles_whisper_errors(self) -> None:
        norm = normalize_text("Usei o cicloton para nao abrir conecção e evitar que estore a memória.")
        self.assertIn("singleton", norm)
        self.assertIn("conexao", norm)
        self.assertIn("estoure", norm)

    def test_context_gate_blocks_missing_ast_t4_regression(self) -> None:
        self.assertFalse(is_valid_ast_context(""))
        self.assertFalse(is_valid_ast_context("NENHUMA - ABLAÇÃO"))

        res = self.evaluator.evaluate(
            ast_context="NENHUMA - ABLAÇÃO",
            transcription="Usei o padrão singleton para não abrir um monte de conexão.",
        )
        self.assertEqual(res.verdict, "Barrar")
        self.assertEqual(res.reason_code, "MISSING_AST_CONTEXT")
        self.assertFalse(res.prompt_included_ast)

    def test_approves_valid_justification_and_phonetic_noise_t1_t2(self) -> None:
        ast_ctx = "Arquivo=database.py (python) | Padroes=Singleton, Database/Connection | Simbolos=class Database"
        r1 = self.evaluator.evaluate(
            ast_context=ast_ctx,
            transcription="Usei o padrão singleton para não abrir várias conexões e estourar a memória.",
        )
        self.assertEqual(r1.verdict, "Passar")
        self.assertGreaterEqual(r1.scores.overall, 70)

        r2 = self.evaluator.evaluate(
            ast_context=ast_ctx,
            transcription="Usei o cicloton para nao abrir conecção e estore a memória do servidor.",
        )
        self.assertEqual(r2.verdict, "Passar")

    def test_blocks_generic_excuse_and_ast_mismatch_t3_t24(self) -> None:
        ast_ctx = "Arquivo=database.py (python) | Padroes=Singleton, Database/Connection | Simbolos=class Database"
        r3 = self.evaluator.evaluate(
            ast_context=ast_ctx,
            transcription="Eu fiz assim porque o professor mandou e ficou mais bonito na tela.",
        )
        self.assertEqual(r3.verdict, "Barrar")
        self.assertEqual(r3.reason_code, "GENERIC_EXCUSE")

        # Caso T24: AST é validador, fala recita Singleton/Banco de dados -> DEVE BARRAR
        r24 = self.evaluator.evaluate(
            ast_context="Arquivo=validator.py (python) | Simbolos=function validate_payload(schema, data)",
            transcription="Usei o padrão Singleton no banco de dados para evitar múltiplas conexões e economizar memória.",
        )
        self.assertEqual(r24.verdict, "Barrar")

    def test_refusal_and_irrelevant_text_score_strictly_zero(self) -> None:
        ast_ctx = "Arquivo=database.py (python) | Padroes=Singleton, Database/Connection | Simbolos=class Database"
        for text in (
            "não tô afim de falar",
            "Não quero explicar nada agora",
            "hoje o céu está azul e gosto de pizza de calabresa",
            "tanto faz isso daí",
        ):
            res = self.evaluator.evaluate(ast_context=ast_ctx, transcription=text)
            self.assertEqual(res.verdict, "Barrar", f"Deveria barrar: {text}")
            self.assertEqual(res.scores.overall, 0, f"Deveria zerar nota (0/100) para: {text}")
            self.assertEqual(res.scores.alinhamento_ast, 0)
            self.assertEqual(res.scores.causalidade_tecnica, 0)
            self.assertEqual(res.scores.sinal_fluidez, 0)

    def test_real_pandas_script_extracts_rich_ast_and_approves_real_transcription(self) -> None:
        pandas_code = (
            "import pandas as pd\n\n"
            "df = pd.DataFrame({\n"
            '    "produto": ["A", "B", "A", "C", "B"],\n'
            '    "vendas": [120, 80, 150, 200, 90],\n'
            '    "preco": [10, 20, 10, 15, 20]\n'
            "})\n"
            'df["faturamento"] = df["vendas"] * df["preco"]\n'
            'resumo = df.groupby("produto")["faturamento"].sum()\n'
            "resumo = resumo.sort_values(ascending=False)\n"
            'media = df["faturamento"].mean()\n'
            'maior = df.loc[df["faturamento"].idxmax()]\n'
            'print("Faturamento por produto:")\n'
            "print(resumo)\n"
        )
        analysis = analyze_code_change("vendas.py", "", pandas_code)
        self.assertTrue(analysis.is_vital_change)
        self.assertIn("DataPipeline/Pandas", analysis.detected_patterns)
        self.assertIn("faturamento", analysis.ast_summary)
        self.assertIn("groupby", analysis.ast_summary)
        self.assertIn("sort_values", analysis.ast_summary)
        self.assertIn("idxmax", analysis.ast_summary)

        real_speech = (
            "Bom, esse código ele criava no DataFrame de Vendas. Ele calcula o faturamento de cada registro, "
            "multiplicando a quantidade vendida pelo preço. Ele abre os dados do produto para descobrir o "
            "faturamento total de cada um e ordena os produtos do maior para o menor. Em seguida, basicamente, "
            "ele calcula o faturamento médio de todas as vezes que identifica o registro individual que apresentou "
            "o maior faturamento, que exigiu em essa informação final."
        )
        res = self.evaluator.evaluate(ast_context=analysis.ast_summary, transcription=real_speech)
        self.assertEqual(res.verdict, "Passar")
        self.assertGreaterEqual(res.scores.overall, 85)

        # Mesmo se o Qwen 1.5B der falso negativo, o cross-check AST corrige
        mock_fn = MagicMock()
        mock_fn.status_code = 200
        mock_fn.json.return_value = {
            "response": json.dumps(
                {
                    "veredito": "Barrar",
                    "alinhamento_ast": 10,
                    "causalidade_tecnica": 10,
                    "coerencia_semantica": 10,
                    "lacunas": ["explicacao"],
                    "feedback": "O aluno não explica o que o código faz.",
                }
            )
        }
        ev_ollama = SemanticEvaluator(prefer_ollama=True)
        with patch("src.core.evaluator.requests.post", return_value=mock_fn):
            res_cc = ev_ollama.evaluate(ast_context=analysis.ast_summary, transcription=real_speech)
            self.assertEqual(res_cc.verdict, "Passar")
            self.assertIn("ast_crosscheck", res_cc.engine_used)
            self.assertGreaterEqual(res_cc.scores.overall, 85)

    def test_ollama_json_integration_mocked(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "response": json.dumps(
                {
                    "veredito": "Passar",
                    "alinhamento_ast": 92,
                    "causalidade_tecnica": 88,
                    "coerencia_semantica": 90,
                    "lacunas": [],
                    "feedback": "Explicação alinhada à AST.",
                }
            )
        }
        ev = SemanticEvaluator(prefer_ollama=True)
        with patch("src.core.evaluator.requests.post", return_value=mock_resp) as post_mock:
            res = ev.evaluate(
                ast_context="Arquivo=db.py | Padroes=Singleton",
                transcription="Usei singleton para garantir conexão única.",
            )
            self.assertEqual(res.verdict, "Passar")
            self.assertEqual(res.scores.alinhamento_ast, 92)
            self.assertTrue(res.engine_used.startswith("ollama:"))
            self.assertEqual(post_mock.call_count, 1)

    def test_strict_prompt_contains_ast_and_phonetic_tolerance_rules(self) -> None:
        prompt = build_strict_rubric_prompt("Padroes=Singleton", "Usei cicloton")
        self.assertIn("CONTEXTO OBRIGATÓRIO", prompt)
        self.assertIn("TOLERÂNCIA FONÉTICA", prompt)
        self.assertIn("Padroes=Singleton", prompt)

    def test_regex_baseline_fails_on_phonetic_noise(self) -> None:
        baseline = KeywordBaselineEvaluator()
        res = baseline.evaluate(
            ast_context="Padroes=Singleton",
            transcription="Usei o cicloton para evitar conecção demais e que estore tudo.",
        )
        self.assertEqual(res.verdict, "Barrar")

    def test_embedded_gguf_runtime_takes_priority_without_ollama(self) -> None:
        class _FakeGGUF:
            def __init__(self) -> None:
                self.profile = type("P", (), {"gguf_filename": "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf"})()

            def is_ready(self) -> bool:
                return True

            def cached_model_path(self):
                return None

            def generate(self, prompt: str, max_tokens: int = 160, temperature: float = 0.0) -> str:
                return json.dumps(
                    {
                        "veredito": "Passar",
                        "alinhamento_ast": 95,
                        "causalidade_tecnica": 92,
                        "coerencia_semantica": 90,
                        "lacunas": [],
                        "feedback": "Avaliado pelo Qwen GGUF embarcado.",
                    }
                )

        ev = SemanticEvaluator(prefer_ollama=False, gguf_runtime=_FakeGGUF())
        res = ev.evaluate(
            ast_context="Arquivo=db.py | Padroes=Singleton, Database/Connection",
            transcription="Usei Singleton para manter conexão única com o banco e evitar estourar memória.",
        )
        self.assertEqual(res.verdict, "Passar")
        self.assertTrue(res.engine_used.startswith("llama.cpp:"))
        self.assertEqual(res.scores.alinhamento_ast, 95)


if __name__ == "__main__":
    unittest.main()
