import fs from "node:fs";
import path from "node:path";

import { STATE_DIR } from "../../scripts/env.mjs";

/** YYYY-MM-DD for "today + n days" in UTC (the backend's booking calendar). */
export function isoInDays(days: number): string {
  const d = new Date();
  d.setUTCHours(12, 0, 0, 0);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/**
 * A booking date no other test in this run uses. Parallel workers claim a
 * date by creating a directory for it (atomic), so slots never clash.
 */
export function claimDate(fromDays = 7): string {
  const dir = path.join(STATE_DIR, "dates");
  fs.mkdirSync(dir, { recursive: true });
  for (let n = fromDays; n < fromDays + 300; n++) {
    const iso = isoInDays(n);
    try {
      fs.mkdirSync(path.join(dir, iso));
      return iso;
    } catch {
      // taken by another test
    }
  }
  throw new Error("no free booking dates left");
}
