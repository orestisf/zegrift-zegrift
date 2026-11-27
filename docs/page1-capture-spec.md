# Page-1 capture: spec for multi-capacity & patronymic support

Status: **implemented** 2026-05-18. Targets parser v0.1.5 and migration
`schema_006_declarant_capacities` (see deviation note in §10).

## 1. Motivation

The current parser/schema model page-1 identity correctly for the common case
(MP filing for themselves, single ΙΔΙΟΤΗΤΑ row, no patronymic needed), but
drops data for several legitimate variants observed in the 2022–2025 corpus.

A concrete witness:
`data/pdfs/2022/2414856_DARDAMANELIS_IOANNIS.pdf` (Mayor of Mytilene).
Page-1 `tables[2]` (the ΙΔΙΟΤΗΤΕΣ block) contains **seven** rows:

| # | ΙΔΙΟΤΗΤΑ | ΑΠΟΚΤΗΣΗΣ | ΑΠΩΛΕΙΑΣ |
|---|---|---|---|
| 1 | ΑΙΡΕΤΟΙ – ΤΟΠΙΚΗ ΑΥΤΟΔΙΟΙΚΗΣΗ \ ΔΗΜΑΡΧΟΣ | 01/09/2019 | — |
| 2 | ΑΙΡΕΤΟΙ – ΤΟΠΙΚΗ ΑΥΤΟΔΙΟΙΚΗΣΗ \ ΕΠΙΤΡΟΠΗ ΔΗΜΟΥ \ ΜΕΛΟΣ | 06/09/2014 | — |
| 3 | ΑΙΡΕΤΟΙ – ΤΟΠΙΚΗ ΑΥΤΟΔΙΟΙΚΗΣΗ \ ΔΗΜΟΤΙΚΟ ΣΥΜΒΟΥΛΙΟ \ ΜΕΛΟΣ | 06/09/2014 | — |
| 4 | ΑΙΡΕΤΟΙ – Δ.Σ. ΔΗΜΟΤΙΚΟΥ Ν.Π.Δ.Δ., ΔΙΑΔΗΜΟΤΙΚΟΥ ΣΥΝΔΕΣΜΟΥ | 06/11/2019 | — |
| 5 | ΜΕΛΗ ΔΙΟΙΚΗΣΗΣ \ Ν.Π.Ι.Δ. \ ΕΚΤΕΛΕΣΤΙΚΟ ΜΕΛΟΣ | 23/10/2019 | — |
| 6 | ΕΠΙΤΡΟΠΕΣ ΔΙΑΓΩΝΙΣΜΩΝ ΠΟΥ ΣΧΕΤΙΖΟΝΤΑΙ ΜΕ ΤΟ ΚΡΑΤΟΣ ΚΑΙ ΥΠΕΡΒΑΙΝΟΥΝ ΤΙΣ 150.000 € | 08/08/2019 | — |
| 7 | ΕΛΕΓΚΤΕΣ ΔΟΜΗΣΗΣ \ ΕΛΕΓΚΤΗΣ ΔΟΜΗΣΗΣ | 01/01/2021 | — |

The parser (`src/parse/parse_pdf.py` `_parse_header`, ~lines 397-416) reads only
`tables[2][2]` — i.e. one data row. Rows 3-8 are silently dropped, so we lose
6 of the 7 capacities and their acquisition dates.

Other gaps surfaced by the same audit:

- **Patronymic not persisted.** `ParsedDeclaration.declarant_patronymic_raw`
  and `.spouse_patronymic_raw` exist on the dataclass and are written into the
  JSON dumps, but there is no DB column and `src/db/load.py` does not insert
  them. Patronymic is the standard Greek disambiguator (two
  ΙΩΑΝΝΑ ΧΑΤΖΗΚΥΡΙΑΚΟΥ are distinguished by τοῦ Γεωργίου vs τοῦ Δημητρίου);
  losing it weakens spouse-MP resolution and any future cross-source identity
  matching.
- **`submitted_at` heuristic is fragile.** Lines 421-442 of `parse_pdf.py`
  scan every cell on page 1 for a `dd/mm/yyyy` pattern and accept the first
  date that isn't equal to the captured `role_acquisition_date` or
  `role_loss_date`. For DARDAMANELIS, after capturing 01/09/2019 the next
  match is 06/09/2014 — the *second* capacity's acquisition date — which gets
  silently mis-recorded as a submission date. Page 1 of this template does
  not actually print a labelled submission date.
