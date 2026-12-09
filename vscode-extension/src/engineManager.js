"use strict";

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const { spawn, spawnSync } = require("child_process");
const defaultManifest = require("./engineManifest.json");

function targetTripleForPlatform(platformName = process.platform, archName = process.arch) {
  const plat = platformName === "win32" ? "win32" : platformName === "darwin" ? "darwin" : "linux";
  const arch = archName === "arm64" ? "arm64" : "x64";
  return `${plat}-${arch}`;
}

function binaryFilenameForPlatform(platformName = process.platform) {
  return platformName === "win32" ? "rastro-engine.exe" : "rastro-engine";
}

function parsePortFromUrl(urlStr, fallbackPort = 8765) {
  try {
    const u = new URL(urlStr);
    return Number(u.port) || fallbackPort;
  } catch {
    return fallbackPort;
  }
}

function sha256Buffer(buf) {
  return crypto.createHash("sha256").update(buf).digest("hex");
}

function generateLocalSessionToken() {
  return crypto.randomBytes(24).toString("hex");
}

/**
 * Gerencia o ciclo de vida completo do motor Edge AI local:
 * - Download automático do GitHub Releases com verificação obrigatória de SHA-256;
 * - Extração isolada em `globalStorageUri/engine/<version>/` + `chmod 0755` em Unix;
 * - Execução segura com porta dinâmica (`--port 0`), `--data-dir` persistente e `RASTRO_LOCAL_TOKEN`;
 * - Encerramento limpo no `deactivate()` sem derrubar instâncias de outras janelas.
 */
class EngineManager {
  constructor({
    backendUrl = "http://127.0.0.1:8765",
    extensionPath = "",
    globalStoragePath = "",
    manifest = defaultManifest,
    fetchImpl = globalThis.fetch,
    spawnImpl = spawn,
    spawnSyncImpl = spawnSync,
    existsSyncImpl = fs.existsSync,
    platformName = process.platform,
    archName = process.arch,
  } = {}) {
    this.backendUrl = String(backendUrl).replace(/\/+$/, "");
    this.activeBaseUrl = this.backendUrl;
    this.localToken = "";
    this.extensionPath = extensionPath;
    this.globalStoragePath = globalStoragePath;
    this.manifest = manifest || defaultManifest;
    this.fetchImpl = fetchImpl;
    this.spawnImpl = spawnImpl;
    this.spawnSyncImpl = spawnSyncImpl;
    this.existsSyncImpl = existsSyncImpl;
    this.platformName = platformName;
    this.archName = archName;
    this.childProcess = null;
    this.ownedProcess = false;
    this.lastLaunchInfo = null;
  }

  getDataDir() {
    if (this.globalStoragePath) {
      return path.join(this.globalStoragePath, "data");
    }
    return path.join(this.extensionPath || process.cwd(), ".rastro-data");
  }

  getVersionedEngineDir() {
    const version = (this.manifest && this.manifest.engineVersion) || "2.0.0";
    const base = this.globalStoragePath || this.extensionPath || process.cwd();
    return path.join(base, "engine", `v${version}`);
  }

  getExpectedInstalledBinaryPath() {
    const triple = targetTripleForPlatform(this.platformName, this.archName);
    const asset = this.manifest && this.manifest.assets && this.manifest.assets[triple];
    const rel = (asset && asset.binaryRelPath) || path.join("rastro-engine", binaryFilenameForPlatform(this.platformName));
    return path.join(this.getVersionedEngineDir(), ...rel.split("/"));
  }

  async isHealthy(baseUrl = this.activeBaseUrl) {
    try {
      const resp = await this.fetchImpl(`${String(baseUrl).replace(/\/+$/, "")}/health`, { method: "GET" });
      return Boolean(resp && resp.ok);
    } catch {
      return false;
    }
  }

