# Rastro Cognitivo — Repositório da Extensão VS Code + Motor Local (`extensao/`)

Esta pasta é **100% autocontida** e pronta para ser copiada diretamente para o repositório dedicado da extensão (sem nenhum arquivo do site web/Railway).

## Conteúdo

- `vscode-extension/` — Extensão VS Code (`v2.0.0`, publisher `ufrpe-taia`, `.vscodeignore`, `PRIVACY.md`, `engineManager.js` com download automático + SHA-256).
- `src/` — Motor Edge AI local (Hardware Profiler, AST Diff multi-linguagem, Microfone RAM-only, `faster-whisper`, `llama.cpp` GGUF, Context Gate T4, API local com `X-Local-Token`).
- `scripts/` — Build standalone (`build_engine.py`), empacotamento `.vsix` (`build_vsix.py`), smoke test (`smoke_test_binary.py`) e atualizador de manifesto (`update_engine_manifest.py`).
- `.github/workflows/release-rastro.yml` — Pipeline CI/CD multi-SO (Windows x64, Linux x64, macOS arm64/x64) + publicação na GitHub Release e VS Code Marketplace.
- `tests/` — Suíte completa de testes unitários e de integração.

## Como rodar testes localmente

```powershell
# Testes Python do motor e VSIX
python -m unittest discover -s tests -v

# Testes Node.js da extensão VS Code
node --test vscode-extension\tests\extension.test.js
```

## Publicação no novo repositório

Antes do primeiro `git tag v2.0.0` no seu novo repositório, atualize o nome do repo em apenas 2 arquivos:
1. `vscode-extension/package.json` (`repository.url` e `bugs.url`)
2. `vscode-extension/src/engineManifest.json` (`releaseBaseUrl`)

Depois siga [MARKETPLACE_DEPLOY.md](./MARKETPLACE_DEPLOY.md).
