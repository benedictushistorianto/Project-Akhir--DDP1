"""Klien LLM OpenAI-Compatible (Ollama, LM Studio, BYOM Cloud Gratis) & MockLLMAdapter.

Aturan keamanan & keandalan:
- Seluruh panggilan jaringan memakai httpx.AsyncClient (dilarang memakai requests sinkron).
- Kunci API BYOM hanya diteruskan lewat parameter argumen ephemeral ke header
  Authorization: Bearer <key>; TIDAK pernah disimpan di objek/database/log.
- Alamat lokal (127.0.0.1 / localhost) memakai trust_env=False agar proxy/VPN sistem
  Windows tidak membajak koneksi LM Studio/Ollama, plus auto-konversi localhost -> 127.0.0.1
  untuk mencegah galat IPv6 ::1 dan retry transport 1x saat soket keep-alive terputus.
- Mendukung streaming SSE token-by-token (`complete_stream`) untuk membedakan fase
  `reasoning` (<think> / reasoning_content) dan `writing` secara real-time.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass
import json
import re
import logging
import time
from typing import Any, Awaitable, Callable, Literal, Sequence
from urllib.parse import urlparse, urlunparse

try:
    import httpx
except ImportError:  # pragma: no cover - sandbox fallback tanpa paket eksternal
    httpx = None  # type: ignore[assignment]

from app.engine.context_compiler import estimate_tokens
from app.schemas import LLMConfig, LLMProvider, LLMTestResponse

logger = logging.getLogger("uvicorn.error")

ResponseFormatMode = Literal["json_schema", "json_object", "none"]
ProgressCallback = Callable[[dict[str, Any]], Awaitable[None]]
DEFAULT_MAX_TOKENS = 1024


PROVIDER_PRESETS: dict[LLMProvider, dict[str, Any]] = {
    "ollama": {
        "label": "Ollama (Lokal GPU / CPU)",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:7b",
        "requires_api_key": False,
        "is_local": True,
        "trains_on_free_tier": False,
        "privacy_note": "100% lokal di perangkat Anda (0 transmisi data keluar).",
    },
    "lmstudio": {
        "label": "LM Studio (Lokal)",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_model": "qwen2.5-7b-instruct",
        "requires_api_key": False,
        "is_local": True,
        "trains_on_free_tier": False,
        "privacy_note": "100% lokal; tutup GUI Electron saat rekaman OBS dan pakai lms server start.",
    },
    "groq": {
        "label": "Groq Free Plan (BYOM Cloud)",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "qwen/qwen3-32b",
        "requires_api_key": True,
        "is_local": False,
        "trains_on_free_tier": False,
        "privacy_note": "BYOM Cloud: kunci hanya di sessionStorage; hindari mengunggah PII warga.",
    },
    "gemini": {
        "label": "Google Gemini AI Studio (BYOM Free)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "gemini-2.5-flash",
        "requires_api_key": True,
        "is_local": False,
        "trains_on_free_tier": True,
        "privacy_note": "PERINGATAN PRIVASI: Tier gratis Gemini melatih/meninjau konten. Dilarang kirim data pribadi nyata.",
    },
    "openrouter": {
        "label": "OpenRouter :free (BYOM Cloud)",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "google/gemma-3-27b-it:free",
        "requires_api_key": True,
        "is_local": False,
        "trains_on_free_tier": True,
        "privacy_note": "Kebijakan retensi bergantung sub-provider model :free. Jangan kirim data sensitif.",
    },
    "custom": {
        "label": "Custom OpenAI-Compatible (llama-server / GGUF Lokal)",
        "base_url": "http://127.0.0.1:8080/v1",
        "default_model": "local-gguf",
        "requires_api_key": False,
        "is_local": True,
        "trains_on_free_tier": False,
        "privacy_note": "Endpoint lokal kustom (mis. llama-server untuk file .gguf Hugging Face).",
    },
    "mock": {
        "label": "Mock Offline (Bebas GPU & Internet)",
        "base_url": "mock://local",
        "default_model": "whenyhh-mock-v1",
        "requires_api_key": False,
        "is_local": True,
        "trains_on_free_tier": False,
        "privacy_note": "Simulasi deterministik 100% offline untuk pengujian & demo tanpa GPU.",
    },
}


HARDWARE_PROFILES: dict[str, dict[str, Any]] = {
    "cpu_low": {
        "label": "CPU / GPU 4-6 GB VRAM (Hemat)",
        "gpu_vram_gb": 4,
        "system_ram_gb": 8,
        "num_ctx": 4096,
        "max_input_tokens": 1800,
        "max_output_tokens": 768,
        "reasoning_budget": 256,
        "token_warning_threshold_pct": 80,
        "sliding_window_turns": 2,
        "max_anchors": 8,
        "recommended_models": "qwen3:4b, qwen2.5:3b, gemma3:4b",
        "note": "Cocok untuk laptop tanpa GPU diskret atau GPU 4-6 GB VRAM agar respons tetap ringan.",
    },
    "vram_8gb": {
        "label": "GPU 8 GB VRAM (Standar / Seimbang)",
        "gpu_vram_gb": 8,
        "system_ram_gb": 16,
        "num_ctx": 4096,
        "max_input_tokens": 2200,
        "max_output_tokens": 1024,
        "reasoning_budget": 384,
        "token_warning_threshold_pct": 85,
        "sliding_window_turns": 2,
        "max_anchors": 10,
        "recommended_models": "qwen2.5:7b, qwen3:8b, qwen3-4b-instruct",
        "note": "Profil bawaan yang aman berjalan bersamaan dengan rekaman layar OBS 1080p.",
    },
    "vram_12gb": {
        "label": "GPU 12 GB VRAM (RTX 3060 / 4070)",
        "gpu_vram_gb": 12,
        "system_ram_gb": 16,
        "num_ctx": 8192,
        "max_input_tokens": 3600,
        "max_output_tokens": 2048,
        "reasoning_budget": 768,
        "token_warning_threshold_pct": 85,
        "sliding_window_turns": 4,
        "max_anchors": 15,
        "recommended_models": "qwen2.5:14b-q4, gemma3:12b, qwen3:8b-q8",
        "note": "Ruang konteks lebih lega (8K) dengan 4 giliran memori langsung dan 15 jangkar kausal.",
    },
    "vram_16gb": {
        "label": "GPU 16 GB VRAM (RTX 4060 Ti 16G / 4080 / 5070 Ti)",
        "gpu_vram_gb": 16,
        "system_ram_gb": 32,
        "num_ctx": 16384,
        "max_input_tokens": 6000,
        "max_output_tokens": 3072,
        "reasoning_budget": 1024,
        "token_warning_threshold_pct": 85,
        "sliding_window_turns": 6,
        "max_anchors": 20,
        "recommended_models": "qwen3:14b, qwen2.5:14b-q6, mistral-small-24b-q4",
        "note": "Ideal untuk narasi panjang, model 14B-24B, dan model thinking dengan konteks 16K.",
    },
    "vram_24gb": {
        "label": "GPU 24 GB VRAM (RTX 3090 / 4090 / Apple 32GB)",
        "gpu_vram_gb": 24,
        "system_ram_gb": 32,
        "num_ctx": 32768,
        "max_input_tokens": 10000,
        "max_output_tokens": 4096,
        "reasoning_budget": 2048,
        "token_warning_threshold_pct": 85,
        "sliding_window_turns": 8,
        "max_anchors": 30,
        "recommended_models": "qwen3:32b-q4, gemma3:27b, qwen2.5:32b-q4",
        "note": "Workstation kelas berat: konteks 32K, 8 giliran memori bersih, dan 30 jangkar aktif.",
    },
    "vram_48gb_plus": {
        "label": "GPU 48 GB+ / Multi-GPU / Apple 64GB+ (Ultra)",
        "gpu_vram_gb": 48,
        "system_ram_gb": 64,
        "num_ctx": 65536,
        "max_input_tokens": 16384,
        "max_output_tokens": 8192,
        "reasoning_budget": 4096,
        "token_warning_threshold_pct": 90,
        "sliding_window_turns": 12,
        "max_anchors": 40,
        "recommended_models": "qwen3:32b-q8, llama3.3:70b, deepseek-r1:70b",
        "note": "Kapasitas maksimal untuk model 32B-70B, konteks 64K-128K, dan simulasi multi-bab panjang.",
    },
    "custom_pc": {
        "label": "Kustom Spesifikasi PC Sendiri",
        "gpu_vram_gb": 16,
        "system_ram_gb": 32,
        "num_ctx": 8192,
        "max_input_tokens": 4096,
        "max_output_tokens": 2048,
        "reasoning_budget": 768,
        "token_warning_threshold_pct": 85,
        "sliding_window_turns": 4,
        "max_anchors": 16,
        "recommended_models": "Sesuaikan VRAM & RAM Anda lalu klik Hitung Rekomendasi",
        "note": "Bebas mengatur VRAM, RAM, num_ctx (hingga 131.072), batas input/output, dan threshold.",
    },
}

@dataclass(frozen=True)
class LLMCallResult:
    raw_text: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    model: str
    provider: LLMProvider
    reasoning_tokens: int = 0
    reasoning_text: str = ""
    ttft_ms: int = 0
    tokens_per_sec: float = 0.0
    used_response_format: str = "json_schema"


def normalize_base_url(base_url: str, provider: LLMProvider) -> str:
    """Normalisasi URL lokal: validasi skema http/https, konversi localhost -> 127.0.0.1, dan lengkapi /v1."""
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned or provider == "mock":
        return cleaned
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Skema URL LLM tidak diizinkan: '{scheme or 'kosong'}'. Gunakan http:// atau https://.")
    host = (parsed.hostname or "").lower()
    if host == "localhost":
        netloc = f"127.0.0.1:{parsed.port}" if parsed.port else "127.0.0.1"
        parsed = parsed._replace(netloc=netloc)
    if provider in ("ollama", "lmstudio", "custom") and parsed.path in ("", "/"):
        parsed = parsed._replace(path="/v1")
    return urlunparse(parsed).rstrip("/")


def is_local_url(url: str) -> bool:
    """Deteksi apakah endpoint berada di loopback lokal agar proxy sistem dilewati."""
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


class BaseLLMClient(ABC):
    @abstractmethod
    async def complete(
        self,
        *,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        config: LLMConfig,
        api_key: str | None = None,
        response_format_mode: ResponseFormatMode = "json_schema",
        timeout_sec: float = 90.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMCallResult:
        """Kirim prompt ke LLM dan kembalikan teks mentah beserta telemetri."""

    async def complete_stream(
        self,
        *,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        config: LLMConfig,
        api_key: str | None = None,
        response_format_mode: ResponseFormatMode = "json_schema",
        timeout_sec: float = 120.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        on_progress: ProgressCallback | None = None,
    ) -> LLMCallResult:
        """Default streaming fallback mendelegasikan ke complete() (di-override klien HTTP)."""
        return await self.complete(
            messages=messages,
            json_schema=json_schema,
            config=config,
            api_key=api_key,
            response_format_mode=response_format_mode,
            timeout_sec=timeout_sec,
            max_tokens=max_tokens,
        )


def flatten_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline seluruh $defs/$ref, hapus metadata non-struktural, dan lengkapi required untuk strict GBNF."""
    if not schema:
        return {}
    defs = schema.get("$defs") or {}

    def _resolve(node: Any) -> Any:
        if isinstance(node, list):
            return [_resolve(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref_str = str(node["$ref"])
            ref_name = ref_str.rsplit("/", 1)[-1]
            if ref_name in defs:
                return _resolve(defs[ref_name])
        cleaned: dict[str, Any] = {}
        for k, v in node.items():
            if k in ("$defs", "title", "description", "default"):
                continue
            cleaned[k] = _resolve(v)
        # Strict JSON Schema (OpenAI/Ollama/LM Studio/llama.cpp GBNF) mensyaratkan
        # seluruh kunci pada properties tercantum di required ketika additionalProperties=false.
        if cleaned.get("type") == "object" and isinstance(cleaned.get("properties"), dict):
            prop_keys = list(cleaned["properties"].keys())
            existing_req = list(cleaned.get("required") or [])
            for pk in prop_keys:
                if pk not in existing_req:
                    existing_req.append(pk)
            cleaned["required"] = existing_req
            cleaned["additionalProperties"] = False
        return cleaned

    resolved = _resolve(schema)
    return resolved if isinstance(resolved, dict) else {}


_THINKING_MODEL_RE = re.compile(r"(?:thinking|deepseek-r1|\br1\b|qwq|reasoning)", flags=re.IGNORECASE)
_HYBRID_THINK_MODEL_RE = re.compile(r"(?:qwen3|deepseek-r1|qwq|gemma-?4|gemma4|thinking|reasoning)", flags=re.IGNORECASE)


def is_thinking_model(model_name: str) -> bool:
    """Deteksi model khusus penalaran (misal qwen3-4b-thinking-2507, deepseek-r1, qwq)."""
    return bool(_THINKING_MODEL_RE.search(model_name or ""))


def _salvage_json_from_reasoning(reasoning: str) -> str:
    """Hanya ambil teks dari reasoning jika benar-benar memuat objek JSON TurnResponse."""
    if not reasoning:
        return ""
    if "{" in reasoning and "}" in reasoning and '"narrative"' in reasoning:
        return reasoning
    return ""


def _compute_safe_local_num_ctx(messages: list[dict[str, str]], configured_ctx: int) -> int:
    """Pastikan num_ctx Ollama cukup luas untuk menampung prompt mode bebas + ruang respons JSON."""
    prompt_est = sum(estimate_tokens(m.get("content", "")) for m in messages)
    needed = prompt_est + 4096
    if needed <= configured_ctx:
        return int(configured_ctx)
    # Naikkan bertahap ke kelipatan 4096 agar system prompt berisi skema JSON tidak tergusur KV-cache
    stepped = ((needed + 4095) // 4096) * 4096
    return min(131072, max(int(configured_ctx), stepped))


def build_chat_payload(
    *,
    messages: list[dict[str, str]],
    json_schema: dict[str, Any],
    config: LLMConfig,
    response_format_mode: ResponseFormatMode = "json_schema",
    max_tokens: int = DEFAULT_MAX_TOKENS,
    include_template_kwargs: bool = True,
    stream: bool = False,
) -> dict[str, Any]:
    """Bangun body JSON OpenAI-compatible beserta batas max_tokens & kendali thinking."""
    model_lower = config.model.lower()
    thinking_only = is_thinking_model(config.model)
    hybrid_think = bool(_HYBRID_THINK_MODEL_RE.search(model_lower))

    unlimited_local = (not config.enforce_token_limit) and max_tokens >= 256
    payload: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "temperature": config.temperature,
        "stream": bool(stream),
    }
    if not unlimited_local:
        base_max = int(config.max_output_tokens) if max_tokens == DEFAULT_MAX_TOKENS else int(max_tokens)
        effective_max_tokens = max(16, base_max)
        # Model khusus thinking (misal qwen3-4b-thinking-2507) butuh ruang token lebih luas
        # agar selesai menalar DAN sempat menulis objek JSON lengkap tanpa terpotong.
        if max_tokens >= 256 and (thinking_only or not config.disable_thinking):
            ctx_budget = max(2560, min(8192, int(config.num_ctx) - 1024))
            if effective_max_tokens <= DEFAULT_MAX_TOKENS:
                effective_max_tokens = max(effective_max_tokens, min(4096, ctx_budget))
            else:
                effective_max_tokens = min(effective_max_tokens, max(256, int(config.num_ctx) - 512))
        payload["max_tokens"] = effective_max_tokens

    if response_format_mode == "json_schema" and json_schema:
        flat_schema = flatten_json_schema(json_schema)
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "turn_response",
                "strict": True,
                "schema": flat_schema,
            },
        }
    elif response_format_mode == "json_object":
        payload["response_format"] = {"type": "json_object"}

    if config.provider == "ollama":
        eff_ctx = (
            _compute_safe_local_num_ctx(messages, config.num_ctx)
            if unlimited_local
            else int(config.num_ctx)
        )
        payload["options"] = {"num_ctx": eff_ctx}
        if config.disable_thinking and hybrid_think:
            payload["think"] = False
    elif include_template_kwargs and config.disable_thinking:
        if hybrid_think:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        if (not unlimited_local) and thinking_only and config.provider in ("custom", "lmstudio") and config.reasoning_budget > 0:
            # Batasi panjang penalaran sesuai preferensi pengguna agar llama-server cepat menutup </think>
            payload["reasoning_budget"] = int(config.reasoning_budget)

    return payload


