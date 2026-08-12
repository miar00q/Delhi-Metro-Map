"""
Delhi Metro Station and Fare Data Collector  (async/half-matrix edition)

Changes from original:
  - API endpoint updated: minimum-interchange → least-distance
  - Fare collection is now fully async (aiohttp + asyncio.Semaphore)
  - Only N*(N-1)/2 pairs are fetched (half-matrix); the reverse is derived via fare_utils
  - Existing fares.json is auto-migrated from old full-matrix format on first run
  - Progress is saved every SAVE_EVERY fetched pairs (not per-line) for finer granularity
  - Concurrent requests controlled by CONCURRENT_REQUESTS (default 5)

Requirements:
    pip install aiohttp>=3.9.0 requests>=2.31.0

Author: Asrar
"""

import asyncio
import aiohttp
import requests
import json
import time
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import logging

from fare_utils import migrate_to_half_matrix

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
BASE_URL = "https://backend.delhimetrorail.com/api/v2/en"
STATION_BY_LINE_URL = f"{BASE_URL}/station_by_line"
FARE_ROUTE_URL = f"{BASE_URL}/station_route"

MIN_LINE = 1
MAX_LINE = 11

# Async fetch settings
CONCURRENT_REQUESTS = 5          # parallel HTTP connections
RATE_LIMIT_MIN = 0.3             # minimum sleep per request (seconds)
RATE_LIMIT_MAX = 0.6             # maximum sleep per request (seconds)
REQUEST_TIMEOUT = 12             # aiohttp total timeout per request (seconds)

# Retry settings
MAX_RETRIES = 3
RETRY_DELAY = 2                  # base delay for exponential backoff (seconds)

# Save progress every N newly fetched pairs
SAVE_EVERY = 300

# Headers from official site to bypass Cloudflare protection
# NOTE: content-type is intentionally omitted — sending Content-Type on a
# GET request is non-standard and triggers Cloudflare's bot heuristics.
DEFAULT_HEADERS = {
    "accept": "*/*",
    "accept-encoding": "gzip, deflate, br, zstd",
    "accept-language": "en-US,en;q=0.7",
    "origin": "https://delhimetrorail.com",
    "priority": "u=1, i",
    "referer": "https://delhimetrorail.com/",
    "sec-ch-ua": '"Not=A?Brand";v="99", "Brave";v="151", "Chromium";v="151"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "sec-gpc": "1",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36",
}

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
STATIONS_FILE = DATA_DIR / "stations.json"
FARES_FILE = DATA_DIR / "fares.json"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def create_data_directory():
    """Create data directory if it doesn't exist."""
    DATA_DIR.mkdir(exist_ok=True)
    logger.info(f"Data directory ready: {DATA_DIR.absolute()}")


def generate_iso_timestamp() -> str:
    """
    Generate ISO timestamp for fare API requests.
    Format: YYYY-MM-DDTHH:MM:SS.mmm  (milliseconds, no timezone suffix)
    """
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


# ---------------------------------------------------------------------------
# Station collection (synchronous — only 11 calls, no need for async)
# ---------------------------------------------------------------------------

def _fetch_with_retry_sync(url: str, max_retries: int = MAX_RETRIES) -> Optional[Dict]:
    """Synchronous fetch with retry/backoff. Used only for station collection."""
    for attempt in range(max_retries):
        try:
            response = requests.get(url, headers=DEFAULT_HEADERS, timeout=10)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            logger.warning(f"Attempt {attempt + 1}/{max_retries} failed for {url}: {e}")
            if attempt < max_retries - 1:
                time.sleep(RETRY_DELAY * (attempt + 1))
            else:
                logger.error(f"All retries exhausted for {url}")
                return None
    return None


def fetch_stations_by_line(line_no: int) -> Optional[List[Dict]]:
    """Fetch station list for a specific metro line."""
    url = f"{STATION_BY_LINE_URL}/LN{line_no}"
    logger.info(f"Fetching stations for LN{line_no}...")
    data = _fetch_with_retry_sync(url)
    if data is None:
        return None
    if not isinstance(data, list):
        logger.error(f"Unexpected response format for LN{line_no}: {type(data)}")
        return None
    logger.info(f"Got {len(data)} stations for LN{line_no}")
    return data


def normalize_station(station: Dict, line_no: int, sequence: int) -> Dict:
    """Normalize raw station object to required format."""
    return {
        "id": station.get("id"),
        "name": station.get("station_name", ""),
        "code": station.get("station_code", ""),
        "interchange": bool(station.get("interchange", False)),
        "line_no": line_no,
        "sequence": sequence,
    }


