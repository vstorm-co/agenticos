import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { Plugin } from "vite";

import { CONSOLE_CONTRACT } from "../src/lib/console-contract";
import { locales } from "../src/lib/locales";
import { localPages } from "./pages";

/** Writes `manifest.json`: what the app needs to know about the package it carries. */
export function manifestPlugin(root: string): Plugin {
  return {
    name: "agenticos-manifest",
    apply: "build",
    // After the page is written, since the app serves it with the server's name in it.
    writeBundle({ dir }) {
      const manifest = {
        contract: CONSOLE_CONTRACT,
        locales,
        screens: localPages(root).map(({ pattern }) => pattern),
        html: readFileSync(join(dir!, "index.html"), "utf8"),
      };
      this.fs.writeFile(join(dir!, "manifest.json"), JSON.stringify(manifest));
    },
  };
}
