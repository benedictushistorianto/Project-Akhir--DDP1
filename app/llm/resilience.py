"""Pipa Ketahanan Structured Output 4 Lapis + Telemetri Verbose untuk Whenyhh.ai.

Lapis 1: Constrained decoding (`json_schema` -> fallback `json_object` / `none`).
Lapis 2: Pembersihan tag `<think>...</think>`, `<|channel>thought`, pagar Markdown,
         lalu perbaikan sintaks JSON milidetik via `json-repair`.
Lapis 3: Validasi ketat Pydantic v2 (`TurnResponse.model_validate`) + clamping.
Lapis 4: Maksimal 1x self-healing retry membawa ringkasan `ValidationError`;
         jika masih gagal atau timeout -> Deterministic Safe Fallback (HTTP 200,
         delta kosong, state lama utuh, lencana peringatan kuning di UI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
import time
from typing import Any, Awaitable, Callable
from pydantic import ValidationError

try:
    from json_repair import loads as json_repair_loads
except ImportError:  # pragma: no cover - fallback ringan hanya jika json_repair belum terpasang
    json_repair_loads = None

from app.llm.client import BaseLLMClient, DEFAULT_MAX_TOKENS, LLMCallResult, is_thinking_model, normalize_base_url
from app.schemas import LLMConfig, TurnResponse, VerboseStepDTO

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]

_THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>", flags=re.IGNORECASE)
_UNCLOSED_THINK_RE = re.compile(r"<think>[\s\S]*$", flags=re.IGNORECASE)
_GEMMA_THOUGHT_RE = re.compile(r"<\|channel>thought[\s\S]*?(?=<\|message>|\{|$)", flags=re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", flags=re.IGNORECASE)
_OPEN_FENCE_ONLY_RE = re.compile(r"^```(?:json)?\s*", flags=re.IGNORECASE)
_SPECIAL_EOT_RE = re.compile(r"<\|(?:message|end|im_end|eot_id|end_of_turn)\|?>", flags=re.IGNORECASE)


@dataclass(frozen=True)
class ResilientTurnOutput:
    turn_response: TurnResponse
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    attempts: int
    repaired_layer2: bool
    is_fallback: bool
    fallback_notice: str | None = None
    reasoning_tokens: int = 0
    reasoning_excerpt: str = ""
    ttft_ms: int = 0
    tokens_per_sec: float = 0.0
    used_response_format: str = "json_schema"
    steps: tuple[VerboseStepDTO, ...] = field(default_factory=tuple)


def _find_best_json_slice(text: str) -> str:
    """Cari potongan objek JSON terbaik dari teks campuran (utamakan objek memuat 'narrative')."""
    if not text or "{" not in text:
        return text
    # Prioritas 1: cari objek JSON yang membungkus kunci "narrative" terakhir
    nar_pos = text.rfind('"narrative"')
    if nar_pos != -1:
        brace_start = text.rfind("{", 0, nar_pos)
        if brace_start != -1:
            return text[brace_start:].strip()
    # Prioritas 2: cari objek JSON terluar terakhir dari '{' pertama atau terakhir
    first_brace = text.find("{")
    return text[first_brace:].strip() if first_brace != -1 else text


def strip_thinking_and_fences(raw_text: str) -> str:
    """Bersihkan tag berpikir model lokal (Qwen3/DeepSeek/Gemma4) dan pagar Markdown."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_text or "")
    cleaned = _GEMMA_THOUGHT_RE.sub("", cleaned)

    # Kasus umum model lokal (Ollama/LM Studio/llama-server): template prompt sudah membuka <think>,
    # sehingga keluaran langsung berisi penalaran lalu ditutup </think> tanpa tag pembuka.
    close_think_idx = cleaned.lower().rfind("</think>")
    if close_think_idx != -1:
        cleaned = cleaned[close_think_idx + len("</think>") :]

    cleaned = _SPECIAL_EOT_RE.sub("", cleaned).strip()

    if "<think>" in cleaned.lower():
        nar_idx = cleaned.rfind('"narrative"')
        if nar_idx != -1:
            brace_idx = cleaned.rfind("{", 0, nar_idx)
            cleaned = cleaned[brace_idx:] if brace_idx != -1 else _UNCLOSED_THINK_RE.sub("", cleaned)
        else:
            brace_idx = cleaned.find("{")
            if brace_idx != -1:
                cleaned = cleaned[brace_idx:]
            else:
                cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)

    # Ambil pagar kode terakhir yang memuat objek JSON bila ada lebih dari satu blok ```
    fences = _CODE_FENCE_RE.findall(cleaned)
    if fences:
        picked = next((f.strip() for f in reversed(fences) if "{" in f), fences[-1].strip())
        cleaned = picked
    elif _OPEN_FENCE_ONLY_RE.match(cleaned):
        # Pagar kode pembuka ```json tanpa penutup ``` (misal terpotong)
        cleaned = _OPEN_FENCE_ONLY_RE.sub("", cleaned).strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()

    return cleaned.strip()


