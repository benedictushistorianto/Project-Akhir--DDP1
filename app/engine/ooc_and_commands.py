"""Saluran OOC {str} & Parser Data Terstruktur bergaya Python (v1.5 id).

Mengimplementasikan aturan `command-system.md` bagian 1.2 dan 1.3:
- `{teks tanpa kutip}`: komunikasi langsung kepada sistem di luar cerita (Out-of-Character).
  - Pertanyaan inspeksi memori (`cabang`, `jangkar`, `relasi`, `karakter`, `status`, `clock`)
    dijawab langsung dari SQLite dengan aturan Anti-Fabrikasi ketat.
  - Permintaan mutasi OOC bahasa alami (`kloning ke cabang ...`, `kunci fakta ...`,
    `ubah tempo ...`, `ubah mode ...`, `aktifkan sim ...`) dijalankan deterministik.
  - Pertanyaan OOC analitis diteruskan ke LLM dalam mode meta-OOC read-only tanpa
    memajukan adegan atau memutasi Git-DAG.
- Sintaks Pythonic (`{"kunci": "nilai"}`, `["a", "b"]`, `set{"a", "b"}`, `("fakta", "sumber")`):
  diurai dan dicatat sebagai pembaruan data / Jangkar Kausal terverifikasi.
"""

from __future__ import annotations

import ast
import re
import sqlite3
import uuid
from typing import Any

from app.db.connection import write_transaction
from app.engine.dag_repo import (
    DAGIntegrityError,
    fork_branch,
    get_actor_cores,
    get_graph_payload,
    get_lineage,
    get_lineage_anchors,
    get_node,
    get_node_relations,
    get_node_states,
    get_scenario_row,
)
from app.llm.client import BaseLLMClient
from app.schemas import OOCQueryRequest, OOCQueryResponse

_PYTHONIC_PREFIX_RE = re.compile(r"^(?:dict|list|set|tuple)\s*[\{\[\(]", flags=re.IGNORECASE)
_QUOTED_COLLECTION_RE = re.compile(r"^[\{\[\(]\s*['\"]")
_FORK_OOC_RE = re.compile(
    r"(?:kloning|clone|fork|buat\s+cabang)(?:\s+cabang(?:\s+aktif)?)?(?:\s+ke(?:\s+cabang)?|\s+bernama)?\s+([a-zA-Z0-9_-]{2,40})",
    flags=re.IGNORECASE,
)
_PIN_OOC_RE = re.compile(
    r"(?:kunci\s+fakta(?:\s+bahwa)?|tambah\s+jangkar|pin\s+fakta)\s+(.+)$",
    flags=re.IGNORECASE,
)
_TEMPO_OOC_RE = re.compile(r"(?:ubah|atur|set)\s+(?:tempo|pace)\s+(?:ke\s+)?([1-5])", flags=re.IGNORECASE)
_SIM_INT_OOC_RE = re.compile(r"(?:aktifkan|ubah|atur|set)\s+sim(?:\s+intensitas)?\s+(?:ke\s+)?(10|[1-9])", flags=re.IGNORECASE)
_MODE_OOC_RE = re.compile(r"(?:ubah|ganti|set)\s+mode\s+(?:ke\s+)?(prose|rp|persona|tutor)", flags=re.IGNORECASE)
_POV_OOC_RE = re.compile(r"(?:ubah|ganti|set)\s+pov\s+(?:ke\s+)?([a-zA-Z0-9_-]+)", flags=re.IGNORECASE)


