"""Empacotador reproduzível de extensão VS Code (.vsix — Open Packaging Conventions).

Gera um arquivo `.vsix` compatível com `code --install-extension <arquivo>.vsix` e
com o menu "Install from VSIX..." do Visual Studio Code, sem depender de npm externo.
"""

from __future__ import annotations

import json
import xml.sax.saxutils as saxutils
import zipfile
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXT_DIR = PROJECT_ROOT / "vscode-extension"
DIST_DIR = PROJECT_ROOT / "dist"

CONTENT_TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".vsixmanifest" ContentType="text/xml"/>
  <Default Extension=".json" ContentType="application/json"/>
  <Default Extension=".js" ContentType="application/javascript"/>
  <Default Extension=".md" ContentType="text/markdown"/>
  <Default Extension=".png" ContentType="image/png"/>
  <Default Extension=".jpg" ContentType="image/jpeg"/>
  <Default Extension=".svg" ContentType="image/svg+xml"/>
  <Default Extension=".txt" ContentType="text/plain"/>
</Types>
"""


def _ensure_png_icon() -> Path:
    png_path = EXT_DIR / "media" / "rastro_cognitivo_logo.png"
    if png_path.exists():
        return png_path
    fallback_jpg = PROJECT_ROOT / "assets" / "rastro_cognitivo_logo.jpg"
    if fallback_jpg.exists():
        with Image.open(fallback_jpg) as img:
            img = img.convert("RGBA")
            img.thumbnail((256, 256))
            img.save(png_path, format="PNG")
    return png_path


def _build_vsix_manifest(pkg: dict) -> str:
    publisher = saxutils.escape(str(pkg["publisher"]))
    name = saxutils.escape(str(pkg["name"]))
    version = saxutils.escape(str(pkg["version"]))
    display_name = saxutils.escape(str(pkg.get("displayName", name)))
    description = saxutils.escape(str(pkg.get("description", "")))
    categories = saxutils.escape(",".join(pkg.get("categories", ["Other"])))
    vscode_engine = saxutils.escape(str(pkg.get("engines", {}).get("vscode", "^1.85.0")))
    icon_rel = pkg.get("icon", "media/rastro_cognitivo_logo.png")

    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Categories>{categories}</Categories>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{vscode_engine}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="ui,workspace"/>
    </Properties>
    <Icon>extension/{saxutils.escape(icon_rel)}</Icon>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/{saxutils.escape(icon_rel)}" Addressable="true"/>
  </Assets>
</PackageManifest>
"""


def build_vsix() -> Path:
    _ensure_png_icon()
    pkg_path = EXT_DIR / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DIST_DIR / f"{pkg['name']}-{pkg['version']}.vsix"

    include_files = [
        "package.json",
        "extension.js",
        "README.md",
        "PRIVACY.md",
        "CHANGELOG.md",
        "LICENSE",
        "src/backendClient.js",
        "src/cloudClient.js",
        "src/engineManager.js",
        "src/engineManifest.json",
        "src/webviewHtml.js",
        "media/activity-icon.svg",
        "media/rastro_cognitivo_logo.png",
    ]

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML.encode("utf-8"))
        zf.writestr("extension.vsixmanifest", _build_vsix_manifest(pkg).encode("utf-8"))
        for rel in include_files:
            src_file = EXT_DIR / rel
            if not src_file.is_file():
                raise FileNotFoundError(f"Arquivo obrigatório ausente para o VSIX: {src_file}")
            zf.write(src_file, arcname=f"extension/{rel}")

    return out_path


if __name__ == "__main__":
    vsix_file = build_vsix()
    print(f"VSIX gerado com sucesso: {vsix_file} ({vsix_file.stat().st_size} bytes)")
