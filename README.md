# Delhi Metro Price Map

[![React](https://img.shields.io/badge/React-18-61dafb?logo=react&logoColor=white)](https://react.dev/)
[![Express](https://img.shields.io/badge/Express-4-000000?logo=express)](https://expressjs.com/)
[![SQLite](https://img.shields.io/badge/SQLite-precalculated-003B57?logo=sqlite)](https://sqlite.org/)

A full-stack React application that helps Delhi Metro riders understand the
fare tiers on a journey. Choose a current station and destination to see the
stations where the fare changes, the line at each hop, and cumulative arrival
time.

## Highlights

- Search stations by name or station code.
- See a station’s interchange status and all served metro lines.
- Look up a pre-calculated journey in either direction.
- Display price hops with station, line, fare and arrival time.
- Always include the destination in the result table.
- Never invent missing fare data — unavailable values are labelled clearly.

## Screens and routes

| Route | Purpose |
| --- | --- |
| `/` | Station selection and fare-hop result table |
| `/how-to-use` | How to use the application |
| `/understanding-the-map` | What price hops and time values mean |
| `/price-calculation` | Fare-data and calculation notes |

## Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| Frontend | React 18, Vite | Responsive search and fare-hop UI |
| Backend | Node.js, Express | Station autocomplete and journey API |
| Database | SQLite | Fast pre-calculated journey statistics |
| Data scripts | Python | Fetch source data and generate the database |

## Repository structure

```text
backend/                  Express API and endpoint handlers
frontend/                 React source, Vite configuration and build output
  src/                    React components and application styles
scripts/                  Data collection and database-generation tools
data/                     Station and fare source data (fare data uses Git LFS)
  stations.json           Stations, lines and ordering
  fares.json              Route, duration and fare records
requirements.txt          Python dependencies for data collection
```

`frontend/index.html` is the only HTML file required by the React app. Vite uses
it as its entry point; pages are client-side routes, not separate HTML files.

## Prerequisites

- Node.js 18+
- Python 3.10+
- [Git LFS](https://git-lfs.com/) — required to clone the large `fares.json`
  dataset

## Setup

```bash
git clone https://github.com/miar00q/Delhi-Metro-Map.git
cd Delhi-Metro-Map
git lfs pull
npm install
python -m pip install -r requirements.txt
python scripts/generate_statistics_db.py
```

The database command is safe to repeat. It builds into a temporary file and
atomically replaces `data/metro_statistics.db` only after validation succeeds.
Run it after changing `data/stations.json` or `data/fares.json`.

## Run locally

Start the React development server and Express API together:

```bash
npm run dev
```

- Frontend: <http://localhost:5173>
- API: <http://localhost:3000>

Vite proxies `/api` requests to the Express server. You can also start them
separately with `npm run client` and `npm run server`.

For a production-style run:

```bash
npm run build
npm start
```

Then open <http://localhost:3000>.

## API

### Search stations

```http
GET /api/stations?q=kashmere&limit=20
```

Returns station `code`, `name`, `interchange`, and a `lines` array. Store the
station code in the client; names alone are not guaranteed identifiers.

### Get journey price hops

```http
GET /api/journeys?from=HDNR&to=SPBI
```

Returns the journey summary plus ordered `priceHops`. Each hop includes station,
line, fare availability, fare, cumulative arrival time, transfer time and train
travel time.

### Health check

```http
GET /api/health
```

## Data workflow

The fare file is stored as a half-matrix to reduce duplicate source data. The
database generator expands it into both directions and pre-calculates every
known journey’s stops and fare hops. This keeps API queries fast and avoids
recomputing routes on each search.

To collect/update source data (requires network access to the DMRC source API):

```bash
python scripts/collect_metro_data.py
python scripts/generate_statistics_db.py
```

The source data is not complete yet. When an intermediate fare has not been
collected, the generated database stores `NULL` and the UI shows `Not
available` rather than an estimate.

## Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `PORT` | `3000` | Express server port |
| `METRO_DB_PATH` | `data/metro_statistics.db` | Alternate SQLite database path |

## License

ISC