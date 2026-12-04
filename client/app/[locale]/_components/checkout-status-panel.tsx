"use client";

import { AlertCircle, RotateCcw } from "lucide-react";
import { Link } from "@/i18n/navigation";

/** A non-success outcome on a thank-you page (not paid, not found, …). */
export function CheckoutStatusPanel({
  title,
  body,
  actionHref,
  actionLabel,
  onRetry,
  retryLabel,
}: {
  title: string;
  body: string;
  actionHref: string;
  actionLabel: string;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <div role="status" data-testid="checkout-status">
      <div className="mx-auto flex h-20 w-20 items-center justify-center rounded-full bg-brand-maroon/5">
        <AlertCircle className="h-10 w-10 text-brand-maroon/60" strokeWidth={1.5} />
      </div>
      <h1 className="mt-6 font-display text-3xl text-brand-maroon sm:text-4xl">{title}</h1>
      <p className="mx-auto mt-4 max-w-md text-base text-brand-ink/60">{body}</p>
      <div className="mt-8 flex flex-col items-center gap-3 sm:flex-row sm:justify-center">
        {onRetry && retryLabel && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-2 rounded-full border-2 border-brand-maroon bg-white/60 px-6 py-3 text-sm font-semibold uppercase tracking-wider text-brand-maroon transition-all duration-300 hover:scale-[1.02] hover:bg-brand-maroon/5"
          >
            <RotateCcw size={16} /> {retryLabel}
          </button>
        )}
        <Link
          href={actionHref}
          className="inline-flex items-center gap-2 rounded-full bg-brand-maroon px-6 py-3 text-sm font-semibold uppercase tracking-wider text-brand-cream shadow-[0_10px_25px_-8px_rgba(90,31,31,0.4)] transition-all duration-300 hover:scale-[1.02]"
        >
          {actionLabel}
        </Link>
      </div>
    </div>
  );
}

export function CheckoutSpinner() {
  return (
    <div className="flex items-center justify-center py-20" aria-busy="true">
      <div className="h-8 w-8 animate-spin rounded-full border-2 border-brand-maroon/20 border-t-brand-maroon" />
    </div>
  );
}
