"""Endpoint eksekusi giliran O(1), streaming verbose SSE, percabangan Git-DAG (fork), dan checkout."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from typing import Any, AsyncIterator

logger = logging.getLogger("uvicorn.error")

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import APIKeyHeader

from app.db.connection import DEFAULT_DB_PATH, get_connection, get_db, write_transaction
from app.engine.context_compiler import MAX_INPUT_TOKENS, compile_turn_context
from app.engine.dag_repo import (
    DAGIntegrityError,
    NotFoundError,
    checkout_node,
    commit_turn,
    fork_branch,
    get_actor_cores,
    get_lineage,
    get_lineage_anchors,
    get_node,
    get_node_relations,
    get_node_states,
    get_scenario_row,
)
from app.engine.ooc_and_commands import execute_ooc_query
from app.engine.sim_pulse import SimPulseResult, generate_sim_pulse
from app.engine.state_mutator import advance_ticking_clocks
from app.llm.client import BaseLLMClient, get_llm_client, normalize_base_url
from app.llm.resilience import ResilientTurnOutput, execute_turn_with_resilience
from app.schemas import (
    BranchDTO,
    BranchRenameRequest,
    CheckoutRequest,
    ForkRequest,
    GraphPayload,
    OOCQueryRequest,
    OOCQueryResponse,
    TurnExecutionResult,
    TurnRequest,
    VerboseStepDTO,
    VerboseTraceDTO,
)

router = APIRouter(tags=["turns_and_branches"])
api_key_header = APIKeyHeader(name="X-LLM-API-Key", auto_error=False)


def _prepare_turn_pipeline(
    conn: sqlite3.Connection,
    req: TurnRequest,
) -> tuple[Any, Any, SimPulseResult, Any, int]:
    """Validasi target DAG, bangkitkan Sim Pulse, dan kompilasi konteks O(1)."""
    t0 = time.perf_counter()
    scn_row = get_scenario_row(conn, req.scenario_id)
    parent_node = get_node(conn, req.parent_node_id)
    if parent_node.scenario_id != req.scenario_id:
        raise DAGIntegrityError(
            f"Simpul induk '{req.parent_node_id}' bukan milik skenario '{req.scenario_id}'."
        )
    branch_row = conn.execute(
        "SELECT scenario_id FROM branches WHERE branch_id = ?;",
        (req.branch_id,),
    ).fetchone()
    if branch_row is None:
        raise NotFoundError(f"Cabang '{req.branch_id}' tidak ditemukan.")
    if branch_row["scenario_id"] != req.scenario_id:
        raise DAGIntegrityError(
            f"Cabang '{req.branch_id}' bukan milik skenario '{req.scenario_id}'."
        )

    cores = get_actor_cores(conn, req.scenario_id)
    lineage = get_lineage(conn, req.parent_node_id)
    parent_states = get_node_states(conn, req.parent_node_id)
    parent_relations = get_node_relations(conn, req.parent_node_id)
    lineage_anchors = get_lineage_anchors(conn, req.parent_node_id, active_only=True)

    next_turn_index = parent_node.turn_index + 1
    effective_sim = bool(req.sim_enabled and req.play_mode != "tutor" and not req.sim_hold_once)
    if effective_sim:
        pulse = generate_sim_pulse(
            rng_seed=int(scn_row["rng_seed"]),
            parent_node_id=req.parent_node_id,
            turn_index=next_turn_index,
            actor_states=parent_states,
            relation_edges=parent_relations,
            ticking_clocks=parent_node.ticking_clocks,
            intensity=req.sim_intensity,
        )
        if req.sim_force_twist:
            pulse = SimPulseResult(
                seed_key=pulse.seed_key + ":twist",
                directive=pulse.directive + " [TWIST DIMINTA PENGGUNA]: Hadirkan satu titik balik kausal yang adil dan menyisakan celah reaksi.",
                clock_decrements=pulse.clock_decrements,
                pressure_level="kritis",
            )
    else:
        pulse = SimPulseResult(
            seed_key=f"{int(scn_row['rng_seed'])}:{req.parent_node_id}:{next_turn_index}:sim_off",
            directive=(
                "[Sim OFF | mode=tutor] Lapisan Sim dinonaktifkan agar penilaian Sokratik fokus."
                if req.play_mode == "tutor"
                else "[Sim OFF] Lapisan Sim mati; dunia bereaksi murni mengikuti aksi pengguna."
            ),
            clock_decrements={},
            pressure_level="tenang",
        )

    compiled = compile_turn_context(
        world_rules=scn_row["world_rules"],
        premise=scn_row["premise"],
        play_mode=req.play_mode,
        pov=req.pov,
        pace=req.pace,
        response_length=req.response_length,
        language=req.language,
        boundaries=req.boundaries,
        effort=req.effort,
        actor_cores=cores,
        actor_states=parent_states,
        relation_edges=parent_relations,
        lineage_anchors=lineage_anchors,
        lineage_nodes=lineage,
        sim_pulse=pulse,
        ticking_clocks=parent_node.ticking_clocks,
        user_action=req.user_action,
        max_input_tokens=req.llm_config.max_input_tokens,
        sliding_window_turns=req.llm_config.sliding_window_turns,
        max_anchors=req.llm_config.max_anchors,
        enforce_limit=req.llm_config.enforce_token_limit,
        rp_id=req.rp_id,
        pov_char_id=req.pov_char_id,
        needs_enabled=req.needs_enabled,
        rel_axes=req.rel_axes,
        gloss_mode=req.gloss_mode,
    )
    compile_ms = int((time.perf_counter() - t0) * 1000)
    return scn_row, parent_node, pulse, compiled, compile_ms


def _commit_and_attach_trace(
    conn: sqlite3.Connection,
    *,
    req: TurnRequest,
    parent_node: Any,
    pulse: SimPulseResult,
    compiled: Any,
    compile_ms: int,
    resilient: ResilientTurnOutput,
) -> TurnExecutionResult:
    """Komit hasil giliran ke Git-DAG SQLite dan susun VerboseTraceDTO lengkap."""
    t_commit = time.perf_counter()
    next_clocks = (
        parent_node.ticking_clocks
        if resilient.is_fallback
        else advance_ticking_clocks(parent_node.ticking_clocks, pulse.clock_decrements)
    )
    result = commit_turn(
        conn,
        scenario_id=req.scenario_id,
        branch_id=req.branch_id,
        parent_node_id=req.parent_node_id,
        user_action=req.user_action,
        turn_response=resilient.turn_response,
        ticking_clocks=next_clocks,
        sim_pulse_seed=pulse.seed_key,
        prompt_tokens=compiled.total_input_tokens,
        completion_tokens=resilient.completion_tokens,
        latency_ms=resilient.latency_ms,
        is_fallback=resilient.is_fallback,
        fallback_notice=resilient.fallback_notice,
    )
    commit_ms = int((time.perf_counter() - t_commit) * 1000)

    limit_enforced = bool(req.llm_config.enforce_token_limit)
    eff_ceiling = req.llm_config.max_input_tokens if limit_enforced else 0
    thresh_on = bool(
        limit_enforced
        and req.llm_config.token_threshold_enabled
        and req.llm_config.token_warning_threshold_pct > 0
    )
    warn_thresh = int(eff_ceiling * req.llm_config.token_warning_threshold_pct / 100) if thresh_on else 0
    thresh_hit = bool(thresh_on and warn_thresh > 0 and compiled.total_input_tokens >= warn_thresh)

    tok_desc = (
        f"{compiled.total_input_tokens}/{eff_ceiling} tok "
        f"(threshold {req.llm_config.token_warning_threshold_pct}% = {warn_thresh} tok"
        if thresh_on
        else (
            f"{compiled.total_input_tokens}/{eff_ceiling} tok (threshold mati"
            if limit_enforced
            else f"{compiled.total_input_tokens} tok (mode bebas lokal, batas & threshold mati"
        )
    )

    all_steps: list[VerboseStepDTO] = [
        VerboseStepDTO(
            step="context_compile",
            label="Dynamic Context Compiler O(1)",
            status="warn" if thresh_hit else "ok",
            duration_ms=compile_ms,
            detail=(
                f"{tok_desc}; "
                f"statis {compiled.static_tokens} + dinamis {compiled.dynamic_tokens}), "
                f"{compiled.anchors_included} jangkar ({compiled.pinned_anchors_included} pinned), "
                f"{compiled.recalled_snippets_included} recall arsip, Sim={pulse.pressure_level}"
            ),
        ),
        *list(resilient.steps),
        VerboseStepDTO(
            step="commit_dag",
            label="Komit Imutabel Git-DAG SQLite",
            status="ok",
            duration_ms=commit_ms,
            detail=f"Simpul S{result.node.turn_index:02d} ({result.node.node_id[:12]}) tersimpan atomik",
        ),
    ]

    trace = VerboseTraceDTO(
        provider=req.llm_config.provider,
        model=req.llm_config.model,
        base_url=normalize_base_url(req.llm_config.base_url, req.llm_config.provider),
        response_format_mode=resilient.used_response_format,
        static_tokens=compiled.static_tokens,
        dynamic_tokens=compiled.dynamic_tokens,
        total_input_tokens=compiled.total_input_tokens,
        input_ceiling=eff_ceiling,
        warning_threshold_tokens=warn_thresh,
        threshold_enabled=thresh_on,
        token_limit_enforced=limit_enforced,
        threshold_exceeded=thresh_hit,
        static_prefix_hash=compiled.static_prefix_hash[:12],
        anchors_included=compiled.anchors_included,
        pinned_anchors_included=compiled.pinned_anchors_included,
        recalled_snippets_included=compiled.recalled_snippets_included,
        sim_pulse_level=pulse.pressure_level,
        reasoning_tokens=resilient.reasoning_tokens,
        output_tokens=resilient.completion_tokens,
        tokens_per_sec=resilient.tokens_per_sec,
        ttft_ms=resilient.ttft_ms,
        total_latency_ms=compile_ms + resilient.latency_ms + commit_ms,
        attempts=resilient.attempts,
        repaired_layer2=resilient.repaired_layer2,
        is_fallback=resilient.is_fallback,
        reasoning_excerpt=resilient.reasoning_excerpt,
        steps=all_steps,
    )
    return result.model_copy(update={"verbose_trace": trace})


@router.post("/api/turns/ooc", response_model=OOCQueryResponse)
async def execute_ooc_endpoint(
    req: OOCQueryRequest,
    api_key: str | None = Depends(api_key_header),
    conn: sqlite3.Connection = Depends(get_db),
    llm_client: BaseLLMClient = Depends(get_llm_client),
) -> OOCQueryResponse:
    """Saluran OOC {str} & injeksi data Pythonic di luar cerita (tidak memajukan adegan)."""
    try:
        return await execute_ooc_query(
            conn=conn,
            req=req,
            client=llm_client,
            api_key=api_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/turns", response_model=TurnExecutionResult)
async def execute_turn(
    req: TurnRequest,
    api_key: str | None = Depends(api_key_header),
    conn: sqlite3.Connection = Depends(get_db),
    llm_client: BaseLLMClient = Depends(get_llm_client),
) -> TurnExecutionResult:
    """Jalankan satu giliran simulasi: Compiler O(1) -> LLM Resilience -> Mutator -> Commit DAG."""
    try:
        _scn_row, parent_node, pulse, compiled, compile_ms = _prepare_turn_pipeline(conn, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    resilient = await execute_turn_with_resilience(
        client=llm_client,
        messages=compiled.messages,
        config=req.llm_config,
        api_key=api_key,
        previous_arc_summary=parent_node.arc_summary,
    )
    return _commit_and_attach_trace(
        conn,
        req=req,
        parent_node=parent_node,
        pulse=pulse,
        compiled=compiled,
        compile_ms=compile_ms,
        resilient=resilient,
    )


def _sse_frame(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/api/turns/stream")
async def execute_turn_stream(
    req: TurnRequest,
    http_request: Request,
    api_key: str | None = Depends(api_key_header),
    conn: sqlite3.Connection = Depends(get_db),
    llm_client: BaseLLMClient = Depends(get_llm_client),
) -> StreamingResponse:
    """Streaming SSE real-time dengan jejak verbose lengkap + heartbeat 1,5 detik anti-putus."""
    try:
        _scn_row, parent_node, pulse, compiled, compile_ms = _prepare_turn_pipeline(conn, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
    started_global = time.perf_counter()

    async def _worker() -> None:
        try:
            await queue.put(
                (
                    "stage",
                    {
                        "stage": "context_compile",
                        "duration_ms": compile_ms,
                        "static_tokens": compiled.static_tokens,
                        "dynamic_tokens": compiled.dynamic_tokens,
                        "total_input_tokens": compiled.total_input_tokens,
                        "input_ceiling": req.llm_config.max_input_tokens if req.llm_config.enforce_token_limit else 0,
                        "threshold_enabled": bool(
                            req.llm_config.enforce_token_limit
                            and req.llm_config.token_threshold_enabled
                            and req.llm_config.token_warning_threshold_pct > 0
                        ),
                        "warning_threshold_tokens": (
                            int(req.llm_config.max_input_tokens * req.llm_config.token_warning_threshold_pct / 100)
                            if (req.llm_config.enforce_token_limit and req.llm_config.token_threshold_enabled and req.llm_config.token_warning_threshold_pct > 0)
                            else 0
                        ),
                        "threshold_exceeded": (
                            compiled.total_input_tokens >= int(req.llm_config.max_input_tokens * req.llm_config.token_warning_threshold_pct / 100)
                            if (req.llm_config.enforce_token_limit and req.llm_config.token_threshold_enabled and req.llm_config.token_warning_threshold_pct > 0)
                            else False
                        ),
                        "static_prefix_hash": compiled.static_prefix_hash[:12],
                        "anchors_included": compiled.anchors_included,
                        "pinned_anchors_included": compiled.pinned_anchors_included,
                        "recalled_snippets_included": compiled.recalled_snippets_included,
                        "sim_pulse_level": pulse.pressure_level,
                        "message": (
                            f"Konteks siap: {compiled.total_input_tokens}/{req.llm_config.max_input_tokens} tok "
                            f"({compiled.anchors_included} jangkar, {compiled.recalled_snippets_included} recall)."
                            if req.llm_config.enforce_token_limit
                            else f"Konteks siap: {compiled.total_input_tokens} tok (Mode Bebas Lokal, tanpa batas)."
                        ),
                    },
                )
            )

            async def _on_resilience_event(ev: dict[str, Any]) -> None:
                await queue.put(("stage", ev))

            resilient = await execute_turn_with_resilience(
                client=llm_client,
                messages=compiled.messages,
                config=req.llm_config,
                api_key=api_key,
                previous_arc_summary=parent_node.arc_summary,
                on_event=_on_resilience_event,
            )

            await queue.put(
                (
                    "stage",
                    {
                        "stage": "committing",
                        "message": "Menyimpan simpul imutabel ke Git-DAG SQLite...",
                    },
                )
            )

            commit_conn = conn
            owned_conn: sqlite3.Connection | None = None
            try:
                commit_conn.execute("SELECT 1;")
            except sqlite3.ProgrammingError:
                owned_conn = get_connection(os.environ.get("WHENYHH_DB_PATH", DEFAULT_DB_PATH))
                commit_conn = owned_conn
            try:
                result = _commit_and_attach_trace(
                    commit_conn,
                    req=req,
                    parent_node=parent_node,
                    pulse=pulse,
                    compiled=compiled,
                    compile_ms=compile_ms,
                    resilient=resilient,
                )
            finally:
                if owned_conn is not None:
                    owned_conn.close()
            await queue.put(("done", result.model_dump()))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("[Whenyhh SSE] Galat tak terduga saat memproses giliran")
            await queue.put(
                (
                    "error",
                    {
                        "message": f"Galat internal saat memproses giliran ({type(exc).__name__}). Periksa log server lokal.",
                    },
                )
            )
        finally:
            await queue.put(None)

    async def _event_stream() -> AsyncIterator[str]:
        worker_task = asyncio.create_task(_worker())
        try:
            while True:
                if await http_request.is_disconnected():
                    worker_task.cancel()
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=1.5)
                except asyncio.TimeoutError:
                    yield _sse_frame(
                        "heartbeat",
                        {"elapsed_ms": int((time.perf_counter() - started_global) * 1000)},
                    )
                    continue
                if item is None:
                    break
                ev_name, payload = item
                yield _sse_frame(ev_name, payload)
        finally:
            if not worker_task.done():
                worker_task.cancel()
                try:
                    await worker_task
                except BaseException:
                    pass

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/branches/fork", response_model=BranchDTO, status_code=status.HTTP_201_CREATED)
async def create_branch_fork(
    req: ForkRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> BranchDTO:
    """Buat cabang baru dari simpul mana pun tanpa mengubah sejarah cabang asal."""
    try:
        return fork_branch(
            conn,
            scenario_id=req.scenario_id,
            from_node_id=req.from_node_id,
            new_branch_name=req.new_branch_name,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/api/branches/checkout", response_model=GraphPayload)
async def checkout_branch_node(
    req: CheckoutRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> GraphPayload:
    """Pindahkan fokus inspektor ke simpul masa lalu atau cabang lain secara read-only."""
    try:
        return checkout_node(
            conn,
            scenario_id=req.scenario_id,
            target_node_id=req.target_node_id,
            branch_id=req.branch_id,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DAGIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
@router.patch("/api/branches/{branch_id}", response_model=BranchDTO)
async def rename_branch(
    branch_id: str,
    req: BranchRenameRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> BranchDTO:
    """Ubah nama cabang lokal (melindungi cabang utama 'main' dan menolak nama duplikat)."""
    row = conn.execute("SELECT * FROM branches WHERE branch_id = ?;", (branch_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Cabang '{branch_id}' tidak ditemukan.")
    if row["name"].lower() == "main":
        raise HTTPException(status_code=409, detail="Cabang utama 'main' tidak dapat diubah namanya.")

    dup = conn.execute(
        "SELECT 1 FROM branches WHERE scenario_id = ? AND LOWER(name) = LOWER(?) AND branch_id != ?;",
        (row["scenario_id"], req.name, branch_id),
    ).fetchone()
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"Nama cabang '{req.name}' sudah digunakan di skenario ini.")

    with write_transaction(conn):
        conn.execute("UPDATE branches SET name = ? WHERE branch_id = ?;", (req.name, branch_id))

    updated = conn.execute("SELECT * FROM branches WHERE branch_id = ?;", (branch_id,)).fetchone()
    assert updated is not None
    return BranchDTO(
        branch_id=updated["branch_id"],
        scenario_id=updated["scenario_id"],
        name=updated["name"],
        head_node_id=updated["head_node_id"],
        parent_branch_id=updated["parent_branch_id"],
        forked_from_node_id=updated["forked_from_node_id"],
        created_at=updated["created_at"],
    )
