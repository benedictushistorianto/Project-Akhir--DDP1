# Whenyhh.ai

Whenyhh.ai adalah aplikasi web lokal untuk menjalankan simulasi skenario bercabang, latihan keputusan *what-if*, dan *roleplay* interaktif. Aplikasi ini dibangun dengan Python (FastAPI, Uvicorn, dan `sqlite3` standar) serta antarmuka HTML/JavaScript statis tanpa Node.js dan tanpa ORM.

Pada percakapan AI biasa, riwayat obrolan yang makin panjang membuat konteks cepat penuh dan model mulai melupakan fakta awal. Whenyhh.ai memisahkan memori cerita dari konteks model. Identitas karakter, status tiap giliran, relasi searah antar-tokoh, jangkar kausal, dan cabang alur disimpan di basis data SQLite lokal berbentuk graf asiklik berarah (Git-DAG). Pada setiap giliran, *Dynamic Context Compiler* menyusun ulang prompt dengan batas input O(1) maksimal 2.200 token (atau mode bebas khusus model lokal bila batas dimatikan), sehingga premis awal tetap terjaga hingga puluhan atau ratusan giliran.

Proyek ini dibuat untuk Tugas Akhir Dasar-Dasar Pemrograman 1 (DDP1) Fakultas Ilmu Komputer Universitas Indonesia (2026).

## Gambaran fitur

Antarmuka utama memisahkan halaman beranda (*launcher*) dari ruang kerja (*workspace*). Ruang kerja menggabungkan daftar percakapan dan ruang obrolan bergaya Discord di sisi kiri dan tengah bawah, graf percabangan multi-jalur bergaya GitKraken di tengah atas, serta panel inspektor di sisi kanan untuk memantau karakter, relasi berarah, pemakaian token, dan memori.

Beberapa kemampuan yang tersedia di dalam aplikasi:

- Percabangan alur imutabel (fork, checkout, rename, merge, dan hapus cabang) dengan pratinjau dampak sebelum perubahan diterapkan ke SQLite.
- Penyuntingan memori manual untuk identitas karakter, status kebutuhan, batas waktu, relasi asimetris, dan jangkar kausal.
- Dukungan model lokal lewat Ollama, LM Studio, dan endpoint OpenAI-compatible kustom (`llama-server` / GGUF), penyedia BYOM cloud gratis (Groq, Gemini AI Studio, OpenRouter), serta mode Mock Offline untuk pengujian tanpa GPU.
- Manajer Ollama dan GGUF lokal langsung di dalam menu `Atur Model`, mencakup pemantauan VRAM GPU, menyalakan atau me-restart layanan Ollama dengan flag hemat VRAM, load/unload model dari VRAM, impor file `.gguf` lokal, dan modifikasi parameter model.
- Perintah cepat di kolom chat (`/status`, `/fork`, `/switch`, `/sim`, `/mode`, `/pov-3`, `/epilog`, dan lainnya) serta saluran di luar cerita (*out-of-character*) memakai kurung kurawal `{pertanyaan}`.
- Ekspor riwayat jalur aktif ke Markdown (`.md`) dan ekspor seluruh graf skenario ke JSON (`.json`).

## Prasyarat

