"use client";

import { useEffect } from "react";
import { Blobatar } from "@blobatar/react";
import { sad } from "blobatar/expression";

import { ErrorState } from "@/components/states/error-state";
import { faceOf } from "@/lib/desktop/blobby-cast";
import { useTranslations } from "next-intl";

const blobby = faceOf({ kind: "cast", id: "pebble" });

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
          <Blobatar
            name={blobby.seed}
            hue={blobby.hue}
            traits={blobby.traits}
            size={76}
            expression={sad}
            background={false}
            alt=""
            className="mb-3"
          />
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
