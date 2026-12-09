# Termo de Consentimento Livre e Esclarecido (TCLE — v2.0 Classroom)

Você está sendo convidado(a) a utilizar a extensão **Rastro Cognitivo (Edge AI Edition)**, um projeto da disciplina de IA for Good da Universidade Federal Rural de Pernambuco (UFRPE).

## 1. O que é o Rastro Cognitivo?
O Rastro Cognitivo é uma extensão para o VS Code que apoia o aprendizado de arquitetura e lógica de programação. Ao detectar uma mudança estrutural relevante no código (via AST), emite um alerta não-intrusivo convidando você a explicar brevemente, por voz, a decisão técnica adotada — sem travar a IDE.

## 2. O que é processado localmente e o que vai para a nuvem?
Este projeto segue rigorosamente **Edge AI + LGPD by Design**:
- **Processamento 100% no seu computador (nunca sai da sua máquina):**
  - O **áudio da sua voz** é capturado exclusivamente em memória RAM e **zerado imediatamente** após a transcrição local (`faster-whisper`).
  - O **código-fonte** e a **transcrição bruta** são avaliados localmente (`llama.cpp` GGUF / Qwen2.5-Coder) e bloqueados na borda da API caso haja qualquer tentativa de envio à nuvem.
- **Dados enviados à nuvem (quando você se vincula a uma turma com o código do professor):**
  - Seu **nome**, **e-mail** e vínculo com o **código da turma** (visíveis exclusivamente ao professor responsável pela turma).
  - **Apenas métricas estruturadas:** categoria da mudança na AST, veredito (`Passar`/`Barrar`/`Evasao`), notas da rubrica (0–100), tópicos de lacunas conceituais e latência local.
  - No **modo estritamente local** (sem vínculo com turma na nuvem), o identificador é pseudonimizado via SHA-256.

## 3. Riscos, Benefícios e Seus Direitos (LGPD Art. 18 / CNS 510/2016)
- **Riscos:** possível frustração temporária caso a transcrição de voz ou o modelo local interprete incorretamente um termo técnico (falso negativo).
- **Benefícios:** mapeamento individual da sua evolução técnica e trilhas de revisão personalizadas no Portal do Aluno.
- **Participação voluntária e direito à eliminação:** você pode parar de usar a extensão ou solicitar a exclusão integral da sua conta e de todas as suas métricas a qualquer momento (via `DELETE /api/v1/student/me` ou diretamente com o professor), sem prejuízo acadêmico.

---

**Declaração de Consentimento:**
Ao marcar a caixa de aceite na extensão ou no Portal Web, você declara que leu, compreendeu e concorda voluntariamente com os termos acima.
