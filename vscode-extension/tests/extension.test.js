"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { BackendClient } = require("../src/backendClient");
const { CloudClient, OfflineSyncQueue, assertSafeCloudEvent } = require("../src/cloudClient");
const { EngineManager, sha256Buffer } = require("../src/engineManager");
const { buildVoiceWebviewHtml } = require("../src/webviewHtml");
const { RastroCognitivoController, SECRET_TOKEN_KEY, tokenKeyForClass } = require("../extension");

function createMockVscode({ infoMessageChoice = "Ignorar (Registrar Evasão)" } = {}) {
  const executedCommands = [];
  const messages = [];
  const statusBarItem = {
    text: "",
    command: "",
    shown: false,
    show() {
      this.shown = true;
    },
  };

  return {
    executedCommands,
    messages,
    statusBarItem,
    StatusBarAlignment: { Right: 2 },
    workspace: {
      getConfiguration() {
        return {
          get(key, defVal) {
            return defVal;
          },
        };
      },
    },
    window: {
      createStatusBarItem() {
        return statusBarItem;
      },
      async showInformationMessage(msg, ...actions) {
        messages.push({ msg, actions });
        return infoMessageChoice;
      },
    },
    commands: {
      async executeCommand(cmd) {
        executedCommands.push(cmd);
      },
    },
  };
}

test("BackendClient comunica corretamente com /analyze-diff e /evasion", async () => {
  const calls = [];
  const fakeFetch = async (url, opts) => {
    calls.push({ url, method: opts.method, body: opts.body ? JSON.parse(opts.body) : null });
    return {
      ok: true,
      async json() {
        if (url.endsWith("/analyze-diff")) {
          return { is_vital_change: true, primary_category: "pattern_singleton" };
        }
        return { event_id: 42, status: "evasion_recorded" };
      },
    };
  };

  const client = new BackendClient("http://127.0.0.1:8765", fakeFetch);
  const diff = await client.analyzeDiff({
    filePath: "db.py",
    beforeCode: "",
    afterCode: "class Database:\n    _instance = None\n",
  });
  assert.equal(diff.is_vital_change, true);
  assert.equal(diff.primary_category, "pattern_singleton");

  const ev = await client.recordEvasion({
    studentId: "aluno_1",
    language: "python",
    structuralCategory: "pattern_singleton",
    complexityDelta: 2,
  });
  assert.equal(ev.event_id, 42);
  assert.equal(calls.length, 2);
});

test("RastroCognitivoController emite alerta não-intrusivo e registra evasão se ignorado", async () => {
  const mockVscode = createMockVscode({ infoMessageChoice: "Ignorar (Registrar Evasão)" });
  let evasionCalled = false;

  const mockClient = {
    async analyzeDiff() {
      return {
        is_vital_change: true,
        language: "python",
        primary_category: "pattern_singleton",
        complexity_delta: 2,
        ast_summary: "Arquivo=db.py | Padroes=Singleton",
        ast_vocabulary: ["Database", "Singleton"],
        reflective_question: "Por que Singleton?",
      };
    },
    async recordEvasion() {
      evasionCalled = true;
      return { event_id: 7, status: "evasion_recorded" };
    },
  };

  const controller = new RastroCognitivoController(mockVscode, mockClient);
  controller.initStatusBar({ subscriptions: [] });

  const doc = { fileName: "db.py", getText: () => "class Database:\n    _instance = None\n" };
  await controller.handleDocumentSaved(doc);

  assert.equal(evasionCalled, true);
  assert.equal(mockVscode.messages.length, 1);
  assert.match(mockVscode.statusBarItem.text, /Evasão registrada/);
});

