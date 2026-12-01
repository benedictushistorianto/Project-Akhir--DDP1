"""Connection factory SQLite (WAL + STRICT + BEGIN IMMEDIATE) untuk Whenyhh.ai."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import os
import sqlite3
from typing import Iterator

MIN_SQLITE_VERSION = (3, 37, 0)
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_DB_PATH = os.environ.get("WHENYHH_DB_PATH", "whenyhh.db")


def verify_sqlite_version() -> None:
    """Pastikan SQLite mendukung tabel STRICT (tersedia sejak 3.37.0)."""
    if sqlite3.sqlite_version_info < MIN_SQLITE_VERSION:
        raise RuntimeError(
            f"Whenyhh.ai membutuhkan SQLite >= 3.37.0 untuk tabel STRICT, "
            f"terdeteksi {sqlite3.sqlite_version}."
        )


def apply_connection_pragmas(conn: sqlite3.Connection) -> None:
    """Terapkan empat PRAGMA wajib pada setiap pembukaan koneksi."""
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA cache_size=-16000;")


def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Buat koneksi SQLite dengan kontrol transaksi eksplisit (isolation_level=None)."""
    verify_sqlite_version()
    conn = sqlite3.connect(
        str(db_path),
        check_same_thread=False,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    apply_connection_pragmas(conn)
    return conn


def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Inisialisasi WAL mode dan buat 7 tabel STRICT serta indeks secara idempoten."""
    verify_sqlite_version()
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        with write_transaction(conn):
            for statement in schema_sql.split(";"):
                cleaned = statement.strip()
                if cleaned:
                    conn.execute(cleaned)
    finally:
        conn.close()


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Bungkus transaksi tulis dengan BEGIN IMMEDIATE untuk mencegah SQLITE_BUSY."""
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK;")
        raise
    else:
        conn.execute("COMMIT;")


def get_db_dependency(db_path: str | Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Generator dependency FastAPI untuk satu koneksi per permintaan HTTP."""
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_db() -> Iterator[sqlite3.Connection]:
    """Dependency FastAPI tanpa argumen agar db_path tidak bocor sebagai query param."""
    db_path = os.environ.get("WHENYHH_DB_PATH", DEFAULT_DB_PATH)
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()
