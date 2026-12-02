# Testing — Whenyhh.ai

## Required Before Completion

- [ ] Seluruh 9 suite `pytest` (78 uji deterministik) lulus 100% (`0 failed`).
- [ ] Perubahan UI pada `static/` sudah diperiksa di peramban (desktop 1080p dan lebar 768px) dengan 0 error Console.
- [ ] Mode offline penuh (Wi-Fi mati) terverifikasi berjalan mulus dengan aset `static/css/app.css` & `static/vendor/`.
- [ ] Tidak ada pengujian yang dilemahkan atau dihapus demi mendapatkan hasil hijau.
- [ ] Bukti perintah dan hasil uji dilaporkan di respons akhir.

## Commands (Verified)

- Setup: `uv sync` (atau `python -m venv .venv && pip install -r requirements.txt`)
- All tests: `uv run pytest -v` (target: `78 passed`)
- Single test file: `uv run pytest tests/test_<nama>.py -v`
- Single test function: `uv run pytest tests/test_<nama>.py -k "<nama_uji>" -v`
- Dev server: `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`
- Optional vendor download (offline full Cytoscape/Plotly): `uv run python scripts/fetch_vendor.py`
- Optional CSS rebuild (Tailwind v4 Standalone CLI): `./tailwindcss -i ./static/css/input.css -o ./static/css/app.css --minify`

## 9 Mandatory Pytest Suites (Total: 78 Uji Deterministik)

1. `tests/test_phase1_foundation.py` (7 uji): Kontrak Pydantic v2 (bebas `minimum`/`maximum`, `extra="forbid"`, *clamping*, nol `api_key` di `LLMConfig`), mode SQLite `WAL` + `STRICT` + *rollback* atomik `BEGIN IMMEDIATE`.
2. `tests/test_dag_immutability.py` (7 uji): Akar S0, komit berantai S1-S5, *fork* di S2 tanpa mengubah S3-S5 cabang asal, *checkout* historis + *checkout* simpul bersama dengan `branch_id` eksplisit, penolakan `parent_id` fiktif/siklis/duplikat cabang.
3. `tests/test_state_and_relations.py` (7 uji): `actor_cores` imutabel, relasi asimetris (`A -> B` tidak mengubah `B -> A`), *clamping* rentang angka, anti-halusinasi `actor_id`, isolasi *Jangkar Kausal* antar-cabang, *fallback no-op*.
4. `tests/test_context_compiler_o1.py` (5 uji): Uji stres 100 giliran memakai `MockLLMAdapter` — input S10/S50/S100 selalu <= 2.200 token, `messages[0]` identik *byte-for-byte*, 0 JSON delta masuk *sliding window*, *Sim Pulse* deterministik.
5. `tests/test_llm_resilience.py` (7 uji): JSON valid lolos, `<think>...</think>` + `<|channel>thought` + pagar Markdown pulih di Lapis 2, koma/kurung cacat pulih via `json-repair` tanpa *retry*, error skema pulih via 1x *retry*, gagal beruntun / *timeout* -> *Deterministic Safe Fallback* (HTTP 200), payload Ollama Qwen3 `think=False`.
6. `tests/test_seed_scenarios.py` (5 uji): Integritas kunci asing & relasi asimetris untuk 3 skenario bawaan (`kampus_anti_scam.json`, `kebijakan_parkir.json`, `misteri_pelabuhan_1928.json`), simulasi 1 giliran O(1), serta ekspor JSON dan Markdown.
7. `tests/test_memory_editor_and_anti_amnesia.py` (8 uji): Simulasi 162 giliran kasus Patrick (S00 premise lock + Pinned Canon + Lineage Recall <= 2.200 token), nol kebocoran recall cabang saudara, dry-run -> confirm untuk Edit Core, Anchor CRUD, Manual State Override, Delete Branch (blokir `main` & anti-orphan), dan Merge Branch imutabel.
8. `tests/test_api_contracts.py` (12 uji): Kontrak HTTP FastAPI (`TestClient` + `app.dependency_overrides`), `/healthz`, `/readyz`, 0 baris `X-LLM-API-Key` di seluruh 7 tabel SQLite, timeout -> HTTP 200 fallback, `/api/branches/{fork,checkout,delete,merge}`, `/api/memory/*`, `/api/vendor/status`, dan paksa Sim OFF pada `play_mode=tutor`.
9. `tests/test_ui_static_audit.py` (7 uji): Zero CDN eksternal, zero `localStorage`, sanitasi `DOMPurify.sanitize` pada seluruh `innerHTML`, pemisahan `modals.js`, kontras WCAG AA (`#E11D48` & `#8590A2`), non-circular `input.css`, bebas em-dash/en-dash/middle-dot/emoji di HTML+JS+`memory_editor.py`, `curve-style: bezier`, serta keberadaan `LICENSE`, `.github/workflows/ci.yml`, `TERMS.md`, dan shim offline.

## Core User Journeys to Verify Manually

1. **First-Visit T&C + Config Gate:** Buka `http://127.0.0.1:8000` di tab *Incognito* -> fokus terkunci di modal T&C -> pilih mode (`prose`/`rp`/`tutor`) & Sim (1-10) -> centang persetujuan -> workbench terbuka.
2. **Discord Chat + GitKraken Branching:** Jalankan 2 giliran -> klik *Fork* di baris GitKraken atau *hover toolbar* chat -> jalankan keputusan berbeda -> uji *Checkout* bolak-balik dan tombol `Split` / `Chat Utama` / `Graf Cabang`.
3. **Guarded Memory Editor, Merge & Delete:** Uji *Edit Memori* (ubah `needs.social` & `ticking_clocks`), *Merge Cabang*, dan *Hapus Cabang* -> pastikan Modal Pratinjau Dampak muncul dengan daftar peringatan & *diff* sebelum dieksekusi.
4. **BYOM Cloud Consent & Offline Mode:** Buka Pengaturan Model -> pilih preset cloud (Groq/Gemini) -> pastikan tombol Simpan terkunci sampai kotak persetujuan UU PDP dicentang -> matikan Wi-Fi -> muat ulang halaman -> pastikan 0 error Console dan ekspor JSON/MD berhasil.
