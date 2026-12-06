"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  Badge,
  Button,
} from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { PreConfirmationAction, PreConfirmationItem } from "@/lib/pre-confirmation-api";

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
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button size="sm" variant="destructive-ghost" disabled={busy}>
                  {t("delete")}
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>{t("deleteNamed", { name: item.name })}</AlertDialogTitle>
                  <AlertDialogDescription>{t("deleteHint")}</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
                  <AlertDialogAction onClick={() => onAct("delete")}>
                    {t("delete")}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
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
