"use strict";

const path = require("path");
const { BackendClient } = require("./src/backendClient");
const { CloudClient, OfflineSyncQueue } = require("./src/cloudClient");
const { EngineManager } = require("./src/engineManager");
const { buildVoiceWebviewHtml } = require("./src/webviewHtml");

const SECRET_TOKEN_KEY = "rastroCognitivo.extensionToken";
const STATE_ENROLLMENT_KEY = "rastroCognitivo.enrollmentProfile";

function createInMemoryStateStore() {
  const map = new Map();
  return {
    get(key, defVal) {
      return map.has(key) ? map.get(key) : defVal;
    },
    async update(key, val) {
      map.set(key, val);
    },
  };
}

function createInMemorySecretStore() {
  const map = new Map();
  return {
    async get(key) {
      return map.get(key);
    },
    async store(key, val) {
      map.set(key, val);
    },
    async delete(key) {
      map.delete(key);
    },
  };
}

/**
 * Núcleo testável da extensão VS Code (Fase 2 — Edge AI Local + Nuvem Railway).
 */
class RastroCognitivoController {
  constructor(
    vscodeApi,
    client = null,
    { cloudClient = null, globalState = null, secrets = null, engineManager = null } = {}
  ) {
    this.vscode = vscodeApi;
    this.snapshots = new Map();
    this.pendingAlert = null;
    this.lastResult = null;
    this.studentStats = null;
    this.showEnrollForm = false;
    this.isRecording = false;
    this.webviewView = null;
    this.statusBarItem = null;

    const cfg = this._getConfig();
    this.client = client || new BackendClient(cfg.backendUrl);
    this.cloudClient = cloudClient || new CloudClient(cfg.cloudUrl);
    this.engineManager = engineManager || new EngineManager({ backendUrl: cfg.backendUrl });
    this.globalState = globalState || createInMemoryStateStore();
    this.secrets = secrets || createInMemorySecretStore();
    this.syncQueue = new OfflineSyncQueue(this.globalState);
  }

  _getConfig() {
    const ws = this.vscode.workspace.getConfiguration("rastroCognitivo");
    return {
      cloudUrl: ws.get("cloudUrl", "https://rastro-cognitivo-web-production.up.railway.app"),
      backendUrl: ws.get("backendUrl", "http://127.0.0.1:8765"),
      studentId: ws.get("studentId", "estudante_local"),
      autoPromptOnSave: ws.get("autoPromptOnSave", true),
      minPasteLines: ws.get("minPasteLines", 10),
      autoStartEngine: ws.get("autoStartEngine", true),
      autoDownloadEngine: ws.get("autoDownloadEngine", true),
      autoDownloadGguf: ws.get("autoDownloadGguf", true),
      engineReleaseBaseUrl: ws.get("engineReleaseBaseUrl", ""),
      engineBinaryPath: ws.get("engineBinaryPath", ""),
      engineProjectPath: ws.get("engineProjectPath", ""),
    };
  }

  async ensureLocalEngineReady({ interactive = false } = {}) {
    const cfg = this._getConfig();
    if (!cfg.autoStartEngine) {
      const ok = await this.engineManager.isHealthy();
      return { started: false, healthy: ok, mode: "manual", baseUrl: cfg.backendUrl, localToken: "" };
    }

    const runner = async (reportProgress) => {
      const res = await this.engineManager.ensureRunning(cfg, { reportProgress });
      if (res.healthy && typeof this.client.setConnection === "function") {
        this.client.setConnection({
          baseUrl: res.baseUrl || cfg.backendUrl,
          localToken: res.localToken || "",
        });
      }
      if (!res.healthy && interactive) {
        this.vscode.window.showInformationMessage(
          `Rastro Cognitivo: motor local indisponível (${res.error || res.mode}). Execute "Rastro Cognitivo: Iniciar ou Reparar Motor Local" quando estiver online.`
        );
      }
      return res;
    };

    if (this.vscode.window && typeof this.vscode.window.withProgress === "function" && interactive) {
      return this.vscode.window.withProgress(
        {
          location: (this.vscode.ProgressLocation && this.vscode.ProgressLocation.Notification) || 15,
          title: "Rastro Cognitivo — Preparando motor local",
          cancellable: false,
        },
        async (progress) => runner((message) => progress.report({ message }))
      );
    }
    return runner(() => {});
  }

