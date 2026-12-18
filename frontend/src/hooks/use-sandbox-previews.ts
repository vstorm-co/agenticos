"use client";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useCallback } from "react";
import { qk } from "@/lib/query-keys";
import { listPreviews, closePreview, previewEntry } from "@/lib/sandbox-previews-api";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";

export function useSandboxPreviews(
  conversation: string,
  base: string,
  selected: string | null,
  shown: boolean,
) {
  const actor = useAuthStore((s) => s.user?.id ?? null);
  const owner = useAuthStore((s) => s.sessionOwnerId);
  const org = useOrgStore((s) => s.activeOrgId);
  const key = qk.sandboxPreviews(conversation, org, actor, owner);
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => listPreviews(conversation, signal),
    enabled: !!conversation,
    retry: false,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchInterval: ({ state }) =>
      shown &&
      state.status === "success" &&
      state.data?.items.some((item) => item.id === selected && item.state === "starting")
        ? 5000
        : false,
  });
  const entry = useCallback(
    (id: string) => previewEntry(conversation, id, base),
    [conversation, base],
  );
  const close = useMutation({ mutationFn: (id: string) => closePreview(conversation, id) });
  return { query, entry, close, scope: JSON.stringify(key) };
}
