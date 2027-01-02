import type { Metadata, Viewport } from "next";
import { getLocale } from "next-intl/server";
import localFont from "next/font/local";
import "./globals.css";
import { BrandingProvider } from "@/components/branding/branding-provider";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import { AppearanceScript } from "@/components/theme/appearance-script";
import { MotionScript } from "@/components/theme/motion-script";
import { readBranding } from "@/lib/branding-server";
import { LOGO_VERSION } from "@/lib/logo.generated";
import { readPublicConfig } from "@/lib/public-config";
import { SITE, siteOrigin } from "@/lib/seo";

// Vendored, not `next/font/google`: that helper resolves a family against
// `fonts.gstatic.com` while `next build` runs, so a 404 from the CDN failed the
// build on branches that never touched the frontend (#572). `src/app/fonts/`
// says where each file came from and how to refresh it.
//
// Non-Latin subsets join the Latin face and use `unicode-range` so browsers
// only request their files when a matching glyph appears (#606).
// Each subset declares the `font-family` name the bundler derives
// from its latin sibling's identifier - the family the emitted `--font-*`
// variables reference - so the ext face joins that family instead of getting
// one of its own that no stack names. Rename a const and its string must
// follow.
const display = localFont({
  src: "./fonts/bricolage-grotesque-latin.woff2",
  variable: "--font-display",
  weight: "700 800",
  display: "swap",
  declarations: [
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
    },
  ],
});

const displayExt = localFont({
  src: "./fonts/bricolage-grotesque-latin-ext.woff2",
  variable: "--font-display-ext",
  weight: "700 800",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "display" },
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF",
    },
  ],
});

const body = localFont({
  src: "./fonts/inter-latin.woff2",
  variable: "--font-body",
  weight: "400 700",
  display: "swap",
  declarations: [
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
    },
  ],
});

const bodyExt = localFont({
  src: "./fonts/inter-latin-ext.woff2",
  variable: "--font-body-ext",
  weight: "400 700",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "body" },
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF",
    },
  ],
});

const bodyCyrillic = localFont({
  src: "./fonts/inter-cyrillic.woff2",
  variable: "--font-body-cyrillic",
  weight: "400 700",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "body" },
    { prop: "unicode-range", value: "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116" },
  ],
});

const mono = localFont({
  src: "./fonts/geist-mono-latin.woff2",
  variable: "--font-mono",
  weight: "400 500",
  display: "swap",
  declarations: [
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
    },
  ],
});

const monoExt = localFont({
  src: "./fonts/geist-mono-latin-ext.woff2",
  variable: "--font-mono-ext",
  weight: "400 500",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "mono" },
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF",
    },
  ],
});

const monoCyrillic = localFont({
  src: "./fonts/geist-mono-cyrillic.woff2",
  variable: "--font-mono-cyrillic",
  weight: "400 500",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "mono" },
    { prop: "unicode-range", value: "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116" },
  ],
});

const displayVi = localFont({
  src: "./fonts/bricolage-grotesque-vietnamese.woff2",
  variable: "--font-display-vi",
  weight: "700 800",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "display" },
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, U+0300-0301, U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB",
    },
  ],
});

const bodyVi = localFont({
  src: "./fonts/inter-vietnamese.woff2",
  variable: "--font-body-vi",
  weight: "400 700",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "body" },
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, U+0300-0301, U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB",
    },
  ],
});

const monoVi = localFont({
  src: "./fonts/geist-mono-vietnamese.woff2",
  variable: "--font-mono-vi",
  weight: "400 500",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "font-family", value: "mono" },
    {
      prop: "unicode-range",
      value:
        // i18n-exempt: a CSS unicode-range value, not copy.
        "U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, U+0300-0301, U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB",
    },
  ],
});

/**
 * The page's identity, as the deployment's administrator set it.
 *
 * Generated rather than a constant, which is the whole of what makes renaming
 * work: the browser tab, the OpenGraph card, the application name and the favicon
 * all come from one row now, and a deployment called something else says so
 * everywhere instead of only inside the console.
 *
 * The favicon is the one that needs saying twice. `icons.icon` points at the
 * uploaded image when there is one and at `/icon` - the generated built-in mark -
 * when there is not, and the uploaded one is served through this app's own proxy
 * because the API is not on this origin.
 */