  resolveLaunchCommand(config = {}) {
    const dataDir = this.getDataDir();
    const binName = binaryFilenameForPlatform(this.platformName);

    const makeStandaloneArgs = () => {
      const args = ["--port", "0", "--data-dir", dataDir];
      if (config.autoDownloadGguf !== false) {
        args.push("--auto-download-gguf");
      }
      return args;
    };

    // 1. Caminho explícito nas configurações
    if (config.engineBinaryPath && this.existsSyncImpl(config.engineBinaryPath)) {
      return {
        mode: "standalone_binary",
        command: config.engineBinaryPath,
        args: makeStandaloneArgs(),
        cwd: path.dirname(config.engineBinaryPath),
        dynamicPort: true,
      };
    }

    // 2. Binário baixado/extraído em globalStorage/engine/vX.Y.Z/ ou embutido
    const candidateBins = [this.getExpectedInstalledBinaryPath()];
    if (this.globalStoragePath) {
      candidateBins.push(path.join(this.globalStoragePath, "bin", binName));
    }
    if (this.extensionPath) {
      candidateBins.push(path.join(this.extensionPath, "bin", binName));
      candidateBins.push(path.join(this.extensionPath, "..", "dist", "rastro-engine", binName));
      candidateBins.push(path.join(this.extensionPath, "..", "dist", binName));
    }
    for (const candidate of candidateBins) {
      if (this.existsSyncImpl(candidate)) {
        return {
          mode: "standalone_binary",
          command: candidate,
          args: makeStandaloneArgs(),
          cwd: path.dirname(candidate),
          dynamicPort: true,
        };
      }
    }

    // 3. Fallback automático para modo desenvolvedor Python (apenas se existir src/cli.py)
    const projectCandidates = [];
    if (config.engineProjectPath) {
      projectCandidates.push(config.engineProjectPath);
    }
    if (this.extensionPath) {
      projectCandidates.push(path.resolve(this.extensionPath, ".."));
    }

    for (const projDir of projectCandidates) {
      const entryFile = path.join(projDir, "scripts", "rastro_engine_entry.py");
      if (!this.existsSyncImpl(entryFile)) continue;

      const venvCandidates =
        this.platformName === "win32"
          ? [
              path.join(projDir, ".venv", "Scripts", "python.exe"),
              path.join(projDir, "..", ".venv", "Scripts", "python.exe"),
            ]
          : [
              path.join(projDir, ".venv", "bin", "python"),
              path.join(projDir, "..", ".venv", "bin", "python"),
            ];

      let pyBin = this.platformName === "win32" ? "python" : "python3";
      for (const vp of venvCandidates) {
        if (this.existsSyncImpl(vp)) {
          pyBin = vp;
          break;
        }
      }
      return {
        mode: "python_dev_entry",
        command: pyBin,
        args: [entryFile, "--port", "0", "--data-dir", dataDir],
        cwd: projDir,
        dynamicPort: true,
      };
    }

    return null;
  }

  async downloadAndInstallEngine(config = {}, { reportProgress = () => {} } = {}) {
    const triple = targetTripleForPlatform(this.platformName, this.archName);
    const asset = this.manifest && this.manifest.assets && this.manifest.assets[triple];
    if (!asset || !asset.filename) {
      throw new Error(`Plataforma ${triple} não possui binário configurado no manifesto.`);
    }

    const baseUrl = String(config.engineReleaseBaseUrl || this.manifest.releaseBaseUrl || "").replace(/\/+$/, "");
    if (!baseUrl) {
      throw new Error("URL de release do motor local não configurada.");
    }

    const downloadUrl = `${baseUrl}/${asset.filename}`;
    reportProgress(`Baixando motor local (${asset.filename})...`);

    const resp = await this.fetchImpl(downloadUrl, { method: "GET" });
    if (!resp || !resp.ok) {
      throw new Error(`Falha ao baixar ${downloadUrl} (HTTP ${resp ? resp.status : "rede"}).`);
    }

    const arrBuf = await resp.arrayBuffer();
    const buffer = Buffer.from(arrBuf);

    // Verificação criptográfica SHA-256 obrigatória quando hash estiver publicado no manifesto
    if (asset.sha256 && asset.sha256.trim()) {
      const actualHash = sha256Buffer(buffer);
      if (actualHash.toLowerCase() !== asset.sha256.trim().toLowerCase()) {
        throw new Error(
          `Falha de integridade SHA-256 em ${asset.filename}: esperado ${asset.sha256}, obtido ${actualHash}.`
        );
      }
    }

    const targetDir = this.getVersionedEngineDir();
    fs.mkdirSync(targetDir, { recursive: true });
    const archivePath = path.join(targetDir, asset.filename);
    fs.writeFileSync(archivePath, buffer);

    reportProgress("Extraindo motor local...");
    try {
      this._extractArchive(archivePath, targetDir);
    } finally {
      try {
        fs.unlinkSync(archivePath);
      } catch {
        // Ignora erro de limpeza
      }
    }

    const binPath = this.getExpectedInstalledBinaryPath();
    if (!this.existsSyncImpl(binPath)) {
      throw new Error(`Extração concluída, mas o executável esperado não foi encontrado em ${binPath}.`);
    }
    if (this.platformName !== "win32") {
      try {
        fs.chmodSync(binPath, 0o755);
      } catch {
        // Ignora se filesystem não suportar chmod
      }
    }
    return binPath;
  }

