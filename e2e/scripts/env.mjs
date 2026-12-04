// Shared locations and ports for the E2E servers and tests.
//
// Everything the run creates lives in e2e/.state (gitignored): the SQLite
// database, uploaded media, logs and the per-run secrets. The developer's own
// server/db.sqlite3, server/media and client/.next are never touched.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const E2E_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const REPO_DIR = path.resolve(E2E_DIR, "..");
export const SERVER_DIR = path.join(REPO_DIR, "server");
export const CLIENT_DIR = path.join(REPO_DIR, "client");
export const STATE_DIR = path.join(E2E_DIR, ".state");
export const RUN_ENV_FILE = path.join(STATE_DIR, "run-env.json");

const port = (name, fallback) => Number(process.env[name] || fallback);
// Deliberately not 3000/8000, so a dev server can keep running alongside.
export const PORTS = {
  backend: port("E2E_BACKEND_PORT", 8100),
  frontend: port("E2E_FRONTEND_PORT", 3100),
  stubs: port("E2E_STUBS_PORT", 8199),
};
export const BACKEND_URL = `http://127.0.0.1:${PORTS.backend}`;
export const FRONTEND_URL = `http://localhost:${PORTS.frontend}`;
export const STUBS_URL = `http://127.0.0.1:${PORTS.stubs}`;
export const PYTHON = process.env.E2E_PYTHON || path.join(SERVER_DIR, ".venv", "bin", "python");
export const NEXT_DIST_DIR = ".next-e2e";

/** The secrets generated for this run by scripts/backend.mjs. */
export function readRunEnv() {
  return JSON.parse(fs.readFileSync(RUN_ENV_FILE, "utf8"));
}

/** Parse KEY=VALUE lines (no expansion), as python-decouple does. */
export function readDotenv(file) {
  const values = {};
  if (!fs.existsSync(file)) return values;
  for (const raw of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const at = line.indexOf("=");
    let value = line.slice(at + 1).trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    values[line.slice(0, at).trim()] = value;
  }
  return values;
}

export function logFile(name) {
  fs.mkdirSync(STATE_DIR, { recursive: true });
  return fs.openSync(path.join(STATE_DIR, name), "a");
}
