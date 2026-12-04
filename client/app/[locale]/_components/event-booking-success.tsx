"use client";

import { useEffect } from "react";
import { useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { CheckCircle, Receipt } from "lucide-react";
import { Link } from "@/i18n/navigation";
import { useCheckoutSession } from "@/lib/checkout/use-checkout-session";
import { forgetHold } from "@/lib/events/hold-storage";
import { CheckoutSpinner, CheckoutStatusPanel } from "./checkout-status-panel";

export function EventBookingSuccess() {
  const t = useTranslations("events.success");
  const format = useFormatter();
  const searchParams = useSearchParams();
  const { state, reload } = useCheckoutSession(searchParams.get("session_id"));

  // The hold became a paid booking: nothing for the booking page to release.
  useEffect(() => {
    if (state.status === "paid") forgetHold();
  }, [state.status]);

  let content: React.ReactNode;
  if (state.status === "loading") {
    content = <CheckoutSpinner />;
  } else if (state.status === "refunded") {
    content = (
      <CheckoutStatusPanel title={t("refundedTitle")} body={t("refundedBody")} actionHref="/events" actionLabel={t("backToEvents")} />
    );
  } else if (state.status === "unpaid") {
    content = (
      <CheckoutStatusPanel title={t("notPaidTitle")} body={t("notPaidBody")} actionHref="/events" actionLabel={t("backToEvents")} />
    );
  } else if (state.status === "forbidden") {
    content = (
      <CheckoutStatusPanel title={t("otherBrowserTitle")} body={t("otherBrowserBody")} actionHref="/" actionLabel={t("backToHome")} />
    );
  } else if (state.status === "notfound") {
    content = (
      <CheckoutStatusPanel title={t("notFoundTitle")} body={t("notFoundBody")} actionHref="/events" actionLabel={t("backToEvents")} />
    );
  } else if (state.status === "error") {
    content = (
      <CheckoutStatusPanel
        title={t("errorTitle")}
        body={t("errorBody")}
        actionHref="/"
        actionLabel={t("backToHome")}
        onRetry={reload}
        retryLabel={t("retry")}
      />
    );
  } else {
    const data = state.data;
    const [y, m, d] = (data.booking_date || "").split("-").map(Number);
    content = (
      <div data-testid="booking-confirmed">
        <div className="mx-auto flex h-20 w-20 items-center justify-center rounded-full bg-brand-sage/10">
          <CheckCircle className="h-10 w-10 text-brand-sage" strokeWidth={1.5} />
        </div>
        <span className="mt-6 block text-[10px] font-semibold uppercase tracking-[0.3em] text-brand-sage sm:text-xs">
          {t("eyebrow")}
        </span>
        <h1 className="mt-3 font-display text-4xl text-brand-maroon sm:text-5xl">{t("title")}</h1>
        <p className="mt-4 text-base text-brand-ink/60 sm:text-lg">{t("subtitle")}</p>

        <div className="mx-auto mt-10 max-w-sm rounded-2xl border border-brand-maroon/8 bg-white/60 p-6 text-left backdrop-blur-sm">
          {data.customer_name && <p className="text-sm font-semibold text-brand-ink">{data.customer_name}</p>}
          {data.booking_date && y && m && d && (
            <div className="mt-4 flex items-center justify-between border-t border-brand-maroon/5 pt-4">
              <span className="text-xs font-medium uppercase tracking-wider text-brand-ink/50">{t("date")}</span>
              <span className="text-sm text-brand-ink" data-testid="booking-date">
                {format.dateTime(new Date(y, m - 1, d), { dateStyle: "long" })}
              </span>
            </div>
          )}
          <div className="mt-4 flex items-center justify-between border-t border-brand-maroon/5 pt-4">
            <span className="text-xs font-medium uppercase tracking-wider text-brand-ink/50">{t("total")}</span>
            <span className="font-display text-2xl text-brand-maroon" data-testid="booking-total">
              £{Number(data.amount_total || 0).toFixed(2)}
            </span>
          </div>
        </div>

        <div className="mt-8 flex flex-col items-center gap-3 sm:flex-row sm:justify-center">
          {data.receipt_url && (
            <a
              href={data.receipt_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 rounded-full border-2 border-brand-maroon bg-white/60 px-6 py-3 text-sm font-semibold uppercase tracking-wider text-brand-maroon backdrop-blur-sm transition-all duration-300 hover:scale-[1.02] hover:bg-brand-maroon/5"
            >
              <Receipt size={16} /> {t("viewReceipt")}
            </a>
          )}
          <Link
            href="/"
            className="inline-flex items-center gap-2 rounded-full bg-brand-maroon px-6 py-3 text-sm font-semibold uppercase tracking-wider text-brand-cream shadow-[0_10px_25px_-8px_rgba(90,31,31,0.4)] transition-all duration-300 hover:scale-[1.02] hover:shadow-[0_15px_35px_-8px_rgba(90,31,31,0.55)]"
          >
            {t("backToHome")}
          </Link>
        </div>
      </div>
    );
  }

  return (
    <section className="relative bg-brand-cream pt-28 pb-20 sm:pt-36 sm:pb-28">
      <div className="mx-auto max-w-2xl px-6 text-center">{content}</div>
    </section>
  );
}
