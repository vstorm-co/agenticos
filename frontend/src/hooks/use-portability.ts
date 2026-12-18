"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  downloadResourceExport,
  previewResourceExport,
  previewResourceImport,
  importResourceBundle,
  type BundleRootKind,
  type BundleImportRequest,
  listImportDestinations,
  type ImportDestinationQuery,
} from "@/lib/portability-api";
import { replaceDraft, reviewImportedDraft, type DraftKind } from "@/lib/imported-draft";
import { useAuthStore, useOrgStore } from "@/stores";
import { invalidateImportedResources } from "@/lib/bundle-cache";
import { qk } from "@/lib/query-keys";

export function useResourceExport(
  kind: BundleRootKind,
  id: string,
  enabled: boolean,
  published = false,
) {
  const user = useAuthStore((state) => state.user?.id ?? null);
  const org = useOrgStore((state) => state.activeOrgId);
  const preview = useQuery({
    queryKey: [...qk.portability.exportPreview(org, user, kind, id), published],
    queryFn: () => previewResourceExport(kind, id, published),
    enabled,
  });
  const download = useMutation({
    mutationFn: (data: { format: "yaml" | "json"; resources: Record<string, string[]> }) =>
      downloadResourceExport(kind, id, data.format, data.resources, published),
  });
  return { preview, download };
}

export function useResourceImport(kind: BundleRootKind) {
  const client = useQueryClient();
  const preview = useMutation({ mutationFn: (text: string) => previewResourceImport(kind, text) });
  const apply = useMutation({
    mutationFn: (data: BundleImportRequest) => importResourceBundle(kind, data),
    onSuccess: (receipt) => invalidateImportedResources(client, receipt),
  });
  return { preview, apply };
}

export function useImportDestinations(query: ImportDestinationQuery, enabled = true) {
  const user = useAuthStore((state) => state.user?.id ?? null);
  const org = useOrgStore((state) => state.activeOrgId);
  return useQuery({
    queryKey: qk.portability.destinations(org, user, query),
    queryFn: () => listImportDestinations(query),
    enabled,
  });
}

export function useDraftRestore(kind: DraftKind, sourceId: string) {
  const client = useQueryClient();
  const review = useMutation({
    mutationFn: (id: string) => reviewImportedDraft(kind, sourceId, id),
    gcTime: 0,
  });
  const restore = useMutation({
    mutationFn: replaceDraft,
    retry: false,
    gcTime: 0,
    onSettled: () => review.reset(),
    onSuccess: () =>
      client.invalidateQueries({
        queryKey: kind === "workflow" ? qk.workflows.all() : qk.agents.all(),
      }),
  });
  return { review, restore };
}
