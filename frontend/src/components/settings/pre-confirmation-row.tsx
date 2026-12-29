"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { Badge, Button } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { PreConfirmationAction, PreConfirmationItem } from "@/lib/pre-confirmation-api";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/** One item set up before the address was confirmed, with what its owner may do to it. */
export function PreConfirmationRow({
  item,
  busy,
  sourcesRefused,
  onAct,
}: {
  item: PreConfirmationItem;
  busy: boolean;
  /** Turning this routine back on was refused until its sources are reviewed. */
  sourcesRefused: boolean;
  onAct: (action: PreConfirmationAction) => void;
}) {
  const t = useTranslations("preConfirmation");
  return (
    <li className="space-y-2 px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge variant="outline">{t(`kind.${item.kind}`)}</Badge>
        <span className="font-medium wrap-anywhere">{item.name}</span>
        {item.organization_name !== null && (
          <span className="text-muted-foreground wrap-anywhere">{item.organization_name}</span>
        )}
        {item.is_active === false && <Badge variant="secondary">{t("paused")}</Badge>}
        <span className="ml-auto flex gap-2">
          {item.actions.includes("resume") && (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => onAct("resume")}>
              {t("resume")}
            </Button>
          )}
          {item.actions.includes("delete") && (
            <ConfirmDialog
              trigger={
                <Button size="sm" variant="destructive-ghost" disabled={busy}>
                  {t("delete")}
                </Button>
              }
              title={t("deleteNamed", { name: item.name })}
              description={t("deleteHint")}
              cancelLabel={t("cancel")}
              confirmLabel={t("delete")}
              destructive
              onConfirm={() => onAct("delete")}
            />
          )}
        </span>
      </div>
      {sourcesRefused && (
        <p role="alert" className="text-destructive-ink text-xs">
          {t.rich("reviewSources", {
            link: (chunks) => (
              <Link
                href={{ pathname: ROUTES.ROUTINES, query: { routine: item.id } }}
                className="font-medium underline underline-offset-4"
              >
                {chunks}
              </Link>
            ),
          })}
        </p>
      )}
    </li>
  );
}
