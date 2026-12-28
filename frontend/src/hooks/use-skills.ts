"use client";

import type { Visibility } from "@/types/sharing";
import { useCallback } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { PAGE_SIZE } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { Skill, SkillList, SkillResource } from "@/types/providers";
import { useCreatedToast } from "./use-created-toast";

export interface NewSkill {
  name: string;
  description: string;
  content: string;
  /** A grouping label for the listing; omitted means uncategorized. */
  category?: string | null;
  /** Who it reaches (#2072): the organization unless narrowed. */
  visibility?: Visibility;
  group_ids?: string[];
  user_ids?: string[];
}

/** How the server may order a listing. */
export type SkillSort = "name" | "updated";

/** Which slice of the organization's skills to ask for. */
export interface SkillQuery {
  /** Matched against name and description, by the database. */
  search?: string;
  /** Exact categories to filter to - any of them matches; empty means every shelf. */
  categories?: string[];
  sort?: SkillSort;
  skip?: number;
  limit?: number;
  /** Only what is shared with this group (#2124); null for every group. */
  groupId?: string | null;
  /** Only one section of the arranged listing, by its key; null for all of it. */
  section?: string | null;
  /** The archived skills instead of the ones in use. */
  archived?: boolean;
  /** False while the page shows sections instead, which read their own. */
  enabled?: boolean;
}

/** How many ids the listing takes in one request. */
const ID_PAGE = 100;

/**
 * The skills with these ids, matching `search`, read a page of ids at a time and
 * merged in name order - for the cards a review lists, however many it names.
 */
export function useSkillsByIds({
  search = "",
  ids,
  archived = false,
}: {
  search?: string;
  ids: string[];
  archived?: boolean;
}) {
  const pages: string[][] = [];
  for (let start = 0; start < ids.length; start += ID_PAGE) {
    pages.push(ids.slice(start, start + ID_PAGE));
  }
  const results = useQueries({
    queries: pages.map((page) => ({
      queryKey: qk.skills.list({
        search,
        categories: [],
        sort: "name",
        skip: 0,
        limit: ID_PAGE,
        groupId: "",
        ...(archived ? { archived } : {}),
        ids: page,
      }),
      queryFn: () => {
        const params = new URLSearchParams();
        if (search) params.set("q", search);
        params.set("sort", "name");
        params.set("skip", "0");
        params.set("limit", String(ID_PAGE));
        if (archived) params.set("archived", "true");
        for (const id of page) params.append("id", id);
        return apiClient.get<SkillList>(`/skills?${params}`);
      },
    })),
  });
  return {
    skills: results
      .flatMap((result) => result.data?.items ?? [])
      .sort((a, b) => a.name.localeCompare(b.name)),
    isLoading: results.some((result) => result.isLoading),
    error: results.find((result) => result.error !== null)?.error ?? null,
    refetch: () => {
      for (const result of results) void result.refetch();
    },
  };
}

/**
 * An organization's reusable know-how.
 *
 * The list returns names and descriptions only - the bodies can be long, and
 * the picker never needs them.
 *
 * Searching and paging happen on the server: an organization's skills grow
 * without bound, so the client cannot assume it holds them all. `total` is the
 * count before paging, which is what a pager needs and what tells a caller
 * whether the slice it got is the whole set.
 */
