"use client";

import { useEffect } from "react";
import {
  keepPreviousData,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { useTenantId } from "@/hooks/use-organizations";
import { removeFromDraft, type BoundResource } from "@/lib/agent-unbind";
import {
  getHousekeepingItem,
  getMemberEstate,
  removeMember,
  getHousekeepingSummary,
  getHousekeepingWeekly,
  getResourceUsage,
  ANY_HISTORY,
  listHousekeepingHistory,
  type HousekeepingHistoryFilters,
  keepResource,
  listHousekeepingFindings,
  listKeeps,
  listMutes,
  listPlannedActions,
  listPlannedPauses,
  muteResource,
  revokeKeep,
  snoozeFinding,
  stillApplies,
  unmuteResource,
  unsnoozeFinding,
  windDownMember,
  type HousekeepingFinding,
  type HousekeepingKeepCreate,
  type HousekeepingMute,
  type HousekeepingResourceType,
  type PlannedPause,
  type SnoozeDuration,
  type WindDownItem,
} from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

interface UseHousekeepingFindingsResult {
  findings: HousekeepingFinding[];
  /** The open suggestion about one resource, if any. */
  findingFor: (
    resourceType: HousekeepingResourceType,
    resourceId: string,
  ) => HousekeepingFinding | undefined;
  isLoading: boolean;
  /** The first failed read; a view that lists only suggestions shows it. */
  error: Error | null;
  refetch: () => void;
}

/**
 * The open suggestions the caller may act on, for the given resource types.
 *
 * A suggestion the caller snoozed is left out: it is theirs to hide until it
 * comes back. A list the suggestions only decorate shows none on a failed read
 * and still works; a view of the suggestions themselves reads `error`.
 */
export function useHousekeepingFindings(
  resourceTypes: readonly HousekeepingResourceType[],
): UseHousekeepingFindingsResult {
  const orgId = useTenantId();
  const results = useQueries({
    queries: resourceTypes.map((resourceType) => ({
      queryKey: qk.housekeeping.findings(orgId, resourceType),
      queryFn: () => listHousekeepingFindings(resourceType),
      enabled: orgId !== null,
    })),
  });
  const findings = results
    .flatMap((result) => result.data ?? [])
    .filter((finding) => finding.snoozed_until === null);
  return {
    findings,
    findingFor: (resourceType, resourceId) =>
      findings.find(
        (finding) => finding.resource_type === resourceType && finding.resource_id === resourceId,
      ),
    isLoading: results.some((result) => result.isLoading),
    error: results.find((result) => result.error !== null)?.error ?? null,
    refetch: () => {
      for (const result of results) void result.refetch();
    },
  };
}

/**
 * What the caller hid from these types' suggestions: the suggestions they snoozed, with
 * the day each returns, and the resources they chose never to be reminded about.
 */
export function useHiddenByYou(resourceTypes: readonly HousekeepingResourceType[]): {
  snoozed: HousekeepingFinding[];
  muted: HousekeepingMute[];
  isLoading: boolean;
  error: Error | null;
  refetch: () => void;
} {
  const orgId = useTenantId();
  const findings = useQueries({
    queries: resourceTypes.map((resourceType) => ({
      queryKey: qk.housekeeping.findings(orgId, resourceType),
      queryFn: () => listHousekeepingFindings(resourceType),
      enabled: orgId !== null,
    })),
  });
  const mutes = useQueries({
    queries: resourceTypes.map((resourceType) => ({
      queryKey: qk.housekeeping.mutes(orgId, resourceType),
      queryFn: () => listMutes(resourceType),
      enabled: orgId !== null,
    })),
  });
  const results = [...findings, ...mutes];
  return {
    snoozed: findings
      .flatMap((result) => result.data ?? [])
      .filter((finding) => finding.snoozed_until !== null),
    muted: mutes.flatMap((result) => result.data ?? []),
    isLoading: results.some((result) => result.isLoading),
    error: results.find((result) => result.error !== null)?.error ?? null,
    refetch: () => {
      for (const result of results) void result.refetch();
    },
  };
}

/** Every open suggestion the caller may act on, of every type, snoozed ones included. */
export function useAllFindings() {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.findings(orgId, "all"),
    queryFn: () => listHousekeepingFindings(),
    enabled: orgId !== null,
  });
}

