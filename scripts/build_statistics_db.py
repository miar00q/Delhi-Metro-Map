#!/usr/bin/env python3
"""Create a replaceable SQLite database of Delhi Metro route statistics.

It reads ``data/stations.json`` and the half-matrix in ``data/fares.json``.
The database contains both travel directions, every stop on each known route,
arrival time at every stop, and the fare from the chosen origin.  Missing fare
entries stay NULL so incomplete source data never produces invented prices.

Run: python build_statistics_db.py
The output is built in a temporary file then atomically replaces
``data/metro_statistics.db`` only after validation succeeds.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from fare_utils import mirror_entry


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATIONS = ROOT / "data" / "stations.json"
DEFAULT_FARES = ROOT / "data" / "fares.json"
DEFAULT_OUTPUT = ROOT / "data" / "metro_statistics.db"

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE stations (
    code TEXT PRIMARY KEY, name TEXT NOT NULL,
    interchange INTEGER NOT NULL DEFAULT 0, line_count INTEGER NOT NULL
);
CREATE TABLE station_lines (
    code TEXT NOT NULL REFERENCES stations(code), line_key TEXT NOT NULL,
    line_no INTEGER, sequence INTEGER, station_id INTEGER,
    PRIMARY KEY (code, line_key)
);
CREATE TABLE journeys (
    origin_code TEXT NOT NULL REFERENCES stations(code),
    destination_code TEXT NOT NULL REFERENCES stations(code),
    from_name TEXT, to_name TEXT, declared_station_count INTEGER,
    stop_count INTEGER NOT NULL, total_seconds INTEGER,
    computed_total_seconds INTEGER NOT NULL, total_fare INTEGER,
    route_json TEXT NOT NULL, PRIMARY KEY (origin_code, destination_code),
    CHECK (origin_code <> destination_code)
);
CREATE TABLE journey_stops (
    origin_code TEXT NOT NULL, destination_code TEXT NOT NULL,
    stop_index INTEGER NOT NULL, station_code TEXT REFERENCES stations(code),
    station_name TEXT NOT NULL, line_no INTEGER, line_name TEXT,
    segment_index INTEGER, transfer_before_seconds INTEGER NOT NULL DEFAULT 0,
    travel_seconds_from_previous INTEGER NOT NULL DEFAULT 0,
    arrival_seconds INTEGER NOT NULL, fare INTEGER, fare_available INTEGER NOT NULL,
    fare_path_complete INTEGER NOT NULL, is_price_hop INTEGER NOT NULL,
    PRIMARY KEY (origin_code, destination_code, stop_index),
    FOREIGN KEY (origin_code, destination_code)
      REFERENCES journeys(origin_code, destination_code)
);
CREATE INDEX idx_journey_stops_lookup ON journey_stops(origin_code, destination_code, stop_index);
CREATE INDEX idx_journey_stops_station ON journey_stops(station_code);
CREATE VIEW price_hops AS
SELECT * FROM journey_stops
WHERE stop_index > 0 AND (is_price_hop = 1 OR stop_index = (
    SELECT MAX(last_stop.stop_index) FROM journey_stops AS last_stop
    WHERE last_stop.origin_code = journey_stops.origin_code
      AND last_stop.destination_code = journey_stops.destination_code
));
"""


