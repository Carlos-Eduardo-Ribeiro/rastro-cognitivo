"""Ponto de entrada standalone do motor local Rastro Cognitivo (PyInstaller).

Suporta:
- `--data-dir <pasta>`: diretório gravável persistente fora de `_MEIPASS` (SQLite + cache Whisper/GGUF).
- `--port 0`: escolhe automaticamente uma porta TCP livre em 127.0.0.1 e imprime
  `RASTRO_READY {"host": "127.0.0.1", "port": <N>, "pid": <PID>}` no stdout.
- `RASTRO_LOCAL_TOKEN`: token efêmero de sessão exigido no header `X-Local-Token`.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn

from src.config import AppConfig, resolve_data_dir
from src.server.api import create_app


def _bind_socket(host: str, port: int) -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(128)
    actual_port = int(sock.getsockname()[1])
    return sock, actual_port


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rastro-engine",
        description="Motor local Edge AI standalone do Rastro Cognitivo (AST + Microfone + Whisper + llama.cpp GGUF).",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765, help="Porta TCP (use 0 para porta dinâmica livre)")
    parser.add_argument("--data-dir", default=None, help="Diretório gravável persistente para DB e modelos")
    parser.add_argument("--no-warmup", action="store_true", help="Não pré-aquece modelos no startup")
    parser.add_argument("--auto-download-gguf", action="store_true", help="Baixa Qwen GGUF automaticamente no warmup")
    args = parser.parse_args(argv)

    data_dir = resolve_data_dir(args.data_dir)
    cfg = AppConfig(
        api_host=args.host,
        api_port=args.port,
        data_dir=data_dir,
        db_path=data_dir / "rastro_cognitivo.db",
        models_dir=data_dir / "models",
        local_api_token=os.getenv("RASTRO_LOCAL_TOKEN", "").strip(),
        auto_download_gguf=args.auto_download_gguf
        or os.getenv("RASTRO_AUTO_DOWNLOAD_GGUF", "0").strip().lower() in {"1", "true", "yes"},
    )

    app = create_app(config=cfg)
    if not args.no_warmup:
        app.state.orchestrator.warmup_async(download_gguf=cfg.auto_download_gguf)

    sock, actual_port = _bind_socket(args.host, args.port)
    ready_payload = json.dumps({"host": args.host, "port": actual_port, "pid": os.getpid()})
    print(f"RASTRO_READY {ready_payload}", flush=True)

    uv_config = uvicorn.Config(app, host=args.host, port=actual_port, log_level="warning")
    server = uvicorn.Server(uv_config)
    try:
        server.run(sockets=[sock])
    finally:
        sock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
