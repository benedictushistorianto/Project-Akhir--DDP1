"""Uji Suite 10: Manajer Layanan Ollama & GGUF Lokal terintegrasi (100% offline/mock)."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.main import app
from app.routers import ollama_manager as om


class TestOllamaManager(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_01_suggest_name_and_modelfile_builder(self) -> None:
        self.assertEqual(
            om.suggest_ollama_name(r"D:\AI models\models\gweh\Qwen3.5-9B Uncensored Q6_K.gguf"),
            "qwen3.5-9b-uncensored-q6_k",
        )
        mf = om._build_modelfile_text(
            from_ref=r"D:\AI models\test.gguf",
            num_ctx=4096,
            temperature=0.6,
            num_gpu=32,
            top_p=0.9,
            repeat_penalty=1.1,
            system_prompt="Gunakan Bahasa Indonesia.",
        )
        self.assertIn('FROM "D:\\AI models\\test.gguf"', mf)
        self.assertIn("PARAMETER num_ctx 4096", mf)
        self.assertIn("PARAMETER num_gpu 32", mf)
        self.assertIn("PARAMETER top_p 0.9", mf)
        self.assertIn('SYSTEM """Gunakan Bahasa Indonesia."""', mf)

    def test_02_status_endpoint_returns_structured_snapshot(self) -> None:
        fake_snap = {
            "installed": True,
            "running": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "gpu": {"name": "RTX 5060", "used_mb": 5900, "total_mb": 8151, "free_mb": 2251},
            "models": [{"name": "qwen35-9b:latest", "size_gb": 6.85, "quantization": "Q6_K", "parameter_size": "9B", "modified_at": ""}],
            "running_models": [{"name": "qwen35-9b:latest", "size_gb": 7.9, "size_vram_gb": 6.2, "vram_pct": 79, "cpu_pct": 21, "context_length": 4096, "expires_at": ""}],
        }
        with patch.object(om, "_fetch_ollama_status_snapshot", new=AsyncMock(return_value=fake_snap)):
            resp = self.client.get("/api/ollama/status")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["running"])
        self.assertEqual(body["running_models"][0]["vram_pct"], 79)

    def test_03_import_gguf_rejects_missing_or_non_gguf_and_succeeds_with_valid_file(self) -> None:
        r_missing = self.client.post("/api/ollama/import-gguf", json={"gguf_path": "Z:/tidak_ada.gguf"})
        self.assertEqual(r_missing.status_code, 404)

        with tempfile.TemporaryDirectory() as tmpdir:
            bad_file = Path(tmpdir) / "bukan_model.txt"
            bad_file.write_text("hello", encoding="utf-8")
            r_ext = self.client.post("/api/ollama/import-gguf", json={"gguf_path": str(bad_file)})
            self.assertEqual(r_ext.status_code, 422)

            good_file = Path(tmpdir) / "Qwen3.5-9B-Q4_K_M.gguf"
            good_file.write_bytes(b"GGUF")
            fake_snap = {
                "installed": True,
                "running": True,
                "base_url": "http://127.0.0.1:11434/v1",
                "gpu": None,
                "models": [{"name": "qwen35-fast", "size_gb": 5.3, "quantization": "Q4_K_M", "parameter_size": "9B", "modified_at": ""}],
                "running_models": [],
            }
            with (
                patch.object(om, "_fetch_ollama_status_snapshot", new=AsyncMock(return_value=fake_snap)),
                patch.object(om, "_run_ollama_create", new=AsyncMock(return_value=(True, "success"))),
            ):
                r_ok = self.client.post(
                    "/api/ollama/import-gguf",
                    json={"gguf_path": str(good_file), "model_name": "qwen35-fast", "num_ctx": 4096, "num_gpu": 99},
                )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json()["imported_model"], "qwen35-fast")

    def test_04_modify_model_validates_names_and_creates_variant(self) -> None:
        r_bad = self.client.post(
            "/api/ollama/modify-model",
            json={"base_model": "bad name; rm -rf", "target_name": "ok-name"},
        )
        self.assertEqual(r_bad.status_code, 422)

        fake_snap = {
            "installed": True,
            "running": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "gpu": None,
            "models": [],
            "running_models": [],
        }
        with (
            patch.object(om, "_fetch_ollama_status_snapshot", new=AsyncMock(return_value=fake_snap)),
            patch.object(om, "_run_ollama_create", new=AsyncMock(return_value=(True, "success"))) as mock_create,
        ):
            r_ok = self.client.post(
                "/api/ollama/modify-model",
                json={
                    "base_model": "qwen35-9b:latest",
                    "target_name": "qwen35-9b-4k",
                    "num_ctx": 4096,
                    "num_gpu": 30,
                    "temperature": 0.65,
                },
            )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["modified_model"], "qwen35-9b-4k")
        called_modelfile = mock_create.call_args[0][1]
        self.assertIn("FROM qwen35-9b:latest", called_modelfile)
        self.assertIn("PARAMETER num_gpu 30", called_modelfile)


if __name__ == "__main__":
    unittest.main()
