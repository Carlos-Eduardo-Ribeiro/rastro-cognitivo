# Rastro Cognitivo (Edge AI Edition)

Extensão oficial do Visual Studio Code para **auditoria não-intrusiva de autoria cognitiva** voltada a estudantes e professores de computação, unindo **Edge AI 100% local** (AST + Whisper + Qwen2.5-Coder GGUF via `llama.cpp`) a um **Portal Web de Turmas** estilo Google Classroom.

---

## Como funciona (Setup em 1 minuto — sem precisar instalar Python)

1. **Instale a extensão** pelo VS Code Marketplace (`ufrpe-taia.rastro-cognitivo`).
2. **Preparo automático do motor local:** na primeira abertura, a extensão baixa automaticamente o motor standalone `rastro-engine` (verificado por SHA-256) e prepara os modelos locais de voz (`faster-whisper`) e avaliação (`Qwen2.5-Coder GGUF` via `llama.cpp` adaptado ao seu hardware). Após esse primeiro preparo, toda a análise roda **offline** no seu computador.
3. **Conecte-se a uma ou mais turmas:** clique no ícone do **Rastro Cognitivo** na barra lateral esquerda, preencha **Nome**, **E-mail**, o **Código da Turma** (ex.: `RC-7K9M-42`) e aceite o **TCLE**. Você pode conectar **várias salas simultaneamente** (`+ Nova Sala`) e alternar entre elas em 1 clique (ou via Command Palette: `Rastro Cognitivo: Trocar Sala Ativa`) sem precisar redigitar códigos.
4. **Programe normalmente:** ao salvar (`Ctrl+S`) ou colar blocos estruturais relevantes, a extensão emite um alerta **não-intrusivo** (sem travar a IDE). Você pode explicar a decisão técnica por voz em 10–30 segundos (processado em segundo plano) ou ignorar o alerta (registrado como evasão para acompanhamento pedagógico).
5. **Acompanhe seu histórico na própria IDE:** consulte todas as justificativas aprovadas, barradas e evasões da sala ativa diretamente na barra lateral (com filtros por status). Por integridade pedagógica, o histórico é **somente leitura** — apenas o **alerta atual pendente** pode ser justificado.

---

## Portal Web (Professor & Aluno)

Acesse **[rastro-cognitivo-web-production.up.railway.app](https://rastro-cognitivo-web-production.up.railway.app)**:
- **Professores:** criam e arquivam turmas (soft delete conceitual preservando o histórico no banco), geram códigos de convite, exploram o **Grafo Interativo de Conhecimento** (*Alunos ↔ Categorias AST ↔ Lacunas*), Radar 4D da rubrica, evolução temporal, filtros de risco, detalhamento por aluno e exportação CSV.
- **Alunos:** visualizam sua evolução individual nas 4 dimensões da rubrica, grafo pessoal de lacunas, tendência diária, histórico completo e alternância de tema Claro/Escuro.

---

## Compatibilidade de Sistemas Operacionais

- **Suporte oficial:** **Windows x64** (captura de microfone nativa `winmm.dll`) e **Linux x64** (`ubuntu-22.04`+ / PortAudio / ALSA).
- **macOS (Apple Silicon `arm64` e Intel `x64`):** binários disponibilizados nas Releases oficiais; como ainda não possuem notarização Apple Developer ID, o macOS pode exibir aviso do Gatekeeper na primeira execução (autorize em *Ajustes do Sistema → Privacidade e Segurança* e garanta permissão de microfone ao VS Code).

---

## Privacidade e LGPD by Design

Leia a política completa em [PRIVACY.md](./PRIVACY.md). Em resumo:
- **Áudio da voz:** capturado exclusivamente em memória RAM e zerado imediatamente após a transcrição local.
- **Código-fonte e transcrição bruta:** jamais deixam o computador do aluno (bloqueados tanto no cliente quanto na borda da API Cloud).
- **Nuvem:** recebe apenas métricas estruturadas de desempenho, lacunas conceituais e eventos de evasão vinculados à turma autorizada pelo aluno.
- **Segurança local:** o motor `127.0.0.1` usa porta isolada e token efêmero de sessão (`X-Local-Token`), inacessível a sites externos no navegador.
