"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";

import { ServiceCard } from "@/components/settings/service-card";
import { Switch } from "@/components/ui";
import { useOrganizations, usePermissions } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import type { Organization } from "@/types";
import { Perm } from "@/types/permissions";

/**
 * Whether a routine here may trust its agent: use the agent's future sources and
 * tools without its creator reviewing them again.
 *
 * On for a new organization: a routine that stops for a review every time its
 * agent gains a tool is a routine people stop using. Shown to whoever may save it: the PATCH that
 * does is gated on `org:settings`, and the service also asks `approvals:decide`,
 * since this is the same kind of decision as the approval waiver - letting work go
 * ahead that nobody reviewed. Who may then choose it per routine is
 * `approvals:decide` again, on the routine's creator.
 */
export function OrgRoutineTrust({ org }: { org: Organization }) {
  const { can } = usePermissions();
  return can(Perm.approvalsDecide) && can(Perm.orgSettings) ? <TrustSwitch org={org} /> : null;
}

function TrustSwitch({ org }: { org: Organization }) {
  const t = useTranslations("teams");
  const tErrors = useTranslations("errors");
  const { setRoutinesMayTrustAgent } = useOrganizations();
  const [saving, setSaving] = useState(false);

  const handleChange = async (allowed: boolean) => {
    setSaving(true);
    try {
      await setRoutinesMayTrustAgent(org.id, allowed);
      toast.success(allowed ? t("routineTrustAllowed") : t("routineTrustForbidden"));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("routineTrustFailed")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ServiceCard
      action={
        <Switch
          checked={org.routines_may_trust_agent === true}
          disabled={saving}
          onCheckedChange={(next) => void handleChange(next)}
          aria-label={t("routineTrust")}
        />
      }
      title={t("routineTrust")}
      description={t("routineTrustDescription")}
    >
      <p className="text-muted-foreground text-[13px] leading-5">{t("routineTrustHint")}</p>
    </ServiceCard>
  );
}
