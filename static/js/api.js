/* Whenyhh.ai API Wrapper (Single-Origin fetch + SSE Streaming + Ephemeral sessionStorage) */
(function (global) {
  "use strict";

  var KEY_STORAGE = "whenyhh_byom_api_key";
  var CFG_STORAGE = "whenyhh_llm_config";
  var TC_STORAGE = "whenyhh_tc_accepted";
  var SESSION_CFG_STORAGE = "whenyhh_session_config";
  var VERBOSE_STORAGE = "whenyhh_verbose_mode";
  var SCENARIO_CFG_MAP_KEY = "whenyhh_scenario_configs_map";
  var DEFAULT_SESSION_CONFIG = {
    user_level: "casual",
    play_mode: "prose",
    rp_id: null,
    sim_enabled: true,
    sim_intensity: 5,
    sim_hold_once: false,
    sim_force_twist: false,
    effort: "medium",
    pov: "second",
    pov_char_id: null,
    pace: 3,
    response_length: "medium",
    language: "id",
    gloss_mode: "off",
    needs_enabled: true,
    rel_axes: "core",
    boundaries: "",
    show_choices: true
  };

  var DEFAULT_CONFIG = {
    provider: "mock",
    base_url: "mock://local",
    model: "whenyhh-mock-v1",
    temperature: 0.7,
    num_ctx: 4096,
    disable_thinking: true,
    max_input_tokens: 2200,
    max_output_tokens: 1024,
    reasoning_budget: 384,
    token_warning_threshold_pct: 85,
    token_threshold_enabled: true,
    enforce_token_limit: true,
    sliding_window_turns: 2,
    max_anchors: 10,
    hardware_profile: "vram_8gb",
    gpu_vram_gb: 8,
    system_ram_gb: 16
  };

  function getApiKey() {
    return sessionStorage.getItem(KEY_STORAGE) || "";
  }

  function setApiKey(val) {
    var trimmed = String(val || "").trim();
    if (trimmed) {
      sessionStorage.setItem(KEY_STORAGE, trimmed);
    } else {
      sessionStorage.removeItem(KEY_STORAGE);
    }
  }

  function hasSavedLLMConfig() {
    return sessionStorage.getItem(CFG_STORAGE) !== null;
  }

  function getLLMConfig() {
    try {
      var raw = sessionStorage.getItem(CFG_STORAGE);
      if (raw) {
        return Object.assign({}, DEFAULT_CONFIG, JSON.parse(raw));
      }
    } catch (_err) {
      /* fallback ke default */
    }
    return Object.assign({}, DEFAULT_CONFIG);
  }

  function setLLMConfig(cfg) {
    var merged = Object.assign({}, DEFAULT_CONFIG, cfg);
    sessionStorage.setItem(CFG_STORAGE, JSON.stringify(merged));
    return merged;
  }

  function getVerboseEnabled() {
    var raw = sessionStorage.getItem(VERBOSE_STORAGE);
    if (raw === null) return true;
    return raw === "1";
  }

  function setVerboseEnabled(flag) {
    sessionStorage.setItem(VERBOSE_STORAGE, flag ? "1" : "0");
    return Boolean(flag);
  }

  function isTcAccepted() {
    return sessionStorage.getItem(TC_STORAGE) === "1";
  }

  function setTcAccepted() {
    sessionStorage.setItem(TC_STORAGE, "1");
  }

  function getSessionConfig() {
    try {
      var raw = sessionStorage.getItem(SESSION_CFG_STORAGE);
      if (raw) {
        return Object.assign({}, DEFAULT_SESSION_CONFIG, JSON.parse(raw));
      }
    } catch (_err) {
      /* fallback ke default */
    }
    return Object.assign({}, DEFAULT_SESSION_CONFIG);
  }

  function _normalizeSessionConfig(rawCfg) {
    var merged = Object.assign({}, DEFAULT_SESSION_CONFIG, rawCfg || {});
    merged.sim_intensity = Math.max(1, Math.min(10, parseInt(merged.sim_intensity, 10) || 5));
    merged.pace = Math.max(1, Math.min(5, parseInt(merged.pace, 10) || 3));
    if (["casual", "power", "developer"].indexOf(merged.user_level) === -1) merged.user_level = "casual";
    if (["prose", "rp", "persona", "tutor"].indexOf(merged.play_mode) === -1) merged.play_mode = "prose";
    if (["low", "medium", "high", "xhigh", "max"].indexOf(merged.effort) === -1) merged.effort = "medium";
    if (["second", "third", "first", "omni"].indexOf(merged.pov) === -1) merged.pov = "second";
    if (["short", "medium", "long"].indexOf(merged.response_length) === -1) merged.response_length = "medium";
    if (["id", "en", "bilingual"].indexOf(merged.language) === -1) merged.language = "id";
    if (["off", "assist", "full"].indexOf(merged.gloss_mode) === -1) merged.gloss_mode = "off";
    if (["core", "extended"].indexOf(merged.rel_axes) === -1) merged.rel_axes = "core";
    merged.needs_enabled = merged.needs_enabled !== false;
    merged.rp_id = merged.rp_id ? String(merged.rp_id).trim() : null;
    merged.pov_char_id = merged.pov_char_id ? String(merged.pov_char_id).trim() : null;
    merged.boundaries = String(merged.boundaries || "").trim().slice(0, 300);
    merged.show_choices = merged.show_choices !== false;
    if (merged.play_mode === "tutor") {
      merged.sim_enabled = false;
    }
    return merged;
  }

  function setSessionConfig(cfg) {
    var current = getSessionConfig();
    var merged = _normalizeSessionConfig(Object.assign({}, current, cfg || {}));
    sessionStorage.setItem(SESSION_CFG_STORAGE, JSON.stringify(merged));
    return merged;
  }

  function _readScenarioConfigMap() {
    try {
      var raw = sessionStorage.getItem(SCENARIO_CFG_MAP_KEY);
      if (raw) return JSON.parse(raw) || {};
    } catch (_err) {}
    return {};
  }

  function getScenarioConfig(scenarioId) {
    var base = getSessionConfig();
    if (!scenarioId) return base;
    var map = _readScenarioConfigMap();
    if (map[scenarioId]) {
      return _normalizeSessionConfig(Object.assign({}, base, map[scenarioId]));
    }
    return base;
  }

  function setScenarioConfig(scenarioId, cfg) {
    var merged = _normalizeSessionConfig(Object.assign({}, getScenarioConfig(scenarioId), cfg || {}));
    if (scenarioId) {
      var map = _readScenarioConfigMap();
      map[scenarioId] = merged;
      sessionStorage.setItem(SCENARIO_CFG_MAP_KEY, JSON.stringify(map));
    }
    return merged;
  }

  function isNetworkFetchError(err) {
    if (!err) return false;
    var msg = String(err.message || "").toLowerCase();
    return err.name === "TypeError" || msg.indexOf("failed to fetch") !== -1 ||
           msg.indexOf("networkerror") !== -1 || msg.indexOf("network") !== -1 ||
           msg.indexOf("load failed") !== -1;
  }

  async function checkHealth() {
    try {
      var ctrl = new AbortController();
      var tm = setTimeout(function () { ctrl.abort(); }, 3500);
      var resp = await fetch("/healthz", { method: "GET", signal: ctrl.signal });
      clearTimeout(tm);
      return resp.ok;
    } catch (_e) {
      return false;
    }
  }

  async function diagnoseNetworkFailure(origErr) {
    var alive = await checkHealth();
    if (!alive) {
      return new Error(
        "Tidak dapat terhubung ke server lokal Whenyhh.ai (127.0.0.1:8000). " +
        "Pastikan terminal uvicorn masih menyala dan tidak sedang restart."
      );
    }
    return new Error(
      "Koneksi aliran data sempat terputus (" + (origErr && origErr.message ? origErr.message : "network error") + "). " +
      "Server Whenyhh.ai masih aktif; silakan kirim ulang atau cek tab terminal LM Studio/Ollama."
    );
  }

  async function requestJson(url, options) {
    var opts = options || {};
    var method = (opts.method || "GET").toUpperCase();
    var headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    var key = getApiKey();
    if (key && opts.attachApiKey) {
      headers["X-LLM-API-Key"] = key;
    }

    var maxAttempts = method === "GET" ? 2 : 1;
    var resp = null;
    for (var attempt = 0; attempt < maxAttempts; attempt++) {
      var controller = null;
      var timeoutHandle = null;
      var signal = opts.signal;
      if (!signal && opts.timeoutMs) {
        controller = new AbortController();
        signal = controller.signal;
        timeoutHandle = setTimeout(function () {
          controller.abort();
        }, opts.timeoutMs);
      }
      try {
        resp = await fetch(url, {
          method: method,
          headers: headers,
          body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
          signal: signal
        });
        if (timeoutHandle) clearTimeout(timeoutHandle);
        break;
      } catch (fetchErr) {
        if (timeoutHandle) clearTimeout(timeoutHandle);
        if (fetchErr && fetchErr.name === "AbortError") {
          throw new Error("Permintaan dibatalkan atau melewati batas waktu respons.");
        }
        if (attempt < maxAttempts - 1 && isNetworkFetchError(fetchErr)) {
          await new Promise(function (r) { setTimeout(r, 350); });
          continue;
        }
        if (isNetworkFetchError(fetchErr)) {
          throw await diagnoseNetworkFailure(fetchErr);
        }
        throw fetchErr;
      }
    }

    var text = await resp.text();
    var data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch (_e) {
      data = { detail: text };
    }
    if (!resp.ok) {
      var msg = (data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : ("HTTP " + resp.status);
      var err = new Error(msg);
      err.status = resp.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  async function executeTurnStream(payload, callbacks, externalSignal) {
    var cbs = callbacks || {};
    var headers = { "Content-Type": "application/json", "Accept": "text/event-stream" };
    var key = getApiKey();
    if (key) {
      headers["X-LLM-API-Key"] = key;
    }

    // Inactivity watchdog: hanya abort bila tidak ada frame/heartbeat sama sekali selama 95 detik
    var internalCtrl = new AbortController();
    var userCancelled = false;
    var timedOut = false;
    if (externalSignal) {
      if (externalSignal.aborted) {
        userCancelled = true;
        internalCtrl.abort();
      } else {
        externalSignal.addEventListener("abort", function () {
          userCancelled = true;
          internalCtrl.abort();
        }, { once: true });
      }
    }

    var unlimitedLocal = Boolean(payload && payload.llm_config && payload.llm_config.enforce_token_limit === false);
    var idleLimitMs = unlimitedLocal ? 180000 : 95000;
    var idleTimer = null;
    function resetIdleWatchdog() {
      if (idleTimer) clearTimeout(idleTimer);
      idleTimer = setTimeout(function () {
        timedOut = true;
        internalCtrl.abort();
      }, idleLimitMs);
    }
    resetIdleWatchdog();

    var resp;
    try {
      resp = await fetch("/api/turns/stream", {
        method: "POST",
        headers: headers,
        body: JSON.stringify(payload),
        signal: internalCtrl.signal
      });
    } catch (fetchErr) {
      if (idleTimer) clearTimeout(idleTimer);
      if (userCancelled) throw new Error("Giliran dibatalkan oleh pengguna.");
      if (timedOut) throw new Error("Server tidak mengirim sinyal selama " + Math.round(idleLimitMs / 1000) + " detik.");
      if (isNetworkFetchError(fetchErr)) {
        throw await diagnoseNetworkFailure(fetchErr);
      }
      throw fetchErr;
    }

    // Fallback mulus ke endpoint non-stream jika /api/turns/stream belum tersedia
    if (resp.status === 404 || resp.status === 405 || !resp.body || typeof resp.body.getReader !== "function") {
      if (idleTimer) clearTimeout(idleTimer);
      return requestJson("/api/turns", { method: "POST", body: payload, attachApiKey: true, signal: externalSignal, timeoutMs: unlimitedLocal ? 300000 : 120000 });
    }

    if (!resp.ok) {
      if (idleTimer) clearTimeout(idleTimer);
      var errTxt = await resp.text();
      var detail = errTxt || ("HTTP " + resp.status);
      try {
        var parsedErr = JSON.parse(errTxt);
        if (parsedErr && parsedErr.detail) {
          detail = typeof parsedErr.detail === "string" ? parsedErr.detail : JSON.stringify(parsedErr.detail);
        }
      } catch (_ignore) {}
      throw new Error(detail);
    }

    var reader = resp.body.getReader();
    var decoder = new TextDecoder("utf-8");
    var buffer = "";
    var finalResult = null;
    var streamError = null;

    function processBlock(block) {
      var lines = block.split("\n");
      var evName = "message";
      var dataLines = [];
      for (var i = 0; i < lines.length; i++) {
        var ln = lines[i];
        if (ln.indexOf("event:") === 0) {
          evName = ln.slice(6).trim();
        } else if (ln.indexOf("data:") === 0) {
          dataLines.push(ln.slice(5).trim());
        }
      }
      if (dataLines.length === 0) return;
      var parsed = null;
      try {
        parsed = JSON.parse(dataLines.join("\n"));
      } catch (_e) {
        if (evName === "done") {
          streamError = new Error("Payload hasil akhir SSE terpotong atau bukan JSON valid.");
        }
        return;
      }

      if (evName === "heartbeat") {
        if (cbs.onHeartbeat) cbs.onHeartbeat(parsed);
      } else if (evName === "stage") {
        if (cbs.onStage) cbs.onStage(parsed);
      } else if (evName === "done") {
        finalResult = parsed;
      } else if (evName === "error") {
        streamError = new Error((parsed && parsed.message) || "Galat aliran SSE dari server.");
      }
    }

    try {
      while (true) {
        var chunk = await reader.read();
        if (chunk.done) break;
        resetIdleWatchdog();
        buffer += decoder.decode(chunk.value, { stream: true }).replace(/\r\n/g, "\n");
        var sepIdx;
        while ((sepIdx = buffer.indexOf("\n\n")) !== -1) {
          var block = buffer.slice(0, sepIdx);
          buffer = buffer.slice(sepIdx + 2);
          if (block.trim()) processBlock(block);
        }
      }
      // Bilas sisa byte UTF-8 multi-byte dari decoder sebelum memproses blok terakhir
      buffer += decoder.decode().replace(/\r\n/g, "\n");
      var remSep;
      while ((remSep = buffer.indexOf("\n\n")) !== -1) {
        var remBlock = buffer.slice(0, remSep);
        buffer = buffer.slice(remSep + 2);
        if (remBlock.trim()) processBlock(remBlock);
      }
      if (buffer.trim()) {
        processBlock(buffer);
      }
    } catch (readErr) {
      if (userCancelled) throw new Error("Giliran dibatalkan oleh pengguna.");
      if (timedOut) throw new Error("Aliran data diam terlalu lama (>" + Math.round(idleLimitMs / 1000) + " detik). Periksa LM Studio/Ollama Anda.");
      if (isNetworkFetchError(readErr) || (readErr && readErr.name === "AbortError")) {
        throw await diagnoseNetworkFailure(readErr);
      }
      throw readErr;
    } finally {
      if (idleTimer) clearTimeout(idleTimer);
      try { reader.releaseLock(); } catch (_e) {}
    }

    if (streamError) throw streamError;
    if (!finalResult) {
      throw await diagnoseNetworkFailure(new Error("Aliran SSE berhenti sebelum hasil akhir diterima"));
    }
    return finalResult;
  }

  var api = {
    getApiKey: getApiKey,
    setApiKey: setApiKey,
    hasSavedLLMConfig: hasSavedLLMConfig,
    getLLMConfig: getLLMConfig,
    setLLMConfig: setLLMConfig,
    getVerboseEnabled: getVerboseEnabled,
    setVerboseEnabled: setVerboseEnabled,
    isTcAccepted: isTcAccepted,
    setTcAccepted: setTcAccepted,
    getSessionConfig: getSessionConfig,
    setSessionConfig: setSessionConfig,
    getScenarioConfig: getScenarioConfig,
    setScenarioConfig: setScenarioConfig,
    checkHealth: checkHealth,

    getVendorStatus: function () {
      return requestJson("/api/vendor/status");
    },
    getPresets: function () {
      return requestJson("/api/llm/presets");
    },
    listModels: function (provider, baseUrl) {
      var qs = new URLSearchParams({ provider: provider });
      if (baseUrl) qs.set("base_url", baseUrl);
      return requestJson("/api/llm/models?" + qs.toString(), { attachApiKey: true });
    },
    testLLM: function (cfg) {
      return requestJson("/api/llm/test", { method: "POST", body: cfg, attachApiKey: true });
    },
    getOllamaStatus: function () {
      return requestJson("/api/ollama/status", { timeoutMs: 8000 });
    },
    controlOllamaService: function (payload) {
      return requestJson("/api/ollama/service", { method: "POST", body: payload, timeoutMs: 25000 });
    },
    loadOllamaModel: function (payload) {
      return requestJson("/api/ollama/load", { method: "POST", body: payload, timeoutMs: 185000 });
    },
    unloadOllamaModel: function (model) {
      return requestJson("/api/ollama/unload", { method: "POST", body: { model: model }, timeoutMs: 35000 });
    },
    deleteOllamaModel: function (model) {
      return requestJson("/api/ollama/models/" + encodeURIComponent(model), { method: "DELETE", timeoutMs: 35000 });
    },
    pickLocalGguf: function () {
      return requestJson("/api/ollama/pick-gguf", { method: "POST", timeoutMs: 125000 });
    },
    resolveLocalGguf: function (payload) {
      return requestJson("/api/ollama/resolve-gguf", { method: "POST", body: payload, timeoutMs: 15000 });
    },
    importLocalGguf: function (payload) {
      return requestJson("/api/ollama/import-gguf", { method: "POST", body: payload, timeoutMs: 310000 });
    },
    importLocalGgufUpload: function (file, opts, onProgress) {
      return new Promise(function (resolve, reject) {
        var params = new URLSearchParams({
          filename: (file && file.name) || "model.gguf",
          model_name: (opts && opts.model_name) || "",
          num_ctx: String((opts && opts.num_ctx) || 4096),
          temperature: String((opts && opts.temperature !== undefined) ? opts.temperature : 0.7),
          num_gpu: String((opts && opts.num_gpu !== undefined) ? opts.num_gpu : -1)
        });
        var xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/ollama/import-gguf-upload?" + params.toString(), true);
        xhr.timeout = 600000;
        xhr.setRequestHeader("Content-Type", "application/octet-stream");
        if (typeof onProgress === "function") {
          xhr.upload.onprogress = function (ev) {
            if (ev && ev.lengthComputable && ev.total > 0) {
              var pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
              onProgress(pct, ev.loaded, ev.total);
            }
          };
        }
        xhr.onload = function () {
          var txt = xhr.responseText || "";
          var parsed = null;
          try {
            parsed = txt ? JSON.parse(txt) : null;
          } catch (_e) {
            parsed = null;
          }
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(parsed || {});
            return;
          }
          var msg = (parsed && parsed.detail)
            ? (typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail))
            : ("HTTP " + xhr.status);
          reject(new Error(msg));
        };
        xhr.onerror = function () {
          reject(new Error("Koneksi terputus saat mengunggah file .gguf ke server lokal."));
        };
        xhr.ontimeout = function () {
          reject(new Error("Waktu unggah & impor .gguf habis (timeout)."));
        };
        xhr.send(file);
      });
    },
    modifyOllamaModel: function (payload) {
      return requestJson("/api/ollama/modify-model", { method: "POST", body: payload, timeoutMs: 310000 });
    },
    listScenarios: function () {
      return requestJson("/api/scenarios");
    },
    generateBlueprint: function (payload) {
      return requestJson("/api/scenarios/generate-blueprint", { method: "POST", body: payload, attachApiKey: true, timeoutMs: 75000 });
    },
    createScenario: function (payload) {
      return requestJson("/api/scenarios", { method: "POST", body: payload });
    },
    deleteScenario: function (scenarioId, confirm) {
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId) + "?confirm=" + (confirm ? "true" : "false"), { method: "DELETE" });
    },
    listFolders: function () {
      return requestJson("/api/folders");
    },
    createFolder: function (payload) {
      return requestJson("/api/folders", { method: "POST", body: payload });
    },
    updateFolder: function (folderId, payload) {
      return requestJson("/api/folders/" + encodeURIComponent(folderId), { method: "PATCH", body: payload });
    },
    deleteFolder: function (folderId) {
      return requestJson("/api/folders/" + encodeURIComponent(folderId), { method: "DELETE" });
    },
    assignScenarioFolder: function (scenarioId, folderId) {
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId) + "/folder", { method: "PATCH", body: { folder_id: folderId || null } });
    },
    fetchScenarioConfig: function (scenarioId) {
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId) + "/config");
    },
    updateScenario: function (scenarioId, payload) {
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId), { method: "PATCH", body: payload });
    },
    cloneScenario: function (scenarioId, payload) {
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId) + "/clone", { method: "POST", body: payload || {} });
    },
    renameBranch: function (branchId, name) {
      return requestJson("/api/branches/" + encodeURIComponent(branchId), { method: "PATCH", body: { name: name } });
    },
    listMacros: function () {
      return requestJson("/api/macros");
    },
    upsertMacro: function (payload) {
      return requestJson("/api/macros", { method: "PUT", body: payload });
    },
    deleteMacro: function (macroId) {
      return requestJson("/api/macros/" + encodeURIComponent(macroId), { method: "DELETE" });
    },
    resetMacros: function () {
      return requestJson("/api/macros/reset", { method: "POST" });
    },
    getGraph: function (scenarioId, params) {
      var qs = new URLSearchParams();
      if (params && params.head_node_id) qs.set("head_node_id", params.head_node_id);
      if (params && params.branch_id) qs.set("branch_id", params.branch_id);
      var suffix = qs.toString() ? "?" + qs.toString() : "";
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId) + "/graph" + suffix);
    },
    getTelemetry: function (scenarioId, headNodeId) {
      var cfg = getLLMConfig();
      var qs = new URLSearchParams();
      if (headNodeId) qs.set("head_node_id", headNodeId);
      qs.set("enforce_token_limit", cfg.enforce_token_limit === false ? "false" : "true");
      qs.set("threshold_enabled", cfg.token_threshold_enabled === false ? "false" : "true");
      qs.set("ceiling_tokens", String(cfg.enforce_token_limit === false ? 0 : (cfg.max_input_tokens || 2200)));
      qs.set("warning_threshold_pct", String(cfg.token_threshold_enabled === false ? 0 : (cfg.token_warning_threshold_pct !== undefined ? cfg.token_warning_threshold_pct : 85)));
      var suffix = qs.toString() ? "?" + qs.toString() : "";
      return requestJson("/api/scenarios/" + encodeURIComponent(scenarioId) + "/telemetry" + suffix);
    },
    executeTurn: function (payload, signal) {
      return requestJson("/api/turns", { method: "POST", body: payload, attachApiKey: true, signal: signal, timeoutMs: 120000 });
    },
    executeOoc: function (payload) {
      return requestJson("/api/turns/ooc", { method: "POST", body: payload, attachApiKey: true, timeoutMs: 60000 });
    },
    executeTurnStream: executeTurnStream,
    forkBranch: function (payload) {
      return requestJson("/api/branches/fork", { method: "POST", body: payload });
    },
    checkoutNode: function (payload) {
      return requestJson("/api/branches/checkout", { method: "POST", body: payload });
    },
    deleteBranch: function (payload) {
      return requestJson("/api/branches/delete", { method: "POST", body: payload });
    },
    mergeBranch: function (payload) {
      return requestJson("/api/branches/merge", { method: "POST", body: payload });
    },
    editActorCore: function (scenarioId, actorId, payload) {
      return requestJson(
        "/api/memory/scenarios/" + encodeURIComponent(scenarioId) + "/actors/" + encodeURIComponent(actorId),
        { method: "PATCH", body: payload }
      );
    },
    createAnchor: function (payload) {
      return requestJson("/api/memory/anchors", { method: "POST", body: payload });
    },
    updateAnchor: function (scenarioId, anchorId, payload) {
      return requestJson(
        "/api/memory/scenarios/" + encodeURIComponent(scenarioId) + "/anchors/" + encodeURIComponent(anchorId),
        { method: "PATCH", body: payload }
      );
    },
    deleteAnchor: function (scenarioId, anchorId, confirm) {
      return requestJson(
        "/api/memory/scenarios/" + encodeURIComponent(scenarioId) + "/anchors/" + encodeURIComponent(anchorId) + "?confirm=" + (confirm ? "true" : "false"),
        { method: "DELETE" }
      );
    },
    overrideMemoryState: function (payload) {
      return requestJson("/api/memory/state-override", { method: "POST", body: payload });
    },
    getExportUrl: function (scenarioId, format, headNodeId) {
      var qs = new URLSearchParams({ format: format });
      if (headNodeId) qs.set("head_node_id", headNodeId);
      return "/api/scenarios/" + encodeURIComponent(scenarioId) + "/export?" + qs.toString();
    }
  };

  global.WhenyhhAPI = api;
})(window);
