"""AI Worldbuilder Blueprint Generator (Step 2 Worldbuilding v1.5 id).

Mengubah premis singkat atau draf bebas pengguna menjadi cetak biru skenario terstruktur
(`ScenarioCreateRequest`) yang siap ditinjau, diedit di Advanced, dan disetujui pengguna
sebelum masuk ke ruang simulasi.
"""

from __future__ import annotations

import re

from app.llm.client import BaseLLMClient
from app.llm.resilience import parse_and_repair_json, strip_thinking_and_fences
from app.schemas import (
    BlueprintDraftResponse,
    BlueprintGenerateRequest,
    NewActorInput,
    NewRelationInput,
    ScenarioCreateRequest,
    SegmentType,
)

_CAPITALIZED_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,15})\b")
_STOP_NAMES = {
    "Saya", "Aku", "Kamu", "Anda", "Dia", "Mereka", "Kami", "Kita",
    "Jika", "Kalau", "Ketika", "Saat", "Dalam", "Untuk", "Dengan",
    "Pada", "Dari", "Yang", "Ini", "Itu", "Ada", "Bisa", "Akan",
    "Cerita", "Simulasi", "Premis", "Dunia", "Mode", "Tahun", "Hari",
    "Jakarta", "Surabaya", "Bandung", "Indonesia", "Kampus", "Kota",
}


def _detect_segment(prompt: str, explicit: SegmentType | None) -> SegmentType:
    if explicit in ("umum", "kebijakan", "kreator"):
        return explicit
    low = prompt.lower()
    if any(k in low for k in ("kebijakan", "pemerintah", "regulasi", "publik", "dinas", "anggaran", "perda", "kampus", "tarif", "subsidi", "umkm")):
        return "kebijakan"
    if any(k in low for k in ("misteri", "detektif", "kerajaan", "fantasi", "isekai", "novel", "penyihir", "kastil", "naskah", "pembunuhan", "sci-fi", "pesawat", "kapal")):
        return "kreator"
    return "umum"


def _derive_title(prompt: str) -> str:
    first_line = prompt.strip().splitlines()[0].strip()
    for prefix in ("buatkan cerita", "buat cerita", "simulasi", "saya ingin", "saya mau", "tolong buatkan"):
        if first_line.lower().startswith(prefix):
            rest = first_line[len(prefix):].strip(" :,-.")
            if rest:
                first_line = rest
            break
    words = first_line.split()
    title = " ".join(words[:8]).strip(".,;:")
    if len(words) > 8:
        title += "..."
    return (title[:100] or "Skenario Bercabang Baru").capitalize()


def _extract_candidate_names(prompt: str) -> list[str]:
    found: list[str] = []
    for match in _CAPITALIZED_NAME_RE.finditer(prompt):
        word = match.group(1)
        if word not in _STOP_NAMES and word not in found:
            found.append(word)
        if len(found) >= 3:
            break
    return found


