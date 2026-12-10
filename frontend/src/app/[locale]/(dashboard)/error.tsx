"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";

import { ErrorState } from "@/components/states/error-state";
import { AvatarFace } from "@/components/ui/avatar-face";

export default function DashboardError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const t = useTranslations("pages.root");
  useEffect(() => {
    console.error("Dashboard error:", error); // i18n-exempt: a log line, read in a console
  }, [error]);

  return (
    <div className="flex min-h-0 flex-1 items-center justify-center px-4 py-8">
      <ErrorState
        className="touch:[&_button]:min-h-11 w-full max-w-md border-0 bg-transparent"
        illustration={
          // The console's own blob, as the 404 page draws it: slumped and
          // looking down, but alive - it blinks, watches the pointer and hops
          // when poked, so a broken view still feels like the same product.
          <span className="mb-4 block size-20">
            <AvatarFace seed="agenticos" mood="stopped" background={false} alive />
          </span>
        }
        title={t("sectionFailed")}
        description={
          error.digest
            ? t("unexpectedWithDigest", { digest: error.digest })
            : t("unexpectedWhileLoading")
        }
        cta={{ label: t("tryAgain"), onClick: () => reset() }}
      />
    </div>
  );
}
