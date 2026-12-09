# Rastro Cognitivo — Extensão VS Code + Motor Edge AI (`v2.1.0`)

Repositório oficial da extensão **Rastro Cognitivo (Edge AI Edition)** (`ufrpe-taia.rastro-cognitivo`) e do motor standalone `rastro-engine`.

- **Portal Web (Professor & Aluno):** [https://rastro-cognitivo-web-production.up.railway.app](https://rastro-cognitivo-web-production.up.railway.app)
- **VS Code Marketplace:** `ufrpe-taia.rastro-cognitivo`
- **GitHub Releases (`.vsix` e binários):** [Releases](https://github.com/Carlos-Eduardo-Ribeiro/rastro-cognitivo/releases)

---

## Como baixar e instalar (Aluno)

Não é necessário instalar Python, Node.js, Git ou Ollama.

1. **Pelo VS Code Marketplace (recomendado):**
   - No VS Code, abra **Extensões** (`Ctrl+Shift+X`), busque por **`Rastro Cognitivo`** (`ufrpe-taia.rastro-cognitivo`) e clique em **Install**.
   - Ou via terminal: `code --install-extension ufrpe-taia.rastro-cognitivo`
2. **Via arquivo `.vsix` (opcional):**
   - Baixe `rastro-cognitivo-<versão>.vsix` em [Releases](https://github.com/Carlos-Eduardo-Ribeiro/rastro-cognitivo/releases) e instale em *Extensões → `...` → Install from VSIX...*.
3. **Preparo automático:** ao abrir o VS Code, a extensão baixa e valida (SHA-256) o `rastro-engine` e prepara os modelos locais (`faster-whisper` + `Qwen2.5-Coder GGUF`).

---

## Como acessar o site e criar sua conta

Acesse **[https://rastro-cognitivo-web-production.up.railway.app](https://rastro-cognitivo-web-production.up.railway.app)**:

- **Professor:** clique em **Criar Conta** → perfil **Professor** → crie uma turma → copie o **Código da Turma** (ex.: `RC-7K9M-42`) e envie aos alunos. No dashboard você visualiza o **Grafo Interativo de Conhecimento**, **Radar 4D**, **Evolução Temporal**, busca/filtros de risco, exportação CSV e arquivamento conceitual de turmas.
- **Aluno:** clique em **Criar Conta** → perfil **Aluno** (ou conecte-se direto pela barra lateral da extensão no VS Code informando Nome, E-mail, Código da Turma, senha opcional para o site e aceite do TCLE).

---

## Principais Recursos (`v2.1.0`)

- **Multi-Salas Conectadas (Troca em 1 Clique):** o estudante pode permanecer conectado a várias turmas simultaneamente e alternar entre elas pelo painel lateral ou via Command Palette (`Rastro Cognitivo: Trocar Sala Ativa`) sem precisar redigitar códigos de convite. Tokens (`vscode.SecretStorage`) e fila offline são isolados por sala.
- **Histórico da Sala (Somente Leitura):** visualização direta na barra lateral de todas as justificativas aprovadas, barradas e evasões anteriores da sala ativa, com filtros rápidos (`Todos`, `Passar`, `Barrar`, `Evasão`). Apenas o **alerta atual pendente** pode ser justificado.
- **Edge AI 100% Local & Zero Setup:** download automático do binário `rastro-engine` (validado via SHA-256), captura de áudio em RAM (`faster-whisper`) e avaliação estrutural AST + `Qwen2.5-Coder GGUF` (`llama.cpp`).
- **Segurança & LGPD by Design:** porta TCP dinâmica (`--port 0`), autenticação local efêmera (`X-Local-Token`), zero envio de código-fonte/áudio/transcrição para a nuvem.

---

## Estrutura do Repositório

- `vscode-extension/` — Extensão VS Code (`v2.1.0`, publisher `ufrpe-taia`, `.vscodeignore`, `PRIVACY.md`, `CHANGELOG.md`, `engineManager.js`, `cloudClient.js`, `webviewHtml.js`).
- `src/` — Motor Edge AI local (Hardware Profiler, AST Diff multi-linguagem, Microfone RAM-only, `faster-whisper`, `llama.cpp` GGUF, Context Gate T4, API local com `X-Local-Token`).
- `scripts/` — Build standalone (`build_engine.py`), empacotamento `.vsix` (`build_vsix.py`), smoke test (`smoke_test_binary.py`) e atualizador de manifesto (`update_engine_manifest.py`).
- `.github/workflows/release-rastro.yml` — Pipeline CI/CD multi-SO (`windows-latest`, `ubuntu-22.04`, `macos-14`, `macos-15-intel`), GitHub Releases com SHA-256 e publicação automática no VS Code Marketplace via **OIDC Trusted Publishing**.
- `tests/` — Suíte completa de testes unitários e de integração.

## Como rodar testes localmente

```powershell
# Testes Python do motor e validação do VSIX
python -m unittest discover -s tests -v

# Testes Node.js da extensão VS Code
node --test vscode-extension\tests\extension.test.js
```

## Publicação de nova release

```powershell
git add README.md vscode-extension src/__init__.py tests/test_vsix_package.py
git commit -m "feat: release v2.1.0"
git tag v2.1.0
git push origin main --tags
```

Consulte também [MARKETPLACE_DEPLOY.md](./MARKETPLACE_DEPLOY.md) e [vscode-extension/CHANGELOG.md](./vscode-extension/CHANGELOG.md).
