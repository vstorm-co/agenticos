import type { OrgRole } from "@/types/organization";
import type {
  PermissionEntry,
  PermissionScope,
  RoleCatalog,
  RoleDefinition,
} from "@/types/permissions";

/**
 * `none < own < shared < team < all`, the order the backend's `Scope` defines.
 *
 * Ranked rather than compared as strings, for the reason `Scope` gives for
 * refusing string comparison on itself: alphabetically `all < none < own`, the
 * opposite of what the values mean.
 */
export const SCOPE_RANK: Record<PermissionScope, number> = {
  none: 0,
  own: 1,
  shared: 2,
  team: 3,
  all: 4,
};

/** Whether `holder` holds everything `offered` does, at least as widely. */
export function reaches(holder: Map<string, PermissionScope>, offered: PermissionEntry[]): boolean {
  return offered.every(
    (entry) => SCOPE_RANK[holder.get(entry.permission) ?? "none"] >= SCOPE_RANK[entry.scope],
  );
}

export function held(entries: PermissionEntry[]): Map<string, PermissionScope> {
  return new Map(entries.map((entry) => [entry.permission, entry.scope]));
}

/**
 * The roles a member holding `role` may hand out, in catalog order.
 *
 * The client's copy of `app.core.permissions.assignable_roles`, and deliberately
 * the same arithmetic rather than a list: a role may be offered only when the
 * assigner's own authority *strictly* exceeds it - every permission the offered
 * role holds, held at least as widely by the assigner, and something the
 * assigner holds that it does not. So nobody is offered their own level, and
 * nobody at all is offered `owner`, because no role outranks it. Ownership moves
 * through transferring the organization.
 *
 * It is computed here rather than fetched because the catalog already carries
 * every role's permissions, so the answer needs no endpoint of its own - and
 * computing it from the same input the server uses is what keeps the two from
 * drifting. What the pickers offered before was every role in the catalog bar
 * `owner`, whoever was asking: an Admin was offered Admin and got a 403 after
 * typing the email address (#1028).
 *
 * An unknown role - or a catalog that has not answered yet - assigns nothing,
 * which is the same answer the server gives and the safe direction for a control
 * to be wrong in.
 */
export function assignableRoles(catalog: RoleCatalog | undefined, role: string): string[] {
  // A custom role never holds `roles:manage`, so a caller holding one assigns
  // nothing; looking it up by `custom` finds no built-in entry and answers that.
  const mine = catalog?.roles.find((entry) => !entry.custom_role_id && entry.name === role);
  if (catalog === undefined || mine === undefined) return [];
  const mineHeld = held(mine.permissions);
  const managesRoles = mineHeld.has(ROLES_MANAGE);
  return catalog.roles
    .filter(
      (entry) =>
        // Giving a custom role takes `roles:manage` beyond the ceiling, as the
        // server's `may_assign` does.
        (!entry.custom_role_id || managesRoles) &&
        reaches(mineHeld, entry.permissions) &&
        !reaches(held(entry.permissions), mine.permissions),
    )
    .map(roleKey);
}

const ROLES_MANAGE = "roles:manage";
const CUSTOM_PREFIX = "custom:";

/**
 * How a picker names a role: a built-in role by its name, a custom role as
 * `custom:<id>` - its name is the organization's label and could change.
 */
export function roleKey(entry: Pick<RoleDefinition, "name" | "custom_role_id">): string {
  return entry.custom_role_id ? `${CUSTOM_PREFIX}${entry.custom_role_id}` : entry.name;
}

/** The key of the role a membership, invitation or mapping holds now. */
export function heldRoleKey(holder: {
  role: string | null;
  custom_role_id?: string | null;
}): string {
  if (holder.role === "custom" && holder.custom_role_id) {
    return `${CUSTOM_PREFIX}${holder.custom_role_id}`;
  }
  return holder.role ?? "";
}

/**
 * A picker's key as the API takes it: `role`, and `custom_role_id` for a custom
 * role. A built-in role sends `role` alone, as every request did before custom
 * roles existed.
 */
export function roleChoice(key: string): { role: OrgRole; custom_role_id?: string } {
  if (key.startsWith(CUSTOM_PREFIX)) {
    return { role: "custom", custom_role_id: key.slice(CUSTOM_PREFIX.length) };
  }
  return { role: key as OrgRole };
}

/** A custom role's own name for its key, or null for a built-in role's. */
export function customRoleName(catalog: RoleCatalog | undefined, key: string): string | null {
  if (!key.startsWith(CUSTOM_PREFIX)) return null;
  const id = key.slice(CUSTOM_PREFIX.length);
  return catalog?.roles.find((entry) => entry.custom_role_id === id)?.name ?? null;
}

/**
 * Which of `assignable` a picker should start on.
 *
 * `preferred` when it is on offer - so an Owner or an Admin still starts on
 * Member, as every invite dialog did before this - and otherwise the least
 * privileged built-in role that is, the last built-in one in catalog order. A
 * picker seeded with a role its own list does not hold renders an empty trigger
 * and submits a value the server refuses.
 */
export function defaultAssignable(assignable: string[], preferred: OrgRole): string {
  if (assignable.includes(preferred)) return preferred;
  const builtIn = assignable.filter((key) => !key.startsWith(CUSTOM_PREFIX));
  return builtIn.at(-1) ?? assignable.at(-1) ?? "";
}

/** A disappeared selection needs a new choice, even if a default is available. */
export function selectedAssignable(assignable: string[], chosen: string): string {
  if (!chosen) return defaultAssignable(assignable, "member");
  return assignable.includes(chosen) ? chosen : "";
}
