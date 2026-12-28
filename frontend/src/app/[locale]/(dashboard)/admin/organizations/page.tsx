"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { ChevronRight, Search } from "lucide-react";
import { OrganizationDetailDrawer } from "@/components/admin/organization-detail-drawer";

import { ErrorState } from "@/components/states";
import { ListFilters } from "@/components/ui/list-filters";
import {
  Button,
  DataTable,
  EntityAvatar,
  ListCard,
  ListCardEmpty,
  ListCardFootRow,
  PaginationBar,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  type Column,
} from "@/components/ui";
import { ADMIN_ORG_SORT_KEYS, useAdminOrganizations, useUrlSort } from "@/hooks";
import type { AdminOrgKind } from "@/hooks";
import { useChanged } from "@/hooks/use-changed";
import { ROUTES } from "@/lib/constants";
import { useRouter } from "@/lib/locale-navigation";
import { formatDate } from "@/lib/utils";
import { useLocale, useTranslations } from "next-intl";

import type { AdminOrganization } from "@/types/admin";

/** One server page - the same fixed size every other paged list uses. */
const PAGE_SIZE = 50;

/** The kinds, as catalog keys: a module constant has no translator to reach. */
const KINDS: { value: AdminOrgKind; labelKey: string }[] = [
  { value: "all", labelKey: "kindAll" },
  { value: "personal", labelKey: "kindPersonal" },
  { value: "team", labelKey: "kindTeam" },
];

/**
 * Every tenant on the deployment, one row each - its own tab rather than a
 * table at the bottom of the overview, where it competed with the figures for
 * a reader who came for exactly one of the two.
 *
 * Search, sort, filter and paging are the server's, applied in SQL before
 * `OFFSET`/`LIMIT`. The page carried none of them until the route could answer
 * one (#921): it asked for fifty rows in one fixed order and said nothing about
 * the rest, so a deployment admin could find one person among hundreds - the
 * sibling tab has had all four since #284 - and could not find one tenant among
 * fifty. Sorting the page after it arrives is the thing that is *not* done
 * here, because a client sort claims a whole-collection order fifty rows cannot
 * deliver.
 */
