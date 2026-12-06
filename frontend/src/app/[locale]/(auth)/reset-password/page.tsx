import { AuthHeading } from "@/components/auth/auth-heading";
import type { Metadata } from "next";
import Link from "next/link";

import { BackToSignIn } from "@/components/auth/back-to-sign-in";
import { ResetPasswordForm } from "@/components/auth/reset-password-form";
import { Button } from "@/components/ui/button";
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
  return {
    ...pageMetadata({
      brand: appName,
      title: t("resetPasswordTitle"),
      description: t("resetPasswordDescription"),
      path: "/reset-password",
      locale,
      noindex: true,
    }),
    referrer: "no-referrer",
  };
}

interface PageProps {
  searchParams: Promise<{ token?: string }>;
}

export default async function ResetPasswordPage({ searchParams }: PageProps) {
  const t = await getTranslations("pages.auth");
  const { token } = await searchParams;

  if (!token) {
    return (
      <div className="space-y-6">
        <div className="space-y-1.5">
          <AuthHeading>{t("missingExpiredLink")}</AuthHeading>
          <p className="text-muted-foreground text-[13px] leading-5 wrap-anywhere">
            {t("pageExpectsTokenFrom")}
          </p>
        </div>
        <Button asChild className="w-full md:h-9">
          <Link href={ROUTES.FORGOT_PASSWORD}>{t("requestNewLink")}</Link>
        </Button>
        <BackToSignIn href={ROUTES.LOGIN} label={t("backSign")} />
      </div>
    );
  }

  return <ResetPasswordForm token={token} />;
}
