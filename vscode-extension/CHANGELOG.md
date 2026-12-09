# Changelog — Rastro Cognitivo (VS Code Extension)

## [2.1.0] - 2026-12-09
- **Multi-Salas Conectadas (Troca em 1 Clique):**
  - O estudante agora pode permanecer conectado a várias turmas simultaneamente e alternar entre elas no painel lateral ou via Command Palette (`Rastro Cognitivo: Trocar Sala Ativa`) sem precisar digitar o código da turma novamente.
  - Tokens (`context.secrets`) e fila offline ficam isolados por turma, garantindo que cada evento seja enviado para a sala correta.
  - Opção para adicionar novas salas mantendo as existentes e desconectar salas individualmente.
- **Histórico da Sala (Somente Leitura):**
  - Novo painel de histórico exibindo justificativas aprovadas, barradas e evasões anteriores da sala ativa, com filtros rápidos (`Todos`, `Passar`, `Barrar`, `Evasão`).
  - Garantia pedagógica estrita: o histórico é **somente leitura** e apenas o **alerta atual pendente** pode ser justificado.

## [2.0.0] - 2026-12-09
- **Release Candidate para VS Code Marketplace (`ufrpe-taia`):**
  - Download automático do motor standalone `rastro-engine` (GitHub Releases) com validação obrigatória de integridade **SHA-256**, barra de progresso e `chmod 0755` em Linux/macOS — zero Python ou terminal para o aluno.
  - Suporte ao runtime embarcado **`llama.cpp` (Qwen2.5-Coder GGUF)** com download automático adaptado ao hardware e funcionamento offline após o 1º preparo.
  - **Segurança local reforçada:** porta TCP dinâmica (`--port 0`), `--data-dir` persistente fora do diretório temporário do PyInstaller, token efêmero de sessão (`X-Local-Token`) e remoção de CORS aberto (`*`).
  - Higiene de Marketplace: `.vscodeignore`, `PRIVACY.md`, `README.md` voltado ao usuário final, remoção de imagem JPG duplicada e limite oficial de 5 `keywords`.
  - Workflow GitHub Actions em `.github/workflows/release-rastro.yml` com smoke test real do binário compilado em Windows x64, Linux x64 (`ubuntu-22.04`) e macOS (`arm64`/`x64`).

## [1.2.0] - 2026-12-09
- Auto-start do motor local (`EngineManager`), captura de microfone multiplataforma e base do pipeline standalone.

## [1.1.2] - 2026-12-09
- Extração rica de AST para scripts top-level (Pandas/DataFrame), cross-check anti-falso-negativo e correção de `(0/100)` no Webview.

## [1.1.1] - 2026-12-09
- Pré-aquecimento do Whisper, `beam_size=1`, polling com estágios até 120s e nota estrita `0/100` para recusas/frases irrelevantes.

## [1.1.0] - 2026-12-09
- Onboarding estilo Google Classroom, `context.secrets`, fila offline com retry idempotente e integração com Railway.
