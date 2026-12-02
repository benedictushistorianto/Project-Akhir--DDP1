"""Uji Suite 7 (Phase 2.5): Anti-Amnesia S162 (Kasus Patrick) & Memory Editor + Git Warnings."""

from __future__ import annotations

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
    DAGIntegrityError,
    commit_turn,
    create_scenario_with_root,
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
from app.engine.memory_editor import (
    create_manual_anchor,
    delete_branch_with_preview,
    delete_causal_anchor,
    edit_actor_core,
    merge_branch_with_preview,
    override_branch_memory_state,
    update_causal_anchor,
)
from app.engine.sim_pulse import generate_sim_pulse
from app.schemas import (
    ActorCoreDTO,
    ActorCoreEditRequest,
    ActorNeedsDTO,
    ActorStateDTO,
    AnchorCreateRequest,
    AnchorUpdateRequest,
    BranchDeleteRequest,
    BranchMergeRequest,
    ManualActorStateInput,
    ManualRelationInput,
    ManualStateOverrideRequest,
    RelationEdgeDTO,
    TurnResponse,
)


def _seed_patrick_scenario(conn) -> tuple[str, str, str]:
    payload = create_scenario_with_root(
        conn,
        scenario_id="scn_patrick",
        branch_id="br_patrick_main",
        root_node_id="nd_p_s0",
        title="Studi Kasus Anti-Amnesia Patrick S00-S162",
        segment="kreator",
        premise="Di awal cerita (S00), Patrick adalah mahasiswa S1 semester 4 yang menargetkan lulus dalam dua tahun dan belum pernah kuliah S2.",
        world_rules="Jaga konsistensi biografi karakter secara ketat lintas ratusan adegan.",
        actor_cores=[
            ActorCoreDTO(
                actor_id="patrick",
                scenario_id="scn_patrick",
                name="Patrick",
                role="Mahasiswa S1 Semester 4",
                core_identity="Aktif ikut lomba hackathon lokal; berencana menuntaskan studi S1 sebelum memikirkan S2.",
                voice_anchor="Santai, analitis.",
            ),
            ActorCoreDTO(
                actor_id="mentor_adi",
                scenario_id="scn_patrick",
                name="Adi",
                role="Mentor Tim Hackathon",
                core_identity="Disiplin dan selalu memeriksa bukti komitmen.",
                voice_anchor="Singkat, to the point.",
            ),
        ],
        initial_states=[
            ActorStateDTO(
                node_id="nd_p_s0",
                actor_id="patrick",
                location="Lab Komputer",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=4, social=3),
                short_goal="Menyiapkan prototipe hackathon",
            ),
            ActorStateDTO(
                node_id="nd_p_s0",
                actor_id="mentor_adi",
                location="Lab Komputer",
                mood=2,
                needs=ActorNeedsDTO(energy=4, safety=4, social=3),
                short_goal="Menilai kesiapan tim",
            ),
        ],
        initial_relations=[
            RelationEdgeDTO(
                node_id="nd_p_s0",
                source_actor_id="patrick",
                target_actor_id="mentor_adi",
                trust=1,
                affinity=1,
                tension=1,
                relation_tag="hormat",
            ),
            RelationEdgeDTO(
                node_id="nd_p_s0",
                source_actor_id="mentor_adi",
                target_actor_id="patrick",
                trust=0,
                affinity=0,
                tension=1,
                relation_tag="menilai",
            ),
        ],
        opening_narrative="Patrick memperkenalkan diri sebagai mahasiswa S1 semester 4 di ruang lab.",
        initial_anchors=[("Status studi awal Patrick adalah S1 semester 4 bukan S2", 3)],
        ticking_clocks={"hari_lomba": 14},
        rng_seed=162,
    )
    return payload.scenario.scenario_id, payload.active_branch_id, payload.head_node_id


