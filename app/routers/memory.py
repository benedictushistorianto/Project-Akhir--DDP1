"""Endpoint REST Memory Editor & Operasi Git Cabang (Dry-Run Preview + Explicit Confirm)."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db.connection import get_db
from app.engine.dag_repo import DAGIntegrityError, NotFoundError
from app.engine.memory_editor import (
    create_manual_anchor,
    delete_branch_with_preview,
    delete_causal_anchor,
    edit_actor_core,
    merge_branch_with_preview,
    override_branch_memory_state,
    update_causal_anchor,
)
from app.schemas import (
    ActorCoreEditRequest,
    AnchorCreateRequest,
    AnchorUpdateRequest,
    BranchDeleteRequest,
    BranchMergeRequest,
    ManualStateOverrideRequest,
    MemoryMutationResponse,
)

router = APIRouter(tags=["memory_editor_and_git_ops"])


@router.patch(
    "/api/memory/scenarios/{scenario_id}/actors/{actor_id}",
    response_model=MemoryMutationResponse,
)
async def patch_actor_core(
    scenario_id: str,
    actor_id: str,
    req: ActorCoreEditRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau (confirm=false) atau eksekusi (confirm=true) suntingan Core aktor."""
    try:
        return edit_actor_core(conn, scenario_id=scenario_id, actor_id=actor_id, req=req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/api/memory/anchors", response_model=MemoryMutationResponse)
async def post_manual_anchor(
    req: AnchorCreateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau atau tambahkan Jangkar Kausal manual (default severity=3 Pinned Canon)."""
    try:
        return create_manual_anchor(conn, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch(
    "/api/memory/scenarios/{scenario_id}/anchors/{anchor_id}",
    response_model=MemoryMutationResponse,
)
async def patch_causal_anchor(
    scenario_id: str,
    anchor_id: str,
    req: AnchorUpdateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau atau sunting teks/prioritas/status aktif Jangkar Kausal."""
    try:
        return update_causal_anchor(conn, scenario_id=scenario_id, anchor_id=anchor_id, req=req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.delete(
    "/api/memory/scenarios/{scenario_id}/anchors/{anchor_id}",
    response_model=MemoryMutationResponse,
)
async def remove_causal_anchor(
    scenario_id: str,
    anchor_id: str,
    confirm: bool = Query(False),
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau bahaya (confirm=false) atau hapus permanen Jangkar Kausal (confirm=true)."""
    try:
        return delete_causal_anchor(conn, scenario_id=scenario_id, anchor_id=anchor_id, confirm=confirm)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/api/memory/state-override", response_model=MemoryMutationResponse)
async def post_state_override(
    req: ManualStateOverrideRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau diff atau komit suntingan state/relasi/clocks manual sebagai simpul baru."""
    try:
        return override_branch_memory_state(conn, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/branches/delete", response_model=MemoryMutationResponse)
async def post_delete_branch(
    req: BranchDeleteRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau bahaya (confirm=false) atau hapus permanen cabang daun (confirm=true)."""
    try:
        return delete_branch_with_preview(conn, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/api/branches/merge", response_model=MemoryMutationResponse)
async def post_merge_branch(
    req: BranchMergeRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryMutationResponse:
    """Pratinjau diff merge (confirm=false) atau buat komit [MERGE] pada cabang tujuan (confirm=true)."""
    try:
        return merge_branch_with_preview(conn, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
