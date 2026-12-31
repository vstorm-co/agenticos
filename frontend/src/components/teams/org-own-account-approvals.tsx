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
 * Whether members may answer an approval that only concerns their own MCP account.
 *
 * On by default: an agent shared with everybody writes to Jira or Confluence through
 * each person's own account, and without this somebody else has to approve every
 * such write. Off, those calls wait for `approvals:decide` like any other.
 *
 * Shown to whoever may save it: the PATCH is gated on `org:settings`, and the
 * service also asks `approvals:decide`, since this decides who may answer approvals.
 */
export function OrgOwnAccountApprovals({ org }: { org: Organization }) {
  const { can } = usePermissions();
  return can(Perm.approvalsDecide) && can(Perm.orgSettings) ? <OwnAccountSwitch org={org} /> : null;
}

function OwnAccountSwitch({ org }: { org: Organization }) {
  const t = useTranslations("teams");
  const tErrors = useTranslations("errors");
  const { setMembersApproveOwnAccounts } = useOrganizations();
  const [saving, setSaving] = useState(false);

  const handleChange = async (allowed: boolean) => {
    setSaving(true);
    try {
      await setMembersApproveOwnAccounts(org.id, allowed);
      toast.success(allowed ? t("ownAccountApprovalsAllowed") : t("ownAccountApprovalsForbidden"));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("ownAccountApprovalsFailed")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ServiceCard
      action={
        <Switch
          checked={org.members_approve_own_accounts === true}
          disabled={saving}
          onCheckedChange={(next) => void handleChange(next)}
          aria-label={t("ownAccountApprovals")}
        />
      }
      title={t("ownAccountApprovals")}
      description={t("ownAccountApprovalsDescription")}
    >
      <p className="text-muted-foreground text-[13px] leading-5">{t("ownAccountApprovalsHint")}</p>
    </ServiceCard>
  );
}
