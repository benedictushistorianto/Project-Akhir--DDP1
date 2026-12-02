"""Ekspor skenario lokal ke format JSON utuh (Git-DAG) dan Markdown bersih."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.engine.dag_repo import (
    get_graph_payload,
    get_lineage,
    get_lineage_anchors,
    get_scenario_row,
)


def export_scenario_json(
    conn: sqlite3.Connection,
    scenario_id: str,
    *,
    head_node_id: str | None = None,
) -> dict[str, Any]:
    """Ekspor struktur lengkap Git-DAG, aktor, state, relasi, dan jangkar kausal."""
    scn_row = get_scenario_row(conn, scenario_id)
    payload = get_graph_payload(conn, scenario_id, head_node_id=head_node_id)
    lineage = get_lineage(conn, payload.head_node_id)
    return {
        "format": "whenyhh-scenario-export-v1",
        "scenario": {
            "scenario_id": scn_row["scenario_id"],
            "title": scn_row["title"],
            "segment": scn_row["segment"],
            "premise": scn_row["premise"],
            "world_rules": scn_row["world_rules"],
            "rng_seed": scn_row["rng_seed"],
            "created_at": scn_row["created_at"],
        },
        "active_branch_id": payload.active_branch_id,
        "head_node_id": payload.head_node_id,
        "branches": [b.model_dump() for b in payload.branches],
        "nodes": [n.model_dump() for n in payload.nodes],
        "active_lineage_node_ids": [n.node_id for n in lineage],
        "actor_cores": [c.model_dump() for c in payload.actor_cores],
        "head_actor_states": [s.model_dump() for s in payload.actor_states],
        "head_relation_edges": [r.model_dump() for r in payload.relation_edges],
        "active_causal_anchors": [a.model_dump() for a in payload.causal_anchors],
    }


def export_branch_markdown(
    conn: sqlite3.Connection,
    scenario_id: str,
    *,
    head_node_id: str | None = None,
) -> str:
    """Ekspor transkrip narasi bersih cabang aktif dalam format Markdown."""
    payload = get_graph_payload(conn, scenario_id, head_node_id=head_node_id)
    lineage = get_lineage(conn, payload.head_node_id)
    anchors = get_lineage_anchors(conn, payload.head_node_id, active_only=True)
    active_branch = next(
        (b for b in payload.branches if b.branch_id == payload.active_branch_id),
        payload.branches[0],
    )

    lines: list[str] = [
        f"# {payload.scenario.title}",
        "",
        f"- **Segmen:** {payload.scenario.segment}",
        f"- **Cabang Aktif:** `{active_branch.name}` (`{active_branch.branch_id}`)",
        f"- **Simpul HEAD:** `{payload.head_node_id}` (Total {len(lineage)} simpul)",
        "",
        "## Premis",
        payload.scenario.premise,
        "",
        "## Jangkar Kausal Aktif (Garis Keturunan Ini)",
    ]
    if anchors:
        for anc in anchors:
            lines.append(f"- [Prioritas {anc.severity}] {anc.anchor_text} (`{anc.origin_node_id}`)")
    else:
        lines.append("- Belum ada jangkar kausal tercatat.")

    lines.extend(["", "## Transkrip Garis Keturunan", ""])
    for node in lineage:
        lines.append(f"### S{node.turn_index:02d} (`{node.node_id}`)")
        if node.turn_index > 0:
            lines.append(f"**Aksi Pengguna:** {node.user_action}")
            lines.append("")
        lines.append(node.narrative_text)
        lines.append("")

    return "\n".join(lines).strip() + "\n"
