"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { ArrowRight, Info, Lock, Minus, Plus, ShoppingBag, Trash2 } from "lucide-react";
import { Link } from "@/i18n/navigation";
import { useCart } from "@/lib/cart/context";
import { useCheckout } from "@/lib/cart/use-checkout";
import { dropQueryParams } from "@/lib/navigation/drop-query-params";

/**
 * Stripe's "back" link returns here with ?checkout=cancelled. Release the
 * abandoned session's stock reservation straight away (instead of when the
 * session lapses) and tell the customer their cart is intact.
 *
 * The query is read from window.location inside the effect (not with
 * useSearchParams) so the page still renders on the server.
 */
function useCancelledCheckoutNotice() {
  const [cancelled, setCancelled] = useState(false);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("checkout") !== "cancelled") return;
    dropQueryParams("checkout");
    fetch("/api/v1/orders/checkout/cancel", { method: "POST" })
      .catch(() => {})
      .finally(() => setCancelled(true));
  }, []);

  return cancelled;
}

export function CartView() {
  const t = useTranslations("cart.page");
  const { items, totalItems, subtotal, removeItem, updateQuantity } = useCart();
  const { startCheckout, pending, error } = useCheckout();
  const cancelled = useCancelledCheckoutNotice();
  const notice = cancelled ? (
    <p
      role="status"
      data-testid="checkout-cancelled"
      className="mx-auto mb-8 flex max-w-xl items-center justify-center gap-2 rounded-2xl border border-brand-maroon/10 bg-white/70 px-5 py-3 text-sm text-brand-ink/70"
    >
      <Info size={16} className="shrink-0 text-brand-maroon/60" />
      {t("cancelled")}
    </p>
  ) : null;

  if (totalItems === 0) {
    return (
      <section className="relative bg-brand-cream pt-28 pb-20 sm:pt-36 sm:pb-28">
        <div className="mx-auto max-w-2xl px-6 text-center">
          {notice}
          {error && (
            <p role="alert" className="mb-8 text-sm font-medium text-red-700">
              {error}
            </p>
          )}
          <div className="mx-auto flex h-24 w-24 items-center justify-center rounded-full bg-brand-maroon/5">
            <ShoppingBag className="h-12 w-12 text-brand-maroon/20" strokeWidth={1.2} />
          </div>
          <h1 className="mt-8 font-display text-3xl text-brand-maroon sm:text-4xl">
            {t("title")}
          </h1>
          <p className="mt-4 text-base text-brand-ink/50">{t("empty")}</p>
          <Link
            href="/shop"
            className="mt-8 inline-flex items-center gap-2 rounded-full bg-brand-maroon px-8 py-4 text-sm font-semibold uppercase tracking-wider text-brand-cream shadow-[0_15px_35px_-12px_rgba(90,31,31,0.5)] transition-all duration-300 hover:scale-[1.02] hover:shadow-[0_20px_45px_-12px_rgba(90,31,31,0.65)]"
          >
            {t("continueShopping")}
          </Link>
        </div>
      </section>
    );
  }

  return (
    <section className="relative bg-brand-cream pt-28 pb-20 sm:pt-36 sm:pb-28">
      <div className="mx-auto max-w-5xl px-6">
        {notice}
        {/* Header */}
        <div className="flex items-end justify-between">
          <div>
            <span className="text-[10px] font-semibold uppercase tracking-[0.3em] text-brand-sage sm:text-xs">
              {t("eyebrow")}
            </span>
            <h1 className="mt-2 font-display text-3xl text-brand-maroon sm:text-4xl lg:text-5xl">
              {t("title")}
            </h1>
          </div>
          <span className="text-sm text-brand-ink/40">
            {totalItems} {totalItems === 1 ? t("item") : t("item") + "s"}
          </span>
        </div>

        <div className="mt-10 grid gap-8 lg:grid-cols-3">
          {/* Items column */}
          <div className="space-y-3 lg:col-span-2">
            {items.map((item) => (
              <div
                key={item.variantId}
                className="group flex gap-4 rounded-2xl border border-brand-maroon/6 bg-white/70 p-4 backdrop-blur-sm transition-[border-color,box-shadow] duration-500 hover:border-brand-maroon/15 hover:shadow-[0_8px_30px_-10px_rgba(90,31,31,0.08)] sm:gap-5 sm:p-5"
              >
                {/* Image */}
                <Link
                  href={`/shop/${item.productSlug}`}
                  className="h-20 w-20 flex-shrink-0 overflow-hidden rounded-xl bg-brand-cream/80 transition-transform duration-500 group-hover:scale-[1.03] sm:h-28 sm:w-28"
                >
                  {item.image ? (
                    <img src={item.image} alt={item.productName} className="h-full w-full object-cover" />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center">
                      <span className="font-display text-3xl text-brand-maroon/10">
                        {item.productName.charAt(0)}
                      </span>
                    </div>
                  )}
                </Link>

                {/* Info */}
                <div className="flex min-w-0 flex-1 flex-col justify-between">
                  <div>
                    <Link
                      href={`/shop/${item.productSlug}`}
                      className="text-sm font-semibold text-brand-ink transition-colors hover:text-brand-maroon sm:text-base"
                    >
                      {item.productName}
                    </Link>
                    <p className="mt-0.5 text-xs text-brand-ink/40">{item.variantName}</p>
                  </div>

                  <div className="mt-3 flex items-end justify-between">
                    {/* Quantity */}
                    <div className="flex items-center gap-1 rounded-full border border-brand-maroon/10 bg-brand-cream/50 px-0.5">
                      <button
                        type="button"
                        onClick={() => updateQuantity(item.variantId, item.quantity - 1)}
                        aria-label={t("decrease")}
                        className="inline-flex h-10 w-10 items-center justify-center rounded-full text-brand-ink/50 transition-colors hover:bg-brand-maroon/10 hover:text-brand-maroon"
                      >
                        <Minus size={14} />
                      </button>
                      <span className="w-6 text-center text-sm font-semibold tabular-nums text-brand-ink">
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        onClick={() => updateQuantity(item.variantId, item.quantity + 1)}
                        aria-label={t("increase")}
                        className="inline-flex h-10 w-10 items-center justify-center rounded-full text-brand-ink/50 transition-colors hover:bg-brand-maroon/10 hover:text-brand-maroon"
                      >
                        <Plus size={14} />
                      </button>
                    </div>

                    {/* Price + remove */}
                    <div className="flex items-center gap-4">
                      <span className="font-display text-xl text-brand-maroon">
                        £{(parseFloat(item.price) * item.quantity).toFixed(2)}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeItem(item.variantId)}
                        className="text-brand-ink/20 transition-colors hover:text-red-500"
                        aria-label={t("remove")}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ))}

            {/* Continue shopping */}
            <Link
              href="/shop"
              className="mt-2 inline-flex items-center gap-1.5 text-sm font-medium text-brand-ink/40 transition-colors hover:text-brand-maroon"
            >
              {t("continueShopping")}
            </Link>
          </div>

          {/* Summary column — sticky */}
          <div className="lg:sticky lg:top-28 lg:self-start">
            <div className="rounded-2xl border border-brand-maroon/8 bg-white/70 p-6 backdrop-blur-sm sm:p-8">
              <h2 className="text-xs font-semibold uppercase tracking-[0.25em] text-brand-ink/50">
                {t("subtotal")}
              </h2>

              <div className="mt-4 space-y-3 border-t border-brand-maroon/5 pt-4">
                {items.map((item) => (
                  <div key={item.variantId} className="flex items-center justify-between text-xs">
                    <span className="truncate text-brand-ink/50">
                      {item.productName} <span className="text-brand-ink/30">x{item.quantity}</span>
                    </span>
                    <span className="ml-2 tabular-nums text-brand-ink/70">
                      £{(parseFloat(item.price) * item.quantity).toFixed(2)}
                    </span>
                  </div>
                ))}
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-brand-maroon/5 pt-4">
                <span className="text-sm font-medium text-brand-ink/60">{t("total")}</span>
                <span className="font-display text-3xl text-brand-maroon">
                  £{subtotal.toFixed(2)}
                </span>
              </div>
              <p className="mt-1 text-right text-[10px] text-brand-ink/30">{t("shipping")}</p>

              <button
                type="button"
                onClick={startCheckout}
                disabled={pending}
                aria-busy={pending}
                data-testid="cart-checkout"
                className="group mt-6 flex w-full items-center justify-center gap-2.5 rounded-full bg-brand-maroon px-8 py-4 text-sm font-semibold uppercase tracking-wider text-brand-cream shadow-[0_15px_35px_-12px_rgba(90,31,31,0.5)] transition-all duration-300 ease-out hover:scale-[1.02] hover:shadow-[0_20px_45px_-12px_rgba(90,31,31,0.65)] active:scale-100 disabled:cursor-wait disabled:opacity-70 disabled:hover:scale-100"
              >
                {pending ? t("redirecting") : t("checkout")}
                <ArrowRight size={16} className="transition-transform duration-300 group-hover:translate-x-1" />
              </button>

              {error && (
                <p role="alert" data-testid="checkout-error" className="mt-3 text-center text-sm font-medium text-red-700">
                  {error}
                </p>
              )}

              <p className="mt-3 flex items-center justify-center gap-1.5 text-[10px] text-brand-ink/25">
                <Lock size={10} />
                {t("secureBadge")}
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
