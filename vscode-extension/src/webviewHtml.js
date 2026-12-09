"use strict";

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Gera o HTML do painel lateral da extensão VS Code:
 * 1. Onboarding estilo Google Classroom (Nome + E-mail + Código da Turma + TCLE) ou card da turma conectada.
 * 2. Auditoria por voz nativa (microfone via backend local RAM-only) + botão de evasão.
 * 3. Último veredito e estatísticas do aluno vindas da nuvem (Railway).
 */
function buildVoiceWebviewHtml({
  logoUri = "",
  pendingAlert = null,
  lastResult = null,
  enrollment = null,
  pendingSyncCount = 0,
  studentStats = null,
  showEnrollForm = false,
} = {}) {
  const question = pendingAlert
    ? escapeHtml(pendingAlert.reflective_question)
    : "Nenhuma mudança estrutural pendente. Continue programando normalmente!";
  const astSummary = pendingAlert ? escapeHtml(pendingAlert.ast_summary) : "";
  const category = pendingAlert ? escapeHtml(pendingAlert.primary_category) : "aguardando";
  const hasPending = Boolean(pendingAlert);
  const needsOnboarding = !enrollment || showEnrollForm;

  const classroomSection = needsOnboarding
    ? `<div class="card card-accent">
        <div style="font-weight:700;margin-bottom:6px;">Conectar à Turma (Google Classroom)</div>
        <div style="font-size:11px;opacity:0.85;margin-bottom:6px;">
          Preencha uma única vez para vincular suas estatísticas à turma do professor.
        </div>
        <input id="inpName" class="field" type="text" placeholder="Seu nome completo" value="${escapeHtml(enrollment ? enrollment.studentName : "")}" />
        <input id="inpEmail" class="field" type="email" placeholder="Seu e-mail pessoal" value="${escapeHtml(enrollment ? enrollment.studentEmail : "")}" />
        <input id="inpJoinCode" class="field" type="text" placeholder="Código da turma (ex.: RC-7K9M-42)" value="${escapeHtml(enrollment ? enrollment.joinCode : "")}" />
        <input id="inpPassword" class="field" type="password" placeholder="Senha opcional (para acessar o portal web)" />
        <label class="checkbox-row">
          <input id="chkTcle" type="checkbox" />
          <span>Aceito o TCLE (CNS 510/2016): apenas métricas sobem para a turma; áudio e código ficam no meu PC.</span>
        </label>
        <button id="btnEnroll" class="btn btn-info">Conectar à Turma</button>
        ${enrollment ? `<button id="btnCancelEnroll" class="btn btn-secondary">Cancelar</button>` : ""}
        <div id="enrollStatus" style="margin-top:6px;font-size:11px;"></div>
       </div>`
    : `<div class="card card-connected">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${escapeHtml(enrollment.className)}</strong>
          <span class="badge badge-ok">${escapeHtml(enrollment.joinCode)}</span>
        </div>
        <div style="font-size:11px;opacity:0.85;margin-top:4px;">
          Aluno: ${escapeHtml(enrollment.studentName)} (${escapeHtml(enrollment.studentEmail)})
        </div>
        <div style="font-size:11px;margin-top:4px;">
          Fila offline pendente: <strong>${Number(pendingSyncCount)}</strong>
        </div>
        <div class="btn-row">
          <button id="btnSyncNow" class="btn btn-secondary">Sincronizar (${Number(pendingSyncCount)})</button>
          <button id="btnLoadStats" class="btn btn-info">Minhas Estatísticas</button>
        </div>
        <button id="btnChangeClass" class="btn btn-link">Trocar turma / conta</button>
       </div>`;

  const statsBlock = studentStats
    ? `<div class="card">
        <strong>Minhas Estatísticas na Turma</strong>
        <div class="kpi-grid">
          <div class="kpi"><span>Aprovação</span><strong>${(Number(studentStats.pass_rate || 0) * 100).toFixed(0)}%</strong></div>
          <div class="kpi"><span>Evasão</span><strong>${(Number(studentStats.evasion_rate || 0) * 100).toFixed(0)}%</strong></div>
          <div class="kpi"><span>Nota Média</span><strong>${Number((studentStats.average_scores && studentStats.average_scores.overall) || 0).toFixed(1)}</strong></div>
          <div class="kpi"><span>Alertas</span><strong>${Number(studentStats.total_alerts || 0)}</strong></div>
        </div>
       </div>`
    : "";

  const resultBlock = lastResult
    ? `<div class="card result-card">
        <strong>Último Veredito: ${escapeHtml(lastResult.verdict)} (${escapeHtml(lastResult.overall_score)}/100)</strong>
        <p style="margin:6px 0 4px;">${escapeHtml(lastResult.feedback)}</p>
        ${lastResult.transcription ? `<div style="font-size:11px;opacity:0.8;"><em>Transcrição local:</em> "${escapeHtml(lastResult.transcription)}"</div>` : ""}
       </div>`
    : "";

  return `<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Rastro Cognitivo — Auditoria Local</title>
  <style>
    body { font-family: var(--vscode-font-family, sans-serif); padding: 12px; color: var(--vscode-foreground, #e0e0e0); background: var(--vscode-sideBar-background, #1e1e1e); }
    .header { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
    .header img { width: 40px; height: 40px; border-radius: 6px; object-fit: cover; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; background: #0e639c; color: #fff; }
    .badge-ok { background: #1e7e34; }
    .card { border: 1px solid var(--vscode-panel-border, #3c3c3c); border-radius: 8px; padding: 10px; margin-bottom: 10px; }
    .card-accent { border-color: #0e639c; }
    .card-connected { border-color: #1e7e34; }
    .result-card { border-color: #0e639c; }
    .field { width: 100%; box-sizing: border-box; margin-top: 6px; padding: 7px 8px; border-radius: 6px; border: 1px solid #444; background: #252526; color: #fff; font-size: 12px; }
    .checkbox-row { display: flex; gap: 6px; align-items: flex-start; margin-top: 8px; font-size: 11px; line-height: 1.35; }
    .btn { width: 100%; padding: 8px 10px; margin-top: 6px; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 12px; }
    .btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .btn-primary { background: #28a745; color: #fff; }
    .btn-info { background: #0e639c; color: #fff; }
    .btn-danger { background: #c82333; color: #fff; }
    .btn-secondary { background: #444; color: #fff; }
    .btn-link { background: transparent; color: #6cb6ff; font-weight: 500; padding: 4px; margin-top: 4px; }
    .btn-row { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 4px; }
    .kpi-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 8px; }
    .kpi { background: #252526; border-radius: 6px; padding: 6px 8px; font-size: 11px; display: flex; justify-content: space-between; }
    textarea { width: 100%; box-sizing: border-box; min-height: 66px; margin-top: 6px; border-radius: 6px; padding: 6px; background: #252526; color: #fff; border: 1px solid #444; }
    .privacy { font-size: 11px; opacity: 0.8; margin-top: 8px; }
    #status { margin-top: 8px; font-size: 12px; line-height: 1.4; }
  </style>
</head>
<body>
  <div class="header">
    ${logoUri ? `<img src="${escapeHtml(logoUri)}" alt="Rastro Cognitivo" />` : ""}
    <div>
      <strong>Rastro Cognitivo</strong><br/>
      <span class="badge">Edge AI · Turmas Online</span>
    </div>
  </div>

  ${classroomSection}
  ${statsBlock}

  <div class="card">
    <div><strong>Categoria AST:</strong> <span id="category">${category}</span></div>
    <p id="question">${question}</p>
    ${astSummary ? `<pre style="white-space:pre-wrap;font-size:11px;opacity:0.85;">${astSummary}</pre>` : ""}
  </div>

  <div class="card">
    <button id="btnRecord" class="btn btn-primary" ${hasPending ? "" : "disabled"}>Gravar Explicação por Voz (Microfone Local)</button>
    <button id="btnStop" class="btn btn-danger" style="display:none;">Parar e Avaliar em Background</button>
    <textarea id="fallbackText" placeholder="Opcional (sem microfone): digite ou simule a transcrição aqui..."></textarea>
    <button id="btnSendText" class="btn btn-secondary" ${hasPending ? "" : "disabled"}>Enviar Texto em Background</button>
    <button id="btnIgnore" class="btn btn-secondary" ${hasPending ? "" : "disabled"}>Ignorar Alerta (Registrar Evasão)</button>
    <div id="status"></div>
  </div>

  ${resultBlock}

  <div class="privacy">
    LGPD &amp; TCLE (CNS 510/2016): a captura usa o microfone nativo no motor local em memória RAM e o áudio é apagado logo após a transcrição.
    O código-fonte nunca sai da sua máquina.
  </div>

  <script>
    const vscode = acquireVsCodeApi();
    let timerId = null;
    let seconds = 0;

    function stopTimer() {
      if (timerId) {
        clearInterval(timerId);
        timerId = null;
      }
      seconds = 0;
    }

    const btnEnroll = document.getElementById("btnEnroll");
    if (btnEnroll) {
      btnEnroll.addEventListener("click", () => {
        const name = document.getElementById("inpName").value.trim();
        const email = document.getElementById("inpEmail").value.trim();
        const joinCode = document.getElementById("inpJoinCode").value.trim();
        const password = document.getElementById("inpPassword").value;
        const tcleAccepted = document.getElementById("chkTcle").checked;
        const st = document.getElementById("enrollStatus");
        if (!name || !email || !joinCode) {
          st.textContent = "Preencha Nome, E-mail e Código da Turma.";
          return;
        }
        if (!tcleAccepted) {
          st.textContent = "Marque a caixa de aceite do TCLE para continuar.";
          return;
        }
        st.textContent = "Conectando à turma na nuvem...";
        vscode.postMessage({ command: "enrollClassroom", name, email, joinCode, password, tcleAccepted });
      });
    }

    const btnCancelEnroll = document.getElementById("btnCancelEnroll");
    if (btnCancelEnroll) {
      btnCancelEnroll.addEventListener("click", () => vscode.postMessage({ command: "cancelEnrollForm" }));
    }

    const btnChangeClass = document.getElementById("btnChangeClass");
    if (btnChangeClass) {
      btnChangeClass.addEventListener("click", () => vscode.postMessage({ command: "openEnrollForm" }));
    }

    const btnSyncNow = document.getElementById("btnSyncNow");
    if (btnSyncNow) {
      btnSyncNow.addEventListener("click", () => vscode.postMessage({ command: "syncNow" }));
    }

    const btnLoadStats = document.getElementById("btnLoadStats");
    if (btnLoadStats) {
      btnLoadStats.addEventListener("click", () => vscode.postMessage({ command: "loadStudentStats" }));
    }

    document.getElementById("btnRecord").addEventListener("click", () => {
      document.getElementById("status").textContent = "Iniciando microfone local em memória RAM...";
      vscode.postMessage({ command: "startRecording" });
    });

    document.getElementById("btnStop").addEventListener("click", () => {
      stopTimer();
      document.getElementById("btnStop").style.display = "none";
      document.getElementById("btnRecord").style.display = "block";
      document.getElementById("status").textContent = "Finalizando áudio e enviando para avaliação em background...";
      vscode.postMessage({ command: "stopRecording" });
    });

    document.getElementById("btnSendText").addEventListener("click", () => {
      const text = document.getElementById("fallbackText").value.trim();
      if (!text) return;
      vscode.postMessage({ command: "submitText", text });
      document.getElementById("status").textContent = "Avaliando em background sem travar a IDE...";
    });

    document.getElementById("btnIgnore").addEventListener("click", () => {
      stopTimer();
      vscode.postMessage({ command: "ignoreAlert" });
      document.getElementById("status").textContent = "Alerta ignorado (evasão registrada e sincronizada).";
    });

    window.addEventListener("message", (event) => {
      const msg = event.data || {};
      const statusEl = document.getElementById("status");
      const enrollEl = document.getElementById("enrollStatus");
      if (msg.type === "recordingStarted") {
        seconds = 0;
        document.getElementById("btnRecord").style.display = "none";
        document.getElementById("btnStop").style.display = "block";
        statusEl.textContent = "Gravando em RAM (0s)... Fale naturalmente e clique em Parar quando terminar.";
        stopTimer();
        timerId = setInterval(() => {
          seconds += 1;
          statusEl.textContent = "Gravando em RAM (" + seconds + "s)... Fale naturalmente e clique em Parar quando terminar.";
        }, 1000);
      } else if (msg.type === "recordingError") {
        stopTimer();
        document.getElementById("btnStop").style.display = "none";
        document.getElementById("btnRecord").style.display = "block";
        statusEl.textContent = "Erro no microfone local: " + (msg.message || "verifique se o motor Python (porta 8765) está rodando.");
      } else if (msg.type === "enrollError" && enrollEl) {
        enrollEl.textContent = "Erro ao conectar: " + (msg.message || "verifique o código da turma.");
      } else if (msg.type === "statusUpdate") {
        statusEl.textContent = msg.message || "";
      }
    });
  </script>
</body>
</html>`;
}

module.exports = { buildVoiceWebviewHtml, escapeHtml };