test("RastroCognitivoController avalia justificativa em background sem travar IDE", async () => {
  const mockVscode = createMockVscode({ infoMessageChoice: "Gravar Explicação (Voz)" });
  const mockClient = {
    async analyzeDiff() {
      return {
        is_vital_change: true,
        language: "python",
        primary_category: "pattern_singleton",
        complexity_delta: 2,
        ast_summary: "Arquivo=db.py | Padroes=Singleton",
        ast_vocabulary: ["Database", "Singleton"],
        reflective_question: "Explique Singleton.",
      };
    },
    async submitEvaluation() {
      return { job_id: "job-123", status: "queued" };
    },
    async pollJobUntilDone() {
      return {
        job_id: "job-123",
        status: "completed",
        evaluation: {
          verdict: "Passar",
          overall_score: 92,
          feedback: "Compreensão validada.",
        },
      };
    },
  };

  const controller = new RastroCognitivoController(mockVscode, mockClient);
  controller.initStatusBar({ subscriptions: [] });
  await controller.handleDocumentSaved({ fileName: "db.py", getText: () => "class Database:\n    pass" });

  assert.deepEqual(mockVscode.executedCommands, ["rastroCognitivo.openVoicePanel"]);
  const result = await controller.submitJustificationInBackground({
    text: "Usei Singleton para manter conexão única.",
  });
  assert.equal(result.evaluation.verdict, "Passar");
  assert.match(mockVscode.statusBarItem.text, /Compreensão Validada/);
});

test("RastroCognitivoController grava via microfone nativo no backend local sem usar getUserMedia", async () => {
  const mockVscode = createMockVscode({ infoMessageChoice: "Gravar Explicação (Voz)" });
  let started = false;
  let stopped = false;

  const mockClient = {
    async analyzeDiff() {
      return {
        is_vital_change: true,
        language: "python",
        primary_category: "pattern_singleton",
        complexity_delta: 2,
        ast_summary: "Arquivo=db.py | Padroes=Singleton",
        ast_vocabulary: ["Database", "Singleton"],
        reflective_question: "Explique Singleton.",
      };
    },
    async startRecording() {
      started = true;
      return { status: "recording", is_recording: true };
    },
    async stopRecordingAndEvaluate() {
      stopped = true;
      return { job_id: "job-mic-1", status: "queued" };
    },
    async pollJobUntilDone() {
      return {
        job_id: "job-mic-1",
        status: "completed",
        transcription_preview: "Usei Singleton para conexão única.",
        evaluation: {
          verdict: "Passar",
          overall_score: 95,
          feedback: "Compreensão validada.",
        },
      };
    },
  };

  const controller = new RastroCognitivoController(mockVscode, mockClient);
  controller.initStatusBar({ subscriptions: [] });
  await controller.handleDocumentSaved({ fileName: "db.py", getText: () => "class Database:\n    pass" });

  await controller.startNativeRecording();
  assert.equal(started, true);
  assert.equal(controller.isRecording, true);

  const completed = await controller.stopNativeRecordingAndEvaluate();
  assert.equal(stopped, true);
  assert.equal(completed.evaluation.verdict, "Passar");
  assert.equal(controller.lastResult.verdict, "Passar");
});

test("buildVoiceWebviewHtml gera painel com onboarding Classroom e microfone nativo local", () => {
  const htmlOnboarding = buildVoiceWebviewHtml({
    pendingAlert: {
      primary_category: "pattern_singleton",
      reflective_question: "Explique a decisão <Singleton>.",
      ast_summary: "Padroes=Singleton",
    },
  });
  assert.match(htmlOnboarding, /Conectar à Turma/);
  assert.match(htmlOnboarding, /inpJoinCode/);
  assert.match(htmlOnboarding, /LGPD/);
  assert.match(htmlOnboarding, /startRecording/);
  assert.match(htmlOnboarding, /stopRecording/);
  assert.doesNotMatch(htmlOnboarding, /getUserMedia/);
  assert.match(htmlOnboarding, /Ignorar Alerta/);
  assert.match(htmlOnboarding, /&lt;Singleton&gt;/);

  const htmlConnected = buildVoiceWebviewHtml({
    enrollment: {
      studentName: "Ana Silva",
      studentEmail: "ana@ufrpe.br",
      className: "IA for Good 2026.2",
      joinCode: "RC-7K9M-42",
    },
    lastResult: {
      verdict: "Barrar",
      overall_score: 0,
      feedback: "Justificativa recusada.",
      transcription: "não tô afim de falar",
    },
    pendingSyncCount: 2,
  });
  assert.match(htmlConnected, /IA for Good 2026\.2/);
  assert.match(htmlConnected, /RC-7K9M-42/);
  assert.match(htmlConnected, /Sincronizar \(2\)/);
  assert.match(htmlConnected, /\(0\/100\)/);
});

