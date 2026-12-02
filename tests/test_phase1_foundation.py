"""Uji fondasi Phase 1: Kontrak Pydantic v2 (app/schemas.py) & SQLite WAL/STRICT."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
import sqlite3
import tempfile
import unittest
from pydantic import ValidationError

from app.db.connection import get_connection, init_db, write_transaction
from app.schemas import LLMConfig, TurnResponse


def _collect_schema_keys(node: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(node, dict):
        for k, v in node.items():
            keys.add(k)
            keys.update(_collect_schema_keys(v))
    elif isinstance(node, list):
        for item in node:
            keys.update(_collect_schema_keys(item))
    return keys


class TestSchemaContracts(unittest.TestCase):
    def test_turn_response_schema_has_no_provider_incompatible_constraints(self) -> None:
        schema = TurnResponse.model_json_schema()
        all_keys = _collect_schema_keys(schema)
        for forbidden in ("minimum", "maximum", "maxLength", "minLength"):
            self.assertNotIn(forbidden, all_keys)
        self.assertIs(schema.get("additionalProperties"), False)
        for definition in schema.get("$defs", {}).values():
            self.assertIs(definition.get("additionalProperties"), False)

    def test_turn_response_rejects_extra_fields(self) -> None:
        with self.assertRaises(ValidationError):
            TurnResponse.model_validate(
                {
                    "narrative": "Adegan berjalan.",
                    "actor_deltas": [],
                    "relation_deltas": [],
                    "new_anchor": None,
                    "updated_arc_summary": "Ringkasan.",
                    "suggested_choices": ["Opsi 1"],
                    "unexpected_field": "harus ditolak",
                }
            )

    def test_turn_response_clamps_out_of_range_numbers_and_trims_strings(self) -> None:
        parsed = TurnResponse.model_validate(
            {
                "narrative": "Ketegangan meningkat di ruang rapat.",
                "actor_deltas": [
                    {
                        "actor_id": "a1",
                        "location": "  Ruang Rapat  ",
                        "mood": 99,
                        "energy_delta": -50,
                        "safety_delta": 12,
                        "social_delta": 0,
                        "short_goal": "Menahan emosi",
                    }
                ],
                "relation_deltas": [
                    {
                        "source_actor_id": "a1",
                        "target_actor_id": "a2",
                        "trust_delta": 100,
                        "affinity_delta": -100,
                        "tension_delta": 7,
                        "relation_tag": "x" * 60,
                    }
                ],
                "new_anchor": " ".join([f"kata{i}" for i in range(25)]),
                "updated_arc_summary": "Rapat memanas.",
                "suggested_choices": ["A", "B", "C", "D"],
            }
        )
        self.assertEqual(parsed.actor_deltas[0].mood, 3)
        self.assertEqual(parsed.actor_deltas[0].energy_delta, -2)
        self.assertEqual(parsed.actor_deltas[0].safety_delta, 2)
        self.assertEqual(parsed.actor_deltas[0].location, "Ruang Rapat")
        self.assertEqual(parsed.relation_deltas[0].trust_delta, 2)
        self.assertEqual(parsed.relation_deltas[0].affinity_delta, -2)
        self.assertEqual(parsed.relation_deltas[0].tension_delta, 2)
        self.assertEqual(len(parsed.relation_deltas[0].relation_tag), 40)
        self.assertEqual(len(parsed.new_anchor.split()), 18)
        self.assertEqual(len(parsed.suggested_choices), 3)

    def test_llm_config_excludes_api_key_field(self) -> None:
        self.assertNotIn("api_key", LLMConfig.model_fields)
        with self.assertRaises(ValidationError):
            LLMConfig(api_key="sk-secret")  # type: ignore[call-arg]


class TestSqliteFoundation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_whenyhh.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_wal_mode_pragmas_tables_and_idempotent_init(self) -> None:
        # init_db kedua kali harus aman (idempoten)
        init_db(self.db_path)
        conn = get_connection(self.db_path)
        try:
            journal = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
            busy = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
            self.assertEqual(journal.lower(), "wal")
            self.assertEqual(fk, 1)
            self.assertEqual(busy, 5000)

            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                ).fetchall()
            }
            expected_tables = {
                "scenarios",
                "actor_cores",
                "branches",
                "nodes",
                "actor_states",
                "relation_edges",
                "causal_anchors",
            }
            self.assertTrue(expected_tables.issubset(tables))
        finally:
            conn.close()

    def test_strict_type_and_check_constraints_enforced(self) -> None:
        conn = get_connection(self.db_path)
        try:
            # Segment di luar ('umum', 'kebijakan', 'kreator') harus ditolak CHECK
            with self.assertRaises(sqlite3.IntegrityError):
                with write_transaction(conn):
                    conn.execute(
                        "INSERT INTO scenarios VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ("s1", "Uji", "invalid", "Premis", "Aturan", 42, "2026-11-23T10:00:00"),
                    )

            # Tipe salah untuk rng_seed (TEXT masuk kolom INTEGER) harus ditolak STRICT
            with self.assertRaises(sqlite3.IntegrityError):
                with write_transaction(conn):
                    conn.execute(
                        "INSERT INTO scenarios VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ("s1", "Uji", "umum", "Premis", "Aturan", "bukan_angka", "2026-11-23T10:00:00"),
                    )
        finally:
            conn.close()

    def test_write_transaction_rolls_back_atomically_on_error(self) -> None:
        conn = get_connection(self.db_path)
        try:
            with self.assertRaises(RuntimeError):
                with write_transaction(conn):
                    conn.execute(
                        "INSERT INTO scenarios VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ("s_ok", "Judul", "kebijakan", "Premis", "Aturan", 7, "2026-11-23T10:00:00"),
                    )
                    raise RuntimeError("Simulasi kegagalan tengah transaksi")

            count = conn.execute("SELECT COUNT(*) FROM scenarios;").fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            conn.close()


    def test_conversation_folders_cascade_preserves_scenarios(self) -> None:
        conn = get_connection(self.db_path)
        try:
            with write_transaction(conn):
                conn.execute(
                    "INSERT INTO scenarios VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("scn_f1", "Judul Folder Test", "umum", "Premis", "Aturan", 42, "2026-11-24T10:00:00"),
                )
                conn.execute(
                    "INSERT INTO conversation_folders VALUES (?, ?, ?, ?, ?, ?)",
                    ("fld_1", "Proyek Novel", "#2DD4BF", 0, 0, "2026-11-24T10:00:00"),
                )
                conn.execute(
                    "INSERT INTO scenario_folders VALUES (?, ?)",
                    ("scn_f1", "fld_1"),
                )

            # Menghapus folder harus membersihkan mapping scenario_folders tetapi MENJAGA scenarios tetap utuh
            with write_transaction(conn):
                conn.execute("DELETE FROM conversation_folders WHERE folder_id = 'fld_1';")

            scn_count = conn.execute("SELECT COUNT(*) FROM scenarios WHERE scenario_id = 'scn_f1';").fetchone()[0]
            map_count = conn.execute("SELECT COUNT(*) FROM scenario_folders WHERE scenario_id = 'scn_f1';").fetchone()[0]
            self.assertEqual(scn_count, 1)
            self.assertEqual(map_count, 0)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
