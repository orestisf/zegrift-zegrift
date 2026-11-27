import sqlite3
from pathlib import Path

Path('data/db').mkdir(parents=True, exist_ok=True)
con = sqlite3.connect('data/db/zegrift.sqlite')
con.executescript(Path('src/db/schema.sql').read_text(encoding='utf-8'))
con.close()
print('DB ready')
