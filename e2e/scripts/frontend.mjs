// Builds and serves the production Next.js app for an E2E run.
//
// The build goes to client/.next-e2e (gitignored), separate from the
// developer's .next, with INTERNAL_API_URL pointing at the E2E backend
// (rewrites are fixed at build time). Set E2E_SKIP_BUILD=1 to reuse the
// last build when only tests changed. Logs go to e2e/.state/frontend.log.
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { BACKEND_URL, CLIENT_DIR, NEXT_DIST_DIR, PORTS, RUN_ENV_FILE, logFile, readRunEnv } from "./env.mjs";

function fail(message) {
  console.error(`[e2e frontend] ${message}`);
  process.exit(1);
}

// The backend script writes this before it starts serving.
for (let i = 0; i < 600 && !fs.existsSync(RUN_ENV_FILE); i++) await new Promise((r) => setTimeout(r, 100));
if (!fs.existsSync(RUN_ENV_FILE)) fail("backend did not start (no e2e/.state/run-env.json)");
const runEnv = readRunEnv();

const env = {
  ...process.env,
  NODE_ENV: "production",
  NEXT_TELEMETRY_DISABLED: "1",
  NEXT_DIST_DIR,
  INTERNAL_API_URL: BACKEND_URL,
  INTERNAL_API_TOKEN: runEnv.internalToken,
};
const distDir = path.join(CLIENT_DIR, NEXT_DIST_DIR);
const standalone = path.join(distDir, "standalone");
const log = logFile("frontend.log");

if (!process.env.E2E_SKIP_BUILD || !fs.existsSync(path.join(standalone, "server.js"))) {
  // `next build` adds "<distDir>/types/**/*.ts" to the tracked tsconfig.json;
  // put the developer's files back afterwards.
  const keep = ["tsconfig.json", "next-env.d.ts"].map((name) => {
    const file = path.join(CLIENT_DIR, name);
    return { file, content: fs.existsSync(file) ? fs.readFileSync(file) : null };
  });
  const result = spawnSync(process.execPath, ["node_modules/next/dist/bin/next", "build"], {
    cwd: CLIENT_DIR,
    env,
    stdio: ["ignore", log, log],
  });
  for (const { file, content } of keep) {
    if (content === null) fs.rmSync(file, { force: true });
    else if (!fs.existsSync(file) || !fs.readFileSync(file).equals(content)) fs.writeFileSync(file, content);
  }
  if (result.status !== 0) fail("next build failed (see e2e/.state/frontend.log)");

  // A standalone build leaves static assets and public/ for the host to copy.
  fs.cpSync(path.join(CLIENT_DIR, "public"), path.join(standalone, "public"), { recursive: true });
  fs.cpSync(path.join(distDir, "static"), path.join(standalone, NEXT_DIST_DIR, "static"), { recursive: true });
}

// Bind to "localhost", the host the browser uses. With a literal IP here the
// standalone server treats next-intl's locale rewrite (built for
// "localhost") as an external URL, proxies it to itself and every page
// 307-redirects to itself.
const server = spawn(process.execPath, [path.join(standalone, "server.js")], {
  cwd: standalone,
  env: { ...env, PORT: String(PORTS.frontend), HOSTNAME: "localhost" },
  stdio: ["ignore", log, log],
});
const stop = () => server.kill("SIGTERM");
process.on("SIGTERM", stop);
process.on("SIGINT", stop);
process.on("exit", stop);
server.on("exit", (code) => process.exit(code ?? 0));