export function useSkills({
  search = "",
  categories,
  sort = "name",
  skip = 0,
  limit = PAGE_SIZE,
  groupId = null,
  section = null,
  archived = false,
  enabled = true,
}: SkillQuery = {}) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("skills");
  const created = useCreatedToast();
  const queryClient = useQueryClient();

  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: qk.skills.list({
      search,
      categories: categories ?? [],
      sort,
      skip,
      limit,
      groupId: groupId ?? "",
      ...(section === null ? {} : { section }),
      ...(archived ? { archived } : {}),
    }),
    // The query string is built by hand because `category` repeats - the
    // server reads `?category=devops&category=data` as "either shelf" - and
    // `apiClient`'s params take one value per name.
    queryFn: () => {
      const params = new URLSearchParams();
      if (search) params.set("q", search);
      for (const category of categories ?? []) params.append("category", category);
      params.set("sort", sort);
      params.set("skip", String(skip));
      params.set("limit", String(limit));
      if (groupId) params.set("group_id", groupId);
      if (section !== null) params.set("section", section);
      if (archived) params.set("archived", "true");
      return apiClient.get<SkillList>(`/skills?${params}`);
    },
    enabled,
    placeholderData: (previous) => previous,
  });

  const invalidate = useCallback(async () => {
    // Cancel an in-flight read before invalidating: invalidateQueries dedupes
    // its refetch onto a fetch already running, so a list read that began before
    // this mutation committed resolves with the pre-write body, marks the query
    // fresh, and the gallery keeps the old count until a reload (#154).
    await queryClient.cancelQueries({ queryKey: qk.skills.all() });
    await queryClient.invalidateQueries({ queryKey: qk.skills.all() });
  }, [queryClient]);

  // No `onError` here, unlike its neighbours: every way this fails - the name
  // is taken, the description is too long - is something the reader can fix in
  // the dialog still on screen, so the dialog decides where to say it. See
  // `CreateSkillDialog`.
  const create = useMutation({
    mutationFn: ({ files, ...skill }: NewSkill & { files?: readonly File[] }) => {
      if (!files?.length) return apiClient.post<Skill>("/skills", skill);
      const form = new FormData();
      form.append("skill", JSON.stringify(skill));
      for (const file of files) form.append("files", file, file.webkitRelativePath || file.name);
      return apiClient.post<Skill>("/skills/with-files", form);
    },
    onSuccess: async (skill) => {
      await invalidate();
      created(t("created", { name: skill.name }), { kind: "skill", id: skill.id }, skill.name);
    },
  });

  const update = useMutation({
    mutationFn: ({ id, ...changes }: { id: string } & Partial<NewSkill>) =>
      apiClient.patch<Skill>(`/skills/${id}`, changes),
    onSuccess: async () => {
      await invalidate();
      // An edit is a new main version: agents on main read it from their next run,
      // while pinned agents and forks keep the version they read.
      toast.success(t("savedMainVersion"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  return {
    skills: data?.items ?? [],
    total: data?.total ?? 0,
    categories: data?.categories ?? [],
    suggestedCategories: data?.suggested_categories ?? [],
    isLoading,
    isFetching,
    error,
    refetch,
    create,
    update,
  };
}

/** What the editor may change on a skill that already exists. */
export interface SkillEdit {
  description: string;
  content: string;
  /** Null clears the category; the listing then shows the skill unshelved. */
  category: string | null;
}

/**
 * One skill, body included.
 *
 * Separate from the list because the list omits `content` - the picker never
 * needs a body, and the editor cannot work without one. The editable set is
 * narrower than `NewSkill` in one direction and wider in the other: the API
 * refuses to rename a skill, because the name is the handle agents and the
 * model both use.
 */
export function useSkill(skillId: string | null) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("skills");
  const queryClient = useQueryClient();

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.skills.detail(skillId ?? ""),
    queryFn: () => apiClient.get<Skill>(`/skills/${skillId}`),
    enabled: skillId !== null,
  });

  const invalidate = useCallback(async () => {
    // Cancel in-flight skills reads before invalidating, so a fetch that began
    // before this mutation committed cannot be what invalidateQueries dedupes
    // onto and win with its pre-write body (#154).
    await queryClient.cancelQueries({ queryKey: qk.skills.all() });
    await queryClient.invalidateQueries({ queryKey: qk.skills.all() });
  }, [queryClient]);

  /** The editor says what a save made, and what refused it, so this stays quiet. */
  const save = useMutation({
    mutationFn: (edit: Partial<SkillEdit>) => apiClient.patch<Skill>(`/skills/${skillId}`, edit),
    onSuccess: invalidate,
  });

  /** The delete dialog says why a delete was refused, so a refusal is not toasted. */
  const remove = useMutation({
    mutationFn: (removeFromAgents: boolean | void) =>
      apiClient.delete<void>(
        `/skills/${skillId}${removeFromAgents ? "?remove_from_agents=true" : ""}`,
      ),
    onSuccess: async () => {
      await Promise.all([
        invalidate(),
        // Taking the skill off its agents changes them as well.
        queryClient.invalidateQueries({ queryKey: qk.agents.all() }),
        queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() }),
      ]);
      toast.success(t("deleted"));
    },
    // A refusal names who uses the skill now, which the agents list may not know yet.
    onError: () => queryClient.invalidateQueries({ queryKey: qk.skills.agents(skillId ?? "") }),
  });

  /**
   * Attach a file to the skill.
   *
   * The body says how the work is done; a file is the detail that would bury
   * the instructions if it were inlined, and that the model loads only when it
   * decides it needs it. Adding one bumps the skill's version, so every bound
   * agent is executing against the new set from its next run.
   */
  const addResource = useMutation({
    mutationFn: (resource: NewSkillResource) =>
      apiClient.post<SkillResource>(`/skills/${skillId}/resources`, resource),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("fileAdded"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  const saveResource = useMutation({
    mutationFn: ({ id, ...edit }: { id: string; description?: string | null; content?: string }) =>
      apiClient.patch<SkillResource>(`/skills/${skillId}/resources/${id}`, edit),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("fileSaved"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  const removeResource = useMutation({
    mutationFn: (resourceId: string) =>
      apiClient.delete<void>(`/skills/${skillId}/resources/${resourceId}`),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("fileRemoved"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  /**
   * Write several files at once - a dropped folder, or a handful of files.
   *
   * Each keeps the relative path the browser sent, which is exactly the name a
   * resource takes, so a folder arrives as a folder with nothing to
   * reconstruct. A path that already exists is replaced: somebody dropping a
   * corrected folder in means the corrected version.
   */
  const uploadResources = useMutation({
    mutationFn: (files: File[]) =>
      apiClient.uploadMany<{ items: SkillResource[] }>(
        `/skills/${skillId}/resources/upload`,
        files,
        // `webkitRelativePath` is the folder-picker's path and the plain name is
        // what a multi-file pick sends; the server takes either as the name.
        (file) => file.webkitRelativePath || file.name,
      ),
    onSuccess: async (result) => {
      await invalidate();
      toast.success(t("filesUploaded", { count: result.items.length }));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  return {
    skill: data,
    refetch,
    isLoading,
    error,
    save,
    remove,
    addResource,
    saveResource,
    removeResource,
    uploadResources,
  };
}

/** One file with its body - the listing on the skill carries only the names. */
export function useSkillResource(skillId: string | null, resourceId: string | null) {
  const { data, isLoading } = useQuery({
    queryKey: qk.skills.resource(skillId ?? "", resourceId ?? ""),
    queryFn: () => apiClient.get<SkillResource>(`/skills/${skillId}/resources/${resourceId}`),
    enabled: skillId !== null && resourceId !== null,
  });
  return { resource: data, isLoading };
}

export interface NewSkillResource {
  name: string;
  description?: string | null;
  content: string;
}
