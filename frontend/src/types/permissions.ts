import type { OrgRole } from "./organization";

/**
 * A permission string as defined by the backend catalog (`app.core.permissions.Perm`).
 *
 * Typed as a template literal rather than a closed union on purpose: the server
 * owns the catalog, and a UI that hardcodes the list goes stale the moment a
 * permission is added. Call sites still get autocomplete-friendly narrowing via
 * the `Perm` constants below.
 */
export type Permission = `${string}:${string}`;

/** How much of a resource type a permission reaches. */
export type PermissionScope = "none" | "own" | "shared" | "team" | "all";

/** Whether a permission reaches resources shared with the organization. */
export function coversOrganization(scope: PermissionScope): boolean {
  return scope === "shared" || scope === "team" || scope === "all";
}

export interface PermissionEntry {
  permission: Permission;
  scope: PermissionScope;
}

export interface MyPermissions {
  organization_id: string;
  user_id: string;
  role: OrgRole | "";
  /** The custom role held when `role` is `custom`. */
  custom_role_id?: string | null;
  custom_role_name?: string | null;
  is_app_admin: boolean;
  permissions: PermissionEntry[];
}

export interface RoleDefinition {
  /** A built-in role's name, or a custom role's own label. */
  name: string;
  permissions: PermissionEntry[];
  /** Set for one of the organization's custom roles. */
  custom_role_id?: string | null;
  description?: string | null;
  /** How many members hold a custom role; null for a built-in one. */
  holder_count?: number | null;
  version?: string | null;
}

export interface RoleCatalog {
  all_permissions: Permission[];
  resource_permissions: Permission[];
  roles: RoleDefinition[];
  /** Permissions a custom role may never hold. */
  not_in_custom_roles?: Permission[];
  /** Whether the caller may create, change and delete custom roles. */
  can_manage_roles?: boolean;
}

/** A custom role as `/roles/custom` returns it. */
export interface CustomRole {
  version: string;
  id: string;
  organization_id: string;
  name: string;
  description: string | null;
  permissions: PermissionEntry[];
  holder_count: number;
  created_at: string;
  updated_at: string | null;
}

/** What a custom role is saved as: `{permission: scope}`. */
export interface CustomRoleWrite {
  expected_version?: string;
  name?: string;
  description?: string | null;
  permissions?: Record<string, Exclude<PermissionScope, "none">>;
}

/** The permissions the UI actually branches on, named so typos fail at build time. */
export const Perm = {
  eventSourcesView: "event_sources:view",
  eventSourcesUse: "event_sources:use",
  eventSourcesEdit: "event_sources:edit",
  eventSourcesCreate: "event_sources:create",
  agentsView: "agents:view",
  agentsConfiguration: "agents:configuration",
  agentsEdit: "agents:edit",
  agentsCreate: "agents:create",
  agentsPublish: "agents:publish",
  agentsRun: "agents:run",
  workflowsView: "workflows:view",
  workflowsEdit: "workflows:edit",
  workflowsCreate: "workflows:create",
  workflowsRun: "workflows:run",
  collectionsView: "collections:view",
  collectionsEdit: "collections:edit",
  collectionsCreate: "collections:create",
  skillsView: "skills:view",
  skillsEdit: "skills:edit",
  skillsCreate: "skills:create",
  contextView: "context:view",
  contextEdit: "context:edit",
  contextCreate: "context:create",
  datasetsView: "datasets:view",
  datasetsEdit: "datasets:edit",
  datasetsCreate: "datasets:create",
  datasetsRun: "datasets:run",
  artifactsView: "artifacts:view",
  artifactsEdit: "artifacts:edit",
  artifactsCreate: "artifacts:create",
  projectsView: "projects:view",
  projectsUse: "projects:use",
  projectsEdit: "projects:edit",
  projectsCreate: "projects:create",
  approvalsDecide: "approvals:decide",
  promotionsOverride: "promotions:override",
  connectionsView: "connections:view",
  connectionsManage: "connections:manage",
  modelsManage: "models:manage",
  secretsView: "secrets:view",
  secretsEdit: "secrets:edit",
  secretsCreate: "secrets:create",
  mcpManage: "mcp:manage",
  channelsManage: "channels:manage",
  membersView: "members:view",
  membersManage: "members:manage",
  rolesManage: "roles:manage",
  orgSettings: "org:settings",
  orgDelete: "org:delete",
  budgetsManage: "budgets:manage",
  toolRulesManage: "tool_rules:manage",
  runsView: "runs:view",
  auditRead: "audit:read",
  tablesView: "tables:view",
  tablesEdit: "tables:edit",
  tablesCreate: "tables:create",
  roomsCreate: "rooms:create",
  apiKeysCreate: "api_keys:create",
  apiKeysView: "api_keys:view",
  apiKeysRevoke: "api_keys:revoke",
  personalConsent: "personal:consent",
  mcpPersonalUse: "mcp:personal:use",
} as const satisfies Record<string, Permission>;
