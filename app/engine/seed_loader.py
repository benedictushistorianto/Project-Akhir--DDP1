"""Pemuat idempoten 3 skenario bawaan Bahasa Indonesia dari app/seeds/*.json."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from app.engine.dag_repo import create_scenario_with_root
from app.schemas import (
    ActorCoreDTO,
    ActorNeedsDTO,
    ActorStateDTO,
    RelationEdgeDTO,
    ScenarioSummaryDTO,
)

SEEDS_DIR = Path(__file__).resolve().parents[1] / "seeds"
SEED_FILENAMES = (
    "kampus_anti_scam.json",
    "kebijakan_parkir.json",
    "misteri_pelabuhan_1928.json",
)


def list_scenarios(conn: sqlite3.Connection) -> list[ScenarioSummaryDTO]:
    """Daftar seluruh skenario beserta folder_id (jika tergabung dalam folder)."""
    rows = conn.execute(
        """
        SELECT s.scenario_id, s.title, s.segment, s.premise, s.created_at, sf.folder_id
        FROM scenarios s
        LEFT JOIN scenario_folders sf ON s.scenario_id = sf.scenario_id
        ORDER BY s.created_at ASC, s.scenario_id ASC;
        """
    ).fetchall()
    return [
        ScenarioSummaryDTO(
            scenario_id=r["scenario_id"],
            title=r["title"],
            segment=r["segment"],
            premise=r["premise"],
            created_at=r["created_at"],
            folder_id=r["folder_id"],
        )
        for r in rows
    ]


def load_seed_file(conn: sqlite3.Connection, seed_path: Path) -> bool:
    """Muat 1 berkas seed JSON secara idempoten. Mengembalikan True jika baru dibuat."""
    raw = json.loads(seed_path.read_text(encoding="utf-8"))
    scenario_id = raw["scenario_id"]

    exists = conn.execute(
        "SELECT 1 FROM scenarios WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchone()
    if exists is not None:
        return False

    root_node_id = raw["root_node_id"]
    cores = [
        ActorCoreDTO(
            actor_id=c["actor_id"],
            scenario_id=scenario_id,
            name=c["name"],
            role=c["role"],
            core_identity=c["core_identity"],
            voice_anchor=c["voice_anchor"],
        )
        for c in raw["actor_cores"]
    ]
    states = [
        ActorStateDTO(
            node_id=root_node_id,
            actor_id=s["actor_id"],
            location=s["location"],
            mood=s["mood"],
            needs=ActorNeedsDTO(**s["needs"]),
            short_goal=s["short_goal"],
        )
        for s in raw["initial_states"]
    ]
    relations = [
        RelationEdgeDTO(
            node_id=root_node_id,
            source_actor_id=r["source_actor_id"],
            target_actor_id=r["target_actor_id"],
            trust=r["trust"],
            affinity=r["affinity"],
            tension=r["tension"],
            relation_tag=r.get("relation_tag", ""),
        )
        for r in raw["initial_relations"]
    ]
    anchors = [
        (a["anchor_text"], int(a.get("severity", 2)))
        for a in raw.get("initial_anchors", [])
    ]

    create_scenario_with_root(
        conn,
        scenario_id=scenario_id,
        branch_id=raw["branch_id"],
        root_node_id=root_node_id,
        title=raw["title"],
        segment=raw["segment"],
        premise=raw["premise"],
        world_rules=raw["world_rules"],
        actor_cores=cores,
        initial_states=states,
        initial_relations=relations,
        opening_narrative=raw["opening_narrative"],
        opening_arc_summary=raw.get("opening_arc_summary", ""),
        initial_anchors=anchors,
        ticking_clocks=raw.get("ticking_clocks", {}),
        rng_seed=int(raw.get("rng_seed", 42)),
    )
    return True


def ensure_default_seeds(
    conn: sqlite3.Connection,
    seeds_dir: Path = SEEDS_DIR,
) -> int:
    """Pastikan ketiga skenario bawaan tersedia di SQLite. Mengembalikan jumlah yang baru dimuat."""
    created_count = 0
    for filename in SEED_FILENAMES:
        path = seeds_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"Berkas seed wajib tidak ditemukan: {path}")
        if load_seed_file(conn, path):
            created_count += 1
    return created_count
