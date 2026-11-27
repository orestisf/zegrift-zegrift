import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / 'data' / 'db' / 'zegrift.sqlite'
if not DB_PATH.exists():
    raise SystemExit(f'Database not found at {DB_PATH}. Build it with the project pipeline first.')

db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
c = db.cursor()

# Get mp_id
c.execute("SELECT mp_id, surname_lat, given_name_lat FROM mp_index WHERE surname_lat LIKE '%STAIKOYRAS%'")
result = c.fetchone()
if not result:
    print('MP not found')
    exit()

mp_id = result['mp_id']
name = f"{result['given_name_lat']} {result['surname_lat']}"
print(f'MP: {name} (ID: {mp_id})')
print()

# Get declarations
c.execute('SELECT decl_id, fiscal_year, parser_version, declaration_serial FROM declaration WHERE mp_id = ? ORDER BY fiscal_year DESC', (mp_id,))
decls = c.fetchall()

print('DECLARATIONS')
print('=' * 80)
for d in decls:
    print(f'Decl {d["decl_id"]}: FY {d["fiscal_year"]} | Parser: {d["parser_version"]} | Serial: {d["declaration_serial"]}')

print()
print('ASSETS FROM LATEST DECLARATION')
print('=' * 80)

c.execute('SELECT decl_id, fiscal_year FROM declaration WHERE mp_id = ? ORDER BY fiscal_year DESC LIMIT 1', (mp_id,))
latest = c.fetchone()
if latest:
    decl_id = latest['decl_id']

    c.execute('SELECT source, kind, amount_eur FROM income_line WHERE decl_id = ? ORDER BY row_index', (decl_id,))
    income = c.fetchall()
    print(f'\nINCOME ({len(income)} items)')
    for item in income:
        source = item["source"]
        kind = item["kind"]
        value = item["amount_eur"]
        print(f'  - {source} ({kind}): EUR {value}')

    c.execute('SELECT kind, location_decoded, country, value_eur, share_pct FROM real_estate WHERE decl_id = ? ORDER BY row_index', (decl_id,))
    re = c.fetchall()
    print(f'\nREAL ESTATE ({len(re)} items)')
    for item in re:
        kind = item["kind"]
        location = item["location_decoded"] or "N/A"
        country = item["country"]
        value = item["value_eur"]
        share = item["share_pct"]
        print(f'  - {kind} in {location} ({country}): EUR {value} ({share}% share)')

    c.execute('SELECT make, model, year, value_eur FROM vehicle WHERE decl_id = ? ORDER BY row_index', (decl_id,))
    vehicles = c.fetchall()
    print(f'\nVEHICLES ({len(vehicles)} items)')
    for item in vehicles:
        make = item["make"]
        model = item["model"]
        year = item["year"]
        value = item["value_eur"]
        print(f'  - {make} {model} ({year}): EUR {value}')

    c.execute('SELECT bank, account_type, balance_eur, country FROM deposit WHERE decl_id = ? ORDER BY row_index', (decl_id,))
    deposits = c.fetchall()
    print(f'\nDEPOSITS ({len(deposits)} items)')
    for item in deposits:
        bank = item["bank"]
        atype = item["account_type"]
        balance = item["balance_eur"]
        country = item["country"]
        print(f'  - {bank} ({atype}) in {country}: EUR {balance}')

    c.execute('SELECT lender, kind, outstanding_eur FROM loan WHERE decl_id = ? ORDER BY row_index', (decl_id,))
    loans = c.fetchall()
    print(f'\nLOANS ({len(loans)} items)')
    for item in loans:
        lender = item["lender"]
        kind = item["kind"]
        outstanding = item["outstanding_eur"]
        print(f'  - {kind} from {lender}: EUR {outstanding} outstanding')

    c.execute('SELECT company, share_pct, value_eur FROM business_share WHERE decl_id = ? ORDER BY row_index', (decl_id,))
    shares = c.fetchall()
    print(f'\nBUSINESS SHARES ({len(shares)} items)')
    for item in shares:
        company = item["company"]
        share = item["share_pct"]
        value = item["value_eur"]
        print(f'  - {company}: {share}% share, EUR {value}')

db.close()
