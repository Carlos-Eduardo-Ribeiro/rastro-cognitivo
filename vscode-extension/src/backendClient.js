"use strict";

/**
 * Cliente HTTP local para comunicação entre a extensão VS Code e o motor Edge AI
 * rodando em 127.0.0.1. Usa token efêmero de sessão (X-Local-Token) para impedir
 * acesso de páginas externas ou processos não autorizados.
 */
class BackendClient {
  constructor(
    baseUrl = "http://127.0.0.1:8765",
    fetchImpl = globalThis.fetch,
    localToken = ""
  ) {
    this.baseUrl = String(baseUrl).replace(/\/+$/, "");
    this.fetchImpl = fetchImpl;
    this.localToken = String(localToken || "");
  }

  setConnection({ baseUrl = null, localToken = null } = {}) {
    if (baseUrl) {
      this.baseUrl = String(baseUrl).replace(/\/+$/, "");
    }
    if (localToken !== null && localToken !== undefined) {
      this.localToken = String(localToken);
    }
  }

  async _request(path, options = {}) {
    const url = `${this.baseUrl}${path}`;
    const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    if (this.localToken) {
      headers["X-Local-Token"] = this.localToken;
    }
    const response = await this.fetchImpl(url, {
      ...options,
      headers,
    });
    if (!response.ok) {
      const errText = await response.text();
      throw new Error(`HTTP ${response.status} em ${path}: ${errText}`);
    }
    return response.json();
  }

  async health() {
    return this._request("/health", { method: "GET" });
  }

  async bootstrapModels({ downloadGguf = true } = {}) {
    return this._request("/bootstrap", {
      method: "POST",
      body: JSON.stringify({ download_gguf: Boolean(downloadGguf) }),
    });
  }

  async analyzeDiff({ filePath, beforeCode, afterCode }) {
    return this._request("/analyze-diff", {
      method: "POST",
      body: JSON.stringify({
        file_path: filePath,
        before_code: beforeCode,
        after_code: afterCode,
      }),
    });
  }

  async startRecording() {
    return this._request("/audio/start", { method: "POST" });
  }

  async cancelRecording() {
    return this._request("/audio/cancel", { method: "POST" });
  }

  async stopRecordingAndEvaluate({
    studentId,
    language,
    structuralCategory,
    astSummary,
    complexityDelta = 0,
    astVocabulary = [],
  }) {
    return this._request("/audio/stop-and-evaluate", {
      method: "POST",
      body: JSON.stringify({
        student_id: studentId,
        language,
        structural_category: structuralCategory,
        ast_summary: astSummary,
        complexity_delta: complexityDelta,
        ast_vocabulary: astVocabulary,
      }),
    });
  }

  async submitEvaluation({
    studentId,
    language,
    structuralCategory,
    astSummary,
    complexityDelta = 0,
    astVocabulary = [],
    audioBase64 = null,
    transcriptionText = null,
  }) {
    return this._request("/evaluate", {
      method: "POST",
      body: JSON.stringify({
        student_id: studentId,
        language,
        structural_category: structuralCategory,
        ast_summary: astSummary,
        complexity_delta: complexityDelta,
        ast_vocabulary: astVocabulary,
        audio_base64: audioBase64,
        transcription_text: transcriptionText,
      }),
    });
  }

  async getJob(jobId) {
    return this._request(`/jobs/${encodeURIComponent(jobId)}`, { method: "GET" });
  }

  async pollJobUntilDone(jobId, { intervalMs = 500, maxAttempts = 240, onProgress = null } = {}) {
    for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
      const job = await this.getJob(jobId);
      if (job.status === "completed" || job.status === "failed") {
        return job;
      }
      if (typeof onProgress === "function") {
        onProgress(job, attempt);
      }
      await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
    throw new Error(`Timeout aguardando conclusão do job ${jobId} em background.`);
  }

  async recordEvasion({ studentId, language, structuralCategory, complexityDelta = 0 }) {
    return this._request("/evasion", {
      method: "POST",
      body: JSON.stringify({
        student_id: studentId,
        language,
        structural_category: structuralCategory,
        complexity_delta: complexityDelta,
      }),
    });
  }

  async getStudentReport(studentId) {
    return this._request(`/metrics/student/${encodeURIComponent(studentId)}`, {
      method: "GET",
    });
  }
}

module.exports = { BackendClient };