def _try_parse_pythonic_literal(raw: str) -> tuple[str | None, Any]:
    """Deteksi sintaks Pythonic dict, list, set, atau tuple sesuai command-system.md 1.3."""
    text = raw.strip()
    if not (_PYTHONIC_PREFIX_RE.match(text) or _QUOTED_COLLECTION_RE.match(text)):
        return None, None

    expr = text
    explicit_type: str | None = None
    for prefix in ("dict", "list", "set", "tuple"):
        if text.lower().startswith(prefix):
            explicit_type = prefix
            expr = text[len(prefix):].strip()
            break

    try:
        val = ast.literal_eval(expr)
    except Exception:
        return None, None

    if explicit_type:
        return explicit_type, val
    if isinstance(val, dict):
        return "dict", val
    if isinstance(val, list):
        return "list", val
    if isinstance(val, set):
        return "set", val
    if isinstance(val, tuple):
        return "tuple", val
    return None, None


def _insert_pinned_anchor(
    conn: sqlite3.Connection,
    *,
    scenario_id: str,
    origin_node_id: str,
    anchor_text: str,
) -> str:
    anchor_id = f"anc_{uuid.uuid4().hex[:10]}"
    clean_words = anchor_text.strip().split()[:18]
    clean_text = " ".join(clean_words)
    with write_transaction(conn):
        conn.execute(
            """
            INSERT INTO causal_anchors (anchor_id, scenario_id, origin_node_id, anchor_text, severity, is_active)
            VALUES (?, ?, ?, ?, 3, 1);
            """,
            (anchor_id, scenario_id, origin_node_id, clean_text),
        )
    return clean_text


