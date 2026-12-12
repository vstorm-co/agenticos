"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";

/** An A4 page in PDF points, the unit the backend measures picture areas against. */
export const PAGE_WIDTH_PT = 595;
export const PAGE_HEIGHT_PT = 842;

const PAGE_AREA_PT = PAGE_WIDTH_PT * PAGE_HEIGHT_PT;
const POINTS_PER_INCH = 72;
const CM_PER_INCH = 2.54;
/** Drawn height of the page outline; everything else scales with it. */
const DRAWN_HEIGHT_PX = 170;
const SCALE = DRAWN_HEIGHT_PX / PAGE_HEIGHT_PT;

export interface ReferenceItem {
  readonly key: "bullet" | "icon" | "warning" | "photo" | "halfPage" | "fullPage" | "background";
  readonly width: number;
  readonly height: number;
  /** Where the item is drawn on the page, in points from the top left. */
  readonly x: number;
  readonly y: number;
}

/** Things a document commonly holds, at the size they usually print. */
export const REFERENCE_ITEMS: readonly ReferenceItem[] = [
  { key: "bullet", width: 8, height: 8, x: 120, y: 330 },
  { key: "icon", width: 20, height: 20, x: 120, y: 400 },
  { key: "warning", width: 30, height: 30, x: 120, y: 480 },
  { key: "photo", width: 200, height: 150, x: 300, y: 600 },
];

/** Large things a page holds, for the maximum: what a background or a scan is measured against. */
export const LARGE_REFERENCE_ITEMS: readonly ReferenceItem[] = [
  { key: "halfPage", width: 451, height: 300, x: 72, y: 470 },
  { key: "fullPage", width: 451, height: 698, x: 72, y: 72 },
  { key: "background", width: 595, height: 842, x: 0, y: 0 },
];

/** Side, in points, of the square whose area is `percent` of the page. */
export function minimumSidePt(percent: number): number {
  return Math.sqrt((percent / 100) * PAGE_AREA_PT);
}

export function ptToCm(pt: number): number {
  return (pt * CM_PER_INCH) / POINTS_PER_INCH;
}

/** Kept when the item's area reaches the minimum, or stays within the maximum, as the backend decides it. */
export function isKept(item: ReferenceItem, percent: number, bound: SizeBound = "min"): boolean {
  const area = item.width * item.height;
  const limit = (percent / 100) * PAGE_AREA_PT;
  return bound === "min" ? area >= limit : area <= limit;
}

export type SizeBound = "min" | "max";

/**
 * A page outline with a few familiar pictures drawn on it to scale, each marked
 * described or skipped at the chosen minimum, and that minimum in cm and pt.
 */
export function ImageSizePreview({
  percent,
  bound = "min",
}: {
  percent: number;
  bound?: SizeBound;
}) {
  const t = useTranslations("kb");
  const titleId = useId();
  const everything = bound === "min" ? percent <= 0 : percent >= 100;
  const side = minimumSidePt(percent);
  const cm = ptToCm(side).toFixed(1);
  // A share of the page as a rectangle of the page's own proportions: a square over
  // half of A4 would not fit across it.
  const share = Math.sqrt(Math.max(percent, 0) / 100);
  const photo = REFERENCE_ITEMS.filter((item) => item.key === "photo");
  const items = bound === "min" ? REFERENCE_ITEMS : [...photo, ...LARGE_REFERENCE_ITEMS];
  const drawnWidth = PAGE_WIDTH_PT * SCALE;

  return (
    <div className="flex flex-wrap items-start gap-3">
      <svg
        role="img"
        aria-labelledby={titleId}
        width={drawnWidth}
        height={DRAWN_HEIGHT_PX}
        viewBox={`0 0 ${drawnWidth} ${DRAWN_HEIGHT_PX}`}
        className="shrink-0"
      >
        <title id={titleId}>{t("imageSizePreviewTitle")}</title>
        <rect
          x={0.5}
          y={0.5}
          width={drawnWidth - 1}
          height={DRAWN_HEIGHT_PX - 1}
          className="fill-background stroke-border"
        />
        {bound === "max" &&
          // Largest first, so each smaller one shows on top of the one it sits in.
          [...LARGE_REFERENCE_ITEMS]
            .sort((a, b) => b.width * b.height - a.width * a.height)
            .map((item) => (
              <ReferenceShape
                key={item.key}
                item={item}
                kept={isKept(item, percent, bound)}
                large
              />
            ))}
        {REFERENCE_ITEMS.map((item) => (
          <ReferenceShape
            key={item.key}
            item={item}
            kept={bound === "max" || isKept(item, percent, bound)}
          />
        ))}
      </svg>
      <div className="space-y-2 text-xs">
        <p className="text-muted-foreground">
          {everything
            ? t(bound === "min" ? "imageSizeEveryKept" : "imageSizeEveryLargeKept")
            : bound === "min"
              ? t("imageSizeAbout", { cm, pt: side.toFixed(1) })
              : t("imageSizeAboutShare", {
                  width: ptToCm(PAGE_WIDTH_PT * share).toFixed(1),
                  height: ptToCm(PAGE_HEIGHT_PT * share).toFixed(1),
                })}
        </p>
        <ul className="space-y-1">
          {items.map((item) => (
            <li
              key={item.key}
              data-testid={`reference-${item.key}`}
              className={
                !isKept(item, percent, bound)
                  ? "text-muted-foreground"
                  : bound === "max" && item.key !== "photo"
                    ? "text-dataset-purple-foreground"
                    : "text-brand"
              }
            >
              {t(`imageSizeItem_${item.key}`, { width: item.width, height: item.height })}
              {": "}
              <span className="font-medium">
                {isKept(item, percent, bound) ? t("imageSizeKept") : t("imageSizeSkipped")}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/**
 * One reference item drawn to scale: highlighted when described, faint and dashed when skipped.
 * A `large` one (the maximum's references) is drawn translucent in its own colour, behind the
 * small items, so the page still shows what it holds.
 */
function ReferenceShape({
  item,
  kept,
  large = false,
}: {
  item: ReferenceItem;
  kept: boolean;
  large?: boolean;
}) {
  const x = item.x * SCALE;
  const y = item.y * SCALE;
  const w = item.width * SCALE;
  const h = item.height * SCALE;
  const look = large
    ? kept
      ? "fill-dataset-purple stroke-dataset-purple-foreground"
      : "fill-transparent stroke-dataset-purple-foreground opacity-70"
    : kept
      ? "fill-brand stroke-brand"
      : "fill-transparent stroke-muted-foreground opacity-50";
  const dash = kept ? undefined : "2 1";
  const common = {
    className: look,
    strokeWidth: large ? 1 : 0.6,
    strokeDasharray: dash,
    "data-testid": large ? `shape-large-${item.key}` : `shape-${item.key}`,
    "data-kept": kept,
  };
  switch (item.key) {
    case "bullet":
      return <circle cx={x + w / 2} cy={y + h / 2} r={Math.max(w / 2, 1)} {...common} />;
    case "warning":
      return <polygon points={`${x + w / 2},${y} ${x + w},${y + h} ${x},${y + h}`} {...common} />;
    case "icon":
      return <rect x={x} y={y} width={w} height={h} rx={w / 4} {...common} />;
    case "photo":
    case "halfPage":
    case "fullPage":
    case "background":
      return <rect x={x} y={y} width={w} height={h} {...common} />;
  }
}
