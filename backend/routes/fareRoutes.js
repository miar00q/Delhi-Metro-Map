import { Router } from "express";

function requiredCode(value, name, response) {
  const code = String(value ?? "").trim().toUpperCase();
  if (!code || code.length > 30) {
    response.status(400).json({ error: `${name} must be a valid station code` });
    return null;
  }
  return code;
}

/** Build the route and price-hop API. */
export function createFareRouter(database) {
  const router = Router();

  // GET /api/journeys?from=HDNR&to=SPBI
  router.get("/", async (request, response, next) => {
    const from = requiredCode(request.query.from, "from", response);
    if (!from) return;
    const to = requiredCode(request.query.to, "to", response);
    if (!to) return;
    if (from === to) {
      return response.status(400).json({ error: "from and to must be different stations" });
    }

    try {
      const journey = await database.get(
        `SELECT j.origin_code, j.destination_code, j.from_name, j.to_name,
                j.declared_station_count, j.stop_count, j.total_seconds,
                j.computed_total_seconds, j.total_fare,
                origin.name AS origin_name, destination.name AS destination_name
         FROM journeys AS j
         JOIN stations AS origin ON origin.code = j.origin_code
         JOIN stations AS destination ON destination.code = j.destination_code
         WHERE j.origin_code = ? AND j.destination_code = ?`,
        [from, to],
      );
      if (!journey) {
        return response.status(404).json({
          error: "No route data is available for this station pair yet",
          from,
          to,
        });
      }

      const priceHops = await database.all(
        `SELECT stop_index, station_code, station_name, line_no, line_name,
                segment_index, transfer_before_seconds,
                travel_seconds_from_previous, arrival_seconds, fare,
                fare_available, fare_path_complete, is_price_hop
         FROM price_hops
         WHERE origin_code = ? AND destination_code = ?
         ORDER BY stop_index`,
        [from, to],
      );

      return response.json({
        journey: {
          from: { code: journey.origin_code, name: journey.origin_name },
          to: { code: journey.destination_code, name: journey.destination_name },
          stationCount: journey.declared_station_count ?? journey.stop_count,
          totalFare: journey.total_fare,
          // Use the computed value: it includes transfer time assigned to stops.
          totalTimeSeconds: journey.computed_total_seconds,
          sourceTotalTimeSeconds: journey.total_seconds,
        },
        // The final destination is always present. Fare is null when this input
        // pair has not yet been added to fares.json.
        priceHops: priceHops.map((hop) => ({
          stopIndex: hop.stop_index,
          station: { code: hop.station_code, name: hop.station_name },
          line: { number: hop.line_no, name: hop.line_name },
          segmentIndex: hop.segment_index,
          fare: hop.fare_available ? hop.fare : null,
          fareAvailable: Boolean(hop.fare_available),
          farePathComplete: Boolean(hop.fare_path_complete),
          isPriceHop: Boolean(hop.is_price_hop),
          arrivalTimeSeconds: hop.arrival_seconds,
          transferBeforeSeconds: hop.transfer_before_seconds,
          travelFromPreviousSeconds: hop.travel_seconds_from_previous,
        })),
      });
    } catch (error) {
      return next(error);
    }
  });

  return router;
}
