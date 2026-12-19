import type { DefaultRoleSetting } from "@/hooks/use-deployment-settings";

/** A custom role belongs to one organization. Moving the default resets it on the server. */
export function effectiveDefaultRole(
  savedOrgId: string | null | undefined,
  nextOrgId: string | null | undefined,
  role: DefaultRoleSetting | undefined,
): DefaultRoleSetting {
  return role === "custom" && savedOrgId !== nextOrgId ? "member" : (role ?? "member");
}