def collect_all_stations() -> Dict[str, List[Dict]]:
    """Collect station data for all metro lines (LN1–LN11)."""
    all_stations: Dict[str, List[Dict]] = {}
    for line_no in range(MIN_LINE, MAX_LINE + 1):
        time.sleep(random.uniform(0.4, 0.8))
        raw = fetch_stations_by_line(line_no)
        if raw is None:
            logger.warning(f"Skipping LN{line_no} due to fetch failure")
            all_stations[f"LN{line_no}"] = []
            continue
        normalized = [normalize_station(s, line_no, idx) for idx, s in enumerate(raw)]
        all_stations[f"LN{line_no}"] = normalized
        logger.info(f"Normalized {len(normalized)} stations for LN{line_no}")
    return all_stations


def load_stations_from_json(filepath: Path) -> Optional[Dict[str, List[Dict]]]:
    """Load stations data from JSON file."""
    if not filepath.exists():
        return None
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        total = sum(len(v) for v in data.values())
        logger.info(f"Loaded {total} stations from {filepath.absolute()}")
        return data
    except Exception as e:
        logger.error(f"Failed to load stations from {filepath}: {e}")
        return None


def get_all_unique_codes(stations_data: Dict[str, List[Dict]]) -> List[str]:
    """Return sorted list of all unique station codes across all lines."""
    codes = set()
    for line_stations in stations_data.values():
        for s in line_stations:
            code = s.get("code")
            if code:
                codes.add(code)
    return sorted(codes)


# ---------------------------------------------------------------------------
# Fare normalisation
# ---------------------------------------------------------------------------

def normalize_fare_data(
    fare_response: Dict,
    from_code: str,
    to_code: str,
) -> Optional[Dict]:
    """
    Normalize fare API response into the canonical half-matrix entry format.

    Args:
        fare_response: Raw JSON dict from the DMRC station_route API.
        from_code:     Source station code (the lexicographically smaller one).
        to_code:       Destination station code (the larger one).

    Returns:
        Normalized fare dict, or None if required fields are missing.
    """
    if not isinstance(fare_response, dict):
        return None

    fare = fare_response.get("fare")
    stations_count = fare_response.get("stations")

    if fare is None or stations_count is None:
        logger.warning(f"Missing fare or stations for {from_code}→{to_code}")
        return None

    # Normalise route segments
    normalized_route = []
    for seg in fare_response.get("route", []):
        if not isinstance(seg, dict):
            continue
        normalized_route.append({
            "line": seg.get("line", ""),
            "line_no": seg.get("line_no"),
            "path": seg.get("path", []),
            "path_time": seg.get("path_time", ""),
            "map-path": seg.get("map-path", []),
            "station_interchange_time": seg.get("station_interchange_time", 0),
            "start": seg.get("start", ""),
            "end": seg.get("end", ""),
            "direction": seg.get("direction", ""),
            "towards_station": seg.get("towards_station", ""),
            "platform_name": seg.get("platform_name", ""),
            "new_start_time": seg.get("new_start_time", ""),
            "new_end_time": seg.get("new_end_time", ""),
        })

    entry: Dict = {
        "from": fare_response.get("from", ""),
        "to": fare_response.get("to", ""),
        "from_code": from_code,
        "to_code": to_code,
        "stations": int(stations_count) if isinstance(stations_count, (int, float)) else stations_count,
        "total_time": fare_response.get("total_time", ""),
        "fare": int(fare) if isinstance(fare, (int, float)) else fare,
        "route": normalized_route,
        "from_station_status": fare_response.get("from_station_status", {}),
        "to_station_status": fare_response.get("to_station_status", {}),
        "message": fare_response.get("message", ""),
    }

    # Flag zero-fare anomalies (DMRC API artifact, e.g. FOB/line-13 routes)
    if entry["fare"] == 0:
        entry["fare_unreliable"] = True
        logger.warning(
            f"Zero fare returned for {from_code}→{to_code} — flagged as unreliable"
        )

    return entry


# ---------------------------------------------------------------------------
# Async fare fetching
# ---------------------------------------------------------------------------

async def fetch_fare_async(
    session: aiohttp.ClientSession,
    semaphore: asyncio.Semaphore,
    from_code: str,
    to_code: str,
) -> Optional[Dict]:
    """
    Fetch fare between two stations asynchronously with rate-limiting and retry.

    The semaphore caps concurrent HTTP requests at CONCURRENT_REQUESTS.
    A short random sleep after each request avoids hammering the DMRC API.
    """
    async with semaphore:
        timestamp = generate_iso_timestamp()
        url = f"{FARE_ROUTE_URL}/{from_code}/{to_code}/least-distance/{timestamp}"

        for attempt in range(MAX_RETRIES):
            try:
                async with session.get(
                    url,
                    timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                ) as resp:
                    resp.raise_for_status()
                    data = await resp.json(content_type=None)
                    # Polite delay *inside* the semaphore so concurrent tasks
                    # don't all fire at once after acquiring the lock
                    await asyncio.sleep(random.uniform(RATE_LIMIT_MIN, RATE_LIMIT_MAX))
                    return data
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if attempt < MAX_RETRIES - 1:
                    wait = RETRY_DELAY * (attempt + 1)
                    logger.warning(
                        f"Attempt {attempt+1}/{MAX_RETRIES} failed "
                        f"{from_code}→{to_code}: {e!r}. Retrying in {wait}s..."
                    )
                    await asyncio.sleep(wait)
                else:
                    logger.error(
                        f"All retries exhausted for {from_code}→{to_code}: {e!r}"
                    )
                    return None
    return None  # unreachable but satisfies type checker


