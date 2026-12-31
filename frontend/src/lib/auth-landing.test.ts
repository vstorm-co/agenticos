import { afterEach, describe, expect, it, vi } from "vitest";

import {
  goToDestination,
  honouredReturnTo,
  isSignInPage,
  postRegistrationDestination,
  postSignInDestination,
  signInPageHref,
} from "./auth-landing";
import { ROUTES } from "./constants";

describe("postSignInDestination", () => {
  it("defaults to the conversation workspace", () => {
    expect(postSignInDestination()).toBe(ROUTES.CHAT);
    expect(postSignInDestination(null)).toBe(ROUTES.CHAT);
  });

  // Signing out and in again in the same tab: the guard had already moved to
  // the login page and handed it `returnTo=/login`, and a fresh session sent
  // back there waited on "Logging in..." until the app was restarted.
  it.each([
    "/login",
    "/lo%67in",
    "/%72egister",
    "/%70l/login",
    "/pl/reset%2dpassword",
    "/login?returnTo=%2Flogin",
    "/login/",
    "/vi/login",
    "/register",
    "/forgot-password",
    "/reset-password?token=t",
    "/magic-link-sent",
  ])("never sends a fresh session back to a sign-in page: %s", (path) => {
    expect(isSignInPage(path)).toBe(true);
    expect(postSignInDestination(path)).toBe(ROUTES.CHAT);
  });

  it("still honours pages that only look alike", () => {
    expect(isSignInPage("/settings/sign-ins")).toBe(false);
    expect(isSignInPage("/%E0%A4%A")).toBe(false);
    expect(postSignInDestination("/agents/%6cogin-helper")).toBe("/agents/%6cogin-helper");
    expect(postSignInDestination("/agents/login-helper")).toBe("/agents/login-helper");
  });

  it("honours a same-origin path, query and fragment included", () => {
    expect(postSignInDestination("/agents/a-1")).toBe("/agents/a-1");
    expect(postSignInDestination("/chat?id=c-1")).toBe("/chat?id=c-1");
    expect(postSignInDestination("/agents/a-1?tab=spec#monthly")).toBe(
      "/agents/a-1?tab=spec#monthly",
    );
  });

  // None is "fixed up" into something safe: a sanitised open redirect is
  // still an open redirect. The control characters are "//evil.example" in
  // disguise - the URL parser strips tab, LF and CR before parsing.
  it.each([
    "//evil.example/phish",
    "/\\evil.example",
    "https://evil.example",
    "javascript:alert(1)",
    "agents",
    "",
    "/\t/evil.example",
    "/\n/evil.example",
    "/\r/evil.example",
  ])("refuses %j and falls back to the conversation workspace", (path) => {
    expect(postSignInDestination(path)).toBe(ROUTES.CHAT);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("getting to where a fresh session lands", () => {
  it("navigates softly when the path carries no fragment", () => {
    const navigate = vi.fn();

    goToDestination("/agents/a-1", navigate);

    expect(navigate).toHaveBeenCalledWith("/agents/a-1");
  });

  it("loads the document for an app that carries the console", () => {
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({
      ...window.location,
      assign,
    } as unknown as Location);
    window.__AGENTICOS_SHELL__ = {
      platform: "ios",
      version: "1.0.0",
      window: "main",
      vibrancy: false,
      packagedConsole: true,
    };
    const navigate = vi.fn();

    goToDestination("/chat", navigate);

    delete window.__AGENTICOS_SHELL__;
    expect(assign).toHaveBeenCalledWith("/chat");
    expect(navigate).not.toHaveBeenCalled();
  });

  it("loads the document when it does", () => {
    // next@16.2's segment cache appends the fragment a second time on a soft
    // navigation, so `/path#x` arrives as `/path#x#x` in a production build.
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({
      ...window.location,
      assign,
    } as unknown as Location);
    const navigate = vi.fn();

    goToDestination("/agents/a-1#tools", navigate);

    expect(assign).toHaveBeenCalledWith("/agents/a-1#tools");
    expect(navigate).not.toHaveBeenCalled();
  });
});

it("replaces browser history for a signed-in fragment redirect", () => {
  const replace = vi.fn();
  const assign = vi.fn();
  vi.spyOn(window, "location", "get").mockReturnValue({
    ...window.location,
    assign,
    replace,
  } as Location);
  const navigate = vi.fn();
  goToDestination("/agents/a-1#tools", navigate, true);
  expect(replace).toHaveBeenCalledWith("/agents/a-1#tools");
  expect(assign).not.toHaveBeenCalled();
  expect(navigate).not.toHaveBeenCalled();
});

describe("signInPageHref", () => {
  it("carries where the visitor was headed on to the next sign-in page", () => {
    const landing = "/invitations/pending?flow=0123456789abcdef0123456789abcdef";

    expect(signInPageHref(ROUTES.FORGOT_PASSWORD, landing)).toBe(
      `${ROUTES.FORGOT_PASSWORD}?returnTo=${encodeURIComponent(landing)}`,
    );
  });

  it("leaves the link plain when there is nowhere to return to", () => {
    expect(signInPageHref(ROUTES.LOGIN, null)).toBe(ROUTES.LOGIN);
    expect(signInPageHref(ROUTES.LOGIN, "")).toBe(ROUTES.LOGIN);
  });
});

describe("honouredReturnTo", () => {
  it("answers a path here that is not a sign-in page", () => {
    expect(honouredReturnTo("/invitations/pending?flow=x")).toBe("/invitations/pending?flow=x");
  });

  it.each([
    ["nothing", null],
    ["another origin", "https://evil.example/agents"],
    ["a sign-in page", "/login?returnTo=%2Fchat"],
  ])("answers null for %s", (_, returnTo) => {
    expect(honouredReturnTo(returnTo)).toBeNull();
  });
});

describe("postRegistrationDestination", () => {
  it.each([
    undefined,
    null,
    "/chat?id=123",
    "https://evil.example",
    "/invitations/raw-token",
    "/\\[",
    "/\t\\[",
  ])("starts new accounts in onboarding instead of %j", (returnTo) => {
    expect(postRegistrationDestination(returnTo)).toBe("/onboarding?welcome=1&entry=account");
  });

  it("sends an account made from a staged invitation to join it first", () => {
    const flow = "0123456789abcdef0123456789abcdef";
    expect(postRegistrationDestination(`/invitations/pending?flow=${flow}`)).toBe(
      `/invitations/pending?flow=${flow}`,
    );
    expect(postRegistrationDestination(`/de/invitations/pending?flow=${flow}`)).toBe(
      `/invitations/pending?flow=${flow}`,
    );
    expect(postRegistrationDestination("/invitations/pending?flow=invalid")).toBe(
      "/onboarding?welcome=1&entry=account",
    );
  });
});
