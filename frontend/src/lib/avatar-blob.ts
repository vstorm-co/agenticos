import { AVATAR_COLOR_COUNT } from "./avatar-color";

/**
 * The landing's blob, seeded: what a generated avatar looks like for one id.
 *
 * The shapes are the content-os house style's (`kit/kit.js`): one squircle
 * body, a sheen, two capsule eyes. Identity comes from a colour and three small
 * seeded variations - the body squashed or stretched, the eyes shifted - so two
 * agents of the same colour still read as two creatures, and one id draws the
 * same blob on every screen without a row or a request.
 */

/** The body, a soft squircle centred on (50.9, 51.4) in a 100 x 100 box. */
export const BLOB_BODY =
  "M84.91 51.44C84.91 71.47 72.07 83.63 50.89 83.63C29.72 83.63 16.87 71.47 16.87 51.44C16.87 31.41 29.72 19.26 50.89 19.26C72.07 19.26 84.91 31.41 84.91 51.44Z";
export const BLOB_LEFT_EYE =
  "M47.24 45.43C47.13 52.95 46.91 53.47 43.77 53.42C40.64 53.37 40.43 52.85 40.54 45.34C40.65 37.82 40.87 37.3 44.01 37.35C47.14 37.4 47.35 37.92 47.24 45.43Z";
export const BLOB_RIGHT_EYE =
  "M65.15 45.55C65.37 54.87 65.14 55.52 61.7 55.6C58.26 55.68 58 55.04 57.79 45.72C57.57 36.41 57.79 35.76 61.24 35.68C64.68 35.59 64.93 36.24 65.15 45.55Z";
/** Both eyes closed in a smile, as strokes: an agent that has just finished. */
export const BLOB_SMILING_EYES = "M39 48.5q5-9.5 10 0M57.5 48.5q5-9.5 10 0";
/** The sheen across the top left of the body. */
export const BLOB_SHEEN = "M30 34c5-8 14-11 21-11-9 3-15 8-18 16z";

/**
 * The house style's dusk pastels: blob blue, lavender, periwinkle, orchid,
 * peach and mist mint - the colours a seed picks from when nobody chose one.
 */
export const DUSK_PASTELS = ["#bbd1ff", "#c7b8ff", "#9db4ff", "#f3c6e3", "#ffd2b8", "#a8e6d6"];

const SCALE_X = [1, 0.9, 1.08, 0.96, 1.04];
const SCALE_Y = [1, 1.08, 0.92, 1.03, 0.96];
const EYE_SHIFT = [0, -3, 3, -1.5, 1.5];

export interface BlobLook {
  /** The body's fill: a CSS colour, a chosen slot's token or a seeded pastel. */
  body: string;
  /** How much wider and taller than the house blob this one is. */
  scaleX: number;
  scaleY: number;
  /** Where its eyes sit across its face, in body units. */
  eyeShift: number;
}

/** The dusk pastel an id is tinted with, for a card's band rather than a face. */
export function seedPastel(seed: string): string {
  return DUSK_PASTELS[hash(seed) % DUSK_PASTELS.length] as string;
}

/** FNV-1a, 32-bit: cheap, stable across runtimes, and well spread for short ids. */
function hash(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h;
}

/** A colour slot the picker can store (1..10), or null for "let the seed choose". */
function chosenSlot(colorSlot: number | null | undefined): number | null {
  return colorSlot != null &&
    Number.isInteger(colorSlot) &&
    colorSlot >= 1 &&
    colorSlot <= AVATAR_COLOR_COUNT
    ? colorSlot
    : null;
}

/**
 * The blob an id wears. A chosen colour slot (1..10, what the settings picker
 * stores) colours it with that slot's `--avatar-*` token - the very fill the
 * picker's swatch shows, so the picker cannot promise one colour and draw
 * another - and keeps the seeded shape. No slot, and the seed picks one of the
 * dusk pastels too.
 */
