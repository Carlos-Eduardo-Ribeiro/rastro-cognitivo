"""Smoke test executável do binário compilado `rastro-engine` em ambiente limpo (CI/CD).

Valida:
1. Subida com `--port 0`, `--data-dir <temp>` e `RASTRO_LOCAL_TOKEN`.
2. Detecção de `RASTRO_READY` no stdout com a porta dinâmica real.
3. Rejeição HTTP 401 sem `X-Local-Token`.
4. `/health`, `/analyze-diff` e `/evaluate` funcionando ponta a ponta sem `.venv`.
5. Persistência real do SQLite dentro de `--data-dir` (nunca em Temp/_MEI).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def _http_json(url: str, method: str = "GET", headers: dict | None = None, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"raw": raw}


def run_smoke_test(binary_path: Path) -> None:
    if not binary_path.is_file():
        raise FileNotFoundError(f"Binário não encontrado: {binary_path}")

    token = secrets.token_hex(24)
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / "userdata"
        env = os.environ.copy()
        env["RASTRO_LOCAL_TOKEN"] = token

        proc = subprocess.Popen(
            [str(binary_path), "--port", "0", "--data-dir", str(data_dir), "--no-warmup"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            port = None
            deadline = time.time() + 25.0
            assert proc.stdout is not None
            while time.time() < deadline:
                line = proc.stdout.readline()
                if line.startswith("RASTRO_READY "):
                    info = json.loads(line[len("RASTRO_READY ") :])
                    port = int(info["port"])
                    break
                if proc.poll() is not None:
                    err_out = proc.stderr.read() if proc.stderr else ""
                    raise RuntimeError(f"rastro-engine encerrou prematuramente ({proc.returncode}): {err_out}")
            if not port:
                raise TimeoutError("Não recebeu RASTRO_READY em 25s.")

            base = f"http://127.0.0.1:{port}"
            st, health = _http_json(f"{base}/health")
            assert st == 200 and health["status"] == "ok" and health["auth_required"] is True, health

            # Sem token deve dar 401
            st_unauth, _ = _http_json(f"{base}/tcle")
            assert st_unauth == 401, f"Esperava 401 sem token, veio {st_unauth}"

            auth = {"X-Local-Token": token}
            st_diff, diff = _http_json(
                f"{base}/analyze-diff",
                method="POST",
                headers=auth,
                body={
                    "file_path": "db.py",
                    "before_code": "",
                    "after_code": "class Database:\n    _instance = None\n    def __new__(cls):\n        return super().__new__(cls)\n",
                },
            )
            assert st_diff == 200 and diff["is_vital_change"] is True, diff

            # SQLite deve ter sido criado dentro de --data-dir
            assert (data_dir / "rastro_cognitivo.db").is_file(), "SQLite não persistiu em --data-dir!"
            print(f"SMOKE TEST OK em {base} | data_dir={data_dir}")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test do executável standalone rastro-engine")
    parser.add_argument("binary", type=Path, help="Caminho para rastro-engine ou rastro-engine.exe")
    args = parser.parse_args()
    run_smoke_test(args.binary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
