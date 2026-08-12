import sqlite3 from "sqlite3";
import { promisify } from "node:util";
import path from "node:path";
import { fileURLToPath } from "node:url";

const backendDirectory = path.dirname(fileURLToPath(import.meta.url));
const defaultDatabasePath = path.resolve(
  backendDirectory,
  "..",
  "data",
  "metro_statistics.db",
);

/**
 * Open the generated statistics database as a read-only connection.
 * Set METRO_DB_PATH when the generated file is stored elsewhere.
 */
export function openDatabase() {
  const databasePath = process.env.METRO_DB_PATH
    ? path.resolve(process.env.METRO_DB_PATH)
    : defaultDatabasePath;

  const database = new sqlite3.Database(databasePath, sqlite3.OPEN_READONLY);
  return {
    path: databasePath,
    all: promisify(database.all.bind(database)),
    get: promisify(database.get.bind(database)),
    close: promisify(database.close.bind(database)),
  };
}

export { defaultDatabasePath };
