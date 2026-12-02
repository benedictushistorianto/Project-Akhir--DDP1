"""Memory Editor & Operasi Git Cabang dengan Pratinjau Dampak Wajib (Dry-Run Warning).

Setiap operasi mutasi memori/cabang mengikuti protokol 2 tahap yang aman seperti Git:
1. `confirm=False` (default): hanya menghitung dampak deterministik (peringatan,
   daftar cabang/simpul/jangkar terdampak, serta diff state & relasi) tanpa mengubah SQLite.
2. `confirm=True`: mengeksekusi mutasi secara atomik (BEGIN IMMEDIATE) hanya jika
   `preview.can_execute == True`.

Imutabilitas Git-DAG tetap dijaga: suntingan state/relasi manual dan merge cabang
selalu dicatat sebagai simpul komit baru (`[MANUAL MEMORY EDIT]` / `[MERGE]`) tanpa
pernah menimpa simpul sejarah lama.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
import uuid

from app.db.connection import write_transaction
from app.engine.dag_repo import (
    DAGIntegrityError,
    NotFoundError,
    get_actor_cores,
    get_graph_payload,
    get_lineage,
    get_lineage_anchors,
    get_node,
    get_node_relations,
    get_node_states,
    get_scenario_row,
)
from app.engine.state_mutator import build_causal_anchor
from app.schemas import (
    ActorCoreEditRequest,
    ActorNeedsDTO,
    ActorStateDTO,
    AnchorCreateRequest,
    AnchorUpdateRequest,
    BranchDeleteRequest,
    BranchMergeRequest,
    ManualStateOverrideRequest,
    MemoryImpactPreview,
    MemoryMutationResponse,
    RelationEdgeDTO,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _find_branches_inheriting_node(
    conn: sqlite3.Connection,
    scenario_id: str,
    target_node_id: str,
) -> list[str]:
    """Cari seluruh nama cabang di skenario yang garis keturunan HEAD-nya melewati target_node_id."""
    branch_rows = conn.execute(
        "SELECT branch_id, name, head_node_id FROM branches WHERE scenario_id = ? ORDER BY created_at ASC;",
        (scenario_id,),
    ).fetchall()
    affected: list[str] = []
    for br in branch_rows:
        head_id = br["head_node_id"]
        if not head_id:
            continue
        lineage = get_lineage(conn, head_id)
        if any(n.node_id == target_node_id for n in lineage):
            affected.append(br["name"])
    return affected


# ---------------------------------------------------------------------------
# 1. Edit Actor Core (Global lintas seluruh cabang + reset KV Prefix Cache)
# ---------------------------------------------------------------------------

def edit_actor_core(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    actor_id: str,
    req: ActorCoreEditRequest,
) -> MemoryMutationResponse:
    get_scenario_row(conn, scenario_id)
    row = conn.execute(
        "SELECT * FROM actor_cores WHERE scenario_id = ? AND actor_id = ?;",
        (scenario_id, actor_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Aktor '{actor_id}' tidak ditemukan pada skenario '{scenario_id}'.")

    branches = conn.execute(
        "SELECT name FROM branches WHERE scenario_id = ? ORDER BY created_at ASC;",
        (scenario_id,),
    ).fetchall()
    branch_names = [b["name"] for b in branches]

    new_name = req.name.strip()[:80] if req.name is not None else row["name"]
    new_role = req.role.strip()[:100] if req.role is not None else row["role"]
    new_identity = req.core_identity.strip()[:300] if req.core_identity is not None else row["core_identity"]
    new_voice = req.voice_anchor.strip()[:200] if req.voice_anchor is not None else row["voice_anchor"]

    diffs: list[str] = []
    if new_name != row["name"]:
        diffs.append(f"name: '{row['name']}' -> '{new_name}'")
    if new_role != row["role"]:
        diffs.append(f"role: '{row['role']}' -> '{new_role}'")
    if new_identity != row["core_identity"]:
        diffs.append(f"core_identity diubah ({len(new_identity)} karakter)")
    if new_voice != row["voice_anchor"]:
        diffs.append(f"voice_anchor diubah ({len(new_voice)} karakter)")

    can_exec = len(diffs) > 0
    preview = MemoryImpactPreview(
        action="edit_actor_core",
        risk_level="warning",
        can_execute=can_exec,
        summary=(
            f"Sunting identitas Core permanen aktor '{row['name']}' ({actor_id}) "
            f"yang berlaku di seluruh {len(branch_names)} cabang."
            if can_exec
            else "Tidak ada perubahan yang terdeteksi pada Core aktor."
        ),
        warnings=[
            f"PERINGATAN GLOBAL: Perubahan actor_cores langsung berlaku pada SELURUH cabang ({', '.join(branch_names)}).",
            "Zona Prefiks Statis (messages[0]) akan berubah sehingga KV Prefix Cache di LLM lokal akan di-reset satu kali pada giliran berikutnya.",
            "Narasi lama pada simpul yang sudah dikomit tidak ditulis ulang, tetapi giliran baru akan mengikuti identitas Core baru.",
        ],
        consequences=[
            "Seluruh giliran baru di semua cabang memakai profil Core terbaru.",
            "Riwayat simpul lama tetap utuh di SQLite.",
        ],
        affected_branches=branch_names,
        state_diffs=diffs,
        requires_confirmation=True,
    )

    if not req.confirm:
        return MemoryMutationResponse(executed=False, preview=preview)
    if not can_exec:
        raise DAGIntegrityError("Tidak ada perubahan field untuk disimpan pada Core aktor.")

    with write_transaction(conn):
        conn.execute(
            """
            UPDATE actor_cores
            SET name = ?, role = ?, core_identity = ?, voice_anchor = ?
            WHERE scenario_id = ? AND actor_id = ?;
            """,
            (new_name, new_role, new_identity, new_voice, scenario_id, actor_id),
        )

    graph = get_graph_payload(conn, scenario_id)
    return MemoryMutationResponse(executed=True, preview=preview, graph=graph)


# ---------------------------------------------------------------------------
# 2. Tambah / Sunting / Hapus Jangkar Kausal (Pinned Canon & Rolling Memory)
# ---------------------------------------------------------------------------

def create_manual_anchor(
    conn: sqlite3.Connection,
    req: AnchorCreateRequest,
) -> MemoryMutationResponse:
    get_scenario_row(conn, req.scenario_id)
    origin_node = get_node(conn, req.origin_node_id)
    if origin_node.scenario_id != req.scenario_id:
        raise DAGIntegrityError(
            f"Simpul '{req.origin_node_id}' bukan milik skenario '{req.scenario_id}'."
        )

    affected_branches = _find_branches_inheriting_node(conn, req.scenario_id, req.origin_node_id)
    is_pinned = req.severity >= 3

    preview = MemoryImpactPreview(
        action="create_causal_anchor",
        risk_level="warning" if len(affected_branches) > 1 else "info",
        can_execute=True,
        summary=(
            f"Tambahkan Jangkar Kausal {'PINNED CANON (sev 3)' if is_pinned else f'(sev {req.severity})'} "
            f"pada simpul S{origin_node.turn_index:02d}."
        ),
        warnings=[
            f"Jangkar ini akan otomatis terbawa ke {len(affected_branches)} cabang yang mewarisi S{origin_node.turn_index:02d}: {', '.join(affected_branches) or '(tidak ada)'}.",
            (
                "Severity 3 mengunci jangkar ini di kuota Pinned Canon (terlindungi dari penggusuran giliran baru)."
                if is_pinned
                else "Severity 1-2 masuk kuota Rolling dan dapat tergeser oleh jangkar baru setelah 5 slot terisi."
            ),
        ],
        consequences=[
            f"Teks kanon baru: '{req.anchor_text}' akan disuntikkan ke konteks LLM di cabang terdampak.",
            "Cabang saudara yang bercabang sebelum simpul ini tetap terisolasi.",
        ],
        affected_branches=affected_branches,
        affected_node_ids=[req.origin_node_id],
        affected_anchor_texts=[req.anchor_text],
        requires_confirmation=True,
    )

    if not req.confirm:
        return MemoryMutationResponse(executed=False, preview=preview)

    anc = build_causal_anchor(
        scenario_id=req.scenario_id,
        origin_node_id=req.origin_node_id,
        anchor_text=req.anchor_text,
        severity=req.severity,
    )
    assert anc is not None

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO causal_anchors (anchor_id, scenario_id, origin_node_id, anchor_text, severity, is_active)
            VALUES (?, ?, ?, ?, ?, 1);
            """,
            (anc.anchor_id, req.scenario_id, req.origin_node_id, anc.anchor_text, anc.severity),
        )

    graph = get_graph_payload(conn, req.scenario_id, head_node_id=req.origin_node_id)
    return MemoryMutationResponse(
        executed=True,
        preview=preview,
        result_node_id=req.origin_node_id,
        graph=graph,
    )


