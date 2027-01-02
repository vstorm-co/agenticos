"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { usePermissions } from "@/hooks";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { useParkedCalls } from "@/hooks/use-runs";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";
import type { ToolApproval } from "@/types/runs";

/**
 * What a run parked on an approval waits for, and where that is decided.
 *
 * The server lists only the calls this reader may answer. An empty list is therefore
 * "all decided" for somebody who decides for the organization, and "somebody else's to
 * decide" for anybody else.
 */
export function RunWaitsFor({ runId }: { runId: string }) {
  const t = useTranslations("pages.runs");
  const phrase = useActionPhrase();
  const { can } = usePermissions();
  const decidesAll = can(Perm.approvalsDecide);
  const { approvals, isLoading, error } = useParkedCalls([runId]);
  if (isLoading) return null;
  return (
    <section
      aria-label={t("waitsForTitle")}
      className="bg-muted/50 space-y-1 rounded-xl px-3 py-2.5 text-sm"
    >
      {error ? (
        <p>{t("waitsForUnread")}</p>
      ) : approvals.length === 0 ? (
        <p>{t(decidesAll ? "waitsForResume" : "waitsForSomebodyElse")}</p>
      ) : (
        <ul className="space-y-1">
          {approvals.map((approval) => (
            <li key={approval.id} className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="min-w-0 wrap-anywhere">
                {t("waitsForApproval", { action: phrase(approval.tool_id) })}
              </span>
              <Link
                href={decidesAll ? requestHref(approval) : ROUTES.INBOX}
                className="focus-visible:ring-ring touch:min-h-11 inline-flex items-center rounded-sm text-xs font-medium underline underline-offset-4 focus-visible:ring-2 focus-visible:outline-none"
              >
                {t("openTheRequest")}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The request itself, opened over the approvals of Activity. */
function requestHref(approval: ToolApproval): string {
  const params = new URLSearchParams({
    tab: "approvals",
    approval: approval.id,
    approvalRun: approval.run_id,
  });
  return `${ROUTES.RUNS}?${params.toString()}`;
}
