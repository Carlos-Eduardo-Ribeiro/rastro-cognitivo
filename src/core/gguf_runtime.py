"""Runtime embarcado llama.cpp (GGUF) para rodar Qwen2.5-Coder sem precisar de Ollama.

Baixa o modelo GGUF adequado ao hardware do aluno (selecionado por `hardware_profiler.py`)
uma única vez para `models_dir/gguf` via `huggingface_hub` e, a partir daí, executa
100% offline dentro do próprio executável standalone `rastro-engine`.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from src.config import DEFAULT_MODELS_DIR
from src.core.hardware_profiler import EdgeAIProfile, select_edge_profile


class EmbeddedGGUFRuntime:
    """Wrapper seguro para `llama-cpp-python` com download sob demanda e cache local."""

    def __init__(
        self,
        profile: EdgeAIProfile | None = None,
        models_dir: Path | str = DEFAULT_MODELS_DIR,
        auto_download: bool = False,
    ) -> None:
        self.profile = profile or select_edge_profile()
        self.gguf_dir = Path(models_dir) / "gguf"
        self.gguf_dir.mkdir(parents=True, exist_ok=True)
        self.auto_download = auto_download

        self._lock = threading.Lock()
        self._llm: Any = None
        self._state: str = "idle"  # idle | downloading | loading | ready | unavailable
        self._error: str | None = None
        self._model_path: Path | None = None

    @staticmethod
    def is_library_installed() -> bool:
        try:
            import llama_cpp  # type: ignore  # noqa: F401

            return True
        except Exception:
            return False

    def cached_model_path(self) -> Path | None:
        candidate = self.gguf_dir / self.profile.gguf_filename
        return candidate if candidate.is_file() and candidate.stat().st_size > 1024 else None

    def status(self) -> dict[str, Any]:
        cached = self.cached_model_path()
        return {
            "library_installed": self.is_library_installed(),
            "state": self._state,
            "model_filename": self.profile.gguf_filename,
            "model_repo_id": self.profile.gguf_repo_id,
            "approx_mb": self.profile.gguf_approx_mb,
            "cached": cached is not None,
            "loaded": self._llm is not None,
            "error": self._error,
        }

    def ensure_model_downloaded(self) -> Path | None:
        """Garante que o arquivo .gguf exista localmente em `models_dir/gguf`."""
        cached = self.cached_model_path()
        if cached is not None:
            self._model_path = cached
            return cached

        with self._lock:
            cached = self.cached_model_path()
            if cached is not None:
                self._model_path = cached
                return cached
            self._state = "downloading"
            self._error = None
            try:
                from huggingface_hub import hf_hub_download  # type: ignore

                downloaded = hf_hub_download(
                    repo_id=self.profile.gguf_repo_id,
                    filename=self.profile.gguf_filename,
                    local_dir=str(self.gguf_dir),
                )
                self._model_path = Path(downloaded)
                return self._model_path
            except Exception as exc:
                self._state = "unavailable"
                self._error = f"Falha ao baixar modelo GGUF: {exc}"
                return None

    def load(self, allow_download: bool | None = None) -> bool:
        """Carrega o modelo GGUF no llama.cpp em memória."""
        if not self.is_library_installed():
            self._state = "unavailable"
            self._error = "Pacote llama-cpp-python não instalado neste ambiente."
            return False

        if self._llm is not None:
            return True

        should_download = self.auto_download if allow_download is None else allow_download
        model_path = self.cached_model_path()
        if model_path is None:
            if not should_download:
                self._state = "idle"
                return False
            model_path = self.ensure_model_downloaded()
            if model_path is None:
                return False

        with self._lock:
            if self._llm is not None:
                return True
            self._state = "loading"
            self._error = None
            try:
                from llama_cpp import Llama  # type: ignore

                threads = max(1, min(self.profile.snapshot.cpu_physical_cores, os.cpu_count() or 4))
                self._llm = Llama(
                    model_path=str(model_path),
                    n_ctx=2048,
                    n_threads=threads,
                    verbose=False,
                )
                self._state = "ready"
                return True
            except Exception as exc:
                self._state = "unavailable"
                self._error = f"Falha ao inicializar llama.cpp: {exc}"
                return False

    def is_ready(self) -> bool:
        return self._llm is not None

    def generate(self, prompt: str, max_tokens: int = 160, temperature: float = 0.0) -> str:
        """Executa inferência determinística local via llama.cpp."""
        if self._llm is None:
            loaded = self.load(allow_download=self.auto_download)
            if not loaded or self._llm is None:
                raise RuntimeError(self._error or "Runtime llama.cpp não carregado.")

        with self._lock:
            out = self._llm.create_completion(
                prompt=prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                stop=["\n\nAST ALTERADA:", "```"],
            )
            choices = out.get("choices") or []
            if not choices:
                return ""
            return str(choices[0].get("text", "")).strip()
