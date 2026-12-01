"""Repository Git-DAG Imutabel berbasis SQLite (Recursive CTE + BEGIN IMMEDIATE).

Prinsip inti:
- Setiap giliran menciptakan baris nodes baru; simpul lama tidak pernah di-UPDATE.
- Garis keturunan (lineage) dan Jangkar Kausal ditelusuri ke atas (node -> parent)
  dengan WITH RECURSIVE agar cabang A dan cabang B terisolasi 100%.
- Seluruh pembacaan actor_cores diurutkan berdasarkan actor_id ASC agar prefiks
  statis prompt identik byte-for-byte (ramah KV prefix cache).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
import uuid
from typing import Iterable

from app.db.connection import write_transaction
from app.engine.state_mutator import apply_turn_deltas, build_causal_anchor
from app.schemas import (
    ActorCoreDTO,
    ActorNeedsDTO,
    ActorStateDTO,
    BranchDTO,
    CausalAnchorDTO,
    GraphPayload,
    NodeDTO,
    RelationEdgeDTO,
    ScenarioSummaryDTO,
    SegmentType,
    TurnExecutionResult,
    TurnResponse,
)


class NotFoundError(LookupError):
    """Entitas skenario, cabang, atau simpul tidak ditemukan."""


class DAGIntegrityError(ValueError):
    """Pelanggaran integritas graf DAG (siklus, lintas skenario, atau nama duplikat)."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _row_to_node(row: sqlite3.Row) -> NodeDTO:
    return NodeDTO(
        node_id=row["node_id"],
        scenario_id=row["scenario_id"],
        branch_id=row["branch_id"],
        parent_id=row["parent_id"],
        turn_index=row["turn_index"],
        user_action=row["user_action"],
        narrative_text=row["narrative_text"],
        arc_summary=row["arc_summary"],
        ticking_clocks=json.loads(row["ticking_clocks_json"]),
        sim_pulse_seed=row["sim_pulse_seed"],
        prompt_tokens=row["prompt_tokens"],
        completion_tokens=row["completion_tokens"],
        latency_ms=row["latency_ms"],
        is_fallback=bool(row["is_fallback"]),
        created_at=row["created_at"],
    )


def _row_to_branch(row: sqlite3.Row) -> BranchDTO:
    return BranchDTO(
        branch_id=row["branch_id"],
        scenario_id=row["scenario_id"],
        name=row["name"],
        head_node_id=row["head_node_id"],
        parent_branch_id=row["parent_branch_id"],
        forked_from_node_id=row["forked_from_node_id"],
        created_at=row["created_at"],
    )


def _row_to_actor_core(row: sqlite3.Row) -> ActorCoreDTO:
    return ActorCoreDTO(
        actor_id=row["actor_id"],
        scenario_id=row["scenario_id"],
        name=row["name"],
        role=row["role"],
        core_identity=row["core_identity"],
        voice_anchor=row["voice_anchor"],
    )


def _row_to_actor_state(row: sqlite3.Row) -> ActorStateDTO:
    needs_raw = json.loads(row["needs_json"])
    return ActorStateDTO(
        node_id=row["node_id"],
        actor_id=row["actor_id"],
        location=row["location"],
        mood=row["mood"],
        needs=ActorNeedsDTO(**needs_raw),
        short_goal=row["short_goal"],
    )


def _row_to_relation(row: sqlite3.Row) -> RelationEdgeDTO:
    return RelationEdgeDTO(
        node_id=row["node_id"],
        source_actor_id=row["source_actor_id"],
        target_actor_id=row["target_actor_id"],
        trust=row["trust"],
        affinity=row["affinity"],
        tension=row["tension"],
        relation_tag=row["relation_tag"],
    )


def _row_to_anchor(row: sqlite3.Row) -> CausalAnchorDTO:
    return CausalAnchorDTO(
        anchor_id=row["anchor_id"],
        scenario_id=row["scenario_id"],
        origin_node_id=row["origin_node_id"],
        anchor_text=row["anchor_text"],
        severity=row["severity"],
        is_active=bool(row["is_active"]),
    )