- Python 3.12 atau lebih baru
- [uv](https://docs.astral.sh/uv/) untuk menyelaraskan lingkungan virtual dari `pyproject.toml` dan `uv.lock`
- Sistem operasi Windows (skrip `.bat` disediakan untuk kemudahan klik ganda) atau Linux/macOS lewat terminal
- Opsional: [Ollama](https://ollama.com/) atau LM Studio jika ingin menjalankan model LLM lokal di perangkat sendiri (tanpa keduanya, aplikasi tetap berjalan dengan mode Mock Offline)

## Instalasi

Salin repositori ini lalu siapkan lingkungan Python:

```bash
git clone https://github.com/benedictushistorianto/Project-Akhir--DDP1.git
cd Project-Akhir--DDP1
git checkout whenyhh.ai_dev
uv sync
```

Pada Windows, Anda juga dapat mengklik ganda `setup.bat`. Skrip tersebut memeriksa keberadaan `uv`, menjalankan `uv sync`, dan menawarkan pengunduhan pustaka visualisasi offline (`cytoscape.min.js`, `cytoscape-dagre.js`, dan `plotly-basic.min.js`) ke `static/vendor/`.

Jika ingin mengunduh pustaka frontend tambahan tersebut lewat terminal (cukup sekali saat terhubung ke internet):

```bash
uv run python scripts/fetch_vendor.py
```

Tanpa menjalankan langkah opsional di atas pun, seluruh antarmuka tetap berjalan secara offline memakai renderer bawaan (Swimlane GitKraken, SVG relasi berarah, dan grafik token).

## Cara menjalankan

### Peluncur 1-klik di Windows

Klik ganda `main_program.bat`. Skrip ini menyiapkan `.venv` bila belum ada, menyalakan layanan Ollama lokal secara otomatis di latar belakang dengan `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, dan `OLLAMA_CONTEXT_LENGTH=4096` (jika Ollama terpasang), lalu menjalankan server web dan membuka browser ke `http://127.0.0.1:8000`.

### Menjalankan lewat terminal

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Buka `http://127.0.0.1:8000` di browser. Server sengaja diikat ke `127.0.0.1` (bukan `0.0.0.0`) agar tidak terbuka ke jaringan lokal atau Wi-Fi publik.

### Menggunakan model lokal dan file GGUF

1. Buka menu `Atur Model` di pojok kanan atas beranda (atau ikon gerigi di panel kiri bawah ruang kerja).
2. Di bagian `Manajer Ollama & GGUF Lokal`, Anda dapat menyalakan atau me-restart layanan Ollama, melihat pemakaian VRAM GPU, mengimpor file `.gguf` lokal lewat tombol `Pilih File .gguf...`, mengubah parameter model (`num_ctx`, `num_gpu`, `temperature`), serta melakukan `Load` dan `Unload VRAM` langsung dari browser.
3. Untuk GPU 8 GB VRAM (misalnya saat merekam layar OBS 1080p bersamaan), setel `OLLAMA_CONTEXT_LENGTH=4096`, aktifkan `Flash Attention`, dan gunakan `KV Cache = q8_0`. Jika menjalankan Ollama secara manual di Linux/macOS:

```bash
export OLLAMA_FLASH_ATTENTION=1
export OLLAMA_KV_CACHE_TYPE=q8_0
export OLLAMA_CONTEXT_LENGTH=4096
ollama serve
```

## Pengujian dan reproduksibilitas

Seluruh pengujian bersifat deterministik dan berjalan tanpa GPU maupun koneksi internet karena memakai `MockLLMAdapter` dan override dependensi FastAPI.

Jalankan seluruh 102 uji otomatis dengan perintah:

```bash
uv run pytest -v
```

Di Windows, Anda juga dapat mengklik ganda `testing.bat` untuk menjalankan semua suite atau memilih subset pengujian (resiliensi LLM, audit statis UI, atau kontrak API).

## Struktur proyek

```text
.
├── app/
│   ├── main.py                  # Entrypoint FastAPI, mount file statis, dan middleware no-cache
│   ├── schemas.py               # Kontrak data Pydantic v2 bersama
│   ├── db/                      # Koneksi SQLite WAL/STRICT dan skema tabel (schema.sql)
│   ├── engine/                  # Context compiler O(1), Git-DAG repo, mutator, sim pulse, worldbuilder, OOC, exporter
│   ├── llm/                     # Klien OpenAI-compatible, MockLLMAdapter, dan pipa resiliensi JSON 4 lapis
│   ├── routers/                 # Endpoint REST & SSE (system, ollama_manager, scenarios, turns, memory)
│   └── seeds/                   # 3 skenario awal bawaan (umum, kebijakan, kreator)
├── static/
│   ├── index.html               # Antarmuka utama (zero-CDN, 100% offline)
│   ├── favicon.svg              # Ikon tab browser lokal
│   ├── css/                     # Stylesheet (cockpit.css, app.css, input.css)
│   ├── js/                      # Modul frontend polos (api, app, modals, ollama_manager, dag_view, dll.)
│   └── vendor/                  # Pustaka pihak ketiga lokal (DOMPurify, Marked, opsional Cytoscape & Plotly)
├── tests/                       # 11 suite pengujian otomatis (102 test case)
├── scripts/                     # Skrip utilitas (fetch_vendor.py)
├── docs/                        # PRD dan Technical Design Document
├── agent_docs/                  # Ringkasan arsitektur, pola kode, dan panduan pengujian tim
├── main_program.bat             # Peluncur 1-klik (Ollama lokal + server web + buka browser)
├── setup.bat                    # Inisiasi lingkungan awal Windows via uv
├── testing.bat                  # Peluncur suite pytest di Windows
├── start_ollama_8gb.bat         # Peluncur mandiri Ollama dengan pilihan konteks 4K/8K/16K
├── import_gguf_ollama.bat       # Skrip mandiri impor file .gguf ke Ollama
├── fetch_offline_vendor.bat     # Pengunduh aset vendor frontend offline
├── reset_db.bat                 # Pembersih aman whenyhh.db untuk kembali ke 3 skenario awal
├── pyproject.toml               # Definisi dependensi dan metadata proyek
├── uv.lock                      # Lockfile dependensi untuk reproduksibilitas lingkungan
├── requirements.txt             # Daftar dependensi pip standar
├── TERMS.md                     # Ketentuan penggunaan, batasan etika, dan rujukan UU PDP
└── LICENSE                      # Lisensi MIT
```

## Privasi dan keamanan data

- Basis data `whenyhh.db` dan file `.env` dikecualikan di `.gitignore` agar tidak pernah masuk ke riwayat Git.
- Kunci API BYOM cloud (`X-LLM-API-Key`) hanya disimpan sementara di `sessionStorage` peramban selama tab terbuka dan tidak pernah ditulis ke SQLite atau log server.
- Penggunaan layanan BYOM cloud pihak ketiga memerlukan persetujuan eksplisit di antarmuka dan pengguna dilarang mengunggah data pribadi nyata sesuai UU PDP No. 27 Tahun 2022. Detail lengkap tersedia di `TERMS.md`.

## Dokumentasi lanjutan

- Lingkup produk dan kriteria penerimaan: `docs/PRD-Whenyhh-ai-MVP.md`
- Arsitektur sistem dan skema basis data: `docs/TechDesign-Whenyhh-ai-MVP.md`
- Konvensi kerja tim dan progres terkini: `AGENTS.md`, `MEMORY.md`, `REVIEW-CHECKLIST.md`, dan folder `agent_docs/`
- Ketentuan penggunaan dan batasan etika: `TERMS.md`

## Lisensi

Proyek ini dirilis di bawah lisensi MIT. Lihat berkas `LICENSE` untuk teks lengkapnya.
