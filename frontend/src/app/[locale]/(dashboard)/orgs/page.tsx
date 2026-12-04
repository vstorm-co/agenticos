"use client";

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
  Badge,
  ListCard,
  ListCardEmpty,
  SearchInput,
  Skeleton,
  EntityAvatar,
} from "@/components/ui";
import { useOrganizations, useOrganizationList } from "@/hooks";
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
  const { orgs, activeOrgId, switchOrg } = useOrganizations();
  const organizations = useOrganizationList();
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
          <Button data-tour="orgs-new" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            {t("newOrganization")}
          </Button>
        }
      />

      <WorkspacesCard
        count={isLoading || organizations.error ? null : filteredOrgs.length}
        controls={
          <SearchInput value={query} onChange={setQuery} placeholder={t("searchOrganizations")} />
        }
      >
        {organizations.error ? (
          <ErrorState cta={{ label: tc("retry"), onClick: () => void organizations.refetch() }} />
        ) : isLoading ? (
          // The same tiles the populated grid draws, as skeletons - a skeleton
          // that draws a different shape is a layout jump on every load.
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {[0, 1].map((tile) => (
              <div
                key={tile}
                className="border-border flex items-start gap-3 rounded-xl border p-4"
              >
                <Skeleton className="size-10 shrink-0 rounded-full" />
                <div className="min-w-0 flex-1 space-y-2">
                  <Skeleton className="h-4 w-32" />
                  <Skeleton className="h-3 w-24" />
                </div>
                <Skeleton className="h-8 w-16 shrink-0" />
              </div>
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
              className="mt-5"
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
          <ul className="rise-in grid grid-cols-1 gap-3 sm:grid-cols-2">
            {filteredOrgs.map((org) => {
              const isActive = org.id === activeOrgId;
              return (
                <li
                  key={org.id}
                  className="peek-card border-border bg-card hover:border-foreground/30 relative rounded-xl border p-4"
                >
                  {/* Whole-row link under the Switch button, which sits above it
                      at z-20 and handles its own click. The open organization
                      shows a badge instead, which clicks through to the link.
                      Changing the avatar lives on that detail page, not here. */}
                  <Link
                    href={ROUTES.ORG_MEMBERS(org.id)}
                    className="focus-visible:ring-ring absolute inset-0 z-10 rounded-[inherit] focus-visible:ring-2 focus-visible:outline-none"
                    aria-label={tc("openNamed", { name: org.name })}
                  />

                  <div className="flex items-start gap-3">
                    {/* The face the organization switcher shows for it - its
                        picture, or its initials in its colour - rather than one
                        building for every workspace. */}
                    <EntityAvatar
                      seed={org.id}
                      name={org.name}
                      imageSrc={`/api/orgs/${org.id}/avatar?v=${org.updated_at ?? ""}`}
                      hasImage={!!org.avatar_url}
                      colorSlot={org.avatar_color}
                      className="size-10 shrink-0 rounded-full text-sm"
                    />

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-foreground truncate text-sm font-semibold">
                          {org.name}
                        </h2>
                        {/* The same badges every other card uses, rather than a
                            shouty uppercase pair of its own. */}
                        {org.is_personal && <Badge variant="outline">{t("personal")}</Badge>}
                      </div>
                      {/* Only the parts there are: an organization with no tier
                          used to read "· admin", a separator in front of nothing. */}
                      <p className="text-muted-foreground mt-0.5 truncate text-xs">
                        {org.subscription_tier && (
                          <span className="capitalize">{org.subscription_tier}</span>
                        )}
                        {org.subscription_tier && org.slug && <span aria-hidden> · </span>}
                        {org.slug && <span className="font-mono">{org.slug}</span>}
                      </p>
                    </div>
                    {isActive ? (
                      <Badge variant="secondary" className="shrink-0">
                        <Check className="size-3" aria-hidden />
                        {t("current")}
                      </Badge>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        className="relative z-20 shrink-0"
                        onClick={() => {
                          switchOrg(org.id);
                          router.push(ROUTES.DASHBOARD);
                        }}
                      >
                        <ArrowRightLeft className="size-3.5" aria-hidden />
                        {t("switch")}
                      </Button>
                    )}
                  </div>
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
