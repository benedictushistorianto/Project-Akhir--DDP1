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
    var selectedGguf = null;

    function suggestAliasFromFilename(filename) {
      var stem = String(filename || "").replace(/\.gguf$/i, "").toLowerCase();
      var slug = stem.replace(/[^a-z0-9._-]+/g, "-").replace(/^[-.]+|[-.]+$/g, "");
      return (slug.slice(0, 80) || "local-gguf");
    }

    function setProgress(visible, pct, label) {
      var wrap = $("ollamaImportProgress");
      var bar = $("ollamaImportProgressBar");
      var lbl = $("ollamaImportProgressLabel");
      if (!wrap) return;
      wrap.style.display = visible ? "flex" : "none";
      if (bar && pct !== undefined && pct !== null) {
        bar.style.width = Math.max(0, Math.min(100, Number(pct) || 0)) + "%";
      }
      if (lbl && label !== undefined) {
        lbl.textContent = label;
      }
    }

    function setSelectedGguf(sel) {
      selectedGguf = sel || null;
      var pathHidden = $("ollamaImportPath");
      var card = $("ollamaSelectedGgufCard");
      var nameEl = $("ollamaSelectedGgufName");
      var metaEl = $("ollamaSelectedGgufMeta");
      var dropzone = $("ollamaGgufDropzone");
      var aliasInput = $("ollamaImportName");

      if (!selectedGguf) {
        if (pathHidden) pathHidden.value = "";
        if (card) card.style.display = "none";
        if (dropzone) dropzone.classList.remove("has-selection");
        return;
      }

      if (pathHidden) pathHidden.value = selectedGguf.path || "";
      if (dropzone) dropzone.classList.add("has-selection");
      if (card) card.style.display = "flex";
      if (nameEl) nameEl.textContent = selectedGguf.name || "model.gguf";
      if (metaEl) {
        var sizeTxt = selectedGguf.sizeGb ? (selectedGguf.sizeGb + " GB") : "";
        var modeTxt = selectedGguf.mode === "path"
          ? ("Disk lokal instan: " + selectedGguf.path)
          : "Mode unggah streaming ke Ollama lokal";
        metaEl.textContent = sizeTxt ? (sizeTxt + " | " + modeTxt) : modeTxt;
      }
      if (aliasInput && selectedGguf.suggestedName) {
        aliasInput.value = selectedGguf.suggestedName;
      }
    }

    function clearSelectedGguf() {
      if (busy) return;
      setSelectedGguf(null);
      setProgress(false, 0, "");
      if ($("ollamaGgufFileInput")) $("ollamaGgufFileInput").value = "";
      if ($("ollamaImportName")) $("ollamaImportName").value = "";
      setBanner("", "info");
    }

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
        "btnOllamaClearGguf",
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
          var extra = "";
          if (snap.gpu.util_pct !== null && snap.gpu.util_pct !== undefined) {
            extra += " | GPU " + snap.gpu.util_pct + "%";
          }
          if (snap.gpu.temp_c !== null && snap.gpu.temp_c !== undefined) {
            extra += " | " + snap.gpu.temp_c + " C";
          }
          gpuEl.textContent = snap.gpu.name + " | VRAM: " + usedGb + " / " + totGb + " GB (Bebas " + freeGb + " GB)" + extra;
          gpuEl.classList.add("is-gpu-ok");
        } else {
          gpuEl.textContent = "GPU NVIDIA tidak terdeteksi oleh nvidia-smi (mode CPU / iGPU).";
          gpuEl.classList.remove("is-gpu-ok");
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
          if (snap.running && $("ollamaImportDetails")) {
            $("ollamaImportDetails").open = true;
          }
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

    async function handleDroppedOrPickedBrowserFile(file) {
      if (!file || busy) return;
      var fname = String(file.name || "");
      if (!/\.gguf$/i.test(fname)) {
        setBanner("File yang dipilih harus berekstensi .gguf (terpilih: " + (fname || "tidak diketahui") + ").", "warn");
        return;
      }
      var sizeGb = file.size ? (file.size / (1024 * 1024 * 1024)).toFixed(2) : "";
      setBusy(true, "Mencocokkan file '" + fname + "' di disk lokal...");
      try {
        var res = await API.resolveLocalGguf({
          filename: fname,
          size_bytes: file.size || 0
        });
        if (res && res.resolved && res.path) {
          setSelectedGguf({
            mode: "path",
            path: res.path,
            name: fname,
            sizeGb: res.size_gb || sizeGb,
            suggestedName: res.suggested_name || suggestAliasFromFilename(fname),
            file: null
          });
          setBanner("Lokasi file lokal terdeteksi: " + res.path, "info");
        } else {
          setSelectedGguf({
            mode: "upload",
            path: "",
            name: fname,
            sizeGb: (res && res.size_gb) || sizeGb,
            suggestedName: (res && res.suggested_name) || suggestAliasFromFilename(fname),
            file: file
          });
          setBanner("File '" + fname + "' siap diimpor ke Ollama via unggah streaming lokal.", "info");
        }
      } catch (_err) {
        setSelectedGguf({
          mode: "upload",
          path: "",
          name: fname,
          sizeGb: sizeGb,
          suggestedName: suggestAliasFromFilename(fname),
          file: file
        });
        setBanner("File '" + fname + "' siap diimpor ke Ollama.", "info");
      } finally {
        setBusy(false);
      }
    }

    async function handlePickGguf() {
      if (busy) return;
      setBusy(true, "Membuka jendela pilih file .gguf...");
      try {
        var res = await API.pickLocalGguf();
        if (res && res.picked && res.path) {
          setSelectedGguf({
            mode: "path",
            path: res.path,
            name: res.filename || res.path.split(/[\\/]/).pop() || "model.gguf",
            sizeGb: res.size_gb || "",
            suggestedName: res.suggested_name || suggestAliasFromFilename(res.path),
            file: null
          });
          setBanner("File terpilih: " + res.path, "info");
        } else if (res && res.use_browser_picker && $("ollamaGgufFileInput")) {
          setBanner("", "info");
          $("ollamaGgufFileInput").click();
        } else {
          setBanner((res && res.message) || "Pemilihan file dibatalkan.", "warn");
        }
      } catch (err) {
        if ($("ollamaGgufFileInput")) {
          $("ollamaGgufFileInput").click();
        } else {
          setBanner("Dialog pilih file gagal: " + err.message, "danger");
        }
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
      var tempVal = parseFloat(($("cfgTemp") && $("cfgTemp").value) || "0.7") || 0.7;

      var isUploadMode = selectedGguf && selectedGguf.mode === "upload" && selectedGguf.file;
      if (!isUploadMode && !pathVal) {
        setBanner("Tarik dan lepas file .gguf atau klik 'Buka Jendela Pilih File .gguf' terlebih dahulu.", "warn");
        return;
      }

      setBusy(true, "Mengimpor file .gguf ke Ollama (bisa memakan 10-60 detik untuk model besar)...");
      setProgress(true, isUploadMode ? 5 : 40, isUploadMode ? "Mengunggah file .gguf ke server lokal (0%)..." : "Mendaftarkan model ke Ollama...");
      try {
        var snap;
        if (isUploadMode) {
          snap = await API.importLocalGgufUpload(
            selectedGguf.file,
            {
              model_name: nameVal,
              num_ctx: ctxVal,
              temperature: tempVal,
              num_gpu: ngpuVal
            },
            function (pct) {
              if (pct >= 100) {
                setProgress(true, 100, "Unggah selesai (100%). Ollama sedang memproses model...");
              } else {
                setProgress(true, pct, "Mengunggah file .gguf ke server lokal (" + pct + "%)...");
              }
            }
          );
        } else {
          snap = await API.importLocalGguf({
            gguf_path: pathVal,
            model_name: nameVal,
            num_ctx: ctxVal,
            temperature: tempVal,
            num_gpu: ngpuVal
          });
          setProgress(true, 100, "Impor GGUF selesai.");
        }
        renderStatus(snap);
        if (snap.imported_model) {
          onSelectModel(snap.imported_model);
        }
        setBanner(snap.message || "Impor GGUF berhasil.", "info");
        showToast(snap.message || "Model GGUF berhasil diimpor ke Ollama.");
      } catch (err) {
        setBanner("Impor GGUF gagal: " + err.message, "danger");
      } finally {
        setProgress(false, 0, "");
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
      if ($("btnOllamaPickGguf")) {
        $("btnOllamaPickGguf").addEventListener("click", function (ev) {
          ev.stopPropagation();
          handlePickGguf();
        });
      }
      if ($("btnOllamaClearGguf")) $("btnOllamaClearGguf").addEventListener("click", clearSelectedGguf);
      if ($("btnOllamaImportGguf")) $("btnOllamaImportGguf").addEventListener("click", handleImportGguf);
      if ($("btnOllamaModifyModel")) $("btnOllamaModifyModel").addEventListener("click", handleModifyModel);

      var fileInput = $("ollamaGgufFileInput");
      if (fileInput) {
        fileInput.addEventListener("change", function () {
          var f = fileInput.files && fileInput.files[0];
          if (f) handleDroppedOrPickedBrowserFile(f);
        });
      }

      var dropzone = $("ollamaGgufDropzone");
      if (dropzone) {
        dropzone.addEventListener("click", function (ev) {
          if (ev.target && ev.target.closest && ev.target.closest("#btnOllamaPickGguf")) return;
          handlePickGguf();
        });
        dropzone.addEventListener("keydown", function (ev) {
          if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            handlePickGguf();
          }
        });
        ["dragenter", "dragover"].forEach(function (evName) {
          dropzone.addEventListener(evName, function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            if (!busy) dropzone.classList.add("is-dragover");
          });
        });
        ["dragleave", "dragend"].forEach(function (evName) {
          dropzone.addEventListener(evName, function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            dropzone.classList.remove("is-dragover");
          });
        });
        dropzone.addEventListener("drop", function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          dropzone.classList.remove("is-dragover");
          var files = ev.dataTransfer && ev.dataTransfer.files;
          if (files && files.length > 0) {
            handleDroppedOrPickedBrowserFile(files[0]);
          }
        });
      }

      var modalModel = $("modalModel");
      if (modalModel) {
        modalModel.addEventListener("dragover", function (ev) {
          if (ev.dataTransfer && ev.dataTransfer.types && Array.prototype.indexOf.call(ev.dataTransfer.types, "Files") !== -1) {
            ev.preventDefault();
          }
        });
        modalModel.addEventListener("drop", function (ev) {
          if (ev.target && ev.target.closest && ev.target.closest("#ollamaGgufDropzone")) return;
          if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files.length > 0) {
            ev.preventDefault();
            if ($("ollamaImportDetails")) $("ollamaImportDetails").open = true;
            handleDroppedOrPickedBrowserFile(ev.dataTransfer.files[0]);
          }
        });
      }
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
