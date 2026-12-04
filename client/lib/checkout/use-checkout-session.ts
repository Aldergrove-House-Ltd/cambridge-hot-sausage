"use client";

import { useCallback, useEffect, useState } from "react";

export interface CheckoutSessionData {
  type: "shop_order" | "event_booking" | "";
  customer_name: string;
  customer_email: string;
  amount_total: number;
  currency: string;
  payment_status: string;
  receipt_url: string;
  fulfilment: "fulfilled" | "already_fulfilled" | "unpaid" | "refunded" | "error" | "ignored";
  order_reference?: string;
  booking_date?: string;
}

export type CheckoutSessionState =
  | { status: "loading" }
  | { status: "paid"; data: CheckoutSessionData }
  | { status: "refunded"; data: CheckoutSessionData }
  | { status: "unpaid"; data: CheckoutSessionData }
  | { status: "forbidden" }
  | { status: "notfound" }
  | { status: "error" };

/**
 * Loads the result of a Stripe checkout for a thank-you page.
 *
 * The page must not claim success on its own: only a session the server
 * confirms as paid counts (anyone can open /checkout/success?session_id=…).
 */
export function useCheckoutSession(sessionId: string | null) {
  // Each (session, attempt) pair is one load; "Try again" bumps the attempt.
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; state: CheckoutSessionState } | null>(null);
  const key = `${sessionId ?? ""}#${attempt}`;

  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    fetchCheckoutState(sessionId).then((state) => {
      if (active) setResult({ key, state });
    });
    return () => {
      active = false;
    };
  }, [sessionId, key]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  const state: CheckoutSessionState = !sessionId
    ? { status: "notfound" }
    : result?.key === key
      ? result.state
      : { status: "loading" };

  return { state, reload };
}

async function fetchCheckoutState(sessionId: string): Promise<CheckoutSessionState> {
  try {
    const res = await fetch(`/api/v1/orders/session?session_id=${encodeURIComponent(sessionId)}`);
    if (res.status === 403) return { status: "forbidden" };
    if (res.status === 404 || res.status === 400) return { status: "notfound" };
    if (!res.ok) return { status: "error" };
    const data = (await res.json()) as CheckoutSessionData;
    if (data.fulfilment === "refunded") return { status: "refunded", data };
    if (data.payment_status === "paid" || data.payment_status === "no_payment_required") {
      return { status: "paid", data };
    }
    return { status: "unpaid", data };
  } catch {
    return { status: "error" };
  }
}
