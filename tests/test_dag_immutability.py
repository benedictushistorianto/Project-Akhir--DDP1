"""Uji Suite 1 (Phase 2): Imutabilitas Git-DAG, Forking, Checkout, & Recursive CTE."""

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
    DAGIntegrityError,
    NotFoundError,
    checkout_node,
    commit_turn,
    create_scenario_with_root,
    fork_branch,
    get_lineage,
    get_node,
    get_node_states,
)
from app.schemas import (
    ActorCoreDTO,
    ActorNeedsDTO,
    ActorStateDelta,
    ActorStateDTO,
    RelationEdgeDTO,
    TurnResponse,
)


def _seed_basic_scenario(conn, scenario_id: str = "scn_dag") -> tuple[str, str, str]:
    payload = create_scenario_with_root(
        conn,
        scenario_id=scenario_id,
        branch_id=f"br_main_{scenario_id}",
        root_node_id=f"nd_s0_{scenario_id}",
        title="Simulasi Kebijakan Parkir Kampus",
        segment="kebijakan",
        premise="Rapat penetapan tarif parkir progresif dimulai.",
        world_rules="Jaga konsistensi kausal dan dinamika pemangku kepentingan.",
        actor_cores=[
            ActorCoreDTO(
                actor_id=f"komuter_{scenario_id}",
                scenario_id=scenario_id,
                name="Bima",
                role="Perwakilan Mahasiswa Komuter",
                core_identity="Kritis terhadap biaya harian, terbuka pada solusi bertahap.",
                voice_anchor="Lugas, berbasis data ongkos harian.",
            ),
            ActorCoreDTO(
                actor_id=f"keamanan_{scenario_id}",
                scenario_id=scenario_id,
                name="Pak Hendra",
                role="Kepala Unit Keamanan",
                core_identity="Mengutamakan ketertiban lalu lintas dan keselamatan pejalan kaki.",
                voice_anchor="Tegas, prosedural.",
            ),
        ],
        initial_states=[
            ActorStateDTO(
                node_id=f"nd_s0_{scenario_id}",
                actor_id=f"komuter_{scenario_id}",
                location="Aula Rapat",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=3, social=3),
                short_goal="Menolak tarif mendadak",
            ),
            ActorStateDTO(
                node_id=f"nd_s0_{scenario_id}",
                actor_id=f"keamanan_{scenario_id}",
                location="Aula Rapat",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=4, social=2),
                short_goal="Mengurangi kemacetan gerbang",
            ),
        ],
        initial_relations=[
            RelationEdgeDTO(
                node_id=f"nd_s0_{scenario_id}",
                source_actor_id=f"komuter_{scenario_id}",
                target_actor_id=f"keamanan_{scenario_id}",
                trust=0,
                affinity=0,
                tension=1,
                relation_tag="waspada",
            ),
            RelationEdgeDTO(
                node_id=f"nd_s0_{scenario_id}",
                source_actor_id=f"keamanan_{scenario_id}",
                target_actor_id=f"komuter_{scenario_id}",
                trust=1,
                affinity=0,
                tension=1,
                relation_tag="kooperatif",
            ),
        ],
        opening_narrative="Rapat kebijakan parkir dibuka dengan suasana tegang.",
        initial_anchors=[("Tenggat keputusan lima pekan", 3)],
        ticking_clocks={"tenggat_pekan": 5},
    )
    return payload.scenario.scenario_id, payload.active_branch_id, payload.head_node_id


def _make_response(text: str, actor_id: str, mood: int = 2, anchor: str | None = None) -> TurnResponse:
    return TurnResponse(
        narrative=text,
        actor_deltas=[
            ActorStateDelta(
                actor_id=actor_id,
                location="Aula Rapat",
                mood=mood,
                energy_delta=0,
                safety_delta=0,
                social_delta=0,
                short_goal=f"Tujuan: {text[:25]}",
            )
        ],
        relation_deltas=[],
        new_anchor=anchor,
        updated_arc_summary=f"Ringkasan: {text[:40]}",
        suggested_choices=["Opsi 1", "Opsi 2", "Opsi 3"],
    )