def _fallback_basic_json_repair(text: str) -> Any:
    """Cadangan ringan perbaikan JSON umum jika paket json_repair tidak tersedia di sandbox."""
    start = text.find("{")
    if start == -1:
        raise ValueError("Tidak ditemukan objek JSON '{' pada keluaran model.")
    candidate = text[start:].strip()
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    open_braces = candidate.count("{") - candidate.count("}")
    open_brackets = candidate.count("[") - candidate.count("]")
    if open_brackets > 0:
        candidate += "]" * open_brackets
    if open_braces > 0:
        candidate += "}" * open_braces
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    return json.loads(candidate)


def _select_dict_from_parsed(obj: Any) -> dict[str, Any] | None:
    """Ekstrak dict TurnResponse dari hasil parse (bisa dict, list multi-objek, wrapper, atau double-JSON)."""
    if isinstance(obj, str) and obj.strip().startswith("{"):
        try:
            nested = json.loads(obj)
            return _select_dict_from_parsed(nested)
        except Exception:
            if json_repair_loads is not None:
                try:
                    nested = json_repair_loads(obj)
                    if nested is not obj:
                        return _select_dict_from_parsed(nested)
                except Exception:
                    return None
            return None

    if isinstance(obj, list):
        dicts = [item for item in obj if isinstance(item, dict) and item]
        if not dicts:
            return None
        for item in reversed(dicts):
            if "narrative" in item or "narasi" in item or "story" in item:
                return _select_dict_from_parsed(item)
        return _select_dict_from_parsed(dicts[-1])

    if isinstance(obj, dict):
        if "narrative" in obj:
            return obj
        # Buka wrapper tunggal seperti {"turn_response": {...}} atau artefak teks pra-JSON
        if len(obj) == 1:
            only_val = next(iter(obj.values()))
            if isinstance(only_val, dict) and (
                "narrative" in only_val or "narasi" in only_val or "actor_deltas" in only_val
            ):
                return only_val
        for wrap_key in ("turn_response", "response", "data", "result", "output"):
            val = obj.get(wrap_key)
            if isinstance(val, dict) and ("narrative" in val or "actor_deltas" in val):
                return val
        return obj

    return None


def parse_and_repair_json(cleaned_text: str) -> tuple[dict[str, Any], bool]:
    """Parse JSON; pulihkan sintaks cacat, multi-objek, atau teks pembuka lewat Lapis 2."""
    text = (cleaned_text or "").strip()
    if not text:
        raise ValueError("Keluaran model kosong setelah pembersihan tag berpikir.")

    try:
        parsed = json.loads(text)
        picked = _select_dict_from_parsed(parsed)
        if isinstance(picked, dict):
            return picked, (picked is not parsed)
    except Exception:
        pass

    # Coba iris tepat dari objek JSON yang memuat "narrative" terlebih dahulu agar teks pra-JSON
    # yang kebetulan mengandung kurung kurawal '{...}' tidak merusak parser.
    candidates: list[str] = []
    focused = _find_best_json_slice(text)
    if focused and focused != text:
        candidates.append(focused)
    candidates.append(text)

    last_err: Exception | None = None
    for cand in candidates:
        try:
            direct = json.loads(cand)
            picked = _select_dict_from_parsed(direct)
            if isinstance(picked, dict) and picked:
                return picked, True
        except Exception:
            pass

        try:
            if json_repair_loads is not None:
                repaired = json_repair_loads(cand)
            else:
                repaired = _fallback_basic_json_repair(cand)
            picked = _select_dict_from_parsed(repaired)
            if isinstance(picked, dict) and picked:
                return picked, True
        except Exception as exc:
            last_err = exc

    if last_err is not None:
        raise ValueError(f"Gagal memulihkan objek JSON valid: {last_err}") from last_err
    raise ValueError("Keluaran hasil perbaikan bukan objek JSON dictionary.")


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    if isinstance(val, str):
        m = re.search(r"[+-]?\d+", val.strip())
        if m:
            return int(m.group(0))
    return default


