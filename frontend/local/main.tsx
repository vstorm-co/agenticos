/**
 * The console with its screens on the device: the same components as the web, with
 * a small entry in place of the Next.js server. `docs/design/native-apps.md`.
 */
import "@/app/globals.css";
import "virtual:local-fonts.css";

import { NextIntlClientProvider } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";

import { Providers } from "@/app/providers";
import { LocaleFrame } from "@/components/layout/locale-frame";
import { BrandingProvider } from "@/components/branding/branding-provider";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import { defaultLocale, type Locale } from "@/i18n";
import { resolveBranding, type Branding, type BrandingResponse } from "@/lib/branding";
import { ROUTES } from "@/lib/constants";
import { speaksTo } from "@/lib/console-contract";
import { localePrefixOf, pathInCurrentLocale } from "@/lib/locale-routing";
import type { PublicConfig } from "@/lib/public-config";

import { LocalConsole } from "./app";
import { loadMessages, localeOf, messagesOf } from "./messages";
import { watchHistory } from "./next/location";
import { usePathname } from "./next/navigation";
import { preloadPath } from "./routes";
import { installShell, leaveForServer, leaveUnreachable } from "./shell";

/** The language follows the address, as the `[locale]` segment does on the web. */
function LocalizedConsole() {
  const wanted = localeOf(usePathname());
  const [shown, setShown] = useState<Locale>(wanted);
  // `navigate` has its messages here already; an address written by hand may not.
  const locale = messagesOf(wanted) ? wanted : shown;
  useEffect(() => {
    void loadMessages(wanted).then(() => setShown(wanted));
  }, [wanted]);
  const messages = messagesOf(locale);
  const label: unknown = messages?.common && Reflect.get(Object(messages.common), "close");

  return (
    <Providers toastCloseLabel={typeof label === "string" ? label : ""}>
      <NextIntlClientProvider locale={locale} messages={messages}>
        <LocaleFrame>
          <LocalConsole />
        </LocaleFrame>
      </NextIntlClientProvider>
    </Providers>
  );
}

function Root({
  branding,
  config,
  children,
}: {
  branding: Branding;
  config: PublicConfig;
  children: ReactNode;
}) {
  return (
    <BrandingProvider branding={branding}>
      <PublicConfigProvider config={config}>{children}</PublicConfigProvider>
    </BrandingProvider>
  );
}

/** The app wrote this page with settings the server no longer has. */
let settingsChanged = false;

/** Settings of the server that every visitor is sent, kept to open without a network. */
async function readPublic(path: string): Promise<unknown> {
  const key = `agenticos:start:${path}`;
  const response = await fetch(path, { cache: "no-store" }).catch(() => null);
  // A server from before this console has no such route.
  if (response?.status === 404) return null;
  if (!response?.ok) {
    const kept = window.localStorage.getItem(key);
    if (kept === null) throw new Error(`${path} answered ${response?.status ?? "nothing"}`);
    return JSON.parse(kept);
  }
  settingsChanged ||= response.headers.has("x-agenticos-changed");
  const text = await response.text();
  window.localStorage.setItem(key, text);
  return JSON.parse(text);
}

async function start(): Promise<void> {
  installShell();
  watchHistory();
  // `/` is a redirect of the server's. Here it is where the app opens: the chat,
  // whose own guard sends a signed-out person to the server's sign-in.
  const prefix = localePrefixOf(window.location.pathname);
  const home = prefix ? `/${prefix}` : "/";
  if (window.location.pathname.replace(/\/$/, "") === home.replace(/\/$/, ""))
    window.history.replaceState(null, "", pathInCurrentLocale(home, ROUTES.CHAT));
  const locale = localeOf(window.location.pathname);
  // The language lives in the address, as the server's own redirect puts it there.
  if (locale !== defaultLocale && !localePrefixOf(window.location.pathname)) {
    const { pathname, search, hash } = window.location;
    window.history.replaceState(null, "", `/${locale}${pathname}${search}${hash}`);
  }
  const [server, branding, held] = await Promise.all([
    readPublic("/api/public/console"),
    readPublic("/api/branding"),
    preloadPath(window.location.pathname),
    loadMessages(locale),
  ]);
  if (!held || !speaksTo(server)) return leaveForServer();
  if (settingsChanged) return window.location.reload();

  const root = document.createElement("div");
  // Next renders into `body` itself; the wrapper must not become a box.
  root.style.display = "contents";
  document.body.append(root);
  createRoot(root).render(
    <Root branding={resolveBranding(branding as BrandingResponse)} config={server.config}>
      <LocalizedConsole />
    </Root>,
  );
}

start().catch((error: unknown) => {
  console.error(error);
  leaveUnreachable();
});
