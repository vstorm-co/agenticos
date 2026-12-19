import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { AVATAR_COLOR_COUNT } from "./avatar-color";
import {
  AVATAR_SLOT_OKLCH,
  DUSK_PASTELS,
  blobLook,
  blobSvg,
  blobTransform,
  mixHex,
  oklchToHex,
  themedDisc,
} from "./avatar-blob";

const SEEDS = ["AgenticOS", "Architect", "Support triage", "Invoice clerk", "u-1", "u-2", "ada"];

describe("blobLook", () => {
  it("is a pure function of the seed", () => {
    for (const seed of SEEDS) expect(blobLook(seed)).toEqual(blobLook(seed));
  });

  it("picks one of the dusk pastels when nobody chose a colour", () => {
    for (const seed of SEEDS) expect(DUSK_PASTELS).toContain(blobLook(seed).body);
  });

  it("spreads seeds across colours and shapes", () => {
    const looks = SEEDS.map((seed) => JSON.stringify(blobLook(seed)));
    expect(new Set(looks).size).toBe(SEEDS.length);
    expect(new Set(SEEDS.map((seed) => blobLook(seed).body)).size).toBeGreaterThan(2);
  });

  it("keeps the seeded shape and takes a chosen slot's token for the colour", () => {
    const auto = blobLook("ada");
    const chosen = blobLook("ada", 7);

    expect(chosen.body).toBe("var(--avatar-7)");
    expect({ ...chosen, body: auto.body }).toEqual(auto);
  });

  it.each([0, 11, 2.5, null, undefined])("ignores a slot outside 1..10 (%s)", (slot) => {
    expect(blobLook("ada", slot)).toEqual(blobLook("ada"));
  });

  it("keeps variations small enough to stay the house blob", () => {
    for (const seed of SEEDS) {
      const { scaleX, scaleY, eyeShift } = blobLook(seed);
      expect(scaleX).toBeGreaterThanOrEqual(0.9);
      expect(scaleX).toBeLessThanOrEqual(1.08);
      expect(scaleY).toBeGreaterThanOrEqual(0.92);
      expect(scaleY).toBeLessThanOrEqual(1.08);
      expect(Math.abs(eyeShift)).toBeLessThanOrEqual(3);
    }
  });
});

describe("the shared geometry", () => {
  it("sits a disc's body lower and smaller than a bare one", () => {
    const look = { body: "#bbd1ff", scaleX: 1, scaleY: 1, eyeShift: 0 };

    expect(blobTransform(look, true)).toBe(
      "translate(50 54) scale(0.86 0.86) translate(-50.9 -51.4)",
    );
    expect(blobTransform(look, false)).toBe(
      "translate(50 52) scale(0.98 0.98) translate(-50.9 -51.4)",
    );
  });

  it("leaves the themed disc for the browser to mix against the card", () => {
    expect(themedDisc("var(--avatar-2)")).toBe(
      "color-mix(in oklab, var(--avatar-2) 30%, var(--color-card))",
    );
  });
});

describe("colour worked out ahead of time", () => {
  it("converts oklch to the sRGB hex a browser shows", () => {
    expect(oklchToHex(0.627955, 0.257683, 29.2339)).toBe("#ff0000");
    expect(oklchToHex(1, 0, 0)).toBe("#ffffff");
    expect(oklchToHex(0, 0, 0)).toBe("#000000");
  });

  it("clips a colour outside sRGB to its edge", () => {
    expect(oklchToHex(0.9, 0.4, 140)).toMatch(/^#[0-9a-f]{6}$/);
  });

  it("mixes in oklab, as color-mix does", () => {
    expect(mixHex("#bbd1ff", 1, "#ffffff")).toBe("#bbd1ff");
    expect(mixHex("#bbd1ff", 0, "#ffffff")).toBe("#ffffff");
    // Oklab's midpoint of black and white is a lighter grey than sRGB's #808080.
    expect(mixHex("#000000", 0.5, "#ffffff")).toBe("#636363");
  });

  it("knows every `--avatar-*` token the stylesheet defines", () => {
    // globals.css and this table cannot import each other; this stops the
    // embedded face wearing a different colour from the console's swatch.
    const css = readFileSync(join(__dirname, "../app/globals.css"), "utf8");
    const tokens = Array.from({ length: AVATAR_COLOR_COUNT }, (_, i) => {
      const [, l, c, h] =
        css.match(
          new RegExp(`--avatar-${i + 1}:\\s*oklch\\(([\\d.]+)%\\s+([\\d.]+)\\s+([\\d.]+)\\)`),
        ) ?? [];
      return [Number(l) / 100, Number(c), Number(h)];
    });

    expect(tokens).toEqual(AVATAR_SLOT_OKLCH);
  });
});

describe("blobSvg", () => {
  const parse = (svg: string) => new DOMParser().parseFromString(svg, "image/svg+xml");

  it("draws the same blob as the console, every colour baked to hex", () => {
    const look = blobLook("amigo");
    const doc = parse(blobSvg("amigo"));
    const body = doc.querySelector(`path[d^="M"]:not([fill="#fff"])`);

    expect(doc.getElementsByTagName("parsererror")).toHaveLength(0);
    expect(doc.querySelector("circle")?.getAttribute("fill")).toBe(
      mixHex(look.body, 0.3, "#ffffff"),
    );
    expect(doc.querySelector(`g[transform="${blobTransform(look, true)}"]`)).not.toBeNull();
    expect(body?.getAttribute("fill")).toBe(look.body);
    expect(blobSvg("amigo")).not.toContain("var(");
  });

  it("bakes a chosen slot from its oklch token and keeps the seeded shape", () => {
    const svg = blobSvg("amigo", 3);

    expect(svg).toContain(`fill="${oklchToHex(...AVATAR_SLOT_OKLCH[2]!)}"`);
    expect(svg).toContain(blobTransform(blobLook("amigo"), true));
    expect(blobSvg("amigo", 99)).toBe(blobSvg("amigo"));
  });

  it("carries its motion, still under reduced motion, unless asked not to", () => {
    expect(blobSvg("amigo")).toContain("<style><![CDATA[");
    expect(blobSvg("amigo")).toContain("prefers-reduced-motion");
    expect(blobSvg("amigo", null, { motion: false })).not.toContain("<style>");
  });

  it("thinks with a bob and raised eyes", () => {
    const svg = blobSvg("amigo", null, { thinking: true });

    expect(svg).toContain('class="t"');
    expect(svg).toContain('transform="translate(1.5 -2.5)"');
    expect(blobSvg("amigo")).not.toContain('class="t"');
  });

  it("draws a bare, sized portrait in a pinned colour", () => {
    const svg = blobSvg("agenticos", 4, { background: false, size: 256, color: "#c7b8ff" });

    expect(svg).toContain('width="256" height="256"');
    expect(svg).not.toContain("<circle");
    expect(svg).toContain('fill="#c7b8ff"');
    expect(svg).toContain(blobTransform(blobLook("agenticos"), false));
  });
});
