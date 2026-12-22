"use client";

import { PermissionLabel, usePermissionRows } from "@/components/orgs/permission-label";
import { CustomRolesCard } from "@/components/orgs/custom-roles-card";
import { roleKey, heldRoleKey } from "@/lib/assignable-roles";
import { useId, useState } from "react";
import { Search } from "lucide-react";

import { ErrorState, LoadingState } from "@/components/states";
import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  ListCardEmpty,
} from "@/components/ui";
import { usePermissions, useRoleCatalog } from "@/hooks";
import type { PermissionScope } from "@/types/permissions";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import { CardHeading } from "@/components/ui/card-heading";
import { ContextHelp } from "@/components/ui/context-help";
import { SectionCard, SettingsFold } from "@/components/settings/settings-section";

/** The built-in roles a sentence can describe; another name still gets its matrix column. */
const ROLE_SUMMARY = new Set(["owner", "admin", "builder", "operator", "member", "viewer"]);

const SCOPE_VARIANT: Record<PermissionScope, "default" | "secondary" | "outline"> = {
  none: "outline",
  own: "outline",
  shared: "secondary",
  team: "secondary",
  all: "default",
};

export default function RolesPage() {
  const t = useTranslations("pages.orgs");
  const tc = useTranslations("common");
  const tr = useTranslations("roleSummary");
  const matrixId = useId();
  const [query, setQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState<string | null>(null);
  const { catalog, isLoading } = useRoleCatalog();
  const { role, customRoleId, customRoleName, isAppAdmin } = usePermissions();
  const myRole = customRoleName ?? role.charAt(0).toUpperCase() + role.slice(1);
  const currentKey = heldRoleKey({ role, custom_role_id: customRoleId });
  const catalogRoles = catalog?.roles;
  const shown = usePermissionRows(catalog?.all_permissions ?? [], query);
  const focusedRole = catalogRoles?.find((role) => roleKey(role) === (roleFilter ?? currentKey));
  const visibleRoles = focusedRole ? [focusedRole] : (catalogRoles ?? []);

  const toolbar = (
    <search className="flex flex-wrap items-center gap-2 border-b px-4 py-3 sm:px-5">
      <SearchInput
        value={query}
        onChange={setQuery}
        placeholder={t("searchPermissions")}
        className="w-full sm:w-64"
      />
      <Select
        value={focusedRole ? roleKey(focusedRole) : "all"}
        onValueChange={setRoleFilter}
        disabled={isLoading}
      >
        <SelectTrigger
          className={cn(
            "w-auto max-w-full min-w-36",
            focusedRole && !focusedRole.custom_role_id && "capitalize",
          )}
          aria-label={t("filterRole")}
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("allRoles")}</SelectItem>
          {catalogRoles?.map((role) => (
            <SelectItem
              key={roleKey(role)}
              value={roleKey(role)}
              className={cn(
                "[overflow-wrap:anywhere] whitespace-normal",
                !role.custom_role_id && "capitalize",
              )}
            >
              {role.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </search>
  );

  if (isLoading) {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-4">
        <Card className="flex min-h-0 flex-1 flex-col">
          <CardHeader className="border-b">
            <CardHeading title={t("permissionMatrix")} />
          </CardHeader>
          {toolbar}
          <CardContent className="flex-1 p-0">
            {/* The permission name plus one column per role - six roles ship in
                the catalog. A wrong guess costs a column of width, not the
                page's height, which is what the reader is waiting on. */}
            <LoadingState variant="skeleton-table" columns={myRole ? 2 : 7} rows={12} />
          </CardContent>
        </Card>
      </div>
    );
  }

  if (!catalog) {
    return (
      <div className="flex flex-1 flex-col gap-4">
        <ErrorState
          title={t("permissionCatalogUnavailable")}
          description={t("serverDidNotReturn")}
        />
      </div>
    );
  }

  const resourcePerms = new Set(catalog.resource_permissions);
  const scopeLabels = {
    own: t("own"),
    shared: t("shared"),
    team: t("team"),
    all: t("all"),
  };
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {/* What a role means in a sentence first; the permission ids are for whoever checks one. */}
      <SectionCard
        framed
        tour="org-roles"
        title={tr("title")}
        description={
          myRole ? (
            <span className="[overflow-wrap:anywhere]">{tr("yours", { role: myRole })}</span>
          ) : (
            tr("description")
          )
        }
      >
        <ul className="divide-border divide-y">
          {catalog.roles
            .filter((role) => !role.custom_role_id)
            .map((role) => (
              <li
                key={roleKey(role)}
                className="grid gap-1 py-3 first:pt-0 last:pb-0 sm:grid-cols-[9rem_1fr] sm:items-baseline sm:gap-4"
              >
                <span className="flex items-center gap-2 text-sm font-medium capitalize">
                  {role.name}
                  {roleKey(role) === currentKey && <Badge variant="secondary">{tr("you")}</Badge>}
                </span>
                {ROLE_SUMMARY.has(role.name) && (
                  <span className="text-muted-foreground text-[13px] leading-5">
                    {tr(role.name)}
                  </span>
                )}
              </li>
            ))}
        </ul>
      </SectionCard>
      <CustomRolesCard catalog={catalog} currentRoleId={customRoleId} />
      <SettingsFold
        title={tr("matrixTitle")}
        summary={tr("matrixSummary", { count: catalog.all_permissions.length })}
      >
        <Card className="flex min-h-0 flex-col">
          <CardHeader className="gap-3 space-y-0 border-b">
            <CardHeading
              titleId={matrixId}
              title={t("permissionMatrix2")}
              status={
                <ContextHelp>
                  {t.rich("scopeDescription", { strong: (chunks) => <strong>{chunks}</strong> })}
                </ContextHelp>
              }
              description={
                myRole ? (
                  <>
                    {t.rich("yourRoleHere", {
                      role: myRole,
                      badge: (chunks) => (
                        <Badge
                          variant="secondary"
                          className="max-w-full [overflow-wrap:anywhere] whitespace-normal"
                        >
                          {chunks}
                        </Badge>
                      ),
                    })}
                    {isAppAdmin ? t("platformSuperadmin") : null}
                  </>
                ) : undefined
              }
            />
          </CardHeader>
          {toolbar}
          <CardContent className="flex min-h-0 flex-1 flex-col p-0">
            {/* Wide table: scrolls inside its own container so the page never scrolls sideways. */}
            <div
              role="region"
              aria-labelledby={matrixId}
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- A scroll region needs focus for native arrow-key scrolling.
              tabIndex={0}
              className="focus-visible:outline-ring min-h-0 flex-1 overflow-auto overscroll-contain focus-visible:outline-2 focus-visible:-outline-offset-2"
            >
              <table
                className={cn(
                  "w-full border-separate border-spacing-0 text-sm",
                  !focusedRole && "min-w-[46rem]",
                )}
              >
                <thead className="bg-card sticky top-0 z-20">
                  <tr className="border-b">
                    <th
                      scope="col"
                      className="bg-card text-muted-foreground sticky start-0 z-30 border-b px-4 py-3 text-start text-xs font-medium sm:px-5"
                    >
                      {t("permission")}
                    </th>
                    {visibleRoles.map((role) => (
                      <th
                        key={roleKey(role)}
                        scope="col"
                        className={cn(
                          "bg-card text-muted-foreground max-w-60 border-b px-3 py-3 text-start text-xs font-medium [overflow-wrap:anywhere]",
                          !role.custom_role_id && "capitalize",
                        )}
                      >
                        {role.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {shown.map(({ permission, label }) => (
                    <tr key={permission} className="border-b last:border-0">
                      <th
                        scope="row"
                        className="bg-card sticky start-0 z-10 min-w-36 border-b px-4 py-2.5 text-start font-normal [overflow-wrap:anywhere] shadow-[1px_0_0_var(--border)] sm:px-5"
                      >
                        <PermissionLabel
                          permission={permission}
                          label={label}
                          scopeHint={resourcePerms.has(permission) ? t("scoped") : undefined}
                        />
                      </th>
                      {visibleRoles.map((role) => {
                        const scope =
                          role.permissions.find((entry) => entry.permission === permission)
                            ?.scope ?? "none";
                        const isResource = resourcePerms.has(permission);
                        return (
                          <td key={roleKey(role)} className="border-b px-3 py-3">
                            {scope === "none" ? (
                              <span className="text-muted-foreground">
                                <span aria-hidden>—</span>
                                <span className="sr-only">{tc("no")}</span>
                              </span>
                            ) : (
                              <Badge variant={SCOPE_VARIANT[scope]}>
                                {isResource ? scopeLabels[scope] : tc("yes")}
                              </Badge>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                  {shown.length === 0 && (
                    <tr>
                      <td colSpan={visibleRoles.length + 1}>
                        <ListCardEmpty
                          icon={Search}
                          title={t("noPermissionsMatch")}
                          onClearFilters={() => setQuery("")}
                        />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </SettingsFold>
    </div>
  );
}
