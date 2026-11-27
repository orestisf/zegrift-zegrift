# Loader widening: plumb dropped fields through `load.py`

Status: draft, written 2026-05-18. Targets parser v0.1.6 and migration
`schema_007_loader_widening`. Implements PR 2 of the post-audit work
(PR 1 was [page1-capture-spec.md](page1-capture-spec.md)).

## 1. Motivation

`src/parse/parse_pdf.py` extracts many fields per row that
`src/db/load.py` then discards because it doesn't include them in its
`INSERT` statements. The schema has columns waiting for most of them —
they're simply unbound. Concrete losses, audited 2026-05-18:

| Table / row | Field on dataclass | Schema column | Status |
|---|---|---|---|
| every child | `*_owner_type_raw` (ΥΠΟΧΡΕΟΣ / ΣΥΖΥΓΟΣ) | `partner` (0/1) | **never set** |
| `loan` | `LoanDetailRow.start_date` / `.end_date` | `start_date` / `end_date` | dropped |
| `loan` | `LoanAssetsRow.start_year` / `.end_year` | `start_date` / `end_date` | dropped |
| `vehicle` | `VehicleRow.ownership_pct` | `ownership_pct` | dropped |
| `vehicle` | `VehicleRow.first_reg_year` | — | dropped (no column yet) |
| `deposit` | `DepositRow.count` (beneficiaries) | `beneficiaries` | dropped |
| `deposit` | `DepositRow.notes_raw` | — | dropped (no column yet) |
| `business_share` | `BusinessShareRow.participation_type_raw` | `participation_type` | dropped |
| `business_share` | `BusinessShareRow.start_year` | `start_year` | dropped |
| `income_line` | `IncomeRow.notes_raw` | — | dropped (no column yet) |

Why this matters:

- **Spouse-vs-obligor wealth breakdowns are not currently computable.**
  Every child table carries a `partner` int that's documented as
  `0=obligor, 1=spouse`, and the parser captures the underlying
  ΥΠΟΧΡΕΟΣ/ΣΥΖΥΓΟΣ flag in the `owner_type_raw` field — but `load.py`
  never converts that flag to `partner`. The column is therefore
  uniformly `0` across the whole DB, silently misattributing every
  spouse-owned asset to the obligor.
- **Loan tenure analysis is impossible.** `loan.start_date` and
  `loan.end_date` are always NULL even though the dates are present in
  the parsed JSON.
- The remaining fields are individually small but cumulatively the
  difference between "we extracted what the PDF says" and "we wrote
  down a third of what we extracted".

## 2. Scope

In scope:

- Add a `partner: int` field to every dataclass that has an
  `owner_type_raw` (or equivalent) on it, computed by the parser from
  the decoded text.
- Wire all currently-dropped fields through `load.py`.
- Three new columns on existing tables: `vehicle.first_reg_year`,
  `deposit.notes`, `income_line.notes` (all nullable TEXT/INTEGER).
- Migration `schema_007_loader_widening` (idempotent ALTERs).
- Bump `PARSER_VERSION` to `0.1.6`.

Out of scope:

- Reading new columns that the parser doesn't currently extract from
  the template (e.g. business-share `initial_capital`, securities
  state/currency). Those need parser work and a separate PR.
- Splitting the `loan` table into `loan_assets` / `loan_detail`. The
  current `row_index + 1000` collision-avoidance hack is ugly but
  works; structural cleanup is a later PR.
- The `region_ocr` fallback wiring. Listed as PR 4.

## 3. Owner-type → partner normalisation

This is the heart of PR 2 and the only piece that needs parser
changes. Today the per-row `owner_type_raw` is the **garbled** Greek
text (raw glyph indices from pdfplumber) — load.py can't classify it
because cmap context lives in the parser.

### 3.1 Helper in `parse_pdf.py`

```python
# Spouse markers: ΣΥΖΥΓΟΣ (legal spouse), ΣΣΣ (Σύμφωνο Συμβίωσης =
# cohabitation partner). Anything else (ΥΠΟΧΡΕΟΣ, blank, garbled) → 0.
_SPOUSE_PARTNER_KEYWORDS = ("ΣΥΖΥΓ", "ΣΣΣ")


def _classify_partner(owner_type_raw: str, cmap: dict[int, str]) -> int:
    """Return 1 if the owner-type cell decodes to a spouse marker, else 0.

    The decision falls back to 0 when:
      - the cell is empty,
      - cmap is unavailable (we can't classify garbled bytes safely),
      - the decoded text matches neither obligor nor spouse keywords.

    0 is the conservative default — it attributes the row to the
    obligor, matching the pre-PR behaviour for everything that's
    currently parseable.
    """
    if not owner_type_raw or not cmap:
        return 0
    decoded, _ = decode_text(owner_type_raw, cmap)
    if not decoded:
        return 0
    norm = _strip_accents(decoded).upper()
    return 1 if any(kw in norm for kw in _SPOUSE_PARTNER_KEYWORDS) else 0
```

