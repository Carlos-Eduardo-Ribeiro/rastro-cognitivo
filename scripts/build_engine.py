"""Empacotador multiplataforma do executável standalone `rastro-engine` (PyInstaller).

Gera bundle `--onedir` (startup ~1s sem extrair _MEI a cada execução), coleta todas
as bibliotecas nativas (`av`, `ctranslate2`, `faster_whisper`, `sounddevice`,
`tokenizers`, `huggingface_hub` e `llama_cpp` quando instalado), compacta em
`.zip` (Windows) ou `.tar.gz` (Linux/macOS) e gera `SHA256SUMS.txt`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src import __version__

DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = PROJECT_ROOT / "build" / "pyinstaller"
ENTRY_SCRIPT = PROJECT_ROOT / "scripts" / "rastro_engine_entry.py"


def detect_target_triple() -> str:
    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    plat = "win32" if sys_name == "windows" else "darwin" if sys_name == "darwin" else "linux"
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    return f"{plat}-{arch}"


def build_pyinstaller_command(onefile: bool = False) -> list[str]:
    mode_flag = "--onefile" if onefile else "--onedir"
    sep = ";" if platform.system() == "Windows" else ":"
    tcle_file = PROJECT_ROOT / "TCLE.md"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        mode_flag,
        "--name",
        "rastro-engine",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(PROJECT_ROOT),
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--collect-all",
        "faster_whisper",
        "--collect-all",
        "ctranslate2",
        "--collect-binaries",
        "av",
        "--collect-all",
        "tokenizers",
        "--collect-all",
        "huggingface_hub",
    ]
    if importlib.util.find_spec("sounddevice") is not None:
        cmd.extend(["--collect-all", "sounddevice"])
    if importlib.util.find_spec("llama_cpp") is not None:
        cmd.extend(["--collect-all", "llama_cpp"])
    if tcle_file.exists():
        cmd.extend(["--add-data", f"{tcle_file}{sep}."])
    cmd.append(str(ENTRY_SCRIPT))
    return cmd


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def archive_engine_bundle(target_triple: str, version: str = __version__) -> tuple[Path, str]:
    bundle_dir = DIST_DIR / "rastro-engine"
    if not bundle_dir.is_dir():
        raise FileNotFoundError(f"Diretório compilado não encontrado: {bundle_dir}")

    base_name = f"rastro-engine-{version}-{target_triple}"
    if target_triple.startswith("win32-"):
        archive_path = DIST_DIR / f"{base_name}.zip"
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(bundle_dir.rglob("*")):
                if item.is_file():
                    zf.write(item, arcname=f"rastro-engine/{item.relative_to(bundle_dir).as_posix()}")
    else:
        archive_path = DIST_DIR / f"{base_name}.tar.gz"
        with tarfile.open(archive_path, "w:gz") as tf:
            tf.add(bundle_dir, arcname="rastro-engine")

    sha = compute_sha256(archive_path)
    checksums_file = DIST_DIR / f"SHA256SUMS-{target_triple}.txt"
    checksums_file.write_text(f"{sha}  {archive_path.name}\n", encoding="utf-8")
    return archive_path, sha


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Empacota o motor local rastro-engine standalone")
    parser.add_argument("--dry-run", action="store_true", help="Apenas exibe o comando PyInstaller sem executar")
    parser.add_argument("--onefile", action="store_true", help="Gera executável único em vez de --onedir")
    parser.add_argument("--target", default=detect_target_triple(), help="Triple alvo (ex.: win32-x64, linux-x64)")
    parser.add_argument("--version", default=__version__, help="Versão da release para nome do arquivo")
    args = parser.parse_args(argv)

    cmd = build_pyinstaller_command(onefile=args.onefile)
    if args.dry_run:
        print("DRY-RUN PYINSTALLER COMMAND:")
        print(" ".join(cmd))
        print(f"TARGET: {args.target} | VERSION: {args.version}")
        return 0

    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, check=False)
    if proc.returncode != 0:
        return int(proc.returncode)

    if not args.onefile:
        archive_path, sha = archive_engine_bundle(args.target, args.version)
        print(f"ARCHIVE_READY: {archive_path.name} SHA256={sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
