"use client";

import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Alert, AlertDescription, Button } from "@/components/ui";
import { useFileRemovals, useRetryFileRemoval } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import type { FileRemoval } from "@/lib/meetings-api";
import { formatDateTime } from "@/lib/utils";

/**
 * How removing a deleted recording's files went. The rows go with the delete; the
 * files go after it, so this says whether they are still stored, and offers to try
 * again once every attempt failed.
 */
export function FileRemovalNotice({ removal }: { removal: FileRemoval }) {
  const t = useTranslations("meetings.fileRemoval");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const retry = useRetryFileRemoval();
  const failed = removal.status === "failed";

  const again = async () => {
    try {
      await retry.mutateAsync(removal.id);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <Alert
      variant={failed ? "warning" : removal.status === "removing" ? "info" : "default"}
      className="flex flex-wrap items-center gap-3"
    >
      <AlertDescription className="min-w-0 flex-1">
        {t(`${removal.status}.${removal.whole ? "meeting" : "recording"}`, {
          date: formatDateTime(removal.meeting_created_at, locale),
        })}
      </AlertDescription>
      {failed && (
        <Button size="sm" variant="outline" loading={retry.isPending} onClick={() => void again()}>
          {t("retry")}
        </Button>
      )}
    </Alert>
  );
}

/** The person's deleted meetings whose files are still being removed, or failed to be. */
export function FileRemovals() {
  const removals = useFileRemovals();
  if (!removals.data?.length) return null;
  return (
    <div className="space-y-2">
      {removals.data.map((removal) => (
        <FileRemovalNotice key={removal.id} removal={removal} />
      ))}
    </div>
  );
}
