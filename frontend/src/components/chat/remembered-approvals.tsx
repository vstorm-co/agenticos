"use client";

import { useTranslations } from "next-intl";
import { ChevronDown, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { useToolConsents } from "@/hooks/use-tool-consents";
import { toolLabel } from "@/lib/tool-catalog";

/** The remembered approvals folded under their name, where there are any to take back. */
export function RememberedApprovalsSection() {
  const t = useTranslations("chat");
  const { query } = useToolConsents();
  if (!query.isError && !query.data?.length) return null;
  return (
    <NativeDisclosure className="chat-settings-section">
      <summary data-plain>
        <ShieldCheck className="size-4" aria-hidden />
        <span>{t("approvalRememberedTitle")}</span>
        <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
      </summary>
      <div className="chat-settings-section-body">
        <RememberedApprovals showTitle={false} />
      </div>
    </NativeDisclosure>
  );
}

export function RememberedApprovals({ showTitle = true }: { showTitle?: boolean }) {
  const t = useTranslations("chat");
  const tTools = useTranslations("chat.tools");
  const { query, revoke } = useToolConsents();
  // Nothing to take back, nothing to show: the section it is in goes too.
  if (!query.isError && !query.data?.length) return null;
  return (
    <div className="space-y-2">
      {showTitle && <p className="text-sm font-medium">{t("approvalRememberedTitle")}</p>}
      {query.isError ? (
        <Button size="sm" variant="secondary" onClick={() => void query.refetch()}>
          {t("approvalRememberRetry")}
        </Button>
      ) : null}
      <ul className="max-h-40 scrollbar-thin space-y-2 overflow-y-auto overscroll-contain">
        {query.data?.map((consent) => (
          <li key={consent.id} className="flex items-center gap-3">
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs">
                {consent.agent_name} · {toolLabel(consent.tool_id, tTools)}
              </p>
              <p className="text-muted-foreground text-xs">
                {t(
                  consent.remember_scope === "conversation"
                    ? "approvalRememberChat"
                    : "approvalRememberAgent",
                )}
                {consent.account ? ` · ${consent.account}` : ""}
              </p>
            </div>
            <Button
              size="sm"
              variant="secondary"
              disabled={revoke.isPending}
              onClick={() => revoke.mutate(consent.id)}
            >
              {t("approvalRememberForget")}
            </Button>
          </li>
        ))}
      </ul>
      {revoke.isError && (
        <p role="alert" className="text-destructive-ink text-xs">
          {t("approvalRememberFailed")}
        </p>
      )}
    </div>
  );
}
