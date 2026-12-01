/* Whenyhh.ai Token Telemetry Renderer: Plotly-basic + Offline SVG Fallback */
(function (global) {
  "use strict";

  function renderSvgChart(container, data) {
    container.textContent = "";
    var turns = data.turns || [];
    if (turns.length === 0) {
      var empty = document.createElement("div");
      empty.style.padding = "24px 12px";
      empty.style.textAlign = "center";
      empty.style.color = "var(--text-muted)";
      empty.style.fontSize = "12px";
      empty.textContent = "Jalankan minimal 1 giliran untuk melihat perbandingan konsumsi token O(1) vs Chat-Skill O(N^2).";
      container.appendChild(empty);
      return;
    }

    var svgNS = "http://www.w3.org/2000/svg";
    var w = 310;
    var h = 212;
    var pad = { l: 42, r: 12, t: 18, b: 28 };
    var pw = w - pad.l - pad.r;
    var ph = h - pad.t - pad.b;

    var maxY = Math.max(
      data.ceiling_tokens || 2200,
      Math.max.apply(null, data.whenyhh_input_tokens || [0]),
      Math.max.apply(null, data.chat_skill_standard_tokens || [0])
    ) * 1.1;
    var minX = turns[0];
    var maxX = turns.length > 1 ? turns[turns.length - 1] : turns[0] + 1;

    function sx(val) {
      return pad.l + ((val - minX) / Math.max(1, maxX - minX)) * pw;
    }
    function sy(val) {
      return pad.t + ph - (val / Math.max(1, maxY)) * ph;
    }

    var svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 " + w + " " + h);
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "100%");

    // Grid horizontal + label sumbu Y
    [0, 0.5, 1].forEach(function (frac) {
      var val = Math.round(maxY * frac);
      var y = sy(val);
      var line = document.createElementNS(svgNS, "line");
      line.setAttribute("x1", String(pad.l));
      line.setAttribute("x2", String(w - pad.r));
      line.setAttribute("y1", y.toFixed(1));
      line.setAttribute("y2", y.toFixed(1));
      line.setAttribute("stroke", "#262B35");
      svg.appendChild(line);

      var lbl = document.createElementNS(svgNS, "text");
      lbl.setAttribute("x", String(pad.l - 5));
      lbl.setAttribute("y", (y + 3).toFixed(1));
      lbl.setAttribute("text-anchor", "end");
      lbl.setAttribute("fill", "#768091");
      lbl.setAttribute("font-family", "JetBrains Mono, monospace");
      lbl.setAttribute("font-size", "9");
      lbl.textContent = String(val);
      svg.appendChild(lbl);
    });

    // Garis plafon dinamis & threshold peringatan (hanya digambar bila diaktifkan)
    var limitOn = data.enforce_token_limit !== false && (data.ceiling_tokens || 0) > 0;
    var ceilVal = limitOn ? data.ceiling_tokens : 0;
    var threshOn = limitOn && data.threshold_enabled !== false && (data.warning_threshold_tokens || 0) > 0;
    if (limitOn) {
      var yCeil = sy(ceilVal);
      var ceilLine = document.createElementNS(svgNS, "line");
      ceilLine.setAttribute("x1", String(pad.l));
      ceilLine.setAttribute("x2", String(w - pad.r));
      ceilLine.setAttribute("y1", yCeil.toFixed(1));
      ceilLine.setAttribute("y2", yCeil.toFixed(1));
      ceilLine.setAttribute("stroke", "#F59E0B");
      ceilLine.setAttribute("stroke-dasharray", "4 3");
      ceilLine.setAttribute("stroke-width", "1.2");
      svg.appendChild(ceilLine);
    }
    if (threshOn) {
      var yThresh = sy(data.warning_threshold_tokens);
      var thLine = document.createElementNS(svgNS, "line");
      thLine.setAttribute("x1", String(pad.l));
      thLine.setAttribute("x2", String(w - pad.r));
      thLine.setAttribute("y1", yThresh.toFixed(1));
      thLine.setAttribute("y2", yThresh.toFixed(1));
      thLine.setAttribute("stroke", "#38BDF8");
      thLine.setAttribute("stroke-dasharray", "2 3");
      thLine.setAttribute("stroke-width", "1");
      svg.appendChild(thLine);
    }

    function drawSeries(vals, color) {
      var pts = turns.map(function (t, i) {
        return sx(t).toFixed(1) + "," + sy(vals[i] || 0).toFixed(1);
      });
      if (pts.length > 1) {
        var pl = document.createElementNS(svgNS, "polyline");
        pl.setAttribute("points", pts.join(" "));
        pl.setAttribute("fill", "none");
        pl.setAttribute("stroke", color);
        pl.setAttribute("stroke-width", "2");
        svg.appendChild(pl);
      }
      turns.forEach(function (t, i) {
        var c = document.createElementNS(svgNS, "circle");
        c.setAttribute("cx", sx(t).toFixed(1));
        c.setAttribute("cy", sy(vals[i] || 0).toFixed(1));
        c.setAttribute("r", "3");
        c.setAttribute("fill", color);
        svg.appendChild(c);
      });
    }

    drawSeries(data.chat_skill_standard_tokens || [], "#FB7185");
    drawSeries(data.whenyhh_input_tokens || [], "#2DD4BF");

    // Legenda ringkas di atas
    var leg1 = document.createElementNS(svgNS, "text");
    leg1.setAttribute("x", String(pad.l));
    leg1.setAttribute("y", "11");
    leg1.setAttribute("fill", "#2DD4BF");
    leg1.setAttribute("font-family", "JetBrains Mono, monospace");
    leg1.setAttribute("font-size", "9");
    leg1.textContent = "Whenyhh O(1)";
    svg.appendChild(leg1);

    var leg2 = document.createElementNS(svgNS, "text");
    leg2.setAttribute("x", String(pad.l + 84));
    leg2.setAttribute("y", "11");
    leg2.setAttribute("fill", "#FB7185");
    leg2.setAttribute("font-family", "JetBrains Mono, monospace");
    leg2.setAttribute("font-size", "9");
    leg2.textContent = "Chat-Skill O(N^2)";
    svg.appendChild(leg2);

    var leg3 = document.createElementNS(svgNS, "text");
    leg3.setAttribute("x", String(pad.l + 194));
    leg3.setAttribute("y", "11");
    leg3.setAttribute("fill", "#F59E0B");
    leg3.setAttribute("font-family", "JetBrains Mono, monospace");
    leg3.setAttribute("font-size", "9");
    leg3.textContent = limitOn ? ("Batas " + ceilVal) : "Mode Bebas";
    svg.appendChild(leg3);

    container.appendChild(svg);
  }

  function render(container, data) {
    if (!container || !data) return;
    var turns = data.turns || [];
    if (global.Plotly && turns.length > 0) {
      container.textContent = "";
      var traces = [
        {
          x: turns,
          y: data.whenyhh_input_tokens,
          name: "Whenyhh.ai O(1)",
          type: "scatter",
          mode: "lines+markers",
          line: { color: "#2DD4BF", width: 2.5 }
        },
        {
          x: turns,
          y: data.chat_skill_standard_tokens,
          name: "Chat-Skill O(N^2)",
          type: "scatter",
          mode: "lines+markers",
          line: { color: "#FB7185", width: 2, dash: "dot" }
        },
      ];
      if (data.enforce_token_limit !== false && (data.ceiling_tokens || 0) > 0) {
        traces.push({
          x: turns,
          y: turns.map(function () { return data.ceiling_tokens; }),
          name: "Batas " + data.ceiling_tokens,
          type: "scatter",
          mode: "lines",
          line: { color: "#F59E0B", width: 1.3, dash: "dash" }
        });
        if (data.threshold_enabled !== false && (data.warning_threshold_tokens || 0) > 0) {
          traces.push({
            x: turns,
            y: turns.map(function () { return data.warning_threshold_tokens; }),
            name: "Threshold " + (data.warning_threshold_pct || 85) + "%",
            type: "scatter",
            mode: "lines",
            line: { color: "#38BDF8", width: 1.1, dash: "dot" }
          });
        }
      }
      global.Plotly.newPlot(
        container,
        traces,
        {
          margin: { l: 42, r: 10, t: 26, b: 30 },
          paper_bgcolor: "#14161A",
          plot_bgcolor: "#14161A",
          font: { color: "#A1AAB8", family: "JetBrains Mono, monospace", size: 10 },
          legend: { orientation: "h", y: 1.15, x: 0 },
          xaxis: { title: "Giliran", gridcolor: "#232730" },
          yaxis: { title: "Token", gridcolor: "#232730" }
        },
        { displayModeBar: false, responsive: true }
      );
    } else {
      renderSvgChart(container, data);
    }
  }

  global.WhenyhhTelemetry = { render: render };
})(window);
