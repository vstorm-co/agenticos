"use client";

import { useState, type ReactNode } from "react";
import { ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { ServiceCard } from "@/components/settings/service-card";
import { ConfirmDialog, Switch } from "@/components/ui";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { getErrorMessage } from "@/lib/api-error";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import type { Organization } from "@/types";

export function OrgMfaPolicy({ org, editorSetup }: { org: Organization; editorSetup?: ReactNode }) {
  const { can } = usePermissions();
  const verified = useAuthStore((state) => state.user?.mfa_verified === true);
  const { setMfaPolicy } = useOrganizations();
  const t = useTranslations("auth.mfa");
  const tErrors = useTranslations("errors");
  const [requested, setRequested] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    if (requested === null) return;
    setSaving(true);
    setError("");
    try {
      await setMfaPolicy(org.id, requested);
      setRequested(null);
    } catch (err) {
      setError(getErrorMessage(err, tErrors));
      setRequested(null);
    } finally {
      setSaving(false);
    }
  }

  if (!can(Perm.orgSettings)) return null;

  return (
    <>
      <ServiceCard
        icon={ShieldCheck}
        title={t("requireMfa")}
        description={t("organizationPolicyHint")}
        action={
          <Switch
            checked={org.require_mfa === true}
            disabled={!verified || saving}
            onCheckedChange={setRequested}
            aria-label={t("requireMfa")}
          />
        }
      >
        {error ? (
          <p role="alert" className="text-destructive-ink text-sm">
            {error}
          </p>
        ) : !verified ? (
          (editorSetup ?? <p className="text-muted-foreground text-sm">{t("policyEditorHint")}</p>)
        ) : null}
      </ServiceCard>
      <ConfirmDialog
        open={requested !== null}
        onOpenChange={(open) => {
          if (!open) setRequested(null);
        }}
        title={t(requested ? "enablePolicy" : "disablePolicy")}
        description={t(requested ? "organizationPolicyHint" : "disableOrganizationHint")}
        confirmLabel={t(requested ? "enablePolicy" : "disablePolicy")}
        loading={saving}
        onConfirm={() => void save()}
      />
    </>
  );
}
