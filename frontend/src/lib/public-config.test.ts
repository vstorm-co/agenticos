import { describe, expect, it } from "vitest";

import { DEFAULT_PUBLIC_CONFIG, readPublicConfig } from "./public-config";

/**
 * The browser's view of a deployment is read from the server's environment on
 * every request, so that one published image serves every deployment (#1544).
 * The parser is pure and the tests hand it plain objects.
 */
describe("readPublicConfig", () => {
  it("answers the localhost defaults when nothing is set", () => {
    expect(readPublicConfig({})).toEqual(DEFAULT_PUBLIC_CONFIG);
  });

  it("reads each URL from its own variable", () => {
    const config = readPublicConfig({
      PUBLIC_API_URL: "https://api.acme.example",
      PUBLIC_WS_URL: "wss://api.acme.example",
      PUBLIC_SITE_URL: "https://console.acme.example",
    });

    expect(config.apiUrl).toBe("https://api.acme.example");
    expect(config.wsUrl).toBe("wss://api.acme.example");
    expect(config.siteUrl).toBe("https://console.acme.example");
  });

  it("strips a trailing slash from every URL, so a joined path is never doubled", () => {
    // `https://site.com//en` in every canonical is what a trailing slash produces.
    const config = readPublicConfig({
      PUBLIC_API_URL: "https://api.acme.example/",
      PUBLIC_WS_URL: "wss://api.acme.example//",
      PUBLIC_SITE_URL: " https://console.acme.example/ ",
    });

    expect(config.apiUrl).toBe("https://api.acme.example");
    expect(config.wsUrl).toBe("wss://api.acme.example");
    expect(config.siteUrl).toBe("https://console.acme.example");
  });

  it("frames artifacts from the API unless the deployment moved them", () => {
    // The backend signs content addresses on `ARTIFACT_ORIGIN` when it is set and
    // on its own public address otherwise, so the two have to fall back the same way.
    expect(readPublicConfig({ PUBLIC_API_URL: "https://api.acme.example" }).artifactUrl).toBe(
      "https://api.acme.example",
    );
    expect(
      readPublicConfig({
        PUBLIC_API_URL: "https://api.acme.example",
        ARTIFACT_ORIGIN: "https://content.acme-pages.example/",
      }).artifactUrl,
    ).toBe("https://content.acme-pages.example");
  });

  it("treats a blank URL as unset", () => {
    expect(readPublicConfig({ PUBLIC_API_URL: "  " }).apiUrl).toBe(DEFAULT_PUBLIC_CONFIG.apiUrl);
  });

  it("reads the composer's ceiling as a number", () => {
    expect(readPublicConfig({ CHAT_MAX_UPLOAD_SIZE_MB: "25" }).chatMaxUploadSizeMb).toBe(25);
  });

  it.each(["abc", "0", "-5", "", "NaN"])(
    "falls back to 100 MB when the ceiling is %j, rather than refusing every file",
    (raw) => {
      expect(readPublicConfig({ CHAT_MAX_UPLOAD_SIZE_MB: raw }).chatMaxUploadSizeMb).toBe(100);
    },
  );

  it("keeps the configured providers in the order given", () => {
    expect(readPublicConfig({ OAUTH_PROVIDERS: "microsoft,google" }).oauthProviders).toEqual([
      "microsoft",
      "google",
    ]);
  });

  it("ignores case and whitespace around a provider name", () => {
    expect(readPublicConfig({ OAUTH_PROVIDERS: " Google , GITHUB " }).oauthProviders).toEqual([
      "google",
      "github",
    ]);
  });

  it("drops a provider the sign-in page has no mark for", () => {
    expect(readPublicConfig({ OAUTH_PROVIDERS: "google,okta,,facebook" }).oauthProviders).toEqual([
      "google",
    ]);
  });

  it("reads an empty provider list as no providers, which is how the buttons are turned off", () => {
    expect(readPublicConfig({ OAUTH_PROVIDERS: "" }).oauthProviders).toEqual([]);
  });

  it("permits all supported configured sign-ins when no display filter is set", () => {
    expect(readPublicConfig({}).oauthProviders).toEqual(["google", "oidc", "ldap", "kerberos"]);
  });

  it("accepts the generic OIDC provider, which has no mark of its own (#1419)", () => {
    expect(readPublicConfig({ OAUTH_PROVIDERS: "oidc,google" }).oauthProviders).toEqual([
      "oidc",
      "google",
    ]);
  });

  it("accepts the directory sign-ins, LDAP and Kerberos, which have no mark either (#1773)", () => {
    expect(readPublicConfig({ OAUTH_PROVIDERS: "google, LDAP ,kerberos" }).oauthProviders).toEqual([
      "google",
      "ldap",
      "kerberos",
    ]);
  });

  it("names the directory sign-ins by their protocol until the deployment names them", () => {
    expect(readPublicConfig({})).toMatchObject({
      ldapDisplayName: "LDAP",
      kerberosDisplayName: "Kerberos",
    });
    expect(readPublicConfig({ LDAP_DISPLAY_NAME: "  ", KERBEROS_DISPLAY_NAME: "" })).toMatchObject({
      ldapDisplayName: "LDAP",
      kerberosDisplayName: "Kerberos",
    });
    expect(
      readPublicConfig({
        LDAP_DISPLAY_NAME: " Active Directory ",
        KERBEROS_DISPLAY_NAME: " Acme domain ",
      }),
    ).toMatchObject({ ldapDisplayName: "Active Directory", kerberosDisplayName: "Acme domain" });
  });

  it("calls the generic provider SSO until the deployment names it", () => {
    expect(readPublicConfig({}).oidcDisplayName).toBe("SSO");
    expect(readPublicConfig({ OIDC_DISPLAY_NAME: "  " }).oidcDisplayName).toBe("SSO");
    expect(readPublicConfig({ OIDC_DISPLAY_NAME: " Acme SSO " }).oidcDisplayName).toBe("Acme SSO");
  });

  it("takes the generic provider's mark from the auth glyph table, or none", () => {
    // A mark is decoration, and a sign-in page that will not render because a
    // deployment typed a logo name wrong is worse than a page drawing a key.
    expect(readPublicConfig({ OIDC_ICON: "Microsoft" }).oidcIcon).toBe("microsoft");
    expect(readPublicConfig({ OIDC_ICON: "keycloak" }).oidcIcon).toBeNull();
    expect(readPublicConfig({}).oidcIcon).toBeNull();
  });
});

it("defaults to the hosted diagnostics collector and supports explicit opt-out", () => {
  expect(readPublicConfig({}).diagnosticsUrl).toBe("https://analytics-agenticos.testapp.ovh");
  for (const value of ["false", "0", " OFF ", "no"]) {
    expect(readPublicConfig({ DIAGNOSTICS_ENABLED: value }).diagnosticsUrl).toBeUndefined();
  }
});

it("normalizes the preview origin and rejects invalid wildcard hosts", () => {
  const read = (SANDBOX_PREVIEW_BASE_URL: string) =>
    readPublicConfig({ SANDBOX_PREVIEW_BASE_URL }).previewBaseUrl;
  expect(read(" https://Preview.example.net/app/ ")).toBe("https://preview.example.net");
  for (const value of [
    "",
    "bad",
    "ftp://host",
    "http://u@host",
    "http://:pw@host",
    "https://*.example.net",
    "http://127.0.0.1",
  ])
    expect(read(value)).toBeUndefined();
});