# ---------------------------------------------------------------------------
# Operasi Baca (Query)
# ---------------------------------------------------------------------------

def get_scenario_row(conn: sqlite3.Connection, scenario_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM scenarios WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Skenario '{scenario_id}' tidak ditemukan.")
    return row


def get_actor_cores(conn: sqlite3.Connection, scenario_id: str) -> list[ActorCoreDTO]:
    rows = conn.execute(
        "SELECT * FROM actor_cores WHERE scenario_id = ? ORDER BY actor_id ASC;",
        (scenario_id,),
    ).fetchall()
    return [_row_to_actor_core(r) for r in rows]


def get_node(conn: sqlite3.Connection, node_id: str) -> NodeDTO:
    row = conn.execute(
        "SELECT * FROM nodes WHERE node_id = ?;",
        (node_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Simpul '{node_id}' tidak ditemukan.")
    return _row_to_node(row)


def get_node_states(conn: sqlite3.Connection, node_id: str) -> list[ActorStateDTO]:
    rows = conn.execute(
        "SELECT * FROM actor_states WHERE node_id = ? ORDER BY actor_id ASC;",
        (node_id,),
    ).fetchall()
    return [_row_to_actor_state(r) for r in rows]


def get_node_relations(conn: sqlite3.Connection, node_id: str) -> list[RelationEdgeDTO]:
    rows = conn.execute(
        """
        SELECT * FROM relation_edges
        WHERE node_id = ?
        ORDER BY source_actor_id ASC, target_actor_id ASC;
        """,
        (node_id,),
    ).fetchall()
    return [_row_to_relation(r) for r in rows]


def get_lineage(conn: sqlite3.Connection, node_id: str, max_depth: int = 10000) -> list[NodeDTO]:
    """Telusuri garis keturunan ke atas (head -> akar) dengan WITH RECURSIVE.

    Mengembalikan daftar simpul terurut kronologis dari akar S0 ke node_id.
    Simpul di cabang saudara tidak akan pernah ikut terjaring.
    """
    exists = conn.execute(
        "SELECT 1 FROM nodes WHERE node_id = ?;",
        (node_id,),
    ).fetchone()
    if exists is None:
        raise NotFoundError(f"Simpul '{node_id}' tidak ditemukan.")

    rows = conn.execute(
        """
        WITH RECURSIVE lineage(node_id, parent_id, depth) AS (
            SELECT node_id, parent_id, 0
            FROM nodes
            WHERE node_id = ?
            UNION ALL
            SELECT n.node_id, n.parent_id, l.depth + 1
            FROM nodes n
            JOIN lineage l ON n.node_id = l.parent_id
            WHERE l.depth < ?
        )
        SELECT n.*
        FROM lineage l
        JOIN nodes n ON n.node_id = l.node_id
        ORDER BY l.depth DESC;
        """,
        (node_id, max_depth),
    ).fetchall()
    return [_row_to_node(r) for r in rows]


def get_lineage_anchors(
    conn: sqlite3.Connection,
    node_id: str,
    *,
    active_only: bool = True,
    limit: int | None = None,
) -> list[CausalAnchorDTO]:
    """Ambil Jangkar Kausal yang hanya lahir di garis keturunan node_id (isolasi cabang)."""
    exists = conn.execute(
        "SELECT 1 FROM nodes WHERE node_id = ?;",
        (node_id,),
    ).fetchone()
    if exists is None:
        raise NotFoundError(f"Simpul '{node_id}' tidak ditemukan.")

    active_clause = "AND a.is_active = 1" if active_only else ""
    limit_clause = "LIMIT ?" if limit is not None else ""
    params: list[object] = [node_id]
    if limit is not None:
        params.append(int(limit))

    rows = conn.execute(
        f"""
        WITH RECURSIVE lineage(node_id, parent_id, depth) AS (
            SELECT node_id, parent_id, 0
            FROM nodes
            WHERE node_id = ?
            UNION ALL
            SELECT n.node_id, n.parent_id, l.depth + 1
            FROM nodes n
            JOIN lineage l ON n.node_id = l.parent_id
            WHERE l.depth < 10000
        )
        SELECT a.*
        FROM causal_anchors a
        JOIN lineage l ON a.origin_node_id = l.node_id
        WHERE 1=1 {active_clause}
        ORDER BY a.severity DESC, l.depth ASC, a.anchor_id ASC
        {limit_clause};
        """,
        tuple(params),
    ).fetchall()
    return [_row_to_anchor(r) for r in rows]


def validate_acyclic_parent(
    conn: sqlite3.Connection,
    *,
    proposed_node_id: str,
    parent_id: str | None,
) -> None:
    """Cegah simpul menunjuk dirinya sendiri atau membentuk siklus pada DAG."""
    if parent_id is None:
        return
    if proposed_node_id == parent_id:
        raise DAGIntegrityError(
            f"Referensi siklis ditolak: simpul '{proposed_node_id}' tidak boleh menjadi induk dirinya sendiri."
        )
    ancestors = get_lineage(conn, parent_id)
    if any(anc.node_id == proposed_node_id for anc in ancestors):
        raise DAGIntegrityError(
            f"Referensi siklis ditolak: '{proposed_node_id}' sudah ada pada garis keturunan '{parent_id}'."
        )


# ---------------------------------------------------------------------------
# Operasi Tulis (Atomik via BEGIN IMMEDIATE)
# ---------------------------------------------------------------------------

def create_scenario_with_root(
    conn: sqlite3.Connection,
    *,
    title: str,
    segment: SegmentType,
    premise: str,
    world_rules: str,
    actor_cores: Iterable[ActorCoreDTO],
    initial_states: Iterable[ActorStateDTO],
    initial_relations: Iterable[RelationEdgeDTO],
    opening_narrative: str,
    opening_arc_summary: str = "",
    initial_anchors: Iterable[tuple[str, int]] = (),
    ticking_clocks: dict[str, int] | None = None,
    rng_seed: int = 42,
    scenario_id: str | None = None,
    branch_id: str | None = None,
    root_node_id: str | None = None,
) -> GraphPayload:
    """Buat skenario baru beserta cabang 'main' dan simpul akar S0 secara atomik."""
    now = _utc_now_iso()
    sid = scenario_id or _new_id("scn")
    bid = branch_id or _new_id("br")
    nid = root_node_id or _new_id("nd")

    cores_list = list(actor_cores)
    valid_actor_ids = {c.actor_id for c in cores_list}

    for st in initial_states:
        if st.actor_id not in valid_actor_ids:
            raise DAGIntegrityError(f"State awal merujuk actor_id tak dikenal: '{st.actor_id}'.")
    for rel in initial_relations:
        if rel.source_actor_id not in valid_actor_ids or rel.target_actor_id not in valid_actor_ids:
            raise DAGIntegrityError(
                f"Relasi awal merujuk actor_id tak dikenal: '{rel.source_actor_id}' -> '{rel.target_actor_id}'."
            )
        if rel.source_actor_id == rel.target_actor_id:
            raise DAGIntegrityError(f"Relasi awal self-loop tidak diizinkan: '{rel.source_actor_id}'.")

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO scenarios (scenario_id, title, segment, premise, world_rules, rng_seed, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (sid, title, segment, premise, world_rules, int(rng_seed), now),
        )

        for core in sorted(cores_list, key=lambda c: c.actor_id):
            conn.execute(
                """
                INSERT INTO actor_cores (actor_id, scenario_id, name, role, core_identity, voice_anchor)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (core.actor_id, sid, core.name, core.role, core.core_identity, core.voice_anchor),
            )

        conn.execute(
            """
            INSERT INTO branches (branch_id, scenario_id, name, head_node_id, parent_branch_id, forked_from_node_id, created_at)
            VALUES (?, ?, ?, ?, NULL, NULL, ?);
            """,
            (bid, sid, "main", nid, now),
        )

        conn.execute(
            """
            INSERT INTO nodes (
                node_id, scenario_id, branch_id, parent_id, turn_index,
                user_action, narrative_text, arc_summary, ticking_clocks_json,
                sim_pulse_seed, raw_delta_json, prompt_tokens, completion_tokens,
                latency_ms, is_fallback, created_at
            )
            VALUES (?, ?, ?, NULL, 0, ?, ?, ?, ?, ?, '{}', 0, 0, 0, 0, ?);
            """,
            (
                nid,
                sid,
                bid,
                "[INIT] Pembukaan Skenario",
                opening_narrative,
                opening_arc_summary or premise[:300],
                json.dumps(ticking_clocks or {}, ensure_ascii=False),
                f"{rng_seed}:root:0",
                now,
            ),
        )

        for st in initial_states:
            conn.execute(
                """
                INSERT INTO actor_states (node_id, actor_id, location, mood, needs_json, short_goal)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    nid,
                    st.actor_id,
                    st.location,
                    st.mood,
                    st.needs.model_dump_json(),
                    st.short_goal,
                ),
            )

        for rel in initial_relations:
            conn.execute(
                """
                INSERT INTO relation_edges (
                    node_id, source_actor_id, target_actor_id,
                    trust, affinity, tension, relation_tag
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    nid,
                    rel.source_actor_id,
                    rel.target_actor_id,
                    rel.trust,
                    rel.affinity,
                    rel.tension,
                    rel.relation_tag,
                ),
            )

        for anchor_text, severity in initial_anchors:
            anc = build_causal_anchor(
                scenario_id=sid,
                origin_node_id=nid,
                anchor_text=anchor_text,
                severity=severity,
            )
            if anc is not None:
                conn.execute(
                    """
                    INSERT INTO causal_anchors (anchor_id, scenario_id, origin_node_id, anchor_text, severity, is_active)
                    VALUES (?, ?, ?, ?, ?, 1);
                    """,
                    (anc.anchor_id, sid, nid, anc.anchor_text, anc.severity),
                )

    return get_graph_payload(conn, sid, head_node_id=nid)


def commit_turn(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    branch_id: str,
    parent_node_id: str,
    user_action: str,
    turn_response: TurnResponse,
    ticking_clocks: dict[str, int] | None = None,
    sim_pulse_seed: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    latency_ms: int = 0,
    is_fallback: bool = False,
    fallback_notice: str | None = None,
    anchor_severity: int = 2,
    new_node_id: str | None = None,
) -> TurnExecutionResult:
    """Komit giliran baru sebagai simpul imutabel tanpa pernah mengubah simpul lama."""
    get_scenario_row(conn, scenario_id)

    branch_row = conn.execute(
        "SELECT * FROM branches WHERE branch_id = ?;",
        (branch_id,),
    ).fetchone()
    if branch_row is None:
        raise NotFoundError(f"Cabang '{branch_id}' tidak ditemukan.")
    if branch_row["scenario_id"] != scenario_id:
        raise DAGIntegrityError(f"Cabang '{branch_id}' tidak termasuk dalam skenario '{scenario_id}'.")

    parent_node = get_node(conn, parent_node_id)
    if parent_node.scenario_id != scenario_id:
        raise DAGIntegrityError(
            f"Simpul induk '{parent_node_id}' bukan milik skenario '{scenario_id}'."
        )

    nid = new_node_id or _new_id("nd")
    validate_acyclic_parent(conn, proposed_node_id=nid, parent_id=parent_node_id)

    cores = get_actor_cores(conn, scenario_id)
    valid_actor_ids = [c.actor_id for c in cores]
    parent_states = get_node_states(conn, parent_node_id)
    parent_relations = get_node_relations(conn, parent_node_id)

    next_states, next_relations = apply_turn_deltas(
        new_node_id=nid,
        valid_actor_ids=valid_actor_ids,
        parent_states=parent_states,
        parent_relations=parent_relations,
        turn_response=turn_response,
    )

    next_clocks = ticking_clocks if ticking_clocks is not None else parent_node.ticking_clocks
    new_anchor = build_causal_anchor(
        scenario_id=scenario_id,
        origin_node_id=nid,
        anchor_text=turn_response.new_anchor,
        severity=anchor_severity,
    )

    now = _utc_now_iso()
    next_turn_index = parent_node.turn_index + 1

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO nodes (
                node_id, scenario_id, branch_id, parent_id, turn_index,
                user_action, narrative_text, arc_summary, ticking_clocks_json,
                sim_pulse_seed, raw_delta_json, prompt_tokens, completion_tokens,
                latency_ms, is_fallback, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                nid,
                scenario_id,
                branch_id,
                parent_node_id,
                next_turn_index,
                user_action,
                turn_response.narrative,
                turn_response.updated_arc_summary,
                json.dumps(next_clocks, ensure_ascii=False),
                sim_pulse_seed,
                turn_response.model_dump_json(),
                max(0, int(prompt_tokens)),
                max(0, int(completion_tokens)),
                max(0, int(latency_ms)),
                1 if is_fallback else 0,
                now,
            ),
        )

        for st in next_states:
            conn.execute(
                """
                INSERT INTO actor_states (node_id, actor_id, location, mood, needs_json, short_goal)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    nid,
                    st.actor_id,
                    st.location,
                    st.mood,
                    st.needs.model_dump_json(),
                    st.short_goal,
                ),
            )

        for rel in next_relations:
            conn.execute(
                """
                INSERT INTO relation_edges (
                    node_id, source_actor_id, target_actor_id,
                    trust, affinity, tension, relation_tag
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    nid,
                    rel.source_actor_id,
                    rel.target_actor_id,
                    rel.trust,
                    rel.affinity,
                    rel.tension,
                    rel.relation_tag,
                ),
            )

        if new_anchor is not None:
            conn.execute(
                """
                INSERT INTO causal_anchors (
                    anchor_id, scenario_id, origin_node_id, anchor_text, severity, is_active
                )
                VALUES (?, ?, ?, ?, ?, 1);
                """,
                (
                    new_anchor.anchor_id,
                    scenario_id,
                    nid,
                    new_anchor.anchor_text,
                    new_anchor.severity,
                ),
            )

        conn.execute(
            "UPDATE branches SET head_node_id = ? WHERE branch_id = ?;",
            (nid, branch_id),
        )

    committed_node = get_node(conn, nid)
    lineage_anchors = get_lineage_anchors(conn, nid, active_only=True)
    return TurnExecutionResult(
        node=committed_node,
        suggested_choices=turn_response.suggested_choices,
        actor_states=next_states,
        relation_edges=next_relations,
        causal_anchors=lineage_anchors,
        fallback_notice=fallback_notice,
    )


def fork_branch(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    from_node_id: str,
    new_branch_name: str,
    new_branch_id: str | None = None,
) -> BranchDTO:
    """Buat cabang baru dari simpul mana pun tanpa mengubah simpul di cabang asal."""
    get_scenario_row(conn, scenario_id)
    source_node = get_node(conn, from_node_id)
    if source_node.scenario_id != scenario_id:
        raise DAGIntegrityError(
            f"Simpul '{from_node_id}' bukan milik skenario '{scenario_id}'."
        )

    cleaned_name = new_branch_name.strip()
    if not cleaned_name:
        raise DAGIntegrityError("Nama cabang baru tidak boleh kosong.")

    dup = conn.execute(
        "SELECT 1 FROM branches WHERE scenario_id = ? AND lower(name) = lower(?);",
        (scenario_id, cleaned_name),
    ).fetchone()
    if dup is not None:
        raise DAGIntegrityError(f"Nama cabang '{cleaned_name}' sudah ada di skenario ini.")

    bid = new_branch_id or _new_id("br")
    now = _utc_now_iso()

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO branches (
                branch_id, scenario_id, name, head_node_id,
                parent_branch_id, forked_from_node_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (bid, scenario_id, cleaned_name, from_node_id, source_node.branch_id, from_node_id, now),
        )

    row = conn.execute("SELECT * FROM branches WHERE branch_id = ?;", (bid,)).fetchone()
    return _row_to_branch(row)


def get_graph_payload(
    conn: sqlite3.Connection,
    scenario_id: str,
    *,
    head_node_id: str | None = None,
    branch_id: str | None = None,
) -> GraphPayload:
    """Susun GraphPayload lengkap untuk Cockpit 3-Pane (DAG, Relasi, State, Jangkar)."""
    scn_row = get_scenario_row(conn, scenario_id)
    sf_row = conn.execute(
        "SELECT folder_id FROM scenario_folders WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchone()
    scenario_summary = ScenarioSummaryDTO(
        scenario_id=scn_row["scenario_id"],
        title=scn_row["title"],
        segment=scn_row["segment"],
        premise=scn_row["premise"],
        created_at=scn_row["created_at"],
        folder_id=sf_row["folder_id"] if sf_row is not None else None,
    )

    branch_rows = conn.execute(
        "SELECT * FROM branches WHERE scenario_id = ? ORDER BY created_at ASC, branch_id ASC;",
        (scenario_id,),
    ).fetchall()
    branches = [_row_to_branch(r) for r in branch_rows]
    if not branches:
        raise NotFoundError(f"Skenario '{scenario_id}' tidak memiliki cabang aktif.")

    node_rows = conn.execute(
        """
        SELECT * FROM nodes
        WHERE scenario_id = ?
        ORDER BY turn_index ASC, created_at ASC, node_id ASC;
        """,
        (scenario_id,),
    ).fetchall()
    nodes = [_row_to_node(r) for r in node_rows]

    # Tentukan simpul fokus (HEAD) & cabang aktif
    active_branch: BranchDTO | None = None
    target_node: NodeDTO | None = None

    if head_node_id is not None:
        target_node = get_node(conn, head_node_id)
        if target_node.scenario_id != scenario_id:
            raise DAGIntegrityError(
                f"Simpul '{head_node_id}' bukan milik skenario '{scenario_id}'."
            )
        if branch_id is not None:
            matched_branch = next((b for b in branches if b.branch_id == branch_id), None)
            if matched_branch is None:
                raise NotFoundError(f"Cabang '{branch_id}' tidak ditemukan.")
            active_branch = matched_branch
        else:
            active_branch = next((b for b in branches if b.branch_id == target_node.branch_id), branches[0])
    elif branch_id is not None:
        active_branch = next((b for b in branches if b.branch_id == branch_id), None)
        if active_branch is None:
            raise NotFoundError(f"Cabang '{branch_id}' tidak ditemukan.")
        if active_branch.head_node_id is None:
            raise NotFoundError(f"Cabang '{branch_id}' belum memiliki simpul HEAD.")
        target_node = get_node(conn, active_branch.head_node_id)
    else:
        active_branch = branches[0]
        if active_branch.head_node_id is None:
            raise NotFoundError(f"Cabang '{active_branch.branch_id}' belum memiliki simpul HEAD.")
        target_node = get_node(conn, active_branch.head_node_id)

    cores = get_actor_cores(conn, scenario_id)
    states = get_node_states(conn, target_node.node_id)
    relations = get_node_relations(conn, target_node.node_id)
    anchors = get_lineage_anchors(conn, target_node.node_id, active_only=True)

    return GraphPayload(
        scenario=scenario_summary,
        active_branch_id=active_branch.branch_id,
        head_node_id=target_node.node_id,
        branches=branches,
        nodes=nodes,
        actor_cores=cores,
        actor_states=states,
        relation_edges=relations,
        causal_anchors=anchors,
    )


def checkout_node(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    target_node_id: str,
    branch_id: str | None = None,
) -> GraphPayload:
    """Pindahkan inspektor ke simpul masa lalu/cabang lain tanpa mengubah data DAG."""
    return get_graph_payload(conn, scenario_id, head_node_id=target_node_id, branch_id=branch_id)
