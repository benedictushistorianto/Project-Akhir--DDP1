/* Whenyhh.ai Main Cockpit Controller (Discord Chat + GitKraken Branching + Live Verbose SSE HUD) */
(function (global) {
  "use strict";

  var API = global.WhenyhhAPI;
  var Icons = global.WhenyhhIcons;
  var DAGView = global.WhenyhhDAGView;
  var RelView = global.WhenyhhRelationView;
  var TelemetryView = global.WhenyhhTelemetry;
  var modals = null;
  var newConv = null;
  var homeFolders = null;
  var uiInter = null;
  var macrosCtrl = null;

  var state = {
    scenarios: [],
    folders: [],
    activeView: "launcher",  // "launcher" | "workspace" | "macros"
    lastNonMacroView: "launcher",
    macros: [],
    inspectorCollapsed: false,
    presets: {},
    hardwareProfiles: {},
    activeScenarioId: null,
    graph: null,
    telemetry: null,
    suggestedChoices: [],
    lastFallbackNotice: null,
    lastNewNodeId: null,
    tracesByNodeId: {},
    oocEntriesByScenario: {},
    verboseEnabled: true,
    viewMode: "split",       // "chat" | "split" | "graph"
    dagSubmode: "swimlane",  // "swimlane" | "cytoscape"
    inspTab: "actors",       // "actors" | "relations" | "telemetry" | "memory"
    isSending: false,
    sendingStartedAt: 0,
    activeTurnAbort: null,
    sendingTimer: null,
    liveVerbose: null,
    pendingConfirmFn: null
  };

  function $(id) {
    return document.getElementById(id);
  }

  function hydrateIcons(root) {
    var nodes = (root || document).querySelectorAll("[data-icon]");
    nodes.forEach(function (el) {
      var name = el.getAttribute("data-icon");
      var size = parseInt(el.getAttribute("data-size") || "16", 10);
      el.textContent = "";
      el.appendChild(Icons.el(name, size));
    });
  }

  function showToast(msg) {
    var bar = $("toastBar");
    if (!bar) return;
    bar.textContent = msg;
    bar.classList.remove("is-open");
    void bar.offsetWidth;
    bar.classList.add("is-open");
    clearTimeout(bar._timer);
    bar._timer = setTimeout(function () {
      bar.classList.remove("is-open");
    }, 3400);
  }

  function openModal(id) {
    var el = $(id);
    if (el) el.classList.add("is-open");
  }

  function closeModal(id) {
    var el = $(id);
    if (el) el.classList.remove("is-open");
  }

  function closeMobileDrawers() {
    var left = $("leftSidebar");
    var right = $("rightInspector");
    var bd = $("drawerBackdrop");
    if (left) left.classList.remove("is-drawer-open");
    if (right) right.classList.remove("is-drawer-open");
    if (bd) bd.classList.remove("is-open");
  }

  function loadScriptOnce(src) {
    return new Promise(function (resolve) {
      var s = document.createElement("script");
      s.src = src;
      s.onload = function () { resolve(true); };
      s.onerror = function () { resolve(false); };
      document.body.appendChild(s);
    });
  }

  async function loadOptionalOfflineVendors() {
    try {
      var status = await API.getVendorStatus();
      var avail = (status && status.available) || {};
      if (avail.cytoscape) {
        await loadScriptOnce("/vendor/cytoscape.min.js");
        if (avail.cytoscape_dagre) {
          await loadScriptOnce("/vendor/cytoscape-dagre.js");
        }
      }
      if (avail.plotly) {
        await loadScriptOnce("/vendor/plotly-basic.min.js");
      }
    } catch (_err) {
      /* Tetap jalan lancar dengan renderer SVG bawaan 100% offline */
    }
  }

  // =========================================================================
  // VERBOSE LIVE PIPELINE STATE & IN-PLACE DOM UPDATER
  // =========================================================================
  function createInitialLiveVerbose() {
    var cfg = API.getLLMConfig();
    return {
      stage: "context_compile",
      stepIndex: 0,
      phaseBadge: "KONTEKS",
      title: "Menyusun konteks O(1) dan Sim Pulse...",
      provider: cfg.provider,
      model: cfg.model,
      responseFormatMode: "json_schema",
      elapsedMs: 0,
      inputTokens: 0,
      inputCeiling: cfg.enforce_token_limit === false ? 0 : (cfg.max_input_tokens || 2200),
      staticTokens: 0,
      dynamicTokens: 0,
      anchorsCount: 0,
      recallCount: 0,
      reasoningTokens: 0,
      outputTokens: 0,
      tokensPerSec: 0,
      ttftMs: 0,
      reasoningTail: "",
      contentTail: "",
      logs: ["[0.0d] Memulai pipeline giliran pada " + cfg.provider + " (" + cfg.model + ")"]
    };
  }

  function pushVerboseLog(lv, text) {
    if (!lv || !text) return;
    var sec = ((Date.now() - state.sendingStartedAt) / 1000).toFixed(1);
    var line = "[" + sec + "d] " + text;
    if (lv.logs[lv.logs.length - 1] !== line) {
      lv.logs.push(line);
      if (lv.logs.length > 18) lv.logs.shift();
    }
  }

  function applyStageToLiveVerbose(ev) {
    var lv = state.liveVerbose;
    if (!lv || !ev) return;
    var st = ev.stage || "llm_connect";
    lv.stage = st;

    if (st === "context_compile") {
      lv.stepIndex = 0;
      lv.phaseBadge = "KONTEKS O(1)";
      lv.title = ev.input_ceiling > 0 ? ("Konteks terkompilasi (" + ev.total_input_tokens + "/" + ev.input_ceiling + " tok)") : ("Konteks terkompilasi (" + ev.total_input_tokens + " tok, Mode Bebas)");
      lv.inputTokens = ev.total_input_tokens || 0;
      lv.inputCeiling = ev.input_ceiling !== undefined ? ev.input_ceiling : 2200;
      lv.staticTokens = ev.static_tokens || 0;
      lv.dynamicTokens = ev.dynamic_tokens || 0;
      lv.anchorsCount = ev.anchors_included || 0;
      lv.recallCount = ev.recalled_snippets_included || 0;
      pushVerboseLog(lv, ev.message || ("Konteks siap: " + lv.inputTokens + " tok"));
    } else if (st === "llm_connect") {
      lv.stepIndex = 1;
      lv.phaseBadge = "PREFILL";
      if (ev.response_format_mode) lv.responseFormatMode = ev.response_format_mode;
      lv.title = "Menunggu token pertama dari " + lv.provider + " (" + lv.model + ")...";
      pushVerboseLog(lv, ev.message || "Menghubungi endpoint LLM...");
    } else if (st === "reasoning") {
      lv.stepIndex = 2;
      lv.phaseBadge = "REASONING";
      lv.title = "Model sedang dalam mode Reasoning (<think>)...";
      lv.reasoningTokens = ev.reasoning_tokens || lv.reasoningTokens;
      lv.outputTokens = ev.output_tokens || lv.outputTokens;
      lv.tokensPerSec = ev.tokens_per_sec || lv.tokensPerSec;
      lv.ttftMs = ev.ttft_ms || lv.ttftMs;
      lv.reasoningTail = ev.reasoning_tail || lv.reasoningTail;
      if (lv.logs.every(function (l) { return l.indexOf("Masuk fase Reasoning") === -1; })) {
        pushVerboseLog(lv, "Masuk fase Reasoning (TTFT " + lv.ttftMs + " ms)");
      }
    } else if (st === "writing") {
      lv.stepIndex = 3;
      lv.phaseBadge = "MENULIS";
      lv.title = "Model sedang menulis narasi & delta JSON...";
      lv.reasoningTokens = ev.reasoning_tokens || lv.reasoningTokens;
      lv.outputTokens = ev.output_tokens || lv.outputTokens;
      lv.tokensPerSec = ev.tokens_per_sec || lv.tokensPerSec;
      lv.ttftMs = ev.ttft_ms || lv.ttftMs;
      lv.contentTail = ev.content_tail || lv.contentTail;
      if (lv.logs.every(function (l) { return l.indexOf("Masuk fase Menulis") === -1; })) {
        pushVerboseLog(lv, "Masuk fase Menulis narasi & delta (mode=" + (ev.response_format_mode || lv.responseFormatMode) + ")");
      }
    } else if (st === "validating") {
      lv.stepIndex = 4;
      lv.phaseBadge = "VALIDASI";
      lv.title = "Memvalidasi skema Pydantic & JSON Repair...";
      pushVerboseLog(lv, ev.message || "Validasi Lapis 2-3...");
    } else if (st === "retrying") {
      lv.stepIndex = 3;
      lv.phaseBadge = "RETRY #2";
      lv.title = "Menjalankan 1x self-healing retry (Lapis 4)...";
      pushVerboseLog(lv, ev.message || "Self-healing retry aktif.");
    } else if (st === "committing") {
      lv.stepIndex = 4;
      lv.phaseBadge = "KOMIT DAG";
      lv.title = "Menyimpan simpul imutabel ke SQLite...";
      pushVerboseLog(lv, ev.message || "Komit Git-DAG...");
    } else if (st === "fallback_safe") {
      lv.stepIndex = 4;
      lv.phaseBadge = "FALLBACK";
      lv.title = "Mengaktifkan Deterministic Safe Fallback...";
      pushVerboseLog(lv, "Safe Fallback: " + (ev.message || "status lama dipertahankan"));
    }

    updateLiveVerboseDom();
  }

  function buildLiveVerboseCard() {
    var card = document.createElement("div");
    card.className = "live-verbose-card";
    card.id = "liveVerboseCard";

    // Header
    var head = document.createElement("div");
    head.className = "live-verbose-head";

    var phaseWrap = document.createElement("div");
    phaseWrap.className = "live-phase-wrap";
    var dot = document.createElement("span");
    dot.className = "verbose-pulse-dot";
    dot.id = "lvDot";
    var badge = document.createElement("span");
    badge.className = "live-phase-badge";
    badge.id = "lvBadge";
    var title = document.createElement("span");
    title.className = "live-phase-title";
    title.id = "lvTitle";
    phaseWrap.appendChild(dot);
    phaseWrap.appendChild(badge);
    phaseWrap.appendChild(title);

    var right = document.createElement("div");
    right.className = "live-head-right";
    var elapsed = document.createElement("span");
    elapsed.className = "live-elapsed";
    elapsed.id = "lvElapsed";
    var cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "gk-action-pill";
    cancelBtn.textContent = "Batalkan";
    cancelBtn.addEventListener("click", function () {
      if (state.activeTurnAbort) state.activeTurnAbort.abort();
    });
    right.appendChild(elapsed);
    right.appendChild(cancelBtn);

    head.appendChild(phaseWrap);
    head.appendChild(right);
    card.appendChild(head);

    // Progress bar sweep
    var track = document.createElement("div");
    track.className = "verbose-progress-track";
    var bar = document.createElement("div");
    bar.className = "verbose-progress-bar";
    bar.id = "lvBar";
    track.appendChild(bar);
    card.appendChild(track);

    // 5-Step Pipeline Stepper
    var stepper = document.createElement("div");
    stepper.className = "verbose-stepper";
    stepper.id = "lvStepper";
    ["1. Konteks", "2. Prefill", "3. Reasoning", "4. Menulis", "5. Validasi"].forEach(function (lbl, idx) {
      var st = document.createElement("div");
      st.className = "v-step";
      st.setAttribute("data-vstep", String(idx));
      st.textContent = lbl;
      stepper.appendChild(st);
    });
    card.appendChild(stepper);

    // Metrics bar
    var metrics = document.createElement("div");
    metrics.className = "verbose-metrics-bar";
    metrics.id = "lvMetrics";
    card.appendChild(metrics);

    // Verbose stream detail (only visible when verboseEnabled === true)
    var detailWrap = document.createElement("div");
    detailWrap.id = "lvDetailWrap";
    detailWrap.style.display = state.verboseEnabled ? "flex" : "none";
    detailWrap.style.flexDirection = "column";
    detailWrap.style.gap = "6px";

    var logBox = document.createElement("div");
    logBox.className = "verbose-live-log";
    logBox.id = "lvLogBox";
    detailWrap.appendChild(logBox);

    var tailWrap = document.createElement("div");
    tailWrap.id = "lvTailWrap";
    tailWrap.style.display = "none";
    var tailLbl = document.createElement("div");
    tailLbl.className = "verbose-tail-label";
    tailLbl.id = "lvTailLabel";
    var tailBox = document.createElement("div");
    tailBox.className = "verbose-tail-box";
    tailBox.id = "lvTailBox";
    tailWrap.appendChild(tailLbl);
    tailWrap.appendChild(tailBox);
    detailWrap.appendChild(tailWrap);

    card.appendChild(detailWrap);
    return card;
  }

  function updateLiveVerboseDom() {
    var lv = state.liveVerbose;
    var card = $("liveVerboseCard");
    if (!lv || !card) return;

    var secStr = ((Date.now() - state.sendingStartedAt) / 1000).toFixed(1) + "d";
    var phaseClass = lv.stage === "reasoning"
      ? " phase-reasoning"
      : (lv.stage === "writing" ? " phase-writing" : ((lv.stage === "retrying" || lv.stage === "fallback_safe") ? " phase-warn" : ""));

    $("lvDot").className = "verbose-pulse-dot" + phaseClass;
    $("lvBadge").className = "live-phase-badge" + phaseClass;
    $("lvBadge").textContent = lv.phaseBadge;
    $("lvTitle").textContent = lv.title;
    $("lvElapsed").textContent = secStr;
    $("lvBar").className = "verbose-progress-bar" + (lv.stage === "reasoning" ? " phase-reasoning" : "");

    var stepEls = card.querySelectorAll("[data-vstep]");
    stepEls.forEach(function (el) {
      var idx = parseInt(el.getAttribute("data-vstep"), 10);
      var cls = "v-step";
      if (idx < lv.stepIndex) cls += " is-done";
      else if (idx === lv.stepIndex) {
        cls += " is-active";
        if (lv.stage === "reasoning") cls += " is-reasoning";
        else if (lv.stage === "writing") cls += " is-writing";
      }
      el.className = cls;
    });

    var metrics = $("lvMetrics");
    metrics.textContent = "";
    var pills = [
      ["In", lv.inputCeiling > 0 ? (lv.inputTokens + "/" + lv.inputCeiling + " tok") : (lv.inputTokens + " tok (Bebas)")],
      ["Think", lv.reasoningTokens + " tok"],
      ["Out", lv.outputTokens + " tok"],
      ["Speed", (lv.tokensPerSec ? lv.tokensPerSec.toFixed(1) : "0.0") + " tok/s"],
      ["TTFT", lv.ttftMs ? (lv.ttftMs + " ms") : "..."]
    ];
    pills.forEach(function (pair) {
      var p = document.createElement("span");
      p.className = "v-metric-pill";
      p.appendChild(document.createTextNode(pair[0] + ": "));
      var st = document.createElement("strong");
      st.textContent = pair[1];
      p.appendChild(st);
      metrics.appendChild(p);
    });

    var detailWrap = $("lvDetailWrap");
    detailWrap.style.display = state.verboseEnabled ? "flex" : "none";
    if (state.verboseEnabled) {
      var logBox = $("lvLogBox");
      logBox.textContent = "";
      lv.logs.forEach(function (line) {
        var row = document.createElement("div");
        row.textContent = line;
        logBox.appendChild(row);
      });
      logBox.scrollTop = logBox.scrollHeight;

      var tailWrap = $("lvTailWrap");
      if (lv.stage === "reasoning" && lv.reasoningTail) {
        tailWrap.style.display = "block";
        $("lvTailLabel").textContent = "Cuplikan Stream Reasoning (Live)";
        $("lvTailBox").textContent = lv.reasoningTail;
      } else if (lv.stage === "writing" && lv.contentTail) {
        tailWrap.style.display = "block";
        $("lvTailLabel").textContent = "Cuplikan Stream Output JSON (Live)";
        $("lvTailBox").textContent = lv.contentTail;
      } else {
        tailWrap.style.display = "none";
      }
    }

    var feed = $("chatFeed");
    if (feed) {
      var nearBottom = (feed.scrollHeight - feed.scrollTop - feed.clientHeight) < 160;
      if (nearBottom) feed.scrollTop = feed.scrollHeight;
    }
  }

  function buildCompletedTraceDrawer(trace) {
    var details = document.createElement("details");
    details.className = "verbose-trace-details";

    var summary = document.createElement("summary");
    summary.className = "verbose-trace-summary";

    var left = document.createElement("span");
    left.textContent =
      "Trace Verbose | In " + trace.total_input_tokens + (trace.input_ceiling > 0 ? ("/" + trace.input_ceiling) : " (Bebas)") +
      " | Think " + trace.reasoning_tokens +
      " | Out " + trace.output_tokens +
      " | " + (trace.tokens_per_sec || 0).toFixed(1) + " tok/s | " + trace.total_latency_ms + " ms";

    var right = document.createElement("span");
    right.style.color = "var(--accent-text)";
    right.textContent = "Rincian";

    summary.appendChild(left);
    summary.appendChild(right);
    details.appendChild(summary);

    var body = document.createElement("div");
    body.className = "verbose-trace-body";

    var metaBar = document.createElement("div");
    metaBar.className = "verbose-metrics-bar";
    [
      ["Model", trace.provider + " / " + trace.model],
      ["Format", trace.response_format_mode],
      ["TTFT", trace.ttft_ms + " ms"],
      ["Prefiks Hash", trace.static_prefix_hash || "-"],
      ["Jangkar", trace.anchors_included + " (" + trace.pinned_anchors_included + " pinned)"],
      ["Recall", String(trace.recalled_snippets_included)],
      ["Percobaan", String(trace.attempts)]
    ].forEach(function (pair) {
      var p = document.createElement("span");
      p.className = "v-metric-pill";
      p.appendChild(document.createTextNode(pair[0] + ": "));
      var b = document.createElement("strong");
      b.textContent = pair[1];
      p.appendChild(b);
      metaBar.appendChild(p);
    });
    body.appendChild(metaBar);

    var stepTable = document.createElement("div");
    stepTable.className = "verbose-step-table";
    (trace.steps || []).forEach(function (st) {
      var row = document.createElement("div");
      row.className = "verbose-step-row";

      var nm = document.createElement("span");
      nm.className = "verbose-step-name";
      nm.textContent = st.label;

      var dur = document.createElement("span");
      dur.className = "verbose-step-dur";
      dur.textContent = st.duration_ms + " ms";

      var det = document.createElement("span");
      det.className = "verbose-step-detail";
      det.textContent = st.detail;

      row.appendChild(nm);
      row.appendChild(dur);
      row.appendChild(det);
      stepTable.appendChild(row);
    });
    body.appendChild(stepTable);

    if (trace.reasoning_excerpt) {
      var rLbl = document.createElement("div");
      rLbl.className = "verbose-tail-label";
      rLbl.textContent = "Ringkasan Jejak Reasoning Model";
      var rBox = document.createElement("div");
      rBox.className = "verbose-tail-box";
      rBox.textContent = trace.reasoning_excerpt;
      body.appendChild(rLbl);
      body.appendChild(rBox);
    }

    details.appendChild(body);
    return details;
  }

  function updateVerboseTogglePill() {
    var btn = $("btnVerboseToggle");
    if (btn) {
      btn.classList.toggle("is-verbose-on", state.verboseEnabled);
      btn.textContent = state.verboseEnabled ? "verbose: ON" : "verbose: OFF";
    }
    var menuLbl = $("menuVerboseLabel");
    if (menuLbl) {
      menuLbl.textContent = "Log Verbose: " + (state.verboseEnabled ? "Aktif" : "Mati");
    }
  }

  // =========================================================================
  // T&C FIRST-VISIT CONSENT GATE + KEYBOARD FOCUS TRAP
  // =========================================================================
  function initTcGate() {
    var cb = $("tcCheckbox");
    var acceptBtn = $("btnAcceptTc");
    var acceptNewBtn = $("btnAcceptTcAndNew");
    var closeBtn = $("btnCloseTc");
    var tcDialog = $("modalTc");
    var selectedTcLevel = API.getSessionConfig().user_level || "casual";

    function syncTcLevelUI(lvl) {
      selectedTcLevel = lvl;
      document.querySelectorAll("[data-tc-level]").forEach(function (card) {
        card.classList.toggle("is-selected", card.getAttribute("data-tc-level") === lvl);
      });
      var guideBox = $("tcCasualGuideBox");
      var advRow = $("tcAdvancedRow");
      if (guideBox) guideBox.style.display = (lvl === "casual") ? "grid" : "none";
      if (advRow) advRow.style.display = (lvl === "casual") ? "none" : "grid";
      if (lvl === "developer" && $("tcVerboseSel")) {
        $("tcVerboseSel").value = "on";
      }
    }

    document.querySelectorAll("[data-tc-level]").forEach(function (card) {
      card.addEventListener("click", function () {
        syncTcLevelUI(card.getAttribute("data-tc-level"));
      });
    });

    cb.addEventListener("change", function () {
      acceptBtn.disabled = !cb.checked;
      if (acceptNewBtn) acceptNewBtn.disabled = !cb.checked;
    });

    var tcModeSel = $("tcModeSel");
    var tcSimToggle = $("tcSimToggle");
    var tcSimInt = $("tcSimIntensity");
    var tcEffortSel = $("tcEffortSel");
    var tcPovSel = $("tcPovSel");
    var tcVerboseSel = $("tcVerboseSel");

    if (tcModeSel && tcSimToggle && tcSimInt) {
      var curSess = API.getSessionConfig();
      tcModeSel.value = curSess.play_mode;
      tcSimToggle.value = curSess.sim_enabled ? "on" : "off";
      tcSimInt.value = String(curSess.sim_intensity);
      if (tcEffortSel) tcEffortSel.value = curSess.effort || "medium";
      if (tcPovSel) tcPovSel.value = curSess.pov || "second";
      if (tcVerboseSel) tcVerboseSel.value = API.getVerboseEnabled() ? "on" : "off";
      syncTcLevelUI(curSess.user_level || "casual");

      tcModeSel.addEventListener("change", function () {
        if (tcModeSel.value === "tutor") {
          tcSimToggle.value = "off";
          tcSimToggle.disabled = true;
          tcSimInt.disabled = true;
        } else {
          tcSimToggle.disabled = false;
          tcSimInt.disabled = false;
        }
      });
    }

    function commitTcAndConfig() {
      if (tcModeSel && tcSimToggle && tcSimInt) {
        API.setSessionConfig({
          user_level: selectedTcLevel,
          play_mode: tcModeSel.value,
          sim_enabled: tcSimToggle.value === "on",
          sim_intensity: parseInt(tcSimInt.value, 10) || 5,
          effort: tcEffortSel ? tcEffortSel.value : "medium",
          pov: tcPovSel ? tcPovSel.value : "second"
        });
      }
      if (tcVerboseSel) {
        state.verboseEnabled = API.setVerboseEnabled(tcVerboseSel.value === "on");
      }
      API.setTcAccepted();
      updateSessionConfigPill();
      updateVerboseTogglePill();
      closeModal("modalTc");
    }

    acceptBtn.addEventListener("click", function () {
      if (!cb.checked) return;
      commitTcAndConfig();
      renderAll();
      showToast("Persetujuan dan konfigurasi sesi disimpan.");
    });

    if (acceptNewBtn) {
      acceptNewBtn.addEventListener("click", function () {
        if (!cb.checked) return;
        commitTcAndConfig();
        if (newConv) newConv.openNewConversationModal();
      });
    }

    closeBtn.addEventListener("click", function () {
      if (API.isTcAccepted()) closeModal("modalTc");
    });

    tcDialog.addEventListener("keydown", function (ev) {
      if (ev.key !== "Tab" || !tcDialog.classList.contains("is-open")) return;
      var focusables = Array.from(
        tcDialog.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), a[href]')
      ).filter(function (el) { return el.offsetParent !== null; });
      if (focusables.length === 0) return;
      var first = focusables[0];
      var last = focusables[focusables.length - 1];
      if (ev.shiftKey && document.activeElement === first) {
        ev.preventDefault();
        last.focus();
      } else if (!ev.shiftKey && document.activeElement === last) {
        ev.preventDefault();
        first.focus();
      }
    });

    if (!API.isTcAccepted()) {
      closeBtn.style.display = "none";
      openModal("modalTc");
      cb.focus();
    }
  }

  function openTcInfo() {
    var closeBtn = $("btnCloseTc");
    var cb = $("tcCheckbox");
    var acceptBtn = $("btnAcceptTc");
    var acceptNewBtn = $("btnAcceptTcAndNew");
    if (API.isTcAccepted()) {
      closeBtn.style.display = "inline-flex";
      cb.checked = true;
      acceptBtn.disabled = false;
      if (acceptNewBtn) acceptNewBtn.disabled = false;
    }
    openModal("modalTc");
  }

  // =========================================================================
  // DATA LOADING & RENDERING
  // =========================================================================
  async function loadInitialData() {
    state.verboseEnabled = API.getVerboseEnabled();
    updateModelDock();
    updateSessionConfigPill();
    updateVerboseTogglePill();

    try {
      var presetsRes = await API.getPresets();
      state.presets = (presetsRes && presetsRes.presets) || {};
      state.hardwareProfiles = (presetsRes && presetsRes.hardware_profiles) || {};
      modals.populateProviderSelect();
    } catch (_e) {
      state.presets = {};
    }

    if (!API.hasSavedLLMConfig()) {
      try {
        var ollamaProbe = await API.listModels("ollama", "http://127.0.0.1:11434/v1");
        if (ollamaProbe && ollamaProbe.ok && ollamaProbe.models && ollamaProbe.models.length > 0) {
          var preferred = ollamaProbe.models.find(function (m) {
            return m.indexOf("qwen2.5:7b") === 0 || m.indexOf("qwen3:8b") === 0;
          }) || ollamaProbe.models[0];
          API.setLLMConfig({
            provider: "ollama",
            base_url: "http://127.0.0.1:11434/v1",
            model: preferred
          });
          updateModelDock();
          showToast("Ollama lokal terdeteksi: " + preferred);
        }
      } catch (_ignore) {
        /* Tetap aman di Mock Offline bila Ollama tidak menyala */
      }
    }

    try {
      await refreshFoldersAndScenarios();
      if (macrosCtrl) await macrosCtrl.loadMacros();
      if (state.scenarios.length > 0) {
        await loadScenario(state.scenarios[0].scenario_id, null, { keepCurrentView: true });
      }
      setAppView("launcher");
    } catch (err) {
      showToast("Gagal memuat daftar skenario: " + err.message);
    }
  }

  async function refreshFoldersAndScenarios() {
    var results = await Promise.all([
      API.listScenarios(),
      API.listFolders().catch(function () { return []; })
    ]);
    state.scenarios = results[0] || [];
    state.folders = results[1] || [];
  }

  function closeActionsDropdown() {
    var menu = $("workspaceActionsMenu");
    var btn = $("btnWorkspaceActions");
    if (menu) menu.classList.remove("is-open");
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  function setAppView(mode) {
    var normalized = (mode === "workspace" || mode === "macros") ? mode : "launcher";
    if (normalized !== "macros") {
      state.lastNonMacroView = normalized;
    }
    state.activeView = normalized;
    closeActionsDropdown();
    if (uiInter) {
      uiInter.closeContextMenu();
      uiInter.hideTooltip();
    }

    var shell = $("cockpitShell");
    if (shell) {
      shell.setAttribute("data-view", normalized);
      shell.classList.toggle("is-inspector-collapsed", normalized === "workspace" && Boolean(state.inspectorCollapsed));
    }

    var railHome = $("railBtnHome");
    if (railHome) railHome.classList.toggle("is-active", normalized === "launcher");
    var railMac = $("railBtnMacros");
    if (railMac) railMac.classList.toggle("is-active", normalized === "macros");

    if (normalized === "workspace" && state.graph) {
      $("sidebarScenarioTitle").textContent = state.graph.scenario.title;
      $("sidebarSegmentTag").textContent = state.graph.scenario.segment;
    }

    renderScenarioRail();
    if (homeFolders) {
      homeFolders.renderSidebarFolderTree();
      if (normalized === "launcher") homeFolders.renderHomeView();
    }
    if (normalized === "macros" && macrosCtrl) {
      macrosCtrl.renderMacrosPage();
    }
  }

  async function openConversation(scenarioId, params) {
    closeMobileDrawers();
    state.activeView = "workspace";
    if (scenarioId && (scenarioId !== state.activeScenarioId || !state.graph || params)) {
      await loadScenario(scenarioId, params, { keepCurrentView: true });
    }
    setAppView("workspace");
    renderAll();
  }

  async function loadScenario(scenarioId, params, opts) {
    state.activeScenarioId = scenarioId;
    state.lastFallbackNotice = null;
    state.lastNewNodeId = null;
    if (!(opts && opts.keepCurrentView)) {
      state.activeView = "workspace";
    }
    try {
      state.graph = await API.getGraph(scenarioId, params);
      state.suggestedChoices = defaultChoicesForSegment(state.graph.scenario.segment);
      await refreshTelemetryOnly();
      renderAll();
    } catch (err) {
      showToast("Gagal memuat skenario: " + err.message);
    }
  }

  async function refreshTelemetryOnly() {
    if (!state.graph) return;
    try {
      state.telemetry = await API.getTelemetry(state.graph.scenario.scenario_id, state.graph.head_node_id);
    } catch (_e) {
      state.telemetry = null;
    }
  }

  function defaultChoicesForSegment(seg) {
    if (seg === "umum") {
      return [
        "Minta salinan invoice resmi dan periksa rekening di CekRekening.id",
        "Ajak Nadia dan Dito mengevaluasi ulang opsi vendor resmi lain",
        "Tunda pembayaran sampai legalitas kontrak dikonfirmasi tertulis"
      ];
    }
    if (seg === "kebijakan") {
      return [
        "Usulkan masa uji coba 2 pekan dengan tarif transisi dan evaluasi data",
        "Berikan jalur pengecualian pagi khusus kendaraan logistik kantin UMKM",
        "Minta data kepadatan gerbang dari Pak Hendra dan ongkos komuter dari Bima"
      ];
    }
    return [
      "Periksa jejak lumpur hitam di dekat lemari arsip secara teliti",
      "Ajak Ratna berbicara terpisah tentang salinan catatan muatan",
      "Tanyakan kepada Nahkoda Hasan dan Syahbandar Willem siapa pemegang kunci cadangan"
    ];
  }

  function renderAll() {
    var curView = state.activeView;
    var shell = $("cockpitShell");
    if (shell) {
      shell.setAttribute("data-view", curView);
      shell.classList.toggle("is-inspector-collapsed", curView === "workspace" && Boolean(state.inspectorCollapsed));
    }
    var railHome = $("railBtnHome");
    if (railHome) railHome.classList.toggle("is-active", curView === "launcher");
    var railMac = $("railBtnMacros");
    if (railMac) railMac.classList.toggle("is-active", curView === "macros");

    renderScenarioRail();
    if (homeFolders) {
      homeFolders.renderSidebarFolderTree();
      if (curView === "launcher") homeFolders.renderHomeView();
    }
    if (curView === "macros" && macrosCtrl) {
      macrosCtrl.renderMacrosPage();
    }
    updateModelDock();
    updateSessionConfigPill();
    updateVerboseTogglePill();

    if (curView !== "workspace") return;
    if (!state.graph) return;
    renderLeftSidebar();
    renderTopbar();
    renderDAGPanel();
    renderDiscordChatFeed();
    renderChoicesStrip();
    renderInspector();
  }

  function scenarioMonogram(scn) {
    var seedAbbr = {
      seed_kampus_anti_scam: "UM",
      seed_kebijakan_parkir: "KB",
      seed_misteri_pelabuhan_1928: "KR"
    };
    if (seedAbbr[scn.scenario_id]) return seedAbbr[scn.scenario_id];
    var words = String(scn.title || "SC").trim().split(/\s+/).filter(Boolean);
    if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
    return String(scn.title || "SC").slice(0, 2).toUpperCase();
  }

  function renderScenarioRail() {
    var rail = $("scenarioRailList");
    rail.textContent = "";
    var folderById = {};
    (state.folders || []).forEach(function (f) { folderById[f.folder_id] = f; });

    state.scenarios.forEach(function (scn) {
      var isAct = state.activeView === "workspace" && scn.scenario_id === state.activeScenarioId;
      var fld = scn.folder_id ? folderById[scn.folder_id] : null;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "rail-item" + (isAct ? " is-active" : "");
      btn.textContent = scenarioMonogram(scn);
      btn.title = scn.title + (fld ? (" [" + fld.name + "]") : (" (" + scn.segment + ")"));
      btn.setAttribute("aria-label", scn.title);
      if (fld) {
        var pip = document.createElement("span");
        pip.className = "rail-folder-pip";
        pip.style.background = (fld.color === "#FB7185" || fld.color === "#E11D48") ? "#2DD4BF" : fld.color;
        btn.appendChild(pip);
      }
      btn.addEventListener("click", function (ev) {
        if (ev.altKey && uiInter) {
          ev.preventDefault();
          uiInter.openScenarioContextMenu(scn, ev.clientX, ev.clientY);
          return;
        }
        openConversation(scn.scenario_id);
      });
      btn.addEventListener("contextmenu", function (ev) {
        ev.preventDefault();
        if (uiInter) uiInter.openScenarioContextMenu(scn, ev.clientX, ev.clientY);
      });
      if (uiInter) {
        btn.removeAttribute("title");
        uiInter.attachHoverTooltip(btn, function () {
          var p = String(scn.premise || "");
          if (p.length > 130) p = p.slice(0, 127) + "...";
          return {
            title: scn.title,
            badge: fld ? fld.name : scn.segment,
            desc: p,
            hint: "Klik buka | Klik kanan / Alt+Klik: Clone, Rename, Config"
          };
        });
      }
      rail.appendChild(btn);
    });
  }

  function renderTopbar() {
    var g = state.graph;
    var activeBr = g.branches.find(function (b) { return b.branch_id === g.active_branch_id; }) || g.branches[0];
    var headNode = g.nodes.find(function (n) { return n.node_id === g.head_node_id; });
    var wsTitle = $("workspaceScenarioTitle");
    if (wsTitle) {
      wsTitle.textContent = g.scenario.title;
      wsTitle.title = g.scenario.title;
    }
    $("activeBranchTitle").textContent = activeBr ? activeBr.name : "main";
    $("activeHeadPill").textContent = headNode ? ("S" + String(headNode.turn_index).padStart(2, "0")) : "S00";
    $("dagSummaryMeta").textContent = g.nodes.length + " simpul, " + g.branches.length + " cabang";
  }

  function renderLeftSidebar() {
    var g = state.graph;
    $("sidebarScenarioTitle").textContent = g.scenario.title;
    $("sidebarSegmentTag").textContent = g.scenario.segment;
    var delScnBtn = $("btnDeleteScenario");
    if (delScnBtn) {
      delScnBtn.style.display = String(g.scenario.scenario_id || "").indexOf("seed_") === 0 ? "none" : "inline-flex";
    }

    var laneMap = DAGView.buildBranchLaneMap(g.branches);
    var nodeById = {};
    g.nodes.forEach(function (n) { nodeById[n.node_id] = n; });

    var brList = $("branchList");
    brList.textContent = "";
    g.branches.forEach(function (br) {
      var isAct = br.branch_id === g.active_branch_id;
      var linfo = laneMap[br.branch_id] || { color: "#2DD4BF" };
      var headN = br.head_node_id ? nodeById[br.head_node_id] : null;

      var row = document.createElement("div");
      row.className = "branch-row" + (isAct ? " is-active" : "");

      var dot = document.createElement("span");
      dot.className = "branch-lane-dot";
      dot.style.background = linfo.color;

      var nameBtn = document.createElement("button");
      nameBtn.type = "button";
      nameBtn.className = "branch-name-btn";
      var nameSpan = document.createElement("span");
      nameSpan.className = "branch-name-text";
      nameSpan.textContent = br.name;
      nameBtn.appendChild(nameSpan);
      var headBadge = document.createElement("span");
      headBadge.className = "branch-head-badge";
      headBadge.textContent = headN ? ("S" + String(headN.turn_index).padStart(2, "0")) : "S00";
      nameBtn.appendChild(headBadge);
      var brNodesCount = g.nodes.filter(function (n) { return n.branch_id === br.branch_id; }).length;
      nameBtn.addEventListener("click", function (ev) {
        if (ev.altKey && uiInter) {
          ev.preventDefault();
          uiInter.openBranchContextMenu(br, headN, brNodesCount, ev.clientX, ev.clientY, handleCheckout);
          return;
        }
        if (br.head_node_id) handleCheckout(br.head_node_id, br.branch_id);
      });

      var acts = document.createElement("div");
      acts.className = "branch-row-actions";

      var moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "mini-icon-btn";
      moreBtn.setAttribute("aria-label", "Menu aksi cabang " + br.name);
      moreBtn.appendChild(Icons.el("more-horizontal", 13));
      moreBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (uiInter) {
          var r = moreBtn.getBoundingClientRect();
          uiInter.openBranchContextMenu(br, headN, brNodesCount, r.right + 4, r.top, handleCheckout);
        }
      });
      acts.appendChild(moreBtn);

      row.addEventListener("contextmenu", function (ev) {
        ev.preventDefault();
        if (uiInter) uiInter.openBranchContextMenu(br, headN, brNodesCount, ev.clientX, ev.clientY, handleCheckout);
      });

      if (uiInter) {
        uiInter.attachHoverTooltip(row, function () {
          var actTxt = (headN && headN.user_action) ? headN.user_action : "Pembukaan skenario";
          if (actTxt.length > 110) actTxt = actTxt.slice(0, 107) + "...";
          return {
            title: "Cabang: " + br.name,
            badge: (headN ? ("S" + String(headN.turn_index).padStart(2, "0")) : "S00") + " / " + brNodesCount + " simpul",
            desc: "Terakhir: " + actTxt,
            hint: "Klik pindah cabang | Klik ... / klik kanan: Clone, Rename, Info"
          };
        });
      }

      row.appendChild(dot);
      row.appendChild(nameBtn);
      row.appendChild(acts);
      brList.appendChild(row);
    });

    var ancList = $("anchorList");
    ancList.textContent = "";
    var anchors = g.causal_anchors || [];
    $("anchorCountBadge").textContent = String(anchors.length);
    if (anchors.length === 0) {
      var emptyAnc = document.createElement("div");
      emptyAnc.style.fontSize = "12px";
      emptyAnc.style.color = "var(--text-muted)";
      emptyAnc.style.padding = "4px 6px";
      emptyAnc.textContent = "Belum ada Jangkar Kausal di jalur ini.";
      ancList.appendChild(emptyAnc);
    } else {
      anchors.forEach(function (anc) {
        var item = document.createElement("div");
        item.className = "anchor-item";

        var meta = document.createElement("div");
        meta.className = "anchor-meta-row";

        var badge = document.createElement("span");
        badge.className = "anchor-badge " + (anc.severity >= 3 ? "is-pinned" : "is-rolling");
        badge.textContent = anc.severity >= 3 ? "Tetap S3" : ("Berjalan S" + anc.severity);

        var btns = document.createElement("div");
        btns.style.display = "inline-flex";
        btns.style.gap = "2px";

        var editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "mini-icon-btn";
        editBtn.title = "Sunting atau arsipkan jangkar";
        editBtn.appendChild(Icons.el("edit", 12));
        editBtn.addEventListener("click", function () { modals.openEditAnchorModal(anc); });

        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "mini-icon-btn is-danger";
        delBtn.title = "Hapus permanen jangkar";
        delBtn.appendChild(Icons.el("trash", 12));
        delBtn.addEventListener("click", function () { modals.triggerDeleteAnchor(anc); });

        btns.appendChild(editBtn);
        btns.appendChild(delBtn);

        meta.appendChild(badge);
        meta.appendChild(btns);

        var txt = document.createElement("div");
        txt.className = "anchor-text";
        txt.textContent = anc.anchor_text;

        item.appendChild(meta);
        item.appendChild(txt);
        if (uiInter) {
          uiInter.attachHoverTooltip(item, function () {
            return {
              title: anc.severity >= 3 ? "Jangkar Fakta Tetap (Prioritas 3)" : ("Jangkar Berjalan (Prioritas " + anc.severity + ")"),
              badge: anc.origin_node_id.slice(0, 10),
              desc: anc.anchor_text,
              hint: "Terisolasi khusus untuk garis keturunan cabang aktif"
            };
          });
        }
        ancList.appendChild(item);
      });
    }

    var clkList = $("clockList");
    clkList.textContent = "";
    var headNode = nodeById[g.head_node_id];
    var clocks = (headNode && headNode.ticking_clocks) || {};
    var keys = Object.keys(clocks);
    if (keys.length === 0) {
      var emptyClk = document.createElement("div");
      emptyClk.style.fontSize = "12px";
      emptyClk.style.color = "var(--text-muted)";
      emptyClk.style.padding = "4px 6px";
      emptyClk.textContent = "Tidak ada tenggat aktif.";
      clkList.appendChild(emptyClk);
    } else {
      keys.sort().forEach(function (k) {
        var cRow = document.createElement("div");
        cRow.className = "clock-item";
        var kSpan = document.createElement("span");
        kSpan.textContent = k.replace(/_/g, " ");
        var vSpan = document.createElement("span");
        vSpan.className = "clock-val";
        vSpan.textContent = String(clocks[k]);
        cRow.appendChild(kSpan);
        cRow.appendChild(vSpan);
        clkList.appendChild(cRow);
      });
    }
  }

  function renderDAGPanel() {
    DAGView.render($("dagViewport"), state.graph, state.dagSubmode, {
      onCheckout: handleCheckout,
      onFork: function (nodeId, turnIdx) {
        modals.openForkModal(nodeId, turnIdx);
      }
    });
  }

  function getOrderedLineageNodes(g) {
    var byId = {};
    g.nodes.forEach(function (n) { byId[n.node_id] = n; });
    var chain = [];
    var curr = byId[g.head_node_id];
    var guard = 0;
    while (curr && guard < 10000) {
      chain.push(curr);
      curr = curr.parent_id ? byId[curr.parent_id] : null;
      guard++;
    }
    return chain.reverse();
  }

  function renderDiscordChatFeed() {
    var feed = $("chatFeed");
    feed.textContent = "";
    var g = state.graph;
    var activeCfg = API.getScenarioConfig(state.activeScenarioId);

    if (activeCfg.user_level === "casual" && !state.dismissedCasualTip) {
      var tip = document.createElement("div");
      tip.className = "casual-tip-banner";
      var tipTxt = document.createElement("span");
      var stg = document.createElement("strong");
      stg.textContent = "Mode Pengguna Awam: ";
      tipTxt.appendChild(stg);
      tipTxt.appendChild(document.createTextNode("Ketik aksi bebas atau klik saran di bawah. Klik + di panel kiri untuk buat percakapan baru, atau klik Fork di graf atas untuk mencoba cabang lain."));
      var tipRight = document.createElement("div");
      tipRight.style.display = "inline-flex";
      tipRight.style.gap = "6px";
      tipRight.style.flexShrink = "0";
      var gBtn = document.createElement("button");
      gBtn.type = "button"; gBtn.className = "gk-action-pill"; gBtn.textContent = "Panduan";
      gBtn.addEventListener("click", function () { openModal("modalGuide"); });
      var xBtn = document.createElement("button");
      xBtn.type = "button"; xBtn.className = "gk-action-pill"; xBtn.textContent = "Tutup";
      xBtn.addEventListener("click", function () { state.dismissedCasualTip = true; renderDiscordChatFeed(); });
      tipRight.appendChild(gBtn); tipRight.appendChild(xBtn);
      tip.appendChild(tipTxt); tip.appendChild(tipRight);
      feed.appendChild(tip);
    }
    var lineage = getOrderedLineageNodes(g);

    lineage.forEach(function (node) {
      var isHead = node.node_id === g.head_node_id;
      var isNewlyAdded = node.node_id === state.lastNewNodeId;
      var divider = document.createElement("div");
      divider.className = "turn-divider";
      divider.textContent = "Giliran S" + String(node.turn_index).padStart(2, "0") + " (" + node.node_id.slice(0, 12) + ")";
      feed.appendChild(divider);

      var isSystemCommit = String(node.user_action || "").indexOf("[MERGE]") === 0 ||
                           String(node.user_action || "").indexOf("[MANUAL EDIT]") === 0;

      if (node.turn_index > 0 && !isSystemCommit) {
        var userMsg = document.createElement("article");
        userMsg.className = "chat-message" + (isNewlyAdded ? " is-new-msg" : "");

        var uAv = document.createElement("div");
        uAv.className = "msg-avatar is-user";
        uAv.textContent = "U";

        var uBody = document.createElement("div");
        uBody.className = "msg-body";

        var uHead = document.createElement("div");
        uHead.className = "msg-header";
        var uAuth = document.createElement("span");
        uAuth.className = "msg-author";
        uAuth.textContent = "Anda";
        var uPill = document.createElement("span");
        uPill.className = "msg-role-pill";
        uPill.textContent = "AKSI";
        uHead.appendChild(uAuth);
        uHead.appendChild(uPill);

        var uContent = document.createElement("div");
        uContent.className = "msg-content";
        uContent.textContent = node.user_action;

        uBody.appendChild(uHead);
        uBody.appendChild(uContent);
        userMsg.appendChild(uAv);
        userMsg.appendChild(uBody);
        feed.appendChild(userMsg);
      }

      var worldMsg = document.createElement("article");
      worldMsg.className = "chat-message" + (isHead ? " is-head-msg" : "") + (isNewlyAdded ? " is-new-msg" : "");

      var wAv = document.createElement("div");
      wAv.className = "msg-avatar " + (isSystemCommit ? "is-system" : "is-world");
      wAv.textContent = isSystemCommit ? "G" : "W";

      var wBody = document.createElement("div");
      wBody.className = "msg-body";

      var wHead = document.createElement("div");
      wHead.className = "msg-header";

      var wAuth = document.createElement("span");
      wAuth.className = "msg-author";
      wAuth.textContent = isSystemCommit ? "Git-DAG Engine" : "Whenyhh.ai Narrator";

      var wPill = document.createElement("span");
      wPill.className = "msg-role-pill";
      wPill.textContent = "S" + String(node.turn_index).padStart(2, "0");

      var wMeta = document.createElement("span");
      wMeta.className = "msg-meta";
      wMeta.textContent = node.turn_index > 0 && !isSystemCommit
        ? (node.prompt_tokens + " tok in, " + node.completion_tokens + " tok out, " + node.latency_ms + " ms")
        : (isSystemCommit ? "Komit Memori Imutabel" : "Pembukaan S00");

      wHead.appendChild(wAuth);
      wHead.appendChild(wPill);
      wHead.appendChild(wMeta);

      var wContent = document.createElement("div");
      wContent.className = "msg-content";
      var rawMd = global.marked ? global.marked.parse(node.narrative_text || "") : (node.narrative_text || "");
      wContent.innerHTML = global.DOMPurify.sanitize(rawMd);

      wBody.appendChild(wHead);
      wBody.appendChild(wContent);

      if (node.is_fallback) {
        var fb = document.createElement("div");
        fb.className = "fallback-banner";
        fb.appendChild(Icons.el("alert-triangle", 14));
        var fbTxt = document.createElement("span");
        fbTxt.textContent = (isHead && state.lastFallbackNotice)
          ? state.lastFallbackNotice
          : "Deterministic Safe Fallback aktif pada simpul ini. Status dunia sebelumnya dipertahankan aman.";
        fb.appendChild(fbTxt);
        wBody.appendChild(fb);
      }

      var savedTrace = state.tracesByNodeId[node.node_id];
      if (state.verboseEnabled && savedTrace) {
        wBody.appendChild(buildCompletedTraceDrawer(savedTrace));
      }

      var hoverBar = document.createElement("div");
      hoverBar.className = "msg-hover-bar";

      if (!isHead) {
        var hChk = document.createElement("button");
        hChk.type = "button";
        hChk.className = "msg-hover-btn";
        hChk.appendChild(Icons.el("git-commit", 12));
        hChk.appendChild(document.createTextNode("Checkout"));
        hChk.addEventListener("click", function () { handleCheckout(node.node_id); });
        hoverBar.appendChild(hChk);
      }

      var hFork = document.createElement("button");
      hFork.type = "button";
      hFork.className = "msg-hover-btn";
      hFork.appendChild(Icons.el("git-fork", 12));
      hFork.appendChild(document.createTextNode("Fork dari S" + String(node.turn_index).padStart(2, "0")));
      hFork.addEventListener("click", function () { modals.openForkModal(node.node_id, node.turn_index); });
      hoverBar.appendChild(hFork);

      worldMsg.appendChild(wAv);
      worldMsg.appendChild(wBody);
      worldMsg.appendChild(hoverBar);
      feed.appendChild(worldMsg);
    });

    var oocItems = state.oocEntriesByScenario[g.scenario.scenario_id] || [];
    if (oocItems.length > 0) {
      var oocDiv = document.createElement("div");
      oocDiv.className = "turn-divider";
      oocDiv.textContent = "Saluran OOC & Sistem (Di Luar Cerita)";
      feed.appendChild(oocDiv);

      oocItems.slice(-8).forEach(function (entry) {
        var oMsg = document.createElement("article");
        oMsg.className = "chat-message is-ooc-msg is-new-msg";

        var oAv = document.createElement("div");
        oAv.className = "msg-avatar is-ooc";
        oAv.textContent = "OOC";

        var oBody = document.createElement("div");
        oBody.className = "msg-body";

        var oHead = document.createElement("div");
        oHead.className = "msg-header";
        var oAuth = document.createElement("span");
        oAuth.className = "msg-author";
        oAuth.textContent = "Sistem OOC ({...} / Perintah)";
        var oMeta = document.createElement("span");
        oMeta.className = "msg-meta";
        oMeta.textContent = entry.query || "";
        oHead.appendChild(oAuth);
        oHead.appendChild(oMeta);

        var oContent = document.createElement("div");
        oContent.className = "msg-content";
        var md = global.marked ? global.marked.parse(entry.reply || "") : (entry.reply || "");
        oContent.innerHTML = global.DOMPurify.sanitize(md);

        oBody.appendChild(oHead);
        oBody.appendChild(oContent);
        oMsg.appendChild(oAv);
        oMsg.appendChild(oBody);
        feed.appendChild(oMsg);
      });
    }

    if (state.isSending && state.liveVerbose) {
      feed.appendChild(buildLiveVerboseCard());
      updateLiveVerboseDom();
    }

    feed.scrollTop = feed.scrollHeight;
  }

  function renderChoicesStrip() {
    var strip = $("choicesStrip");
    strip.textContent = "";
    var activeCfg = API.getScenarioConfig(state.activeScenarioId);
    if (activeCfg.show_choices === false) return;
    (state.suggestedChoices || []).slice(0, 3).forEach(function (choice, idx) {
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "choice-chip";
      chip.textContent = (idx + 1) + ". " + choice;
      chip.disabled = state.isSending;
      chip.addEventListener("click", function () {
        $("actionInput").value = choice;
        handleSendTurn();
      });
      strip.appendChild(chip);
    });
  }

  function renderInspector() {
    var g = state.graph;
    var stateByActor = {};
    (g.actor_states || []).forEach(function (s) { stateByActor[s.actor_id] = s; });
    var coreByActor = {};
    (g.actor_cores || []).forEach(function (c) { coreByActor[c.actor_id] = c; });

    var actorBox = $("actorListContainer");
    actorBox.textContent = "";
    var moodLabels = { 1: "1/3 Tertekan", 2: "2/3 Netral", 3: "3/3 Optimis" };

    (g.actor_cores || []).forEach(function (core) {
      var st = stateByActor[core.actor_id];
      var block = document.createElement("div");
      block.className = "actor-block";

      var top = document.createElement("div");
      top.className = "actor-top";

      var av = document.createElement("div");
      av.className = "actor-avatar";
      av.textContent = core.name.slice(0, 2).toUpperCase();

      var ident = document.createElement("div");
      ident.className = "actor-ident";
      var nm = document.createElement("div");
      nm.className = "actor-name";
      nm.textContent = core.name;
      var rl = document.createElement("div");
      rl.className = "actor-role";
      rl.textContent = core.role;
      ident.appendChild(nm);
      ident.appendChild(rl);

      var moodVal = st ? st.mood : 2;
      var moodBadge = document.createElement("span");
      moodBadge.className = "mood-badge mood-" + moodVal;
      moodBadge.textContent = moodLabels[moodVal] || "2/3 Netral";

      var editCoreBtn = document.createElement("button");
      editCoreBtn.type = "button";
      editCoreBtn.className = "mini-icon-btn";
      editCoreBtn.title = "Sunting Core Karakter " + core.name + " (Dampak Global)";
      editCoreBtn.appendChild(Icons.el("edit", 13));
      editCoreBtn.addEventListener("click", function () { modals.openEditCoreModal(core); });

      top.appendChild(av);
      top.appendChild(ident);
      top.appendChild(moodBadge);
      top.appendChild(editCoreBtn);
      block.appendChild(top);

      if (st) {
        var goalLine = document.createElement("div");
        goalLine.className = "actor-detail-line";
        goalLine.textContent = "Tujuan: " + st.short_goal;
        block.appendChild(goalLine);

        var details = document.createElement("details");
        details.className = "actor-details";
        var summary = document.createElement("summary");
        summary.className = "actor-details-summary";
        summary.textContent = "Detail status & lokasi";
        details.appendChild(summary);

        var detailsBody = document.createElement("div");
        detailsBody.className = "actor-details-body";

        var grid = document.createElement("div");
        grid.className = "needs-grid";
        [
          ["Energi", st.needs.energy],
          ["Aman", st.needs.safety],
          ["Sosial", st.needs.social]
        ].forEach(function (pair) {
          var cell = document.createElement("div");
          cell.className = "need-cell";
          var nl = document.createElement("div");
          nl.className = "need-label";
          var s1 = document.createElement("span");
          s1.textContent = pair[0];
          var s2 = document.createElement("span");
          s2.className = "mono";
          s2.textContent = pair[1] + "/5";
          nl.appendChild(s1);
          nl.appendChild(s2);
          var bar = document.createElement("div");
          bar.className = "need-bar";
          var fill = document.createElement("div");
          fill.className = "need-fill";
          fill.style.width = (pair[1] * 20) + "%";
          bar.appendChild(fill);
          cell.appendChild(nl);
          cell.appendChild(bar);
          grid.appendChild(cell);
        });
        detailsBody.appendChild(grid);

        var locLine = document.createElement("div");
        locLine.className = "actor-detail-line";
        locLine.textContent = "Lokasi: " + st.location;
        detailsBody.appendChild(locLine);

        details.appendChild(detailsBody);
        block.appendChild(details);
      }
      actorBox.appendChild(block);
    });

    RelView.render($("relationCanvas"), g.actor_cores, g.relation_edges);
    var edgeList = $("relationEdgeList");
    edgeList.textContent = "";
    (g.relation_edges || []).forEach(function (e) {
      var row = document.createElement("div");
      row.className = "edge-row";

      var srcName = coreByActor[e.source_actor_id] ? coreByActor[e.source_actor_id].name : e.source_actor_id;
      var dstName = coreByActor[e.target_actor_id] ? coreByActor[e.target_actor_id].name : e.target_actor_id;

      var left = document.createElement("div");
      left.textContent = srcName + " -> " + dstName + (e.relation_tag ? (" (" + e.relation_tag + ")") : "");

      var right = document.createElement("div");
      right.className = "edge-scores";

      var tr = document.createElement("span");
      tr.className = e.trust >= 2 ? "score-pos" : (e.trust <= -2 ? "score-neg" : "");
      tr.textContent = "T:" + (e.trust >= 0 ? "+" : "") + e.trust;

      var tn = document.createElement("span");
      tn.className = e.tension >= 3 ? "score-neg" : (e.tension === 2 ? "score-warn" : "");
      tn.textContent = "Teg:" + e.tension;

      right.appendChild(tr);
      right.appendChild(tn);
      row.appendChild(left);
      row.appendChild(right);
      edgeList.appendChild(row);
    });

    var tel = state.telemetry;
    if (tel) {
      var inArr = tel.whenyhh_input_tokens || [];
      var csArr = tel.chat_skill_standard_tokens || [];
      var latArr = tel.latencies_ms || [];
      var lastIn = inArr.length ? inArr[inArr.length - 1] : 0;
      var lastLat = latArr.length ? latArr[latArr.length - 1] : 0;
      var sumW = inArr.reduce(function (a, b) { return a + b; }, 0);
      var sumC = csArr.reduce(function (a, b) { return a + b; }, 0);
      var pct = sumC > 0 ? Math.max(0, Math.round(((sumC - sumW) / sumC) * 100)) : 0;

      var cfgNow = API.getLLMConfig();
      var limitOn = tel.enforce_token_limit !== undefined ? Boolean(tel.enforce_token_limit) : (cfgNow.enforce_token_limit !== false);
      var ceilTok = limitOn ? (tel.ceiling_tokens || cfgNow.max_input_tokens || 2200) : 0;
      var threshOn = limitOn && (tel.threshold_enabled !== undefined ? Boolean(tel.threshold_enabled) : (cfgNow.token_threshold_enabled !== false && (cfgNow.token_warning_threshold_pct || 0) > 0));
      var warnPct = threshOn ? (tel.warning_threshold_pct || cfgNow.token_warning_threshold_pct || 85) : 0;
      var warnTok = threshOn ? (tel.warning_threshold_tokens || Math.round(ceilTok * warnPct / 100)) : 0;
      var isWarn = Boolean(threshOn && warnTok > 0 && lastIn >= warnTok && lastIn > 0);

      $("kpiLastInput").textContent = lastIn + " tok";
      $("kpiLastInput").classList.toggle("is-token-warn", isWarn);
      $("kpiCeiling").textContent = !limitOn
        ? "Bebas (Lokal)"
        : (threshOn ? (ceilTok + " tok (" + warnPct + "%)") : (ceilTok + " tok (Mati)"));
      $("kpiSavings").textContent = pct + "%";
      $("kpiLatency").textContent = lastLat + " ms";
      var tokBadge = $("composerTokenBadge");
      if (!limitOn) {
        tokBadge.textContent = "Input: " + lastIn + " tok (Mode Bebas Lokal)";
      } else if (!threshOn) {
        tokBadge.textContent = "Input: " + lastIn + " / " + ceilTok + " tok (Threshold Mati)";
      } else {
        tokBadge.textContent = (isWarn ? "[Threshold " + warnPct + "%] " : "") + "Input: " + lastIn + " / " + ceilTok + " tok (Out <= " + (cfgNow.max_output_tokens || 1024) + ")";
      }
      tokBadge.classList.toggle("is-token-warn", isWarn);

      TelemetryView.render($("telemetryChart"), tel);
    }

    $("memPremiseBox").textContent = g.scenario.premise || "";
    var headNode = g.nodes.find(function (n) { return n.node_id === g.head_node_id; });
    $("memArcSummaryBox").textContent = (headNode && headNode.arc_summary) || "(Belum ada ringkasan arc)";
  }

  function updateSessionConfigPill() {
    var s = API.getScenarioConfig(state.activeScenarioId);
    document.body.setAttribute("data-user-level", s.user_level || "casual");
    var pill = $("btnSessionConfig");
    if (!pill) return;
    var lvlMap = { casual: "awam", power: "power", developer: "dev" };
    var simTxt = s.sim_enabled ? ("sim " + s.sim_intensity) : "sim off";
    pill.textContent = (lvlMap[s.user_level] || "awam") + " | " + s.play_mode + " | " + simTxt;
  }

  function updateModelDock() {
    var cfg = API.getLLMConfig();
    var preset = state.presets[cfg.provider];
    var sess = API.getScenarioConfig(state.activeScenarioId);
    var isAwam = (sess.user_level || "casual") === "casual";
    var friendlyName = (cfg.provider === "mock" && isAwam)
      ? "Simulasi Lokal"
      : (preset ? preset.label.split("(")[0].trim() : cfg.provider);
    $("modelDockName").textContent = friendlyName;
    $("modelDockSub").textContent = (cfg.provider === "mock" && isAwam) ? "Siap offline" : cfg.model;
    var launcherBtnLbl = $("launcherModelBtnLabel");
    if (launcherBtnLbl) {
      launcherBtnLbl.textContent = "Model: " + friendlyName;
    }
    var launcherTokLbl = $("launcherTokenBtnLabel");
    if (launcherTokLbl) {
      if (cfg.enforce_token_limit === false) {
        launcherTokLbl.textContent = "Token: Bebas Lokal";
      } else if (cfg.token_threshold_enabled === false || cfg.token_warning_threshold_pct === 0) {
        launcherTokLbl.textContent = "Token: " + (cfg.max_input_tokens || 2200) + " (Threshold Mati)";
      } else {
        launcherTokLbl.textContent = "Token: " + (cfg.max_input_tokens || 2200) + " (" + (cfg.token_warning_threshold_pct || 85) + "%)";
      }
    }
    var dot = $("modelStatusDot");
    dot.className = "status-dot" + (cfg.provider === "mock" ? "" : (preset && preset.trains_on_free_tier ? " is-warn" : ""));
  }

  // =========================================================================
  // OOC {str} CHANNEL, FULL v1.5 SLASH COMMANDS, & STREAMING TURN EXECUTION
  // =========================================================================
  function appendOocEntry(queryLabel, replyMarkdown) {
    if (!state.graph) return;
    var sid = state.graph.scenario.scenario_id;
    if (!state.oocEntriesByScenario[sid]) state.oocEntriesByScenario[sid] = [];
    state.oocEntriesByScenario[sid].push({
      query: queryLabel,
      reply: replyMarkdown
    });
    renderDiscordChatFeed();
  }

  function updateActiveScenarioConfig(patch) {
    API.setSessionConfig(patch);
    if (state.activeScenarioId) {
      API.setScenarioConfig(state.activeScenarioId, patch);
    }
    updateSessionConfigPill();
  }

  async function handleOocInput(rawText) {
    if (!state.graph) return;
    var sess = API.getScenarioConfig(state.activeScenarioId);
    try {
      var res = await API.executeOoc({
        scenario_id: state.graph.scenario.scenario_id,
        branch_id: state.graph.active_branch_id,
        head_node_id: state.graph.head_node_id,
        ooc_text: rawText,
        llm_config: API.getLLMConfig(),
        session_state: sess
      });
      if (res.updated_session_config) {
        updateActiveScenarioConfig(res.updated_session_config);
      }
      if (res.graph_changed && res.graph) {
        state.graph = res.graph;
        await refreshTelemetryOnly();
        renderAll();
      }
      appendOocEntry(rawText, res.reply_markdown);
    } catch (err) {
      appendOocEntry(rawText, "**[OOC Galat]** " + err.message);
    }
  }

  function isOocOrPythonicInput(raw) {
    var t = raw.trim();
    if (!t) return false;
    if (t.charAt(0) === "{" && t.charAt(t.length - 1) === "}") return true;
    if (/^(?:dict|list|set|tuple)\s*[\{\[\(]/i.test(t)) return true;
    if (/^\[\s*['"]/.test(t)) return true;
    return false;
  }

  function toggleCmdHelperPopover(forceState) {
    var pop = $("cmdHelperPopover");
    if (!pop) return;
    var show = forceState !== undefined ? forceState : (pop.style.display === "none");
    pop.style.display = show ? "flex" : "none";
    if (!show) return;

    pop.textContent = "";
    var hdr = document.createElement("div");
    hdr.style.display = "flex";
    hdr.style.justifyContent = "space-between";
    hdr.style.alignItems = "center";
    var ttl = document.createElement("span");
    ttl.className = "field-label";
    ttl.textContent = "Perintah Cepat v1.5 (/) & Saluran OOC ({teks}) - klik untuk memakai:";
    var clsBtn = document.createElement("button");
    clsBtn.type = "button";
    clsBtn.className = "gk-action-pill";
    clsBtn.textContent = "Tutup";
    clsBtn.addEventListener("click", function () { pop.style.display = "none"; });
    hdr.appendChild(ttl);
    hdr.appendChild(clsBtn);
    pop.appendChild(hdr);

    var grid = document.createElement("div");
    grid.className = "cmd-helper-grid";
    var presets = [
      ["/status", true],
      ["/branch", true],
      ["/snext (Pelan)", "/snext", true],
      ["/fnext (Cepat)", "/fnext", true],
      ["/pov-3", true],
      ["/pov-omni", true],
      ["/mode persona", true],
      ["/sim 8", true],
      ["/sim hold", true],
      ["/sim twist", true],
      ["/recap", true],
      ["/epilog", true],
      ["{tampilkan cabang}", true],
      ["{tampilkan relasi}", true],
      ["{tampilkan jangkar}", true],
      ["{kunci fakta }", false]
    ];
    presets.forEach(function (item) {
      var label = item[0];
      var cmdVal = typeof item[1] === "string" ? item[1] : item[0];
      var autoRun = typeof item[1] === "string" ? item[2] : item[1];
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "choice-chip mono";
      chip.style.fontSize = "11px";
      chip.textContent = label;
      chip.addEventListener("click", function () {
        pop.style.display = "none";
        var inp = $("actionInput");
        inp.value = cmdVal;
        if (autoRun) {
          handleSendTurn();
        } else {
          inp.focus();
        }
      });
      grid.appendChild(chip);
    });
    pop.appendChild(grid);
  }

  function handleSlashCommand(raw) {
    var trimmed = raw.trim();
    var parts = trimmed.split(/\s+/);
    var cmd = parts[0].toLowerCase();
    var arg = parts.slice(1).join(" ").trim();
    var g = state.graph;
    var s = API.getScenarioConfig(state.activeScenarioId);

    if (cmd === "/home") { setAppView("launcher"); return true; }
    if (cmd === "/macro" || cmd === "/macros") { setAppView("macros"); return true; }
    if (cmd === "/folder") { if (homeFolders) homeFolders.openFolderFormModal(null); return true; }
    if (cmd === "/new" || cmd === "/init" || cmd === "/start") { if (newConv) newConv.openNewConversationModal(); return true; }
    if (cmd === "/guide") { openModal("modalGuide"); return true; }
    if (cmd === "/faq") { openModal("modalFaq"); return true; }
    if (cmd === "/terms") { openTcInfo(); return true; }
    if (cmd === "/config" || cmd === "/settings" || cmd === "/menu") { modals.openSessionConfigModal(); return true; }

    if (cmd === "/help") {
      appendOocEntry(
        "/help",
        "**[Daftar Perintah Cepat v1.5]**\n" +
        "- **Navigasi & Status:** `/status`, `/recap`, `/log`, `/diff`, `/home`, `/new`, `/macro`\n" +
        "- **Cabang Git-DAG:** `/branch` (daftar), `/switch <nama>` (pindah), `/switch -c <nama>` (buat & pindah), `/fork <nama>`, `/checkout <Sxx>`, `/merge`, `/archive` (ekspor MD), `/push` (ekspor JSON)\n" +
        "- **Mode & POV:** `/mode prose|rp|persona|tutor`, `/pov <actor_id|1|2|3|omni>`, `/pov-user`, `/pov-3`, `/pov-omni`\n" +
        "- **Tempo & Panjang:** `/pace <1-5>`, `/nnext`, `/snext` (pelan), `/fnext` (cepat), `/len:short|medium|long`, `/stop`\n" +
        "- **Lapisan Sim:** `/sim on|off|<1-10>`, `/sim hold` (tahan 1 giliran), `/sim twist`, `/sim domain`, `/sim log`\n" +
        "- **Memori & Karakter:** `/char`, `/rel`, `/anchor <fakta>`, `/world`, `/effort <low..max>`, `/lang gloss <off|assist|full>`, `/epilog`\n" +
        "- **Saluran OOC Langsung:** Ketik `{pertanyaan atau perintah OOC apa saja}` di dalam kurung kurawal."
      );
      return true;
    }

    if (cmd === "/status" || cmd === "/state") {
      var activeBr = g ? (g.branches.find(function (b) { return b.branch_id === g.active_branch_id; }) || g.branches[0]) : null;
      var headN = g ? g.nodes.find(function (n) { return n.node_id === g.head_node_id; }) : null;
      var clocks = (headN && headN.ticking_clocks) || {};
      var clkStr = Object.keys(clocks).map(function (k) { return "`" + k + "=" + clocks[k] + "`"; }).join(", ") || "tidak ada";
      var brLines = g ? g.branches.map(function (b) {
        return "- `" + b.name + "`" + (b.branch_id === g.active_branch_id ? " **(ACTIVE)**" : "");
      }).join("\n") : "- (belum ada)";
      appendOocEntry(
        cmd,
        "**[STATE SKENARIO - " + (g ? g.scenario.title : "-") + "]**\n" +
        "- **Cabang Aktif:** `" + (activeBr ? activeBr.name : "main") + "` | **HEAD:** `" + (headN ? ("S" + String(headN.turn_index).padStart(2, "0")) : "S00") + "`\n" +
        "- **Mode:** `" + s.play_mode + "`" + (s.rp_id ? (" (`rp_id=" + s.rp_id + "`)") : "") + " | **POV:** `" + s.pov + "`" + (s.pov_char_id ? (" (`" + s.pov_char_id + "`)") : "") + "\n" +
        "- **Tempo:** `" + s.pace + "/5` | **Panjang:** `" + s.response_length + "` | **Effort:** `" + s.effort + "`\n" +
        "- **Lapisan Sim:** `" + (s.sim_enabled ? ("ON (intensitas " + s.sim_intensity + "/10)") : "OFF") + "` | **Needs:** `" + (s.needs_enabled !== false ? "ON" : "OFF") + "` | **Rel Axes:** `" + (s.rel_axes || "core") + "`\n" +
        "- **Batas Waktu (Clocks):** " + clkStr + "\n" +
        "- **Jangkar Kausal Aktif:** `" + (g ? g.causal_anchors.length : 0) + "`\n" +
        "- **Pohon Cabang (Append-Only):**\n" + brLines
      );
      return true;
    }

    if (cmd === "/recap") {
      if (!g) return true;
      var hNode = g.nodes.find(function (n) { return n.node_id === g.head_node_id; });
      var ancList = (g.causal_anchors || []).map(function (a) { return "- " + a.anchor_text; }).join("\n") || "- (belum ada)";
      appendOocEntry(
        "/recap",
        "**[Ringkasan Arc Terkini - S" + String(hNode ? hNode.turn_index : 0).padStart(2, "0") + "]**\n" +
        (hNode && hNode.arc_summary ? hNode.arc_summary : g.scenario.premise) +
        "\n\n**Jangkar Kausal Terkunci:**\n" + ancList
      );
      return true;
    }

    if (cmd === "/log" || cmd === "/history" || cmd === "/snaps") {
      if (!g) return true;
      var chain = getOrderedLineageNodes(g);
      var logLines = chain.map(function (n) {
        return "- **`S" + String(n.turn_index).padStart(2, "0") + "`** (`" + n.node_id.slice(0, 10) + "`): " + n.user_action;
      }).join("\n");
      appendOocEntry(cmd, "**[Riwayat Commit Jalur Aktif]**\n" + logLines);
      return true;
    }

    if (cmd === "/level") {
      var lv = arg.toLowerCase();
      if (lv === "awam") lv = "casual";
      if (lv === "dev") lv = "developer";
      if (lv === "casual" || lv === "power" || lv === "developer") {
        updateActiveScenarioConfig({ user_level: lv });
        if (lv === "developer") { state.verboseEnabled = API.setVerboseEnabled(true); updateVerboseTogglePill(); }
        renderDiscordChatFeed();
        showToast("Tingkat pengguna diubah ke " + lv + ".");
        return true;
      }
      modals.openSessionConfigModal();
      return true;
    }

    if (cmd === "/effort") {
      var ef = arg.toLowerCase();
      if (["low", "medium", "high", "xhigh", "max"].indexOf(ef) !== -1) {
        updateActiveScenarioConfig({ effort: ef });
        showToast("Effort diubah ke " + ef + ".");
        return true;
      }
      modals.openSessionConfigModal();
      return true;
    }

    if (cmd === "/verbose") {
      if (arg === "on") state.verboseEnabled = API.setVerboseEnabled(true);
      else if (arg === "off") state.verboseEnabled = API.setVerboseEnabled(false);
      else state.verboseEnabled = API.setVerboseEnabled(!state.verboseEnabled);
      updateVerboseTogglePill();
      renderDiscordChatFeed();
      showToast("Mode Verbose: " + (state.verboseEnabled ? "AKTIF" : "NONAKTIF"));
      return true;
    }

    if (cmd === "/pace" || cmd === "/tempo") {
      var pNum = parseInt(arg, 10);
      if (pNum >= 1 && pNum <= 5) {
        updateActiveScenarioConfig({ pace: pNum });
        showToast("Tempo adegan diatur ke " + pNum + "/5.");
      } else {
        modals.openSessionConfigModal();
      }
      return true;
    }
    if (cmd === "/nnext") {
      updateActiveScenarioConfig({ pace: 3 });
      $("actionInput").value = arg || "Lanjutkan adegan dengan tempo normal.";
      handleSendTurn();
      return true;
    }
    if (cmd === "/snext") {
      var slower = Math.max(1, (s.pace || 3) - 1);
      updateActiveScenarioConfig({ pace: slower });
      $("actionInput").value = arg || "Perlambat tempo adegan, dalami atmosfer dan detail gestur mikro.";
      handleSendTurn();
      return true;
    }
    if (cmd === "/fnext") {
      var faster = Math.min(5, (s.pace || 3) + 1);
      updateActiveScenarioConfig({ pace: faster });
      $("actionInput").value = arg || "Percepat tempo langsung menuju titik konflik berikutnya.";
      handleSendTurn();
      return true;
    }
    if (cmd.indexOf("/len") === 0) {
      var lenArg = cmd.indexOf(":") !== -1 ? cmd.split(":")[1] : arg.toLowerCase();
      if (["short", "medium", "long"].indexOf(lenArg) !== -1) {
        updateActiveScenarioConfig({ response_length: lenArg });
        showToast("Panjang narasi diatur ke " + lenArg + ".");
        return true;
      }
    }
    if (cmd === "/stop") {
      updateActiveScenarioConfig({ sim_enabled: false });
      appendOocEntry("/stop", "**[Jeda Otonom]** Lapisan Sim dijeda (`OFF`) dan kendali penuh diserahkan kepada Anda.");
      return true;
    }

    if (cmd === "/pov-user" || cmd === "/pov-1") {
      updateActiveScenarioConfig({ pov: "first", pov_char_id: s.rp_id || null });
      showToast("POV diubah ke Orang Pertama (Aku/Saya).");
      return true;
    }
    if (cmd === "/pov-2") {
      updateActiveScenarioConfig({ pov: "second", pov_char_id: null });
      showToast("POV diubah ke Orang Kedua (Anda/Kamu).");
      return true;
    }
    if (cmd === "/pov-3") {
      updateActiveScenarioConfig({ pov: "third", pov_char_id: arg || null });
      showToast("POV diubah ke Orang Ketiga Terbatas" + (arg ? (" (" + arg + ")") : "") + ".");
      return true;
    }
    if (cmd === "/pov-omni") {
      updateActiveScenarioConfig({ pov: "omni", pov_char_id: null });
      showToast("POV diubah ke Narator Serbatahu (Omni).");
      return true;
    }
    if (cmd === "/pov") {
      var pLow = arg.toLowerCase();
      if (!pLow) { modals.openSessionConfigModal(); return true; }
      if (pLow === "1" || pLow === "first") updateActiveScenarioConfig({ pov: "first", pov_char_id: null });
      else if (pLow === "2" || pLow === "second" || pLow === "user") updateActiveScenarioConfig({ pov: "second", pov_char_id: null });
      else if (pLow === "3" || pLow === "third") updateActiveScenarioConfig({ pov: "third", pov_char_id: null });
      else if (pLow === "omni") updateActiveScenarioConfig({ pov: "omni", pov_char_id: null });
      else updateActiveScenarioConfig({ pov: "first", pov_char_id: arg });
      showToast("POV diperbarui: " + arg);
      return true;
    }

    if (cmd === "/branches") {
      handleOocInput("{tampilkan daftar cabang}");
      return true;
    }
    if (cmd === "/switch" || cmd === "/goto") {
      if (!g || !arg) { modals.openForkModal(); return true; }
      if (arg.indexOf("-c ") === 0) {
        var newName = arg.slice(3).trim();
        API.forkBranch({ scenario_id: g.scenario.scenario_id, from_node_id: g.head_node_id, new_branch_name: newName })
          .then(async function (br) {
            state.graph = await API.getGraph(g.scenario.scenario_id, { branch_id: br.branch_id });
            await refreshTelemetryOnly(); renderAll();
            showToast("Cabang '" + br.name + "' dibuat & diaktifkan.");
          }).catch(function (e) { showToast("Gagal switch -c: " + e.message); });
        return true;
      }
      var targetBr = g.branches.find(function (b) { return b.name.toLowerCase() === arg.toLowerCase(); });
      if (targetBr && targetBr.head_node_id) {
        handleCheckout(targetBr.head_node_id, targetBr.branch_id);
      } else {
        showToast("Cabang '" + arg + "' tidak ditemukan.");
      }
      return true;
    }
    if (cmd === "/checkout") {
      if (!g || !arg) return true;
      if (arg.indexOf("-b ") === 0) {
        return handleSlashCommand("/switch -c " + arg.slice(3).trim());
      }
      var turnMatch = arg.match(/^s?(\d+)$/i);
      var targetNode = null;
      if (turnMatch) {
        var tNum = parseInt(turnMatch[1], 10);
        targetNode = g.nodes.find(function (n) { return n.turn_index === tNum && n.branch_id === g.active_branch_id; }) ||
                     g.nodes.find(function (n) { return n.turn_index === tNum; });
      } else {
        targetNode = g.nodes.find(function (n) { return n.node_id.indexOf(arg) === 0; });
      }
      if (targetNode) handleCheckout(targetNode.node_id);
      else showToast("Simpul '" + arg + "' tidak ditemukan.");
      return true;
    }
    if (cmd === "/fork" || cmd === "/branch") {
      if (!arg && cmd === "/branch") {
        handleOocInput("{tampilkan daftar cabang}");
        return true;
      }
      if (arg && g) {
        API.forkBranch({
          scenario_id: g.scenario.scenario_id,
          from_node_id: g.head_node_id,
          new_branch_name: arg
        }).then(async function (br) {
          state.graph = await API.getGraph(g.scenario.scenario_id, { branch_id: br.branch_id });
          await refreshTelemetryOnly();
          renderAll();
          showToast("Cabang '" + br.name + "' dibuat.");
        }).catch(function (err) { showToast("Gagal fork: " + err.message); });
      } else {
        modals.openForkModal();
      }
      return true;
    }
    if (cmd === "/merge" || cmd === "/combine") { modals.openMergeModal(); return true; }
    if (cmd === "/archive") {
      if (g) global.location.href = API.getExportUrl(g.scenario.scenario_id, "md", g.head_node_id);
      return true;
    }
    if (cmd === "/push" || cmd === "/bundle" || cmd === "/export") {
      if (g) global.location.href = API.getExportUrl(g.scenario.scenario_id, "json", g.head_node_id);
      return true;
    }

    if (cmd === "/sim") {
      var sub = arg.toLowerCase();
      if (sub === "off") {
        updateActiveScenarioConfig({ sim_enabled: false });
      } else if (sub === "on") {
        if (s.play_mode === "tutor") { showToast("Mode Tutor selalu menjaga Lapisan Sim dalam kondisi OFF."); return true; }
        updateActiveScenarioConfig({ sim_enabled: true });
      } else if (/^(10|[1-9])$/.test(sub) || sub.indexOf("intensity ") === 0) {
        var numVal = parseInt(sub.replace("intensity ", ""), 10);
        if (s.play_mode === "tutor") { showToast("Ganti mode ke prose, rp, atau persona terlebih dahulu."); return true; }
        updateActiveScenarioConfig({ sim_enabled: true, sim_intensity: numVal });
      } else if (sub === "hold") {
        updateActiveScenarioConfig({ sim_hold_once: true });
        showToast("Sim ditahan khusus untuk 1 giliran berikutnya.");
        return true;
      } else if (sub === "twist") {
        if (s.play_mode === "tutor") { showToast("Plot twist tidak tersedia pada mode Tutor."); return true; }
        updateActiveScenarioConfig({ sim_enabled: true, sim_force_twist: true });
        showToast("Plot twist kausal dijadwalkan untuk giliran berikutnya!");
        return true;
      } else if (sub === "domain") {
        appendOocEntry(
          "/sim domain",
          "**[Pembagian Kendali Sim vs Pengguna (v1.5)]**\n" +
          "- **Dikendalikan Sim (`sim=on`):** Aksi balik layar NPC sesuai Want/Obstacle, pergeseran mood & needs, detak relasi antar-NPC, lingkungan, Jam Berdetak, dan plot twist kausal.\n" +
          "- **Dikendalikan Pengguna (Mutlak):** Pilihan, ucapan, pikiran karakter pengguna, seluruh **Atribut Core**, **Tipe Relasi**, cabang Git-DAG, dan `/epilog`."
        );
        return true;
      } else if (sub === "log") {
        if (!g) return true;
        var chainLog = getOrderedLineageNodes(g).filter(function (n) { return n.turn_index > 0; });
        var pulseLines = chainLog.map(function (n) {
          return "- `S" + String(n.turn_index).padStart(2, "0") + "`: seed `" + (n.sim_pulse_seed || "-") + "`";
        }).join("\n") || "- (Belum ada log sim)";
        appendOocEntry("/sim log", "**[Log Denyut Sim Jalur Aktif]**\n" + pulseLines);
        return true;
      } else {
        modals.openSessionConfigModal();
        return true;
      }
      showToast("Pengaturan Sim diperbarui: " + $("btnSessionConfig").textContent);
      return true;
    }

    if (cmd === "/mode") {
      var mParts = arg.split(/\s+/);
      var m = (mParts[0] || "").toLowerCase();
      var focusActor = mParts[1] || null;
      if (m === "novel") m = "prose";
      if (m === "sim") {
        updateActiveScenarioConfig({ sim_enabled: true });
        showToast("Perintah /mode sim dipetakan ke Sim ON (v1.5).");
        return true;
      }
      if (m === "prose" || m === "rp" || m === "persona" || m === "tutor") {
        var patch = { play_mode: m };
        if (focusActor) patch.rp_id = focusActor;
        updateActiveScenarioConfig(patch);
        showToast("Mode diubah ke " + m + (focusActor ? (" (" + focusActor + ")") : "") + (m === "tutor" ? " (Sim otomatis OFF)." : "."));
        return true;
      }
      modals.openSessionConfigModal();
      return true;
    }

    if (cmd === "/char") {
      if (arg.indexOf("show") === 0) { handleOocInput("{tampilkan daftar karakter}"); return true; }
      modals.openManualStateOverrideModal();
      return true;
    }
    if (cmd === "/rel") {
      if (arg.indexOf("map") === 0 || arg.indexOf("show") === 0) { handleOocInput("{tampilkan jaring relasi}"); return true; }
      modals.openManualStateOverrideModal();
      return true;
    }
    if (cmd === "/anchor" || cmd === "/pin") {
      if (arg) { handleOocInput("{kunci fakta " + arg + "}"); return true; }
      modals.openAddAnchorModal();
      return true;
    }
    if (cmd === "/world") {
      if (!g) return true;
      appendOocEntry(
        "/world",
        "**[Pilar & Aturan Dunia]**\n- **Premis S00:** " + g.scenario.premise + "\n- **Aturan Dunia:** " + g.scenario.world_rules
      );
      return true;
    }
    if (cmd === "/choices") {
      if (arg.toLowerCase() === "off") updateActiveScenarioConfig({ show_choices: false });
      else updateActiveScenarioConfig({ show_choices: true });
      renderChoicesStrip();
      showToast("Pilihan Cepat: " + (arg.toLowerCase() === "off" ? "OFF" : "ON"));
      return true;
    }
    if (cmd === "/lang") {
      if (arg.indexOf("gloss ") === 0) {
        var gm = arg.slice(6).trim().toLowerCase();
        if (["off", "assist", "full"].indexOf(gm) !== -1) {
          updateActiveScenarioConfig({ gloss_mode: gm });
          showToast("Mode glosarium diatur ke " + gm + ".");
          return true;
        }
      }
      modals.openSessionConfigModal();
      return true;
    }
    if (cmd === "/progress") {
      appendOocEntry("/progress", "**[Peta Penguasaan Sokratik (`@socratic-tutor`)]**\nGunakan mode `tutor` lalu jawab pertanyaan mentor per giliran untuk memetakan penguasaan Level 0 sampai 5.");
      return true;
    }
    if (cmd === "/harder" || cmd === "/easier" || cmd === "/tell-me") {
      var tutorDirectives = {
        "/harder": "[OOC Tutor: Naikkan tingkat kesulitan pertanyaan Sokratik berikutnya.]",
        "/easier": "[OOC Tutor: Turunkan ke pertanyaan dasar untuk membangun pemahaman bertahap.]",
        "/tell-me": "[OOC Tutor: Jelaskan langsung konsep pertanyaan saat ini dalam 2-3 kalimat padat, lalu ajukan 1 pertanyaan uji ulang.]"
      };
      $("actionInput").value = tutorDirectives[cmd];
      handleSendTurn();
      return true;
    }
    if (cmd === "/epilog") {
      if (arg === "--confirm" && g) {
        API.forkBranch({ scenario_id: g.scenario.scenario_id, from_node_id: g.head_node_id, new_branch_name: "epilog-1" })
          .then(async function (br) {
            state.graph = await API.getGraph(g.scenario.scenario_id, { branch_id: br.branch_id });
            await refreshTelemetryOnly(); renderAll();
            $("actionInput").value = "Tuliskan adegan epilog penutup yang menyelesaikan nasib seluruh karakter dan utas terbuka secara utuh.";
            handleSendTurn();
          });
        return true;
      }
      appendOocEntry(
        "/epilog",
        "**[Gerbang Epilog (v1.5)]**\nCerita tidak pernah tamat tanpa persetujuan Anda.\n" +
        "- Tentukan nuansa penutup dan nasib karakter yang ingin diselesaikan, lalu ketik **`/epilog --confirm`** untuk membuat cabang `epilog-1` dan menulis adegan penutup penuh."
      );
      return true;
    }

    appendOocEntry(
      cmd,
      "Perintah tidak dikenal: `" + cmd + "`. Ketik `/help` untuk melihat seluruh perintah atau gunakan `{catatan OOC}` untuk bertanya di luar cerita."
    );
    return true;
  }

  async function handleSendTurn() {
    if (state.isSending || !state.graph) return;
    var input = $("actionInput");
    var errEl = $("composerError");
    var actionText = input.value.trim();
    errEl.textContent = "";

    if (!actionText) {
      errEl.textContent = "Masukkan aksi, perintah /, atau pesan OOC {...} terlebih dahulu.";
      input.focus();
      return;
    }

    if (actionText.charAt(0) === "/") {
      if (handleSlashCommand(actionText)) {
        input.value = "";
        return;
      }
    }

    if (isOocOrPythonicInput(actionText)) {
      input.value = "";
      await handleOocInput(actionText);
      return;
    }

    var sessCfg = API.getScenarioConfig(state.activeScenarioId);
    var holdOnce = Boolean(sessCfg.sim_hold_once);
    var forceTwist = Boolean(sessCfg.sim_force_twist);
    if (holdOnce || forceTwist) {
      updateActiveScenarioConfig({ sim_hold_once: false, sim_force_twist: false });
    }

    var abortCtrl = new AbortController();
    state.isSending = true;
    state.sendingStartedAt = Date.now();
    state.activeTurnAbort = abortCtrl;
    state.liveVerbose = createInitialLiveVerbose();
    $("btnSendTurn").disabled = true;
    input.value = "";

    try {
      renderDiscordChatFeed();
      renderChoicesStrip();

      state.sendingTimer = setInterval(function () {
        updateLiveVerboseDom();
      }, 250);

      var turnPayload = {
        scenario_id: state.graph.scenario.scenario_id,
        branch_id: state.graph.active_branch_id,
        parent_node_id: state.graph.head_node_id,
        user_action: actionText,
        llm_config: API.getLLMConfig(),
        user_level: sessCfg.user_level,
        play_mode: sessCfg.play_mode,
        rp_id: sessCfg.rp_id || null,
        sim_enabled: sessCfg.sim_enabled,
        sim_intensity: sessCfg.sim_intensity,
        sim_hold_once: holdOnce,
        sim_force_twist: forceTwist,
        effort: sessCfg.effort,
        pov: sessCfg.pov,
        pov_char_id: sessCfg.pov_char_id || null,
        pace: sessCfg.pace,
        response_length: sessCfg.response_length,
        language: sessCfg.language,
        gloss_mode: sessCfg.gloss_mode || "off",
        needs_enabled: sessCfg.needs_enabled !== false,
        rel_axes: sessCfg.rel_axes || "core",
        boundaries: sessCfg.boundaries,
        show_choices: sessCfg.show_choices,
        verbose: state.verboseEnabled
      };

      var res = await API.executeTurnStream(
        turnPayload,
        {
          onStage: function (ev) {
            applyStageToLiveVerbose(ev);
          },
          onHeartbeat: function (_hb) {
            updateLiveVerboseDom();
          }
        },
        abortCtrl.signal
      );

      state.lastNewNodeId = res.node.node_id;
      if (res.verbose_trace) {
        state.tracesByNodeId[res.node.node_id] = res.verbose_trace;
      }

      state.suggestedChoices = (res.suggested_choices && res.suggested_choices.length)
        ? res.suggested_choices
        : defaultChoicesForSegment(state.graph.scenario.segment);
      state.lastFallbackNotice = res.fallback_notice || null;

      state.graph = await API.getGraph(state.graph.scenario.scenario_id, { head_node_id: res.node.node_id });
      await refreshTelemetryOnly();
      if (res.node.is_fallback) {
        showToast("Safe Fallback aktif: status dunia lama tetap aman.");
      }
    } catch (err) {
      errEl.textContent = "Gagal menjalankan giliran: " + err.message;
      input.value = actionText;
    } finally {
      if (state.sendingTimer) {
        clearInterval(state.sendingTimer);
        state.sendingTimer = null;
      }
      state.activeTurnAbort = null;
      state.liveVerbose = null;
      state.isSending = false;
      $("btnSendTurn").disabled = false;
      renderAll();
    }
  }

  async function handleCheckout(targetNodeId, branchId) {
    if (!state.graph) return;
    try {
      var payload = {
        scenario_id: state.graph.scenario.scenario_id,
        target_node_id: targetNodeId
      };
      if (branchId) payload.branch_id = branchId;
      state.graph = await API.checkoutNode(payload);
      state.lastFallbackNotice = null;
      state.lastNewNodeId = null;
      closeMobileDrawers();
      await refreshTelemetryOnly();
      renderAll();
      showToast("Berpindah ke simpul " + targetNodeId.slice(0, 12));
    } catch (err) {
      showToast("Checkout gagal: " + err.message);
    }
  }


  function executeMacroAction(macro) {
    if (!macro) return;
    var key = macro.action_key;

    if (macro.category === "custom" || key === "custom_command") {
      var cmdText = String(macro.command_text || "").trim();
      if (!cmdText) return;
      if (cmdText.charAt(0) === "/") {
        if (handleSlashCommand(cmdText)) return;
      }
      if (state.activeView !== "workspace") {
        showToast("Buka sebuah percakapan terlebih dahulu untuk menjalankan makro chat '" + macro.label + "'.");
        return;
      }
      var inp = $("actionInput");
      if (inp) {
        inp.value = cmdText;
        inp.focus();
        showToast("Makro '" + macro.label + "' diisikan ke kolom chat.");
      }
      return;
    }

    if (key === "new_conversation") {
      if (newConv) newConv.openNewConversationModal();
    } else if (key === "new_branch") {
      if (state.activeView !== "workspace" || !state.graph) {
        showToast("Buka percakapan terlebih dahulu untuk menambah cabang baru.");
        return;
      }
      if (modals) modals.openForkModal();
    } else if (key === "new_folder") {
      if (homeFolders) homeFolders.openFolderFormModal(null);
    } else if (key === "open_launcher") {
      setAppView("launcher");
    } else if (key === "toggle_rail") {
      if (uiInter) uiInter.toggleRailStretch();
    } else if (key === "toggle_inspector") {
      if (state.activeView === "workspace") {
        state.inspectorCollapsed = !state.inspectorCollapsed;
        var shell = $("cockpitShell");
        if (shell) shell.classList.toggle("is-inspector-collapsed", state.inspectorCollapsed);
      }
    } else if (key === "edit_memory") {
      if (state.activeView === "workspace" && modals) modals.openManualStateOverrideModal();
    } else if (key === "open_model") {
      if (modals) modals.openModelModal();
    } else if (key === "toggle_verbose") {
      state.verboseEnabled = API.setVerboseEnabled(!state.verboseEnabled);
      updateVerboseTogglePill();
      if (state.activeView === "workspace" && state.graph) renderDiscordChatFeed();
      showToast("Log Verbose: " + (state.verboseEnabled ? "Aktif" : "Mati"));
    } else if (key === "cycle_view") {
      if (state.activeView !== "workspace") return;
      var order = ["chat", "split", "graph"];
      var nextMode = order[(order.indexOf(state.viewMode) + 1) % order.length];
      state.viewMode = nextMode;
      document.querySelectorAll("[data-view-mode]").forEach(function (t) {
        t.classList.toggle("is-active", t.getAttribute("data-view-mode") === nextMode);
      });
      $("workspaceBody").className = "workspace-body mode-" + nextMode;
      if (state.graph && nextMode !== "chat") renderDAGPanel();
    } else if (key === "open_macros") {
      setAppView(state.activeView === "macros" ? (state.lastNonMacroView || "launcher") : "macros");
    }
  }

  // =========================================================================
  // EVENT WIRING
  // =========================================================================
  function wireEvents() {
    document.querySelectorAll("[data-close-modal]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        closeModal(btn.getAttribute("data-close-modal"));
      });
    });

    document.querySelectorAll(".modal-backdrop").forEach(function (bd) {
      bd.addEventListener("click", function (ev) {
        if (ev.target !== bd) return;
        if (bd.id === "modalTc" && !API.isTcAccepted()) return;
        closeModal(bd.id);
      });
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape") return;
      ["modalImpact", "modalForm", "modalModel", "modalFaq", "modalNewConv", "modalGuide"].forEach(closeModal);
      if (API.isTcAccepted()) closeModal("modalTc");
      closeActionsDropdown();
      if (uiInter) { uiInter.closeContextMenu(); uiInter.hideTooltip(); }
      closeMobileDrawers();
    });

    var drawerBd = $("drawerBackdrop");
    if (drawerBd) drawerBd.addEventListener("click", closeMobileDrawers);

    var sessBtn = $("btnSessionConfig");
    if (sessBtn) sessBtn.addEventListener("click", function () { modals.openSessionConfigModal(); });

    var verbBtn = $("btnVerboseToggle");
    if (verbBtn) {
      verbBtn.addEventListener("click", function () {
        state.verboseEnabled = API.setVerboseEnabled(!state.verboseEnabled);
        updateVerboseTogglePill();
        if (state.isSending) {
          updateLiveVerboseDom();
        } else if (state.graph) {
          renderDiscordChatFeed();
        }
        showToast("Mode Verbose: " + (state.verboseEnabled ? "AKTIF" : "NONAKTIF"));
      });
    }

    $("btnConfirmImpact").addEventListener("click", function () {
      if (typeof state.pendingConfirmFn === "function") state.pendingConfirmFn();
    });

    document.querySelectorAll("[data-view-mode]").forEach(function (tab) {
      tab.addEventListener("click", function () {
        state.viewMode = tab.getAttribute("data-view-mode");
        document.querySelectorAll("[data-view-mode]").forEach(function (t) {
          t.classList.toggle("is-active", t === tab);
        });
        $("workspaceBody").className = "workspace-body mode-" + state.viewMode;
        if (state.graph && state.viewMode !== "chat") renderDAGPanel();
      });
    });

    document.querySelectorAll("[data-dag-submode]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.dagSubmode = btn.getAttribute("data-dag-submode");
        document.querySelectorAll("[data-dag-submode]").forEach(function (b) {
          b.classList.toggle("is-active", b === btn);
        });
        renderDAGPanel();
      });
    });

    document.querySelectorAll("[data-insp-tab]").forEach(function (tab) {
      tab.addEventListener("click", function () {
        state.inspTab = tab.getAttribute("data-insp-tab");
        document.querySelectorAll("[data-insp-tab]").forEach(function (t) {
          t.classList.toggle("is-active", t === tab);
        });
        document.querySelectorAll(".insp-pane").forEach(function (p) {
          p.classList.toggle("is-active", p.id === "inspPane-" + state.inspTab);
        });
        if (state.graph) {
          if (state.inspTab === "relations") RelView.render($("relationCanvas"), state.graph.actor_cores, state.graph.relation_edges);
          if (state.inspTab === "telemetry" && state.telemetry) TelemetryView.render($("telemetryChart"), state.telemetry);
        }
      });
    });

    $("btnToggleLeftDrawer").addEventListener("click", function () {
      $("rightInspector").classList.remove("is-drawer-open");
      var opened = $("leftSidebar").classList.toggle("is-drawer-open");
      $("drawerBackdrop").classList.toggle("is-open", opened);
    });
    $("btnToggleRightDrawer").addEventListener("click", function () {
      $("leftSidebar").classList.remove("is-drawer-open");
      var opened = $("rightInspector").classList.toggle("is-drawer-open");
      $("drawerBackdrop").classList.toggle("is-open", opened);
    });

    $("btnSendTurn").addEventListener("click", handleSendTurn);
    $("actionInput").addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        handleSendTurn();
      }
    });

    $("btnQuickFork").addEventListener("click", function () { modals.openForkModal(); });
    $("btnAddAnchor").addEventListener("click", function () { modals.openAddAnchorModal(); });
    $("btnComposerAnchor").addEventListener("click", function () { modals.openAddAnchorModal(); });
    var actBtn = $("btnWorkspaceActions");
    var actMenu = $("workspaceActionsMenu");
    if (actBtn && actMenu) {
      actBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var opened = actMenu.classList.toggle("is-open");
        actBtn.setAttribute("aria-expanded", opened ? "true" : "false");
      });
      document.addEventListener("click", function (ev) {
        var wrap = $("workspaceActionsWrap");
        if (wrap && !wrap.contains(ev.target)) {
          closeActionsDropdown();
        }
      });
    }

    var inspToggleDesktop = $("btnToggleInspectorDesktop");
    if (inspToggleDesktop) {
      inspToggleDesktop.addEventListener("click", function () {
        state.inspectorCollapsed = !state.inspectorCollapsed;
        var shell = $("cockpitShell");
        if (shell) shell.classList.toggle("is-inspector-collapsed", state.inspectorCollapsed);
      });
    }

    var launcherLeftDrawer = $("btnLauncherLeftDrawer");
    if (launcherLeftDrawer) {
      launcherLeftDrawer.addEventListener("click", function () {
        $("rightInspector").classList.remove("is-drawer-open");
        var opened = $("leftSidebar").classList.toggle("is-drawer-open");
        $("drawerBackdrop").classList.toggle("is-open", opened);
      });
    }

    var menuSessBtn = $("btnMenuSessionCfg");
    if (menuSessBtn) {
      menuSessBtn.addEventListener("click", function () {
        closeActionsDropdown();
        modals.openSessionConfigModal();
      });
    }

    var menuVerbBtn = $("btnMenuVerbose");
    if (menuVerbBtn) {
      menuVerbBtn.addEventListener("click", function () {
        closeActionsDropdown();
        state.verboseEnabled = API.setVerboseEnabled(!state.verboseEnabled);
        updateVerboseTogglePill();
        if (state.isSending) updateLiveVerboseDom();
        else if (state.graph && state.activeView === "workspace") renderDiscordChatFeed();
        showToast("Log Verbose: " + (state.verboseEnabled ? "Aktif" : "Mati"));
      });
    }

    $("btnTopMerge").addEventListener("click", function () { closeActionsDropdown(); modals.openMergeModal(); });
    $("btnTopEditMem").addEventListener("click", function () { closeActionsDropdown(); modals.openManualStateOverrideModal(); });
    $("btnEditRelationsQuick").addEventListener("click", function () { modals.openManualStateOverrideModal(); });
    $("btnHubEditState").addEventListener("click", function () { modals.openManualStateOverrideModal(); });
    $("btnHubAddAnchor").addEventListener("click", function () { modals.openAddAnchorModal(); });
    $("btnHubMergeBranch").addEventListener("click", function () { modals.openMergeModal(); });
    $("btnHubDeleteBranch").addEventListener("click", function () {
      if (!state.graph) return;
      var activeBr = state.graph.branches.find(function (b) { return b.branch_id === state.graph.active_branch_id; });
      if (activeBr) modals.triggerDeleteBranch(activeBr.branch_id, activeBr.name);
    });

    $("btnExportMd").addEventListener("click", function () {
      closeActionsDropdown();
      if (!state.graph) return;
      global.location.href = API.getExportUrl(state.graph.scenario.scenario_id, "md", state.graph.head_node_id);
    });
    $("btnExportJson").addEventListener("click", function () {
      closeActionsDropdown();
      if (!state.graph) return;
      global.location.href = API.getExportUrl(state.graph.scenario.scenario_id, "json", state.graph.head_node_id);
    });

    $("railBtnModel").addEventListener("click", function () { modals.openModelModal(); });
    $("btnOpenModelDock").addEventListener("click", function () { modals.openModelModal(); });
    var bLaunchTok = $("btnLauncherTokenCfg");
    if (bLaunchTok) bLaunchTok.addEventListener("click", function () { modals.openModelModal({ focusSection: "tokens" }); });
    var bMenuTok = $("btnMenuTokenCfg");
    if (bMenuTok) bMenuTok.addEventListener("click", function () { closeActionsDropdown(); modals.openModelModal({ focusSection: "tokens" }); });
    var bCompTok = $("composerTokenBadge");
    if (bCompTok) bCompTok.addEventListener("click", function () { modals.openModelModal({ focusSection: "tokens" }); });
    var bTelTok = $("btnTelemetryTokenCfg");
    if (bTelTok) bTelTok.addEventListener("click", function () { modals.openModelModal({ focusSection: "tokens" }); });
    var bQuickTh = $("btnQuickToggleThreshold");
    if (bQuickTh) {
      bQuickTh.addEventListener("click", async function () {
        var cur = API.getLLMConfig();
        var nextEnabled = !(cur.token_threshold_enabled !== false && (cur.token_warning_threshold_pct || 0) > 0);
        API.setLLMConfig({
          enforce_token_limit: true,
          token_threshold_enabled: nextEnabled,
          token_warning_threshold_pct: nextEnabled ? 85 : 0
        });
        updateModelDock();
        await refreshTelemetryOnly();
        renderAll();
        showToast(nextEnabled ? "Threshold peringatan token diaktifkan (85%)." : "Threshold peringatan token dimatikan.");
      });
    }
    var bCmdHelp = $("btnComposerCmdHelp");
    if (bCmdHelp) {
      bCmdHelp.addEventListener("click", function () { toggleCmdHelperPopover(); });
    }
    var bBrandHome = $("railBrandHome");
    if (bBrandHome) bBrandHome.addEventListener("click", function () { setAppView("launcher"); });
    var bRailHome = $("railBtnHome");
    if (bRailHome) bRailHome.addEventListener("click", function () { setAppView("launcher"); });
    var bRailMac = $("railBtnMacros");
    if (bRailMac) bRailMac.addEventListener("click", function () { setAppView("macros"); });
    var bLaunchMac = $("btnLauncherMacros");
    if (bLaunchMac) bLaunchMac.addEventListener("click", function () { setAppView("macros"); });
    var bMenuMac = $("btnMenuMacros");
    if (bMenuMac) bMenuMac.addEventListener("click", function () { closeActionsDropdown(); setAppView("macros"); });
    var bMacBack = $("btnMacrosBack");
    if (bMacBack) bMacBack.addEventListener("click", function () { setAppView(state.lastNonMacroView || "launcher"); });
    var bMacDrawer = $("btnMacrosLeftDrawer");
    if (bMacDrawer) bMacDrawer.addEventListener("click", function () { if (uiInter) uiInter.toggleRailStretch(); });
    var bActScnMenu = $("btnActiveScenarioMenu");
    if (bActScnMenu) {
      bActScnMenu.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (!state.graph || !uiInter) return;
        var r = bActScnMenu.getBoundingClientRect();
        uiInter.openScenarioContextMenu(state.graph.scenario, r.right + 4, r.bottom + 4);
      });
    }
    $("railBtnNewConv").addEventListener("click", function () { if (newConv) newConv.openNewConversationModal(); });
    $("btnSidebarNewConv").addEventListener("click", function () { if (newConv) newConv.openNewConversationModal(); });
    $("railBtnGuide").addEventListener("click", function () { openModal("modalGuide"); });
    $("btnDeleteScenario").addEventListener("click", function () {
      if (!state.graph) return;
      modals.triggerDeleteScenario(state.graph.scenario.scenario_id, state.graph.scenario.title);
    });
    $("railBtnFaq").addEventListener("click", function () { openModal("modalFaq"); });
    $("railBtnTc").addEventListener("click", openTcInfo);
  }

  async function boot() {
    hydrateIcons(document);
    modals = global.WhenyhhModals.create({
      API: API,
      state: state,
      $: $,
      showToast: showToast,
      openModal: openModal,
      closeModal: closeModal,
      renderAll: renderAll,
      loadScenario: loadScenario,
      refreshTelemetryOnly: refreshTelemetryOnly,
      updateModelDock: updateModelDock,
      updateSessionConfigPill: updateSessionConfigPill
    });
    modals.wireModelModalEvents();
    newConv = global.WhenyhhNewConv.create({
      API: API,
      state: state,
      $: $,
      showToast: showToast,
      openModal: openModal,
      closeModal: closeModal,
      loadScenario: openConversation,
      updateModelDock: updateModelDock,
      updateSessionConfigPill: updateSessionConfigPill,
      updateVerboseTogglePill: updateVerboseTogglePill,
      onScenarioListChanged: async function () {
        await refreshFoldersAndScenarios();
      if (macrosCtrl) await macrosCtrl.loadMacros();
        renderAll();
      }
    });
    newConv.wireWizardEvents();
    uiInter = global.WhenyhhUIInteractions.create({
      API: API,
      Icons: Icons,
      state: state,
      $: $,
      showToast: showToast,
      openModal: openModal,
      closeModal: closeModal,
      openConversation: openConversation,
      refreshFoldersAndScenarios: refreshFoldersAndScenarios,
      renderAll: renderAll,
      getModals: function () { return modals; },
      getHomeFolders: function () { return homeFolders; }
    });
    uiInter.initStretchablePanes();
    uiInter.wireGlobalCloseListeners();

    macrosCtrl = global.WhenyhhMacros.create({
      API: API,
      Icons: Icons,
      state: state,
      $: $,
      showToast: showToast,
      executeAction: executeMacroAction
    });
    macrosCtrl.wireMacrosEvents();

    homeFolders = global.WhenyhhHomeFolders.create({
      API: API,
      Icons: Icons,
      state: state,
      $: $,
      showToast: showToast,
      openModal: openModal,
      closeModal: closeModal,
      openConversation: openConversation,
      openNewConvWizard: function (opts) { if (newConv) newConv.openNewConversationModal(opts); },
      openModelModal: function () { if (modals) modals.openModelModal(); },
      refreshFoldersAndScenarios: refreshFoldersAndScenarios,
      renderAll: renderAll,
      getUI: function () { return uiInter; }
    });
    homeFolders.wireHomeAndFolderEvents();
    wireEvents();
    initTcGate();
    await loadOptionalOfflineVendors();
    await loadInitialData();
  }

  document.addEventListener("DOMContentLoaded", boot);
})(window);
