# Local database query scripts

These scripts print selected declaration and real-estate fields for the MP
whose Latin surname contains `STAIKOYRAS`. They read the generated local
database at `data/db/zegrift.sqlite` and do not download or change data.

Run them from any working directory after building the database:

```powershell
python scripts/queries/query_staikoyras.py
python scripts/queries/show_real_estate.py
python scripts/queries/show_real_estate_full.py
```