- **Doc drift.** `docs/data-model.md:77-78` still lists
  `obligation_period_from` / `obligation_period_to`. Those columns were
  renamed in v0.1.4 (`role_acquisition_date` / `role_loss_date`); the doc
  needs catching up.

## 2. Scope

In scope:

- A new `declarant_capacity` child table (1:N from `declaration`).
- Parser: emit every row from `tables[2]`, not just `tables[2][2]`.
- Loader: write all capacities; populate the existing `declaration.declarant_role*`
  / `role_acquisition_date` / `role_loss_date` columns from the **primary**
  capacity (selection rule below) so existing queries keep working.
- New columns `declarant_patronymic` and `spouse_patronymic` on
  `declaration`, populated by the loader.
- `submitted_at` extraction: stop heuristically grabbing date-shaped strings;
  return `NULL` when no labelled submission date is present.
- Migration `schema_005_declarant_capacities` (idempotent).
- Update `docs/data-model.md` and `docs/SPOUSE_MP_TEST.md` references.

Out of scope:

- Re-parsing or re-loading the full corpus (operational; runs after merge).
- Any change to the spouse-MP resolver (`src/link/spouse_mp.py`) — patronymic
  could be used as a tiebreaker later, but that's a follow-up.
- Vouliwatch ingest changes (Vouliwatch has no equivalent multi-capacity
  concept — declarations are always `mp` / single-role).

## 3. Schema changes

### 3.1 New table `declarant_capacity`

```sql
CREATE TABLE IF NOT EXISTS declarant_capacity (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    decl_id                  INTEGER NOT NULL REFERENCES declaration(decl_id),
    row_index                INTEGER NOT NULL,           -- 0-based position in tables[2]
    role_raw                 TEXT NOT NULL,              -- decoded Greek text (or garbled bytes if cmap unavailable)
    role_classified          TEXT,                       -- 'mp'|'minister'|'spouse'|'other'|NULL
    role_acquisition_date    TEXT,                       -- dd/mm/yyyy
    role_loss_date           TEXT,                       -- dd/mm/yyyy or NULL if still serving
    is_primary               INTEGER NOT NULL DEFAULT 0, -- 1 for the row mirrored onto declaration.declarant_role
    extraction_method        TEXT NOT NULL,              -- positional|cmap_decoded|region_ocr|failed
    confidence               REAL,
    UNIQUE (decl_id, row_index)
);

CREATE INDEX IF NOT EXISTS idx_declarant_capacity_decl
    ON declarant_capacity(decl_id);
CREATE INDEX IF NOT EXISTS idx_declarant_capacity_role
    ON declarant_capacity(role_classified);
```

Rationale for keeping the existing `declaration.declarant_role*` columns:

- They are used by ~every query in `docs/data-model.md`, the spouse-MP
  resolver, and the Vouliwatch parity logic.
- The MP / spouse cases will always be a single capacity, so the denormalised
  column is the right shape there.
- For multi-capacity declarations (mayors etc.) the denormalised column
  holds the *primary* capacity (see §4.3); callers that need the full list
  join `declarant_capacity`.

### 3.2 New columns on `declaration`

```sql
ALTER TABLE declaration ADD COLUMN declarant_patronymic TEXT;
ALTER TABLE declaration ADD COLUMN spouse_patronymic    TEXT;
```

Both nullable; populated from the existing `*_patronymic_raw` JSON fields.

### 3.3 Migration `src/db/migrations/schema_005_declarant_capacities.py`

Behaviour:

1. Create `declarant_capacity` if missing.
2. Add `declarant_patronymic` / `spouse_patronymic` to `declaration` if
   missing (guard with `PRAGMA table_info`, same pattern as
   `schema_003_declarant_role`).
3. **Backfill** `declarant_capacity` from existing rows: for each existing
   `declaration` with a non-null `declarant_role_raw`, insert one row with
   `row_index=0`, `is_primary=1`, copying `declarant_role_raw` →
   `role_raw`, `declarant_role` → `role_classified`, and the two role-date
   columns. This means queries against `declarant_capacity` work even
   before the corpus is re-parsed; rows 1..N for multi-capacity declarations
   appear after re-parse.
4. Idempotent: re-running is a no-op (each ALTER guarded; the backfill is
   skipped if `declarant_capacity` already has rows for that `decl_id`).