  getEnrollment() {
    return this.globalState.get(STATE_ENROLLMENT_KEY, null);
  }

  _activeStudentIdentifier() {
    const enrollment = this.getEnrollment();
    if (enrollment && enrollment.studentEmail) {
      return enrollment.studentEmail;
    }
    return this._getConfig().studentId;
  }

  initStatusBar(context) {
    this.statusBarItem = this.vscode.window.createStatusBarItem(
      this.vscode.StatusBarAlignment.Right,
      100
    );
    const enrollment = this.getEnrollment();
    this.statusBarItem.text = enrollment
      ? `$(hubot) Rastro Cognitivo (${enrollment.joinCode})`
      : "$(hubot) Rastro Cognitivo: Conectar Turma";
    this.statusBarItem.command = "rastroCognitivo.openVoicePanel";
    this.statusBarItem.show();
    context.subscriptions.push(this.statusBarItem);
  }

  // --- Fase 2: Onboarding Google Classroom + Fila Offline -> Nuvem Railway ---

  async enrollInClassroom({ name, email, joinCode, tcleAccepted, password = null }) {
    const res = await this.cloudClient.enroll({
      name,
      email,
      joinCode,
      tcleAccepted,
      password,
    });

    const profile = {
      enrollmentId: res.enrollment_id,
      studentId: res.student.id,
      studentName: res.student.name,
      studentEmail: res.student.email,
      classId: res.class.id,
      className: res.class.name,
      discipline: res.class.discipline,
      joinCode: res.class.join_code,
      enrolledAt: new Date().toISOString(),
    };

    await this.secrets.store(SECRET_TOKEN_KEY, res.extension_token);
    await this.globalState.update(STATE_ENROLLMENT_KEY, profile);
    this.showEnrollForm = false;

    if (this.statusBarItem) {
      this.statusBarItem.text = `$(hubot) Rastro Cognitivo (${profile.joinCode})`;
    }
    this.vscode.window.showInformationMessage(
      `Rastro Cognitivo conectado à turma "${profile.className}" (${profile.joinCode})!`
    );

    // Drena qualquer evento local acumulado antes do onboarding
    await this.flushSyncQueue({ silent: true });
    this._refreshWebview();
    return profile;
  }

  async _enqueueAndSyncCloudEvent(cloudEvent) {
    await this.syncQueue.enqueue(cloudEvent);
    return this.flushSyncQueue({ silent: true });
  }

  async flushSyncQueue({ silent = false } = {}) {
    const token = await this.secrets.get(SECRET_TOKEN_KEY);
    if (!token) {
      return { flushed: 0, remaining: this.syncQueue.count(), skipped: true };
    }
    try {
      const result = await this.syncQueue.flush(this.cloudClient, token);
      if (!silent && result.flushed > 0) {
        this.vscode.window.showInformationMessage(
          `Rastro Cognitivo: ${result.flushed} evento(s) sincronizado(s) com a turma na nuvem.`
        );
      }
      this._refreshWebview();
      return result;
    } catch (err) {
      // Sem internet ou nuvem indisponível: mantém com segurança na fila offline
      if (!silent) {
        this.vscode.window.showInformationMessage(
          `Rastro Cognitivo: sem conexão com a nuvem (${err.message}). Eventos salvos na fila offline.`
        );
      }
      this._refreshWebview();
      return { flushed: 0, remaining: this.syncQueue.count(), error: err.message };
    }
  }

