"use client";

import { useTranslations } from "next-intl";

import { BrandMark } from "@/components/branding/brand-mark";
import { GlyphIcon } from "@/components/icons/glyph";
import { AUTH_PANEL_GLYPHS, type AuthPanelService } from "@/lib/auth-glyphs.generated";
import { cn } from "@/lib/utils";

import styles from "./auth-panel.module.css";

/** The drawing's own coordinate space, in CSS pixels: the hub sits at its centre. */
const WIDTH = 448;
const HEIGHT = 416;
const HUB = { x: WIDTH / 2, y: HEIGHT / 2 };

type EventKey = "ticket" | "invoice" | "reply" | "review";

interface Node {
  service: AuthPanelService;
  x: number;
  y: number;
  /** The event pill beside the tile, and which side of it the pill sits. */
  event?: { key: EventKey; side: "left" | "right" };
  dot: "blue" | "lavender";
}

/** Six services around the mark, four of them with something just happening. */
const NODES: readonly Node[] = [
  { service: "stripe", x: 224, y: 58, event: { key: "invoice", side: "left" }, dot: "lavender" },
  { service: "slack", x: 366, y: 132, event: { key: "ticket", side: "right" }, dot: "blue" },
  { service: "hubspot", x: 366, y: 284, dot: "lavender" },
  { service: "github", x: 224, y: 358, event: { key: "review", side: "left" }, dot: "blue" },
  { service: "gmail", x: 82, y: 284, event: { key: "reply", side: "left" }, dot: "lavender" },
  { service: "notion", x: 82, y: 132, dot: "blue" },
];

/** How far from the hub, along each connector, its dot sits. */
const DOT_AT = 0.36;

const DOT_CLASS = { blue: styles.dotBlue, lavender: styles.dotLavender } as const;

/**
 * The panel beside the sign-in form: the mark at the hub of the services a
 * company's agents work in, each joined to it by a dotted line, with the odd
 * event arriving - "connected work", said as a picture. Real service marks from
 * the auth glyph table (never the full brand table, which would put every mark
 * on the sign-in page's critical path, #955), over the house dusk pastels.
 *
 * Decoration: hidden from assistive technology, and below `lg` not drawn.
 */
export function AuthPanel() {
  const t = useTranslations("pages.auth");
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
            className="relative shrink-0 scale-[0.85] xl:scale-100"
            style={{ width: WIDTH, height: HEIGHT }}
          >
            <svg
              viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
              className="text-foreground/25 absolute inset-0 size-full"
            >
              {NODES.map(({ service, x, y }) => (
                <line
                  key={service}
                  x1={HUB.x}
                  y1={HUB.y}
                  x2={x}
                  y2={y}
                  stroke="currentColor"
                  strokeWidth={1}
                  strokeDasharray="2 4"
                  strokeLinecap="round"
                />
              ))}
            </svg>

            {NODES.map(({ service, x, y, dot }) => (
              <span
                key={`dot-${service}`}
                className={cn(
                  DOT_CLASS[dot],
                  "ring-card absolute size-2 -translate-1/2 rounded-full ring-2",
                )}
                style={{
                  left: HUB.x + (x - HUB.x) * DOT_AT,
                  top: HUB.y + (y - HUB.y) * DOT_AT,
                }}
              />
            ))}

            <span
              className={cn(
                styles.halo,
                "absolute flex size-28 -translate-1/2 items-center justify-center rounded-[2rem]",
              )}
              style={{ left: HUB.x, top: HUB.y }}
            >
              <span className="bg-card shadow-float ring-foreground/5 flex size-[4.5rem] items-center justify-center rounded-2xl ring-1">
                <BrandMark size={36} />
              </span>
            </span>

            {NODES.map(({ service, x, y, event, dot }) => (
              <span
                key={service}
                className="bg-card shadow-float ring-foreground/5 absolute flex size-11 -translate-1/2 items-center justify-center rounded-xl ring-1"
                style={{ left: x, top: y }}
              >
                <GlyphIcon glyph={AUTH_PANEL_GLYPHS[service]} className="size-6" />
                {event && (
                  <span
                    className={cn(
                      "bg-card text-foreground shadow-card ring-foreground/5 absolute top-1/2 flex h-7 -translate-y-1/2 items-center gap-1.5 rounded-full px-2.5 text-xs whitespace-nowrap ring-1",
                      event.side === "left" ? "right-full mr-2.5" : "left-full ml-2.5",
                    )}
                  >
                    <span className={cn(DOT_CLASS[dot], "size-1.5 rounded-full")} />
                    {t(`panelEvents.${event.key}`)}
                  </span>
                )}
              </span>
            ))}
          </div>
        </div>

        <div className="relative flex flex-col items-center gap-1.5 px-8 pb-10 text-center">
          <p className="text-foreground text-sm font-medium">{t("panelTitle")}</p>
          <p className="text-muted-foreground max-w-md text-[13px]">
            {t.rich("tagline", { b: (chunks) => chunks })}
          </p>
          {/* Carousel-style page marks: one statement, so only decoration. */}
          <span className="mt-4 flex items-center gap-1.5">
            <span className="bg-foreground/70 h-1 w-5 rounded-full" />
            <span className="bg-foreground/15 h-1 w-2.5 rounded-full" />
            <span className="bg-foreground/15 h-1 w-2.5 rounded-full" />
            <span className="bg-foreground/15 h-1 w-2.5 rounded-full" />
          </span>
        </div>
      </div>
    </aside>
  );
}
