# Rastro Cognitivo (Edge AI Edition)

Extensão oficial do Visual Studio Code para **auditoria não-intrusiva de autoria cognitiva** voltada a estudantes e professores de computação, unindo **Edge AI 100% local** (AST + Whisper + Qwen2.5-Coder GGUF via `llama.cpp`) a um **Portal Web de Turmas** estilo Google Classroom.

---

## 1. Como baixar e instalar a extensão

Não é necessário instalar Python, Git, Node.js ou Ollama manualmente.

- **Pelo VS Code (recomendado):**
  1. Abra o **Visual Studio Code** e clique em **Extensões** (`Ctrl+Shift+X`).
  2. Pesquise por **`Rastro Cognitivo`** ou **`ufrpe-taia.rastro-cognitivo`**.
  3. Clique em **Install (Instalar)**.
- **Pelo terminal (opcional):**
  ```bash
  code --install-extension ufrpe-taia.rastro-cognitivo
  ```
- **Instalação offline via `.vsix` (alternativa):**
  1. Baixe o arquivo `.vsix` na página de [Releases do GitHub](https://github.com/Carlos-Eduardo-Ribeiro/rastro-cognitivo/releases).
  2. No VS Code, abra **Extensões** → menu `...` (canto superior direito) → **Install from VSIX...** e selecione o arquivo baixado.

Na primeira abertura após instalar, a extensão baixa automaticamente o motor standalone `rastro-engine` (verificado por SHA-256) e os modelos locais de voz (`faster-whisper`) e avaliação (`Qwen2.5-Coder GGUF` via `llama.cpp`). Após esse preparo inicial, toda a análise funciona **offline** na sua máquina.

---

## 2. Como acessar o Portal Web e criar sua conta

Acesse o portal pelo navegador em **[https://rastro-cognitivo-web-production.up.railway.app](https://rastro-cognitivo-web-production.up.railway.app)**.

### Para Professores
1. Acesse o portal e clique na aba **Criar Conta**.
2. Selecione o perfil **Professor**, informe **Nome**, **E-mail** e crie uma **Senha**.
3. No painel do professor, clique em **Nova Turma**, defina o nome e a disciplina.
4. Copie o **Código da Turma** gerado automaticamente (ex.: `RC-7K9M-42`) e compartilhe com seus alunos.
5. Acompanhe em tempo real o **Grafo Interativo de Conhecimento** (*Alunos ↔ Categorias AST ↔ Lacunas*), **Radar 4D** da rubrica, **Evolução Temporal**, busca/filtros de risco, detalhamento individual de cada aluno, exportação em **CSV** e arquivamento conceitual de turmas encerradas (mantendo os dados preservados no banco).

### Para Alunos
Você pode criar sua conta **pelo site** ou **diretamente pela extensão**:
- **Pelo Portal Web:**
  1. Acesse **[rastro-cognitivo-web-production.up.railway.app](https://rastro-cognitivo-web-production.up.railway.app)** e clique em **Criar Conta**.
  2. Selecione o perfil **Aluno**, preencha **Nome**, **E-mail** e **Senha**.
  3. No painel do aluno, insira o **Código da Turma** fornecido pelo professor e aceite o **TCLE** para visualizar suas estatísticas, Radar 4D, grafo pessoal de lacunas e histórico.
- **Pela Extensão no VS Code:**
  1. Clique no ícone do **Rastro Cognitivo** na barra lateral esquerda do VS Code.
  2. Preencha **Nome**, **E-mail**, o **Código da Turma** (ex.: `RC-7K9M-42`), uma **Senha** (para também acessar o Portal Web com a mesma conta) e marque o aceite do **TCLE**.
  3. Clique em **Conectar à Turma**.

---

## 3. Como usar no dia a dia (Multi-Salas + Histórico)

1. **Múltiplas salas conectadas sem redigitar código:** clique em **`+ Nova Sala`** para entrar em outras disciplinas mantendo as anteriores salvas. Para alternar entre turmas, use o seletor/botões no painel lateral ou o comando `Rastro Cognitivo: Trocar Sala Ativa (Salas Conectadas)` na Command Palette (`Ctrl+Shift+P`).
2. **Auditoria não-intrusiva ao programar:** ao salvar (`Ctrl+S`) ou colar blocos estruturais relevantes, a extensão emite um alerta sem travar o editor. Você pode:
   - **Gravar Explicação por Voz** (10–30 segundos, processado em segundo plano em RAM);
   - **Enviar Texto** (alternativa caso esteja sem microfone); ou
   - **Ignorar Alerta** (registrado como evasão para acompanhamento pedagógico).
3. **Histórico da Sala (Somente Leitura):** acompanhe todas as justificativas aprovadas, barradas e evasões da sala ativa diretamente na barra lateral, com filtros (`Todos`, `Passar`, `Barrar`, `Evasão`). Por integridade pedagógica, o histórico é **somente leitura** — apenas o **alerta atual pendente** pode ser justificado.

---

## 4. Compatibilidade de Sistemas Operacionais

- **Suporte oficial:** **Windows x64** (captura de microfone nativa `winmm.dll`) e **Linux x64** (`ubuntu-22.04`+ / PortAudio / ALSA).
- **macOS (Apple Silicon `arm64` e Intel `x64`):** binários disponibilizados nas Releases oficiais; como ainda não possuem notarização Apple Developer ID, o macOS pode exibir aviso do Gatekeeper na primeira execução (autorize em *Ajustes do Sistema → Privacidade e Segurança* e garanta permissão de microfone ao VS Code).

---

## 5. Privacidade e LGPD by Design

Leia a política completa em [PRIVACY.md](./PRIVACY.md). Em resumo:
- **Áudio da voz:** capturado exclusivamente em memória RAM e zerado imediatamente após a transcrição local.
- **Código-fonte e transcrição bruta:** jamais deixam o computador do aluno (bloqueados tanto no cliente quanto na borda da API Cloud).
- **Nuvem:** recebe apenas métricas estruturadas de desempenho, lacunas conceituais e eventos de evasão vinculados à turma autorizada pelo aluno.
- **Segurança local:** o motor `127.0.0.1` usa porta isolada e token efêmero de sessão (`X-Local-Token`), inacessível a sites externos no navegador.
