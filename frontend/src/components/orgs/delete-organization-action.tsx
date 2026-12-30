"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { ServiceCard } from "@/components/settings/service-card";
import { Button, ConfirmDialog } from "@/components/ui";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { useOrganizations } from "@/hooks/use-organizations";
import { ROUTES } from "@/lib/constants";
import type { Organization } from "@/types";

export function DeleteOrganizationAction({
  org,
}: {
  org: Pick<Organization, "id" | "name" | "slug">;
}) {
  const t = useTranslations("pages.orgs");
  const router = useConsoleRouter();
  const { deleteOrg } = useOrganizations();
  const [open, setOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  async function confirmDeletion() {
    setDeleting(true);
    const deleted = await deleteOrg(org.id);
    setDeleting(false);
    if (deleted) {
      setOpen(false);
      router.replace(ROUTES.ORGS);
    }
  }

  return (
    <>
      <ServiceCard
        responsiveAction
        title={t("deleteOrganization")}
        description={t("deleteOrganizationDescription")}
        action={
          <Button variant="destructive" size="sm" onClick={() => setOpen(true)}>
            {t("deleteOrganization")}
          </Button>
        }
      />
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={t("deleteOrganizationTitle", { name: org.name })}
        description={t("deleteOrganizationDescription")}
        confirmLabel={t("deleteOrganization")}
        destructive
        confirmText={org.slug}
        loading={deleting}
        onConfirm={confirmDeletion}
      />
    </>
  );
}
