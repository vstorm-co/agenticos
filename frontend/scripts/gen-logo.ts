/**
 * Write the AgenticOS identity's derived files from `brand/`, where it is kept.
 *
 * The identity is "Blobby A": a character that stands in for the first A of the
 * name. `brand/` holds its drawings as the designer delivered them; the surfaces
 * that show it cannot all read those files. MkDocs and the README want a path
 * under `docs/`, the console draws inside a `next/og` image where only a data URI
 * survives, and a desktop icon sits on the platform's own grid. All of them are
 * written here, so none of them is a second drawing.
 *
 * `gen-logo.test.ts` fails when a re-run would change any of them. The desktop
 * app's icon set is rasterised from the last:
 *
 *     bun run gen:logo
 *     cd ../desktop && bunx @tauri-apps/cli icon src-tauri/app-icon.svg -o src-tauri/icons
 *     cd ../mobile && bunx @tauri-apps/cli icon src-tauri/app-icon.svg -o src-tauri/icons
 */
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const BRAND = join(here, "..", "..", "brand");
const DOCS_ASSETS = join(here, "..", "..", "docs", "assets");

export const MARK_SOURCE = join(BRAND, "mark.svg");
export const MARK_DARK_SOURCE = join(BRAND, "mark-dark.svg");
export const LOGO_LIGHT_SOURCE = join(BRAND, "logo-light.svg");
export const LOGO_DARK_SOURCE = join(BRAND, "logo-dark.svg");

/** MkDocs' header is black in both schemes, so it carries the dark character. */
export const DOCS_MARK = join(DOCS_ASSETS, "logo.svg");
export const DOCS_FAVICON = join(DOCS_ASSETS, "favicon.svg");
export const DOCS_LOGO_LIGHT = join(DOCS_ASSETS, "logo-light.svg");
export const DOCS_LOGO_DARK = join(DOCS_ASSETS, "logo-dark.svg");
export const LOGO_TS = join(here, "..", "src", "lib", "logo.generated.ts");
export const APP_ICON_SVG = join(here, "..", "..", "desktop", "src-tauri", "app-icon.svg");
/** The phone app's icon, full-bleed: iOS and Android draw the corner radius themselves. */
export const MOBILE_ICON_SVG = join(here, "..", "..", "mobile", "src-tauri", "app-icon.svg");

/** The app icon's ground, sampled from `brand/app-icon-1024.png`. */
const ICON_GROUND = "#201A3D";
/** Where the character sits on the 1024 icon, as `brand/app-icon-1024.png` places it. */
const ICON_OFFSET = 134;
const ICON_SCALE = 2.99;

function read(path: string): string {
  return readFileSync(path, "utf8");
}

/** A drawing's inner markup, with its `<svg>`, `<title>` and `<desc>` taken off. */
function body(svg: string): string {
  const inner = /^<svg[^>]*>([\s\S]*)<\/svg>\s*$/.exec(svg.trim())?.[1];
  if (inner === undefined) throw new Error("a brand drawing is not a single <svg>");
  return inner
    .replace(/<title>[\s\S]*?<\/title>/, "")
    .replace(/<desc>[\s\S]*?<\/desc>/, "")
    .trim();
}

/**
 * The app icon: the dark character on its own ground, as a square SVG.
 *
 * Drawn rather than read from the PNG because the console renders it into
 * favicons with `next/og`, where a 1024px raster would ride in every client bundle
 * that shows the mark.
 */
export function buildAppIcon(): string {
  return (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024"' +
    ' role="img" aria-label="AgenticOS">\n' +
    "  <title>AgenticOS</title>\n" +
    `  <rect width="1024" height="1024" fill="${ICON_GROUND}"/>\n` +
    `  <g transform="translate(${ICON_OFFSET} ${ICON_OFFSET}) scale(${ICON_SCALE})">${body(read(MARK_DARK_SOURCE))}</g>\n` +
    "</svg>\n"
  );
}

/**
 * The desktop icon on the macOS grid: a 1024 canvas with the icon at 824, rounded.
 *
 * A dock draws every icon at one size and expects the margin to be in the
 * artwork, so an icon that fills its canvas reads a size larger than the icons
 * beside it.
 */