  async refreshStudentStatsFromCloud() {
    const token = await this.secrets.get(SECRET_TOKEN_KEY);
    if (token) {
      const stats = await this.cloudClient.getStudentStats(token);
      this.studentStats = stats;
      this._refreshWebview();
      return stats;
    }
    const localStats = await this.client.getStudentReport(this._activeStudentIdentifier());
    this.studentStats = localStats;
    this._refreshWebview();
    return localStats;
  }

  // --- Monitoramento de Código / AST ---

  rememberDocument(document) {
    if (!document || !document.fileName) return;
    this.snapshots.set(document.fileName, document.getText());
  }

  async handleDocumentSaved(document) {
    if (!document || !document.fileName) return null;
    const cfg = this._getConfig();
    if (!cfg.autoPromptOnSave) return null;

    const beforeCode = this.snapshots.get(document.fileName) || "";
    const afterCode = document.getText();
    this.snapshots.set(document.fileName, afterCode);

    const analysis = await this.client.analyzeDiff({
      filePath: document.fileName,
      beforeCode,
      afterCode,
    });

    if (!analysis.is_vital_change) {
      return analysis;
    }

    this.pendingAlert = analysis;
    this._refreshWebview();
    await this._emitNonIntrusiveAlert(analysis);
    return analysis;
  }

  async handleTextChanged(event) {
    const cfg = this._getConfig();
    if (!event || !event.contentChanges || !event.document) return null;
    const largePaste = event.contentChanges.some(
      (c) => String(c.text || "").split(/\r?\n/).length >= cfg.minPasteLines
    );
    if (!largePaste) return null;
    return this.handleDocumentSaved(event.document);
  }

  async _emitNonIntrusiveAlert(analysis) {
    const choice = await this.vscode.window.showInformationMessage(
      `Rastro Cognitivo: mudança estrutural detectada (${analysis.primary_category}). Justifique por voz sem travar a IDE.`,
      "Gravar Explicação (Voz)",
      "Ignorar (Registrar Evasão)"
    );

    if (choice === "Gravar Explicação (Voz)") {
      await this.vscode.commands.executeCommand("rastroCognitivo.openVoicePanel");
      return "opened_voice_panel";
    }

    await this.registerEvasion(analysis);
    return "evasion_recorded";
  }

  async registerEvasion(analysis = this.pendingAlert) {
    if (!analysis) return null;
    const studentId = this._activeStudentIdentifier();
    const res = await this.client.recordEvasion({
      studentId,
      language: analysis.language,
      structuralCategory: analysis.primary_category,
      complexityDelta: analysis.complexity_delta,
    });

    // Sincroniza evento de evasão (sem código-fonte) com a turma na nuvem
    await this._enqueueAndSyncCloudEvent({
      event_type: "evasion",
      language: analysis.language || "unknown",
      structural_category: analysis.primary_category || "unknown",
      complexity_delta: Number(analysis.complexity_delta || 0),
      verdict: "Evasao",
      reason_code: "ALERT_IGNORED",
      score_overall: 0,
      score_ast: 0,
      score_causality: 0,
      score_coherence: 0,
      score_fluency: 0,
      knowledge_gaps: ["evasao_justificativa"],
      latency_whisper_s: 0,
      latency_llm_s: 0,
      latency_total_s: 0,
      hardware_tier: "edge",
      engine_used: "rule_evasion_tracker",
    });

    if (this.statusBarItem) {
      this.statusBarItem.text = "$(warning) Rastro Cognitivo: Evasão registrada";
    }
    this.pendingAlert = null;
    this._refreshWebview();
    return res;
  }

  async startNativeRecording() {
    if (!this.pendingAlert) {
      throw new Error("Não há alerta estrutural pendente para gravar.");
    }
    try {
      const res = await this.client.startRecording();
      this.isRecording = true;
      if (this.statusBarItem) {
        this.statusBarItem.text = "$(mic) Rastro Cognitivo: Gravando áudio (RAM)...";
      }
      if (this.webviewView && this.webviewView.webview.postMessage) {
        this.webviewView.webview.postMessage({ type: "recordingStarted", info: res });
      }
      return res;
    } catch (err) {
      this.isRecording = false;
      if (this.webviewView && this.webviewView.webview.postMessage) {
        this.webviewView.webview.postMessage({ type: "recordingError", message: err.message });
      }
      throw err;
    }
  }