async def execute_ooc_query(
    *,
    conn: sqlite3.Connection,
    req: OOCQueryRequest,
    client: BaseLLMClient,
    api_key: str | None = None,
) -> OOCQueryResponse:
    """Proses pesan OOC `{...}` atau injeksi data Pythonic tanpa memajukan giliran cerita."""
    scn = get_scenario_row(conn, req.scenario_id)
    head_node = get_node(conn, req.head_node_id)
    cores = get_actor_cores(conn, req.scenario_id)
    states = get_node_states(conn, req.head_node_id)
    relations = get_node_relations(conn, req.head_node_id)
    anchors = get_lineage_anchors(conn, req.head_node_id, active_only=True)
    lineage = get_lineage(conn, req.head_node_id)
    graph_now = get_graph_payload(conn, req.scenario_id, head_node_id=req.head_node_id, branch_id=req.branch_id)

    raw = req.ooc_text.strip()
    if raw.startswith("{") and raw.endswith("}") and len(raw) >= 2:
        inner = raw[1:-1].strip()
    else:
        inner = raw

    # 1. Cek sintaks Pythonic (dict, list, set, tuple)
    py_kind, py_val = _try_parse_pythonic_literal(raw)
    if py_kind is not None:
        if py_kind == "dict" and isinstance(py_val, dict):
            pairs = [f"{k}: {v}" for k, v in py_val.items()]
            summary_str = "; ".join(pairs)[:160]
            saved = _insert_pinned_anchor(
                conn,
                scenario_id=req.scenario_id,
                origin_node_id=req.head_node_id,
                anchor_text=f"[Data Dict S{head_node.turn_index:02d}] {summary_str}",
            )
            updated_g = get_graph_payload(conn, req.scenario_id, head_node_id=req.head_node_id, branch_id=req.branch_id)
            return OOCQueryResponse(
                reply_markdown=f"**[OOC Data `dict` Diterima]** Dikunci ke Jangkar Kausal S{head_node.turn_index:02d}:\n- `{saved}`",
                action_taken="pythonic_dict_anchor",
                graph_changed=True,
                graph=updated_g,
            )
        if py_kind in ("list", "set", "tuple"):
            items = list(py_val) if not isinstance(py_val, set) else sorted(str(x) for x in py_val)
            joined = ", ".join(str(x) for x in items)[:160]
            saved = _insert_pinned_anchor(
                conn,
                scenario_id=req.scenario_id,
                origin_node_id=req.head_node_id,
                anchor_text=f"[Data {py_kind} S{head_node.turn_index:02d}] {joined}",
            )
            updated_g = get_graph_payload(conn, req.scenario_id, head_node_id=req.head_node_id, branch_id=req.branch_id)
            return OOCQueryResponse(
                reply_markdown=f"**[OOC Data `{py_kind}` Diterima]** Disimpan ke Jangkar Kausal S{head_node.turn_index:02d}:\n- `{saved}`",
                action_taken=f"pythonic_{py_kind}_anchor",
                graph_changed=True,
                graph=updated_g,
            )

    low = inner.lower()

    # 2. Aksi OOC: Fork / Kloning Cabang
    m_fork = _FORK_OOC_RE.search(inner)
    if m_fork:
        new_bname = m_fork.group(1).strip()
        try:
            br = fork_branch(
                conn,
                scenario_id=req.scenario_id,
                from_node_id=req.head_node_id,
                new_branch_name=new_bname,
            )
            updated_g = get_graph_payload(conn, req.scenario_id, branch_id=br.branch_id)
            return OOCQueryResponse(
                reply_markdown=f"**[OOC Cabang Baru]** Cabang **`{br.name}`** berhasil dikloning dari simpul `S{head_node.turn_index:02d}` dan langsung diaktifkan.",
                action_taken="ooc_fork_branch",
                graph_changed=True,
                graph=updated_g,
            )
        except DAGIntegrityError as exc:
            return OOCQueryResponse(
                reply_markdown=f"**[OOC Gagal Membuat Cabang]** {exc}",
                action_taken="ooc_fork_error",
            )

    # 3. Aksi OOC: Kunci Fakta / Jangkar Kausal
    m_pin = _PIN_OOC_RE.search(inner)
    if m_pin:
        fact_txt = m_pin.group(1).strip().strip("\"'")
        if fact_txt:
            saved = _insert_pinned_anchor(
                conn,
                scenario_id=req.scenario_id,
                origin_node_id=req.head_node_id,
                anchor_text=fact_txt,
            )
            updated_g = get_graph_payload(conn, req.scenario_id, head_node_id=req.head_node_id, branch_id=req.branch_id)
            return OOCQueryResponse(
                reply_markdown=f"**[OOC Jangkar Kausal Dikunci]** Fakta permanen baru ditambahkan pada `S{head_node.turn_index:02d}`:\n- `{saved}`",
                action_taken="ooc_pin_anchor",
                graph_changed=True,
                graph=updated_g,
            )

    # 4. Aksi OOC: Ubah Tempo, Sim, Mode, atau POV
    cfg_patch: dict[str, Any] = {}
    m_tempo = _TEMPO_OOC_RE.search(inner)
    if m_tempo:
        cfg_patch["pace"] = int(m_tempo.group(1))
    m_sim = _SIM_INT_OOC_RE.search(inner)
    if m_sim:
        cfg_patch["sim_enabled"] = True
        cfg_patch["sim_intensity"] = int(m_sim.group(1))
    if "matikan sim" in low or "nonaktifkan sim" in low or "sim off" in low:
        cfg_patch["sim_enabled"] = False
    elif "aktifkan sim" in low or "nyalakan sim" in low or "sim on" in low:
        cfg_patch["sim_enabled"] = True
    m_mode = _MODE_OOC_RE.search(inner)
    if m_mode:
        chosen_mode = m_mode.group(1).lower()
        cfg_patch["play_mode"] = chosen_mode
        if chosen_mode == "tutor":
            cfg_patch["sim_enabled"] = False
    m_pov = _POV_OOC_RE.search(inner)
    if m_pov:
        p_target = m_pov.group(1).lower()
        if p_target in ("1", "first", "aku", "saya"):
            cfg_patch["pov"] = "first"
        elif p_target in ("2", "second", "anda", "kamu"):
            cfg_patch["pov"] = "second"
        elif p_target in ("3", "third", "dia"):
            cfg_patch["pov"] = "third"
        elif p_target in ("omni", "serbatahu"):
            cfg_patch["pov"] = "omni"
        else:
            cfg_patch["pov"] = "first"
            cfg_patch["pov_char_id"] = p_target

    if cfg_patch:
        summary_items = ", ".join(f"`{k}={v}`" for k, v in cfg_patch.items())
        return OOCQueryResponse(
            reply_markdown=f"**[OOC Konfigurasi Diperbarui]** Pengaturan sesi diubah: {summary_items} (berlaku mulai giliran berikutnya).",
            action_taken="ooc_update_config",
            updated_session_config=cfg_patch,
        )

    # 5. Inspeksi Deterministik dari SQLite (Cabang, Jangkar, Relasi, Karakter, Status)
    if any(k in low for k in ("cabang", "branch", "lini masa")) and not any(k in low for k in ("kenapa", "mengapa", "jelaskan")):
        lines = ["**[OOC Pohon Cabang (Append-Only)]**"]
        for br in graph_now.branches:
            mark = " (AKTIF)" if br.branch_id == req.branch_id else ""
            lines.append(f"- `{br.name}`{mark} -> HEAD `{br.head_node_id or '-'}`")
        return OOCQueryResponse(reply_markdown="\n".join(lines), action_taken="ooc_list_branches")

    if any(k in low for k in ("jangkar", "anchor", "fakta", "kanon")) and not any(k in low for k in ("kenapa", "mengapa")):
        lines = [f"**[OOC Buku Jangkar Kausal - Jalur S{head_node.turn_index:02d}]**"]
        if not anchors:
            lines.append("- (Belum ada jangkar kausal aktif pada jalur ini)")
        for anc in anchors:
            tag = "TETAP S3" if anc.severity >= 3 else f"S{anc.severity}"
            lines.append(f"- [{tag}] {anc.anchor_text}")
        return OOCQueryResponse(reply_markdown="\n".join(lines), action_taken="ooc_list_anchors")

    if any(k in low for k in ("relasi", "hubungan", "jaring")):
        core_map = {c.actor_id: c.name for c in cores}
        lines = [f"**[OOC Jaring Relasi Asimetris - S{head_node.turn_index:02d}]**"]
        for e in relations:
            s_name = core_map.get(e.source_actor_id, e.source_actor_id)
            t_name = core_map.get(e.target_actor_id, e.target_actor_id)
            lines.append(
                f"- **{s_name} -> {t_name}**: Trust `{e.trust:+d}`, Affinity `{e.affinity:+d}`, Tension `{e.tension}` ({e.relation_tag})"
            )
        return OOCQueryResponse(reply_markdown="\n".join(lines), action_taken="ooc_list_relations")

    if any(k in low for k in ("karakter", "aktor", "pemeran", "cast", "mood", "kebutuhan")):
        state_map = {s.actor_id: s for s in states}
        lines = [f"**[OOC Daftar Pemeran (Core & State) - S{head_node.turn_index:02d}]**"]
        for c in cores:
            st = state_map.get(c.actor_id)
            st_txt = (
                f"Lokasi: `{st.location}` | Mood: `{st.mood}/3` | E={st.needs.energy} A={st.needs.safety} S={st.needs.social} | Tujuan: {st.short_goal}"
                if st
                else "Belum ada state"
            )
            lines.append(f"- **{c.name}** (`{c.actor_id}`, {c.role}): {c.core_identity}\n  - {st_txt}")
        return OOCQueryResponse(reply_markdown="\n".join(lines), action_taken="ooc_list_chars")

    if any(k in low for k in ("status", "state", "clock", "tenggat", "waktu")):
        active_br = next((b.name for b in graph_now.branches if b.branch_id == req.branch_id), "main")
        clocks_txt = ", ".join(f"`{k}={v}`" for k, v in sorted(head_node.ticking_clocks.items())) or "tidak ada"
        s_cfg = req.session_state or {}
        lines = [
            f"**[OOC Status Sistem - {scn['title']}]**",
            f"- Cabang Aktif: `{active_br}` | Simpul HEAD: `S{head_node.turn_index:02d}` ({len(lineage)} simpul di jalur ini)",
            f"- Mode: `{s_cfg.get('play_mode', 'prose')}` | POV: `{s_cfg.get('pov', 'second')}` | Tempo: `{s_cfg.get('pace', 3)}/5` | Effort: `{s_cfg.get('effort', 'medium')}`",
            f"- Lapisan Sim: `{'ON (intensitas ' + str(s_cfg.get('sim_intensity', 5)) + '/10)' if s_cfg.get('sim_enabled', True) else 'OFF'}`",
            f"- Batas Waktu (Clocks): {clocks_txt}",
            f"- Jangkar Kausal Aktif: `{len(anchors)}` | Cabang Terdaftar: `{len(graph_now.branches)}`",
        ]
        return OOCQueryResponse(reply_markdown="\n".join(lines), action_taken="ooc_status")

    # 6. Pertanyaan OOC Umum -> Jawab via LLM berbasis Ledger SQLite (Anti-Fabrikasi)
    if req.llm_config.provider == "mock":
        return OOCQueryResponse(
            reply_markdown=(
                f"**[OOC Sistem]** Premis S00: *{scn['premise']}*\n\n"
                f"Ringkasan Arc S{head_node.turn_index:02d}: {head_node.arc_summary or '(awal skenario)'}\n\n"
                "Gunakan `{tampilkan cabang}`, `{tampilkan relasi}`, `{tampilkan jangkar}`, atau hubungkan model LLM lokal/BYOM untuk tanya-jawab OOC analitis mendalam."
            ),
            action_taken="ooc_mock_summary",
        )

    anchors_dump = "\n".join(f"- {a.anchor_text}" for a in anchors) or "- (kosong)"
    actors_dump = "\n".join(f"- {c.name} ({c.role}): {c.core_identity}" for c in cores)
    sys_ooc = (
        "PERAN: Asisten Sistem OOC (Out-of-Character) untuk Whenyhh.ai.\n"
        "ATURAN ANTI-FABRIKASI:\n"
        "1. Jawab pertanyaan pengguna di luar cerita berdasarkan data terverifikasi di bawah ini.\n"
        "2. Jangan mengarang fakta baru yang tidak ada di Premis, Pemeran, Jangkar Kausal, atau Ringkasan Arc.\n"
        "3. Jangan melanjutkan adegan cerita; jawab lugas dalam Bahasa Indonesia."
    )
    user_ooc = (
        f"Judul: {scn['title']}\nPremis S00: {scn['premise']}\nAturan Dunia: {scn['world_rules']}\n"
        f"Pemeran:\n{actors_dump}\nJangkar Kausal:\n{anchors_dump}\n"
        f"Ringkasan Arc (S{head_node.turn_index:02d}): {head_node.arc_summary}\n\n"
        f"Pertanyaan OOC Pengguna: {inner}"
    )
    try:
        res = await client.complete(
            messages=[
                {"role": "system", "content": sys_ooc},
                {"role": "user", "content": user_ooc},
            ],
            json_schema={},
            config=req.llm_config,
            api_key=api_key,
            response_format_mode="none",
            timeout_sec=45.0,
            max_tokens=512,
        )
        ans = (res.raw_text or "").strip() or "Tidak ada jawaban tambahan dari model."
        return OOCQueryResponse(
            reply_markdown=f"**[OOC Sistem]**\n\n{ans}",
            action_taken="ooc_llm_answer",
        )
    except Exception as exc:
        return OOCQueryResponse(
            reply_markdown=f"**[OOC Sistem]** Gagal memproses pertanyaan OOC ke LLM (`{type(exc).__name__}`). Ringkasan Arc terkini: {head_node.arc_summary}",
            action_taken="ooc_llm_fallback",
        )
