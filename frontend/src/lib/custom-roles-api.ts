/**
 * An organization's custom roles (`/roles/custom`).
 *
 * The active organization is the one these act on: `apiClient` stamps its
 * `X-Organization-Id` on every request, the same organization the role catalog
 * is read for.
 */
import { apiClient } from "./api-client";
import type { CustomRole, CustomRoleWrite } from "@/types/permissions";

export async function createCustomRole(input: CustomRoleWrite): Promise<CustomRole> {
  return apiClient.post<CustomRole>("/roles/custom", input);
}

export async function updateCustomRole(
  roleId: string,
  input: CustomRoleWrite,
): Promise<CustomRole> {
  return apiClient.patch<CustomRole>(`/roles/custom/${roleId}`, input);
}

export async function deleteCustomRole(roleId: string): Promise<void> {
  await apiClient.delete<void>(`/roles/custom/${roleId}`);
}