export async function generateMetadata(): Promise<Metadata> {
  const { appName, tagline, description, faviconUrl } = await readBranding();
  const headline = `${appName} - ${tagline}`;
  const origin = siteOrigin();
  return {
    metadataBase: new URL(origin),
    title: {
      default: headline,
      template: `%s | ${appName}`,
    },
    description,
    applicationName: appName,
    keywords: [...SITE.keywords],
    authors: [{ name: appName }],
    creator: appName,
    publisher: appName,
    formatDetection: { email: false, address: false, telephone: false },
    // Default OG; per-page generateMetadata can override.
    openGraph: {
      type: "website",
      siteName: appName,
      title: headline,
      description,
      url: origin,
      images: [{ url: "/opengraph-image", width: 1200, height: 630, alt: appName }],
    },
    twitter: {
      card: "summary_large_image",
      title: headline,
      description,
      images: ["/opengraph-image"],
    },
    robots: {
      index: true,
      follow: true,
      googleBot: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
    },
    icons: {
      // An uploaded favicon is served without a declared size or type: it is
      // whatever the operator uploaded, and claiming 32x32 PNG for a 512px WebP is
      // how a browser rejects an icon on a Content-Type mismatch. /icon.tsx and
      // /apple-icon.tsx do render PNGs via next/og, so those keep their declaration.
      // The built-in ones carry the mark's version: browsers keep a favicon
      // long past any cache header, so a new mark under the same URL stays the
      // old one in every tab that ever opened the console.
      icon: faviconUrl
        ? [{ url: faviconUrl }]
        : [{ url: `/icon?v=${LOGO_VERSION}`, sizes: "32x32", type: "image/png" }],
      apple: [{ url: `/apple-icon?v=${LOGO_VERSION}`, sizes: "180x180", type: "image/png" }],
    },
    manifest: "/manifest.webmanifest",
    // Chrome reads this before it offers a translation; RootLayout says why not.
    other: { google: "notranslate" },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 5,
  // Required for env(safe-area-inset-*) to evaluate non-zero on iOS notches -
  // used by the mobile bottom tab bar.
  viewportFit: "cover",
  // An on-screen keyboard shrinks the layout rather than sliding over it, so
  // the chat's composer stays above it where the browser supports it (#2066).
  interactiveWidget: "resizes-content",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#F5F2E8" },
    { media: "(prefers-color-scheme: dark)", color: SITE.themeColor },
  ],
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const locale = await getLocale();
  // Read here and handed down, rather than fetched by each surface that draws the
  // name: the brand link, the sign-in header and the footer are all in the first
  // paint, and a client fetch shows `agenticos` for a frame before the real name.
  const branding = await readBranding();
  const publicConfig = readPublicConfig(process.env);

  // `translate="no"`: a browser translator swaps React's text nodes for elements of
  // its own, and the next update that touches one throws and takes the page down to
  // the error boundary. The console is translated by its own catalogs instead.
  return (
    <html
      lang={locale}
      translate="no"
      suppressHydrationWarning
      className={`${display.variable} ${displayExt.variable} ${displayVi.variable} ${body.variable} ${bodyExt.variable} ${bodyVi.variable} ${bodyCyrillic.variable} ${mono.variable} ${monoExt.variable} ${monoVi.variable} ${monoCyrillic.variable}`}
    >
      <head>
        {/* Before the first paint, so a reduced-motion preference holds from frame one. */}
        <MotionScript />
        {/* The look, and the desktop app's window, from frame one too. */}
        <AppearanceScript />
      </head>
      <body className="font-body">
        <BrandingProvider branding={branding}>
          <PublicConfigProvider config={publicConfig}>{children}</PublicConfigProvider>
        </BrandingProvider>
      </body>
    </html>
  );
}
