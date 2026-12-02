/* Whenyhh.ai New Conversation Wizard (Level & Guide, Cerita, Percakapan, LLM, Misc) */
(function (global) {
  "use strict";

  var STARTER_TEMPLATES = {
    blank: {
      title: "",
      segment: "umum",
      premise: "",
      world_rules: "",
      opening_narrative: "",
      anchors: "",
      clocks: "",
      play_mode: "prose",
      sim_enabled: true,
      sim_intensity: 5,
      actors: []
    },
    interview: {
      title: "Latihan Wawancara Magang Software Engineer",
      segment: "umum",
      premise: "Anda sedang mengikuti wawancara teknis tahap akhir untuk posisi magang Backend Python. Dua pewawancara menguji pemahaman arsitektur, kejujuran terhadap kelemahan teknis, serta kemampuan menjelaskan keputusan desain secara runtut.",
      world_rules: "Berikan pertanyaan tajam dan realistis. Jika mode Tutor dipilih, ajukan satu pertanyaan Sokratik per giliran untuk menguji pemahaman pengguna.",
      opening_narrative: "Ruang rapat virtual sudah terbuka. Dika, Engineering Lead, menyapa singkat sambil membuka catatan portofolio Anda di layar, sementara Mira dari tim HR menyiapkan daftar pertanyaan studi kasus kerja tim.",
      anchors: "Posisi yang dilamar adalah Magang Backend Python selama 4 bulan\nWawancara memiliki 5 sesi pertanyaan utama",
      clocks: "sisa_sesi_wawancara: 5",
      play_mode: "tutor",
      sim_enabled: false,
      sim_intensity: 3,
      actors: [
        {
          name: "Dika",
          role: "Engineering Lead",
          core_identity: "Menghargai kejelasan logika, keterbukaan mengakui hal yang belum tahu, dan cara debugging terstruktur.",
          voice_anchor: "Singkat, analitis, fokus pada contoh nyata.",
          location: "Ruang Wawancara",
          short_goal: "Menguji kedalaman pemahaman teknis kandidat"
        },
        {
          name: "Mira",
          role: "Tech Recruiter HR",
          core_identity: "Memperhatikan komunikasi kolaboratif, manajemen tenggat, dan kecocokan budaya tim.",
          voice_anchor: "Ramah, terstruktur, menggali contoh pengalaman.",
          location: "Ruang Wawancara",
          short_goal: "Menilai cara kandidat menghadapi konflik tim"
        }
      ]
    },
    policy: {
      title: "Forum Uji Publik Zona Bebas Emisi Kota",
      segment: "kebijakan",
      premise: "Pemerintah daerah mengusulkan zona rendah emisi di koridor pusat kota mulai kuartal depan. Pelaku UMKM logistik, pengemudi angkutan harian, dan dinas perhubungan bertemu untuk merundingkan skema transisi agar tidak memicu gejolak sosial.",
      world_rules: "Simulasi kebijakan eksploratif non-preskriptif (human-in-the-loop). Tunjukkan pertukaran kepentingan nyata antar-pihak secara berimbang.",
      opening_narrative: "Sidang uji publik dibuka di balai kota. Pak Arman mewakili asosiasi pedagang pasar membawa hitungan biaya angkut harian, sementara Bu Laila dari Dinas Perhubungan memaparkan data kualitas udara enam bulan terakhir.",
      anchors: "Batas pengesahan rancangan peraturan tinggal 4 pekan\nArmada angkutan listrik kota baru mencakup 30 persen rute utama",
      clocks: "pekan_pengesahan: 4",
      play_mode: "prose",
      sim_enabled: true,
      sim_intensity: 5,
      actors: [
        {
          name: "Pak Arman",
          role: "Ketua Asosiasi Pedagang UMKM",
          core_identity: "Melindungi kelancaran pasokan pagi dan mencegah lonjakan biaya distribusi pedagang kecil.",
          voice_anchor: "Tegas, membawa data harga lapangan.",
          location: "Balai Kota",
          short_goal: "Mendapatkan pengecualian jam bongkar muat pagi"
        },
        {
          name: "Bu Laila",
          role: "Kepala Bidang Dinas Perhubungan",
          core_identity: "Mengejar target penurunan polusi udara dengan skema bertahap yang bisa diawasi.",
          voice_anchor: "Formal, berbasis indikator, terbuka pada uji coba.",
          location: "Balai Kota",
          short_goal: "Menyetujui jadwal uji coba tanpa penundaan total"
        }
      ]
    },
    mystery: {
      title: "Misteri Naskah Hilang di Perpustakaan Tua",
      segment: "kreator",
      premise: "Hujan deras mengguyur kota tua saat ruang koleksi langka terkunci dari dalam, namun satu bundel manuskrip peta abad ke-19 lenyap dari lemari kaca. Hanya dua orang yang memegang jadwal piket malam itu.",
      world_rules: "Fiksi investigasi dengan konsistensi bukti fisik yang ketat. Biarkan petunjuk dan kecurigaan berkembang alami mengikuti pilihan pertanyaan pengguna.",
      opening_narrative: "Lampu gantung ruang baca berkedip pelan. Lemari kaca koleksi langka berdiri kosong tanpa goresan paksa, sementara secarik kertas bertanda tinta biru tertinggal di dekat meja katalog.",
      anchors: "Lemari kaca terbuka tanpa kerusakan kunci\nSecarik kertas bertanda tinta biru ditemukan di meja katalog",
      clocks: "jam_menuju_audit_pagi: 6",
      play_mode: "rp",
      sim_enabled: true,
      sim_intensity: 6,
      actors: [
        {
          name: "Sinta",
          role: "Kurator Arsip Langka",
          core_identity: "Sangat protektif terhadap koleksi, gelisah karena baru saja menolak tawaran kolektor gelap.",
          voice_anchor: "Halus, teliti, sesekali menyembunyikan kecemasan.",
          location: "Ruang Koleksi Langka",
          short_goal: "Menemukan manuskrip sebelum laporan ke dewan yayasan"
        },
        {
          name: "Bram",
          role: "Penjaga Malam Perpustakaan",
          core_identity: "Hafal setiap suara lorong dan jadwal tamu, namun tidak mudah percaya pada orang luar.",
          voice_anchor: "Singkat, terus terang, pengamat jeli.",
          location: "Lorong Utama",
          short_goal: "Membuktikan dirinya tidak terlibat hilangnya naskah"
        }
      ]
    }
  };

  function createNewConvController(ctx) {
    var API = ctx.API;
    var state = ctx.state;
    var $ = ctx.$;
    var showToast = ctx.showToast;
    var openModal = ctx.openModal;
    var closeModal = ctx.closeModal;
    var loadScenario = ctx.loadScenario;
    var updateModelDock = ctx.updateModelDock;
    var updateSessionConfigPill = ctx.updateSessionConfigPill;
    var updateVerboseTogglePill = ctx.updateVerboseTogglePill;
    var onScenarioListChanged = ctx.onScenarioListChanged;

    var wizardState = {
      activeTab: "profile",
      userLevel: "casual",
      actors: []
    };

    function switchTab(tabName) {
      wizardState.activeTab = tabName;
      document.querySelectorAll("[data-wizard-tab]").forEach(function (t) {
        t.classList.toggle("is-active", t.getAttribute("data-wizard-tab") === tabName);
      });
      document.querySelectorAll(".wizard-pane").forEach(function (p) {
        p.classList.toggle("is-active", p.id === "wizardPane-" + tabName);
      });
    }

    function applyLevelVisibility(level) {
      wizardState.userLevel = level;
      document.querySelectorAll("[data-nc-level]").forEach(function (card) {
        card.classList.toggle("is-selected", card.getAttribute("data-nc-level") === level);
      });
      var guideCard = $("ncCasualGuideCard");
      if (guideCard) {
        guideCard.style.display = (level === "casual") ? "flex" : "none";
      }
      var showPower = level === "power" || level === "developer";
      document.querySelectorAll("#modalNewConv [data-level-min='power']").forEach(function (el) {
        el.style.display = showPower ? "" : "none";
      });
      if (level === "developer") {
        $("ncVerbose").checked = true;
      }
    }

    function renderActorEditors() {
      var list = $("ncActorList");
      list.textContent = "";
      if (wizardState.actors.length === 0) {
        var note = document.createElement("div");
        note.style.fontSize = "12px";
        note.style.color = "var(--text-muted)";
        note.textContent = "Belum ada aktor kustom. Anda bisa membiarkan kosong (2 aktor awal otomatis dibuat) atau klik + Tambah Aktor.";
        list.appendChild(note);
        return;
      }

      wizardState.actors.forEach(function (actor, idx) {
        var card = document.createElement("div");
        card.className = "actor-editor-card";

        var head = document.createElement("div");
        head.className = "actor-editor-head";
        var lbl = document.createElement("span");
        lbl.textContent = "Aktor #" + (idx + 1);
        var rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "gk-action-pill";
        rmBtn.textContent = "Hapus";
        rmBtn.addEventListener("click", function () {
          wizardState.actors.splice(idx, 1);
          renderActorEditors();
        });
        head.appendChild(lbl);
        head.appendChild(rmBtn);
        card.appendChild(head);

        var row1 = document.createElement("div");
        row1.className = "field-row-2";
        var nameInp = document.createElement("input");
        nameInp.className = "field-input";
        nameInp.placeholder = "Nama karakter (wajib)";
        nameInp.value = actor.name || "";
        nameInp.addEventListener("input", function () { actor.name = nameInp.value; });

        var roleInp = document.createElement("input");
        roleInp.className = "field-input";
        roleInp.placeholder = "Peran / Jabatan";
        roleInp.value = actor.role || "";
        roleInp.addEventListener("input", function () { actor.role = roleInp.value; });
        row1.appendChild(nameInp);
        row1.appendChild(roleInp);
        card.appendChild(row1);

        var row2 = document.createElement("div");
        row2.className = "field-row-2";
        var idInp = document.createElement("input");
        idInp.className = "field-input";
        idInp.placeholder = "Sifat / Identitas Core permanen";
        idInp.value = actor.core_identity || "";
        idInp.addEventListener("input", function () { actor.core_identity = idInp.value; });

        var voiceInp = document.createElement("input");
        voiceInp.className = "field-input";
        voiceInp.placeholder = "Gaya bicara (Voice Anchor)";
        voiceInp.value = actor.voice_anchor || "";
        voiceInp.addEventListener("input", function () { actor.voice_anchor = voiceInp.value; });
        row2.appendChild(idInp);
        row2.appendChild(voiceInp);
        card.appendChild(row2);

        var row3 = document.createElement("div");
        row3.className = "field-row-2";
        var locInp = document.createElement("input");
        locInp.className = "field-input";
        locInp.placeholder = "Lokasi awal";
        locInp.value = actor.location || "";
        locInp.addEventListener("input", function () { actor.location = locInp.value; });

        var goalInp = document.createElement("input");
        goalInp.className = "field-input";
        goalInp.placeholder = "Tujuan jangka pendek";
        goalInp.value = actor.short_goal || "";
        goalInp.addEventListener("input", function () { actor.short_goal = goalInp.value; });
        row3.appendChild(locInp);
        row3.appendChild(goalInp);
        card.appendChild(row3);

        list.appendChild(card);
      });
    }

    function applyTemplate(tplKey) {
      var tpl = STARTER_TEMPLATES[tplKey] || STARTER_TEMPLATES.blank;
      document.querySelectorAll("[data-nc-tpl]").forEach(function (c) {
        c.classList.toggle("is-selected", c.getAttribute("data-nc-tpl") === tplKey);
      });
      $("ncTitle").value = tpl.title;
      $("ncSegment").value = tpl.segment;
      $("ncPremise").value = tpl.premise;
      $("ncWorldRules").value = tpl.world_rules;
      $("ncOpening").value = tpl.opening_narrative;
      $("ncAnchors").value = tpl.anchors;
      $("ncClocks").value = tpl.clocks;
      $("ncPlayMode").value = tpl.play_mode;
      $("ncSimEnabled").value = tpl.sim_enabled ? "on" : "off";
      $("ncSimIntensity").value = String(tpl.sim_intensity);
      syncSimPresetSelection(tpl.sim_intensity);
      syncTutorSimLock();
      wizardState.actors = (tpl.actors || []).map(function (a) { return Object.assign({}, a); });
      renderActorEditors();
      if (tplKey !== "blank") {
        showToast("Template '" + tpl.title + "' dimuat ke Tab Config Cerita.");
      }
    }

    function syncSimPresetSelection(val) {
      var num = parseInt(val, 10) || 5;
      document.querySelectorAll("[data-sim-preset]").forEach(function (btn) {
        btn.classList.toggle("is-selected", parseInt(btn.getAttribute("data-sim-preset"), 10) === num);
      });
    }

    function syncTutorSimLock() {
      var isTutor = $("ncPlayMode").value === "tutor";
      if (isTutor) $("ncSimEnabled").value = "off";
      $("ncSimEnabled").disabled = isTutor;
      var simOff = isTutor || $("ncSimEnabled").value === "off";
      $("ncSimIntensity").disabled = simOff;
    }

    function populateLlmPresets() {
      var sel = $("ncLlmProvider");
      sel.textContent = "";
      Object.keys(state.presets || {}).forEach(function (key) {
        var opt = document.createElement("option");
        opt.value = key;
        opt.textContent = state.presets[key].label;
        sel.appendChild(opt);
      });
      var hwSel = $("ncHardwareProfile");
      if (hwSel) {
        hwSel.textContent = "";
        var profiles = state.hardwareProfiles || {};
        Object.keys(profiles).forEach(function (k) {
          var o = document.createElement("option");
          o.value = k;
          o.textContent = profiles[k].label;
          hwSel.appendChild(o);
        });
      }
    }

    function syncLlmProviderUI(providerKey, resetDefaults) {
      var preset = (state.presets || {})[providerKey];
      var banner = $("ncLlmPrivacyBanner");
      var cloudRow = $("ncCloudConsentRow");
      var cloudCb = $("ncCloudConsentCb");
      if (preset) {
        banner.textContent = preset.privacy_note;
        banner.className = "risk-banner " + (preset.trains_on_free_tier ? "is-danger" : (preset.is_local ? "is-info" : "is-warning"));
        if (resetDefaults) {
          $("ncLlmBaseUrl").value = preset.base_url;
          $("ncLlmModel").value = preset.default_model;
          if (cloudCb) cloudCb.checked = false;
        }
        $("ncLlmApiKeyGroup").style.display = (providerKey === "mock") ? "none" : "flex";
        var isCloud = preset.is_local === false;
        cloudRow.style.display = isCloud ? "flex" : "none";
        if (!isCloud && cloudCb) cloudCb.checked = false;
      }
    }

    function syncNcTokenToggles() {
      var disLim = Boolean($("ncDisableTokenLimits") && $("ncDisableTokenLimits").checked);
      var disTh = disLim || Boolean($("ncDisableThreshold") && $("ncDisableThreshold").checked);
      if ($("ncDisableThreshold") && disLim) $("ncDisableThreshold").checked = true;
      if ($("ncDisableThreshold")) $("ncDisableThreshold").disabled = disLim;
      ["ncLlmMaxIn", "ncLlmMaxOut", "ncLlmReasoningBudget"].forEach(function (id) {
        if ($(id)) $(id).disabled = disLim;
      });
      if ($("ncLlmThresh")) $("ncLlmThresh").disabled = disTh;
    }

    function readLlmTabConfig() {
      var cur = API.getLLMConfig();
      var disLim = Boolean($("ncDisableTokenLimits") && $("ncDisableTokenLimits").checked);
      var rawPct = parseInt($("ncLlmThresh").value, 10);
      var disTh = disLim || Boolean($("ncDisableThreshold") && $("ncDisableThreshold").checked) || rawPct === 0;
      var maxIn = Math.max(1200, Math.min(32768, parseInt($("ncLlmMaxIn").value, 10) || cur.max_input_tokens || 2200));
      var maxOut = Math.max(256, Math.min(16384, parseInt($("ncLlmMaxOut").value, 10) || cur.max_output_tokens || 1024));
      var rawCtx = parseInt($("ncLlmNumCtx").value, 10) || cur.num_ctx || 4096;
      var hwKey = ($("ncHardwareProfile") && $("ncHardwareProfile").value) || cur.hardware_profile || "vram_8gb";
      var hwProf = (state.hardwareProfiles || {})[hwKey];
      return {
        provider: $("ncLlmProvider").value || "mock",
        base_url: $("ncLlmBaseUrl").value.trim() || "mock://local",
        model: $("ncLlmModel").value.trim() || "whenyhh-mock-v1",
        num_ctx: disLim ? Math.max(2048, Math.min(131072, rawCtx)) : Math.max(2048, Math.min(131072, Math.max(rawCtx, maxIn + maxOut))),
        max_input_tokens: maxIn,
        max_output_tokens: maxOut,
        reasoning_budget: Math.max(0, Math.min(8192, parseInt($("ncLlmReasoningBudget").value, 10) || 0)),
        token_warning_threshold_pct: disTh ? 0 : Math.max(50, Math.min(99, isNaN(rawPct) ? 85 : rawPct)),
        token_threshold_enabled: !disTh,
        enforce_token_limit: !disLim,
        sliding_window_turns: (hwProf && hwProf.sliding_window_turns) || cur.sliding_window_turns || 2,
        max_anchors: (hwProf && hwProf.max_anchors) || cur.max_anchors || 10,
        hardware_profile: hwKey,
        gpu_vram_gb: Math.max(0, Math.min(256, parseInt($("ncGpuVram").value, 10) || 0)),
        system_ram_gb: Math.max(4, Math.min(1024, parseInt($("ncSystemRam").value, 10) || 16)),
        temperature: parseFloat($("ncLlmTemp").value) || 0.7,
        disable_thinking: $("ncLlmNoThink").checked
      };
    }

    function parseClocksText(raw) {
      var result = {};
      String(raw || "").split("\n").forEach(function (line) {
        var trimmed = line.trim();
        if (!trimmed) return;
        var sep = trimmed.indexOf(":");
        if (sep === -1) sep = trimmed.indexOf("=");
        if (sep === -1) return;
        var k = trimmed.slice(0, sep).trim();
        var v = parseInt(trimmed.slice(sep + 1).trim(), 10);
        if (k && !isNaN(v) && v >= 0) {
          result[k] = v;
        }
      });
      return result;
    }

    function populateFolderSelect(selectedFolderId) {
      var sel = $("ncFolderSel");
      if (!sel) return;
      sel.textContent = "";
      var noneOpt = document.createElement("option");
      noneOpt.value = "";
      noneOpt.textContent = "Tanpa Folder";
      sel.appendChild(noneOpt);
      (state.folders || []).forEach(function (f) {
        var o = document.createElement("option");
        o.value = f.folder_id;
        o.textContent = f.name;
        sel.appendChild(o);
      });
      sel.value = selectedFolderId || "";
    }

    function openNewConversationModal(opts) {
      var options = opts || {};
      populateLlmPresets();
      var sess = API.getSessionConfig();
      var llm = API.getLLMConfig();

      wizardState.userLevel = sess.user_level || "casual";
      wizardState.actors = [];
      applyLevelVisibility(wizardState.userLevel);
      applyTemplate(options.templateKey || "blank");
      populateFolderSelect(options.folderId || "");

      // Load current conversation/misc defaults into Tab 3 & Tab 5
      $("ncPlayMode").value = sess.play_mode || "prose";
      $("ncSimEnabled").value = sess.sim_enabled ? "on" : "off";
      $("ncSimIntensity").value = String(sess.sim_intensity || 5);
      syncSimPresetSelection(sess.sim_intensity || 5);
      $("ncEffort").value = sess.effort || "medium";
      $("ncPov").value = sess.pov || "second";
      $("ncLength").value = sess.response_length || "medium";
      $("ncPace").value = String(sess.pace || 3);
      $("ncLanguage").value = sess.language || "id";
      $("ncBoundaries").value = sess.boundaries || "";
      $("ncShowChoices").checked = sess.show_choices !== false;
      $("ncVerbose").checked = API.getVerboseEnabled();
      $("ncSeed").value = "";
      syncTutorSimLock();

      // Load current LLM config into Tab 4
      $("ncLlmProvider").value = llm.provider;
      $("ncLlmBaseUrl").value = llm.base_url;
      $("ncLlmModel").value = llm.model;
      $("ncLlmApiKey").value = API.getApiKey();
      if ($("ncHardwareProfile")) $("ncHardwareProfile").value = llm.hardware_profile || "vram_8gb";
      if ($("ncGpuVram")) $("ncGpuVram").value = String(llm.gpu_vram_gb !== undefined ? llm.gpu_vram_gb : 8);
      if ($("ncSystemRam")) $("ncSystemRam").value = String(llm.system_ram_gb !== undefined ? llm.system_ram_gb : 16);
      $("ncLlmNumCtx").value = String(llm.num_ctx || 4096);
      if ($("ncLlmMaxIn")) $("ncLlmMaxIn").value = String(llm.max_input_tokens || 2200);
      if ($("ncLlmMaxOut")) $("ncLlmMaxOut").value = String(llm.max_output_tokens || 1024);
      if ($("ncLlmThresh")) $("ncLlmThresh").value = String(llm.token_warning_threshold_pct !== undefined ? llm.token_warning_threshold_pct : 85);
      if ($("ncDisableTokenLimits")) $("ncDisableTokenLimits").checked = llm.enforce_token_limit === false;
      if ($("ncDisableThreshold")) $("ncDisableThreshold").checked = (llm.token_threshold_enabled === false || llm.token_warning_threshold_pct === 0 || llm.enforce_token_limit === false);
      syncNcTokenToggles();
      if ($("ncLlmReasoningBudget")) $("ncLlmReasoningBudget").value = String(llm.reasoning_budget !== undefined ? llm.reasoning_budget : 384);
      $("ncLlmTemp").value = String(llm.temperature !== undefined ? llm.temperature : 0.7);
      $("ncLlmNoThink").checked = llm.disable_thinking !== false;
      $("ncLlmScanStatus").textContent = "";
      $("ncLlmTestBanner").style.display = "none";
      var curPreset = (state.presets || {})[llm.provider];
      $("ncCloudConsentCb").checked = Boolean(curPreset && curPreset.is_local === false);
      syncLlmProviderUI(llm.provider, false);

      if (options.draftObject) {
        var dObj = options.draftObject;
        $("ncTitle").value = dObj.title || "";
        if (dObj.segment) $("ncSegment").value = dObj.segment;
        $("ncPremise").value = dObj.premise || "";
        $("ncWorldRules").value = dObj.world_rules || "";
        $("ncOpening").value = dObj.opening_narrative || "";
        $("ncAnchors").value = (dObj.initial_anchors || []).join("\n");
        var clkPairs = Object.keys(dObj.ticking_clocks || {}).map(function (k) {
          return k + ": " + dObj.ticking_clocks[k];
        });
        $("ncClocks").value = clkPairs.join("\n");
        if (dObj.rng_seed) $("ncSeed").value = String(dObj.rng_seed);
        wizardState.actors = (dObj.actors || []).map(function (a) { return Object.assign({}, a); });
        renderActorEditors();
      } else if (options.prefillPremise) {
        $("ncPremise").value = options.prefillPremise;
        var w = options.prefillPremise.split(/\s+/).filter(Boolean);
        if (!$("ncTitle").value) $("ncTitle").value = w.slice(0, 6).join(" ");
      }
      if (options.segment) $("ncSegment").value = options.segment;
      if (options.mode) { $("ncPlayMode").value = options.mode; syncTutorSimLock(); }
      $("ncFormError").textContent = "";
      switchTab((options.draftObject || options.templateKey || options.prefillPremise) ? "story" : "profile");
      openModal("modalNewConv");
    }

    async function handleCreateSubmit() {
      var errEl = $("ncFormError");
      errEl.textContent = "";

      var title = $("ncTitle").value.trim();
      var premise = $("ncPremise").value.trim();
      if (!title) {
        switchTab("story");
        errEl.textContent = "Judul percakapan pada Tab 2 (Config Cerita) wajib diisi.";
        $("ncTitle").focus();
        return;
      }
      if (!premise) {
        switchTab("story");
        errEl.textContent = "Premis awal (S00) pada Tab 2 (Config Cerita) wajib diisi.";
        $("ncPremise").focus();
        return;
      }

      var llmCfg = readLlmTabConfig();
      var llmPreset = (state.presets || {})[llmCfg.provider];
      if (llmPreset && llmPreset.is_local === false && !$("ncCloudConsentCb").checked) {
        switchTab("llm");
        errEl.textContent = "Centang persetujuan privasi UU PDP untuk penyedia BYOM cloud terlebih dahulu.";
        return;
      }

      var cleanedActors = wizardState.actors
        .filter(function (a) { return a && String(a.name || "").trim(); })
        .map(function (a) {
          return {
            name: String(a.name).trim(),
            role: String(a.role || "Karakter Pendukung").trim(),
            core_identity: String(a.core_identity || "Memiliki motivasi realistis.").trim(),
            voice_anchor: String(a.voice_anchor || "Alami dan kontekstual.").trim(),
            location: String(a.location || "Lokasi Pembuka").trim(),
            short_goal: String(a.short_goal || "Mencapai tujuan awal").trim()
          };
        });

      var anchorsArr = String($("ncAnchors").value || "")
        .split("\n")
        .map(function (s) { return s.trim(); })
        .filter(Boolean);

      var seedRaw = $("ncSeed").value.trim();
      var seedVal = seedRaw && !isNaN(parseInt(seedRaw, 10)) ? parseInt(seedRaw, 10) : null;

      var btn = $("btnCreateNewConv");
      btn.disabled = true;
      btn.textContent = "Membuat Percakapan...";

      try {
        // 1. Simpan konfigurasi LLM & Verbose
        API.setApiKey($("ncLlmApiKey").value);
        API.setLLMConfig(llmCfg);
        state.verboseEnabled = API.setVerboseEnabled($("ncVerbose").checked);

        // 2. Buat skenario baru di SQLite via POST /api/scenarios
        var graph = await API.createScenario({
          title: title,
          segment: $("ncSegment").value || "umum",
          premise: premise,
          world_rules: $("ncWorldRules").value.trim(),
          opening_narrative: $("ncOpening").value.trim(),
          actors: cleanedActors,
          initial_anchors: anchorsArr,
          ticking_clocks: parseClocksText($("ncClocks").value),
          rng_seed: seedVal,
          folder_id: ($("ncFolderSel") && $("ncFolderSel").value) ? $("ncFolderSel").value : null
        });

        // 3. Simpan konfigurasi percakapan global + khusus skenario ini
        var convCfg = {
          user_level: wizardState.userLevel,
          play_mode: $("ncPlayMode").value || "prose",
          sim_enabled: $("ncSimEnabled").value === "on",
          sim_intensity: parseInt($("ncSimIntensity").value, 10) || 5,
          effort: $("ncEffort").value || "medium",
          pov: $("ncPov").value || "second",
          pace: parseInt($("ncPace").value, 10) || 3,
          response_length: $("ncLength").value || "medium",
          language: $("ncLanguage").value || "id",
          boundaries: $("ncBoundaries").value.trim(),
          show_choices: $("ncShowChoices").checked
        };
        API.setSessionConfig(convCfg);
        API.setScenarioConfig(graph.scenario.scenario_id, convCfg);

        closeModal("modalNewConv");
        if (onScenarioListChanged) {
          await onScenarioListChanged();
        }
        await loadScenario(graph.scenario.scenario_id);
        updateModelDock();
        updateSessionConfigPill();
        updateVerboseTogglePill();
        showToast("Percakapan '" + graph.scenario.title + "' berhasil dibuat.");
      } catch (err) {
        errEl.textContent = "Gagal membuat percakapan: " + err.message;
      } finally {
        btn.disabled = false;
        btn.textContent = "Buat dan Mulai Percakapan";
      }
    }

    function wireWizardEvents() {
      document.querySelectorAll("[data-wizard-tab]").forEach(function (tab) {
        tab.addEventListener("click", function () {
          switchTab(tab.getAttribute("data-wizard-tab"));
        });
      });

      document.querySelectorAll("[data-nc-level]").forEach(function (card) {
        card.addEventListener("click", function () {
          applyLevelVisibility(card.getAttribute("data-nc-level"));
        });
      });

      document.querySelectorAll("[data-nc-tpl]").forEach(function (chip) {
        chip.addEventListener("click", function () {
          applyTemplate(chip.getAttribute("data-nc-tpl"));
        });
      });

      $("btnNcAddActor").addEventListener("click", function () {
        if (wizardState.actors.length >= 6) {
          showToast("Maksimal 6 aktor kustom pada wizard awal.");
          return;
        }
        wizardState.actors.push({
          name: "",
          role: "",
          core_identity: "",
          voice_anchor: "",
          location: "Lokasi Pembuka",
          short_goal: ""
        });
        renderActorEditors();
      });

      document.querySelectorAll("[data-sim-preset]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var v = btn.getAttribute("data-sim-preset");
          $("ncSimIntensity").value = v;
          syncSimPresetSelection(v);
        });
      });

      $("ncSimIntensity").addEventListener("input", function () {
        syncSimPresetSelection($("ncSimIntensity").value);
      });
      $("ncPlayMode").addEventListener("change", syncTutorSimLock);
      $("ncSimEnabled").addEventListener("change", syncTutorSimLock);

      $("ncLlmProvider").addEventListener("change", function () {
        syncLlmProviderUI($("ncLlmProvider").value, true);
      });
      if ($("ncDisableThreshold")) $("ncDisableThreshold").addEventListener("change", syncNcTokenToggles);
      if ($("ncDisableTokenLimits")) $("ncDisableTokenLimits").addEventListener("change", syncNcTokenToggles);
      var ncHwSel = $("ncHardwareProfile");
      if (ncHwSel) {
        ncHwSel.addEventListener("change", function () {
          var p = (state.hardwareProfiles || {})[ncHwSel.value];
          if (!p || ncHwSel.value === "custom_pc") return;
          $("ncGpuVram").value = String(p.gpu_vram_gb);
          $("ncSystemRam").value = String(p.system_ram_gb);
          $("ncLlmNumCtx").value = String(p.num_ctx);
          $("ncLlmMaxIn").value = String(p.max_input_tokens);
          $("ncLlmMaxOut").value = String(p.max_output_tokens);
          $("ncLlmThresh").value = String(p.token_warning_threshold_pct);
          $("ncLlmReasoningBudget").value = String(p.reasoning_budget);
        });
      }

      $("btnNcScanModels").addEventListener("click", async function () {
        var st = $("ncLlmScanStatus");
        st.textContent = "Memindai model terpasang...";
        API.setApiKey($("ncLlmApiKey").value);
        try {
          var res = await API.listModels($("ncLlmProvider").value, $("ncLlmBaseUrl").value.trim());
          var dl = $("ncScannedModelsList");
          dl.textContent = "";
          (res.models || []).forEach(function (m) {
            var o = document.createElement("option");
            o.value = m;
            dl.appendChild(o);
          });
          if (res.ok && res.models && res.models.length > 0) {
            $("ncLlmModel").value = res.models[0];
            st.textContent = "Ditemukan " + res.models.length + " model.";
          } else {
            st.textContent = res.warning || "Tidak ada model terdeteksi; ketik manual.";
          }
        } catch (err) {
          st.textContent = "Pindai gagal: " + err.message;
        }
      });

      $("btnNcTestLlm").addEventListener("click", async function () {
        var box = $("ncLlmTestBanner");
        box.style.display = "block";
        box.className = "risk-banner is-info";
        box.textContent = "Menguji koneksi ke endpoint LLM...";
        API.setApiKey($("ncLlmApiKey").value);
        try {
          var res = await API.testLLM(readLlmTabConfig());
          box.className = "risk-banner " + (res.ok ? "is-info" : "is-danger");
          box.textContent = res.message + " (" + res.latency_ms + " ms)";
        } catch (err) {
          box.className = "risk-banner is-danger";
          box.textContent = "Uji koneksi gagal: " + err.message;
        }
      });

      $("btnNcExportCfgJson").addEventListener("click", function () {
        var bundle = {
          user_level: wizardState.userLevel,
          play_mode: $("ncPlayMode").value,
          sim_enabled: $("ncSimEnabled").value === "on",
          sim_intensity: parseInt($("ncSimIntensity").value, 10) || 5,
          effort: $("ncEffort").value,
          pov: $("ncPov").value,
          pace: parseInt($("ncPace").value, 10) || 3,
          response_length: $("ncLength").value,
          language: $("ncLanguage").value,
          boundaries: $("ncBoundaries").value.trim(),
          show_choices: $("ncShowChoices").checked,
          verbose: $("ncVerbose").checked,
          llm_config: readLlmTabConfig()
        };
        $("ncConfigJsonBox").value = JSON.stringify(bundle, null, 2);
        showToast("Config JSON dimuat (siap disalin).");
      });

      $("btnNcImportCfgJson").addEventListener("click", function () {
        try {
          var parsed = JSON.parse($("ncConfigJsonBox").value || "{}");
          if (parsed.user_level) applyLevelVisibility(parsed.user_level);
          if (parsed.play_mode) $("ncPlayMode").value = parsed.play_mode;
          if (typeof parsed.sim_enabled === "boolean") $("ncSimEnabled").value = parsed.sim_enabled ? "on" : "off";
          if (parsed.sim_intensity !== undefined) {
            $("ncSimIntensity").value = String(parsed.sim_intensity);
            syncSimPresetSelection(parsed.sim_intensity);
          }
          if (parsed.effort) $("ncEffort").value = parsed.effort;
          if (parsed.pov) $("ncPov").value = parsed.pov;
          if (parsed.pace !== undefined) $("ncPace").value = String(parsed.pace);
          if (parsed.response_length) $("ncLength").value = parsed.response_length;
          if (parsed.language) $("ncLanguage").value = parsed.language;
          if (typeof parsed.boundaries === "string") $("ncBoundaries").value = parsed.boundaries;
          if (typeof parsed.show_choices === "boolean") $("ncShowChoices").checked = parsed.show_choices;
          if (typeof parsed.verbose === "boolean") $("ncVerbose").checked = parsed.verbose;
          if (parsed.llm_config && typeof parsed.llm_config === "object") {
            if (parsed.llm_config.provider) {
              $("ncLlmProvider").value = parsed.llm_config.provider;
              syncLlmProviderUI(parsed.llm_config.provider, false);
            }
            if (parsed.llm_config.base_url) $("ncLlmBaseUrl").value = parsed.llm_config.base_url;
            if (parsed.llm_config.model) $("ncLlmModel").value = parsed.llm_config.model;
            if (parsed.llm_config.num_ctx) $("ncLlmNumCtx").value = String(parsed.llm_config.num_ctx);
            if (parsed.llm_config.temperature !== undefined) $("ncLlmTemp").value = String(parsed.llm_config.temperature);
          }
          syncTutorSimLock();
          showToast("Config JSON berhasil diterapkan ke formulir.");
        } catch (err) {
          $("ncFormError").textContent = "JSON config tidak valid: " + err.message;
        }
      });

      $("btnCreateNewConv").addEventListener("click", handleCreateSubmit);

      var guideNewBtn = $("btnGuideStartNew");
      if (guideNewBtn) {
        guideNewBtn.addEventListener("click", function () {
          closeModal("modalGuide");
          openNewConversationModal();
        });
      }
    }

    return {
      openNewConversationModal: openNewConversationModal,
      wireWizardEvents: wireWizardEvents
    };
  }

  global.WhenyhhNewConv = { create: createNewConvController };
})(window);
