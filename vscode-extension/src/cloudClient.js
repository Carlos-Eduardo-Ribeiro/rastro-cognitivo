"use strict";

const crypto = require("crypto");

// Campos proibidos de sair da máquina do aluno (Privacy Guard no cliente — 1ª camada LGPD)
const FORBIDDEN_CLOUD_KEYS = new Set([
  "source_code",
  "before_code",
  "after_code",
  "code_diff",
  "full_code",
  "raw_audio",
  "audio_bytes",
  "audio_base64",
  "transcription_text",
  "transcription_preview",
  "raw_transcription",
]);

function assertSafeCloudEvent(event) {
  if (!event || typeof event !== "object") {
    throw new Error("Evento de telemetria inválido.");
  }
  for (const key of Object.keys(event)) {
    if (FORBIDDEN_CLOUD_KEYS.has(String(key).toLowerCase())) {
      throw new Error(
        `Bloqueio LGPD local: o campo '${key}' nunca pode ser enviado para a nuvem.`
      );
    }
  }
}

function generateClientEventId() {
  if (typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `evt-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

/**
 * Cliente HTTP para a API Cloud do Rastro Cognitivo no Railway.
 * Envia exclusivamente matrícula (Nome, E-mail, Código da Turma, TCLE) e métricas sanitizadas.
 */
class CloudClient {
  constructor(
    baseUrl = "https://rastro-cognitivo-web-production.up.railway.app",
    fetchImpl = globalThis.fetch
  ) {
    this.baseUrl = String(baseUrl).replace(/\/+$/, "");
    this.fetchImpl = fetchImpl;
  }

  async _request(path, options = {}) {
    const url = `${this.baseUrl}${path}`;
    const response = await this.fetchImpl(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const text = await response.text();
    let parsed = {};
    try {
      parsed = text ? JSON.parse(text) : {};
    } catch {
      parsed = { raw: text };
    }
    if (!response.ok) {
      const detail = parsed.error || text || `HTTP ${response.status}`;
      throw new Error(`Nuvem (${response.status}): ${detail}`);
    }
    return parsed;
  }

  async health() {
    return this._request("/health", { method: "GET" });
  }

  async enroll({ name, email, joinCode, tcleAccepted, password = null }) {
    return this._request("/api/v1/extension/enroll", {
      method: "POST",
      body: JSON.stringify({
        name,
        email,
        join_code: joinCode,
        tcle_accepted: Boolean(tcleAccepted),
        password: password || undefined,
      }),
    });
  }

  async sendEventsBatch(extensionToken, events) {
    if (!extensionToken) {
      throw new Error("Token da extensão ausente. Conecte-se a uma turma primeiro.");
    }
    if (!Array.isArray(events) || events.length === 0) {
      return { inserted: 0, duplicates_ignored: 0 };
    }
    for (const ev of events) {
      assertSafeCloudEvent(ev);
    }
    return this._request("/api/v1/events", {
      method: "POST",
      headers: { "X-Extension-Token": extensionToken },
      body: JSON.stringify({ events }),
    });
  }

  async getStudentStats(extensionToken, classId = null) {
    if (!extensionToken) {
      throw new Error("Token da extensão ausente.");
    }
    const qs = classId ? `?class_id=${encodeURIComponent(String(classId))}` : "";
    return this._request(`/api/v1/student/me/stats${qs}`, {
      method: "GET",
      headers: { "X-Extension-Token": extensionToken },
    });
  }
}

/**
 * Fila offline persistente (usa globalState do VS Code ou storage em memória nos testes).
 * Suporta múltiplas salas conectadas sem misturar eventos entre turmas.
 */
class OfflineSyncQueue {
  constructor(stateStore, storageKey = "rastroCognitivo.pendingCloudEvents") {
    this.stateStore = stateStore;
    this.storageKey = storageKey;
  }

  _allRaw() {
    const raw = this.stateStore.get(this.storageKey, []);
    return Array.isArray(raw) ? [...raw] : [];
  }

  list(classId = null) {
    const items = this._allRaw();
    if (!classId) {
      return items;
    }
    return items.filter((item) => !item._classId || item._classId === classId);
  }

  count(classId = null) {
    return this.list(classId).length;
  }

  async enqueue(event, classId = null) {
    assertSafeCloudEvent(event);
    const enriched = {
      client_event_id: event.client_event_id || generateClientEventId(),
      timestamp: event.timestamp || new Date().toISOString(),
      ...event,
    };
    if (classId) {
      enriched._classId = String(classId);
    }
    const items = this._allRaw();
    items.push(enriched);
    await this.stateStore.update(this.storageKey, items);
    return enriched;
  }

  async flush(cloudClient, extensionToken, classId = null) {
    const targetItems = this.list(classId);
    if (targetItems.length === 0) {
      return { flushed: 0, remaining: this.count(classId), skipped: false };
    }
    if (!extensionToken) {
      return { flushed: 0, remaining: targetItems.length, skipped: true };
    }
    // Remove metadado interno _classId antes do envio à API Cloud
    const payload = targetItems.map((item) => {
      const copy = { ...item };
      delete copy._classId;
      return copy;
    });
    const res = await cloudClient.sendEventsBatch(extensionToken, payload);
    const flushedIds = new Set(targetItems.map((item) => item.client_event_id));
    const remainingAll = this._allRaw().filter((item) => !flushedIds.has(item.client_event_id));
    await this.stateStore.update(this.storageKey, remainingAll);
    return {
      flushed: targetItems.length,
      remaining: this.count(classId),
      skipped: false,
      inserted: res.inserted || 0,
      duplicates_ignored: res.duplicates_ignored || 0,
    };
  }
}

module.exports = {
  CloudClient,
  OfflineSyncQueue,
  assertSafeCloudEvent,
  generateClientEventId,
};
