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
import loadLocale, { defaultLocale, type Locale } from "@/i18n";
import { resolveBranding, type Branding, type BrandingResponse } from "@/lib/branding";
import { ROUTES } from "@/lib/constants";
import { speaksTo } from "@/lib/console-contract";
import {
  LOCALE_COOKIE_NAME,
  localePrefixOf,
  pathInCurrentLocale,
  pickedLocale,
} from "@/lib/locale-routing";
import type { PublicConfig } from "@/lib/public-config";

import { LocalConsole } from "./app";
import { watchHistory } from "./next/location";
import { usePathname } from "./next/navigation";
import { preloadPath } from "./routes";

type Messages = Awaited<ReturnType<typeof loadLocale>>["messages"];

const messagesOf = async (locale: Locale): Promise<Messages> =>
  (await loadLocale({ requestLocale: Promise.resolve(locale), locale })).messages;

function closeLabel(messages: Messages): string {
  const label: unknown = messages?.common?.close;
  return typeof label === "string" ? label : "";
}

function pickedByCookie(): Locale | null {
  const found = document.cookie
    .split("; ")
    .find((cookie) => cookie.startsWith(`${LOCALE_COOKIE_NAME}=`));
  return pickedLocale(found?.slice(LOCALE_COOKIE_NAME.length + 1));
}

/** The language follows the address, as the `[locale]` segment does on the web. */
function LocalizedConsole({ first }: { first: { locale: Locale; messages: Messages } }) {
  const wanted = localePrefixOf(usePathname()) ?? pickedByCookie() ?? defaultLocale;
  const [current, setCurrent] = useState(first);
  useEffect(() => {
    if (wanted === current.locale) return;
    let left = false;
    void messagesOf(wanted).then((messages) => {
      if (!left) setCurrent({ locale: wanted, messages });
    });
    return () => {
      left = true;
    };
  }, [wanted, current.locale]);

  return (
    <Providers toastCloseLabel={closeLabel(current.messages)}>
      <NextIntlClientProvider locale={current.locale} messages={current.messages}>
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

async function readJson(path: string): Promise<unknown> {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path} answered ${response.status}`);
  return response.json();
}

async function start(): Promise<void> {
  watchHistory();
  // `/` is a redirect of the server's. Here it is where the app opens: the chat,
  // whose own guard sends a signed-out person to the server's sign-in.
  const prefix = localePrefixOf(window.location.pathname);
  const home = prefix ? `/${prefix}` : "/";
  if (window.location.pathname.replace(/\/$/, "") === home.replace(/\/$/, ""))
    window.history.replaceState(null, "", pathInCurrentLocale(home, ROUTES.CHAT));
  const locale = localePrefixOf(window.location.pathname) ?? pickedByCookie() ?? defaultLocale;
  const [server, branding, messages, held] = await Promise.all([
    readJson("/api/public/console"),
    readJson("/api/branding"),
    messagesOf(locale),
    preloadPath(window.location.pathname),
  ]);
  if (!held || !speaksTo(server)) throw new Error("This server needs its own console");

  const root = document.createElement("div");
  // Next renders into `body` itself; the wrapper must not become a box.
  root.style.display = "contents";
  document.body.append(root);
  createRoot(root).render(
    <Root branding={resolveBranding(branding as BrandingResponse)} config={server.config}>
      <LocalizedConsole first={{ locale, messages }} />
    </Root>,
  );
}

void start();
