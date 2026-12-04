"use client";

import { useRef } from "react";
import { Button } from "@heroui/react";
import { useGSAP } from "@gsap/react";
import gsap from "gsap";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { CambridgeSketchBg } from "./cambridge-sketch-bg";

export function HeroIntro() {
  const root = useRef<HTMLDivElement>(null);
  const tHome = useTranslations("home");
  const tCommon = useTranslations("common");

  useGSAP(
    () => {
      gsap.from(".hero-item", {
        y: 28,
        opacity: 0,
        duration: 0.9,
        ease: "power3.out",
        stagger: 0.12,
      });
    },
    { scope: root },
  );

  return (
    <div
      ref={root}
      className="relative isolate flex h-full min-h-dvh w-full flex-col items-center justify-center gap-6 overflow-hidden px-6 text-center"
    >
      <CambridgeSketchBg />
      {/* A soft cream wash just behind the hero copy, kept tight so the
          drawing's detail shows around it; the text itself carries a glow
          of the page colour (.hero-copy) so the linework never fights it */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 -z-[5] bg-[radial-gradient(ellipse_44%_32%_at_center,rgba(245,241,232,0.86)_0%,rgba(245,241,232,0.62)_48%,rgba(245,241,232,0)_100%)]"
      />
      <span className="hero-item hero-copy text-xs uppercase tracking-[0.3em] text-brand-sage">
        {tHome("hero.eyebrow")}
      </span>
      <h1 className="hero-item hero-copy max-w-4xl text-balance font-display text-4xl leading-tight text-accent sm:text-6xl">
        {tHome("hero.title")}
      </h1>
      <p className="hero-item hero-copy max-w-xl text-balance text-base text-foreground/80 sm:text-lg">
        {tHome("hero.subtitle")}
      </p>
      <div className="hero-item flex flex-wrap items-center justify-center gap-3">
        <Link href="/shop">
          <Button variant="primary" size="lg">
            {tCommon("actions.visitShop")}
          </Button>
        </Link>
        <Link href="/events">
          <Button variant="primary" size="lg">
            {tCommon("actions.bookEvent")}
          </Button>
        </Link>
      </div>
    </div>
  );
}
