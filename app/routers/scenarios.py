"""Endpoint pengelolaan skenario/percakapan, graf Git-DAG, telemetri O(1), dan ekspor lokal."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import random
import re
import sqlite3
from typing import Any, Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import APIKeyHeader
from fastapi.responses import PlainTextResponse, Response

from app.db.connection import get_db, write_transaction
from app.engine.context_compiler import MAX_INPUT_TOKENS, project_chat_skill_input_tokens
from app.engine.dag_repo import (
    DAGIntegrityError,
    NotFoundError,
    create_scenario_with_root,
    get_graph_payload,
    get_lineage,
    get_scenario_row,
)
from app.engine.exporter import export_branch_markdown, export_scenario_json
from app.engine.seed_loader import ensure_default_seeds, list_scenarios
from app.engine.worldbuilder_ai import generate_worldbuilding_blueprint
from app.llm.client import BaseLLMClient, get_llm_client
from app.schemas import (
    ActorCoreDTO,
    BlueprintDraftResponse,
    BlueprintGenerateRequest,
    ActorNeedsDTO,
    ActorStateDTO,
    FolderCreateRequest,
    FolderDTO,
    FolderUpdateRequest,
    GraphPayload,
    MemoryImpactPreview,
    MemoryMutationResponse,
    NewActorInput,
    RelationEdgeDTO,
    ScenarioCloneRequest,
    ScenarioConfigDTO,
    ScenarioCreateRequest,
    ScenarioFolderAssignRequest,
    ScenarioSummaryDTO,
    ScenarioUpdateRequest,
)

router = APIRouter(prefix="/api/scenarios", tags=["scenarios"])
api_key_header = APIKeyHeader(name="X-LLM-API-Key", auto_error=False)
folders_router = APIRouter(prefix="/api/folders", tags=["folders"])

_DEFAULT_ACTORS_BY_SEGMENT: dict[str, list[dict[str, str]]] = {
    "umum": [
        {
            "name": "Raka",
            "role": "Rekan Diskusi",
            "core_identity": "Kritis, praktis, dan selalu mencari solusi paling masuk akal.",
            "voice_anchor": "Santai, lugas, dan langsung ke inti.",
            "location": "Ruang Pertemuan",
            "short_goal": "Memastikan keputusan tidak merugikan pihak mana pun",
        },
        {
            "name": "Nadia",
            "role": "Pihak Terkait",
            "core_identity": "Teliti memeriksa bukti dan berhati-hati terhadap janji lisan.",
            "voice_anchor": "Tenang, runtut, dan mengajukan pertanyaan tajam.",
            "location": "Ruang Pertemuan",
            "short_goal": "Mendapatkan kejelasan syarat secara tertulis",
        },
    ],
    "kebijakan": [
        {
            "name": "Bima",
            "role": "Perwakilan Masyarakat Terdampak",
            "core_identity": "Menyoroti dampak biaya dan keadilan akses sehari-hari.",
            "voice_anchor": "Berbasis fakta lapangan dan pengalaman langsung.",
            "location": "Ruang Forum Publik",
            "short_goal": "Memastikan masa transisi yang adil",
        },
        {
            "name": "Ibu Ratna",
            "role": "Koordinator Pelaksana Kebijakan",
            "core_identity": "Mengutamakan ketertiban implementasi dan keterukuran anggaran.",
            "voice_anchor": "Terstruktur, formal namun terbuka pada kompromi terukur.",
            "location": "Ruang Forum Publik",
            "short_goal": "Menjaga target kebijakan tetap berjalan tepat waktu",
        },
    ],
    "kreator": [
        {
            "name": "Arka",
            "role": "Tokoh Utama Pendamping",
            "core_identity": "Observatif, menyimpan rasa ingin tahu tinggi, namun berhati-hati membuka rahasia.",
            "voice_anchor": "Tenang, deskriptif, penuh pengamatan detail.",
            "location": "Titik Awal Kisah",
            "short_goal": "Mengungkap petunjuk pertama tanpa menarik perhatian lawan",
        },
        {
            "name": "Sera",
            "role": "Pihak yang Menyimpan Agenda",
            "core_identity": "Cerdik, memperhitungkan risiko, dan baru percaya setelah diuji.",
            "voice_anchor": "Singkat, tajam, terkadang menyiratkan makna ganda.",
            "location": "Titik Awal Kisah",
            "short_goal": "Mengamankan kepentingannya sebelum fajar",
        },
    ],
}


def _slugify_actor_id(name: str, used: set[str], fallback_idx: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24]
    if not slug:
        slug = f"aktor_{fallback_idx}"
    candidate = slug
    counter = 2
    while candidate in used:
        candidate = f"{slug}_{counter}"
        counter += 1
    used.add(candidate)
    return candidate


@router.get("", response_model=list[ScenarioSummaryDTO])
async def get_scenarios(conn: sqlite3.Connection = Depends(get_db)) -> list[ScenarioSummaryDTO]:
    """Daftar seluruh skenario (otomatis memuat 3 seed bawaan bila database masih kosong)."""
    items = list_scenarios(conn)
    if not items:
        ensure_default_seeds(conn)
        items = list_scenarios(conn)
    return items


@router.post("/generate-blueprint", response_model=BlueprintDraftResponse)
async def generate_scenario_blueprint(
    req: BlueprintGenerateRequest,
    api_key: str | None = Depends(api_key_header),
    llm_client: BaseLLMClient = Depends(get_llm_client),
) -> BlueprintDraftResponse:
    """Proses premis/draf bebas menjadi cetak biru worldbuilding untuk ditinjau & disetujui user."""
    return await generate_worldbuilding_blueprint(
        req=req,
        client=llm_client,
        api_key=api_key,
    )


@router.post("", response_model=GraphPayload, status_code=status.HTTP_201_CREATED)
async def create_scenario(
    req: ScenarioCreateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> GraphPayload:
    """Buat percakapan / skenario baru beserta cabang 'main' dan simpul akar S0."""
    scenario_id = f"scn_{uuid.uuid4().hex[:10]}"
    branch_id = f"br_{uuid.uuid4().hex[:10]}"
    root_node_id = f"nd_{uuid.uuid4().hex[:10]}"

    raw_actors = list(req.actors)
    if not raw_actors:
        raw_actors = [
            NewActorInput(**preset)
            for preset in _DEFAULT_ACTORS_BY_SEGMENT.get(req.segment, _DEFAULT_ACTORS_BY_SEGMENT["umum"])
        ]

    used_ids: set[str] = set()
    actor_cores: list[ActorCoreDTO] = []
    initial_states: list[ActorStateDTO] = []

    for idx, item in enumerate(raw_actors[:8], start=1):
        aid = (
            _slugify_actor_id(item.actor_id, used_ids, idx)
            if item.actor_id and item.actor_id.strip()
            else _slugify_actor_id(item.name, used_ids, idx)
        )
        actor_cores.append(
            ActorCoreDTO(
                actor_id=aid,
                scenario_id=scenario_id,
                name=item.name,
                role=item.role,
                core_identity=item.core_identity,
                voice_anchor=item.voice_anchor,
            )
        )
        initial_states.append(
            ActorStateDTO(
                node_id=root_node_id,
                actor_id=aid,
                location=item.location or "Lokasi Pembuka",
                mood=item.mood,
                needs=ActorNeedsDTO(
                    energy=item.energy,
                    safety=item.safety,
                    social=item.social,
                ),
                short_goal=item.short_goal or "Mencapai tujuan awal",
            )
        )

    valid_ids = [c.actor_id for c in actor_cores]
    valid_id_set = set(valid_ids)

    initial_relations: list[RelationEdgeDTO] = []
    seen_pairs: set[tuple[str, str]] = set()
    for rel in req.initial_relations:
        if (
            rel.source_actor_id in valid_id_set
            and rel.target_actor_id in valid_id_set
            and rel.source_actor_id != rel.target_actor_id
        ):
            pair = (rel.source_actor_id, rel.target_actor_id)
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                initial_relations.append(
                    RelationEdgeDTO(
                        node_id=root_node_id,
                        source_actor_id=rel.source_actor_id,
                        target_actor_id=rel.target_actor_id,
                        trust=rel.trust,
                        affinity=rel.affinity,
                        tension=rel.tension,
                        relation_tag=rel.relation_tag,
                    )
                )

    # Jika pengguna belum mengisi matriks relasi manual, inisialisasi pasangan berarah awal secara otomatis
    if not initial_relations and len(valid_ids) >= 2:
        for i, src_id in enumerate(valid_ids):
            for j, dst_id in enumerate(valid_ids):
                if i == j:
                    continue
                initial_relations.append(
                    RelationEdgeDTO(
                        node_id=root_node_id,
                        source_actor_id=src_id,
                        target_actor_id=dst_id,
                        trust=0,
                        affinity=0,
                        tension=1 if (i + j) % 2 == 1 else 0,
                        relation_tag="awal_interaksi",
                    )
                )

    default_rules = (
        f"Skenario segmen {req.segment}. Jaga konsistensi kausal, hormati Piagam Kedaulatan "
        "Pengguna, dan bangun dinamika antar-aktor secara realistis."
    )
    world_rules = req.world_rules or default_rules

    actor_names = ", ".join(f"{c.name} ({c.role})" for c in actor_cores)
    opening_narrative = req.opening_narrative or (
        f"{req.premise}\n\n"
        f"Para aktor yang terlibat pada titik awal ini adalah {actor_names}. "
        "Tentukan langkah pertama Anda atau pilih salah satu opsi di bawah untuk mulai menggerakkan alur."
    )

    cleaned_anchors: list[tuple[str, int]] = []
    for raw_anc in req.initial_anchors[:8]:
        txt = (raw_anc or "").strip()
        if txt:
            cleaned_anchors.append((txt, 3))
    if not cleaned_anchors:
        first_sentence = req.premise.split(".")[0].strip()
        if first_sentence:
            cleaned_anchors.append((first_sentence, 3))

    cleaned_clocks = {
        re.sub(r"\s+", "_", k.strip())[:40]: max(0, int(v))
        for k, v in req.ticking_clocks.items()
        if k and k.strip()
    }
    seed_val = int(req.rng_seed) if req.rng_seed is not None else random.SystemRandom().randint(100, 999999)

    try:
        graph = create_scenario_with_root(
            conn,
            scenario_id=scenario_id,
            branch_id=branch_id,
            root_node_id=root_node_id,
            title=req.title,
            segment=req.segment,
            premise=req.premise,
            world_rules=world_rules,
            actor_cores=actor_cores,
            initial_states=initial_states,
            initial_relations=initial_relations,
            opening_narrative=opening_narrative,
            opening_arc_summary=req.opening_arc_summary or req.premise[:280],
            initial_anchors=cleaned_anchors,
            ticking_clocks=cleaned_clocks,
            rng_seed=seed_val,
        )
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if req.folder_id:
        f_exists = conn.execute(
            "SELECT 1 FROM conversation_folders WHERE folder_id = ?;",
            (req.folder_id,),
        ).fetchone()
        if f_exists is not None:
            with write_transaction(conn):
                conn.execute(
                    "INSERT OR REPLACE INTO scenario_folders (scenario_id, folder_id) VALUES (?, ?);",
                    (scenario_id, req.folder_id),
                )
            graph = get_graph_payload(conn, scenario_id)

    return graph


@router.delete("/{scenario_id}", response_model=MemoryMutationResponse)
async def delete_custom_scenario(
    scenario_id: str,
    confirm: bool = Query(False),
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Hapus percakapan kustom dengan pratinjau bahaya wajib (melindungi 3 skenario seed bawaan)."""
    try:
        scn = get_scenario_row(conn, scenario_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    is_seed = scenario_id.startswith("seed_")
    branch_rows = conn.execute(
        "SELECT name FROM branches WHERE scenario_id = ? ORDER BY created_at ASC;",
        (scenario_id,),
    ).fetchall()
    node_rows = conn.execute(
        "SELECT node_id FROM nodes WHERE scenario_id = ? ORDER BY turn_index DESC;",
        (scenario_id,),
    ).fetchall()
    anc_rows = conn.execute(
        "SELECT anchor_text FROM causal_anchors WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchall()

    can_exec = not is_seed
    warnings = (
        ["DIBLOKIR: Skenario bawaan (seed) dilindungi agar demo dasar selalu tersedia."]
        if is_seed
        else [
            f"PERINGATAN PERMANEN: Menghapus percakapan '{scn['title']}' akan memusnahkan seluruh "
            f"{len(branch_rows)} cabang, {len(node_rows)} simpul, dan {len(anc_rows)} Jangkar Kausal di dalamnya.",
            "Tindakan ini tidak dapat di-undo. Ekspor JSON/Markdown terlebih dahulu jika masih diperlukan.",
        ]
    )

    preview = MemoryImpactPreview(
        action="delete_scenario",
        risk_level="danger",
        can_execute=can_exec,
        summary=(
            f"Hapus permanen percakapan '{scn['title']}'."
            if can_exec
            else f"Penghapusan skenario bawaan '{scn['title']}' diblokir."
        ),
        warnings=warnings,
        consequences=[]
        if is_seed
        else [
            f"Seluruh {len(node_rows)} simpul riwayat chat pada percakapan ini akan dihapus dari SQLite.",
            "Percakapan lain tidak terpengaruh.",
        ],
        affected_branches=[r["name"] for r in branch_rows],
        affected_node_ids=[r["node_id"] for r in node_rows],
        affected_anchor_texts=[r["anchor_text"] for r in anc_rows],
        requires_confirmation=True,
    )

    if not confirm:
        return MemoryMutationResponse(executed=False, preview=preview)
    if not can_exec:
        raise HTTPException(status_code=409, detail=" ".join(warnings))

    with write_transaction(conn):
        conn.execute("UPDATE branches SET head_node_id = NULL WHERE scenario_id = ?;", (scenario_id,))
        for r in node_rows:
            conn.execute("DELETE FROM nodes WHERE node_id = ?;", (r["node_id"],))
        conn.execute("DELETE FROM scenarios WHERE scenario_id = ?;", (scenario_id,))

    return MemoryMutationResponse(executed=True, preview=preview)


@router.post("/seed", response_model=list[ScenarioSummaryDTO])
async def seed_default_scenarios(
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ScenarioSummaryDTO]:
    """Muat ulang 3 skenario bawaan secara idempoten."""
    ensure_default_seeds(conn)
    return list_scenarios(conn)


@router.get("/{scenario_id}/graph", response_model=GraphPayload)
async def get_scenario_graph(
    scenario_id: str,
    head_node_id: str | None = Query(None),
    branch_id: str | None = Query(None),
    conn: sqlite3.Connection = Depends(get_db),
) -> GraphPayload:
    """Kembalikan payload lengkap Cockpit 3-Pane untuk skenario dan cabang/simpul fokus."""
    try:
        return get_graph_payload(
            conn,
            scenario_id,
            head_node_id=head_node_id,
            branch_id=branch_id,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{scenario_id}/telemetry")
async def get_scenario_telemetry(
    scenario_id: str,
    head_node_id: str | None = Query(None),
    ceiling_tokens: int | None = Query(None, ge=0, le=32768),
    warning_threshold_pct: int = Query(85, ge=0, le=99),
    threshold_enabled: bool = Query(True),
    enforce_token_limit: bool = Query(True),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Data deret token per giliran untuk grafik Plotly (Whenyhh.ai O(1) vs Chat-Skill O(N^2))."""
    try:
        payload = get_graph_payload(conn, scenario_id, head_node_id=head_node_id)
        lineage = get_lineage(conn, payload.head_node_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    turns: list[int] = []
    whenyhh_input_tokens: list[int] = []
    whenyhh_completion_tokens: list[int] = []
    chat_skill_standard_tokens: list[int] = []
    chat_skill_low_tokens: list[int] = []
    latencies_ms: list[int] = []

    for node in lineage:
        if node.turn_index == 0:
            continue
        turns.append(node.turn_index)
        whenyhh_input_tokens.append(node.prompt_tokens)
        whenyhh_completion_tokens.append(node.completion_tokens)
        chat_skill_standard_tokens.append(project_chat_skill_input_tokens(node.turn_index, "standard"))
        chat_skill_low_tokens.append(project_chat_skill_input_tokens(node.turn_index, "low"))
        latencies_ms.append(node.latency_ms)

    return {
        "scenario_id": scenario_id,
        "head_node_id": payload.head_node_id,
        "ceiling_tokens": 0 if not enforce_token_limit else int(ceiling_tokens or MAX_INPUT_TOKENS),
        "enforce_token_limit": bool(enforce_token_limit),
        "threshold_enabled": bool(enforce_token_limit and threshold_enabled and warning_threshold_pct > 0),
        "warning_threshold_pct": int(warning_threshold_pct) if (enforce_token_limit and threshold_enabled) else 0,
        "warning_threshold_tokens": (
            int(int(ceiling_tokens or MAX_INPUT_TOKENS) * int(warning_threshold_pct) / 100)
            if (enforce_token_limit and threshold_enabled and warning_threshold_pct > 0)
            else 0
        ),
        "turns": turns,
        "whenyhh_input_tokens": whenyhh_input_tokens,
        "whenyhh_completion_tokens": whenyhh_completion_tokens,
        "chat_skill_standard_tokens": chat_skill_standard_tokens,
        "chat_skill_low_tokens": chat_skill_low_tokens,
        "latencies_ms": latencies_ms,
    }


@router.get("/{scenario_id}/export")
async def export_scenario(
    scenario_id: str,
    format: Literal["json", "md"] = Query("json"),
    head_node_id: str | None = Query(None),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    """Unduh ekspor lokal dalam format JSON (DAG utuh) atau Markdown (transkrip cabang aktif)."""
    try:
        if format == "md":
            md_text = export_branch_markdown(conn, scenario_id, head_node_id=head_node_id)
            return PlainTextResponse(
                content=md_text,
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{scenario_id}.md"'},
            )
        data = export_scenario_json(conn, scenario_id, head_node_id=head_node_id)
        return Response(
            content=json.dumps(data, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{scenario_id}.json"'},
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
@router.patch("/{scenario_id}/folder", response_model=ScenarioSummaryDTO)
async def assign_scenario_folder(
    scenario_id: str,
    req: ScenarioFolderAssignRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> ScenarioSummaryDTO:
    """Masukkan atau keluarkan percakapan dari folder tertentu."""
    try:
        scn = get_scenario_row(conn, scenario_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    target_folder = req.folder_id.strip() if req.folder_id else None
    if target_folder:
        f_row = conn.execute(
            "SELECT 1 FROM conversation_folders WHERE folder_id = ?;",
            (target_folder,),
        ).fetchone()
        if f_row is None:
            raise HTTPException(status_code=404, detail=f"Folder '{target_folder}' tidak ditemukan.")

    with write_transaction(conn):
        if target_folder:
            conn.execute(
                "INSERT OR REPLACE INTO scenario_folders (scenario_id, folder_id) VALUES (?, ?);",
                (scenario_id, target_folder),
            )
        else:
            conn.execute(
                "DELETE FROM scenario_folders WHERE scenario_id = ?;",
                (scenario_id,),
            )

    return ScenarioSummaryDTO(
        scenario_id=scn["scenario_id"],
        title=scn["title"],
        segment=scn["segment"],
        premise=scn["premise"],
        created_at=scn["created_at"],
        folder_id=target_folder,
    )


def _row_to_folder_dto(row: sqlite3.Row) -> FolderDTO:
    return FolderDTO(
        folder_id=row["folder_id"],
        name=row["name"],
        color=row["color"],
        is_collapsed=bool(row["is_collapsed"]),
        sort_order=int(row["sort_order"]),
        created_at=row["created_at"],
    )


@folders_router.get("", response_model=list[FolderDTO])
async def list_folders(conn: sqlite3.Connection = Depends(get_db)) -> list[FolderDTO]:
    """Daftar seluruh folder percakapan yang tersimpan."""
    rows = conn.execute(
        """
        SELECT folder_id, name, color, is_collapsed, sort_order, created_at
        FROM conversation_folders
        ORDER BY sort_order ASC, created_at ASC, name ASC;
        """
    ).fetchall()
    return [_row_to_folder_dto(r) for r in rows]


@folders_router.post("", response_model=FolderDTO, status_code=status.HTTP_201_CREATED)
async def create_folder(
    req: FolderCreateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> FolderDTO:
    """Buat folder baru untuk mengelompokkan tab percakapan."""
    dup = conn.execute(
        "SELECT 1 FROM conversation_folders WHERE LOWER(name) = LOWER(?);",
        (req.name,),
    ).fetchone()
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"Folder bernama '{req.name}' sudah ada.")

    folder_id = f"fld_{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    max_order_row = conn.execute(
        "SELECT COALESCE(MAX(sort_order), -1) AS m FROM conversation_folders;"
    ).fetchone()
    next_order = int(max_order_row["m"]) + 1 if max_order_row is not None else 0

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO conversation_folders (folder_id, name, color, is_collapsed, sort_order, created_at)
            VALUES (?, ?, ?, 0, ?, ?);
            """,
            (folder_id, req.name, req.color, next_order, now),
        )

    row = conn.execute(
        "SELECT * FROM conversation_folders WHERE folder_id = ?;",
        (folder_id,),
    ).fetchone()
    assert row is not None
    return _row_to_folder_dto(row)


@folders_router.patch("/{folder_id}", response_model=FolderDTO)
async def update_folder(
    folder_id: str,
    req: FolderUpdateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> FolderDTO:
    """Perbarui nama, warna, atau status buka/tutup folder."""
    row = conn.execute(
        "SELECT * FROM conversation_folders WHERE folder_id = ?;",
        (folder_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Folder '{folder_id}' tidak ditemukan.")

    new_name = req.name if req.name is not None else row["name"]
    new_color = req.color if req.color is not None else row["color"]
    new_collapsed = (1 if req.is_collapsed else 0) if req.is_collapsed is not None else int(row["is_collapsed"])

    if new_name.lower() != row["name"].lower():
        dup = conn.execute(
            "SELECT 1 FROM conversation_folders WHERE LOWER(name) = LOWER(?) AND folder_id != ?;",
            (new_name, folder_id),
        ).fetchone()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"Folder bernama '{new_name}' sudah ada.")

    with write_transaction(conn):
        conn.execute(
            """
            UPDATE conversation_folders
            SET name = ?, color = ?, is_collapsed = ?
            WHERE folder_id = ?;
            """,
            (new_name, new_color, new_collapsed, folder_id),
        )

    updated = conn.execute(
        "SELECT * FROM conversation_folders WHERE folder_id = ?;",
        (folder_id,),
    ).fetchone()
    assert updated is not None
    return _row_to_folder_dto(updated)


@folders_router.delete("/{folder_id}")
async def delete_folder(
    folder_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Hapus folder tanpa menghapus percakapan di dalamnya (otomatis pindah ke Tanpa Folder)."""
    row = conn.execute(
        "SELECT * FROM conversation_folders WHERE folder_id = ?;",
        (folder_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Folder '{folder_id}' tidak ditemukan.")

    with write_transaction(conn):
        conn.execute("DELETE FROM conversation_folders WHERE folder_id = ?;", (folder_id,))

    return {"deleted": True, "folder_id": folder_id, "name": row["name"]}
@router.get("/{scenario_id}/config", response_model=ScenarioConfigDTO)
async def get_scenario_config(
    scenario_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> ScenarioConfigDTO:
    """Ambil detail konfigurasi lengkap skenario untuk menu Cek Config."""
    try:
        scn = get_scenario_row(conn, scenario_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    sf_row = conn.execute(
        "SELECT folder_id FROM scenario_folders WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchone()
    b_cnt = conn.execute("SELECT COUNT(*) FROM branches WHERE scenario_id = ?;", (scenario_id,)).fetchone()[0]
    n_cnt = conn.execute("SELECT COUNT(*) FROM nodes WHERE scenario_id = ?;", (scenario_id,)).fetchone()[0]
    a_cnt = conn.execute("SELECT COUNT(*) FROM actor_cores WHERE scenario_id = ?;", (scenario_id,)).fetchone()[0]
    anc_cnt = conn.execute(
        "SELECT COUNT(*) FROM causal_anchors WHERE scenario_id = ? AND is_active = 1;",
        (scenario_id,),
    ).fetchone()[0]

    return ScenarioConfigDTO(
        scenario_id=scn["scenario_id"],
        title=scn["title"],
        segment=scn["segment"],
        premise=scn["premise"],
        world_rules=scn["world_rules"],
        rng_seed=int(scn["rng_seed"]),
        folder_id=sf_row["folder_id"] if sf_row is not None else None,
        branches_count=int(b_cnt),
        nodes_count=int(n_cnt),
        actors_count=int(a_cnt),
        anchors_count=int(anc_cnt),
        created_at=scn["created_at"],
    )


@router.patch("/{scenario_id}", response_model=ScenarioSummaryDTO)
async def update_scenario_metadata(
    scenario_id: str,
    req: ScenarioUpdateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> ScenarioSummaryDTO:
    """Ubah nama (rename), kategori, premis, atau aturan dunia percakapan."""
    try:
        scn = get_scenario_row(conn, scenario_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    new_title = req.title if req.title is not None else scn["title"]
    new_seg = req.segment if req.segment is not None else scn["segment"]
    new_premise = req.premise if req.premise is not None else scn["premise"]
    new_rules = req.world_rules if req.world_rules is not None else scn["world_rules"]

    with write_transaction(conn):
        conn.execute(
            """
            UPDATE scenarios
            SET title = ?, segment = ?, premise = ?, world_rules = ?
            WHERE scenario_id = ?;
            """,
            (new_title, new_seg, new_premise, new_rules, scenario_id),
        )

    sf_row = conn.execute(
        "SELECT folder_id FROM scenario_folders WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchone()
    return ScenarioSummaryDTO(
        scenario_id=scenario_id,
        title=new_title,
        segment=new_seg,
        premise=new_premise,
        created_at=scn["created_at"],
        folder_id=sf_row["folder_id"] if sf_row is not None else None,
    )


@router.post("/{scenario_id}/clone", response_model=GraphPayload, status_code=status.HTTP_201_CREATED)
async def clone_scenario(
    scenario_id: str,
    req: ScenarioCloneRequest | None = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> GraphPayload:
    """Duplikasi (clone) penuh percakapan beserta seluruh aktor, cabang, simpul DAG, state, relasi, dan jangkar."""
    try:
        src_scn = get_scenario_row(conn, scenario_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    body = req or ScenarioCloneRequest()
    new_sid = f"scn_{uuid.uuid4().hex[:10]}"
    new_title = body.title or f"{src_scn['title']} (Salinan)"[:120]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    src_sf = conn.execute(
        "SELECT folder_id FROM scenario_folders WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchone()
    target_folder_id = body.folder_id if body.folder_id is not None else (src_sf["folder_id"] if src_sf else None)

    src_actors = conn.execute(
        "SELECT * FROM actor_cores WHERE scenario_id = ? ORDER BY actor_id ASC;",
        (scenario_id,),
    ).fetchall()
    src_branches = conn.execute(
        "SELECT * FROM branches WHERE scenario_id = ? ORDER BY created_at ASC, branch_id ASC;",
        (scenario_id,),
    ).fetchall()
    src_nodes = conn.execute(
        "SELECT * FROM nodes WHERE scenario_id = ? ORDER BY turn_index ASC, created_at ASC, node_id ASC;",
        (scenario_id,),
    ).fetchall()
    src_states = conn.execute(
        """
        SELECT s.* FROM actor_states s
        JOIN nodes n ON s.node_id = n.node_id
        WHERE n.scenario_id = ?;
        """,
        (scenario_id,),
    ).fetchall()
    src_rels = conn.execute(
        """
        SELECT r.* FROM relation_edges r
        JOIN nodes n ON r.node_id = n.node_id
        WHERE n.scenario_id = ?;
        """,
        (scenario_id,),
    ).fetchall()
    src_anchors = conn.execute(
        "SELECT * FROM causal_anchors WHERE scenario_id = ?;",
        (scenario_id,),
    ).fetchall()

    # Bangun peta ID lama -> ID baru agar bebas tabrakan PK dan menjaga seluruh integritas FK
    actor_map = {a["actor_id"]: f"{a['actor_id'][:18]}_{uuid.uuid4().hex[:6]}" for a in src_actors}
    branch_map = {b["branch_id"]: f"br_{uuid.uuid4().hex[:10]}" for b in src_branches}
    node_map = {n["node_id"]: f"nd_{uuid.uuid4().hex[:10]}" for n in src_nodes}

    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO scenarios (scenario_id, title, segment, premise, world_rules, rng_seed, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                new_sid,
                new_title,
                src_scn["segment"],
                src_scn["premise"],
                src_scn["world_rules"],
                int(src_scn["rng_seed"]),
                now,
            ),
        )

        for a in src_actors:
            conn.execute(
                """
                INSERT INTO actor_cores (actor_id, scenario_id, name, role, core_identity, voice_anchor)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (actor_map[a["actor_id"]], new_sid, a["name"], a["role"], a["core_identity"], a["voice_anchor"]),
            )

        # Insert branches dulu tanpa head_node_id, lalu isi setelah nodes masuk
        for b in src_branches:
            conn.execute(
                """
                INSERT INTO branches (branch_id, scenario_id, name, head_node_id, parent_branch_id, forked_from_node_id, created_at)
                VALUES (?, ?, ?, NULL, ?, NULL, ?);
                """,
                (
                    branch_map[b["branch_id"]],
                    new_sid,
                    b["name"],
                    branch_map.get(b["parent_branch_id"]) if b["parent_branch_id"] else None,
                    b["created_at"],
                ),
            )

        for n in src_nodes:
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
                    node_map[n["node_id"]],
                    new_sid,
                    branch_map[n["branch_id"]],
                    node_map.get(n["parent_id"]) if n["parent_id"] else None,
                    int(n["turn_index"]),
                    n["user_action"],
                    n["narrative_text"],
                    n["arc_summary"],
                    n["ticking_clocks_json"],
                    n["sim_pulse_seed"],
                    n["raw_delta_json"],
                    int(n["prompt_tokens"]),
                    int(n["completion_tokens"]),
                    int(n["latency_ms"]),
                    int(n["is_fallback"]),
                    n["created_at"],
                ),
            )

        for b in src_branches:
            conn.execute(
                """
                UPDATE branches
                SET head_node_id = ?, forked_from_node_id = ?
                WHERE branch_id = ?;
                """,
                (
                    node_map.get(b["head_node_id"]) if b["head_node_id"] else None,
                    node_map.get(b["forked_from_node_id"]) if b["forked_from_node_id"] else None,
                    branch_map[b["branch_id"]],
                ),
            )

        for st in src_states:
            conn.execute(
                """
                INSERT INTO actor_states (node_id, actor_id, location, mood, needs_json, short_goal)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    node_map[st["node_id"]],
                    actor_map[st["actor_id"]],
                    st["location"],
                    int(st["mood"]),
                    st["needs_json"],
                    st["short_goal"],
                ),
            )

        for rel in src_rels:
            conn.execute(
                """
                INSERT INTO relation_edges (
                    node_id, source_actor_id, target_actor_id,
                    trust, affinity, tension, relation_tag
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    node_map[rel["node_id"]],
                    actor_map[rel["source_actor_id"]],
                    actor_map[rel["target_actor_id"]],
                    int(rel["trust"]),
                    int(rel["affinity"]),
                    int(rel["tension"]),
                    rel["relation_tag"],
                ),
            )

        for anc in src_anchors:
            conn.execute(
                """
                INSERT INTO causal_anchors (anchor_id, scenario_id, origin_node_id, anchor_text, severity, is_active)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    f"anc_{uuid.uuid4().hex[:10]}",
                    new_sid,
                    node_map[anc["origin_node_id"]],
                    anc["anchor_text"],
                    int(anc["severity"]),
                    int(anc["is_active"]),
                ),
            )

        if target_folder_id:
            f_ok = conn.execute(
                "SELECT 1 FROM conversation_folders WHERE folder_id = ?;",
                (target_folder_id,),
            ).fetchone()
            if f_ok is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO scenario_folders (scenario_id, folder_id) VALUES (?, ?);",
                    (new_sid, target_folder_id),
                )

    return get_graph_payload(conn, new_sid)
