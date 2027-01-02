"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { RoutineAccessDialog } from "@/components/triggers/routine-access-dialog";
import { Switch } from "@/components/ui";
import { useTriggers } from "@/hooks/use-triggers";
import { useAuthStore } from "@/stores";
import type { Trigger } from "@/types/triggers";

/**
 * Whether a routine keeps running, turned from its row.
 *
 * Nothing for somebody who may not manage it, or may not resume one that acts as
 * another person.
 */
export function RoutineSwitch({ trigger }: { trigger: Trigger }) {
  const t = useTranslations("triggers");
  const me = useAuthStore((state) => state.user?.id);
  const impersonating = useAuthStore((state) => Boolean(state.user?.impersonation));
  const { setActive } = useTriggers(trigger.agent_id);
  const [reviewing, setReviewing] = useState(false);
  const actsForSomeoneElse =
    trigger.runs_as_creator && (me !== trigger.created_by_user_id || impersonating);
  if (!trigger.can_manage || (!trigger.is_active && actsForSomeoneElse)) return null;
  return (
    <>
      <Switch
        checked={trigger.is_active}
        disabled={setActive.isPending}
        aria-label={t("keepRunning", {
          name: trigger.name ?? trigger.agent_name ?? t("runsTitle"),
        })}
        onCheckedChange={(on) => {
          if (on && trigger.setup_required) setReviewing(true);
          else setActive.mutate({ triggerId: trigger.id, isActive: on });
        }}
      />
      {reviewing && (
        <RoutineAccessDialog
          trigger={trigger}
          onClose={() => setReviewing(false)}
          onSaved={async () => {
            await setActive.mutateAsync({ triggerId: trigger.id, isActive: true });
          }}
        />
      )}
    </>
  );
}
