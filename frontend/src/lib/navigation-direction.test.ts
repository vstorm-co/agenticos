import { expect, it, vi } from "vitest";
import { directionFor } from "./navigation-direction";

it("keeps a back transition stable on rerender and resets the next push", () => {
  expect(directionFor("/first")).toBe("forward");
  window.dispatchEvent(new PopStateEvent("popstate"));
  expect(directionFor("/previous")).toBe("back");
  expect(directionFor("/previous")).toBe("back");
  expect(directionFor("/next")).toBe("forward");
});

it("knows of a walk back before a router that listened first renders its page", async () => {
  let asked: (pathname: string) => string = () => "unasked";
  let seen = "";
  const router = () => {
    seen = asked("/list");
  };
  window.addEventListener("popstate", router);
  vi.resetModules();
  asked = (await import("./navigation-direction")).directionFor;
  asked("/detail");
  window.dispatchEvent(new PopStateEvent("popstate"));
  window.removeEventListener("popstate", router);
  expect(seen).toBe("back");
});
