"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useIsFetching, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { useAuthStore, useOrgStore } from "@/stores";
import { useTenantId } from "./use-organizations";
import { useMounted } from "./use-mounted";
import { useShell } from "./use-shell";
import { getErrorMessage } from "@/lib/api-error";
import { saveOnboarding } from "@/lib/onboarding-api";
import { qk } from "@/lib/query-keys";
import {
  dismissDesktopPromotion,
  readSidebarPromotions,
  type PromotionClient,
  type SidebarPromotionsRead,
} from "@/lib/sidebar-promotions-api";

interface Owner {
  owner: string | null;
  actor: string | null;
  organization: string | null;
  client: PromotionClient | null;
  scope: string;
}

/** Optional notices wait for the document and initial page reads; cached background reads do not block. */
export function useSidebarPromotions() {
  const errors = useTranslations("errors");
  const actor = useAuthStore((state) => state.user?.id ?? null);
  const owner = useAuthStore((state) => state.sessionOwnerId ?? state.user?.id ?? null);
  const authLoading = useAuthStore((state) => state.isLoading);
  const organization = useTenantId();
  const mounted = useMounted();
  const shell = useShell();
  const client: PromotionClient | null = !mounted
    ? null
    : shell
      ? "native"
      : /Android|iPhone|iPad|iPod/.test(navigator.userAgent) ||
          (navigator.userAgent.includes("Mac") && navigator.maxTouchPoints > 1)
        ? "mobile-browser"
        : "desktop-browser";
  const key = qk.sidebarPromotions.scope(owner, actor, organization, client);
  const scope = JSON.stringify(key);
  const currentScope = useRef<string | null>(scope);
  useLayoutEffect(() => {
    currentScope.current = scope;
    return () => {
      currentScope.current = null;
    };
  }, [scope]);
  const initialReads = useIsFetching({
    predicate: (query) =>
      query.queryKey[0] !== "sidebar-promotions" && query.state.data === undefined,
  });
  const [gate, setGate] = useState({ scope, ready: false });
  if (gate.scope !== scope) setGate({ scope, ready: false });
  useEffect(() => {
    if (!actor || authLoading || client === null || initialReads > 0 || gate.ready) return;
    const controller = new AbortController();
    let timer: number | undefined;
    const ready = () => {
      if (!controller.signal.aborted) setGate({ scope, ready: true });
    };
    const defer = () => {
      if ("scheduler" in window && typeof window.scheduler?.postTask === "function") {
        void window.scheduler
          .postTask(ready, { priority: "background", signal: controller.signal })
          .catch(() => {
            if (!controller.signal.aborted) timer = window.setTimeout(ready, 0);
          });
      } else timer = window.setTimeout(ready, 0);
    };
    if (document.readyState === "complete") defer();
    else window.addEventListener("load", defer, { once: true });
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.removeEventListener("load", defer);
    };
  }, [actor, authLoading, client, initialReads, gate.ready, scope]);

  const clientCache = useQueryClient();
  const active = (address: Owner): boolean => {
    const auth = useAuthStore.getState();
    return (
      currentScope.current === address.scope &&
      (auth.sessionOwnerId ?? auth.user?.id ?? null) === address.owner &&
      (auth.user?.id ?? null) === address.actor &&
      (useOrgStore.getState().activeOrgId === null ||
        useOrgStore.getState().activeOrgId === address.organization)
    );
  };
  const address: Owner = { owner, actor, organization, client, scope };
  const checked = (data: SidebarPromotionsRead, address: Owner): SidebarPromotionsRead => {
    if (data.user_id !== address.actor || data.organization_id !== address.organization)
      throw new Error(errors("sessionExpired"));
    return data;
  };
  const query = useQuery({
    queryKey: key,
    enabled: !!actor && client !== null && !authLoading && gate.scope === scope && gate.ready,
    queryFn: async ({ signal }) => {
      if (!active(address) || !address.client) throw new Error(errors("sessionExpired"));
      return checked(
        await readSidebarPromotions(address.organization, address.client, signal),
        address,
      );
    },
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: true,
  });
  const data =
    query.error || query.data?.user_id !== actor || query.data.organization_id !== organization
      ? undefined
      : query.data;
  const { refetch } = query;
  useEffect(() => {
    if (!data?.refresh_at || !gate.ready) return;
    const remaining = Date.parse(data.refresh_at) - Date.parse(data.server_time);
    const timer = window.setTimeout(
      () => void refetch(),
      Math.min(86_400_000, Math.max(60_000, remaining)),
    );
    return () => window.clearTimeout(timer);
  }, [data, refetch, gate.ready]);
  const desktop = useMutation({
    scope: { id: `desktop-promotion:${owner}:${actor}` },
    onMutate: async (address: Owner) => {
      await clientCache.cancelQueries({
        queryKey: qk.sidebarPromotions.actor(address.owner, address.actor),
      });
    },
    mutationFn: async (address: Owner) => {
      if (!active(address) || !address.client) throw new Error(errors("sessionExpired"));
      return checked(await dismissDesktopPromotion(address.organization, address.client), address);
    },
    onSuccess: async (saved, address) => {
      // A focus refetch may have started while the dismissal was being saved.
      await clientCache.cancelQueries({
        queryKey: qk.sidebarPromotions.actor(address.owner, address.actor),
      });
      clientCache.setQueryData(
        qk.sidebarPromotions.scope(
          address.owner,
          address.actor,
          address.organization,
          address.client,
        ),
        saved,
      );
      await clientCache.resetQueries({
        queryKey: qk.sidebarPromotions.actor(address.owner, address.actor),
        predicate: (query) => JSON.stringify(query.queryKey) !== address.scope,
      });
      await clientCache.invalidateQueries({
        queryKey: qk.sidebarPromotions.actor(address.owner, address.actor),
      });
    },
    onError: (error, address) => {
      if (active(address)) toast.error(getErrorMessage(error, errors));
    },
  });
  const onboarding = useMutation({
    mutationFn: async (address: Owner) => {
      if (!active(address) || !address.organization) throw new Error(errors("sessionExpired"));
      return saveOnboarding({ dismissed: true }, address.organization);
    },
    onSuccess: async (saved, address) => {
      clientCache.setQueryData(
        qk.onboarding.state(address.actor ?? "", address.organization ?? ""),
        saved,
      );
      await clientCache.invalidateQueries({
        queryKey: qk.sidebarPromotions.actor(address.owner, address.actor),
      });
    },
  });
  return {
    data: gate.scope === scope && gate.ready && query.isFetchedAfterMount ? data : undefined,
    error: query.error,
    dismissDesktop: () => desktop.mutate(address),
    dismissOnboarding: () => onboarding.mutate(address),
    dismissingDesktop: desktop.isPending && desktop.variables.scope === scope,
    dismissingOnboarding: onboarding.isPending && onboarding.variables.scope === scope,
    onboardingError: onboarding.isError && onboarding.variables.scope === scope,
  };
}
