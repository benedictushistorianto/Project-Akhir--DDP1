"""Manajer Layanan Ollama & Model GGUF Lokal terintegrasi di dalam Whenyhh.ai.

Menggabungkan kemampuan:
- Cek status layanan Ollama, VRAM GPU (nvidia-smi), daftar model (`ollama list`),
  dan model aktif di VRAM/RAM (`ollama ps`).
- Start / Restart / Stop layanan `ollama serve` dengan flag hemat VRAM
  (`OLLAMA_FLASH_ATTENTION`, `OLLAMA_KV_CACHE_TYPE`, `OLLAMA_CONTEXT_LENGTH`).
- Load (muat ke VRAM dengan `num_ctx`/`num_gpu`/`keep_alive`) & Unload (`keep_alive: 0`).
- Pilih file `.gguf` lokal (dialog Windows native), Impor `.gguf` ke Ollama (`ollama create`),
  Modifikasi parameter model (`FROM <base>` + `PARAMETER`), dan Hapus alias model.

Keamanan:
- Seluruh panggilan subprocess memakai daftar argumen (`create_subprocess_exec`),
  TIDAK pernah memakai `shell=True`.
- Nama model divalidasi ketat dengan regex dan path `.gguf` wajib berkas valid berekstensi `.gguf`.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None  # type: ignore[assignment]

logger = logging.getLogger("uvicorn.error")

router = APIRouter(prefix="/api/ollama", tags=["ollama_manager"])

OLLAMA_NATIVE_BASE = "http://127.0.0.1:11434"
_MODEL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}$")
_KEEP_ALIVE_RE = re.compile(r"^(?:-1|0|\d+[smh])$")


def _validate_model_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned or not _MODEL_NAME_RE.match(cleaned):
        raise ValueError(
            "Nama model tidak valid. Gunakan huruf, angka, titik, garis bawah, tanda hubung, garis miring, atau titik dua."
        )
    return cleaned


def suggest_ollama_name(gguf_path: str) -> str:
    stem = Path(gguf_path).stem.lower()
    slug = re.sub(r"[^a-z0-9._-]+", "-", stem).strip("-.")
    return (slug[:80] or "local-gguf")


class OllamaServiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start", "restart", "stop"] = "restart"
    context_length: int = 4096
    kv_cache_type: Literal["q8_0", "q4_0", "f16"] = "q8_0"
    flash_attention: bool = True

    @field_validator("context_length")
    @classmethod
    def clamp_ctx(cls, v: int) -> int:
        return max(2048, min(131072, int(v)))


class OllamaLoadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    num_ctx: int = 4096
    keep_alive: str = "15m"
    num_gpu: int = -1

    @field_validator("model")
    @classmethod
    def valid_model(cls, v: str) -> str:
        return _validate_model_name(v)

    @field_validator("num_ctx")
    @classmethod
    def clamp_ctx(cls, v: int) -> int:
        return max(2048, min(131072, int(v)))

    @field_validator("keep_alive")
    @classmethod
    def valid_keep_alive(cls, v: str) -> str:
        cleaned = (v or "15m").strip()
        if not _KEEP_ALIVE_RE.match(cleaned):
            return "15m"
        return cleaned

    @field_validator("num_gpu")
    @classmethod
    def clamp_num_gpu(cls, v: int) -> int:
        return max(-1, min(999, int(v)))


class OllamaUnloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str

    @field_validator("model")
    @classmethod
    def valid_model(cls, v: str) -> str:
        return _validate_model_name(v)


class OllamaImportGGUFRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gguf_path: str
    model_name: str = ""
    num_ctx: int = 4096
    temperature: float = 0.7
    num_gpu: int = -1
    system_prompt: str = ""

    @field_validator("gguf_path")
    @classmethod
    def clean_path(cls, v: str) -> str:
        return (v or "").strip().strip('"').strip("'")

    @field_validator("num_ctx")
    @classmethod
    def clamp_ctx(cls, v: int) -> int:
        return max(2048, min(131072, int(v)))

    @field_validator("temperature")
    @classmethod
    def clamp_temp(cls, v: float) -> float:
        return max(0.0, min(1.5, float(v)))

    @field_validator("num_gpu")
    @classmethod
    def clamp_num_gpu(cls, v: int) -> int:
        return max(-1, min(999, int(v)))

    @field_validator("system_prompt")
    @classmethod
    def trim_sys(cls, v: str) -> str:
        return (v or "").strip()[:1500]


class OllamaResolveGGUFRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    size_bytes: int = 0

    @field_validator("filename")
    @classmethod
    def clean_filename(cls, v: str) -> str:
        cleaned = (v or "").strip().strip('"').strip("'")
        if not cleaned or Path(cleaned).name != cleaned or "/" in cleaned or "\\" in cleaned:
            raise ValueError("Nama file tidak valid.")
        if not cleaned.lower().endswith(".gguf"):
            raise ValueError("Berkas wajib berekstensi .gguf.")
        return cleaned

    @field_validator("size_bytes")
    @classmethod
    def non_negative_size(cls, v: int) -> int:
        return max(0, int(v))


class OllamaModifyModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_model: str
    target_name: str
    num_ctx: int = 4096
    temperature: float = 0.7
    top_p: float = 0.9
    repeat_penalty: float = 1.1
    num_gpu: int = -1
    system_prompt: str = ""

    @field_validator("base_model", "target_name")
    @classmethod
    def valid_names(cls, v: str) -> str:
        return _validate_model_name(v)

    @field_validator("num_ctx")
    @classmethod
    def clamp_ctx(cls, v: int) -> int:
        return max(2048, min(131072, int(v)))

    @field_validator("temperature")
    @classmethod
    def clamp_temp(cls, v: float) -> float:
        return max(0.0, min(1.5, float(v)))

    @field_validator("top_p")
    @classmethod
    def clamp_top_p(cls, v: float) -> float:
        return max(0.1, min(1.0, float(v)))

    @field_validator("repeat_penalty")
    @classmethod
    def clamp_rp(cls, v: float) -> float:
        return max(0.8, min(2.0, float(v)))

    @field_validator("num_gpu")
    @classmethod
    def clamp_num_gpu(cls, v: int) -> int:
        return max(-1, min(999, int(v)))

    @field_validator("system_prompt")
    @classmethod
    def trim_sys(cls, v: str) -> str:
        return (v or "").strip()[:1500]


def _build_modelfile_text(
    *,
    from_ref: str,
    num_ctx: int,
    temperature: float,
    num_gpu: int = -1,
    top_p: float | None = None,
    repeat_penalty: float | None = None,
    system_prompt: str = "",
) -> str:
    safe_from = from_ref.replace('"', "")
    lines = [f'FROM "{safe_from}"'] if (" " in safe_from or "\\" in safe_from or "/" in safe_from) else [f"FROM {safe_from}"]
    lines.append(f"PARAMETER num_ctx {int(num_ctx)}")
    lines.append(f"PARAMETER temperature {round(float(temperature), 2)}")
    if top_p is not None:
        lines.append(f"PARAMETER top_p {round(float(top_p), 2)}")
    if repeat_penalty is not None:
        lines.append(f"PARAMETER repeat_penalty {round(float(repeat_penalty), 2)}")
    if num_gpu >= 0:
        lines.append(f"PARAMETER num_gpu {int(num_gpu)}")
    if system_prompt and system_prompt.strip():
        escaped_sys = system_prompt.strip().replace('"""', "'''")
        lines.append(f'SYSTEM """{escaped_sys}"""')
    return "\n".join(lines) + "\n"


