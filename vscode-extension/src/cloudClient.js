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

  async getStudentStats(extensionToken) {
    if (!extensionToken) {
      throw new Error("Token da extensão ausente.");
    }
    return this._request("/api/v1/student/me/stats", {
      method: "GET",
      headers: { "X-Extension-Token": extensionToken },
    });
  }
}

/**
 * Fila offline persistente (usa globalState do VS Code ou storage em memória nos testes).
 * Garante que nenhum evento de compreensão ou evasão se perca se o aluno ficar sem internet.
 */
class OfflineSyncQueue {
  constructor(stateStore, storageKey = "rastroCognitivo.pendingCloudEvents") {
    this.stateStore = stateStore;
    this.storageKey = storageKey;
  }

  list() {
    const raw = this.stateStore.get(this.storageKey, []);
    return Array.isArray(raw) ? [...raw] : [];
  }

  count() {
    return this.list().length;
  }

  async enqueue(event) {
    assertSafeCloudEvent(event);
    const enriched = {
      client_event_id: event.client_event_id || generateClientEventId(),
      timestamp: event.timestamp || new Date().toISOString(),
      ...event,
    };
    const items = this.list();
    items.push(enriched);
    await this.stateStore.update(this.storageKey, items);
    return enriched;
  }

  async flush(cloudClient, extensionToken) {
    const items = this.list();
    if (items.length === 0) {
      return { flushed: 0, remaining: 0, skipped: false };
    }
    if (!extensionToken) {
      return { flushed: 0, remaining: items.length, skipped: true };
    }
    const res = await cloudClient.sendEventsBatch(extensionToken, items);
    await this.stateStore.update(this.storageKey, []);
    return {
      flushed: items.length,
      remaining: 0,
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
