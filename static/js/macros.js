/* Whenyhh.ai Customizable Keyboard Macros Page & Global Shortcut Dispatcher */
(function (global) {
  "use strict";

  var BROWSER_RESERVED_HINTS = {
    "ctrl+t": true,
    "ctrl+w": true,
    "ctrl+n": true,
    "ctrl+shift+t": true
  };

  var ACTION_DESCRIPTIONS = {
    new_conversation: "Membuka jendela wizard pembuatan percakapan baru.",
    new_branch: "Membuat cabang alternatif (Fork) dari simpul aktif.",
    new_folder: "Membuka formulir pembuatan folder percakapan baru.",
    open_launcher: "Kembali ke halaman Beranda Mulai Skenario Baru.",
    toggle_rail: "Merentangkan atau melipat panel percakapan dan folder di sisi kiri.",
    toggle_inspector: "Melipat atau membuka kembali panel Inspektor di sisi kanan.",
    edit_memory: "Membuka editor memori status, relasi, dan batas waktu cabang.",
    open_model: "Membuka jendela pengaturan model lokal (Ollama / LM Studio / BYOM).",
    toggle_verbose: "Menghidupkan atau mematikan tampilan log proses AI real-time.",
    cycle_view: "Berpindah bergantian antara tampilan Chat, Split, dan Graf.",
    open_macros: "Membuka halaman Kustomisasi Makro dan Pintasan Keyboard ini."
  };

  function normalizeShortcutFromEvent(ev) {
    var key = ev.key;
    if (!key) return null;
    if (["Control", "Shift", "Alt", "Meta"].indexOf(key) !== -1) return null;

    var parts = [];
    if (ev.ctrlKey) parts.push("Ctrl");
    if (ev.altKey) parts.push("Alt");
    if (ev.shiftKey) parts.push("Shift");
    if (ev.metaKey) parts.push("Meta");

    // Wajib minimal 1 tombol modifier agar tidak mengganggu pengetikan teks biasa
    if (parts.length === 0) return null;

    var cleanKey = key.length === 1 ? key.toUpperCase() : key;
    if (cleanKey === " ") cleanKey = "Space";
    parts.push(cleanKey);
    return parts.join("+");
  }

  function createMacrosController(ctx) {
    var API = ctx.API;
    var Icons = ctx.Icons;
    var state = ctx.state;
    var $ = ctx.$;
    var showToast = ctx.showToast;
    var executeAction = ctx.executeAction;

    var recordingMacroId = null;     // macro_id sedang direkam di tabel sistem
    var recordingCustomInput = false;

    async function loadMacros() {
      try {
        state.macros = await API.listMacros();
      } catch (_err) {
        state.macros = [];
      }
      renderMacrosPage();
    }

    function renderKeycaps(container, shortcutStr) {
      container.textContent = "";
      String(shortcutStr || "").split("+").filter(Boolean).forEach(function (part) {
        var k = document.createElement("kbd");
        k.className = "macro-kbd";
        k.textContent = part.trim();
        container.appendChild(k);
      });
    }

    function buildMacroRow(macro, isCustom) {
      var row = document.createElement("div");
      var isRec = recordingMacroId === macro.macro_id;
      row.className = "macro-row" + (isRec ? " is-recording" : "") + (!macro.is_enabled ? " is-disabled" : "");

      var info = document.createElement("div");
      info.className = "macro-info";
      var title = document.createElement("div");
      title.className = "macro-title";
      title.textContent = macro.label;
      var sub = document.createElement("div");
      sub.className = "macro-sub";
      sub.textContent = isCustom
        ? ("Perintah / Aksi: " + (macro.command_text || "(kosong)"))
        : (ACTION_DESCRIPTIONS[macro.action_key] || macro.action_key);
      info.appendChild(title);
      info.appendChild(sub);

      var keycaps = document.createElement("div");
      keycaps.className = "macro-keycaps";
      if (isRec) {
        var recBadge = document.createElement("span");
        recBadge.className = "macro-kbd";
        recBadge.textContent = "Tekan kombinasi tombol... (Esc batal)";
        keycaps.appendChild(recBadge);
      } else {
        renderKeycaps(keycaps, macro.shortcut);
      }

      var acts = document.createElement("div");
      acts.className = "macro-row-actions";

      var recBtn = document.createElement("button");
      recBtn.type = "button";
      recBtn.className = "btn btn-secondary";
      recBtn.textContent = isRec ? "Batal" : "Rekam Tombol";
      recBtn.addEventListener("click", function () {
        recordingCustomInput = false;
        recordingMacroId = isRec ? null : macro.macro_id;
        renderMacrosPage();
      });

      var toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "btn btn-ghost";
      toggleBtn.textContent = macro.is_enabled ? "Aktif" : "Mati";
      toggleBtn.addEventListener("click", async function () {
        try {
          await API.upsertMacro({
            macro_id: macro.macro_id,
            action_key: macro.action_key,
            label: macro.label,
            shortcut: macro.shortcut,
            category: macro.category,
            command_text: macro.command_text,
            is_enabled: !macro.is_enabled
          });
          await loadMacros();
          showToast("Makro '" + macro.label + "' " + (!macro.is_enabled ? "diaktifkan." : "dinonaktifkan."));
        } catch (err) {
          showToast("Gagal mengubah status makro: " + err.message);
        }
      });

      acts.appendChild(recBtn);
      acts.appendChild(toggleBtn);

      if (isCustom) {
        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "mini-icon-btn is-danger";
        delBtn.title = "Hapus makro kustom";
        delBtn.appendChild(Icons.el("trash", 14));
        delBtn.addEventListener("click", async function () {
          try {
            await API.deleteMacro(macro.macro_id);
            await loadMacros();
            showToast("Makro kustom '" + macro.label + "' dihapus.");
          } catch (err) {
            showToast("Gagal menghapus makro: " + err.message);
          }
        });
        acts.appendChild(delBtn);
      }

      row.appendChild(info);
      row.appendChild(keycaps);
      row.appendChild(acts);
      return row;
    }

    function renderMacrosPage() {
      var sysList = $("systemMacrosList");
      var cusList = $("customMacrosList");
      if (!sysList || !cusList) return;
      sysList.textContent = "";
      cusList.textContent = "";

      var all = state.macros || [];
      var sysMacros = all.filter(function (m) { return m.category === "system"; });
      var cusMacros = all.filter(function (m) { return m.category === "custom"; });

      sysMacros.forEach(function (m) {
        sysList.appendChild(buildMacroRow(m, false));
      });

      if (cusMacros.length === 0) {
        var empty = document.createElement("div");
        empty.style.fontSize = "12px";
        empty.style.color = "var(--text-muted)";
        empty.style.padding = "4px 2px";
        empty.textContent = "Belum ada makro perintah kustom. Tambahkan di formulir di atas untuk mempercepat aksi chat atau perintah /fork.";
        cusList.appendChild(empty);
      } else {
        cusMacros.forEach(function (m) {
          cusList.appendChild(buildMacroRow(m, true));
        });
      }
    }

    async function handleSaveCustomMacro() {
      var lblInp = $("customMacroLabel");
      var scInp = $("customMacroShortcut");
      var cmdInp = $("customMacroCmd");
      var errEl = $("customMacroError");
      errEl.textContent = "";

      var label = (lblInp.value || "").trim();
      var shortcut = (scInp.value || "").trim();
      var cmdText = (cmdInp.value || "").trim();
      if (!label) { errEl.textContent = "Nama makro wajib diisi."; lblInp.focus(); return; }
      if (!shortcut) { errEl.textContent = "Pintasan tombol wajib diisi (klik Rekam lalu tekan tombol)."; scInp.focus(); return; }
      if (!cmdText) { errEl.textContent = "Teks aksi atau perintah wajib diisi."; cmdInp.focus(); return; }

      try {
        await API.upsertMacro({
          action_key: "custom_command",
          label: label,
          shortcut: shortcut,
          category: "custom",
          command_text: cmdText,
          is_enabled: true
        });
        lblInp.value = "";
        scInp.value = "";
        cmdInp.value = "";
        await loadMacros();
        showToast("Makro kustom '" + label + "' (" + shortcut + ") tersimpan.");
      } catch (err) {
        errEl.textContent = err.message;
      }
    }

    async function handleGlobalKeydown(ev) {
      // 1. Jika sedang merekam pintasan untuk makro sistem
      if (recordingMacroId) {
        if (ev.key === "Escape") {
          ev.preventDefault();
          recordingMacroId = null;
          renderMacrosPage();
          return;
        }
        var combo = normalizeShortcutFromEvent(ev);
        if (!combo) return;
        ev.preventDefault();
        ev.stopPropagation();

        var target = (state.macros || []).find(function (m) { return m.macro_id === recordingMacroId; });
        recordingMacroId = null;
        if (!target) { renderMacrosPage(); return; }

        try {
          await API.upsertMacro({
            macro_id: target.macro_id,
            action_key: target.action_key,
            label: target.label,
            shortcut: combo,
            category: target.category,
            command_text: target.command_text,
            is_enabled: target.is_enabled
          });
          await loadMacros();
          var extra = BROWSER_RESERVED_HINTS[combo.toLowerCase()]
            ? " (Catatan: pintasan ini mungkin dipesan peramban pada tab biasa.)"
            : "";
          showToast("Pintasan '" + target.label + "' diubah ke " + combo + "." + extra);
        } catch (err) {
          renderMacrosPage();
          showToast("Gagal menyimpan pintasan: " + err.message);
        }
        return;
      }

      // 2. Jika sedang merekam pintasan di input makro kustom
      if (recordingCustomInput) {
        if (ev.key === "Escape") {
          ev.preventDefault();
          recordingCustomInput = false;
          var rBtn = $("btnRecordCustomMacro");
          if (rBtn) rBtn.textContent = "Rekam";
          return;
        }
        var customCombo = normalizeShortcutFromEvent(ev);
        if (!customCombo) return;
        ev.preventDefault();
        ev.stopPropagation();
        recordingCustomInput = false;
        var scInp = $("customMacroShortcut");
        var rBtn2 = $("btnRecordCustomMacro");
        if (scInp) scInp.value = customCombo;
        if (rBtn2) rBtn2.textContent = "Rekam";
        return;
      }

      // 3. Dispatch global shortcut bila tidak ada modal blokir T&C terbuka
      var tcModal = $("modalTc");
      if (tcModal && tcModal.classList.contains("is-open") && !API.isTcAccepted()) return;

      var pressed = normalizeShortcutFromEvent(ev);
      if (!pressed) return;

      var matched = (state.macros || []).find(function (m) {
        return m.is_enabled && String(m.shortcut || "").toLowerCase() === pressed.toLowerCase();
      });
      if (!matched) return;

      ev.preventDefault();
      if (executeAction) {
        executeAction(matched);
      }
    }

    function wireMacrosEvents() {
      var recCustomBtn = $("btnRecordCustomMacro");
      if (recCustomBtn) {
        recCustomBtn.addEventListener("click", function () {
          recordingMacroId = null;
          recordingCustomInput = !recordingCustomInput;
          recCustomBtn.textContent = recordingCustomInput ? "Tekan tombol..." : "Rekam";
          renderMacrosPage();
        });
      }

      var saveCustomBtn = $("btnSaveCustomMacro");
      if (saveCustomBtn) saveCustomBtn.addEventListener("click", handleSaveCustomMacro);

      var resetBtn = $("btnMacrosReset");
      if (resetBtn) {
        resetBtn.addEventListener("click", async function () {
          try {
            state.macros = await API.resetMacros();
            recordingMacroId = null;
            renderMacrosPage();
            showToast("Seluruh pintasan sistem dikembalikan ke pengaturan bawaan.");
          } catch (err) {
            showToast("Gagal mereset makro: " + err.message);
          }
        });
      }

      document.addEventListener("keydown", handleGlobalKeydown, true);
    }

    return {
      loadMacros: loadMacros,
      renderMacrosPage: renderMacrosPage,
      wireMacrosEvents: wireMacrosEvents
    };
  }

  global.WhenyhhMacros = { create: createMacrosController };
})(window);