def _safe_mood(val: Any) -> int:
    if isinstance(val, str):
        low = val.strip().lower()
        if any(k in low for k in ("tertekan", "marah", "cemas", "sedih", "tegang", "buruk", "low", "negatif")):
            return 1
        if any(k in low for k in ("optimis", "senang", "lega", "yakin", "positif", "baik", "high")):
            return 3
        if any(k in low for k in ("netral", "tenang", "stabil", "normal", "waspada", "neutral")):
            return 2
    return max(1, min(3, _safe_int(val, 2)))


def _coerce_turn_response_dict(
    raw: dict[str, Any],
    *,
    previous_arc_summary: str = "",
) -> dict[str, Any] | None:
    """Normalisasi toleran (Lapis 2.5) untuk menyelamatkan keluaran JSON model lokal yang minor-cacat."""
    if not isinstance(raw, dict):
        return None

    narrative = ""
    for n_key in ("narrative", "narasi", "story", "prose", "text", "content"):
        v = raw.get(n_key)
        if isinstance(v, str) and v.strip():
            narrative = v.strip()
            break
    if not narrative:
        return None

    raw_actors = raw.get("actor_deltas")
    if raw_actors is None:
        raw_actors = raw.get("actors") or raw.get("actor_updates") or []
    actor_deltas: list[dict[str, Any]] = []
    if isinstance(raw_actors, list):
        for item in raw_actors:
            if not isinstance(item, dict):
                continue
            aid = str(item.get("actor_id") or item.get("id") or "").strip()
            if not aid:
                continue
            actor_deltas.append(
                {
                    "actor_id": aid,
                    "location": str(item.get("location") or item.get("lokasi") or "Lokasi saat ini").strip()[:120],
                    "mood": _safe_mood(item.get("mood", 2)),
                    "energy_delta": _safe_int(item.get("energy_delta", 0), 0),
                    "safety_delta": _safe_int(item.get("safety_delta", 0), 0),
                    "social_delta": _safe_int(item.get("social_delta", 0), 0),
                    "short_goal": str(item.get("short_goal") or item.get("goal") or "Mengamati situasi").strip()[:120],
                }
            )

    raw_rels = raw.get("relation_deltas")
    if raw_rels is None:
        raw_rels = raw.get("relations") or raw.get("relation_updates") or []
    relation_deltas: list[dict[str, Any]] = []
    if isinstance(raw_rels, list):
        for item in raw_rels:
            if not isinstance(item, dict):
                continue
            src = str(item.get("source_actor_id") or item.get("source") or item.get("from") or "").strip()
            dst = str(item.get("target_actor_id") or item.get("target") or item.get("to") or "").strip()
            if not src or not dst:
                continue
            relation_deltas.append(
                {
                    "source_actor_id": src,
                    "target_actor_id": dst,
                    "trust_delta": _safe_int(item.get("trust_delta", 0), 0),
                    "affinity_delta": _safe_int(item.get("affinity_delta", 0), 0),
                    "tension_delta": _safe_int(item.get("tension_delta", 0), 0),
                    "relation_tag": str(item.get("relation_tag") or item.get("tag") or "berubah").strip()[:40],
                }
            )

    raw_anchor = raw.get("new_anchor")
    if isinstance(raw_anchor, dict):
        raw_anchor = raw_anchor.get("text") or raw_anchor.get("anchor_text")
    new_anchor = str(raw_anchor).strip() if isinstance(raw_anchor, str) and raw_anchor.strip() else None

    raw_arc = raw.get("updated_arc_summary")
    if not isinstance(raw_arc, str) or not raw_arc.strip():
        raw_arc = raw.get("arc_summary") or raw.get("summary") or previous_arc_summary or narrative[:180]
    updated_arc = str(raw_arc).strip()

    raw_choices = raw.get("suggested_choices")
    if raw_choices is None:
        raw_choices = raw.get("choices") or raw.get("options") or []
    choices: list[str] = []
    if isinstance(raw_choices, list):
        for ch in raw_choices:
            if isinstance(ch, str) and ch.strip():
                choices.append(ch.strip()[:140])
            elif isinstance(ch, dict):
                txt = ch.get("text") or ch.get("label") or ch.get("action") or ch.get("choice")
                if isinstance(txt, str) and txt.strip():
                    choices.append(txt.strip()[:140])
    if not choices:
        choices = [
            "Lanjutkan percakapan dengan menggali bukti tambahan",
            "Ajak pihak yang paling ragu berdialog langsung",
            "Ambil langkah kehati-hatian dan amati reaksi sekitar",
        ]

    return {
        "narrative": narrative,
        "actor_deltas": actor_deltas,
        "relation_deltas": relation_deltas,
        "new_anchor": new_anchor,
        "updated_arc_summary": updated_arc,
        "suggested_choices": choices[:3],
    }