async def _fetch_pair(
    session: aiohttp.ClientSession,
    semaphore: asyncio.Semaphore,
    half_fares: Dict,
    from_code: str,
    to_code: str,
    stats: Dict,
) -> None:
    """
    Fetch one (from_code, to_code) pair and insert into half_fares in-place.
    Updates the shared stats dict for progress reporting.

    Always stores under the lexicographically smaller code as the key,
    so from_code MUST be < to_code when this function is called.
    """
    raw = await fetch_fare_async(session, semaphore, from_code, to_code)

    if raw is None:
        stats["failed"] += 1
        return

    entry = normalize_fare_data(raw, from_code, to_code)
    if entry is None:
        stats["failed"] += 1
        return

    if from_code not in half_fares:
        half_fares[from_code] = {}
    half_fares[from_code][to_code] = entry
    stats["fetched"] += 1


# ---------------------------------------------------------------------------
# Async orchestrator
# ---------------------------------------------------------------------------

async def collect_all_fares_async(
    stations_data: Dict[str, List[Dict]],
    existing_fares: Dict,
) -> Dict:
    """
    Collect all N*(N-1)/2 fare pairs asynchronously.

    - Generates all unique (A, B) pairs where A < B (lexicographic).
    - Skips pairs already present in existing_fares (resume support).
    - Fetches remaining pairs with CONCURRENT_REQUESTS simultaneous connections.
    - Saves progress to fares.json every SAVE_EVERY newly fetched pairs.

    Args:
        stations_data:  Dict of stations by line.
        existing_fares: Half-matrix loaded from disk (may already have some entries).

    Returns:
        Updated half-matrix dict.
    """
    all_codes = get_all_unique_codes(stations_data)
    total_stations = len(all_codes)

    # Generate all pairs (A < B)
    all_pairs: List[Tuple[str, str]] = [
        (all_codes[i], all_codes[j])
        for i in range(total_stations)
        for j in range(i + 1, total_stations)
    ]

    # Filter out already-fetched pairs.
    # Also skip entries flagged as fare_unreliable — these are a known DMRC API
    # artifact (e.g. FOB/line-13 routes that always return 0) and re-fetching
    # them yields the same bad data every time.
    unreliable_count = sum(
        1
        for a, destinations in existing_fares.items()
        for entry in destinations.values()
        if isinstance(entry, dict) and entry.get("fare_unreliable")
    )

    def _should_skip(a: str, b: str) -> bool:
        if a not in existing_fares:
            return False
        entry = existing_fares[a].get(b)
        if entry is None:
            return False
        # Skip if already fetched successfully OR flagged unreliable
        return True

    pairs_to_fetch = [
        (a, b) for a, b in all_pairs
        if not _should_skip(a, b)
    ]

    already_done = len(all_pairs) - len(pairs_to_fetch)

    logger.info("=" * 60)
    logger.info("Async Fare Collection (half-matrix)")
    logger.info(f"Total stations         : {total_stations}")
    logger.info(f"Total pairs (N*(N-1)/2): {len(all_pairs)}")
    logger.info(f"Already collected      : {already_done}")
    logger.info(f"  ├─ normal            : {already_done - unreliable_count}")
    logger.info(f"  └─ fare_unreliable   : {unreliable_count} (skipped, not re-fetched)")
    logger.info(f"Remaining to fetch     : {len(pairs_to_fetch)}")
    logger.info(f"Concurrent requests    : {CONCURRENT_REQUESTS}")
    logger.info("=" * 60)

    half_fares = existing_fares  # mutated in-place

    if not pairs_to_fetch:
        logger.info("All pairs already collected. Nothing to do.")
        return half_fares

    semaphore = asyncio.Semaphore(CONCURRENT_REQUESTS)
    connector = aiohttp.TCPConnector(limit=CONCURRENT_REQUESTS + 2, limit_per_host=CONCURRENT_REQUESTS)

    stats = {"fetched": 0, "failed": 0}
    total = len(pairs_to_fetch)

    async with aiohttp.ClientSession(headers=DEFAULT_HEADERS, connector=connector) as session:
        # Process in batches so we can save incrementally
        for batch_start in range(0, total, SAVE_EVERY):
            batch = pairs_to_fetch[batch_start : batch_start + SAVE_EVERY]
            tasks = [
                _fetch_pair(session, semaphore, half_fares, a, b, stats)
                for a, b in batch
            ]

            # Run batch concurrently; gather with return_exceptions so one
            # failure doesn't kill the whole batch
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for exc in results:
                if isinstance(exc, Exception):
                    logger.error(f"Unhandled exception in batch: {exc!r}")

            completed = batch_start + len(batch)
            total_half_entries = sum(len(v) for v in half_fares.values())
            logger.info(
                f"Progress: {completed}/{total} pairs processed | "
                f"fetched={stats['fetched']} failed={stats['failed']} | "
                f"half-matrix entries={total_half_entries}"
            )

            # Save after every batch
            save_json(half_fares, FARES_FILE)

    logger.info("=" * 60)
    logger.info(f"Fare collection complete!")
    logger.info(f"Fetched : {stats['fetched']}")
    logger.info(f"Failed  : {stats['failed']}")
    logger.info(f"Total half-matrix entries: {sum(len(v) for v in half_fares.values())}")
    logger.info("=" * 60)

    return half_fares


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def load_existing_fares(filepath: Path) -> Dict:
    """
    Load existing fares.json and auto-migrate to half-matrix format if needed.

    Detection heuristic: if any stored entry has from_code > to_code, the file
    is in the old full-matrix format and must be migrated.
    """
    if not filepath.exists():
        logger.info(f"No fares file found at {filepath} — starting fresh.")
        return {}

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.error(f"Failed to load fares from {filepath}: {e}")
        return {}

    total = sum(len(v) for v in data.values())
    logger.info(f"Loaded {total} fare entries from {filepath.absolute()}")

    # Detect old full-matrix format (has entries where from_code > to_code)
    needs_migration = any(
        fc > tc
        for fc, destinations in data.items()
        for tc in destinations
    )

    if needs_migration:
        logger.info(
            "Detected full-matrix format — migrating to half-matrix. "
            "This is a one-time operation."
        )
        data = migrate_to_half_matrix(data)
        half_total = sum(len(v) for v in data.values())
        logger.info(f"Migration complete: {total} → {half_total} entries")
        # Persist immediately so we don't repeat migration on restart
        save_json(data, filepath)

    return data


