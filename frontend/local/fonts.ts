import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { Plugin } from "vite";

const MODULE = "virtual:local-fonts.css";

/**
 * The faces `RootLayout` declares through `next/font/local`, as plain CSS.
 *
 * Read from the layout itself: written out twice, a new subset would reach the
 * browser and not the app.
 */
export function fontFaces(layout: string, folder: string): string {
  const faces: string[] = [];
  const variables: string[] = [];
  for (const [, name, body] of layout.matchAll(/const (\w+) = localFont\(\{([\s\S]*?)\n\}\);/g)) {
    const read = (pattern: RegExp) => pattern.exec(body!)?.[1];
    const family = read(/prop: "font-family", value: "([^"]+)"/) ?? name!;
    const range = read(/(U\+[^"]+)"/);
    faces.push(
      `@font-face { font-family: "${family}"; font-display: swap; font-weight: ${read(/weight: "([^"]+)"/)}; ` +
        `src: url("${join(folder, read(/src: "([^"]+)"/)!)}") format("woff2"); unicode-range: ${range}; }`,
    );
    variables.push(`${read(/variable: "([^"]+)"/)}: "${family}";`);
  }
  if (faces.length === 0) throw new Error("RootLayout declares no fonts");
  return `${faces.join("\n")}\n:root { ${variables.join(" ")} }\n`;
}

export function localFontsPlugin(app: string): Plugin {
  return {
    name: "agenticos-local-fonts",
    resolveId: (id) => (id === MODULE ? join(app, "local-fonts.css") : undefined),
    load: (id) =>
      id === join(app, "local-fonts.css")
        ? fontFaces(readFileSync(join(app, "layout.tsx"), "utf8"), app)
        : undefined,
  };
}