def _extract_message_and_reasoning(data: dict[str, Any]) -> tuple[str, str]:
    choices = data.get("choices") or []
    if not choices:
        return "", ""
    msg = choices[0].get("message") or {}
    content = msg.get("content") if isinstance(msg.get("content"), str) else ""
    reasoning = ""
    for alt_key in ("reasoning_content", "reasoning"):
        alt_val = msg.get(alt_key)
        if isinstance(alt_val, str) and alt_val.strip():
            reasoning = alt_val
            break
    if not content.strip() and reasoning.strip():
        return _salvage_json_from_reasoning(reasoning), reasoning
    return content, reasoning


def _fallback_mode_chain(
    provider: LLMProvider,
    initial_mode: ResponseFormatMode,
) -> list[tuple[ResponseFormatMode, bool]]:
    chain: list[tuple[ResponseFormatMode, bool]] = [(initial_mode, True)]
    if initial_mode == "json_schema":
        if provider == "lmstudio":
            chain.append(("none", False))
        else:
            chain.append(("json_object", False))
            chain.append(("none", False))
    elif initial_mode == "json_object":
        chain.append(("none", False))
    return chain


def _build_httpx_client(url: str, read_timeout: float) -> Any:
    local = is_local_url(url)
    timeout_obj = httpx.Timeout(
        connect=12.0 if local else 15.0,
        read=read_timeout,
        write=15.0,
        pool=10.0,
    )
    limits = httpx.Limits(
        max_keepalive_connections=0 if local else 10,
        max_connections=20,
    )
    return httpx.AsyncClient(
        timeout=timeout_obj,
        trust_env=not local,
        limits=limits,
    )


