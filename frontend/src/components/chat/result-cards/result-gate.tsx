"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { ApiError } from "@/lib/api-client";
import { ResultCardLoading } from "./result-card";

/**
 * Between a recorded tool answer and the object it named.
 *
 * The card shows the object as it is now and as this reader may see it, never the
 * copy the agent was handed: deleted or withheld since is said in a line, and a
 * read that failed can be tried again.
 */
export function ResultGate<T>({
  data,
  isLoading,
  error,
  retry,
  title,
  href,
  children,
}: {
  data: T | null | undefined;
  isLoading: boolean;
  error: unknown;
  retry: () => unknown;
  /** What the tool answer called it, for the lines shown without the object. */
  title: string | null;
  /** Where the object lives; left out for one without a page of its own. */
  href?: string;
  children: (data: T) => ReactNode;
}) {
  const t = useTranslations("chat.resultCards");
  // Before the copy already read: access lost since then hides that too.
  const gone = error instanceof ApiError && (error.status === 404 || error.status === 403);
  if (data && !gone) return children(data);
  if (isLoading) return <ResultCardLoading label={t("loading")} />;
  const name = title ?? t("untitled");
  return (
    <div className="bg-card text-muted-foreground flex w-full max-w-xl flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl border px-4 py-3 text-sm">
      <span className="min-w-0 flex-1">
        {gone ? t("unavailable", { name }) : t("failed", { name })}
      </span>
      {!gone && (
        <>
          <Button size="sm" variant="ghost" onClick={() => void retry()}>
            {t("retry")}
          </Button>
          {href && (
            <Button asChild size="sm" variant="secondary">
              <Link href={href}>{t("open")}</Link>
            </Button>
          )}
        </>
      )}
    </div>
  );
}