  async stopNativeRecordingAndEvaluate() {
    if (!this.pendingAlert) {
      throw new Error("Não há alerta estrutural pendente para avaliar.");
    }
    const alert = this.pendingAlert;
    this.isRecording = false;
    if (this.statusBarItem) {
      this.statusBarItem.text = "$(sync~spin) Rastro Cognitivo: Transcrevendo e avaliando em background...";
    }

    const job = await this.client.stopRecordingAndEvaluate({
      studentId: this._activeStudentIdentifier(),
      language: alert.language,
      structuralCategory: alert.primary_category,
      astSummary: alert.ast_summary,
      complexityDelta: alert.complexity_delta,
      astVocabulary: alert.ast_vocabulary || [],
    });

    if (this.webviewView && this.webviewView.webview.postMessage) {
      this.webviewView.webview.postMessage({
        type: "statusUpdate",
        message: "Áudio capturado! Transcrevendo (Whisper) e avaliando em segundo plano — pode continuar programando.",
      });
    }

    return this._finalizeBackgroundJob(job.job_id, alert);
  }

  async _finalizeBackgroundJob(jobId, alertSnapshot) {
    let lastStage = "";
    const completed = await this.client.pollJobUntilDone(jobId, {
      onProgress: (job) => {
        const stage = job.stage || job.status || "";
        if (stage && stage !== lastStage) {
          lastStage = stage;
          const label =
            stage === "transcribing"
              ? "Transcrevendo áudio localmente (Whisper)..."
              : stage === "evaluating"
                ? "Avaliando compreensão da AST (Qwen)..."
                : "Processando em segundo plano...";
          if (this.statusBarItem) {
            this.statusBarItem.text = `$(sync~spin) Rastro Cognitivo: ${label}`;
          }
          if (this.webviewView && this.webviewView.webview.postMessage) {
            this.webviewView.webview.postMessage({ type: "statusUpdate", message: label });
          }
        }
      },
    });
    if (completed.status === "completed" && completed.evaluation) {
      const ev = completed.evaluation;
      const verdict = ev.verdict;
      this.lastResult = {
        verdict,
        overall_score: ev.overall_score,
        feedback: ev.feedback,
        transcription: completed.transcription_preview || "",
      };

      // Envia APENAS métricas sanitizadas para o Railway (sem código, sem áudio, sem transcrição!)
      const scores = ev.scores || {};
      await this._enqueueAndSyncCloudEvent({
        event_type: "evaluated",
        language: (alertSnapshot && alertSnapshot.language) || "unknown",
        structural_category: (alertSnapshot && alertSnapshot.primary_category) || "unknown",
        complexity_delta: Number((alertSnapshot && alertSnapshot.complexity_delta) || 0),
        verdict,
        reason_code: ev.reason_code || "OK",
        score_overall: Number(ev.overall_score || 0),
        score_ast: Number(scores.alinhamento_ast || 0),
        score_causality: Number(scores.causalidade_tecnica || 0),
        score_coherence: Number(scores.coerencia_semantica || 0),
        score_fluency: Number(scores.sinal_fluidez || 0),
        knowledge_gaps: Array.isArray(ev.knowledge_gaps) ? ev.knowledge_gaps : [],
        latency_whisper_s: Number(completed.latency_whisper_s || 0),
        latency_llm_s: Number(completed.latency_llm_s || 0),
        latency_total_s: Number(completed.latency_total_s || 0),
        hardware_tier: "edge",
        engine_used: ev.engine_used || "local",
      });

      if (this.statusBarItem) {
        this.statusBarItem.text =
          verdict === "Passar"
            ? "$(check) Rastro Cognitivo: Compreensão Validada"
            : "$(alert) Rastro Cognitivo: Revisar Arquitetura";
      }
      this.vscode.window.showInformationMessage(
        `Rastro Cognitivo [${verdict}] (${ev.overall_score}/100): ${ev.feedback}`
      );
    } else if (completed.status === "failed") {
      if (this.statusBarItem) {
        this.statusBarItem.text = "$(error) Rastro Cognitivo: Falha na avaliação";
      }
      this.vscode.window.showInformationMessage(
        `Rastro Cognitivo: erro na avaliação em background (${completed.error || "desconhecido"}).`
      );
    }
    this.pendingAlert = null;
    this._refreshWebview();
    return completed;
  }