CLI: `python -m src.db.migrations.schema_005_declarant_capacities --db data/db/zegrift.sqlite`.

## 4. Parser changes (`src/parse/parse_pdf.py`)

### 4.1 New dataclass

```python
@dataclass
class DeclarantCapacityRow:
    row_index: int
    role_raw: str = ""              # decoded text (or garbled if no cmap)
    role_classified: str = ""       # 'mp'|'minister'|'spouse'|'other'|''
    role_acquisition_date: str = "" # dd/mm/yyyy
    role_loss_date: str = ""        # dd/mm/yyyy or ''
    extraction_method: str = "positional"
    confidence: float = 1.0
```

Append `declarant_capacities: list[DeclarantCapacityRow]` to
`ParsedDeclaration`. Bump `PARSER_VERSION` to `"0.1.5"`.

### 4.2 `_parse_header` rewrite (the ΙΔΙΟΤΗΤΑ block)

Currently lines 397-416 read only `t2[2]`. Replace with:

- `t2[0]` is the section title (`"Ιδιότητες με τις οποίες υποβάλλεται…"`).
- `t2[1]` is the column-header row.
- Iterate `for row_index, row in enumerate(t2[2:])` and build one
  `DeclarantCapacityRow` per row that has *any* non-empty cell.
- For each row: decode col 0, classify with `_classify_role`, regex-extract
  `dd/mm/yyyy` from col 1 and col 2.
- Skip empty / whitespace-only rows (some templates pad to a fixed row count).

After the loop:

- Pick the **primary** capacity (see §4.3) and copy its fields to the
  existing `result.declarant_role*` / `role_acquisition_date` /
  `role_loss_date` attributes so the rest of the pipeline is unchanged.
- Mark the primary row with a flag in the dataclass (e.g. `is_primary=True`)
  so the loader can persist it without recomputing.

### 4.3 Primary-capacity selection rule

Order, most specific first:

1. Any row classifying as `spouse` → that row.
2. Any row classifying as `mp` → that row.
3. Any row classifying as `minister` → that row.
4. Otherwise the first non-empty row (row_index 0).

Rationale:

- For a spouse declaration, the spouse role is always the one defining the
  whole declaration's identity even if other capacities are listed.
- For an MP, the `mp` row carries the parliamentary tenure dates that matter
  for downstream wealth queries; secondary boards/committees are noise for
  that purpose.
- For non-MP non-minister filers (mayors, board members) we fall back to
  the first row, which by convention on this template is the principal
  capacity (`ΔΗΜΑΡΧΟΣ` for DARDAMANELIS).

### 4.4 `submitted_at` cleanup

Remove the "scan all cells for any date" fallback (`parse_pdf.py:421-442`).
Keep only the `page.extract_text()` regex pass scoped to text that follows
the literal label `ΗΜΕΡΟΜΗΝΙΑ ΥΠΟΒΟΛΗΣ` / `ΗΜΕΡΟΜΗΝΙΑ ΚΑΤΑΧΩΡΗΣΗΣ` if
present (it isn't on the 2022 template; later templates may print it on
the last page rather than the first — TBD when we audit 2024/2025 PDFs).
If nothing is found, leave `submitted_at` empty / NULL. Better a null than
a misattributed capacity date.

### 4.5 Patronymic — no parser change needed

Already parsed into `declarant_patronymic_raw` / `spouse_patronymic_raw`.
The only work is in the loader.

## 5. Loader changes (`src/db/load.py`)

### 5.1 `declaration` UPSERT

Extend the column list:

```sql
INSERT INTO declaration
    (mp_id, fiscal_year, declaration_serial, submitted_at,
     parser_version, parsed_at,
     declarant_role, declarant_role_raw,
     declarant_patronymic,
     spouse_surname, spouse_given_name, spouse_patronymic,
     role_acquisition_date, role_loss_date)
...
ON CONFLICT(mp_id, fiscal_year, parser_version) DO UPDATE SET
    ...
    declarant_patronymic   = excluded.declarant_patronymic,
    spouse_patronymic      = excluded.spouse_patronymic,
    ...
```

Bind from `d.declarant_patronymic_raw or None` and `d.spouse_patronymic_raw or None`.

### 5.2 `declarant_capacity` write

