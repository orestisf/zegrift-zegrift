import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / 'data' / 'db' / 'zegrift.sqlite'
if not DB_PATH.exists():
    raise SystemExit(f'Database not found at {DB_PATH}. Build it with the project pipeline first.')

db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
c = db.cursor()

# Get STAIKOYRAS
c.execute("SELECT mp_id FROM mp_index WHERE surname_lat LIKE '%STAIKOYRAS%'")
mp_id = c.fetchone()['mp_id']

# Get latest declaration
c.execute('SELECT decl_id FROM declaration WHERE mp_id = ? ORDER BY fiscal_year DESC LIMIT 1', (mp_id,))
decl_id = c.fetchone()['decl_id']

# Get all real estate data with all columns
c.execute('SELECT * FROM real_estate WHERE decl_id = ? ORDER BY row_index', (decl_id,))
properties = c.fetchall()

print(f'REAL ESTATE INVENTORY - {len(properties)} properties')
print('=' * 120)
print()

for idx, prop in enumerate(properties, 1):
    print(f'[{idx}] Row Index: {prop["row_index"]}')
    print(f'    Kind: {prop["kind"]}')
    print(f'    Location (raw): {prop["location_raw"]}')
    print(f'    Location (decoded): {prop["location_decoded"]}')
    print(f'    Country: {prop["country"]}')
    print(f'    Rights: {prop["rights"]}')
    print(f'    Share %: {prop["share_pct"]}')
    print(f'    Area (m2): {prop["area_m2"]}')
    print(f'    Land size (m2): {prop["landsize_m2"]}')
    print(f'    Acquisition year: {prop["acquisition_year"]}')
    print(f'    Acquisition method: {prop["acquisition_method"]}')
    print(f'    Swimming pool: {prop["swimming_pool"]}')
    print(f'    Value (EUR): {prop["value_eur"]}')
    print(f'    Currency: {prop["currency"]}')
    print(f'    Extraction method: {prop["extraction_method"]}')
    print(f'    Confidence: {prop["confidence"]}')
    print(f'    Partner declarant: {prop["partner"]}')
    print()

db.close()