test("CloudClient bloqueia campos LGPD e OfflineSyncQueue retenta após queda de rede", async () => {
  assert.throws(() => assertSafeCloudEvent({ source_code: "secret" }), /LGPD/);
  assert.throws(() => assertSafeCloudEvent({ transcription_text: "fala crua" }), /LGPD/);

  let shouldFail = true;
  const receivedBatches = [];
  const fakeFetch = async (url, opts) => {
    if (shouldFail) {
      throw new Error("Sem internet");
    }
    receivedBatches.push({ url, headers: opts.headers, body: JSON.parse(opts.body) });
    return {
      ok: true,
      status: 202,
      async text() {
        return JSON.stringify({ inserted: 1, duplicates_ignored: 0 });
      },
    };
  };

  const cloud = new CloudClient("https://rastro-cognitivo-web-production.up.railway.app", fakeFetch);
  const storeMap = new Map();
  const stateStore = {
    get: (k, d) => (storeMap.has(k) ? storeMap.get(k) : d),
    update: async (k, v) => storeMap.set(k, v),
  };
  const queue = new OfflineSyncQueue(stateStore);

  await queue.enqueue({ event_type: "evasion", verdict: "Evasao", structural_category: "new_class" });
  assert.equal(queue.count(), 1);

  // Sem internet: mantém na fila
  await assert.rejects(() => queue.flush(cloud, "rce_token_teste"), /Sem internet/);
  assert.equal(queue.count(), 1);

  // Internet voltou: drena fila
  shouldFail = false;
  const res = await queue.flush(cloud, "rce_token_teste");
  assert.equal(res.flushed, 1);
  assert.equal(queue.count(), 0);
  assert.equal(receivedBatches[0].headers["X-Extension-Token"], "rce_token_teste");
});

test("RastroCognitivoController faz onboarding Classroom, salva token em secrets e sincroniza métricas sem vazar transcrição", async () => {
  const mockVscode = createMockVscode({ infoMessageChoice: "Gravar Explicação (Voz)" });
  const sentToCloud = [];

  const mockCloudClient = {
    async enroll(payload) {
      assert.equal(payload.joinCode, "RC-7K9M-42");
      return {
        enrollment_id: "enr-1",
        student: { id: "stu-1", name: payload.name, email: payload.email },
        class: { id: "cls-1", name: "IA for Good 2026.2", discipline: "Computação", join_code: "RC-7K9M-42" },
        extension_token: "rce_super_secret_token",
      };
    },
    async sendEventsBatch(token, events) {
      assert.equal(token, "rce_super_secret_token");
      sentToCloud.push(...events);
      return { inserted: events.length, duplicates_ignored: 0 };
    },
    async getStudentStats(token) {
      assert.equal(token, "rce_super_secret_token");
      return { pass_rate: 1.0, evasion_rate: 0.0, total_alerts: 1, average_scores: { overall: 95 } };
    },
  };

  const mockLocalClient = {
    async analyzeDiff() {
      return {
        is_vital_change: true,
        language: "python",
        primary_category: "pattern_singleton",
        complexity_delta: 2,
        ast_summary: "Arquivo=db.py | Padroes=Singleton",
        ast_vocabulary: ["Database", "Singleton"],
        reflective_question: "Explique Singleton.",
      };
    },
    async submitEvaluation() {
      return { job_id: "job-cloud-1", status: "queued" };
    },
    async pollJobUntilDone() {
      return {
        job_id: "job-cloud-1",
        status: "completed",
        transcription_preview: "FRASE PRIVADA DO ALUNO QUE NAO PODE IR PRA NUVEM",
        latency_whisper_s: 6.1,
        latency_llm_s: 3.2,
        latency_total_s: 9.3,
        evaluation: {
          verdict: "Passar",
          reason_code: "OK",
          overall_score: 95,
          scores: { alinhamento_ast: 100, causalidade_tecnica: 95, coerencia_semantica: 90, sinal_fluidez: 88 },
          knowledge_gaps: [],
          engine_used: "ollama:qwen2.5-coder:1.5b",
          feedback: "Compreensão validada.",
        },
      };
    },
  };

  const controller = new RastroCognitivoController(mockVscode, mockLocalClient, {
    cloudClient: mockCloudClient,
  });
  controller.initStatusBar({ subscriptions: [] });

  await controller.enrollInClassroom({
    name: "Ana Silva",
    email: "ana@ufrpe.br",
    joinCode: "RC-7K9M-42",
    tcleAccepted: true,
  });

  assert.equal(await controller.secrets.get(SECRET_TOKEN_KEY), "rce_super_secret_token");
  assert.equal(controller.getEnrollment().joinCode, "RC-7K9M-42");

  await controller.handleDocumentSaved({ fileName: "db.py", getText: () => "class Database:\n    pass" });
  await controller.submitJustificationInBackground({ text: "Usei Singleton." });

  assert.equal(sentToCloud.length, 1);
  assert.equal(sentToCloud[0].verdict, "Passar");
  assert.equal(sentToCloud[0].score_overall, 95);
  assert.equal(JSON.stringify(sentToCloud).includes("FRASE PRIVADA"), false);

  const stats = await controller.refreshStudentStatsFromCloud();
  assert.equal(stats.pass_rate, 1.0);
});

