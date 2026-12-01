# Whenyhh.ai

Workbench web lokal untuk visualisasi skenario bercabang, simulasi keputusan *what-if*, dan *roleplay* interaktif berbasis **Externalized State Engine O(1)** (Python FastAPI + SQLite WAL + Git-DAG) dengan antarmuka **Hybrid Discord (Chat Utama) + GitKraken (Percabangan Multi-Lane)**.

## Fitur Utama (Siap Demo Offline & Audit Lengkap)
- **Externalized State Engine O(1) & Anti-Amnesia S162+:** Plafon input tetap <= 2.200 token, premis S00 terkunci di zona statis (*KV prefix cache*), kuota jangkar bertingkat (*Pinned Canon* S3 vs *Rolling*), dan *Deterministic Lineage Recall*.
- **Git-DAG Imutabel & Memory Control 2-Tahap:** *Click-to-checkout*, *click-to-fork*, *Edit Core*, *Anchor CRUD*, *Edit State/Relasi/Clocks*, *Merge Cabang*, dan *Hapus Cabang* dengan **Modal Pratinjau Dampak (*Dry-Run* -> *Confirm*)** serta proteksi anti-orphan.
- **Hybrid Discord + GitKraken Cockpit (Anti-AI-Slop & WCAG AA):** Pengalih skenario kiri, cabang berwarna multi-jalur, feed chat bergaya Discord dengan perintah cepat (`/fork`, `/sim`, `/mode`, `/faq`, `/terms`, `/status`), graf relasi asimetris *bezier*, dan telemetri token O(1).
- **LLM Lokal 8GB VRAM, GGUF, & BYOM Rp0:** Auto-deteksi **Ollama lokal**, preset **LM Studio**, **Custom GGUF (`llama-server`)**, **BYOM Cloud Gratis** (Groq, Gemini, OpenRouter dengan kunci *ephemeral* `sessionStorage` + persetujuan UU PDP), serta **Mock Offline**.

## Menjalankan Aplikasi (3 Perintah Cepat)

Menggunakan `uv`:
```bash
uv sync
uv run pytest -v
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Lalu buka **`http://127.0.0.1:8000`** di browser Anda.

*(Opsional, sekali saat online, untuk mengunduh bundel penuh `cytoscape.min.js`, `cytoscape-dagre.js`, dan `plotly-basic.min.js` ke `static/vendor/` agar aktif penuh saat Wi-Fi mati:)*
```bash
uv run python scripts/fetch_vendor.py
```
*(Tanpa perintah di atas pun, seluruh antarmuka berjalan 100% offline dengan renderer Swimlane GitKraken, SVG Bezier Relasi Asimetris, dan Grafik Token O(1) bawaan.)*

## Konfigurasi Rekomendasi Ollama (GPU 8GB VRAM + OBS 1080p)

```bash
export OLLAMA_FLASH_ATTENTION=1
export OLLAMA_KV_CACHE_TYPE=q8_0
export OLLAMA_CONTEXT_LENGTH=4096
ollama pull qwen2.5:7b
```

## Dokumentasi & Tata Kelola
- `docs/PRD-Whenyhh-ai-MVP.md` & `docs/TechDesign-Whenyhh-ai-MVP.md`
- `AGENTS.md`, `MEMORY.md`, `REVIEW-CHECKLIST.md`, `agent_docs/`
- `TERMS.md` & `LICENSE` (MIT)
