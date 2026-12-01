"""Uji Suite 3 (Phase 2): Dynamic Context Compiler O(1) <= 2.200 Token & Uji Stres 100 Giliran."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.connection import get_connection, init_db
from app.engine.context_compiler import (
    MAX_INPUT_TOKENS,
    compile_turn_context,
    project_chat_skill_input_tokens,
)
from app.engine.dag_repo import (
    commit_turn,
    create_scenario_with_root,
    fork_branch,
    get_actor_cores,
    get_lineage,
    get_lineage_anchors,
    get_node_relations,
    get_node_states,
)
from app.engine.sim_pulse import generate_sim_pulse
from app.engine.state_mutator import advance_ticking_clocks
from app.llm.client import MockLLMAdapter
from app.llm.resilience import execute_turn_with_resilience
from app.schemas import (
    ActorCoreDTO,
    ActorNeedsDTO,
    ActorStateDTO,
    LLMConfig,
    RelationEdgeDTO,
    TurnResponse,
)


def _seed_o1_scenario(conn) -> tuple[str, str, str, str]:
    world_rules = (
        "Simulasi kebijakan transportasi kampus secara objektif. "
        "Hormati kedaulatan pengguna dan jaga konsistensi seluruh angka."
    )
    payload = create_scenario_with_root(
        conn,
        scenario_id="scn_o1",
        branch_id="br_o1_main",
        root_node_id="nd_o1_s0",
        title="Uji Stres 100 Giliran O(1)",
        segment="kebijakan",
        premise="Rapat maraton evaluasi kebijakan transportasi hijau kampus.",
        world_rules=world_rules,
        actor_cores=[
            ActorCoreDTO(
                actor_id="c_kantin",
                scenario_id="scn_o1",
                name="Bu Sari",
                role="Pengelola Kantin",
                core_identity="Memastikan pasokan logistik kantin tidak terhambat.",
                voice_anchor="Praktis, berbasis omzet harian.",
            ),
            ActorCoreDTO(
                actor_id="a_komuter",
                scenario_id="scn_o1",
                name="Bima",
                role="Perwakilan Komuter",
                core_identity="Menjaga keterjangkauan tarif parkir mahasiswa.",
                voice_anchor="Kritis, membawa data pengeluaran.",
            ),
            ActorCoreDTO(
                actor_id="b_keamanan",
                scenario_id="scn_o1",
                name="Pak Hendra",
                role="Unit Keamanan",
                core_identity="Menjaga ketertiban gerbang dan jalur pejalan kaki.",
                voice_anchor="Tegas, prosedural.",
            ),
        ],
        initial_states=[
            ActorStateDTO(
                node_id="nd_o1_s0",
                actor_id="a_komuter",
                location="Aula",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=3, social=3),
                short_goal="Minta transisi bertahap",
            ),
            ActorStateDTO(
                node_id="nd_o1_s0",
                actor_id="b_keamanan",
                location="Aula",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=4, social=2),
                short_goal="Kurangi kemacetan",
            ),
            ActorStateDTO(
                node_id="nd_o1_s0",
                actor_id="c_kantin",
                location="Aula",
                mood=2,
                needs=ActorNeedsDTO(energy=3, safety=3, social=4),
                short_goal="Jaga akses mobil logistik",
            ),
        ],
        initial_relations=[
            RelationEdgeDTO(
                node_id="nd_o1_s0",
                source_actor_id="a_komuter",
                target_actor_id="b_keamanan",
                trust=0,
                affinity=0,
                tension=2,
                relation_tag="tegang",
            ),
            RelationEdgeDTO(
                node_id="nd_o1_s0",
                source_actor_id="b_keamanan",
                target_actor_id="a_komuter",
                trust=1,
                affinity=0,
                tension=1,
                relation_tag="terbuka",
            ),
        ],
        opening_narrative="Rapat dimulai dengan agenda pemaparan data kemacetan gerbang.",
        initial_anchors=[("Tenggat implementasi lima pekan", 3)],
        ticking_clocks={"tenggat_pekan": 5},
        rng_seed=777,
    )
    return payload.scenario.scenario_id, payload.active_branch_id, payload.head_node_id, world_rules


class TestContextCompilerO1(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "o1_test.db"
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)
        self.sid, self.bid, self.s0, self.world_rules = _seed_o1_scenario(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_01_hundred_turn_stress_test_stays_under_2200_tokens_with_prefix_stability(self) -> None:
        mock_client = MockLLMAdapter()
        cfg = LLMConfig(provider="mock", base_url="mock://local", model="whenyhh-mock-v1")
        cores = get_actor_cores(self.conn, self.sid)

        curr_node_id = self.s0
        prefix_hashes: set[str] = set()
        tokens_at: dict[int, int] = {}

        for turn in range(1, 101):
            lineage = get_lineage(self.conn, curr_node_id)
            states = get_node_states(self.conn, curr_node_id)
            rels = get_node_relations(self.conn, curr_node_id)
            anchors = get_lineage_anchors(self.conn, curr_node_id, active_only=True)
            clocks = lineage[-1].ticking_clocks

            pulse = generate_sim_pulse(
                rng_seed=777,
                parent_node_id=curr_node_id,
                turn_index=turn,
                actor_states=states,
                relation_edges=rels,
                ticking_clocks=clocks,
            )

            compiled = compile_turn_context(
                world_rules=self.world_rules,
                actor_cores=cores,
                actor_states=states,
                relation_edges=rels,
                lineage_anchors=anchors,
                lineage_nodes=lineage,
                sim_pulse=pulse,
                ticking_clocks=clocks,
                user_action=f"Ajukan kompromi tahap ke-{turn} dengan evaluasi mingguan.",
            )

            self.assertLessEqual(
                compiled.total_input_tokens,
                MAX_INPUT_TOKENS,
                msg=f"Token melampaui plafon di S{turn}: {compiled.total_input_tokens}",
            )
            prefix_hashes.add(compiled.static_prefix_hash)
            if turn in (1, 10, 50, 100):
                tokens_at[turn] = compiled.total_input_tokens

            out = asyncio.run(
                execute_turn_with_resilience(
                    client=mock_client,
                    messages=compiled.messages,
                    config=cfg,
                    previous_arc_summary=lineage[-1].arc_summary,
                )
            )
            self.assertFalse(out.is_fallback)

            next_clocks = advance_ticking_clocks(clocks, pulse.clock_decrements)
            res = commit_turn(
                self.conn,
                scenario_id=self.sid,
                branch_id=self.bid,
                parent_node_id=curr_node_id,
                user_action=f"Ajukan kompromi tahap ke-{turn} dengan evaluasi mingguan.",
                turn_response=out.turn_response,
                ticking_clocks=next_clocks,
                sim_pulse_seed=pulse.seed_key,
                prompt_tokens=compiled.total_input_tokens,
                completion_tokens=out.completion_tokens,
                latency_ms=out.latency_ms,
            )
            curr_node_id = res.node.node_id

        self.assertEqual(len(prefix_hashes), 1)
        self.assertLessEqual(tokens_at[10], MAX_INPUT_TOKENS)
        self.assertLessEqual(tokens_at[50], MAX_INPUT_TOKENS)
        self.assertLessEqual(tokens_at[100], MAX_INPUT_TOKENS)
        self.assertGreater(project_chat_skill_input_tokens(100, "standard"), 50000)

    def test_02_static_prefix_is_order_independent_for_actor_cores(self) -> None:
        cores = get_actor_cores(self.conn, self.sid)
        reversed_cores = list(reversed(cores))
        states = get_node_states(self.conn, self.s0)
        rels = get_node_relations(self.conn, self.s0)
        lineage = get_lineage(self.conn, self.s0)
        pulse = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=self.s0,
            turn_index=1,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={"tenggat_pekan": 5},
        )

        c1 = compile_turn_context(
            world_rules=self.world_rules,
            actor_cores=cores,
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=[],
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={"tenggat_pekan": 5},
            user_action="Buka sesi",
        )
        c2 = compile_turn_context(
            world_rules=self.world_rules,
            actor_cores=reversed_cores,
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=[],
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={"tenggat_pekan": 5},
            user_action="Buka sesi",
        )
        self.assertEqual(c1.static_prefix_hash, c2.static_prefix_hash)
        self.assertEqual(c1.messages[0]["content"], c2.messages[0]["content"])

    def test_03_sliding_window_strips_json_deltas_and_heartbeat_artifacts(self) -> None:
        dirty_narrative = (
            "Rapat berlanjut tenang. "
            '```json {"actor_deltas": [{"actor_id": "a_komuter"}]} ``` '
            "⚓ Heartbeat palsu yang tidak boleh masuk.\n"
            "🌿 Cabang palsu yang tidak boleh masuk.\n"
            "<think>monolog internal tersembunyi</think>"
        )
        r1 = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Tes sanitasi window",
            turn_response=TurnResponse(
                narrative=dirty_narrative,
                actor_deltas=[],
                relation_deltas=[],
                new_anchor=None,
                updated_arc_summary="Ringkasan bersih.",
                suggested_choices=["Lanjut"],
            ),
        )
        lineage = get_lineage(self.conn, r1.node.node_id)
        states = get_node_states(self.conn, r1.node.node_id)
        rels = get_node_relations(self.conn, r1.node.node_id)
        pulse = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=r1.node.node_id,
            turn_index=2,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={},
        )
        compiled = compile_turn_context(
            world_rules=self.world_rules,
            actor_cores=get_actor_cores(self.conn, self.sid),
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=[],
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={},
            user_action="Langkah berikutnya",
        )
        dynamic_text = compiled.messages[1]["content"]
        self.assertIn("Rapat berlanjut tenang.", dynamic_text)
        self.assertNotIn("actor_deltas", dynamic_text)
        self.assertNotIn("Heartbeat palsu", dynamic_text)
        self.assertNotIn("Cabang palsu", dynamic_text)
        self.assertNotIn("monolog internal tersembunyi", dynamic_text)

    def test_04_sim_pulse_is_deterministic_for_identical_seed_and_branch_point(self) -> None:
        states = get_node_states(self.conn, self.s0)
        rels = get_node_relations(self.conn, self.s0)
        p1 = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=self.s0,
            turn_index=3,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={"tenggat_pekan": 2},
            intensity=7,
        )
        p2 = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=self.s0,
            turn_index=3,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={"tenggat_pekan": 2},
            intensity=7,
        )
        self.assertEqual(p1, p2)
        self.assertEqual(p1.seed_key, f"777:{self.s0}:3")
        self.assertEqual(p1.clock_decrements, {"tenggat_pekan": 1})

    def test_05_compiled_context_isolates_branch_anchors_completely(self) -> None:
        r1a = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Tarif langsung",
            turn_response=TurnResponse(
                narrative="Protes komuter pecah.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="FAKTA_KHUSUS_MAIN: Petisi penolakan 800 mahasiswa",
                updated_arc_summary="Protes pecah.",
                suggested_choices=["A"],
            ),
        )
        br_b = fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="subsidi")
        r1b = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=br_b.branch_id,
            parent_node_id=self.s0,
            user_action="Subsidi bertahap",
            turn_response=TurnResponse(
                narrative="Komuter menyetujui uji coba.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="FAKTA_KHUSUS_SUBSIDI: Uji coba gratis 14 hari disepakati",
                updated_arc_summary="Uji coba disepakati.",
                suggested_choices=["B"],
            ),
        )

        lineage_b = get_lineage(self.conn, r1b.node.node_id)
        anchors_b = get_lineage_anchors(self.conn, r1b.node.node_id, active_only=True)
        pulse_b = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=r1b.node.node_id,
            turn_index=2,
            actor_states=get_node_states(self.conn, r1b.node.node_id),
            relation_edges=get_node_relations(self.conn, r1b.node.node_id),
            ticking_clocks={},
        )
        compiled_b = compile_turn_context(
            world_rules=self.world_rules,
            actor_cores=get_actor_cores(self.conn, self.sid),
            actor_states=get_node_states(self.conn, r1b.node.node_id),
            relation_edges=get_node_relations(self.conn, r1b.node.node_id),
            lineage_anchors=anchors_b,
            lineage_nodes=lineage_b,
            sim_pulse=pulse_b,
            ticking_clocks={},
            user_action="Tinjau hasil minggu pertama",
        )
        prompt_b = compiled_b.messages[1]["content"]
        self.assertIn("FAKTA_KHUSUS_SUBSIDI", prompt_b)
        self.assertNotIn("FAKTA_KHUSUS_MAIN", prompt_b)
        self.assertNotEqual(r1a.node.node_id, r1b.node.node_id)


    def test_06_extended_conversation_config_pov_pace_boundaries_stays_under_o1_ceiling(self) -> None:
        states = get_node_states(self.conn, self.s0)
        rels = get_node_relations(self.conn, self.s0)
        lineage = get_lineage(self.conn, self.s0)
        pulse = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=self.s0,
            turn_index=1,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={"tenggat_pekan": 5},
        )
        compiled = compile_turn_context(
            world_rules=self.world_rules,
            premise="Premis awal pengujian konfigurasi percakapan penuh.",
            play_mode="rp",
            pov="third",
            pace=4,
            response_length="long",
            language="bilingual",
            boundaries="Hindari kekerasan fisik; fokus pada diplomasi berbasis bukti.",
            effort="xhigh",
            actor_cores=get_actor_cores(self.conn, self.sid),
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=[],
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={"tenggat_pekan": 5},
            user_action="Ajukan rancangan kompromi tertulis.",
        )
        self.assertLessEqual(compiled.total_input_tokens, MAX_INPUT_TOKENS)
        sys_msg = compiled.messages[0]["content"]
        self.assertIn("MODE RP", sys_msg)
        self.assertIn("Effort=xhigh", sys_msg)
        self.assertIn("Tempo=4/5", sys_msg)
        self.assertIn("BATASAN KONTEN PENGGUNA", sys_msg)
        self.assertIn("Hindari kekerasan fisik", sys_msg)


    def test_07_high_vram_custom_input_ceiling_window_and_anchors_scale_cleanly(self) -> None:
        conn = get_connection(self.db_path)
        try:
            cores = get_actor_cores(conn, self.sid)
            curr = self.s0
            for i in range(1, 10):
                turn_resp = TurnResponse(
                    narrative=(
                        f"Adegan ke-{i}: pembicaraan mendalam mengenai rincian teknis dan evaluasi kebijakan "
                        "berjalan dengan argumen baru dari seluruh pihak yang hadir di ruang pertemuan."
                    ),
                    actor_deltas=[],
                    relation_deltas=[],
                    new_anchor=f"Fakta penting giliran {i} tercatat di risalah rapat",
                    updated_arc_summary=f"Ringkasan alur sampai giliran {i}.",
                    suggested_choices=["Opsi 1", "Opsi 2", "Opsi 3"],
                )
                res = commit_turn(
                    conn,
                    scenario_id=self.sid,
                    branch_id=self.bid,
                    parent_node_id=curr,
                    user_action=f"Aksi analisis mendalam ke-{i}",
                    turn_response=turn_resp,
                )
                curr = res.node.node_id

            lineage = get_lineage(conn, curr)
            states = get_node_states(conn, curr)
            rels = get_node_relations(conn, curr)
            anchors = get_lineage_anchors(conn, curr)
            pulse = generate_sim_pulse(
                rng_seed=42,
                parent_node_id=curr,
                turn_index=10,
                actor_states=states,
                relation_edges=rels,
                ticking_clocks={},
            )

            compiled = compile_turn_context(
                world_rules="Aturan simulasi workstation 24GB VRAM.",
                premise="Premis panjang uji workstation.",
                actor_cores=cores,
                actor_states=states,
                relation_edges=rels,
                lineage_anchors=anchors,
                lineage_nodes=lineage,
                sim_pulse=pulse,
                ticking_clocks={},
                user_action="Evaluasi seluruh keputusan 6 giliran terakhir.",
                max_input_tokens=10000,
                sliding_window_turns=6,
                max_anchors=20,
            )
            self.assertLessEqual(compiled.total_input_tokens, 10000)
            self.assertEqual(compiled.window_turns_included, 6)
            self.assertGreaterEqual(compiled.anchors_included, 9)
        finally:
            conn.close()


    def test_08_enforce_limit_false_preserves_full_local_context_without_clipping(self) -> None:
        states = get_node_states(self.conn, self.s0)
        rels = get_node_relations(self.conn, self.s0)
        lineage = get_lineage(self.conn, self.s0)
        pulse = generate_sim_pulse(
            rng_seed=777,
            parent_node_id=self.s0,
            turn_index=1,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={"tenggat_pekan": 5},
        )
        long_action = " ".join(["Langkah investigasi mendetail nomor" + str(i) for i in range(45)])
        compiled = compile_turn_context(
            world_rules=self.world_rules,
            actor_cores=get_actor_cores(self.conn, self.sid),
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=get_lineage_anchors(self.conn, self.s0),
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={"tenggat_pekan": 5},
            user_action=long_action,
            max_input_tokens=1200,
            enforce_limit=False,
        )
        self.assertGreater(compiled.total_input_tokens, 0)
        self.assertIn("nomor44", compiled.messages[1]["content"])


if __name__ == "__main__":
    unittest.main()
