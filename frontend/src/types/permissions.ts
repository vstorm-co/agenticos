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

export interface PermissionEntry {
  permission: Permission;
  scope: PermissionScope;
}

export interface MyPermissions {
  organization_id: string;
  user_id: string;
  role: OrgRole | "";
  is_app_admin: boolean;
  permissions: PermissionEntry[];
}

export interface RoleDefinition {
  name: OrgRole;
  permissions: PermissionEntry[];
}

export interface RoleCatalog {
  all_permissions: Permission[];
  resource_permissions: Permission[];
  roles: RoleDefinition[];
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
  secretsView: "secrets:view",
  secretsEdit: "secrets:edit",
  secretsCreate: "secrets:create",
  mcpManage: "mcp:manage",
  channelsManage: "channels:manage",
  membersManage: "members:manage",
  rolesManage: "roles:manage",
  orgSettings: "org:settings",
  orgDelete: "org:delete",
  budgetsManage: "budgets:manage",
  runsView: "runs:view",
  auditRead: "audit:read",
  tablesView: "tables:view",
  tablesEdit: "tables:edit",
  tablesCreate: "tables:create",
  apiKeysCreate: "api_keys:create",
  apiKeysManage: "api_keys:manage",
  personalConsent: "personal:consent",
  mcpPersonalUse: "mcp:personal:use",
} as const satisfies Record<string, Permission>;
