"use client";

import { useCallback, useEffect, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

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
      const { preview_token } = await previewGrouping(kbId, change);
      await saveGrouping(kbId, change, preview_token);
      await queryClient.invalidateQueries({ queryKey: qk.kb.detail(kbId) });
    },
    [kbId, queryClient],
  );
}

/** How long an edit rests before the server is asked what it comes to. */
const CHECK_DELAY_MS = 300;

/**
 * A grouping being edited, checked by the server after every edit.
 *
 * `current` says that the server has answered for exactly what is on the screen.
 * Nothing is saved before that, so nothing is saved that was not shown.
 */
export function useGroupingDraft(
  kbId: string,
  initial: GroupingDraft,
  {
    patterns,
    ready = true,
    live: liveAtOnce = true,
  }: {
    /** The name patterns to save with it, when they are being changed. */
    patterns?: EditionPattern[];
    /** Whether it is complete enough to be checked. */
    ready?: boolean;
    /** Check from the start, rather than once `check` is called. */
    live?: boolean;
  } = {},
) {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(initial);
  const [preview, setPreview] = useState<GroupingPreview | null>(null);
  const [live, setLive] = useState(liveAtOnce);
  /** Counts the edits, and which of them the last answer or refusal was about. */
  const [revision, setRevision] = useState(1);
  const [answered, setAnswered] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  /** Something shown had changed when it was saved, and is shown as it is now. */
  const [outdated, setOutdated] = useState(false);
  const refused = error !== null;

  const failed = useCallback(
    (reason: unknown) => {
      const problems = fieldProblems(reason);
      setFields(Object.fromEntries(problems.map(({ field, message }) => [field, message])));
      setError(getErrorMessage(reason, tErrors));
    },
    [tErrors],
  );

  const asking = live && ready && answered !== revision;
  useEffect(() => {
    if (!asking) return;
    // An answer that comes after another edit is about something else.
    let stale = false;
    const timer = setTimeout(() => {
      previewGrouping(kbId, draftChange(draft, patterns))
        .then((answer) => {
          if (stale) return;
          setDraft(previewedDraft(draft, answer.groups));
          setPreview(answer);
          setError(null);
          setFields({});
        })
        .catch((reason: unknown) => {
          if (!stale) failed(reason);
        })
        .finally(() => {
          if (!stale) setAnswered(revision);
        });
    }, CHECK_DELAY_MS);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [asking, draft, failed, kbId, patterns, revision]);

  /** Ask the server about what is on the screen, and again after every edit. */
  const check = useCallback(() => {
    setLive(true);
    setError(null);
    setFields({});
    setRevision((n) => n + 1);
  }, []);

  const edit = useCallback((change: (draft: GroupingDraft) => GroupingDraft) => {
    setDraft(change);
    setOutdated(false);
    setError(null);
    setFields({});
    setRevision((n) => n + 1);
  }, []);

  /** Start over, unchecked, because what the draft was made from has changed. */
  const reset = useCallback(() => {
    setLive(false);
    setPreview(null);
    edit(() => initial);
  }, [edit, initial]);

  const current = preview !== null && !asking && !refused && answered === revision;

  const save = useCallback(async (): Promise<boolean> => {
    if (!preview || !current) return false;
    setSaving(true);
    try {
      await saveGrouping(kbId, draftChange(draft, patterns), preview.preview_token);
      await queryClient.invalidateQueries({ queryKey: qk.kb.detail(kbId) });
      return true;
    } catch (reason) {
      if (reason instanceof ApiError && reason.code === "GROUPING_CHANGED") {
        check();
        setOutdated(true);
      } else {
        toast.error(getErrorMessage(reason, tErrors));
      }
      return false;
    } finally {
      setSaving(false);
    }
  }, [check, current, draft, kbId, patterns, preview, queryClient, tErrors]);

  return {
    draft,
    preview,
    current,
    checking: asking,
    saving,
    error,
    fields,
    outdated,
    edit,
    check,
    reset,
    save,
  };
}
