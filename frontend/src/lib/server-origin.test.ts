import { afterEach, describe, expect, it } from "vitest";

import { serverOrigin } from "./server-origin";

afterEach(() => {
  document.head.innerHTML = "";
});

describe("serverOrigin", () => {
  it("is the page's own in a browser", () => {
    expect(serverOrigin()).toBe(window.location.origin);
  });

  it("is the server's in a console packaged in an app", () => {
    document.head.innerHTML = '<meta name="agenticos-server" content="https://acme.test">';
    expect(serverOrigin()).toBe("https://acme.test");
  });
});
