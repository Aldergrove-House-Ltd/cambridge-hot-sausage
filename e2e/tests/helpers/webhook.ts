import crypto from "node:crypto";

import type { APIRequestContext, APIResponse } from "@playwright/test";

import { runEnv } from "./backend";

/**
 * Stripe → site webhooks. There is no page for these: Stripe's servers call
 * POST /api/v1/orders/webhook. The run's backend trusts a dedicated signing
 * secret (e2e/.state/run-env.json), so the suite can play Stripe without the
 * Stripe CLI, and play an attacker who doesn't know the secret.
 */
export function checkoutEvent(type: string, session: { id: string; metadata: Record<string, string> }) {
  return JSON.stringify({
    id: `evt_e2e_${crypto.randomBytes(8).toString("hex")}`,
    object: "event",
    type,
    created: Math.floor(Date.now() / 1000),
    livemode: false,
    data: { object: { object: "checkout.session", payment_status: "paid", status: "complete", ...session } },
  });
}

/** A Stripe-Signature header: t=<unix time>,v1=<HMAC-SHA256 of "t.payload">. */
export function sign(payload: string, options: { secret?: string; timestamp?: number } = {}): string {
  const timestamp = options.timestamp ?? Math.floor(Date.now() / 1000);
  const secret = options.secret ?? runEnv().webhookSecret;
  const v1 = crypto.createHmac("sha256", secret).update(`${timestamp}.${payload}`).digest("hex");
  return `t=${timestamp},v1=${v1}`;
}

/** Deliver a webhook through the public site, as Stripe would. */
export function deliver(request: APIRequestContext, payload: string, signature: string): Promise<APIResponse> {
  return request.post("/api/v1/orders/webhook", {
    data: payload,
    headers: { "Content-Type": "application/json", "Stripe-Signature": signature },
  });
}
