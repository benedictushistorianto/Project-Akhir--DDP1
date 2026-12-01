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

_THINK_BLOCK_RE = re.compile(
    r"(?:<think>[\s\S]*?</think>|<thinking>[\s\S]*?</thinking>|\[think\][\s\S]*?\[/think\]|"
    r"◁thought▷[\s\S]*?◁/thought▷|<\|thought\|>[\s\S]*?<\|/thought\|>)",
    flags=re.IGNORECASE,
)
_UNCLOSED_THINK_RE = re.compile(
    r"(?:<think>|<thinking>|\[think\]|◁thought▷|<\|thought\|>)[\s\S]*$",
    flags=re.IGNORECASE,
)
_GEMMA_THOUGHT_RE = re.compile(
    r"<\|channel>thought[\s\S]*?(?=<\|message\|?>|<\|channel>|\{|$)",
    flags=re.IGNORECASE,
)
_ORPHAN_CLOSE_MARKERS = (
    "</think>",
    "</thinking>",
    "[/think]",
    "◁/thought▷",
    "<|/thought|>",
    "<|message|>",
    "<|message>",
)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", flags=re.IGNORECASE)
_UNCLOSED_FENCE_RE = re.compile(r"^```(?:json)?\s*", flags=re.IGNORECASE)
_JSON_NARRATIVE_ESCAPED_RE = re.compile(
    r'"(?:narrative|narasi|story|response)"\s*:\s*"((?:\\.|[^"\\]){10,})"',
    flags=re.IGNORECASE,
)
_JSON_NARRATIVE_TRUNCATED_RE = re.compile(
    r'"(?:narrative|narasi|story|response)"\s*:\s*"((?:\\.|[^"\\]){10,})$',
    flags=re.IGNORECASE,
)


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