def _find_nvidia_smi() -> str | None:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    if sys.platform == "win32":
        for candidate in (
            r"C:\Windows\System32\nvidia-smi.exe",
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
        ):
            if os.path.isfile(candidate):
                return candidate
    return None


def _find_ollama_bin() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            os.path.join(local_app, "Programs", "Ollama", "ollama.exe") if local_app else "",
            r"C:\Program Files\Ollama\ollama.exe",
        ]
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
    return None


async def _run_subprocess_sync(
    args: list[str],
    *,
    timeout: float,
    env: dict[str, str] | None = None,
    hide_window: bool = True,
) -> tuple[int, str, str]:
    """Jalankan subprocess aman di thread terpisah agar kompatibel dengan SelectorEventLoop Windows."""

    def _runner() -> tuple[int, str, str]:
        kwargs: dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
        }
        if env is not None:
            kwargs["env"] = env
        if sys.platform == "win32" and hide_window:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(args, **kwargs)
        return int(res.returncode), res.stdout or "", res.stderr or ""

    return await asyncio.to_thread(_runner)


def _parse_optional_int(raw: str) -> int | None:
    cleaned = (raw or "").strip()
    if not cleaned or cleaned.upper() in ("[N/A]", "N/A", "NAN", "[NOT SUPPORTED]"):
        return None
    try:
        return int(round(float(cleaned)))
    except ValueError:
        return None


