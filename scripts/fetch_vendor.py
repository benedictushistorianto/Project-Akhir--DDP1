"""Unduh bundel JS vendor versi tetap ke static/vendor/ agar 100% siap offline."""

from __future__ import annotations

from pathlib import Path
import urllib.request

VENDOR_DIR = Path(__file__).resolve().parents[1] / "static" / "vendor"

ASSETS: dict[str, str] = {
    "cytoscape.min.js": "https://cdn.jsdelivr.net/npm/cytoscape@3.30.4/dist/cytoscape.min.js",
    "cytoscape-dagre.js": "https://cdn.jsdelivr.net/npm/cytoscape-dagre@4.1.0/dist/cytoscape-dagre.js",
    "plotly-basic.min.js": "https://cdn.plot.ly/plotly-basic-2.35.2.min.js",
    "marked.min.js": "https://cdn.jsdelivr.net/npm/marked@14.1.3/marked.min.js",
    "purify.min.js": "https://cdn.jsdelivr.net/npm/dompurify@3.2.2/dist/purify.min.js",
}


def main() -> None:
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    for filename, url in ASSETS.items():
        dest = VENDOR_DIR / filename
        print(f"Mengunduh {filename} dari {url} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "Whenyhh.ai-Offline-Bundler/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        dest.write_bytes(data)
        print(f"  Tersimpan: {dest} ({len(data):,} bytes)")
    print("\nSelesai. Seluruh aset vendor siap dijalankan 100% offline.")


if __name__ == "__main__":
    main()