test("EngineManager inicia binário standalone com porta dinâmica, X-Local-Token e valida SHA-256", async () => {
  let healthCalls = 0;
  let spawned = null;
  let killed = false;
  const stdoutListeners = [];

  const fakeFetch = async (url) => {
    healthCalls += 1;
    // 1ª chamada: backendUrl offline; 2ª chamada após RASTRO_READY na porta 54321: online!
    return { ok: String(url).includes(":54321") && healthCalls >= 2 };
  };

  const fakeSpawn = (cmd, args, opts) => {
    spawned = { cmd, args, opts };
    setTimeout(() => {
      for (const fn of stdoutListeners) {
        fn(Buffer.from('RASTRO_READY {"host":"127.0.0.1","port":54321,"pid":999}\n'));
      }
    }, 5);
    return {
      stdout: {
        on(ev, fn) {
          if (ev === "data") stdoutListeners.push(fn);
        },
      },
      kill() {
        killed = true;
      },
    };
  };

  const mgr = new EngineManager({
    backendUrl: "http://127.0.0.1:8765",
    globalStoragePath: "C:\\Users\\aluno\\AppData\\rastro",
    fetchImpl: fakeFetch,
    spawnImpl: fakeSpawn,
    existsSyncImpl: (p) => String(p).endsWith("rastro-engine.exe"),
    platformName: "win32",
    archName: "x64",
  });

  const res = await mgr.ensureRunning(
    { engineBinaryPath: "C:\\tools\\rastro-engine.exe" },
    { startupTimeoutMs: 2000, pollIntervalMs: 15 }
  );
  assert.equal(res.started, true);
  assert.equal(res.healthy, true);
  assert.equal(res.mode, "standalone_binary");
  assert.equal(res.baseUrl, "http://127.0.0.1:54321");
  assert.ok(res.localToken && res.localToken.length >= 32);
  assert.equal(spawned.opts.env.RASTRO_LOCAL_TOKEN, res.localToken);
  assert.ok(spawned.args.includes("--port") && spawned.args.includes("0"));
  assert.ok(spawned.args.includes("--data-dir"));
  assert.equal(spawned.opts.windowsHide, true);

  // Valida que download rejeita SHA-256 adulterado
  const tamperedMgr = new EngineManager({
    globalStoragePath: "C:\\tmp\\rastro-sha-test",
    platformName: "win32",
    archName: "x64",
    manifest: {
      engineVersion: "2.0.0",
      releaseBaseUrl: "https://example.test/releases",
      assets: {
        "win32-x64": {
          filename: "rastro-engine-2.0.0-win32-x64.zip",
          binaryRelPath: "rastro-engine/rastro-engine.exe",
          sha256: sha256Buffer(Buffer.from("conteudo-legitimo")),
        },
      },
    },
    fetchImpl: async () => ({
      ok: true,
      status: 200,
      async arrayBuffer() {
        return Buffer.from("conteudo-ADULTERADO");
      },
    }),
  });
  await assert.rejects(() => tamperedMgr.downloadAndInstallEngine({}), /SHA-256/);

  mgr.stop();
  assert.equal(killed, true);
});

