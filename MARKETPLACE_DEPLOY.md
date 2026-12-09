# Guia de Publicação no VS Code Marketplace e Distribuição Multi-SO (Fase 4)

Este guia explica como disponibilizar o **Rastro Cognitivo** na loja oficial do VS Code para que qualquer aluno instale em 1 clique e use sem abrir terminal.

---

## 1. Publicar a Extensão no VS Code Marketplace (Gratuito)

1. Crie uma conta (ou use sua conta Microsoft) em [dev.azure.com](https://dev.azure.com).
2. No canto superior direito do Azure DevOps, vá em **User Settings → Personal Access Tokens → + New Token**:
   - **Organization:** `All accessible organizations`
   - **Scopes:** clique em **Show all scopes** → marque **Marketplace → Manage**.
   - Copie o token gerado (PAT).
3. Acesse [marketplace.visualstudio.com/manage](https://marketplace.visualstudio.com/manage) e crie o seu **Publisher** (ex.: `ufrpe-taia`, que é o valor configurado em `vscode-extension/package.json`).
4. No PowerShell, dentro de `projeto rastro cognitivo/vscode-extension`:
   ```powershell
   npx -y @vscode/vsce login ufrpe-taia
   npx -y @vscode/vsce publish
   ```
   Em ~2 minutos a extensão já aparece na busca do VS Code (**Ctrl+Shift+X → "Rastro Cognitivo"**)!

---

## 2. Gerar o Executável Standalone (`rastro-engine.exe`) sem exigir Python

Para distribuir um executável único no Windows (ou macOS/Linux) que a extensão inicia automaticamente sem o aluno precisar instalar Python:

```powershell
cd "C:\codigos\projeto_taia\projeto rastro cognitivo"
..\.venv\Scripts\python.exe -m pip install pyinstaller
..\.venv\Scripts\python.exe scripts\build_engine.py
```

O executável será gerado em `dist/rastro-engine.exe`. Basta apontar `rastroCognitivo.engineBinaryPath` ou colocar o binário em `bin/` dentro da pasta de instalação da extensão.

---

## 3. Releases Automáticos (Windows + macOS + Linux) via GitHub Actions

O arquivo `release/release-rastro.yml` já está pronto. Para ativar o build automático nos 3 sistemas operacionais:
1. Copie `projeto rastro cognitivo/release/release-rastro.yml` para `.github/workflows/release-rastro.yml` na raiz do repositório.
2. (Opcional) Em **GitHub → Settings → Secrets and variables → Actions**, adicione o secret `VSCE_PAT` com o token do Passo 1.
3. Crie e envie uma tag de versão:
   ```powershell
   git tag v1.2.0
   git push origin v1.2.0
   ```
O GitHub Actions compila automaticamente `rastro-engine` para Windows, macOS e Linux, empacota o `.vsix`, publica a página de **Releases** e atualiza a loja do VS Code!
