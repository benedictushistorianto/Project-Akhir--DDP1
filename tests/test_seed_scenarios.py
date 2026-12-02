"""Uji Suite 6 (Phase 2): Integritas 3 Skenario Bawaan (Seeds) & Ekspor JSON/Markdown."""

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
from app.engine.context_compiler import MAX_INPUT_TOKENS, compile_turn_context
from app.engine.dag_repo import (
    commit_turn,
    get_actor_cores,
    get_graph_payload,
    get_lineage,
    get_lineage_anchors,
    get_node_relations,
    get_node_states,
    get_scenario_row,
)
from app.engine.exporter import export_branch_markdown, export_scenario_json
from app.engine.seed_loader import ensure_default_seeds, list_scenarios
from app.engine.sim_pulse import generate_sim_pulse
from app.llm.client import MockLLMAdapter
from app.llm.resilience import execute_turn_with_resilience
from app.schemas import LLMConfig


class TestSeedScenarios(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "seeds_test.db"
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_01_all_three_seeds_load_cleanly_and_cover_all_segments(self) -> None:
        created = ensure_default_seeds(self.conn)
        self.assertEqual(created, 3)

        scenarios = list_scenarios(self.conn)
        self.assertEqual(len(scenarios), 3)
        segments = {s.segment for s in scenarios}
        self.assertEqual(segments, {"umum", "kebijakan", "kreator"})

        # Panggilan kedua harus idempoten (0 baru dibuat)
        created_again = ensure_default_seeds(self.conn)
        self.assertEqual(created_again, 0)
        self.assertEqual(len(list_scenarios(self.conn)), 3)

    def test_02_seed_foreign_keys_actors_asymmetric_relations_and_anchors_valid(self) -> None:
        ensure_default_seeds(self.conn)
        for scn in list_scenarios(self.conn):
            payload = get_graph_payload(self.conn, scn.scenario_id)
            self.assertEqual(len(payload.actor_cores), 3)
            self.assertEqual(len(payload.actor_states), 3)
            self.assertGreaterEqual(len(payload.relation_edges), 6)
            self.assertGreaterEqual(len(payload.causal_anchors), 2)

            # Pastikan setiap pasangan memiliki sisi berarah (A -> B dan B -> A) tanpa self-loop
            core_ids = {c.actor_id for c in payload.actor_cores}
            for edge in payload.relation_edges:
                self.assertIn(edge.source_actor_id, core_ids)
                self.assertIn(edge.target_actor_id, core_ids)
                self.assertNotEqual(edge.source_actor_id, edge.target_actor_id)

            # Verifikasi ada minimal 1 pasangan asimetris pada setiap skenario seed
            edge_map = {(e.source_actor_id, e.target_actor_id): e for e in payload.relation_edges}
            has_asymmetry = any(
                (dst, src) in edge_map
                and (
                    edge.trust != edge_map[(dst, src)].trust
                    or edge.tension != edge_map[(dst, src)].tension
                    or edge.relation_tag != edge_map[(dst, src)].relation_tag
                )
                for (src, dst), edge in edge_map.items()
            )
            self.assertTrue(has_asymmetry, msg=f"Seed {scn.scenario_id} harus memiliki relasi asimetris.")

    def test_03_each_seed_runs_one_mock_turn_under_o1_ceiling(self) -> None:
        ensure_default_seeds(self.conn)
        mock_client = MockLLMAdapter()
        cfg = LLMConfig(provider="mock", base_url="mock://local", model="whenyhh-mock-v1")

        for scn in list_scenarios(self.conn):
            payload = get_graph_payload(self.conn, scn.scenario_id)
            scn_row = get_scenario_row(self.conn, scn.scenario_id)
            head_id = payload.head_node_id
            lineage = get_lineage(self.conn, head_id)
            states = get_node_states(self.conn, head_id)
            rels = get_node_relations(self.conn, head_id)
            anchors = get_lineage_anchors(self.conn, head_id, active_only=True)

            pulse = generate_sim_pulse(
                rng_seed=int(scn_row["rng_seed"]),
                parent_node_id=head_id,
                turn_index=1,
                actor_states=states,
                relation_edges=rels,
                ticking_clocks=lineage[-1].ticking_clocks,
            )
            compiled = compile_turn_context(
                world_rules=scn_row["world_rules"],
                actor_cores=get_actor_cores(self.conn, scn.scenario_id),
                actor_states=states,
                relation_edges=rels,
                lineage_anchors=anchors,
                lineage_nodes=lineage,
                sim_pulse=pulse,
                ticking_clocks=lineage[-1].ticking_clocks,
                user_action="Minta seluruh pihak memaparkan bukti tertulis sebelum keputusan diambil.",
            )
            self.assertLessEqual(compiled.total_input_tokens, MAX_INPUT_TOKENS)

            out = asyncio.run(
                execute_turn_with_resilience(
                    client=mock_client,
                    messages=compiled.messages,
                    config=cfg,
                    previous_arc_summary=lineage[-1].arc_summary,
                )
            )
            self.assertFalse(out.is_fallback)
            committed = commit_turn(
                self.conn,
                scenario_id=scn.scenario_id,
                branch_id=payload.active_branch_id,
                parent_node_id=head_id,
                user_action="Minta seluruh pihak memaparkan bukti tertulis sebelum keputusan diambil.",
                turn_response=out.turn_response,
                prompt_tokens=compiled.total_input_tokens,
                completion_tokens=out.completion_tokens,
                latency_ms=out.latency_ms,
            )
            self.assertEqual(committed.node.turn_index, 1)

    def test_04_export_json_contains_full_dag_structure(self) -> None:
        ensure_default_seeds(self.conn)
        exported = export_scenario_json(self.conn, "seed_kebijakan_parkir")
        self.assertEqual(exported["format"], "whenyhh-scenario-export-v1")
        self.assertEqual(exported["scenario"]["segment"], "kebijakan")
        self.assertEqual(len(exported["actor_cores"]), 3)
        self.assertEqual(len(exported["nodes"]), 1)
        self.assertEqual(len(exported["active_causal_anchors"]), 2)

    def test_05_export_markdown_produces_clean_readable_transcript(self) -> None:
        ensure_default_seeds(self.conn)
        md = export_branch_markdown(self.conn, "seed_misteri_pelabuhan_1928")
        self.assertIn("# Misteri Arsip Pelabuhan Nusantara 1928", md)
        self.assertIn("## Jangkar Kausal Aktif", md)
        self.assertIn("### S00", md)
        self.assertIn("S.S. Merpati", md)


if __name__ == "__main__":
    unittest.main()
