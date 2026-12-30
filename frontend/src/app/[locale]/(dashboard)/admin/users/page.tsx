"use client";

import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronRight, Shield, Search } from "lucide-react";

import { UserDetailDrawer } from "@/components/admin/user-detail-drawer";
import { ErrorState } from "@/components/states";
import { SplitView } from "@/components/ui/side-panel";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import {
  Badge,
  Button,
  DataTable,
  ListCard,
  ListCardEmpty,
  ListCardFootRow,
  PaginationBar,
  SearchInput,
  type Column,
} from "@/components/ui";
import { useAdminUsers, useUrlSort } from "@/hooks";
import type { AdminUser } from "@/types";
import { formatDate, formatDateTime, timeAgo } from "@/lib/utils";
import { useChanged } from "@/hooks/use-changed";

import { MfaStatusBadge } from "@/components/settings/mfa-status-badge";
import { useLocale, useTranslations } from "next-intl";
/** One server page - the same fixed size every other paged list uses. */
const PAGE_SIZE = 50;
// Keys the backend can sort on (route → service → repo).
const SORT_KEYS = ["email", "full_name", "conversations", "created_at"] as const;
const NEWEST = { by: "created_at", dir: "desc" } as const;

export default function AdminUsersPage() {
  const t = useTranslations("pages.admin");
  const ta = useTranslations("admin");
  const mfa = useTranslations("auth.mfa");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const {
    users,
    total,
    isLoading,
    error,
    fetchUsers,
    updateUser,
    deleteUser,
    setEmailConfirmation,
    impersonateUser,
  } = useAdminUsers();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const { sort, setSort } = useUrlSort(SORT_KEYS, NEWEST);
  // The id, not the row. Holding the object meant it went stale the moment the
  // list refetched, which an effect then copied back over - a second render
  // every time, to arrive where deriving it gets in one.
  const [drawerUserId, setDrawerUserId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const drawerUser = users.find((u) => u.id === drawerUserId) ?? null;

  // Back to the first page whenever the filters move - see the conversations
  // page for the same reasoning.
  if (useChanged(`${search}|${sort.by}|${sort.dir}`)) {
    setPage(0);
  }

  const load = useCallback(
    (pg: number, q: string, sortBy: string, sortDir: "asc" | "desc") => {
      fetchUsers({
        skip: pg * PAGE_SIZE,
        limit: PAGE_SIZE,
        search: q || undefined,
        sortBy,
        sortDir,
      });
    },
    [fetchUsers],
  );

  // Debounced fetch - the server does filtering, sorting, and pagination.
  useEffect(() => {
    if (!search.trim()) {
      load(page, search, sort.by, sort.dir);
      return;
    }
    const timer = setTimeout(() => {
      load(page, search, sort.by, sort.dir);
    }, 300);
    return () => clearTimeout(timer);
  }, [load, page, search, sort.by, sort.dir]);

  const handleOpenUser = useCallback((user: AdminUser) => {
    setDrawerUserId(user.id);
    setDrawerOpen(true);
  }, []);

  const columns = useMemo<Column<AdminUser>[]>(
    () => [
      {
        key: "email",
        kind: "text",
        header: t("user"),
        className: "w-full max-w-0 sm:w-[30%] pl-3 sm:pl-(--card-pad)",
        sortable: true,
        cell: (u) => (
          <div className="flex min-w-0 items-center gap-3">
            <EntityAvatar
              seed={u.id}
              name={u.full_name || u.email}
              imageSrc={`/api/users/avatar/${u.id}`}
              hasImage={!!u.avatar_url}
              colorSlot={u.avatar_color}
              className="size-9.5 shrink-0 text-sm"
              ariaHidden
            />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <p
                  title={u.full_name || u.email}
                  className="text-foreground max-w-full truncate text-sm font-medium"
                >
                  {u.full_name || u.email.split("@")[0]}
                </p>
                {/* The deployment superadmin, which is the only authority a user
                    row carries. There is no `users.role` since `0066` -
                    authority inside an organization is a membership row plus
                    the permission catalog, and neither is on this screen. */}
                {/* The shield alone on a phone: spelled out, the badge ran past
                    its cell into the 2FA column and cut the address short. */}
                {u.is_app_admin && (
                  <Badge
                    variant="outline"
                    title={t("app")}
                    className="shrink-0 gap-0.5 font-normal max-sm:px-1"
                  >
                    <Shield className="h-2.5 w-2.5" aria-hidden />
                    <span className="max-sm:sr-only">{t("app")}</span>
                  </Badge>
                )}
              </div>
              {/* The exceptions ride on the address line as quiet words: a pill on
                  every unconfirmed row made the column a wall of badges. Active
                  and confirmed are every ordinary row, so only the exception shows. */}
              <p title={u.email} className="text-muted-foreground truncate text-xs">
                {u.email}
                {!u.is_active && <span className="text-warning"> · {t("suspended")}</span>}
                {u.email_verified_at === null && (
                  <span title={ta("emailNotConfirmed")}> · {ta("unconfirmed")}</span>
                )}
              </p>
            </div>
          </div>
        ),
      },
      {
        key: "conversations",
        kind: "number",
        align: "right",
        hideBelow: "md",
        header: t("conversations"),
        sortable: true,
        // The count the list query has always paid a join for and nothing read.
        cell: (u) => <span className="tabular-nums">{u.conversation_count}</span>,
      },
      {
        key: "mfa",
        kind: "choice",
        header: mfa("columnHeading"),
        className: "whitespace-nowrap",
        cell: (u) => <MfaStatusBadge totp={u.totp_enabled} oidcVerified={u.oidc_mfa_verified_at} />,
      },
      {
        key: "last_seen_at",
        kind: "date",
        hideBelow: "lg",
        header: ta("lastSeen"),
        // Relative, with the exact time on hover: "3h ago" is what the column
        // is read for, and the full timestamp wrapped onto two lines.
        cell: (u) => (
          <span
            className="text-muted-foreground text-xs whitespace-nowrap"
            title={u.last_seen_at ? formatDateTime(u.last_seen_at, locale) : undefined}
          >
            {u.last_seen_at === undefined
              ? "—"
              : u.last_seen_at
                ? timeAgo(u.last_seen_at, tTime, locale)
                : ta("neverSignedIn")}
          </span>
        ),
      },
      {
        key: "active_sessions",
        kind: "number",
        hideBelow: "lg",
        header: ta("activeSessions"),
        align: "right",
        cell: (u) => <span className="tabular-nums">{u.active_sessions ?? "—"}</span>,
      },
      {
        key: "created_at",
        kind: "date",
        hideBelow: "md",
        header: t("joined"),
        sortable: true,
        cell: (u) => (
          <span className="text-muted-foreground text-sm whitespace-nowrap">
            {formatDate(u.created_at, locale)}
          </span>
        ),
      },
      {
        key: "actions",
        header: "",
        align: "right",
        className: "w-0 px-1 sm:pe-6",
        cell: (u) => (
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("inspect", { name: u.full_name || u.email })}
            onClick={(e) => {
              e.stopPropagation();
              handleOpenUser(u);
            }}
          >
            <ChevronRight className="rtl:rotate-180" aria-hidden />
          </Button>
        ),
      },
    ],
    [t, ta, mfa, tTime, locale, handleOpenUser],
  );

  return (
    <SplitView
      panel={
        <UserDetailDrawer
          user={drawerUser}
          open={drawerOpen}
          onOpenChange={setDrawerOpen}
          onUpdate={updateUser}
          onAccessChanged={() => load(page, search, sort.by, sort.dir)}
          onDelete={deleteUser}
          onImpersonate={impersonateUser}
          onEmailConfirmation={(userId, confirmed) => void setEmailConfirmation(userId, confirmed)}
        />
      }
    >
      <ListCard
        fill
        namedByPage
        title={t("usersCard")}
        controls={
          <SearchInput
            phoneDock
            value={search}
            onChange={setSearch}
            placeholder={t("searchByEmailName")}
          />
        }
        contentClassName="p-0"
      >
        <DataTable<AdminUser>
          phoneRow={(u) => (
            <PhoneResourceRow
              name={u.full_name || u.email}
              label={t("inspect", { name: u.full_name || u.email })}
              subtitle={[
                u.full_name && u.email,
                !u.is_active && t("suspended"),
                u.email_verified_at === null && ta("unconfirmed"),
              ]
                .filter(Boolean)
                .join(" · ")}
              avatar={
                <EntityAvatar
                  seed={u.id}
                  name={u.full_name || u.email}
                  imageSrc={`/api/users/avatar/${u.id}`}
                  hasImage={!!u.avatar_url}
                  colorSlot={u.avatar_color}
                  ariaHidden
                  className="size-10"
                />
              }
              access={u.is_app_admin ? { icon: Shield, label: t("app") } : undefined}
              onOpen={() => handleOpenUser(u)}
            />
          )}
          fillHeight
          columns={columns}
          rows={users}
          getRowKey={(u) => u.id}
          loading={isLoading && users.length === 0}
          onRowClick={handleOpenUser}
          sort={sort}
          onSort={setSort}
          defaultSort={NEWEST}
          error={error ? <ErrorState description={error} className="m-6" /> : null}
          empty={
            search ? (
              <ListCardEmpty
                icon={Search}
                title={t("noUsersMatch", { query: search })}
                onClearFilters={() => {
                  setSearch("");
                  setPage(0);
                }}
              />
            ) : (
              t("noUsersYet")
            )
          }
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
    </SplitView>
  );
}
