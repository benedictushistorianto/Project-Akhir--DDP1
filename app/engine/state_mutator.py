"""Mutator status karakter, relasi asimetris, dan Jangkar Kausal (murni Python).

Seluruh fungsi di modul ini bebas efek samping database sehingga mudah diuji
secara terisolasi dan menjamin:
1. actor_cores tidak pernah diubah.
2. Relasi berarah bersifat asimetris: (A -> B) tidak pernah memengaruhi (B -> A).
3. Seluruh angka dipangkas deterministik ke batas valid tabel SQLite STRICT.
4. actor_id hasil halusinasi LLM (tidak ada di actor_cores) diabaikan secara aman.
"""

from __future__ import annotations

import uuid
from typing import Iterable

from app.schemas import (
    ActorNeedsDTO,
    ActorStateDTO,
    CausalAnchorDTO,
    RelationEdgeDTO,
    TurnResponse,
)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def apply_turn_deltas(
    *,
    new_node_id: str,
    valid_actor_ids: Iterable[str],
    parent_states: Iterable[ActorStateDTO],
    parent_relations: Iterable[RelationEdgeDTO],
    turn_response: TurnResponse,
) -> tuple[list[ActorStateDTO], list[RelationEdgeDTO]]:
    """Hitung snapshot state & relasi baru berdasarkan state induk + delta LLM."""
    valid_ids = set(valid_actor_ids)

    # 1. Bawa seluruh state induk untuk aktor terdaftar (carry-over deterministik)
    state_map: dict[str, ActorStateDTO] = {}
    for st in parent_states:
        if st.actor_id in valid_ids:
            state_map[st.actor_id] = ActorStateDTO(
                node_id=new_node_id,
                actor_id=st.actor_id,
                location=st.location,
                mood=st.mood,
                needs=ActorNeedsDTO(
                    energy=st.needs.energy,
                    safety=st.needs.safety,
                    social=st.needs.social,
                ),
                short_goal=st.short_goal,
            )

    # 2. Terapkan actor_deltas hanya untuk actor_id yang sah
    for delta in turn_response.actor_deltas:
        if delta.actor_id not in valid_ids:
            continue

        prev = state_map.get(delta.actor_id)
        if prev is None:
            prev = ActorStateDTO(
                node_id=new_node_id,
                actor_id=delta.actor_id,
                location="lokasi_awal",
                mood=2,
                needs=ActorNeedsDTO(energy=3, safety=3, social=3),
                short_goal="",
            )

        next_needs = ActorNeedsDTO(
            energy=_clamp(prev.needs.energy + delta.energy_delta, 1, 5),
            safety=_clamp(prev.needs.safety + delta.safety_delta, 1, 5),
            social=_clamp(prev.needs.social + delta.social_delta, 1, 5),
        )
        state_map[delta.actor_id] = ActorStateDTO(
            node_id=new_node_id,
            actor_id=delta.actor_id,
            location=delta.location if delta.location else prev.location,
            mood=_clamp(delta.mood, 1, 3),
            needs=next_needs,
            short_goal=delta.short_goal if delta.short_goal else prev.short_goal,
        )

    # 3. Bawa seluruh sisi relasi berarah dari simpul induk
    rel_map: dict[tuple[str, str], RelationEdgeDTO] = {}
    for edge in parent_relations:
        if (
            edge.source_actor_id in valid_ids
            and edge.target_actor_id in valid_ids
            and edge.source_actor_id != edge.target_actor_id
        ):
            key = (edge.source_actor_id, edge.target_actor_id)
            rel_map[key] = RelationEdgeDTO(
                node_id=new_node_id,
                source_actor_id=edge.source_actor_id,
                target_actor_id=edge.target_actor_id,
                trust=edge.trust,
                affinity=edge.affinity,
                tension=edge.tension,
                relation_tag=edge.relation_tag,
            )

    # 4. Terapkan relation_deltas secara SEARAH (A -> B tidak mengubah B -> A)
    for rdelta in turn_response.relation_deltas:
        src = rdelta.source_actor_id
        dst = rdelta.target_actor_id
        if src not in valid_ids or dst not in valid_ids or src == dst:
            continue

        key = (src, dst)
        prev_edge = rel_map.get(key)
        base_trust = prev_edge.trust if prev_edge else 0
        base_affinity = prev_edge.affinity if prev_edge else 0
        base_tension = prev_edge.tension if prev_edge else 0
        base_tag = prev_edge.relation_tag if prev_edge else ""

        rel_map[key] = RelationEdgeDTO(
            node_id=new_node_id,
            source_actor_id=src,
            target_actor_id=dst,
            trust=_clamp(base_trust + rdelta.trust_delta, -5, 5),
            affinity=_clamp(base_affinity + rdelta.affinity_delta, -5, 5),
            tension=_clamp(base_tension + rdelta.tension_delta, 0, 5),
            relation_tag=rdelta.relation_tag if rdelta.relation_tag else base_tag,
        )

    next_states = [state_map[aid] for aid in sorted(state_map.keys())]
    next_relations = [rel_map[k] for k in sorted(rel_map.keys())]
    return next_states, next_relations


def build_causal_anchor(
    *,
    scenario_id: str,
    origin_node_id: str,
    anchor_text: str | None,
    severity: int = 2,
    anchor_id: str | None = None,
) -> CausalAnchorDTO | None:
    """Bangun objek CausalAnchorDTO bila ada fakta kausal baru yang tidak kosong."""
    if not anchor_text or not anchor_text.strip():
        return None
    words = anchor_text.strip().split()
    normalized = " ".join(words[:18])
    return CausalAnchorDTO(
        anchor_id=anchor_id or f"anc_{uuid.uuid4().hex[:12]}",
        scenario_id=scenario_id,
        origin_node_id=origin_node_id,
        anchor_text=normalized,
        severity=_clamp(severity, 1, 3),
        is_active=True,
    )


def advance_ticking_clocks(
    parent_clocks: dict[str, int],
    decrements: dict[str, int] | None = None,
) -> dict[str, int]:
    """Salin & perbarui Ticking Clocks secara deterministik tanpa mengubah dict induk."""
    updated = {k: max(0, int(v)) for k, v in parent_clocks.items()}
    if decrements:
        for name, dec in decrements.items():
            if name in updated:
                updated[name] = max(0, updated[name] - int(dec))
    return updated
