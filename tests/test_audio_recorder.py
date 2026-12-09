"""Testes do gravador nativo de microfone em memória RAM (winmm)."""

from __future__ import annotations

import io
import time
import unittest
import wave

from src.core.audio_recorder import LocalMicrophoneRecorder, pcm_to_wav_bytes


class TestAudioRecorder(unittest.TestCase):
    def test_pcm_to_wav_bytes_produces_valid_16khz_mono_wav(self) -> None:
        pcm = b"\x00\x00" * 1600  # 0.1s a 16kHz 16-bit mono
        wav_bytes = pcm_to_wav_bytes(pcm, sample_rate=16000, channels=1, sample_width=2)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnframes(), 1600)

    def test_native_windows_microphone_captures_in_ram_and_wipes(self) -> None:
        rec = LocalMicrophoneRecorder()
        if not rec.is_available():
            self.skipTest("Sem dispositivo de microfone disponível neste ambiente.")

        st = rec.start()
        self.assertTrue(st["is_recording"])
        time.sleep(0.65)
        out = rec.stop()
        self.assertTrue(out.pcm_wiped_from_recorder)
        self.assertGreater(len(out.wav_bytes), 44)
        self.assertGreater(out.duration_s, 0.0)
        self.assertFalse(rec.status()["is_recording"])

        with wave.open(io.BytesIO(out.wav_bytes), "rb") as wf:
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnchannels(), 1)


if __name__ == "__main__":
    unittest.main()