async def _query_nvidia_gpu() -> dict[str, Any] | None:
    """Baca penggunaan VRAM GPU NVIDIA secara ringan (read-only) jika nvidia-smi tersedia."""
    smi = _find_nvidia_smi()
    if not smi:
        return None
    try:
        rc, stdout, _ = await _run_subprocess_sync(
            [
                smi,
                "--query-gpu=name,memory.used,memory.total,memory.free,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=4.0,
        )
        if rc != 0:
            return None
        best_gpu: dict[str, Any] | None = None
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 4:
                continue
            used_mb = _parse_optional_int(parts[1])
            total_mb = _parse_optional_int(parts[2])
            free_mb = _parse_optional_int(parts[3])
            if total_mb is None or total_mb <= 0:
                continue
            used_val = used_mb if used_mb is not None else 0
            free_val = free_mb if free_mb is not None else max(0, total_mb - used_val)
            util_pct = _parse_optional_int(parts[4]) if len(parts) >= 5 else None
            temp_c = _parse_optional_int(parts[5]) if len(parts) >= 6 else None
            candidate: dict[str, Any] = {
                "name": parts[0],
                "used_mb": used_val,
                "total_mb": total_mb,
                "free_mb": free_val,
                "util_pct": util_pct,
                "temp_c": temp_c,
            }
            if best_gpu is None or candidate["total_mb"] > best_gpu["total_mb"]:
                best_gpu = candidate
        return best_gpu
    except Exception:
        return None


async def _fetch_ollama_status_snapshot() -> dict[str, Any]:
    ollama_bin = _find_ollama_bin()
    gpu_info = await _query_nvidia_gpu()
    installed = bool(ollama_bin)
    running = False
    models: list[dict[str, Any]] = []
    running_models: list[dict[str, Any]] = []

    if httpx is not None:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(2.5), trust_env=False) as client:
                r_tags = await client.get(f"{OLLAMA_NATIVE_BASE}/api/tags")
                if r_tags.status_code == 200:
                    running = True
                    raw_models = (r_tags.json() or {}).get("models") or []
                    for item in raw_models:
                        if not isinstance(item, dict):
                            continue
                        details = item.get("details") or {}
                        size_bytes = int(item.get("size") or 0)
                        models.append(
                            {
                                "name": str(item.get("name") or ""),
                                "size_gb": round(size_bytes / (1024 ** 3), 2),
                                "quantization": str(details.get("quantization_level") or ""),
                                "parameter_size": str(details.get("parameter_size") or ""),
                                "modified_at": str(item.get("modified_at") or ""),
                            }
                        )
                r_ps = await client.get(f"{OLLAMA_NATIVE_BASE}/api/ps")
                if r_ps.status_code == 200:
                    running = True
                    raw_ps = (r_ps.json() or {}).get("models") or []
                    for item in raw_ps:
                        if not isinstance(item, dict):
                            continue
                        tot = int(item.get("size") or 0)
                        vram = int(item.get("size_vram") or 0)
                        vram_pct = int(round((vram / tot) * 100)) if tot > 0 else 0
                        vram_pct = max(0, min(100, vram_pct))
                        running_models.append(
                            {
                                "name": str(item.get("name") or ""),
                                "size_gb": round(tot / (1024 ** 3), 2),
                                "size_vram_gb": round(vram / (1024 ** 3), 2),
                                "vram_pct": vram_pct,
                                "cpu_pct": 100 - vram_pct,
                                "context_length": int(item.get("context_length") or 0),
                                "expires_at": str(item.get("expires_at") or ""),
                            }
                        )
        except Exception:
            running = False

    return {
        "installed": installed,
        "running": running,
        "base_url": f"{OLLAMA_NATIVE_BASE}/v1",
        "gpu": gpu_info,
        "models": sorted(models, key=lambda m: m["name"].lower()),
        "running_models": running_models,
    }


