"""Generator Sim Pulse & Ticking Clock deterministik ber-seed (murni Python).

Aturan arsitektur:
- Wajib memakai instance lokal random.Random(seed_key), BUKAN modul global random,
  sehingga percabangan ulang dari simpul yang sama selalu deterministik.
- Mematuhi Piagam Kedaulatan Pengguna: Sim Pulse hanya menciptakan tekanan
  eksternal, reaksi NPC, atau perubahan situasi dunia, TIDAK pernah memutuskan
  pilihan/perasaan karakter pengguna.
"""

from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Sequence

from app.schemas import ActorStateDTO, RelationEdgeDTO


@dataclass(frozen=True)
class SimPulseResult:
    seed_key: str
    directive: str
    clock_decrements: dict[str, int]
    pressure_level: str  # "tenang" | "waspada" | "kritis"


def generate_sim_pulse(
    *,
    rng_seed: int,
    parent_node_id: str,
    turn_index: int,
    actor_states: Sequence[ActorStateDTO],
    relation_edges: Sequence[RelationEdgeDTO],
    ticking_clocks: dict[str, int],
    intensity: int = 5,
) -> SimPulseResult:
    """Bangkitkan denyut simulasi dunia deterministik untuk giliran berikutnya."""
    clamped_intensity = max(1, min(10, int(intensity)))
    seed_key = f"{rng_seed}:{parent_node_id}:{turn_index}"
    rng = random.Random(seed_key)

    signals: list[str] = []
    pressure_score = 0

    # 1. Periksa Ticking Clocks yang masih berjalan
    clock_decrements: dict[str, int] = {}
    for clock_name in sorted(ticking_clocks.keys()):
        remaining = int(ticking_clocks[clock_name])
        if remaining > 0:
            clock_decrements[clock_name] = 1
            after_tick = remaining - 1
            if after_tick == 0:
                signals.append(f"Tenggat '{clock_name}' mencapai batas akhir (0).")
                pressure_score += 2
            elif after_tick <= 2:
                signals.append(f"Tenggat '{clock_name}' mendesak (sisa {after_tick}).")
                pressure_score += 1

    # 2. Periksa kebutuhan rendah atau suasana hati tertekan pada NPC
    strained_actors = [
        st for st in sorted(actor_states, key=lambda s: s.actor_id)
        if st.mood == 1 or st.needs.energy <= 2 or st.needs.safety <= 2
    ]
    if strained_actors:
        picked = rng.choice(strained_actors)
        signals.append(
            f"Aktor '{picked.actor_id}' berada dalam tekanan (mood={picked.mood}, "
            f"energi={picked.needs.energy}, aman={picked.needs.safety}); tunjukkan lewat sikap bicara."
        )
        pressure_score += 1

    # 3. Periksa sisi relasi dengan ketegangan tinggi (>= 3) atau kepercayaan rendah (<= -2)
    tense_edges = [
        e for e in sorted(relation_edges, key=lambda r: (r.source_actor_id, r.target_actor_id))
        if e.tension >= 3 or e.trust <= -2
    ]
    if tense_edges:
        picked_edge = rng.choice(tense_edges)
        signals.append(
            f"Relasi searah {picked_edge.source_actor_id}->{picked_edge.target_actor_id} "
            f"tegang (trust={picked_edge.trust}, tension={picked_edge.tension})."
        )
        pressure_score += 1

    # 4. Kejadian eksternal ringan berbasis probabilitas deterministik dan intensitas
    roll = rng.random()
    threshold = 0.15 + (clamped_intensity * 0.04)
    if roll < threshold:
        ambient_events = [
            "Muncul informasi lapangan baru yang menguji konsistensi argumen para aktor.",
            "Seorang aktor otonom mengajukan syarat tambahan atau klarifikasi mendadak.",
            "Tekanan waktu membuat pihak yang skeptis meminta bukti konkret sekarang.",
            "Dinamika latar berubah halus sehingga aktor mengubah taktik komunikasi.",
        ]
        signals.append(rng.choice(ambient_events))

    if not signals:
        signals.append("Situasi berkembang alami mengikuti aksi pengguna tanpa kejutan paksa.")

    if pressure_score >= 3:
        pressure_level = "kritis"
    elif pressure_score >= 1:
        pressure_level = "waspada"
    else:
        pressure_level = "tenang"

    directive = f"[SimPulse {pressure_level.upper()} | intensitas={clamped_intensity}/10] " + " ".join(signals[:3])
    return SimPulseResult(
        seed_key=seed_key,
        directive=directive,
        clock_decrements=clock_decrements,
        pressure_level=pressure_level,
    )
