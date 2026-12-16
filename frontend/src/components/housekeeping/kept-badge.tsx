"use client";

import { ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Badge, Button } from "@/components/ui";
import { useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingKeep } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores";
import { useStopKeeping } from "./stop-keeping";

/**
 * A list row's sign that somebody kept the resource: until when and by whom, with
 * Stop keeping beside it. Stop keeping keeps its click, so a row that opens on
 * click does not open as well.
 */
export function KeptBadge({ keep }: { keep: HousekeepingKeep }) {
  const t = useTranslations("housekeeping.kept");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const me = useAuthStore((state) => state.user?.id);
  const { revoke } = useHousekeepingDecisions();
  const until =
    keep.expires_at === null
      ? "never"
      : new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(keep.expires_at));
  let who = keep.decided_by_name ? "named" : "nobody";
  if (keep.decided_by_user_id !== null && keep.decided_by_user_id === me) who = "you";

  const stopKeeping = useStopKeeping(stop);

  async function stop() {
    try {
      await revoke.mutateAsync(keep.id);
      toast.success(t("stopped"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Badge variant="outline" className="gap-1 font-normal">
        <ShieldCheck aria-hidden className="h-3 w-3" />
        {t("label", { until, who, name: keep.decided_by_name ?? "" })}
      </Badge>
      <Button
        variant="link"
        size="sm"
        className="text-muted-foreground h-auto p-0 text-xs"
        disabled={revoke.isPending}
        onClick={(event) => {
          event.stopPropagation();
          stopKeeping.request(keep);
        }}
      >
        {t("stop")}
      </Button>
      {stopKeeping.confirm}
    </span>
  );
}