def save_json(data: Dict, filepath: Path):
    """Save data to JSON file."""
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved to {filepath.absolute()}")
    except Exception as e:
        logger.error(f"Failed to save {filepath}: {e}")
        raise


# ---------------------------------------------------------------------------
# CLI entry-point
# ---------------------------------------------------------------------------

def main():
    """Main execution function."""
    logger.info("=" * 60)
    logger.info("Delhi Metro Data Collector  (async/half-matrix)")
    logger.info("=" * 60)

    create_data_directory()

    # ------------------------------------------------------------------
    # Step 1: Station data
    # ------------------------------------------------------------------
    logger.info("\n[Step 1/2] Loading/collecting station data...")
    stations_data = load_stations_from_json(STATIONS_FILE)

    if stations_data is None:
        logger.info("Stations file not found — collecting from API...")
        stations_data = collect_all_stations()
        if stations_data:
            save_json(stations_data, STATIONS_FILE)
            total = sum(len(v) for v in stations_data.values())
            logger.info(f"Collected {total} stations across all lines.")
    else:
        total = sum(len(v) for v in stations_data.values())
        logger.info(f"Using cached station data: {total} entries.")

    if not stations_data:
        logger.error("No station data available. Cannot proceed.")
        return

    # ------------------------------------------------------------------
    # Step 2: Fare data (async half-matrix collection)
    # ------------------------------------------------------------------
    logger.info("\n[Step 2/2] Collecting fare data (async half-matrix)...")
    logger.info("Press Ctrl+C to stop — progress is saved every "
                f"{SAVE_EVERY} fetched pairs.")

    existing_fares = load_existing_fares(FARES_FILE)

    try:
        fares_data = asyncio.run(
            collect_all_fares_async(stations_data, existing_fares)
        )
        # Final save (already saved incrementally, but ensure consistency)
        save_json(fares_data, FARES_FILE)
        total_entries = sum(len(v) for v in fares_data.values())

        logger.info("\n" + "=" * 60)
        logger.info("Collection complete!")
        logger.info(f"Stations file : {STATIONS_FILE.absolute()}")
        logger.info(f"Fares file    : {FARES_FILE.absolute()}")
        logger.info(f"Half-matrix entries: {total_entries}")
        logger.info(
            "Use fare_utils.lookup_fare(fares, from_code, to_code) "
            "to query in either direction."
        )
        logger.info("=" * 60)

    except KeyboardInterrupt:
        logger.info("\nInterrupted by user. Progress already saved.")


if __name__ == "__main__":
    main()
