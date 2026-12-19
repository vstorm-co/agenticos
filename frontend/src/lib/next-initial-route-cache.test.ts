import { registerHooks } from "node:module";
import { afterEach, beforeAll, expect, it } from "vitest";
import type { InitialRSCPayload } from "next/dist/shared/lib/app-router-types";

let createInitialRouterState: typeof import("next/dist/client/components/router-reducer/create-initial-router-state.js").createInitialRouterState;
let readRouteCacheEntry: typeof import("next/dist/client/components/segment-cache/cache.js").readRouteCacheEntry;
let createCacheKey: typeof import("next/dist/client/components/segment-cache/cache-key.js").createCacheKey;

beforeAll(async () => {
  // Next supplies this bundler alias in the browser. Use its real Node decoder
  // in this test; the actual initializer, transport tree and route cache remain
  // unmocked, and no Flight stream or network request is needed.
  const alias = registerHooks({
    resolve(specifier, context, nextResolve) {
      return nextResolve(
        specifier === "react-server-dom-webpack/client"
          ? "next/dist/compiled/react-server-dom-webpack/client.node"
          : specifier,
        context,
      );
    },
  });
  try {
    ({ createInitialRouterState } =
      await import("next/dist/client/components/router-reducer/create-initial-router-state.js"));
    ({ readRouteCacheEntry } = await import("next/dist/client/components/segment-cache/cache.js"));
    ({ createCacheKey } = await import("next/dist/client/components/segment-cache/cache-key.js"));
  } finally {
    alias.deregister();
  }
});

afterEach(() => window.history.replaceState(null, "", "/"));

function initialPayload(pathname: string, search: string): InitialRSCPayload {
  const data = { r: "page", p: false, v: null };
  return {
    c: ["", `${pathname}${search}`],
    q: search,
    i: false,
    t: {
      t: {
        s: "",
        d: data,
        c: new Map([
          [
            "children",
            { s: pathname, d: data, c: new Map([["children", { s: "__PAGE__", d: data }]]) },
          ],
        ]),
      },
      h: data,
    },
    m: undefined,
    G: [() => null, undefined],
    S: false,
  };
}

it.each([
  { segment: "plain", hash: "#anchor" },
  { segment: "nested", hash: "#anchor#valid" },
  { segment: "unicode", hash: "#ti%E1%BA%BFng-vi%E1%BB%87t" },
  { segment: "empty", hash: "" },
])(
  "keeps the initial fragment $hash in history but out of the shared route cache",
  ({ segment, hash }) => {
    const pathname = `initial-cache-${segment}`;
    const path = `/${pathname}?cache_case=preserved`;
    window.history.replaceState(null, "", `${path}${hash}`);
    const state = createInitialRouterState({
      navigatedAt: Date.now(),
      initialRSCPayload: initialPayload(pathname, window.location.search),
      location: window.location,
    });
    const route = readRouteCacheEntry(Date.now(), createCacheKey(window.location.href, null));

    expect(state.canonicalUrl).toBe(`${path}${hash}`);
    expect(window.location.hash).toBe(hash);
    expect(route).not.toBeNull();
    if (!route) throw new Error("The initial route was not discovered");
    expect(route.canonicalUrl).toBe(path);
  },
);

it("preserves the server canonical URL without seeding a browser route cache", () => {
  const path = "/initial-cache-server?cache_case=server";
  const before = window.location.href;
  const state = createInitialRouterState({
    navigatedAt: Date.now(),
    initialRSCPayload: initialPayload("initial-cache-server", "?cache_case=server"),
    location: null,
  });

  expect(state.canonicalUrl).toBe(path);
  expect(window.location.href).toBe(before);
  expect(
    readRouteCacheEntry(
      Date.now(),
      createCacheKey(new URL(path, window.location.origin).href, null),
    ),
  ).toBeNull();
});