/**
 * What the caller set aside across every type: the suggestions they snoozed, the
 * resources they chose never to be reminded about, and the keeps in effect on what
 * they may act on.
 */
export function useHiddenAndKept() {
  const orgId = useTenantId();
  const findings = useAllFindings();
  const mutes = useQuery({
    queryKey: qk.housekeeping.mutes(orgId, "all"),
    queryFn: () => listMutes(),
    enabled: orgId !== null,
  });
  const keeps = useQuery({
    queryKey: qk.housekeeping.keeps(orgId, "all"),
    queryFn: () => listKeeps(),
    enabled: orgId !== null,
  });
  const reads = [findings, mutes, keeps];
  return {
    snoozed: (findings.data ?? []).filter((finding) => finding.snoozed_until !== null),
    muted: mutes.data ?? [],
    kept: keeps.data ?? [],
    isLoading: reads.some((read) => read.isLoading),
    error: reads.find((read) => read.error !== null)?.error ?? null,
    refetch: () => {
      for (const read of reads) if (read.error !== null) void read.refetch();
    },
  };
}

/** How far ahead a planned pause or revocation counts as waiting on the person who may stop it. */
const DUE_SOON_MS = 7 * 24 * 60 * 60 * 1000;

/** The types a planned pause or key revocation can fall on. */
const DEADLINE_TYPES = ["routine", "knowledge_base", "api_key"] as const;

/**
 * The pauses and key revocations not made yet that fall due within a week, on the
 * caller's own suggestions as their To review lists show them: one they snoozed or
 * chose Never for is theirs no longer, so it does not wait on them.
 */
export function useDueSoon(enabled: boolean) {
  const orgId = useTenantId();
  const query = useQuery({
    queryKey: qk.housekeeping.planned(orgId, "due-soon"),
    queryFn: async () => {
      const horizon = Date.now() + DUE_SOON_MS;
      return (await listPlannedActions()).filter(
        (action) => action.done_at === null && new Date(action.due_at).getTime() <= horizon,
      );
    },
    enabled: enabled && orgId !== null,
  });
  const suggestions = useHousekeepingFindings(DEADLINE_TYPES);
  return {
    due: (query.data ?? []).filter(
      (action) => suggestions.findingFor(action.resource_type, action.resource_id) !== undefined,
    ),
    isLoading: query.isLoading || suggestions.isLoading,
    error: query.error ?? suggestions.error,
    refetch: () => {
      if (query.error !== null) void query.refetch();
      if (suggestions.error !== null) suggestions.refetch();
    },
  };
}

/**
 * Every pause and key revocation announced on what the caller may act on and not made
 * yet, soonest first, and those of them due within a week. The Housekeeping page's
 * Coming up tab and its count both read this one set, so an admin's includes what falls
 * on members' resources.
 */
