import { createHash } from "node:crypto";
import { resolve } from "node:path";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin, type ProxyOptions } from "vite";

import { APPEARANCE_BOOTSTRAP_SCRIPT } from "../src/lib/appearance";
import { MOTION_BOOTSTRAP_SCRIPT } from "../src/lib/motion-preference";
import { localFontsPlugin } from "./fonts";
import { manifestPlugin } from "./manifest";
import { localPages, localPagesPlugin } from "./pages";

const frontend = resolve(import.meta.dirname, "..");
const screens = resolve(frontend, "src/app/[locale]");
const shim = (name: string) => resolve(import.meta.dirname, "next", name);

/** Theme and motion before the first paint, as `RootLayout` sets them. */
function bootPlugin(): Plugin {
  const source = `${MOTION_BOOTSTRAP_SCRIPT};\n${APPEARANCE_BOOTSTRAP_SCRIPT};`;
  const hash = createHash("sha256").update(source).digest("hex").slice(0, 8);
  const name = `assets/boot-${hash}.js`;
  return {
    name: "agenticos-boot",
    configureServer: (server) => {
      server.middlewares.use(`/${name}`, (_, response) => {
        response.setHeader("Content-Type", "text/javascript");
        response.end(source);
      });
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: name, source });
    },
    // A file and not an inline script, which the app's own policy refuses.
    transformIndexHtml: (html) => html.replace("<!-- boot -->", `<script src="/${name}"></script>`),
  };
}

/** Everything but the local screens and their files comes from `CONSOLE_SERVER`. */
function serverProxy(): Record<string, ProxyOptions> {
  const target = process.env.CONSOLE_SERVER;
  if (!target) return {};
  // `/` opens the chat, as `main.tsx` has it.
  const patterns = ["", ...localPages(screens).map(({ pattern }) => pattern)];
  const tests = patterns.map(
    (pattern) =>
      new RegExp(`^(?:/[a-z]{2}(?:-[a-z]+)?)?${pattern.replace(/\[[^\]]+\]/g, "[^/]+")}/?$`),
  );
  const own = /^\/(?:assets\/|@|node_modules\/|src\/|next\/|[\w-]+\.tsx?(?:$|\?)|index\.html)/;
  return {
    "/": {
      target,
      bypass: (request) => {
        const path = request.url?.split("?")[0] ?? "/";
        if (own.test(path)) return request.url;
        const page = request.headers["sec-fetch-dest"] === "document";
        return page && tests.some((test) => test.test(path)) ? "/index.html" : undefined;
      },
    },
  };
}

export default defineConfig({
  root: import.meta.dirname,
  publicDir: false,
  plugins: [
    localPagesPlugin(screens),
    localFontsPlugin(resolve(frontend, "src/app")),
    bootPlugin(),
    manifestPlugin(screens),
    react(),
  ],
  resolve: {
    alias: [
      { find: /^next\/navigation(?:\.js)?$/, replacement: shim("navigation.ts") },
      { find: /^next\/link(?:\.js)?$/, replacement: shim("link.tsx") },
      { find: /^next\/dynamic(?:\.js)?$/, replacement: shim("dynamic.tsx") },
      { find: /^next\/image(?:\.js)?$/, replacement: shim("image.tsx") },
      { find: /^next-intl\/server$/, replacement: shim("intl-server.ts") },
      { find: /^@\//, replacement: `${frontend}/src/` },
    ],
  },
  build: { outDir: resolve(frontend, "local-dist"), emptyOutDir: true, target: "safari16" },
  server: { proxy: serverProxy() },
  preview: { proxy: serverProxy() },
});
