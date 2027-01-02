"use client";

import type { CurrencyAmount } from "@/lib/money";

import { useCallback, useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { invalidateSpeechSettings } from "@/lib/dictation-api";
import { asQueryData, keepOrganizations, readThrough } from "@/lib/offline/device-cache";
import { roomPolicyQueries } from "@/lib/live-updates";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type {
  AttachmentReaderKind,
  Organization,
  OrganizationList,
  CreateOrganizationInput,
  ProactivityChanges,
  VoiceSettingsUpdate,
  TextToSpeechSettingsUpdate,
  WelcomeDmChanges,
} from "@/types";

/**
 * Every organization the caller belongs to.
 *
 * Split out because it is the one request that survives a broken selection:
 * `/orgs` is keyed on the caller, not on the `X-Organization-Id` header, so it
 * still answers when the active organization is one the server refuses. That
 * makes it the only sound basis for recovering from one - see
 * `use-active-organization.ts`.
 *
 * React Query owns the list: cached across navigations, deduped, no refetch
 * storms. Mutations patch the cache directly so the UI stays instant.
 */
export function useOrganizationList(enabled = true) {
  return useQuery({
    queryKey: qk.organizations.list(),
    queryFn: async (context) =>
      (
        await readThrough(
          "organizations",
          async () => {
            const list = await apiClient.get<OrganizationList>("/orgs");
            context.signal.throwIfAborted();
            return list;
          },
          { showFirst: asQueryData(context, (copy) => copy.items) },
        )
      ).items,
    enabled,
    networkMode: "offlineFirst",
  });
}

/**
 * The organization every request is actually made as.
 *
 * Not the same thing as the selection. `activeOrgId` is null until the list
 * loads and the default is picked, and a request sent meanwhile carries no
 * `X-Organization-Id` - which the backend reads as its fallback organization
 * (`serverFallbackOrg`), not as no organization at all. Anything comparing "has the
 * tenant changed?" has to compare this, or it reads a page finishing its first
 * render as somebody switching organizations.
 *
 * Still null while nothing can answer the question: no selection, and no list
 * to resolve the fallback from. A caller deciding whether to throw
 * work away should treat that as "cannot tell yet" and do nothing.
 */
export function useTenantId(): string | null {
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { data: orgs } = useOrganizationList();
  return activeOrgId ?? (orgs ? serverFallbackOrg(orgs)?.id : null) ?? null;
}

/** Whether the active organization's Rooms are available. */
export function useRoomsEnabled(): boolean {
  const selected = useOrgStore((state) => state.activeOrgId);
  // The dashboard's active organization guard owns the fetch.
  const { data: orgs } = useOrganizationList(false);
  const org = selected ? orgs?.find((item) => item.id === selected) : serverFallbackOrg(orgs ?? []);
  return org?.rooms_enabled !== false;
}

/**
 * Where the backend acts for a request that names no organization: the default
 * organization, then the personal one, then the only one. `null` when that leaves
 * a choice, which the backend refuses rather than guesses (#2156). Mirrors
 * `OrganizationService.fallback_for`.
 */
export function serverFallbackOrg(orgs: readonly Organization[]): Organization | null {
  return (
    orgs.find((o) => o.is_default) ??
    orgs.find((o) => o.is_personal) ??
    (orgs.length === 1 ? (orgs[0] ?? null) : null)
  );
}

/**
 * "Is the tenant I started in still the current one?", for code after an await.
 *
 * Every hook that writes state or the query cache after a request needs this,
 * and each one was reading `activeOrgId` straight from the store - which is
 * null on a freshly loaded page and so reported a change that had not happened.
 * The ref is what makes the current value readable outside render; it is
 * written from an effect, because the compiler rules forbid writing a ref
 * during one.
 */
export function useTenantGuard(): (startedIn: string | null) => boolean {
  const tenant = useTenantId();
  const current = useRef(tenant);
  useEffect(() => {
    current.current = tenant;
  });
  return useCallback((startedIn: string | null) => current.current === startedIn, []);
}

/**
 * The organization to select out of `orgs`: the deployment's default one, then
 * the caller's personal one, or failing that whichever comes first (#2156).
 * `null` when there is nothing to pick, which leaves the header off and lets the
 * server fall back for us.
 *
 * `refusedIds` are skipped. Selecting one back would undo a recovery that has
 * just moved off it, and the two would trade the selection indefinitely.
 */
export function preferredOrg(
  orgs: readonly Organization[],
  refusedIds: readonly string[] = [],
): Organization | null {
  const usable = orgs.filter((o) => !refusedIds.includes(o.id));
  return usable.find((o) => o.is_default) ?? usable.find((o) => o.is_personal) ?? usable[0] ?? null;
}

export function useOrganizations() {
  const queryClient = useQueryClient();
  // The three success toasts below were already in the catalog, read by nothing
  // (#425). The three failure toasts are not, and stay English until the copy no
  // catalog message covers is migrated - see the note on `MCP_STATE_LABEL`.
  const t = useTranslations("organizations");
  const tErrors = useTranslations("errors");
  const activeOrgId = useOrgStore((s) => s.activeOrgId);
  const setActiveOrgId = useOrgStore((s) => s.setActiveOrgId);
  const refusedOrgIds = useOrgStore((s) => s.refusedOrgIds);

  const { data: orgs = [] } = useOrganizationList();

  // Default the active org once the list loads and nothing is selected yet -
  // preserves the behavior that used to live inside fetchOrgs, and is also what
  // settles the selection after a refused organization has been cleared.
  useEffect(() => {
    if (activeOrgId) return;
    const personal = preferredOrg(orgs, refusedOrgIds);
    if (personal) setActiveOrgId(personal.id);
  }, [activeOrgId, orgs, refusedOrgIds, setActiveOrgId]);

  const activeOrg = orgs.find((o) => o.id === activeOrgId) ?? null;

  const writeCache = useCallback(
    (updater: (prev: Organization[]) => Organization[]) =>
      queryClient.setQueryData<Organization[]>(qk.organizations.list(), (prev = []) =>
        updater(prev),
      ),
    [queryClient],
  );

  // Kept for API compatibility: the list auto-fetches on mount; this forces a
  // background refresh. The `force` arg is accepted for call-site compatibility
  // but invalidation always refetches.
  const fetchOrgs = useCallback(
    async (_force = false) => {
      await queryClient.invalidateQueries({ queryKey: qk.organizations.list() });
    },
    [queryClient],
  );

  /**
   * Create an organization, and let the caller decide how a refusal is shown.
   *
   * This used to swallow the error and toast "Failed to create organization",
   * which discarded the server's account of what was wrong - a name that is
   * too short, a slug already in use - and left nothing to put beside a field.
   * `announce: false` leaves the success toast to a caller that says so itself,
   * as the setup conversation does in its next turn.
   */
  const createOrg = useCallback(
    async (
      input: CreateOrganizationInput,
      { announce = true }: { announce?: boolean } = {},
    ): Promise<Organization> => {
      const org = await apiClient.post<Organization>("/orgs", input);
      writeCache((prev) => [...prev, org]);
      // The deployment default-workspace picker may already be open in onboarding.
      void queryClient.invalidateQueries({ queryKey: qk.admin.organizations({}) });
      if (announce) toast.success(t("created"));
      return org;
    },
    [writeCache, t, queryClient],
  );

  const patchOrg = useCallback(
    async (
      id: string,
      patch: Partial<Pick<Organization, "name" | "avatar_url" | "avatar_color">>,
      /** Quiet where the field itself says it was saved. */
      { quiet = false }: { quiet?: boolean } = {},
    ) => {
      try {
        const updated = await apiClient.patch<Organization>(`/orgs/${id}`, patch);
        writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
        if (!quiet) toast.success(t("updated"));
        return updated;
      } catch {
        toast.error(t("failedUpdate"));
        return null;
      }
    },
    [writeCache, t],
  );

  /**
   * Set the organization's monthly spending ceiling, or lift it with `null`.
   *
   * Separate from `patchOrg`, and for the same reason `createOrg` is: this one
   * can be refused with something a person can act on - a limit below what the
   * month has already spent, a role that may not change settings - and
   * `patchOrg` turns every refusal into "Failed to update organization".
   *
   * The field is always sent, including as `null`. Omitting it is how every
   * other update leaves the cap alone, so an omitted field cannot also mean
   * "remove the limit".
   */
  const setMonthlyBudget = useCallback(
    async (
      id: string,
      limitUsd: string | number | null,
      monetaryInputs?: Record<string, CurrencyAmount>,
    ): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        monthly_budget_usd: limitUsd,
        ...(monetaryInputs ? { monetary_inputs: monetaryInputs } : {}),
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  // The platform's own initiative (#2301): whether, on which model, how much and
  // when - and, apart, whether new members are greeted in the chat apps.
  const setProactivity = useCallback(
    async (id: string, changes: ProactivityChanges): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, changes);
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setWelcomeDm = useCallback(
    async (id: string, changes: WelcomeDmChanges): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, changes);
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setChatApprovalWaiver = useCallback(
    async (id: string, allowed: boolean): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        chat_may_waive_approvals: allowed,
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setMaxAgentsPerChat = useCallback(
    async (id: string, limit: number): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        max_agents_per_chat: limit,
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setAttachmentReader = useCallback(
    async (
      id: string,
      reader: AttachmentReaderKind,
      connectionId: string | null,
    ): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        attachment_reader: reader,
        ...(reader === "connection" ? { attachment_reader_connection_id: connectionId } : {}),
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setRoutinesMayTrustAgent = useCallback(
    async (id: string, allowed: boolean): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        routines_may_trust_agent: allowed,
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setMembersApproveOwnAccounts = useCallback(
    async (id: string, allowed: boolean): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        members_approve_own_accounts: allowed,
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setPublicAttribution = useCallback(
    async (id: string, enabled: boolean): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        public_agenticos_attribution: enabled,
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setMfaPolicy = useCallback(
    async (id: string, required: boolean) => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, { require_mfa: required });
      writeCache((prev) => prev.map((org) => (org.id === id ? updated : org)));
      return updated;
    },
    [writeCache],
  );

  const setPublicLiveData = useCallback(
    async (id: string, allowed: boolean): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        public_live_data: allowed,
      });
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      return updated;
    },
    [writeCache],
  );

  const setRoomsEnabled = useCallback(
    async (id: string, enabled: boolean): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, {
        rooms_enabled: enabled,
      });
      await queryClient.cancelQueries({ queryKey: qk.organizations.list() });
      const items = writeCache((prev) =>
        prev.some((org) => org.id === id)
          ? prev.map((org) => (org.id === id ? updated : org))
          : [...prev, updated],
      );
      if (items) await keepOrganizations({ items, total: items.length });
      await Promise.all(
        roomPolicyQueries().map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      );
      return updated;
    },
    [writeCache, queryClient],
  );

  // Five fields in one request, because the server validates them together: a
  // provider without its model, or `server` without either, is refused whole.
  const setVoiceSettings = useCallback(
    async (
      id: string,
      settings: VoiceSettingsUpdate | TextToSpeechSettingsUpdate,
    ): Promise<Organization> => {
      const updated = await apiClient.patch<Organization>(`/orgs/${id}`, settings);
      writeCache((prev) => prev.map((o) => (o.id === id ? updated : o)));
      // Every agent's dictation readiness inherits from these settings.
      await invalidateSpeechSettings(queryClient);
      return updated;
    },
    [writeCache, queryClient],
  );

  const uploadAvatar = useCallback(
    async (id: string, file: File): Promise<void> => {
      await apiClient.upload<unknown>(`/orgs/${id}/avatar`, file);
      await fetchOrgs(true);
    },
    [fetchOrgs],
  );

  const deleteOrg = useCallback(
    async (id: string): Promise<boolean> => {
      try {
        await apiClient.delete(`/orgs/${id}`);
        writeCache((prev) => prev.filter((o) => o.id !== id));
        // Mirror the old store behavior: clear the active selection if it was
        // the org we just removed.
        if (useOrgStore.getState().activeOrgId === id) {
          setActiveOrgId(null);
        }
        toast.success(t("deleted"));
        return true;
      } catch (error) {
        toast.error(
          error instanceof ApiError && error.status === 409
            ? getErrorMessage(error, tErrors)
            : t("failedDelete"),
        );
        return false;
      }
    },
    [writeCache, setActiveOrgId, t, tErrors],
  );

  // A change not yet saved belongs to the organization being left, so it is asked about first.
  const switchOrg = useCallback(
    (id: string) => {
      useUnsavedChangesStore.getState().leave(() => setActiveOrgId(id));
    },
    [setActiveOrgId],
  );

  return {
    orgs,
    activeOrgId,
    activeOrg,
    fetchOrgs,
    createOrg,
    uploadAvatar,
    patchOrg,
    setMonthlyBudget,
    setProactivity,
    setWelcomeDm,
    setChatApprovalWaiver,
    setMaxAgentsPerChat,
    setAttachmentReader,
    setRoutinesMayTrustAgent,
    setMembersApproveOwnAccounts,
    setPublicAttribution,
    setPublicLiveData,
    setRoomsEnabled,
    setMfaPolicy,
    setVoiceSettings,
    deleteOrg,
    switchOrg,
  };
}