class TestAntiAmnesiaAndMemoryEditor(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "mem_test.db"
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)
        self.sid, self.bid, self.s0 = _seed_patrick_scenario(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_01_patrick_s162_case_premise_pinned_canon_and_archive_recall_under_2200_tokens(self) -> None:
        curr = self.s0
        # Jalankan 162 giliran; sisipkan fakta spesifik di S04 dan 25 jangkar rolling di S10..S160
        for step in range(1, 163):
            if step == 4:
                nar = "Pada adegan S04 Patrick menegaskan ia masih menempuh S1 semester 4 dan menolak rumor bahwa ia sudah S2."
                anc = "Bukti KTM S04 menunjukkan Patrick tercatat resmi S1 bukan S2"
                sev = 2
            else:
                nar = f"Adegan rutin S{step:03d}: tim mengerjakan modul backend dan evaluasi sprint harian."
                anc = f"Catatan sprint rutin giliran ke-{step:03d}" if step % 6 == 0 else None
                sev = 2

            res = commit_turn(
                self.conn,
                scenario_id=self.sid,
                branch_id=self.bid,
                parent_node_id=curr,
                user_action=f"Lanjutkan pengerjaan tahap {step}",
                turn_response=TurnResponse(
                    narrative=nar,
                    actor_deltas=[],
                    relation_deltas=[],
                    new_anchor=anc,
                    updated_arc_summary=f"Fokus terbaru di S{step:03d} adalah persiapan demo final.",
                    suggested_choices=["Lanjut"],
                ),
                anchor_severity=sev,
            )
            curr = res.node.node_id

        # Di giliran S162, pengguna menanyakan fakta lama S00-S04
        scn_row = get_scenario_row(self.conn, self.sid)
        lineage = get_lineage(self.conn, curr)
        states = get_node_states(self.conn, curr)
        rels = get_node_relations(self.conn, curr)
        anchors = get_lineage_anchors(self.conn, curr, active_only=True)
        pulse = generate_sim_pulse(
            rng_seed=162,
            parent_node_id=curr,
            turn_index=163,
            actor_states=states,
            relation_edges=rels,
            ticking_clocks={},
        )

        compiled = compile_turn_context(
            world_rules=scn_row["world_rules"],
            premise=scn_row["premise"],
            actor_cores=get_actor_cores(self.conn, self.sid),
            actor_states=states,
            relation_edges=rels,
            lineage_anchors=anchors,
            lineage_nodes=lineage,
            sim_pulse=pulse,
            ticking_clocks={},
            user_action="Cek lagi arsip KTM dulu, apakah Patrick pernah tertulis S2 atau S1?",
        )

        static_msg = compiled.messages[0]["content"]
        dynamic_msg = compiled.messages[1]["content"]

        # 1. Total input tetap terkunci O(1) <= 2200 token di giliran ke-162
        self.assertLessEqual(compiled.total_input_tokens, MAX_INPUT_TOKENS)
        # 2. Premis S00 terkunci permanen di Zona Prefiks Statis
        self.assertIn("PREMIS AWAL S00", static_msg)
        self.assertIn("belum pernah kuliah S2", static_msg)
        # 3. Pinned Canon (sev 3) dari S00 TIDAK tergusur oleh 25+ jangkar rolling S10..S160
        self.assertIn("[PINNED] Status studi awal Patrick adalah S1 semester 4 bukan S2", dynamic_msg)
        self.assertGreaterEqual(compiled.pinned_anchors_included, 1)
        # 4. Deterministic Lineage Recall menarik bukti S04 dari luar sliding window 2 giliran terakhir
        self.assertIn("RECALL ARSIP GARIS KETURUNAN", dynamic_msg)
        self.assertIn("S04", dynamic_msg)
        self.assertIn("KTM", dynamic_msg)
        self.assertGreaterEqual(compiled.recalled_snippets_included, 1)

    def test_02_lineage_recall_never_leaks_sibling_branch_archives(self) -> None:
        r1a = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            user_action="Daftar beasiswa luar negeri",
            turn_response=TurnResponse(
                narrative="Di Cabang Main, Patrick menerima surat beasiswa misterius bertanda ZETA99.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="Surat ZETA99 diterima Patrick di cabang main",
                updated_arc_summary="Surat diterima.",
                suggested_choices=["Lanjut"],
            ),
        )
        br_b = fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="jalur-lokal")
        curr_b = self.s0
        for i in range(1, 5):
            rb = commit_turn(
                self.conn,
                scenario_id=self.sid,
                branch_id=br_b.branch_id,
                parent_node_id=curr_b,
                user_action=f"Fokus proyek lokal {i}",
                turn_response=TurnResponse(
                    narrative=f"Cabang lokal tahap {i} berjalan lancar.",
                    actor_deltas=[],
                    relation_deltas=[],
                    new_anchor=None,
                    updated_arc_summary="Proyek lokal.",
                    suggested_choices=["Lanjut"],
                ),
            )
            curr_b = rb.node.node_id

        scn_row = get_scenario_row(self.conn, self.sid)
        lineage_b = get_lineage(self.conn, curr_b)
        anchors_b = get_lineage_anchors(self.conn, curr_b, active_only=True)
        pulse = generate_sim_pulse(
            rng_seed=162,
            parent_node_id=curr_b,
            turn_index=5,
            actor_states=get_node_states(self.conn, curr_b),
            relation_edges=get_node_relations(self.conn, curr_b),
            ticking_clocks={},
        )
        compiled_b = compile_turn_context(
            world_rules=scn_row["world_rules"],
            premise=scn_row["premise"],
            actor_cores=get_actor_cores(self.conn, self.sid),
            actor_states=get_node_states(self.conn, curr_b),
            relation_edges=get_node_relations(self.conn, curr_b),
            lineage_anchors=anchors_b,
            lineage_nodes=lineage_b,
            sim_pulse=pulse,
            ticking_clocks={},
            user_action="Tanyakan soal surat beasiswa ZETA99.",
        )
        before_action = compiled_b.messages[1]["content"].split("AKSI PENGGUNA SAAT INI:")[0]
        self.assertEqual(compiled_b.recalled_snippets_included, 0)
        self.assertNotIn("RECALL ARSIP", before_action)
        self.assertNotIn("ZETA99", before_action)
        self.assertNotEqual(r1a.node.node_id, curr_b)

    def test_03_edit_actor_core_dry_run_warns_global_scope_and_executes_on_confirm(self) -> None:
        fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="cabang-2")

        # Dry-run (confirm=False): tidak boleh mengubah database
        dry = edit_actor_core(
            self.conn,
            scenario_id=self.sid,
            actor_id="patrick",
            req=ActorCoreEditRequest(role="Mahasiswa S1 Semester 5", confirm=False),
        )
        self.assertFalse(dry.executed)
        self.assertTrue(dry.preview.can_execute)
        self.assertEqual(dry.preview.risk_level, "warning")
        self.assertEqual(set(dry.preview.affected_branches), {"main", "cabang-2"})
        self.assertTrue(any("PERINGATAN GLOBAL" in w for w in dry.preview.warnings))
        self.assertEqual(
            next(c for c in get_actor_cores(self.conn, self.sid) if c.actor_id == "patrick").role,
            "Mahasiswa S1 Semester 4",
        )

        # Eksekusi nyata (confirm=True)
        applied = edit_actor_core(
            self.conn,
            scenario_id=self.sid,
            actor_id="patrick",
            req=ActorCoreEditRequest(role="Mahasiswa S1 Semester 5", confirm=True),
        )
        self.assertTrue(applied.executed)
        self.assertEqual(
            next(c for c in get_actor_cores(self.conn, self.sid) if c.actor_id == "patrick").role,
            "Mahasiswa S1 Semester 5",
        )

    def test_04_anchor_create_update_delete_require_confirm_and_show_affected_branches(self) -> None:
        fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="alt")

        # 1. Create dry-run vs confirm
        c_dry = create_manual_anchor(
            self.conn,
            AnchorCreateRequest(
                scenario_id=self.sid,
                origin_node_id=self.s0,
                anchor_text="Patrick memenangkan juara 1 hackathon lokal",
                severity=3,
                confirm=False,
            ),
        )
        self.assertFalse(c_dry.executed)
        self.assertEqual(len(get_lineage_anchors(self.conn, self.s0)), 1)

        c_ok = create_manual_anchor(
            self.conn,
            AnchorCreateRequest(
                scenario_id=self.sid,
                origin_node_id=self.s0,
                anchor_text="Patrick memenangkan juara 1 hackathon lokal",
                severity=3,
                confirm=True,
            ),
        )
        self.assertTrue(c_ok.executed)
        anchors_now = get_lineage_anchors(self.conn, self.s0)
        self.assertEqual(len(anchors_now), 2)
        created_anchor = next(a for a in anchors_now if "juara 1" in a.anchor_text)

        # 2. Update (archive) dry-run vs confirm
        u_dry = update_causal_anchor(
            self.conn,
            scenario_id=self.sid,
            anchor_id=created_anchor.anchor_id,
            req=AnchorUpdateRequest(is_active=False, confirm=False),
        )
        self.assertFalse(u_dry.executed)
        self.assertTrue(any("archive" in w.lower() for w in u_dry.preview.warnings))

        u_ok = update_causal_anchor(
            self.conn,
            scenario_id=self.sid,
            anchor_id=created_anchor.anchor_id,
            req=AnchorUpdateRequest(is_active=False, confirm=True),
        )
        self.assertTrue(u_ok.executed)
        self.assertEqual(len(get_lineage_anchors(self.conn, self.s0, active_only=True)), 1)

        # 3. Delete dry-run vs confirm
        d_dry = delete_causal_anchor(
            self.conn,
            scenario_id=self.sid,
            anchor_id=created_anchor.anchor_id,
            confirm=False,
        )
        self.assertFalse(d_dry.executed)
        self.assertEqual(d_dry.preview.risk_level, "danger")
        self.assertEqual(len(get_lineage_anchors(self.conn, self.s0, active_only=False)), 2)

        d_ok = delete_causal_anchor(
            self.conn,
            scenario_id=self.sid,
            anchor_id=created_anchor.anchor_id,
            confirm=True,
        )
        self.assertTrue(d_ok.executed)
        self.assertEqual(len(get_lineage_anchors(self.conn, self.s0, active_only=False)), 1)

    def test_05_manual_state_override_shows_exact_diffs_and_commits_immutable_node(self) -> None:
        req_dry = ManualStateOverrideRequest(
            scenario_id=self.sid,
            branch_id=self.bid,
            parent_node_id=self.s0,
            reason="Koreksi lokasi dan kepercayaan mentor",
            actor_states=[
                ManualActorStateInput(
                    actor_id="patrick",
                    location="Auditorium Utama",
                    mood=3,
                    needs=ActorNeedsDTO(energy=5, safety=4, social=4),
                    short_goal="Presentasi final",
                )
            ],
            relation_edges=[
                ManualRelationInput(
                    source_actor_id="mentor_adi",
                    target_actor_id="patrick",
                    trust=3,
                    affinity=2,
                    tension=0,
                    relation_tag="sangat_percaya",
                )
            ],
            confirm=False,
        )
        dry = override_branch_memory_state(self.conn, req_dry)
        self.assertFalse(dry.executed)
        self.assertTrue(dry.preview.can_execute)
        self.assertEqual(len(dry.preview.state_diffs), 1)
        self.assertEqual(len(dry.preview.relation_diffs), 1)
        self.assertIn("mood 2->3", dry.preview.state_diffs[0])
        self.assertIn("trust +0->+3", dry.preview.relation_diffs[0])

        req_ok = req_dry.model_copy(update={"confirm": True})
        ok = override_branch_memory_state(self.conn, req_ok)
        self.assertTrue(ok.executed)
        self.assertIsNotNone(ok.result_node_id)

        # Simpul baru tercipta; simpul S0 tetap 100% imutabel
        s0_states = get_node_states(self.conn, self.s0)
        self.assertEqual(next(s for s in s0_states if s.actor_id == "patrick").location, "Lab Komputer")

        new_states = get_node_states(self.conn, ok.result_node_id)
        self.assertEqual(next(s for s in new_states if s.actor_id == "patrick").location, "Auditorium Utama")
        new_rels = get_node_relations(self.conn, ok.result_node_id)
        edge_mp = next(e for e in new_rels if e.source_actor_id == "mentor_adi" and e.target_actor_id == "patrick")
        edge_pm = next(e for e in new_rels if e.source_actor_id == "patrick" and e.target_actor_id == "mentor_adi")
        self.assertEqual(edge_mp.trust, 3)
        self.assertEqual(edge_pm.trust, 1)  # Asimetris tetap terjaga

    def test_06_delete_branch_blocks_main_and_parent_with_child_forks(self) -> None:
        # 1. Hapus main harus diblokir
        main_dry = delete_branch_with_preview(
            self.conn,
            BranchDeleteRequest(scenario_id=self.sid, branch_id=self.bid, confirm=False),
        )
        self.assertFalse(main_dry.executed)
        self.assertFalse(main_dry.preview.can_execute)
        self.assertTrue(any("DIBLOKIR" in w for w in main_dry.preview.warnings))
        with self.assertRaises(DAGIntegrityError):
            delete_branch_with_preview(
                self.conn,
                BranchDeleteRequest(scenario_id=self.sid, branch_id=self.bid, confirm=True),
            )

        # 2. Cabang B punya simpul S1b, lalu Cabang C di-fork dari S1b -> hapus Cabang B wajib diblokir!
        br_b = fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="cabang-b")
        r1b = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=br_b.branch_id,
            parent_node_id=self.s0,
            user_action="Langkah B1",
            turn_response=TurnResponse(
                narrative="B1 selesai.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="Jangkar B1",
                updated_arc_summary="B1.",
                suggested_choices=["Lanjut"],
            ),
        )
        fork_branch(self.conn, scenario_id=self.sid, from_node_id=r1b.node.node_id, new_branch_name="cabang-c")

        b_dry = delete_branch_with_preview(
            self.conn,
            BranchDeleteRequest(scenario_id=self.sid, branch_id=br_b.branch_id, confirm=False),
        )
        self.assertFalse(b_dry.preview.can_execute)
        self.assertTrue(any("Anti-Orphan" in w and "cabang-c" in w for w in b_dry.preview.warnings))

    def test_07_delete_leaf_branch_warns_exact_nodes_anchors_and_preserves_shared_ancestors(self) -> None:
        br_leaf = fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="eksperimen")
        r1 = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=br_leaf.branch_id,
            parent_node_id=self.s0,
            user_action="Coba jalur 1",
            turn_response=TurnResponse(
                narrative="Eksperimen 1.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="Jangkar Eksperimen 1",
                updated_arc_summary="E1.",
                suggested_choices=["Lanjut"],
            ),
        )
        r2 = commit_turn(
            self.conn,
            scenario_id=self.sid,
            branch_id=br_leaf.branch_id,
            parent_node_id=r1.node.node_id,
            user_action="Coba jalur 2",
            turn_response=TurnResponse(
                narrative="Eksperimen 2.",
                actor_deltas=[],
                relation_deltas=[],
                new_anchor="Jangkar Eksperimen 2",
                updated_arc_summary="E2.",
                suggested_choices=["Lanjut"],
            ),
        )

        # Dry-run melaporkan tepat 2 simpul eksklusif dan 2 jangkar kausal yang akan musnah
        dry = delete_branch_with_preview(
            self.conn,
            BranchDeleteRequest(scenario_id=self.sid, branch_id=br_leaf.branch_id, confirm=False),
        )
        self.assertFalse(dry.executed)
        self.assertTrue(dry.preview.can_execute)
        self.assertEqual(dry.preview.risk_level, "danger")
        self.assertEqual(len(dry.preview.affected_node_ids), 2)
        self.assertEqual(set(dry.preview.affected_anchor_texts), {"Jangkar Eksperimen 1", "Jangkar Eksperimen 2"})

        # Eksekusi hapus cabang daun (2 simpul berantai harus terhapus bersih tanpa FK error!)
        done = delete_branch_with_preview(
            self.conn,
            BranchDeleteRequest(scenario_id=self.sid, branch_id=br_leaf.branch_id, confirm=True),
        )
        self.assertTrue(done.executed)
        graph = get_graph_payload(self.conn, self.sid)
        self.assertEqual([b.name for b in graph.branches], ["main"])
        # Simpul akar S0 bersama tetap utuh 100%
        self.assertEqual(get_node(self.conn, self.s0).node_id, self.s0)
        self.assertNotIn(r1.node.node_id, [n.node_id for n in graph.nodes])
        self.assertNotIn(r2.node.node_id, [n.node_id for n in graph.nodes])

    def test_08_merge_branch_dry_run_shows_diffs_and_executes_immutable_merge_commit(self) -> None:
        # Buat cabang eksperimen yang mengubah mood, trust, dan menambahkan jangkar kausal
        br_alt = fork_branch(self.conn, scenario_id=self.sid, from_node_id=self.s0, new_branch_name="jalur-kompromi")
        override_branch_memory_state(
            self.conn,
            ManualStateOverrideRequest(
                scenario_id=self.sid,
                branch_id=br_alt.branch_id,
                parent_node_id=self.s0,
                reason="Kompromi berhasil di cabang alt",
                actor_states=[
                    ManualActorStateInput(
                        actor_id="patrick",
                        location="Panggung Demo",
                        mood=3,
                        needs=ActorNeedsDTO(energy=5, safety=5, social=5),
                        short_goal="Menang kompetisi",
                    )
                ],
                relation_edges=[
                    ManualRelationInput(
                        source_actor_id="mentor_adi",
                        target_actor_id="patrick",
                        trust=4,
                        affinity=3,
                        tension=0,
                        relation_tag="partner_solid",
                    )
                ],
                confirm=True,
            ),
        )
        alt_head = get_graph_payload(self.conn, self.sid, branch_id=br_alt.branch_id).head_node_id
        create_manual_anchor(
            self.conn,
            AnchorCreateRequest(
                scenario_id=self.sid,
                origin_node_id=alt_head,
                anchor_text="Mentor Adi menyetujui arsitektur prototipe Patrick",
                severity=3,
                confirm=True,
            ),
        )

        # Dry-run merge: jalur-kompromi -> main (prefer_source)
        dry = merge_branch_with_preview(
            self.conn,
            BranchMergeRequest(
                scenario_id=self.sid,
                source_branch_id=br_alt.branch_id,
                target_branch_id=self.bid,
                strategy="prefer_source",
                confirm=False,
            ),
        )
        self.assertFalse(dry.executed)
        self.assertTrue(dry.preview.can_execute)
        self.assertEqual(dry.preview.risk_level, "danger")
        self.assertTrue(any("PERINGATAN ALTERASI CABANG" in w for w in dry.preview.warnings))
        self.assertEqual(len(dry.preview.state_diffs), 1)
        self.assertEqual(len(dry.preview.relation_diffs), 1)
        self.assertIn("Mentor Adi menyetujui arsitektur prototipe Patrick", dry.preview.affected_anchor_texts)

        # Eksekusi merge nyata
        merged = merge_branch_with_preview(
            self.conn,
            BranchMergeRequest(
                scenario_id=self.sid,
                source_branch_id=br_alt.branch_id,
                target_branch_id=self.bid,
                strategy="prefer_source",
                confirm=True,
            ),
        )
        self.assertTrue(merged.executed)
        self.assertIsNotNone(merged.result_node_id)

        # Verifikasi HEAD main maju ke simpul [MERGE], membawa state/relasi/jangkar baru, sementara S0 tetap utuh
        main_graph = get_graph_payload(self.conn, self.sid, branch_id=self.bid)
        self.assertEqual(main_graph.head_node_id, merged.result_node_id)
        self.assertEqual(
            next(s for s in main_graph.actor_states if s.actor_id == "patrick").location,
            "Panggung Demo",
        )
        self.assertEqual(
            next(
                e
                for e in main_graph.relation_edges
                if e.source_actor_id == "mentor_adi" and e.target_actor_id == "patrick"
            ).trust,
            4,
        )
        self.assertIn(
            "Mentor Adi menyetujui arsitektur prototipe Patrick",
            [a.anchor_text for a in main_graph.causal_anchors],
        )
        # S0 lama tetap 100% imutabel
        self.assertEqual(
            next(s for s in get_node_states(self.conn, self.s0) if s.actor_id == "patrick").location,
            "Lab Komputer",
        )


if __name__ == "__main__":
    unittest.main()
