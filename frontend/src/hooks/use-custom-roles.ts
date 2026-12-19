"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { createCustomRole, deleteCustomRole, updateCustomRole } from "@/lib/custom-roles-api";
import { qk } from "@/lib/query-keys";
import type { CustomRoleWrite } from "@/types/permissions";

/**
 * Define, change and delete the active organization's custom roles.
 *
 * Every write refreshes the role catalog - the matrix and every role picker read
 * it - and the caller's own permissions and the members list, because a change
 * to a role reaches everyone holding it at once.
 */
export function useCustomRoleMutations() {
  const t = useTranslations("pages.orgs");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();

  // The catalog, the caller's permissions and the members list all live under
  // the organizations prefix.
  const refresh = () => queryClient.invalidateQueries({ queryKey: qk.organizations.all() });
  const failed = (failure: unknown) => toast.error(getErrorMessage(failure, tErrors));

  const create = useMutation({
    mutationFn: (input: CustomRoleWrite) => createCustomRole(input),
    onSuccess: async () => {
      await refresh();
      toast.success(t("customRoleCreated"));
    },
    onError: failed,
  });
  const update = useMutation({
    mutationFn: ({ roleId, input }: { roleId: string; input: CustomRoleWrite }) =>
      updateCustomRole(roleId, input),
    onSuccess: async () => {
      await Promise.all([
        refresh(),
        queryClient.invalidateQueries({ queryKey: qk.channelBots.discordRoleMappings() }),
      ]);
      toast.success(t("customRoleSaved"));
    },
    onError: (failure) => {
      failed(failure);
      void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (roleId: string) => deleteCustomRole(roleId),
    onSuccess: async () => {
      await refresh();
      toast.success(t("customRoleDeleted"));
    },
    onError: failed,
  });
  return { create, update, remove };
}
