"""
Migration 006: declarant_capacity child table + patronymic columns.

Changes:
  1. CREATE TABLE declarant_capacity (1:N from declaration).
  2. ALTER TABLE declaration ADD COLUMN declarant_patronymic TEXT (nullable).
  3. ALTER TABLE declaration ADD COLUMN spouse_patronymic    TEXT (nullable).
  4. Backfill declarant_capacity from existing declaration rows (one row per
     decl with a non-null declarant_role_raw, is_primary=1).

Idempotent: re-running is a no-op.

Usage:
    python -m src.db.migrations.schema_006_declarant_capacities --db data/db/zegrift.sqlite
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path(__file__).parent.parent.parent.parent / "data" / "db" / "zegrift.sqlite"

_CREATE_DECLARANT_CAPACITY = """
CREATE TABLE IF NOT EXISTS declarant_capacity (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    decl_id                  INTEGER NOT NULL REFERENCES declaration(decl_id),
    row_index                INTEGER NOT NULL,
    role_raw                 TEXT NOT NULL,
    role_classified          TEXT,
    role_acquisition_date    TEXT,
    role_loss_date           TEXT,
    is_primary               INTEGER NOT NULL DEFAULT 0,
    extraction_method        TEXT NOT NULL,
    confidence               REAL,
    UNIQUE (decl_id, row_index)
);
CREATE INDEX IF NOT EXISTS idx_declarant_capacity_decl
    ON declarant_capacity(decl_id);
CREATE INDEX IF NOT EXISTS idx_declarant_capacity_role
    ON declarant_capacity(role_classified);
"""

_DECLARATION_PATRONYMIC_COLS = [
    ("declarant_patronymic", "TEXT"),
    ("spouse_patronymic",    "TEXT"),
]


def existing_columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}


def table_exists(con: sqlite3.Connection, table: str) -> bool:
    r = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return r is not None


def migrate_con(con: sqlite3.Connection) -> int:
    """Apply migration 006 to an open connection.  Returns number of changes made."""
    changed = 0

    with con:
        # 1. Create declarant_capacity table
        if not table_exists(con, "declarant_capacity"):
            con.executescript(_CREATE_DECLARANT_CAPACITY)
            print("  + CREATE TABLE declarant_capacity")
            changed += 1
        else:
            # Ensure indexes exist even if table was created without them
            con.executescript("""
                CREATE INDEX IF NOT EXISTS idx_declarant_capacity_decl
                    ON declarant_capacity(decl_id);
                CREATE INDEX IF NOT EXISTS idx_declarant_capacity_role
                    ON declarant_capacity(role_classified);
            """)

        # 2. Add patronymic columns to declaration (guarded)
        if table_exists(con, "declaration"):
            decl_cols = existing_columns(con, "declaration")
            for col_name, col_def in _DECLARATION_PATRONYMIC_COLS:
                if col_name not in decl_cols:
                    con.execute(
                        f"ALTER TABLE declaration ADD COLUMN {col_name} {col_def}"
                    )
                    print(f"  + declaration.{col_name} ({col_def})")
                    changed += 1

        # 3. Backfill declarant_capacity from existing declaration rows
        #    Skip any decl_id that already has rows in declarant_capacity.
        if table_exists(con, "declaration"):
            rows = con.execute("""
                SELECT d.decl_id, d.declarant_role_raw, d.declarant_role,
                       d.role_acquisition_date, d.role_loss_date
                FROM declaration d
                WHERE d.declarant_role_raw IS NOT NULL
                  AND d.declarant_role_raw != ''
                  AND NOT EXISTS (
                      SELECT 1 FROM declarant_capacity dc
                      WHERE dc.decl_id = d.decl_id
                  )
            """).fetchall()

            for decl_id, role_raw, role_classified, acq_date, loss_date in rows:
                con.execute(
                    """
                    INSERT OR IGNORE INTO declarant_capacity
                        (decl_id, row_index, role_raw, role_classified,
                         role_acquisition_date, role_loss_date,
                         is_primary, extraction_method, confidence)
                    VALUES (?, 0, ?, ?, ?, ?, 1, 'positional', NULL)
                    """,
                    (decl_id, role_raw, role_classified or None,
                     acq_date or None, loss_date or None),
                )
                changed += 1

    return changed


def migrate(db_path: Path) -> int:
    con = sqlite3.connect(str(db_path))
    con.execute("PRAGMA foreign_keys = ON")
    try:
        return migrate_con(con)
    finally:
        con.close()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(DEFAULT_DB))
    args = p.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"ERROR: DB not found at {db_path}", file=sys.stderr)
        sys.exit(1)

    n = migrate(db_path)
    print(f"\nMigration 006 complete: {n} change(s) applied")


if __name__ == "__main__":
    main()
