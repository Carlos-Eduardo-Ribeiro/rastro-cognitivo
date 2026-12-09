"""Atualiza `vscode-extension/src/engineManifest.json` com versão, URL e SHA-256 reais da Release."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = PROJECT_ROOT / "vscode-extension" / "src" / "engineManifest.json"


def update_manifest(version: str, release_base_url: str, checksums_files: list[Path]) -> dict:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    clean_version = version.lstrip("v")
    manifest["engineVersion"] = clean_version
    manifest["releaseBaseUrl"] = release_base_url.rstrip("/")

    hash_by_filename: dict[str, str] = {}
    for cf in checksums_files:
        for line in cf.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                hash_by_filename[parts[1]] = parts[0]

    for triple, asset in manifest.get("assets", {}).items():
        ext = ".zip" if triple.startswith("win32-") else ".tar.gz"
        expected_name = f"rastro-engine-{clean_version}-{triple}{ext}"
        asset["filename"] = expected_name
        if expected_name in hash_by_filename:
            asset["sha256"] = hash_by_filename[expected_name]

    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Injeta hashes SHA-256 no engineManifest.json")
    parser.add_argument("--version", required=True)
    parser.add_argument("--release-base-url", required=True)
    parser.add_argument("--checksums", nargs="+", type=Path, required=True)
    args = parser.parse_args()
    updated = update_manifest(args.version, args.release_base_url, args.checksums)
    print(json.dumps(updated, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