def update_causal_anchor(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    anchor_id: str,
    req: AnchorUpdateRequest,
) -> MemoryMutationResponse:
    get_scenario_row(conn, scenario_id)
    row = conn.execute(
        "SELECT * FROM causal_anchors WHERE scenario_id = ? AND anchor_id = ?;",
        (scenario_id, anchor_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Jangkar '{anchor_id}' tidak ditemukan pada skenario '{scenario_id}'.")

    new_text = req.anchor_text if req.anchor_text is not None else row["anchor_text"]
    new_sev = req.severity if req.severity is not None else int(row["severity"])
    new_active = req.is_active if req.is_active is not None else bool(row["is_active"])

    diffs: list[str] = []
    if new_text != row["anchor_text"]:
        diffs.append(f"text: '{row['anchor_text']}' -> '{new_text}'")
    if new_sev != int(row["severity"]):
        diffs.append(f"severity: {row['severity']} -> {new_sev}")
    if new_active != bool(row["is_active"]):
        diffs.append(f"is_active: {bool(row['is_active'])} -> {new_active}")

    affected_branches = _find_branches_inheriting_node(conn, scenario_id, row["origin_node_id"])
    can_exec = len(diffs) > 0

    warnings = [
        f"Perubahan jangkar pada simpul asal '{row['origin_node_id']}' akan mengubah memori kausal pada {len(affected_branches)} cabang: {', '.join(affected_branches) or '(tidak ada)'}.",
    ]
    if not new_active:
        warnings.append("Menonaktifkan (archive) jangkar berarti LLM tidak lagi menerima fakta ini pada giliran mendatang.")

    preview = MemoryImpactPreview(
        action="update_causal_anchor",
        risk_level="warning",
        can_execute=can_exec,
        summary=(
            f"Sunting Jangkar Kausal '{anchor_id}' pada simpul '{row['origin_node_id']}'."
            if can_exec
            else "Tidak ada perubahan pada Jangkar Kausal."
        ),
        warnings=warnings,
        consequences=[
            "Konteks giliran berikutnya pada cabang terdampak langsung mengikuti versi jangkar terbaru.",
            "Teks narasi historis yang sudah dikomit tidak ikut diubah.",
        ],
        affected_branches=affected_branches,
        affected_node_ids=[row["origin_node_id"]],
        affected_anchor_texts=[new_text],
        state_diffs=diffs,
        requires_confirmation=True,
    )

    if not req.confirm:
        return MemoryMutationResponse(executed=False, preview=preview)
    if not can_exec:
        raise DAGIntegrityError("Tidak ada perubahan field untuk disimpan pada Jangkar Kausal.")

    with write_transaction(conn):
        conn.execute(
            """
            UPDATE causal_anchors
            SET anchor_text = ?, severity = ?, is_active = ?
            WHERE scenario_id = ? AND anchor_id = ?;
            """,
            (new_text, new_sev, 1 if new_active else 0, scenario_id, anchor_id),
        )

    graph = get_graph_payload(conn, scenario_id)
    return MemoryMutationResponse(executed=True, preview=preview, graph=graph)


def delete_causal_anchor(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    anchor_id: str,
    confirm: bool = False,
) -> MemoryMutationResponse:
    get_scenario_row(conn, scenario_id)
    row = conn.execute(
        "SELECT * FROM causal_anchors WHERE scenario_id = ? AND anchor_id = ?;",
        (scenario_id, anchor_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Jangkar '{anchor_id}' tidak ditemukan pada skenario '{scenario_id}'.")

    affected_branches = _find_branches_inheriting_node(conn, scenario_id, row["origin_node_id"])
    preview = MemoryImpactPreview(
        action="delete_causal_anchor",
        risk_level="danger",
        can_execute=True,
        summary=f"Hapus permanen Jangkar Kausal: '{row['anchor_text']}'.",
        warnings=[
            "TINDAKAN PERMANEN: Jangkar Kausal akan dihapus dari SQLite dan tidak dapat di-undo.",
            f"Penghapusan ini berdampak pada {len(affected_branches)} cabang yang mewarisi simpul '{row['origin_node_id']}': {', '.join(affected_branches) or '(tidak ada)'}.",
            "Gunakan opsi arsip (is_active=false) bila Anda hanya ingin menyembunyikan jangkar sementara.",
        ],
        consequences=[
            "LLM tidak akan lagi mengingat atau me-recall jangkar ini sebagai fakta kanon.",
        ],
        affected_branches=affected_branches,
        affected_node_ids=[row["origin_node_id"]],
        affected_anchor_texts=[row["anchor_text"]],
        requires_confirmation=True,
    )

    if not confirm:
        return MemoryMutationResponse(executed=False, preview=preview)

    with write_transaction(conn):
        conn.execute(
            "DELETE FROM causal_anchors WHERE scenario_id = ? AND anchor_id = ?;",
            (scenario_id, anchor_id),
        )

    graph = get_graph_payload(conn, scenario_id)
    return MemoryMutationResponse(executed=True, preview=preview, graph=graph)


# ---------------------------------------------------------------------------
# 3. Sunting State / Relasi / Clocks Manual (Sebagai Simpul Komit Baru Imutabel)
# ---------------------------------------------------------------------------

def override_branch_memory_state(
    conn: sqlite3.Connection,
    req: ManualStateOverrideRequest,
) -> MemoryMutationResponse:
    get_scenario_row(conn, req.scenario_id)
    branch_row = conn.execute(
        "SELECT * FROM branches WHERE branch_id = ? AND scenario_id = ?;",
        (req.branch_id, req.scenario_id),
    ).fetchone()
    if branch_row is None:
        raise NotFoundError(f"Cabang '{req.branch_id}' tidak ditemukan di skenario '{req.scenario_id}'.")

    parent_node = get_node(conn, req.parent_node_id)
    if parent_node.scenario_id != req.scenario_id:
        raise DAGIntegrityError(f"Simpul '{req.parent_node_id}' bukan milik skenario '{req.scenario_id}'.")

    cores = get_actor_cores(conn, req.scenario_id)
    valid_actor_ids = {c.actor_id for c in cores}

    parent_states_map = {s.actor_id: s for s in get_node_states(conn, req.parent_node_id)}
    parent_rels_map = {
        (r.source_actor_id, r.target_actor_id): r
        for r in get_node_relations(conn, req.parent_node_id)
    }

    next_states_map = dict(parent_states_map)
    state_diffs: list[str] = []
    for item in req.actor_states:
        if item.actor_id not in valid_actor_ids:
            raise DAGIntegrityError(f"actor_id '{item.actor_id}' tidak terdaftar di actor_cores.")
        prev = parent_states_map.get(item.actor_id)
        next_dto = ActorStateDTO(
            node_id="PENDING",
            actor_id=item.actor_id,
            location=item.location.strip()[:120],
            mood=item.mood,
            needs=ActorNeedsDTO(
                energy=item.needs.energy,
                safety=item.needs.safety,
                social=item.needs.social,
            ),
            short_goal=item.short_goal.strip()[:120],
        )
        next_states_map[item.actor_id] = next_dto
        if prev is None:
            state_diffs.append(f"+ {item.actor_id}: mood={next_dto.mood}, loc='{next_dto.location}'")
        else:
            changes = []
            if prev.mood != next_dto.mood:
                changes.append(f"mood {prev.mood}->{next_dto.mood}")
            if prev.location != next_dto.location:
                changes.append(f"loc '{prev.location}'->'{next_dto.location}'")
            if prev.needs != next_dto.needs:
                changes.append(
                    f"needs E:{prev.needs.energy}->{next_dto.needs.energy} "
                    f"A:{prev.needs.safety}->{next_dto.needs.safety} "
                    f"S:{prev.needs.social}->{next_dto.needs.social}"
                )
            if prev.short_goal != next_dto.short_goal:
                changes.append(f"goal '{prev.short_goal}'->'{next_dto.short_goal}'")
            if changes:
                state_diffs.append(f"{item.actor_id}: " + ", ".join(changes))

    next_rels_map = dict(parent_rels_map)
    relation_diffs: list[str] = []
    for ritem in req.relation_edges:
        if ritem.source_actor_id not in valid_actor_ids or ritem.target_actor_id not in valid_actor_ids:
            raise DAGIntegrityError(
                f"Relasi merujuk actor_id tak dikenal: '{ritem.source_actor_id}' -> '{ritem.target_actor_id}'."
            )
        if ritem.source_actor_id == ritem.target_actor_id:
            raise DAGIntegrityError("Relasi self-loop (A -> A) tidak diizinkan.")
        key = (ritem.source_actor_id, ritem.target_actor_id)
        prev_r = parent_rels_map.get(key)
        next_r = RelationEdgeDTO(
            node_id="PENDING",
            source_actor_id=ritem.source_actor_id,
            target_actor_id=ritem.target_actor_id,
            trust=ritem.trust,
            affinity=ritem.affinity,
            tension=ritem.tension,
            relation_tag=ritem.relation_tag.strip()[:40],
        )
        next_rels_map[key] = next_r
        if prev_r is None:
            relation_diffs.append(
                f"+ {key[0]}->{key[1]}: trust={next_r.trust:+d}, aff={next_r.affinity:+d}, tens={next_r.tension}"
            )
        elif (
            prev_r.trust != next_r.trust
            or prev_r.affinity != next_r.affinity
            or prev_r.tension != next_r.tension
            or prev_r.relation_tag != next_r.relation_tag
        ):
            relation_diffs.append(
                f"{key[0]}->{key[1]}: trust {prev_r.trust:+d}->{next_r.trust:+d}, "
                f"aff {prev_r.affinity:+d}->{next_r.affinity:+d}, "
                f"tens {prev_r.tension}->{next_r.tension}, tag '{prev_r.relation_tag}'->'{next_r.relation_tag}'"
            )

    next_arc = req.arc_summary.strip() if req.arc_summary is not None else parent_node.arc_summary
    if req.arc_summary is not None and next_arc != parent_node.arc_summary:
        state_diffs.append("arc_summary diperbarui manual")

    next_clocks = (
        {k: max(0, int(v)) for k, v in req.ticking_clocks.items()}
        if req.ticking_clocks is not None
        else dict(parent_node.ticking_clocks)
    )
    if req.ticking_clocks is not None and next_clocks != parent_node.ticking_clocks:
        state_diffs.append(f"ticking_clocks: {parent_node.ticking_clocks} -> {next_clocks}")

    can_exec = bool(state_diffs or relation_diffs)
    preview = MemoryImpactPreview(
        action="manual_state_override",
        risk_level="warning",
        can_execute=can_exec,
        summary=(
            f"Buat komit suntingan memori manual di cabang '{branch_row['name']}' "
            f"(induk S{parent_node.turn_index:02d})."
            if can_exec
            else "Tidak ada selisih status, relasi, atau ringkasan arc untuk disimpan."
        ),
        warnings=[
            "Suntingan manual akan memajukan HEAD cabang ini ke simpul baru [MANUAL MEMORY EDIT] dan mengubah konteks LLM mulai giliran berikutnya.",
            "Simpul lama tetap utuh di pohon Git-DAG sehingga Anda selalu bisa melakukan Checkout kembali jika ingin membatalkan arah ini.",
        ],
        consequences=[
            f"Total {len(state_diffs)} perubahan status/meta dan {len(relation_diffs)} perubahan relasi asimetris akan diterapkan.",
            "Cabang lain di luar cabang aktif tidak terpengaruh.",
        ],
        affected_branches=[branch_row["name"]],
        affected_node_ids=[req.parent_node_id],
        state_diffs=state_diffs,
        relation_diffs=relation_diffs,
        requires_confirmation=True,
    )

    if not req.confirm:
        return MemoryMutationResponse(executed=False, preview=preview)
    if not can_exec:
        raise DAGIntegrityError("Tidak ada perubahan memori untuk dikomit.")

    nid = _new_id("nd")
    now = _utc_now_iso()
    next_turn_idx = parent_node.turn_index + 1
    audit_lines = state_diffs + relation_diffs
    narrative_text = (
        f"[MANUAL MEMORY EDIT] {req.reason.strip()}\n\nPerubahan diterapkan:\n- "
        + "\n- ".join(audit_lines[:12])
    )

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO nodes (
                node_id, scenario_id, branch_id, parent_id, turn_index,
                user_action, narrative_text, arc_summary, ticking_clocks_json,
                sim_pulse_seed, raw_delta_json, prompt_tokens, completion_tokens,
                latency_ms, is_fallback, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?);
            """,
            (
                nid,
                req.scenario_id,
                req.branch_id,
                req.parent_node_id,
                next_turn_idx,
                f"[MANUAL EDIT] {req.reason.strip()[:120]}",
                narrative_text,
                next_arc,
                json.dumps(next_clocks, ensure_ascii=False),
                "manual_override",
                json.dumps(
                    {
                        "type": "manual_memory_override",
                        "state_diffs": state_diffs,
                        "relation_diffs": relation_diffs,
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )

        for aid in sorted(next_states_map.keys()):
            st = next_states_map[aid]
            conn.execute(
                """
                INSERT INTO actor_states (node_id, actor_id, location, mood, needs_json, short_goal)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (nid, st.actor_id, st.location, st.mood, st.needs.model_dump_json(), st.short_goal),
            )

        for key in sorted(next_rels_map.keys()):
            rel = next_rels_map[key]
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

        conn.execute(
            "UPDATE branches SET head_node_id = ? WHERE branch_id = ?;",
            (nid, req.branch_id),
        )

    graph = get_graph_payload(conn, req.scenario_id, head_node_id=nid)
    return MemoryMutationResponse(executed=True, preview=preview, result_node_id=nid, graph=graph)


# ---------------------------------------------------------------------------
# 4. Hapus Cabang (Git Branch Delete) dengan Proteksi Orphan & Pratinjau Bahaya
# ---------------------------------------------------------------------------

def delete_branch_with_preview(
    conn: sqlite3.Connection,
    req: BranchDeleteRequest,
) -> MemoryMutationResponse:
    get_scenario_row(conn, req.scenario_id)
    branch_row = conn.execute(
        "SELECT * FROM branches WHERE branch_id = ? AND scenario_id = ?;",
        (req.branch_id, req.scenario_id),
    ).fetchone()
    if branch_row is None:
        raise NotFoundError(f"Cabang '{req.branch_id}' tidak ditemukan di skenario '{req.scenario_id}'.")

    # Cek apakah cabang ini memiliki simpul akar S0 (parent_id IS NULL) atau bernama 'main'
    has_root = conn.execute(
        "SELECT 1 FROM nodes WHERE branch_id = ? AND parent_id IS NULL;",
        (req.branch_id,),
    ).fetchone()
    is_root_branch = (has_root is not None) or (branch_row["name"].lower() == "main")

    exclusive_nodes = conn.execute(
        """
        SELECT node_id, turn_index
        FROM nodes
        WHERE branch_id = ?
        ORDER BY turn_index DESC, created_at DESC;
        """,
        (req.branch_id,),
    ).fetchall()
    exclusive_node_ids = [r["node_id"] for r in exclusive_nodes]

    # Cek apakah ada cabang lain yang bercabang dari simpul eksklusif cabang ini
    dependent_branches: list[str] = []
    if exclusive_node_ids:
        placeholders = ",".join("?" for _ in exclusive_node_ids)
        dep_by_fork = conn.execute(
            f"""
            SELECT DISTINCT name FROM branches
            WHERE scenario_id = ? AND branch_id != ?
              AND forked_from_node_id IN ({placeholders});
            """,
            (req.scenario_id, req.branch_id, *exclusive_node_ids),
        ).fetchall()
        dep_by_parent = conn.execute(
            f"""
            SELECT DISTINCT b.name
            FROM nodes n
            JOIN branches b ON n.branch_id = b.branch_id
            WHERE n.scenario_id = ? AND n.branch_id != ?
              AND n.parent_id IN ({placeholders});
            """,
            (req.scenario_id, req.branch_id, *exclusive_node_ids),
        ).fetchall()
        dependent_branches = sorted({r["name"] for r in dep_by_fork} | {r["name"] for r in dep_by_parent})

    anchors_to_lose: list[str] = []
    if exclusive_node_ids:
        placeholders = ",".join("?" for _ in exclusive_node_ids)
        anc_rows = conn.execute(
            f"SELECT anchor_text FROM causal_anchors WHERE origin_node_id IN ({placeholders});",
            tuple(exclusive_node_ids),
        ).fetchall()
        anchors_to_lose = [r["anchor_text"] for r in anc_rows]

    warnings: list[str] = []
    consequences: list[str] = []
    can_exec = True

    if is_root_branch:
        can_exec = False
        warnings.append(
            f"DIBLOKIR: Cabang utama '{branch_row['name']}' menyimpan simpul akar S0 dan tidak boleh dihapus."
        )
    if dependent_branches:
        can_exec = False
        warnings.append(
            f"DIBLOKIR (Anti-Orphan Git-DAG): Cabang '{branch_row['name']}' masih menjadi induk bagi cabang turunan: "
            f"{', '.join(dependent_branches)}. Hapus cabang turunan terlebih dahulu."
        )

    if can_exec:
        warnings.extend(
            [
                f"PERINGATAN KERAS (TINDAKAN PERMANEN): Menghapus cabang '{branch_row['name']}' akan memusnahkan seluruh "
                f"{len(exclusive_node_ids)} simpul eksklusif dan {len(anchors_to_lose)} Jangkar Kausal milik cabang ini secara permanen.",
                "Operasi ini tidak dapat di-undo (seperti 'git branch -D' diikuti penghapusan komit tak terjangkau).",
            ]
        )
        consequences.extend(
            [
                f"{len(exclusive_node_ids)} simpul eksklusif cabang '{branch_row['name']}' akan dihapus dari SQLite.",
                f"{len(anchors_to_lose)} Jangkar Kausal yang lahir di cabang ini akan hilang permanen.",
                "Simpul leluhur bersama sebelum titik fork di cabang induk TETAP AMAN dan tidak tersentuh.",
            ]
        )

    preview = MemoryImpactPreview(
        action="delete_branch",
        risk_level="danger",
        can_execute=can_exec,
        summary=(
            f"Hapus permanen cabang '{branch_row['name']}' ({len(exclusive_node_ids)} simpul eksklusif, "
            f"{len(anchors_to_lose)} jangkar kausal)."
            if can_exec
            else f"Penghapusan cabang '{branch_row['name']}' diblokir demi menjaga keutuhan Git-DAG."
        ),
        warnings=warnings,
        consequences=consequences,
        affected_branches=[branch_row["name"], *dependent_branches],
        affected_node_ids=list(reversed(exclusive_node_ids)),
        affected_anchor_texts=anchors_to_lose,
        requires_confirmation=True,
    )

    if not req.confirm:
        return MemoryMutationResponse(executed=False, preview=preview)
    if not can_exec:
        raise DAGIntegrityError(" ".join(warnings))

    with write_transaction(conn):
        # Putuskan referensi head terlebih dahulu, lalu hapus simpul eksklusif dari daun ke pangkal (turn_index DESC)
        # agar PRAGMA foreign_keys=ON pada parent_id tidak pernah gagal.
        conn.execute("UPDATE branches SET head_node_id = NULL WHERE branch_id = ?;", (req.branch_id,))
        for nid in exclusive_node_ids:
            conn.execute("DELETE FROM nodes WHERE node_id = ?;", (nid,))
        conn.execute("DELETE FROM branches WHERE branch_id = ?;", (req.branch_id,))

    graph = get_graph_payload(conn, req.scenario_id)
    return MemoryMutationResponse(executed=True, preview=preview, graph=graph)


# ---------------------------------------------------------------------------
# 5. Merge Cabang (Git-Style State & Anchor Merge) dengan Diff Preview Wajib
# ---------------------------------------------------------------------------

def merge_branch_with_preview(
    conn: sqlite3.Connection,
    req: BranchMergeRequest,
) -> MemoryMutationResponse:
    get_scenario_row(conn, req.scenario_id)

    if req.source_branch_id == req.target_branch_id:
        raise DAGIntegrityError("Cabang sumber dan cabang tujuan merge tidak boleh sama.")

    src_br = conn.execute(
        "SELECT * FROM branches WHERE branch_id = ? AND scenario_id = ?;",
        (req.source_branch_id, req.scenario_id),
    ).fetchone()
    if src_br is None:
        raise NotFoundError(f"Cabang sumber '{req.source_branch_id}' tidak ditemukan.")

    tgt_br = conn.execute(
        "SELECT * FROM branches WHERE branch_id = ? AND scenario_id = ?;",
        (req.target_branch_id, req.scenario_id),
    ).fetchone()
    if tgt_br is None:
        raise NotFoundError(f"Cabang tujuan '{req.target_branch_id}' tidak ditemukan.")

    src_head_id = src_br["head_node_id"]
    tgt_head_id = tgt_br["head_node_id"]
    if not src_head_id or not tgt_head_id:
        raise DAGIntegrityError("Kedua cabang harus memiliki simpul HEAD aktif untuk di-merge.")

    src_head = get_node(conn, src_head_id)
    tgt_head = get_node(conn, tgt_head_id)

    src_states = {s.actor_id: s for s in get_node_states(conn, src_head_id)}
    tgt_states = {s.actor_id: s for s in get_node_states(conn, tgt_head_id)}

    src_rels = {(r.source_actor_id, r.target_actor_id): r for r in get_node_relations(conn, src_head_id)}
    tgt_rels = {(r.source_actor_id, r.target_actor_id): r for r in get_node_relations(conn, tgt_head_id)}

    src_anchors = get_lineage_anchors(conn, src_head_id, active_only=True)
    tgt_anchors = get_lineage_anchors(conn, tgt_head_id, active_only=True)
    tgt_anchor_texts_lower = {a.anchor_text.strip().lower() for a in tgt_anchors}
    anchors_to_import = [
        a for a in src_anchors if a.anchor_text.strip().lower() not in tgt_anchor_texts_lower
    ]

    # Hitung status & relasi hasil merge berdasarkan strategi pilihan pengguna
    merged_states: dict[str, ActorStateDTO] = dict(tgt_states)
    state_diffs: list[str] = []
    if req.strategy == "prefer_source":
        for aid, sst in sorted(src_states.items()):
            tst = tgt_states.get(aid)
            merged_states[aid] = sst
            if tst is None:
                state_diffs.append(f"+ {aid}: mood={sst.mood}, loc='{sst.location}'")
            else:
                changes = []
                if tst.mood != sst.mood:
                    changes.append(f"mood {tst.mood}->{sst.mood}")
                if tst.location != sst.location:
                    changes.append(f"loc '{tst.location}'->'{sst.location}'")
                if tst.needs != sst.needs:
                    changes.append(
                        f"needs E:{tst.needs.energy}->{sst.needs.energy} "
                        f"A:{tst.needs.safety}->{sst.needs.safety} "
                        f"S:{tst.needs.social}->{sst.needs.social}"
                    )
                if tst.short_goal != sst.short_goal:
                    changes.append(f"goal '{tst.short_goal}'->'{sst.short_goal}'")
                if changes:
                    state_diffs.append(f"{aid}: " + ", ".join(changes))

    merged_rels: dict[tuple[str, str], RelationEdgeDTO] = dict(tgt_rels)
    relation_diffs: list[str] = []
    if req.strategy == "prefer_source":
        for key, srel in sorted(src_rels.items()):
            trel = tgt_rels.get(key)
            merged_rels[key] = srel
            if trel is None:
                relation_diffs.append(
                    f"+ {key[0]}->{key[1]}: trust={srel.trust:+d}, aff={srel.affinity:+d}, tens={srel.tension}"
                )
            elif (
                trel.trust != srel.trust
                or trel.affinity != srel.affinity
                or trel.tension != srel.tension
                or trel.relation_tag != srel.relation_tag
            ):
                relation_diffs.append(
                    f"{key[0]}->{key[1]}: trust {trel.trust:+d}->{srel.trust:+d}, "
                    f"aff {trel.affinity:+d}->{srel.affinity:+d}, "
                    f"tens {trel.tension}->{srel.tension}, tag '{trel.relation_tag}'->'{srel.relation_tag}'"
                )

    can_exec = bool(state_diffs or relation_diffs or anchors_to_import)
    strategy_desc = {
        "prefer_source": f"menimpa state & relasi cabang '{tgt_br['name']}' dengan kondisi akhir '{src_br['name']}' + mengimpor jangkar baru",
        "prefer_target": f"mempertahankan state & relasi cabang '{tgt_br['name']}' dan hanya mengimpor jangkar unik dari '{src_br['name']}'",
        "combine_anchors_only": f"hanya menggabungkan Jangkar Kausal unik dari '{src_br['name']}' tanpa mengubah skor state/relasi",
    }[req.strategy]

    preview = MemoryImpactPreview(
        action="merge_branch",
        risk_level="danger" if (state_diffs or relation_diffs) else "warning",
        can_execute=can_exec,
        summary=(
            f"Merge cabang '{src_br['name']}' (S{src_head.turn_index:02d}) -> '{tgt_br['name']}' "
            f"(S{tgt_head.turn_index:02d}) dengan strategi '{req.strategy}'."
            if can_exec
            else f"Cabang '{src_br['name']}' tidak memiliki perbedaan state, relasi, maupun jangkar baru terhadap '{tgt_br['name']}'."
        ),
        warnings=[
            f"PERINGATAN ALTERASI CABANG: Operasi merge ini akan {strategy_desc}.",
            f"Alur kausal cabang tujuan '{tgt_br['name']}' akan BERUBAH sejak simpul komit [MERGE] baru. pastikan tidak ada kontradiksi plot antara kedua lini masa.",
            f"Simpul lama di '{tgt_br['name']}' dan cabang sumber '{src_br['name']}' TIDAK dihapus sehingga histori tetap bisa di-checkout.",
        ],
        consequences=[
            f"Simpul komit baru [MERGE] akan dibuat pada HEAD cabang '{tgt_br['name']}' (parent: {tgt_head_id}).",
            f"{len(state_diffs)} perubahan status aktor, {len(relation_diffs)} perubahan relasi asimetris, dan {len(anchors_to_import)} Jangkar Kausal baru akan diterapkan ke '{tgt_br['name']}'.",
            f"Cabang sumber '{src_br['name']}' tetap utuh dan tidak ikut berubah.",
        ],
        affected_branches=[tgt_br["name"], src_br["name"]],
        affected_node_ids=[tgt_head_id, src_head_id],
        affected_anchor_texts=[a.anchor_text for a in anchors_to_import],
        state_diffs=state_diffs,
        relation_diffs=relation_diffs,
        requires_confirmation=True,
    )

    if not req.confirm:
        return MemoryMutationResponse(executed=False, preview=preview)
    if not can_exec:
        raise DAGIntegrityError("Tidak ada perbedaan untuk di-merge antara kedua cabang.")

    nid = _new_id("nd")
    now = _utc_now_iso()
    next_turn_idx = tgt_head.turn_index + 1
    merged_arc = (
        f"[Hasil Merge '{src_br['name']}' -> '{tgt_br['name']}'] "
        f"{tgt_head.arc_summary} | Dari '{src_br['name']}': {src_head.arc_summary}"
    )[:400]
    merged_narrative = (
        f"[MERGE COMMIT] Cabang '{src_br['name']}' (S{src_head.turn_index:02d}) digabungkan ke "
        f"'{tgt_br['name']}' (strategi: {req.strategy}). "
        f"{len(anchors_to_import)} Jangkar Kausal, {len(state_diffs)} perubahan status, dan "
        f"{len(relation_diffs)} perubahan relasi diterapkan ke HEAD cabang '{tgt_br['name']}'."
    )

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO nodes (
                node_id, scenario_id, branch_id, parent_id, turn_index,
                user_action, narrative_text, arc_summary, ticking_clocks_json,
                sim_pulse_seed, raw_delta_json, prompt_tokens, completion_tokens,
                latency_ms, is_fallback, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?);
            """,
            (
                nid,
                req.scenario_id,
                req.target_branch_id,
                tgt_head_id,
                next_turn_idx,
                f"[MERGE] {src_br['name']} -> {tgt_br['name']} ({req.strategy})",
                merged_narrative,
                merged_arc,
                json.dumps(tgt_head.ticking_clocks, ensure_ascii=False),
                f"merge:{src_head_id}:{tgt_head_id}",
                json.dumps(
                    {
                        "type": "branch_merge",
                        "source_branch_id": req.source_branch_id,
                        "source_head_node_id": src_head_id,
                        "target_branch_id": req.target_branch_id,
                        "strategy": req.strategy,
                        "imported_anchors": [a.anchor_text for a in anchors_to_import],
                        "state_diffs": state_diffs,
                        "relation_diffs": relation_diffs,
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )

        for aid in sorted(merged_states.keys()):
            st = merged_states[aid]
            conn.execute(
                """
                INSERT INTO actor_states (node_id, actor_id, location, mood, needs_json, short_goal)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (nid, st.actor_id, st.location, st.mood, st.needs.model_dump_json(), st.short_goal),
            )

        for key in sorted(merged_rels.keys()):
            rel = merged_rels[key]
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

        for anc in anchors_to_import:
            copied = build_causal_anchor(
                scenario_id=req.scenario_id,
                origin_node_id=nid,
                anchor_text=anc.anchor_text,
                severity=anc.severity,
            )
            if copied is not None:
                conn.execute(
                    """
                    INSERT INTO causal_anchors (anchor_id, scenario_id, origin_node_id, anchor_text, severity, is_active)
                    VALUES (?, ?, ?, ?, ?, 1);
                    """,
                    (copied.anchor_id, req.scenario_id, nid, copied.anchor_text, copied.severity),
                )

        conn.execute(
            "UPDATE branches SET head_node_id = ? WHERE branch_id = ?;",
            (nid, req.target_branch_id),
        )

    graph = get_graph_payload(conn, req.scenario_id, head_node_id=nid)
    return MemoryMutationResponse(executed=True, preview=preview, result_node_id=nid, graph=graph)
