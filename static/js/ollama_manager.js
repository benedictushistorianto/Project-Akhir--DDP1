/* Whenyhh.ai Integrated Ollama & Local GGUF Manager UI Controller
 * Menggantikan kebutuhan menjalankan start_ollama_8gb.bat & import_gguf_ollama.bat terpisah.
 * 100% DOM aman (tanpa raw HTML), tanpa penyimpanan permanen berisiko.
 */
(function (global) {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  function createOllamaManagerController(opts) {
    var API = opts.API;
    var showToast = opts.showToast || function () {};
    var onSelectModel = opts.onSelectModel || function () {};
    var busy = false;
    var lastStatus = null;

    function setBanner(msg, level) {
      var el = $("ollamaMgrStatusBanner");
      if (!el) return;
      if (!msg) {
        el.style.display = "none";
        el.textContent = "";
        return;
      }
      el.style.display = "block";
      el.className = "risk-banner " + (level === "danger" ? "is-danger" : (level === "warn" ? "is-warning" : "is-info"));
      el.textContent = msg;
    }

    function setBusy(flag, label) {
      busy = Boolean(flag);
      var btns = [
        "btnOllamaRefresh",
        "btnOllamaRestart",
        "btnOllamaStop",
        "btnOllamaPickGguf",
        "btnOllamaImportGguf",
        "btnOllamaModifyModel"
      ];
      btns.forEach(function (id) {
        var b = $(id);
        if (b) b.disabled = busy;
      });
      if (busy && label) {
        setBanner(label, "info");
      }
    }

    function renderStatus(snap) {
      lastStatus = snap || null;
      var badge = $("ollamaSrvStateBadge");
      var gpuEl = $("ollamaGpuReadout");
      var runList = $("ollamaRunningList");
      var instList = $("ollamaInstalledList");
      var modBaseSel = $("ollamaModBaseModel");

      if (!snap) return;

      if (badge) {
        if (!snap.installed) {
          badge.textContent = "Ollama Belum Terpasang";
          badge.className = "ollama-state-pill is-off";
        } else if (snap.running) {
          badge.textContent = "Ollama Aktif (127.0.0.1:11434)";
          badge.className = "ollama-state-pill is-on";
        } else {
          badge.textContent = "Ollama Mati";
          badge.className = "ollama-state-pill is-off";
        }
      }

      if (gpuEl) {
        if (snap.gpu && snap.gpu.total_mb > 0) {
          var usedGb = (snap.gpu.used_mb / 1024).toFixed(1);
          var totGb = (snap.gpu.total_mb / 1024).toFixed(1);
          var freeGb = (snap.gpu.free_mb / 1024).toFixed(1);
          gpuEl.textContent = snap.gpu.name + " | VRAM: " + usedGb + " / " + totGb + " GB (Bebas " + freeGb + " GB)";
        } else {
          gpuEl.textContent = "GPU NVIDIA tidak terdeteksi oleh nvidia-smi (mode CPU / iGPU).";
        }
      }

      // 1. Model Aktif di VRAM/RAM (ollama ps)
      if (runList) {
        runList.textContent = "";
        var running = snap.running_models || [];
        if (running.length === 0) {
          var emptyR = document.createElement("div");
          emptyR.className = "ollama-empty-line";
          emptyR.textContent = snap.running
            ? "Belum ada model yang sedang dimuat di VRAM/RAM."
            : "Nyalakan layanan Ollama terlebih dahulu untuk memuat model.";
          runList.appendChild(emptyR);
        } else {
          running.forEach(function (rm) {
            var row = document.createElement("div");
            row.className = "ollama-model-row";

            var info = document.createElement("div");
            info.className = "ollama-model-info";
            var nm = document.createElement("div");
            nm.className = "ollama-model-name mono";
            nm.textContent = rm.name;
            var meta = document.createElement("div");
            meta.className = "ollama-model-meta mono";
            meta.textContent =
              rm.size_gb + " GB | GPU " + rm.vram_pct + "% / CPU " + rm.cpu_pct + "%" +
              (rm.context_length ? (" | ctx " + rm.context_length) : "");
            info.appendChild(nm);
            info.appendChild(meta);

            var acts = document.createElement("div");
            acts.className = "ollama-model-actions";
            var unloadBtn = document.createElement("button");
            unloadBtn.type = "button";
            unloadBtn.className = "gk-action-pill";
            unloadBtn.textContent = "Unload VRAM";
            unloadBtn.addEventListener("click", function () {
              handleUnloadModel(rm.name);
            });
            acts.appendChild(unloadBtn);

            row.appendChild(info);
            row.appendChild(acts);
            runList.appendChild(row);
          });
        }
      }

      // 2. Model Terpasang (ollama list)
      var models = snap.models || [];
      if (modBaseSel) {
        var prevBase = modBaseSel.value;
        modBaseSel.textContent = "";
        if (models.length === 0) {
          var noneOpt = document.createElement("option");
          noneOpt.value = "";
          noneOpt.textContent = "(Belum ada model Ollama terpasang)";
          modBaseSel.appendChild(noneOpt);
        } else {
          models.forEach(function (m) {
            var opt = document.createElement("option");
            opt.value = m.name;
            opt.textContent = m.name + " (" + m.size_gb + " GB)";
            modBaseSel.appendChild(opt);
          });
          if (prevBase && models.some(function (m) { return m.name === prevBase; })) {
            modBaseSel.value = prevBase;
          }
        }
      }

      if (instList) {
        instList.textContent = "";
        if (models.length === 0) {
          var emptyI = document.createElement("div");
          emptyI.className = "ollama-empty-line";
          emptyI.textContent = snap.running
            ? "Belum ada model terdaftar di Ollama. Gunakan form Impor GGUF Lokal di bawah."
            : "Layanan Ollama belum aktif.";
          instList.appendChild(emptyI);
        } else {
          models.forEach(function (m) {
            var row = document.createElement("div");
            row.className = "ollama-model-row";

            var info = document.createElement("div");
            info.className = "ollama-model-info";
            var nm = document.createElement("div");
            nm.className = "ollama-model-name mono";
            nm.textContent = m.name;
            var meta = document.createElement("div");
            meta.className = "ollama-model-meta mono";
            meta.textContent =
              m.size_gb + " GB" +
              (m.parameter_size ? (" | " + m.parameter_size) : "") +
              (m.quantization ? (" | " + m.quantization) : "");
            info.appendChild(nm);
            info.appendChild(meta);

            var acts = document.createElement("div");
            acts.className = "ollama-model-actions";

            var useBtn = document.createElement("button");
            useBtn.type = "button";
            useBtn.className = "gk-action-pill";
            useBtn.textContent = "Pakai";
            useBtn.addEventListener("click", function () {
              onSelectModel(m.name);
              showToast("Model aktif diset ke Ollama: " + m.name);
            });

            var loadBtn = document.createElement("button");
            loadBtn.type = "button";
            loadBtn.className = "gk-action-pill";
            loadBtn.textContent = "Load";
            loadBtn.addEventListener("click", function () {
              handleLoadModel(m.name);
            });

            var modBtn = document.createElement("button");
            modBtn.type = "button";
            modBtn.className = "gk-action-pill";
            modBtn.textContent = "Modifikasi";
            modBtn.addEventListener("click", function () {
              if ($("ollamaModBaseModel")) $("ollamaModBaseModel").value = m.name;
              var cleanBase = m.name.replace(/:latest$/, "");
              if ($("ollamaModTargetName")) $("ollamaModTargetName").value = cleanBase + "-custom";
              var detailsEl = $("ollamaModifyDetails");
              if (detailsEl) detailsEl.open = true;
              if ($("ollamaModTargetName")) $("ollamaModTargetName").focus();
            });

            var delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "gk-action-pill is-danger-pill";
            delBtn.textContent = "Hapus";
            delBtn.addEventListener("click", function () {
              handleDeleteModel(m.name);
            });

            acts.appendChild(useBtn);
            acts.appendChild(loadBtn);
            acts.appendChild(modBtn);
            acts.appendChild(delBtn);

            row.appendChild(info);
            row.appendChild(acts);
            instList.appendChild(row);
          });
        }
      }
    }

    async function refreshStatus(silent) {
      try {
        var snap = await API.getOllamaStatus();
        renderStatus(snap);
        if (!silent) setBanner("", "info");
        return snap;
      } catch (err) {
        if (!silent) setBanner("Gagal membaca status Ollama: " + err.message, "danger");
        return null;
      }
    }

    async function handleServiceAction(action) {
      if (busy) return;
      var ctxVal = parseInt(($("ollamaSrvCtx") && $("ollamaSrvCtx").value) || "4096", 10) || 4096;
      var kvVal = ($("ollamaSrvKv") && $("ollamaSrvKv").value) || "q8_0";
      var faVal = $("ollamaSrvFlashAttn") ? $("ollamaSrvFlashAttn").checked : true;
      setBusy(true, action === "stop" ? "Menghentikan layanan Ollama lokal..." : "Menyalakan / me-restart Ollama dengan flag hemat VRAM...");
      try {
        var snap = await API.controlOllamaService({
          action: action,
          context_length: ctxVal,
          kv_cache_type: kvVal,
          flash_attention: faVal
        });
        renderStatus(snap);
        setBanner(snap.message || "Status layanan Ollama diperbarui.", snap.running || action === "stop" ? "info" : "warn");
        showToast(snap.message || "Layanan Ollama diperbarui.");
      } catch (err) {
        setBanner("Gagal mengatur layanan Ollama: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    async function handleLoadModel(modelName) {
      if (busy) return;
      var ctxVal = parseInt(($("ollamaLoadCtx") && $("ollamaLoadCtx").value) || ($("cfgNumCtx") && $("cfgNumCtx").value) || "4096", 10) || 4096;
      var keepVal = ($("ollamaLoadKeepAlive") && $("ollamaLoadKeepAlive").value) || "15m";
      var ngpuVal = parseInt(($("ollamaLoadNumGpu") && $("ollamaLoadNumGpu").value) || "-1", 10);
      if (isNaN(ngpuVal)) ngpuVal = -1;
      setBusy(true, "Memuat '" + modelName + "' ke VRAM/RAM (ctx=" + ctxVal + ")...");
      try {
        var snap = await API.loadOllamaModel({
          model: modelName,
          num_ctx: ctxVal,
          keep_alive: keepVal,
          num_gpu: ngpuVal
        });
        renderStatus(snap);
        onSelectModel(modelName);
        setBanner(snap.message || ("Model '" + modelName + "' berhasil dimuat."), "info");
        showToast("Model '" + modelName + "' dimuat dan siap dipakai.");
      } catch (err) {
        setBanner("Gagal memuat model: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    async function handleUnloadModel(modelName) {
      if (busy) return;
      setBusy(true, "Mengeluarkan '" + modelName + "' dari VRAM/RAM...");
      try {
        var snap = await API.unloadOllamaModel(modelName);
        renderStatus(snap);
        setBanner(snap.message || ("Model '" + modelName + "' telah di-unload."), "info");
        showToast("VRAM dibebaskan dari '" + modelName + "'.");
      } catch (err) {
        setBanner("Gagal unload model: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    async function handleDeleteModel(modelName) {
      if (busy) return;
      if (!global.confirm("Hapus alias model '" + modelName + "' dari daftar Ollama? (File .gguf asli di drive D: tidak ikut terhapus.)")) {
        return;
      }
      setBusy(true, "Menghapus alias model '" + modelName + "'...");
      try {
        var snap = await API.deleteOllamaModel(modelName);
        renderStatus(snap);
        setBanner(snap.message || ("Model '" + modelName + "' dihapus."), "info");
        showToast("Alias model dihapus dari Ollama.");
      } catch (err) {
        setBanner("Gagal menghapus model: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    async function handlePickGguf() {
      if (busy) return;
      setBusy(true, "Membuka dialog pilih file .gguf Windows (cek taskbar bila tidak langsung muncul di depan)...");
      try {
        var res = await API.pickLocalGguf();
        if (res && res.picked && res.path) {
          if ($("ollamaImportPath")) $("ollamaImportPath").value = res.path;
          if ($("ollamaImportName") && res.suggested_name) $("ollamaImportName").value = res.suggested_name;
          setBanner("File terpilih: " + res.path, "info");
        } else {
          setBanner((res && res.message) || "Pemilihan file dibatalkan.", "warn");
        }
      } catch (err) {
        setBanner("Dialog pilih file gagal: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    async function handleImportGguf() {
      if (busy) return;
      var pathVal = ($("ollamaImportPath") && $("ollamaImportPath").value || "").trim();
      var nameVal = ($("ollamaImportName") && $("ollamaImportName").value || "").trim();
      var ctxVal = parseInt(($("ollamaImportCtx") && $("ollamaImportCtx").value) || "4096", 10) || 4096;
      var ngpuVal = parseInt(($("ollamaImportNumGpu") && $("ollamaImportNumGpu").value) || "-1", 10);
      if (isNaN(ngpuVal)) ngpuVal = -1;
      if (!pathVal) {
        setBanner("Pilih atau tempel path lengkap file .gguf terlebih dahulu.", "warn");
        return;
      }
      setBusy(true, "Mengimpor file .gguf ke Ollama (bisa memakan 10-60 detik untuk model besar)...");
      try {
        var snap = await API.importLocalGguf({
          gguf_path: pathVal,
          model_name: nameVal,
          num_ctx: ctxVal,
          temperature: parseFloat(($("cfgTemp") && $("cfgTemp").value) || "0.7") || 0.7,
          num_gpu: ngpuVal
        });
        renderStatus(snap);
        if (snap.imported_model) {
          onSelectModel(snap.imported_model);
        }
        setBanner(snap.message || "Impor GGUF berhasil.", "info");
        showToast(snap.message || "Model GGUF berhasil diimpor ke Ollama.");
      } catch (err) {
        setBanner("Impor GGUF gagal: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    async function handleModifyModel() {
      if (busy) return;
      var baseVal = ($("ollamaModBaseModel") && $("ollamaModBaseModel").value || "").trim();
      var targetVal = ($("ollamaModTargetName") && $("ollamaModTargetName").value || "").trim();
      var ctxVal = parseInt(($("ollamaModCtx") && $("ollamaModCtx").value) || "4096", 10) || 4096;
      var ngpuVal = parseInt(($("ollamaModNumGpu") && $("ollamaModNumGpu").value) || "-1", 10);
      if (isNaN(ngpuVal)) ngpuVal = -1;
      var tempVal = parseFloat(($("ollamaModTemp") && $("ollamaModTemp").value) || "0.7");
      if (isNaN(tempVal)) tempVal = 0.7;
      var topPVal = parseFloat(($("ollamaModTopP") && $("ollamaModTopP").value) || "0.9");
      if (isNaN(topPVal)) topPVal = 0.9;
      var rpVal = parseFloat(($("ollamaModRepeatPenalty") && $("ollamaModRepeatPenalty").value) || "1.1");
      if (isNaN(rpVal)) rpVal = 1.1;
      var sysVal = ($("ollamaModSystem") && $("ollamaModSystem").value || "").trim();

      if (!baseVal || !targetVal) {
        setBanner("Pilih model dasar dan isi nama profil model hasil modifikasi.", "warn");
        return;
      }
      setBusy(true, "Menyimpan modifikasi model '" + targetVal + "' di Ollama...");
      try {
        var snap = await API.modifyOllamaModel({
          base_model: baseVal,
          target_name: targetVal,
          num_ctx: ctxVal,
          temperature: tempVal,
          top_p: topPVal,
          repeat_penalty: rpVal,
          num_gpu: ngpuVal,
          system_prompt: sysVal
        });
        renderStatus(snap);
        if (snap.modified_model) {
          onSelectModel(snap.modified_model);
        }
        setBanner(snap.message || "Modifikasi model tersimpan.", "info");
        showToast("Profil model '" + targetVal + "' siap dipakai.");
      } catch (err) {
        setBanner("Gagal memodifikasi model: " + err.message, "danger");
      } finally {
        setBusy(false);
      }
    }

    function wireEvents() {
      if ($("btnOllamaRefresh")) $("btnOllamaRefresh").addEventListener("click", function () { refreshStatus(false); });
      if ($("btnOllamaRestart")) $("btnOllamaRestart").addEventListener("click", function () { handleServiceAction("restart"); });
      if ($("btnOllamaStop")) $("btnOllamaStop").addEventListener("click", function () { handleServiceAction("stop"); });
      if ($("btnOllamaPickGguf")) $("btnOllamaPickGguf").addEventListener("click", handlePickGguf);
      if ($("btnOllamaImportGguf")) $("btnOllamaImportGguf").addEventListener("click", handleImportGguf);
      if ($("btnOllamaModifyModel")) $("btnOllamaModifyModel").addEventListener("click", handleModifyModel);
    }

    wireEvents();

    return {
      refreshStatus: refreshStatus,
      getLastStatus: function () { return lastStatus; }
    };
  }

  global.WhenyhhOllamaMgr = {
    create: createOllamaManagerController
  };
})(window);