### 3.2 Per-dataclass changes

Each of these gains a `partner: int = 0` field, set by the parser
from `_classify_partner(row.owner_type_raw, cmap)`:

- `RealEstateRow` — uses `owner_type_raw` (col 1).
- `VehicleRow` — uses `owner_type_raw` (col 1, currently parsed into
  `VEHICLE_COLS["owner_type_raw"]` but **not stored on the dataclass**;
  add an `owner_type_raw: str = ""` field too).
- `DepositRow` — `DEPOSIT_COLS` has `row_type_raw` at col 0; the actual
  ΥΠΟΧΡΕΟΣ/ΣΥΖΥΓΟΣ flag for deposits is on `row_type_raw`. Confirm
  empirically on a fixture and use whichever column carries the marker.
- `BusinessShareRow` — uses `owner_type_raw` (col 0 in
  `BUSINESS_SHARE_COLS`, not currently stored on the dataclass; add it).
- `SecurityHoldingRow` — already has `owner_type_raw`.
- `LoanAssetsRow` — `LOANS_ASSETS_COLS["owner_type_raw"]` (col 1, not
  on dataclass today; add it).
- `LoanDetailRow` — no owner-type column on the template; leave
  `partner = 0` (these are debt rows the obligor signed for; spouse
  loans are filed under the spouse's own declaration).
- `SafeDepositBoxRow` — uses `owner_raw` (col 0).
- `IncomeRow` — `INCOME_COLS["row_type_raw"]` carries the marker.
- `RealEstateRightsRow` — needs investigation; the 19-col template
  doesn't have an obvious owner-type column (the rights table is
  acquirer-centric). Default to 0 until a fixture demonstrates otherwise.

### 3.3 Empirical confirmation needed

Before merging, the implementing agent should:

1. Pick three fixture PDFs where the MP and spouse both own assets
   (recent ones with `spouse_surname` set are easy candidates).
2. Run the parser with this PR's changes.
3. Eyeball the resulting JSON: every row should have `partner ∈ {0, 1}`
   and the spouse rows should match what's printed on the PDF.

Document the chosen `owner_type_raw` column for each section in the
template module's docstring.

## 4. Schema changes

### 4.1 New columns

```sql
ALTER TABLE vehicle      ADD COLUMN first_reg_year INTEGER;
ALTER TABLE deposit      ADD COLUMN notes          TEXT;
ALTER TABLE income_line  ADD COLUMN notes          TEXT;
```

All nullable; populated only when the parser captured a value.

### 4.2 Migration `schema_007_loader_widening.py`

Behaviour:

1. For each ALTER, guard with `PRAGMA table_info(<table>)` and skip if
   the column already exists (same pattern as
   `schema_003_declarant_role` and `schema_006_declarant_capacities`).
2. **No backfill.** Existing rows have lost the source data — they keep
   NULLs. The data appears for v0.1.6 declarations after re-parse.
3. Idempotent: re-running is a no-op.

CLI: `python -m src.db.migrations.schema_007_loader_widening --db data/db/zegrift.sqlite`.

## 5. Loader changes (`src/db/load.py`)

For every section, widen the INSERT to include the dropped columns.
Concrete diffs:

### 5.1 `income_line`

```sql
INSERT INTO income_line
    (decl_id, row_index, source, kind, amount_eur, notes,
     partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?)
```

Bind `r.notes_raw or None` and `r.partner`.

### 5.2 `vehicle`

```sql
INSERT INTO vehicle
    (decl_id, row_index, make, model, year, value_eur,
     ownership_pct, first_reg_year,
     partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?,?,?)
```

Bind `r.ownership_pct`, `r.first_reg_year`, `r.partner`.

### 5.3 `deposit`

```sql
INSERT INTO deposit
    (decl_id, row_index, bank, account_type, balance_eur,
     beneficiaries, notes,
     partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?,?)
```

