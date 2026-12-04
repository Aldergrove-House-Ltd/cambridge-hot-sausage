import fs from "node:fs";
import path from "node:path";

import { E2E_DIR } from "../../scripts/env.mjs";

interface Credentials {
  username: string;
  password: string;
  email: string;
}

/** Generated accounts that exist only in the E2E database (see seed.py). */
export const users = JSON.parse(fs.readFileSync(path.join(E2E_DIR, "fixtures", "test-users.json"), "utf8")) as {
  admin: Credentials;
  staffUi: Credentials;
  customer: Credentials;
  throttleVictim: { username: string };
};

export const ADMIN_STATE = path.join(E2E_DIR, ".state", "admin-storage.json");