def _build_deterministic_blueprint(req: BlueprintGenerateRequest) -> ScenarioCreateRequest:
    """Bangun cetak biru worldbuilding kaya detail secara deterministik (offline / fallback)."""
    seg = _detect_segment(req.prompt, req.segment)
    title = _derive_title(req.prompt)
    names = _extract_candidate_names(req.prompt)

    if seg == "kebijakan":
        a1_name = names[0] if len(names) >= 1 else "Bima"
        a2_name = names[1] if len(names) >= 2 else "Ibu Ratna"
        actors = [
            NewActorInput(
                actor_id="perwakilan_warga",
                name=a1_name,
                role="Perwakilan Pihak Terdampak",
                core_identity="Kritis terhadap dampak biaya harian, memegang data lapangan, namun terbuka pada kompromi bertahap.",
                voice_anchor="Lugas, berbasis data konkret, tidak mudah terbujuk janji lisan.",
                location="Ruang Forum Uji Publik",
                short_goal="Memastikan masa transisi dan perlindungan pihak rentan",
                mood=2,
                energy=4,
                safety=3,
                social=3,
            ),
            NewActorInput(
                actor_id="koordinator_kebijakan",
                name=a2_name,
                role="Koordinator Pelaksana Kebijakan",
                core_identity="Mengutamakan keterukuran anggaran, ketertiban aturan, dan keberlanjutan program.",
                voice_anchor="Terstruktur, formal, meminta indikator evaluasi jelas.",
                location="Ruang Forum Uji Publik",
                short_goal="Menjaga jadwal implementasi tetap berjalan tanpa gejolak",
                mood=2,
                energy=4,
                safety=4,
                social=3,
            ),
        ]
        world_rules = (
            "Simulasi kebijakan eksploratif non-preskriptif (human-in-the-loop). "
            "Tunjukkan trade-off kepentingan antar-pemangku kepentingan secara realistis tanpa em-dash atau klise AI."
        )
        clocks = {"pekan_evaluasi": 4}
    elif seg == "kreator":
        a1_name = names[0] if len(names) >= 1 else "Arka"
        a2_name = names[1] if len(names) >= 2 else "Sera"
        actors = [
            NewActorInput(
                actor_id="tokoh_pendamping",
                name=a1_name,
                role="Rekan Investigasi / Pendamping Utama",
                core_identity="Observatif, teliti membaca detail kecil, namun berhati-hati membuka rahasia pribadinya.",
                voice_anchor="Tenang, deskriptif, penuh pengamatan konkret.",
                location="Latar Pembuka Kisah",
                short_goal="Mengungkap petunjuk pertama tanpa memicu kecurigaan lawan",
                mood=2,
                energy=4,
                safety=3,
                social=3,
            ),
            NewActorInput(
                actor_id="pihak_kunci",
                name=a2_name,
                role="Tokoh Kunci dengan Agenda Tersembunyi",
                core_identity="Cerdik memperhitungkan risiko dan hanya mempercayai orang yang memberi bukti nyata.",
                voice_anchor="Singkat, tajam, terkadang menyiratkan makna ganda.",
                location="Latar Pembuka Kisah",
                short_goal="Mengamankan kepentingannya sebelum tenggat berakhir",
                mood=2,
                energy=4,
                safety=3,
                social=2,
            ),
        ]
        world_rules = (
            "Fiksi imersif bergaya novel (@humanizer): tunjukkan lewat tindakan dan dialog, "
            "jaga konsistensi kausal dan sudut pandang POV, tanpa akhir moral menggurui."
        )
        clocks = {"batas_waktu_krisis": 6}
    else:
        a1_name = names[0] if len(names) >= 1 else "Raka"
        a2_name = names[1] if len(names) >= 2 else "Nadia"
        actors = [
            NewActorInput(
                actor_id="rekan_utama",
                name=a1_name,
                role="Rekan Diskusi / Mitra Utama",
                core_identity="Praktis, analitis, dan fokus pada kejelasan langkah serta pembagian tanggung jawab.",
                voice_anchor="Santai namun runtut, langsung ke inti persoalan.",
                location="Ruang Pertemuan Utama",
                short_goal="Mencapai kesepakatan kerja yang adil dan terukur",
                mood=2,
                energy=4,
                safety=4,
                social=3,
            ),
            NewActorInput(
                actor_id="pihak_penguji",
                name=a2_name,
                role="Pihak Pengambil Keputusan / Penilai",
                core_identity="Teliti memeriksa bukti, menguji konsistensi argumen, dan menghargai kejujuran.",
                voice_anchor="Tenang, tajam, mengajukan pertanyaan tindak lanjut.",
                location="Ruang Pertemuan Utama",
                short_goal="Memastikan keputusan didukung bukti dan mitigasi risiko",
                mood=2,
                energy=4,
                safety=4,
                social=3,
            ),
        ]
        world_rules = (
            "Simulasi realistis berbasis dialog dan bukti nyata. Hormati Piagam Kedaulatan Pengguna "
            "dan biarkan setiap keputusan bercabang memengaruhi kepercayaan antar-karakter."
        )
        clocks = {"batas_sesi": 5}

    relations = [
        NewRelationInput(
            source_actor_id=actors[0].actor_id,
            target_actor_id=actors[1].actor_id,
            trust=0,
            affinity=0,
            tension=2,
            relation_tag="waspada_terbuka",
        ),
        NewRelationInput(
            source_actor_id=actors[1].actor_id,
            target_actor_id=actors[0].actor_id,
            trust=1,
            affinity=0,
            tension=1,
            relation_tag="mengamati",
        ),
    ]

    first_sentence = req.prompt.strip().split(".")[0].strip()
    anchors = [first_sentence[:140]] if first_sentence else [title]

    opening = (
        f"{req.prompt.strip()}\n\n"
        f"Di {actors[0].location}, {actors[0].name} ({actors[0].role}) dan "
        f"{actors[1].name} ({actors[1].role}) sudah bersiap menghadapi situasi ini. "
        "Tentukan langkah pertama Anda untuk mulai menggerakkan alur."
    )

    return ScenarioCreateRequest(
        title=title,
        segment=seg,
        premise=req.prompt.strip()[:1500],
        world_rules=world_rules,
        opening_narrative=opening[:2500],
        opening_arc_summary=first_sentence[:280],
        actors=actors,
        initial_relations=relations,
        initial_anchors=anchors,
        ticking_clocks=clocks,
    )