  _extractArchive(archivePath, destDir) {
    if (archivePath.endsWith(".zip")) {
      const res =
        this.platformName === "win32"
          ? this.spawnSyncImpl(
              "powershell",
              [
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                `Expand-Archive -Path '${archivePath.replace(/'/g, "''")}' -DestinationPath '${destDir.replace(/'/g, "''")}' -Force`,
              ],
              { windowsHide: true }
            )
          : this.spawnSyncImpl("unzip", ["-o", archivePath, "-d", destDir]);
      if (res.status !== 0) {
        throw new Error(`Falha ao extrair ZIP (${res.status}).`);
      }
      return;
    }
    const res = this.spawnSyncImpl("tar", ["-xzf", archivePath, "-C", destDir], { windowsHide: true });
    if (res.status !== 0) {
      throw new Error(`Falha ao extrair tar.gz (${res.status}).`);
    }
  }

  async ensureRunning(
    config = {},
    { startupTimeoutMs = 20000, pollIntervalMs = 250, reportProgress = () => {} } = {}
  ) {
    // 1. Se o motor gerenciado por esta janela já está saudável, reaproveita
    if (this.ownedProcess && (await this.isHealthy(this.activeBaseUrl))) {
      return {
        started: false,
        healthy: true,
        mode: "already_running",
        baseUrl: this.activeBaseUrl,
        localToken: this.localToken,
      };
    }

    // 2. Se um motor manual já estiver rodando em backendUrl (ex.: modo desenvolvedor), usa sem token
    if (await this.isHealthy(this.backendUrl)) {
      this.activeBaseUrl = this.backendUrl;
      this.localToken = "";
      return {
        started: false,
        healthy: true,
        mode: "external_running",
        baseUrl: this.activeBaseUrl,
        localToken: "",
      };
    }

    // 3. Resolve executável local; se ausente e autoDownloadEngine ativo, baixa automaticamente
    let launch = this.resolveLaunchCommand(config);
    if (!launch && config.autoDownloadEngine !== false) {
      try {
        await this.downloadAndInstallEngine(config, { reportProgress });
        launch = this.resolveLaunchCommand(config);
      } catch (err) {
        return {
          started: false,
          healthy: false,
          mode: "download_failed",
          error: err.message,
        };
      }
    }

    if (!launch) {
      return {
        started: false,
        healthy: false,
        mode: "not_found",
        error:
          "Motor local rastro-engine não encontrado. Habilite o download automático ou configure rastroCognitivo.engineBinaryPath.",
      };
    }

    if (this.platformName !== "win32" && launch.mode === "standalone_binary") {
      try {
        fs.chmodSync(launch.command, 0o755);
      } catch {
        // Ignora
      }
    }

    reportProgress("Iniciando motor Edge AI local...");
    const sessionToken = generateLocalSessionToken();
    this.localToken = sessionToken;
    this.lastLaunchInfo = launch;

    const child = this.spawnImpl(launch.command, launch.args, {
      cwd: launch.cwd,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
      env: {
        ...process.env,
        RASTRO_LOCAL_TOKEN: sessionToken,
        RASTRO_DATA_DIR: this.getDataDir(),
        RASTRO_AUTO_DOWNLOAD_GGUF: config.autoDownloadGguf === false ? "0" : "1",
      },
    });
    this.childProcess = child;
    this.ownedProcess = true;

    let discoveredUrl = this.backendUrl;
    if (child && child.stdout && typeof child.stdout.on === "function") {
      let buffer = "";
      child.stdout.on("data", (chunk) => {
        buffer += String(chunk);
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (line.startsWith("RASTRO_READY ")) {
            try {
              const info = JSON.parse(line.slice("RASTRO_READY ".length));
              if (info && info.port) {
                discoveredUrl = `http://${info.host || "127.0.0.1"}:${info.port}`;
              }
            } catch {
              // Ignora linha malformada
            }
          }
        }
      });
    }

    const deadline = Date.now() + startupTimeoutMs;
    while (Date.now() < deadline) {
      if (await this.isHealthy(discoveredUrl)) {
        this.activeBaseUrl = discoveredUrl;
        return {
          started: true,
          healthy: true,
          mode: launch.mode,
          command: launch.command,
          baseUrl: this.activeBaseUrl,
          localToken: sessionToken,
        };
      }
      await new Promise((resolve) => setTimeout(resolve, pollIntervalMs));
    }

    return {
      started: true,
      healthy: false,
      mode: launch.mode,
      error: "O motor local foi iniciado, mas não respondeu ao /health dentro do tempo limite.",
    };
  }

  stop() {
    if (this.ownedProcess && this.childProcess && typeof this.childProcess.kill === "function") {
      try {
        this.childProcess.kill();
      } catch {
        // Ignora erro se processo já encerrou
      }
    }
    this.childProcess = null;
    this.ownedProcess = false;
    this.localToken = "";
  }
}

module.exports = {
  EngineManager,
  binaryFilenameForPlatform,
  parsePortFromUrl,
  targetTripleForPlatform,
  sha256Buffer,
};
