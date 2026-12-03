# Memory

Perbarui berkas ini setelah keputusan besar, penyelesaian fase, atau penemuan bug penting. Jaga tetap ringkas. Ini adalah riwayat proyek bersama tim, terpisah dari memori otomatis pribadi alat coding.

## Current State

- Current task: Manajer Layanan Ollama & GGUF Lokal terintegrasi penuh di dalam UI Whenyhh.ai (`/api/ollama/*` + `ollama_manager.js`), diperbarui agar kompatibel penuh dengan `SelectorEventLoop` Windows (`uvicorn --reload`) sehingga GPU NVIDIA terdeteksi akurat dan impor `.gguf` mendukung jendela pilih file + Drag & Drop (`/resolve-gguf` + streaming `/import-gguf-upload`), total 105 uji otomatis lulus.
- Current phase: Phase 4 - Feature Freeze, Uji Demo Offline & Produksi Video 15 Menit (Hari 14-17: 6 Des - 10 Des 2026)
- Next step: Klik ganda `main_program.bat` (1-klik menyalakan Ollama hemat VRAM + server web + buka browser), atur/impor/load model dari menu `Atur Model`, jalankan `testing.bat` (target `105 passed`), lalu rekam video demo YouTube <= 15 menit.
- Blocked by: none (keputusan terbuka non-blocking: konfirmasi final tim 3 vs 4 orang).

## Decisions

- [2026-11-23] Memilih arsitektur Single-Origin lokal (`127.0.0.1:8000`) berbasis Python FastAPI + Uvicorn + `sqlite3` standar (WAL + `STRICT` + Recursive CTE) + Zero-Build HTML/JS agar komponen utama 100% Python, biaya operasional Rp0, dan tanpa beban Node.js/ORM.
- [2026-11-23] Memisahkan seluruh memori skenario (`Core` vs `State`, relasi asimetris, *Jangkar Kausal*, pohon Git-DAG imutabel) keluar dari konteks LLM menuju *Dynamic Context Compiler* O(1) <= 2.200 token input.
- [2026-11-23] Menerapkan desain Hybrid **Discord (Chat Utama, Scenario Rail, Member List)** + **GitKraken (Swimlane Multi-Lane Branching, Cytoscape DAG)** dengan pagar Anti-AI-Slop & WCAG AA (charcoal `#14161A`/`#1B1E24`, 1 aksen teal `#1F9D8B`, `--status-danger: #E11D48`, `--text-muted: #8590A2`, IBM Plex Sans + JetBrains Mono, Lucide SVG outline, wajib `prefers-reduced-motion`).
- [2026-11-23] Menambahkan Phase 2.5: (1) 3 lapis Anti-Amnesia S162+ (premis S00 terkunci di static prefix, kuota Pinned Canon sev=3 vs Rolling, dan Deterministic Lineage Recall <=150 tok); (2) Memory Editor & Git Branch Delete/Merge (`prefer_source`, `prefer_target`, `combine_anchors_only`) dengan protokol 2 tahap wajib (`confirm=false` Dry-Run Impact Preview -> `confirm=true` eksekusi atomik); (3) preset `custom` OpenAI-compatible untuk `llama-server` / file `.gguf` lokal; (4) Config Gate (`prose`/`rp`/`tutor`, `sim_enabled`, `sim_intensity` 1-10) & perintah cepat `/fork`, `/sim`, `/mode`, `/faq`, `/terms`, `/status`.
- [2026-11-23] Audit Full (Sesi A + B): memulihkan `LICENSE` (MIT) & `.github/workflows/ci.yml`, menghilangkan em-dash pada peringatan `memory_editor.py`, memecah `static/js/modals.js` dari `app.js`, melengkapi editor `needs.social` & `ticking_clocks`, menambah fokus-trap `modalTc`, menambah kotak persetujuan privasi BYOM cloud (UU PDP), auto-deteksi Ollama lokal saat boot, serta menghilangkan batas modulo 6 jalur di `dag_view.js`.
- [2026-11-23] Menetapkan kepemilikan folder eksklusif, alur Git aman 5 langkah (mendukung GitHub Desktop), dan ringkasan penjelasan kode manual di tiap PR untuk memitigasi kesulitan Git dan menjaga pemahaman kode seluruh anggota DDP1.

