/* Whenyhh.ai Git-DAG Renderer: GitKraken Multi-Lane Swimlanes + Cytoscape Dagre Canvas */
(function (global) {
  "use strict";

  var LANE_COLORS = ["#2DD4BF", "#38BDF8", "#F59E0B", "#FB7185", "#A3E635", "#FB923C"];
  var cyInstance = null;

  function getLaneColor(idx) {
    return LANE_COLORS[Math.abs(idx) % LANE_COLORS.length];
  }

  function buildBranchLaneMap(branches) {
    var map = {};
    (branches || []).forEach(function (b, idx) {
      map[b.branch_id] = { index: idx, color: getLaneColor(idx), branch: b };
    });
    return map;
  }

  function computeLineageSet(nodes, headNodeId) {
    var byId = {};
    nodes.forEach(function (n) { byId[n.node_id] = n; });
    var lineageSet = new Set();
    var curr = byId[headNodeId];
    var guard = 0;
    while (curr && guard < 10000) {
      lineageSet.add(curr.node_id);
      curr = curr.parent_id ? byId[curr.parent_id] : null;
      guard++;
    }
    return lineageSet;
  }

  function renderSwimlanes(container, payload, callbacks) {
    container.textContent = "";

    var branches = payload.branches || [];
    var nodes = payload.nodes || [];
    var laneMap = buildBranchLaneMap(branches);
    var lineageSet = computeLineageSet(nodes, payload.head_node_id);

    // Urutkan simpul terbaru di atas (gaya GitKraken commit log)
    var sorted = nodes.slice().sort(function (a, b) {
      if (b.turn_index !== a.turn_index) return b.turn_index - a.turn_index;
      return String(b.created_at).localeCompare(String(a.created_at));
    });

    // Map branch HEAD pills per node_id
    var headsAtNode = {};
    branches.forEach(function (b) {
      if (!b.head_node_id) return;
      if (!headsAtNode[b.head_node_id]) headsAtNode[b.head_node_id] = [];
      headsAtNode[b.head_node_id].push(b);
    });

    // Header row
    var header = document.createElement("div");
    header.className = "gk-header-row";
    ["Branch / Ref", "Graf", "Simpul & Aksi", "Aksi Cepat"].forEach(function (lbl) {
      var cell = document.createElement("div");
      cell.textContent = lbl;
      header.appendChild(cell);
    });
    container.appendChild(header);

    var body = document.createElement("div");
    body.className = "gk-body";

    var ROW_H = 34;
    var LANE_W = 20;
    var graphWidth = Math.max(120, 28 + branches.length * LANE_W);
    var totalHeight = Math.max(ROW_H, sorted.length * ROW_H);

    // SVG overlay untuk jalur cabang + kurva bezier fork (GitKraken style)
    var svgNS = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("class", "gk-svg-overlay");
    svg.setAttribute("width", String(graphWidth));
    svg.setAttribute("height", String(totalHeight));

    var posById = {};
    sorted.forEach(function (n, rowIdx) {
      var laneInfo = laneMap[n.branch_id] || { index: 0, color: LANE_COLORS[0] };
      var x = 14 + laneInfo.index * LANE_W;
      var y = rowIdx * ROW_H + ROW_H / 2;
      posById[n.node_id] = { x: x, y: y, color: laneInfo.color, laneIdx: laneInfo.index };
    });

    // Gambar kurva edge child -> parent
    sorted.forEach(function (n) {
      if (!n.parent_id || !posById[n.parent_id]) return;
      var p1 = posById[n.node_id];
      var p2 = posById[n.parent_id];
      var path = document.createElementNS(svgNS, "path");
      var d;
      if (p1.x === p2.x) {
        d = "M " + p1.x + " " + p1.y + " L " + p2.x + " " + p2.y;
      } else {
        var midY = (p1.y + p2.y) / 2;
        d = "M " + p1.x + " " + p1.y + " C " + p1.x + " " + midY + ", " + p2.x + " " + midY + ", " + p2.x + " " + p2.y;
      }
      path.setAttribute("d", d);
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", p1.color);
      path.setAttribute("stroke-width", lineageSet.has(n.node_id) ? "2.5" : "1.5");
      path.setAttribute("stroke-opacity", lineageSet.has(n.node_id) ? "0.95" : "0.42");
      svg.appendChild(path);
    });

    // Gambar titik simpul commit
    sorted.forEach(function (n) {
      var p = posById[n.node_id];
      var isHead = n.node_id === payload.head_node_id;
      var circle = document.createElementNS(svgNS, "circle");
      circle.setAttribute("cx", String(p.x));
      circle.setAttribute("cy", String(p.y));
      circle.setAttribute("r", isHead ? "6.5" : "4.5");
      circle.setAttribute("fill", isHead ? p.color : "#14161A");
      circle.setAttribute("stroke", p.color);
      circle.setAttribute("stroke-width", isHead ? "2.5" : "2");
      svg.appendChild(circle);
    });

    body.appendChild(svg);

    // Baris commit GitKraken
    sorted.forEach(function (n) {
      var row = document.createElement("div");
      var isHead = n.node_id === payload.head_node_id;
      row.className = "gk-row" + (isHead ? " is-head" : "") + (lineageSet.has(n.node_id) ? " is-on-lineage" : "");
      row.setAttribute("data-node-id", n.node_id);

      // Col 1: Branch / Ref pills
      var refsCell = document.createElement("div");
      refsCell.className = "gk-refs";
      var headBranches = headsAtNode[n.node_id] || [];
      if (headBranches.length > 0) {
        headBranches.forEach(function (br) {
          var linfo = laneMap[br.branch_id] || { color: LANE_COLORS[0] };
          var pill = document.createElement("span");
          pill.className = "gk-ref-pill";
          pill.style.color = linfo.color;
          pill.textContent = (br.branch_id === payload.active_branch_id ? "* " : "") + br.name;
          pill.title = "HEAD cabang " + br.name;
          refsCell.appendChild(pill);
        });
      } else {
        var bInfo = laneMap[n.branch_id];
        var sub = document.createElement("span");
        sub.className = "mono";
        sub.style.fontSize = "10px";
        sub.style.color = "var(--text-muted)";
        sub.textContent = bInfo ? bInfo.branch.name : "";
        refsCell.appendChild(sub);
      }

      // Col 2: Graph lane spacer
      var spacer = document.createElement("div");
      spacer.className = "gk-graph-spacer";

      // Col 3: Turn ID + Action Summary + Special Badges
      var msgCell = document.createElement("div");
      msgCell.className = "gk-msg";
      var tid = document.createElement("span");
      tid.className = "gk-turn-id";
      tid.textContent = "S" + String(n.turn_index).padStart(2, "0");
      msgCell.appendChild(tid);

      if (n.is_fallback) {
        var fb = document.createElement("span");
        fb.className = "gk-tag-badge is-fallback";
        fb.textContent = "FALLBACK";
        msgCell.appendChild(fb);
      } else if (String(n.user_action || "").indexOf("[MERGE]") === 0) {
        var mg = document.createElement("span");
        mg.className = "gk-tag-badge is-merge";
        mg.textContent = "MERGE";
        msgCell.appendChild(mg);
      } else if (String(n.user_action || "").indexOf("[MANUAL EDIT]") === 0) {
        var mn = document.createElement("span");
        mn.className = "gk-tag-badge is-manual";
        mn.textContent = "EDIT";
        msgCell.appendChild(mn);
      }

      var msgTxt = document.createElement("span");
      msgTxt.className = "gk-msg-text";
      msgTxt.textContent = n.user_action || "(Pembukaan Skenario)";
      msgTxt.title = n.user_action || "";
      msgCell.appendChild(msgTxt);

      // Col 4: Quick Checkout / Fork actions
      var actCell = document.createElement("div");
      actCell.className = "gk-row-actions";

      var chkBtn = document.createElement("button");
      chkBtn.type = "button";
      chkBtn.className = "gk-action-pill";
      chkBtn.textContent = isHead ? "HEAD" : "Checkout";
      chkBtn.disabled = isHead;
      chkBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (callbacks && callbacks.onCheckout) callbacks.onCheckout(n.node_id);
      });

      var forkBtn = document.createElement("button");
      forkBtn.type = "button";
      forkBtn.className = "gk-action-pill";
      forkBtn.textContent = "Fork";
      forkBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (callbacks && callbacks.onFork) callbacks.onFork(n.node_id, n.turn_index);
      });

      actCell.appendChild(chkBtn);
      actCell.appendChild(forkBtn);

      row.appendChild(refsCell);
      row.appendChild(spacer);
      row.appendChild(msgCell);
      row.appendChild(actCell);

      row.addEventListener("click", function () {
        if (!isHead && callbacks && callbacks.onCheckout) {
          callbacks.onCheckout(n.node_id);
        }
      });

      body.appendChild(row);
    });

    container.appendChild(body);
  }

  function renderCytoscapeDAG(container, payload, callbacks) {
    container.textContent = "";
    if (!global.cytoscape) {
      var note = document.createElement("div");
      note.style.padding = "18px";
      note.style.color = "var(--text-secondary)";
      note.style.fontSize = "12px";
      note.textContent = "Kanvas Cytoscape opsional belum diunduh ke static/vendor/. Jalankan 'python scripts/fetch_vendor.py' atau gunakan mode Swimlane (GitKraken) yang aktif 100% offline.";
      container.appendChild(note);
      return;
    }

    var cyBox = document.createElement("div");
    cyBox.className = "cy-container";
    container.appendChild(cyBox);

    var laneMap = buildBranchLaneMap(payload.branches || []);
    var elements = [];
    (payload.nodes || []).forEach(function (n) {
      var linfo = laneMap[n.branch_id] || { color: LANE_COLORS[0] };
      elements.push({
        data: {
          id: n.node_id,
          label: "S" + String(n.turn_index).padStart(2, "0"),
          color: linfo.color,
          isHead: n.node_id === payload.head_node_id ? "yes" : "no"
        }
      });
      if (n.parent_id) {
        elements.push({
          data: {
            id: n.parent_id + "_" + n.node_id,
            source: n.parent_id,
            target: n.node_id,
            color: linfo.color
          }
        });
      }
    });

    if (cyInstance) {
      cyInstance.destroy();
      cyInstance = null;
    }

    var layoutCfg = global.cytoscapeDagre
      ? { name: "dagre", rankDir: "LR", nodeSep: 32, rankSep: 54 }
      : { name: "breadthfirst", directed: true, spacingFactor: 1.15 };

    cyInstance = global.cytoscape({
      container: cyBox,
      elements: elements,
      layout: layoutCfg,
      style: [
        {
          selector: "node",
          style: {
            "background-color": "#1B1E24",
            "border-color": "data(color)",
            "border-width": 2,
            "label": "data(label)",
            "color": "#E6E8EC",
            "font-family": "JetBrains Mono, monospace",
            "font-size": 11,
            "text-valign": "center",
            "text-halign": "center",
            "width": 34,
            "height": 34
          }
        },
        {
          selector: 'node[isHead = "yes"]',
          style: {
            "background-color": "data(color)",
            "color": "#0D1615",
            "font-weight": "bold",
            "width": 40,
            "height": 40
          }
        },
        {
          selector: "edge",
          style: {
            "width": 2,
            "line-color": "data(color)",
            "target-arrow-color": "data(color)",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier"
          }
        }
      ]
    });

    cyInstance.on("tap", "node", function (evt) {
      var nid = evt.target.id();
      if (callbacks && callbacks.onCheckout) callbacks.onCheckout(nid);
    });
  }

  function render(container, payload, submode, callbacks) {
    if (!container || !payload) return;
    if (submode === "cytoscape") {
      renderCytoscapeDAG(container, payload, callbacks);
    } else {
      renderSwimlanes(container, payload, callbacks);
    }
  }

  global.WhenyhhDAGView = {
    render: render,
    buildBranchLaneMap: buildBranchLaneMap,
    computeLineageSet: computeLineageSet,
    getLaneColor: getLaneColor
  };
})(window);
