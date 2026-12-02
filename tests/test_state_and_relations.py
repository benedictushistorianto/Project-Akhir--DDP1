"""Uji Suite 2 (Phase 2): Core vs State, Relasi Asimetris, Clamping, & Isolasi Jangkar."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.connection import get_connection, init_db
from app.engine.dag_repo import (
    commit_turn,
    create_scenario_with_root,
    fork_branch,
    get_actor_cores,
    get_lineage_anchors,
)
from app.engine.state_mutator import advance_ticking_clocks
from app.schemas import (
    ActorCoreDTO,
    ActorNeedsDTO,
    ActorStateDelta,
    ActorStateDTO,
    RelationDelta,
    RelationEdgeDTO,
    TurnResponse,
)


def _seed_rel_scenario(conn) -> tuple[str, str, str]:
    payload = create_scenario_with_root(
        conn,
        scenario_id="scn_rel",
        branch_id="br_main_rel",
        root_node_id="nd_s0_rel",
        title="Krisis Dana Kepanitiaan",
        segment="umum",
        premise="Bendahara menghadapi tawaran dana talangan kilat.",
        world_rules="Aktor merespons secara realistis terhadap transparansi keuangan.",
        actor_cores=[
            ActorCoreDTO(
                actor_id="ketua",
                scenario_id="scn_rel",
                name="Nadia",
                role="Ketua Panitia",
                core_identity="Mengutamakan integritas dan keselamatan organisasi.",
                voice_anchor="Tenang, terstruktur.",
            ),
            ActorCoreDTO(
                actor_id="vendor",
                scenario_id="scn_rel",
                name="Roni",
                role="Sales Vendor Panggung",
                core_identity="Mengejar DP cepat dan memanfaatkan urgensi tenggat.",
                voice_anchor="Persuasif, mendesak.",
            ),
        ],
        initial_states=[
            ActorStateDTO(
                node_id="nd_s0_rel",
                actor_id="ketua",
                location="Sekretariat",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=4, social=3),
                short_goal="Memeriksa kas panitia",
            ),
            ActorStateDTO(
                node_id="nd_s0_rel",
                actor_id="vendor",
                location="Sekretariat",
                mood=2,
                needs=ActorNeedsDTO(energy=3, safety=3, social=3),
                short_goal="Menagih DP 50%",
            ),
        ],
        initial_relations=[
            RelationEdgeDTO(
                node_id="nd_s0_rel",
                source_actor_id="ketua",
                target_actor_id="vendor",
                trust=0,
                affinity=0,
                tension=1,
                relation_tag="netral",
            ),
            RelationEdgeDTO(
                node_id="nd_s0_rel",
                source_actor_id="vendor",
                target_actor_id="ketua",
                trust=0,
                affinity=0,
                tension=1,
                relation_tag="netral",
            ),
        ],
        opening_narrative="Rapat evaluasi kas dibuka.",
        initial_anchors=[("Kas panitia defisit Rp4 juta", 3)],
        ticking_clocks={"hari_acara": 7},
    )
    return payload.scenario.scenario_id, payload.active_branch_id, payload.head_node_id


class TestStateAndRelations(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "rel_test.db"
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)
        self.sid, self.bid, self.s0 = _seed_rel_scenario(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_01_actor_cores_remain_immutable_across_turns(self) -> None:
        cores_before = [c.model_dump() for c in get_actor_cores(self.conn, self.sid)]
        commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Tolak tawaran talangan mencurigakan",
            turn_response=TurnResponse(
                narrative="Nadia menyetujui penolakan tersebut.",
                actor_deltas=[
                    ActorStateDelta(
                        actor_id="ketua",
                        location="Ruang Audit",
                        mood=3,
                        energy_delta=-1,
                        safety_delta=1,
                        social_delta=1,
                        short_goal="Cari sponsor resmi",
                    )
                ],
                relation_deltas=[],
                new_anchor=None,
                updated_arc_summary="Talangan ditolak.",
                suggested_choices=["Opsi 1"],
            ),
        )
        cores_after = [c.model_dump() for c in get_actor_cores(self.conn, self.sid)]
        self.assertEqual(cores_before, cores_after)
        self.assertEqual([c["actor_id"] for c in cores_after], ["ketua", "vendor"])

    def test_02_directed_relations_are_strictly_asymmetric(self) -> None:
        res = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Verifikasi rekening vendor di CekRekening.id",
            turn_response=TurnResponse(
                narrative="Roni tampak gelisah, sementara Nadia mulai curiga.",
                actor_deltas=[],
                relation_deltas=[
                    RelationDelta(
                        source_actor_id="ketua",
                        target_actor_id="vendor",
                        trust_delta=-2,
                        affinity_delta=-1,
                        tension_delta=2,
                        relation_tag="curiga_penipuan",
                    )
                ],
                new_anchor=None,
                updated_arc_summary="Ketua mencurigai vendor.",
                suggested_choices=["Opsi 1"],
            ),
        )

        edge_kv = next(
            e for e in res.relation_edges if e.source_actor_id == "ketua" and e.target_actor_id == "vendor"
        )
        edge_vk = next(
            e for e in res.relation_edges if e.source_actor_id == "vendor" and e.target_actor_id == "ketua"
        )
        # ketua -> vendor berubah
        self.assertEqual(edge_kv.trust, -2)
        self.assertEqual(edge_kv.affinity, -1)
        self.assertEqual(edge_kv.tension, 3)
        self.assertEqual(edge_kv.relation_tag, "curiga_penipuan")
        # vendor -> ketua tetap utuh seperti S0
        self.assertEqual(edge_vk.trust, 0)
        self.assertEqual(edge_vk.affinity, 0)
        self.assertEqual(edge_vk.tension, 1)
        self.assertEqual(edge_vk.relation_tag, "netral")

    def test_03_cumulative_deltas_clamp_within_strict_bounds(self) -> None:
        curr = self.s0
        # Jalankan 5 giliran dengan delta ekstrem +2 / -2 terus-menerus
        for i in range(5):
            res = commit_turn(
                self.conn,
                scenario_id=self.sid,
                branch_id=self.bid,
                parent_node_id=curr,
                user_action=f"Langkah intens {i}",
                turn_response=TurnResponse(
                    narrative="Tekanan terus meningkat.",
                    actor_deltas=[
                        ActorStateDelta(
                            actor_id="ketua",
                            location="Sekretariat",
                            mood=3,
                            energy_delta=-2,
                            safety_delta=2,
                            social_delta=2,
                            short_goal="Bertahan",
                        )
                    ],
                    relation_deltas=[
                        RelationDelta(
                            source_actor_id="ketua",
                            target_actor_id="vendor",
                            trust_delta=-2,
                            affinity_delta=2,
                            tension_delta=2,
                            relation_tag="kritis",
                        )
                    ],
                    new_anchor=None,
                    updated_arc_summary="Eskalasi.",
                    suggested_choices=["A"],
                ),
            )
            curr = res.node.node_id

        ketua_st = next(s for s in res.actor_states if s.actor_id == "ketua")
        self.assertEqual(ketua_st.needs.energy, 1)  # floor 1
        self.assertEqual(ketua_st.needs.safety, 5)  # cap 5
        self.assertEqual(ketua_st.needs.social, 5)  # cap 5

        edge_kv = next(
            e for e in res.relation_edges if e.source_actor_id == "ketua" and e.target_actor_id == "vendor"
        )
        self.assertEqual(edge_kv.trust, -5)     # floor -5
        self.assertEqual(edge_kv.affinity, 5)   # cap +5
        self.assertEqual(edge_kv.tension, 5)    # cap 5

    def test_04_hallucinated_actor_id_and_self_loop_ignored_safely(self) -> None:
        res = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Tanya saksi tak dikenal",
            turn_response=TurnResponse(
                narrative="Ada suara di lorong.",
                actor_deltas=[
                    ActorStateDelta(
                        actor_id="aktor_halusinasi_99",
                        location="Entah",
                        mood=1,
                        energy_delta=-2,
                        safety_delta=-2,
                        social_delta=-2,
                        short_goal="Fiktif",
                    )
                ],
                relation_deltas=[
                    RelationDelta(
                        source_actor_id="aktor_halusinasi_99",
                        target_actor_id="ketua",
                        trust_delta=-2,
                        affinity_delta=-2,
                        tension_delta=2,
                        relation_tag="fiktif",
                    ),
                    RelationDelta(
                        source_actor_id="ketua",
                        target_actor_id="ketua",
                        trust_delta=2,
                        affinity_delta=2,
                        tension_delta=0,
                        relation_tag="self_loop_ilegal",
                    ),
                ],
                new_anchor=None,
                updated_arc_summary="Tidak ada mutasi liar.",
                suggested_choices=["Lanjut"],
            ),
        )
        self.assertEqual([s.actor_id for s in res.actor_states], ["ketua", "vendor"])
        self.assertEqual(len(res.relation_edges), 2)
        for edge in res.relation_edges:
            self.assertNotEqual(edge.source_actor_id, edge.target_actor_id)
            self.assertIn(edge.source_actor_id, {"ketua", "vendor"})

    def test_05_causal_anchors_strictly_isolated_between_branches(self) -> None:
        # S1 bersama di main: lahirkan jangkar bersama
        r1 = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Catat nomor rekening vendor",
            turn_response=TurnResponse(
                narrative="Nomor rekening dicatat.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="Rekening vendor dicatat untuk verifikasi bersama",
                updated_arc_summary="Rekening dicatat.",
                suggested_choices=["A"],
            ),
        )
        # Cabang A (main) lanjut ke S2a dengan jangkar khusus Cabang A
        r2a = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=r1.node.node_id,
            user_action="Transfer DP tanpa cek",
            turn_response=TurnResponse(
                narrative="Dana hilang dibawa kabur.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="CABANG_A: Dana panitia terlanjur ditransfer ke penipu",
                updated_arc_summary="Tertipu.",
                suggested_choices=["Lapor"],
            ),
        )

        # Fork dari S1 menjadi Cabang B dan buat jangkar khusus Cabang B
        br_b = fork_branch(self.conn, scenario_id=self.sid, from_node_id=r1.node.node_id, new_branch_name="jalur-aman")
        r2b = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=br_b.branch_id,
            parent_node_id=r1.node.node_id,
            user_action="Lapor ke IASC OJK dan batalkan kontrak",
            turn_response=TurnResponse(
                narrative="Kontrak dibatalkan sebelum transfer.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="CABANG_B: Kontrak dibatalkan dan dana panitia selamat",
                updated_arc_summary="Dana selamat.",
                suggested_choices=["Cari vendor resmi"],
            ),
        )

        anchors_a = [a.anchor_text for a in get_lineage_anchors(self.conn, r2a.node.node_id)]
        anchors_b = [a.anchor_text for a in get_lineage_anchors(self.conn, r2b.node.node_id)]

        # Kedua cabang mewarisi jangkar S0 dan S1
        self.assertIn("Kas panitia defisit Rp4 juta", anchors_a)
        self.assertIn("Kas panitia defisit Rp4 juta", anchors_b)
        self.assertIn("Rekening vendor dicatat untuk verifikasi bersama", anchors_a)
        self.assertIn("Rekening vendor dicatat untuk verifikasi bersama", anchors_b)

        # Jangkar Cabang A dan B tidak boleh saling mencemari
        self.assertIn("CABANG_A: Dana panitia terlanjur ditransfer ke penipu", anchors_a)
        self.assertNotIn("CABANG_A: Dana panitia terlanjur ditransfer ke penipu", anchors_b)
        self.assertIn("CABANG_B: Kontrak dibatalkan dan dana panitia selamat", anchors_b)
        self.assertNotIn("CABANG_B: Kontrak dibatalkan dan dana panitia selamat", anchors_a)

    def test_06_fallback_noop_preserves_parent_state_and_marks_flag(self) -> None:
        res = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Coba aksi saat LLM timeout",
            turn_response=TurnResponse(
                narrative="Model lokal sedang sibuk. Status dunia dipertahankan aman.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor=None,
                updated_arc_summary="Status dipertahankan.",
                suggested_choices=["Coba lagi"],
            ),
            is_fallback=True,
            fallback_notice="Deterministic Safe Fallback aktif: respons LLM tidak valid.",
        )
        self.assertTrue(res.node.is_fallback)
        self.assertIsNotNone(res.fallback_notice)
        ketua_st = next(s for s in res.actor_states if s.actor_id == "ketua")
        self.assertEqual(ketua_st.mood, 2)
        self.assertEqual(ketua_st.needs.energy, 4)

    def test_07_unmentioned_actor_carries_over_and_ticking_clocks_do_not_mutate_parent(self) -> None:
        parent_clocks = {"hari_acara": 7, "deadline_dp": 1}
        next_clocks = advance_ticking_clocks(parent_clocks, {"hari_acara": 1, "deadline_dp": 5})
        # Parent dict tidak termutasi dan nilai floor 0
        self.assertEqual(parent_clocks, {"hari_acara": 7, "deadline_dp": 1})
        self.assertEqual(next_clocks, {"hari_acara": 6, "deadline_dp": 0})

        res = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Berdiskusi berdua dengan Nadia",
            turn_response=TurnResponse(
                narrative="Nadia mencatat rencana sponsor, Roni tidak ikut bicara.",
                actor_deltas=[
                    ActorStateDelta(
                        actor_id="ketua",
                        location="Kantin",
                        mood=3,
                        energy_delta=0,
                        safety_delta=0,
                        social_delta=0,
                        short_goal="Hubungi alumni",
                    )
                ],
                relation_deltas=[],
                new_anchor=None,
                updated_arc_summary="Diskusi sponsor.",
                suggested_choices=["Hubungi alumni"],
            ),
            ticking_clocks=next_clocks,
        )
        vendor_st = next(s for s in res.actor_states if s.actor_id == "vendor")
        self.assertEqual(vendor_st.location, "Sekretariat")
        self.assertEqual(vendor_st.short_goal, "Menagih DP 50%")
        self.assertEqual(res.node.ticking_clocks, {"hari_acara": 6, "deadline_dp": 0})


if __name__ == "__main__":
    unittest.main()