- [2026-11-24] Fix hang LM Studio: flatten `$defs`/`$ref` pada JSON Schema GBNF, tambahkan batas `max_tokens=1024` (16 untuk `/api/llm/test`), fallback LM Studio `json_schema -> none` (lewati `json_object` yang ditolak LM Studio), baca `reasoning_content` jika `content` kosong, log terminal real-time, serta tombol `Batalkan` + timer + `AbortController` di UI chat (total 67 uji).

- [2026-11-24] Tambah Verbose SSE Real-Time (`POST /api/turns/stream` + `VerboseTraceDTO` + live fase `reasoning` vs `writing`, `tok/s`, TTFT, stepper 5-tahap, & trace per pesan), perbaiki error jaringan lokal Windows (`trust_env=False` bypass proxy sistem untuk localhost, auto-konversi `localhost -> 127.0.0.1` + `/v1`, `Connection: close` + retry transport 1x, heartbeat SSE 1,5d anti-putus, & diagnosis `/healthz`), serta tambahkan animasi UI fluida (GPU `transform`/`opacity` + `prefers-reduced-motion`; total 70 uji).

- [2026-11-24] Tambah fitur `+ Percakapan Baru` (`POST /api/scenarios`, `DELETE /api/scenarios/{id}` dengan dry-run & proteksi seed), Wizard Konfigurasi Awal 5-Tab (`static/js/new_conversation.js`: Level Awam/Power/Developer + Panduan Singkat Awam + Template Cepat, Config Cerita & Aktor dinamis, Config Percakapan mode/sim/effort/POV/tempo/panjang, Config LLM, & Config Misc boundaries/bahasa/seed/JSON), serta integrasi penuh ke Gerbang Awal `modalTc` dan `context_compiler.py` (total 72 uji).

