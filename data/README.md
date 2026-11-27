# Local data

The pipeline-generated PDFs, parsed JSON, API cache, and SQLite database are
ignored by Git. Follow [`docs/pipeline.md`](../docs/pipeline.md) to rebuild
them from the public source URLs.

`mp_index.csv` is a small scraped index snapshot saved on 2026-11-05. It
contains the Parliament roster and PDF URLs as they appeared in that scrape.
Refresh it with `python -m src.ingest.scrape_index --out-csv data/mp_index.csv`.
