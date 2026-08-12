# Backend API

The Express API reads the generated SQLite database at
`data/metro_statistics.db`. Create or refresh it from the repository root:

```bash
python scripts/generate_statistics_db.py
```

## Endpoints

- `GET /api/stations?q=kashmere&limit=20` — station autocomplete, including
  station code, interchange status and served lines.
- `GET /api/journeys?from=HDNR&to=SPBI` — journey summary and ordered fare-hop
  rows with line, fare and cumulative arrival time.
- `GET /api/health` — reports database availability.

Set `PORT` to change the default API port (`3000`) and `METRO_DB_PATH` to use a
database at a different path.