class OpenAICompatibleClient(BaseLLMClient):
    """Klien tunggal asinkron untuk Ollama, LM Studio, Groq, Gemini, dan OpenRouter."""

    async def complete(
        self,
        *,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        config: LLMConfig,
        api_key: str | None = None,
        response_format_mode: ResponseFormatMode = "json_schema",
        timeout_sec: float = 90.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMCallResult:
        if config.provider == "mock":
            mock = MockLLMAdapter()
            return await mock.complete(
                messages=messages,
                json_schema=json_schema,
                config=config,
                api_key=None,
                response_format_mode=response_format_mode,
                timeout_sec=timeout_sec,
                max_tokens=max_tokens,
            )

        if httpx is None:
            raise RuntimeError("Pustaka httpx belum terpasang di lingkungan Python ini.")

        base_url = normalize_base_url(config.base_url, config.provider)
        url = f"{base_url}/chat/completions"

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if is_local_url(url):
            headers["Connection"] = "close"
        effective_key = (api_key or "").strip()
        if effective_key:
            headers["Authorization"] = f"Bearer {effective_key}"
        elif config.provider in ("ollama", "lmstudio", "custom"):
            headers["Authorization"] = f"Bearer {config.provider}"

        fallback_modes = _fallback_mode_chain(config.provider, response_format_mode)
        started = time.perf_counter()
        used_mode: str = response_format_mode

        logger.info(
            "[Whenyhh LLM] -> POST %s | provider=%s model=%s mode=%s max_tokens=%d",
            url,
            config.provider,
            config.model,
            response_format_mode,
            max_tokens,
        )

        last_exc: Exception | None = None
        data: dict[str, Any] = {}
        for transport_try in range(2):
            try:
                async with _build_httpx_client(url, read_timeout=timeout_sec) as client:
                    resp = None
                    for idx, (mode, allow_tpl_kwargs) in enumerate(fallback_modes):
                        used_mode = mode
                        payload = build_chat_payload(
                            messages=messages,
                            json_schema=json_schema,
                            config=config,
                            response_format_mode=mode,
                            max_tokens=max_tokens,
                            include_template_kwargs=allow_tpl_kwargs,
                            stream=False,
                        )
                        resp = await client.post(url, headers=headers, json=payload)
                        if resp.status_code in (400, 422) and idx < len(fallback_modes) - 1:
                            logger.warning(
                                "[Whenyhh LLM] HTTP %d pada mode=%s; fallback otomatis ke mode=%s",
                                resp.status_code,
                                mode,
                                fallback_modes[idx + 1][0],
                            )
                            continue
                        break

                    assert resp is not None
                    resp.raise_for_status()
                    data = resp.json()
                    last_exc = None
                    break
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError) as exc:
                last_exc = exc
                if transport_try == 0:
                    logger.warning(
                        "[Whenyhh LLM] Gangguan jaringan sementara (%s); mencoba koneksi ulang 1x...",
                        type(exc).__name__,
                    )
                    await asyncio.sleep(0.4)
                    continue
                raise

        if last_exc is not None:
            raise last_exc

        elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
        raw_text, reasoning_text = _extract_message_and_reasoning(data)
        usage = data.get("usage") or {}
        prompt_tok = int(
            usage.get("prompt_tokens")
            or sum(estimate_tokens(m.get("content", "")) for m in messages)
        )
        completion_tok = int(usage.get("completion_tokens") or estimate_tokens(raw_text))
        reasoning_tok = estimate_tokens(reasoning_text) if reasoning_text else 0
        tps = round((completion_tok + reasoning_tok) / max(0.05, elapsed_ms / 1000.0), 1)

        logger.info(
            "[Whenyhh LLM] <- 200 OK (%d ms) | prompt=%d tok, out=%d tok, think=%d tok (%.1f tok/s)",
            elapsed_ms,
            prompt_tok,
            completion_tok,
            reasoning_tok,
            tps,
        )

        return LLMCallResult(
            raw_text=raw_text,
            prompt_tokens=prompt_tok,
            completion_tokens=completion_tok,
            latency_ms=elapsed_ms,
            model=config.model,
            provider=config.provider,
            reasoning_tokens=reasoning_tok,
            reasoning_text=reasoning_text,
            ttft_ms=elapsed_ms,
            tokens_per_sec=tps,
            used_response_format=used_mode,
        )

    async def complete_stream(
        self,
        *,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        config: LLMConfig,
        api_key: str | None = None,
        response_format_mode: ResponseFormatMode = "json_schema",
        timeout_sec: float = 120.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        on_progress: ProgressCallback | None = None,
    ) -> LLMCallResult:
        """Inferensi SSE real-time dengan deteksi fase reasoning vs writing dan metrik tok/s."""
        if config.provider == "mock":
            mock = MockLLMAdapter()
            return await mock.complete_stream(
                messages=messages,
                json_schema=json_schema,
                config=config,
                api_key=None,
                response_format_mode=response_format_mode,
                timeout_sec=timeout_sec,
                max_tokens=max_tokens,
                on_progress=on_progress,
            )

        if httpx is None:
            raise RuntimeError("Pustaka httpx belum terpasang di lingkungan Python ini.")

        base_url = normalize_base_url(config.base_url, config.provider)
        url = f"{base_url}/chat/completions"

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        if is_local_url(url):
            headers["Connection"] = "close"
        effective_key = (api_key or "").strip()
        if effective_key:
            headers["Authorization"] = f"Bearer {effective_key}"
        elif config.provider in ("ollama", "lmstudio", "custom"):
            headers["Authorization"] = f"Bearer {config.provider}"

        fallback_modes = _fallback_mode_chain(config.provider, response_format_mode)
        started = time.perf_counter()
        used_mode: str = response_format_mode

        logger.info(
            "[Whenyhh LLM STREAM] -> POST %s | provider=%s model=%s mode=%s max_tokens=%d",
            url,
            config.provider,
            config.model,
            response_format_mode,
            max_tokens,
        )

        for transport_try in range(2):
            content_parts: list[str] = []
            reasoning_parts: list[str] = []
            usage_prompt_tok = 0
            usage_comp_tok = 0
            in_inline_think = False
            first_token_at: float | None = None
            last_emit_at = 0.0
            last_phase = ""
            chunk_count = 0

            try:
                async with _build_httpx_client(url, read_timeout=timeout_sec) as client:
                    stream_succeeded = False
                    for idx, (mode, allow_tpl_kwargs) in enumerate(fallback_modes):
                        used_mode = mode
                        payload = build_chat_payload(
                            messages=messages,
                            json_schema=json_schema,
                            config=config,
                            response_format_mode=mode,
                            max_tokens=max_tokens,
                            include_template_kwargs=allow_tpl_kwargs,
                            stream=True,
                        )
                        async with client.stream("POST", url, headers=headers, json=payload) as resp:
                            if resp.status_code in (400, 422) and idx < len(fallback_modes) - 1:
                                next_mode = fallback_modes[idx + 1][0]
                                logger.warning(
                                    "[Whenyhh LLM STREAM] HTTP %d pada mode=%s; fallback ke mode=%s",
                                    resp.status_code,
                                    mode,
                                    next_mode,
                                )
                                if on_progress is not None:
                                    await on_progress(
                                        {
                                            "event": "mode_fallback",
                                            "from_mode": mode,
                                            "to_mode": next_mode,
                                            "http_status": resp.status_code,
                                        }
                                    )
                                continue

                            resp.raise_for_status()
                            ctype = (resp.headers.get("content-type") or "").lower()
                            if "application/json" in ctype:
                                # Server mengembalikan JSON non-streaming meskipun stream=True
                                body_bytes = await resp.aread()
                                data = json.loads(body_bytes.decode("utf-8", errors="replace"))
                                raw_txt, rsn_txt = _extract_message_and_reasoning(data)
                                content_parts.append(raw_txt)
                                if rsn_txt:
                                    reasoning_parts.append(rsn_txt)
                                usage_obj = data.get("usage") or {}
                                usage_prompt_tok = int(usage_obj.get("prompt_tokens") or 0)
                                usage_comp_tok = int(usage_obj.get("completion_tokens") or 0)
                                stream_succeeded = True
                                break

                            async for raw_line in resp.aiter_lines():
                                line = raw_line.strip()
                                if not line or line.startswith(":"):
                                    continue
                                if line.startswith("data:"):
                                    data_str = line[5:].strip()
                                else:
                                    continue
                                if data_str == "[DONE]":
                                    break
                                try:
                                    evt = json.loads(data_str)
                                except Exception:
                                    continue

                                usage_obj = evt.get("usage")
                                if isinstance(usage_obj, dict):
                                    if usage_obj.get("prompt_tokens"):
                                        usage_prompt_tok = int(usage_obj["prompt_tokens"])
                                    if usage_obj.get("completion_tokens"):
                                        usage_comp_tok = int(usage_obj["completion_tokens"])

                                choices = evt.get("choices") or []
                                if not choices:
                                    continue
                                delta = choices[0].get("delta") or {}

                                r_delta = ""
                                for rk in ("reasoning_content", "reasoning"):
                                    if isinstance(delta.get(rk), str) and delta[rk]:
                                        r_delta = delta[rk]
                                        break
                                c_delta = delta.get("content") if isinstance(delta.get("content"), str) else ""

                                if not r_delta and not c_delta:
                                    continue

                                now_t = time.perf_counter()
                                if first_token_at is None:
                                    first_token_at = now_t
                                chunk_count += 1

                                phase = "writing"
                                if r_delta:
                                    reasoning_parts.append(r_delta)
                                    phase = "reasoning"
                                if c_delta:
                                    content_parts.append(c_delta)
                                    lower_tail = "".join(content_parts[-8:]).lower()
                                    if "<think>" in c_delta.lower() or "<|channel>thought" in c_delta.lower():
                                        in_inline_think = True
                                    if in_inline_think:
                                        reasoning_parts.append(c_delta)
                                        phase = "reasoning"
                                    if "</think>" in lower_tail or "<|message>" in lower_tail:
                                        if not in_inline_think and not reasoning_parts:
                                            # Template chat lokal sudah menyisipkan <think> di prompt sehingga
                                            # token sebelum </think> merupakan penalaran internal.
                                            joined_so_far = "".join(content_parts)
                                            close_pos = joined_so_far.lower().rfind("</think>")
                                            if close_pos != -1:
                                                reasoning_parts.append(joined_so_far[:close_pos])
                                        in_inline_think = False
                                        if not r_delta and not c_delta.strip().endswith("</think>"):
                                            phase = "writing"

                                if on_progress is not None and (
                                    phase != last_phase or (now_t - last_emit_at) >= 0.14
                                ):
                                    last_emit_at = now_t
                                    last_phase = phase
                                    elapsed_s = max(0.05, now_t - started)
                                    gen_elapsed_s = max(0.05, now_t - (first_token_at or started))
                                    r_text_now = "".join(reasoning_parts)
                                    c_text_now = "".join(content_parts)
                                    r_tok_est = estimate_tokens(r_text_now) if r_text_now else 0
                                    c_tok_est = estimate_tokens(c_text_now) if c_text_now else 0
                                    # Hindari double-count bila reasoning berasal dari inline <think> di content
                                    out_tok_est = max(0, c_tok_est - r_tok_est) if (c_text_now and "<think>" in c_text_now.lower()) else c_tok_est
                                    tot_gen = max(1, r_tok_est + out_tok_est)
                                    await on_progress(
                                        {
                                            "event": phase,
                                            "reasoning_tokens": r_tok_est,
                                            "output_tokens": out_tok_est,
                                            "total_gen_tokens": tot_gen,
                                            "tokens_per_sec": round(tot_gen / gen_elapsed_s, 1),
                                            "ttft_ms": int(((first_token_at or now_t) - started) * 1000),
                                            "elapsed_ms": int(elapsed_s * 1000),
                                            "chunks": chunk_count,
                                            "reasoning_tail": r_text_now[-220:] if r_text_now else "",
                                            "content_tail": c_text_now[-220:] if c_text_now else "",
                                            "response_format_mode": used_mode,
                                        }
                                    )

                            stream_succeeded = True
                            break

                    if stream_succeeded:
                        break
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError) as exc:
                if transport_try == 0 and chunk_count == 0:
                    logger.warning(
                        "[Whenyhh LLM STREAM] Gangguan koneksi awal (%s); mencoba ulang 1x...",
                        type(exc).__name__,
                    )
                    if on_progress is not None:
                        await on_progress(
                            {
                                "event": "transport_retry",
                                "reason": type(exc).__name__,
                            }
                        )
                    await asyncio.sleep(0.45)
                    continue
                raise

        elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
        ttft_ms = int(((first_token_at - started) * 1000)) if first_token_at else elapsed_ms
        raw_content = "".join(content_parts)
        raw_reasoning = "".join(reasoning_parts)
        if not raw_content.strip() and raw_reasoning.strip():
            raw_content = _salvage_json_from_reasoning(raw_reasoning)

        prompt_tok = usage_prompt_tok or sum(estimate_tokens(m.get("content", "")) for m in messages)
        r_tok = estimate_tokens(raw_reasoning) if raw_reasoning else 0
        c_tok_raw = 0
        if not raw_content.strip():
            out_tok = 0
        else:
            c_tok_raw = usage_comp_tok or estimate_tokens(raw_content)
            out_tok = max(0, c_tok_raw - r_tok) if ("<think>" in raw_content.lower() or r_tok > 0) else c_tok_raw
        gen_time_s = max(0.05, (elapsed_ms - min(ttft_ms, elapsed_ms - 50)) / 1000.0)
        tps = round((r_tok + out_tok) / gen_time_s, 1)

        logger.info(
            "[Whenyhh LLM STREAM] <- DONE (%d ms, TTFT %d ms) | prompt=%d tok, think=%d tok, out=%d tok (%.1f tok/s)",
            elapsed_ms,
            ttft_ms,
            prompt_tok,
            r_tok,
            out_tok,
            tps,
        )

        return LLMCallResult(
            raw_text=raw_content,
            prompt_tokens=prompt_tok,
            completion_tokens=out_tok if not raw_content.strip() else c_tok_raw,
            latency_ms=elapsed_ms,
            model=config.model,
            provider=config.provider,
            reasoning_tokens=r_tok,
            reasoning_text=raw_reasoning,
            ttft_ms=ttft_ms,
            tokens_per_sec=tps,
            used_response_format=used_mode,
        )

    async def list_models(self, config: LLMConfig, api_key: str | None = None) -> list[str]:
        """Pindai daftar model terpasang di Ollama/LM Studio atau endpoint kompatibel."""
        if config.provider == "mock":
            return ["whenyhh-mock-v1"]
        if httpx is None:
            return []

        base_url = normalize_base_url(config.base_url, config.provider)
        url = f"{base_url}/models"
        headers: dict[str, str] = {}
        if api_key and api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

        async with _build_httpx_client(url, read_timeout=6.0) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        items = data.get("data") or []
        return sorted({str(item["id"]) for item in items if isinstance(item, dict) and "id" in item})

    async def test_connection(
        self,
        config: LLMConfig,
        api_key: str | None = None,
    ) -> LLMTestResponse:
        """Uji koneksi cepat dengan 1 prompt mikro dan kembalikan latensi (ms)."""
        if config.provider == "mock":
            return LLMTestResponse(
                ok=True,
                provider="mock",
                model=config.model,
                latency_ms=1,
                message="Mock Offline siap dijalankan tanpa GPU atau internet.",
            )
        if httpx is None:
            return LLMTestResponse(
                ok=False,
                provider=config.provider,
                model=config.model,
                latency_ms=0,
                message="Pustaka httpx belum terpasang.",
            )

        started = time.perf_counter()
        try:
            res = await self.complete(
                messages=[{"role": "user", "content": "Balas dengan satu kata: OK"}],
                json_schema={},
                config=config,
                api_key=api_key,
                response_format_mode="none",
                timeout_sec=25.0,
                max_tokens=16,
            )
            return LLMTestResponse(
                ok=bool(res.raw_text.strip()),
                provider=config.provider,
                model=config.model,
                latency_ms=res.latency_ms,
                message=f"Terhubung ke {config.provider} ({config.model}).",
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return LLMTestResponse(
                ok=False,
                provider=config.provider,
                model=config.model,
                latency_ms=elapsed_ms,
                message=f"Gagal terhubung ke {config.provider}: {type(exc).__name__}",
            )


class MockLLMAdapter(BaseLLMClient):
    """Adaptor deterministik untuk pytest, uji stres 100 giliran, dan mode demo tanpa GPU."""

    def __init__(self, scripted_outputs: Sequence[str | Exception] | None = None) -> None:
        self.scripted_outputs: list[str | Exception] = list(scripted_outputs) if scripted_outputs is not None else []
        self.recorded_calls: list[dict[str, Any]] = []
        self._turn_counter = 0

    async def complete(
        self,
        *,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        config: LLMConfig,
        api_key: str | None = None,
        response_format_mode: ResponseFormatMode = "json_schema",
        timeout_sec: float = 90.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMCallResult:
        payload = build_chat_payload(
            messages=messages,
            json_schema=json_schema,
            config=config,
            response_format_mode=response_format_mode,
            max_tokens=max_tokens,
        )
        self.recorded_calls.append(
            {
                "messages": messages,
                "payload": payload,
                "max_tokens": payload.get("max_tokens"),
                "response_format_mode": response_format_mode,
            }
        )
        self._turn_counter += 1

        if self.scripted_outputs:
            nxt = self.scripted_outputs.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            if isinstance(nxt, LLMCallResult):
                return nxt
            raw_text = nxt
        else:
            user_prompt = messages[-1]["content"] if messages else ""
            action_line = user_prompt.splitlines()[-1] if user_prompt else "melanjutkan langkah"
            mock_payload = {
                "narrative": (
                    f"[Simulasi Offline S{self._turn_counter:02d}] Para pihak menanggapi langkah "
                    f"'{action_line[:80]}' dengan cermat. Suasana ruangan berubah terukur sementara "
                    "catatan kesepakatan baru mulai terbentuk."
                ),
                "actor_deltas": [],
                "relation_deltas": [],
                "new_anchor": (
                    f"Keputusan penting tercatat pada giliran S{self._turn_counter:02d}"
                    if self._turn_counter % 4 == 0
                    else None
                ),
                "updated_arc_summary": (
                    f"Hingga giliran S{self._turn_counter:02d}, proses negosiasi berjalan dinamis "
                    "dengan seluruh fakta penting terjaga pada garis keturunan aktif."
                ),
                "suggested_choices": [
                    "Ajukan bukti dan syarat transparan secara tertulis",
                    "Buka dialog terpisah dengan pihak yang paling skeptis",
                    "Tunda keputusan besar dan verifikasi data lapangan dulu",
                ],
            }
            raw_text = json.dumps(mock_payload, ensure_ascii=False)

        prompt_tok = sum(estimate_tokens(m.get("content", "")) for m in messages)
        comp_tok = estimate_tokens(raw_text)
        return LLMCallResult(
            raw_text=raw_text,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            latency_ms=2,
            model=config.model,
            provider=config.provider,
            reasoning_tokens=0,
            ttft_ms=1,
            tokens_per_sec=round(comp_tok / 0.05, 1),
            used_response_format=response_format_mode,
        )

    async def complete_stream(
        self,
        *,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        config: LLMConfig,
        api_key: str | None = None,
        response_format_mode: ResponseFormatMode = "json_schema",
        timeout_sec: float = 120.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        on_progress: ProgressCallback | None = None,
    ) -> LLMCallResult:
        res = await self.complete(
            messages=messages,
            json_schema=json_schema,
            config=config,
            api_key=api_key,
            response_format_mode=response_format_mode,
            timeout_sec=timeout_sec,
            max_tokens=max_tokens,
        )
        if on_progress is not None:
            await on_progress(
                {
                    "event": "writing",
                    "reasoning_tokens": 0,
                    "output_tokens": res.completion_tokens,
                    "total_gen_tokens": res.completion_tokens,
                    "tokens_per_sec": res.tokens_per_sec,
                    "ttft_ms": res.ttft_ms,
                    "elapsed_ms": res.latency_ms,
                    "chunks": 1,
                    "reasoning_tail": "",
                    "content_tail": res.raw_text[-180:],
                    "response_format_mode": res.used_response_format,
                }
            )
        return res


def get_llm_client() -> BaseLLMClient:
    """Dependency FastAPI standar (mudah di-override via app.dependency_overrides di pytest)."""
    return OpenAICompatibleClient()
