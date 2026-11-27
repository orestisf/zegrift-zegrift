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

print("=" * 140)
print("REAL ESTATE - FULL DETAILS (20 properties)")
print("=" * 140)

c.execute('SELECT * FROM real_estate WHERE decl_id = ? ORDER BY row_index', (decl_id,))
properties = c.fetchall()

for idx, prop in enumerate(properties, 1):
    print(f'\n[{idx}] {prop["kind"]} - {prop["location_decoded"]}')
    if prop["status"]:
        print(f'    Status: {prop["status"]}')
    if prop["region"]:
        print(f'    Region/State: {prop["region"]}')
    if prop["prefecture"]:
        print(f'    Prefecture: {prop["prefecture"]}')
    if prop["property_condition"]:
        print(f'    Condition: {prop["property_condition"]}')
    if prop["floor"]:
        print(f'    Floor: {prop["floor"]}')
    print(f'    Area: Main {prop["area_m2"]} m2 | Land {prop["landsize_m2"]} m2 | Other {prop["other_area_m2"]} m2')
    if prop["swimming_pool"]:
        print(f'    Swimming pool: {prop["swimming_pool"]}')
    if prop["energy_production_kw"]:
        print(f'    Energy production: {prop["energy_production_kw"]} kW')
    print(f'    Acquired: {prop["acquisition_year"]} | Built: {prop["build_year"]}')
    if prop["transfer_year"]:
        print(f'    Transfer year: {prop["transfer_year"]}')
    if prop["share_pct"]:
        print(f'    Share: {prop["share_pct"]}%')
    if prop["rights"]:
        print(f'    Rights type: {prop["rights"]}')

print("\n" + "=" * 140)
print("REAL ESTATE RIGHTS/ACQUISITIONS - FULL DETAILS")
print("=" * 140)

c.execute('SELECT * FROM real_estate_acquisition WHERE decl_id = ? ORDER BY row_index', (decl_id,))
rights = c.fetchall()

for idx, right in enumerate(rights, 1):
    print(f'\n[{idx}] {right["rights_type"]}')
    if right["heir_name"]:
        print(f'    Heir: {right["heir_name"]}')
    if right["heir_capacity"]:
        print(f'    Heir capacity: {right["heir_capacity"]}')
    if right["heir_acquisition_method"]:
        print(f'    Heir acq method: {right["heir_acquisition_method"]}')
    if right["acquisition_method"]:
        print(f'    Acquisition method: {right["acquisition_method"]}')
    print(f'    Rights %: {right["rights_pct"]}')
    if right["money_sources"]:
        print(f'    Money sources: {right["money_sources"]}')
    print(f'    Price paid: EUR {right["price_paid_eur"]}')
    if right["acquisition_contract_number"]:
        print(f'    Acquisition contract: {right["acquisition_contract_number"]}')
    if right["objective_value_eur"]:
        print(f'    Objective value: EUR {right["objective_value_eur"]}')
    if right["currency"]:
        print(f'    Currency: {right["currency"]}')
    if right["received_price_eur"]:
        print(f'    Received price: EUR {right["received_price_eur"]}')
    if right["disposal_contract_number"]:
        print(f'    Disposal contract: {right["disposal_contract_number"]}')
    if right["disposal_objective_value_eur"]:
        print(f'    Disposal objective value: EUR {right["disposal_objective_value_eur"]}')
    if right["kaek"]:
        print(f'    Cadastral code (KAEK): {right["kaek"]}')
    if right["notes"]:
        print(f'    Notes: {right["notes"]}')

db.close()