export default function AdminOrganizationsPage() {
  const t = useTranslations("pages.admin");
  const locale = useLocale();
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState<AdminOrgKind>("all");
  const [page, setPage] = useState(0);
  const { sort, setSort } = useUrlSort(ADMIN_ORG_SORT_KEYS, { by: "created_at", dir: "desc" });
  // Typing is not a request per keystroke. The delay is on the term the query
  // key is built from rather than on the input, so the field itself stays live
  // - the same 300ms the users tab beside it waits.
  const [term, setTerm] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setTerm(search), 300);
    return () => clearTimeout(timer);
  }, [search]);

  // Back to the first page whenever the narrowing moves - page 3 of a different
  // list is a list somebody has to page back out of.
  if (useChanged(`${term}|${kind}|${sort.by}|${sort.dir}`)) {
    setPage(0);
  }

  const { organizations, total, isLoading, error } = useAdminOrganizations({
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
    search: term || undefined,
    sortBy: sort.by,
    sortDir: sort.dir,
    kind,
  });

  // A row opens the tenant beside the list, as a user row opens that user; its
  // own address (`/admin/organizations/<id>`, linked from a user's memberships)
  // shows this list with that tenant open.
  const router = useRouter();
  const linked = useParams<{ id?: string }>()?.id ?? null;
  const [openId, setOpenId] = useState<string | null>(linked);
  const [drawerOpen, setDrawerOpen] = useState(linked !== null);
  const openOrganization = useCallback((org: AdminOrganization) => {
    setOpenId(org.id);
    setDrawerOpen(true);
  }, []);
  const closeOrganization = (open: boolean) => {
    setDrawerOpen(open);
    if (!open && linked !== null) router.replace(ROUTES.ADMIN_ORGANIZATIONS);
  };

  const columns = useMemo<Column<AdminOrganization>[]>(
    () => [
      {
        key: "name",
        header: t("name"),
        className: "w-full max-w-0 sm:w-[35%] pl-3 sm:pl-(--card-pad)",
        sortable: true,
        cell: (org) => (
          <div className="flex min-w-0 items-center gap-3">
            <EntityAvatar
              seed={org.id}
              name={org.name}
              imageSrc={`/api/admin/organizations/${org.id}/avatar`}
              hasImage={org.has_avatar === true}
              colorSlot={org.avatar_color}
              size="md"
              ariaHidden
              className="shrink-0"
            />
            <div className="min-w-0">
              <p title={org.name} className="text-foreground truncate text-sm font-medium">
                {org.name}
              </p>
              {/* The slug under the name, the way a user's address sits under
                  theirs, rather than a column of its own. A personal workspace
                  is usually named "Personal" already, so the word is added
                  only when the name does not say it. */}
              <p className="text-muted-foreground truncate text-xs">
                <span>{org.slug}</span>
                {org.is_personal && org.name !== t("personal") && <> · {t("personal")}</>}
              </p>
            </div>
          </div>
        ),
      },
      {
        key: "owner",
        hideBelow: "sm",
        header: t("owner"),
        // Who to ask about this tenant. An organization whose last owner left
        // is the state only the deployment admin can fix, so it is marked.
        cell: (org) =>
          org.owner_email ? (
            <div className="min-w-0">
              <p className="text-foreground truncate text-sm">
                {org.owner_name || org.owner_email.split("@")[0]}
              </p>
              <p title={org.owner_email} className="text-muted-foreground truncate text-xs">
                {org.owner_email}
              </p>
            </div>
          ) : (
            <span className="text-warning text-xs">{t("noOwner")}</span>
          ),
      },
      {
        key: "members",
        hideBelow: "md",
        header: t("members"),
        align: "right",
        sortable: true,
        cell: (org) => <span className="tabular-nums">{org.member_count}</span>,
      },
      {
        key: "agents",
        hideBelow: "md",
        header: t("agents2"),
        align: "right",
        sortable: true,
        cell: (org) => <span className="tabular-nums">{org.agent_count}</span>,
      },
      {
        key: "created_at",
        hideBelow: "sm",
        header: t("created"),
        sortable: true,
        cell: (org) => (
          <span className="text-muted-foreground text-sm whitespace-nowrap">
            {formatDate(org.created_at, locale)}
          </span>
        ),
      },
      {
        key: "open",
        header: "",
        align: "right",
        className: "w-0 px-1 sm:pe-6",
        cell: (org) => (
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("inspect", { name: org.name })}
            onClick={(event) => {
              event.stopPropagation();
              openOrganization(org);
            }}
          >
            <ChevronRight className="rtl:rotate-180" aria-hidden />
          </Button>
        ),
      },
    ],
    [t, locale, openOrganization],
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <ListCard
        fill
        namedByPage
        title={t("organizations2")}
        counted={isLoading && organizations.length === 0 ? null : t("totalCount", { count: total })}
        controls={
          // On a phone the kind is a filter beside search, not a second "All
          // organizations" select under the page's own section picker.
          <div data-phone-search className="flex min-w-0 flex-1 items-center gap-2 sm:flex-wrap">
            <SearchInput
              value={search}
              onChange={setSearch}
              placeholder={t("searchOrganizations")}
              className="min-w-0 max-sm:flex-1"
            />
            <ListFilters
              compact
              mobilePopover
              active={0}
              desktopInline={{
                active: kind === "all" ? 0 : 1,
                controls: (
                  <Select value={kind} onValueChange={(value) => setKind(value as AdminOrgKind)}>
                    <SelectTrigger className="w-44" aria-label={t("filterByKind")}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {KINDS.map((entry) => (
                        <SelectItem key={entry.value} value={entry.value}>
                          {t(entry.labelKey)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ),
              }}
            >
              {null}
            </ListFilters>
          </div>
        }
        contentClassName="p-0"
      >
        <DataTable<AdminOrganization>
          phoneRow={(org) => (
            <PhoneResourceRow
              name={org.name}
              subtitle={org.slug}
              label={t("inspect", { name: org.name })}
              avatar={
                <EntityAvatar
                  seed={org.id}
                  name={org.name}
                  imageSrc={`/api/admin/organizations/${org.id}/avatar`}
                  hasImage={org.has_avatar === true}
                  colorSlot={org.avatar_color}
                  ariaHidden
                  className="size-10"
                />
              }
              onOpen={() => openOrganization(org)}
            />
          )}
          fillHeight
          columns={columns}
          rows={organizations}
          getRowKey={(org) => org.id}
          loading={isLoading && organizations.length === 0}
          skeletonRows={4}
          onRowClick={openOrganization}
          sort={sort}
          onSort={setSort}
          error={
            error ? (
              <ErrorState description={t("organizationsCouldNotBeRead")} className="m-6" />
            ) : null
          }
          empty={
            term ? (
              <ListCardEmpty
                icon={Search}
                title={t("noOrganizationsMatch", { query: term })}
                onClearFilters={() => {
                  setSearch("");
                  setPage(0);
                }}
              />
            ) : (
              t("noOrganizationsYet")
            )
          }
          className="rounded-none border-0 bg-transparent [&_table]:min-w-[36rem]"
        />

        {!error && (
          <ListCardFootRow>
            <PaginationBar
              page={page}
              pageSize={PAGE_SIZE}
              total={total}
              isLoading={isLoading}
              onPage={setPage}
            />
          </ListCardFootRow>
        )}
      </ListCard>
      <OrganizationDetailDrawer
        organizationId={openId}
        open={drawerOpen}
        onOpenChange={closeOrganization}
      />
    </div>
  );
}
