"""Endpoint sistem & gerbang BYOM (/healthz, /readyz, /api/llm/*)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import APIKeyHeader

from app.db.connection import get_db, write_transaction
from app.llm.client import (
    HARDWARE_PROFILES,
    PROVIDER_PRESETS,
    BaseLLMClient,
    OpenAICompatibleClient,
    get_llm_client,
)
from app.schemas import LLMConfig, LLMProvider, LLMTestResponse, MacroDTO, MacroUpsertRequest

router = APIRouter(tags=["system"])
api_key_header = APIKeyHeader(name="X-LLM-API-Key", auto_error=False)


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness probe ringan tanpa menyentuh LLM."""
    return {"status": "ok", "app": "Whenyhh.ai", "version": "0.1.0"}


@router.get("/readyz")
async def readyz(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    """Readiness probe memverifikasi koneksi SQLite WAL dan skema tabel."""
    try:
        conn.execute("SELECT 1;").fetchone()
        count_row = conn.execute("SELECT COUNT(*) AS cnt FROM scenarios;").fetchone()
        journal_row = conn.execute("PRAGMA journal_mode;").fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Basis data belum siap: {type(exc).__name__}")
    return {
        "status": "ready",
        "sqlite_version": sqlite3.sqlite_version,
        "journal_mode": journal_row[0] if journal_row else "unknown",
        "scenarios_count": int(count_row["cnt"]) if count_row else 0,
    }


@router.get("/api/llm/presets")
async def get_llm_presets() -> dict[str, Any]:
    """Daftar preset Ollama lokal, LM Studio, BYOM gratis, dan Mock beserta catatan privasi."""
    return {"presets": PROVIDER_PRESETS, "hardware_profiles": HARDWARE_PROFILES}


@router.get("/api/llm/models")
async def list_llm_models(
    provider: LLMProvider = Query("ollama"),
    base_url: str | None = Query(None),
    api_key: str | None = Depends(api_key_header),
) -> dict[str, Any]:
    """Pindai model terpasang dari Ollama/LM Studio lokal atau endpoint kompatibel."""
    preset = PROVIDER_PRESETS[provider]
    cfg = LLMConfig(
        provider=provider,
        base_url=base_url or preset["base_url"],
        model=preset["default_model"],
    )
    client = OpenAICompatibleClient()
    try:
        models = await client.list_models(cfg, api_key=api_key)
        return {"ok": True, "provider": provider, "models": models}
    except Exception as exc:
        return {
            "ok": False,
            "provider": provider,
            "models": [preset["default_model"]],
            "warning": f"Gagal memindai model ({type(exc).__name__}); menampilkan model rekomendasi.",
        }


@router.post("/api/llm/test", response_model=LLMTestResponse)
async def test_llm_connection(
    config: LLMConfig,
    api_key: str | None = Depends(api_key_header),
    client: BaseLLMClient = Depends(get_llm_client),
) -> LLMTestResponse:
    """Uji koneksi 1 prompt mikro ke LLM lokal atau BYOM tanpa menyimpan kunci API."""
    if isinstance(client, OpenAICompatibleClient):
        return await client.test_connection(config, api_key=api_key)
    return LLMTestResponse(
        ok=True,
        provider=config.provider,
        model=config.model,
        latency_ms=1,
        message=f"Adaptor pengujian aktif untuk {config.provider} ({config.model}).",
    )
@router.get("/api/vendor/status")
async def get_vendor_status() -> dict[str, Any]:
    """Laporkan pustaka JS offline yang tersedia di static/vendor/ tanpa memicu 404 di browser."""
    from pathlib import Path

    vendor_dir = Path(__file__).resolve().parents[2] / "static" / "vendor"
    files = {
        "cytoscape": (vendor_dir / "cytoscape.min.js").is_file(),
        "cytoscape_dagre": (vendor_dir / "cytoscape-dagre.js").is_file(),
        "plotly": (vendor_dir / "plotly-basic.min.js").is_file(),
        "marked": (vendor_dir / "marked.min.js").is_file(),
        "purify": (vendor_dir / "purify.min.js").is_file(),
    }
    return {"available": files}
DEFAULT_SYSTEM_MACROS: list[tuple[str, str, str, str]] = [
    ("sys_new_conv", "new_conversation", "Tambah Percakapan Baru", "Alt+T"),
    ("sys_new_branch", "new_branch", "Tambah Cabang Baru (Fork)", "Ctrl+Shift+B"),
    ("sys_new_folder", "new_folder", "Buat Folder Percakapan Baru", "Ctrl+Shift+F"),
    ("sys_open_launcher", "open_launcher", "Buka Halaman Beranda", "Ctrl+Shift+H"),
    ("sys_toggle_rail", "toggle_rail", "Rentangkan / Lipat Panel Percakapan Kiri", "Ctrl+B"),
    ("sys_toggle_insp", "toggle_inspector", "Lipat / Buka Panel Inspektor Kanan", "Ctrl+Shift+I"),
    ("sys_edit_memory", "edit_memory", "Buka Edit Memori Cabang", "Ctrl+Shift+E"),
    ("sys_open_model", "open_model", "Buka Pengaturan Model AI", "Ctrl+Shift+M"),
    ("sys_toggle_verbose", "toggle_verbose", "Aktifkan / Matikan Log Verbose", "Ctrl+Shift+V"),
    ("sys_cycle_view", "cycle_view", "Ganti Mode Tampilan (Chat / Split / Graf)", "Ctrl+Shift+G"),
    ("sys_open_macros", "open_macros", "Buka Halaman Kustomisasi Makro", "Ctrl+Shift+K"),
]


def _ensure_default_macros(conn: sqlite3.Connection) -> None:
    cnt = conn.execute("SELECT COUNT(*) FROM user_macros;").fetchone()[0]
    if cnt > 0:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with write_transaction(conn):
        for mid, akey, lbl, sc in DEFAULT_SYSTEM_MACROS:
            conn.execute(
                """
                INSERT OR IGNORE INTO user_macros
                    (macro_id, action_key, label, shortcut, category, command_text, is_enabled, updated_at)
                VALUES (?, ?, ?, ?, 'system', '', 1, ?);
                """,
                (mid, akey, lbl, sc, now),
            )


def _row_to_macro(row: sqlite3.Row) -> MacroDTO:
    return MacroDTO(
        macro_id=row["macro_id"],
        action_key=row["action_key"],
        label=row["label"],
        shortcut=row["shortcut"],
        category=row["category"],
        command_text=row["command_text"],
        is_enabled=bool(row["is_enabled"]),
        updated_at=row["updated_at"],
    )


@router.get("/api/macros", response_model=list[MacroDTO])
async def list_macros(conn: sqlite3.Connection = Depends(get_db)) -> list[MacroDTO]:
    """Daftar seluruh makro & pintasan keyboard (otomatis mengisi bawaan bila kosong)."""
    _ensure_default_macros(conn)
    rows = conn.execute(
        """
        SELECT * FROM user_macros
        ORDER BY CASE WHEN category = 'system' THEN 0 ELSE 1 END, macro_id ASC;
        """
    ).fetchall()
    return [_row_to_macro(r) for r in rows]


@router.put("/api/macros", response_model=MacroDTO)
async def upsert_macro(
    req: MacroUpsertRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> MacroDTO:
    """Simpan atau perbarui pintasan makro di SQLite lokal."""
    _ensure_default_macros(conn)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    mid = req.macro_id or f"usr_{uuid.uuid4().hex[:10]}"

    # Cek konflik pintasan aktif dengan makro lain
    if req.is_enabled:
        dup = conn.execute(
            """
            SELECT label FROM user_macros
            WHERE LOWER(shortcut) = LOWER(?) AND is_enabled = 1 AND macro_id != ?;
            """,
            (req.shortcut, mid),
        ).fetchone()
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Pintasan '{req.shortcut}' sudah digunakan oleh makro '{dup['label']}'.",
            )

    existing = conn.execute("SELECT * FROM user_macros WHERE macro_id = ?;", (mid,)).fetchone()
    with write_transaction(conn):
        if existing is not None:
            conn.execute(
                """
                UPDATE user_macros
                SET label = ?, shortcut = ?, command_text = ?, is_enabled = ?, updated_at = ?
                WHERE macro_id = ?;
                """,
                (
                    req.label,
                    req.shortcut,
                    req.command_text,
                    1 if req.is_enabled else 0,
                    now,
                    mid,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO user_macros
                    (macro_id, action_key, label, shortcut, category, command_text, is_enabled, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    mid,
                    req.action_key or "custom_command",
                    req.label,
                    req.shortcut,
                    req.category,
                    req.command_text,
                    1 if req.is_enabled else 0,
                    now,
                ),
            )

    saved = conn.execute("SELECT * FROM user_macros WHERE macro_id = ?;", (mid,)).fetchone()
    assert saved is not None
    return _row_to_macro(saved)


@router.delete("/api/macros/{macro_id}")
async def delete_custom_macro(
    macro_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Hapus makro kustom (makro sistem bawaan dilindungi; cukup dinonaktifkan)."""
    row = conn.execute("SELECT * FROM user_macros WHERE macro_id = ?;", (macro_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Makro '{macro_id}' tidak ditemukan.")
    if row["category"] == "system":
        raise HTTPException(status_code=409, detail="Makro sistem bawaan tidak dapat dihapus; nonaktifkan saja.")

    with write_transaction(conn):
        conn.execute("DELETE FROM user_macros WHERE macro_id = ?;", (macro_id,))
    return {"deleted": True, "macro_id": macro_id}


@router.post("/api/macros/reset", response_model=list[MacroDTO])
async def reset_macros(conn: sqlite3.Connection = Depends(get_db)) -> list[MacroDTO]:
    """Kembalikan seluruh makro sistem ke pintasan bawaan."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with write_transaction(conn):
        conn.execute("DELETE FROM user_macros WHERE category = 'system';")
        for mid, akey, lbl, sc in DEFAULT_SYSTEM_MACROS:
            conn.execute(
                """
                INSERT INTO user_macros
                    (macro_id, action_key, label, shortcut, category, command_text, is_enabled, updated_at)
                VALUES (?, ?, ?, ?, 'system', '', 1, ?);
                """,
                (mid, akey, lbl, sc, now),
            )
    return await list_macros(conn)
