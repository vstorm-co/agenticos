"use client";

import { ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";

import { PreConfirmationRow } from "@/components/settings/pre-confirmation-row";
import { SectionCard } from "@/components/settings/settings-section";
import { Button } from "@/components/ui";
import { usePreConfirmation, usePreConfirmationActions } from "@/hooks/use-pre-confirmation";
import { routineSourcesRequired } from "@/lib/pre-confirmation-api";

/**
 * What this account set up before its address was confirmed, for its owner to
 * review. Shown only while there is such a review: a first confirmation by
 * somebody other than the password holder paused what runs on its own.
 */
export function PreConfirmationReview() {
  const t = useTranslations("preConfirmation");
  const review = usePreConfirmation();
  const { act, dismiss } = usePreConfirmationActions();
  if (!review.data?.confirmed_at) return null;

  const refusedSources =
    act.isError && routineSourcesRequired(act.error) ? act.variables?.id : undefined;
  const busy = act.isPending || dismiss.isPending;

  return (
    <SectionCard
      icon={ShieldAlert}
      title={t("title")}
      description={t("intro")}
      action={
        <Button size="sm" variant="outline" disabled={busy} onClick={() => dismiss.mutate()}>
          {t("done")}
        </Button>
      }
    >
      {review.data.items.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("nothingLeft")}</p>
      ) : (
        <ul className="divide-border divide-y rounded-lg border text-sm">
          {review.data.items.map((item) => (
            <PreConfirmationRow
              key={`${item.kind}:${item.id}`}
              item={item}
              busy={busy}
              sourcesRefused={refusedSources === item.id}
              onAct={(action) => act.mutate({ kind: item.kind, id: item.id, action })}
            />
          ))}
        </ul>
      )}
    </SectionCard>
  );
}
