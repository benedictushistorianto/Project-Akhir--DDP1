/* Whenyhh.ai Stretchable Panes (Spotify/Gemini), Cursor Hover Tooltip & Context Action Menu */
(function (global) {
  "use strict";

  var RAIL_WIDTH_KEY = "whenyhh_rail_width_px";
  var SIDEBAR_WIDTH_KEY = "whenyhh_sidebar_width_px";
  var RAIL_COMPACT_PX = 64;
  var RAIL_SNAP_THRESHOLD = 132;
  var RAIL_MIN_EXPANDED = 184;
  var RAIL_DEFAULT_EXPANDED = 244;
  var RAIL_MAX_PX = 360;
  var SIDEBAR_MIN_PX = 200;
  var SIDEBAR_DEFAULT_PX = 248;
  var SIDEBAR_MAX_PX = 360;

  function createUIInteractions(ctx) {
    var API = ctx.API;
    var Icons = ctx.Icons;
    var state = ctx.state;
    var $ = ctx.$;
    var showToast = ctx.showToast;
    var openModal = ctx.openModal;
    var closeModal = ctx.closeModal;
    var openConversation = ctx.openConversation;
    var refreshFoldersAndScenarios = ctx.refreshFoldersAndScenarios;
    var renderAll = ctx.renderAll;
    var modalsRef = ctx.getModals;
    var homeFoldersRef = ctx.getHomeFolders;

    var currentRailWidth = RAIL_DEFAULT_EXPANDED;
    var lastExpandedRailWidth = RAIL_DEFAULT_EXPANDED;
    var currentSidebarWidth = SIDEBAR_DEFAULT_PX;

    // =========================================================================
    // 1. STRETCHABLE LEFT RAIL & SIDEBAR (Spotify / Gemini Resize UX)
    // =========================================================================
    function applyRailWidth(px) {
      var shell = $("cockpitShell");
      if (!shell) return;
      var isCompact = px < RAIL_SNAP_THRESHOLD;
      var clamped = isCompact
        ? RAIL_COMPACT_PX
        : Math.max(RAIL_MIN_EXPANDED, Math.min(RAIL_MAX_PX, Math.round(px)));
      currentRailWidth = clamped;
      if (!isCompact) lastExpandedRailWidth = clamped;

      document.documentElement.style.setProperty("--rail-width", clamped + "px");
      shell.setAttribute("data-rail-mode", isCompact ? "compact" : "expanded");
      sessionStorage.setItem(RAIL_WIDTH_KEY, String(clamped));
    }

    function applySidebarWidth(px) {
      var clamped = Math.max(SIDEBAR_MIN_PX, Math.min(SIDEBAR_MAX_PX, Math.round(px)));
      currentSidebarWidth = clamped;
      document.documentElement.style.setProperty("--sidebar-width", clamped + "px");
      sessionStorage.setItem(SIDEBAR_WIDTH_KEY, String(clamped));
    }

    function toggleRailStretch() {
      var shell = $("cockpitShell");
      if (!shell) return;
      var isCompact = shell.getAttribute("data-rail-mode") === "compact";
      if (isCompact) {
        applyRailWidth(lastExpandedRailWidth || RAIL_DEFAULT_EXPANDED);
      } else {
        applyRailWidth(RAIL_COMPACT_PX);
      }
    }

    function initStretchablePanes() {
      var savedRail = parseInt(sessionStorage.getItem(RAIL_WIDTH_KEY) || "", 10);
      applyRailWidth(isNaN(savedRail) ? RAIL_DEFAULT_EXPANDED : savedRail);

      var savedSb = parseInt(sessionStorage.getItem(SIDEBAR_WIDTH_KEY) || "", 10);
      applySidebarWidth(isNaN(savedSb) ? SIDEBAR_DEFAULT_PX : savedSb);

      var toggleBtn = $("btnToggleRailStretch");
      if (toggleBtn) {
        toggleBtn.addEventListener("click", toggleRailStretch);
      }

      // Rail drag handle
      var railHandle = $("railResizer");
      if (railHandle) {
        railHandle.addEventListener("dblclick", function () {
          applyRailWidth(RAIL_DEFAULT_EXPANDED);
        });
        railHandle.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
          hideTooltip();
          closeContextMenu();
          railHandle.classList.add("is-dragging");
          document.body.classList.add("is-resizing-pane");

          function onMove(moveEv) {
            applyRailWidth(moveEv.clientX);
          }
          function onUp() {
            railHandle.classList.remove("is-dragging");
            document.body.classList.remove("is-resizing-pane");
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
          }
          window.addEventListener("mousemove", onMove);
          window.addEventListener("mouseup", onUp);
        });
      }

      // Sidebar drag handle
      var sbHandle = $("sidebarResizer");
      if (sbHandle) {
        sbHandle.addEventListener("dblclick", function () {
          applySidebarWidth(SIDEBAR_DEFAULT_PX);
        });
        sbHandle.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
          hideTooltip();
          closeContextMenu();
          sbHandle.classList.add("is-dragging");
          document.body.classList.add("is-resizing-pane");

          function onMove(moveEv) {
            var nextW = moveEv.clientX - currentRailWidth;
            applySidebarWidth(nextW);
          }
          function onUp() {
            sbHandle.classList.remove("is-dragging");
            document.body.classList.remove("is-resizing-pane");
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
          }
          window.addEventListener("mousemove", onMove);
          window.addEventListener("mouseup", onUp);
        });
      }
    }

    // =========================================================================
    // 2. CURSOR-FOLLOWING HOVER TOOLTIP
    // =========================================================================
    var tooltipEl = null;

    function positionTooltip(clientX, clientY) {
      if (!tooltipEl) return;
      var pad = 14;
      var vw = window.innerWidth;
      var vh = window.innerHeight;
      var rect = tooltipEl.getBoundingClientRect();
      var left = clientX + pad;
      var top = clientY + pad;
      if (left + rect.width > vw - 10) {
        left = Math.max(10, clientX - rect.width - pad);
      }
      if (top + rect.height > vh - 10) {
        top = Math.max(10, clientY - rect.height - pad);
      }
      tooltipEl.style.left = left + "px";
      tooltipEl.style.top = top + "px";
    }

    function showTooltip(data, clientX, clientY) {
      tooltipEl = $("cursorTooltip");
      if (!tooltipEl || !data) return;
      // Jangan tampilkan tooltip bila menu konteks sedang terbuka
      var ctxMenu = $("contextActionMenu");
      if (ctxMenu && ctxMenu.classList.contains("is-open")) return;

      tooltipEl.textContent = "";
      var head = document.createElement("div");
      head.className = "ctip-head";
      var t = document.createElement("span");
      t.className = "ctip-title";
      t.textContent = data.title || "";
      head.appendChild(t);
      if (data.badge) {
        var b = document.createElement("span");
        b.className = "ctip-badge";
        b.textContent = data.badge;
        head.appendChild(b);
      }
      tooltipEl.appendChild(head);

      if (data.desc) {
        var d = document.createElement("div");
        d.className = "ctip-desc";
        d.textContent = data.desc;
        tooltipEl.appendChild(d);
      }

      if (data.hint) {
        var h = document.createElement("div");
        h.className = "ctip-hint";
        h.textContent = data.hint;
        tooltipEl.appendChild(h);
      }

      tooltipEl.setAttribute("aria-hidden", "false");
      tooltipEl.classList.add("is-visible");
      positionTooltip(clientX, clientY);
    }

    function hideTooltip() {
      tooltipEl = $("cursorTooltip");
      if (!tooltipEl) return;
      tooltipEl.classList.remove("is-visible");
      tooltipEl.setAttribute("aria-hidden", "true");
    }

    function attachHoverTooltip(el, getDataFn) {
      if (!el) return;
      el.addEventListener("mouseenter", function (ev) {
        showTooltip(getDataFn(), ev.clientX, ev.clientY);
      });
      el.addEventListener("mousemove", function (ev) {
        if (tooltipEl && tooltipEl.classList.contains("is-visible")) {
          positionTooltip(ev.clientX, ev.clientY);
        }
      });
      el.addEventListener("mouseleave", hideTooltip);
      el.addEventListener("mousedown", hideTooltip);
    }

    // =========================================================================
    // 3. FLOATING CONTEXT ACTION MENU (LEFT-CLICK ... OR RIGHT-CLICK)
    // =========================================================================
    function closeContextMenu() {
      var menu = $("contextActionMenu");
      if (!menu) return;
      menu.classList.remove("is-open");
      menu.setAttribute("aria-hidden", "true");
    }

    function openContextMenu(clientX, clientY, headerTitle, items) {
      hideTooltip();
      var menu = $("contextActionMenu");
      if (!menu) return;
      menu.textContent = "";

      if (headerTitle) {
        var hd = document.createElement("div");
        hd.className = "ctx-menu-header";
        hd.textContent = headerTitle;
        menu.appendChild(hd);
      }

      items.forEach(function (item) {
        if (item.separator) {
          var sep = document.createElement("div");
          sep.className = "ctx-menu-sep";
          menu.appendChild(sep);
          return;
        }
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ctx-menu-item" + (item.danger ? " is-danger" : "");
        btn.setAttribute("role", "menuitem");
        if (item.disabled) btn.disabled = true;
        if (item.icon) btn.appendChild(Icons.el(item.icon, 14));
        var lbl = document.createElement("span");
        lbl.textContent = item.label;
        btn.appendChild(lbl);
        btn.addEventListener("click", function (ev) {
          ev.stopPropagation();
          closeContextMenu();
          if (typeof item.onClick === "function") item.onClick();
        });
        menu.appendChild(btn);
      });

      menu.classList.add("is-open");
      menu.setAttribute("aria-hidden", "false");

      // Clamp menu inside viewport
      var rect = menu.getBoundingClientRect();
      var vw = window.innerWidth;
      var vh = window.innerHeight;
      var left = Math.min(clientX, vw - rect.width - 10);
      var top = Math.min(clientY, vh - rect.height - 10);
      menu.style.left = Math.max(8, left) + "px";
      menu.style.top = Math.max(8, top) + "px";
    }

    // =========================================================================
    // 4. CHANNEL / CONVERSATION ACTIONS (CLONE, RENAME, INSPECT CONFIG)
    // =========================================================================
    async function handleCloneScenario(scn) {
      try {
        showToast("Menduplikasi percakapan '" + scn.title + "'...");
        var clonedGraph = await API.cloneScenario(scn.scenario_id, {
          title: scn.title + " (Salinan)",
          folder_id: scn.folder_id || null
        });
        await refreshFoldersAndScenarios();
        await openConversation(clonedGraph.scenario.scenario_id);
        showToast("Salinan '" + clonedGraph.scenario.title + "' berhasil dibuat.");
      } catch (err) {
        showToast("Gagal meng-clone percakapan: " + err.message);
      }
    }

    function openRenameScenarioModal(scn) {
      $("modalFormTitle").textContent = "Ubah Nama Percakapan";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var fg = document.createElement("div");
      fg.className = "field-group";
      var lbl = document.createElement("label");
      lbl.className = "field-label"; lbl.setAttribute("for", "renameScnInp");
      lbl.textContent = "Judul Percakapan Baru";
      var inp = document.createElement("input");
      inp.id = "renameScnInp"; inp.className = "field-input"; inp.type = "text";
      inp.value = scn.title;
      var err = document.createElement("div"); err.className = "inline-error";
      fg.appendChild(lbl); fg.appendChild(inp); fg.appendChild(err);
      body.appendChild(fg);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var saveBtn = document.createElement("button");
      saveBtn.type = "button"; saveBtn.className = "btn btn-primary"; saveBtn.textContent = "Simpan Nama";
      saveBtn.addEventListener("click", async function () {
        var nextTitle = inp.value.trim();
        if (!nextTitle) { err.textContent = "Judul tidak boleh kosong."; return; }
        saveBtn.disabled = true;
        try {
          await API.updateScenario(scn.scenario_id, { title: nextTitle });
          closeModal("modalForm");
          await refreshFoldersAndScenarios();
          if (state.activeScenarioId === scn.scenario_id && state.graph) {
            state.graph.scenario.title = nextTitle;
          }
          renderAll();
          showToast("Judul percakapan diubah menjadi '" + nextTitle + "'.");
        } catch (e) {
          err.textContent = e.message;
          saveBtn.disabled = false;
        }
      });

      foot.appendChild(cancelBtn); foot.appendChild(saveBtn);
      openModal("modalForm");
      inp.focus();
      inp.select();
    }

    async function openInspectScenarioConfigModal(scn) {
      $("modalFormTitle").textContent = "Cek & Sunting Konfigurasi: " + scn.title;
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var loading = document.createElement("div");
      loading.style.fontSize = "12px";
      loading.style.color = "var(--text-secondary)";
      loading.textContent = "Memuat konfigurasi dari SQLite lokal...";
      body.appendChild(loading);
      openModal("modalForm");

      try {
        var cfg = await API.fetchScenarioConfig(scn.scenario_id);
        var sess = API.getScenarioConfig(scn.scenario_id);
        body.textContent = "";

        var statGrid = document.createElement("div");
        statGrid.className = "kpi-grid";
        [
          ["Cabang / Simpul", cfg.branches_count + " cabang / " + cfg.nodes_count + " simpul"],
          ["Aktor / Jangkar", cfg.actors_count + " aktor / " + cfg.anchors_count + " jangkar"],
          ["Mode & Sim Aktif", sess.play_mode + " | " + (sess.sim_enabled ? ("Sim " + sess.sim_intensity) : "Sim Mati")],
          ["Seed Deterministik", String(cfg.rng_seed)]
        ].forEach(function (pair) {
          var cell = document.createElement("div");
          cell.className = "kpi-cell";
          var lb = document.createElement("div");
          lb.className = "kpi-label"; lb.textContent = pair[0];
          var vl = document.createElement("div");
          vl.className = "kpi-value"; vl.style.fontSize = "13px"; vl.textContent = pair[1];
          cell.appendChild(lb); cell.appendChild(vl);
          statGrid.appendChild(cell);
        });
        body.appendChild(statGrid);

        var row1 = document.createElement("div");
        row1.className = "field-row-2";
        var fgT = document.createElement("div"); fgT.className = "field-group";
        var lT = document.createElement("label"); lT.className = "field-label"; lT.textContent = "Judul Percakapan";
        var iT = document.createElement("input"); iT.className = "field-input"; iT.value = cfg.title;
        fgT.appendChild(lT); fgT.appendChild(iT);

        var fgS = document.createElement("div"); fgS.className = "field-group";
        var lS = document.createElement("label"); lS.className = "field-label"; lS.textContent = "Kategori";
        var sS = document.createElement("select"); sS.className = "field-select";
        [["umum", "Umum & Latihan"], ["kebijakan", "Kebijakan Publik"], ["kreator", "Cerita & Kreator"]].forEach(function (p) {
          var o = document.createElement("option"); o.value = p[0]; o.textContent = p[1];
          if (p[0] === cfg.segment) o.selected = true;
          sS.appendChild(o);
        });
        fgS.appendChild(lS); fgS.appendChild(sS);
        row1.appendChild(fgT); row1.appendChild(fgS);
        body.appendChild(row1);

        var fgP = document.createElement("div"); fgP.className = "field-group";
        var lP = document.createElement("label"); lP.className = "field-label"; lP.textContent = "Premis S00";
        var taP = document.createElement("textarea"); taP.className = "field-textarea"; taP.rows = 3; taP.value = cfg.premise;
        fgP.appendChild(lP); fgP.appendChild(taP);
        body.appendChild(fgP);

        var fgR = document.createElement("div"); fgR.className = "field-group";
        var lR = document.createElement("label"); lR.className = "field-label"; lR.textContent = "Aturan Dunia";
        var taR = document.createElement("textarea"); taR.className = "field-textarea"; taR.rows = 2; taR.value = cfg.world_rules;
        fgR.appendChild(lR); fgR.appendChild(taR);
        body.appendChild(fgR);

        var err = document.createElement("div"); err.className = "inline-error";
        body.appendChild(err);

        var sessBtn = document.createElement("button");
        sessBtn.type = "button"; sessBtn.className = "btn btn-secondary";
        sessBtn.textContent = "Ubah Mode / Sim / POV...";
        sessBtn.addEventListener("click", function () {
          closeModal("modalForm");
          if (modalsRef && modalsRef()) modalsRef().openSessionConfigModal();
        });

        var closeBtn = document.createElement("button");
        closeBtn.type = "button"; closeBtn.className = "btn btn-secondary"; closeBtn.textContent = "Tutup";
        closeBtn.addEventListener("click", function () { closeModal("modalForm"); });

        var saveBtn = document.createElement("button");
        saveBtn.type = "button"; saveBtn.className = "btn btn-primary"; saveBtn.textContent = "Simpan Perubahan";
        saveBtn.addEventListener("click", async function () {
          if (!iT.value.trim() || !taP.value.trim()) {
            err.textContent = "Judul dan premis wajib diisi.";
            return;
          }
          saveBtn.disabled = true;
          try {
            await API.updateScenario(scn.scenario_id, {
              title: iT.value.trim(),
              segment: sS.value,
              premise: taP.value.trim(),
              world_rules: taR.value.trim()
            });
            closeModal("modalForm");
            await refreshFoldersAndScenarios();
            if (state.activeScenarioId === scn.scenario_id) {
              await openConversation(scn.scenario_id);
            } else {
              renderAll();
            }
            showToast("Konfigurasi percakapan berhasil disimpan.");
          } catch (e) {
            err.textContent = e.message;
            saveBtn.disabled = false;
          }
        });

        foot.appendChild(sessBtn);
        foot.appendChild(closeBtn);
        foot.appendChild(saveBtn);
      } catch (err) {
        body.textContent = "Gagal memuat konfigurasi: " + err.message;
      }
    }

    function openScenarioContextMenu(scn, clientX, clientY) {
      var isSeed = String(scn.scenario_id || "").indexOf("seed_") === 0;
      var hf = homeFoldersRef ? homeFoldersRef() : null;
      var md = modalsRef ? modalsRef() : null;

      openContextMenu(clientX, clientY, scn.title, [
        {
          label: "Buka Percakapan",
          icon: "message-square",
          onClick: function () { openConversation(scn.scenario_id); }
        },
        {
          label: "Clone / Duplikasi",
          icon: "copy",
          onClick: function () { handleCloneScenario(scn); }
        },
        {
          label: "Ubah Nama (Rename)",
          icon: "edit",
          onClick: function () { openRenameScenarioModal(scn); }
        },
        {
          label: "Cek & Sunting Config",
          icon: "sliders",
          onClick: function () { openInspectScenarioConfigModal(scn); }
        },
        {
          label: "Pindahkan ke Folder",
          icon: "folder",
          onClick: function () { if (hf) hf.openAssignFolderModal(scn); }
        },
        { separator: true },
        {
          label: "Ekspor Markdown (.md)",
          icon: "download",
          onClick: function () { global.location.href = API.getExportUrl(scn.scenario_id, "md"); }
        },
        {
          label: "Ekspor JSON (.json)",
          icon: "download",
          onClick: function () { global.location.href = API.getExportUrl(scn.scenario_id, "json"); }
        },
        { separator: true },
        {
          label: isSeed ? "Hapus (Skenario Bawaan Dilindungi)" : "Hapus Percakapan",
          icon: "trash",
          danger: true,
          disabled: isSeed,
          onClick: function () { if (md) md.triggerDeleteScenario(scn.scenario_id, scn.title); }
        }
      ]);
    }

    function openRenameBranchModal(br) {
      $("modalFormTitle").textContent = "Ubah Nama Cabang";
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var fg = document.createElement("div");
      fg.className = "field-group";
      var lbl = document.createElement("label");
      lbl.className = "field-label"; lbl.setAttribute("for", "renameBrInp");
      lbl.textContent = "Nama Cabang Baru";
      var inp = document.createElement("input");
      inp.id = "renameBrInp"; inp.className = "field-input mono"; inp.type = "text";
      inp.value = br.name;
      var err = document.createElement("div"); err.className = "inline-error";
      fg.appendChild(lbl); fg.appendChild(inp); fg.appendChild(err);
      body.appendChild(fg);

      var cancelBtn = document.createElement("button");
      cancelBtn.type = "button"; cancelBtn.className = "btn btn-secondary"; cancelBtn.textContent = "Batal";
      cancelBtn.addEventListener("click", function () { closeModal("modalForm"); });

      var saveBtn = document.createElement("button");
      saveBtn.type = "button"; saveBtn.className = "btn btn-primary"; saveBtn.textContent = "Simpan Nama";
      saveBtn.addEventListener("click", async function () {
        var nextName = inp.value.trim();
        if (!nextName) { err.textContent = "Nama cabang tidak boleh kosong."; return; }
        saveBtn.disabled = true;
        try {
          await API.renameBranch(br.branch_id, nextName);
          closeModal("modalForm");
          if (state.graph) {
            state.graph = await API.getGraph(state.graph.scenario.scenario_id, { branch_id: br.branch_id });
            renderAll();
          }
          showToast("Nama cabang diubah menjadi '" + nextName + "'.");
        } catch (e) {
          err.textContent = e.message;
          saveBtn.disabled = false;
        }
      });

      foot.appendChild(cancelBtn); foot.appendChild(saveBtn);
      openModal("modalForm");
      inp.focus();
      inp.select();
    }

    function openInspectBranchModal(br, headNode, branchNodesCount) {
      $("modalFormTitle").textContent = "Info & Konfigurasi Cabang: " + br.name;
      var body = $("modalFormBody");
      var foot = $("modalFormFoot");
      body.textContent = "";
      foot.textContent = "";

      var grid = document.createElement("div");
      grid.className = "kpi-grid";
      [
        ["ID Cabang", br.branch_id],
        ["Simpul HEAD", headNode ? ("S" + String(headNode.turn_index).padStart(2, "0") + " (" + headNode.node_id.slice(0, 10) + ")") : "S00"],
        ["Jumlah Simpul", String(branchNodesCount) + " giliran di cabang ini"],
        ["Input Token Terakhir", headNode ? (headNode.prompt_tokens + " tok") : "0 tok"]
      ].forEach(function (pair) {
        var cell = document.createElement("div");
        cell.className = "kpi-cell";
        var lb = document.createElement("div"); lb.className = "kpi-label"; lb.textContent = pair[0];
        var vl = document.createElement("div"); vl.className = "kpi-value"; vl.style.fontSize = "13px"; vl.textContent = pair[1];
        cell.appendChild(lb); cell.appendChild(vl);
        grid.appendChild(cell);
      });
      body.appendChild(grid);

      if (headNode && headNode.arc_summary) {
        var box = document.createElement("div");
        box.className = "memory-box";
        var t = document.createElement("div"); t.className = "memory-box-title"; t.textContent = "Ringkasan Alur Cabang";
        var d = document.createElement("div"); d.style.fontSize = "12px"; d.style.color = "var(--text-secondary)"; d.textContent = headNode.arc_summary;
        box.appendChild(t); box.appendChild(d);
        body.appendChild(box);
      }

      var closeBtn = document.createElement("button");
      closeBtn.type = "button"; closeBtn.className = "btn btn-primary"; closeBtn.textContent = "Tutup";
      closeBtn.addEventListener("click", function () { closeModal("modalForm"); });
      foot.appendChild(closeBtn);
      openModal("modalForm");
    }

    function openBranchContextMenu(br, headNode, branchNodesCount, clientX, clientY, onCheckoutFn) {
      var isMain = br.name.toLowerCase() === "main";
      var md = modalsRef ? modalsRef() : null;
      var canMerge = state.graph && state.graph.branches && state.graph.branches.length > 1;

      openContextMenu(clientX, clientY, "Cabang: " + br.name, [
        {
          label: "Pindah ke Cabang Ini",
          icon: "git-commit",
          onClick: function () { if (br.head_node_id && onCheckoutFn) onCheckoutFn(br.head_node_id, br.branch_id); }
        },
        {
          label: "Clone / Fork Cabang dari HEAD",
          icon: "git-fork",
          onClick: function () {
            if (md) md.openForkModal(br.head_node_id, headNode ? headNode.turn_index : 0);
          }
        },
        {
          label: isMain ? "Ubah Nama (main dilindungi)" : "Ubah Nama Cabang",
          icon: "edit",
          disabled: isMain,
          onClick: function () { openRenameBranchModal(br); }
        },
        {
          label: "Cek Info & Config Cabang",
          icon: "info",
          onClick: function () { openInspectBranchModal(br, headNode, branchNodesCount); }
        },
        { separator: true },
        {
          label: "Merge Cabang Ini...",
          icon: "git-merge",
          disabled: !canMerge,
          onClick: function () { if (md) md.openMergeModal(br.branch_id); }
        },
        {
          label: isMain ? "Hapus (main dilindungi)" : "Hapus Cabang",
          icon: "trash",
          danger: true,
          disabled: isMain,
          onClick: function () { if (md) md.triggerDeleteBranch(br.branch_id, br.name); }
        }
      ]);
    }

    function wireGlobalCloseListeners() {
      document.addEventListener("click", function (ev) {
        var menu = $("contextActionMenu");
        if (menu && menu.classList.contains("is-open") && !menu.contains(ev.target)) {
          closeContextMenu();
        }
      });
      window.addEventListener("scroll", hideTooltip, true);
      window.addEventListener("resize", function () {
        closeContextMenu();
        hideTooltip();
      });
    }

    return {
      initStretchablePanes: initStretchablePanes,
      toggleRailStretch: toggleRailStretch,
      attachHoverTooltip: attachHoverTooltip,
      hideTooltip: hideTooltip,
      openContextMenu: openContextMenu,
      closeContextMenu: closeContextMenu,
      openScenarioContextMenu: openScenarioContextMenu,
      openBranchContextMenu: openBranchContextMenu,
      wireGlobalCloseListeners: wireGlobalCloseListeners
    };
  }

  global.WhenyhhUIInteractions = { create: createUIInteractions };
})(window);
