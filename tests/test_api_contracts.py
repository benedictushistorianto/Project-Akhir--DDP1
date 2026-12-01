"""Uji Suite 5 (Phase 2): Kontrak REST FastAPI, Dependency Overrides, & Zero API Key Leak."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from fastapi.testclient import TestClient
    from app.db.connection import get_connection, get_db, init_db
    from app.engine.seed_loader import ensure_default_seeds
    from app.llm.client import MockLLMAdapter, get_llm_client
    from app.main import app

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


@unittest.skipUnless(HAS_FASTAPI, "FastAPI/TestClient belum terpasang di lingkungan sandbox ini.")
class TestAPIContracts(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "api_test.db"
        self._old_db_env = os.environ.get("WHENYHH_DB_PATH")
        os.environ["WHENYHH_DB_PATH"] = str(self.db_path)

        init_db(self.db_path)
        conn = get_connection(self.db_path)
        try:
            ensure_default_seeds(conn)
        finally:
            conn.close()

        self.mock_llm = MockLLMAdapter()

        def _override_db():
            c = get_connection(self.db_path)
            try:
                yield c
            finally:
                c.close()

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[get_llm_client] = lambda: self.mock_llm
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        if self._old_db_env is None:
            os.environ.pop("WHENYHH_DB_PATH", None)
        else:
            os.environ["WHENYHH_DB_PATH"] = self._old_db_env
        self._tmpdir.cleanup()

    def test_01_healthz_and_readyz_return_200(self) -> None:
        h = self.client.get("/healthz")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.json()["status"], "ok")

        r = self.client.get("/readyz")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(body["journal_mode"].lower(), "wal")
        self.assertEqual(body["scenarios_count"], 3)

    def test_02_list_scenarios_and_graph_payload_contract(self) -> None:
        res = self.client.get("/api/scenarios")
        self.assertEqual(res.status_code, 200)
        items = res.json()
        self.assertEqual(len(items), 3)

        graph = self.client.get("/api/scenarios/seed_kebijakan_parkir/graph")
        self.assertEqual(graph.status_code, 200)
        g = graph.json()
        self.assertEqual(g["scenario"]["scenario_id"], "seed_kebijakan_parkir")
        self.assertEqual(g["head_node_id"], "nd_s0_parkir")
        self.assertEqual(len(g["actor_cores"]), 3)
        self.assertEqual(len(g["relation_edges"]), 6)

    def test_03_execute_turn_returns_200_and_never_persists_api_key_in_sqlite(self) -> None:
        secret_key = "sk-rahasia-byom-tidak-boleh-bocor-999"
        res = self.client.post(
            "/api/turns",
            headers={"X-LLM-API-Key": secret_key},
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "parent_node_id": "nd_s0_parkir",
                "user_action": "Usulkan masa uji coba 2 pekan dengan subsidi bus kampus.",
                "llm_config": {
                    "provider": "groq",
                    "base_url": "https://api.groq.com/openai/v1",
                    "model": "qwen/qwen3-32b",
                },
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["node"]["turn_index"], 1)
        self.assertFalse(data["node"]["is_fallback"])
        self.assertNotIn(secret_key, json.dumps(data))

        # Pindai SELURUH 7 tabel SQLite: wajib 0 baris mengandung secret_key
        conn = get_connection(self.db_path)
        try:
            tables = [
                "scenarios",
                "actor_cores",
                "branches",
                "nodes",
                "actor_states",
                "relation_edges",
                "causal_anchors",
                "conversation_folders",
                "scenario_folders",
                "user_macros",
            ]
            for tbl in tables:
                rows = conn.execute(f"SELECT * FROM {tbl};").fetchall()
                for row in rows:
                    row_dump = " ".join(str(val) for val in tuple(row))
                    self.assertNotIn(
                        secret_key,
                        row_dump,
                        msg=f"PELANGGARAN PRIVASI: API key ditemukan di tabel {tbl}!",
                    )
        finally:
            conn.close()

    def test_04_llm_timeout_returns_http_200_safe_fallback_not_500(self) -> None:
        self.mock_llm.scripted_outputs.append(TimeoutError("Simulasi timeout Ollama"))
        res = self.client.post(
            "/api/turns",
            json={
                "scenario_id": "seed_kampus_anti_scam",
                "branch_id": "br_main_anti_scam",
                "parent_node_id": "nd_s0_anti_scam",
                "user_action": "Minta invoice resmi bermeterai sebelum transfer.",
                "llm_config": {"provider": "ollama", "model": "qwen2.5:7b"},
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["node"]["is_fallback"])
        self.assertIsNotNone(body["fallback_notice"])
        # Ticking clocks lama tetap utuh pada mode fallback
        self.assertEqual(body["node"]["ticking_clocks"], {"hari_menuju_acara": 7, "batas_jam_dp": 2})

    def test_05_fork_branch_returns_201_duplicate_returns_409_and_checkout_200(self) -> None:
        fork_res = self.client.post(
            "/api/branches/fork",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "from_node_id": "nd_s0_parkir",
                "new_branch_name": "opsi-subsidi-bus",
            },
        )
        self.assertEqual(fork_res.status_code, 201)
        fork_branch = fork_res.json()
        self.assertEqual(fork_branch["name"], "opsi-subsidi-bus")
        self.assertEqual(fork_branch["forked_from_node_id"], "nd_s0_parkir")

        # Nama cabang duplikat harus 409 Conflict
        dup_res = self.client.post(
            "/api/branches/fork",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "from_node_id": "nd_s0_parkir",
                "new_branch_name": "OPSI-SUBSIDI-BUS",
            },
        )
        self.assertEqual(dup_res.status_code, 409)

        # Checkout ke simpul akar kembali 200
        chk = self.client.post(
            "/api/branches/checkout",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "target_node_id": "nd_s0_parkir",
            },
        )
        self.assertEqual(chk.status_code, 200)
        self.assertEqual(chk.json()["head_node_id"], "nd_s0_parkir")

    def test_06_not_found_404_and_validation_422_contracts(self) -> None:
        missing = self.client.get("/api/scenarios/skenario_fiktif/graph")
        self.assertEqual(missing.status_code, 404)

        empty_action = self.client.post(
            "/api/turns",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "parent_node_id": "nd_s0_parkir",
                "user_action": "   ",
            },
        )
        self.assertEqual(empty_action.status_code, 422)

    def test_07_telemetry_endpoint_returns_o1_vs_chat_skill_series(self) -> None:
        # Jalankan 2 giliran terlebih dahulu
        curr = "nd_s0_parkir"
        for idx in range(2):
            r = self.client.post(
                "/api/turns",
                json={
                    "scenario_id": "seed_kebijakan_parkir",
                    "branch_id": "br_main_parkir",
                    "parent_node_id": curr,
                    "user_action": f"Aksi ke-{idx + 1}",
                    "llm_config": {"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
                },
            )
            self.assertEqual(r.status_code, 200)
            curr = r.json()["node"]["node_id"]

        tel = self.client.get(f"/api/scenarios/seed_kebijakan_parkir/telemetry?head_node_id={curr}")
        self.assertEqual(tel.status_code, 200)
        body = tel.json()
        self.assertEqual(body["ceiling_tokens"], 2200)
        self.assertEqual(body["turns"], [1, 2])
        self.assertEqual(len(body["whenyhh_input_tokens"]), 2)
        self.assertEqual(len(body["chat_skill_standard_tokens"]), 2)
        self.assertTrue(all(t <= 2200 for t in body["whenyhh_input_tokens"]))

    def test_08_export_json_and_markdown_endpoints(self) -> None:
        exp_json = self.client.get("/api/scenarios/seed_misteri_pelabuhan_1928/export?format=json")
        self.assertEqual(exp_json.status_code, 200)
        self.assertEqual(exp_json.json()["format"], "whenyhh-scenario-export-v1")

        exp_md = self.client.get("/api/scenarios/seed_misteri_pelabuhan_1928/export?format=md")
        self.assertEqual(exp_md.status_code, 200)
        self.assertIn("# Misteri Arsip Pelabuhan Nusantara 1928", exp_md.text)

    def test_09_llm_presets_and_test_connection_endpoint(self) -> None:
        presets = self.client.get("/api/llm/presets")
        self.assertEqual(presets.status_code, 200)
        self.assertIn("ollama", presets.json()["presets"])
        self.assertIn("groq", presets.json()["presets"])

        probe = self.client.post(
            "/api/llm/test",
            json={"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
        )
        self.assertEqual(probe.status_code, 200)
        self.assertTrue(probe.json()["ok"])


    def test_10_memory_editor_and_branch_ops_enforce_dry_run_preview_before_confirm(self) -> None:
        # 1. Buat cabang daun
        fork_res = self.client.post(
            "/api/branches/fork",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "from_node_id": "nd_s0_parkir",
                "new_branch_name": "cabang-uji-merge",
            },
        )
        self.assertEqual(fork_res.status_code, 201)
        alt_branch_id = fork_res.json()["branch_id"]

        # 2. Dry-run delete cabang (confirm=False) -> mengembalikan preview tanpa menghapus
        del_dry = self.client.post(
            "/api/branches/delete",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": alt_branch_id,
                "confirm": False,
            },
        )
        self.assertEqual(del_dry.status_code, 200)
        self.assertFalse(del_dry.json()["executed"])
        self.assertEqual(del_dry.json()["preview"]["risk_level"], "danger")

        # 3. Hapus cabang main harus diblokir (409 Conflict saat confirm=True)
        main_block = self.client.post(
            "/api/branches/delete",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "confirm": True,
            },
        )
        self.assertEqual(main_block.status_code, 409)

        # 4. Konfirmasi hapus cabang daun -> 200 & executed=True
        del_ok = self.client.post(
            "/api/branches/delete",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": alt_branch_id,
                "confirm": True,
            },
        )
        self.assertEqual(del_ok.status_code, 200)
        self.assertTrue(del_ok.json()["executed"])


    def test_11_memory_routes_and_vendor_status(self) -> None:
        # 1. Status aset vendor offline
        vendor_res = self.client.get("/api/vendor/status")
        self.assertEqual(vendor_res.status_code, 200)
        avail = vendor_res.json()["available"]
        self.assertTrue(avail["purify"])
        self.assertTrue(avail["marked"])

        # 2. Edit Actor Core (dry-run -> confirm)
        core_dry = self.client.patch(
            "/api/memory/scenarios/seed_kebijakan_parkir/actors/komuter_bima",
            json={"role": "Koordinator Mahasiswa Komuter", "confirm": False},
        )
        self.assertEqual(core_dry.status_code, 200)
        self.assertFalse(core_dry.json()["executed"])
        self.assertEqual(core_dry.json()["preview"]["risk_level"], "warning")

        core_ok = self.client.patch(
            "/api/memory/scenarios/seed_kebijakan_parkir/actors/komuter_bima",
            json={"role": "Koordinator Mahasiswa Komuter", "confirm": True},
        )
        self.assertEqual(core_ok.status_code, 200)
        self.assertTrue(core_ok.json()["executed"])

        # 3. Anchor CRUD (Create -> Update -> Delete dry-run)
        anc_ok = self.client.post(
            "/api/memory/anchors",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "origin_node_id": "nd_s0_parkir",
                "anchor_text": "Bus pengumpan ditambah dua unit untuk jam sibuk",
                "severity": 3,
                "confirm": True,
            },
        )
        self.assertEqual(anc_ok.status_code, 200)
        self.assertTrue(anc_ok.json()["executed"])
        created_anc = next(
            a for a in anc_ok.json()["graph"]["causal_anchors"]
            if "Bus pengumpan" in a["anchor_text"]
        )

        anc_upd = self.client.patch(
            f"/api/memory/scenarios/seed_kebijakan_parkir/anchors/{created_anc['anchor_id']}",
            json={"is_active": False, "confirm": True},
        )
        self.assertEqual(anc_upd.status_code, 200)
        self.assertTrue(anc_upd.json()["executed"])

        anc_del_dry = self.client.delete(
            f"/api/memory/scenarios/seed_kebijakan_parkir/anchors/{created_anc['anchor_id']}?confirm=false"
        )
        self.assertEqual(anc_del_dry.status_code, 200)
        self.assertFalse(anc_del_dry.json()["executed"])
        self.assertEqual(anc_del_dry.json()["preview"]["risk_level"], "danger")

        # 4. Manual State Override (termasuk needs.social & ticking_clocks)
        fork_res = self.client.post(
            "/api/branches/fork",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "from_node_id": "nd_s0_parkir",
                "new_branch_name": "cabang-merge-http",
            },
        )
        self.assertEqual(fork_res.status_code, 201)
        alt_bid = fork_res.json()["branch_id"]

        # Verifikasi checkout simpul bersama S0 dengan branch_id eksplisit mempertahankan active_branch_id
        chk_shared = self.client.post(
            "/api/branches/checkout",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "target_node_id": "nd_s0_parkir",
                "branch_id": alt_bid,
            },
        )
        self.assertEqual(chk_shared.status_code, 200)
        self.assertEqual(chk_shared.json()["active_branch_id"], alt_bid)

        ov_res = self.client.post(
            "/api/memory/state-override",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": alt_bid,
                "parent_node_id": "nd_s0_parkir",
                "reason": "Uji override social dan clocks",
                "actor_states": [
                    {
                        "actor_id": "komuter_bima",
                        "location": "Halte Utama",
                        "mood": 3,
                        "needs": {"energy": 4, "safety": 4, "social": 5},
                        "short_goal": "Memantau uji coba bus",
                    }
                ],
                "ticking_clocks": {"pekan_menuju_implementasi": 3},
                "confirm": True,
            },
        )
        self.assertEqual(ov_res.status_code, 200)
        self.assertTrue(ov_res.json()["executed"])
        bima_st = next(
            s for s in ov_res.json()["graph"]["actor_states"]
            if s["actor_id"] == "komuter_bima"
        )
        self.assertEqual(bima_st["needs"]["social"], 5)

        # 5. Merge Branch (dry-run -> confirm)
        m_dry = self.client.post(
            "/api/branches/merge",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "source_branch_id": alt_bid,
                "target_branch_id": "br_main_parkir",
                "strategy": "prefer_source",
                "confirm": False,
            },
        )
        self.assertEqual(m_dry.status_code, 200)
        self.assertFalse(m_dry.json()["executed"])
        self.assertGreaterEqual(len(m_dry.json()["preview"]["state_diffs"]), 1)

        m_ok = self.client.post(
            "/api/branches/merge",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "source_branch_id": alt_bid,
                "target_branch_id": "br_main_parkir",
                "strategy": "prefer_source",
                "confirm": True,
            },
        )
        self.assertEqual(m_ok.status_code, 200)
        self.assertTrue(m_ok.json()["executed"])

    def test_12_tutor_mode_forces_sim_off_and_passes_play_mode_to_compiler(self) -> None:
        res = self.client.post(
            "/api/turns",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "parent_node_id": "nd_s0_parkir",
                "user_action": "Jelaskan trade-off subsidi bus kampus.",
                "llm_config": {"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
                "play_mode": "tutor",
                "sim_enabled": True,
                "sim_intensity": 9,
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn("sim_off", body["node"]["sim_pulse_seed"])
        # Ticking clocks tidak berkurang ketika Sim dimatikan oleh mode tutor
        self.assertEqual(body["node"]["ticking_clocks"], {"pekan_menuju_implementasi": 5})
        last_call = self.mock_llm.recorded_calls[-1]
        self.assertIn("MODE TUTOR", last_call["messages"][0]["content"])
        self.assertIn("[Sim OFF | mode=tutor]", last_call["messages"][1]["content"])


    def test_13_turn_stream_sse_emits_stages_and_done_with_verbose_trace(self) -> None:
        resp = self.client.post(
            "/api/turns/stream",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "parent_node_id": "nd_s0_parkir",
                "user_action": "Uji aliran verbose SSE real-time.",
                "llm_config": {"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
                "verbose": True,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/event-stream", resp.headers.get("content-type", ""))
        body_text = resp.text
        self.assertIn("event: stage", body_text)
        self.assertIn('"stage": "context_compile"', body_text)
        self.assertIn("event: done", body_text)

        # Ekstrak payload JSON dari frame event: done
        done_payload = None
        for block in body_text.split("\n\n"):
            if "event: done" in block:
                for line in block.splitlines():
                    if line.startswith("data:"):
                        done_payload = json.loads(line[5:].strip())
        self.assertIsNotNone(done_payload)
        self.assertEqual(done_payload["node"]["turn_index"], 1)
        trace = done_payload.get("verbose_trace")
        self.assertIsNotNone(trace)
        self.assertLessEqual(trace["total_input_tokens"], 2200)
        self.assertGreaterEqual(len(trace["steps"]), 3)


    def test_14_create_and_delete_custom_scenario_with_full_config(self) -> None:
        # 1. Buat percakapan baru tanpa daftar aktor -> sistem otomatis membuat 2 aktor awal & relasi berarah
        create_auto = self.client.post(
            "/api/scenarios",
            json={
                "title": "Latihan Diskusi Proyek Baru",
                "segment": "umum",
                "premise": "Tim mahasiswa baru berdiskusi membagi peran proyek semester.",
                "initial_anchors": ["Tenggat demo tinggal 2 pekan"],
                "ticking_clocks": {"pekan_demo": 2},
                "rng_seed": 909,
            },
        )
        self.assertEqual(create_auto.status_code, 201)
        g = create_auto.json()
        new_sid = g["scenario"]["scenario_id"]
        self.assertEqual(g["scenario"]["title"], "Latihan Diskusi Proyek Baru")
        self.assertEqual(len(g["actor_cores"]), 2)
        self.assertEqual(len(g["relation_edges"]), 2)
        self.assertEqual(len(g["causal_anchors"]), 1)

        # 2. Jalankan 1 giliran dengan config lengkap (user_level, effort=xhigh, pov, pace, boundaries)
        turn_res = self.client.post(
            "/api/turns",
            json={
                "scenario_id": new_sid,
                "branch_id": g["active_branch_id"],
                "parent_node_id": g["head_node_id"],
                "user_action": "Bagi tugas backend dan frontend secara adil.",
                "llm_config": {"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
                "user_level": "developer",
                "play_mode": "prose",
                "effort": "xhigh",
                "pov": "third",
                "pace": 4,
                "response_length": "long",
                "language": "bilingual",
                "boundaries": "Fokus pada kolaborasi profesional.",
            },
        )
        self.assertEqual(turn_res.status_code, 200)
        self.assertEqual(turn_res.json()["node"]["turn_index"], 1)

        # 3. Hapus skenario seed bawaan wajib diblokir (HTTP 409)
        seed_block = self.client.delete("/api/scenarios/seed_kebijakan_parkir?confirm=true")
        self.assertEqual(seed_block.status_code, 409)

        # 4. Hapus percakapan kustom: dry-run (confirm=false) -> confirm=true
        del_dry = self.client.delete(f"/api/scenarios/{new_sid}?confirm=false")
        self.assertEqual(del_dry.status_code, 200)
        self.assertFalse(del_dry.json()["executed"])
        self.assertTrue(del_dry.json()["preview"]["can_execute"])

        del_ok = self.client.delete(f"/api/scenarios/{new_sid}?confirm=true")
        self.assertEqual(del_ok.status_code, 200)
        self.assertTrue(del_ok.json()["executed"])


    def test_15_folders_crud_and_assign_scenario_tabs(self) -> None:
        # 1. Buat folder baru
        f_create = self.client.post(
            "/api/folders",
            json={"name": "Riset Kebijakan", "color": "#38BDF8"},
        )
        self.assertEqual(f_create.status_code, 201)
        fid = f_create.json()["folder_id"]
        self.assertEqual(f_create.json()["color"], "#38BDF8")

        # 2. Nama folder duplikat (case-insensitive) ditolak 409
        f_dup = self.client.post(
            "/api/folders",
            json={"name": "riset kebijakan", "color": "#2DD4BF"},
        )
        self.assertEqual(f_dup.status_code, 409)

        # 3. Update folder (rename + collapse)
        f_upd = self.client.patch(
            f"/api/folders/{fid}",
            json={"name": "Arsip Kebijakan", "is_collapsed": True},
        )
        self.assertEqual(f_upd.status_code, 200)
        self.assertTrue(f_upd.json()["is_collapsed"])
        self.assertEqual(f_upd.json()["name"], "Arsip Kebijakan")

        # 4. Pindahkan skenario bawaan ke folder & verifikasi muncul pada GET /api/scenarios
        assign = self.client.patch(
            "/api/scenarios/seed_kebijakan_parkir/folder",
            json={"folder_id": fid},
        )
        self.assertEqual(assign.status_code, 200)
        self.assertEqual(assign.json()["folder_id"], fid)

        scn_list = self.client.get("/api/scenarios").json()
        parkir = next(s for s in scn_list if s["scenario_id"] == "seed_kebijakan_parkir")
        self.assertEqual(parkir["folder_id"], fid)

        # 5. Buat skenario baru langsung di dalam folder
        scn_in_fld = self.client.post(
            "/api/scenarios",
            json={
                "title": "Simulasi Tarif Bus Listrik",
                "segment": "kebijakan",
                "premise": "Rapat penentuan tarif bus listrik dalam kampus.",
                "folder_id": fid,
            },
        )
        self.assertEqual(scn_in_fld.status_code, 201)
        self.assertEqual(scn_in_fld.json()["scenario"]["folder_id"], fid)

        # 6. Hapus folder -> percakapan di dalamnya tetap aman dengan folder_id=None
        f_del = self.client.delete(f"/api/folders/{fid}")
        self.assertEqual(f_del.status_code, 200)
        self.assertTrue(f_del.json()["deleted"])

        scn_after = self.client.get("/api/scenarios").json()
        parkir_after = next(s for s in scn_after if s["scenario_id"] == "seed_kebijakan_parkir")
        self.assertIsNone(parkir_after["folder_id"])


    def test_16_clone_rename_and_inspect_config_for_scenarios_and_branches(self) -> None:
        # 1. Cek Config skenario bawaan
        cfg_res = self.client.get("/api/scenarios/seed_misteri_pelabuhan_1928/config")
        self.assertEqual(cfg_res.status_code, 200)
        cfg = cfg_res.json()
        self.assertEqual(cfg["actors_count"], 3)
        self.assertGreaterEqual(cfg["nodes_count"], 1)

        # 2. Clone penuh skenario bawaan
        clone_res = self.client.post(
            "/api/scenarios/seed_misteri_pelabuhan_1928/clone",
            json={"title": "Misteri Pelabuhan (Salinan Uji)"},
        )
        self.assertEqual(clone_res.status_code, 201)
        cloned = clone_res.json()
        cloned_sid = cloned["scenario"]["scenario_id"]
        self.assertNotEqual(cloned_sid, "seed_misteri_pelabuhan_1928")
        self.assertEqual(cloned["scenario"]["title"], "Misteri Pelabuhan (Salinan Uji)")
        self.assertEqual(len(cloned["actor_cores"]), 3)
        self.assertEqual(len(cloned["relation_edges"]), 6)

        # 3. Rename & ubah premis pada salinan
        upd = self.client.patch(
            f"/api/scenarios/{cloned_sid}",
            json={"title": "Misteri Dermaga Baru"},
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["title"], "Misteri Dermaga Baru")

        # 4. Fork & Rename cabang di salinan; blokir rename cabang 'main' (409)
        main_bid = cloned["active_branch_id"]
        main_ren = self.client.patch(f"/api/branches/{main_bid}", json={"name": "bukan-main"})
        self.assertEqual(main_ren.status_code, 409)

        fk = self.client.post(
            "/api/branches/fork",
            json={
                "scenario_id": cloned_sid,
                "from_node_id": cloned["head_node_id"],
                "new_branch_name": "jalur-a",
            },
        )
        self.assertEqual(fk.status_code, 201)
        fk_bid = fk.json()["branch_id"]

        ren = self.client.patch(f"/api/branches/{fk_bid}", json={"name": "jalur-investigasi"})
        self.assertEqual(ren.status_code, 200)
        self.assertEqual(ren.json()["name"], "jalur-investigasi")

    def test_17_macros_crud_conflict_and_reset(self) -> None:
        # 1. GET /api/macros mengisi 11 makro bawaan otomatis
        res = self.client.get("/api/macros")
        self.assertEqual(res.status_code, 200)
        items = res.json()
        self.assertGreaterEqual(len(items), 11)

        # 2. Ubah pintasan makro sistem (misal new_conversation -> Ctrl+T)
        new_conv = next(m for m in items if m["action_key"] == "new_conversation")
        upd = self.client.put(
            "/api/macros",
            json={
                "macro_id": new_conv["macro_id"],
                "action_key": "new_conversation",
                "label": new_conv["label"],
                "shortcut": "Ctrl+T",
                "category": "system",
                "command_text": "",
                "is_enabled": True,
            },
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["shortcut"], "Ctrl+T")

        # 3. Pintasan duplikat aktif ditolak 409 Conflict
        dup = self.client.put(
            "/api/macros",
            json={
                "action_key": "custom_command",
                "label": "Bentrok Shortcut",
                "shortcut": "ctrl+t",
                "category": "custom",
                "command_text": "/status",
                "is_enabled": True,
            },
        )
        self.assertEqual(dup.status_code, 409)

        # 4. Tambah & hapus makro kustom
        cus = self.client.put(
            "/api/macros",
            json={
                "action_key": "custom_command",
                "label": "Minta Bukti",
                "shortcut": "Alt+Q",
                "category": "custom",
                "command_text": "Minta bukti dokumen resmi sebelum menyetujui.",
                "is_enabled": True,
            },
        )
        self.assertEqual(cus.status_code, 200)
        cus_id = cus.json()["macro_id"]

        # Hapus makro sistem ditolak 409
        del_sys = self.client.delete(f"/api/macros/{new_conv['macro_id']}")
        self.assertEqual(del_sys.status_code, 409)

        del_cus = self.client.delete(f"/api/macros/{cus_id}")
        self.assertEqual(del_cus.status_code, 200)
        self.assertTrue(del_cus.json()["deleted"])

        # 5. Reset ke bawaan
        rst = self.client.post("/api/macros/reset")
        self.assertEqual(rst.status_code, 200)
        new_conv_after = next(m for m in rst.json() if m["action_key"] == "new_conversation")
        self.assertEqual(new_conv_after["shortcut"], "Alt+T")


    def test_18_hardware_profiles_and_custom_token_threshold_telemetry(self) -> None:
        presets = self.client.get("/api/llm/presets")
        self.assertEqual(presets.status_code, 200)
        body = presets.json()
        self.assertIn("hardware_profiles", body)
        self.assertIn("vram_24gb", body["hardware_profiles"])
        self.assertIn("vram_48gb_plus", body["hardware_profiles"])
        self.assertEqual(body["hardware_profiles"]["vram_24gb"]["num_ctx"], 32768)

        # Eksekusi 1 giliran dengan batas token custom (profil 24GB) + threshold 75%
        turn_res = self.client.post(
            "/api/turns",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "parent_node_id": "nd_s0_parkir",
                "user_action": "Uji batas token workstation 24GB.",
                "llm_config": {
                    "provider": "mock",
                    "base_url": "mock://local",
                    "model": "whenyhh-mock-v1",
                    "num_ctx": 32768,
                    "max_input_tokens": 10000,
                    "max_output_tokens": 4096,
                    "token_warning_threshold_pct": 75,
                    "sliding_window_turns": 6,
                    "max_anchors": 25,
                    "hardware_profile": "vram_24gb",
                    "gpu_vram_gb": 24,
                    "system_ram_gb": 32,
                },
            },
        )
        self.assertEqual(turn_res.status_code, 200)
        trace = turn_res.json()["verbose_trace"]
        self.assertEqual(trace["input_ceiling"], 10000)
        self.assertEqual(trace["warning_threshold_tokens"], 7500)

        # Telemetri menghormati ceiling_tokens & warning_threshold_pct kustom
        tel = self.client.get(
            "/api/scenarios/seed_kebijakan_parkir/telemetry?ceiling_tokens=10000&warning_threshold_pct=75"
        )
        self.assertEqual(tel.status_code, 200)
        t_json = tel.json()
        self.assertEqual(t_json["ceiling_tokens"], 10000)
        self.assertEqual(t_json["warning_threshold_pct"], 75)
        self.assertEqual(t_json["warning_threshold_tokens"], 7500)


    def test_19_disable_token_threshold_and_local_unlimited_mode(self) -> None:
        turn_res = self.client.post(
            "/api/turns",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "parent_node_id": "nd_s0_parkir",
                "user_action": "Uji matikan threshold dan batas token untuk model lokal.",
                "llm_config": {
                    "provider": "mock",
                    "base_url": "mock://local",
                    "model": "whenyhh-mock-v1",
                    "token_warning_threshold_pct": 0,
                    "token_threshold_enabled": False,
                    "enforce_token_limit": False,
                },
            },
        )
        self.assertEqual(turn_res.status_code, 200)
        trace = turn_res.json()["verbose_trace"]
        self.assertEqual(trace["input_ceiling"], 0)
        self.assertEqual(trace["warning_threshold_tokens"], 0)
        self.assertFalse(trace["threshold_enabled"])
        self.assertFalse(trace["token_limit_enforced"])
        self.assertFalse(trace["threshold_exceeded"])

        tel = self.client.get(
            "/api/scenarios/seed_kebijakan_parkir/telemetry?enforce_token_limit=false&threshold_enabled=false&warning_threshold_pct=0"
        )
        self.assertEqual(tel.status_code, 200)
        t_json = tel.json()
        self.assertEqual(t_json["ceiling_tokens"], 0)
        self.assertFalse(t_json["threshold_enabled"])
        self.assertFalse(t_json["enforce_token_limit"])
        self.assertEqual(t_json["warning_threshold_tokens"], 0)


    def test_20_generate_blueprint_and_ooc_endpoints(self) -> None:
        bp = self.client.post(
            "/api/scenarios/generate-blueprint",
            json={
                "prompt": "Simulasi negosiasi anggaran riset kampus antara Bima dan Bu Ratna.",
                "play_mode": "prose",
                "llm_config": {"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
            },
        )
        self.assertEqual(bp.status_code, 200)
        bp_json = bp.json()
        self.assertIn("draft", bp_json)
        self.assertGreaterEqual(len(bp_json["draft"]["actors"]), 2)

        ooc = self.client.post(
            "/api/turns/ooc",
            json={
                "scenario_id": "seed_kebijakan_parkir",
                "branch_id": "br_main_parkir",
                "head_node_id": "nd_s0_parkir",
                "ooc_text": "{tampilkan jaring relasi}",
                "llm_config": {"provider": "mock", "base_url": "mock://local", "model": "whenyhh-mock-v1"},
            },
        )
        self.assertEqual(ooc.status_code, 200)
        self.assertEqual(ooc.json()["action_taken"], "ooc_list_relations")


if __name__ == "__main__":
    unittest.main()
