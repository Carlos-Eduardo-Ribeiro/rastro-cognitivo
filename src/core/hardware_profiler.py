"""Profiling adaptativo de hardware (Passo 0 — Edge AI Edition).

Inspeciona CPU, RAM e GPU localmente e seleciona os modelos locais (Qwen2.5-Coder +
Whisper) mais adequados sem travar a máquina do aluno. Prioriza sempre execução
100% local; fallback em nuvem só é sugerido se explicitamente autorizado.
"""

from __future__ import annotations

import os
import platform
from dataclasses import asdict, dataclass
from typing import Any

import psutil


@dataclass(frozen=True)
class HardwareSnapshot:
    """Leitura instantânea dos recursos do computador do estudante."""

    os_name: str
    cpu_physical_cores: int
    cpu_logical_cores: int
    ram_total_gb: float
    ram_available_gb: float
    has_cuda_gpu: bool
    gpu_vram_gb: float


@dataclass(frozen=True)
class EdgeAIProfile:
    """Configuração selecionada de modelos locais segundo o perfil de hardware."""

    tier: str  # "high" | "medium" | "low" | "ultra_low"
    whisper_model: str
    whisper_device: str
    whisper_compute_type: str
    llm_model: str
    gguf_repo_id: str
    gguf_filename: str
    gguf_approx_mb: int
    estimated_ram_gb: float
    execution_mode: str  # "local_edge" | "cloud_fallback"
    rationale: str
    snapshot: HardwareSnapshot

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _detect_cuda_gpu() -> tuple[bool, float]:
    """Detecta GPU CUDA e VRAM disponível sem obrigar torch CUDA."""
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            vram_gb = round(props.total_memory / (1024**3), 2)
            return True, vram_gb
    except Exception:
        pass
    return False, 0.0


def inspect_hardware() -> HardwareSnapshot:
    """Coleta métricas reais de CPU, memória RAM e GPU da máquina atual."""
    vm = psutil.virtual_memory()
    has_gpu, vram_gb = _detect_cuda_gpu()
    physical = psutil.cpu_count(logical=False) or 1
    logical = psutil.cpu_count(logical=True) or os.cpu_count() or 1
    return HardwareSnapshot(
        os_name=f"{platform.system()} {platform.release()}",
        cpu_physical_cores=int(physical),
        cpu_logical_cores=int(logical),
        ram_total_gb=round(vm.total / (1024**3), 2),
        ram_available_gb=round(vm.available / (1024**3), 2),
        has_cuda_gpu=has_gpu,
        gpu_vram_gb=vram_gb,
    )


def select_edge_profile(
    snapshot: HardwareSnapshot | None = None,
    allow_cloud_fallback: bool = False,
) -> EdgeAIProfile:
    """Seleciona o par (Whisper, Qwen2.5-Coder) com degradação suave local-first."""
    snap = snapshot or inspect_hardware()

    # Perfil High: GPU dedicada >= 6GB ou >= 16GB RAM com >= 6 núcleos físicos
    if (snap.has_cuda_gpu and snap.gpu_vram_gb >= 6.0) or (
        snap.ram_total_gb >= 15.5 and snap.cpu_physical_cores >= 6
    ):
        device = "cuda" if snap.has_cuda_gpu else "cpu"
        compute_type = "float16" if snap.has_cuda_gpu else "int8"
        return EdgeAIProfile(
            tier="high",
            whisper_model="small",
            whisper_device=device,
            whisper_compute_type=compute_type,
            llm_model="qwen2.5-coder:7b",
            gguf_repo_id="Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
            gguf_filename="qwen2.5-coder-3b-instruct-q4_k_m.gguf",
            gguf_approx_mb=2050,
            estimated_ram_gb=6.5,
            execution_mode="local_edge",
            rationale=(
                "Hardware robusto detectado (>=16GB RAM ou GPU dedicada): usa "
                "Qwen2.5-Coder 3B/7B GGUF para alta fluência em PT-BR e Whisper small."
            ),
            snapshot=snap,
        )

    # Perfil Medium: 7.5GB–15.5GB RAM (perfil validado no Acer Aspire 5 / tec.md)
    if snap.ram_total_gb >= 7.5:
        return EdgeAIProfile(
            tier="medium",
            whisper_model="small",
            whisper_device="cpu",
            whisper_compute_type="int8",
            llm_model="qwen2.5-coder:1.5b",
            gguf_repo_id="Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF",
            gguf_filename="qwen2.5-coder-1.5b-instruct-q4_k_m.gguf",
            gguf_approx_mb=1050,
            estimated_ram_gb=3.5,
            execution_mode="local_edge",
            rationale=(
                "Perfil balanceado (8–15GB RAM): Whisper small (CPU/int8) + "
                "Qwen2.5-Coder 1.5B GGUF (Q4_K_M), validado em background sem travar a IDE."
            ),
            snapshot=snap,
        )

    # Perfil Low: 4GB–7.5GB RAM (degradação suave priorizando Edge AI local)
    if snap.ram_total_gb >= 4.0:
        return EdgeAIProfile(
            tier="low",
            whisper_model="tiny",
            whisper_device="cpu",
            whisper_compute_type="int8",
            llm_model="qwen2.5-coder:0.5b",
            gguf_repo_id="Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF",
            gguf_filename="qwen2.5-coder-0.5b-instruct-q4_k_m.gguf",
            gguf_approx_mb=400,
            estimated_ram_gb=1.6,
            execution_mode="local_edge",
            rationale=(
                "Hardware restrito (4–7.5GB RAM): degradação suave para Whisper tiny + "
                "Qwen2.5-Coder 0.5B GGUF mantendo privacidade 100% local."
            ),
            snapshot=snap,
        )

    # Perfil Ultra Low (<4GB RAM): só recorre a nuvem se explicitamente habilitado
    if allow_cloud_fallback:
        return EdgeAIProfile(
            tier="ultra_low",
            whisper_model="tiny",
            whisper_device="cpu",
            whisper_compute_type="int8",
            llm_model="cloud_api_user_key",
            gguf_repo_id="Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF",
            gguf_filename="qwen2.5-coder-0.5b-instruct-q4_k_m.gguf",
            gguf_approx_mb=400,
            estimated_ram_gb=0.6,
            execution_mode="cloud_fallback",
            rationale=(
                "RAM abaixo de 4GB e fallback em nuvem autorizado pelo usuário: "
                "usa API externa com chave própria."
            ),
            snapshot=snap,
        )

    return EdgeAIProfile(
        tier="ultra_low",
        whisper_model="tiny",
        whisper_device="cpu",
        whisper_compute_type="int8",
        llm_model="qwen2.5-coder:0.5b",
        gguf_repo_id="Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF",
        gguf_filename="qwen2.5-coder-0.5b-instruct-q4_k_m.gguf",
        gguf_approx_mb=400,
        estimated_ram_gb=1.2,
        execution_mode="local_edge",
        rationale=(
            "RAM abaixo de 4GB sem fallback em nuvem habilitado: mantém execução "
            "local mínima (Whisper tiny + Qwen 0.5B GGUF / modo degradado)."
        ),
        snapshot=snap,
    )
