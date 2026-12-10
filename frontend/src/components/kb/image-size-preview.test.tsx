import { render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it } from "vitest";

import en from "../../../messages/en.json";
import {
  ImageSizePreview,
  PAGE_HEIGHT_PT,
  PAGE_WIDTH_PT,
  REFERENCE_ITEMS,
  isKept,
  minimumSidePt,
  ptToCm,
} from "./image-size-preview";

function item(key: string) {
  const found = REFERENCE_ITEMS.find((candidate) => candidate.key === key);
  if (found === undefined) throw new Error(`no reference item ${key}`);
  return found;
}

function show(percent: number, bound: "min" | "max" = "min") {
  render(
    <NextIntlClientProvider locale="en" messages={en}>
      <ImageSizePreview percent={percent} bound={bound} />
    </NextIntlClientProvider>,
  );
}

describe("preview maths", () => {
  it("takes the side of the square from the share of the page", () => {
    expect(minimumSidePt(0)).toBe(0);
    expect(minimumSidePt(100)).toBeCloseTo(Math.sqrt(PAGE_WIDTH_PT * PAGE_HEIGHT_PT), 6);
    expect(minimumSidePt(0.5)).toBeCloseTo(Math.sqrt(0.005 * PAGE_WIDTH_PT * PAGE_HEIGHT_PT), 6);
  });

  it("converts points to centimetres", () => {
    expect(ptToCm(72)).toBeCloseTo(2.54, 6);
  });

  it("lists the four reference items at their sizes", () => {
    expect(REFERENCE_ITEMS.map((i) => [i.key, i.width, i.height])).toEqual([
      ["bullet", 8, 8],
      ["icon", 20, 20],
      ["warning", 30, 30],
      ["photo", 200, 150],
    ]);
  });

  it("keeps an item whose area reaches the minimum, skips a smaller one", () => {
    // 0.5 % of the page is about 2504 square points: only the photo (30000) reaches it.
    expect(isKept(item("photo"), 0.5)).toBe(true);
    expect(isKept(item("warning"), 0.5)).toBe(false);
    expect(isKept(item("bullet"), 0.5)).toBe(false);
    // Exactly equal counts as kept: a 30x30 item against its own area.
    const percent = (900 / (PAGE_WIDTH_PT * PAGE_HEIGHT_PT)) * 100;
    expect(isKept(item("warning"), percent)).toBe(true);
    expect(isKept(item("icon"), percent)).toBe(false);
  });

  it("keeps everything at zero", () => {
    expect(REFERENCE_ITEMS.every((i) => isKept(i, 0))).toBe(true);
  });
});

describe("ImageSizePreview", () => {
  it("has a title and says kept or skipped in words", () => {
    show(0.5);
    expect(screen.getByRole("img", { name: /A4/ })).toBeInTheDocument();
    const photo = screen.getByTestId("reference-photo");
    expect(within(photo).getByText("described")).toBeInTheDocument();
    expect(within(screen.getByTestId("reference-icon")).getByText("skipped")).toBeInTheDocument();
  });

  it("states the side in centimetres and points, one decimal", () => {
    show(0.5);
    // sqrt(0.005 * 595 * 842) = 50.0 pt = 1.8 cm
    expect(screen.getByText("about 1.8 × 1.8 cm on A4 (50.0 pt)")).toBeInTheDocument();
  });

  it("draws each reference item on the page, solid when described and dashed when skipped", () => {
    show(0.5);
    expect(screen.getByTestId("shape-photo")).toHaveAttribute("data-kept", "true");
    expect(screen.getByTestId("shape-photo")).not.toHaveAttribute("stroke-dasharray");
    for (const key of ["bullet", "icon", "warning"]) {
      expect(screen.getByTestId(`shape-${key}`)).toHaveAttribute("data-kept", "false");
      expect(screen.getByTestId(`shape-${key}`)).toHaveAttribute("stroke-dasharray");
    }
  });

  it("says every picture is described at zero", () => {
    show(0);
    expect(screen.getByText("every picture is described")).toBeInTheDocument();
  });
});

describe("ImageSizePreview for the maximum", () => {
  it("draws the large references behind the small items and marks what the maximum skips", () => {
    show(40, "max");

    expect(screen.getByTestId("shape-large-halfPage")).toHaveAttribute("data-kept", "true");
    expect(screen.getByTestId("shape-large-fullPage")).toHaveAttribute("data-kept", "false");
    expect(screen.getByTestId("shape-large-background")).toHaveAttribute("data-kept", "false");
    expect(screen.getByTestId("shape-bullet")).toHaveAttribute("data-kept", "true");
    expect(screen.getByTestId("reference-photo")).toHaveTextContent("described");
    expect(screen.getByTestId("reference-fullPage")).toHaveTextContent("skipped");
  });

  it("says every large picture is described at 100", () => {
    show(100, "max");

    expect(screen.getByText("every large picture is described")).toBeInTheDocument();
  });
});
