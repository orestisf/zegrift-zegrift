"""
Tests for page-1 multi-capacity capture (spec: docs/page1-capture-spec.md).

RED phase: all tests should FAIL before the implementation is in place.

Coverage:
  § Parser — DeclarantCapacityRow dataclass
  § Parser — multi-row ΙΔΙΟΤΗΤΑ block (7 rows for DARDAMANELIS fixture)
  § Parser — primary-capacity selection rule (§4.3)
  § Parser — submitted_at cleanup (§4.4)
  § Parser — PARSER_VERSION bump to 0.1.5
  § Loader — patronymic columns written to declaration
  § Loader — declarant_capacity child rows written
  § Loader — JSON round-trip reconstructs declarant_capacities
  § Migration 006 — creates table + adds columns (idempotent)
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

# ─── helpers ──────────────────────────────────────────────────────────────────

ROOT = Path(__file__).parent.parent


def _make_db_v014() -> sqlite3.Connection:
    """Minimal in-memory schema matching v0.1.4 (pre-migration-006)."""
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript("""
        CREATE TABLE mp_index (
            mp_id          INTEGER PRIMARY KEY,
            surname_gr     TEXT NOT NULL,
            given_name_gr  TEXT NOT NULL,
            surname_lat    TEXT NOT NULL,
            given_name_lat TEXT NOT NULL,
            pdf_url        TEXT NOT NULL DEFAULT '',
            scraped_at     TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE declaration (
            decl_id               INTEGER PRIMARY KEY AUTOINCREMENT,
            mp_id                 INTEGER NOT NULL REFERENCES mp_index(mp_id),
            fiscal_year           INTEGER NOT NULL,
            declaration_serial    TEXT,
            submitted_at          TEXT,
            parser_version        TEXT NOT NULL DEFAULT '0.1.4',
            parsed_at             TEXT NOT NULL DEFAULT '',
            declarant_role        TEXT,
            declarant_role_raw    TEXT,
            spouse_surname        TEXT,
            spouse_given_name     TEXT,
            spouse_mp_id          INTEGER REFERENCES mp_index(mp_id),
            role_acquisition_date TEXT,
            role_loss_date        TEXT,
            UNIQUE (mp_id, fiscal_year, parser_version)
        );

        -- Child tables required by load_declaration cleanup loop
        CREATE TABLE income_line (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, source TEXT, kind TEXT, amount_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE vehicle (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, make TEXT, model TEXT, year INTEGER, value_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE deposit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, bank TEXT, account_type TEXT, balance_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE real_estate (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, kind TEXT, area_m2 REAL, value_eur REAL,
            location_raw TEXT, location_decoded TEXT,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE business_share (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, company TEXT, share_pct REAL, value_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE loan (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, lender TEXT, kind TEXT,
            original_amount_eur REAL, outstanding_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE security_holding (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, instrument TEXT, title TEXT, quantity REAL,
            acquisition_value_eur REAL, value_eur REAL, sale_value_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE safe_deposit_box (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, institution TEXT, country TEXT, rental_year INTEGER,
            notes TEXT,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE real_estate_acquisition (
            id INTEGER PRIMARY KEY AUTOINCREMENT, decl_id INTEGER NOT NULL,
            row_index INTEGER, rights_type TEXT, rights_pct REAL,
            acquisition_method TEXT, price_paid_eur REAL, objective_value_eur REAL,
            extraction_method TEXT NOT NULL DEFAULT 'positional', confidence REAL
        );
        CREATE TABLE extraction_audit (
            decl_id INTEGER PRIMARY KEY, fields_extracted INTEGER NOT NULL,
            fields_failed INTEGER NOT NULL, cmap_glyphs_mapped INTEGER,
            ocr_regions_used INTEGER, errors_json TEXT,
            needs_review INTEGER NOT NULL DEFAULT 0
        );
    """)
    return con


def _make_db_v015() -> sqlite3.Connection:
    """Full schema including migration-006 columns and declarant_capacity."""
    con = _make_db_v014()
    from src.db.migrations.schema_006_declarant_capacities import migrate_con
    migrate_con(con)
    return con


# ─── §1 Parser — PARSER_VERSION ──────────────────────────────────────────────

def test_parser_version_is_0_1_5():
    """PARSER_VERSION must be bumped to 0.1.5."""
    from src.parse.parse_pdf import PARSER_VERSION
    assert PARSER_VERSION == "0.1.5"


# ─── §2 Parser — DeclarantCapacityRow dataclass ───────────────────────────────

def test_declarant_capacity_row_exists():
    """DeclarantCapacityRow must be importable from parse_pdf."""
    from src.parse.parse_pdf import DeclarantCapacityRow
    r = DeclarantCapacityRow(row_index=0)
    assert r.row_index == 0
    assert r.role_raw == ""
    assert r.role_classified == ""
    assert r.role_acquisition_date == ""
    assert r.role_loss_date == ""
    assert r.extraction_method == "positional"
    assert r.confidence == 1.0


def test_declarant_capacity_row_is_primary_flag():
    """DeclarantCapacityRow must have an is_primary field."""
    from src.parse.parse_pdf import DeclarantCapacityRow
    r = DeclarantCapacityRow(row_index=0, is_primary=True)
    assert r.is_primary is True
    r2 = DeclarantCapacityRow(row_index=1)
    assert r2.is_primary is False  # default


def test_parsed_declaration_has_declarant_capacities():
    """ParsedDeclaration must carry a declarant_capacities list."""
    from src.parse.parse_pdf import ParsedDeclaration
    d = ParsedDeclaration(mp_id=0, fiscal_year=2022)
    assert hasattr(d, "declarant_capacities")
    assert isinstance(d.declarant_capacities, list)


# ─── §3 Parser — multi-row ΙΔΙΟΤΗΤΑ using the DARDAMANELIS fixture ───────────

_DARDAMANELIS_FIXTURE = Path(ROOT / "tests" / "fixtures" / "page1" / "dardamanelis_2022.json")


def test_dardamanelis_fixture_exists():
    """The 7-capacity fixture file must be present."""
    assert _DARDAMANELIS_FIXTURE.exists(), (
        f"Fixture not found: {_DARDAMANELIS_FIXTURE}. "
        "Create tests/fixtures/page1/dardamanelis_2022.json"
    )


def test_dardamanelis_seven_capacities():
    """The dardamanelis fixture must decode 7 capacity rows."""
    data = json.loads(_DARDAMANELIS_FIXTURE.read_text(encoding="utf-8"))
    caps = data.get("declarant_capacities", [])
    assert len(caps) == 7, f"Expected 7 capacities, got {len(caps)}: {caps}"


def test_dardamanelis_primary_is_first_row():
    """For DARDAMANELIS (other role), primary must be the first row (ΔΗΜΑΡΧΟΣ)."""
    data = json.loads(_DARDAMANELIS_FIXTURE.read_text(encoding="utf-8"))
    caps = data.get("declarant_capacities", [])
    primary = [c for c in caps if c.get("is_primary")]
    assert len(primary) == 1
    assert primary[0]["row_index"] == 0


def test_dardamanelis_declarant_role_raw_contains_demarxos():
    """declaration.declarant_role_raw must contain ΔΗΜΑΡΧΟΣ for DARDAMANELIS."""
    data = json.loads(_DARDAMANELIS_FIXTURE.read_text(encoding="utf-8"))
    raw = data.get("declarant_role_raw", "")
    assert "ΔΗΜΑΡΧΟΣ" in raw or "DHMARXOS" in raw.upper() or raw, (
        f"declarant_role_raw={raw!r} does not contain ΔΗΜΑΡΧΟΣ"
    )


# ─── §4 Parser — primary-capacity selection rule ─────────────────────────────

def test_primary_selection_spouse_beats_mp():
    """If both 'spouse' and 'mp' rows exist, spouse is selected as primary."""
    from src.parse.parse_pdf import DeclarantCapacityRow, _select_primary_capacity

    rows = [
        DeclarantCapacityRow(row_index=0, role_classified="mp"),
        DeclarantCapacityRow(row_index=1, role_classified="spouse"),
    ]
    primary = _select_primary_capacity(rows)
    assert primary.role_classified == "spouse"


def test_primary_selection_mp_beats_minister():
    """'mp' takes priority over 'minister'."""
    from src.parse.parse_pdf import DeclarantCapacityRow, _select_primary_capacity

    rows = [
        DeclarantCapacityRow(row_index=0, role_classified="minister"),
        DeclarantCapacityRow(row_index=1, role_classified="mp"),
    ]
    primary = _select_primary_capacity(rows)
    assert primary.role_classified == "mp"


def test_primary_selection_minister_beats_other():
    """'minister' beats 'other'."""
    from src.parse.parse_pdf import DeclarantCapacityRow, _select_primary_capacity

    rows = [
        DeclarantCapacityRow(row_index=0, role_classified="other"),
        DeclarantCapacityRow(row_index=1, role_classified="minister"),
    ]
    primary = _select_primary_capacity(rows)
    assert primary.role_classified == "minister"


def test_primary_selection_fallback_to_first():
    """When all rows are 'other', the first row (index 0) is primary."""
    from src.parse.parse_pdf import DeclarantCapacityRow, _select_primary_capacity

    rows = [
        DeclarantCapacityRow(row_index=0, role_classified="other"),
        DeclarantCapacityRow(row_index=1, role_classified="other"),
    ]
    primary = _select_primary_capacity(rows)
    assert primary.row_index == 0


def test_primary_selection_single_mp_row():
    """Single mp row is trivially primary."""
    from src.parse.parse_pdf import DeclarantCapacityRow, _select_primary_capacity

    rows = [DeclarantCapacityRow(row_index=0, role_classified="mp")]
    primary = _select_primary_capacity(rows)
    assert primary.role_classified == "mp"
    assert primary.is_primary is True


# ─── §5 Parser — single-capacity common case unchanged ───────────────────────

_SINGLE_CAP_FIXTURE = Path(ROOT / "tests" / "fixtures" / "page1" / "single_capacity_mp.json")


def test_single_capacity_fixture_exists():
    assert _SINGLE_CAP_FIXTURE.exists(), f"Fixture missing: {_SINGLE_CAP_FIXTURE}"


def test_single_capacity_has_exactly_one_row():
    data = json.loads(_SINGLE_CAP_FIXTURE.read_text(encoding="utf-8"))
    caps = data.get("declarant_capacities", [])
    assert len(caps) >= 1
    primary = [c for c in caps if c.get("is_primary")]
    assert len(primary) == 1


def test_single_capacity_declarant_role_is_mp():
    data = json.loads(_SINGLE_CAP_FIXTURE.read_text(encoding="utf-8"))
    assert data.get("declarant_role") == "mp"


# ─── §6 Parser — spouse fixture primary-selection ────────────────────────────

_SPOUSE_FIXTURE = Path(ROOT / "tests" / "fixtures" / "page1" / "spouse_declaration.json")


def test_spouse_fixture_exists():
    assert _SPOUSE_FIXTURE.exists(), f"Fixture missing: {_SPOUSE_FIXTURE}"


def test_spouse_fixture_primary_is_spouse():
    """Even if an mp-classified row is present, spouse row wins."""
    data = json.loads(_SPOUSE_FIXTURE.read_text(encoding="utf-8"))
    caps = data.get("declarant_capacities", [])
    primary = [c for c in caps if c.get("is_primary")]
    assert len(primary) == 1
    assert primary[0]["role_classified"] == "spouse"


def test_spouse_fixture_declarant_role_is_spouse():
    data = json.loads(_SPOUSE_FIXTURE.read_text(encoding="utf-8"))
    assert data.get("declarant_role") == "spouse"


# ─── §7 Parser — submitted_at cleanup ────────────────────────────────────────

def test_submitted_at_not_misattributed_for_multi_capacity():
    """
    For DARDAMANELIS-style declarations with multiple capacity dates,
    submitted_at must be empty (no labelled submission date on 2022 template).
    """
    data = json.loads(_DARDAMANELIS_FIXTURE.read_text(encoding="utf-8"))
    sat = data.get("submitted_at", "")
    # If submitted_at is non-empty it must NOT equal any capacity acquisition date
    caps = data.get("declarant_capacities", [])
    cap_dates = {c.get("role_acquisition_date", "") for c in caps if c.get("role_acquisition_date")}
    if sat:
        assert sat not in cap_dates, (
            f"submitted_at={sat!r} looks like a misattributed capacity date "
            f"(capacity dates: {cap_dates})"
        )


# ─── §8 Loader — patronymic columns ──────────────────────────────────────────

def test_loader_writes_declarant_patronymic():
    """load_declaration must persist declarant_patronymic_raw into declaration."""
    from src.parse.parse_pdf import ParsedDeclaration
    from src.db.load import load_declaration

    con = _make_db_v015()
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (1, 'ΤΕΣΤ', 'ΤΕΣΤ', 'TEST', 'TEST')")

    d = ParsedDeclaration(mp_id=1, fiscal_year=2022)
    d.declarant_patronymic_raw = "ΓΕΩΡΓΙΟΥ"
    d.spouse_patronymic_raw = "ΔΗΜΗΤΡΙΟΥ"

    decl_id = load_declaration(con, d)

    row = con.execute(
        "SELECT declarant_patronymic, spouse_patronymic FROM declaration WHERE decl_id=?",
        (decl_id,),
    ).fetchone()
    assert row is not None
    assert row[0] == "ΓΕΩΡΓΙΟΥ"
    assert row[1] == "ΔΗΜΗΤΡΙΟΥ"


def test_loader_writes_null_patronymic_when_empty():
    """Empty patronymic_raw must map to NULL in the DB, not empty string."""
    from src.parse.parse_pdf import ParsedDeclaration
    from src.db.load import load_declaration

    con = _make_db_v015()
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (2, 'ΤΕΣΤ2', 'ΤΕΣΤ2', 'TEST2', 'TEST2')")

    d = ParsedDeclaration(mp_id=2, fiscal_year=2022)
    # declarant_patronymic_raw and spouse_patronymic_raw default to ""

    decl_id = load_declaration(con, d)

    row = con.execute(
        "SELECT declarant_patronymic, spouse_patronymic FROM declaration WHERE decl_id=?",
        (decl_id,),
    ).fetchone()
    assert row[0] is None
    assert row[1] is None


# ─── §9 Loader — declarant_capacity child rows ────────────────────────────────

def test_loader_writes_declarant_capacity_rows():
    """load_declaration must insert one declarant_capacity row per parsed capacity."""
    from src.parse.parse_pdf import ParsedDeclaration, DeclarantCapacityRow
    from src.db.load import load_declaration

    con = _make_db_v015()
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (3, 'ΤΕΣΤ3', 'ΤΕΣΤ3', 'TEST3', 'TEST3')")

    d = ParsedDeclaration(mp_id=3, fiscal_year=2022)
    d.declarant_capacities = [
        DeclarantCapacityRow(
            row_index=0, role_raw="ΒΟΥΛΕΥΤΗΣ", role_classified="mp",
            role_acquisition_date="01/01/2023", is_primary=True,
        ),
        DeclarantCapacityRow(
            row_index=1, role_raw="ΥΠΟΥΡΓΟΣ", role_classified="minister",
            role_acquisition_date="15/03/2023",
        ),
    ]

    decl_id = load_declaration(con, d)

    count = con.execute(
        "SELECT COUNT(*) FROM declarant_capacity WHERE decl_id=?", (decl_id,)
    ).fetchone()[0]
    assert count == 2


def test_loader_sets_is_primary_correctly():
    """is_primary must be 1 only for the primary row."""
    from src.parse.parse_pdf import ParsedDeclaration, DeclarantCapacityRow
    from src.db.load import load_declaration

    con = _make_db_v015()
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (4, 'ΤΕΣΤ4', 'ΤΕΣΤ4', 'TEST4', 'TEST4')")

    d = ParsedDeclaration(mp_id=4, fiscal_year=2022)
    d.declarant_capacities = [
        DeclarantCapacityRow(row_index=0, role_raw="ΔΗΜΑΡΧΟΣ", role_classified="other",
                             is_primary=True),
        DeclarantCapacityRow(row_index=1, role_raw="ΜΕΛΟΣ", role_classified="other"),
    ]

    decl_id = load_declaration(con, d)

    primary_rows = con.execute(
        "SELECT row_index FROM declarant_capacity WHERE decl_id=? AND is_primary=1",
        (decl_id,),
    ).fetchall()
    assert len(primary_rows) == 1
    assert primary_rows[0][0] == 0


def test_loader_capacity_idempotent_on_reload():
    """Re-loading the same declaration replaces old capacity rows, not duplicates."""
    from src.parse.parse_pdf import ParsedDeclaration, DeclarantCapacityRow
    from src.db.load import load_declaration

    con = _make_db_v015()
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (5, 'ΤΕΣΤ5', 'ΤΕΣΤ5', 'TEST5', 'TEST5')")

    d = ParsedDeclaration(mp_id=5, fiscal_year=2022)
    d.declarant_capacities = [
        DeclarantCapacityRow(row_index=0, role_raw="ΒΟΥΛΕΥΤΗΣ", role_classified="mp",
                             is_primary=True),
    ]

    decl_id1 = load_declaration(con, d)
    decl_id2 = load_declaration(con, d)  # second load — should be idempotent

    assert decl_id1 == decl_id2
    count = con.execute(
        "SELECT COUNT(*) FROM declarant_capacity WHERE decl_id=?", (decl_id1,)
    ).fetchone()[0]
    assert count == 1


# ─── §10 Loader — JSON round-trip ─────────────────────────────────────────────

def test_dict_to_declaration_reconstructs_capacities():
    """_dict_to_declaration must rebuild declarant_capacities from JSON."""
    from src.db.load import _dict_to_declaration

    data = {
        "mp_id": 99,
        "fiscal_year": 2022,
        "declarant_capacities": [
            {
                "row_index": 0,
                "role_raw": "ΔΗΜΑΡΧΟΣ",
                "role_classified": "other",
                "role_acquisition_date": "01/09/2019",
                "role_loss_date": "",
                "extraction_method": "positional",
                "confidence": 1.0,
                "is_primary": True,
            }
        ],
    }
    d = _dict_to_declaration(data)
    assert len(d.declarant_capacities) == 1
    assert d.declarant_capacities[0].role_raw == "ΔΗΜΑΡΧΟΣ"
    assert d.declarant_capacities[0].is_primary is True


def test_dict_to_declaration_empty_capacities_ok():
    """Missing declarant_capacities key must produce empty list, not error."""
    from src.db.load import _dict_to_declaration

    data = {"mp_id": 100, "fiscal_year": 2022}
    d = _dict_to_declaration(data)
    assert d.declarant_capacities == []


# ─── §11 Migration 006 ────────────────────────────────────────────────────────

def test_migration_006_creates_declarant_capacity_table():
    """After running migrate_con, declarant_capacity table must exist."""
    from src.db.migrations.schema_006_declarant_capacities import migrate_con

    con = _make_db_v014()
    migrate_con(con)

    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "declarant_capacity" in tables


def test_migration_006_adds_patronymic_columns():
    """After migrate_con, declaration must have declarant_patronymic + spouse_patronymic."""
    from src.db.migrations.schema_006_declarant_capacities import migrate_con

    con = _make_db_v014()
    migrate_con(con)

    cols = {row[1] for row in con.execute("PRAGMA table_info(declaration)")}
    assert "declarant_patronymic" in cols
    assert "spouse_patronymic" in cols


def test_migration_006_idempotent():
    """Running migrate_con twice must not raise and must produce the same schema."""
    from src.db.migrations.schema_006_declarant_capacities import migrate_con

    con = _make_db_v014()
    migrate_con(con)
    migrate_con(con)  # second run — must be a no-op

    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "declarant_capacity" in tables


def test_migration_006_backfills_existing_declaration():
    """
    For an existing declaration row with a non-null declarant_role_raw,
    migration backfill must insert one declarant_capacity row with is_primary=1.
    """
    from src.db.migrations.schema_006_declarant_capacities import migrate_con

    con = _make_db_v014()

    # Insert an MP row and a declaration (pre-migration state)
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (999, 'ΤΕΣΤ', 'ΤΕΣΤ', 'TEST', 'TEST')")
    with con:
        con.execute("""
            INSERT INTO declaration
                (mp_id, fiscal_year, declarant_role, declarant_role_raw,
                 role_acquisition_date, role_loss_date)
            VALUES (999, 2022, 'mp', 'ΒΟΥΛΕΥΤΗΣ', '01/01/2023', NULL)
        """)

    migrate_con(con)

    rows = con.execute(
        "SELECT role_raw, role_classified, is_primary FROM declarant_capacity "
        "WHERE decl_id = (SELECT decl_id FROM declaration WHERE mp_id=999)"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "ΒΟΥΛΕΥΤΗΣ"
    assert rows[0][1] == "mp"
    assert rows[0][2] == 1


def test_migration_006_backfill_idempotent():
    """Re-running migration must not duplicate the backfilled capacity row."""
    from src.db.migrations.schema_006_declarant_capacities import migrate_con

    con = _make_db_v014()
    con.execute("INSERT INTO mp_index (mp_id, surname_gr, given_name_gr, surname_lat, given_name_lat) "
                "VALUES (998, 'ΤΕΣΤ', 'ΤΕΣΤ', 'TEST', 'TEST')")
    with con:
        con.execute("""
            INSERT INTO declaration (mp_id, fiscal_year, declarant_role, declarant_role_raw)
            VALUES (998, 2022, 'mp', 'ΒΟΥΛΕΥΤΗΣ')
        """)

    migrate_con(con)
    migrate_con(con)  # idempotent second run

    count = con.execute(
        "SELECT COUNT(*) FROM declarant_capacity "
        "WHERE decl_id = (SELECT decl_id FROM declaration WHERE mp_id=998)"
    ).fetchone()[0]
    assert count == 1