async def generate_worldbuilding_blueprint(
    *,
    req: BlueprintGenerateRequest,
    client: BaseLLMClient,
    api_key: str | None = None,
) -> BlueprintDraftResponse:
    """Hasilkan draf worldbuilding terstruktur dari premis bebas pengguna (untuk ditinjau dulu)."""
    fallback_draft = _build_deterministic_blueprint(req)
    if req.llm_config.provider == "mock":
        return BlueprintDraftResponse(
            draft=fallback_draft,
            generated_by_llm=False,
            model_used="whenyhh-worldbuilder-offline",
            notes="Draf disusun otomatis dari premis Anda. Silakan tinjau, ubah di Advanced bila perlu, lalu setujui.",
        )

    schema = ScenarioCreateRequest.model_json_schema()
    sys_prompt = (
        "PERAN: Arsitek Worldbuilding Whenyhh.ai (adaptasi scenario-and-roleplay-v1-5-id Langkah 2).\n"
        "TUGAS: Ubah premis atau draf cerita pengguna menjadi JSON cetak biru skenario lengkap.\n"
        "ATURAN:\n"
        "1. Kembalikan HANYA satu objek JSON sesuai skema ScenarioCreateRequest tanpa teks tambahan.\n"
        "2. Buat 2 sampai 4 aktor kunci dengan actor_id huruf_kecil_underscore, nama, peran, "
        "core_identity (sifat, keinginan/Want, hambatan/Obstacle), voice_anchor (gaya bicara alami Indonesia), "
        "location, dan short_goal.\n"
        "3. Buat initial_relations berarah asimetris (trust -5..5, affinity -5..5, tension 0..5).\n"
        "4. Buat 1 sampai 3 initial_anchors (fakta kanon permanen S00) dan 1 ticking_clocks.\n"
        "5. Tulis opening_narrative (100-180 kata) Bahasa Indonesia alami tanpa em-dash/en-dash dan tanpa mengendalikan aksi pengguna."
    )
    user_prompt = (
        f"Premis / Draf Pengguna:\n{req.prompt}\n\n"
        f"Preferensi Kategori: {req.segment or 'otomatis'} | Mode: {req.play_mode} | Bahasa: {req.language}"
    )

    try:
        bp_timeout = 180.0 if (not req.llm_config.enforce_token_limit and req.llm_config.provider in ("ollama", "lmstudio", "custom")) else 60.0
        call_res = await client.complete(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            json_schema=schema,
            config=req.llm_config,
            api_key=api_key,
            response_format_mode="json_schema",
            timeout_sec=bp_timeout,
            max_tokens=max(1536, int(req.llm_config.max_output_tokens)),
        )
        cleaned = strip_thinking_and_fences(call_res.raw_text)
        parsed, _repaired = parse_and_repair_json(cleaned)
        if isinstance(parsed, dict):
            if req.segment in ("umum", "kebijakan", "kreator"):
                parsed["segment"] = req.segment
            if not parsed.get("actors"):
                parsed["actors"] = [a.model_dump() for a in fallback_draft.actors]
            if not parsed.get("initial_anchors"):
                parsed["initial_anchors"] = fallback_draft.initial_anchors
            if not parsed.get("ticking_clocks"):
                parsed["ticking_clocks"] = fallback_draft.ticking_clocks
            validated = ScenarioCreateRequest.model_validate(parsed)
            return BlueprintDraftResponse(
                draft=validated,
                generated_by_llm=True,
                model_used=req.llm_config.model,
                notes=f"Cetak biru worldbuilding dihasilkan oleh {req.llm_config.model}. Tinjau detail di bawah sebelum masuk ruang simulasi.",
            )
    except Exception as exc:
        return BlueprintDraftResponse(
            draft=fallback_draft,
            generated_by_llm=False,
            model_used=f"{req.llm_config.model} (fallback)",
            notes=f"Model belum mengembalikan JSON blueprint ({type(exc).__name__}); draf awal disusun otomatis agar Anda tetap bisa lanjut.",
        )

    return BlueprintDraftResponse(
        draft=fallback_draft,
        generated_by_llm=False,
        model_used=req.llm_config.model,
        notes="Draf awal siap ditinjau sebelum masuk ruang simulasi.",
    )