def strip_thinking_and_fences(raw_text: str) -> str:
    """Bersihkan tag berpikir model lokal (Qwen3/DeepSeek/Gemma4/Heretic) dan pagar Markdown."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_text or "")
    cleaned = _GEMMA_THOUGHT_RE.sub("", cleaned)

    # Tangani penutup orphan (mis. template server sudah menyisipkan <think> di prompt awal
    # sehingga teks model langsung berisi monolog penalaran diikuti </think> lalu JSON).
    low_cleaned = cleaned.lower()
    best_close_end = -1
    for marker in _ORPHAN_CLOSE_MARKERS:
        idx = low_cleaned.rfind(marker)
        if idx != -1:
            end_pos = idx + len(marker)
            if end_pos > best_close_end:
                best_close_end = end_pos
    if best_close_end != -1:
        cleaned = cleaned[best_close_end:].strip()

    low_after = cleaned.lower()
    if any(tag in low_after for tag in ("<think>", "<thinking>", "[think]", "◁thought▷", "<|thought|>")):
        json_key_match = re.search(r'\{\s*"(?:narrative|narasi|story|response|title)"', cleaned, flags=re.IGNORECASE)
        if json_key_match:
            cleaned = cleaned[json_key_match.start() :]
        else:
            cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)

    fences = [m.group(1).strip() for m in _CODE_FENCE_RE.finditer(cleaned) if m.group(1).strip()]
    if fences:
        json_fences = [
            f for f in fences
            if "{" in f and any(k in f for k in ('"narrative"', '"narasi"', '"story"', '"response"', '"title"'))
        ]
        brace_fences = [f for f in fences if "{" in f]
        if json_fences:
            cleaned = json_fences[-1]
        elif brace_fences:
            cleaned = brace_fences[-1]
        else:
            cleaned = fences[-1]
    elif cleaned.lstrip().startswith("```"):
        cleaned = _UNCLOSED_FENCE_RE.sub("", cleaned.lstrip()).strip()

    return cleaned.strip()


def _extract_json_candidates(text: str) -> list[str]:
    """Ekstrak kandidat blok JSON '{...}' secara sadar-kutip (termasuk JSON terpotong di EOF)."""
    spans: list[str] = []
    in_str = False
    escape = False
    depth = 0
    start_idx = -1

    for i, ch in enumerate(text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue

        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start_idx = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start_idx != -1:
                    spans.append(text[start_idx : i + 1])
                    start_idx = -1

    if depth > 0 and start_idx != -1:
        # JSON terpotong sebelum kurung kurawal penutup sempat ditulis
        spans.append(text[start_idx:])

    key_markers = ('"narrative"', '"narasi"', '"story"', '"response"', '"actor_deltas"', '"title"')
    preferred = [s for s in reversed(spans) if any(k in s for k in key_markers)]
    others = [s for s in reversed(spans) if s not in preferred]
    return preferred + others


def _pick_best_dict_from_list(items: list[Any]) -> dict[str, Any] | None:
    key_markers = ("narrative", "narasi", "story", "response", "actor_deltas", "title")
    dicts = [x for x in reversed(items) if isinstance(x, dict) and x]
    for d in dicts:
        if any(k in d for k in key_markers):
            return d
    return dicts[0] if dicts else None


def _fallback_basic_json_repair(text: str) -> Any:
    """Cadangan ringan perbaikan JSON umum jika paket json_repair tidak tersedia di sandbox."""
    start = text.find("{")
    if start == -1:
        raise ValueError("Tidak ditemukan objek JSON '{' pada keluaran model.")
    candidate = text[start:].strip()
    if candidate.count('"') % 2 == 1:
        candidate += '"'
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    open_braces = candidate.count("{") - candidate.count("}")
    open_brackets = candidate.count("[") - candidate.count("]")
    if open_brackets > 0:
        candidate += "]" * open_brackets
    if open_braces > 0:
        candidate += "}" * open_braces
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    return json.loads(candidate)


def parse_and_repair_json(cleaned_text: str) -> tuple[dict[str, Any], bool]:
    """Parse JSON; pulihkan preamble/postamble, multi-blok, dan sintaks cacat lewat json-repair (Lapis 2)."""
    try:
        parsed = json.loads(cleaned_text)
        if isinstance(parsed, dict):
            return parsed, False
    except Exception:
        pass

    candidates = _extract_json_candidates(cleaned_text)
    for cand in candidates:
        try:
            parsed_cand = json.loads(cand)
            if isinstance(parsed_cand, dict):
                return parsed_cand, (cand != cleaned_text)
        except Exception:
            pass
        try:
            rep_cand = json_repair_loads(cand) if json_repair_loads is not None else _fallback_basic_json_repair(cand)
            if isinstance(rep_cand, dict) and rep_cand:
                return rep_cand, True
            if isinstance(rep_cand, list):
                picked = _pick_best_dict_from_list(rep_cand)
                if picked is not None:
                    return picked, True
        except Exception:
            continue

    if json_repair_loads is not None:
        repaired = json_repair_loads(cleaned_text)
    else:
        repaired = _fallback_basic_json_repair(cleaned_text)

    if isinstance(repaired, list):
        picked = _pick_best_dict_from_list(repaired)
        if picked is not None:
            return picked, True

    if not isinstance(repaired, dict) or not repaired:
        raise ValueError("Keluaran hasil perbaikan bukan objek JSON dictionary.")
    return repaired, True


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    if isinstance(val, str):
        m = re.search(r"[+-]?\d+", val)
        if m:
            return int(m.group(0))
    return default


def _coerce_local_turn_dict(raw_dict: dict[str, Any], previous_arc_summary: str = "") -> dict[str, Any] | None:
    """Normalisasi keluaran JSON model lokal yang kehilangan field minor / memiliki alias kunci
    agar percakapan tetap berlanjut mulus tanpa mengorbankan integritas skema TurnResponse."""
    if not isinstance(raw_dict, dict):
        return None

    narrative_val = ""
    for nk in ("narrative", "narasi", "story", "response", "prose", "scene", "content", "text"):
        v = raw_dict.get(nk)
        if isinstance(v, str) and len(v.strip()) >= 8:
            narrative_val = v.strip()
            break
    if not narrative_val:
        return None

    actor_deltas_out: list[dict[str, Any]] = []
    raw_actors = raw_dict.get("actor_deltas")
    if isinstance(raw_actors, list):
        for item in raw_actors:
            if not isinstance(item, dict):
                continue
            aid = item.get("actor_id") or item.get("id") or item.get("character_id")
            if not isinstance(aid, str) or not aid.strip():
                continue
            mood_raw = item.get("mood", 2)
            if isinstance(mood_raw, str) and not re.search(r"\d", mood_raw):
                low_m = mood_raw.lower()
                mood_int = 1 if any(w in low_m for w in ("tekan", "cemas", "marah", "sedih", "takut", "bad", "low")) else (
                    3 if any(w in low_m for w in ("optimis", "senang", "tenang", "lega", "good", "high")) else 2
                )
            else:
                mood_int = _safe_int(mood_raw, 2)
            loc_val = item.get("location") if isinstance(item.get("location"), str) else (
                item.get("lokasi") if isinstance(item.get("lokasi"), str) else ""
            )
            goal_val = item.get("short_goal") if isinstance(item.get("short_goal"), str) else (
                item.get("goal") if isinstance(item.get("goal"), str) else ""
            )
            actor_deltas_out.append(
                {
                    "actor_id": aid.strip(),
                    "location": loc_val.strip(),
                    "mood": mood_int,
                    "energy_delta": _safe_int(item.get("energy_delta", item.get("energy", 0)), 0),
                    "safety_delta": _safe_int(item.get("safety_delta", item.get("safety", 0)), 0),
                    "social_delta": _safe_int(item.get("social_delta", item.get("social", 0)), 0),
                    "short_goal": goal_val.strip(),
                }
            )

    rel_deltas_out: list[dict[str, Any]] = []
    raw_rels = raw_dict.get("relation_deltas")
    if isinstance(raw_rels, list):
        for item in raw_rels:
            if not isinstance(item, dict):
                continue
            src = item.get("source_actor_id") or item.get("source") or item.get("from")
            dst = item.get("target_actor_id") or item.get("target") or item.get("to")
            if not isinstance(src, str) or not isinstance(dst, str) or not src.strip() or not dst.strip():
                continue
            rtag = item.get("relation_tag") if isinstance(item.get("relation_tag"), str) else (
                item.get("tag") if isinstance(item.get("tag"), str) else ""
            )
            rel_deltas_out.append(
                {
                    "source_actor_id": src.strip(),
                    "target_actor_id": dst.strip(),
                    "trust_delta": _safe_int(item.get("trust_delta", item.get("trust", 0)), 0),
                    "affinity_delta": _safe_int(item.get("affinity_delta", item.get("affinity", 0)), 0),
                    "tension_delta": _safe_int(item.get("tension_delta", item.get("tension", 0)), 0),
                    "relation_tag": rtag.strip(),
                }
            )

    anchor_raw = raw_dict.get("new_anchor", raw_dict.get("causal_anchor", raw_dict.get("anchor")))
    anchor_val: str | None = None
    if isinstance(anchor_raw, str) and anchor_raw.strip() and anchor_raw.strip().lower() not in ("null", "none", "-"):
        anchor_val = anchor_raw.strip()
    elif isinstance(anchor_raw, dict):
        for ak in ("anchor_text", "summary", "text"):
            if isinstance(anchor_raw.get(ak), str) and anchor_raw[ak].strip():
                anchor_val = anchor_raw[ak].strip()
                break

    arc_val = ""
    for ak in ("updated_arc_summary", "arc_summary", "ringkasan_arc", "summary"):
        v = raw_dict.get(ak)
        if isinstance(v, str) and v.strip():
            arc_val = v.strip()
            break
    if not arc_val:
        arc_val = previous_arc_summary or "Alur skenario berlanjut."

    choices_out: list[str] = []
    raw_choices = raw_dict.get("suggested_choices", raw_dict.get("choices", raw_dict.get("options", raw_dict.get("pilihan"))))
    if isinstance(raw_choices, list):
        for ch in raw_choices:
            if isinstance(ch, str) and ch.strip():
                choices_out.append(ch.strip())
            elif isinstance(ch, dict):
                lbl = ch.get("label") or ch.get("text") or ch.get("action")
                if isinstance(lbl, str) and lbl.strip():
                    choices_out.append(lbl.strip())
    elif isinstance(raw_choices, str) and raw_choices.strip():
        choices_out = [ln.strip(" -*0123456789.") for ln in raw_choices.splitlines() if ln.strip()]

    return {
        "narrative": narrative_val,
        "actor_deltas": actor_deltas_out,
        "relation_deltas": rel_deltas_out,
        "new_anchor": anchor_val,
        "updated_arc_summary": arc_val,
        "suggested_choices": choices_out,
    }


def _unescape_json_string_fragment(fragment: str) -> str:
    try:
        return json.loads(f'"{fragment}"').strip()
    except Exception:
        return (
            fragment.replace('\\"', '"')
            .replace("\\n", "\n")
            .replace("\\t", "\t")
            .replace("\\\\", "\\")
            .strip()
        )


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
    """Coba selamatkan prosa naratif dari keluaran rusak (termasuk tanda kutip dialog \\") tanpa membocorkan CoT."""
    cleaned = strip_thinking_and_fences(raw_text)
    if exhausted_in_thinking or (not cleaned and reasoning_tokens > 0):
        return (
            "Model berpikir (thinking model) kehabisan batas token saat menalar sebelum sempat menulis narasi JSON. "
            "Disarankan memakai model non-thinking (seperti qwen2.5:7b atau qwen3-4b-instruct) atau menaikkan "
            "Konteks Lokal (num_ctx) ke 16384 di Pengaturan Model. Seluruh status karakter dan relasi dipertahankan aman."
        )
    if not cleaned:
        return (
            "Model AI tidak sempat mengembalikan respons terstruktur tepat waktu. "
            "Seluruh status karakter dan relasi dipertahankan aman tanpa perubahan."
        )
    match = _JSON_NARRATIVE_ESCAPED_RE.search(cleaned)
    if match:
        return _unescape_json_string_fragment(match.group(1))
    trunc_match = _JSON_NARRATIVE_TRUNCATED_RE.search(cleaned)
    if trunc_match:
        return _unescape_json_string_fragment(trunc_match.group(1))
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

    is_local_runtime = config.provider in ("ollama", "lmstudio", "custom")
    eff_timeout = float(timeout_sec)
    if timeout_sec == 120.0:
        if not config.enforce_token_limit:
            eff_timeout = 600.0
        elif is_local_runtime:
            eff_timeout = 360.0

    # --- Percobaan 1 (Lapis 1 -> 2 -> 3) ---
    try:
        call1 = await _call_llm(msgs=messages, mode="json_schema", t_sec=eff_timeout, attempt=1, max_tokens=config.max_output_tokens)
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
    error_feedback = ""
    first_parsed_dict: dict[str, Any] | None = None
    try:
        parsed1, was_repaired1 = parse_and_repair_json(cleaned1)
        first_parsed_dict = parsed1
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
        if (not config.enforce_token_limit) and first_parsed_dict is not None:
            coerced_fast = _coerce_local_turn_dict(first_parsed_dict, previous_arc_summary)
            if coerced_fast is not None and len(coerced_fast["narrative"]) >= 15:
                validated_fast = TurnResponse.model_validate(coerced_fast)
                val_ms = int((time.perf_counter() - val_started) * 1000)
                steps.append(
                    VerboseStepDTO(
                        step="validate_repair",
                        label="Normalisasi Cepat Mode Bebas Lokal",
                        status="warn",
                        duration_ms=val_ms,
                        detail="Field parsial dinormalisasi pada percobaan #1 tanpa retry tambahan",
                    )
                )
                return ResilientTurnOutput(
                    turn_response=validated_fast,
                    prompt_tokens=total_prompt_tokens,
                    completion_tokens=total_completion_tokens,
                    latency_ms=total_latency_ms,
                    attempts=1,
                    repaired_layer2=True,
                    is_fallback=False,
                    reasoning_tokens=total_reasoning_tokens,
                    reasoning_excerpt=last_reasoning_text[:360].strip(),
                    ttft_ms=last_ttft_ms,
                    tokens_per_sec=last_tps,
                    used_response_format=last_format,
                    steps=tuple(steps),
                )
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
                "Model kehabisan token saat menalar; mengulang dengan batas token lebih besar..."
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

    retry_timeout = (
        eff_timeout
        if (is_local_runtime or not config.enforce_token_limit)
        else min(eff_timeout, 60.0 if exhausted_in_thinking_1 else 45.0)
    )

    try:
        call2 = await _call_llm(
            msgs=retry_messages,
            mode=retry_mode,
            t_sec=retry_timeout,
            attempt=2,
            max_tokens=retry_max_tokens,
        )
    except Exception as exc:
        if first_parsed_dict is not None:
            coerced_from_1 = _coerce_local_turn_dict(first_parsed_dict, previous_arc_summary)
            if coerced_from_1 is not None:
                validated_c1 = TurnResponse.model_validate(coerced_from_1)
                steps.append(
                    VerboseStepDTO(
                        step="validate_repair",
                        label="Normalisasi JSON Parsial #1",
                        status="warn",
                        duration_ms=0,
                        detail="Retry timeout; JSON parsial percobaan #1 dinormalisasi aman",
                    )
                )
                return ResilientTurnOutput(
                    turn_response=validated_c1,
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
        for candidate_dict in (parsed2_candidate, first_parsed_dict):
            if candidate_dict is None:
                continue
            coerced = _coerce_local_turn_dict(candidate_dict, previous_arc_summary)
            if coerced is not None:
                try:
                    validated_coerced = TurnResponse.model_validate(coerced)
                    steps.append(
                        VerboseStepDTO(
                            step="validate_repair",
                            label="Normalisasi Skema Model Lokal",
                            status="warn",
                            duration_ms=0,
                            detail="Field parsial/alias dinormalisasi ke kontrak TurnResponse",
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
            raw_text=last_raw_text or call1.raw_text,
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
