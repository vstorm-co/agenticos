/**
 * The console with its screens on the device: the same components as the web, with
 * a small entry in place of the Next.js server. `docs/design/native-apps.md`.
 */
import "@/app/globals.css";
import "virtual:local-fonts.css";

import { NextIntlClientProvider } from "next-intl";
import { useEffect, useState } from "react";
import { createRoot, type Root as ReactRoot } from "react-dom/client";

import { Providers } from "@/app/providers";
import { LocaleFrame } from "@/components/layout/locale-frame";
import { BrandingProvider } from "@/components/branding/branding-provider";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import { defaultLocale, type Locale } from "@/i18n";
import { resolveBranding } from "@/lib/branding";
import { ROUTES } from "@/lib/constants";
import { localePrefixOf, pathInCurrentLocale } from "@/lib/locale-routing";

import { LocalConsole } from "./app";
import { loadMessages, localeOf, messagesOf } from "./messages";
import { watchHistory } from "./next/location";
import { usePathname } from "./next/navigation";
import { preloadPath } from "./routes";
import { askSettings, keptSettings, type ServerSettings } from "./settings";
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

/** Draw the console, or draw it again with the settings the server has now. */
function draw(root: ReactRoot, { console: server, branding }: ServerSettings): void {
  if (!server) return leaveForServer();
  root.render(
    <BrandingProvider branding={resolveBranding(branding)}>
      <PublicConfigProvider config={server.config}>
        <LocalizedConsole />
      </PublicConfigProvider>
    </BrandingProvider>,
  );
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
  const asked = askSettings();
  const kept = keptSettings();
  // With settings kept the screens wait for no server, which may not even answer.
  if (kept) asked.catch((error: unknown) => console.warn(error));
  const [settings, held] = await Promise.all([
    kept ?? asked,
    preloadPath(window.location.pathname),
    loadMessages(locale),
  ]);
  if (!held) return leaveForServer();
  if (settings.changed) return window.location.reload();

  const element = document.createElement("div");
  // Next renders into `body` itself; the wrapper must not become a box.
  element.style.display = "contents";
  document.body.append(element);
  const root = createRoot(element);
  draw(root, settings);
  if (!kept) return;
  const now = await asked.catch(() => null);
  if (now?.changed) return window.location.reload();
  if (now) draw(root, now);
}

start().catch((error: unknown) => {
  console.error(error);
  leaveUnreachable();
});
