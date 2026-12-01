/* Whenyhh.ai Asymmetric Relation Graph: Cytoscape Bezier + Offline SVG Bezier Fallback */
(function (global) {
  "use strict";

  var relCy = null;

  function edgeColor(edge) {
    if (edge.tension >= 3 || edge.trust <= -2) return "#FB7185";
    if (edge.tension === 2) return "#F59E0B";
    if (edge.trust >= 2) return "#2DD4BF";
    return "#64748B";
  }

  function renderSvgBezier(container, cores, edges) {
    container.textContent = "";
    var svgNS = "http://www.w3.org/2000/svg";
    var w = 320;
    var h = 236;
    var svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 " + w + " " + h);
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "100%");

    // Arrowhead markers per color
    var defs = document.createElementNS(svgNS, "defs");
    ["#2DD4BF", "#F59E0B", "#FB7185", "#64748B"].forEach(function (clr) {
      var m = document.createElementNS(svgNS, "marker");
      m.setAttribute("id", "arrow-" + clr.slice(1));
      m.setAttribute("viewBox", "0 0 10 10");
      m.setAttribute("refX", "9");
      m.setAttribute("refY", "5");
      m.setAttribute("markerWidth", "6");
      m.setAttribute("markerHeight", "6");
      m.setAttribute("orient", "auto-start-reverse");
      var poly = document.createElementNS(svgNS, "path");
      poly.setAttribute("d", "M 0 1 L 10 5 L 0 9 z");
      poly.setAttribute("fill", clr);
      m.appendChild(poly);
      defs.appendChild(m);
    });
    svg.appendChild(defs);

    var n = cores.length;
    if (n === 0) return;

    // Posisi melingkar deterministik
    var cx = w / 2;
    var cy = h / 2 + 4;
    var radius = n <= 2 ? 85 : 78;
    var pos = {};
    cores.forEach(function (c, i) {
      var angle = -Math.PI / 2 + (2 * Math.PI * i) / n;
      pos[c.actor_id] = {
        x: cx + radius * Math.cos(angle),
        y: cy + radius * Math.sin(angle),
        core: c
      };
    });

    // Panah bezier asimetris (A -> B dan B -> A melengkung terpisah!)
    edges.forEach(function (edge) {
      var p1 = pos[edge.source_actor_id];
      var p2 = pos[edge.target_actor_id];
      if (!p1 || !p2) return;

      var dx = p2.x - p1.x;
      var dy = p2.y - p1.y;
      var dist = Math.hypot(dx, dy) || 1;
      var ux = dx / dist;
      var uy = dy / dist;

      // Vektor normal untuk memisahkan A->B dan B->A ke sisi berlawanan
      var nx = -uy;
      var ny = ux;
      var curveOffset = 22;

      var sx = p1.x + ux * 24 + nx * 6;
      var sy = p1.y + uy * 24 + ny * 6;
      var tx = p2.x - ux * 26 + nx * 6;
      var ty = p2.y - uy * 26 + ny * 6;
      var qx = (sx + tx) / 2 + nx * curveOffset;
      var qy = (sy + ty) / 2 + ny * curveOffset;

      var clr = edgeColor(edge);
      var path = document.createElementNS(svgNS, "path");
      path.setAttribute("d", "M " + sx.toFixed(1) + " " + sy.toFixed(1) + " Q " + qx.toFixed(1) + " " + qy.toFixed(1) + " " + tx.toFixed(1) + " " + ty.toFixed(1));
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", clr);
      path.setAttribute("stroke-width", "1.8");
      path.setAttribute("marker-end", "url(#arrow-" + clr.slice(1) + ")");
      svg.appendChild(path);

      // Label angka trust searah agar tidak mengandalkan warna saja (WCAG)
      var lx = 0.25 * sx + 0.5 * qx + 0.25 * tx;
      var ly = 0.25 * sy + 0.5 * qy + 0.25 * ty;
      var labelBg = document.createElementNS(svgNS, "rect");
      labelBg.setAttribute("x", (lx - 13).toFixed(1));
      labelBg.setAttribute("y", (ly - 8).toFixed(1));
      labelBg.setAttribute("width", "26");
      labelBg.setAttribute("height", "15");
      labelBg.setAttribute("rx", "3");
      labelBg.setAttribute("fill", "#14161A");
      labelBg.setAttribute("stroke", "#2E333E");
      svg.appendChild(labelBg);

      var txt = document.createElementNS(svgNS, "text");
      txt.setAttribute("x", lx.toFixed(1));
      txt.setAttribute("y", (ly + 3).toFixed(1));
      txt.setAttribute("text-anchor", "middle");
      txt.setAttribute("fill", clr);
      txt.setAttribute("font-family", "JetBrains Mono, monospace");
      txt.setAttribute("font-size", "9.5");
      txt.setAttribute("font-weight", "700");
      txt.textContent = (edge.trust >= 0 ? "+" : "") + edge.trust;
      svg.appendChild(txt);
    });

    // Simpul Aktor
    cores.forEach(function (c) {
      var p = pos[c.actor_id];
      var g = document.createElementNS(svgNS, "g");
      var circle = document.createElementNS(svgNS, "circle");
      circle.setAttribute("cx", p.x.toFixed(1));
      circle.setAttribute("cy", p.y.toFixed(1));
      circle.setAttribute("r", "22");
      circle.setAttribute("fill", "#1B1E24");
      circle.setAttribute("stroke", "#3E4554");
      circle.setAttribute("stroke-width", "1.8");
      g.appendChild(circle);

      var lbl = document.createElementNS(svgNS, "text");
      lbl.setAttribute("x", p.x.toFixed(1));
      lbl.setAttribute("y", (p.y + 3.5).toFixed(1));
      lbl.setAttribute("text-anchor", "middle");
      lbl.setAttribute("fill", "#E6E8EC");
      lbl.setAttribute("font-family", "IBM Plex Sans, sans-serif");
      lbl.setAttribute("font-size", "10.5");
      lbl.setAttribute("font-weight", "700");
      lbl.textContent = c.name.slice(0, 9);
      g.appendChild(lbl);
      svg.appendChild(g);
    });

    container.appendChild(svg);
  }

  function renderCytoscapeBezier(container, cores, edges) {
    container.textContent = "";
    var box = document.createElement("div");
    box.style.width = "100%";
    box.style.height = "100%";
    container.appendChild(box);

    var elements = [];
    cores.forEach(function (c) {
      elements.push({ data: { id: c.actor_id, label: c.name } });
    });
    edges.forEach(function (e) {
      elements.push({
        data: {
          id: e.source_actor_id + "->" + e.target_actor_id,
          source: e.source_actor_id,
          target: e.target_actor_id,
          label: (e.trust >= 0 ? "+" : "") + e.trust + " / T" + e.tension,
          color: edgeColor(e)
        }
      });
    });

    if (relCy) {
      relCy.destroy();
      relCy = null;
    }

    relCy = global.cytoscape({
      container: box,
      elements: elements,
      layout: { name: "circle", padding: 24 },
      style: [
        {
          selector: "node",
          style: {
            "background-color": "#1B1E24",
            "border-color": "#3E4554",
            "border-width": 2,
            "label": "data(label)",
            "color": "#E6E8EC",
            "font-size": 11,
            "text-valign": "center",
            "text-halign": "center",
            "width": 56,
            "height": 34,
            "shape": "round-rectangle"
          }
        },
        {
          selector: "edge",
          style: {
            "curve-style": "bezier",
            "control-point-step-size": 34,
            "target-arrow-shape": "triangle",
            "line-color": "data(color)",
            "target-arrow-color": "data(color)",
            "width": 2,
            "label": "data(label)",
            "font-family": "JetBrains Mono, monospace",
            "font-size": 9,
            "color": "#E6E8EC",
            "text-background-color": "#14161A",
            "text-background-opacity": 0.9,
            "text-background-padding": 2
          }
        }
      ]
    });
  }

  function render(container, cores, edges) {
    if (!container) return;
    if (global.cytoscape) {
      renderCytoscapeBezier(container, cores || [], edges || []);
    } else {
      renderSvgBezier(container, cores || [], edges || []);
    }
  }

  global.WhenyhhRelationView = { render: render };
})(window);
