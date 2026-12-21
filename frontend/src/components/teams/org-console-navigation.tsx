"use client";

import { useId, useState } from "react";
import { Crown, Eye, Settings2, Shield, UserRound, Wrench, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import { usePermissions, useRoleCatalog } from "@/hooks/use-permissions";
import { ErrorState, LoadingState } from "@/components/states";
import { widgetCatalog } from "@/lib/dashboard/preference";
import { OrganizationConsoleDashboard } from "./org-console-dashboard";
import { ConsoleCatalogControls } from "@/components/settings/console-catalog-controls";
import { ConsoleNavigationControls } from "@/components/settings/console-navigation-controls";
import { OrganizationConsoleRolePreview } from "./org-console-role-preview";
import type { ConsolePresentation, ConsoleRoleDefaults } from "@/lib/console-experience-api";
import type { Permission } from "@/types/permissions";
import type { OrgRole } from "@/types/organization";

type BuiltInRole = Exclude<OrgRole, "custom">;
function knownRole(name: string): name is BuiltInRole {
  return Object.hasOwn(ROLE_ICONS, name);
}
const ROLE_ICONS: Record<BuiltInRole, LucideIcon> = {
  owner: Crown,
  admin: Shield,
  builder: Wrench,
  operator: Settings2,
  member: UserRound,
  viewer: Eye,
};

/** A data-free presentation preview, using the catalog and the caller's own ceiling. */
export function OrganizationConsoleNavigation({
  defaults,
  presentation,
  disabled,
  onSave,
}: {
  defaults: Partial<Record<OrgRole, ConsoleRoleDefaults>> | undefined;
  presentation: ConsolePresentation;
  disabled: boolean;
  onSave: (role: OrgRole, changes: ConsoleRoleDefaults, onSaved: () => void) => void;
}) {
  const id = useId();
  const t = useTranslations("consoleExperience.presentation");
  const catalogs = useTranslations("consoleExperience.catalogs");
  const [role, setRole] = useState<OrgRole>("member");
  const [navDirty, setDirty] = useState(false);
  const [mcpDirty, setMcpDirty] = useState(false);
  const [skillDirty, setSkillDirty] = useState(false);
  const [dashboardDirty, setDashboardDirty] = useState(false);
  const dirty = navDirty || mcpDirty || skillDirty || dashboardDirty;
  const { catalog, isLoading, error } = useRoleCatalog();
  const { can } = usePermissions();
  if (isLoading) return <LoadingState variant="pending" />;
  if (error || !catalog) return <ErrorState />;
  // Console defaults are kept per built-in role; a custom role's holders get
  // the organization's defaults.
  const builtIn = catalog.roles.filter((entry) => !entry.custom_role_id);
  const target = builtIn.find((entry) => entry.name === role);
  const managesMcp = target?.permissions.some(
    (entry) => entry.permission === "mcp:manage" && entry.scope !== "none",
  );
  const managesSkills = target?.permissions.some(
    (entry) =>
      entry.permission === "skills:edit" && ["shared", "team", "all"].includes(entry.scope),
  );
  const previewCan = (permission: Permission) =>
    can(permission) &&
    !!target?.permissions.some(
      (entry) => entry.permission === permission && entry.scope !== "none",
    );
  return (
    <div className="space-y-4">
      <ConsoleNavigationControls
        presetContext={
          <div className="min-w-0 space-y-2" data-tour="organization-console-navigation">
            <fieldset
              disabled={disabled || dirty}
              aria-describedby={dirty ? `${id}-hint` : undefined}
            >
              <legend className="text-muted-foreground mb-2 text-xs font-medium">
                {t("role")}
              </legend>
              <div className="bg-muted flex flex-wrap gap-1 rounded-lg p-1">
                {builtIn.map(({ name }) => {
                  if (!knownRole(name)) return null;
                  const Icon = ROLE_ICONS[name];
                  return (
                    <label key={name} className="min-w-0">
                      <input
                        type="radio"
                        name={id}
                        value={name}
                        checked={role === name}
                        onChange={() => setRole(name)}
                        className="peer sr-only"
                      />
                      <span className="text-muted-foreground peer-checked:bg-background peer-checked:text-foreground peer-focus-visible:ring-ring touch:min-h-11 flex min-h-8 cursor-pointer items-center justify-center gap-1.5 rounded-md px-2.5 text-sm font-medium wrap-anywhere peer-checked:shadow-sm peer-focus-visible:ring-2 peer-disabled:cursor-default peer-disabled:opacity-60">
                        <Icon className="size-3.5 shrink-0" aria-hidden />
                        {t(`roles.${name}`)}
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
            {dirty && (
              <p id={`${id}-hint`} className="text-muted-foreground text-xs">
                {t("saveBeforeRole")}
              </p>
            )}
          </div>
        }
        onDirtyChange={setDirty}
        value={defaults?.[role]?.navigation}
        allowed={presentation.navigation_available}
        inherited={presentation.navigation_base_default}
        simple={presentation.simple_navigation}
        disabled={disabled}
        onSave={(navigation, onSaved) => onSave(role, { navigation }, onSaved)}
        preview={(selection) => (
          <OrganizationConsoleRolePreview
            selection={selection}
            role={role}
            can={previewCan}
            defaults={defaults?.[role]}
            presentation={presentation}
            managesMcp={!!managesMcp}
            managesSkills={!!managesSkills}
          />
        )}
      />
      {managesMcp ? (
        <p className="text-muted-foreground text-xs">
          {catalogs("mcp_gallery")}: {catalogs("managerHint")}
        </p>
      ) : (
        <ConsoleCatalogControls
          key={`${role}-mcp`}
          kind="mcp_gallery"
          value={defaults?.[role]?.mcp_gallery}
          disabled={disabled}
          onDirtyChange={setMcpDirty}
          onSave={(mcp_gallery, onSaved) => onSave(role, { mcp_gallery }, onSaved)}
        />
      )}
      {managesSkills ? (
        <p className="text-muted-foreground text-xs">
          {catalogs("skill_gallery")}: {catalogs("managerHint")}
        </p>
      ) : (
        <ConsoleCatalogControls
          key={`${role}-skills`}
          kind="skill_gallery"
          value={defaults?.[role]?.skill_gallery}
          disabled={disabled}
          onDirtyChange={setSkillDirty}
          onSave={(skill_gallery, onSaved) => onSave(role, { skill_gallery }, onSaved)}
        />
      )}
      <OrganizationConsoleDashboard
        key={`${role}-dashboard`}
        value={defaults?.[role]?.dashboard}
        catalog={widgetCatalog(previewCan, false)}
        disabled={disabled}
        onDirtyChange={setDashboardDirty}
        onSave={(dashboard, onSaved) => onSave(role, { dashboard }, onSaved)}
      />
    </div>
  );
}
