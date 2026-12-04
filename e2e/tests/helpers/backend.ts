import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";

import { E2E_DIR, PYTHON, STATE_DIR, readRunEnv } from "../../scripts/env.mjs";

const run = promisify(execFile);
let settings: Record<string, string> | null = null;

/**
 * Arrange or inspect E2E data through e2e/backend/fixtures.py (same database
 * and settings as the running backend). Tests act through the browser; this
 * only sets the scene and reads what the UI doesn't show.
 */
export async function fixture<T = unknown>(command: string, args: Record<string, unknown> = {}): Promise<T> {
  settings ??= JSON.parse(fs.readFileSync(path.join(STATE_DIR, "django-env.json"), "utf8"));
  const { stdout } = await run(PYTHON, [path.join(E2E_DIR, "backend", "fixtures.py"), command, JSON.stringify(args)], {
    env: { ...process.env, ...settings },
    maxBuffer: 10 * 1024 * 1024,
  });
  const lines = stdout.trim().split("\n");
  return JSON.parse(lines[lines.length - 1]) as T;
}

export interface CreatedProduct {
  id: number;
  slug: string;
  name: string;
  variant_id: number;
  sku: string;
}

export interface VariantState {
  stock: number;
  available: number;
  price: string;
  checkouts_started: number;
  checkouts_open: number;
  reserved: number;
  orders: number;
}

export interface OrderRow {
  id: string;
  short_id: string;
  status: string;
  session_id: string;
  email: string;
  subtotal: string;
  shipping: string;
  total: string;
  items: { sku: string; quantity: number; unit_price: string }[];
}

export interface BookingRow {
  id: string;
  short_id: string;
  date: string;
  slot: string | null;
  status: string;
  session_id: string;
  price: string | null;
  email: string;
  hold_token: string;
}

export const createProduct = (args: { name?: string; price?: string; stock?: number; description?: string } = {}) =>
  fixture<CreatedProduct>("create-product", args);
export const variantState = (id: number) => fixture<VariantState>("variant", { id });
export const ordersFor = (args: { session_id?: string; email?: string; sku?: string }) => fixture<OrderRow[]>("orders", args);
export const bookingsFor = (args: { date?: string; email?: string; session_id?: string }) =>
  fixture<BookingRow[]>("bookings", args);

/** Secrets generated for this run (the simulated-webhook signing secret). */
export const runEnv = () => readRunEnv() as { webhookSecret: string; internalToken: string };

/** Every secret this run generated, for checking none of them leak. */
export const readRunSecrets = () => readRunEnv() as { webhookSecret: string; internalToken: string; secretKey: string };
