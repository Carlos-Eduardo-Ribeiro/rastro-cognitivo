"""Testes unitários do Hardware Profiler adaptativo (Passo 0)."""

from __future__ import annotations

import unittest

from src.core.hardware_profiler import HardwareSnapshot, inspect_hardware, select_edge_profile


class TestHardwareProfiler(unittest.TestCase):
    def test_inspect_real_machine_returns_valid_snapshot(self) -> None:
        snap = inspect_hardware()
        self.assertGreaterEqual(snap.cpu_physical_cores, 1)
        self.assertGreaterEqual(snap.cpu_logical_cores, snap.cpu_physical_cores)
        self.assertGreater(snap.ram_total_gb, 0.5)

    def test_select_high_profile_with_gpu(self) -> None:
        snap = HardwareSnapshot("Windows 11", 8, 16, 16.0, 10.0, True, 8.0)
        prof = select_edge_profile(snap)
        self.assertEqual(prof.tier, "high")
        self.assertEqual(prof.llm_model, "qwen2.5-coder:7b")
        self.assertEqual(prof.whisper_device, "cuda")
        self.assertEqual(prof.execution_mode, "local_edge")

    def test_select_medium_profile_8gb_cpu(self) -> None:
        # Perfil Acer Aspire 5 validado no va2/tec
        snap = HardwareSnapshot("Windows 11", 4, 8, 8.0, 4.2, False, 0.0)
        prof = select_edge_profile(snap)
        self.assertEqual(prof.tier, "medium")
        self.assertEqual(prof.llm_model, "qwen2.5-coder:1.5b")
        self.assertEqual(prof.whisper_model, "small")
        self.assertEqual(prof.whisper_compute_type, "int8")
        self.assertEqual(prof.execution_mode, "local_edge")

    def test_select_low_profile_6gb_prioritizes_local(self) -> None:
        snap = HardwareSnapshot("Linux", 2, 4, 6.0, 3.0, False, 0.0)
        prof = select_edge_profile(snap)
        self.assertEqual(prof.tier, "low")
        self.assertEqual(prof.llm_model, "qwen2.5-coder:0.5b")
        self.assertEqual(prof.whisper_model, "tiny")
        self.assertEqual(prof.execution_mode, "local_edge")

    def test_ultra_low_cloud_fallback_only_when_explicitly_allowed(self) -> None:
        snap = HardwareSnapshot("Linux", 2, 2, 3.0, 1.2, False, 0.0)
        local_only = select_edge_profile(snap, allow_cloud_fallback=False)
        self.assertEqual(local_only.execution_mode, "local_edge")

        with_cloud = select_edge_profile(snap, allow_cloud_fallback=True)
        self.assertEqual(with_cloud.execution_mode, "cloud_fallback")
        self.assertEqual(with_cloud.llm_model, "cloud_api_user_key")


if __name__ == "__main__":
    unittest.main()