export function buildDesktopIcon(): string {
  const scale = 824 / 1024;
  return (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">\n' +
    `  <rect x="100" y="100" width="824" height="824" rx="185" fill="${ICON_GROUND}"/>\n` +
    `  <g transform="translate(100 100) scale(${scale}) translate(${ICON_OFFSET} ${ICON_OFFSET}) scale(${ICON_SCALE})">${body(read(MARK_DARK_SOURCE))}</g>\n` +
    "</svg>\n"
  );
}

/** A drawing as a percent-encoded data URI, for surfaces that cannot load a file. */
function dataUri(svg: string): string {
  // Percent-encoded rather than base64: a client component and Satori inside
  // `next/og` both read this, and neither `btoa` nor `Buffer` exists in both.
  return `data:image/svg+xml,${encodeURIComponent(svg.split(/\s+/).join(" ").trim())}`;
}

/** The console's copies: the icon, the character and the full logo, as data URIs. */
export function buildModule(): string {
  const icon = buildAppIcon();
  const marks = [read(MARK_SOURCE), read(MARK_DARK_SOURCE)];
  const logos = [read(LOGO_LIGHT_SOURCE), read(LOGO_DARK_SOURCE)];
  const version = createHash("sha256")
    .update([icon, ...marks, ...logos].join("\n"))
    .digest("hex")
    .slice(0, 8);
  return (
    "// Generated by scripts/gen-logo.ts from brand/ - do not edit.\n\n" +
    "/** The AgenticOS app icon: the character on its own ground, for favicons and tiles. */\n" +
    `export const LOGO_DATA_URI =\n  "${dataUri(icon)}";\n\n` +
    "/** The character alone, for a light background. */\n" +
    `export const MARK_DATA_URI =\n  "${dataUri(marks[0]!)}";\n\n` +
    "/** The character alone, for a dark background. */\n" +
    `export const MARK_DARK_DATA_URI =\n  "${dataUri(marks[1]!)}";\n\n` +
    "/** The full logo, the character as its first letter, for a light background. */\n" +
    `export const WORDMARK_DATA_URI =\n  "${dataUri(logos[0]!)}";\n\n` +
    "/** The full logo for a dark background. */\n" +
    `export const WORDMARK_DARK_DATA_URI =\n  "${dataUri(logos[1]!)}";\n\n` +
    "/** Width over height of the full logo, so it keeps its proportions at any height. */\n" +
    `export const WORDMARK_RATIO = ${wordmarkRatio(logos[0]!)};\n\n` +
    "/** Changes with the identity, so a browser holding the old favicon asks again. */\n" +
    `export const LOGO_VERSION = "${version}";\n`
  );
}

function wordmarkRatio(svg: string): number {
  const box = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg);
  if (box === null) throw new Error("the full logo has no viewBox");
  return Math.round((Number(box[1]) / Number(box[2])) * 1000) / 1000;
}

/** Every derived file and the text it should hold. */
export function wanted(): [string, string][] {
  return [
    [DOCS_MARK, read(MARK_DARK_SOURCE)],
    [DOCS_FAVICON, buildAppIcon()],
    [DOCS_LOGO_LIGHT, read(LOGO_LIGHT_SOURCE)],
    [DOCS_LOGO_DARK, read(LOGO_DARK_SOURCE)],
    [LOGO_TS, buildModule()],
    [APP_ICON_SVG, buildDesktopIcon()],
    [MOBILE_ICON_SVG, buildAppIcon()],
  ];
}

function main(): number {
  for (const [path, text] of wanted()) {
    let current: string | null = null;
    try {
      current = readFileSync(path, "utf8");
    } catch {
      // Not written yet; the write below creates it.
    }
    if (current === text) continue;
    writeFileSync(path, text);
    console.log(`wrote ${path}`);
  }
  return 0;
}

const entry = process.argv[1];
if (entry !== undefined && import.meta.url === pathToFileURL(entry).href) {
  process.exit(main());
}
