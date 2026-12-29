"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { useState } from "react";
import type { ReactNode } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { ArrowRightLeft, Building2, Check, Plus } from "lucide-react";

import { CreateOrgDialog } from "@/components/teams";
import { PageHeader } from "@/components/dashboard/page-header";
import {
  Button,
  ListCard,
  ListCardEmpty,
  SearchInput,
  Skeleton,
  EntityAvatar,
  ResourceCard,
} from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { seedPastel } from "@/lib/avatar-blob";
import { useOrganizations, useOrganizationList, usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";
import { ErrorState } from "@/components/states";
import { ROUTES } from "@/lib/constants";
import { useChanged } from "@/hooks/use-changed";
import { useTranslations } from "next-intl";

/** A gallery shares the page surface, including while its count is loading. */
function WorkspacesCard({
  count,
  controls,
  children,
}: {
  count: number | null;
  controls: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("pages.orgs");
  return (
    <ListCard
      fill
      namedByPage
      layout="grid"
      title={t("workspaces")}
      counted={count === null ? null : t("storedCount", { count })}
      controls={controls}
      contentClassName="p-0 pt-2"
    >
      {children}
    </ListCard>
  );
}

export default function OrgsPage() {
  const t = useTranslations("pages.orgs");
  const tc = useTranslations("common");
  const ui = useTranslations("ui");
  const [query, setQuery] = useState("");
  const phone = usePhoneLayout();
  const { orgs, activeOrgId, switchOrg } = useOrganizations();
  const organizations = useOrganizationList();
  const { can, isLoaded } = usePermissions();
  const isLoading = organizations.isPending;
  const [createOpen, setCreateOpen] = useState(false);
  const router = useRouter();
  const searchParams = useSearchParams();

  const search = query.trim().toLocaleLowerCase();
  const filteredOrgs = orgs.filter((org) =>
    [org.name, org.slug].some((value) => value?.toLocaleLowerCase().includes(search)),
  );

  // `?create=1` opens the dialog. Read during render rather than written from
  // an effect: it is a value the URL already carries, not a thing to sync.
  if (useChanged(searchParams.get("create")) && searchParams.get("create") === "1") {
    setCreateOpen(true);
  }

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("organizations")}
        description={t("switchBetweenWorkspacesManage")}
        actions={
          <Button data-phone-create data-tour="orgs-new" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            <span className="max-md:sr-only">{t("newOrganization")}</span>
          </Button>
        }
      />

      <WorkspacesCard
        count={isLoading || organizations.error ? null : filteredOrgs.length}
        controls={
          <SearchInput
            phoneDock
            value={query}
            onChange={setQuery}
            placeholder={t("searchOrganizations")}
          />
        }
      >
        {organizations.error ? (
          <ErrorState cta={{ label: tc("retry"), onClick: () => void organizations.refetch() }} />
        ) : isLoading ? (
          // The same tiles the populated grid draws, as skeletons - a skeleton
          // that draws a different shape is a layout jump on every load.
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {[0, 1].map((tile) => (
              <Skeleton key={tile} className="h-52 rounded-2xl" />
            ))}
          </div>
        ) : orgs.length === 0 ? (
          // Inline rather than an `EmptyState`: that component draws its own
          // bordered box, and inside a card it would frame one message twice.
          <div className="px-6 py-12 text-center">
            <div className="bg-muted text-muted-foreground mx-auto flex size-10 items-center justify-center rounded-xl">
              <Building2 className="h-5 w-5" />
            </div>
            <p className="text-foreground mt-4 text-sm font-medium">{t("noOrganizationsYet")}</p>
            <p className="text-muted-foreground mx-auto mt-1 max-w-sm text-sm">
              {t("createYourFirstWorkspace")}
            </p>
            <Button
              variant="outline"
              size="sm"
              className="mt-6"
              onClick={() => setCreateOpen(true)}
            >
              <Plus className="h-3.5 w-3.5" />
              {t("createOrganization")}
            </Button>
          </div>
        ) : filteredOrgs.length === 0 ? (
          <ListCardEmpty
            icon={Building2}
            title={ui("noResults")}
            onClearFilters={() => setQuery("")}
          />
        ) : (
          <ul className="phone-catalog rise-in grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {filteredOrgs.map((org) => {
              const isActive = org.id === activeOrgId;
              const avatar = (
                <EntityAvatar
                  seed={org.id}
                  name={org.name}
                  imageSrc={`/api/orgs/${org.id}/avatar?v=${org.updated_at ?? ""}`}
                  hasImage={!!org.avatar_url}
                  colorSlot={org.avatar_color}
                  className="size-14 shrink-0 rounded-full text-base max-md:size-10"
                />
              );
              const switchAction = (
                <Button
                  variant="secondary"
                  size="sm"
                  className="pointer-events-auto relative shrink-0 max-md:h-11"
                  onClick={() => {
                    switchOrg(org.id);
                    router.push(ROUTES.DASHBOARD);
                  }}
                >
                  <ArrowRightLeft className="size-3.5" aria-hidden />
                  {t("switch")}
                </Button>
              );
              if (phone)
                return (
                  <li key={org.id}>
                    <PhoneResourceRow
                      name={org.name}
                      href={ROUTES.ORG_MEMBERS(org.id)}
                      label={tc("openNamed", { name: org.name })}
                      avatar={avatar}
                      access={isActive ? { icon: Check, label: t("current") } : undefined}
                      actions={isActive ? undefined : switchAction}
                    />
                  </li>
                );
              return (
                // The frame the agent and workflow galleries use, so a list of
                // organizations reads as one more gallery of the console's.
                <li key={org.id}>
                  <ResourceCard className="min-h-0 max-sm:p-3.5">
                    {/* Whole-card link under the Switch button, which sits above
                        it and handles its own click. Changing the avatar lives
                        on the detail page, not here. */}
                    <Link
                      href={
                        isActive && isLoaded && !can(Perm.membersView)
                          ? ROUTES.ORG_ROLES(org.id)
                          : ROUTES.ORG_MEMBERS(org.id)
                      }
                      className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
                      aria-label={tc("openNamed", { name: org.name })}
                    />
                    <PreviewBand
                      tint={seedPastel(org.id)}
                      chip={isActive && <PreviewChip tone="live">{t("current")}</PreviewChip>}
                    >
                      <span className="grid h-full place-items-center">{avatar}</span>
                    </PreviewBand>
                    <div className="pointer-events-none flex items-center gap-3">
                      <div className="min-w-0 flex-1">
                        <h2 className="line-clamp-2 font-semibold break-words">{org.name}</h2>
                        {/* Its address, and only the parts there are after it. */}
                        <p className="text-muted-foreground truncate text-sm">
                          {[org.slug, org.is_personal && t("personal")].filter(Boolean).join(" · ")}
                        </p>
                      </div>
                      {!isActive && switchAction}
                    </div>
                  </ResourceCard>
                </li>
              );
            })}
          </ul>
        )}
      </WorkspacesCard>

      <CreateOrgDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={() => void organizations.refetch()}
      />
    </div>
  );
}
