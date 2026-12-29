import { describe, expect, it } from "vitest";

import {
  LOCALE_COOKIE_NAME,
  localePrefixOf,
  pathInCurrentLocale,
  pickedLocale,
  routing,
} from "@/lib/locale-routing";

describe("localePrefixOf", () => {
  it("names the locale a prefixed path carries", () => {
    expect(localePrefixOf("/pl/agents")).toBe("pl");
    expect(localePrefixOf("/pl")).toBe("pl");
    expect(localePrefixOf("/en/agents")).toBe("en");
    expect(localePrefixOf("/tr/login")).toBe("tr");
    expect(localePrefixOf("/uk/login")).toBe("uk");
    expect(localePrefixOf("/VI/login")).toBe("vi");
    expect(localePrefixOf("/zh-hans/login")).toBe("zh-hans");
    expect(localePrefixOf("/ZH-Hans/login")).toBe("zh-hans");
    expect(localePrefixOf("/zh-hant/login")).toBe("zh-hant");
    expect(localePrefixOf("/ZH-Hant/login")).toBe("zh-hant");
    expect(localePrefixOf("/it/login")).toBe("it");
    expect(localePrefixOf("/IT/login")).toBe("it");
    expect(localePrefixOf("/ro/login")).toBe("ro");
    expect(localePrefixOf("/RO/login")).toBe("ro");
  });

  it("answers null for a path that carries none", () => {
    expect(localePrefixOf("/agents")).toBeNull();
    expect(localePrefixOf("/")).toBeNull();
    expect(localePrefixOf("")).toBeNull();
  });

  it("does not mistake a route whose first segment merely starts with a locale", () => {
    expect(localePrefixOf("/plans")).toBeNull();
    expect(localePrefixOf("/environments")).toBeNull();
  });

  it("names it whatever case the path wrote it in", () => {
    // next-intl matches a prefix case-insensitively, so a path it treats as Polish
    // must be treated as Polish here too - see `middleware.test.ts` for what a
    // disagreement costs.
    expect(localePrefixOf("/PL/agents")).toBe("pl");
    expect(localePrefixOf("/En")).toBe("en");
  });
});

describe("pickedLocale", () => {
  it("names a locale this deployment serves", () => {
    expect(pickedLocale("pl")).toBe("pl");
    expect(pickedLocale("tr")).toBe("tr");
    expect(pickedLocale("uk")).toBe("uk");
    expect(pickedLocale("vi")).toBe("vi");
    expect(pickedLocale("zh-hans")).toBe("zh-hans");
    expect(pickedLocale("zh-hant")).toBe("zh-hant");
    expect(pickedLocale("it")).toBe("it");
    expect(pickedLocale("ro")).toBe("ro");
  });

  it("answers null for the default, which needs no prefix", () => {
    expect(pickedLocale("en")).toBeNull();
  });

  it("answers null for nothing, for empty, and for a locale we do not serve", () => {
    expect(pickedLocale(undefined)).toBeNull();
    expect(pickedLocale("")).toBeNull();
    expect(pickedLocale("es")).toBeNull();
  });
});

describe("routing", () => {
  it("writes the cookie the middleware reads", () => {
    // The switch persists nothing if these two names drift apart, and the
    // symptom is silent: the URL prefix carries the locale for the current page.
    expect(routing.localeCookie).toMatchObject({ name: LOCALE_COOKIE_NAME });
  });

  it("keeps the locale beyond the browser session", () => {
    expect(routing.localeCookie).toMatchObject({ maxAge: 60 * 60 * 24 * 365 });
  });

  it("leaves accept-language sniffing off", () => {
    expect(routing.localeDetection).toBe(false);
    expect(routing.localePrefix).toBe("as-needed");
  });
});

it.each([
  ["/pl/chat", "/pl/room"],
  ["/PL/chat", "/pl/room"],
  ["/chat", "/room"],
  ["/en/chat", "/room"],
])("links from %s to %s", (from, to) => {
  expect(pathInCurrentLocale(from, "/room")).toBe(to);
});
