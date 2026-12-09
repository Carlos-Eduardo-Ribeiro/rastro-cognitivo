"""Testes unitários do Transcritor Local (Passo 5), patch PyAV e privacidade RAM-only."""

from __future__ import annotations

import types
import unittest

from src.core.transcriber import (
    LocalTranscriber,
    apply_pyav_patch,
    build_whisper_initial_prompt,
    compute_fluency_from_segments,
)


class _FakeWhisperModel:
    def __init__(self) -> None:
        self.last_initial_prompt = ""

    def transcribe(self, stream, beam_size=5, language="pt", initial_prompt=""):
        self.last_initial_prompt = initial_prompt
        # Confirma que recebeu bytes em memória
        data = stream.read()
        assert len(data) > 0
        seg1 = types.SimpleNamespace(
            start=0.0,
            end=3.2,
            text="Usei o padrão Singleton na classe Database",
        )
        seg2 = types.SimpleNamespace(
            start=3.6,
            end=7.0,
            text="para evitar múltiplas conexões e estourar a memória.",
        )
        info = types.SimpleNamespace(language="pt", language_probability=0.98)
        return [seg1, seg2], info


class TestTranscriber(unittest.TestCase):
    def test_pyav_patch_succeeds(self) -> None:
        self.assertTrue(apply_pyav_patch())

    def test_build_whisper_prompt_injects_ast_vocabulary(self) -> None:
        prompt = build_whisper_initial_prompt(["DatabaseConnection", "get_instance"])
        self.assertIn("DatabaseConnection", prompt)
        self.assertIn("get_instance", prompt)
        self.assertIn("Singleton", prompt)

    def test_fluency_metrics_detects_natural_vs_short_vs_robotic(self) -> None:
        natural = compute_fluency_from_segments(
            [(0.0, 3.0, "Usei o padrão Singleton"), (3.5, 6.8, "para evitar múltiplas conexões no banco")],
            "Usei o padrão Singleton para evitar múltiplas conexões no banco",
        )
        self.assertEqual(natural.delivery_flag, "natural")
        self.assertGreaterEqual(natural.fluency_score, 75)

        short = compute_fluency_from_segments([(0.0, 0.8, "Fiz assim")], "Fiz assim")
        self.assertEqual(short.delivery_flag, "muito_curta")

        robotic_text = " ".join(["palavra"] * 45)
        robotic = compute_fluency_from_segments(
            [(0.0, 3.0, " ".join(["palavra"] * 15)), (3.02, 6.02, " ".join(["palavra"] * 15)), (6.04, 9.04, " ".join(["palavra"] * 15))],
            robotic_text,
        )
        self.assertEqual(robotic.delivery_flag, "possivel_leitura_robotica")

    def test_transcribe_bytes_uses_ram_and_wipes_buffer(self) -> None:
        transcriber = LocalTranscriber()
        fake = _FakeWhisperModel()
        transcriber._model = fake

        result = transcriber.transcribe_bytes(
            audio_bytes=b"RIFF\x00\x00\x00\x00WAVEfmt ",
            ast_vocabulary=["Database", "Singleton"],
            language="pt",
        )
        self.assertTrue(result.audio_wiped_from_ram)
        self.assertIn("Singleton", result.text)
        self.assertIn("Database", fake.last_initial_prompt)
        self.assertEqual(result.language, "pt")


if __name__ == "__main__":
    unittest.main()
