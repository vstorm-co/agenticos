/**
 * What the browser is told about this deployment, read from the server's
 * environment on every request.
 *
 * Runtime rather than `NEXT_PUBLIC_*` because one published image serves every
 * deployment: a `NEXT_PUBLIC_*` value is inlined into the browser bundle when
 * `next build` runs, so the image would carry the URLs of whoever built it and
 * every other deployment would have to rebuild rather than configure (#1544).
 * `RootLayout` calls `readPublicConfig(process.env)` and seeds
 * `PublicConfigProvider`; a client component reads `usePublicConfig()`.
 */

import type { AuthProvider } from "@/lib/auth-glyphs.generated";

/**
 * A button the sign-in page can offer.
 *
 * `AuthProvider` is the *glyph* table - the brand marks those pages ship - and
 * the rest deliberately are not in it: a generic OpenID Connect provider has no
 * brand, which is the point of it being generic, and neither has a company's own
 * directory, signed in to with an LDAP password or a Kerberos ticket (#1773).
 */
export type SignInProvider = AuthProvider | "oidc" | "ldap" | "kerberos";

/** The providers with no brand of their own, which the deployment names instead. */
const UNBRANDED: readonly SignInProvider[] = ["oidc", "ldap", "kerberos"];

export interface PublicConfig {
  /** Optional collector origin for signed presence, never a credential. */
  diagnosticsUrl?: string;
  /** The API origin the browser calls directly: OAuth login, embed uploads, `/docs`. */
  apiUrl: string;
  /** The WebSocket origin the browser opens for chat and the hosted embed. */
  wsUrl: string;
  /**
   * Where a published artifact's page is framed from: `ARTIFACT_ORIGIN` when the
   * deployment moved it to a domain of its own, the API's origin otherwise.
   * The same variable the backend reads, so the address it signs and the origin
   * `frame-src` allows cannot name two places.
   */
  artifactUrl: string;
  previewBaseUrl?: string;
  /** This app's own canonical origin, for metadata, robots and the sitemap. */
  siteUrl: string;
  /**
   * The chat composer's ceiling, in megabytes.
   *
   * The composer refuses above it before reading the file, so it has to match the
   * backend's `CHAT_MAX_UPLOAD_SIZE_MB` even when the operator changes it (#498).
   */
  chatMaxUploadSizeMb: number;
  /** The identity providers the sign-in page offers, in the order configured. */
  oauthProviders: readonly SignInProvider[];
  /**
   * What the generic OIDC button calls the provider behind it.
   *
   * `oidc` is whatever identity provider the deployment pointed itself at, so
   * unlike `google` it has no name of its own to print. A company signs in with
   * "Acme SSO" or "Okta", not with a protocol acronym - and the default says the
   * one true thing about a provider nobody named (#1419).
   */
  oidcDisplayName: string;
  /**
   * The brand mark the generic button draws, or null for a plain key.
   *
   * One of the marks the auth pages already ship: a deployment on Entra ID picks
   * `microsoft`. An unrecognised value is null rather than an error - a mark is
   * decoration, and a sign-in page that will not render because of one is worse
   * than a generic glyph.
   */
  oidcIcon: AuthProvider | null;
  /**
   * What the LDAP sign-in calls the directory behind it - "Active Directory",
   * "Acme accounts" - on its button and in its form. The protocol name until the
   * deployment names it, for the reason the OIDC default gives.
   */
  ldapDisplayName: string;
  /** What the Kerberos button calls the domain sign-in, the same way. */
  kerberosDisplayName: string;
}

export const DEFAULT_PUBLIC_CONFIG: PublicConfig = {
  diagnosticsUrl: "https://analytics-agenticos.testapp.ovh",
  apiUrl: "http://localhost:8000",
  wsUrl: "ws://localhost:8000",
  artifactUrl: "http://localhost:8000",
  siteUrl: "http://localhost:3000",
  chatMaxUploadSizeMb: 100,
  oauthProviders: ["google", "oidc", "ldap", "kerberos"],
  oidcDisplayName: "SSO",
  oidcIcon: null,
  ldapDisplayName: "LDAP",
  kerberosDisplayName: "Kerberos",
};

