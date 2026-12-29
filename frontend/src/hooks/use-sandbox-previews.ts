"use client";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useCallback, useEffect } from "react";
import { ApiError } from "@/lib/api-client";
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
    retry: (count, error) =>
      count < 1 &&
      (error instanceof TypeError || (error instanceof ApiError && error.status >= 500)),
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchInterval: ({ state }) => {
      if (!shown || state.status !== "success") return false;
      const current = state.data?.items.find((item) => item.id === selected);
      if (current?.state === "starting") return 5000;
      // A server that stopped listening comes back when it is restarted on its port.
      if (current?.state === "error") return 15000;
      return current?.state === "ready" ? 30000 : false;
    },
  });
  const { refetch } = query;
  const current = shown && query.isSuccess && query.data.items.find((item) => item.id === selected);
  const expiresAt =
    current && (current.state === "ready" || current.state === "starting")
      ? current.expires_at
      : null;
  useEffect(() => {
    if (!expiresAt) return;
    const deadline = Date.parse(expiresAt);
    let timer: ReturnType<typeof setTimeout>;
    function schedule() {
      const remaining = deadline - Date.now();
      // Browser timers use a signed 32-bit delay. Recheck long lifetimes in chunks.
      if (remaining > 0) timer = setTimeout(schedule, Math.min(remaining, 2_147_483_647));
      else void refetch({ cancelRefetch: false });
    }
    schedule();
    return () => clearTimeout(timer);
  }, [expiresAt, refetch]);
  const entry = useCallback(
    (id: string) => previewEntry(conversation, id, base),
    [conversation, base],
  );
  const close = useMutation({ mutationFn: (id: string) => closePreview(conversation, id) });
  return { query, entry, close, scope: JSON.stringify(key) };
}
