"use client";

import { useCallback, useMemo } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { toastDone } from "@/lib/toast";
import { agentListParams, canonicalFacet } from "@/lib/agent-facets";
import { hasResource, withResource, type AgentResourceRef } from "@/lib/agent-spec";
import { apiClient } from "@/lib/api-client";
import { ApiError, fieldProblems, getErrorMessage, problemList } from "@/lib/api-error";
import type { FieldProblem } from "@/lib/api-error";
import { invalidateSpeechSettings } from "@/lib/dictation-api";
import { readThrough } from "@/lib/offline/device-cache";
import { qk } from "@/lib/query-keys";
import { specFixes, type SpecFix } from "@/lib/spec-fixes";
import { useOnboardingStore } from "@/stores/onboarding-store";
import { useCapabilityGuide } from "./use-capability-guide";
import type { Visibility } from "@/types/sharing";
import type {
  Agent,
  AgentCallerList,
  AgentCeiling,
  AgentDetail,
  AgentDraftDiscard,
  AgentDraftUpdate,
  AgentList,
  AgentPublished,
  AgentSpec,
  AgentVersion,
  AgentVersionDetail,
  AgentVersionList,
  CapabilityCatalog,
  DelegationTree,
  SpecialistSpec,
  SystemAgentKind,
  SystemPromptVariable,
} from "@/types/agents";

/** What promoting a specialist sends: the specialist whole, plus the model a null
 * `model_profile_id` falls back to - the parent's, since a standalone agent has no
 * parent. Mirrors the backend `SpecialistPromote`. */
export interface PromoteSpecialist {
  specialist: SpecialistSpec;
  fallbackModelProfileId: string | null;
}

/** What publishing sends: an optional note, and the callers to move onto the new version. */
export interface PublishRequest {
  note?: string | null;
  updateCallers?: string[];
}

/**
 * The organization's judges - the default eval judge and each dataset's own - which
 * every other agent list leaves out. Kept here for run attribution and historical scores.
 */
export function useJudges({ enabled = true } = {}) {
  return useAgentsOfKind("judge", { enabled });
}

/** The organization's system agents of one kind, which every other agent list leaves out. */
export function useAgentsOfKind(kind: SystemAgentKind, { enabled = true } = {}) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.agents.ofKind(kind),
    queryFn: () => apiClient.get<AgentList>("/agents", { params: { kind, limit: "100" } }),
    enabled,
  });
  return { agents: data?.items ?? [], total: data?.total ?? 0, isLoading, error };
}

/**
 * The agent registry.
 *
 * Mutations invalidate rather than patch the cache. An agent's status and
 * version pointer change as a side effect of publishing, and guessing what the
 * server did is how a Builder starts showing a draft as published.
 */
/**
 * Every agent the list names, not its first page.
 *
 * The route pages at 50 by default and 100 at most, and what reads this - the
 * chat's agent picker, a project's default agent, the run filters - is a picker
 * that silently lacked whoever came after the first page. The first request is
 * the one it always was; the rest are asked for only when the total says so.
 */
async function everyAgent(params: ReturnType<typeof agentListParams>): Promise<AgentList> {
  const first = await apiClient.get<AgentList>("/agents", params ? { params } : undefined);
  const base: [string, string][] =
    params === undefined ? [] : Array.isArray(params) ? params : Object.entries(params);
  const items = [...first.items];
  while (items.length < first.total) {
    const page = await apiClient.get<AgentList>("/agents", {
      params: [...base, ["skip", String(items.length)], ["limit", "100"]],
    });
    if (page.items.length === 0) break;
    items.push(...page.items);
  }
  return { ...first, items };
}

/** The ceiling has its own route, so paging through the list never recounts it. */
function fetchAgentCeiling(): Promise<AgentCeiling> {
  return apiClient.get<AgentCeiling>("/agents/ceiling");
}

/**
 * The organization's agent limit and whether it is reached, or null until read.
 *
 * `known` is false until the server has answered: an unknown ceiling is not
 * "below the limit", so a create control waits for it. A failed read counts as
 * known - the server still refuses past the limit - and so does a disabled one:
 * the route needs `agents:edit`, so a caller without it is never asked and has
 * no create to wait on. Kept fresher than the list, because another member's
 * archive or an administrator's new limit reaches this caller through no event
 * of theirs.
 */
