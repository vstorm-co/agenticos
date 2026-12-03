"use client";

import Link from "next/link";
import { BookOpen, Braces } from "lucide-react";
import { useTranslations } from "next-intl";

import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { CopyCode } from "@/components/settings/copy-code";
import { Button } from "@/components/ui";
import { SectionCard } from "@/components/settings/settings-section";
import { DOCS, ROUTES } from "@/lib/constants";

/** Where the API is, how a key authenticates, and the two places that say what it can do. */
export function ApiUsage() {
  const t = useTranslations("apiUsage");
  const { apiUrl } = usePublicConfig();
  return (
    // The walkthrough lights the whole card, not only its header.
    <div data-tour="api-usage">
      <SectionCard
        framed
        title={t("title")}
        description={t("why")}
        action={
          <Button asChild variant="outline">
            <Link href={ROUTES.SETTINGS_API_REFERENCE}>
              <Braces aria-hidden />
              {t("reference")}
            </Link>
          </Button>
        }
        contentClassName="space-y-3"
      >
        <div className="max-w-2xl space-y-1.5">
          <h3 className="text-foreground text-sm font-medium">{t("baseUrl")}</h3>
          <CopyCode code={apiUrl} />
          <p className="text-muted-foreground text-[13px] leading-5">
            {t.rich("auth", {
              code: (chunks) => (
                <code className="bg-muted rounded px-1 py-0.5 font-mono">{chunks}</code>
              ),
            })}
          </p>
        </div>
        <a
          href={DOCS.API_KEYS}
          target="_blank"
          rel="noreferrer"
          className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-[13px] underline underline-offset-2"
        >
          <BookOpen className="h-3.5 w-3.5" aria-hidden />
          {t("guide")}
        </a>
      </SectionCard>
    </div>
  );
}