async def _run_ollama_create(model_name: str, modelfile_text: str) -> tuple[bool, str]:
    ollama_bin = _find_ollama_bin()
    if not ollama_bin:
        raise HTTPException(status_code=503, detail="CLI 'ollama' tidak ditemukan di PATH Windows.")

    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".Modelfile",
            prefix="whenyhh_",
            delete=False,
        ) as tf:
            tf.write(modelfile_text)
            tmp_path = tf.name

        rc, stdout_txt, stderr_txt = await _run_subprocess_sync(
            [ollama_bin, "create", model_name, "-f", tmp_path],
            timeout=300.0,
        )
        out_txt = (stdout_txt + "\n" + stderr_txt).strip()
        return rc == 0, out_txt[-600:]
    except subprocess.TimeoutExpired:
        return False, "Proses 'ollama create' melebihi batas waktu 300 detik."
    except OSError as exc:
        return False, f"Gagal menjalankan CLI ollama ({type(exc).__name__}: {exc})."
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.get("/status")
async def get_ollama_status() -> dict[str, Any]:
    """Laporkan status layanan Ollama, VRAM GPU, model terpasang, dan model aktif di VRAM/RAM."""
    return await _fetch_ollama_status_snapshot()


@router.post("/service")
async def control_ollama_service(req: OllamaServiceRequest) -> dict[str, Any]:
    """Start / Restart / Stop layanan Ollama lokal dengan flag Flash Attention + KV Cache."""
    ollama_bin = _find_ollama_bin()
    if not ollama_bin:
        raise HTTPException(status_code=503, detail="CLI 'ollama' belum terpasang di komputer ini.")

    if req.action in ("stop", "restart"):
        if sys.platform == "win32":
            for img in ("ollama.exe", "ollama app.exe"):
                try:
                    await _run_subprocess_sync(
                        ["taskkill", "/F", "/IM", img],
                        timeout=4.0,
                    )
                except Exception:
                    pass
        await asyncio.sleep(1.0)
        if req.action == "stop":
            snap = await _fetch_ollama_status_snapshot()
            snap["message"] = "Layanan Ollama lokal telah dihentikan."
            return snap

    # Mulai layanan ollama serve dengan flag hemat VRAM
    env = os.environ.copy()
    env["OLLAMA_HOST"] = "127.0.0.1:11434"
    env["OLLAMA_FLASH_ATTENTION"] = "1" if req.flash_attention else "0"
    env["OLLAMA_KV_CACHE_TYPE"] = req.kv_cache_type
    env["OLLAMA_CONTEXT_LENGTH"] = str(req.context_length)

    kwargs: dict[str, Any] = {
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True

    try:
        subprocess.Popen([ollama_bin, "serve"], **kwargs)
    except Exception as exc:
        logger.exception("[Ollama Manager] Gagal menyalakan ollama serve")
        raise HTTPException(status_code=500, detail=f"Gagal menyalakan Ollama ({type(exc).__name__}).")

    # Tunggu hingga endpoint /api/tags siap (maks 8 detik)
    for _ in range(16):
        await asyncio.sleep(0.5)
        snap = await _fetch_ollama_status_snapshot()
        if snap["running"]:
            snap["message"] = (
                f"Ollama aktif (FlashAttn={'ON' if req.flash_attention else 'OFF'}, "
                f"KV={req.kv_cache_type}, ctx={req.context_length})."
            )
            return snap

    snap = await _fetch_ollama_status_snapshot()
    snap["message"] = "Perintah start dikirim, namun Ollama belum merespons dalam 8 detik. Coba Segarkan Status."
    return snap


@router.post("/load")
async def load_ollama_model(req: OllamaLoadRequest) -> dict[str, Any]:
    """Muat (preload) model Ollama ke VRAM/RAM dengan num_ctx, num_gpu, dan keep_alive."""
    if httpx is None:
        raise HTTPException(status_code=503, detail="Pustaka httpx tidak tersedia.")

    options: dict[str, Any] = {"num_ctx": req.num_ctx}
    if req.num_gpu >= 0:
        options["num_gpu"] = req.num_gpu

    payload: dict[str, Any] = {
        "model": req.model,
        "prompt": "",
        "stream": False,
        "keep_alive": req.keep_alive,
        "options": options,
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0), trust_env=False) as client:
            resp = await client.post(f"{OLLAMA_NATIVE_BASE}/api/generate", json=payload)
            if resp.status_code >= 400:
                detail = resp.text[:240]
                raise HTTPException(status_code=resp.status_code, detail=f"Ollama menolak load model: {detail}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal menghubungi Ollama saat load model ({type(exc).__name__}).")

    snap = await _fetch_ollama_status_snapshot()
    snap["message"] = f"Model '{req.model}' dimuat (ctx={req.num_ctx}, keep_alive={req.keep_alive})."
    return snap


