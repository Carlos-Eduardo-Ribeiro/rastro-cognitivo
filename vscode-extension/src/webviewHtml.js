"use strict";

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatShortTimestamp(iso) {
  if (!iso) return "—";
  const raw = String(iso).replace("T", " ");
  return raw.slice(0, 16);
}

function normalizeVerdict(item) {
  const v = String((item && item.verdict) || "");
  if (v === "Passar" || v === "Barrar" || v === "Evasao") {
    return v;
  }
  if (item && item.event_type === "evasion") {
    return "Evasao";
  }
  return "Barrar";
}

/**
 * Gera o HTML do painel lateral da extensão VS Code (v2.1.0):
 * 1. Multi-Salas estilo Google Classroom (troca instantânea entre salas conectadas sem redigitar códigos).
 * 2. Alerta Atual (ÚNICO justificável via microfone local em RAM, texto ou registro de evasão).
 * 3. Estatísticas da sala ativa + Último Veredito.
 * 4. Histórico de Atividades (Justificativas, Barradas e Evasões) estritamente SOMENTE LEITURA.
 */
function buildVoiceWebviewHtml({
  logoUri = "",
  pendingAlert = null,
  lastResult = null,
  enrollment = null,
  enrollments = null,
  activeClassId = null,
  pendingSyncCount = 0,
  studentStats = null,
  historyItems = [],
  historyFilter = "all",
  showEnrollForm = false,
} = {}) {
  const roomList =
    Array.isArray(enrollments) && enrollments.length > 0
      ? enrollments
      : enrollment
        ? [enrollment]
        : [];
  const currentRoom =
    enrollment ||
    roomList.find((r) => r.classId === activeClassId) ||
    (roomList.length > 0 ? roomList[0] : null);
  const currentClassId = (currentRoom && currentRoom.classId) || activeClassId || "";

  const question = pendingAlert
    ? escapeHtml(pendingAlert.reflective_question)
    : "Nenhuma mudança estrutural pendente. Continue programando normalmente!";
  const astSummary = pendingAlert ? escapeHtml(pendingAlert.ast_summary) : "";
  const category = pendingAlert ? escapeHtml(pendingAlert.primary_category) : "aguardando";
  const hasPending = Boolean(pendingAlert);
  const needsOnboarding = !currentRoom || showEnrollForm;

  const roomOptionsHtml = roomList
    .map((r) => {
      const selected = r.classId === currentClassId ? "selected" : "";
      return `<option value="${escapeHtml(r.classId)}" ${selected}>${escapeHtml(r.className)} (${escapeHtml(r.joinCode)})</option>`;
    })
    .join("");

  const roomPillsHtml =
    roomList.length > 1
      ? `<div class="room-pills" role="group" aria-label="Salas conectadas">
          ${roomList
            .map((r) => {
              const isAct = r.classId === currentClassId;
              return `<button type="button" class="room-pill ${isAct ? "active" : ""}" data-switch-class="${escapeHtml(r.classId)}" title="${escapeHtml(r.className)}">${escapeHtml(r.joinCode)}</button>`;
            })
            .join("")}
         </div>`
      : "";

  const classroomSection = needsOnboarding
    ? `<div class="card card-accent">
        <div style="font-weight:700;margin-bottom:6px;">${
          roomList.length > 0
            ? "Conectar Nova Sala (Mantendo Anteriores)"
            : "Conectar à Turma (Google Classroom)"
        }</div>
        <div style="font-size:11px;opacity:0.85;margin-bottom:6px;">
          ${
            roomList.length > 0
              ? "Suas salas já conectadas permanecem salvas para troca em 1 clique."
              : "Preencha uma única vez para vincular suas estatísticas à turma do professor."
          }
        </div>
        <input id="inpName" class="field" type="text" placeholder="Seu nome completo" value="${escapeHtml(currentRoom ? currentRoom.studentName : "")}" />
        <input id="inpEmail" class="field" type="email" placeholder="Seu e-mail pessoal" value="${escapeHtml(currentRoom ? currentRoom.studentEmail : "")}" />
        <input id="inpJoinCode" class="field" type="text" placeholder="Código da turma (ex.: RC-7K9M-42)" value="${roomList.length > 0 ? "" : escapeHtml(currentRoom ? currentRoom.joinCode : "")}" />
        <input id="inpPassword" class="field" type="password" placeholder="Senha opcional (para acessar o portal web)" />
        <label class="checkbox-row">
          <input id="chkTcle" type="checkbox" ${roomList.length > 0 ? "checked" : ""} />
          <span>Aceito o TCLE (CNS 510/2016): apenas métricas sobem para a turma; áudio e código ficam no meu PC.</span>
        </label>
        <button id="btnEnroll" class="btn btn-info">Conectar à Turma</button>
        ${roomList.length > 0 ? `<button id="btnCancelEnroll" class="btn btn-secondary">Cancelar</button>` : ""}
        <div id="enrollStatus" style="margin-top:6px;font-size:11px;"></div>
       </div>`
    : `<div class="card card-connected">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
          <strong style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(currentRoom.className)}</strong>
          <span class="badge badge-ok">${escapeHtml(currentRoom.joinCode)}</span>
        </div>
        <div style="font-size:11px;opacity:0.85;margin-top:4px;">
          Aluno: ${escapeHtml(currentRoom.studentName)} (${escapeHtml(currentRoom.studentEmail)})
        </div>
        <div style="margin-top:8px;">
          <label for="selActiveClass" style="font-size:11px;opacity:0.85;display:block;margin-bottom:3px;">
            Sala ativa (${roomList.length} conectada${roomList.length === 1 ? "" : "s"} — troca sem redigitar código):
          </label>
          <select id="selActiveClass" class="field" style="margin-top:0;">
            ${roomOptionsHtml}
          </select>
          ${roomPillsHtml}
        </div>
        <div style="font-size:11px;margin-top:6px;">
          Fila offline pendente nesta sala: <strong>${Number(pendingSyncCount)}</strong>
        </div>
        <div class="btn-row">
          <button id="btnSyncNow" class="btn btn-secondary">Sincronizar (${Number(pendingSyncCount)})</button>
          <button id="btnLoadStats" class="btn btn-info">Atualizar Painel</button>
        </div>
        <div class="btn-row">
          <button id="btnChangeClass" class="btn btn-link-outline">+ Nova Sala</button>
          <button id="btnRemoveClass" class="btn btn-link-danger" data-class-id="${escapeHtml(currentClassId)}">Desconectar Sala</button>
        </div>
       </div>`;

  const statsBlock = studentStats
    ? `<div class="card">
        <strong>Minhas Estatísticas na Sala</strong>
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

  const safeHistory = Array.isArray(historyItems) ? historyItems : [];
  const activeFilter = ["all", "Passar", "Barrar", "Evasao"].includes(historyFilter)
    ? historyFilter
    : "all";
  const countPass = safeHistory.filter((i) => normalizeVerdict(i) === "Passar").length;
  const countBlock = safeHistory.filter((i) => normalizeVerdict(i) === "Barrar").length;
  const countEvasion = safeHistory.filter((i) => normalizeVerdict(i) === "Evasao").length;

  const filteredHistory =
    activeFilter === "all"
      ? safeHistory
      : safeHistory.filter((i) => normalizeVerdict(i) === activeFilter);

  const historyRowsHtml =
    filteredHistory.length === 0
      ? `<div class="history-empty">Nenhuma atividade registrada neste filtro ainda.</div>`
      : filteredHistory
          .map((item) => {
            const verdict = normalizeVerdict(item);
            const pillClass =
              verdict === "Passar"
                ? "pill-pass"
                : verdict === "Evasao"
                  ? "pill-evasion"
                  : "pill-block";
            const label =
              verdict === "Passar"
                ? "Aprovada"
                : verdict === "Evasao"
                  ? "Evasão"
                  : "Barrada";
            const scoreStr =
              item.score_overall === null || item.score_overall === undefined
                ? "—"
                : `${escapeHtml(item.score_overall)}/100`;
            return `<div class="history-item" data-verdict="${escapeHtml(verdict)}" data-readonly="true">
              <div class="history-top">
                <span class="pill ${pillClass}">${label}</span>
                <span class="history-score">${scoreStr}</span>
                <span class="history-time">${escapeHtml(formatShortTimestamp(item.timestamp))}</span>
              </div>
              <div class="history-cat">${escapeHtml(item.structural_category || "unknown")} <span class="history-lang">(${escapeHtml(item.language || "code")})</span></div>
              ${item.feedback ? `<div class="history-fb">${escapeHtml(item.feedback)}</div>` : ""}
            </div>`;
          })
          .join("");

  const historyBlock = `<div class="card" id="historyCard" data-readonly-section="true">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
        <strong>Histórico da Sala (${safeHistory.length})</strong>
        <span class="badge badge-readonly">Somente Leitura</span>
      </div>
      <div style="font-size:11px;opacity:0.8;margin-top:4px;">
        Justificativas aprovadas, barradas e evasões anteriores. Apenas o <strong>alerta atual</strong> acima pode ser justificado.
      </div>
      <div class="filter-pills" role="group" aria-label="Filtrar histórico">
        <button type="button" class="filter-pill ${activeFilter === "all" ? "active" : ""}" data-history-filter="all">Todos (${safeHistory.length})</button>
        <button type="button" class="filter-pill ${activeFilter === "Passar" ? "active" : ""}" data-history-filter="Passar">Passar (${countPass})</button>
        <button type="button" class="filter-pill ${activeFilter === "Barrar" ? "active" : ""}" data-history-filter="Barrar">Barrar (${countBlock})</button>
        <button type="button" class="filter-pill ${activeFilter === "Evasao" ? "active" : ""}" data-history-filter="Evasao">Evasão (${countEvasion})</button>
      </div>
      <div id="historyList" class="history-list">
        ${historyRowsHtml}
      </div>
    </div>`;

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
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 600; background: #0e639c; color: #fff; }
    .badge-ok { background: #1e7e34; }
    .badge-warn { background: #b45309; }
    .badge-readonly { background: #374151; color: #d1d5db; }
    .card { border: 1px solid var(--vscode-panel-border, #3c3c3c); border-radius: 8px; padding: 10px; margin-bottom: 10px; }
    .card-accent { border-color: #0e639c; }
    .card-connected { border-color: #1e7e34; }
    .card-current-alert { border-color: ${hasPending ? "#d97706" : "var(--vscode-panel-border, #3c3c3c)"}; }
    .result-card { border-color: #0e639c; }
    .field { width: 100%; box-sizing: border-box; margin-top: 6px; padding: 7px 8px; border-radius: 6px; border: 1px solid #444; background: #252526; color: #fff; font-size: 12px; }
    .checkbox-row { display: flex; gap: 6px; align-items: flex-start; margin-top: 8px; font-size: 11px; line-height: 1.35; }
    .btn { width: 100%; padding: 8px 10px; margin-top: 6px; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 12px; }
    .btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .btn-primary { background: #28a745; color: #fff; }
    .btn-info { background: #0e639c; color: #fff; }
    .btn-danger { background: #c82333; color: #fff; }
    .btn-secondary { background: #444; color: #fff; }
    .btn-link-outline { background: transparent; color: #6cb6ff; border: 1px solid #2b4c6f; font-weight: 500; padding: 6px 8px; }
    .btn-link-danger { background: transparent; color: #f87171; border: 1px solid #5f2b2b; font-weight: 500; padding: 6px 8px; }
    .btn-row { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 4px; }
    .room-pills { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
    .room-pill { padding: 3px 7px; border-radius: 999px; border: 1px solid #4b5563; background: #252526; color: #d1d5db; font-size: 10px; cursor: pointer; }
    .room-pill.active { background: #1e7e34; border-color: #28a745; color: #fff; font-weight: 700; }
    .kpi-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 8px; }
    .kpi { background: #252526; border-radius: 6px; padding: 6px 8px; font-size: 11px; display: flex; justify-content: space-between; }
    textarea { width: 100%; box-sizing: border-box; min-height: 66px; margin-top: 6px; border-radius: 6px; padding: 6px; background: #252526; color: #fff; border: 1px solid #444; }
    .filter-pills { display: grid; grid-template-columns: repeat(2, 1fr); gap: 4px; margin-top: 8px; }
    .filter-pill { padding: 4px 6px; border-radius: 6px; border: 1px solid #3c3c3c; background: #252526; color: #d1d5db; font-size: 11px; cursor: pointer; }
    .filter-pill.active { background: #0e639c; border-color: #38bdf8; color: #fff; font-weight: 600; }
    .history-list { margin-top: 8px; max-height: 240px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; padding-right: 2px; }
    .history-item { background: #252526; border: 1px solid #333; border-radius: 6px; padding: 7px 8px; font-size: 11px; }
    .history-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 4px; }
    .history-score { font-weight: 700; font-size: 11px; }
    .history-time { font-size: 10px; opacity: 0.7; }
    .history-cat { font-weight: 600; font-size: 11px; }
    .history-lang { opacity: 0.7; font-weight: 400; }
    .history-fb { margin-top: 3px; opacity: 0.85; line-height: 1.35; }
    .history-empty { font-size: 11px; opacity: 0.75; text-align: center; padding: 12px 6px; background: #252526; border-radius: 6px; }
    .pill { display: inline-block; padding: 1px 7px; border-radius: 999px; font-size: 10px; font-weight: 700; }
    .pill-pass { background: #14532d; color: #86efac; }
    .pill-block { background: #7f1d1d; color: #fca5a5; }
    .pill-evasion { background: #78350f; color: #fcd34d; }
    .privacy { font-size: 11px; opacity: 0.8; margin-top: 8px; }
    #status { margin-top: 8px; font-size: 12px; line-height: 1.4; }
  </style>
</head>
<body>
  <div class="header">
    ${logoUri ? `<img src="${escapeHtml(logoUri)}" alt="Rastro Cognitivo" />` : ""}
    <div>
      <strong>Rastro Cognitivo</strong><br/>
      <span class="badge">Edge AI · Multi-Salas</span>
    </div>
  </div>

  ${classroomSection}

  <div class="card card-current-alert">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
      <strong>Alerta Atual</strong>
      <span class="badge ${hasPending ? "badge-warn" : "badge-readonly"}">${hasPending ? "Pendente · Justificável" : "Aguardando"}</span>
    </div>
    <div><strong>Categoria AST:</strong> <span id="category">${category}</span></div>
    <p id="question">${question}</p>
    ${astSummary ? `<pre style="white-space:pre-wrap;font-size:11px;opacity:0.85;">${astSummary}</pre>` : ""}
    <button id="btnRecord" class="btn btn-primary" ${hasPending ? "" : "disabled"}>Gravar Explicação por Voz (Microfone Local)</button>
    <button id="btnStop" class="btn btn-danger" style="display:none;">Parar e Avaliar em Background</button>
    <textarea id="fallbackText" placeholder="Opcional (sem microfone): digite ou simule a transcrição do alerta atual..." ${hasPending ? "" : "disabled"}></textarea>
    <button id="btnSendText" class="btn btn-secondary" ${hasPending ? "" : "disabled"}>Enviar Texto em Background</button>
    <button id="btnIgnore" class="btn btn-secondary" ${hasPending ? "" : "disabled"}>Ignorar Alerta (Registrar Evasão)</button>
    <div id="status"></div>
  </div>

  ${resultBlock}
  ${statsBlock}
  ${historyBlock}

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

    const selActiveClass = document.getElementById("selActiveClass");
    if (selActiveClass) {
      selActiveClass.addEventListener("change", (ev) => {
        const classId = ev.target.value;
        if (classId) {
          vscode.postMessage({ command: "switchClassroom", classId });
        }
      });
    }

    document.querySelectorAll("[data-switch-class]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const classId = btn.getAttribute("data-switch-class");
        if (classId) {
          vscode.postMessage({ command: "switchClassroom", classId });
        }
      });
    });

    const btnChangeClass = document.getElementById("btnChangeClass");
    if (btnChangeClass) {
      btnChangeClass.addEventListener("click", () => vscode.postMessage({ command: "openEnrollForm" }));
    }

    const btnRemoveClass = document.getElementById("btnRemoveClass");
    if (btnRemoveClass) {
      btnRemoveClass.addEventListener("click", () => {
        const classId = btnRemoveClass.getAttribute("data-class-id");
        vscode.postMessage({ command: "disconnectClassroom", classId });
      });
    }

    const btnSyncNow = document.getElementById("btnSyncNow");
    if (btnSyncNow) {
      btnSyncNow.addEventListener("click", () => vscode.postMessage({ command: "syncNow" }));
    }

    const btnLoadStats = document.getElementById("btnLoadStats");
    if (btnLoadStats) {
      btnLoadStats.addEventListener("click", () => vscode.postMessage({ command: "loadStudentStats" }));
    }

    document.querySelectorAll("[data-history-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const filter = btn.getAttribute("data-history-filter") || "all";
        vscode.postMessage({ command: "setHistoryFilter", filter });
      });
    });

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
