# Política de Privacidade — Rastro Cognitivo (LGPD by Design)

Última atualização: 2026-12-09 · Projeto UFRPE / IA for Good (`ufrpe-taia`)

## 1. Dados que NUNCA saem do computador do aluno
- **Áudio da justificativa (voz):** capturado diretamente em memória RAM e sobrescrito com zeros imediatamente após a transcrição local. Nunca é gravado em disco nem enviado pela rede.
- **Código-fonte e diffs:** analisados localmente pela árvore sintática (AST). Nunca são enviados à API Cloud nem armazenados no banco remoto.
- **Transcrição bruta da fala:** processada localmente pelo avaliador embarcado (`llama.cpp` GGUF / Ollama / avaliador AST) e descartada da memória RAM após um TTL curto de exibição (60 segundos).

## 2. Dados armazenados localmente no PC do aluno
- Banco SQLite local em diretório de dados do usuário (`globalStorageUri/data/rastro_cognitivo.db`) contendo apenas métricas locais e registro de consentimento.
- Tokens de autenticação por turma conectada (`extension_token`) armazenados exclusivamente no cofre criptografado do sistema operacional via `vscode.SecretStorage` (isolados por sala).
- Cache local de histórico somente leitura por sala em `globalState` contendo apenas metadados sanitizados (data/hora, categoria AST, veredito, nota e feedback curto — nunca código-fonte, áudio ou transcrição bruta).
- Modelos de IA locais (`faster-whisper` e `Qwen2.5-Coder GGUF`) armazenados em `globalStorageUri/data/models/`.

## 3. Dados enviados à API Cloud (quando conectado a uma turma)
Mediante aceite explícito do TCLE no onboarding da extensão ou no Portal Web:
- Identificação na turma: **Nome**, **E-mail** e vínculo com o **código da turma** (visíveis apenas ao professor responsável pela turma).
- **Métricas estruturadas:** categoria estrutural da AST, delta de complexidade, veredito (`Passar` / `Barrar` / `Evasao`), pontuações da rubrica (0–100), tópicos de lacunas conceituais, perfil de hardware e latência local.

## 4. Direitos do Titular (LGPD — Lei nº 13.709/2018, Art. 18)
O aluno pode, a qualquer momento:
- Desconectar-se ou desinstalar a extensão sem prejuízo acadêmico;
- Solicitar a **exclusão definitiva** da sua conta, matrículas e todas as suas métricas via endpoint autenticado `DELETE /api/v1/student/me` ou diretamente junto ao docente responsável.
