"use client";

import { use, useState } from "react";
import { Network, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import { SettingsSection } from "@/components/settings/settings-section";
import { SettingsHeading } from "@/components/settings/settings-heading";
import { DirectoryMappingDialog } from "@/components/orgs/directory-mapping-dialog";
import { DirectoryMappingList } from "@/components/orgs/directory-mapping-list";
import { EmptyState, ErrorState } from "@/components/states";
import { Button, ConfirmDialog } from "@/components/ui";
import { useDirectoryMappings, usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";
import type { DirectoryMapping } from "@/types/directory";

interface PageProps {
  params: Promise<{ id: string }>;
}

/**
 * Which directory groups make somebody what in this organization.
 *
 * Reading the mappings takes `members:manage`, so the page is drawn only for a
 * caller holding it; adding or deleting one hands a role out and so takes
 * `roles:manage` as well, and those controls are drawn only for a caller with
 * both. The server refuses either way - this decides what is drawn.
 */
export default function DirectoryPage({ params }: PageProps) {
  const t = useTranslations("directory");
  const { id: orgId } = use(params);
  const { can, isLoaded, error: permissionsError } = usePermissions();
  const canRead = can(Perm.membersManage);
  const canEdit = canRead && can(Perm.rolesManage);
  const { mappings, isLoading, error, refetch, remove } = useDirectoryMappings(orgId, canRead);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<DirectoryMapping | null>(null);

  const header = (
    <SettingsHeading
      title={<span data-tour="org-directory">{t("title")}</span>}
      description={t("description")}
      actions={
        canEdit &&
        !isLoading &&
        !error &&
        mappings.length > 0 && (
          <Button size="sm" onClick={() => setAdding(true)} data-tour="org-directory-new">
            <Plus aria-hidden />
            {t("addMapping")}
          </Button>
        )
      }
    />
  );

  // `can()` answers false while the permission set loads and after it fails, so
  // deciding on it alone would tell every Owner "not yours" on navigation - the
  // retention page's reasoning (#1420 review).
  if (permissionsError || !isLoaded || !canRead) {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-4">
        {header}
        {permissionsError ? (
          <ErrorState />
        ) : !isLoaded ? (
          <DirectoryMappingList
            mappings={[]}
            onRetry={() => void refetch()}
            isLoading
            error={null}
            canEdit={false}
            onAdd={() => setAdding(true)}
            onDelete={setDeleting}
          />
        ) : (
          <EmptyState icon={Network} title={t("notYours")} description={t("askAnAdmin")} />
        )}
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {header}

      <DirectoryMappingList
        mappings={mappings}
        onRetry={() => void refetch()}
        isLoading={isLoading}
        error={error}
        canEdit={canEdit}
        onAdd={() => setAdding(true)}
        onDelete={setDeleting}
      />

      <SettingsSection title={t("howSyncWorks")} collapsible>
        <div className="text-muted-foreground space-y-2 text-sm leading-relaxed">
          <p>{t("howItWorks")}</p>
          <p>{t("precedence")}</p>
          <p>{t("removal")}</p>
        </div>
      </SettingsSection>

      {adding && <DirectoryMappingDialog orgId={orgId} onClose={() => setAdding(false)} />}
      {deleting !== null && (
        <ConfirmDialog
          open
          onOpenChange={() => setDeleting(null)}
          title={t("deleteTitle")}
          description={t("deleteBody", { group: deleting.external_group })}
          confirmLabel={t("delete")}
          destructive
          loading={remove.isPending}
          onConfirm={() => remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}
        />
      )}
    </div>
  );
}
