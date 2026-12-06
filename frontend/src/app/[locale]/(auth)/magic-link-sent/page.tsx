import { AuthHeading } from "@/components/auth/auth-heading";
import type { Metadata } from "next";
import Link from "next/link";

import type { Locale } from "@/i18n";
import { ROUTES } from "@/lib/constants";
import { readBranding } from "@/lib/branding-server";
import { pageMetadata } from "@/lib/seo";

import { getTranslations } from "next-intl/server";
export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: Locale }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations("pages.meta");
  const { appName } = await readBranding();
  return pageMetadata({
    brand: appName,
    title: t("magicLinkSentTitle"),
    description: t("magicLinkSentDescription"),
    path: "/magic-link-sent",
    locale,
    noindex: true,
  });
}

interface PageProps {
  searchParams: Promise<{ email?: string }>;
}

export default async function MagicLinkSentPage({ searchParams }: PageProps) {
  const t = await getTranslations("pages.auth");
  const auth = await getTranslations("auth");
  const { email } = await searchParams;

  return (
    <div className="space-y-1.5">
      <AuthHeading>{auth("checkYourInbox")}</AuthHeading>
      <p className="text-muted-foreground text-[13px] leading-5 wrap-anywhere">
        {email
          ? t.rich("magicLinkSentTo", {
              email,
              strong: (chunks) => <span className="text-foreground font-medium">{chunks}</span>,
            })
          : t("magicLinkSent")}
      </p>
      <p className="text-muted-foreground pt-3 text-xs leading-5">
        {t.rich("checkSpamFolder", {
          link: (chunks) => (
            <Link
              href={ROUTES.LOGIN}
              className="text-foreground font-medium underline-offset-4 hover:underline"
            >
              {chunks}
            </Link>
          ),
        })}
      </p>
    </div>
  );
}
