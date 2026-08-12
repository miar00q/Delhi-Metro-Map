import cors from "cors";
import express from "express";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { openDatabase } from "./database.js";
import { createFareRouter } from "./routes/fareRoutes.js";
import { createStationRouter } from "./routes/stationRoutes.js";

const backendDirectory = path.dirname(fileURLToPath(import.meta.url));
const frontendDirectory = path.resolve(backendDirectory, "..", "frontend", "dist");
const port = Number.parseInt(process.env.PORT ?? "3000", 10);
const database = openDatabase();
const app = express();

app.disable("x-powered-by");
app.use(cors());
app.use(express.json({ limit: "32kb" }));

app.get("/api/health", async (_request, response, next) => {
  try {
    const row = await database.get("SELECT value FROM metadata WHERE key = 'generated_at_utc'");
    response.json({ status: "ok", databaseGeneratedAt: row?.value ?? null });
  } catch (error) {
    next(error);
  }
});
app.use("/api/stations", createStationRouter(database));
app.use("/api/journeys", createFareRouter(database));

app.use(express.static(frontendDirectory));
app.get("*", (request, response, next) => {
  if (request.path.startsWith("/api/")) return next();
  response.sendFile(path.join(frontendDirectory, "index.html"), (error) => {
    if (error) next(error);
  });
});
app.use((error, _request, response, _next) => {
  console.error(error);
  response.status(500).json({ error: "The metro data service is temporarily unavailable" });
});

const server = app.listen(port, () => {
  console.log(`Delhi Metro API listening on http://localhost:${port}`);
});

async function stop() {
  server.close(async () => {
    await database.close().catch(() => {});
    process.exit(0);
  });
}
process.once("SIGINT", stop);
process.once("SIGTERM", stop);
