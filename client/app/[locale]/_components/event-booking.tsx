"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Calendar, Info, MapPin, Users, Send } from "lucide-react";
import { forgetHold, rememberHold, takeStoredHold } from "@/lib/events/hold-storage";
import { dropQueryParams } from "@/lib/navigation/drop-query-params";
import { EventCalendar } from "./event-calendar";
import { EventLocationPicker } from "./event-location-picker";

function releaseHold(token: string) {
  return fetch(`/api/v1/events/release?hold_token=${encodeURIComponent(token)}`, {
    method: "DELETE",
    keepalive: true,
  }).catch(() => {});
}

interface PriceResult {
  distance_miles: number;
  address: string;
  base_price: number;
  band_label: string;
  surcharge: number;
  total_price: number;
}

export function EventBooking() {
  const t = useTranslations("events");
  const locale = useLocale();

  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [selectedSlotId, setSelectedSlotId] = useState<number | null>(null);
  const [selectedSlotLabel, setSelectedSlotLabel] = useState<string>("");
  const [holdToken, setHoldToken] = useState<string | null>(null);
  const [holdExpiry, setHoldExpiry] = useState<string | null>(null);
  const [holdError, setHoldError] = useState("");
  const [location, setLocation] = useState<{ lat: number; lng: number } | null>(null);
  const [priceResult, setPriceResult] = useState<PriceResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [cancelled, setCancelled] = useState(false);
  const [calendarKey, setCalendarKey] = useState(0);
  const submittingRef = useRef(false);

  const locationRef = useRef<HTMLDivElement>(null);
  const formRef = useRef<HTMLDivElement>(null);

  // A fresh page gives back any hold this tab still has: one named by
  // Stripe's "back" link (?booking=cancelled&hold_token=…), or one left by a
  // reload / a return from Stripe that didn't restore the old page. Read from
  // window.location (not useSearchParams) so the page still renders on the
  // server.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const cancelledReturn = params.get("booking") === "cancelled";
    const tokens = new Set<string>();
    const stored = takeStoredHold();
    if (stored) tokens.add(stored);
    if (cancelledReturn) {
      const fromUrl = params.get("hold_token");
      if (fromUrl) tokens.add(fromUrl);
      dropQueryParams("booking", "hold_token");
    }
    if (!tokens.size && !cancelledReturn) return;
    Promise.all([...tokens].map(releaseHold)).finally(() => {
      if (cancelledReturn) setCancelled(true);
      setCalendarKey((k) => k + 1);
    });
  }, []);

  // Back/forward cache restores the page as it was (button "Processing…").
  useEffect(() => {
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) {
        submittingRef.current = false;
        setSubmitting(false);
      }
    };
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  // Hold a slot when selected
  const handleSlotSelect = useCallback(async (date: string, slotId: number, slotLabel: string) => {
    if (holdToken) {
      releaseHold(holdToken);
    }
    setCancelled(false);
    setSubmitError("");

    setSelectedDate(date);
    setSelectedSlotId(slotId);
    setSelectedSlotLabel(slotLabel);
    setHoldError("");

    try {
      const res = await fetch("/api/v1/events/hold", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date, time_slot_id: slotId }),
      });
      const data = await res.json();

      if (!res.ok) {
        setHoldError(
          res.status === 409 ? t("calendar.slotTaken") : res.status === 429 ? t("calendar.tooManyHolds") : data.error || t("calendar.holdFailed"),
        );
        setSelectedDate(null);
        setSelectedSlotId(null);
        setHoldToken(null);
        setHoldExpiry(null);
        setCalendarKey((k) => k + 1);
        return;
      }

      // hold_token is now server-generated to prevent inventory-locking abuse.
      setHoldToken(data.hold_token);
      setHoldExpiry(data.expires_at);
      rememberHold(data.hold_token);

      setTimeout(() => {
        locationRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 300);
    } catch {
      setHoldError(t("calendar.holdFailed"));
      setSelectedDate(null);
      setSelectedSlotId(null);
    }
  }, [holdToken, t]);

  // Leaving the page inside the app (not the redirect to Stripe, which
  // unloads the page without unmounting) releases the hold.
  useEffect(() => {
    return () => {
      if (holdToken) {
        releaseHold(holdToken);
        forgetHold(holdToken);
      }
    };
  }, [holdToken]);

  const handleLocationConfirm = useCallback((lat: number, lng: number, price: PriceResult) => {
    setLocation({ lat, lng });
    setPriceResult(price);
    setTimeout(() => {
      formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 300);
  }, []);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    // One request at a time: a double click must not open two payments.
    if (!holdToken || !location || !priceResult || submittingRef.current) return;

    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError("");
    const form = new FormData(e.currentTarget);

    try {
      const res = await fetch("/api/v1/events/book", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          hold_token: holdToken,
          lat: location.lat,
          lng: location.lng,
          num_guests: parseInt(form.get("num_guests") as string, 10),
          notes: form.get("notes") || "",
          customer_name: form.get("customer_name"),
          customer_email: form.get("customer_email"),
          customer_phone: form.get("customer_phone") || "",
          locale,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.url) {
        window.location.assign(data.url);
        return; // stay disabled while the browser leaves for Stripe
      }
      if (res.status === 409) {
        // The hold is gone (expired, date blocked, already paid): start over.
        forgetHold(holdToken);
        setHoldToken(null);
        setHoldExpiry(null);
        setSelectedDate(null);
        setSelectedSlotId(null);
        setPriceResult(null);
        setCalendarKey((k) => k + 1);
        setHoldError(data.error || t("form.error"));
      } else {
        setSubmitError(res.status === 429 ? t("form.tooManyAttempts") : data.error || t("form.error"));
      }
    } catch {
      setSubmitError(t("form.error"));
    }
    submittingRef.current = false;
    setSubmitting(false);
  }

  return (
    <>
      {/* Hero */}
      <section className="relative bg-brand-maroon pt-28 pb-20 text-brand-cream sm:pt-36 sm:pb-28">
        <div aria-hidden className="pointer-events-none absolute inset-0">
          <div className="absolute -left-40 top-1/4 h-[500px] w-[500px] rounded-full bg-brand-gold/8 blur-[140px]" />
          <div className="absolute -right-32 bottom-0 h-[400px] w-[400px] rounded-full bg-brand-sage/10 blur-[120px]" />
          <div className="absolute inset-0 opacity-[0.03] bg-[linear-gradient(to_right,#fff_1px,transparent_1px),linear-gradient(to_bottom,#fff_1px,transparent_1px)] bg-size-[48px_48px]" />
        </div>
        <div className="relative mx-auto max-w-3xl px-6 text-center">
          <span data-reveal className="text-[10px] font-semibold uppercase tracking-[0.3em] text-brand-gold sm:text-xs">{t("hero.eyebrow")}</span>
          <h1 data-reveal style={{ animationDelay: "100ms" }} className="mt-3 font-display text-4xl leading-[1.1] sm:mt-4 sm:text-5xl lg:text-6xl">{t("hero.title")}</h1>
          <p data-reveal style={{ animationDelay: "200ms" }} className="mx-auto mt-5 max-w-xl text-balance text-base text-brand-cream/70 sm:mt-6 sm:text-lg">{t("hero.subtitle")}</p>
        </div>
      </section>

      {/* Step 1: Calendar + Slot selection */}
      <section className="relative bg-brand-cream py-16 sm:py-20">
        <div className="mx-auto max-w-2xl px-6">
          <div className="mb-8 flex items-center gap-3">
            <div className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-brand-maroon text-brand-cream">
              <Calendar size={18} />
            </div>
            <div>
              <h2 className="font-display text-xl text-brand-maroon sm:text-2xl">{t("calendar.title")}</h2>
              <p className="text-xs text-brand-ink/50">{t("calendar.subtitle")}</p>
            </div>
          </div>

          {cancelled && (
            <p
              role="status"
              data-testid="booking-cancelled"
              className="mb-6 flex items-center justify-center gap-2 rounded-2xl border border-brand-maroon/10 bg-white/70 px-5 py-3 text-sm text-brand-ink/70"
            >
              <Info size={16} className="shrink-0 text-brand-maroon/60" />
              {t("calendar.cancelled")}
            </p>
          )}

          <EventCalendar
            key={calendarKey}
            onSlotSelect={handleSlotSelect}
            selectedDate={selectedDate}
            selectedSlotId={selectedSlotId}
          />

          {holdError && (
            <p role="alert" data-testid="hold-error" className="mt-4 text-center text-sm text-red-600">
              {holdError}
            </p>
          )}
          {holdToken && holdExpiry && selectedDate && selectedSlotLabel && (
            <p className="mt-4 text-center text-xs text-brand-sage" data-testid="hold-summary">
              {t("calendar.holdSummary", {
                slot: selectedSlotLabel,
                date: (() => {
                  const [y, m, d] = selectedDate.split("-").map(Number);
                  return new Date(y, m - 1, d).toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
                })(),
                time: new Date(holdExpiry).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }),
              })}
            </p>
          )}
        </div>
      </section>

      {/* Step 2: Location */}
      {holdToken && (
        <section ref={locationRef} className="relative bg-brand-cream pb-16 sm:pb-20">
          <div className="mx-auto max-w-2xl px-6">
            <div className="mb-8 flex items-center gap-3">
              <div className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-brand-maroon text-brand-cream">
                <MapPin size={18} />
              </div>
              <div>
                <h2 className="font-display text-xl text-brand-maroon sm:text-2xl">{t("location.title")}</h2>
                <p className="text-xs text-brand-ink/50">{t("location.subtitle")}</p>
              </div>
            </div>
            <EventLocationPicker onLocationConfirm={handleLocationConfirm} />
          </div>
        </section>
      )}

      {/* Step 3: Details form */}
      {holdToken && priceResult && (
        <section ref={formRef} className="relative bg-brand-cream pb-20 sm:pb-28">
          <div className="mx-auto max-w-2xl px-6">
            <div className="mb-8 flex items-center gap-3">
              <div className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-brand-maroon text-brand-cream">
                <Users size={18} />
              </div>
              <div>
                <h2 className="font-display text-xl text-brand-maroon sm:text-2xl">{t("form.title")}</h2>
              </div>
            </div>

            <form onSubmit={handleSubmit} className="space-y-5 rounded-3xl border border-brand-maroon/8 bg-white/60 p-6 backdrop-blur-sm sm:p-8">
              {/* Guests */}
              <div>
                <label htmlFor="num_guests" className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.2em] text-brand-ink/50">{t("form.guests")}</label>
                <input id="num_guests" name="num_guests" type="number" required min={10} max={500} defaultValue={50} className="w-full rounded-xl border border-brand-maroon/10 bg-white/70 px-4 py-3 text-sm text-brand-ink transition-[border-color,box-shadow] duration-300 focus:border-brand-maroon/30 focus:outline-none focus:ring-4 focus:ring-brand-maroon/5" />
              </div>

              {/* Notes */}
              <div>
                <label htmlFor="notes" className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.2em] text-brand-ink/50">{t("form.notes")}</label>
                <textarea id="notes" name="notes" rows={3} maxLength={2000} placeholder={t("form.notesPlaceholder")} className="w-full resize-none rounded-xl border border-brand-maroon/10 bg-white/70 px-4 py-3 text-sm text-brand-ink placeholder:text-brand-ink/30 transition-[border-color,box-shadow] duration-300 focus:border-brand-maroon/30 focus:outline-none focus:ring-4 focus:ring-brand-maroon/5" />
              </div>

              {/* Contact */}
              <div className="grid gap-5 sm:grid-cols-2">
                <div>
                  <label htmlFor="customer_name" className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.2em] text-brand-ink/50">{t("form.name")}</label>
                  <input id="customer_name" name="customer_name" type="text" required maxLength={200} className="w-full rounded-xl border border-brand-maroon/10 bg-white/70 px-4 py-3 text-sm text-brand-ink transition-[border-color,box-shadow] duration-300 focus:border-brand-maroon/30 focus:outline-none focus:ring-4 focus:ring-brand-maroon/5" />
                </div>
                <div>
                  <label htmlFor="customer_email" className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.2em] text-brand-ink/50">{t("form.email")}</label>
                  <input id="customer_email" name="customer_email" type="email" required className="w-full rounded-xl border border-brand-maroon/10 bg-white/70 px-4 py-3 text-sm text-brand-ink transition-[border-color,box-shadow] duration-300 focus:border-brand-maroon/30 focus:outline-none focus:ring-4 focus:ring-brand-maroon/5" />
                </div>
              </div>
              <div>
                <label htmlFor="customer_phone" className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.2em] text-brand-ink/50">{t("form.phone")}</label>
                <input id="customer_phone" name="customer_phone" type="tel" maxLength={20} className="w-full rounded-xl border border-brand-maroon/10 bg-white/70 px-4 py-3 text-sm text-brand-ink transition-[border-color,box-shadow] duration-300 focus:border-brand-maroon/30 focus:outline-none focus:ring-4 focus:ring-brand-maroon/5" />
              </div>

              {/* Summary */}
              <div className="rounded-2xl border border-brand-gold/20 bg-brand-gold/5 p-5">
                <div className="flex items-center justify-between">
                  <div className="text-sm">
                    <p className="font-medium text-brand-ink">{selectedSlotLabel}</p>
                    <p className="text-brand-ink/60">{selectedDate} · {priceResult.distance_miles.toFixed(0)} mi</p>
                  </div>
                  <span className="font-display text-2xl text-brand-maroon">£{priceResult.total_price.toFixed(2)}</span>
                </div>
              </div>

              {submitError && (
                <p role="alert" data-testid="booking-error" className="text-center text-sm font-medium text-red-700">
                  {submitError}
                </p>
              )}

              <button type="submit" disabled={submitting} aria-busy={submitting} className="group flex w-full items-center justify-center gap-2.5 rounded-full bg-brand-maroon px-8 py-4 text-sm font-semibold uppercase tracking-wider text-brand-cream shadow-[0_15px_35px_-12px_rgba(90,31,31,0.5)] transition-all duration-300 ease-out hover:scale-[1.02] hover:shadow-[0_20px_45px_-12px_rgba(90,31,31,0.65)] active:scale-100 disabled:opacity-50 sm:text-base">
                <Send size={16} className="transition-transform duration-300 group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                {submitting ? t("form.submitting") : t("form.submit")}
              </button>
            </form>
          </div>
        </section>
      )}
    </>
  );
}
