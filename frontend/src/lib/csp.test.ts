import { describe, expect, it } from "vitest";

import { contentSecurityPolicy, cspDirectives } from "./csp";
import { DEFAULT_PUBLIC_CONFIG, type PublicConfig } from "./public-config";

/**
 * A policy is a list of quiet refusals, which is why it is worth a test.
 *
 * A missing directive breaks nothing that a build or a log would notice: the
 * page renders, one pane inside it is empty, and the reason is a line in one
 * visitor's browser console. `frame-src` was absent for exactly that long, and
 * every PDF and HTML preview in the product was blank (#1039).
 */
const SPLIT_ORIGIN: PublicConfig = {
  ...DEFAULT_PUBLIC_CONFIG,
  apiUrl: "https://api.acme.example",
  wsUrl: "wss://ws.acme.example",
};

/** A stand-in for the per-request value the middleware generates. */
const NONCE = "r4nd0mN0nc3VALUE==";

describe("the console's content security policy", () => {
  const directives = cspDirectives(DEFAULT_PUBLIC_CONFIG, NONCE);

  it("carries this request's script nonce and no 'unsafe-inline'", () => {
    // The whole point of #1624: the app router's inline flight scripts are trusted
    // by the nonce, not by opening the door to every inline script. `'unsafe-inline'`
    // gone, `'strict-dynamic'` present so the nonce's trust reaches the chunks those
    // scripts load.
    expect(directives["script-src"]).toContain(`'nonce-${NONCE}'`);
    expect(directives["script-src"]).toContain("'strict-dynamic'");
    expect(directives["script-src"]).not.toContain("'unsafe-inline'");
    expect(contentSecurityPolicy(DEFAULT_PUBLIC_CONFIG, NONCE)).toContain(
      `script-src 'self' 'unsafe-eval' 'nonce-${NONCE}' 'strict-dynamic'`,
    );
  });

  it("plays authorized video and audio blobs without allowing external media origins", () => {
    expect(directives["media-src"]).toEqual(["'self'", "blob:"]);
    expect(contentSecurityPolicy(DEFAULT_PUBLIC_CONFIG, NONCE)).toContain("media-src 'self' blob:");
    expect(cspDirectives(SPLIT_ORIGIN, NONCE)["media-src"]).toEqual(["'self'", "blob:"]);
    expect(directives["default-src"]).toEqual(["'self'"]);
  });

  it("frames a blob, because that is what a document preview is", () => {
    // The viewer fetches the bytes, mints a blob URL and puts it in an iframe.
    // Without this the policy falls back to `default-src 'self'` and refuses it.
    expect(directives["frame-src"]).toContain("blob:");
    expect(contentSecurityPolicy(DEFAULT_PUBLIC_CONFIG, NONCE)).toContain("frame-src 'self' blob:");
  });

  it("frames the route artifact pages are served from, and only that one", () => {
    // An artifact is agent-authored script, so it is framed from its own origin
    // under a `sandbox` policy the backend sets - never minted into a blob here.
    // The address the backend signs is `{ARTIFACT_ORIGIN}/api/v1/artifact-content/`
    // plus the token, prefix and all.
    const moved: PublicConfig = {
      ...SPLIT_ORIGIN,
      artifactUrl: "https://content.acme-pages.example/path",
    };
    expect(cspDirectives(moved, NONCE)["frame-src"]).toEqual([
      "'self'",
      "blob:",
      "https://content.acme-pages.example/path/api/v1/artifact-content/",
    ]);
  });

  it("does not frame the rest of the API when artifacts share its origin", () => {
    // `ARTIFACT_ORIGIN` unset puts the pages on the API's own origin, and allowing
    // that origin allowed every API route in a frame.
    expect(directives["frame-src"]).toEqual([
      "'self'",
      "blob:",
      `${DEFAULT_PUBLIC_CONFIG.apiUrl}/api/v1/artifact-content/`,
    ]);
    expect(directives["frame-src"]).not.toContain(DEFAULT_PUBLIC_CONFIG.apiUrl);
  });

  it("does not frame a data URL", () => {
    // A document of somebody else's choosing, running as this origin. A blob URL
    // can only be minted by this origin's own script; a data URL is whatever was
    // in the markup.
    expect(directives["frame-src"]).not.toContain("data:");
  });

  it("lets nobody frame the console", () => {
    expect(directives["frame-ancestors"]).toEqual(["'none'"]);
  });

  it("keeps every fetch and form on this origin", () => {
    expect(directives["default-src"]).toEqual(["'self'"]);
    expect(directives["form-action"]).toEqual(["'self'"]);
    expect(directives["base-uri"]).toEqual(["'self'"]);
  });

  it("lets the browser reach exactly the API and the socket the deployment named", () => {
    // The hosted chat uploads straight to `PUBLIC_API_URL` and the chat opens
    // `PUBLIC_WS_URL`; a policy that named `localhost` and a scheme-wide `wss:`
    // blocked the first on a split-origin deployment and let the second open to
    // any host (#1416 review).
    expect(cspDirectives(SPLIT_ORIGIN, NONCE)["connect-src"]).toEqual([
      "'self'",
      "https://api.acme.example",
      "wss://ws.acme.example",
      "https://analytics-agenticos.testapp.ovh",
    ]);
  });

  it("names an origin, never a path, and names it once", () => {
    const withPaths: PublicConfig = {
      ...SPLIT_ORIGIN,
      apiUrl: "https://acme.example/api",
      wsUrl: "wss://acme.example/ws",
    };
    expect(cspDirectives(withPaths, NONCE)["connect-src"]).toEqual([
      "'self'",
      "https://acme.example",
      "wss://acme.example",
      "https://analytics-agenticos.testapp.ovh",
    ]);
  });

  it("loads images from this origin and from bytes it already holds, and nowhere else", () => {
    // An image loads with no click, from an address someone else wrote; the exact
    // list makes widening it a decision somebody states here.
    expect(directives["img-src"]).toEqual(["'self'", "blob:", "data:"]);
    expect(cspDirectives(SPLIT_ORIGIN, NONCE)["img-src"]).toEqual(["'self'", "blob:", "data:"]);
  });

  it("names no scheme-wide source and no wildcard host anywhere", () => {
    // `wss:` alone is every WebSocket server there is; `*` in any directive is
    // the policy switched off for that resource type.
    for (const sources of Object.values(cspDirectives(SPLIT_ORIGIN, NONCE))) {
      expect(sources).not.toContain("*");
      for (const source of sources) expect(source).not.toMatch(/^wss?:$/);
    }
  });

  it("runs only this origin's own service worker", () => {
    expect(cspDirectives(DEFAULT_PUBLIC_CONFIG, NONCE)["worker-src"]).toEqual(["'self'"]);
  });

  it("forbids plugin content outright", () => {
    // `<object>`/`<embed>` are not covered by `default-src` on their own, and the
    // console renders none (#1416).
    expect(directives["object-src"]).toEqual(["'none'"]);
    expect(contentSecurityPolicy(DEFAULT_PUBLIC_CONFIG, NONCE)).toContain("object-src 'none'");
  });

  it("is one line, in the order the directives are written", () => {
    const policy = contentSecurityPolicy(DEFAULT_PUBLIC_CONFIG, NONCE);
    expect(policy).not.toContain("\n");
    expect(policy.startsWith("default-src 'self';")).toBe(true);
  });
});

it("does not allow collector connections when diagnostics is disabled", () => {
  const directives = cspDirectives({ ...SPLIT_ORIGIN, diagnosticsUrl: undefined }, NONCE);
  expect(directives["connect-src"]).not.toContain("https://analytics-agenticos.testapp.ovh");
});
