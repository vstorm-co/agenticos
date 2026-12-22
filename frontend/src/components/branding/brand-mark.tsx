"use client";

import { useBranding } from "@/components/branding/branding-provider";
import {
  MARK_DARK_DATA_URI,
  MARK_DATA_URI,
  WORDMARK_DARK_DATA_URI,
  WORDMARK_DATA_URI,
  WORDMARK_RATIO,
} from "@/lib/logo.generated";
import { cn } from "@/lib/utils";

/**
 * The deployment's mark: an uploaded image, or the built-in glyph.
 *
 * One component for both, because every place that draws the mark has to answer
 * the same question and would otherwise answer it differently - which is how the
 * sign-in header and the sidebar end up disagreeing about whether this
 * installation has a logo.
 *
 * `alt` is empty on purpose. The mark always sits beside the name in text, so
 * describing it again is a screen reader saying the product twice; the wrapper
 * that has no visible name passes its own label instead.
 */
export function BrandMark({ className, size = 24 }: { className?: string; size?: number }) {
  const { appName, logoUrl } = useBranding();

  if (logoUrl) {
    return (
      // An operator's upload, served through this app's proxy from bytes the API
      // holds. `next/image` would need the route in `remotePatterns` and would
      // re-encode a wordmark it has no size to optimise for.
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={logoUrl}
        alt=""
        width={size}
        height={size}
        // `object-contain`: an operator's wordmark is rarely square, and cropping
        // somebody's logo to a circle is not a decision this component gets to make.
        className={cn("shrink-0 rounded-md object-contain", className)}
        style={{ width: size, height: size }}
        data-testid="brand-logo"
      />
    );
  }

  // The AgenticOS character, drawn twice - for a light and a dark surface - and
  // shown by the console's theme. Data URIs from `brand/`, the same drawings the
  // favicon and the docs read.
  const glyph = (src: string, tone: "light" | "dark") => (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      key={tone}
      src={src}
      alt=""
      aria-hidden
      title={appName}
      width={size}
      height={size}
      className={cn("shrink-0", tone === "light" ? "brand-on-light" : "brand-on-dark", className)}
      style={{ width: size, height: size }}
      data-testid={tone === "light" ? "brand-glyph" : "brand-glyph-dark"}
    />
  );
  return (
    <>
      {glyph(MARK_DATA_URI, "light")}
      {glyph(MARK_DARK_DATA_URI, "dark")}
    </>
  );
}

/**
 * The full AgenticOS logo - the character as the name's first letter - for the
 * built-in identity where there is room for it. A deployment with its own name or
 * logo keeps its mark beside its name instead.
 */
export function BrandWordmark({ height = 20, className }: { height?: number; className?: string }) {
  const width = Math.round(height * WORDMARK_RATIO);
  const logo = (src: string, tone: "light" | "dark") => (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      key={tone}
      src={src}
      // i18n-exempt: the product's name, written the same in every language.
      alt="AgenticOS"
      width={width}
      height={height}
      className={cn("shrink-0", tone === "light" ? "brand-on-light" : "brand-on-dark", className)}
      style={{ width, height }}
      data-testid={tone === "light" ? "brand-wordmark" : "brand-wordmark-dark"}
    />
  );
  return (
    <>
      {logo(WORDMARK_DATA_URI, "light")}
      {logo(WORDMARK_DARK_DATA_URI, "dark")}
    </>
  );
}
