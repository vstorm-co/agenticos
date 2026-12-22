"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";

import { apiClient } from "@/lib/api-client";
import { SessionChangedError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";
import type { ArtifactMediaType } from "@/types/artifact";

interface DraftSource {
  title: string;
  media_type: ArtifactMediaType;
  content: string;
  copy_files_from?: string;
  template_id?: never;
}

// Template contents come exclusively from the version the server authorizes.
type CreateAppDraft = DraftSource | { template_id: string; content?: never };

const createdDraft = z.object({ id: z.uuid() });

/** Create a private draft without publishing a version or updating an existing app. */
export function useCreateAppDraft() {
  const client = useQueryClient();
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const generation = useAuthStore((state) => state.sessionGeneration);
  const checkSession = () => {
    if (
      useAuthStore.getState().sessionGeneration !== generation ||
      useOrgStore.getState().activeOrgId !== organizationId
    )
      throw new SessionChangedError();
  };
  return useMutation({
    mutationFn: async (draft: CreateAppDraft) => {
      checkSession();
      const result = await apiClient.post<unknown>("/apps/drafts", draft, { organizationId });
      checkSession();
      return createdDraft.parse(result);
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: qk.artifacts.all() });
    },
    networkMode: "always",
    retry: false,
  });
}
