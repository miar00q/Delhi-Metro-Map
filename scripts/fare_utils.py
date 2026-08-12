"""
Delhi Metro Fare Utilities

Provides a clean abstraction over the half-matrix fare storage format.

The fares are stored as a half-matrix: fares[A][B] is only present when A < B
(lexicographic ordering of station codes). Lookups for B→A are derived by mirroring
the stored A→B entry — fare, stations, and travel time are symmetric; route direction
is reconstructed by reversing the path.

Usage:
    import json
    from fare_utils import lookup_fare, build_full_matrix

    fares = json.load(open("data/fares.json"))
    entry = lookup_fare(fares, "NBAA", "RTHLA")  # works regardless of order
    full  = build_full_matrix(fares)              # expands to full N×(N-1) dict

Self-test:
    python fare_utils.py

Author: Asrar
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Dict, List, Optional, Any


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def lookup_fare(
    fares: Dict[str, Dict[str, Dict]],
    from_code: str,
    to_code: str,
) -> Optional[Dict]:
    """
    Look up a fare entry in the half-matrix, transparently mirroring if needed.

    Args:
        fares:     Half-matrix loaded from fares.json.
        from_code: Departure station code.
        to_code:   Destination station code.

    Returns:
        Fare dict (possibly mirrored), or None if the pair is not in the matrix.
    """
    if from_code == to_code:
        return None

    # Direct lookup (from_code < to_code was stored as-is)
    if from_code in fares and to_code in fares[from_code]:
        return fares[from_code][to_code]

    # Reverse lookup — mirror the stored entry
    if to_code in fares and from_code in fares[to_code]:
        return mirror_entry(fares[to_code][from_code])

    return None


def mirror_entry(entry: Dict) -> Dict:
    """
    Derive the reverse-direction fare entry from a stored half-matrix entry.

    Fare, station count, and travel time are identical in both directions.
    Route segments are reversed and path/direction details are flipped.

    Args:
        entry: Stored fare dict (from_code < to_code).

    Returns:
        New fare dict representing the reverse journey.
    """
    return {
        "from": entry.get("to", ""),
        "to": entry.get("from", ""),
        "from_code": entry.get("to_code", ""),
        "to_code": entry.get("from_code", ""),
        "stations": entry.get("stations"),
        "total_time": entry.get("total_time", ""),
        "fare": entry.get("fare"),
        "route": _mirror_route(entry.get("route", [])),
        "from_station_status": entry.get("to_station_status", {}),
        "to_station_status": entry.get("from_station_status", {}),
        "message": entry.get("message", ""),
        "_mirrored": True,  # flag so callers know route info is derived
    }


def build_full_matrix(
    half_fares: Dict[str, Dict[str, Dict]],
) -> Dict[str, Dict[str, Dict]]:
    """
    Expand the half-matrix into a full symmetric N×(N-1) matrix.

    Useful for bulk export or serving via an API that expects both directions.

    Args:
        half_fares: Half-matrix loaded from fares.json.

    Returns:
        Full matrix {from_code: {to_code: fare_dict}}.
    """
    full: Dict[str, Dict[str, Dict]] = {}

    for a, destinations in half_fares.items():
        if a not in full:
            full[a] = {}
        for b, entry in destinations.items():
            # Forward: A→B (already canonical)
            full[a][b] = entry
            # Reverse: B→A (mirrored)
            if b not in full:
                full[b] = {}
            full[b][a] = mirror_entry(entry)

    return full


def migrate_to_half_matrix(
    full_fares: Dict[str, Dict[str, Dict]],
) -> Dict[str, Dict[str, Dict]]:
    """
    Convert a full-matrix fares dict (old format) into a half-matrix (new format).

    Keeps only the entry where from_code < to_code (lexicographic). Conflicting
    duplicates are resolved by preferring the entry with a non-zero fare.

    Args:
        full_fares: Old-format dict {from_code: {to_code: fare_dict}}.

    Returns:
        Half-matrix dict {lo_code: {hi_code: fare_dict}}.
    """
    half: Dict[str, Dict[str, Dict]] = {}

    for fc, destinations in full_fares.items():
        for tc, entry in destinations.items():
            if fc == tc:
                continue
            lo, hi = (fc, tc) if fc < tc else (tc, fc)
            if lo not in half:
                half[lo] = {}

            if hi not in half[lo]:
                # First time we see this pair — use whatever we have
                # Normalise so stored entry always has from_code=lo, to_code=hi
                if fc == lo:
                    half[lo][hi] = entry
                else:
                    # Swap direction in the stored entry
                    half[lo][hi] = _swap_direction(entry)
            else:
                # Conflict: prefer non-zero fare
                existing_fare = half[lo][hi].get("fare", 0)
                candidate_fare = entry.get("fare", 0)
                if existing_fare == 0 and candidate_fare != 0:
                    if fc == lo:
                        half[lo][hi] = entry
                    else:
                        half[lo][hi] = _swap_direction(entry)

    return half


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _mirror_route(route: List[Dict]) -> List[Dict]:
    """
    Reverse route segments and flip direction/path details for opposite travel.

    - Segment order is reversed (interchange first → interchange last)
    - Within each segment: start↔end, path reversed, map-path reversed & codes flipped
    - direction: "up"↔"down" (if either); otherwise left blank
    - platform_name / new_start_time / new_end_time are cleared (time-of-query artifacts)
    - towards_station is cleared (would need full line data to derive correctly)
    """
    mirrored: List[Dict] = []
    for segment in reversed(route):
        original_dir = segment.get("direction", "")
        if original_dir == "up":
            flipped_dir = "down"
        elif original_dir == "down":
            flipped_dir = "up"
        else:
            flipped_dir = original_dir

        mirrored_segment: Dict[str, Any] = {
            "line": segment.get("line", ""),
            "line_no": segment.get("line_no"),
            "path": list(reversed(segment.get("path", []))),
            "path_time": segment.get("path_time", ""),
            "map-path": _mirror_map_path(segment.get("map-path", [])),
            "station_interchange_time": segment.get("station_interchange_time", 0),
            "start": segment.get("end", ""),
            "end": segment.get("start", ""),
            "direction": flipped_dir,
            "towards_station": "",      # cannot derive without full line data
            "platform_name": "",        # time-of-query artifact
            "new_start_time": "",       # time-of-query artifact
            "new_end_time": "",         # time-of-query artifact
        }
        mirrored.append(mirrored_segment)
    return mirrored


def _mirror_map_path(map_path: List[str]) -> List[str]:
    """
    Reverse a map-path list and flip each segment code pair.

    Segments are strings like "NBAA-HDNR". Reversed direction = "HDNR-NBAA",
    and the list order itself is also reversed.
    Station codes do not contain hyphens, so splitting on the first "-" is safe.
    """
    result: List[str] = []
    for segment in reversed(map_path):
        if "-" in segment:
            a, b = segment.split("-", 1)
            result.append(f"{b}-{a}")
        else:
            result.append(segment)
    return result


def _swap_direction(entry: Dict) -> Dict:
    """
    Swap from/to fields of an entry so it reads lo→hi instead of hi→lo.
    Used only during migration; does a best-effort route mirror.
    """
    return {
        **entry,
        "from": entry.get("to", ""),
        "to": entry.get("from", ""),
        "from_code": entry.get("to_code", ""),
        "to_code": entry.get("from_code", ""),
        "route": _mirror_route(entry.get("route", [])),
        "from_station_status": entry.get("to_station_status", {}),
        "to_station_status": entry.get("from_station_status", {}),
    }


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _self_test():
    """Run basic correctness assertions on fare_utils functions."""
    print("Running fare_utils self-test...")

    # --- Build a minimal fake half-matrix ---
    sample_entry = {
        "from": "ARTHALA",
        "to": "NBAA",            # ATHA < NBAA lexicographically? Let's check...
        # Actually ATHA < NBAA, so stored entry should be ATHA→NBAA
        "from_code": "ATHA",
        "to_code": "NBAA",
        "stations": 3,
        "total_time": "0:04:03",
        "fare": 21,
        "route": [
            {
                "line": "Red Line",
                "line_no": 1,
                "path": [
                    {"name": "ARTHALA", "status": ""},
                    {"name": "HINDON RIVER", "status": ""},
                    {"name": "SHAHEED STHAL ( NEW BUS ADDA)", "status": ""},
                ],
                "path_time": "0:04:03",
                "map-path": ["ATHA-HDNR", "HDNR-NBAA"],
                "station_interchange_time": 0,
                "start": "ARTHALA",
                "end": "SHAHEED STHAL ( NEW BUS ADDA)",
                "direction": "up",
                "towards_station": "SHAHEED STHAL ( NEW BUS ADDA)",
                "platform_name": "Platform No. 2",
                "new_start_time": "10:00:00",
                "new_end_time": "10:04:03",
            }
        ],
        "from_station_status": {"status": "Open", "title": "", "note": ""},
        "to_station_status": {"status": "Open", "title": "", "note": ""},
        "message": "",
    }

    half = {"ATHA": {"NBAA": sample_entry}}

    # 1. Direct lookup
    result = lookup_fare(half, "ATHA", "NBAA")
    assert result is not None, "Direct lookup failed"
    assert result["fare"] == 21, f"Wrong fare: {result['fare']}"
    print("  [PASS] Direct lookup")

    # 2. Reverse lookup (mirrored)
    result_rev = lookup_fare(half, "NBAA", "ATHA")
    assert result_rev is not None, "Reverse lookup failed"
    assert result_rev["fare"] == 21, f"Mirrored fare wrong: {result_rev['fare']}"
    assert result_rev["from_code"] == "NBAA", f"from_code wrong: {result_rev['from_code']}"
    assert result_rev["to_code"] == "ATHA", f"to_code wrong: {result_rev['to_code']}"
    assert result_rev.get("_mirrored") is True, "Missing _mirrored flag"
    print("  [PASS] Reverse (mirrored) lookup")

    # 3. Route direction flip
    route = result_rev["route"]
    assert len(route) == 1, f"Expected 1 route segment, got {len(route)}"
    seg = route[0]
    assert seg["direction"] == "down", f"Direction not flipped: {seg['direction']}"
    assert seg["start"] == "SHAHEED STHAL ( NEW BUS ADDA)", f"start wrong: {seg['start']}"
    assert seg["end"] == "ARTHALA", f"end wrong: {seg['end']}"
    assert seg["map-path"] == ["NBAA-HDNR", "HDNR-ATHA"], f"map-path wrong: {seg['map-path']}"
    print("  [PASS] Route direction flip")

    # 4. build_full_matrix produces both directions
    full = build_full_matrix(half)
    assert "ATHA" in full and "NBAA" in full["ATHA"], "Forward entry missing"
    assert "NBAA" in full and "ATHA" in full["NBAA"], "Reverse entry missing"
    assert full["ATHA"]["NBAA"]["fare"] == full["NBAA"]["ATHA"]["fare"], "Fares not symmetric"
    print("  [PASS] build_full_matrix symmetric")

    # 5. Self-lookup returns None
    assert lookup_fare(half, "ATHA", "ATHA") is None, "Self-lookup should be None"
    print("  [PASS] Self-lookup returns None")

    # 6. Missing pair returns None
    assert lookup_fare(half, "ATHA", "ZZZZ") is None, "Missing pair should be None"
    print("  [PASS] Missing pair returns None")

    # 7. migrate_to_half_matrix
    full_matrix = {
        "ATHA": {"NBAA": sample_entry},
        "NBAA": {
            "ATHA": {
                **sample_entry,
                "from": "SHAHEED STHAL ( NEW BUS ADDA)",
                "to": "ARTHALA",
                "from_code": "NBAA",
                "to_code": "ATHA",
            }
        },
    }
    migrated = migrate_to_half_matrix(full_matrix)
    assert "ATHA" in migrated and "NBAA" in migrated["ATHA"], "Migration failed"
    total_entries = sum(len(v) for v in migrated.values())
    assert total_entries == 1, f"Migration should yield 1 entry, got {total_entries}"
    print("  [PASS] migrate_to_half_matrix deduplication")

    # 8. Test with real fares.json if available
    fares_path = Path("data/fares.json")
    if fares_path.exists():
        print(f"\n  Loading real fares.json for integration test...")
        with open(fares_path, "r", encoding="utf-8") as f:
            real_fares = json.load(f)
        total = sum(len(v) for v in real_fares.values())
        print(f"  Entries in file: {total}")
        # Try to look up any pair
        first_from = next(iter(real_fares))
        first_to = next(iter(real_fares[first_from]))
        r = lookup_fare(real_fares, first_from, first_to)
        assert r is not None, "Real lookup failed"
        r_rev = lookup_fare(real_fares, first_to, first_from)
        assert r_rev is not None, "Real reverse lookup failed"
        assert r["fare"] == r_rev["fare"], "Real fares not symmetric after mirror"
        print(f"  [PASS] Real data: {first_from}<->{first_to} fare={r['fare']} (symmetric)")
    else:
        print("  [SKIP] data/fares.json not found, skipping real data test")

    print("\nAll tests passed!")


if __name__ == "__main__":
    _self_test()