export function useComingUp() {
  const orgId = useTenantId();
  const query = useQuery({
    queryKey: qk.housekeeping.planned(orgId, "all"),
    queryFn: async () => {
      const horizon = Date.now() + DUE_SOON_MS;
      const pending = (await listPlannedActions())
        .filter((action) => action.done_at === null)
        .sort((a, b) => a.due_at.localeCompare(b.due_at));
      return {
        pending,
        thisWeek: pending.filter((action) => new Date(action.due_at).getTime() <= horizon),
      };
    },
    enabled: orgId !== null,
  });
  return {
    pending: query.data?.pending ?? [],
    thisWeek: query.data?.thisWeek ?? [],
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}

/** A row of a list that housekeeping may suggest reviewing. */
export interface ReviewableRow {
  id: string;
  is_active: boolean;
  archived_at?: string | null;
}

/** The open suggestion about a row that still fits how the row stands now. */
export function useRowFindings(resourceTypes: readonly HousekeepingResourceType[]) {
  const { findingFor } = useHousekeepingFindings(resourceTypes);
  return (resourceType: HousekeepingResourceType, row: ReviewableRow) => {
    const finding = findingFor(resourceType, row.id);
    return finding &&
      stillApplies(finding, { active: row.is_active, archived: row.archived_at != null })
      ? finding
      : undefined;
  };
}

/**
 * The pause the housekeeping policy announced or made for each resource of a type.
 *
 * One per resource: pending while `done_at` is null, then in effect. A resume is
 * noticed the next night, so a row shows a pause made only while it is still paused.
 */
export function usePlannedPauses(resourceType: PlannedPause["resource_type"]) {
  const orgId = useTenantId();
  const { data } = useQuery({
    queryKey: qk.housekeeping.planned(orgId, resourceType),
    queryFn: () => listPlannedPauses(resourceType),
    enabled: orgId !== null,
  });
  return (resourceId: string) => data?.find((pause) => pause.resource_id === resourceId);
}

/** The keep in effect on each resource of a type, for the row that shows it. */
export function useRowKeeps(resourceType: HousekeepingResourceType) {
  const orgId = useTenantId();
  const { data } = useQuery({
    queryKey: qk.housekeeping.keeps(orgId, resourceType),
    queryFn: () => listKeeps(resourceType),
    enabled: orgId !== null,
  });
  return (resourceId: string) => data?.find((keep) => keep.resource_id === resourceId);
}

export function useHousekeepingSummary() {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.summary(orgId),
    queryFn: getHousekeepingSummary,
    enabled: orgId !== null,
  });
}

export function useHousekeepingWeekly() {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.weekly(orgId),
    queryFn: getHousekeepingWeekly,
    enabled: orgId !== null,
  });
}

export function useResourceUsage(
  resourceType: HousekeepingResourceType,
  resourceId: string,
  { enabled = true }: { enabled?: boolean } = {},
) {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.usage(orgId, resourceType, resourceId),
    queryFn: () => getResourceUsage(resourceType, resourceId),
    enabled: enabled && orgId !== null,
  });
}

/** Keep, snooze, mute and their undoing: each refreshes every housekeeping read of the organization. */
export function useHousekeepingDecisions() {
  const orgId = useTenantId();
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: qk.housekeeping.all(orgId) });
  const keep = useMutation({
    mutationFn: (keep: HousekeepingKeepCreate) => keepResource(keep),
    onSuccess: refresh,
  });
  const revoke = useMutation({ mutationFn: revokeKeep, onSuccess: refresh });
  const snooze = useMutation({
    mutationFn: ({ findingId, duration }: { findingId: string; duration: SnoozeDuration }) =>
      snoozeFinding(findingId, duration),
    onSuccess: refresh,
  });
  const unsnooze = useMutation({ mutationFn: unsnoozeFinding, onSuccess: refresh });
  const mute = useMutation({
    mutationFn: ({ resourceType, resourceId }: ResourceRef) =>
      muteResource(resourceType, resourceId),
    onSuccess: refresh,
  });
  const unmute = useMutation({
    mutationFn: ({ resourceType, resourceId }: ResourceRef) =>
      unmuteResource(resourceType, resourceId),
    onSuccess: refresh,
  });
  return { keep, revoke, snooze, unsnooze, mute, unmute };
}

interface ResourceRef {
  resourceType: HousekeepingResourceType;
  resourceId: string;
}

/** Take an archived resource out of an agent's draft, from a suggestion that names it. */
export function useRemoveFromDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ agentId, resource }: { agentId: string; resource: BoundResource }) =>
      removeFromDraft(agentId, resource),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: qk.agents.all() }),
  });
}

