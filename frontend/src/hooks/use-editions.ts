"use client";

import { useCallback, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { apiClient } from "@/lib/api-client";
import { ApiError, fieldProblems, getErrorMessage } from "@/lib/api-error";
import {
  draftChange,
  fetchEditions,
  previewedDraft,
  previewGrouping,
  saveGrouping,
  type EditionQuery,
  type GroupingDraft,
} from "@/lib/editions";
import { qk } from "@/lib/query-keys";
import type { KBDocumentList } from "@/types";
import type { EditionPattern, GroupingChange, GroupingPreview } from "@/types/editions";

/** The documents of a knowledge base that have several versions, and what waits for a decision. */
export function useEditions(kbId: string, query: EditionQuery, enabled = true) {
  return useQuery({
    queryKey: qk.kb.editions(kbId, query),
    queryFn: () => fetchEditions(kbId, query),
    enabled,
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/** Files of the knowledge base with this in their name, for a picker. */
export function useDocumentSearch(kbId: string, text: string) {
  return useQuery({
    queryKey: qk.kb.documentSearch(kbId, text),
    queryFn: () =>
      apiClient.get<KBDocumentList>(
        `/kb/${kbId}/documents?limit=8&name_contains=${encodeURIComponent(text)}`,
      ),
    enabled: text !== "",
    retry: false,
  });
}

/** Preview and save a change that is not edited on screen, in one confirmed step. */
export function useSaveChange(kbId: string) {
  const queryClient = useQueryClient();
  return useCallback(
    async (change: GroupingChange) => {
      const { token } = await previewGrouping(kbId, change);
      await saveGrouping(kbId, change, token);
      await queryClient.invalidateQueries({ queryKey: qk.kb.detail(kbId) });
    },
    [kbId, queryClient],
  );
}

/**
 * A grouping being edited, and the preview it can be saved by.
 *
 * `current` says that the preview is of what is on the screen. Every edit ends it,
 * and so does a refusal because something shown has changed: nothing is saved that
 * was not looked at.
 */
export function useGroupingDraft(kbId: string, initial: GroupingDraft) {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(initial);
  const [preview, setPreview] = useState<GroupingPreview | null>(null);
  const [edited, setEdited] = useState(false);
  const [busy, setBusy] = useState<"preview" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  /** Something in the preview changed while it was open. */
  const [outdated, setOutdated] = useState(false);

  const failed = useCallback(
    (reason: unknown) => {
      const problems = fieldProblems(reason);
      setFields(Object.fromEntries(problems.map(({ field, message }) => [field, message])));
      setError(getErrorMessage(reason, tErrors));
    },
    [tErrors],
  );

  const edit = useCallback((change: (draft: GroupingDraft) => GroupingDraft) => {
    setDraft(change);
    setEdited(true);
  }, []);

  /** Ask what the draft would do, and show the answer in its place. */
  const show = useCallback(
    async (pattern?: EditionPattern | null, from: GroupingDraft = draft): Promise<boolean> => {
      setBusy("preview");
      setError(null);
      setFields({});
      try {
        const answer = await previewGrouping(kbId, draftChange(from, pattern));
        setDraft(previewedDraft(from, answer.groups));
        setPreview(answer);
        setEdited(false);
        setOutdated(false);
        return true;
      } catch (reason) {
        failed(reason);
        return false;
      } finally {
        setBusy(null);
      }
    },
    [draft, failed, kbId],
  );

  const save = useCallback(
    async (pattern?: EditionPattern | null): Promise<boolean> => {
      if (!preview || edited) return false;
      setBusy("save");
      setError(null);
      try {
        await saveGrouping(kbId, draftChange(draft, pattern), preview.token);
        await queryClient.invalidateQueries({ queryKey: qk.kb.detail(kbId) });
        return true;
      } catch (reason) {
        if (reason instanceof ApiError && reason.code === "GROUPING_CHANGED") {
          setEdited(true);
          setOutdated(true);
        } else {
          failed(reason);
        }
        return false;
      } finally {
        setBusy(null);
      }
    },
    [draft, edited, failed, kbId, preview, queryClient],
  );

  return {
    draft,
    preview,
    current: preview !== null && !edited,
    busy,
    error,
    fields,
    outdated,
    edit,
    show,
    save,
  };
}