After resolving `decl_id`, delete prior rows for that `decl_id` (same idempotency
pattern used for the other child tables) and bulk-insert one row per parsed
capacity. `is_primary` is set per the flag from the parser.

### 5.3 JSON-load roundtrip

`load_from_json` (around line 328) currently only reconstructs scalar fields
on `ParsedDeclaration`. Add reconstruction of `declarant_capacities` from
`data.get("declarant_capacities", [])`.

## 6. Documentation updates

`docs/data-model.md`:

- Remove the stale `obligation_period_from` / `obligation_period_to` row
  from the `declaration` table description.
- Add the two new patronymic columns.
- Add a `declarant_capacity` section under "Itemized child tables" with the
  same shape used for the other child tables.
- Mention the `is_primary` denormalisation contract: "the declaration row's
  `declarant_role*` columns mirror the `is_primary=1` row in
  `declarant_capacity`."

`docs/SPOUSE_MP_TEST.md`: no change required; that document is about v0.1.4
and remains historically accurate.

`docs/README.md`: bump the parser-version row in the source-merge table to
`0.1.5`.

## 7. Test plan

Fixture-based:

- Add `tests/fixtures/page1/dardamanelis_2022.json` with the expected
  7-capacity parse (acts as a regression guard for the multi-row path).
- Add a single-capacity fixture (any rank-and-file MP from 2024) to assert
  the common case is unchanged.
- Add a spouse-filed fixture (an existing `declarant_role='spouse'`
  declaration) to assert the primary-capacity rule picks `spouse` even
  when an `mp`-classified row is also present.

Migration:

- Run `schema_005` against a freshly-initialised DB → schema matches.
- Run `schema_005` against a DB that already has the new table → no-op.
- Run `schema_005` against a v0.1.4 DB with existing `declaration` rows →
  every existing decl gets exactly one `declarant_capacity` row,
  `is_primary=1`, fields matching the `declaration` row.

End-to-end:

- Re-parse the 7-MP smoke set (`AVRAMAKIS`, `KASSELAKIS`, `KASSELAKIS spouse`,
  one minister, DARDAMANELIS, one MP with multiple capacities if present,
  one fully-blank capacity row to test the empty-row skip).
- Load into a scratch DB and assert:
  - `SELECT COUNT(*) FROM declarant_capacity WHERE decl_id = <dardamanelis>;`
    returns 7.
  - The `declaration.declarant_role_raw` for DARDAMANELIS contains
    `ΔΗΜΑΡΧΟΣ`.
  - `is_primary=1` rows in `declarant_capacity` match the denormalised
    columns on the parent `declaration` 1:1.

## 8. Migration plan & ordering

1. Land schema migration + parser + loader together (single PR — they're
   coupled by the new child-table write).
2. Run `python -m src.db.migrations.schema_005_declarant_capacities` against
   the production SQLite — backfills 1 capacity per existing decl.
3. Re-parse the full PDF corpus (all four years) at v0.1.5. The
   `parser_version` bump means the v0.1.3/0.1.4 rows survive untouched
   alongside the new v0.1.5 rows, so the rollout is reversible by querying
   on `parser_version`.
4. Spot-check 10 multi-capacity declarations by hand (mayors are the easy
   pool — they always have ≥3 rows).
5. Once happy, drop the older `parser_version` rows from `declaration`
   (and cascade to child tables) with a one-shot SQL script — *not*
   automated by the migration.

## 9. Open questions

