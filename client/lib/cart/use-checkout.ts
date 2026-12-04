"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { useCart } from "@/lib/cart/context";

interface CheckoutErrorBody {
  error?: string;
  variant_id?: number;
  available?: number;
}

/**
 * Starts a Stripe checkout for the current cart.
 *
 * - One request at a time: double clicks (or a click while the first
 *   request is in flight) do nothing, and the button stays disabled while
 *   the browser leaves for Stripe.
 * - When there isn't enough stock the cart is corrected to what's left and
 *   the customer is told, instead of the button silently doing nothing.
 * - Coming back with the browser's back button (page restored from the
 *   back/forward cache) re-enables the button.
 */
export function useCheckout() {
  const t = useTranslations("cart.page");
  const locale = useLocale();
  const { items, updateQuantity } = useCart();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);

  useEffect(() => {
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) {
        inFlight.current = false;
        setPending(false);
      }
    };
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  const startCheckout = useCallback(async () => {
    if (inFlight.current || items.length === 0) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/orders/checkout", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          locale,
          items: items.map((i) => ({ variant_id: i.variantId, quantity: i.quantity })),
        }),
      });
      const data = (await res.json().catch(() => ({}))) as CheckoutErrorBody & { url?: string };
      if (res.ok && data.url) {
        window.location.assign(data.url);
        return; // keep the button disabled while the browser navigates
      }
      if (res.status === 409 && typeof data.variant_id === "number" && typeof data.available === "number") {
        const item = items.find((i) => i.variantId === data.variant_id);
        const name = item ? `${item.productName} — ${item.variantName}` : "";
        updateQuantity(data.variant_id, data.available);
        setError(
          data.available > 0
            ? t("onlyLeft", { count: data.available, name })
            : t("outOfStock", { name }),
        );
      } else if (res.status === 429) {
        setError(t("tooManyAttempts"));
      } else {
        setError(t("checkoutError"));
      }
    } catch {
      setError(t("checkoutError"));
    }
    inFlight.current = false;
    setPending(false);
  }, [items, locale, t, updateQuantity]);

  return { startCheckout, pending, error };
}