test("BackendClient envia X-Local-Token quando configurado", async () => {
  let capturedHeaders = null;
  const client = new BackendClient(
    "http://127.0.0.1:54321",
    async (_url, opts) => {
      capturedHeaders = opts.headers;
      return { ok: true, async json() { return { status: "ok" }; } };
    },
    "meu-token-efemero"
  );
  await client.health();
  assert.equal(capturedHeaders["X-Local-Token"], "meu-token-efemero");
});

test("Multi-salas: conecta 2 salas, alterna sem redigitar código, isola tokens/fila e desconecta uma sala", async () => {
  const mockVscode = createMockVscode({ infoMessageChoice: "Gravar Explicação (Voz)" });
  const enrollCalls = [];
  const batchesByToken = [];

  const mockCloudClient = {
    async enroll(payload) {
      enrollCalls.push(payload.joinCode);
      if (payload.joinCode === "RC-SALA-A1") {
        return {
          enrollment_id: "enr-a",
          student: { id: "stu-1", name: payload.name, email: payload.email },
          class: { id: "cls-a", name: "Algoritmos 2026.2", discipline: "CC", join_code: "RC-SALA-A1" },
          extension_token: "token-sala-A",
        };
      }
      return {
        enrollment_id: "enr-b",
        student: { id: "stu-1", name: payload.name, email: payload.email },
        class: { id: "cls-b", name: "Engenharia de Software", discipline: "ES", join_code: "RC-SALA-B2" },
        extension_token: "token-sala-B",
      };
    },
    async sendEventsBatch(token, events) {
      batchesByToken.push({ token, events });
      return { inserted: events.length, duplicates_ignored: 0 };
    },
    async getStudentStats(token, classId) {
      return {
        pass_rate: token === "token-sala-A" ? 0.9 : 0.5,
        evasion_rate: 0.1,
        total_alerts: 2,
        average_scores: { overall: token === "token-sala-A" ? 91 : 60 },
        timeline: [
          {
            timestamp: "2026-12-09T10:00:00Z",
            event_type: "evaluated",
            language: "python",
            structural_category: classId === "cls-a" ? "pattern_singleton" : "new_class",
            verdict: "Passar",
            score_overall: 92,
          },
        ],
      };
    },
  };

  const mockLocalClient = {
    async analyzeDiff() {
      return {
        is_vital_change: true,
        language: "python",
        primary_category: "new_class",
        complexity_delta: 3,
        ast_summary: "Class=OrderService",
        ast_vocabulary: ["OrderService"],
        reflective_question: "Explique OrderService.",
      };
    },
    async recordEvasion() {
      return { event_id: 99, status: "evasion_recorded" };
    },
  };

  const controller = new RastroCognitivoController(mockVscode, mockLocalClient, {
    cloudClient: mockCloudClient,
  });
  controller.initStatusBar({ subscriptions: [] });

  // Conecta na Sala A e depois na Sala B
  await controller.enrollInClassroom({
    name: "Ana Silva",
    email: "ana@ufrpe.br",
    joinCode: "RC-SALA-A1",
    tcleAccepted: true,
  });
  await controller.enrollInClassroom({
    name: "Ana Silva",
    email: "ana@ufrpe.br",
    joinCode: "RC-SALA-B2",
    tcleAccepted: true,
  });

  assert.equal(controller.getEnrollments().length, 2);
  assert.equal(controller.getActiveClassId(), "cls-b");
  assert.equal(await controller.secrets.get(tokenKeyForClass("cls-a")), "token-sala-A");
  assert.equal(await controller.secrets.get(tokenKeyForClass("cls-b")), "token-sala-B");

  // Troca para Sala A SEM chamar enroll novamente (sem pedir código!)
  const enrollCountBeforeSwitch = enrollCalls.length;
  await controller.switchActiveClassroom("cls-a");
  assert.equal(enrollCalls.length, enrollCountBeforeSwitch);
  assert.equal(controller.getActiveClassId(), "cls-a");
  assert.equal(controller.getEnrollment().joinCode, "RC-SALA-A1");

  // Evento gerado na Sala A deve usar token-sala-A e não vazar _classId
  await controller.handleDocumentSaved({ fileName: "order.py", getText: () => "class OrderService:\n    pass" });
  await controller.registerEvasion();
  assert.equal(batchesByToken.length, 1);
  assert.equal(batchesByToken[0].token, "token-sala-A");
  assert.equal("_classId" in batchesByToken[0].events[0], false);

  // Histórico da Sala A agora tem tanto a evasão local quanto o item vindo da nuvem (somente leitura)
  const historyA = controller.getCombinedHistory("cls-a");
  assert.equal(historyA.length, 2);
  assert.equal(historyA.every((item) => item.read_only === true), true);

  // Desconectar Sala A alterna automaticamente para Sala B
  await controller.disconnectClassroom("cls-a");
  assert.equal(controller.getEnrollments().length, 1);
  assert.equal(controller.getActiveClassId(), "cls-b");
});

