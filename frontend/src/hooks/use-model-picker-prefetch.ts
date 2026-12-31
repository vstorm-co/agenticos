"use client";

import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import {
  modelProfilesQuery,
  profileListingEndpoint,
  providerCatalogQuery,
  providerModelsQuery,
} from "@/hooks/use-model-providers";
import { secretListQuery, secretPurposesQuery } from "@/hooks/use-secrets";
import { usePermissions } from "@/hooks/use-permissions";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { useAgents } from "@/hooks/use-agents";
import { useAgentSelectionStore } from "@/stores";
import { Perm } from "@/types/permissions";

/**
 * Reads what the chat's model picker opens on while the chat is being read, so
 * opening it is not a wait: the provider column, the organization's keys and
 * the listing of the model the next message runs on, with the key and endpoint
 * the picker will ask for.
 *
 * Prefetches only: nothing renders from here, and a refused or failed read is
 * the picker's to report when it is opened.
 */
export function useModelPickerPrefetch(): void {
  const queryClient = useQueryClient();
  const { can, isLoading: permissionsLoading } = usePermissions();
  const mayList = !permissionsLoading && can(Perm.agentsView);
  const maySeeKeys = !permissionsLoading && can(Perm.secretsView);
  const mayManageModels = !permissionsLoading && can(Perm.modelsManage);
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const { agents } = useAgents({ enabled: mayList });
  const { modelProfileId } = useSavedChatControls();
  const profiles = useQuery({ ...modelProfilesQuery(), enabled: mayList });
  const catalog = useQuery({ ...providerCatalogQuery(), enabled: mayList });

  const profileId =
    modelProfileId ??
    agents.find((agent) => agent.id === selectedAgentId)?.published_model?.profile_id;
  const profile = profiles.data?.items.find((entry) => entry.id === profileId);
  const provider = catalog.data?.items.find((entry) => entry.id === profile?.provider);

  useEffect(() => {
    if (!maySeeKeys) return;
    void queryClient.prefetchQuery(secretPurposesQuery());
    void queryClient.prefetchQuery(secretListQuery());
  }, [maySeeKeys, queryClient]);

  useEffect(() => {
    // A model with no key of its own, or one behind an endpoint the form sets,
    // is listed only once the picker knows what to ask with.
    if (!maySeeKeys || !profile?.secret_id || !provider || provider.requires_base_url) return;
    const endpoint = profileListingEndpoint(profile.provider, profile.base_url);
    if (endpoint && !mayManageModels) return;
    const regions = provider.regions ?? [];
    void queryClient.prefetchQuery(
      providerModelsQuery(
        profile.provider,
        endpoint,
        profile.secret_id,
        false,
        regions.length > 0 ? (profile.region ?? regions[0]) : null,
      ),
    );
  }, [mayManageModels, maySeeKeys, profile, provider, queryClient]);
}
