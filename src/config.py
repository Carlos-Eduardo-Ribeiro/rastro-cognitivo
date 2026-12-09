"""Configurações globais do Rastro Cognitivo compatíveis com dev e PyInstaller."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


def is_frozen_bundle() -> bool:
    """Retorna True quando rodando dentro de um executável empacotado (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def resolve_bundle_root() -> Path:
    """Diretório somente-leitura de assets empacotados (suporta sys._MEIPASS)."""
    if is_frozen_bundle() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def resolve_data_dir(explicit_dir: str | Path | None = None) -> Path:
    """Diretório gravável persistente (nunca dentro de Temp/_MEI no PyInstaller)."""
    if explicit_dir:
        base = Path(explicit_dir).expanduser().resolve()
    elif os.getenv("RASTRO_DATA_DIR"):
        base = Path(os.environ["RASTRO_DATA_DIR"]).expanduser().resolve()
    elif is_frozen_bundle():
        try:
            from platformdirs import user_data_dir  # type: ignore

            base = Path(user_data_dir("RastroCognitivo", "ufrpe-taia"))
        except Exception:
            base = Path.home() / ".rastro_cognitivo"
    else:
        base = Path(__file__).resolve().parent.parent / "results"
    base.mkdir(parents=True, exist_ok=True)
    return base


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUNDLE_ROOT = resolve_bundle_root()
WORKSPACE_ROOT = PROJECT_ROOT.parent
RESULTS_DIR = PROJECT_ROOT / "results"
FIGS_DIR = RESULTS_DIR / "figs"
ASSETS_DIR = BUNDLE_ROOT / "assets"
REPORT_DIR = PROJECT_ROOT / "report"
TCLE_PATH = BUNDLE_ROOT / "TCLE.md" if (BUNDLE_ROOT / "TCLE.md").exists() else PROJECT_ROOT / "TCLE.md"
DEFAULT_DB_PATH = resolve_data_dir() / "rastro_cognitivo.db"
DEFAULT_MODELS_DIR = resolve_data_dir() / "models"
DEFAULT_LOGO_PATH = ASSETS_DIR / "rastro_cognitivo_logo.jpg"

# Arquivos de configuração/documentação ignorados pelo filtro determinístico (Passo 3)
IGNORED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".env",
        ".md",
        ".txt",
        ".lock",
        ".csv",
        ".xml",
        ".svg",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".pdf",
    }
)

SUPPORTED_CODE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".java",
        ".cs",
        ".cpp",
        ".cc",
        ".c",
        ".go",
        ".rs",
    }
)


@dataclass(frozen=True)
class AppConfig:
    """Parâmetros operacionais do motor Edge AI."""

    ollama_url: str = field(
        default_factory=lambda: os.getenv("RASTRO_OLLAMA_URL", "http://localhost:11434/api/generate")
    )
    ollama_timeout_s: float = 25.0
    api_host: str = "127.0.0.1"
    api_port: int = 8765
    data_dir: Path = field(default_factory=resolve_data_dir)
    db_path: Path = field(default_factory=lambda: resolve_data_dir() / "rastro_cognitivo.db")
    models_dir: Path = field(default_factory=lambda: resolve_data_dir() / "models")
    local_api_token: str = field(default_factory=lambda: os.getenv("RASTRO_LOCAL_TOKEN", "").strip())
    auto_download_gguf: bool = field(
        default_factory=lambda: os.getenv("RASTRO_AUTO_DOWNLOAD_GGUF", "0").strip().lower() in {"1", "true", "yes"}
    )
    min_paste_lines: int = 10
    min_complexity_delta: int = 2
    max_latency_sla_s: float = 30.0
    max_false_negative_rate: float = 0.10
    allow_cloud_fallback: bool = False
    privacy_salt: str = field(
        default_factory=lambda: os.getenv("RASTRO_PRIVACY_SALT", "rastro-cognitivo-ufrpe-edge-v1")
    )
    max_background_workers: int = 2
    job_transcription_ttl_s: float = 60.0


DEFAULT_CONFIG = AppConfig()