@router.post("/unload")
async def unload_ollama_model(req: OllamaUnloadRequest) -> dict[str, Any]:
    """Keluarkan (unload) model dari VRAM/RAM segera via keep_alive=0."""
    if httpx is None:
        raise HTTPException(status_code=503, detail="Pustaka httpx tidak tersedia.")

    payload = {
        "model": req.model,
        "prompt": "",
        "stream": False,
        "keep_alive": 0,
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0), trust_env=False) as client:
            resp = await client.post(f"{OLLAMA_NATIVE_BASE}/api/generate", json=payload)
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=f"Ollama menolak unload: {resp.text[:200]}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal menghubungi Ollama saat unload ({type(exc).__name__}).")

    await asyncio.sleep(0.4)
    snap = await _fetch_ollama_status_snapshot()
    snap["message"] = f"Model '{req.model}' dikeluarkan dari VRAM/RAM."
    return snap


@router.delete("/models/{model_name:path}")
async def delete_ollama_model(model_name: str) -> dict[str, Any]:
    """Hapus alias model dari daftar Ollama (file .gguf asli di drive D: tetap utuh)."""
    try:
        clean_name = _validate_model_name(model_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if httpx is None:
        raise HTTPException(status_code=503, detail="Pustaka httpx tidak tersedia.")

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0), trust_env=False) as client:
            resp = await client.request("DELETE", f"{OLLAMA_NATIVE_BASE}/api/delete", json={"name": clean_name})
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=f"Gagal menghapus model: {resp.text[:200]}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal menghubungi Ollama ({type(exc).__name__}).")

    snap = await _fetch_ollama_status_snapshot()
    snap["message"] = f"Alias model '{clean_name}' dihapus dari Ollama."
    return snap


_SKIP_SCAN_DIRS = {".git", ".venv", "node_modules", "__pycache__", "$recycle.bin", "system volume information"}


def _candidate_gguf_roots() -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path | str | None) -> None:
        if not p:
            return
        try:
            cand = Path(p).expanduser()
            key = os.path.normcase(str(cand))
            if key not in seen and cand.is_dir():
                seen.add(key)
                roots.append(cand)
        except OSError:
            pass

    _add(os.environ.get("OLLAMA_MODELS"))
    if sys.platform == "win32":
        for drive in ("D", "C", "E", "F"):
            for sub in ("AI models\\models", "AI models", "models", "LLM", "Ollama"):
                _add(f"{drive}:\\{sub}")
    home = Path.home()
    for sub in (
        "Downloads",
        "Documents",
        "Desktop",
        ".lmstudio/models",
        ".cache/lm-studio/models",
        ".cache/huggingface",
    ):
        _add(home / sub)
    return roots


def _search_local_gguf_sync(
    filename: str,
    size_bytes: int = 0,
    extra_roots: list[Path] | None = None,
    max_depth: int = 5,
) -> Path | None:
    target_lower = filename.lower()
    roots = list(extra_roots) if extra_roots is not None else _candidate_gguf_roots()
    fallback_match: Path | None = None

    def _walk(directory: Path, depth: int) -> Path | None:
        nonlocal fallback_match
        if depth > max_depth:
            return None
        try:
            with os.scandir(directory) as entries:
                subdirs: list[Path] = []
                for entry in entries:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            if entry.name.lower() == target_lower:
                                p = Path(entry.path)
                                if size_bytes > 0:
                                    if entry.stat(follow_symlinks=False).st_size == size_bytes:
                                        return p
                                    if fallback_match is None:
                                        fallback_match = p
                                else:
                                    return p
                        elif entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() not in _SKIP_SCAN_DIRS:
                                subdirs.append(Path(entry.path))
                    except OSError:
                        continue
                for sub in subdirs:
                    found = _walk(sub, depth + 1)
                    if found is not None:
                        return found
        except OSError:
            return None
        return None

    for root in roots:
        matched = _walk(root, 0)
        if matched is not None:
            return matched
    return fallback_match