  async submitJustificationInBackground({ audioBase64 = null, text = null } = {}) {
    if (!this.pendingAlert) {
      throw new Error("Não há alerta estrutural pendente para justificar.");
    }
    const alert = this.pendingAlert;
    if (this.statusBarItem) {
      this.statusBarItem.text = "$(sync~spin) Rastro Cognitivo: Avaliando em background...";
    }

    const job = await this.client.submitEvaluation({
      studentId: this._activeStudentIdentifier(),
      language: alert.language,
      structuralCategory: alert.primary_category,
      astSummary: alert.ast_summary,
      complexityDelta: alert.complexity_delta,
      astVocabulary: alert.ast_vocabulary || [],
      audioBase64,
      transcriptionText: text,
    });

    return this._finalizeBackgroundJob(job.job_id, alert);
  }

  resolveWebviewView(webviewView, extensionUri) {
    this.webviewView = webviewView;
    webviewView.webview.options = { enableScripts: true };
    this._extensionUri = extensionUri;
    this._refreshWebview();

    webviewView.webview.onDidReceiveMessage(async (msg) => {
      try {
        if (msg.command === "enrollClassroom") {
          await this.enrollInClassroom(msg);
        } else if (msg.command === "openEnrollForm") {
          this.showEnrollForm = true;
          this._refreshWebview();
        } else if (msg.command === "cancelEnrollForm") {
          this.showEnrollForm = false;
          this._refreshWebview();
        } else if (msg.command === "syncNow") {
          await this.flushSyncQueue({ silent: false });
        } else if (msg.command === "loadStudentStats") {
          await this.refreshStudentStatsFromCloud();
        } else if (msg.command === "startRecording") {
          await this.startNativeRecording();
        } else if (msg.command === "stopRecording") {
          await this.stopNativeRecordingAndEvaluate();
        } else if (msg.command === "submitAudio") {
          await this.submitJustificationInBackground({ audioBase64: msg.audioBase64 });
        } else if (msg.command === "submitText") {
          await this.submitJustificationInBackground({ text: msg.text });
        } else if (msg.command === "ignoreAlert") {
          if (this.isRecording) {
            await this.client.cancelRecording().catch(() => {});
            this.isRecording = false;
          }
          await this.registerEvasion();
        }
      } catch (err) {
        if (this.webviewView && this.webviewView.webview.postMessage) {
          const errType = msg.command === "enrollClassroom" ? "enrollError" : "recordingError";
          this.webviewView.webview.postMessage({ type: errType, message: err.message });
        }
      }
    });
  }

  _refreshWebview() {
    if (!this.webviewView) return;
    let logoUri = "";
    if (this._extensionUri && this.vscode.Uri) {
      const fileUri = this.vscode.Uri.file(
        path.join(this._extensionUri.fsPath, "media", "rastro_cognitivo_logo.png")
      );
      logoUri = this.webviewView.webview.asWebviewUri(fileUri).toString();
    }
    this.webviewView.webview.html = buildVoiceWebviewHtml({
      logoUri,
      pendingAlert: this.pendingAlert,
      lastResult: this.lastResult,
      enrollment: this.getEnrollment(),
      pendingSyncCount: this.syncQueue.count(),
      studentStats: this.studentStats,
      showEnrollForm: this.showEnrollForm,
    });
  }
}