def parse_duration(value: Any) -> int | None:
    """Parse H:MM:SS or MM:SS into seconds."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parts = [int(part) for part in value.strip().split(":")]
    except ValueError:
        return None
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return None


def read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as file:
        result = json.load(file)
    if not isinstance(result, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return result


def station_indexes(data: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, int | None], str]]:
    """Collapse line records by station code and provide a name/line fallback."""
    stations: dict[str, dict[str, Any]] = {}
    named_codes: dict[tuple[str, int | None], str] = {}
    ambiguous: set[tuple[str, int | None]] = set()
    for line_key, line_stations in data.items():
        if not isinstance(line_stations, list):
            continue
        for item in line_stations:
            if not isinstance(item, dict) or not item.get("code"):
                continue
            code, name = str(item["code"]), str(item.get("name", item["code"]))
            station = stations.setdefault(code, {"name": name, "interchange": False, "lines": []})
            station["interchange"] = station["interchange"] or bool(item.get("interchange"))
            station["lines"].append((line_key, item.get("line_no"), item.get("sequence"), item.get("id")))
            key = (name, item.get("line_no"))
            if key in ambiguous:
                continue
            if key in named_codes and named_codes[key] != code:
                named_codes.pop(key)
                ambiguous.add(key)
            else:
                named_codes[key] = code
    return stations, named_codes


def directional_entries(half_fares: dict[str, Any]) -> Iterable[dict[str, Any]]:
    """Expand stored half-matrix entries to forward and reverse journeys."""
    seen: set[tuple[str, str]] = set()
    for source, destinations in half_fares.items():
        if not isinstance(destinations, dict):
            continue
        for destination, value in destinations.items():
            if not isinstance(value, dict) or source == destination:
                continue
            forward = dict(value)
            forward.setdefault("from_code", source)
            forward.setdefault("to_code", destination)
            for entry in (forward, mirror_entry(forward)):
                pair = (str(entry.get("from_code", "")), str(entry.get("to_code", "")))
                if not all(pair) or pair[0] == pair[1] or pair in seen:
                    continue
                seen.add(pair)
                yield entry


def path_codes(segment: dict[str, Any], named_codes: dict[tuple[str, int | None], str]) -> list[str | None]:
    """Recover ordered codes from map-path; use name/line only if absent."""
    map_path = segment.get("map-path")
    if isinstance(map_path, list) and map_path:
        codes: list[str | None] = []
        for edge in map_path:
            if not isinstance(edge, str) or "-" not in edge:
                continue
            first, second = edge.split("-", 1)
            if not codes:
                codes.extend((first, second))
            elif codes[-1] == first:
                codes.append(second)
            elif codes[-1] == second:
                codes.append(first)
            else:  # preserve malformed sections rather than invent a connection
                codes.extend((first, second))
        if codes:
            return codes
    line_no = segment.get("line_no")
    return [named_codes.get((str(stop.get("name", "")), line_no))
            for stop in segment.get("path", []) if isinstance(stop, dict)]


def split_seconds(total: int, count: int) -> list[int]:
    if count <= 0:
        return []
    base, remainder = divmod(max(total, 0), count)
    return [base + int(index < remainder) for index in range(count)]


def flatten_route(entry: dict[str, Any], stations: dict[str, dict[str, Any]], named_codes: dict[tuple[str, int | None], str]) -> list[dict[str, Any]]:
    """Return route stops, calculating transfer and train time to each stop."""
    origin = str(entry["from_code"])
    stops = [{"code": origin, "name": stations[origin]["name"], "line_no": None, "line_name": None,
              "segment": None, "transfer": 0, "travel": 0, "arrival": 0}]
    arrival = 0
    route = entry.get("route") if isinstance(entry.get("route"), list) else []
    for segment_index, segment in enumerate(route):
        if not isinstance(segment, dict):
            continue
        codes = path_codes(segment, named_codes)
        path = [item.get("name", "") for item in segment.get("path", []) if isinstance(item, dict)]
        names = path if len(path) == len(codes) else [stations.get(code, {}).get("name", code or "Unknown station") for code in codes]
        if len(codes) < 2:
            continue
        travel_times = split_seconds(parse_duration(segment.get("path_time")) or 0, len(codes) - 1)
        try:
            transfer = round(float(segment.get("station_interchange_time", 0) or 0) * 60)
        except (TypeError, ValueError):
            transfer = 0
        # The segment's first stop is usually the preceding segment's last stop.
        if stops[-1]["code"] != codes[0]:
            stops.append({"code": codes[0], "name": names[0], "line_no": segment.get("line_no"),
                          "line_name": segment.get("line"), "segment": segment_index, "transfer": 0,
                          "travel": 0, "arrival": arrival})
        for code_index in range(1, len(codes)):
            edge_index = code_index - 1
            before_transfer = transfer if edge_index == 0 else 0
            arrival += before_transfer + travel_times[edge_index]
            stops.append({"code": codes[code_index], "name": names[code_index], "line_no": segment.get("line_no"),
                          "line_name": segment.get("line"), "segment": segment_index,
                          "transfer": before_transfer, "travel": travel_times[edge_index], "arrival": arrival})
    return stops


def build(station_data: dict[str, Any], fare_data: dict[str, Any], output: Path) -> Counter[str]:
    stations, named_codes = station_indexes(station_data)
    entries = list(directional_entries(fare_data))
    unknown = {code for entry in entries for code in (entry.get("from_code"), entry.get("to_code")) if code not in stations}
    if unknown:
        raise ValueError(f"Unknown station codes in fares: {sorted(unknown)}")
    fare_by_pair = {(str(entry["from_code"]), str(entry["to_code"])): entry.get("fare") for entry in entries}
    output.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(prefix=f".{output.stem}.", suffix=".tmp", dir=output.parent, delete=False)
    temp = Path(handle.name)
    handle.close()
    stats: Counter[str] = Counter()
    try:
        database = sqlite3.connect(temp)
        try:
            database.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=MEMORY;")
            database.executescript(SCHEMA)
            database.executemany("INSERT INTO stations VALUES (?, ?, ?, ?)", [
                (code, station["name"], int(station["interchange"]), len(station["lines"])) for code, station in stations.items()
            ])
            database.executemany("INSERT INTO station_lines VALUES (?, ?, ?, ?, ?)", [
                (code, *line) for code, station in stations.items() for line in station["lines"]
            ])
            journeys, stops_to_insert = [], []
            for entry in entries:
                origin, destination = str(entry["from_code"]), str(entry["to_code"])
                stops = flatten_route(entry, stations, named_codes)
                if len(stops) < 2 or stops[-1]["code"] != destination:
                    stats["routes_with_unusable_path"] += 1
                    stops = [stops[0], {"code": destination, "name": stations[destination]["name"], "line_no": None,
                                        "line_name": None, "segment": None, "transfer": 0, "travel": 0,
                                        "arrival": parse_duration(entry.get("total_time")) or 0}]
                computed = stops[-1]["arrival"]
                declared = parse_duration(entry.get("total_time"))
                if declared is not None and declared != computed:
                    stats["journeys_with_time_mismatch"] += 1
                journeys.append((origin, destination, entry.get("from"), entry.get("to"), entry.get("stations"), len(stops),
                                 declared, computed, entry.get("fare"), json.dumps(entry.get("route", []), separators=(",", ":"))))
                previous_fare: int | float | None = 0
                fare_path_complete = True
                for index, stop in enumerate(stops):
                    fare = 0 if index == 0 else fare_by_pair.get((origin, stop["code"]))
                    available = fare is not None
                    if index and not available:
                        fare_path_complete = False
                        stats["missing_intermediate_fares"] += 1
                    price_hop = int(index > 0 and fare_path_complete and available and fare != previous_fare)
                    if available:
                        previous_fare = fare
                    stops_to_insert.append((origin, destination, index, stop["code"], stop["name"], stop["line_no"], stop["line_name"],
                                            stop["segment"], stop["transfer"], stop["travel"], stop["arrival"], fare, int(available),
                                            int(fare_path_complete), price_hop))
                stats["journeys"] += 1
                stats["journey_stops"] += len(stops)
                if len(journeys) == 1000:
                    database.executemany("INSERT INTO journeys VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", journeys)
                    database.executemany("INSERT INTO journey_stops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", stops_to_insert)
                    journeys.clear(); stops_to_insert.clear()
            if journeys:
                database.executemany("INSERT INTO journeys VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", journeys)
                database.executemany("INSERT INTO journey_stops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", stops_to_insert)
            metadata = {
                "generated_at_utc": datetime.now(timezone.utc).isoformat(), "station_count": str(len(stations)),
                "journey_count": str(stats["journeys"]), "journey_stop_count": str(stats["journey_stops"]),
                "missing_intermediate_fares": str(stats["missing_intermediate_fares"]),
                "routes_with_unusable_path": str(stats["routes_with_unusable_path"]),
                "journeys_with_time_mismatch": str(stats["journeys_with_time_mismatch"]),
            }
            database.executemany("INSERT INTO metadata VALUES (?, ?)", metadata.items())
            database.commit()
            if database.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("SQLite integrity check failed")
            if database.execute("SELECT COUNT(*) FROM journeys").fetchone()[0] != len(entries):
                raise ValueError("Journey count validation failed")
        finally:
            database.close()
        os.replace(temp, output)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the pre-calculated Delhi Metro statistics database.")
    parser.add_argument("--stations", type=Path, default=DEFAULT_STATIONS)
    parser.add_argument("--fares", type=Path, default=DEFAULT_FARES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    station_data, fare_data = read_json(args.stations), read_json(args.fares)
    if args.validate_only:
        stations, _ = station_indexes(station_data)
        entries = list(directional_entries(fare_data))
        unknown = {code for entry in entries for code in (entry.get("from_code"), entry.get("to_code")) if code not in stations}
        if unknown:
            raise SystemExit(f"Unknown station codes in fares: {sorted(unknown)}")
        print(f"Valid: {len(stations)} stations and {len(entries)} directional journeys.")
        return
    stats = build(station_data, fare_data, args.output)
    print(f"Created {args.output} with {stats['journeys']} journeys and {stats['journey_stops']} journey stops.")
    print(f"Missing intermediate fares: {stats['missing_intermediate_fares']}; time mismatches: {stats['journeys_with_time_mismatch']}.")


if __name__ == "__main__":
    main()
