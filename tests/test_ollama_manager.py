"""Uji Suite 10: Manajer Layanan Ollama & GGUF Lokal terintegrasi (100% offline/mock)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import subprocess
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

    def test_05_query_nvidia_gpu_works_under_windows_selector_event_loop(self) -> None:
        fake_cp = subprocess.CompletedProcess(
            args=["nvidia-smi"],
            returncode=0,
            stdout=(
                "Intel UHD Graphics, 100, 1024, 924, [N/A], [N/A]\n"
                "NVIDIA GeForce RTX 5060 Laptop GPU, 512, 8151, 7639, 12, 46\n"
            ),
            stderr="",
        )

        async def _run_in_selector() -> dict | None:
            with (
                patch.object(om, "_find_nvidia_smi", return_value="nvidia-smi"),
                patch.object(om.subprocess, "run", return_value=fake_cp),
            ):
                return await om._query_nvidia_gpu()

        loop = asyncio.SelectorEventLoop()
        try:
            gpu = loop.run_until_complete(_run_in_selector())
        finally:
            loop.close()

        self.assertIsNotNone(gpu)
        self.assertEqual(gpu["name"], "NVIDIA GeForce RTX 5060 Laptop GPU")
        self.assertEqual(gpu["total_mb"], 8151)
        self.assertEqual(gpu["used_mb"], 512)
        self.assertEqual(gpu["free_mb"], 7639)
        self.assertEqual(gpu["util_pct"], 12)
        self.assertEqual(gpu["temp_c"], 46)

    def test_06_resolve_gguf_finds_matching_file_and_rejects_traversal(self) -> None:
        r_bad_path = self.client.post(
            "/api/ollama/resolve-gguf",
            json={"filename": "../secret.gguf", "size_bytes": 4},
        )
        self.assertEqual(r_bad_path.status_code, 422)

        r_bad_ext = self.client.post(
            "/api/ollama/resolve-gguf",
            json={"filename": "readme.txt", "size_bytes": 4},
        )
        self.assertEqual(r_bad_ext.status_code, 422)

        with tempfile.TemporaryDirectory() as tmpdir:
            nested = Path(tmpdir) / "gweh"
            nested.mkdir(parents=True, exist_ok=True)
            model_file = nested / "Qwen3.5-9B-Test.gguf"
            payload_bytes = b"GGUF_TEST_PAYLOAD"
            model_file.write_bytes(payload_bytes)

            with patch.object(om, "_candidate_gguf_roots", return_value=[Path(tmpdir)]):
                r_ok = self.client.post(
                    "/api/ollama/resolve-gguf",
                    json={"filename": "qwen3.5-9b-test.gguf", "size_bytes": len(payload_bytes)},
                )
            self.assertEqual(r_ok.status_code, 200)
            body = r_ok.json()
            self.assertTrue(body["resolved"])
            self.assertEqual(Path(body["path"]).resolve(), model_file.resolve())
            self.assertEqual(body["suggested_name"], "qwen3.5-9b-test")

    def test_07_import_gguf_upload_streams_and_cleans_temp_file(self) -> None:
        captured_temp_paths: list[Path] = []

        async def _fake_create(model_name: str, modelfile_text: str) -> tuple[bool, str]:
            for line in modelfile_text.splitlines():
                if line.startswith("FROM "):
                    raw_path = line[5:].strip().strip('"')
                    p = Path(raw_path)
                    captured_temp_paths.append(p)
                    self.assertTrue(p.is_file(), "Temp GGUF file harus ada saat ollama create berjalan.")
                    self.assertEqual(p.read_bytes(), b"GGUF_BINARY_STREAM")
            return True, "success"

        fake_snap = {
            "installed": True,
            "running": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "gpu": None,
            "models": [{"name": "dropped-qwen", "size_gb": 0.01, "quantization": "Q4_K_M", "parameter_size": "9B", "modified_at": ""}],
            "running_models": [],
        }

        with (
            patch.object(om, "_fetch_ollama_status_snapshot", new=AsyncMock(return_value=fake_snap)),
            patch.object(om, "_run_ollama_create", side_effect=_fake_create),
        ):
            r_up = self.client.post(
                "/api/ollama/import-gguf-upload?filename=Dropped-Qwen.gguf&model_name=dropped-qwen&num_ctx=4096&num_gpu=32",
                content=b"GGUF_BINARY_STREAM",
                headers={"Content-Type": "application/octet-stream"},
            )

        self.assertEqual(r_up.status_code, 200)
        self.assertEqual(r_up.json()["imported_model"], "dropped-qwen")
        self.assertEqual(len(captured_temp_paths), 1)
        self.assertFalse(captured_temp_paths[0].exists(), "File sementara upload wajib dibersihkan setelah selesai.")


if __name__ == "__main__":
    unittest.main()
