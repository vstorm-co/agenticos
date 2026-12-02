"use client";

import { useId, useState } from "react";
import { Search } from "lucide-react";

import { SettingsHeading } from "@/components/settings/settings-heading";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  NativeSelect,
  SearchInput,
  ListCardEmpty,
} from "@/components/ui";
import { usePermissions, useRoleCatalog } from "@/hooks";
import type { PermissionScope } from "@/types/permissions";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";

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
  const matrixId = useId();
  const roleFilterId = useId();
  const [query, setQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState<string | null>(null);
  const { catalog, isLoading } = useRoleCatalog();
  const { role: myRole, isAppAdmin } = usePermissions();
  const catalogRoles = catalog?.roles;
  const focusedRole = catalogRoles?.find((role) => role.name === (roleFilter ?? myRole));
  const visibleRoles = focusedRole ? [focusedRole] : (catalogRoles ?? []);

  const header = <SettingsHeading title={t("usersRoles")} description={t("whatEachRoleMay")} />;

  const toolbar = (
    <search className="flex flex-wrap items-end gap-3 border-b px-4 py-3 sm:px-5">
      <div className="min-w-0 flex-1 basis-44 sm:max-w-sm">
        <SearchInput
          value={query}
          onChange={setQuery}
          placeholder={t("searchPermissions")}
          className="w-full"
        />
      </div>
      <div className="min-w-0 flex-1 basis-36 space-y-1 sm:max-w-52">
        <label htmlFor={roleFilterId} className="text-muted-foreground block text-xs font-medium">
          {t("filterRole")}
        </label>
        <NativeSelect
          id={roleFilterId}
          name="role"
          value={focusedRole?.name ?? "all"}
          onChange={(event) => setRoleFilter(event.target.value)}
          disabled={isLoading}
          className="w-full capitalize"
        >
          <option value="all">{t("allRoles")}</option>
          {catalogRoles?.map((role) => (
            <option key={role.name} value={role.name} className="capitalize">
              {role.name}
            </option>
          ))}
        </NativeSelect>
      </div>
    </search>
  );

  if (isLoading) {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-4">
        {header}
        <Card className="flex min-h-0 flex-1 flex-col">
          <CardHeader className="border-b px-5 py-4">
            <CardTitle className="text-sm">{t("permissionMatrix")}</CardTitle>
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
        {header}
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
  const shown = catalog.all_permissions.filter((permission) =>
    permission.toLowerCase().includes(query.trim().toLowerCase()),
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {header}

      <Card data-tour="org-roles" className="flex min-h-0 flex-col">
        <CardHeader className="gap-3 space-y-0 border-b px-4 py-4 sm:px-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle id={matrixId} className="text-sm">
              {t("permissionMatrix2")}
            </CardTitle>
            {myRole ? (
              <div className="text-muted-foreground text-xs">
                {t.rich("yourRoleHere", {
                  role: myRole,
                  badge: (chunks) => (
                    <Badge variant="secondary" className="capitalize">
                      {chunks}
                    </Badge>
                  ),
                })}
                {isAppAdmin ? t("platformSuperadmin") : null}
              </div>
            ) : null}
          </div>
          <details className="text-muted-foreground text-xs leading-5">
            <summary className="focus-visible:outline-ring text-foreground w-fit cursor-pointer rounded-sm underline-offset-2 hover:underline focus-visible:outline-2">
              {t("roleAccessHelp")}
            </summary>
            <p className="mt-2 max-w-3xl">
              {t.rich("scopeDescription", { strong: (chunks) => <strong>{chunks}</strong> })}
            </p>
          </details>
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
                      key={role.name}
                      scope="col"
                      className="bg-card text-muted-foreground border-b px-3 py-3 text-start text-xs font-medium capitalize"
                    >
                      {role.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.map((permission) => (
                  <tr key={permission} className="border-b last:border-0">
                    <th
                      scope="row"
                      className="bg-card sticky start-0 z-10 border-b px-4 py-3 text-start font-mono text-xs font-normal [overflow-wrap:anywhere] shadow-[1px_0_0_var(--border)] sm:px-5"
                    >
                      {permission}
                      {resourcePerms.has(permission) ? (
                        <span className="text-muted-foreground"> {t("scoped")}</span>
                      ) : null}
                    </th>
                    {visibleRoles.map((role) => {
                      const scope =
                        role.permissions.find((entry) => entry.permission === permission)?.scope ??
                        "none";
                      const isResource = resourcePerms.has(permission);
                      return (
                        <td key={role.name} className="border-b px-3 py-3">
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
    </div>
  );
}