export function useAgentCeiling({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isSuccess, isError } = useQuery({
    queryKey: qk.agents.ceiling(),
    queryFn: fetchAgentCeiling,
    staleTime: 30_000,
    refetchOnWindowFocus: true,
    enabled,
  });
  // A failed refresh retains cached data, but an old refusal must not disable
  // creation indefinitely. The server still enforces the actual ceiling.
  return { ceiling: isError ? null : (data ?? null), known: !enabled || isSuccess || isError };
}

export function useAgents({
  includeArchived = false,
  enabled = true,
  categories = [],
  tags = [],
  projectId = null,
}: {
  includeArchived?: boolean;
  enabled?: boolean;
  categories?: string[];
  tags?: string[];
  projectId?: string | null;
} = {}) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("agents");
  const queryClient = useQueryClient();

  // One canonicalization feeds both the key and the request, so a selection
  // keys the cache exactly as it is sent. `canonicalFacet` sorts a copy - the
  // arrays here are the caller's React state and must not be mutated.
  const facetCategories = canonicalFacet(categories);
  const facetTags = canonicalFacet(tags);

  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: projectId
      ? [...qk.agents.list(includeArchived, facetCategories, facetTags), { projectId }]
      : qk.agents.list(includeArchived, facetCategories, facetTags),
    queryFn: () => {
      const ask = () =>
        everyAgent(agentListParams(includeArchived, facetCategories, facetTags, projectId));
      // The unfiltered list - the chat's picker, an agent's name and face
      // beside its answers - is kept on the device in the apps (#2097).
      if (projectId || facetCategories.length > 0 || facetTags.length > 0) return ask();
      return readThrough(includeArchived ? "agents:all" : "agents:active", ask);
    },
    networkMode: "offlineFirst",
    // How a surface without agents:view stays out of the network log - the
    // run table's agent column and the filter bar both read this gated.
    enabled,
  });

  const invalidate = useCallback(
    () => queryClient.invalidateQueries({ queryKey: qk.agents.all() }),
    [queryClient],
  );
  // A refused create may be the limit the cached ceiling did not know about yet.
  const recount = useCallback(
    () => queryClient.invalidateQueries({ queryKey: qk.agents.ceiling() }),
    [queryClient],
  );

  // Alone among the mutations here, this one does not toast its failure. The
  // things that stop an agent being created - the handle is taken, the name is
  // too long - are things the reader can fix in the dialog they are looking at,
  // so the dialog decides what to do with them (see `submitFailure`). A toast
  // here would put the same message somewhere it cannot be acted on, and then
  // take it away again.
  const create = useMutation({
    mutationKey: qk.agents.create(),
    // Visibility is not part of the spec and never has been: a spec is what the
    // agent *is*, and who can find it is a fact about the row - the same reason
    // its avatar and its colour live beside the spec rather than in it.
    mutationFn: ({
      spec,
      visibility,
      group_ids,
      user_ids,
      categories,
      tags,
      from_starter,
    }: {
      spec: AgentSpec;
      visibility?: Visibility;
      group_ids?: string[];
      user_ids?: string[];
      categories?: string[];
      tags?: string[];
      projectId?: string | null;
      /** Fill what the spec leaves empty from the AgenticOS starter agent (#2301). */
      from_starter?: boolean;
    }) =>
      apiClient.post<Agent>("/agents", {
        spec,
        visibility,
        group_ids,
        user_ids,
        categories,
        tags,
        from_starter,
      }),
    onMutate: () => {
      const flow = useOnboardingStore.getState();
      // Choices are reset for each flow. Their identity keeps a late create
      // from attaching to a walk reopened while the request was in flight.
      return flow.isOpen && flow.flowId === "create-agent" && flow.index === 0
        ? flow.choices
        : null;
    },
    onSuccess: async (agent, _variables, guidedFlow) => {
      const flow = useOnboardingStore.getState();
      if (
        guidedFlow === flow.choices &&
        flow.isOpen &&
        flow.flowId === "create-agent" &&
        flow.index === 0 &&
        flow.flowAgentId === null
      ) {
        // Refreshing the ceiling may fill its last slot. Record our success
        // first so the coach does not mistake it for another person's create.
        flow.setFlowAgentId(agent.id);
      }
      await invalidate();
      toastDone(t("created", { name: agent.name }));
    },
    // Not awaited: the dialog shows the refusal now, not after the recount.
    onError: () => {
      void recount();
    },
  });

  /**
   * Copy an agent's draft into a new one.
   *
   * The name is the server's to derive - it owns the handle that has to be
   * unique - so cloning takes no input and never fails on a name the caller was
   * not offered a chance to choose.
   */
  const clone = useMutation({
    mutationFn: (id: string) => apiClient.post<Agent>(`/agents/${id}/clone`, {}),
    onSuccess: async (agent) => {
      await invalidate();
      toastDone(t("createdDraft", { name: agent.name }));
    },
    onError: (error) => {
      void recount();
      toast.error(getErrorMessage(error, tErrors));
    },
  });

  /**
   * Keep a specialist by making it a draft agent owned by whoever promoted it.
   *
   * The one honest exit for a specialist that earned its own version - a dynamic
   * one, which is persisted nowhere, or an inline one that should be its own agent.
   * It creates a draft and stops: no publish, no pinning it back onto a parent, no
   * removing the inline specialist it came from. The name can collide with an
   * existing handle, so the caller handles failure rather than the hook.
   */
  const promote = useMutation({
    mutationFn: ({ specialist, fallbackModelProfileId }: PromoteSpecialist) =>
      apiClient.post<Agent>("/agents/promote", {
        specialist,
        fallback_model_profile_id: fallbackModelProfileId,
      }),
    onSuccess: async () => {
      await invalidate();
    },
    // A promotion is a create, refused at the limit like any other.
    onError: () => {
      void recount();
    },
  });

  // Archiving and restoring an agent also archives, restores or switches off what
  // runs for it, so those lists are read again too.
  const refreshDependants = () =>
    Promise.all(
      [
        qk.triggers.all(),
        qk.watches.mine(),
        qk.evalSuites.all(),
        qk.exposures.all(),
        qk.embeds.all(),
        qk.housekeeping.everywhere(),
      ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
    );

  const archive = useMutation({
    mutationKey: qk.agents.archive(),
    mutationFn: (id: string) => apiClient.post<Agent>(`/agents/${id}/archive`, {}),
    onSuccess: async () => {
      await Promise.all([invalidate(), refreshDependants()]);
      toast.success(t("archived"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  const unarchive = useMutation({
    mutationFn: (id: string) => apiClient.post<Agent>(`/agents/${id}/unarchive`, {}),
    onSuccess: async (agent) => {
      await Promise.all([invalidate(), refreshDependants()]);
      toast.success(
        agent.status === "published"
          ? t("liveAgain", { name: agent.name })
          : t("backAsDraft", { name: agent.name }),
      );
    },
    onError: (error) => {
      void recount();
      toast.error(getErrorMessage(error, tErrors));
    },
  });

  const removed = {
    mutationKey: qk.agents.remove(),
    onSuccess: async () => {
      await Promise.all([
        invalidate(),
        queryClient.invalidateQueries({ queryKey: qk.eventSources.usage() }),
        queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() }),
      ]);
      toast.success(t("deleted"));
    },
    onError: (error: unknown) => toast.error(getErrorMessage(error, tErrors)),
  };

  const remove = useMutation({
    ...removed,
    mutationFn: (id: string) => apiClient.delete<void>(`/agents/${id}`),
  });

  // Refused by the server unless the agent is a never-published draft the caller created.
  const removeDraft = useMutation({
    ...removed,
    mutationFn: (id: string) =>
      apiClient.delete<void>(`/agents/${id}`, { params: { draft_only: "true" } }),
  });

  return {
    agents: data?.items ?? [],
    total: data?.total ?? 0,
    // The facet filter's choices - every label on an agent the caller may list,
    // unnarrowed by the filter itself.
    categoryOptions: data?.categories ?? [],
    tagOptions: data?.tags ?? [],
    isLoading,
    error,
    refetch,
    // Stale data is served while a refetch is in flight, so "this agent is not
    // in the list" can mean "not yet". Anything that would act on an absence
    // has to know the difference - see the chat's agent picker.
    isFetching,
    create,
    clone,
    promote,
    archive,
    unarchive,
    remove,
    removeDraft,
  };
}

/**
 * Why a spec cannot be published, in the two places the Builder shows it.
 *
 * `fields` is a subset of what `problems` says, not a second answer: every
 * problem that names an input also gets a line, because the page lists them all
 * above the form and only one of the Builder's forms is generated from a schema.
 */
export type SpecRefusal = {
  readonly problems: string[];
  readonly fields: FieldProblem[];
  /** The one-click fixes the server offered that this console can apply. */
  readonly fixes: SpecFix[];
};

/** One agent, with the spec currently being edited. */
export function useAgent(agentId: string | null) {
  const tErrors = useTranslations("errors");

  const queryClient = useQueryClient();
  const t = useTranslations("agents");

  const { data, isLoading, dataUpdatedAt, error, refetch } = useQuery({
    queryKey: qk.agents.detail(agentId ?? ""),
    queryFn: () => apiClient.get<AgentDetail>(`/agents/${agentId}`),
    enabled: !!agentId,
  });

  const invalidate = useCallback(
    () => queryClient.invalidateQueries({ queryKey: qk.agents.all() }),
    [queryClient],
  );

  // Publishing (and a rollback, which is a publish) repoints the default
  // environment server-side, and the environments cache is not under
  // `qk.agents` - without this the panel keeps naming the pin the publish
  // just moved, right after a dialog said it would move.
  // Dictation readiness too: it reads the published version's speech-to-text
  // override, which the publish may just have changed.
  const invalidateEnvironments = useCallback(
    (republished: string[] = []) =>
      Promise.all([
        ...[agentId ?? "", ...republished].map((id) =>
          queryClient.invalidateQueries({ queryKey: qk.environments.list(id) }),
        ),
        invalidateSpeechSettings(queryClient),
      ]),
    [queryClient, agentId],
  );

  const tDraft = useTranslations("pages.agents");

  const saveDraft = useMutation({
    mutationFn: (update: AgentDraftUpdate) =>
      apiClient.put<AgentDetail>(`/agents/${agentId}/draft`, update),
    onSuccess: invalidate,
    onError: (error) =>
      toast.error(
        error instanceof ApiError && error.details?.reason === "draft_changed"
          ? tDraft("draftChanged")
          : getErrorMessage(error, tErrors),
      ),
  });

  const discardDraft = useMutation({
    mutationFn: (request: AgentDraftDiscard) =>
      apiClient.post<AgentDetail>(`/agents/${agentId}/draft/discard`, request),
    onSuccess: async (saved) => {
      queryClient.setQueryData<AgentDetail>(
        qk.agents.detail(agentId ?? ""),
        (current) =>
          current && {
            ...current,
            name: saved.name,
            description: saved.description,
            draft_spec: saved.draft_spec,
            draft_revision: saved.draft_revision,
            updated_at: saved.updated_at,
          },
      );
      await invalidate();
      await queryClient.invalidateQueries({ queryKey: qk.authoring.all() });
      toast.success(tDraft("draftDiscarded"));
    },
    onError: async (error) => {
      const reason = error instanceof ApiError ? error.details?.reason : null;
      if (reason === "draft_changed") {
        toast.error(tDraft("draftChanged"));
      } else if (reason === "published_version_changed") {
        toast.error(tDraft("discardVersionChanged"));
        await invalidate();
      } else {
        toast.error(getErrorMessage(error, tErrors));
      }
    },
  });

  /**
   * Check the draft without publishing.
   *
   * Returns the problems rather than throwing: a rejected draft is a normal
   * state to be in while editing.
   *
   * Both halves of the refusal, because a capability's configuration is a
   * generated form and the rest of a spec is not. `problems` is the list the
   * page shows; `fields` is the subset that names an input, which the Builder
   * marks on the capability card that owns it - a `default_top_k` of 999 used
   * to arrive as one sentence about the capability, leaving the reader to find
   * which of its boxes was wrong (#882).
   */
  const validate = useCallback(async (): Promise<SpecRefusal> => {
    try {
      await apiClient.post<void>(`/agents/${agentId}/validate`, {});
      return { problems: [], fields: [], fixes: [] };
    } catch (error) {
      // This read used to be `error.details`, a property `ApiError` has never
      // had, so the list the backend goes out of its way to report in full was
      // always thrown away and replaced with one line. `problemList` reads the
      // envelope; the fallback is for the failures that are not a verdict on
      // the spec at all - a refused permission, a dropped connection.
      const problems = problemList(error);
      if (problems === null)
        return { problems: [getErrorMessage(error, tErrors)], fields: [], fixes: [] };
      return { problems, fields: fieldProblems(error), fixes: specFixes(error) };
    }
  }, [agentId, tErrors]);

  const publish = useMutation({
    mutationFn: ({ note = null, updateCallers = [] }: PublishRequest = {}) =>
      apiClient.post<AgentPublished>(`/agents/${agentId}/publish`, {
        note,
        ...(updateCallers.length > 0 && { update_callers: updateCallers }),
      }),
    onSuccess: async (version) => {
      const moved = version.callers_updated ?? [];
      await invalidate();
      await invalidateEnvironments(moved.map((caller) => caller.agent_id));
      // A publication ends the assistant's cycle: its suggestions were for the draft just frozen.
      await queryClient.invalidateQueries({ queryKey: qk.authoring.all() });
      // The server judged the agent's housekeeping suggestions again on the version it serves.
      await queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() });
      toastDone(
        moved.length > 0
          ? t("publishedVersionWithCallers", {
              version: version.version,
              callers: moved.map((caller) => caller.name).join(", "),
            })
          : t("publishedVersion", { version: version.version }),
      );
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  const rollback = useMutation({
    mutationFn: (versionId: string) =>
      apiClient.post<AgentVersion>(`/agents/${agentId}/rollback`, { version_id: versionId }),
    onSuccess: async (version) => {
      await invalidate();
      await invalidateEnvironments();
      await queryClient.invalidateQueries({ queryKey: qk.authoring.all() });
      await queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() });
      // Rolling back publishes a *new* version rather than moving a pointer
      // backwards, so run history keeps telling the truth about what was live.
      toast.success(t("rolledBack", { version: version.version }));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  /**
   * Replace the agent's picture.
   *
   * Not part of the spec and so not part of the draft: uploading takes effect
   * at once rather than waiting for a publish, because a picture cannot change
   * what the agent does and versioning one would put a diff in a reviewed
   * artifact for something nobody reviews.
   */
  const setAvatar = useMutation({
    mutationFn: (file: File) => apiClient.upload<Agent>(`/agents/${agentId}/avatar`, file),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("avatarUpdated"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  /**
   * Choose the colour of the agent's fallback avatar, or null for auto. A
   * column like the picture, not the spec, for the same reason `setAvatar` is.
   */
  const setColor = useMutation({
    mutationFn: (color: number | null) =>
      apiClient.patch<Agent>(`/agents/${agentId}/avatar-color`, { color }),
    onSuccess: async () => {
      await invalidate();
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  /**
   * Set the agent's discovery categories and tags.
   *
   * A command, not a spec edit: both facets are always meant and an empty list
   * clears one, so it patches the row directly like the avatar. The raw typed
   * values are sent and the server answers with the folded, de-duplicated,
   * clamped `AgentRead` - the editor re-renders from that, so what the reader
   * sees is exactly what was stored.
   */
  const setMetadata = useMutation({
    mutationFn: ({ categories, tags }: { categories: string[]; tags: string[] }) =>
      apiClient.patch<Agent>(`/agents/${agentId}/metadata`, { categories, tags }),
    onSuccess: invalidate,
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  /** Serve this agent to other systems over A2A, or stop (#2092). */
  const setA2a = useMutation({
    mutationFn: (enabled: boolean) => apiClient.put<Agent>(`/agents/${agentId}/a2a`, { enabled }),
    onSuccess: invalidate,
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  return {
    agent: data,
    isLoading,
    /** The read's failure, so a detail page can tell a 404 from a slow first
     *  load rather than waiting on a skeleton that never resolves. */
    error,
    /** When the agent was last read successfully - what a page waiting on a
     *  refetch it did not start watches for. A failed refetch does not count:
     *  it has not shown what changed. */
    fetchedAt: dataUpdatedAt,
    refetch,
    saveDraft,
    discardDraft,
    validate,
    publish,
    rollback,
    setAvatar,
    setColor,
    setMetadata,
    setA2a,
  };
}

/** What the history card shows at once - a page a reader can take in. */
export const VERSIONS_PAGE_SIZE = 10;

/**
 * One page of an agent's publication history, newest first.
 *
 * `total` is every version rather than the length of this page, so a pager can
 * say how much history there is - and a caller that needs *every* version rather
 * than a page of them uses `useAllAgentVersions` below, which is what the
 * pickers do.
 */
export function useAgentVersions(
  agentId: string | null,
  options?: { skip?: number; limit?: number },
) {
  const skip = options?.skip ?? 0;
  const limit = options?.limit ?? VERSIONS_PAGE_SIZE;
  const { data, isLoading } = useQuery({
    queryKey: qk.agents.versions(agentId ?? "", skip, limit),
    queryFn: () =>
      apiClient.get<AgentVersionList>(`/agents/${agentId}/versions`, {
        params: { skip: String(skip), limit: String(limit) },
      }),
    enabled: !!agentId,
    // The page being read stays on screen while the next one loads, so paging a
    // history does not blank the card it is in.
    placeholderData: keepPreviousData,
  });
  return { versions: data?.items ?? [], total: data?.total ?? 0, isLoading };
}

/** The largest page the versions route will answer (`limit: le=100`). */
const VERSIONS_MAX_PAGE = 100;

/**
 * Every version an agent has, newest first, however many pages that takes.
 *
 * What the pickers need, and what one capped request cannot give them. This used
 * to be `useAgentVersions` with its default limit: an agent published more than
 * fifty times offered its newest fifty and silently hid the rest, so the version
 * an environment is pinned to could be missing from the environment picker, a
 * pinned delegate from the delegate picker, and the row somebody clicked on a
 * later page of the history from the comparison dropdown - which renders a
 * `<Select>` with no matching option as a blank trigger.
 *
 * Paged rather than raised to one large request, because `total` is the only
 * honest bound: the route caps `limit` at a hundred, so an agent with three
 * hundred publications is three requests and any cap here would be the same bug
 * at a higher number.
 */
export function useAllAgentVersions(agentId: string | null) {
  const { data, isLoading } = useQuery({
    queryKey: qk.agents.allVersions(agentId ?? ""),
    queryFn: async () => {
      const first = await apiClient.get<AgentVersionList>(`/agents/${agentId}/versions`, {
        params: { skip: "0", limit: String(VERSIONS_MAX_PAGE) },
      });
      const items = [...first.items];
      while (items.length < first.total && items.length > 0) {
        const next = await apiClient.get<AgentVersionList>(`/agents/${agentId}/versions`, {
          params: { skip: String(items.length), limit: String(VERSIONS_MAX_PAGE) },
        });
        // A page that answers nothing ends the walk rather than looping: a
        // publication deleted between two requests makes `total` larger than what
        // is left to read, and a `while` trusting the count alone would spin.
        if (next.items.length === 0) break;
        items.push(...next.items);
      }
      return { items, total: first.total };
    },
    enabled: !!agentId,
    placeholderData: keepPreviousData,
  });
  return { versions: data?.items ?? [], total: data?.total ?? 0, isLoading };
}

/**
 * The delegation tree under an agent's draft - what the map draws recursively.
 *
 * Fetched only while something shows it (`enabled`), because the walk resolves
 * and access-checks every pinned version server-side; the map dialog is the one
 * caller and it opens rarely. Saving the draft invalidates `qk.agents.all()`,
 * which this key sits under, so a re-pinned delegate is re-walked without
 * anything here knowing why.
 */
export function useDelegationTree(agentId: string | null, { enabled = true } = {}) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.agents.delegationTree(agentId ?? ""),
    queryFn: () => apiClient.get<DelegationTree>(`/agents/${agentId}/delegation-tree`),
    enabled: enabled && !!agentId,
  });
  return { tree: data ?? null, isLoading, error };
}

/**
 * The agents whose published version pins this one - what publishing can move
 * along with it. Under `qk.agents`, so a publish that moves them refetches it.
 */
export function useAgentCallers(agentId: string | null, { enabled = true } = {}) {
  const { data, isError } = useQuery({
    queryKey: qk.agents.callers(agentId ?? ""),
    queryFn: () => apiClient.get<AgentCallerList>(`/agents/${agentId}/callers`),
    enabled: enabled && !!agentId,
  });
  return { callers: data ?? null, failed: isError };
}

/**
 * One version with the spec it froze.
 *
 * Fetched per version rather than with the list: the list is a timeline, and a
 * spec is the whole configuration of an agent. A version never changes once
 * published, so this is cached for the session - the one query in this file
 * where that is a fact about the data and not an optimism.
 */
export function useAgentVersion(agentId: string | null, versionId: string | null) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.agents.version(agentId ?? "", versionId ?? ""),
    queryFn: () => apiClient.get<AgentVersionDetail>(`/agents/${agentId}/versions/${versionId}`),
    enabled: !!agentId && !!versionId,
    staleTime: Infinity,
  });
  return { version: data, isLoading, error };
}

/**
 * The version the draft is based on - the latest published one, whatever
 * production runs - with its spec, so the draft can be compared with it.
 *
 * `base` is undefined while it loads and for an agent never published.
 */
export function useDraftBase(agentId: string | null) {
  // No placeholder from the agent before: its newest version is not this one's.
  const { data } = useQuery({
    queryKey: qk.agents.versions(agentId ?? "", 0, 1),
    queryFn: () =>
      apiClient.get<AgentVersionList>(`/agents/${agentId}/versions`, {
        params: { skip: "0", limit: "1" },
      }),
    enabled: !!agentId,
  });
  const { version } = useAgentVersion(agentId, data?.items[0]?.id ?? null);
  return { base: version };
}

/** The system variables any agent's instructions may write as `{{name}}` (#2065). */
export function usePromptVariables() {
  const { data } = useQuery({
    queryKey: qk.agents.promptVariables(),
    queryFn: () => apiClient.get<{ items: SystemPromptVariable[] }>("/agents/prompt-variables"),
    staleTime: Infinity,
  });
  return { variables: data?.items ?? [] };
}

/**
 * Everything an agent can be given, and what a new one starts with.
 *
 * `recommended` depends on the organization - a container workspace only where
 * one would publish - so it is kept for a minute, as the server keeps it, and
 * dropped whenever a sandbox connection changes.
 */
export function useCapabilityCatalog() {
  const { data, isLoading, isFetching, refetch, error } = useQuery({
    queryKey: qk.agents.capabilityCatalog(),
    queryFn: () => apiClient.get<CapabilityCatalog>("/agents/capabilities"),
    staleTime: 60_000,
  });
  const guide = useCapabilityGuide();
  // Named and described in the reader's language wherever the console has the
  // words, so the list, the panel and the map beside it all say "Sandbox" (#2070).
  const capabilities = useMemo(
    () =>
      (data?.items ?? []).map((entry) => {
        const plain = guide(entry.id);
        return plain ? { ...entry, name: plain.name, description: plain.does } : entry;
      }),
    [data, guide],
  );
  return { capabilities, isLoading, isFetching, refetch, error };
}

/**
 * Give an agent a skill, a context file or a knowledge base from where it lives.
 *
 * Reads the agent's draft and writes it back with the resource bound - the same
 * draft save the Builder makes, so nothing is published and the change is in
 * the Builder for whoever opens it next (#2075). Answers whether it was bound
 * already rather than writing an identical draft.
 */
export function useAddToAgent() {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      agentId,
      resource,
    }: {
      agentId: string;
      resource: AgentResourceRef;
    }): Promise<{ already: boolean }> => {
      const agent = await apiClient.get<AgentDetail>(`/agents/${agentId}`);
      if (hasResource(agent.draft_spec, resource)) return { already: true };
      await apiClient.put<Agent>(`/agents/${agentId}/draft`, {
        spec: withResource(agent.draft_spec, resource),
        expected_revision: agent.draft_revision,
      });
      return { already: false };
    },
    // A skill's card names the drafts it was added to, so its listing is read again too.
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.agents.all() }),
        queryClient.invalidateQueries({ queryKey: qk.skills.all() }),
      ]),
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
}