Bind `r.count`, `r.notes_raw or None`, `r.partner`.

### 5.4 `business_share`

```sql
INSERT INTO business_share
    (decl_id, row_index, company, share_pct, value_eur,
     participation_type, start_year,
     partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?,?)
```

Bind `r.participation_type_raw or None`, `r.start_year`, `r.partner`.

Note: `participation_type_raw` is the garbled text. Once cmap-decoded
it should read "ΑΤΟΜΙΚΗ ΕΠΙΧΕΙΡΗΣΗ", "Ι.Κ.Ε.", "Α.Ε.", etc. For PR 2 we
store the raw bytes through as-is — a future PR can add a
`participation_type_decoded` field and use it preferentially. The
column accepts NULL so no functional regression.

### 5.5 `loan` (both branches)

For `loans_assets`:

```sql
INSERT INTO loan
    (decl_id, row_index, lender, kind, original_amount_eur,
     outstanding_eur, start_date, end_date,
     partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?,?,?)
```

Bind `start_date = str(r.start_year) if r.start_year else None`,
`end_date = str(r.end_year) if r.end_year else None`, `partner`.

For `loans_detail`:

Same shape, bind `r.start_date or None` and `r.end_date or None`
(already in `dd/mm/yyyy` form — the schema uses TEXT so we don't need
to reformat to ISO; downstream queries that care can parse).

### 5.6 `security_holding`

```sql
INSERT INTO security_holding
    (decl_id, row_index, instrument, title, quantity,
     acquisition_value_eur, value_eur, sale_value_eur,
     partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?,?,?)
```

Bind `r.partner`.

### 5.7 `safe_deposit_box`

```sql
INSERT INTO safe_deposit_box
    (decl_id, row_index, institution, country, rental_year,
     notes, partner, extraction_method, confidence)
VALUES (?,?,?,?,?,?,?,?,?)
```

Bind `r.partner`.

### 5.8 `real_estate`

```sql
INSERT INTO real_estate
    (..., value_eur, partner, extraction_method, confidence)
VALUES (..., ?, ?, ?, ?)
```

Bind `r.partner`. (All other real-estate fields are already plumbed.)

### 5.9 `real_estate_acquisition`

```sql
INSERT INTO real_estate_acquisition
    (..., notes, partner, extraction_method, confidence)
VALUES (..., ?, ?, ?, ?)
```

Bind `r.partner` (default 0 if the rights-table doesn't carry the
flag — see §3.2 last bullet).

### 5.10 `_dict_to_declaration` round-trip

When `IncomeRow(**r)` etc. are reconstructed from JSON, they will now
also pick up the new `partner` field automatically (it's keyword-only
with a default), so no change is strictly required there. Verify with
a parsed-JSON from v0.1.5 — the load path should remain backward
compatible thanks to the dataclass defaults.

## 6. Parser changes (`src/parse/parse_pdf.py`)

Minimal, by section:

- Add `_classify_partner` helper as in §3.1.
- For each `_parse_<section>` function, after building the row, set
  `r.partner = _classify_partner(<owner_type_raw>, cmap)` using the
  section-appropriate column.
- For dataclasses missing an `owner_type_raw` field today
  (`VehicleRow`, `BusinessShareRow`, `LoanAssetsRow`), add the field
  and parse it from the corresponding `*_COLS["owner_type_raw"]`.
- Bump `PARSER_VERSION = "0.1.6"`.
- Add a single integration note in the module docstring: "From
  v0.1.6 every row carries `partner ∈ {0, 1}`; the value is derived
  from each section's owner-type column via `_classify_partner`."

No new section parsers, no template changes.

## 7. Documentation updates

`docs/data-model.md`:

- The "Itemized child tables" preamble already says
  `partner` is 0 or 1. Add a one-line clarification: "Populated from
  the section's ΥΠΟΧΡΕΟΣ/ΣΥΖΥΓΟΣ column starting at parser v0.1.6;
  earlier versions left it 0."
- Add the three new columns (`vehicle.first_reg_year`,
  `deposit.notes`, `income_line.notes`) to their respective tables.
- Bump the source-merge `parser_version` row to `0.1.6`.

`docs/README.md`: bump parser version in the source-merge table.

## 8. Test plan

Fixture-based — assuming PR 1 lands first, the
`tests/fixtures/parsed/` infrastructure exists. Otherwise this PR
should add it from scratch (see PR 3 in the audit).

Add or extend:

