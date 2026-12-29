"use client";

import { useTranslations } from "next-intl";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Button,
  Dialog,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { useOnline } from "@/hooks/use-online";
import { useDecideApproval, useLinkedApproval } from "@/hooks/use-runs";
import { getErrorMessage } from "@/lib/api-error";
import { PendingApproval } from "./approval-cards";

interface LinkedApprovalProps {
  id: string;
  /** Only supplied after the viewer's approval permission has been checked. */
  runId: string | null;
  onClose: () => void;
}

export function LinkedApproval({ id, runId, onClose }: LinkedApprovalProps) {
  const t = useTranslations("mobile.activity");
  const online = useOnline();
  const common = useTranslations("common");
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{t("reviewApproval")}</DialogTitle>
        </DialogHeader>
        {!runId ? (
          <Unavailable />
        ) : online ? (
          <Request key={runId} id={id} runId={runId} onClose={onClose} />
        ) : (
          <ErrorState />
        )}
        <DialogClose asChild>
          <Button variant="outline" className="min-h-12">
            {common("close")}
          </Button>
        </DialogClose>
      </DialogContent>
    </Dialog>
  );
}

function Unavailable() {
  const t = useTranslations("mobile.activity");
  return <p role="status">{t("requestUnavailable")}</p>;
}

function Request({ id, runId, onClose }: LinkedApprovalProps & { runId: string }) {
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const query = useLinkedApproval(runId, id);
  const decide = useDecideApproval();
  // A cached result, including one from a previous visit, cannot authorize a decision.
  if (!query.isFetchedAfterMount) return <LoadingState variant="pending" />;
  if (query.error) {
    return (
      <ErrorState
        description={getErrorMessage(query.error, errors)}
        cta={{ label: common("retry"), onClick: () => void query.refetch() }}
      />
    );
  }
  const approval = query.data;
  if (!approval) return <Unavailable />;
  return (
    <ul>
      <PendingApproval
        review
        className="rounded-none border-0 bg-transparent px-0"
        approval={approval}
        deciding={decide.isPending}
        onDecide={(approved, note) =>
          decide.mutate({ id: approval.id, approved, note }, { onSuccess: onClose })
        }
      />
    </ul>
  );
}