export function blobLook(seed: string, colorSlot?: number | null): BlobLook {
  const h = hash(seed);
  const slot = chosenSlot(colorSlot);
  return {
    body:
      slot === null ? (DUSK_PASTELS[h % DUSK_PASTELS.length] as string) : `var(--avatar-${slot})`,
    scaleX: SCALE_X[h % SCALE_X.length] as number,
    scaleY: SCALE_Y[(h >>> 3) % SCALE_Y.length] as number,
    eyeShift: EYE_SHIFT[(h >>> 5) % EYE_SHIFT.length] as number,
  };
}

/** The body's size in a disc: room around it for the circle every avatar sits in. */
const IN_DISC = 0.86;
/** Without a disc the body takes the portrait area itself. */
const BARE = 0.98;
/** Eyes a touch larger than the landing's, so a 20px avatar still has a face. */
const EYE_SCALE = 1.12;
/** Where the two eyes' centre is, to scale them about. */
const EYES_AT = { x: 52.85, y: 45.5 };
/** The eyes' ink, in both themes: a blob's body is always a light pastel. */
export const BLOB_INK = "#0b0f18";
/** How much of the body's colour tints its disc. */
const DISC_TINT = 0.3;
/** Thinking looks up and to the side, the pose of somebody working something out. */
export const THINKING_EYES = "translate(1.5 -2.5)";

/** Where the body sits in the 100 x 100 box: centred, nudged down, seeded in size. */
export function blobTransform(look: BlobLook, background: boolean): string {
  const size = background ? IN_DISC : BARE;
  // i18n-exempt: an SVG transform, not copy
  return `translate(50 ${background ? 54 : 52}) scale(${size * look.scaleX} ${size * look.scaleY}) translate(-50.9 -51.4)`;
}

/** The eyes' seeded shift across the face. */
export function eyeShiftTransform(look: BlobLook): string {
  return `translate(${look.eyeShift} 0)`;
}

/** The eyes scaled up about their own centre, for legibility at small sizes. */
export const EYE_SIZE_TRANSFORM = `translate(${EYES_AT.x} ${EYES_AT.y}) scale(${EYE_SCALE}) translate(${-EYES_AT.x} ${-EYES_AT.y})`;

/** The disc behind a themed blob: its colour mixed into the card surface by the browser. */
export function themedDisc(body: string): string {
  // i18n-exempt: a CSS colour expression, not copy
  return `color-mix(in oklab, ${body} ${DISC_TINT * 100}%, var(--color-card))`;
}

/*
 * Colour arithmetic for the places with no theme and no browser to mix in: an
 * image another site embeds, and a picture rendered to PNG. OKLab, as CSS's
 * `color-mix(in oklab, ...)` and `oklch()` are, from Björn Ottosson's matrices.
 */
type Lab = readonly [number, number, number];

const toLinear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const toGamma = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);