- **Spouse-partner fixture.** Pick an MP whose spouse owns at least
  one property and one vehicle (cross-reference the page-1 spouse
  box). Golden JSON asserts `partner=1` on those rows and `partner=0`
  on the MP's own rows.
- **Loan-date fixture.** Pick an MP with a `loans_detail` mortgage
  row. Golden JSON asserts `start_date` and `end_date` are populated.
- **Vehicle ownership-pct fixture.** Pick an MP with a vehicle owned
  at, say, 50% (joint registration). Asserts `ownership_pct=50.0`.
- **Load round-trip.** Parse a fixture → load into a `tempfile`
  sqlite (with `schema.sql` + all migrations applied) → SELECT the
  child rows → assert the new columns are non-NULL where expected.

Migration tests (`tests/db/test_schema_007.py`):

- Fresh DB → run schema_007 → all three columns exist.
- Run schema_007 twice → second run is a no-op (no error, no schema
  change observed).
- Run against a DB that already has the new columns under a
  hand-applied schema → no error.

`_classify_partner` unit tests:

- `_classify_partner("ΣΥΖΥΓΟΣ", cmap_identity) == 1`
- `_classify_partner("ΣΣΣ ΥΠΟΧΡΕΟΥ", cmap_identity) == 1`
- `_classify_partner("ΥΠΟΧΡΕΟΣ", cmap_identity) == 0`
- `_classify_partner("", {}) == 0`
- `_classify_partner("garbled-bytes", {}) == 0` (no cmap = no decision)
- `_classify_partner("σύζυγος", cmap_identity) == 1` (lowercase + accents)

Use a synthetic identity cmap (Greek char → same Greek char) for the
unit tests so the helper can be exercised without a real PDF.

## 9. Operational rollout

1. Land schema_007 migration + parser bump + loader changes together
   (single PR — they're coupled by the new column writes).
2. Run `python -m src.db.migrations.schema_007_loader_widening`
   against the production SQLite. Adds three columns; existing rows
   stay NULL for them.
3. Re-parse the full corpus at v0.1.6 (`for f in
   data/pdfs/*/*.pdf; do python -m src.parse.parse_pdf "$f" --out
   data/parsed/...; done`). The `parser_version` bump means v0.1.5
   rows survive untouched alongside the new v0.1.6 rows.
4. Spot-check: pick 5 households (MP + spouse both with declarations)
   and run a sanity query:
   ```sql
   SELECT d.declarant_role, re.partner, COUNT(*)
   FROM real_estate re
   JOIN declaration d ON d.decl_id = re.decl_id
   WHERE d.parser_version = '0.1.6'
     AND d.mp_id IN (<the 5 mp_ids>)
   GROUP BY 1, 2;
   ```
   Expected: MP declarations should have `partner=0` rows (MP-owned)
   and some `partner=1` rows (spouse-owned), and vice-versa on the
   spouse declarations.
5. Once happy, drop the older `parser_version` rows from
   `declaration` (and cascade to child tables) with a one-shot SQL
   script — *not* automated by the migration.

## 10. Open questions

- **Should `partner=1` on a `declarant_role='spouse'` declaration mean
  "this row belongs to the MP (the household's other half)"?** That
  would make the cross-declaration union symmetric and let
  `SELECT * WHERE partner=0` always return rows owned by the
  declaration's filer. The PDF semantics match this: in a spouse-filed
  declaration, ΥΠΟΧΡΕΟΣ refers to the spouse (the filer) and ΣΥΖΥΓΟΣ
  refers to the MP. **Recommendation: yes — the convention is
  filer-relative, not MP-relative.** Document this in
  data-model.md when this PR lands.
- **What about Vouliwatch rows?** Vouliwatch's API exposes obligor-side
  data only; `partner=0` for every Vouliwatch row is correct by
  construction. No change needed.
- **`participation_type_raw` is still garbled** in the DB. Acceptable
  for PR 2; a follow-up should decode it like the other Greek text
  fields and add a `participation_type_decoded` column. Tracked as a
  separate item under "Template fields the parser doesn't read" in the
  audit.
- **`loans_assets` start/end stored as years vs `loans_detail`
  storing full dates** — the `loan.start_date` column will contain a
  mix of `"2017"` and `"01/03/2017"`. A query-side parser can handle
  this, but downstream code should be aware. The alternative
  (back-format the year as `01/01/YYYY`) loses information that the
  source PDF didn't have, which is worse.
