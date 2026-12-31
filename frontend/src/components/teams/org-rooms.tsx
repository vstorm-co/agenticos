"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { ServiceCard } from "@/components/settings/service-card";
import { Switch } from "@/components/ui";
import { useOrganizations } from "@/hooks/use-organizations";
import { getErrorMessage } from "@/lib/api-error";
import type { Organization } from "@/types";

export function OrgRooms({ org }: { org: Organization }) {
  const t = useTranslations("teams");
  const rooms = useTranslations("rooms");
  const errors = useTranslations("errors");
  const { setRoomsEnabled } = useOrganizations();
  const [saving, setSaving] = useState(false);

  const change = async (enabled: boolean) => {
    setSaving(true);
    try {
      await setRoomsEnabled(org.id, enabled);
      toast.success(t("roomsSaved"));
    } catch (error) {
      toast.error(getErrorMessage(error, errors, t("roomsSaveFailed")));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div data-tour="org-rooms">
      <ServiceCard
        title={rooms("heading")}
        description={t("roomsDescription")}
        action={
          <Switch
            checked={org.rooms_enabled !== false}
            disabled={saving}
            onCheckedChange={(enabled) => void change(enabled)}
            aria-label={rooms("heading")}
          />
        }
      />
    </div>
  );
}