/** How many history entries one page holds, wherever the history is listed. */
export const HISTORY_PAGE_SIZE = 20;

/** How far back the caller's own history keeps their Me tab's Housekeeping card in view. */
const RECENT_HISTORY_MS = 7 * 24 * 60 * 60 * 1000;

/**
 * Whether anything happened about the caller's own resources in the last week - a key
 * revoked, a pause called off - which they may want to read after the suggestions are
 * gone. Reads the first page of their history, shared with the list that shows it.
 */
export function useRecentOwnHistory(enabled: boolean) {
  const orgId = useTenantId();
  const query = useQuery({
    queryKey: qk.housekeeping.history(orgId, 0, true, null, null),
    queryFn: () => listHousekeepingHistory(0, HISTORY_PAGE_SIZE, true, ANY_HISTORY),
    enabled: enabled && orgId !== null,
    select: (page) => {
      const since = Date.now() - RECENT_HISTORY_MS;
      return page.items.some((item) => new Date(item.at).getTime() >= since);
    },
  });
  return { recent: query.data === true, isLoading: query.isLoading };
}

/**
 * One page of the organization's housekeeping history, as far as the caller may read it,
 * or only their own part of it with `own`.
 */
export function useHousekeepingHistory(
  page: number,
  pageSize: number,
  own: boolean,
  filters: HousekeepingHistoryFilters,
) {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.history(
      orgId,
      page,
      own,
      filters.actor,
      filters.type,
      filters.type === null ? null : filters.resource,
    ),
    queryFn: () => listHousekeepingHistory(page * pageSize, pageSize, own, filters),
    enabled: orgId !== null,
    placeholderData: (previous) => previous,
  });
}

/**
 * One resource as the Housekeeping detail panel shows it. A step to the next card holds
 * the one on screen until the next arrives, so the panel never drops to a placeholder.
 */
export function useHousekeepingItem(
  resourceType: HousekeepingResourceType | null,
  resourceId: string | null,
) {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.item(orgId, resourceType ?? "", resourceId ?? ""),
    queryFn: () => getHousekeepingItem(resourceType!, resourceId!),
    enabled: orgId !== null && resourceType !== null && resourceId !== null,
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/** Warm the panel's neighbours, named `<type>:<id>`, so a step to either is a cache hit. */
export function usePrefetchHousekeepingItems(refs: readonly (string | null)[]) {
  const orgId = useTenantId();
  const queryClient = useQueryClient();
  const key = refs.filter((ref): ref is string => ref !== null).join(",");
  useEffect(() => {
    if (orgId === null) return;
    for (const ref of key === "" ? [] : key.split(",")) {
      const [resourceType, resourceId] = ref.split(":") as [HousekeepingResourceType, string];
      void queryClient.prefetchQuery({
        queryKey: qk.housekeeping.item(orgId, resourceType, resourceId),
        queryFn: () => getHousekeepingItem(resourceType, resourceId),
      });
    }
  }, [orgId, key, queryClient]);
}

/** What an inactive member owns, for their review; only those who may review them get it. */
export function useMemberEstate(membershipId: string) {
  const orgId = useTenantId();
  return useQuery({
    queryKey: qk.housekeeping.estate(orgId, membershipId),
    queryFn: () => getMemberEstate(membershipId),
    enabled: orgId !== null,
  });
}

/**
 * Wind an inactive member's items down, or bring them back. Every list the items appear on
 * may change, so every read is refreshed.
 */
export function useWindDown(membershipId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (items: WindDownItem[]) => windDownMember(membershipId, items),
    onSuccess: () => queryClient.invalidateQueries(),
  });
}

/** Remove a reviewed inactive member; the members list and every housekeeping read change. */
export function useRemoveMember(membershipId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => removeMember(membershipId),
    onSuccess: () => queryClient.invalidateQueries(),
  });
}