- Should `declarant_capacity` carry an extraction-method tag separate from
  the parent `declaration`'s? The other child tables do, and capacity rows
  can independently fail to decode (e.g. the role text is garbled if the
  cmap couldn't be built). Current spec includes the column; leaving it
  in.
- Do we want a `capacity_seq` or `tenure_id` that survives across years
  (i.e. "the same Δήμαρχος role across DARDAMANELIS's 2022, 2023, 2024,
  2025 declarations")? Useful for tenure-over-time queries but requires a
  matching pass like `mp_link`. **Deferred** — call out as a follow-up if
  the analytics layer asks for it.
- Should we strip the `\ ` hierarchy separators in `role_raw` and persist
  a parsed tree (category / sub-category / role)? E.g.
  `ΑΙΡΕΤΟΙ – ΤΟΠΙΚΗ ΑΥΤΟΔΙΟΙΚΗΣΗ \ ΔΗΜΑΡΧΟΣ` → three columns. **Deferred**;
  keep the raw string in v0.1.5 and revisit when the metrics layer needs it.

## 10. Implementation notes (2026-05-18)

### 10.1 Migration number deviation

The spec named the migration `schema_005_declarant_capacities`. At
implementation time `schema_005_real_estate_full_fields.py` already existed
in `src/db/migrations/`, so the migration was numbered **006** instead:
`schema_006_declarant_capacities.py`. The CLI invocation becomes:

```bash
python -m src.db.migrations.schema_006_declarant_capacities --db data/db/zegrift.sqlite
```

All other schema behaviour is identical to the spec.

### 10.2 Files created / modified

| File | Change |
|---|---|
| `src/parse/parse_pdf.py` | `PARSER_VERSION → "0.1.5"`; `DeclarantCapacityRow` dataclass (§4.1); `declarant_capacities` field on `ParsedDeclaration` (§4.1); `_select_primary_capacity()` (§4.3); `_parse_header` rewritten to iterate all ΙΔΙΟΤΗΤΕΣ rows (§4.2); `submitted_at` now label-gated only (§4.4) |
| `src/db/load.py` | Declaration UPSERT extended with `declarant_patronymic` / `spouse_patronymic` (§5.1); `declarant_capacity` delete-then-bulk-insert (§5.2); `_dict_to_declaration` reconstructs `declarant_capacities` (§5.3) |
| `src/db/migrations/schema_006_declarant_capacities.py` | **New.** Creates `declarant_capacity` table + indexes; adds patronymic columns; idempotent backfill (§3.3). Exposes `migrate_con(con)` for in-process use in tests. |
| `tests/test_page1_capture.py` | **New.** 32 red/green TDD tests covering all spec sections (§7). |
| `tests/fixtures/page1/dardamanelis_2022.json` | **New.** 7-capacity regression fixture (§7). |
| `tests/fixtures/page1/single_capacity_mp.json` | **New.** Single-capacity MP fixture (§7). |
| `tests/fixtures/page1/spouse_declaration.json` | **New.** Spouse-filed fixture (§7). |
| `docs/data-model.md` | Removed stale `obligation_period_from` / `obligation_period_to` rows (§6); added `declarant_patronymic` / `spouse_patronymic`; added `declarant_capacity` child-table section with `is_primary` contract; updated source-merge table to v0.1.5; added migration 006 to the migrations list. |

### 10.3 submitted_at implementation detail (§4.4)

The spec called for scanning for the literal labels `ΗΜΕΡΟΜΗΝΙΑ ΥΠΟΒΟΛΗΣ` /
`ΗΜΕΡΟΜΗΝΙΑ ΚΑΤΑΧΩΡΗΣΗΣ` and returning NULL when absent. The implementation
uses a single regex against `page.extract_text()`:

```python
label_m = re.search(
    r"ΗΜΕΡΟΜΗΝΙΑ\s+(?:ΥΠΟΒΟΛΗΣ|ΚΑΤΑΧΩΡΗΣΗΣ)[^\d]*(\d{2}/\d{2}/\d{4})",
    raw_text,
)
```

The previous table-scanning fallback (which grabbed any date-shaped cell that
did not match `role_acquisition_date` or `role_loss_date`) is fully removed.
For the 2022 template (and the DARDAMANELIS witness case) `submitted_at` is
now correctly empty.

### 10.4 Test coverage achieved (§7)

| §7 category | Tests | Status |
|---|---|---|
| `DeclarantCapacityRow` dataclass | 3 | ✅ |
| `_select_primary_capacity` selection rule | 5 | ✅ |
| DARDAMANELIS 7-capacity fixture | 4 | ✅ |
| Single-capacity fixture (common case) | 3 | ✅ |
| Spouse fixture (primary-selection rule) | 3 | ✅ |
| `submitted_at` non-misattribution | 1 | ✅ |
| Loader — patronymic persistence | 2 | ✅ |
| Loader — declarant_capacity write | 3 | ✅ |
| Loader — JSON round-trip | 2 | ✅ |
| Migration 006 — schema creation | 3 | ✅ |
| Migration 006 — backfill + idempotency | 2 | ✅ |
| **Total** | **32** | **32/32 green** |

The end-to-end re-parse smoke set (§7 "End-to-end" bullet) and
the production migration run (§8) are **operational tasks** deferred until the
full corpus re-parse is scheduled post-merge.
