"use client";

import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails } from "@/components/ui/phone-resource-details";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useState } from "react";
import { Network } from "lucide-react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import { RemoteAgentCard } from "./remote-agent-card";
import { getErrorMessage } from "@/lib/api-error";
import type { ExternalAgent } from "@/types/external-agents";

/** The host a remote agent answers on - what a reader checks it against. */
function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

/**
 * The registered remote agents, each as its card described it.
 *
 * The skills are shown because they are what a delegating agent reads before it
 * hands one work, and the host because it is where that work goes. Refresh and
 * Remove only on a registration the server says this person may change.
 */
export function RemoteAgentList({
  agents,
  onRefresh,
  onRemove,
}: {
  agents: ExternalAgent[];
  onRefresh: (id: string) => Promise<ExternalAgent>;
  onRemove: (id: string) => Promise<void>;
}) {
  const phone = usePhoneLayout();
  const t = useTranslations("remoteAgents");
  const tErrors = useTranslations("errors");
  const [removing, setRemoving] = useState<ExternalAgent | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [removingBusy, setRemovingBusy] = useState(false);

  const refresh = async (agent: ExternalAgent) => {
    setBusy(agent.id);
    try {
      await onRefresh(agent.id);
      toast.success(t("refreshed", { name: agent.name }));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <ul className={phone ? "space-y-2" : "grid gap-3 md:grid-cols-2 xl:grid-cols-3"}>
        {agents.map((agent) => {
          const host = hostOf(agent.endpoint_url);
          const card = (
            <RemoteAgentCard
              agent={agent}
              host={host}
              refreshing={busy === agent.id}
              onRefresh={() => void refresh(agent)}
              onRemove={() => setRemoving(agent)}
            />
          );
          return (
            <li key={agent.id}>
              {phone ? (
                <PhoneResourceDetails
                  name={agent.name}
                  subtitle={host}
                  avatar={
                    <PhoneResourceIcon>
                      <Network />
                    </PhoneResourceIcon>
                  }
                >
                  {card}
                </PhoneResourceDetails>
              ) : (
                card
              )}
            </li>
          );
        })}
      </ul>
      {removing !== null && (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && setRemoving(null)}
          title={t("removeTitle", { name: removing.name })}
          description={t("removeDescription")}
          confirmLabel={t("remove")}
          destructive
          loading={removingBusy}
          onConfirm={async () => {
            setRemovingBusy(true);
            try {
              await onRemove(removing.id);
              setRemoving(null);
            } catch (error) {
              toast.error(getErrorMessage(error, tErrors));
            } finally {
              setRemovingBusy(false);
            }
          }}
        />
      )}
    </>
  );
}
