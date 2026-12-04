"use client";

import { useRef } from "react";
import Image from "next/image";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useGSAP } from "@gsap/react";
import { useTranslations } from "next-intl";
import type { GalleryPhoto } from "@/types/gallery";

gsap.registerPlugin(ScrollTrigger, useGSAP);

const INSTAGRAM_URL = "https://www.instagram.com/the_hot_sausage_company";

/**
 * Pinned, horizontally scrolling photo carousel. The photos come from the
 * admin (Website → Homepage photos) via getGalleryPhotos(); the last card
 * points visitors to Instagram for everything newer.
 */
export function Moments({ photos }: { photos: GalleryPhoto[] }) {
  const root = useRef<HTMLElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const progressRef = useRef<HTMLDivElement>(null);
  const t = useTranslations("home.moments");

  useGSAP(
    () => {
      if (!root.current || !trackRef.current || !progressRef.current) return;

      const root_ = root.current;
      const track = trackRef.current;
      const progress = progressRef.current;

      const ctx = gsap.context(() => {
        // Pinned horizontal scroll
        const getDistance = () => Math.max(0, track.scrollWidth - window.innerWidth);

        const tween = gsap.to(track, {
          x: () => -getDistance(),
          ease: "none",
          scrollTrigger: {
            trigger: root_,
            start: "top top",
            end: () => `+=${getDistance()}`,
            pin: true,
            scrub: 1,
            invalidateOnRefresh: true,
            anticipatePin: 1,
            onUpdate: (self) => {
              progress.style.transform = `scaleX(${self.progress})`;
            },
          },
        });

        return () => {
          tween.scrollTrigger?.kill();
          tween.kill();
        };
      }, root_);

      return () => ctx.revert();
    },
    { scope: root },
  );

  return (
    <section
      ref={root}
      id="moments"
      className="relative z-10 h-dvh overflow-hidden bg-brand-cream"
    >
      <div className="flex h-full flex-col">
        {/* Heading row */}
        <div className="shrink-0 px-6 pb-4 pt-20 text-center sm:pb-6 sm:pt-24">
          <span
            data-reveal
            className="text-[10px] font-semibold uppercase tracking-[0.3em] text-brand-sage sm:text-xs"
          >
            {t("eyebrow")}
          </span>
          <h2
            data-reveal
            style={{ animationDelay: "100ms" }}
            className="mt-2 font-display text-3xl leading-tight text-brand-maroon sm:mt-3 sm:text-4xl lg:text-5xl"
          >
            {t("title")}
          </h2>
          <p
            data-reveal
            style={{ animationDelay: "200ms" }}
            className="mx-auto mt-2 max-w-2xl text-balance text-sm text-brand-ink/70 sm:mt-3 sm:text-base"
          >
            {t("subtitle")}
          </p>
        </div>

        {/* Photo track — fills remaining height */}
        <div className="relative min-h-0 flex-1 overflow-hidden">
          <div
            ref={trackRef}
            // min-w-full + justify-center: a short list sits in the middle
            // instead of hugging the left edge.
            className="flex h-full w-max min-w-full items-stretch justify-center gap-5 pl-[10vw] pr-[10vw] will-change-transform sm:gap-8"
          >
            {photos.map((p, i) => {
              const ratio = p.width && p.height ? p.width / p.height : 4 / 3;
              return (
                <figure
                  key={p.id}
                  className="group relative h-full shrink-0 overflow-hidden rounded-3xl bg-brand-ink/5 shadow-[0_30px_60px_-25px_rgba(43,43,43,0.45)] ring-1 ring-brand-maroon/10 transition-transform duration-500 ease-out hover:-translate-y-2"
                  style={{ aspectRatio: ratio }}
                >
                  <Image
                    src={p.src}
                    alt={p.alt}
                    fill
                    // The track is roughly 70vh tall; width follows the photo's shape.
                    sizes={`${Math.round(70 * ratio)}vh`}
                    className="object-cover transition-transform duration-700 ease-out group-hover:scale-105"
                  />
                  <figcaption className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-brand-ink/70 via-brand-ink/20 to-transparent px-5 pb-4 pt-12 text-xs font-medium uppercase tracking-wider text-brand-cream opacity-0 transition-opacity duration-500 group-hover:opacity-100">
                    {String(i + 1).padStart(2, "0")}
                    {p.alt && ` · ${p.alt}`}
                  </figcaption>
                </figure>
              );
            })}
            <a
              href={INSTAGRAM_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="group flex h-full shrink-0 flex-col items-center justify-center gap-4 rounded-3xl bg-brand-maroon px-8 text-center text-brand-cream shadow-[0_30px_60px_-25px_rgba(43,43,43,0.45)] transition-transform duration-500 ease-out hover:-translate-y-2"
              style={{ aspectRatio: "3 / 4" }}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
                className="h-12 w-12 text-brand-gold transition-transform duration-500 group-hover:scale-110"
              >
                <rect x="2" y="2" width="20" height="20" rx="5" />
                <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z" />
                <line x1="17.5" y1="6.5" x2="17.51" y2="6.5" />
              </svg>
              <span className="font-display text-2xl leading-tight sm:text-3xl">{t("instagram")}</span>
              <span className="text-sm text-brand-cream/70">@the_hot_sausage_company</span>
            </a>
          </div>
        </div>

        {/* Scroll hint + progress bar */}
        <div className="shrink-0 px-6 pb-6 pt-4 sm:pb-8">
          <div className="mx-auto flex max-w-md flex-col items-center gap-3">
            <span className="text-[10px] font-semibold uppercase tracking-[0.3em] text-brand-ink/50">
              {t("hint")}
            </span>
            <div className="h-px w-full overflow-hidden bg-brand-maroon/15">
              <div
                ref={progressRef}
                className="h-full w-full origin-left scale-x-0 bg-brand-maroon"
              />
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