@router.post("/pick-gguf")
async def pick_local_gguf_file() -> dict[str, Any]:
    """Buka dialog pilih file .gguf bawaan Windows (tanpa perlu ketik path manual)."""
    if sys.platform != "win32":
        return {
            "picked": False,
            "use_browser_picker": True,
            "path": "",
            "suggested_name": "",
            "message": "Membuka pemilih file browser...",
        }

    init_dir = r"D:\AI models\models" if os.path.isdir(r"D:\AI models\models") else str(Path.home())
    ps_init_dir = init_dir.replace("'", "''")
    ps_script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$owner = New-Object System.Windows.Forms.Form; "
        "$owner.TopMost = $true; $owner.Opacity = 0; $owner.ShowInTaskbar = $false; "
        "$owner.StartPosition = 'CenterScreen'; $owner.Width = 1; $owner.Height = 1; "
        "$owner.Show(); $owner.Activate(); "
        "$d = New-Object System.Windows.Forms.OpenFileDialog; "
        f"$d.InitialDirectory = '{ps_init_dir}'; "
        "$d.Filter = 'Model GGUF (*.gguf)|*.gguf|Semua File (*.*)|*.*'; "
        "$d.Title = 'Pilih File Model .gguf Lokal untuk Ollama'; "
        "if ($d.ShowDialog($owner) -eq 'OK') { Write-Output $d.FileName }; "
        "$owner.Dispose()"
    )
    try:
        _, stdout_txt, _ = await _run_subprocess_sync(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            timeout=120.0,
            hide_window=True,
        )
        picked_path = stdout_txt.strip()
        if not picked_path:
            return {"picked": False, "path": "", "suggested_name": "", "message": "Pemilihan file dibatalkan."}
        p = Path(picked_path)
        size_gb = round(p.stat().st_size / (1024 ** 3), 2) if p.is_file() else 0.0
        return {
            "picked": True,
            "path": picked_path,
            "filename": p.name,
            "size_gb": size_gb,
            "suggested_name": suggest_ollama_name(picked_path),
            "message": "File .gguf berhasil dipilih.",
        }
    except Exception as exc:
        return {
            "picked": False,
            "use_browser_picker": True,
            "path": "",
            "suggested_name": "",
            "message": f"Dialog Windows gagal ({type(exc).__name__}); memakai pemilih file browser.",
        }


@router.post("/resolve-gguf")
async def resolve_local_gguf(req: OllamaResolveGGUFRequest) -> dict[str, Any]:
    """Cari lokasi asli file .gguf di disk lokal agar drag-and-drop tidak perlu upload ulang."""
    found = await asyncio.to_thread(_search_local_gguf_sync, req.filename, req.size_bytes)
    if found is None:
        return {
            "resolved": False,
            "path": "",
            "suggested_name": suggest_ollama_name(req.filename),
            "size_gb": round(req.size_bytes / (1024 ** 3), 2) if req.size_bytes > 0 else 0.0,
            "message": "File tidak ditemukan di folder model standar; siap diimpor langsung via upload.",
        }
    try:
        size_gb = round(found.stat().st_size / (1024 ** 3), 2)
    except OSError:
        size_gb = round(req.size_bytes / (1024 ** 3), 2) if req.size_bytes > 0 else 0.0
    return {
        "resolved": True,
        "path": str(found),
        "suggested_name": suggest_ollama_name(str(found)),
        "size_gb": size_gb,
        "message": f"Lokasi file lokal terdeteksi: {found}",
    }


@router.post("/import-gguf")
async def import_local_gguf(req: OllamaImportGGUFRequest) -> dict[str, Any]:
    """Impor file .gguf lokal dari disk ke Ollama menggunakan Modelfile sementara."""
    if not req.gguf_path:
        raise HTTPException(status_code=422, detail="Pilih file .gguf terlebih dahulu.")
    p = Path(req.gguf_path)
    if not p.is_file():
        raise HTTPException(status_code=404, detail=f"File .gguf tidak ditemukan: {req.gguf_path}")
    if p.suffix.lower() != ".gguf":
        raise HTTPException(status_code=422, detail="Berkas yang dipilih wajib berekstensi .gguf.")

    target_alias = req.model_name.strip() or suggest_ollama_name(str(p))
    try:
        target_alias = _validate_model_name(target_alias)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    # Pastikan Ollama sedang berjalan sebelum create
    snap_before = await _fetch_ollama_status_snapshot()
    if not snap_before["running"]:
        raise HTTPException(
            status_code=503,
            detail="Layanan Ollama belum aktif. Klik 'Nyalakan / Restart Ollama' terlebih dahulu.",
        )

    modelfile_txt = _build_modelfile_text(
        from_ref=str(p.resolve()),
        num_ctx=req.num_ctx,
        temperature=req.temperature,
        num_gpu=req.num_gpu,
        system_prompt=req.system_prompt,
    )
    ok, log_out = await _run_ollama_create(target_alias, modelfile_txt)
    if not ok:
        raise HTTPException(status_code=500, detail=f"Gagal mengimpor GGUF ke Ollama: {log_out[:240]}")

    snap = await _fetch_ollama_status_snapshot()
    snap["imported_model"] = target_alias
    snap["message"] = f"Berhasil mengimpor '{target_alias}' dari {p.name}."
    return snap


