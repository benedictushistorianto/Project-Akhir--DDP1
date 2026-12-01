"""Uji Suite 10: AI Worldbuilder Draft Approval Gate, Saluran OOC {str}, & Fitur v1.5."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.connection import get_connection, init_db
from app.engine.context_compiler import compile_turn_context
from app.engine.dag_repo import get_actor_cores, get_lineage, get_lineage_anchors, get_node_relations, get_node_states
from app.engine.ooc_and_commands import execute_ooc_query
from app.engine.seed_loader import ensure_default_seeds
from app.engine.sim_pulse import generate_sim_pulse
from app.engine.worldbuilder_ai import generate_worldbuilding_blueprint
from app.llm.client import MockLLMAdapter
from app.schemas import BlueprintGenerateRequest, LLMConfig, OOCQueryRequest


class TestWorldbuilderAndOOC(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "wb_ooc.db"
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)
        ensure_default_seeds(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_01_worldbuilder_generates_reviewable_blueprint_from_simple_premise(self) -> None:
        req = BlueprintGenerateRequest(
            prompt="Simulasi negosiasi kenaikan tarif parkir kampus antara Bima dan Ibu Ratna.",
            play_mode="prose",
            llm_config=LLMConfig(provider="mock", base_url="mock://local", model="whenyhh-mock-v1"),
        )
        res = asyncio.run(generate_worldbuilding_blueprint(req=req, client=MockLLMAdapter()))
        self.assertEqual(res.draft.segment, "kebijakan")
        self.assertGreaterEqual(len(res.draft.actors), 2)
        self.assertEqual(res.draft.actors[0].name, "Bima")
        self.assertEqual(res.draft.actors[1].name, "Ibu")
        self.assertGreaterEqual(len(res.draft.initial_anchors), 1)
        self.assertTrue(res.draft.opening_narrative)

    def test_02_worldbuilder_uses_llm_json_blueprint_when_available(self) -> None:
        llm_blueprint = {
            "title": "Misteri Kereta Malam Ekspres",
            "segment": "kreator",
            "premise": "Sebuah koper diplomatik lenyap di gerbong tidur kereta malam.",
            "world_rules": "Fiksi investigasi ketat tanpa em-dash.",
            "opening_narrative": "Hujan menghantam kaca jendela gerbong restorasi saat kondektur melaporkan kehilangan.",
            "opening_arc_summary": "Investigasi koper diplomatik dimulai.",
            "actors": [
                {
                    "actor_id": "inspektur_arya",
                    "name": "Arya",
                    "role": "Penyelidik Kereta",
                    "core_identity": "Teliti dan sabar.",
                    "voice_anchor": "Singkat, tenang.",
                    "location": "Gerbong Restorasi",
                    "short_goal": "Memeriksa daftar penumpang",
                    "mood": 2,
                    "energy": 4,
                    "safety": 4,
                    "social": 3,
                },
                {
                    "actor_id": "kurir_clara",
                    "name": "Clara",
                    "role": "Pembawa Koper",
                    "core_identity": "Waspada dan menyembunyikan identitas asli.",
                    "voice_anchor": "Tegas, berhati-hati.",
                    "location": "Gerbong Tidur B",
                    "short_goal": "Menemukan koper sebelum stasiun akhir",
                    "mood": 1,
                    "energy": 3,
                    "safety": 2,
                    "social": 2,
                },
            ],
            "initial_relations": [],
            "initial_anchors": ["Koper diplomatik hilang antara pukul 23.00 dan 00.30"],
            "ticking_clocks": {"jam_menuju_stasiun_akhir": 4},
        }
        client = MockLLMAdapter([json.dumps(llm_blueprint, ensure_ascii=False)])
        req = BlueprintGenerateRequest(
            prompt="Buatkan misteri kehilangan koper di kereta malam.",
            llm_config=LLMConfig(provider="ollama", base_url="http://127.0.0.1:11434/v1", model="qwen2.5:7b"),
        )
        res = asyncio.run(generate_worldbuilding_blueprint(req=req, client=client))
        self.assertTrue(res.generated_by_llm)
        self.assertEqual(res.draft.title, "Misteri Kereta Malam Ekspres")
        self.assertEqual(len(res.draft.actors), 2)

    def test_03_ooc_channel_inspects_branches_pins_anchors_and_parses_pythonic_data(self) -> None:
        mock_llm = MockLLMAdapter()
        cfg = LLMConfig(provider="mock", base_url="mock://local", model="whenyhh-mock-v1")

        # 1. {tampilkan daftar cabang}
        r1 = asyncio.run(
            execute_ooc_query(
                conn=self.conn,
                req=OOCQueryRequest(
                    scenario_id="seed_kebijakan_parkir",
                    branch_id="br_main_parkir",
                    head_node_id="nd_s0_parkir",
                    ooc_text="{tampilkan daftar cabang}",
                    llm_config=cfg,
                ),
                client=mock_llm,
            )
        )
        self.assertEqual(r1.action_taken, "ooc_list_branches")
        self.assertIn("main", r1.reply_markdown)
        self.assertFalse(r1.graph_changed)

        # 2. {kunci fakta ...} -> menambah Jangkar Kausal S3
        r2 = asyncio.run(
            execute_ooc_query(
                conn=self.conn,
                req=OOCQueryRequest(
                    scenario_id="seed_kebijakan_parkir",
                    branch_id="br_main_parkir",
                    head_node_id="nd_s0_parkir",
                    ooc_text="{kunci fakta bahwa anggaran subsidi bus kampus tersedia Rp50 juta}",
                    llm_config=cfg,
                ),
                client=mock_llm,
            )
        )
        self.assertEqual(r2.action_taken, "ooc_pin_anchor")
        self.assertTrue(r2.graph_changed)
        self.assertIsNotNone(r2.graph)
        self.assertTrue(any("Rp50 juta" in a.anchor_text for a in r2.graph.causal_anchors))

        # 3. Data Pythonic dict {"kas_subsidi": 50000000}
        r3 = asyncio.run(
            execute_ooc_query(
                conn=self.conn,
                req=OOCQueryRequest(
                    scenario_id="seed_kebijakan_parkir",
                    branch_id="br_main_parkir",
                    head_node_id="nd_s0_parkir",
                    ooc_text='{"kas_subsidi": 50000000, "sumber": "Rektorat"}',
                    llm_config=cfg,
                ),
                client=mock_llm,
            )
        )
        self.assertEqual(r3.action_taken, "pythonic_dict_anchor")
        self.assertTrue(r3.graph_changed)

        # 4. {kloning ke cabang rute_alt_02}
        r4 = asyncio.run(
            execute_ooc_query(
                conn=self.conn,
                req=OOCQueryRequest(
                    scenario_id="seed_kebijakan_parkir",
                    branch_id="br_main_parkir",
                    head_node_id="nd_s0_parkir",
                    ooc_text="{kloning ke cabang rute_alt_02}",
                    llm_config=cfg,
                ),
                client=mock_llm,
            )
        )
        self.assertEqual(r4.action_taken, "ooc_fork_branch")
        self.assertTrue(r4.graph_changed)
        self.assertTrue(any(b.name == "rute_alt_02" for b in r4.graph.branches))

        # 5. {ubah tempo ke 2}
        r5 = asyncio.run(
            execute_ooc_query(
                conn=self.conn,
                req=OOCQueryRequest(
                    scenario_id="seed_kebijakan_parkir",
                    branch_id="br_main_parkir",
                    head_node_id="nd_s0_parkir",
                    ooc_text="{ubah tempo ke 2}",
                    llm_config=cfg,
                ),
                client=mock_llm,
            )
        )
        self.assertEqual(r5.action_taken, "ooc_update_config")
        self.assertEqual(r5.updated_session_config, {"pace": 2})

    def test_04_context_compiler_supports_persona_omni_and_extended_v15_flags(self) -> None:
        cores = get_actor_cores(self.conn, "seed_kebijakan_parkir")
        states = get_node_states(self.conn, "nd_s0_parkir")
        rels = get_node_relations(self.conn, "nd_s0_parkir")
        lineage = get_lineage(self.conn, "nd_s0_parkir")
        anchors = get_lineage_anchors(self.conn, "nd_s0_parkir")
        pulse = generate_sim_pulse(
            rng_seed=42,
            parent_node_id="nd_s0_parkir",
            turn_index=1,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={},
        )
        compiled = compile_turn_context(
            world_rules="Aturan uji v1.5.",
            premise="Premis uji v1.5.",
            play_mode="persona",
            rp_id="komuter_bima",
            pov="omni",
            pace=2,
            needs_enabled=False,
            rel_axes="extended",
            gloss_mode="assist",
            actor_cores=cores,
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=anchors,
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={},
            user_action="Berdialog mendalam dengan Bima.",
        )
        sys_prompt = compiled.messages[0]["content"]
        self.assertIn("MODE PERSONA (komuter_bima)", sys_prompt)
        self.assertIn("serbatahu (omniscient)", sys_prompt)
        self.assertIn("Needs=OFF", sys_prompt)
        self.assertIn("RelAxes=Extended", sys_prompt)
        self.assertIn("Gloss=assist", sys_prompt)


if __name__ == "__main__":
    unittest.main()
