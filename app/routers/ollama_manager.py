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

from fastapi import APIRouter, HTTPException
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


async def _query_nvidia_gpu() -> dict[str, Any] | None:
    """Baca penggunaan VRAM GPU NVIDIA secara ringan (read-only) jika nvidia-smi tersedia."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            smi,
            "--query-gpu=name,memory.used,memory.total,memory.free",
            "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.5)
        if proc.returncode != 0:
            return None
        line = stdout.decode("utf-8", errors="replace").strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            return None
        return {
            "name": parts[0],
            "used_mb": int(float(parts[1])),
            "total_mb": int(float(parts[2])),
            "free_mb": int(float(parts[3])),
        }
    except Exception:
        return None


async def _fetch_ollama_status_snapshot() -> dict[str, Any]:
    ollama_bin = shutil.which("ollama")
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
    ollama_bin = shutil.which("ollama")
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

        proc = await asyncio.create_subprocess_exec(
            ollama_bin,
            "create",
            model_name,
            "-f",
            tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=300.0)
        out_txt = (stdout.decode("utf-8", errors="replace") + "\n" + stderr.decode("utf-8", errors="replace")).strip()
        return proc.returncode == 0, out_txt[-600:]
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
    ollama_bin = shutil.which("ollama")
    if not ollama_bin:
        raise HTTPException(status_code=503, detail="CLI 'ollama' belum terpasang di komputer ini.")

    if req.action in ("stop", "restart"):
        if sys.platform == "win32":
            for img in ("ollama.exe", "ollama app.exe"):
                try:
                    proc = await asyncio.create_subprocess_exec(
                        "taskkill",
                        "/F",
                        "/IM",
                        img,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    await asyncio.wait_for(proc.communicate(), timeout=4.0)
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


@router.post("/pick-gguf")
async def pick_local_gguf_file() -> dict[str, Any]:
    """Buka dialog pilih file .gguf bawaan Windows (tanpa perlu ketik path manual)."""
    if sys.platform != "win32":
        return {
            "picked": False,
            "path": "",
            "suggested_name": "",
            "message": "Dialog file native hanya tersedia di Windows; tempel path file .gguf secara manual.",
        }

    init_dir = r"D:\AI models\models" if os.path.isdir(r"D:\AI models\models") else str(Path.home())
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f = New-Object System.Windows.Forms.Form; $f.TopMost = $true; "
        "$d = New-Object System.Windows.Forms.OpenFileDialog; "
        f"$d.InitialDirectory = '{init_dir}'; "
        "$d.Filter = 'Model GGUF (*.gguf)|*.gguf|Semua File (*.*)|*.*'; "
        "$d.Title = 'Pilih File Model .gguf Lokal untuk Ollama'; "
        "if ($d.ShowDialog($f) -eq 'OK') { Write-Output $d.FileName }; "
        "$f.Dispose()"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            "powershell",
            "-NoProfile",
            "-STA",
            "-Command",
            ps_script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=120.0)
        picked_path = stdout.decode("utf-8", errors="replace").strip()
        if not picked_path:
            return {"picked": False, "path": "", "suggested_name": "", "message": "Pemilihan file dibatalkan."}
        return {
            "picked": True,
            "path": picked_path,
            "suggested_name": suggest_ollama_name(picked_path),
            "message": "File .gguf berhasil dipilih.",
        }
    except Exception as exc:
        return {
            "picked": False,
            "path": "",
            "suggested_name": "",
            "message": f"Gagal membuka dialog file ({type(exc).__name__}); tempel path manual.",
        }


@router.post("/import-gguf")
async def import_local_gguf(req: OllamaImportGGUFRequest) -> dict[str, Any]:
    """Impor file .gguf lokal dari disk ke Ollama menggunakan Modelfile sementara."""
    if not req.gguf_path:
        raise HTTPException(status_code=422, detail="Path file .gguf tidak boleh kosong.")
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
