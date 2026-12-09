"""Testes de validação de higiene de Marketplace, pacote .vsix v2.0.0 e CI/CD."""

from __future__ import annotations

import json
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from scripts.build_engine import build_pyinstaller_command
from scripts.build_vsix import EXT_DIR, PROJECT_ROOT, build_vsix


class TestVSIXPackage(unittest.TestCase):
    def test_build_vsix_produces_valid_marketplace_ready_package(self) -> None:
        vsix_path = build_vsix()
        self.assertTrue(vsix_path.is_file())
        self.assertGreater(vsix_path.stat().st_size, 1024)
        # Sem logo.jpg duplicado, o VSIX deve ficar leve (< 120 KB)
        self.assertLess(vsix_path.stat().st_size, 120_000)

        with zipfile.ZipFile(vsix_path, "r") as zf:
            self.assertIsNone(zf.testzip())
            names = set(zf.namelist())

            for required in (
                "[Content_Types].xml",
                "extension.vsixmanifest",
                "extension/package.json",
                "extension/README.md",
                "extension/PRIVACY.md",
                "extension/CHANGELOG.md",
                "extension/LICENSE",
                "extension/extension.js",
                "extension/src/backendClient.js",
                "extension/src/cloudClient.js",
                "extension/src/engineManager.js",
                "extension/src/engineManifest.json",
                "extension/src/webviewHtml.js",
                "extension/media/activity-icon.svg",
                "extension/media/rastro_cognitivo_logo.png",
            ):
                self.assertIn(required, names, f"Arquivo obrigatório ausente no VSIX: {required}")

            # Não deve empacotar arquivos de teste nem logo.jpg duplicado
            self.assertFalse(any("tests/" in n for n in names))
            self.assertNotIn("extension/media/rastro_cognitivo_logo.jpg", names)

            # README do Marketplace não pode expor caminhos da máquina local
            readme_text = zf.read("extension/README.md").decode("utf-8")
            self.assertNotIn("C:\\codigos", readme_text)

            # XMLs bem-formados e todos Assets resolvendo
            ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
            self.assertTrue(ct_root.tag.endswith("Types"))

            manifest_root = ET.fromstring(zf.read("extension.vsixmanifest"))
            self.assertEqual(manifest_root.attrib.get("Version"), "2.0.0")
            ns = {"vsx": "http://schemas.microsoft.com/developer/vsx-schema/2011"}
            for asset in manifest_root.findall(".//vsx:Asset", ns):
                self.assertIn(asset.attrib["Path"], names)

            pkg = json.loads(zf.read("extension/package.json").decode("utf-8"))
            self.assertEqual(pkg["name"], "rastro-cognitivo")
            self.assertEqual(pkg["publisher"], "ufrpe-taia")
            self.assertEqual(pkg["version"], "2.1.0")
            # Limite oficial do VS Code Marketplace: máximo 5 keywords
            self.assertLessEqual(len(pkg.get("keywords", [])), 5)

        # .vscodeignore e workflow na raiz da pasta extensao/ devem existir
        self.assertTrue((EXT_DIR / ".vscodeignore").is_file())
        self.assertTrue((PROJECT_ROOT / ".github" / "workflows" / "release-rastro.yml").is_file())

    def test_standalone_engine_builder_command_collects_native_libs(self) -> None:
        cmd = build_pyinstaller_command(onefile=False)
        self.assertIn("--onedir", cmd)
        self.assertIn("PyInstaller", cmd)
        self.assertIn("faster_whisper", cmd)
        self.assertIn("ctranslate2", cmd)
        self.assertIn("av", cmd)
        self.assertTrue(any(part.endswith("rastro_engine_entry.py") for part in cmd))


if __name__ == "__main__":
    unittest.main()
