"use client";

import { Check } from "lucide-react";
import { useTranslations } from "next-intl";

import { GlyphIcon } from "@/components/icons/glyph";
import { AvatarFace } from "@/components/ui/avatar-face";
import { StatusRing } from "@/components/ui/status-ring";
import { AUTH_PANEL_GLYPHS } from "@/lib/auth-glyphs.generated";
import { cn } from "@/lib/utils";

import styles from "./auth-panel.module.css";

/** A floating surface in the panel: the card colour, a hairline and a soft lift. */
const SURFACE = "bg-card text-foreground shadow-float ring-foreground/5 absolute ring-1";

/**
 * The panel beside the sign-in form: a piece of the product at work rather
 * than a diagram of it. An agent answers a customer in Slack after checking
 * Stripe, and the refund it wants waits on a person's approval - working in the
 * team's tools, governed, in one picture - over the house dusk pastels. The
 * service marks come from the small auth glyph table, never the full brand
 * table, which would put every mark on the sign-in page's critical path (#955).
 *
 * Decoration: hidden from assistive technology, and below `lg` not drawn - the
 * form beside it is the page's one task.
 */
export function AuthPanel() {
  const t = useTranslations("pages.auth");
  const art = useTranslations("pages.auth.panelArt");
  return (
    <aside aria-hidden className="hidden p-3 lg:block">
      <div
        className={cn(
          styles.panel,
          "relative flex h-full flex-col items-center justify-center overflow-hidden rounded-3xl",
        )}
      >
        <div className={cn(styles.blob, styles.lavender, "-top-32 -left-24 size-[30rem]")} />
        <div className={cn(styles.blob, styles.orchid, "top-1/3 -right-16 size-[24rem]")} />
        <div className={cn(styles.blob, styles.mint, "-right-32 -bottom-40 size-[30rem]")} />
        <div className={cn(styles.blob, styles.blue, "-bottom-24 left-1/4 size-[22rem]")} />
        <div className="bg-dots absolute inset-0" />

        <div className="relative flex flex-1 items-center justify-center">
          <div
            className="relative shrink-0 scale-[0.85] xl:scale-100 2xl:scale-110"
            style={{ width: 460, height: 400 }}
          >
            <div className={cn(SURFACE, "rounded-2xl")} style={{ left: 0, top: 0, width: 380 }}>
              <div className="border-border/60 flex items-center gap-3 border-b px-4 py-3">
                <StatusRing tone="live" label="">
                  <AvatarFace seed="support" className="size-8" />
                </StatusRing>
                <div className="min-w-0 flex-1">
                  <p className="text-sm leading-5 font-medium">{art("agentName")}</p>
                  <p className="text-muted-foreground flex items-center gap-1 text-xs">
                    <GlyphIcon glyph={AUTH_PANEL_GLYPHS.slack} className="size-3" />
                    #support
                  </p>
                </div>
              </div>
              <div className="flex flex-col gap-3 px-4 pt-4 pb-5 text-[13px] leading-[19px]">
                <p className="bg-muted ml-auto max-w-[78%] rounded-2xl rounded-br-md px-3 py-2">
                  {art("question")}
                </p>
                <p className="text-muted-foreground flex items-center gap-2 text-xs">
                  <span className="bg-muted flex size-5 items-center justify-center rounded-md">
                    <GlyphIcon glyph={AUTH_PANEL_GLYPHS.stripe} className="size-3" />
                  </span>
                  {art("step")}
                  <Check className="text-success size-3.5" />
                </p>
                <p className="max-w-[88%]">{art("reply")}</p>
              </div>
            </div>

            <div
              className={cn(SURFACE, "rounded-2xl p-4")}
              style={{ left: 176, top: 268, width: 284 }}
            >
              <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
                <span className="bg-warning size-1.5 rounded-full" />
                {art("approvalAsk")}
              </p>
              <p className="mt-1 text-sm font-medium">{art("approvalAction")}</p>
              <div className="mt-3 flex gap-2">
                <span className="bg-foreground text-background flex h-8 flex-1 items-center justify-center rounded-lg text-xs font-medium">
                  {art("approve")}
                </span>
                <span className="bg-muted flex h-8 flex-1 items-center justify-center rounded-lg text-xs font-medium">
                  {art("deny")}
                </span>
              </div>
            </div>
          </div>
        </div>

        <div className="relative flex flex-col items-center gap-1.5 px-8 pb-12 text-center">
          <p className="text-foreground text-base font-medium">{t("panelTitle")}</p>
          <p className="text-muted-foreground max-w-md text-sm">
            {t.rich("tagline", { b: (chunks) => chunks })}
          </p>
        </div>
      </div>
    </aside>
  );
}
