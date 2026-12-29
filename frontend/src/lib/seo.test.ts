import { afterEach, describe, expect, it, vi } from "vitest";

import { OG_LOCALE, SITE, pageMetadata, siteOrigin } from "./seo";

/**
 * The metadata every public page is built from.
 *
 * All of it is one thing: the canonical URL and its alternates. Getting them
 * wrong is the kind of error that is invisible on the page and visible in a
 * search index months later - a canonical that points at a path that 404s, or
 * two locales claiming the same URL.
 */
describe("pageMetadata", () => {
  it("keeps Vietnamese canonical URLs and Open Graph language together", () => {
    const meta = pageMetadata({
      title: "Điều khoản",
      description: "…",
      path: "/legal/terms",
      locale: "vi",
    });
    expect(meta.openGraph?.locale).toBe("vi_VN");
    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/vi/legal/terms`);
    expect(meta.openGraph?.alternateLocale).not.toContain("vi_VN");
    expect(meta.openGraph?.alternateLocale).toContain("en_US");
  });
  it("keeps Simplified Chinese canonical URLs and Open Graph language together", () => {
    const meta = pageMetadata({
      title: "条款",
      description: "…",
      path: "/legal/terms",
      locale: "zh-hans",
    });
    expect(meta.openGraph?.locale).toBe("zh_CN");
    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/zh-hans/legal/terms`);
    expect(meta.openGraph?.alternateLocale).not.toContain("zh_CN");
    expect(meta.openGraph?.alternateLocale).toContain("en_US");
  });
  it("keeps Traditional Chinese canonical URLs and Open Graph language together", () => {
    const meta = pageMetadata({
      title: "條款",
      description: "…",
      path: "/legal/terms",
      locale: "zh-hant",
    });
    expect(meta.openGraph?.locale).toBe("zh_TW");
    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/zh-hant/legal/terms`);
    expect(meta.openGraph?.alternateLocale).not.toContain("zh_TW");
    expect(meta.openGraph?.alternateLocale).toContain("zh_CN");
  });
  it("keeps Italian canonical URLs and Open Graph language together", () => {
    const meta = pageMetadata({
      title: "Termini",
      description: "…",
      path: "/legal/terms",
      locale: "it",
    });
    expect(meta.openGraph?.locale).toBe("it_IT");
    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/it/legal/terms`);
    expect(meta.openGraph?.alternateLocale).not.toContain("it_IT");
    expect(meta.openGraph?.alternateLocale).toContain("en_US");
  });
  it("keeps Romanian canonical URLs and Open Graph language together", () => {
    const meta = pageMetadata({
      title: "Termeni",
      description: "…",
      path: "/legal/terms",
      locale: "ro",
    });
    expect(meta.openGraph?.locale).toBe("ro_RO");
    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/ro/legal/terms`);
    expect(meta.openGraph?.alternateLocale).not.toContain("ro_RO");
    expect(meta.openGraph?.alternateLocale).toContain("en_US");
  });
  it("uses the Turkish Open Graph locale for Turkish pages", () => {
    const meta = pageMetadata({
      title: "Koşullar",
      description: "…",
      path: "/legal/terms",
      locale: "tr",
    });
    expect(meta.openGraph?.locale).toBe("tr_TR");
    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/tr/legal/terms`);
  });

  it("puts the locale in the canonical URL, because every public page has one", () => {
    const meta = pageMetadata({ title: "Terms", description: "…", path: "/legal/terms" });

    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/en/legal/terms`);
  });

  it("names the same page in every locale the deployment serves", () => {
    // Without the alternates each translation competes with the other as a
    // duplicate.
    const meta = pageMetadata({ title: "Terms", description: "…", path: "/legal/terms" });

    expect(meta.alternates?.languages).toEqual({
      en: `${siteOrigin()}/en/legal/terms`,
      pl: `${siteOrigin()}/pl/legal/terms`,
      de: `${siteOrigin()}/de/legal/terms`,
      tr: `${siteOrigin()}/tr/legal/terms`,
      fr: `${siteOrigin()}/fr/legal/terms`,
      nl: `${siteOrigin()}/nl/legal/terms`,
      pt: `${siteOrigin()}/pt/legal/terms`,
      uk: `${siteOrigin()}/uk/legal/terms`,
      vi: `${siteOrigin()}/vi/legal/terms`,
      "zh-hans": `${siteOrigin()}/zh-hans/legal/terms`,
      "zh-hant": `${siteOrigin()}/zh-hant/legal/terms`,
      bg: `${siteOrigin()}/bg/legal/terms`,
      it: `${siteOrigin()}/it/legal/terms`,
      ro: `${siteOrigin()}/ro/legal/terms`,
    });
  });

  it("canonicalises the home page as the locale root, not as a trailing slash", () => {
    const meta = pageMetadata({ title: SITE.name, description: "…" });

    expect(meta.alternates?.canonical).toBe(`${siteOrigin()}/en`);
    expect(meta.alternates?.languages).toEqual({
      en: `${siteOrigin()}/en`,
      pl: `${siteOrigin()}/pl`,
      de: `${siteOrigin()}/de`,
      tr: `${siteOrigin()}/tr`,
      fr: `${siteOrigin()}/fr`,
      nl: `${siteOrigin()}/nl`,
      pt: `${siteOrigin()}/pt`,
      uk: `${siteOrigin()}/uk`,
      vi: `${siteOrigin()}/vi`,
      "zh-hans": `${siteOrigin()}/zh-hans`,
      "zh-hant": `${siteOrigin()}/zh-hant`,
      bg: `${siteOrigin()}/bg`,
      it: `${siteOrigin()}/it`,
      ro: `${siteOrigin()}/ro`,
    });
  });

  it("leaves the brand to the title template", () => {
    // The root layout declares `%s | <brand>` and Next applies it to whatever a
    // page returns, so appending the brand here as well is how every title read
    // `Sign in | agenticos | Acme AI` - the template's half current, this half
    // frozen at build time.
    expect(pageMetadata({ title: "Terms", description: "…" }).title).toBe("Terms");
  });

  it("opts out of the template when the page's title is the brand", () => {
    // `absolute` is how Next is told to skip it. Without that the home page reads
    // "agenticos | agenticos".
    expect(pageMetadata({ title: SITE.name, description: "…" }).title).toEqual({
      absolute: SITE.name,
    });
  });

  it("carries the brand into the titles no template touches", () => {
    // OpenGraph and Twitter titles are not templated, so a shared link would
    // otherwise unfurl as a bare page name with no product on it.
    const meta = pageMetadata({ title: "Terms", description: "…" });

    expect(meta.openGraph?.title).toBe(`Terms | ${SITE.name}`);
    expect(meta.twitter?.title).toBe(`Terms | ${SITE.name}`);
  });

  it("uses the deployment's own name when the caller has read it", () => {
    // Every `generateMetadata` in the app passes it, so a renamed deployment is
    // not still `agenticos` on a shared link.
    const meta = pageMetadata({ title: "Terms", description: "…", brand: "Acme AI" });

    expect(meta.title).toBe("Terms");
    expect(meta.openGraph?.title).toBe("Terms | Acme AI");
    expect(meta.openGraph?.siteName).toBe("Acme AI");
    expect(meta.openGraph?.images).toEqual([
      expect.objectContaining({ alt: expect.stringContaining("Acme AI") }),
    ]);
  });

  it("opts out of the template when the title is the deployment's own name", () => {
    expect(pageMetadata({ title: "Acme AI", description: "…", brand: "Acme AI" }).title).toEqual({
      absolute: "Acme AI",
    });
  });

  it("takes a path with no leading slash and one with a trailing slash the same way", () => {
    // Both are what a caller writes by hand, and either would otherwise produce
    // a canonical nobody can reach.
    expect(
      pageMetadata({ title: "T", description: "…", path: "legal" }).alternates?.canonical,
    ).toBe(`${siteOrigin()}/en/legal`);
    expect(
      pageMetadata({ title: "T", description: "…", path: "/legal/" }).alternates?.canonical,
    ).toBe(`${siteOrigin()}/en/legal`);
  });

  it("says which locale a page is in, and which others exist", () => {
    const meta = pageMetadata({ title: "Regulamin", description: "…", locale: "pl" });

    expect(meta.openGraph?.locale).toBe(OG_LOCALE.pl);
    expect(meta.openGraph?.alternateLocale).toEqual([
      OG_LOCALE.en,
      OG_LOCALE.de,
      OG_LOCALE.tr,
      OG_LOCALE.fr,
      OG_LOCALE.nl,
      OG_LOCALE.pt,
      OG_LOCALE.uk,
      OG_LOCALE.vi,
      OG_LOCALE["zh-hans"],
      OG_LOCALE["zh-hant"],
      OG_LOCALE.bg,
      OG_LOCALE.it,
      OG_LOCALE.ro,
    ]);
  });

  it("falls back to the dynamic OG image, and takes an override", () => {
    expect(pageMetadata({ title: "T", description: "…" }).twitter?.images).toEqual([
      `${siteOrigin()}/opengraph-image`,
    ]);
    expect(
      pageMetadata({ title: "T", description: "…", ogImage: "https://cdn.example/x.png" }).twitter
        ?.images,
    ).toEqual(["https://cdn.example/x.png"]);
  });

  it("asks to be indexed, and asks not to be when told", () => {
    expect(pageMetadata({ title: "T", description: "…" }).robots).toMatchObject({ index: true });
    expect(pageMetadata({ title: "T", description: "…", noindex: true }).robots).toEqual({
      index: false,
      follow: false,
    });
  });

  it("leaves the Twitter handle out rather than emitting an empty one", () => {
    // `twitter:site` with no value is worse than no tag: it is a broken link to
    // an account that does not exist.
    const meta = pageMetadata({ title: "T", description: "…" });

    expect(SITE.twitter).toBe("");
    expect(meta.twitter).not.toHaveProperty("site");
  });
});

describe("the canonical origin", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("comes from the deployment, with any trailing slash removed", () => {
    // A trailing slash here produces `https://site.com//en` in every canonical
    // the site emits.
    vi.stubEnv("PUBLIC_SITE_URL", "https://agenticos.example/");

    expect(siteOrigin()).toBe("https://agenticos.example");
  });

  it("is read when asked, not when the module loaded (#1544)", () => {
    // One published image serves every deployment, so the origin has to be the
    // running server's environment rather than the build machine's.
    vi.stubEnv("PUBLIC_SITE_URL", "https://first.example");
    const canonical = pageMetadata({ title: "T", description: "…", path: "/login" }).alternates
      ?.canonical;
    vi.stubEnv("PUBLIC_SITE_URL", "https://second.example");

    expect(canonical).toBe("https://first.example/en/login");
    expect(siteOrigin()).toBe("https://second.example");
  });

  it("falls back to localhost so a dev build has absolute URLs at all", () => {
    vi.stubEnv("PUBLIC_SITE_URL", undefined);

    expect(siteOrigin()).toBe("http://localhost:3000");
  });
});
