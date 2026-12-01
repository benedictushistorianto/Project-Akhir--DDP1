"""Dynamic Context Compiler O(1) (<= 2.200 token input) + Anti-Amnesia S162+ untuk Whenyhh.ai.

Tujuan arsitektur:
1. Mengunci panjang prompt input per giliran pada plafon O(1) <= 2.200 token,
   menghapus "pajak changelog" dan mencegah overflow konteks hingga S162+.
2. Memisahkan Zona Prefiks Statis (messages[0], memuat aturan dunia, PREMIS AWAL S00,
   dan actor_cores terurut agar identik byte-for-byte lintas giliran -> KV prefix cache hit)
   dari Zona Sufiks Dinamis (messages[1]).
3. Anti-Amnesia 3 Lapis:
   - Premis awal S00 terkunci permanen di Zona Prefiks Statis.
   - Kuota Jangkar Kausal dipisah: Pinned Canon (severity=3, maks 5 slot dilindungi)
     + Rolling Active (maks 5 slot terbaru) hingga total 10 jangkar.
   - Deterministic Lineage Recall (<= 150 token): pencarian kata kunci deterministik
     ke arsip nodes/anchors lama di garis keturunan aktif (di luar 2 giliran terakhir)
     saat aksi pengguna menyinggung fakta masa lalu.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import re
from typing import Sequence

from app.engine.sim_pulse import SimPulseResult
from app.schemas import (
    ActorCoreDTO,
    ActorStateDTO,
    CausalAnchorDTO,
    NodeDTO,
    RelationEdgeDTO,
)

MAX_INPUT_TOKENS = 2200
MAX_STATIC_PREFIX_TOKENS = 820
MAX_ARC_SUMMARY_TOKENS = 220
MAX_RECALL_TOKENS = 150
MAX_ANCHORS = 10
MAX_PINNED_ANCHORS = 5
SLIDING_WINDOW_TURNS = 2

_ARTIFACT_RE = re.compile(
    r"(```[\s\S]*?```|<think>[\s\S]*?</think>|\{[\s\S]*?\"actor_deltas\"[\s\S]*?\}|⚓[^\n]*|🌿[^\n]*)",
    flags=re.IGNORECASE,
)
_WORD_TOKEN_RE = re.compile(r"[a-z0-9_]+", flags=re.IGNORECASE)
_CODE_LIKE_SHORT_RE = re.compile(r"^[a-z]\d+$", flags=re.IGNORECASE)

_STOPWORDS_ID = {
    "yang", "dan", "atau", "ini", "itu", "dari", "pada", "untuk", "dengan",
    "tidak", "bisa", "apakah", "pernah", "akan", "oleh", "dalam", "sebagai",
    "adalah", "juga", "sudah", "belum", "lagi", "saja", "kalau", "jika",
    "saat", "ketika", "tentang", "bahwa", "agar", "karena", "namun", "tetapi",
    "saya", "aku", "kamu", "anda", "kita", "kami", "mereka", "para", "ada",
    "tercatat", "tertulis", "sekali", "awal", "dulu", "tadi", "sekarang",
}


@dataclass(frozen=True)
class CompiledContext:
    messages: list[dict[str, str]]
    static_prefix_hash: str
    static_tokens: int
    dynamic_tokens: int
    total_input_tokens: int
    anchors_included: int
    pinned_anchors_included: int
    recalled_snippets_included: int
    window_turns_included: int


def estimate_tokens(text: str) -> int:
    """Estimasi token konservatif Bahasa Indonesia (~1,35 token/kata atau len/4)."""
    if not text or not text.strip():
        return 0
    words = len(text.split())
    by_words = math.ceil(words * 1.35)
    by_chars = math.ceil(len(text) / 4.0)
    return max(1, by_words, by_chars)


def _truncate_to_token_budget(text: str, max_tokens: int) -> str:
    if max_tokens <= 0 or not text:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    words = text.split()
    max_words = max(1, int(max_tokens / 1.45))
    clipped = " ".join(words[:max_words])
    while estimate_tokens(clipped) > max_tokens and len(clipped) > 12:
        clipped = clipped[: max(12, int(len(clipped) * 0.85))].rstrip()
    return clipped + "..."


def sanitize_narrative_for_window(text: str) -> str:
    """Pastikan teks sliding window murni prosa bersih (tanpa JSON delta/Heartbeat)."""
    cleaned = _ARTIFACT_RE.sub("", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _extract_query_keywords(text: str) -> set[str]:
    tokens = _WORD_TOKEN_RE.findall((text or "").lower())
    keywords: set[str] = set()
    for tok in tokens:
        if tok in _STOPWORDS_ID:
            continue
        if len(tok) >= 3 or _CODE_LIKE_SHORT_RE.match(tok):
            keywords.add(tok)
    return keywords


def select_tiered_anchors(
    lineage_anchors: Sequence[CausalAnchorDTO],
    *,
    max_total: int = MAX_ANCHORS,
    max_pinned: int = MAX_PINNED_ANCHORS,
) -> list[CausalAnchorDTO]:
    """Pisahkan kuota Pinned Canon (severity=3) agar tidak pernah tergusur jangkar baru."""
    active = [a for a in lineage_anchors if a.is_active]
    pinned = [a for a in active if a.severity >= 3]
    rolling = [a for a in active if a.severity < 3]

    selected_pinned = pinned[:max_pinned]
    remaining_slots = max(0, max_total - len(selected_pinned))
    selected_rolling = rolling[:remaining_slots]

    # Jika masih ada sisa slot (misal rolling < 5), isi dari pinned sisanya
    leftover = max(0, max_total - (len(selected_pinned) + len(selected_rolling)))
    extra_pinned = pinned[max_pinned : max_pinned + leftover]

    return selected_pinned + extra_pinned + selected_rolling


def recall_lineage_archive(
    *,
    lineage_nodes: Sequence[NodeDTO],
    lineage_anchors: Sequence[CausalAnchorDTO],
    included_anchor_ids: set[str],
    user_action: str,
    max_snippets: int = 3,
    max_tokens: int = MAX_RECALL_TOKENS,
    exclude_tail_turns: int = SLIDING_WINDOW_TURNS,
) -> list[str]:
    """Pencarian balik deterministik ke arsip garis keturunan (di luar 2 giliran terakhir)."""
    keywords = _extract_query_keywords(user_action)
    if not keywords:
        return []

    node_turn_map = {n.node_id: n.turn_index for n in lineage_nodes}
    candidates: list[tuple[int, int, str]] = []  # (score, turn_index, formatted_snippet)

    # 1. Periksa jangkar kausal lama yang tidak masuk 10 slot utama
    for anc in lineage_anchors:
        if not anc.is_active or anc.anchor_id in included_anchor_ids:
            continue
        anc_tokens = set(_WORD_TOKEN_RE.findall(anc.anchor_text.lower()))
        overlap = len(keywords & anc_tokens)
        if overlap > 0:
            t_idx = node_turn_map.get(anc.origin_node_id, 0)
            # Beri bobot sedikit lebih tinggi untuk jangkar kausal yang cocok
            candidates.append((overlap * 2 + anc.severity, t_idx, f"[ARSIP JANGKAR S{t_idx:02d}] {anc.anchor_text}"))

    # 2. Periksa arsip simpul lama di luar sliding window 2 giliran terakhir
    tail_n = max(1, int(exclude_tail_turns))
    older_nodes = list(lineage_nodes[:-tail_n]) if len(lineage_nodes) > tail_n else []
    for node in older_nodes:
        clean_nar = sanitize_narrative_for_window(node.narrative_text)
        searchable = f"{node.user_action} {clean_nar}".lower()
        node_tokens = set(_WORD_TOKEN_RE.findall(searchable))
        overlap = len(keywords & node_tokens)
        if overlap >= 1:
            snippet_body = _truncate_to_token_budget(clean_nar, 42)
            candidates.append((overlap * 2, node.turn_index, f"[ARSIP S{node.turn_index:02d}] {snippet_body}"))

    if not candidates:
        return []

    # Urutkan berdasarkan skor tertinggi, lalu kronologi paling awal (agar fakta awal S00-S46 diprioritaskan saat seri)
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))

    selected: list[str] = []
    used_tokens = 0
    for _score, _tidx, snippet in candidates:
        if len(selected) >= max_snippets:
            break
        cost = estimate_tokens(snippet)
        if used_tokens + cost > max_tokens:
            continue
        selected.append(snippet)
        used_tokens += cost
    return selected


def build_static_prefix(
    *,
    world_rules: str,
    actor_cores: Sequence[ActorCoreDTO],
    premise: str = "",
    play_mode: str = "prose",
    pov: str = "second",
    pace: int = 3,
    response_length: str = "medium",
    language: str = "id",
    boundaries: str = "",
    effort: str = "medium",
    rp_id: str | None = None,
    pov_char_id: str | None = None,
    needs_enabled: bool = True,
    rel_axes: str = "core",
    gloss_mode: str = "off",
) -> str:
    """Bangun Zona Prefiks Statis (messages[0]) yang identik byte-for-byte lintas giliran."""
    sorted_cores = sorted(actor_cores, key=lambda c: c.actor_id)
    actor_lines = [
        f"- {c.actor_id} | {c.name} ({c.role}): {c.core_identity} | Gaya: {c.voice_anchor}"
        for c in sorted_cores
    ]
    actors_block = "\n".join(actor_lines) if actor_lines else "- (belum ada aktor terdaftar)"

    rp_target = f" ({rp_id})" if rp_id else ""
    mode_directives = {
        "prose": "MODE PROSA: Narasi bergaya novel; aksi pengguna selalu terjadi dulu, baru dunia bereaksi.",
        "rp": f"MODE RP{rp_target}: Pengguna memerankan karakternya sendiri secara eksklusif; dilarang menulis dialog, pikiran, atau aksi karakter pengguna (Anti-God-Moding).",
        "persona": f"MODE PERSONA{rp_target}: Interaksi 1-lawan-1 mendalam bersama karakter fokus; lacak dinamika relasi dan subteks secara intim.",
        "tutor": f"MODE TUTOR{rp_target} (@socratic-tutor): NPC mentor menguji penguasaan Level 0-5 dengan TEPAT SATU pertanyaan Sokratik tajam per giliran tanpa membocorkan jawaban; Sim dimatikan.",
    }
    mode_line = mode_directives.get(play_mode, mode_directives["prose"])

    pov_focus = f" fokus pada '{pov_char_id}' (Anti-Bocor POV: hanya tulis apa yang dilihat/didengar POV)" if pov_char_id else ""
    pov_map = {
        "second": f"Sudut pandang orang kedua (Anda/kamu){pov_focus}.",
        "third": f"Sudut pandang orang ketiga terbatas (dia/nama tokoh){pov_focus}.",
        "first": f"Sudut pandang orang pertama (aku/saya){pov_focus}.",
        "omni": "Sudut pandang narator serbatahu (omniscient).",
    }
    len_map = {
        "short": "80-130 kata ringkas",
        "medium": "120-200 kata seimbang",
        "long": "180-260 kata kaya detail",
    }
    lang_map = {
        "id": "Bahasa Indonesia alami",
        "en": "Natural English",
        "bilingual": "Bahasa Indonesia alami dengan istilah Inggris kontekstual",
    }
    config_notes: list[str] = []
    if (
        pov != "second"
        or pace != 3
        or response_length != "medium"
        or language != "id"
        or effort != "medium"
        or pov_char_id
        or not needs_enabled
        or rel_axes == "extended"
        or gloss_mode != "off"
    ):
        extras: list[str] = []
        if not needs_enabled:
            extras.append("Needs=OFF")
        if rel_axes == "extended":
            extras.append("RelAxes=Extended(+Respect/Fear/Rivalry/Loyalty)")
        if gloss_mode != "off":
            extras.append(f"Gloss={gloss_mode}")
        extra_str = (" [" + ", ".join(extras) + "]") if extras else ""
        config_notes.append(
            f"KONFIGURASI GAYA: {lang_map.get(language, lang_map['id'])}, "
            f"{len_map.get(response_length, len_map['medium'])}, "
            f"{pov_map.get(pov, pov_map['second'])} Tempo={max(1, min(5, int(pace)))}/5, Effort={effort}.{extra_str}"
        )
    if boundaries and boundaries.strip():
        b_trim = _truncate_to_token_budget(boundaries.strip(), 45)
        config_notes.append(f"BATASAN KONTEN PENGGUNA (WAJIB DIPATUHI): {b_trim}")
    extra_config_block = ("\n".join(config_notes) + "\n") if config_notes else ""

    rules_trimmed = _truncate_to_token_budget(world_rules.strip(), 150)
    premise_section = ""
    if premise and premise.strip():
        premise_trimmed = _truncate_to_token_budget(premise.strip(), 100)
        premise_section = f"PREMIS AWAL S00 (KANON IMUTABEL):\n{premise_trimmed}\n"

    prefix = (
        "PERAN: Mesin narasi interaktif Whenyhh.ai (adaptasi scenario-and-roleplay-v1-5-id).\n"
        f"{mode_line}\n"
        f"{extra_config_block}"
        "ATURAN @humanizer & PIAGAM KEDAULATAN:\n"
        "1. Prosa Bahasa Indonesia alami (120-200 kata), konkret, tanpa em-dash/en-dash, "
        "tanpa paralelisme negatif ('Bukan sekadar X, melainkan Y'), tanpa akhiran moral menggurui, "
        "dan tanpa klise AI ('tanpa disadari', 'keheningan yang berat').\n"
        "2. Dilarang menentukan kehendak, ucapan, atau perasaan karakter pengguna.\n"
        "3. Dilarang mencetak Heartbeat, changelog, atau angka meter mentah di dalam prosa; "
        "tunjukkan perubahan mood dan relasi lewat perilaku dan dialog sesuai sapaan alami.\n"
        "4. Cerita tidak pernah tamat sendiri; selalu akhiri pada momen terbuka untuk aksi berikutnya.\n"
        "ATURAN DUNIA:\n"
        f"{rules_trimmed}\n"
        f"{premise_section}"
        "IDENTITAS CORE AKTOR (IMUTABEL):\n"
        f"{actors_block}\n"
        "FORMAT KELUARAN WAJIB (JSON TUNGGAL TANPA TEKS TAMBAHAN):\n"
        '{"narrative": str, "actor_deltas": [{"actor_id": str, "location": str, "mood": 1..3, '
        '"energy_delta": -2..2, "safety_delta": -2..2, "social_delta": -2..2, "short_goal": str}], '
        '"relation_deltas": [{"source_actor_id": str, "target_actor_id": str, "trust_delta": -2..2, '
        '"affinity_delta": -2..2, "tension_delta": -2..2, "relation_tag": str}], '
        '"new_anchor": str|null, "updated_arc_summary": str, "suggested_choices": [str, str, str]}'
    )
    return _truncate_to_token_budget(prefix, MAX_STATIC_PREFIX_TOKENS)


def _format_dynamic_suffix(
    *,
    states_block: str,
    relations_block: str,
    pulse_block: str,
    anchors: Sequence[CausalAnchorDTO],
    recalled_snippets: Sequence[str],
    arc_summary: str,
    window_entries: Sequence[tuple[int, str, str]],
    user_action: str,
) -> str:
    anchor_lines = (
        "\n".join(
            f"- [{'PINNED' if a.severity >= 3 else f'sev {a.severity}'}] {a.anchor_text}"
            for a in anchors
        )
        if anchors
        else "- (belum ada jangkar kausal)"
    )
    recall_section = ""
    if recalled_snippets:
        recall_lines = "\n".join(f"- {s}" for s in recalled_snippets)
        recall_section = f"RECALL ARSIP GARIS KETURUNAN (BUKTI TERVERIFIKASI):\n{recall_lines}\n"

    window_lines = (
        "\n".join(
            f"[S{turn_idx}] Aksi: {act}\nNarasi: {nar}"
            for turn_idx, act, nar in window_entries
        )
        if window_entries
        else "(awal skenario)"
    )
    return (
        "STATE AKTOR TERKINI:\n"
        f"{states_block}\n"
        "RELASI ASIMETRIS (A->B):\n"
        f"{relations_block}\n"
        "SIM PULSE & WAKTU:\n"
        f"{pulse_block}\n"
        "JANGKAR KAUSAL GARIS KETURUNAN AKTIF:\n"
        f"{anchor_lines}\n"
        f"{recall_section}"
        "RINGKASAN ARC:\n"
        f"{arc_summary or '(awal skenario)'}\n"
        "DUA GILIRAN TERAKHIR (PROSA BERSIH):\n"
        f"{window_lines}\n"
        "AKSI PENGGUNA SAAT INI:\n"
        f"{user_action.strip()}"
    )


def compile_turn_context(
    *,
    world_rules: str,
    actor_cores: Sequence[ActorCoreDTO],
    actor_states: Sequence[ActorStateDTO],
    relation_edges: Sequence[RelationEdgeDTO],
    lineage_anchors: Sequence[CausalAnchorDTO],
    lineage_nodes: Sequence[NodeDTO],
    sim_pulse: SimPulseResult,
    ticking_clocks: dict[str, int],
    user_action: str,
    premise: str = "",
    play_mode: str = "prose",
    pov: str = "second",
    pace: int = 3,
    response_length: str = "medium",
    language: str = "id",
    boundaries: str = "",
    effort: str = "medium",
    max_input_tokens: int = MAX_INPUT_TOKENS,
    sliding_window_turns: int = SLIDING_WINDOW_TURNS,
    max_anchors: int = MAX_ANCHORS,
    enforce_limit: bool = True,
    rp_id: str | None = None,
    pov_char_id: str | None = None,
    needs_enabled: bool = True,
    rel_axes: str = "core",
    gloss_mode: str = "off",
) -> CompiledContext:
    """Rakit larik messages O(1) dengan jaminan keras total_input_tokens <= max_input_tokens."""
    static_prefix = build_static_prefix(
        world_rules=world_rules,
        actor_cores=actor_cores,
        premise=premise,
        play_mode=play_mode,
        pov=pov,
        pace=pace,
        response_length=response_length,
        language=language,
        boundaries=boundaries,
        effort=effort,
        rp_id=rp_id,
        pov_char_id=pov_char_id,
        needs_enabled=needs_enabled,
        rel_axes=rel_axes,
        gloss_mode=gloss_mode,
    )
    static_tokens = estimate_tokens(static_prefix)
    static_hash = hashlib.sha256(static_prefix.encode("utf-8")).hexdigest()

    sorted_states = sorted(actor_states, key=lambda s: s.actor_id)
    states_block = (
        "\n".join(
            f"- {s.actor_id}@{s.location} | mood={s.mood}/3 | "
            f"E={s.needs.energy} A={s.needs.safety} S={s.needs.social} | goal={s.short_goal}"
            for s in sorted_states
        )
        if sorted_states
        else "- (kosong)"
    )

    sorted_rels = sorted(relation_edges, key=lambda r: (r.source_actor_id, r.target_actor_id))
    relations_block = (
        "\n".join(
            f"- {r.source_actor_id}->{r.target_actor_id}: "
            f"trust={r.trust:+d} aff={r.affinity:+d} tens={r.tension} ({r.relation_tag})"
            for r in sorted_rels
        )
        if sorted_rels
        else "- (kosong)"
    )

    clocks_str = (
        ", ".join(f"{k}={v}" for k, v in sorted(ticking_clocks.items()))
        if ticking_clocks
        else "tidak ada"
    )
    pulse_block = f"{sim_pulse.directive}\nClocks: {clocks_str}"

    eff_max_input = max(1200, min(32768, int(max_input_tokens)))
    eff_window_turns = max(1, min(12, int(sliding_window_turns)))
    eff_max_anchors = max(5, min(40, int(max_anchors)))
    eff_max_pinned = max(MAX_PINNED_ANCHORS, eff_max_anchors // 2)
    if enforce_limit:
        scale_mult = max(1.0, min(4.0, eff_max_input / float(MAX_INPUT_TOKENS)))
        arc_cap = int(MAX_ARC_SUMMARY_TOKENS * scale_mult)
        recall_cap = int(MAX_RECALL_TOKENS * min(2.5, scale_mult))
        win_nar_cap = int(240 * min(2.5, scale_mult))
        win_act_cap = 55
        cur_act_cap = 120
    else:
        # Mode Bebas Model Lokal: matikan pemangkasan mikro agar aksi & narasi utuh
        arc_cap = 4096
        recall_cap = 2048
        win_nar_cap = 4096
        win_act_cap = 1024
        cur_act_cap = 4096

    # Kuota bertingkat: Pinned Canon (sev 3) terlindungi + Rolling terbaru
    active_anchors = select_tiered_anchors(
        lineage_anchors,
        max_total=eff_max_anchors,
        max_pinned=eff_max_pinned,
    )
    included_anchor_ids = {a.anchor_id for a in active_anchors}

    # Recall deterministik ke arsip lama garis keturunan (di luar jendela giliran terakhir)
    recalled_snippets = recall_lineage_archive(
        lineage_nodes=lineage_nodes,
        lineage_anchors=lineage_anchors,
        included_anchor_ids=included_anchor_ids,
        user_action=user_action,
        max_tokens=recall_cap,
        exclude_tail_turns=eff_window_turns,
    )

    raw_arc = lineage_nodes[-1].arc_summary if lineage_nodes else ""
    arc_summary = _truncate_to_token_budget(sanitize_narrative_for_window(raw_arc), arc_cap)

    recent_nodes = list(lineage_nodes[-eff_window_turns:])
    window_entries: list[tuple[int, str, str]] = [
        (
            n.turn_index,
            _truncate_to_token_budget(n.user_action.strip(), win_act_cap),
            _truncate_to_token_budget(sanitize_narrative_for_window(n.narrative_text), win_nar_cap),
        )
        for n in recent_nodes
    ]

    safe_action = _truncate_to_token_budget(user_action.strip(), cur_act_cap)

    def _assemble() -> str:
        return _format_dynamic_suffix(
            states_block=states_block,
            relations_block=relations_block,
            pulse_block=pulse_block,
            anchors=active_anchors,
            recalled_snippets=recalled_snippets,
            arc_summary=arc_summary,
            window_entries=window_entries,
            user_action=safe_action,
        )

    dynamic_suffix = _assemble()
    if enforce_limit:
        dynamic_budget = max(300, eff_max_input - static_tokens)

        # Tahap 1: perkecil panjang narasi di sliding window
        if estimate_tokens(dynamic_suffix) > dynamic_budget and window_entries:
            window_entries = [
                (ti, act, _truncate_to_token_budget(nar, 130))
                for ti, act, nar in window_entries
            ]
            dynamic_suffix = _assemble()

        # Tahap 2: perkecil ringkasan arc
        if estimate_tokens(dynamic_suffix) > dynamic_budget:
            arc_summary = _truncate_to_token_budget(arc_summary, 100)
            dynamic_suffix = _assemble()

        # Tahap 3: kurangi jendela ke 1 giliran terakhir
        if estimate_tokens(dynamic_suffix) > dynamic_budget and len(window_entries) > 1:
            window_entries = window_entries[-1:]
            dynamic_suffix = _assemble()

        # Tahap 4: pangkas jangkar ROLLING dulu (pertahankan PINNED severity=3)
        while estimate_tokens(dynamic_suffix) > dynamic_budget:
            rolling_indices = [idx for idx, a in enumerate(active_anchors) if a.severity < 3]
            if rolling_indices:
                active_anchors.pop(rolling_indices[-1])
                dynamic_suffix = _assemble()
            elif len(recalled_snippets) > 1:
                recalled_snippets.pop()
                dynamic_suffix = _assemble()
            elif len(active_anchors) > 3:
                active_anchors.pop()
                dynamic_suffix = _assemble()
            else:
                break

        # Tahap 5: pengaman keras akhir
        if estimate_tokens(dynamic_suffix) > dynamic_budget:
            dynamic_suffix = _truncate_to_token_budget(dynamic_suffix, dynamic_budget)

    dynamic_tokens = estimate_tokens(dynamic_suffix)
    total_tokens = static_tokens + dynamic_tokens

    messages = [
        {"role": "system", "content": static_prefix},
        {"role": "user", "content": dynamic_suffix},
    ]
    return CompiledContext(
        messages=messages,
        static_prefix_hash=static_hash,
        static_tokens=static_tokens,
        dynamic_tokens=dynamic_tokens,
        total_input_tokens=total_tokens,
        anchors_included=len(active_anchors),
        pinned_anchors_included=sum(1 for a in active_anchors if a.severity >= 3),
        recalled_snippets_included=len(recalled_snippets),
        window_turns_included=len(window_entries),
    )


def project_chat_skill_input_tokens(turn_index: int, effort: str = "standard") -> int:
    """Proyeksi model parametrik input/giliran chat-skill tradisional (untuk grafik Plotly)."""
    t = max(1, int(turn_index))
    base_sys = 1800
    action_tok = 50
    if effort == "low":
        per_turn_growth = 50 + 280 + 95  # 425
        checkpoint_size = 275
    else:
        per_turn_growth = 50 + 280 + 180  # 510
        checkpoint_size = 550
    checkpoints_passed = (t - 1) // 25
    return base_sys + action_tok + (t - 1) * per_turn_growth + checkpoints_passed * checkpoint_size