- [2026-11-24] Tambah fitur Folderisasi Tab Percakapan (`conversation_folders` + `scenario_folders` SQLite STRICT, `/api/folders` CRUD + `PATCH /api/scenarios/{id}/folder`, pohon folder buka/tutup di sidebar & warna folder di rail) serta Home Tab bergaya sapaan LLM modern (`static/js/home_and_folders.js`: rotasi sapaan 'Looking for ideas?' / 'Let's narrate a crazy story?', quick-start composer, 4 kartu starter, dan filter folder percakapan; total 74 uji).

- [2026-11-24] Refactor UI/UX Anti-AI-Slop (Sesi 1-3): isolasi state `data-view="launcher"` vs `data-view="workspace"` (Inspektor kanan & cabang/jangkar tersembunyi di Launcher), topbar 3-zona anti-overlap dengan dropdown `Aksi` (`Merge`, `Edit Memori`, `Ekspor MD/JSON`) + toggle Inspektor + progressive disclosure level Awam, Launcher editorial rata kiri 100% Bahasa Indonesia (hapus pill sapaan, `Ganti Sapaan`, grid 2x2 simetris, & duplikasi folder), `<details>` pada bar kebutuhan aktor, warna netral `#8590A2` untuk folder kosong, serta 4 tes guardrail baru di `test_ui_static_audit.py` (total 78 uji).

- [2026-11-24] Stretchable Spotify/Gemini Left Rail (`#scenarioRail` + `#railResizer` snap compact 64px <-> expanded 184-360px) menampung penuh `Percakapan & Folder`; `#leftSidebar` khusus fokus `Cabang Lokal`, `Jangkar Kausal`, & `Batas Waktu`; ditambah Cursor-Following Hover Tooltip (`#cursorTooltip`), Floating Context Action Menu (klik `...` / klik kanan / Alt+Klik: Clone `POST /api/scenarios/{id}/clone`, Rename `PATCH /api/scenarios/{id}` & `PATCH /api/branches/{id}`, Cek & Sunting Config `GET /api/scenarios/{id}/config`), serta Halaman Kustomisasi Makro (`#macrosView`, `user_macros` SQLite STRICT, `/api/macros`, perekam pintasan langsung, & makro perintah kustom; total 81 uji).

- [2026-11-24] Fix thinking-only model (`qwen3-4b-thinking-2507` di `custom`/LM Studio): perluas `max_tokens` otomatis (>=3072) + `reasoning_budget=384` untuk model thinking, hentikan penyalinan `reasoning_content` non-JSON ke `raw_text`, perbaiki prompt retry saat kehabisan token menalar, dan cegah kebocoran monolog thinking Inggris ke narasi Safe Fallback (total 83 uji).

- [2026-11-24] Tambah Kustomisasi Batas Token, Threshold Peringatan (%), dan Profil Spesifikasi PC (CPU/4-6GB, 8GB, 12GB, 16GB, 24GB, 48GB+, & Kustom VRAM/RAM + kalkulator rekomendasi otomatis; `num_ctx` hingga 131.072, `max_input_tokens` 1200-32768, `max_output_tokens` 256-16384, `reasoning_budget` 0-8192, `sliding_window_turns` 1-12, `max_anchors` 5-40) + fix `UnboundLocalError` `c_tok_raw` di `complete_stream` (total 86 uji).

- [2026-11-24] Tambah sakelar matikan Threshold Peringatan Token (`token_threshold_enabled=False` / `token_warning_threshold_pct=0`) dan sakelar Mode Bebas Model Lokal (`enforce_token_limit=False`, melepas `max_tokens`/`reasoning_budget` keras serta meniadakan garis batas/threshold di HUD & Telemetri; total 89 uji).

- [2026-11-24] Tambah Sapaan Dinamis Beranda, Pintasan Langsung Batas & Threshold Token di 4 titik UI, Alur Plug-and-Play AI Worldbuilder (`POST /api/scenarios/generate-blueprint`) dengan Gerbang Tinjauan & Persetujuan Draf sebelum simulasi + tombol `Advanced`, serta kelengkapan perintah `/` v1.5 (`/status`, `/branch`, `/switch`, `/snext`, `/fnext`, `/pov-*`, `/sim hold|twist|domain`, `/mode persona`, `/epilog`) dan saluran OOC `{str}` + parser data Pythonic (`POST /api/turns/ooc`; total 94 uji).

- [2026-12-02] Audit Bug Hunter & Fix Mode Bebas Model Lokal (`enforce_token_limit=False`): (1) lengkapi `required` pada `flatten_json_schema` agar strict GBNF lokal tidak HTTP 400; (2) perluas otomatis `options.num_ctx` Ollama saat prompt panjang di mode bebas agar system prompt tidak tergusur KV-cache; (3) tangani `</think>` tanpa tag pembuka, pagar ` ```json ` tak tertutup, keluaran multi-JSON/list, dan tambahkan normalisasi toleran Lapis 2.5 (`_coerce_turn_response_dict`) + timeout lokal longgar (300d) + UTF-8 flush SSE di `api.js`; (4) validasi skema URL `http/https` anti-SSRF & sembunyikan detail raw exception SSE; (5) tambah paket lengkap `.bat` (`setup.bat`, `main_program.bat`, `testing.bat`, `start_ollama_8gb.bat`, `fetch_offline_vendor.bat`, `reset_db.bat`); (6) Deslop UI Neobrutalist Dark editorial (referensi Aonnoy Sengupta: grid asimetris 2 kolom, indeks mono `// 01..03`, dot-matrix, border tegas + hard offset shadow, gerak mekanis `<=110ms`) sambil mempertahankan kokpit Discord + GitKraken di halaman chat (total 98 uji lulus).

- [2026-12-03] Fix bug GPU tidak terdeteksi & impor `.gguf` HTTP 500 di Windows `uvicorn --reload`: mengganti seluruh `asyncio.create_subprocess_exec` di `ollama_manager.py` menjadi `asyncio.to_thread(subprocess.run, ...)` karena `SelectorEventLoop` Windows melempar `NotImplementedError`; melengkapi query `nvidia-smi` (utilisasi + suhu + pilih GPU diskrit terbesar); serta mengganti input copy-paste path menjadi Jendela Pilih File Windows + Drag & Drop (`/api/ollama/resolve-gguf` untuk deteksi instan di disk lokal + fallback streaming `/api/ollama/import-gguf-upload` tanpa `python-multipart`; total 105 uji lulus).

## AI / Tooling Decisions

- [2026-11-23] Product LLM default: **Ollama lokal** (`http://127.0.0.1:11434/v1`, auto-deteksi saat boot) dengan `qwen2.5:7b` / `qwen3:8b` (`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_CONTEXT_LENGTH=4096`) untuk ruang napas OBS 1080p di GPU 8GB VRAM.
- [2026-11-23] Product LLM sekunder: **LM Studio** (`http://127.0.0.1:1234/v1`), **Custom GGUF / llama-server** (`http://127.0.0.1:8080/v1`), preset **BYOM Cloud Gratis** (Groq, Gemini AI Studio, OpenRouter `:free`; kunci *ephemeral* di `sessionStorage` + header `X-LLM-API-Key` + persetujuan UU PDP eksplisit), dan **`MockLLMAdapter`** untuk pengujian/demo tanpa GPU.
- [2026-11-23] Catatan Anggaran Vibe-Coding: Batas ceiling $100 USD Claude API diabaikan atas instruksi pengguna untuk tahap audit & penyempurnaan final; tetap mempertahankan file modular tipis (`modals.js` terpisah dari `app.js`) demi keterbacaan tim DDP1.
- [2026-11-23] Pipa ketahanan JSON 4 lapis: *constrained decoding* + pembersih `<think>` + `json-repair` + Pydantic v2 (`extra="forbid"`) + maks 1x *retry* menuju *Deterministic Safe Fallback*.

## Known Issues / Open Decisions

- Open decision (TBD 1): Konfirmasi jumlah final anggota kelompok (3 orang atau 4 orang) untuk pembagian porsi narasi video 15 menit.
- Open decision (TBD 2): Opsional menambahkan linter `ruff` di CI.

## Completed

- [x] Phase 1 (Slice 1): Scaffold proyek, `.gitignore`, `pyproject.toml`, `requirements.txt`, kontrak `app/schemas.py`, dan inti SQLite WAL + `STRICT` (`schema.sql`, `connection.py`)
- [x] Phase 2 (Slice 2): Git-DAG Imutabel (`dag_repo.py`) & Mutator Relasi Asimetris (`state_mutator.py`)
- [x] Phase 2 (Slice 3): Dynamic Context Compiler O(1) <= 2.200 token (`context_compiler.py`) & Deterministic Sim Pulse (`sim_pulse.py`)
- [x] Phase 2 (Slice 4): LLM Gateway OpenAI-Compatible + MockLLMAdapter (`client.py`) & 4-Layer JSON Resilience (`resilience.py`)
- [x] Phase 2 (Slice 5): FastAPI Single-Origin (`app/main.py`, `routers/{system,scenarios,turns}.py`), 3 Seed Scenarios (`app/seeds/*.json`), Exporter JSON/MD, `TERMS.md`, `LICENSE`, `.github/workflows/ci.yml`
- [x] Phase 2.5 (Memory Control & Anti-Amnesia S162+): S00 premise lock + Pinned Canon + Lineage Recall, `memory_editor.py`, `routers/memory.py`, preset `custom` GGUF, dan simulasi Patrick S162
- [x] Phase 3: Antarmuka Cockpit Hybrid Discord + GitKraken (`static/index.html`, `app.css`, `cockpit.css`, `api.js`, `app.js`, `modals.js`, `dag_view.js`, `relation_view.js`, `telemetry.js`, `icons.js`) & offline shims + `scripts/fetch_vendor.py`
- [x] Phase 3.5 (Full Audit Sesi A & B): Tutup seluruh 11 temuan audit lintas 7 skill — 9 suite uji otomatis (65 uji), WCAG AA lulus, bebas circular CSS, cloud consent gate, focus trap `modalTc`, dan sinkronisasi dokumen `.md`
- [ ] Phase 4: Gladi resik offline (Wi-Fi mati), video demonstrasi YouTube <= 15 menit, dan submisi GitHub publik sebelum 10 Desember 2026 pukul 23:59 WIB
