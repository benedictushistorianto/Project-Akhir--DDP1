/* Whenyhh.ai Modals & Guarded Memory/Git Operations (Extracted from app.js) */
(function (global) {
  "use strict";

  function createModalsController(ctx) {
    var API = ctx.API;
    var state = ctx.state;
    var $ = ctx.$;
    var showToast = ctx.showToast;
    var openModal = ctx.openModal;
    var closeModal = ctx.closeModal;
    var renderAll = ctx.renderAll;
    var loadScenario = ctx.loadScenario;
    var refreshTelemetryOnly = ctx.refreshTelemetryOnly;
    var updateModelDock = ctx.updateModelDock;
    var updateSessionConfigPill = ctx.updateSessionConfigPill;

    function openImpactPreviewModal(preview, onConfirmExecute) {
      var body = $("impactModalBody");
      var confirmBtn = $("btnConfirmImpact");
      body.textContent = "";

      var riskClass = preview.risk_level === "danger"
        ? "is-danger"
        : (preview.risk_level === "warning" ? "is-warning" : "is-info");

      var riskLabel = preview.risk_level === "danger"
        ? "RISIKO TINGGI / PERMANEN"
        : (preview.risk_level === "warning" ? "PERINGATAN PERUBAHAN MEMORI" : "INFORMASI DAMPAK");

      var banner = document.createElement("div");
      banner.className = "risk-banner " + riskClass;
      var strongLbl = document.createElement("strong");
      strongLbl.textContent = "[" + riskLabel + "] ";
      banner.appendChild(strongLbl);
      banner.appendChild(document.createTextNode(preview.summary));
      body.appendChild(banner);

      function appendSection(titleText, items, isCodeBox) {
        if (!items || items.length === 0) return;
        var wrap = document.createElement("div");
        wrap.className = "field-group";
        var lbl = document.createElement("div");
        lbl.className = "field-label";
        lbl.textContent = titleText;
        wrap.appendChild(lbl);

        if (isCodeBox) {
          var box = document.createElement("div");
          box.className = "diff-code-box";
          items.forEach(function (line) {
            var row = document.createElement("div");
            row.textContent = line;
            box.appendChild(row);
          });
          wrap.appendChild(box);
        } else {
          var ul = document.createElement("ul");
          ul.className = "impact-list";
          items.forEach(function (line) {
            var li = document.createElement("li");
            li.textContent = line;
            ul.appendChild(li);
          });
          wrap.appendChild(ul);
        }
        body.appendChild(wrap);
      }

      appendSection("Peringatan Penting:", preview.warnings, false);
      appendSection("Apa yang Akan Terjadi:", preview.consequences, false);
      if (preview.affected_branches && preview.affected_branches.length > 0) {
        appendSection("Cabang Terdampak:", [preview.affected_branches.join(", ")], true);
      }
      appendSection("Perubahan Status / Meta (Diff):", preview.state_diffs, true);
      appendSection("Perubahan Relasi Asimetris (Diff):", preview.relation_diffs, true);
      appendSection("Jangkar Kausal Terdampak:", preview.affected_anchor_texts, true);
      if (preview.affected_node_ids && preview.affected_node_ids.length > 0) {
        appendSection("Simpul Terdampak (" + preview.affected_node_ids.length + "):", preview.affected_node_ids, true);
      }

      confirmBtn.disabled = !preview.can_execute;
      confirmBtn.className = "btn " + (preview.risk_level === "danger" ? "btn-danger" : (preview.risk_level === "warning" ? "btn-warn" : "btn-primary"));
      confirmBtn.textContent = preview.can_execute ? "Saya Paham, Konfirmasi dan Terapkan" : "Diblokir demi Keutuhan Git-DAG";

      state.pendingConfirmFn = preview.can_execute ? onConfirmExecute : null;
      openModal("modalImpact");
    }

    async function runGuardedMutation(dryRunFn, confirmFn, successMsg) {
      try {
        var dryRes = await dryRunFn();
        openImpactPreviewModal(dryRes.preview, async function () {
          var btn = $("btnConfirmImpact");
          btn.disabled = true;
          btn.textContent = "Menerapkan...";
          try {
            var finalRes = await confirmFn();
            closeModal("modalImpact");
            if (finalRes.graph) {
              state.graph = finalRes.graph;
              await refreshTelemetryOnly();
              renderAll();
            } else {
              await loadScenario(state.activeScenarioId);
            }
            showToast(successMsg);
          } catch (err) {
            showToast("Gagal menerapkan: " + err.message);
            closeModal("modalImpact");
          }
        });
      } catch (err) {
        showToast("Gagal memuat pratinjau: " + err.message);
      }
    }

    function openSessionConfigModal() {
      var sid = state.activeScenarioId;
      var cur = API.getScenarioConfig(sid);
      $("modalFormTitle").textContent = "Pengaturan Percakapan, Level Pengguna, dan Misc";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var note = document.createElement("div");
      note.className = "risk-banner is-info";
      note.textContent = "Perubahan pengaturan berlaku mulai giliran berikutnya tanpa mengubah sejarah cabang. Mode Tutor otomatis mematikan Lapisan Sim.";
      body.appendChild(note);

      function makeSelect(id, lblTxt, options, selectedVal) {
        var fg = document.createElement("div");
        fg.className = "field-group";
        var l = document.createElement("label");
        l.className = "field-label"; l.setAttribute("for", id); l.textContent = lblTxt;
        var s = document.createElement("select");
        s.id = id; s.className = "field-select";
        options.forEach(function (p) {
          var o = document.createElement("option");
          o.value = p[0]; o.textContent = p[1];
          if (p[0] === selectedVal) o.selected = true;
          s.appendChild(o);
        });
        fg.appendChild(l); fg.appendChild(s);
        return { fg: fg, el: s };
      }

      // Row 1: User Level, Mode, Sim ON/OFF
      var row1 = document.createElement("div");
      row1.className = "field-row-3";
      var fLevel = makeSelect("scLevelSel", "Tingkat Pengguna", [
        ["casual", "Pengguna Awam (Casual)"],
        ["power", "Power User"],
        ["developer", "Developer"]
      ], cur.user_level || "casual");
      var fMode = makeSelect("scModeSel", "Gaya Main (Mode)", [
        ["prose", "Prose (Narasi Novel)"],
        ["rp", "RP (Peran Sendiri)"],
        ["persona", "Persona (Interaksi 1-on-1)"],
        ["tutor", "Tutor (Sokratik)"]
      ], cur.play_mode || "prose");
      var fSim = makeSelect("scSimSel", "Lapisan Sim", [
        ["on", "Aktif (ON)"],
        ["off", "Mati (OFF)"]
      ], cur.sim_enabled ? "on" : "off");
      row1.appendChild(fLevel.fg); row1.appendChild(fMode.fg); row1.appendChild(fSim.fg);
      body.appendChild(row1);

      // Row 2: Sim Intensity, Effort, POV
      var row2 = document.createElement("div");
      row2.className = "field-row-3";
      var fgInt = document.createElement("div");
      fgInt.className = "field-group";
      var lInt = document.createElement("label");
      lInt.className = "field-label"; lInt.setAttribute("for", "scSimInt"); lInt.textContent = "Intensitas Sim (1-10)";
      var iInt = document.createElement("input");
      iInt.id = "scSimInt"; iInt.type = "number"; iInt.min = "1"; iInt.max = "10";
      iInt.className = "field-input mono"; iInt.value = String(cur.sim_intensity || 5);
      fgInt.appendChild(lInt); fgInt.appendChild(iInt);

      var fEffort = makeSelect("scEffortSel", "Effort (Detail)", [
        ["low", "Low (Ringkas)"],
        ["medium", "Medium (Seimbang)"],
        ["high", "High (Penuh)"],
        ["xhigh", "XHigh (Mendalam)"],
        ["max", "Max (Maksimal)"]
      ], cur.effort || "medium");
      var fPov = makeSelect("scPovSel", "Sudut Pandang (POV)", [
        ["second", "Orang Kedua (Anda)"],
        ["third", "Orang Ketiga Terbatas"],
        ["first", "Orang Pertama (Aku)"],
        ["omni", "Narator Serbatahu (Omni)"]
      ], cur.pov || "second");
      row2.appendChild(fgInt); row2.appendChild(fEffort.fg); row2.appendChild(fPov.fg);
      body.appendChild(row2);

      // Row 3: Pace, Length, Language
      var row3 = document.createElement("div");
      row3.className = "field-row-3";
      var fgPace = document.createElement("div");
      fgPace.className = "field-group";
      var lPace = document.createElement("label");
      lPace.className = "field-label"; lPace.setAttribute("for", "scPaceInp"); lPace.textContent = "Tempo (1-5)";
      var iPace = document.createElement("input");
      iPace.id = "scPaceInp"; iPace.type = "number"; iPace.min = "1"; iPace.max = "5";
      iPace.className = "field-input mono"; iPace.value = String(cur.pace || 3);
      fgPace.appendChild(lPace); fgPace.appendChild(iPace);

      var fLen = makeSelect("scLenSel", "Panjang Narasi", [
        ["short", "Singkat"],
        ["medium", "Sedang"],
        ["long", "Panjang"]
      ], cur.response_length || "medium");
      var fLang = makeSelect("scLangSel", "Bahasa", [
        ["id", "Indonesia"],
        ["en", "English"],
        ["bilingual", "Bilingual"]
      ], cur.language || "id");
      row3.appendChild(fgPace); row3.appendChild(fLen.fg); row3.appendChild(fLang.fg);
      body.appendChild(row3);

      // Row 4: v1.5 RP/Persona Character, POV Character, Needs & Rel Axes, Gloss
      var actorOpts = [["", "(Otomatis / Semua)"]];
      if (state.graph && state.graph.actor_cores) {
        state.graph.actor_cores.forEach(function (c) {
          actorOpts.push([c.actor_id, c.name + " (" + c.actor_id + ")"]);
        });
      }
      var row4 = document.createElement("div");
      row4.className = "field-row-3";
      var fRpId = makeSelect("scRpIdSel", "Karakter Anda / Fokus (rp_id)", actorOpts, cur.rp_id || "");
      var fPovChar = makeSelect("scPovCharSel", "Karakter POV (/pov <id>)", actorOpts, cur.pov_char_id || "");
      var fGloss = makeSelect("scGlossSel", "Glosarium Bahasa (/lang gloss)", [
        ["off", "Mati (Off)"],
        ["assist", "Catatan Kaki (B1-B2)"],
        ["full", "Terjemahan Penuh (A1-A2)"]
      ], cur.gloss_mode || "off");
      row4.appendChild(fRpId.fg); row4.appendChild(fPovChar.fg); row4.appendChild(fGloss.fg);
      body.appendChild(row4);

      var row5 = document.createElement("div");
      row5.className = "field-row-2";
      var fNeeds = makeSelect("scNeedsSel", "Kebutuhan Karakter (needs)", [
        ["on", "Aktif (Energy, Safety, Social)"],
        ["off", "Mati (Ringkas)"]
      ], cur.needs_enabled !== false ? "on" : "off");
      var fRelAxes = makeSelect("scRelAxesSel", "Sumbu Relasi (rel_axes)", [
        ["core", "Inti (Trust, Affinity, Tension)"],
        ["extended", "Extended (+Respect, Fear, Rivalry, Loyalty)"]
      ], cur.rel_axes || "core");
      row5.appendChild(fNeeds.fg); row5.appendChild(fRelAxes.fg);
      body.appendChild(row5);

      // Boundaries + Show Choices
      var fgBnd = document.createElement("div");
      fgBnd.className = "field-group";
      var lBnd = document.createElement("label");
      lBnd.className = "field-label"; lBnd.setAttribute("for", "scBndTa");
      lBnd.textContent = "Batasan Konten (Boundaries, opsional)";
      var taBnd = document.createElement("textarea");
      taBnd.id = "scBndTa"; taBnd.className = "field-textarea"; taBnd.rows = 2;
      taBnd.value = cur.boundaries || "";
      fgBnd.appendChild(lBnd); fgBnd.appendChild(taBnd);
      body.appendChild(fgBnd);

      var cbWrap = document.createElement("label");
      cbWrap.className = "checkbox-row";
      var cbChoices = document.createElement("input");
      cbChoices.type = "checkbox"; cbChoices.checked = cur.show_choices !== false;
      var cbSpan = document.createElement("span");
      cbSpan.textContent = "Tampilkan 3 tombol Pilihan Cepat di atas kolom chat.";
      cbWrap.appendChild(cbChoices); cbWrap.appendChild(cbSpan);
      body.appendChild(cbWrap);

      function syncTutorDisable() {
        var isTutor = fMode.el.value === "tutor";
        if (isTutor) fSim.el.value = "off";
        fSim.el.disabled = isTutor;
        iInt.disabled = isTutor || fSim.el.value === "off";
      }
      fMode.el.addEventListener("change", syncTutorDisable);
      fSim.el.addEventListener("change", syncTutorDisable);
      syncTutorDisable();

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var saveBtn = document.createElement("button");
      saveBtn.type = "button"; saveBtn.className = "btn btn-primary"; saveBtn.textContent = "Simpan Konfigurasi";
      saveBtn.addEventListener("click", function () {
        var nextCfg = {
          user_level: fLevel.el.value,
          play_mode: fMode.el.value,
          rp_id: fRpId.el.value || null,
          sim_enabled: fSim.el.value === "on",
          sim_intensity: parseInt(iInt.value, 10) || 5,
          effort: fEffort.el.value,
          pov: fPov.el.value,
          pov_char_id: fPovChar.el.value || null,
          pace: parseInt(iPace.value, 10) || 3,
          response_length: fLen.el.value,
          language: fLang.el.value,
          gloss_mode: fGloss.el.value,
          needs_enabled: fNeeds.el.value === "on",
          rel_axes: fRelAxes.el.value,
          boundaries: taBnd.value.trim(),
          show_choices: cbChoices.checked
        };
        API.setSessionConfig(nextCfg);
        if (sid) API.setScenarioConfig(sid, nextCfg);
        updateSessionConfigPill();
        renderAll();
        closeModal("modalForm");
        showToast("Konfigurasi percakapan diperbarui.");
      });

      foot.appendChild(cancelBtn); foot.appendChild(saveBtn);
      openModal("modalForm");
    }

    function triggerDeleteScenario(scenarioId, title) {
      runGuardedMutation(
        function () { return API.deleteScenario(scenarioId, false); },
        async function () {
          var res = await API.deleteScenario(scenarioId, true);
          state.scenarios = await API.listScenarios();
          if (state.scenarios.length > 0) {
            state.activeScenarioId = state.scenarios[0].scenario_id;
          }
          return res;
        },
        "Percakapan '" + title + "' telah dihapus permanen."
      );
    }

    function openForkModal(fromNodeId, turnIdx) {
      if (!state.graph) return;
      var targetId = fromNodeId || state.graph.head_node_id;
      var headNode = state.graph.nodes.find(function (n) { return n.node_id === targetId; });
      var tLabel = "S" + String(turnIdx !== undefined ? turnIdx : (headNode ? headNode.turn_index : 0)).padStart(2, "0");

      $("modalFormTitle").textContent = "Fork Cabang Baru dari " + tLabel;
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = ""; foot.textContent = "";

      var info = document.createElement("div");
      info.className = "risk-banner is-info";
      info.textContent = "Membuat cabang baru bersifat non-destruktif. Seluruh simpul dan Jangkar Kausal di cabang asal tetap utuh.";
      body.appendChild(info);

      var fg = document.createElement("div");
      fg.className = "field-group";
      var lbl = document.createElement("label");
      lbl.className = "field-label"; lbl.setAttribute("for", "forkBranchNameInput");
      lbl.textContent = "Nama Cabang Baru (contoh: opsi-subsidi atau jalur-investigasi)";
      var inp = document.createElement("input");
      inp.id = "forkBranchNameInput"; inp.className = "field-input mono"; inp.type = "text";
      inp.placeholder = "opsi-alternatif-" + (state.graph.branches.length + 1);
      var err = document.createElement("div"); err.className = "inline-error";
      fg.appendChild(lbl); fg.appendChild(inp); fg.appendChild(err);
      body.appendChild(fg);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var submitBtn = document.createElement("button");
      submitBtn.type = "button"; submitBtn.className = "btn btn-primary"; submitBtn.textContent = "Buat Cabang";
      submitBtn.addEventListener("click", async function () {
        var name = inp.value.trim();
        if (!name) { err.textContent = "Nama cabang baru wajib diisi."; return; }
        submitBtn.disabled = true;
        try {
          var br = await API.forkBranch({
            scenario_id: state.graph.scenario.scenario_id,
            from_node_id: targetId,
            new_branch_name: name
          });
          closeModal("modalForm");
          state.graph = await API.getGraph(state.graph.scenario.scenario_id, { branch_id: br.branch_id });
          await refreshTelemetryOnly();
          renderAll();
          showToast("Cabang '" + br.name + "' dibuat dari " + tLabel + ".");
        } catch (e) {
          err.textContent = e.message;
          submitBtn.disabled = false;
        }
      });

      foot.appendChild(cancelBtn); foot.appendChild(submitBtn);
      openModal("modalForm");
      inp.focus();
    }

    function triggerDeleteBranch(branchId, branchName) {
      if (!state.graph) return;
      var payload = {
        scenario_id: state.graph.scenario.scenario_id,
        branch_id: branchId,
        confirm: false
      };
      runGuardedMutation(
        function () { return API.deleteBranch(payload); },
        function () { return API.deleteBranch(Object.assign({}, payload, { confirm: true })); },
        "Cabang '" + branchName + "' telah dihapus permanen."
      );
    }

    function openMergeModal(defaultSourceId) {
      if (!state.graph) return;
      var branches = state.graph.branches || [];
      if (branches.length < 2) {
        showToast("Buat minimal 2 cabang terlebih dahulu sebelum melakukan Merge.");
        return;
      }

      $("modalFormTitle").textContent = "Merge Cabang (Pratinjau Diff Terlebih Dahulu)";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = ""; foot.textContent = "";

      var note = document.createElement("div");
      note.className = "risk-banner is-warning";
      note.textContent = "Operasi Merge akan meng-alter kondisi cabang tujuan dengan membuat komit [MERGE] baru. Anda akan melihat peringatan dan daftar diff lengkap sebelum eksekusi.";
      body.appendChild(note);

      var row = document.createElement("div");
      row.className = "field-row-2";

      function buildSelect(id, labelText, selectedVal) {
        var fg = document.createElement("div");
        fg.className = "field-group";
        var lbl = document.createElement("label");
        lbl.className = "field-label"; lbl.setAttribute("for", id); lbl.textContent = labelText;
        var sel = document.createElement("select");
        sel.id = id; sel.className = "field-select";
        branches.forEach(function (b) {
          var opt = document.createElement("option");
          opt.value = b.branch_id; opt.textContent = b.name;
          if (b.branch_id === selectedVal) opt.selected = true;
          sel.appendChild(opt);
        });
        fg.appendChild(lbl); fg.appendChild(sel);
        return fg;
      }

      var srcDefault = defaultSourceId || branches[branches.length - 1].branch_id;
      var tgtDefault = branches.find(function (b) { return b.branch_id !== srcDefault; }).branch_id;
      row.appendChild(buildSelect("mergeSrcSel", "Cabang Sumber (diambil perubahannya)", srcDefault));
      row.appendChild(buildSelect("mergeTgtSel", "Cabang Tujuan (akan menerima komit MERGE)", tgtDefault));
      body.appendChild(row);

      var stratFg = document.createElement("div");
      stratFg.className = "field-group";
      var sLbl = document.createElement("label");
      sLbl.className = "field-label"; sLbl.setAttribute("for", "mergeStrategySel");
      sLbl.textContent = "Strategi Penyelesaian Konflik State & Relasi";
      var sSel = document.createElement("select");
      sSel.id = "mergeStrategySel"; sSel.className = "field-select";
      [
        ["prefer_source", "Utamakan Cabang Sumber (timpa state/relasi tujuan + impor jangkar baru)"],
        ["prefer_target", "Pertahankan Cabang Tujuan (state tujuan utuh, impor jangkar baru saja)"],
        ["combine_anchors_only", "Gabungkan Jangkar Kausal Saja (tanpa mengubah skor state/relasi)"]
      ].forEach(function (pair) {
        var opt = document.createElement("option");
        opt.value = pair[0]; opt.textContent = pair[1];
        sSel.appendChild(opt);
      });
      var err = document.createElement("div"); err.className = "inline-error";
      stratFg.appendChild(sLbl); stratFg.appendChild(sSel); stratFg.appendChild(err);
      body.appendChild(stratFg);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var previewBtn = document.createElement("button");
      previewBtn.type = "button"; previewBtn.className = "btn btn-primary"; previewBtn.textContent = "Lihat Pratinjau Dampak Merge";
      previewBtn.addEventListener("click", function () {
        var srcId = $("mergeSrcSel").value;
        var tgtId = $("mergeTgtSel").value;
        if (srcId === tgtId) { err.textContent = "Cabang sumber dan cabang tujuan tidak boleh sama."; return; }
        var req = {
          scenario_id: state.graph.scenario.scenario_id,
          source_branch_id: srcId,
          target_branch_id: tgtId,
          strategy: sSel.value,
          confirm: false
        };
        closeModal("modalForm");
        runGuardedMutation(
          function () { return API.mergeBranch(req); },
          function () { return API.mergeBranch(Object.assign({}, req, { confirm: true })); },
          "Komit [MERGE] berhasil diterapkan pada cabang tujuan."
        );
      });

      foot.appendChild(cancelBtn); foot.appendChild(previewBtn);
      openModal("modalForm");
    }

    function openEditCoreModal(core) {
      $("modalFormTitle").textContent = "Sunting Core Karakter: " + core.name;
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = ""; foot.textContent = "";

      var warn = document.createElement("div");
      warn.className = "risk-banner is-warning";
      warn.textContent = "Mengubah Core karakter berdampak GLOBAL pada seluruh cabang skenario ini dan mereset KV Prefix Cache satu kali.";
      body.appendChild(warn);

      function field(id, labelText, val, multiline) {
        var fg = document.createElement("div");
        fg.className = "field-group";
        var l = document.createElement("label");
        l.className = "field-label"; l.setAttribute("for", id); l.textContent = labelText;
        var el = document.createElement(multiline ? "textarea" : "input");
        el.id = id; el.className = multiline ? "field-textarea" : "field-input";
        if (multiline) el.rows = 3; else el.type = "text";
        el.value = val || "";
        fg.appendChild(l); fg.appendChild(el);
        return fg;
      }

      body.appendChild(field("ecName", "Nama Karakter", core.name, false));
      body.appendChild(field("ecRole", "Peran / Status", core.role, false));
      body.appendChild(field("ecIdentity", "Identitas Core Permanen", core.core_identity, true));
      body.appendChild(field("ecVoice", "Jangkar Gaya Bicara", core.voice_anchor, false));

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var prevBtn = document.createElement("button");
      prevBtn.type = "button"; prevBtn.className = "btn btn-primary"; prevBtn.textContent = "Pratinjau Dampak Core";
      prevBtn.addEventListener("click", function () {
        var req = {
          name: $("ecName").value,
          role: $("ecRole").value,
          core_identity: $("ecIdentity").value,
          voice_anchor: $("ecVoice").value,
          confirm: false
        };
        closeModal("modalForm");
        runGuardedMutation(
          function () { return API.editActorCore(state.graph.scenario.scenario_id, core.actor_id, req); },
          function () { return API.editActorCore(state.graph.scenario.scenario_id, core.actor_id, Object.assign({}, req, { confirm: true })); },
          "Core karakter '" + core.name + "' diperbarui."
        );
      });

      foot.appendChild(cancelBtn); foot.appendChild(prevBtn);
      openModal("modalForm");
    }

    function openAddAnchorModal() {
      if (!state.graph) return;
      $("modalFormTitle").textContent = "Tambah Jangkar Kausal Manual";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = ""; foot.textContent = "";

      var fg1 = document.createElement("div");
      fg1.className = "field-group";
      var l1 = document.createElement("label");
      l1.className = "field-label"; l1.setAttribute("for", "newAncText");
      l1.textContent = "Teks Fakta Kanon (maksimal 18 kata)";
      var inp = document.createElement("input");
      inp.id = "newAncText"; inp.className = "field-input";
      inp.placeholder = "Contoh: Rekening vendor terbukti atas nama pribadi bukan PT resmi";
      var err = document.createElement("div"); err.className = "inline-error";
      fg1.appendChild(l1); fg1.appendChild(inp); fg1.appendChild(err);
      body.appendChild(fg1);

      var fg2 = document.createElement("div");
      fg2.className = "field-group";
      var l2 = document.createElement("label");
      l2.className = "field-label"; l2.setAttribute("for", "newAncSev"); l2.textContent = "Prioritas Memori";
      var sel = document.createElement("select");
      sel.id = "newAncSev"; sel.className = "field-select";
      [
        ["3", "Prioritas 3: Fakta Tetap (terlindungi agar tidak pernah tergusur)"],
        ["2", "Prioritas 2: Berjalan Penting (masuk 5 slot aktif terbaru)"],
        ["1", "Prioritas 1: Catatan Ringan"]
      ].forEach(function (pair) {
        var o = document.createElement("option");
        o.value = pair[0]; o.textContent = pair[1];
        sel.appendChild(o);
      });
      fg2.appendChild(l2); fg2.appendChild(sel);
      body.appendChild(fg2);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var prevBtn = document.createElement("button");
      prevBtn.type = "button"; prevBtn.className = "btn btn-primary"; prevBtn.textContent = "Pratinjau Dampak";
      prevBtn.addEventListener("click", function () {
        var txt = inp.value.trim();
        if (!txt) { err.textContent = "Teks jangkar wajib diisi."; return; }
        var req = {
          scenario_id: state.graph.scenario.scenario_id,
          origin_node_id: state.graph.head_node_id,
          anchor_text: txt,
          severity: parseInt(sel.value, 10),
          confirm: false
        };
        closeModal("modalForm");
        runGuardedMutation(
          function () { return API.createAnchor(req); },
          function () { return API.createAnchor(Object.assign({}, req, { confirm: true })); },
          "Jangkar Kausal baru ditambahkan."
        );
      });

      foot.appendChild(cancelBtn); foot.appendChild(prevBtn);
      openModal("modalForm");
      inp.focus();
    }

    function openEditAnchorModal(anc) {
      $("modalFormTitle").textContent = "Sunting Jangkar Kausal";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = ""; foot.textContent = "";

      var fg1 = document.createElement("div");
      fg1.className = "field-group";
      var l1 = document.createElement("label");
      l1.className = "field-label"; l1.setAttribute("for", "edAncText"); l1.textContent = "Teks Jangkar";
      var inp = document.createElement("input");
      inp.id = "edAncText"; inp.className = "field-input"; inp.value = anc.anchor_text;
      fg1.appendChild(l1); fg1.appendChild(inp);
      body.appendChild(fg1);

      var row = document.createElement("div");
      row.className = "field-row-2";

      var fg2 = document.createElement("div");
      fg2.className = "field-group";
      var l2 = document.createElement("label");
      l2.className = "field-label"; l2.setAttribute("for", "edAncSev"); l2.textContent = "Prioritas";
      var sel = document.createElement("select");
      sel.id = "edAncSev"; sel.className = "field-select";
      [["3", "3 (Fakta Tetap)"], ["2", "2 (Berjalan)"], ["1", "1 (Ringan)"]].forEach(function (p) {
        var o = document.createElement("option");
        o.value = p[0]; o.textContent = p[1];
        if (Number(p[0]) === anc.severity) o.selected = true;
        sel.appendChild(o);
      });
      fg2.appendChild(l2); fg2.appendChild(sel);

      var fg3 = document.createElement("div");
      fg3.className = "field-group";
      var l3 = document.createElement("label");
      l3.className = "field-label"; l3.setAttribute("for", "edAncAct"); l3.textContent = "Status Aktif";
      var selAct = document.createElement("select");
      selAct.id = "edAncAct"; selAct.className = "field-select";
      [["1", "Aktif (masuk konteks LLM)"], ["0", "Arsip (disembunyikan tanpa hapus)"]].forEach(function (p) {
        var o = document.createElement("option");
        o.value = p[0]; o.textContent = p[1];
        if ((p[0] === "1") === Boolean(anc.is_active)) o.selected = true;
        selAct.appendChild(o);
      });
      fg3.appendChild(l3); fg3.appendChild(selAct);

      row.appendChild(fg2); row.appendChild(fg3);
      body.appendChild(row);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var prevBtn = document.createElement("button");
      prevBtn.type = "button"; prevBtn.className = "btn btn-primary"; prevBtn.textContent = "Pratinjau Dampak";
      prevBtn.addEventListener("click", function () {
        var req = {
          anchor_text: inp.value.trim(),
          severity: parseInt(sel.value, 10),
          is_active: selAct.value === "1",
          confirm: false
        };
        closeModal("modalForm");
        runGuardedMutation(
          function () { return API.updateAnchor(state.graph.scenario.scenario_id, anc.anchor_id, req); },
          function () { return API.updateAnchor(state.graph.scenario.scenario_id, anc.anchor_id, Object.assign({}, req, { confirm: true })); },
          "Jangkar Kausal diperbarui."
        );
      });

      foot.appendChild(cancelBtn); foot.appendChild(prevBtn);
      openModal("modalForm");
    }

    function triggerDeleteAnchor(anc) {
      runGuardedMutation(
        function () { return API.deleteAnchor(state.graph.scenario.scenario_id, anc.anchor_id, false); },
        function () { return API.deleteAnchor(state.graph.scenario.scenario_id, anc.anchor_id, true); },
        "Jangkar Kausal dihapus permanen."
      );
    }

    function openManualStateOverrideModal() {
      if (!state.graph) return;
      var g = state.graph;
      var headNode = g.nodes.find(function (n) { return n.node_id === g.head_node_id; });

      $("modalFormTitle").textContent = "Edit Memori Cabang (Status, Relasi, Batas Waktu, dan Arc)";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = ""; foot.textContent = "";

      var info = document.createElement("div");
      info.className = "risk-banner is-info";
      info.textContent = "Suntingan memori disimpan sebagai simpul komit baru [MANUAL MEMORY EDIT]. Histori lama tetap aman di Git-DAG.";
      body.appendChild(info);

      var rFg = document.createElement("div");
      rFg.className = "field-group";
      var rLbl = document.createElement("label");
      rLbl.className = "field-label"; rLbl.setAttribute("for", "ovReason");
      rLbl.textContent = "Alasan Suntingan Memori (dicatat di log komit)";
      var rInp = document.createElement("input");
      rInp.id = "ovReason"; rInp.className = "field-input";
      rInp.value = "Penyesuaian memori manual oleh pengguna";
      rFg.appendChild(rLbl); rFg.appendChild(rInp);
      body.appendChild(rFg);

      // 1. State Aktor (lengkap: Mood, Energi, Aman, Sosial)
      var actorHeader = document.createElement("div");
      actorHeader.className = "field-label";
      actorHeader.textContent = "Status Aktor Saat Ini (Mood 1-3, Energi 1-5, Aman 1-5, Sosial 1-5)";
      body.appendChild(actorHeader);

      var stateInputs = [];
      (g.actor_states || []).forEach(function (st) {
        var box = document.createElement("div");
        box.className = "memory-box";
        var title = document.createElement("div");
        title.className = "mono"; title.style.fontSize = "12px"; title.style.fontWeight = "700";
        title.textContent = st.actor_id;
        box.appendChild(title);

        var row1 = document.createElement("div");
        row1.className = "field-row-2";
        var locInp = document.createElement("input");
        locInp.className = "field-input"; locInp.value = st.location; locInp.placeholder = "Lokasi";
        var goalInp = document.createElement("input");
        goalInp.className = "field-input"; goalInp.value = st.short_goal; goalInp.placeholder = "Tujuan pendek";
        row1.appendChild(locInp); row1.appendChild(goalInp);

        var row2 = document.createElement("div");
        row2.className = "field-row-4";

        function numCell(labelText, val, minV, maxV) {
          var fg = document.createElement("div");
          fg.className = "field-group";
          var lb = document.createElement("label");
          lb.className = "field-label"; lb.style.fontSize = "10px"; lb.textContent = labelText;
          var el = document.createElement("input");
          el.type = "number"; el.min = String(minV); el.max = String(maxV);
          el.className = "field-input mono"; el.value = String(val);
          fg.appendChild(lb); fg.appendChild(el);
          return { fg: fg, el: el };
        }

        var moodC = numCell("Mood (1-3)", st.mood, 1, 3);
        var enC = numCell("Energi (1-5)", st.needs.energy, 1, 5);
        var sfC = numCell("Aman (1-5)", st.needs.safety, 1, 5);
        var socC = numCell("Sosial (1-5)", st.needs.social, 1, 5);
        row2.appendChild(moodC.fg); row2.appendChild(enC.fg);
        row2.appendChild(sfC.fg); row2.appendChild(socC.fg);

        box.appendChild(row1); box.appendChild(row2);
        body.appendChild(box);

        stateInputs.push({
          actor_id: st.actor_id,
          locInp: locInp,
          goalInp: goalInp,
          moodInp: moodC.el,
          enInp: enC.el,
          sfInp: sfC.el,
          socInp: socC.el
        });
      });

      // 2. Relasi Asimetris
      var relHeader = document.createElement("div");
      relHeader.className = "field-label";
      relHeader.textContent = "Relasi Searah (Trust -5..+5, Affinity -5..+5, Tension 0..5)";
      body.appendChild(relHeader);

      var relInputs = [];
      (g.relation_edges || []).forEach(function (e) {
        var rBox = document.createElement("div");
        rBox.className = "edge-row"; rBox.style.flexWrap = "wrap";

        var lbl = document.createElement("span");
        lbl.className = "mono"; lbl.style.minWidth = "170px";
        lbl.textContent = e.source_actor_id + " -> " + e.target_actor_id;

        var tInp = document.createElement("input");
        tInp.type = "number"; tInp.min = "-5"; tInp.max = "5";
        tInp.className = "field-input mono"; tInp.style.width = "64px"; tInp.value = String(e.trust);
        tInp.title = "Trust (-5..+5)";

        var aInp = document.createElement("input");
        aInp.type = "number"; aInp.min = "-5"; aInp.max = "5";
        aInp.className = "field-input mono"; aInp.style.width = "64px"; aInp.value = String(e.affinity);
        aInp.title = "Affinity (-5..+5)";

        var tnInp = document.createElement("input");
        tnInp.type = "number"; tnInp.min = "0"; tnInp.max = "5";
        tnInp.className = "field-input mono"; tnInp.style.width = "64px"; tnInp.value = String(e.tension);
        tnInp.title = "Tension (0..5)";

        var tagInp = document.createElement("input");
        tagInp.type = "text"; tagInp.className = "field-input";
        tagInp.style.flex = "1"; tagInp.style.minWidth = "110px";
        tagInp.value = e.relation_tag || "";

        rBox.appendChild(lbl); rBox.appendChild(tInp);
        rBox.appendChild(aInp); rBox.appendChild(tnInp); rBox.appendChild(tagInp);
        body.appendChild(rBox);

        relInputs.push({
          source_actor_id: e.source_actor_id,
          target_actor_id: e.target_actor_id,
          tInp: tInp, aInp: aInp, tnInp: tnInp, tagInp: tagInp
        });
      });

      // 3. Ticking Clocks Editor
      var clocksObj = (headNode && headNode.ticking_clocks) || {};
      var clockKeys = Object.keys(clocksObj).sort();
      var clockInputs = [];
      if (clockKeys.length > 0) {
        var clkHeader = document.createElement("div");
        clkHeader.className = "field-label";
        clkHeader.textContent = "Batas Waktu (Sisa Waktu / Tenggat >= 0)";
        body.appendChild(clkHeader);

        clockKeys.forEach(function (ck) {
          var cRow = document.createElement("div");
          cRow.className = "edge-row";
          var cLbl = document.createElement("span");
          cLbl.className = "mono"; cLbl.textContent = ck;
          var cInp = document.createElement("input");
          cInp.type = "number"; cInp.min = "0"; cInp.max = "999";
          cInp.className = "field-input mono"; cInp.style.width = "88px";
          cInp.value = String(clocksObj[ck]);
          cRow.appendChild(cLbl); cRow.appendChild(cInp);
          body.appendChild(cRow);
          clockInputs.push({ key: ck, inp: cInp });
        });
      }

      // 4. Arc summary
      var arcFg = document.createElement("div");
      arcFg.className = "field-group";
      var arcLbl = document.createElement("label");
      arcLbl.className = "field-label"; arcLbl.setAttribute("for", "ovArc");
      arcLbl.textContent = "Ringkasan Arc Terkini";
      var arcTa = document.createElement("textarea");
      arcTa.id = "ovArc"; arcTa.className = "field-textarea"; arcTa.rows = 3;
      arcTa.value = (headNode && headNode.arc_summary) || "";
      arcFg.appendChild(arcLbl); arcFg.appendChild(arcTa);
      body.appendChild(arcFg);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var prevBtn = document.createElement("button");
      prevBtn.type = "button"; prevBtn.className = "btn btn-primary"; prevBtn.textContent = "Pratinjau Diff Memori";
      prevBtn.addEventListener("click", function () {
        var nextClocks = null;
        if (clockInputs.length > 0) {
          nextClocks = {};
          clockInputs.forEach(function (ci) {
            nextClocks[ci.key] = Math.max(0, parseInt(ci.inp.value, 10) || 0);
          });
        }
        var req = {
          scenario_id: g.scenario.scenario_id,
          branch_id: g.active_branch_id,
          parent_node_id: g.head_node_id,
          reason: rInp.value.trim() || "Suntingan memori manual",
          actor_states: stateInputs.map(function (si) {
            return {
              actor_id: si.actor_id,
              location: si.locInp.value,
              mood: parseInt(si.moodInp.value, 10) || 2,
              needs: {
                energy: parseInt(si.enInp.value, 10) || 3,
                safety: parseInt(si.sfInp.value, 10) || 3,
                social: parseInt(si.socInp.value, 10) || 3
              },
              short_goal: si.goalInp.value
            };
          }),
          relation_edges: relInputs.map(function (ri) {
            return {
              source_actor_id: ri.source_actor_id,
              target_actor_id: ri.target_actor_id,
              trust: parseInt(ri.tInp.value, 10) || 0,
              affinity: parseInt(ri.aInp.value, 10) || 0,
              tension: parseInt(ri.tnInp.value, 10) || 0,
              relation_tag: ri.tagInp.value
            };
          }),
          arc_summary: arcTa.value,
          ticking_clocks: nextClocks,
          confirm: false
        };
        closeModal("modalForm");
        runGuardedMutation(
          function () { return API.overrideMemoryState(req); },
          function () { return API.overrideMemoryState(Object.assign({}, req, { confirm: true })); },
          "Komit suntingan memori manual berhasil disimpan."
        );
      });

      foot.appendChild(cancelBtn); foot.appendChild(prevBtn);
      openModal("modalForm");
    }

    function syncCloudConsentGate(providerKey) {
      var preset = state.presets[providerKey];
      var isCloud = Boolean(preset && preset.is_local === false);
      var row = $("cfgCloudConsentRow");
      var cb = $("cfgCloudConsentCb");
      var saveBtn = $("btnSaveLlmCfg");
      if (!row || !cb || !saveBtn) return;
      row.style.display = isCloud ? "flex" : "none";
      if (!isCloud) {
        cb.checked = false;
        saveBtn.disabled = false;
      } else {
        saveBtn.disabled = !cb.checked;
      }
    }

    function computeSpecRecommendation(vramGb, ramGb) {
      var v = Math.max(0, parseInt(vramGb, 10) || 0);
      var r = Math.max(4, parseInt(ramGb, 10) || 16);
      // Apple Silicon / Unified RAM besar tanpa VRAM terpisah
      var effMem = v > 0 ? v : Math.round(r * 0.45);
      if (effMem >= 48) {
        return {
          num_ctx: 65536, max_input_tokens: 16384, max_output_tokens: 8192,
          reasoning_budget: 4096, token_warning_threshold_pct: 90,
          sliding_window_turns: 12, max_anchors: 40,
          note: "Memori tinggi (" + v + "GB VRAM / " + r + "GB RAM): konteks 64K, batas input 16.384 tok, output 8.192 tok. Cocok untuk model 32B-70B."
        };
      }
      if (effMem >= 24) {
        return {
          num_ctx: 32768, max_input_tokens: 10000, max_output_tokens: 4096,
          reasoning_budget: 2048, token_warning_threshold_pct: 85,
          sliding_window_turns: 8, max_anchors: 30,
          note: "Workstation (" + v + "GB VRAM / " + r + "GB RAM): konteks 32K, batas input 10.000 tok, output 4.096 tok. Cocok untuk model 24B-32B."
        };
      }
      if (effMem >= 16) {
        return {
          num_ctx: 16384, max_input_tokens: 6000, max_output_tokens: 3072,
          reasoning_budget: 1024, token_warning_threshold_pct: 85,
          sliding_window_turns: 6, max_anchors: 20,
          note: "GPU 16GB+ (" + v + "GB VRAM / " + r + "GB RAM): konteks 16K, batas input 6.000 tok, output 3.072 tok. Cocok untuk model 14B-24B dan model thinking."
        };
      }
      if (effMem >= 12) {
        return {
          num_ctx: 8192, max_input_tokens: 3600, max_output_tokens: 2048,
          reasoning_budget: 768, token_warning_threshold_pct: 85,
          sliding_window_turns: 4, max_anchors: 15,
          note: "GPU 12GB (" + v + "GB VRAM / " + r + "GB RAM): konteks 8K, batas input 3.600 tok, output 2.048 tok. Cocok untuk model 8B-14B."
        };
      }
      if (effMem >= 8) {
        return {
          num_ctx: 4096, max_input_tokens: 2200, max_output_tokens: 1024,
          reasoning_budget: 384, token_warning_threshold_pct: 85,
          sliding_window_turns: 2, max_anchors: 10,
          note: "GPU 8GB (" + v + "GB VRAM / " + r + "GB RAM): konteks 4K, batas input 2.200 tok, output 1.024 tok. Cocok untuk model 7B-8B."
        };
      }
      return {
        num_ctx: 4096, max_input_tokens: 1800, max_output_tokens: 768,
        reasoning_budget: 256, token_warning_threshold_pct: 80,
        sliding_window_turns: 2, max_anchors: 8,
        note: "Mode hemat (" + v + "GB VRAM / " + r + "GB RAM): konteks 4K, batas input 1.800 tok, output 768 tok. Cocok untuk model 3B-4B."
      };
    }

    function syncTokenLimitToggleState() {
      var disLim = $("cfgDisableTokenLimits") && $("cfgDisableTokenLimits").checked;
      var disTh = disLim || ($("cfgDisableThreshold") && $("cfgDisableThreshold").checked);
      if ($("cfgDisableThreshold") && disLim) {
        $("cfgDisableThreshold").checked = true;
      }
      if ($("cfgDisableThreshold")) $("cfgDisableThreshold").disabled = Boolean(disLim);
      ["cfgMaxInputTokens", "cfgMaxOutputTokens", "cfgReasoningBudget"].forEach(function (id) {
        var el = $(id);
        if (el) el.disabled = Boolean(disLim);
      });
      if ($("cfgThresholdPct")) $("cfgThresholdPct").disabled = Boolean(disTh);
      updateThresholdPreview();
    }

    function updateThresholdPreview() {
      var prev = $("cfgThresholdPreview");
      if (!prev) return;
      var disLim = $("cfgDisableTokenLimits") && $("cfgDisableTokenLimits").checked;
      if (disLim) {
        prev.textContent = "Batas Token & Threshold: NONAKTIF (Mode Bebas Model Lokal)";
        return;
      }
      var disTh = $("cfgDisableThreshold") && $("cfgDisableThreshold").checked;
      var rawPct = parseInt($("cfgThresholdPct").value, 10);
      if (disTh || rawPct === 0) {
        prev.textContent = "Threshold peringatan: NONAKTIF (0 peringatan)";
        return;
      }
      var maxIn = Math.max(1200, Math.min(32768, parseInt($("cfgMaxInputTokens").value, 10) || 2200));
      var pct = Math.max(50, Math.min(99, isNaN(rawPct) ? 85 : rawPct));
      var thTok = Math.round(maxIn * pct / 100);
      prev.textContent = "Threshold peringatan: " + thTok + " / " + maxIn + " tok (" + pct + "%)";
    }

    function populateHardwareProfileSelect() {
      var sel = $("cfgHardwareProfile");
      if (!sel) return;
      sel.textContent = "";
      var profiles = state.hardwareProfiles || {};
      Object.keys(profiles).forEach(function (key) {
        var opt = document.createElement("option");
        opt.value = key;
        opt.textContent = profiles[key].label;
        sel.appendChild(opt);
      });
    }

    function applyHardwareProfileToModal(profileKey, overwriteFields) {
      var profiles = state.hardwareProfiles || {};
      var p = profiles[profileKey];
      var noteEl = $("cfgHardwareNote");
      if (!p) return;
      if (overwriteFields) {
        $("cfgGpuVram").value = String(p.gpu_vram_gb);
        $("cfgSystemRam").value = String(p.system_ram_gb);
        $("cfgNumCtx").value = String(p.num_ctx);
        $("cfgMaxInputTokens").value = String(p.max_input_tokens);
        $("cfgMaxOutputTokens").value = String(p.max_output_tokens);
        $("cfgReasoningBudget").value = String(p.reasoning_budget);
        $("cfgThresholdPct").value = String(p.token_warning_threshold_pct);
        $("cfgWindowTurns").value = String(p.sliding_window_turns);
        $("cfgMaxAnchors").value = String(p.max_anchors);
      }
      if (noteEl) {
        noteEl.textContent = p.note + " Rekomendasi model: " + p.recommended_models + ".";
      }
      updateThresholdPreview();
    }

    function populateProviderSelect() {
      var sel = $("cfgProvider");
      sel.textContent = "";
      Object.keys(state.presets).forEach(function (key) {
        var opt = document.createElement("option");
        opt.value = key;
        opt.textContent = state.presets[key].label;
        sel.appendChild(opt);
      });
      populateHardwareProfileSelect();
    }

    function syncProviderUI(providerKey, resetDefaults) {
      var preset = state.presets[providerKey];
      var banner = $("cfgPrivacyBanner");
      if (preset) {
        banner.textContent = preset.privacy_note;
        banner.className = "risk-banner " + (preset.trains_on_free_tier ? "is-danger" : (preset.is_local ? "is-info" : "is-warning"));
        if (resetDefaults) {
          $("cfgBaseUrl").value = preset.base_url;
          $("cfgModel").value = preset.default_model;
          var cb = $("cfgCloudConsentCb");
          if (cb) cb.checked = false;
        }
        $("cfgApiKeyGroup").style.display = (providerKey === "mock") ? "none" : "flex";
      }
      syncCloudConsentGate(providerKey);
    }

    var ollamaMgr = null;
    if (global.WhenyhhOllamaMgr && typeof global.WhenyhhOllamaMgr.create === "function") {
      ollamaMgr = global.WhenyhhOllamaMgr.create({
        API: API,
        showToast: showToast,
        onSelectModel: function (modelName) {
          if ($("cfgProvider")) {
            $("cfgProvider").value = "ollama";
            syncProviderUI("ollama", false);
          }
          if ($("cfgBaseUrl")) $("cfgBaseUrl").value = "http://127.0.0.1:11434/v1";
          if ($("cfgModel")) $("cfgModel").value = modelName;
        }
      });
    }

    function openModelModal(opts) {
      var options = opts || {};
      populateHardwareProfileSelect();
      var cfg = API.getLLMConfig();
      $("cfgProvider").value = cfg.provider;
      $("cfgBaseUrl").value = cfg.base_url;
      $("cfgModel").value = cfg.model;
      $("cfgApiKey").value = API.getApiKey();
      $("cfgHardwareProfile").value = cfg.hardware_profile || "vram_8gb";
      $("cfgGpuVram").value = String(cfg.gpu_vram_gb !== undefined ? cfg.gpu_vram_gb : 8);
      $("cfgSystemRam").value = String(cfg.system_ram_gb !== undefined ? cfg.system_ram_gb : 16);
      $("cfgNumCtx").value = String(cfg.num_ctx || 4096);
      $("cfgMaxInputTokens").value = String(cfg.max_input_tokens || 2200);
      $("cfgMaxOutputTokens").value = String(cfg.max_output_tokens || 1024);
      var thPctVal = cfg.token_warning_threshold_pct !== undefined ? cfg.token_warning_threshold_pct : 85;
      $("cfgThresholdPct").value = String(thPctVal);
      if ($("cfgDisableTokenLimits")) $("cfgDisableTokenLimits").checked = cfg.enforce_token_limit === false;
      if ($("cfgDisableThreshold")) $("cfgDisableThreshold").checked = (cfg.token_threshold_enabled === false || thPctVal === 0 || cfg.enforce_token_limit === false);
      $("cfgReasoningBudget").value = String(cfg.reasoning_budget !== undefined ? cfg.reasoning_budget : 384);
      $("cfgWindowTurns").value = String(cfg.sliding_window_turns || 2);
      $("cfgMaxAnchors").value = String(cfg.max_anchors || 10);
      $("cfgTemp").value = String(cfg.temperature !== undefined ? cfg.temperature : 0.7);
      $("cfgDisableThinking").checked = cfg.disable_thinking !== false;
      $("llmTestStatus").style.display = "none";
      $("scanModelsStatus").textContent = "";
      var cb = $("cfgCloudConsentCb");
      var preset = state.presets[cfg.provider];
      if (cb) cb.checked = Boolean(preset && preset.is_local === false);
      syncProviderUI(cfg.provider, false);
      applyHardwareProfileToModal(cfg.hardware_profile || "vram_8gb", false);
      syncTokenLimitToggleState();
      openModal("modalModel");
      if (ollamaMgr) {
        ollamaMgr.refreshStatus(true);
      }
      var tokBox = $("tokenLimitsSection");
      if (tokBox) {
        tokBox.classList.remove("is-section-highlight");
        if (options.focusSection === "tokens") {
          setTimeout(function () {
            tokBox.scrollIntoView({ behavior: "smooth", block: "center" });
            tokBox.classList.add("is-section-highlight");
            if ($("cfgMaxInputTokens") && !$("cfgMaxInputTokens").disabled) $("cfgMaxInputTokens").focus();
          }, 90);
        }
      }
    }

    function readModelFormConfig() {
      var disLim = Boolean($("cfgDisableTokenLimits") && $("cfgDisableTokenLimits").checked);
      var rawPct = parseInt($("cfgThresholdPct").value, 10);
      var disTh = disLim || Boolean($("cfgDisableThreshold") && $("cfgDisableThreshold").checked) || rawPct === 0;
      var rawMaxIn = parseInt($("cfgMaxInputTokens").value, 10) || 2200;
      var rawMaxOut = parseInt($("cfgMaxOutputTokens").value, 10) || 1024;
      var rawCtx = parseInt($("cfgNumCtx").value, 10) || 4096;
      var safeCtx = disLim
        ? Math.max(2048, Math.min(131072, rawCtx))
        : Math.max(2048, Math.min(131072, Math.max(rawCtx, rawMaxIn + rawMaxOut)));
      return {
        provider: $("cfgProvider").value,
        base_url: $("cfgBaseUrl").value.trim() || "mock://local",
        model: $("cfgModel").value.trim() || "whenyhh-mock-v1",
        num_ctx: safeCtx,
        max_input_tokens: Math.max(1200, Math.min(32768, rawMaxIn)),
        max_output_tokens: Math.max(256, Math.min(16384, rawMaxOut)),
        reasoning_budget: Math.max(0, Math.min(8192, parseInt($("cfgReasoningBudget").value, 10) || 0)),
        token_warning_threshold_pct: disTh ? 0 : Math.max(50, Math.min(99, isNaN(rawPct) ? 85 : rawPct)),
        token_threshold_enabled: !disTh,
        enforce_token_limit: !disLim,
        sliding_window_turns: Math.max(1, Math.min(12, parseInt($("cfgWindowTurns").value, 10) || 2)),
        max_anchors: Math.max(5, Math.min(40, parseInt($("cfgMaxAnchors").value, 10) || 10)),
        hardware_profile: $("cfgHardwareProfile").value || "vram_8gb",
        gpu_vram_gb: Math.max(0, Math.min(256, parseInt($("cfgGpuVram").value, 10) || 0)),
        system_ram_gb: Math.max(4, Math.min(1024, parseInt($("cfgSystemRam").value, 10) || 16)),
        temperature: parseFloat($("cfgTemp").value) || 0.7,
        disable_thinking: $("cfgDisableThinking").checked
      };
    }

    function wireModelModalEvents() {
      var cb = $("cfgCloudConsentCb");
      if (cb) {
        cb.addEventListener("change", function () {
          syncCloudConsentGate($("cfgProvider").value);
        });
      }
      $("cfgProvider").addEventListener("change", function () {
        syncProviderUI($("cfgProvider").value, true);
      });
      var hwSel = $("cfgHardwareProfile");
      if (hwSel) {
        hwSel.addEventListener("change", function () {
          applyHardwareProfileToModal(hwSel.value, hwSel.value !== "custom_pc");
        });
      }
      var calcBtn = $("btnCalcHardwareSpec");
      if (calcBtn) {
        calcBtn.addEventListener("click", function () {
          var v = parseInt($("cfgGpuVram").value, 10) || 0;
          var r = parseInt($("cfgSystemRam").value, 10) || 16;
          var rec = computeSpecRecommendation(v, r);
          $("cfgHardwareProfile").value = "custom_pc";
          $("cfgNumCtx").value = String(rec.num_ctx);
          $("cfgMaxInputTokens").value = String(rec.max_input_tokens);
          $("cfgMaxOutputTokens").value = String(rec.max_output_tokens);
          $("cfgReasoningBudget").value = String(rec.reasoning_budget);
          $("cfgThresholdPct").value = String(rec.token_warning_threshold_pct);
          $("cfgWindowTurns").value = String(rec.sliding_window_turns);
          $("cfgMaxAnchors").value = String(rec.max_anchors);
          var noteEl = $("cfgHardwareNote");
          if (noteEl) noteEl.textContent = rec.note;
          updateThresholdPreview();
          showToast("Batas token dan konteks disesuaikan untuk " + v + "GB VRAM / " + r + "GB RAM.");
        });
      }
      ["cfgMaxInputTokens", "cfgThresholdPct"].forEach(function (id) {
        var el = $(id);
        if (el) el.addEventListener("input", updateThresholdPreview);
      });
      if ($("cfgDisableThreshold")) $("cfgDisableThreshold").addEventListener("change", syncTokenLimitToggleState);
      if ($("cfgDisableTokenLimits")) $("cfgDisableTokenLimits").addEventListener("change", syncTokenLimitToggleState);
      $("btnScanModels").addEventListener("click", async function () {
        var st = $("scanModelsStatus");
        st.textContent = "Memindai model terpasang...";
        API.setApiKey($("cfgApiKey").value);
        try {
          var res = await API.listModels($("cfgProvider").value, $("cfgBaseUrl").value.trim());
          var dl = $("scannedModelsList");
          dl.textContent = "";
          (res.models || []).forEach(function (m) {
            var opt = document.createElement("option");
            opt.value = m;
            dl.appendChild(opt);
          });
          if (res.ok && res.models && res.models.length > 0) {
            $("cfgModel").value = res.models[0];
            st.textContent = "Ditemukan " + res.models.length + " model (klik input di atas untuk memilih).";
          } else {
            st.textContent = res.warning || "Tidak ada model terdeteksi; ketik nama model manual.";
          }
        } catch (err) {
          st.textContent = "Pindai gagal: " + err.message;
        }
      });
      $("btnTestLlmConn").addEventListener("click", async function () {
        var box = $("llmTestStatus");
        box.style.display = "block";
        box.className = "risk-banner is-info";
        box.textContent = "Menguji koneksi ke endpoint LLM...";
        API.setApiKey($("cfgApiKey").value);
        try {
          var res = await API.testLLM(readModelFormConfig());
          box.className = "risk-banner " + (res.ok ? "is-info" : "is-danger");
          box.textContent = res.message + " (" + res.latency_ms + " ms)";
        } catch (err) {
          box.className = "risk-banner is-danger";
          box.textContent = "Uji koneksi gagal: " + err.message;
        }
      });
      $("btnSaveLlmCfg").addEventListener("click", async function () {
        var cfg = readModelFormConfig();
        var preset = state.presets[cfg.provider];
        if (preset && preset.is_local === false && !$("cfgCloudConsentCb").checked) {
          showToast("Centang persetujuan privasi BYOM cloud terlebih dahulu.");
          return;
        }
        API.setApiKey($("cfgApiKey").value);
        API.setLLMConfig(cfg);
        updateModelDock();
        await refreshTelemetryOnly();
        renderAll();
        closeModal("modalModel");
        showToast(cfg.enforce_token_limit === false ? "Pengaturan disimpan (Mode Bebas Model Lokal: batas & threshold token dimatikan)." : (cfg.token_threshold_enabled === false ? "Pengaturan disimpan (Threshold peringatan token dimatikan)." : ("Pengaturan model & batas token (" + cfg.max_input_tokens + " in / " + cfg.max_output_tokens + " out) disimpan.")));
      });
    }

    return {
      openImpactPreviewModal: openImpactPreviewModal,
      runGuardedMutation: runGuardedMutation,
      openSessionConfigModal: openSessionConfigModal,
      openForkModal: openForkModal,
      triggerDeleteBranch: triggerDeleteBranch,
      triggerDeleteScenario: triggerDeleteScenario,
      openMergeModal: openMergeModal,
      openEditCoreModal: openEditCoreModal,
      openAddAnchorModal: openAddAnchorModal,
      openEditAnchorModal: openEditAnchorModal,
      triggerDeleteAnchor: triggerDeleteAnchor,
      openManualStateOverrideModal: openManualStateOverrideModal,
      populateProviderSelect: populateProviderSelect,
      openModelModal: openModelModal,
      wireModelModalEvents: wireModelModalEvents
    };
  }

  global.WhenyhhModals = { create: createModalsController };
})(window);