class TestDAGImmutability(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "dag_test.db"
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_01_root_node_creation_and_initial_head(self) -> None:
        sid, bid, root_id = _seed_basic_scenario(self.conn)
        root = get_node(self.conn, root_id)
        self.assertEqual(root.turn_index, 0)
        self.assertIsNone(root.parent_id)
        self.assertEqual(root.branch_id, bid)
        self.assertEqual(root.scenario_id, sid)
        self.assertEqual(root.ticking_clocks, {"tenggat_pekan": 5})

    def test_02_chained_commits_s1_to_s5_preserve_parent_links(self) -> None:
        sid, bid, curr = _seed_basic_scenario(self.conn)
        node_ids = [curr]
        for step in range(1, 6):
            res = commit_turn(
                self.conn,
                scenario_id=sid,
                branch_id=bid,
                parent_node_id=curr,
                user_action=f"Aksi giliran {step}",
                turn_response=_make_response(f"Narasi S{step}", f"komuter_{sid}"),
            )
            self.assertEqual(res.node.turn_index, step)
            self.assertEqual(res.node.parent_id, curr)
            curr = res.node.node_id
            node_ids.append(curr)

        lineage = get_lineage(self.conn, curr)
        self.assertEqual([n.node_id for n in lineage], node_ids)
        self.assertEqual([n.turn_index for n in lineage], [0, 1, 2, 3, 4, 5])

    def test_03_fork_at_s2_keeps_s3_to_s5_completely_immutable(self) -> None:
        sid, main_bid, s0 = _seed_basic_scenario(self.conn)
        main_nodes = [s0]
        curr = s0
        for step in range(1, 6):
            res = commit_turn(
                self.conn,
                scenario_id=sid,
                branch_id=main_bid,
                parent_node_id=curr,
                user_action=f"Keputusan Main {step}",
                turn_response=_make_response(f"Alur Main S{step}", f"komuter_{sid}", mood=1),
            )
            curr = res.node.node_id
            main_nodes.append(curr)

        # Rekam snapshot S3..S5 sebelum fork
        before_snapshots = {
            nid: (get_node(self.conn, nid).model_dump(), [s.model_dump() for s in get_node_states(self.conn, nid)])
            for nid in main_nodes[3:]
        }

        # Fork di S2 ke cabang alternatif dan komit S3b -> S4b
        branch_b = fork_branch(
            self.conn,
            scenario_id=sid,
            from_node_id=main_nodes[2],
            new_branch_name="opsi-subsidi",
        )
        self.assertEqual(branch_b.head_node_id, main_nodes[2])
        self.assertEqual(branch_b.forked_from_node_id, main_nodes[2])

        res_3b = commit_turn(
            self.conn,
            scenario_id=sid,
            branch_id=branch_b.branch_id,
            parent_node_id=main_nodes[2],
            user_action="Ajukan subsidi transisi",
            turn_response=_make_response("Alur Subsidi S3b", f"komuter_{sid}", mood=3),
        )
        res_4b = commit_turn(
            self.conn,
            scenario_id=sid,
            branch_id=branch_b.branch_id,
            parent_node_id=res_3b.node.node_id,
            user_action="Sepakati uji coba 2 pekan",
            turn_response=_make_response("Alur Subsidi S4b", f"komuter_{sid}", mood=3),
        )

        # Verifikasi S3..S5 pada main 100% tidak tersentuh
        for nid, expected in before_snapshots.items():
            actual = (get_node(self.conn, nid).model_dump(), [s.model_dump() for s in get_node_states(self.conn, nid)])
            self.assertEqual(actual, expected)

        # Verifikasi garis keturunan Cabang B hanya S0 -> S1 -> S2 -> S3b -> S4b (tanpa S3..S5 main)
        lineage_b = [n.node_id for n in get_lineage(self.conn, res_4b.node.node_id)]
        self.assertEqual(lineage_b, [main_nodes[0], main_nodes[1], main_nodes[2], res_3b.node.node_id, res_4b.node.node_id])
        for main_only in main_nodes[3:]:
            self.assertNotIn(main_only, lineage_b)

    def test_04_checkout_old_node_restores_historical_state_without_mutating_dag(self) -> None:
        sid, bid, s0 = _seed_basic_scenario(self.conn)
        r1 = commit_turn(
            self.conn,
            scenario_id=sid,
            branch_id=bid,
            parent_node_id=s0,
            user_action="Aksi 1",
            turn_response=_make_response("S1 optimis", f"komuter_{sid}", mood=3),
        )
        r2 = commit_turn(
            self.conn,
            scenario_id=sid,
            branch_id=bid,
            parent_node_id=r1.node.node_id,
            user_action="Aksi 2",
            turn_response=_make_response("S2 tertekan", f"komuter_{sid}", mood=1),
        )

        checked_out = checkout_node(self.conn, scenario_id=sid, target_node_id=r1.node.node_id)
        self.assertEqual(checked_out.head_node_id, r1.node.node_id)
        komuter_state = next(s for s in checked_out.actor_states if s.actor_id == f"komuter_{sid}")
        self.assertEqual(komuter_state.mood, 3)

        # Pastikan S2 tetap ada dan mood-nya tetap 1
        s2_states = get_node_states(self.conn, r2.node.node_id)
        self.assertEqual(next(s for s in s2_states if s.actor_id == f"komuter_{sid}").mood, 1)

    def test_05_reject_nonexistent_and_cross_scenario_parent_id(self) -> None:
        sid1, bid1, s0_1 = _seed_basic_scenario(self.conn, scenario_id="scn_satu")
        sid2, _, s0_2 = _seed_basic_scenario(self.conn, scenario_id="scn_dua")

        with self.assertRaises(NotFoundError):
            commit_turn(
                self.conn,
                scenario_id=sid1,
                branch_id=bid1,
                parent_node_id="nd_fiktif_999",
                user_action="Uji",
                turn_response=_make_response("Gagal", f"komuter_{sid1}"),
            )

        with self.assertRaises(DAGIntegrityError):
            commit_turn(
                self.conn,
                scenario_id=sid1,
                branch_id=bid1,
                parent_node_id=s0_2,
                user_action="Uji lintas skenario",
                turn_response=_make_response("Gagal", f"komuter_{sid1}"),
            )

    def test_06_reject_self_cycle_and_duplicate_branch_name(self) -> None:
        sid, bid, s0 = _seed_basic_scenario(self.conn)

        # Memaksa new_node_id == parent_node_id harus ditolak sebagai siklus
        with self.assertRaises(DAGIntegrityError):
            commit_turn(
                self.conn,
                scenario_id=sid,
                branch_id=bid,
                parent_node_id=s0,
                user_action="Uji siklus",
                turn_response=_make_response("Gagal", f"komuter_{sid}"),
                new_node_id=s0,
            )

        # Nama cabang duplikat (case-insensitive) harus ditolak
        fork_branch(self.conn, scenario_id=sid, from_node_id=s0, new_branch_name="Rute-Alt")
        with self.assertRaises(DAGIntegrityError):
            fork_branch(self.conn, scenario_id=sid, from_node_id=s0, new_branch_name="rute-alt")


    def test_07_checkout_shared_fork_node_respects_explicit_branch_id(self) -> None:
        sid, main_bid, s0 = _seed_basic_scenario(self.conn)
        br_alt = fork_branch(self.conn, scenario_id=sid, from_node_id=s0, new_branch_name="cabang-alt")
        # S0 adalah simpul bersama; checkout dengan branch_id=br_alt harus menjaga active_branch_id=br_alt
        checked = checkout_node(self.conn, scenario_id=sid, target_node_id=s0, branch_id=br_alt.branch_id)
        self.assertEqual(checked.head_node_id, s0)
        self.assertEqual(checked.active_branch_id, br_alt.branch_id)
        self.assertNotEqual(checked.active_branch_id, main_bid)


if __name__ == "__main__":
    unittest.main()
