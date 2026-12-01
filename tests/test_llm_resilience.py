"""Uji Suite 4 (Phase 2): Pipa Ketahanan JSON 4 Lapis, No-Think, & Safe Fallback."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.llm.client import HARDWARE_PROFILES, LLMCallResult, MockLLMAdapter, build_chat_payload, is_local_url, is_thinking_model, normalize_base_url
from app.llm.resilience import execute_turn_with_resilience
from app.schemas import LLMConfig, TurnResponse


VALID_TURN_DICT = {
    "narrative": "Bima membuka catatan ongkos harian di atas meja rapat dengan tenang.",
    "actor_deltas": [
        {
            "actor_id": "a_komuter",
            "location": "Aula",
            "mood": 2,
            "energy_delta": -1,
            "safety_delta": 0,
            "social_delta": 1,
            "short_goal": "Meminta skema uji coba",
        }
    ],
    "relation_deltas": [
        {
            "source_actor_id": "b_keamanan",
            "target_actor_id": "a_komuter",
            "trust_delta": 1,
            "affinity_delta": 0,
            "tension_delta": -1,
            "relation_tag": "menghargai_data",
        }
    ],
    "new_anchor": "Data pengeluaran harian mahasiswa diserahkan ke rapat",
    "updated_arc_summary": "Diskusi mulai berbasis data.",
    "suggested_choices": ["Ajukan uji coba", "Minta subsidi", "Tutup rapat"],
}

SAMPLE_MESSAGES = [
    {"role": "system", "content": "Sistem Whenyhh.ai"},
    {"role": "user", "content": "Tunjukkan data ongkos harian."},
]


class TestLLMResilience(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = LLMConfig(provider="ollama", base_url="http://127.0.0.1:11434/v1", model="qwen3:8b")

    def test_01_valid_json_passes_on_first_attempt_without_repair(self) -> None:
        client = MockLLMAdapter([json.dumps(VALID_TURN_DICT, ensure_ascii=False)])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 1)
        self.assertFalse(res.repaired_layer2)
        self.assertEqual(res.turn_response.new_anchor, VALID_TURN_DICT["new_anchor"])

    def test_02_think_tags_and_markdown_fences_cleaned_at_layer2(self) -> None:
        wrapped = (
            "<think>Saya harus menghitung delta dengan hati-hati...</think>\n"
            "<|channel>thought\nrencana singkat\n<|message>\n"
            "```json\n"
            + json.dumps(VALID_TURN_DICT, ensure_ascii=False)
            + "\n```"
        )
        client = MockLLMAdapter([wrapped])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 1)
        self.assertTrue(res.repaired_layer2)
        self.assertIn("Bima membuka catatan", res.turn_response.narrative)

    def test_03_trailing_comma_and_missing_closing_brace_repaired_without_retry(self) -> None:
        malformed = (
            '{"narrative": "Rapat berjalan lancar meski tegang.", '
            '"actor_deltas": [], '
            '"relation_deltas": [], '
            '"new_anchor": null, '
            '"updated_arc_summary": "Rapat lanjut.", '
            '"suggested_choices": ["Opsi A", "Opsi B",], '
        )
        client = MockLLMAdapter([malformed])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 1)
        self.assertTrue(res.repaired_layer2)
        self.assertEqual(res.turn_response.suggested_choices, ["Opsi A", "Opsi B"])

    def test_04_schema_error_recovers_via_single_self_healing_retry(self) -> None:
        bad_schema = json.dumps(
            {
                "narrative": "Ada kesalahan skema.",
                "actor_deltas": [],
                "relation_deltas": [],
                "extra_liar": True,
            }
        )
        client = MockLLMAdapter([bad_schema, json.dumps(VALID_TURN_DICT, ensure_ascii=False)])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 2)
        self.assertEqual(len(client.recorded_calls), 2)
        retry_user_msg = client.recorded_calls[1]["messages"][-1]["content"]
        self.assertIn("gagal validasi skema", retry_user_msg)

    def test_05_double_failure_returns_deterministic_safe_fallback_preserving_arc(self) -> None:
        bad1 = "Ini bukan JSON sama sekali, hanya prosa panjang tentang rapat kampus."
        bad2 = "Masih bukan JSON yang valid."
        client = MockLLMAdapter([bad1, bad2])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
                previous_arc_summary="Ringkasan lama yang harus terjaga.",
            )
        )
        self.assertTrue(res.is_fallback)
        self.assertEqual(res.attempts, 2)
        self.assertIsNotNone(res.fallback_notice)
        self.assertEqual(res.turn_response.actor_deltas, [])
        self.assertEqual(res.turn_response.relation_deltas, [])
        self.assertEqual(res.turn_response.updated_arc_summary, "Ringkasan lama yang harus terjaga.")
        self.assertIn("Masih bukan JSON", res.turn_response.narrative)

    def test_06_timeout_exception_returns_safe_fallback_without_raising(self) -> None:
        client = MockLLMAdapter([TimeoutError("Simulasi timeout Ollama 45s")])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
                previous_arc_summary="Ringkasan sebelum timeout.",
            )
        )
        self.assertTrue(res.is_fallback)
        self.assertEqual(res.attempts, 1)
        self.assertIn("TimeoutError", res.fallback_notice or "")
        self.assertEqual(res.turn_response.actor_deltas, [])
        self.assertEqual(res.turn_response.updated_arc_summary, "Ringkasan sebelum timeout.")

    def test_07_ollama_qwen3_payload_disables_thinking_and_sets_num_ctx(self) -> None:
        payload = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=LLMConfig(
                provider="ollama",
                base_url="http://127.0.0.1:11434/v1",
                model="qwen3:8b",
                num_ctx=4096,
                disable_thinking=True,
            ),
        )
        self.assertIs(payload.get("think"), False)
        self.assertEqual(payload.get("options"), {"num_ctx": 4096})
        self.assertEqual(payload["response_format"]["type"], "json_schema")


    def test_08_lmstudio_payload_flattens_refs_and_sets_max_tokens(self) -> None:
        payload = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=LLMConfig(
                provider="lmstudio",
                base_url="http://127.0.0.1:1235/v1",
                model="qwen3-8b-instruct",
                disable_thinking=True,
            ),
        )
        self.assertEqual(payload.get("max_tokens"), 1024)
        schema_str = json.dumps(payload["response_format"]["json_schema"]["schema"])
        self.assertNotIn("$defs", schema_str)
        self.assertNotIn("$ref", schema_str)

    def test_09_lmstudio_retry_switches_to_plain_mode_after_schema_failure(self) -> None:
        lm_cfg = LLMConfig(
            provider="lmstudio",
            base_url="http://127.0.0.1:1235/v1",
            model="qwen2.5-7b-instruct",
        )
        bad_first = '{"narrative": "terpotong"}'
        client = MockLLMAdapter([bad_first, json.dumps(VALID_TURN_DICT, ensure_ascii=False)])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=lm_cfg,
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 2)
        self.assertEqual(client.recorded_calls[0]["response_format_mode"], "json_schema")
        self.assertEqual(client.recorded_calls[1]["response_format_mode"], "none")


    def test_10_normalize_base_url_fixes_localhost_ipv6_and_missing_v1(self) -> None:
        self.assertEqual(
            normalize_base_url("http://localhost:1234", "lmstudio"),
            "http://127.0.0.1:1234/v1",
        )
        self.assertEqual(
            normalize_base_url("http://localhost:1235/v1/", "lmstudio"),
            "http://127.0.0.1:1235/v1",
        )
        self.assertEqual(
            normalize_base_url("http://127.0.0.1:11434", "ollama"),
            "http://127.0.0.1:11434/v1",
        )
        self.assertTrue(is_local_url("http://127.0.0.1:1234/v1"))
        self.assertTrue(is_local_url("http://localhost:1234/v1"))
        self.assertFalse(is_local_url("https://api.groq.com/openai/v1"))

    def test_11_streaming_emits_verbose_events_and_records_steps(self) -> None:
        client = MockLLMAdapter([json.dumps(VALID_TURN_DICT, ensure_ascii=False)])
        events: list[dict] = []

        async def _capture(ev: dict) -> None:
            events.append(ev)

        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=LLMConfig(provider="lmstudio", base_url="http://127.0.0.1:1234/v1", model="qwen2.5-7b"),
                on_event=_capture,
            )
        )
        self.assertFalse(res.is_fallback)
        stages = [e.get("stage") for e in events]
        self.assertIn("llm_connect", stages)
        self.assertIn("writing", stages)
        self.assertIn("validating", stages)
        self.assertGreaterEqual(len(res.steps), 2)


    def test_12_thinking_only_model_gets_expanded_max_tokens_and_reasoning_budget(self) -> None:
        self.assertTrue(is_thinking_model("qwen3-4b-thinking-2507"))
        self.assertFalse(is_thinking_model("qwen3-8b-instruct"))

        payload = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=LLMConfig(
                provider="custom",
                base_url="http://127.0.0.1:8080/v1",
                model="qwen3-4b-thinking-2507",
                num_ctx=4096,
                disable_thinking=True,
            ),
        )
        self.assertGreaterEqual(payload["max_tokens"], 3072)
        self.assertEqual(payload.get("reasoning_budget"), 384)

    def test_13_thinking_truncation_never_leaks_english_cot_into_narrative_fallback(self) -> None:
        cot = "Okay, so the user mentioned that the previous JSON output failed validation. Let me think..."
        trunc1 = LLMCallResult(
            raw_text="",
            prompt_tokens=1016,
            completion_tokens=0,
            latency_ms=5000,
            model="qwen3-4b-thinking-2507",
            provider="custom",
            used_response_format="json_schema",
            reasoning_tokens=999,
            reasoning_text=cot,
            ttft_ms=500,
            tokens_per_sec=200.0,
        )
        trunc2 = LLMCallResult(
            raw_text="",
            prompt_tokens=1050,
            completion_tokens=0,
            latency_ms=5200,
            model="qwen3-4b-thinking-2507",
            provider="custom",
            used_response_format="json_schema",
            reasoning_tokens=1100,
            reasoning_text=cot,
            ttft_ms=480,
            tokens_per_sec=200.0,
        )
        client = MockLLMAdapter([trunc1, trunc2])
        cfg = LLMConfig(
            provider="custom",
            base_url="http://127.0.0.1:8080/v1",
            model="qwen3-4b-thinking-2507",
            num_ctx=4096,
        )
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=cfg,
                previous_arc_summary="Ringkasan tetap aman.",
            )
        )
        self.assertTrue(res.is_fallback)
        self.assertEqual(res.attempts, 2)
        self.assertNotIn("Okay, so the user", res.turn_response.narrative)
        self.assertIn("Model berpikir", res.turn_response.narrative)
        self.assertEqual(res.turn_response.updated_arc_summary, "Ringkasan tetap aman.")
        self.assertGreaterEqual(client.recorded_calls[1]["max_tokens"], 3072)
        self.assertIn("Berpikirlah sangat singkat", client.recorded_calls[1]["messages"][-1]["content"])


    def test_14_high_vram_custom_token_limits_and_hardware_profiles(self) -> None:
        for prof in ("cpu_low", "vram_8gb", "vram_12gb", "vram_16gb", "vram_24gb", "vram_48gb_plus", "custom_pc"):
            self.assertIn(prof, HARDWARE_PROFILES)

        cfg_24gb = LLMConfig(
            provider="ollama",
            base_url="http://127.0.0.1:11434/v1",
            model="qwen3:32b-q4",
            num_ctx=32768,
            max_input_tokens=10000,
            max_output_tokens=4096,
            reasoning_budget=2048,
            token_warning_threshold_pct=80,
            sliding_window_turns=8,
            max_anchors=30,
            hardware_profile="vram_24gb",
            gpu_vram_gb=24,
            system_ram_gb=32,
            disable_thinking=True,
        )
        payload = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=cfg_24gb,
        )
        self.assertEqual(payload["options"]["num_ctx"], 32768)
        self.assertEqual(payload["max_tokens"], 4096)

        cfg_48gb_thinking = LLMConfig(
            provider="custom",
            base_url="http://127.0.0.1:8080/v1",
            model="qwen3-32b-thinking",
            num_ctx=65536,
            max_input_tokens=16384,
            max_output_tokens=8192,
            reasoning_budget=3072,
            hardware_profile="vram_48gb_plus",
            gpu_vram_gb=48,
            system_ram_gb=64,
            disable_thinking=True,
        )
        p2 = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=cfg_48gb_thinking,
        )
        self.assertEqual(p2["max_tokens"], 8192)
        self.assertEqual(p2["reasoning_budget"], 3072)


    def test_15_disable_token_limits_omits_max_tokens_and_allows_zero_threshold(self) -> None:
        cfg_free = LLMConfig(
            provider="ollama",
            base_url="http://127.0.0.1:11434/v1",
            model="qwen3-4b-thinking-2507",
            num_ctx=16384,
            token_warning_threshold_pct=0,
            token_threshold_enabled=False,
            enforce_token_limit=False,
        )
        self.assertEqual(cfg_free.token_warning_threshold_pct, 0)
        self.assertFalse(cfg_free.token_threshold_enabled)
        self.assertFalse(cfg_free.enforce_token_limit)

        payload = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=cfg_free,
        )
        self.assertNotIn("max_tokens", payload)
        self.assertNotIn("reasoning_budget", payload)
        self.assertEqual(payload["options"]["num_ctx"], 16384)
        self.assertEqual(payload["options"]["num_predict"], -1)

    def test_16_orphan_closing_think_and_multi_brace_preamble_parsed_cleanly(self) -> None:
        raw_orphan = (
            'Okay, format keluaran harus {"narrative": "str", "actor_deltas": []}.\n'
            "</think>\n"
            "Berikut respons JSON terstruktur:\n"
            + json.dumps(
                {
                    **VALID_TURN_DICT,
                    "narrative": '"Tunggu sebentar," ujar Bima sambil membuka map anggaran di meja rapat.',
                },
                ensure_ascii=False,
            )
        )
        client = MockLLMAdapter([raw_orphan])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=LLMConfig(
                    provider="lmstudio",
                    base_url="http://127.0.0.1:1234/v1",
                    model="heretic-local-8b",
                    enforce_token_limit=False,
                ),
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 1)
        self.assertTrue(res.repaired_layer2)
        self.assertIn('"Tunggu sebentar," ujar Bima', res.turn_response.narrative)

    def test_17_unlimited_local_mode_normalizes_partial_json_and_elevates_4k_ctx(self) -> None:
        cfg_ollama_default_4k = LLMConfig(
            provider="ollama",
            base_url="http://127.0.0.1:11434/v1",
            model="heretic-gemma3:12b",
            num_ctx=4096,
            enforce_token_limit=False,
            disable_thinking=True,
        )
        p_ollama = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=cfg_ollama_default_4k,
        )
        self.assertEqual(p_ollama["options"]["num_ctx"], 16384)
        self.assertEqual(p_ollama["options"]["num_predict"], -1)
        self.assertIs(p_ollama.get("think"), False)

        cfg_lm_heretic = LLMConfig(
            provider="custom",
            base_url="http://127.0.0.1:8080/v1",
            model="heretic-8b-q4_k_m.gguf",
            enforce_token_limit=False,
            disable_thinking=True,
        )
        p_lm = build_chat_payload(
            messages=SAMPLE_MESSAGES,
            json_schema=TurnResponse.model_json_schema(),
            config=cfg_lm_heretic,
        )
        self.assertEqual(p_lm.get("chat_template_kwargs"), {"enable_thinking": False})

        partial_json = json.dumps(
            {
                "narrative": '"Kita tidak bisa menunda verifikasi ini," tegas Nadia di ruang sekretariat.',
                "actor_deltas": [{"actor_id": "a_komuter", "mood": "optimis", "energy": "-1"}],
                "choices": [{"text": "Periksa dokumen"}, {"label": "Hubungi saksi"}],
            },
            ensure_ascii=False,
        )
        client = MockLLMAdapter([partial_json])
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=cfg_lm_heretic,
                previous_arc_summary="Arc sebelumnya terjaga.",
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertEqual(res.attempts, 1)
        self.assertEqual(res.turn_response.actor_deltas[0].mood, 3)
        self.assertEqual(res.turn_response.actor_deltas[0].energy_delta, -1)
        self.assertEqual(res.turn_response.actor_deltas[0].location, "")
        self.assertEqual(res.turn_response.updated_arc_summary, "Arc sebelumnya terjaga.")
        self.assertEqual(res.turn_response.suggested_choices, ["Periksa dokumen", "Hubungi saksi"])

    def test_18_salvaged_narrative_preserves_escaped_quotes_when_json_cut_off(self) -> None:
        cut_off_1 = '{"narrative": "\\"Jangan sentuh lemari besi itu!\\" bisik Ratna sambil menunjuk bekas lumpur hitam'
        cut_off_2 = '{"narrative": "\\"Jangan sentuh lemari besi itu!\\" bisik Ratna sambil menunjuk bekas lumpur hitam'
        # Non-JSON garbage to force fallback path test when narrative is tiny or unparseable:
        unparseable_1 = '{"narrative": "\\"Awas!\\" teriak Ratna saat lampu minyak padam mendadak di gudang arsip'
        client = MockLLMAdapter([cut_off_1, unparseable_1])
        # Force strict mode + non-coercible broken token to test _extract_salvaged_narrative directly
        from app.llm.resilience import _extract_salvaged_narrative
        salvaged = _extract_salvaged_narrative(unparseable_1)
        self.assertIn('"Awas!" teriak Ratna', salvaged)
        self.assertNotIn("Format keluaran model tidak sesuai skema", salvaged)
        # Also verify json-repair + coercion recovers truncated JSON end-to-end without fallback!
        res = asyncio.run(
            execute_turn_with_resilience(
                client=client,
                messages=SAMPLE_MESSAGES,
                config=self.cfg,
                previous_arc_summary="Arsip pelabuhan.",
            )
        )
        self.assertFalse(res.is_fallback)
        self.assertIn('"Awas!" teriak Ratna', res.turn_response.narrative)


if __name__ == "__main__":
    unittest.main()
