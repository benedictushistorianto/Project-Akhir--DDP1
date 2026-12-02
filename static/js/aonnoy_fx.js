/* Whenyhh.ai Aonnoy-Inspired Editorial Visual FX (100% Offline, Zero CDN, Ephemeral Session Only)
 * - Dark / Warm-Paper Light Theme Switch (persisted in sessionStorage)
 * - Live Local WIB Clock in Hero Meta Bar
 * - Interactive Binary-ASCII Dithered 3D Git-DAG Orb / Pixel Field Canvas (#heroDitherCanvas)
 * - Blueprint Plate Crosshair + Coordinate Readout on Seed Cards
 * - Full prefers-reduced-motion compliance
 */
(function (global) {
  "use strict";

  var THEME_KEY = "whenyhh_ui_theme";

  function applyTheme(mode) {
    var isLight = mode === "light";
    document.documentElement.classList.toggle("light", isLight);
    var toggles = document.querySelectorAll(".theme-mode-switch");
    toggles.forEach(function (btn) {
      btn.setAttribute("aria-pressed", isLight ? "true" : "false");
      btn.setAttribute("title", isLight ? "Beralih ke tema gelap (#0e0d0c)" : "Beralih ke tema kertas terang (#ece8e1)");
    });
    try {
      sessionStorage.setItem(THEME_KEY, isLight ? "light" : "dark");
    } catch (_e) {}
  }

  function initThemeSwitch() {
    var saved = "dark";
    try {
      saved = sessionStorage.getItem(THEME_KEY) || "dark";
    } catch (_e) {}
    applyTheme(saved);

    document.querySelectorAll(".theme-mode-switch").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var next = document.documentElement.classList.contains("light") ? "dark" : "light";
        applyTheme(next);
      });
    });
  }

  function initLiveClock() {
    var el = document.getElementById("heroLocalClock");
    if (!el) return;
    function tick() {
      var now = new Date();
      var hh = String(now.getHours()).padStart(2, "0");
      var mm = String(now.getMinutes()).padStart(2, "0");
      var ss = String(now.getSeconds()).padStart(2, "0");
      var offMin = -now.getTimezoneOffset();
      var sign = offMin >= 0 ? "+" : "-";
      var offHr = Math.floor(Math.abs(offMin) / 60);
      el.textContent = hh + ":" + mm + ":" + ss + " GMT" + sign + offHr;
    }
    tick();
    setInterval(tick, 1000);
  }

  /* Interactive 3D-Projected Binary-Dithered Sculptural Git-DAG Lattice Canvas
   * Inspired by aonnoysengupta.com hero binary halftone canvas, rendered natively in 2D canvas.
   */
  function initHeroDitherCanvas() {
    var canvas = document.getElementById("heroDitherCanvas");
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    if (!ctx) return;

    var reducedMotion = global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var figCaption = document.getElementById("heroFigCaption");

    // Build a sculptural 3D branching torus-knot + satellite DAG nodes sampled as dense halftone points
    var points = [];
    var uSteps = 72;
    var vSteps = 18;
    for (var i = 0; i < uSteps; i++) {
      var u = (i / uSteps) * Math.PI * 2;
      // Classic sculptural trefoil / branching loop silhouette
      var p = 2;
      var q = 3;
      var rCenter = 0.62 + 0.26 * Math.cos(q * u);
      var cx = rCenter * Math.cos(p * u);
      var cy = rCenter * Math.sin(p * u);
      var cz = 0.34 * Math.sin(q * u);

      // Local frame approximation for tube cross-section
      var tubeR = 0.19 + 0.045 * Math.sin(u * 4);
      for (var j = 0; j < vSteps; j++) {
        var v = (j / vSteps) * Math.PI * 2;
        var nx = Math.cos(p * u) * Math.cos(v) - Math.sin(p * u) * Math.sin(v) * 0.35;
        var ny = Math.sin(p * u) * Math.cos(v) + Math.cos(p * u) * Math.sin(v) * 0.35;
        var nz = Math.sin(v);
        var x = cx + nx * tubeR;
        var y = cy + ny * tubeR;
        var z = cz + nz * tubeR;
        var bit = ((i * 7 + j * 13) % 2 === 0) ? "1" : "0";
        var isOrangeSpark = (i === 18 && j === 4) || (i === 49 && j === 10) || (i === 6 && j === 12);
        points.push({
          x: x,
          y: y,
          z: z,
          nx: nx,
          ny: ny,
          nz: nz,
          bit: bit,
          spark: isOrangeSpark,
          scatter: ((i * 31 + j * 17) % 100) / 100
        });
      }
    }

    // Add scattered floating binary dispersion particles on the right edge (echoing dither dissolve)
    var dust = [];
    for (var d = 0; d < 46; d++) {
      var ang = (d * 2.39996) % (Math.PI * 2);
      var rad = 0.82 + ((d * 19) % 45) / 100;
      dust.push({
        x: Math.cos(ang) * rad + 0.28,
        y: Math.sin(ang) * rad * 0.9,
        z: (((d * 29) % 100) / 50 - 1) * 0.5,
        bit: (d % 2 === 0) ? "0" : "1",
        phase: d * 0.35
      });
    }

    // Background sparse pixel tiles
    var bgTiles = [];
    for (var ty = 0; ty < 22; ty++) {
      for (var tx = 0; tx < 20; tx++) {
        var hash = Math.sin(tx * 12.9898 + ty * 78.233) * 43758.5453;
        var frac = hash - Math.floor(hash);
        if (frac > 0.62) {
          bgTiles.push({
            tx: tx,
            ty: ty,
            alpha: (frac - 0.62) * 0.36
          });
        }
      }
    }

    var rotY = 0.45;
    var rotX = 0.28;
    var targetRotY = rotY;
    var targetRotX = rotX;
    var isDragging = false;
    var lastX = 0;
    var lastY = 0;
    var figIdx = 0;
    var figLabels = [
      "// fig. a  mesin git-dag lokal",
      "// fig. b  memori eksternal o(1)",
      "// fig. c  relasi berarah asimetris"
    ];

    function resize() {
      var rect = canvas.getBoundingClientRect();
      var dpr = Math.min(global.devicePixelRatio || 1, 2);
      var w = Math.max(240, Math.floor(rect.width));
      var h = Math.max(260, Math.floor(rect.height));
      if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
        canvas.width = Math.floor(w * dpr);
        canvas.height = Math.floor(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { w: w, h: h };
    }

    canvas.addEventListener("pointerdown", function (ev) {
      isDragging = true;
      lastX = ev.clientX;
      lastY = ev.clientY;
      canvas.setPointerCapture(ev.pointerId);
      canvas.classList.add("is-grabbing");
    });

    canvas.addEventListener("pointermove", function (ev) {
      var rect = canvas.getBoundingClientRect();
      if (isDragging) {
        var dx = ev.clientX - lastX;
        var dy = ev.clientY - lastY;
        targetRotY += dx * 0.01;
        targetRotX = Math.max(-1.1, Math.min(1.1, targetRotX + dy * 0.008));
        lastX = ev.clientX;
        lastY = ev.clientY;
      } else if (!reducedMotion && rect.width > 0) {
        var nx = ((ev.clientX - rect.left) / rect.width - 0.5) * 0.55;
        var ny = ((ev.clientY - rect.top) / rect.height - 0.5) * 0.35;
        targetRotX = 0.25 + ny;
        targetRotY += nx * 0.012;
      }
    });

    function stopDrag(ev) {
      if (!isDragging) return;
      isDragging = false;
      canvas.classList.remove("is-grabbing");
      try { canvas.releasePointerCapture(ev.pointerId); } catch (_e) {}
    }

    canvas.addEventListener("pointerup", stopDrag);
    canvas.addEventListener("pointercancel", stopDrag);
    canvas.addEventListener("click", function () {
      figIdx = (figIdx + 1) % figLabels.length;
      if (figCaption) figCaption.textContent = figLabels[figIdx];
      targetRotY += 0.9;
    });

    var t = 0;
    function renderFrame() {
      var homeEl = document.getElementById("homeView");
      var visible = homeEl && homeEl.offsetParent !== null;
      if (!visible) {
        if (!reducedMotion) global.requestAnimationFrame(renderFrame);
        return;
      }

      var dims = resize();
      var w = dims.w;
      var h = dims.h;
      var isLight = document.documentElement.classList.contains("light");

      ctx.clearRect(0, 0, w, h);

      // 1. Subtle pixelated square field (echoing #hb canvas on reference)
      var cell = Math.max(14, Math.floor(w / 20));
      ctx.fillStyle = isLight ? "rgba(20, 19, 17, 0.08)" : "rgba(236, 232, 225, 0.075)";
      for (var b = 0; b < bgTiles.length; b++) {
        var tl = bgTiles[b];
        ctx.globalAlpha = tl.alpha;
        ctx.fillRect(tl.tx * cell + 2, tl.ty * cell + 2, cell - 6, cell - 6);
      }
      ctx.globalAlpha = 1;

      if (!reducedMotion && !isDragging) {
        targetRotY += 0.0042;
      }
      rotY += (targetRotY - rotY) * 0.08;
      rotX += (targetRotX - rotX) * 0.08;
      t += 0.016;

      var cosY = Math.cos(rotY);
      var sinY = Math.sin(rotY);
      var cosX = Math.cos(rotX);
      var sinX = Math.sin(rotX);

      var cx = w * 0.47;
      var cy = h * 0.49;
      var scale = Math.min(w, h) * 0.36;

      var projected = [];
      for (var k = 0; k < points.length; k++) {
        var pt = points[k];
        // Rotate Y then X
        var rx = pt.x * cosY - pt.z * sinY;
        var rz = pt.x * sinY + pt.z * cosY;
        var ry = pt.y * cosX - rz * sinX;
        var rz2 = pt.y * sinX + rz * cosX;

        // Rotate normal for directional key light (top-left)
        var rnx = pt.nx * cosY - pt.nz * sinY;
        var rnz = pt.nx * sinY + pt.nz * cosY;
        var rny = pt.ny * cosX - rnz * sinX;
        var rnz2 = pt.ny * sinX + rnz * cosX;

        var light = Math.max(0.08, (-rnx * 0.45 - rny * 0.45 + rnz2 * 0.85));
        // Bayer-style ordered threshold so bright areas dense, shadows sparse
        if (!pt.spark && light < pt.scatter * 0.55) continue;

        var persp = 2.6 / (2.6 - rz2 * 0.55);
        var sx = cx + rx * scale * persp;
        var sy = cy + ry * scale * persp;

        projected.push({
          sx: sx,
          sy: sy,
          z: rz2,
          light: light,
          bit: pt.bit,
          spark: pt.spark
        });
      }

      projected.sort(function (a, b) { return a.z - b.z; });

      ctx.font = '700 9px "JetBrains Mono", monospace';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";

      var fgRgb = isLight ? "20, 19, 17" : "236, 232, 225";
      for (var m = 0; m < projected.length; m++) {
        var pr = projected[m];
        if (pr.spark) {
          ctx.fillStyle = "#ff5b1f";
          ctx.fillRect(pr.sx - 3, pr.sy - 3, 6, 6);
          continue;
        }
        var alpha = Math.min(0.95, 0.22 + pr.light * 0.78);
        ctx.fillStyle = "rgba(" + fgRgb + ", " + alpha.toFixed(2) + ")";
        ctx.fillText(pr.bit, pr.sx, pr.sy);
      }

      // 3. Floating binary dispersion on right edge
      for (var u = 0; u < dust.length; u++) {
        var ds = dust[u];
        var driftX = Math.sin(t * 0.9 + ds.phase) * 5;
        var driftY = Math.cos(t * 0.7 + ds.phase) * 4;
        var dx = cx + ds.x * scale + driftX;
        var dy = cy + ds.y * scale + driftY;
        var dAlpha = 0.22 + 0.35 * (0.5 + 0.5 * Math.sin(t * 1.4 + ds.phase));
        ctx.fillStyle = "rgba(" + fgRgb + ", " + dAlpha.toFixed(2) + ")";
        ctx.fillText(ds.bit, dx, dy);
      }

      if (!reducedMotion) {
        global.requestAnimationFrame(renderFrame);
      }
    }

    renderFrame();
    if (reducedMotion) {
      global.addEventListener("resize", renderFrame);
    }
  }

  /* Interactive blueprint crosshair & coordinate readout on seed cards */
  function wireBlueprintCrosshairs(root) {
    var scope = root || document;
    var cards = scope.querySelectorAll(".blueprint-card");
    cards.forEach(function (card) {
      if (card.getAttribute("data-xh-wired") === "1") return;
      card.setAttribute("data-xh-wired", "1");
      var art = card.querySelector(".bp-art");
      var xhH = card.querySelector(".bp-xh-h");
      var xhV = card.querySelector(".bp-xh-v");
      var ro = card.querySelector(".bp-ro");
      if (!art || !xhH || !xhV) return;

      art.addEventListener("pointermove", function (ev) {
        var r = art.getBoundingClientRect();
        var x = Math.max(0, Math.min(r.width, ev.clientX - r.left));
        var y = Math.max(0, Math.min(r.height, ev.clientY - r.top));
        xhH.style.transform = "translateY(" + Math.round(y) + "px)";
        xhV.style.transform = "translateX(" + Math.round(x) + "px)";
        if (ro) {
          ro.textContent = "x:" + String(Math.round(x)).padStart(3, "0") + " y:" + String(Math.round(y)).padStart(3, "0");
        }
      });
    });
  }

  function bootFX() {
    initThemeSwitch();
    initLiveClock();
    initHeroDitherCanvas();
    wireBlueprintCrosshairs(document);
  }

  global.WhenyhhFX = {
    boot: bootFX,
    applyTheme: applyTheme,
    wireBlueprintCrosshairs: wireBlueprintCrosshairs
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootFX);
  } else {
    bootFX();
  }
})(window);