_ENGLISH_COT_LEAK_RE = re.compile(
    r"^(?:okay,\s*so\s+the\s+user|let\s+me\s+think|first,\s*i\s+need\s+to|"
    r"wait,\s*the\s+user|hmm,|alright,\s*let(?:'s|\s+me)\s+(?:check|analyze))",
    flags=re.IGNORECASE,
)


def _extract_salvaged_narrative(
    raw_text: str,
    *,
    reasoning_tokens: int = 0,
    exhausted_in_thinking: bool = False,
) -> str:
    """Coba selamatkan prosa naratif dari keluaran rusak tanpa membocorkan monolog thinking."""
    cleaned = strip_thinking_and_fences(raw_text)
    if exhausted_in_thinking or (not cleaned and reasoning_tokens > 0):
        return (
            "Model berpikir (thinking model) kehabisan batas token saat menalar sebelum sempat menulis narasi JSON. "
            "Disarankan memakai model non-thinking (seperti qwen2.5:7b atau qwen3-4b-instruct) atau menaikkan "
            "Konteks Lokal (num_ctx) ke 8192 di Pengaturan Model. Seluruh status karakter dan relasi dipertahankan aman."
        )
    if not cleaned:
        return (
            "Model AI tidak sempat mengembalikan respons terstruktur tepat waktu. "
            "Seluruh status karakter dan relasi dipertahankan aman tanpa perubahan."
        )
    match = re.search(r'"narrative"\s*:\s*"([^"]{10,})"', cleaned)
    if match:
        return match.group(1).replace("\\n", "\n").strip()
    if _ENGLISH_COT_LEAK_RE.search(cleaned):
        return (
            "Keluaran model masih berupa proses penalaran internal (bukan narasi cerita JSON). "
            "Disarankan beralih ke model non-thinking atau naikkan Konteks Lokal di Pengaturan Model. "
            "Status karakter dan relasi dipertahankan aman."
        )
    if not cleaned.startswith("{"):
        return cleaned[:600]
    return (
        "Format keluaran model tidak sesuai skema setelah percobaan ulang. "
        "Status dunia dipertahankan aman agar sesi Anda tidak terputus."
    )


def _build_safe_fallback(
    *,
    raw_text: str,
    previous_arc_summary: str,
    reason: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
    attempts: int,
    reasoning_tokens: int = 0,
    reasoning_excerpt: str = "",
    ttft_ms: int = 0,
    tokens_per_sec: float = 0.0,
    used_response_format: str = "json_schema",
    steps: list[VerboseStepDTO] | None = None,
    exhausted_in_thinking: bool = False,
) -> ResilientTurnOutput:
    step_list = list(steps or [])
    step_list.append(
        VerboseStepDTO(
            step="fallback_safe",
            label="Deterministic Safe Fallback",
            status="fallback",
            duration_ms=0,
            detail=reason,
        )
    )
    fallback_response = TurnResponse(
        narrative=_extract_salvaged_narrative(raw_text, reasoning_tokens=reasoning_tokens, exhausted_in_thinking=exhausted_in_thinking),
        actor_deltas=[],
        relation_deltas=[],
        new_anchor=None,
        updated_arc_summary=previous_arc_summary or "Status dunia dipertahankan aman.",
        suggested_choices=[
            "Ulangi aksi dengan kalimat lebih singkat",
            "Periksa koneksi atau ganti model di Pengaturan",
            "Lanjutkan dengan aksi alternatif lain",
        ],
    )
    return ResilientTurnOutput(
        turn_response=fallback_response,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
        attempts=attempts,
        repaired_layer2=False,
        is_fallback=True,
        fallback_notice=f"Deterministic Safe Fallback aktif ({reason}). Status lama dipertahankan.",
        reasoning_tokens=reasoning_tokens,
        reasoning_excerpt=reasoning_excerpt,
        ttft_ms=ttft_ms,
        tokens_per_sec=tokens_per_sec,
        used_response_format=used_response_format,
        steps=tuple(step_list),
    )


