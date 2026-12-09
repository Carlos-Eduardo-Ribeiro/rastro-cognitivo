"""Testes unitários do Extrator de AST e Filtro de Mudanças Vitais (Passos 2 e 3)."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.ast_analyzer import analyze_code_change, analyze_git_working_tree


class TestASTAnalyzer(unittest.TestCase):
    def test_ignores_config_and_markdown_files(self) -> None:
        res_json = analyze_code_change("package.json", "{}", '{"name": "demo"}')
        self.assertFalse(res_json.is_vital_change)
        self.assertEqual(res_json.primary_category, "ignored_config")

        res_md = analyze_code_change("README.md", "# A", "# A\nmais texto")
        self.assertFalse(res_md.is_vital_change)

    def test_ignores_cosmetic_comments_and_whitespace_python(self) -> None:
        before = "def soma(a, b):\n    return a + b\n"
        after = "# Apenas um comentário novo\ndef soma(a, b):\n    # comentário interno\n    return a + b\n\n"
        res = analyze_code_change("utils.py", before, after)
        self.assertFalse(res.is_vital_change)
        self.assertEqual(res.complexity_delta, 0)

    def test_detects_singleton_pattern_and_extracts_vocabulary_python(self) -> None:
        before = "class Database:\n    pass\n"
        after = (
            "class Database:\n"
            "    _instance = None\n\n"
            "    def __new__(cls):\n"
            "        if cls._instance is None:\n"
            "            cls._instance = super().__new__(cls)\n"
            "        return cls._instance\n"
        )
        res = analyze_code_change("database.py", before, after)
        self.assertTrue(res.is_vital_change)
        self.assertIn("Singleton", res.detected_patterns)
        self.assertNotIn("Recursion", res.detected_patterns)
        self.assertIn("Database", res.ast_vocabulary)
        self.assertIn("Singleton", res.ast_summary)
        self.assertTrue(len(res.reflective_question) > 10)

    def test_detects_recursion_and_complexity_spike_python(self) -> None:
        before = "def calcular(n):\n    return n\n"
        after = (
            "def calcular(n):\n"
            "    if n <= 1:\n"
            "        return 1\n"
            "    if n % 2 == 0:\n"
            "        return n * calcular(n - 1)\n"
            "    return n + calcular(n - 1)\n"
        )
        res = analyze_code_change("math_ops.py", before, after)
        self.assertTrue(res.is_vital_change)
        self.assertIn("Recursion", res.detected_patterns)
        self.assertGreaterEqual(res.complexity_delta, 2)

    def test_detects_java_singleton_structure(self) -> None:
        before = "public class Database {}\n"
        after = (
            "public class Database {\n"
            "    private static Database instance;\n"
            "    public static Database getInstance() {\n"
            "        if (instance == null) { instance = new Database(); }\n"
            "        return instance;\n"
            "    }\n"
            "}\n"
        )
        res = analyze_code_change("Database.java", before, after)
        self.assertTrue(res.is_vital_change)
        self.assertEqual(res.language, "java")
        self.assertIn("Singleton", res.detected_patterns)

    def test_handles_incomplete_syntax_gracefully(self) -> None:
        res = analyze_code_change("broken.py", "", "def incompleta(a,")
        self.assertFalse(res.is_vital_change)
        self.assertEqual(res.primary_category, "syntax_incomplete")

    def test_analyze_git_working_tree_on_temp_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
            subprocess.run(["git", "config", "user.email", "test@ufrpe.br"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
            app_file = repo / "service.py"
            app_file.write_text("def run():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "service.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, capture_output=True, check=True)

            app_file.write_text(
                "class ConnectionPool:\n"
                "    _instance = None\n"
                "    def __new__(cls):\n"
                "        if cls._instance is None:\n"
                "            cls._instance = super().__new__(cls)\n"
                "        return cls._instance\n",
                encoding="utf-8",
            )
            results = analyze_git_working_tree(repo)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0].is_vital_change)
            self.assertIn("Singleton", results[0].detected_patterns)


if __name__ == "__main__":
    unittest.main()
