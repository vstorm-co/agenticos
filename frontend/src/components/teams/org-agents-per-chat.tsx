"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";

import { ServiceCard } from "@/components/settings/service-card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { useOrganizations, usePermissions } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import type { Organization } from "@/types";
import { Perm } from "@/types/permissions";

/** The choices offered; the server takes any number from 1 to 20. */
const CHOICES = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20];

/**
 * How many agents may take part in one chat: the one it started with and every
 * one a person brings in with `@`. Saved as it is picked, like the currency
 * beside it; hidden from whoever may not change the organization's settings.
 */
export function OrgAgentsPerChat({ org }: { org: Organization }) {
  const { can } = usePermissions();
  return can(Perm.orgSettings) ? <AgentsPerChat org={org} /> : null;
}

function AgentsPerChat({ org }: { org: Organization }) {
  const t = useTranslations("teams");
  const tErrors = useTranslations("errors");
  const { setMaxAgentsPerChat } = useOrganizations();
  const [saving, setSaving] = useState(false);
  const current = org.max_agents_per_chat ?? 6;
  const choices = CHOICES.includes(current) ? CHOICES : [...CHOICES, current].sort((a, b) => a - b);

  const change = async (value: string) => {
    const limit = Number(value);
    setSaving(true);
    try {
      await setMaxAgentsPerChat(org.id, limit);
      toast.success(t("agentsPerChatSaved", { count: limit }));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("agentsPerChatFailed")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ServiceCard
      responsiveAction
      title={t("agentsPerChat")}
      description={t("agentsPerChatDescription")}
      action={
        <Select value={String(current)} disabled={saving} onValueChange={(v) => void change(v)}>
          <SelectTrigger className="w-60 max-w-full" aria-label={t("agentsPerChat")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {choices.map((count) => (
              <SelectItem value={String(count)} key={count}>
                {count === 1 ? t("agentsPerChatOne") : t("agentsPerChatCount", { count })}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      }
    />
  );
}
