#!/usr/bin/env python3
"""Build ``data/metro_statistics.db`` from the current JSON inputs.

This is the public generator entry point. It delegates to the implementation
in ``build_statistics_db.py`` and intentionally permits route-only station
codes: a few current paths refer to stations not yet defined in stations.json.
Those rows remain queryable and their unknown fares are NULL.
"""

import build_statistics_db as generator


# ``journeys`` still requires known endpoint codes. A stop is allowed to use a
# route-only code until it is added to stations.json.
generator.SCHEMA = generator.SCHEMA.replace(
    "station_code TEXT REFERENCES stations(code)", "station_code TEXT"
)

if __name__ == "__main__":
    generator.main()
