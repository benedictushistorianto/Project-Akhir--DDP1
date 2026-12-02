/* Whenyhh.ai Editorial Launcher & Conversation Folders Manager (Anti-AI-Slop) */
(function (global) {
  "use strict";

  // Warna identitas folder fungsional (bebas warna merah bahaya agar semantik status tetap jelas)
  var FOLDER_COLORS = ["#2DD4BF", "#38BDF8", "#F59E0B", "#A3E635", "#FB923C"];

  var QUICK_PROMPTS = [
    {
      label: "Latihan Wawancara Sokratik",
      templateKey: "interview"
    },
    {
      label: "Uji Dampak Kebijakan",
      templateKey: "policy"
    }
  ];

  var SEGMENT_LABELS = {
    umum: "Umum",
    kebijakan: "Kebijakan",
    kreator: "Kreator"
  };

  function createHomeAndFoldersController(ctx) {
    var API = ctx.API;
    var Icons = ctx.Icons;
    var state = ctx.state;
    var $ = ctx.$;
    var showToast = ctx.showToast;
    var openModal = ctx.openModal;
    var closeModal = ctx.closeModal;
    var openConversation = ctx.openConversation;
    var openNewConvWizard = ctx.openNewConvWizard;
    var openModelModal = ctx.openModelModal;
    var refreshFoldersAndScenarios = ctx.refreshFoldersAndScenarios;
    var renderAll = ctx.renderAll;
    var getUI = ctx.getUI;

    function syncHomeFolderSelect() {
      var sel = $("homeQuickFolder");
      if (!sel) return;
      var prev = sel.value;
      sel.textContent = "";
      var noneOpt = document.createElement("option");
      noneOpt.value = "";
      noneOpt.textContent = "Tanpa Folder";
      sel.appendChild(noneOpt);
      (state.folders || []).forEach(function (f) {
        var opt = document.createElement("option");
        opt.value = f.folder_id;
        opt.textContent = "Folder: " + f.name;
        sel.appendChild(opt);
      });
      sel.value = prev;
    }

    function renderQuickChips() {
      var wrap = $("homeStartersGrid");
      if (!wrap) return;
      wrap.textContent = "";

      var lead = document.createElement("span");
      lead.style.fontSize = "12px";
      lead.style.color = "var(--text-muted)";
      lead.textContent = "Atau mulai dari kerangka:";
      wrap.appendChild(lead);

      QUICK_PROMPTS.forEach(function (item, idx) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "launcher-quick-chip";
        var num = document.createElement("span");
        num.className = "mono chip-index";
        num.textContent = "0" + (idx + 1);
        var txt = document.createElement("span");
        txt.textContent = item.label;
        btn.appendChild(num);
        btn.appendChild(txt);
        btn.addEventListener("click", function () {
          if (openNewConvWizard) {
            openNewConvWizard({ templateKey: item.templateKey });
          }
        });
        wrap.appendChild(btn);
      });
    }

    function buildBlueprintPlateSvg(segment, idx) {
      var NS = "http://www.w3.org/2000/svg";
      var svg = document.createElementNS(NS, "svg");
      svg.setAttribute("viewBox", "0 0 260 150");
      svg.setAttribute("class", "bp-plate-svg");
      svg.setAttribute("aria-hidden", "true");

      function add(tag, attrs) {
        var el = document.createElementNS(NS, tag);
        Object.keys(attrs).forEach(function (k) { el.setAttribute(k, String(attrs[k])); });
        svg.appendChild(el);
        return el;
      }

      // Technical drafting construction lines (subtle hairline guides)
      add("line", { x1: 18, y1: 75, x2: 242, y2: 75, stroke: "currentColor", "stroke-opacity": "0.14", "stroke-dasharray": "3 3" });
      add("line", { x1: 130, y1: 12, x2: 130, y2: 138, stroke: "currentColor", "stroke-opacity": "0.14", "stroke-dasharray": "3 3" });

      if (segment === "kreator") {
        // Plate 01: Compass Rose + Branching Timeline Vectors (Investigative Mystery)
        add("circle", { cx: 130, cy: 75, r: 48, fill: "none", stroke: "currentColor", "stroke-width": "1", "stroke-opacity": "0.55" });
        add("circle", { cx: 130, cy: 75, r: 34, fill: "none", stroke: "currentColor", "stroke-width": "0.8", "stroke-dasharray": "2 3", "stroke-opacity": "0.45" });
        add("polygon", { points: "130,20 139,66 185,75 139,84 130,130 121,84 75,75 121,66", fill: "none", stroke: "currentColor", "stroke-width": "1.1", "stroke-opacity": "0.85" });
        add("path", { d: "M42 112 C 74 112, 92 75, 130 75 C 166 75, 186 42, 222 42", fill: "none", stroke: "currentColor", "stroke-width": "1", "stroke-opacity": "0.6" });
        add("path", { d: "M130 75 C 162 75, 178 108, 220 108", fill: "none", stroke: "currentColor", "stroke-width": "1", "stroke-dasharray": "4 3", "stroke-opacity": "0.5" });
        add("circle", { cx: 130, cy: 75, r: 4, fill: "#ff5b1f" });
        add("circle", { cx: 222, cy: 42, r: 3, fill: "none", stroke: "currentColor", "stroke-width": "1.2" });
        add("circle", { cx: 220, cy: 108, r: 3, fill: "none", stroke: "currentColor", "stroke-width": "1.2" });
      } else if (segment === "kebijakan") {
        // Plate 02: Architectural Balance Scales & Asymmetric Policy Graph
        add("line", { x1: 68, y1: 122, x2: 192, y2: 122, stroke: "currentColor", "stroke-width": "1.1", "stroke-opacity": "0.7" });
        add("line", { x1: 130, y1: 28, x2: 130, y2: 122, stroke: "currentColor", "stroke-width": "1.1", "stroke-opacity": "0.75" });
        add("line", { x1: 66, y1: 52, x2: 194, y2: 38, stroke: "currentColor", "stroke-width": "1.2", "stroke-opacity": "0.9" });
        add("path", { d: "M66 52 L50 92 L82 92 Z", fill: "none", stroke: "currentColor", "stroke-width": "0.95", "stroke-opacity": "0.65" });
        add("path", { d: "M194 38 L178 78 L210 78 Z", fill: "none", stroke: "currentColor", "stroke-width": "0.95", "stroke-opacity": "0.65" });
        add("rect", { x: 112, y: 112, width: 36, height: 10, fill: "none", stroke: "currentColor", "stroke-width": "1" });
        add("circle", { cx: 130, cy: 45, r: 4, fill: "#ff5b1f" });
      } else {
        // Plate 03: Asymmetric Trust Lattice & Shield Node (Umum / Anti-Scam)
        add("polygon", { points: "130,22 184,48 176,108 130,132 84,108 76,48", fill: "none", stroke: "currentColor", "stroke-width": "1.1", "stroke-opacity": "0.8" });
        add("polygon", { points: "130,38 168,56 162,98 130,116 98,98 92,56", fill: "none", stroke: "currentColor", "stroke-width": "0.8", "stroke-dasharray": "3 2", "stroke-opacity": "0.5" });
        add("line", { x1: 84, y1: 108, x2: 184, y2: 48, stroke: "currentColor", "stroke-width": "0.9", "stroke-opacity": "0.55" });
        add("line", { x1: 76, y1: 48, x2: 176, y2: 108, stroke: "currentColor", "stroke-width": "0.9", "stroke-opacity": "0.55" });
        add("circle", { cx: 130, cy: 76, r: 4.5, fill: "#ff5b1f" });
        add("circle", { cx: 184, cy: 48, r: 3, fill: "currentColor", "fill-opacity": "0.8" });
        add("circle", { cx: 84, cy: 108, r: 3, fill: "currentColor", "fill-opacity": "0.8" });
      }

      return svg;
    }

    function renderSeedScenariosList() {
      var list = $("homeSeedList");
      if (!list) return;
      list.textContent = "";

      var scenarios = state.scenarios || [];
      var seeds = scenarios.filter(function (s) {
        return String(s.scenario_id || "").indexOf("seed_") === 0;
      });
      var displayList = seeds.length > 0 ? seeds : scenarios.slice(0, 3);

      // Utamakan misteri pelabuhan sebagai sorotan utama atau item pertama jika tersedia
      var ordered = displayList.slice().sort(function (a, b) {
        var aFeat = a.scenario_id === "seed_misteri_pelabuhan_1928" ? 0 : 1;
        var bFeat = b.scenario_id === "seed_misteri_pelabuhan_1928" ? 0 : 1;
        return aFeat - bFeat;
      });

      if (ordered.length === 0) {
        var empty = document.createElement("div");
        empty.style.fontSize = "13px";
        empty.style.padding = "24px";
        empty.style.color = "var(--text-muted)";
        empty.textContent = "Belum ada skenario tersimpan. Tulis premis di atas untuk memulai.";
        list.appendChild(empty);
        return;
      }

      var figBySeg = { kreator: "pelabuhan", kebijakan: "kebijakan", umum: "anti-scam" };

      ordered.forEach(function (scn, idx) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "blueprint-card";

        // 1. Blueprint Illustration Stage + Interactive Crosshair
        var art = document.createElement("div");
        art.className = "bp-art";
        art.appendChild(buildBlueprintPlateSvg(scn.segment, idx));

        var xhH = document.createElement("span");
        xhH.className = "bp-xh bp-xh-h";
        var xhV = document.createElement("span");
        xhV.className = "bp-xh bp-xh-v";
        var ro = document.createElement("span");
        ro.className = "bp-ro mono";
        ro.textContent = "x:130 y:075";
        var fig = document.createElement("span");
        fig.className = "bp-fig mono";
        fig.textContent = "fig. 0" + (idx + 1) + "  " + (figBySeg[scn.segment] || scn.segment);

        art.appendChild(xhH);
        art.appendChild(xhV);
        art.appendChild(ro);
        art.appendChild(fig);

        // 2. Card Typography & Metadata
        var tx = document.createElement("div");
        tx.className = "bp-tx";

        var meta = document.createElement("div");
        meta.className = "bp-meta mono";
        var num = document.createElement("span");
        num.className = "bp-num";
        num.textContent = "0" + (idx + 1);
        var seg = document.createElement("span");
        seg.className = "bp-seg";
        seg.textContent = "// " + (SEGMENT_LABELS[scn.segment] || scn.segment).toLowerCase();
        meta.appendChild(num);
        meta.appendChild(seg);

        var title = document.createElement("div");
        title.className = "bp-title";
        var titleTxt = document.createElement("span");
        titleTxt.textContent = scn.title;
        var arrow = document.createElement("span");
        arrow.className = "bp-arrow mono";
        arrow.textContent = " ->";
        title.appendChild(titleTxt);
        title.appendChild(arrow);

        var desc = document.createElement("div");
        desc.className = "bp-desc";
        desc.textContent = scn.premise;

        tx.appendChild(meta);
        tx.appendChild(title);
        tx.appendChild(desc);

        btn.appendChild(art);
        btn.appendChild(tx);
        btn.addEventListener("click", function () {
          openConversation(scn.scenario_id);
        });
        list.appendChild(btn);
      });

      if (global.WhenyhhFX && typeof global.WhenyhhFX.wireBlueprintCrosshairs === "function") {
        global.WhenyhhFX.wireBlueprintCrosshairs(list);
      }
    }

    var pendingDraftState = null;

    function getTimeGreetingParts() {
      var hr = new Date().getHours();
      if (hr >= 4 && hr < 11) return ["Satu mesin lokal ", "untuk skenario pagi Anda."];
      if (hr >= 11 && hr < 15) return ["Satu meja kerja ", "untuk menguji cabang keputusan."];
      if (hr >= 15 && hr < 18) return ["Rancang dunia cerita ", "dan petakan konsekuensinya."];
      return ["Satu mesin lokal ", "untuk skenario bercabang."];
    }

    function renderHomeGreeting() {
      var titleEl = $("homeGreetingTitle");
      if (titleEl) {
        var parts = getTimeGreetingParts();
        titleEl.textContent = "";
        titleEl.appendChild(document.createTextNode(parts[0]));
        var em = document.createElement("i");
        em.textContent = parts[1];
        titleEl.appendChild(em);
      }
    }

    function renderDraftPreviewCard() {
      var card = $("homeDraftPreviewCard");
      if (!card) return;
      if (!pendingDraftState || !pendingDraftState.draft) {
        card.style.display = "none";
        card.textContent = "";
        return;
      }

      var d = pendingDraftState.draft;
      card.style.display = "flex";
      card.textContent = "";

      var head = document.createElement("div");
      head.className = "draft-review-head";
      var hLeft = document.createElement("div");
      var badge = document.createElement("span");
      badge.className = "seed-seg-badge";
      badge.textContent = "DRAF WORLDBUILDING (" + (SEGMENT_LABELS[d.segment] || d.segment).toUpperCase() + ")";
      var title = document.createElement("div");
      title.className = "draft-review-title";
      title.style.marginTop = "4px";
      title.textContent = d.title;
      hLeft.appendChild(badge);
      hLeft.appendChild(title);

      var modelTag = document.createElement("span");
      modelTag.className = "mono";
      modelTag.style.fontSize = "11px";
      modelTag.style.color = "var(--text-muted)";
      modelTag.textContent = "Disusun oleh: " + (pendingDraftState.model_used || "Worldbuilder");
      head.appendChild(hLeft);
      head.appendChild(modelTag);
      card.appendChild(head);

      var noteBanner = document.createElement("div");
      noteBanner.className = "risk-banner is-info";
      noteBanner.textContent = pendingDraftState.notes || "Tinjau cetak biru worldbuilding di bawah. Setujui untuk masuk ke ruang simulasi, atau klik Advanced untuk mengubah detailnya.";
      card.appendChild(noteBanner);

      var grid = document.createElement("div");
      grid.className = "draft-review-grid";

      // Block 1: Premis & Aturan Dunia
      var b1 = document.createElement("div");
      b1.className = "draft-block";
      var l1 = document.createElement("div");
      l1.className = "draft-block-label";
      l1.textContent = "Premis S00 & Aturan Dunia";
      var p1 = document.createElement("div");
      p1.style.fontSize = "12px";
      p1.style.color = "var(--text-primary)";
      p1.textContent = d.premise;
      var r1 = document.createElement("div");
      r1.style.fontSize = "11px";
      r1.style.color = "var(--text-secondary)";
      r1.textContent = "Aturan: " + (d.world_rules || "-");
      b1.appendChild(l1);
      b1.appendChild(p1);
      b1.appendChild(r1);
      grid.appendChild(b1);

      // Block 2: Pemeran Usulan (Proposed Actors)
      var b2 = document.createElement("div");
      b2.className = "draft-block";
      var l2 = document.createElement("div");
      l2.className = "draft-block-label";
      l2.textContent = "Pemeran Usulan (" + (d.actors || []).length + " Karakter)";
      b2.appendChild(l2);
      (d.actors || []).forEach(function (act) {
        var row = document.createElement("div");
        row.style.fontSize = "12px";
        row.style.color = "var(--text-primary)";
        row.textContent = "• " + act.name + " (" + act.role + ") - " + act.short_goal;
        b2.appendChild(row);
      });
      grid.appendChild(b2);

      // Block 3: Narasi Pembuka (World Primer)
      var b3 = document.createElement("div");
      b3.className = "draft-block";
      var l3 = document.createElement("div");
      l3.className = "draft-block-label";
      l3.textContent = "Pratinjau Adegan Pembuka S00";
      var p3 = document.createElement("div");
      p3.style.fontSize = "12px";
      p3.style.color = "var(--text-secondary)";
      p3.style.lineHeight = "1.5";
      p3.textContent = d.opening_narrative || d.premise;
      b3.appendChild(l3);
      b3.appendChild(p3);
      grid.appendChild(b3);

      // Block 4: Jangkar Kausal & Batas Waktu
      var b4 = document.createElement("div");
      b4.className = "draft-block";
      var l4 = document.createElement("div");
      l4.className = "draft-block-label";
      l4.textContent = "Jangkar Kausal Awal & Batas Waktu";
      b4.appendChild(l4);
      (d.initial_anchors || []).forEach(function (anc) {
        var aRow = document.createElement("div");
        aRow.style.fontSize = "12px";
        aRow.style.color = "var(--text-primary)";
        aRow.textContent = "• " + anc;
        b4.appendChild(aRow);
      });
      var clkKeys = Object.keys(d.ticking_clocks || {});
      if (clkKeys.length > 0) {
        var cRow = document.createElement("div");
        cRow.className = "mono";
        cRow.style.fontSize = "11px";
        cRow.style.color = "var(--status-warn)";
        cRow.textContent = "Batas waktu: " + clkKeys.map(function (k) { return k + "=" + d.ticking_clocks[k]; }).join(", ");
        b4.appendChild(cRow);
      }
      grid.appendChild(b4);

      card.appendChild(grid);

      // Approval Gate Actions
      var acts = document.createElement("div");
      acts.className = "draft-review-actions";

      var discardBtn = document.createElement("button");
      discardBtn.type = "button";
      discardBtn.className = "btn btn-ghost";
      discardBtn.id = "btnDiscardDraft";
      discardBtn.textContent = "Revisi Premis";
      discardBtn.addEventListener("click", function () {
        pendingDraftState = null;
        renderDraftPreviewCard();
        var inp = $("homeQuickInput");
        if (inp) inp.focus();
      });

      var advBtn = document.createElement("button");
      advBtn.type = "button";
      advBtn.className = "btn btn-secondary";
      advBtn.id = "btnEditDraftInAdvanced";
      advBtn.appendChild(Icons.el("sliders", 13));
      advBtn.appendChild(document.createTextNode("Edit di Advanced"));
      advBtn.addEventListener("click", function () {
        if (openNewConvWizard && pendingDraftState) {
          openNewConvWizard({
            draftObject: pendingDraftState.draft,
            mode: pendingDraftState.play_mode || $("homeQuickMode").value || "prose",
            folderId: pendingDraftState.folder_id || $("homeQuickFolder").value || ""
          });
        }
      });

      var approveBtn = document.createElement("button");
      approveBtn.type = "button";
      approveBtn.className = "btn btn-primary";
      approveBtn.id = "btnApproveDraftAndStart";
      approveBtn.appendChild(Icons.el("check", 14));
      approveBtn.appendChild(document.createTextNode("Setujui & Masuk Ruang Simulasi"));
      approveBtn.addEventListener("click", async function () {
        if (!pendingDraftState || !pendingDraftState.draft) return;
        approveBtn.disabled = true;
        approveBtn.textContent = "Membuat Ruang Simulasi...";
        try {
          var payload = Object.assign({}, pendingDraftState.draft);
          var chosenFolder = pendingDraftState.folder_id || ($("homeQuickFolder") && $("homeQuickFolder").value) || null;
          if (chosenFolder) payload.folder_id = chosenFolder;
          var graph = await API.createScenario(payload);
          var chosenMode = pendingDraftState.play_mode || ($("homeQuickMode") && $("homeQuickMode").value) || "prose";
          var convCfg = Object.assign({}, API.getSessionConfig(), {
            play_mode: chosenMode,
            sim_enabled: chosenMode !== "tutor"
          });
          API.setScenarioConfig(graph.scenario.scenario_id, convCfg);
          pendingDraftState = null;
          renderDraftPreviewCard();
          if ($("homeQuickInput")) $("homeQuickInput").value = "";
          await refreshFoldersAndScenarios();
          await openConversation(graph.scenario.scenario_id);
          showToast("Draf disetujui! Selamat datang di ruang simulasi '" + graph.scenario.title + "'.");
        } catch (err) {
          showToast("Gagal membuat ruang simulasi: " + err.message);
          approveBtn.disabled = false;
          approveBtn.textContent = "Setujui & Masuk Ruang Simulasi";
        }
      });

      acts.appendChild(discardBtn);
      acts.appendChild(advBtn);
      acts.appendChild(approveBtn);
      card.appendChild(acts);
    }

    function renderHomeView() {
      renderHomeGreeting();
      syncHomeFolderSelect();
      renderDraftPreviewCard();
      renderQuickChips();
      renderSeedScenariosList();
    }

    async function handleQuickStartFromHome() {
      var inp = $("homeQuickInput");
      var errEl = $("homeQuickError");
      var text = (inp.value || "").trim();
      errEl.textContent = "";

      if (!text) {
        errEl.textContent = "Tulis premis atau draf cerita singkat terlebih dahulu, atau pilih skenario siap pakai di bawah.";
        inp.focus();
        return;
      }

      var seg = $("homeQuickSegment").value || null;
      var mode = $("homeQuickMode").value || "prose";
      var folderId = $("homeQuickFolder").value || null;
      var sess = API.getSessionConfig();

      var btn = $("btnHomeQuickStart");
      var origLabel = btn.innerHTML;
      btn.disabled = true;
      btn.textContent = "Menyusun Draf Worldbuilding...";

      try {
        var res = await API.generateBlueprint({
          prompt: text,
          segment: seg || null,
          play_mode: mode,
          language: sess.language || "id",
          llm_config: API.getLLMConfig()
        });
        pendingDraftState = {
          draft: res.draft,
          generated_by_llm: res.generated_by_llm,
          model_used: res.model_used,
          notes: res.notes,
          play_mode: mode,
          folder_id: folderId
        };
        renderDraftPreviewCard();
        var card = $("homeDraftPreviewCard");
        if (card) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
        showToast("Draf worldbuilding siap ditinjau. Setujui untuk mulai atau klik Advanced.");
      } catch (err) {
        errEl.textContent = "Gagal menyusun draf worldbuilding: " + err.message;
      } finally {
        btn.disabled = false;
        btn.innerHTML = global.DOMPurify.sanitize(origLabel);
      }
    }

    // =========================================================================
    // FOLDER TREE RENDERING & MODALS (SIDEBAR)
    // =========================================================================
    function buildConvTabRow(scn, folderName) {
      var ui = getUI ? getUI() : null;
      var isAct = state.activeView === "workspace" && scn.scenario_id === state.activeScenarioId;
      var row = document.createElement("div");
      row.className = "conv-tab-row" + (isAct ? " is-active" : "");

      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "conv-tab-btn";
      btn.appendChild(Icons.el("message-square", 12));
      var tSpan = document.createElement("span");
      tSpan.className = "conv-tab-title";
      tSpan.textContent = scn.title;
      btn.appendChild(tSpan);
      var sTag = document.createElement("span");
      sTag.className = "conv-tab-seg";
      sTag.textContent = scn.segment.slice(0, 2);
      btn.appendChild(sTag);
      btn.addEventListener("click", function (ev) {
        if (ev.altKey && ui) {
          ev.preventDefault();
          ui.openScenarioContextMenu(scn, ev.clientX, ev.clientY);
          return;
        }
        openConversation(scn.scenario_id);
      });

      var acts = document.createElement("div");
      acts.className = "conv-tab-actions";

      var menuBtn = document.createElement("button");
      menuBtn.type = "button";
      menuBtn.className = "mini-icon-btn";
      menuBtn.setAttribute("aria-label", "Menu aksi untuk " + scn.title);
      menuBtn.appendChild(Icons.el("more-horizontal", 13));
      menuBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (ui) {
          var r = menuBtn.getBoundingClientRect();
          ui.openScenarioContextMenu(scn, r.right + 4, r.top);
        }
      });
      acts.appendChild(menuBtn);

      row.addEventListener("contextmenu", function (ev) {
        ev.preventDefault();
        if (ui) ui.openScenarioContextMenu(scn, ev.clientX, ev.clientY);
      });

      if (ui) {
        ui.attachHoverTooltip(row, function () {
          var prem = String(scn.premise || "");
          if (prem.length > 140) prem = prem.slice(0, 137) + "...";
          return {
            title: scn.title,
            badge: (SEGMENT_LABELS[scn.segment] || scn.segment) + (folderName ? (" / " + folderName) : ""),
            desc: prem,
            hint: "Klik buka | Klik ... atau klik kanan: Clone, Rename, Config"
          };
        });
      }

      row.appendChild(btn);
      row.appendChild(acts);
      return row;
    }

    function renderSidebarFolderTree() {
      var tree = $("folderConvTree");
      if (!tree) return;
      tree.textContent = "";

      var ui = getUI ? getUI() : null;
      var folders = state.folders || [];
      var scenarios = state.scenarios || [];
      var cntEl = $("railConvCount");
      if (cntEl) cntEl.textContent = String(scenarios.length);
      var folderById = {};
      folders.forEach(function (f) { folderById[f.folder_id] = f; });

      // 1. Render tiap folder beserta daftar percakapannya
      folders.forEach(function (fld) {
        var group = document.createElement("div");
        group.className = "folder-group";

        var members = scenarios.filter(function (s) { return s.folder_id === fld.folder_id; });
        var isEmpty = members.length === 0;

        var headRow = document.createElement("div");
        headRow.className = "folder-header-row";

        var toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className = "folder-toggle-btn";
        toggleBtn.appendChild(Icons.el(fld.is_collapsed ? "chevron-right" : "chevron-down", 12));

        // Folder kosong wajib memakai warna netral abu-abu (#8590A2), BUKAN merah bahaya
        var safeColor = isEmpty ? "var(--text-muted)" : (fld.color === "#FB7185" || fld.color === "#E11D48" ? "#2DD4BF" : fld.color);
        var fIconWrap = document.createElement("span");
        fIconWrap.style.color = safeColor;
        fIconWrap.style.display = "inline-flex";
        fIconWrap.appendChild(Icons.el(fld.is_collapsed ? "folder" : "folder-open", 13));
        toggleBtn.appendChild(fIconWrap);

        var nameSpan = document.createElement("span");
        nameSpan.className = "folder-name-text";
        nameSpan.textContent = fld.name;
        toggleBtn.appendChild(nameSpan);

        var cntBadge = document.createElement("span");
        cntBadge.className = "folder-count-badge";
        cntBadge.textContent = String(members.length);
        toggleBtn.appendChild(cntBadge);

        toggleBtn.addEventListener("click", async function () {
          var nextState = !fld.is_collapsed;
          fld.is_collapsed = nextState;
          renderSidebarFolderTree();
          try {
            await API.updateFolder(fld.folder_id, { is_collapsed: nextState });
          } catch (_e) {}
        });

        var acts = document.createElement("div");
        acts.className = "folder-header-actions";

        var edBtn = document.createElement("button");
        edBtn.type = "button";
        edBtn.className = "mini-icon-btn";
        edBtn.title = "Ubah nama atau warna folder";
        edBtn.appendChild(Icons.el("edit", 12));
        edBtn.addEventListener("click", function () { openFolderFormModal(fld); });

        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "mini-icon-btn is-danger";
        delBtn.title = "Hapus folder (percakapan di dalamnya tetap aman)";
        delBtn.appendChild(Icons.el("trash", 12));
        delBtn.addEventListener("click", function () { handleDeleteFolder(fld); });

        acts.appendChild(edBtn);
        acts.appendChild(delBtn);

        headRow.appendChild(toggleBtn);
        headRow.appendChild(acts);
        headRow.addEventListener("contextmenu", function (ev) {
          ev.preventDefault();
          if (!ui) return;
          ui.openContextMenu(ev.clientX, ev.clientY, "Folder: " + fld.name, [
            { label: fld.is_collapsed ? "Buka Folder" : "Tutup Folder", icon: "folder-open", onClick: function () { toggleBtn.click(); } },
            { label: "Buat Percakapan di Folder Ini", icon: "plus", onClick: function () { if (openNewConvWizard) openNewConvWizard({ folderId: fld.folder_id }); } },
            { label: "Ubah Nama & Warna Folder", icon: "edit", onClick: function () { openFolderFormModal(fld); } },
            { separator: true },
            { label: "Hapus Folder (Isi Tetap Aman)", icon: "trash", danger: true, onClick: function () { handleDeleteFolder(fld); } }
          ]);
        });
        if (ui) {
          ui.attachHoverTooltip(headRow, function () {
            var names = members.slice(0, 3).map(function (m) { return m.title; }).join(", ");
            return {
              title: "Folder: " + fld.name,
              badge: members.length + " percakapan",
              desc: members.length > 0 ? ("Berisi: " + names + (members.length > 3 ? ", ..." : "")) : "Folder ini belum berisi percakapan.",
              hint: "Klik buka/tutup | Klik kanan untuk opsi folder"
            };
          });
        }
        group.appendChild(headRow);

        var childrenBox = document.createElement("div");
        childrenBox.className = "folder-children" + (fld.is_collapsed ? " is-collapsed" : "");
        if (isEmpty) {
          var emptyF = document.createElement("div");
          emptyF.style.fontSize = "11px";
          emptyF.style.color = "var(--text-muted)";
          emptyF.style.padding = "3px 6px";
          emptyF.textContent = "(Folder kosong)";
          childrenBox.appendChild(emptyF);
        } else {
          members.forEach(function (scn) {
            childrenBox.appendChild(buildConvTabRow(scn, fld.name));
          });
        }
        group.appendChild(childrenBox);
        tree.appendChild(group);
      });

      // 2. Render percakapan yang belum masuk folder
      var unfiled = scenarios.filter(function (s) { return !s.folder_id || !folderById[s.folder_id]; });
      if (folders.length > 0 && unfiled.length > 0) {
        var sepLbl = document.createElement("div");
        sepLbl.style.fontSize = "10px";
        sepLbl.style.color = "var(--text-muted)";
        sepLbl.style.padding = "4px 6px 2px";
        sepLbl.style.textTransform = "uppercase";
        sepLbl.style.letterSpacing = "0.04em";
        sepLbl.textContent = "Tanpa Folder";
        tree.appendChild(sepLbl);
      }
      unfiled.forEach(function (scn) {
        tree.appendChild(buildConvTabRow(scn, null));
      });
    }

    function openFolderFormModal(existingFolder) {
      var isEdit = Boolean(existingFolder);
      $("modalFormTitle").textContent = isEdit ? ("Ubah Folder: " + existingFolder.name) : "Buat Folder Percakapan Baru";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var selectedColor = (existingFolder && FOLDER_COLORS.indexOf(existingFolder.color) !== -1)
        ? existingFolder.color
        : FOLDER_COLORS[0];

      var fg1 = document.createElement("div");
      fg1.className = "field-group";
      var l1 = document.createElement("label");
      l1.className = "field-label"; l1.setAttribute("for", "fldNameInput");
      l1.textContent = "Nama Folder (contoh: Novel Fantasi, Latihan Sidang, Riset Kebijakan)";
      var inp = document.createElement("input");
      inp.id = "fldNameInput"; inp.className = "field-input"; inp.type = "text";
      inp.value = isEdit ? existingFolder.name : "";
      inp.placeholder = "Masukkan nama folder...";
      var err = document.createElement("div"); err.className = "inline-error";
      fg1.appendChild(l1); fg1.appendChild(inp); fg1.appendChild(err);
      body.appendChild(fg1);

      var fg2 = document.createElement("div");
      fg2.className = "field-group";
      var l2 = document.createElement("div");
      l2.className = "field-label"; l2.textContent = "Warna Identitas Folder";
      var swatchRow = document.createElement("div");
      swatchRow.className = "folder-color-row";

      FOLDER_COLORS.forEach(function (hex) {
        var sw = document.createElement("button");
        sw.type = "button";
        sw.className = "folder-color-swatch" + (hex === selectedColor ? " is-selected" : "");
        sw.style.background = hex;
        sw.setAttribute("aria-label", "Pilih warna " + hex);
        sw.addEventListener("click", function () {
          selectedColor = hex;
          swatchRow.querySelectorAll(".folder-color-swatch").forEach(function (el) {
            el.classList.toggle("is-selected", el === sw);
          });
        });
        swatchRow.appendChild(sw);
      });
      fg2.appendChild(l2); fg2.appendChild(swatchRow);
      body.appendChild(fg2);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var saveBtn = document.createElement("button");
      saveBtn.type = "button"; saveBtn.className = "btn btn-primary";
      saveBtn.textContent = isEdit ? "Simpan Folder" : "Buat Folder";
      saveBtn.addEventListener("click", async function () {
        var name = inp.value.trim();
        if (!name) { err.textContent = "Nama folder wajib diisi."; return; }
        saveBtn.disabled = true;
        try {
          if (isEdit) {
            await API.updateFolder(existingFolder.folder_id, { name: name, color: selectedColor });
          } else {
            await API.createFolder({ name: name, color: selectedColor });
          }
          closeModal("modalForm");
          await refreshFoldersAndScenarios();
          renderAll();
          showToast(isEdit ? ("Folder '" + name + "' diperbarui.") : ("Folder '" + name + "' dibuat."));
        } catch (e) {
          err.textContent = e.message;
          saveBtn.disabled = false;
        }
      });

      foot.appendChild(cancelBtn); foot.appendChild(saveBtn);
      openModal("modalForm");
      inp.focus();
    }

    async function handleDeleteFolder(fld) {
      try {
        await API.deleteFolder(fld.folder_id);
        await refreshFoldersAndScenarios();
        renderAll();
        showToast("Folder '" + fld.name + "' dihapus. Semua percakapan di dalamnya tetap aman.");
      } catch (err) {
        showToast("Gagal menghapus folder: " + err.message);
      }
    }

    function openAssignFolderModal(scn) {
      $("modalFormTitle").textContent = "Pindahkan Percakapan ke Folder";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var info = document.createElement("div");
      info.className = "risk-banner is-info";
      info.textContent = "Pilih folder tujuan untuk percakapan '" + scn.title + "'. Memindahkan folder tidak mengubah isi chat atau cabang Git-DAG.";
      body.appendChild(info);

      var fg = document.createElement("div");
      fg.className = "field-group";
      var lbl = document.createElement("label");
      lbl.className = "field-label"; lbl.setAttribute("for", "assignFolderSel");
      lbl.textContent = "Folder Tujuan";
      var sel = document.createElement("select");
      sel.id = "assignFolderSel"; sel.className = "field-select";

      var noneOpt = document.createElement("option");
      noneOpt.value = ""; noneOpt.textContent = "Tanpa Folder";
      if (!scn.folder_id) noneOpt.selected = true;
      sel.appendChild(noneOpt);

      (state.folders || []).forEach(function (f) {
        var o = document.createElement("option");
        o.value = f.folder_id; o.textContent = f.name;
        if (scn.folder_id === f.folder_id) o.selected = true;
        sel.appendChild(o);
      });
      fg.appendChild(lbl); fg.appendChild(sel);
      body.appendChild(fg);

      var quickNewBtn = document.createElement("button");
      quickNewBtn.type = "button"; quickNewBtn.className = "btn btn-secondary";
      quickNewBtn.textContent = "+ Buat Folder Baru Dulu";
      quickNewBtn.addEventListener("click", function () {
        closeModal("modalForm");
        openFolderFormModal(null);
      });
      body.appendChild(quickNewBtn);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var saveBtn = document.createElement("button");
      saveBtn.type = "button"; saveBtn.className = "btn btn-primary"; saveBtn.textContent = "Simpan Lokasi";
      saveBtn.addEventListener("click", async function () {
        saveBtn.disabled = true;
        try {
          var targetFid = sel.value || null;
          await API.assignScenarioFolder(scn.scenario_id, targetFid);
          closeModal("modalForm");
          await refreshFoldersAndScenarios();
          renderAll();
          showToast("Lokasi folder untuk '" + scn.title + "' diperbarui.");
        } catch (err) {
          showToast("Gagal memindahkan folder: " + err.message);
          saveBtn.disabled = false;
        }
      });

      foot.appendChild(cancelBtn); foot.appendChild(saveBtn);
      openModal("modalForm");
    }

    function wireHomeAndFolderEvents() {
      var qStartBtn = $("btnHomeQuickStart");
      if (qStartBtn) qStartBtn.addEventListener("click", handleQuickStartFromHome);

      var qInp = $("homeQuickInput");
      if (qInp) {
        qInp.addEventListener("keydown", function (ev) {
          if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            handleQuickStartFromHome();
          }
        });
      }

      var wizBtn = $("btnHomeOpenWizard");
      if (wizBtn) {
        wizBtn.addEventListener("click", function () {
          var draftTxt = ($("homeQuickInput").value || "").trim();
          if (openNewConvWizard) {
            if (pendingDraftState && pendingDraftState.draft) {
              openNewConvWizard({
                draftObject: pendingDraftState.draft,
                mode: $("homeQuickMode").value,
                folderId: $("homeQuickFolder").value
              });
            } else {
              openNewConvWizard({
                prefillPremise: draftTxt,
                segment: $("homeQuickSegment").value,
                mode: $("homeQuickMode").value,
                folderId: $("homeQuickFolder").value
              });
            }
          }
        });
      }

      var lGuide = $("btnLauncherGuide");
      if (lGuide) lGuide.addEventListener("click", function () { openModal("modalGuide"); });

      var lFaq = $("btnLauncherFaq");
      if (lFaq) lFaq.addEventListener("click", function () { openModal("modalFaq"); });

      var lModel = $("btnLauncherModel");
      if (lModel) lModel.addEventListener("click", function () { if (openModelModal) openModelModal(); });

      var nfBtn = $("btnNewFolder");
      if (nfBtn) nfBtn.addEventListener("click", function () { openFolderFormModal(null); });
    }

    return {
      renderHomeView: renderHomeView,
      renderSidebarFolderTree: renderSidebarFolderTree,
      openFolderFormModal: openFolderFormModal,
      openAssignFolderModal: openAssignFolderModal,
      wireHomeAndFolderEvents: wireHomeAndFolderEvents
    };
  }

  global.WhenyhhHomeFolders = { create: createHomeAndFoldersController };
})(window);