function hexToOklab(hex: string): Lab {
  const [r, g, b] = [1, 3, 5].map((at) => toLinear(parseInt(hex.slice(at, at + 2), 16) / 255)) as [
    number,
    number,
    number,
  ];
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

function oklabToHex([L, a, b]: Lab): string {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const rgb = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  // A colour outside sRGB is clipped to its edge, as a browser shows it.
  return `#${rgb
    .map((c) => Math.round(Math.min(1, Math.max(0, toGamma(c))) * 255))
    .map((c) => c.toString(16).padStart(2, "0"))
    .join("")}`;
}

/** An `oklch(L C H)` colour, L from 0 to 1, as sRGB hex. */
export function oklchToHex(l: number, c: number, h: number): string {
  const rad = (h * Math.PI) / 180;
  return oklabToHex([l, c * Math.cos(rad), c * Math.sin(rad)]);
}

/** `color-mix(in oklab, a weight, b)`, worked out ahead of time. */
export function mixHex(a: string, weight: number, b: string): string {
  const [x, y] = [hexToOklab(a), hexToOklab(b)];
  return oklabToHex([0, 1, 2].map((i) => x[i]! * weight + y[i]! * (1 - weight)) as unknown as Lab);
}

/**
 * The ten `--avatar-*` fills from `globals.css`, as `oklch` L, C and H, for the
 * surfaces that cannot read the stylesheet. `avatar-blob.test.ts` reads the
 * stylesheet back and fails when the two drift.
 */
export const AVATAR_SLOT_OKLCH: readonly (readonly [number, number, number])[] = [
  [0.86, 0.085, 265],
  [0.85, 0.09, 300],
  [0.84, 0.095, 330],
  [0.83, 0.1, 20],
  [0.86, 0.1, 55],
  [0.89, 0.11, 95],
  [0.87, 0.1, 140],
  [0.86, 0.08, 175],
  [0.85, 0.08, 205],
  [0.85, 0.085, 240],
];

/**
 * In the image the stylesheet travels inside the SVG, since none reaches into
 * an `<img>`. Always moving - an image has no hover to wait for - and still
 * under `prefers-reduced-motion`. The same blink and glance as the console's
 * (`avatar-face.module.css`), and the same bob while thinking.
 */
const IMAGE_MOTION = [
  ".e,.l{transform-box:fill-box;transform-origin:center}",
  ".e{animation:blink 5.2s ease-in-out infinite}",
  ".l{animation:look 7.5s ease-in-out infinite}",
  ".t .b{animation:bob 2.6s ease-in-out infinite}",
  "@keyframes blink{0%,44%,50%,100%{transform:scaleY(1)}47%{transform:scaleY(.1)}}",
  "@keyframes look{0%,30%,100%{transform:translateX(0)}38%,55%{transform:translateX(7%)}63%,80%{transform:translateX(-6%)}}",
  "@keyframes bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}",
  "@media (prefers-reduced-motion:reduce){*{animation:none!important}}",
].join("");

export interface BlobSvgOptions {
  /** The disc behind the body, mixed from its colour into white. Default on. */
  background?: boolean;
  /** Mid-thought: a gentle bob and the eyes looking up. */
  thinking?: boolean;
  /** Carry the blink and glance inside the image. Default on. */
  motion?: boolean;
  /** Pixel width and height; absent, the image scales to where it is put. */
  size?: number;
  /** A fixed body colour, for a portrait whose colour is part of its identity. */
  color?: string;
}

/**
 * The same blob `AvatarFace` draws, as a self-contained SVG document: for an
 * image on somebody else's page and for a picture rendered to PNG, where there
 * is no theme to mix the disc against, so every colour is worked out to hex
 * here - a chosen slot's `oklch` fill and the disc, 30% of the body in white.
 */
export function blobSvg(
  seed: string,
  colorSlot?: number | null,
  { background = true, thinking = false, motion = true, size, color }: BlobSvgOptions = {},
): string {
  const look = blobLook(seed, colorSlot);
  const slot = chosenSlot(colorSlot);
  const body = color ?? (slot === null ? look.body : oklchToHex(...AVATAR_SLOT_OKLCH[slot - 1]!));
  const dimensions = size === undefined ? "" : ` width="${size}" height="${size}"`;
  const disc = background
    ? `<circle cx="50" cy="50" r="50" fill="${mixHex(body, DISC_TINT, "#ffffff")}"/>`
    : "";
  const eyes = `<g fill="${BLOB_INK}" transform="${eyeShiftTransform(look)}"><g transform="${EYE_SIZE_TRANSFORM}"><g class="l"><g class="e"><path d="${BLOB_LEFT_EYE}"/><path d="${BLOB_RIGHT_EYE}"/></g></g></g></g>`;
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"${dimensions}${thinking ? ' class="t"' : ""}>` +
    // CDATA, because an image is parsed as XML.
    (motion ? `<style><![CDATA[${IMAGE_MOTION}]]></style>` : "") +
    disc +
    `<g class="b"><g transform="${blobTransform(look, background)}">` +
    `<path d="${BLOB_BODY}" fill="${body}"/>` +
    `<path d="${BLOB_SHEEN}" fill="#fff" fill-opacity="0.4"/>` +
    (thinking ? `<g transform="${THINKING_EYES}">${eyes}</g>` : eyes) +
    "</g></g></svg>"
  );
}