@router.post("/import-gguf-upload")
async def import_uploaded_gguf(
    request: Request,
    filename: str = Query(..., min_length=6),
    model_name: str = Query(default=""),
    num_ctx: int = Query(default=4096, ge=2048, le=131072),
    temperature: float = Query(default=0.7, ge=0.0, le=1.5),
    num_gpu: int = Query(default=-1, ge=-1, le=999),
) -> dict[str, Any]:
    """Fallback streaming upload file .gguf (jika path disk lokal tidak terdeteksi) lalu impor ke Ollama."""
    clean_filename = Path((filename or "").strip()).name
    if not clean_filename or not clean_filename.lower().endswith(".gguf"):
        raise HTTPException(status_code=422, detail="Berkas yang diunggah wajib berekstensi .gguf.")

    target_alias = model_name.strip() or suggest_ollama_name(clean_filename)
    try:
        target_alias = _validate_model_name(target_alias)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    snap_before = await _fetch_ollama_status_snapshot()
    if not snap_before["running"]:
        raise HTTPException(
            status_code=503,
            detail="Layanan Ollama belum aktif. Klik 'Nyalakan / Restart Ollama' terlebih dahulu.",
        )

    tmp_gguf = ""
    total_written = 0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".gguf",
            prefix="whenyhh_upload_",
            delete=False,
        ) as tf:
            tmp_gguf = tf.name
            async for chunk in request.stream():
                if chunk:
                    tf.write(chunk)
                    total_written += len(chunk)

        if total_written == 0:
            raise HTTPException(status_code=422, detail="Berkas .gguf yang diunggah kosong.")

        modelfile_txt = _build_modelfile_text(
            from_ref=str(Path(tmp_gguf).resolve()),
            num_ctx=num_ctx,
            temperature=temperature,
            num_gpu=num_gpu,
        )
        ok, log_out = await _run_ollama_create(target_alias, modelfile_txt)
        if not ok:
            raise HTTPException(status_code=500, detail=f"Gagal mengimpor GGUF ke Ollama: {log_out[:240]}")

        snap = await _fetch_ollama_status_snapshot()
        snap["imported_model"] = target_alias
        snap["message"] = f"Berhasil mengimpor '{target_alias}' dari unggahan {clean_filename}."
        return snap
    finally:
        if tmp_gguf and os.path.exists(tmp_gguf):
            try:
                os.remove(tmp_gguf)
            except OSError:
                pass


@router.post("/modify-model")
async def modify_ollama_model(req: OllamaModifyModelRequest) -> dict[str, Any]:
    """Modifikasi parameter model Ollama (num_ctx, num_gpu, temperature, top_p, system) menjadi profil baru/terbarui."""
    snap_before = await _fetch_ollama_status_snapshot()
    if not snap_before["running"]:
        raise HTTPException(
            status_code=503,
            detail="Layanan Ollama belum aktif. Klik 'Nyalakan / Restart Ollama' terlebih dahulu.",
        )

    modelfile_txt = _build_modelfile_text(
        from_ref=req.base_model,
        num_ctx=req.num_ctx,
        temperature=req.temperature,
        top_p=req.top_p,
        repeat_penalty=req.repeat_penalty,
        num_gpu=req.num_gpu,
        system_prompt=req.system_prompt,
    )
    ok, log_out = await _run_ollama_create(req.target_name, modelfile_txt)
    if not ok:
        raise HTTPException(status_code=500, detail=f"Gagal memodifikasi model Ollama: {log_out[:240]}")

    snap = await _fetch_ollama_status_snapshot()
    snap["modified_model"] = req.target_name
    snap["message"] = (
        f"Model '{req.target_name}' disimpan dari '{req.base_model}' "
        f"(ctx={req.num_ctx}, num_gpu={req.num_gpu}, temp={req.temperature})."
    )
    return snap
