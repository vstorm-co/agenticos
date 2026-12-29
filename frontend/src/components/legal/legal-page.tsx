import Link from "next/link";
import type { ReactNode } from "react";
import { getTranslations } from "next-intl/server";

import type { Locale } from "@/i18n";
import { BrandMark } from "@/components/branding/brand-mark";
import { readBranding } from "@/lib/branding-server";
import { ROUTES } from "@/lib/constants";

interface LegalPageProps {
  title: string;
  summary?: string;
  /** ISO date string of last update - e.g. "2026-05-08". */
  lastUpdated: string;
  /** Locale for date formatting + see-also labels. */
  locale: Locale;
  children: ReactNode;
}

/**
 * Shell for the three legal documents - the only pages a deployment serves to
 * signed-out visitors. Deliberately plain: no nav, no footer sitemap, nothing
 * to click but the sibling documents and the way back into the app.
 */
export async function LegalPage({ title, summary, lastUpdated, locale, children }: LegalPageProps) {
  const t = await getTranslations("legal");
  const { appName } = await readBranding();

  const related = [
    { label: t("terms.title"), href: ROUTES.LEGAL_TERMS },
    { label: t("privacy.title"), href: ROUTES.LEGAL_PRIVACY },
    { label: t("cookies.title"), href: ROUTES.LEGAL_COOKIES },
  ];

  return (
    <div className="bg-background text-foreground min-h-app-view">
      <header className="border-border border-b">
        <div className="mx-auto flex h-14 max-w-3xl items-center px-6">
          <Link
            href={ROUTES.HOME}
            className="text-foreground inline-flex items-center gap-2 text-sm font-semibold tracking-tight"
          >
            <BrandMark size={20} />
            {appName}
          </Link>
        </div>
      </header>

      <main id="main" className="mx-auto max-w-3xl px-6 pt-10 pb-24 sm:pt-16">
        <h1 className="mb-4 text-3xl leading-tight font-medium tracking-tight wrap-anywhere sm:text-4xl">
          {title}
        </h1>
        {summary && (
          <p className="text-muted-foreground text-base leading-relaxed wrap-anywhere">{summary}</p>
        )}
        <p className="text-muted-foreground mt-6 font-mono text-xs tracking-wider uppercase">
          {t("lastUpdated", { date: formatDate(lastUpdated, locale) })}
        </p>

        <article
          className="prose-legal mt-12 wrap-anywhere"
          lang={["uk", "bg", "it", "ro"].includes(locale) ? "en" : undefined}
        >
          {children}
        </article>

        <nav className="border-border mt-16 flex flex-wrap items-center gap-3 border-t pt-8">
          <p className="text-muted-foreground font-mono text-xs tracking-wider uppercase">
            {t("seeAlso")}
          </p>
          {related.map((r) => (
            <Link
              key={r.href}
              href={r.href}
              className="border-foreground/15 hover:border-foreground/40 text-foreground/70 hover:text-foreground inline-flex rounded-full border px-3 py-1 text-xs font-medium transition-colors"
            >
              {r.label}
            </Link>
          ))}
        </nav>
      </main>
    </div>
  );
}

/**
 * The regional tag each locale formats dates with.
 *
 * `Record<Locale, string>` rather than a ternary with a default: a fourth locale
 * is then a type error here instead of a German page quietly printing
 * `May 8, 2026`.
 */
const DATE_LOCALE: Record<Locale, string> = {
  en: "en-US",
  pl: "pl-PL",
  de: "de-DE",
  tr: "tr-TR",
  fr: "fr-FR",
  nl: "nl-NL",
  pt: "pt-BR",
  uk: "uk-UA",
  vi: "vi-VN",
  "zh-hans": "zh-CN",
  "zh-hant": "zh-TW",
  bg: "bg-BG",
  it: "it-IT",
  ro: "ro-RO",
};

function formatDate(iso: string, locale: Locale): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(DATE_LOCALE[locale], {
    year: "numeric",
    month: "long",
    day: "numeric",
  });
}
