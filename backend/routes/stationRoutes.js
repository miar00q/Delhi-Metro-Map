import { Router } from "express";

const DEFAULT_LIMIT = 20;
const MAX_LIMIT = 100;

function parseLimit(value) {
  if (value === undefined) return DEFAULT_LIMIT;
  const limit = Number.parseInt(value, 10);
  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_LIMIT) return null;
  return limit;
}

/** Build the station-autocomplete API. */
export function createStationRouter(database) {
  const router = Router();

  // GET /api/stations?q=kashmere&limit=20
  // The station code is the value the frontend should retain after selection.
  router.get("/", async (request, response, next) => {
    const query = String(request.query.q ?? "").trim();
    const limit = parseLimit(request.query.limit);
    if (limit === null) {
      return response.status(400).json({ error: "limit must be an integer between 1 and 100" });
    }
    if (query.length > 100) {
      return response.status(400).json({ error: "q must be 100 characters or fewer" });
    }

    try {
      const pattern = `%${query.replaceAll("%", "\\%").replaceAll("_", "\\_")}%`;
      const rows = await database.all(
        `SELECT code, name, interchange
         FROM stations
         WHERE code LIKE ? ESCAPE '\\' COLLATE NOCASE
            OR name LIKE ? ESCAPE '\\' COLLATE NOCASE
         ORDER BY
           CASE WHEN code = ? COLLATE NOCASE THEN 0
                WHEN name = ? COLLATE NOCASE THEN 1
                WHEN code LIKE ? ESCAPE '\\' COLLATE NOCASE THEN 2
                ELSE 3 END,
           name COLLATE NOCASE
         LIMIT ?`,
        [pattern, pattern, query, query, `${query.replaceAll("%", "\\%").replaceAll("_", "\\_")}%`, limit],
      );
      if (rows.length === 0) return response.json({ stations: [] });

      const codes = rows.map((row) => row.code);
      const placeholders = codes.map(() => "?").join(", ");
      const lineRows = await database.all(
        `SELECT code, line_key, line_no, sequence
         FROM station_lines WHERE code IN (${placeholders})
         ORDER BY code, line_no, sequence`,
        codes,
      );
      const linesByCode = new Map();
      for (const line of lineRows) {
        const lines = linesByCode.get(line.code) ?? [];
        lines.push({ lineKey: line.line_key, lineNo: line.line_no, sequence: line.sequence });
        linesByCode.set(line.code, lines);
      }

      return response.json({
        stations: rows.map((station) => ({
          code: station.code,
          name: station.name,
          interchange: Boolean(station.interchange),
          lines: linesByCode.get(station.code) ?? [],
        })),
      });
    } catch (error) {
      return next(error);
    }
  });

  return router;
}