test("Histórico na Webview é estritamente somente leitura e apenas o alerta atual pode ser justificado", async () => {
  const htmlWithHistory = buildVoiceWebviewHtml({
    enrollment: {
      classId: "cls-a",
      studentName: "Ana Silva",
      studentEmail: "ana@ufrpe.br",
      className: "Algoritmos 2026.2",
      joinCode: "RC-SALA-A1",
    },
    enrollments: [
      {
        classId: "cls-a",
        studentName: "Ana Silva",
        studentEmail: "ana@ufrpe.br",
        className: "Algoritmos 2026.2",
        joinCode: "RC-SALA-A1",
      },
      {
        classId: "cls-b",
        studentName: "Ana Silva",
        studentEmail: "ana@ufrpe.br",
        className: "Engenharia de Software",
        joinCode: "RC-SALA-B2",
      },
    ],
    activeClassId: "cls-a",
    pendingAlert: null,
    historyItems: [
      {
        id: "h1",
        timestamp: "2026-12-09T14:20:00Z",
        event_type: "evaluated",
        language: "python",
        structural_category: "pattern_singleton",
        verdict: "Passar",
        score_overall: 94,
        feedback: "Boa explicação causal.",
      },
      {
        id: "h2",
        timestamp: "2026-12-09T14:10:00Z",
        event_type: "evasion",
        language: "python",
        structural_category: "new_class",
        verdict: "Evasao",
        score_overall: 0,
        feedback: "Alerta ignorado (evasão registrada).",
      },
    ],
  });

  // Seletor de múltiplas salas presente
  assert.match(htmlWithHistory, /selActiveClass/);
  assert.match(htmlWithHistory, /RC-SALA-A1/);
  assert.match(htmlWithHistory, /RC-SALA-B2/);
  // Seção de histórico somente leitura com itens e sem botões de justificar no histórico
  assert.match(htmlWithHistory, /Somente Leitura/);
  assert.match(htmlWithHistory, /Apenas o <strong>alerta atual<\/strong> acima pode ser justificado/);
  assert.match(htmlWithHistory, /94\/100/);
  assert.match(htmlWithHistory, /0\/100/);
  assert.match(htmlWithHistory, /data-readonly="true"/);
  // Sem alerta atual pendente, botões de gravação/texto/evasão ficam desabilitados
  assert.match(htmlWithHistory, /id="btnRecord"[^>]*disabled/);
  assert.match(htmlWithHistory, /id="btnSendText"[^>]*disabled/);
  assert.match(htmlWithHistory, /id="btnIgnore"[^>]*disabled/);

  // Controlador recusa justificar quando não existe alerta atual (pendingAlert == null)
  const controller = new RastroCognitivoController(createMockVscode());
  await assert.rejects(() => controller.submitJustificationInBackground({ text: "Tentativa antiga" }), /pendente/);
  await assert.rejects(() => controller.startNativeRecording(), /pendente/);
});