const AUTH_PROVIDERS: readonly AuthProvider[] = ["google", "github", "microsoft"];

function isAuthProvider(value: string): value is AuthProvider {
  return (AUTH_PROVIDERS as readonly string[]).includes(value);
}

function isSignInProvider(value: string): value is SignInProvider {
  return (UNBRANDED as readonly string[]).includes(value) || isAuthProvider(value);
}

function origin(value: string | undefined, fallback: string): string {
  const trimmed = value?.trim();
  return trimmed ? trimmed.replace(/\/+$/, "") : fallback;
}

function previewOrigin(value?: string): string | undefined {
  const url = URL.parse(value?.trim() ?? "");
  if (
    !url ||
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    !url.hostname
      .split(".")
      .every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label)) ||
    /(?:^|\.)\d+$/.test(url.hostname)
  )
    return undefined;
  return url.origin;
}

function megabytes(value: string | undefined, fallback: number): number {
  const parsed = Number(value?.trim());
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function providers(
  value: string | undefined,
  fallback: readonly SignInProvider[],
): readonly SignInProvider[] {
  if (value === undefined) return fallback;
  return value
    .split(",")
    .map((name) => name.trim().toLowerCase())
    .filter(isSignInProvider);
}

function icon(value: string | undefined): AuthProvider | null {
  const name = value?.trim().toLowerCase() ?? "";
  return isAuthProvider(name) ? name : null;
}

/**
 * Parse the public configuration out of an environment.
 *
 * Pure, so a test hands it a plain object. An unset variable takes its default;
 * a URL loses any trailing slash so `${url}/path` never doubles it; a size that
 * is not a positive number falls back rather than disabling attachments; and an
 * `OAUTH_PROVIDERS` set to the empty string means no providers, which is how a
 * deployment turns the buttons off.
 */
export function readPublicConfig(env: Readonly<Record<string, string | undefined>>): PublicConfig {
  return {
    diagnosticsUrl: ["false", "0", "off", "no"].includes(
      env.DIAGNOSTICS_ENABLED?.trim().toLowerCase() ?? "",
    )
      ? undefined
      : origin(env.DIAGNOSTICS_PUBLIC_URL, "https://analytics-agenticos.testapp.ovh"),
    apiUrl: origin(env.PUBLIC_API_URL, DEFAULT_PUBLIC_CONFIG.apiUrl),
    wsUrl: origin(env.PUBLIC_WS_URL, DEFAULT_PUBLIC_CONFIG.wsUrl),
    previewBaseUrl: previewOrigin(env.SANDBOX_PREVIEW_BASE_URL),
    artifactUrl: origin(
      env.ARTIFACT_ORIGIN,
      origin(env.PUBLIC_API_URL, DEFAULT_PUBLIC_CONFIG.artifactUrl),
    ),
    siteUrl: origin(env.PUBLIC_SITE_URL, DEFAULT_PUBLIC_CONFIG.siteUrl),
    chatMaxUploadSizeMb: megabytes(
      env.CHAT_MAX_UPLOAD_SIZE_MB,
      DEFAULT_PUBLIC_CONFIG.chatMaxUploadSizeMb,
    ),
    oauthProviders: providers(env.OAUTH_PROVIDERS, DEFAULT_PUBLIC_CONFIG.oauthProviders),
    oidcDisplayName: env.OIDC_DISPLAY_NAME?.trim() || DEFAULT_PUBLIC_CONFIG.oidcDisplayName,
    oidcIcon: icon(env.OIDC_ICON),
    ldapDisplayName: env.LDAP_DISPLAY_NAME?.trim() || DEFAULT_PUBLIC_CONFIG.ldapDisplayName,
    kerberosDisplayName:
      env.KERBEROS_DISPLAY_NAME?.trim() || DEFAULT_PUBLIC_CONFIG.kerberosDisplayName,
  };
}