let activeController = null;

function activate(context) {
  const vscode = require("vscode");
  const wsCfg = vscode.workspace.getConfiguration("rastroCognitivo");
  const engineManager = new EngineManager({
    backendUrl: wsCfg.get("backendUrl", "http://127.0.0.1:8765"),
    extensionPath: context.extensionPath || "",
    globalStoragePath: context.globalStorageUri ? context.globalStorageUri.fsPath : "",
  });

  const controller = new RastroCognitivoController(vscode, null, {
    globalState: context.globalState,
    secrets: context.secrets,
    engineManager,
  });
  activeController = controller;
  controller.initStatusBar(context);

  // Auto-start do motor Edge AI local com feedback visual + dreno da fila offline
  controller
    .ensureLocalEngineReady({ interactive: true })
    .then((res) => {
      if (res && res.healthy && typeof controller.client.bootstrapModels === "function") {
        controller.client
          .bootstrapModels({ downloadGguf: controller._getConfig().autoDownloadGguf })
          .catch(() => {});
      }
    })
    .catch(() => {});
  controller.flushSyncQueue({ silent: true }).catch(() => {});

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((doc) => controller.rememberDocument(doc)),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      controller.handleDocumentSaved(doc).catch(() => {
        if (controller.statusBarItem) {
          controller.statusBarItem.text = "$(warning) Rastro Cognitivo: Motor offline";
        }
      });
    }),
    vscode.workspace.onDidChangeTextDocument((ev) => {
      controller.handleTextChanged(ev).catch(() => {});
    }),
    vscode.window.registerWebviewViewProvider("rastroCognitivo.voiceView", {
      resolveWebviewView: (view) => controller.resolveWebviewView(view, context.extensionUri),
    }),
    vscode.commands.registerCommand("rastroCognitivo.auditCurrentFile", async () => {
      const editor = vscode.window.activeTextEditor;
      if (editor) {
        await controller.handleDocumentSaved(editor.document);
      }
    }),
    vscode.commands.registerCommand("rastroCognitivo.openVoicePanel", async () => {
      await vscode.commands.executeCommand("workbench.view.extension.rastroCognitivoSidebar");
    }),
    vscode.commands.registerCommand("rastroCognitivo.configureClassroom", async () => {
      controller.showEnrollForm = true;
      controller._refreshWebview();
      await vscode.commands.executeCommand("workbench.view.extension.rastroCognitivoSidebar");
    }),
    vscode.commands.registerCommand("rastroCognitivo.syncPendingEvents", async () => {
      await controller.flushSyncQueue({ silent: false });
    }),
    vscode.commands.registerCommand("rastroCognitivo.restartEngine", async () => {
      controller.engineManager.stop();
      const res = await controller.ensureLocalEngineReady();
      vscode.window.showInformationMessage(
        res.healthy
          ? `Rastro Cognitivo: motor local pronto (${res.mode}).`
          : `Rastro Cognitivo: não foi possível iniciar o motor (${res.error || "verifique a configuração"}).`
      );
    }),
    vscode.commands.registerCommand("rastroCognitivo.showStudentReport", async () => {
      const stats = await controller.refreshStudentStatsFromCloud();
      vscode.window.showInformationMessage(
        `Rastro Cognitivo — Aprovação: ${(stats.pass_rate * 100).toFixed(1)}% | Evasão: ${(stats.evasion_rate * 100).toFixed(1)}% | Nota Média: ${stats.average_scores.overall}/100`
      );
    })
  );

  return controller;
}

function deactivate() {
  if (activeController && activeController.engineManager) {
    activeController.engineManager.stop();
  }
  activeController = null;
}

module.exports = { activate, deactivate, RastroCognitivoController, SECRET_TOKEN_KEY };
