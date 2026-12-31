"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { revisionOf, type Draft } from "@/hooks/use-app-workspace";
import { apiClient } from "@/lib/api-client";
import { ApiError, getErrorMessage, SessionChangedError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";

export interface Comment {
  id: string;
  author_id: string | null;
  author: string;
  agent_id: string | null;
  request_id?: string | null;
  parent_id: string | null;
  quote: string;
  body: string;
  replacement: string | null;
  decision: "accepted" | "rejected" | null;
  resolved: boolean;
  created_at: string;
}
export interface Discussion {
  access: "hidden" | "view" | "comment" | "edit";
  comments: Comment[];
}
export interface Note {
  body: string;
  quote: string;
  replacement: string | null;
  parent_id: string | null;
  agent_id: string | null;
  mentions: string[];
}

/** The working copy a decision changes; absent where only the published page is open. */
export interface DiscussionDraft {
  draft?: Draft;
  refresh?: () => void;
  savedRevision?: () => Promise<Draft | null>;
}

export function useAppDiscussion(id: string, version: string | null, enabled = true) {
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const path = "/apps/" + id + "/comments";
  const query = useQuery({
    queryKey: qk.artifacts.discussion(id, org, generation, version),
    queryFn: () =>
      apiClient.get<Discussion>(
        path + (version ? "?version_id=" + encodeURIComponent(version) : ""),
        { organizationId: org },
      ),
    enabled,
    retry: false,
    gcTime: 0,
    refetchInterval: 5000,
  });
  // Keep the composer mounted through a transient poll failure. Access loss clears it.
  const refused =
    query.error instanceof SessionChangedError ||
    (query.error instanceof ApiError && [401, 403, 404].includes(query.error.status));
  const discussion = refused ? undefined : query.data;
  return { query, discussion };
}

type Action =
  | { type: "post"; note: Note }
  | { type: "resolve"; comment: Comment }
  | { type: "decision"; comment: Comment; accept: boolean; current: Draft }
  /** An agent's fix, shared under the asker's name and taken in one press. */
  | { type: "use"; note: Note; current: Draft };

/** What people do with a discussion, wherever it is read: the panel or a pin on the page. */
export function useDiscussionActions(
  id: string,
  version: string | null,
  { draft, refresh, savedRevision }: DiscussionDraft,
) {
  const t = useTranslations("appWorkspace");
  const errors = useTranslations("errors");
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const client = useQueryClient();
  const path = "/apps/" + id + "/comments";
  function session() {
    if (
      org !== useOrgStore.getState().activeOrgId ||
      generation !== useAuthStore.getState().sessionGeneration
    )
      throw new SessionChangedError();
    return { organizationId: org };
  }
  return useMutation({
    networkMode: "always",
    retry: false,
    /** The thread that was started; null for anything done to one. */
    mutationFn: async (action: Action): Promise<string | null> => {
      if (action.type === "resolve") {
        await apiClient.patch(
          path + "/" + action.comment.id,
          { resolved: !action.comment.resolved },
          session(),
        );
        return null;
      }
      const needsRevision = action.type !== "post" || (!version && !!action.note.quote);
      const revision = savedRevision && needsRevision ? await savedRevision() : draft;
      if (savedRevision && needsRevision && !revision) throw new Error(t("conflict"));
      const post = (note: Note) =>
        apiClient.post<{ id: string }>(path, { ...note, version_id: version }, session());
      if (action.type === "post") {
        const posted = await post(action.note);
        session();
        return posted?.id ?? null;
      }
      const suggestion = action.type === "use" ? (await post(action.note)).id : action.comment.id;
      await apiClient.post<Draft>(
        path + "/" + suggestion + "/decision",
        {
          accept: action.type === "use" || action.accept,
          ...revisionOf(revision ?? action.current),
        },
        session(),
      );
      session();
      // The author may have typed another character during the decision.
      // Refresh through the autosave guard instead of overwriting local edits.
      refresh?.();
      return null;
    },
    onSuccess: () =>
      client.invalidateQueries({
        queryKey: qk.artifacts.discussion(id, org, generation, version),
      }),
    onError: (error) => toast.error(getErrorMessage(error, errors)),
  });
}