async def execute_turn_with_resilience(
    *,
    client: BaseLLMClient,
    messages: list[dict[str, str]],
    config: LLMConfig,
    api_key: str | None = None,
    previous_arc_summary: str = "",
    timeout_sec: float = 120.0,
    on_event: EventCallback | None = None,
) -> ResilientTurnOutput:
    """Jalankan inferensi LLM melalui pipa ketahanan 4 lapis (maks 1x retry) + event verbose."""
    schema = TurnResponse.model_json_schema()
    is_unlimited_local = (not config.enforce_token_limit) and config.provider in ("ollama", "lmstudio", "custom")
    eff_timeout_1 = max(timeout_sec, 300.0) if is_unlimited_local else timeout_sec
    eff_timeout_2_think = max(180.0, eff_timeout_1 * 0.6) if is_unlimited_local else min(timeout_sec, 60.0)
    eff_timeout_2_std = max(150.0, eff_timeout_1 * 0.5) if is_unlimited_local else min(timeout_sec, 45.0)
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_reasoning_tokens = 0
    total_latency_ms = 0
    last_raw_text = ""
    last_reasoning_text = ""
    last_ttft_ms = 0
    last_tps = 0.0
    last_format = "json_schema"
    steps: list[VerboseStepDTO] = []

    async def _emit(payload: dict[str, Any]) -> None:
        if on_event is not None:
            await on_event(payload)

    async def _call_llm(
        *,
        msgs: list[dict[str, str]],
        mode: str,
        t_sec: float,
        attempt: int,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMCallResult:
        resolved_url = normalize_base_url(config.base_url, config.provider)
        await _emit(
            {
                "stage": "llm_connect",
                "attempt": attempt,
                "provider": config.provider,
                "model": config.model,
                "base_url": resolved_url,
                "response_format_mode": mode,
                "message": f"Menghubungi {config.provider} ({config.model}) percobaan #{attempt}...",
            }
        )

        async def _progress(prog: dict[str, Any]) -> None:
            ev_name = prog.get("event", "writing")
            if ev_name == "mode_fallback":
                await _emit(
                    {
                        "stage": "llm_connect",
                        "attempt": attempt,
                        "response_format_mode": prog.get("to_mode", "none"),
                        "message": (
                            f"Endpoint menolak mode {prog.get('from_mode')} (HTTP {prog.get('http_status')}); "
                            f"otomatis beralih ke mode {prog.get('to_mode')}."
                        ),
                    }
                )
            elif ev_name == "transport_retry":
                await _emit(
                    {
                        "stage": "llm_connect",
                        "attempt": attempt,
                        "message": f"Koneksi jaringan sempat terputus ({prog.get('reason')}); mencoba ulang otomatis...",
                    }
                )
            else:
                await _emit(
                    {
                        "stage": ev_name,  # "reasoning" | "writing"
                        "attempt": attempt,
                        "reasoning_tokens": prog.get("reasoning_tokens", 0),
                        "output_tokens": prog.get("output_tokens", 0),
                        "total_gen_tokens": prog.get("total_gen_tokens", 0),
                        "tokens_per_sec": prog.get("tokens_per_sec", 0.0),
                        "ttft_ms": prog.get("ttft_ms", 0),
                        "elapsed_ms": prog.get("elapsed_ms", 0),
                        "reasoning_tail": prog.get("reasoning_tail", ""),
                        "content_tail": prog.get("content_tail", ""),
                        "response_format_mode": prog.get("response_format_mode", mode),
                    }
                )

        if on_event is not None:
            return await client.complete_stream(
                messages=msgs,
                json_schema=schema,
                config=config,
                api_key=api_key,
                response_format_mode=mode,  # type: ignore[arg-type]
                max_tokens=max_tokens,
                timeout_sec=t_sec,
                on_progress=_progress,
            )
        return await client.complete(
            messages=msgs,
            json_schema=schema,
            config=config,
            api_key=api_key,
            response_format_mode=mode,  # type: ignore[arg-type]
            max_tokens=max_tokens,
            timeout_sec=t_sec,
        )

    # --- Percobaan 1 (Lapis 1 -> 2 -> 3) ---
    try:
        call1 = await _call_llm(msgs=messages, mode="json_schema", t_sec=eff_timeout_1, attempt=1, max_tokens=config.max_output_tokens)
    except Exception as exc:
        err_reason = f"gangguan koneksi/timeout: {type(exc).__name__}"
        steps.append(
            VerboseStepDTO(
                step="llm_connect",
                label="Koneksi & Generasi LLM #1",
                status="error",
                duration_ms=0,
                detail=err_reason,
            )
        )
        await _emit({"stage": "fallback_safe", "message": err_reason})
        return _build_safe_fallback(
            raw_text="",
            previous_arc_summary=previous_arc_summary,
            reason=err_reason,
            prompt_tokens=0,
            completion_tokens=0,
            latency_ms=0,
            attempts=1,
            steps=steps,
        )

    total_prompt_tokens += call1.prompt_tokens
    total_completion_tokens += call1.completion_tokens
    total_reasoning_tokens += call1.reasoning_tokens
    total_latency_ms += call1.latency_ms
    last_raw_text = call1.raw_text
    last_reasoning_text = call1.reasoning_text
    last_ttft_ms = call1.ttft_ms
    last_tps = call1.tokens_per_sec
    last_format = call1.used_response_format

    if call1.reasoning_tokens > 0:
        steps.append(
            VerboseStepDTO(
                step="reasoning",
                label="Fase Reasoning Model",
                status="ok",
                duration_ms=call1.ttft_ms,
                detail=f"{call1.reasoning_tokens} tok reasoning terdeteksi (TTFT {call1.ttft_ms} ms)",
            )
        )
    steps.append(
        VerboseStepDTO(
            step="writing",
            label="Generasi Narasi & Delta #1",
            status="ok",
            duration_ms=call1.latency_ms,
            detail=(
                f"{call1.completion_tokens} tok output pada {call1.tokens_per_sec:.1f} tok/s "
                f"(mode={call1.used_response_format}, TTFT {call1.ttft_ms} ms)"
            ),
        )
    )

    val_started = time.perf_counter()
    await _emit({"stage": "validating", "attempt": 1, "message": "Memvalidasi & memperbaiki JSON (Lapis 2-3)..."})
    cleaned1 = strip_thinking_and_fences(call1.raw_text)
    parsed1_candidate: dict[str, Any] | None = None
    error_feedback = ""
    try:
        parsed1, was_repaired1 = parse_and_repair_json(cleaned1)
        parsed1_candidate = parsed1
        validated1 = TurnResponse.model_validate(parsed1)
        val_ms = int((time.perf_counter() - val_started) * 1000)
        repaired_flag = was_repaired1 or (cleaned1 != call1.raw_text.strip())
        steps.append(
            VerboseStepDTO(
                step="validate_repair",
                label="Validasi Skema & JSON Repair",
                status="warn" if repaired_flag else "ok",
                duration_ms=val_ms,
                detail="Pulih via Lapis 2 (strip/json-repair)" if repaired_flag else "JSON valid murni Lapis 1",
            )
        )
        return ResilientTurnOutput(
            turn_response=validated1,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            latency_ms=total_latency_ms,
            attempts=1,
            repaired_layer2=repaired_flag,
            is_fallback=False,
            reasoning_tokens=total_reasoning_tokens,
            reasoning_excerpt=last_reasoning_text[:360].strip(),
            ttft_ms=last_ttft_ms,
            tokens_per_sec=last_tps,
            used_response_format=last_format,
            steps=tuple(steps),
        )
    except ValidationError as verr:
        error_feedback = json.dumps(verr.errors(include_url=False)[:4], ensure_ascii=False)
    except Exception as exc:
        error_feedback = f"{type(exc).__name__}: {exc}"

    val_ms = int((time.perf_counter() - val_started) * 1000)
    steps.append(
        VerboseStepDTO(
            step="validate_repair",
            label="Validasi Skema #1 Gagal",
            status="warn",
            duration_ms=val_ms,
            detail=f"Memicu 1x self-healing retry: {error_feedback[:140]}",
        )
    )

    # --- Percobaan 2: Maksimal 1x Self-Healing Retry (Lapis 4) ---
    exhausted_in_thinking_1 = (not cleaned1.strip()) and (call1.reasoning_tokens > 0)
    await _emit(
        {
            "stage": "retrying",
            "attempt": 2,
            "message": (
                "Model kehabisan token saat menalar; mengulang dengan ruang konteks lebih lega..."
                if exhausted_in_thinking_1
                else "Format JSON belum sesuai skema; menjalankan 1x perbaikan otomatis (Lapis 4)..."
            ),
        }
    )
    if exhausted_in_thinking_1:
        retry_messages = [
            *messages[:-1],
            {
                "role": "user",
                "content": (
                    f"{messages[-1]['content']}\n\n"
                    "[INSTRUKSI PENTING]: Berpikirlah sangat singkat (maks 2-3 kalimat), "
                    "segera tutup proses berpikir, dan LANGSUNG tulis satu objek JSON TurnResponse valid "
                    "dimulai dari karakter '{'."
                ),
            },
        ]
        retry_mode = "json_schema" if is_thinking_model(config.model) else ("none" if config.provider in ("lmstudio", "custom") else "json_schema")
        retry_max_tokens = max(3072, min(int(config.max_output_tokens) * 2, max(3072, int(config.num_ctx) - 512)))
    else:
        retry_messages = [
            *messages,
            {"role": "assistant", "content": cleaned1[:1200] or "(kosong)"},
            {
                "role": "user",
                "content": (
                    "Keluaran JSON sebelumnya gagal validasi skema. Perbaiki HANYA format JSON-nya "
                    "agar sesuai kontrak TurnResponse tanpa teks tambahan di luar JSON.\n"
                    f"Detail galat: {error_feedback}"
                ),
            },
        ]
        retry_mode = "none" if config.provider in ("lmstudio", "custom") else "json_schema"
        retry_max_tokens = config.max_output_tokens

    try:
        call2 = await _call_llm(
            msgs=retry_messages,
            mode=retry_mode,
            t_sec=eff_timeout_2_think if exhausted_in_thinking_1 else eff_timeout_2_std,
            attempt=2,
            max_tokens=retry_max_tokens,
        )
    except Exception as exc:
        # Bila percobaan #1 sebenarnya sudah memuat objek JSON bernarasi, selamatkan via Lapis 2.5
        if parsed1_candidate is not None:
            coerced_from_1 = _coerce_turn_response_dict(parsed1_candidate, previous_arc_summary=previous_arc_summary)
            if coerced_from_1 is not None:
                try:
                    rescued1 = TurnResponse.model_validate(coerced_from_1)
                    steps.append(
                        VerboseStepDTO(
                            step="validate_repair",
                            label="Pemulihan Normalisasi JSON #1",
                            status="warn",
                            duration_ms=0,
                            detail="Retry terputus; narasi & delta dari JSON #1 dipulihkan aman via Lapis 2.5",
                        )
                    )
                    return ResilientTurnOutput(
                        turn_response=rescued1,
                        prompt_tokens=total_prompt_tokens,
                        completion_tokens=total_completion_tokens,
                        latency_ms=total_latency_ms,
                        attempts=2,
                        repaired_layer2=True,
                        is_fallback=False,
                        reasoning_tokens=total_reasoning_tokens,
                        reasoning_excerpt=last_reasoning_text[:360].strip(),
                        ttft_ms=last_ttft_ms,
                        tokens_per_sec=last_tps,
                        used_response_format=last_format,
                        steps=tuple(steps),
                    )
                except Exception:
                    pass
        err_reason = f"retry gagal/timeout: {type(exc).__name__}"
        await _emit({"stage": "fallback_safe", "message": err_reason})
        return _build_safe_fallback(
            raw_text=last_raw_text,
            previous_arc_summary=previous_arc_summary,
            reason=err_reason,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            latency_ms=total_latency_ms,
            attempts=2,
            reasoning_tokens=total_reasoning_tokens,
            reasoning_excerpt=last_reasoning_text[:360].strip(),
            ttft_ms=last_ttft_ms,
            tokens_per_sec=last_tps,
            used_response_format=last_format,
            steps=steps,
        )

    total_prompt_tokens += call2.prompt_tokens
    total_completion_tokens += call2.completion_tokens
    total_reasoning_tokens += call2.reasoning_tokens
    total_latency_ms += call2.latency_ms
    last_raw_text = call2.raw_text
    if call2.reasoning_text:
        last_reasoning_text = call2.reasoning_text
    last_tps = call2.tokens_per_sec or last_tps
    last_format = call2.used_response_format

    steps.append(
        VerboseStepDTO(
            step="retry",
            label="Self-Healing Retry #2",
            status="ok",
            duration_ms=call2.latency_ms,
            detail=f"{call2.completion_tokens} tok pada mode={call2.used_response_format}",
        )
    )

    cleaned2 = strip_thinking_and_fences(call2.raw_text)
    parsed2_candidate: dict[str, Any] | None = None
    try:
        parsed2, was_repaired2 = parse_and_repair_json(cleaned2)
        parsed2_candidate = parsed2
        validated2 = TurnResponse.model_validate(parsed2)
        return ResilientTurnOutput(
            turn_response=validated2,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            latency_ms=total_latency_ms,
            attempts=2,
            repaired_layer2=was_repaired2 or (cleaned2 != call2.raw_text.strip()),
            is_fallback=False,
            reasoning_tokens=total_reasoning_tokens,
            reasoning_excerpt=last_reasoning_text[:360].strip(),
            ttft_ms=last_ttft_ms,
            tokens_per_sec=last_tps,
            used_response_format=last_format,
            steps=tuple(steps),
        )
    except Exception as exc:
        # Lapis 2.5: normalisasi toleran pada hasil JSON #2 (atau #1 bila #2 kosong) sebelum Safe Fallback
        for src_label, cand_dict in (("JSON #2", parsed2_candidate), ("JSON #1", parsed1_candidate)):
            if cand_dict is None:
                continue
            coerced = _coerce_turn_response_dict(cand_dict, previous_arc_summary=previous_arc_summary)
            if coerced is None:
                continue
            try:
                validated_coerced = TurnResponse.model_validate(coerced)
                steps.append(
                    VerboseStepDTO(
                        step="validate_repair",
                        label=f"Normalisasi Toleran ({src_label})",
                        status="warn",
                        duration_ms=0,
                        detail=f"Pulih via Lapis 2.5 ({src_label}: ekstra kunci/field parsial dinormalisasi)",
                    )
                )
                return ResilientTurnOutput(
                    turn_response=validated_coerced,
                    prompt_tokens=total_prompt_tokens,
                    completion_tokens=total_completion_tokens,
                    latency_ms=total_latency_ms,
                    attempts=2,
                    repaired_layer2=True,
                    is_fallback=False,
                    reasoning_tokens=total_reasoning_tokens,
                    reasoning_excerpt=last_reasoning_text[:360].strip(),
                    ttft_ms=last_ttft_ms,
                    tokens_per_sec=last_tps,
                    used_response_format=last_format,
                    steps=tuple(steps),
                )
            except Exception:
                continue

        exhausted_final = (not cleaned2.strip()) and (total_reasoning_tokens > 0)
        err_reason = (
            "model berpikir kehabisan batas token sebelum menulis JSON"
            if exhausted_final
            else f"skema tidak valid setelah 1x retry ({type(exc).__name__})"
        )
        await _emit({"stage": "fallback_safe", "message": err_reason})
        return _build_safe_fallback(
            raw_text=last_raw_text,
            previous_arc_summary=previous_arc_summary,
            reason=err_reason,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            latency_ms=total_latency_ms,
            attempts=2,
            reasoning_tokens=total_reasoning_tokens,
            reasoning_excerpt=last_reasoning_text[:360].strip(),
            ttft_ms=last_ttft_ms,
            tokens_per_sec=last_tps,
            used_response_format=last_format,
            steps=steps,
            exhausted_in_thinking=exhausted_final,
        )
