// Starts the Django backend for an E2E run, isolated from development data:
// a fresh SQLite database in e2e/.state, seeded from e2e/backend/seed.py,
// local media storage, stubbed Google Places / Nominatim, and Stripe in
// test mode only. Logs go to e2e/.state/backend.log.
import { spawn, spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

import {
  E2E_DIR, FRONTEND_URL, PORTS, PYTHON, RUN_ENV_FILE, SERVER_DIR, STATE_DIR, STUBS_URL,
  logFile, readDotenv,
} from "./env.mjs";

function fail(message) {
  console.error(`[e2e backend] ${message}`);
  process.exit(1);
}

// ── Stripe: test mode or nothing ─────────────────────────────────────────
// The key comes from E2E_STRIPE_SECRET_KEY, else server/.env. Its value is
// never printed; only its mode is checked.
const stripeKey = process.env.E2E_STRIPE_SECRET_KEY || readDotenv(path.join(SERVER_DIR, ".env")).STRIPE_SECRET_KEY || "";
if (!stripeKey.startsWith("sk_test_")) {
  fail(
    "Refusing to start: the Stripe secret key for this run is missing or is not a test-mode key " +
      "(it must start with sk_test_). Set E2E_STRIPE_SECRET_KEY, or STRIPE_SECRET_KEY in server/.env.",
  );
}
if (!fs.existsSync(PYTHON)) fail(`Python not found at ${PYTHON}. Create server/.venv or set E2E_PYTHON.`);

// ── Fresh state for this run ─────────────────────────────────────────────
fs.rmSync(STATE_DIR, { recursive: true, force: true });
for (const dir of ["media", "static", "dates"]) fs.mkdirSync(path.join(STATE_DIR, dir), { recursive: true });

const runEnv = {
  startedAt: new Date().toISOString(),
  secretKey: crypto.randomBytes(32).toString("hex"),
  internalToken: crypto.randomBytes(24).toString("hex"),
  // Tests sign simulated Stripe webhooks with this; the real one is unused.
  webhookSecret: `whsec_e2e${crypto.randomBytes(24).toString("hex")}`,
};
fs.writeFileSync(RUN_ENV_FILE, JSON.stringify(runEnv, null, 2));

// Every setting is given explicitly: python-decouple falls back to
// server/.env for anything unset, and that file points at real services
// (bucket storage, Redis, Google, production URLs).
const high = "100000/minute";
const settings = {
  DJANGO_SETTINGS_MODULE: "config.settings",
  PYTHONUNBUFFERED: "1",
  SECRET_KEY: runEnv.secretKey,
  DEBUG: "False",
  ALLOWED_HOSTS: "127.0.0.1,localhost",
  CORS_ALLOWED_ORIGINS: FRONTEND_URL,
  CSRF_TRUSTED_ORIGINS: FRONTEND_URL,
  DATABASE_URL: "",
  SQLITE_PATH: path.join(STATE_DIR, "e2e.sqlite3"),
  REDIS_URL: "",
  STATIC_ROOT: path.join(STATE_DIR, "static"),
  MEDIA_ROOT: path.join(STATE_DIR, "media"),
  BUCKET_ENDPOINT: "",
  BUCKET_ACCESS_KEY: "",
  BUCKET_SECRET_KEY: "",
  BUCKET_NAME: "",
  RESEND_API_KEY: "",
  STRIPE_SECRET_KEY: stripeKey,
  STRIPE_WEBHOOK_SECRET: runEnv.webhookSecret,
  FRONTEND_URL,
  INTERNAL_API_TOKEN: runEnv.internalToken,
  TRUSTED_PROXY_COUNT: "1",
  NOMINATIM_URL: `${STUBS_URL}/nominatim/reverse`,
  GOOGLE_PLACES_API_KEY: "e2e-stub-key",
  GOOGLE_PLACES_DETAILS_URL: `${STUBS_URL}/places`,
  GOOGLE_PLACE_ID: "e2e-test-place",
  GOOGLE_REVIEWS_CACHE_SECONDS: "3600",
  GOOGLE_REVIEWS_STALE_SECONDS: "7200",
  GOOGLE_PLACES_MONTHLY_CAP: "1000",
  // Every browser in the run reaches Django from 127.0.0.1 through the Next
  // proxy, so per-IP limits are raised. The per-username login limit stays
  // low: tests/auth.spec.ts checks it with a username nobody else uses.
  THROTTLE_ANON: high,
  THROTTLE_USER: high,
  THROTTLE_GOOGLE_REVIEWS: high,
  THROTTLE_CONTACT: high,
  THROTTLE_NEWSLETTER: high,
  THROTTLE_PRODUCT_REVIEW: high,
  THROTTLE_CHECKOUT: high,
  THROTTLE_EVENTS_HOLD: high,
  THROTTLE_EVENTS_BOOK: high,
  THROTTLE_EVENTS_PRICE: high,
  THROTTLE_LOGIN: high,
  THROTTLE_LOGIN_USERNAME: "5/minute",
};
const djangoEnv = { ...process.env, ...settings };

// Tests run e2e/backend/fixtures.py against the same database; they get the
// same settings, minus the Stripe key (fixtures never call Stripe).
fs.writeFileSync(
  path.join(STATE_DIR, "django-env.json"),
  JSON.stringify({ ...settings, STRIPE_SECRET_KEY: "" }, null, 2),
);

const log = logFile("backend.log");
function run(args, label) {
  const result = spawnSync(PYTHON, args, { cwd: SERVER_DIR, env: djangoEnv, stdio: ["ignore", log, log] });
  if (result.status !== 0) fail(`${label} failed (see e2e/.state/backend.log)`);
}

run(["manage.py", "migrate", "--noinput"], "migrate");
run([path.join(E2E_DIR, "backend", "seed.py")], "seed");

const server = spawn(
  PYTHON,
  ["manage.py", "runserver", `127.0.0.1:${PORTS.backend}`, "--noreload", "--insecure"],
  { cwd: SERVER_DIR, env: djangoEnv, stdio: ["ignore", log, log] },
);
const stop = () => server.kill("SIGTERM");
process.on("SIGTERM", stop);
process.on("SIGINT", stop);
process.on("exit", stop);
server.on("exit", (code) => process.exit(code ?? 0));
