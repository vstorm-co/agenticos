"use client";

import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { apiClient } from "@/lib/api-client";
import { ApiError, getErrorMessage, SessionChangedError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";
import type { ArtifactDetail, ArtifactMediaType } from "@/types/artifact";

export interface Draft {
  revision: number;
  base_version_id: string | null;
  content: string;
  published: boolean;
  outdated: boolean;
  media_type: ArtifactMediaType;
}
export interface Collaborator {
  id: string;
  name: string;
  avatar_url: string | null;
  position: number | null;
}
interface WorkState {
  draft: Draft | null;
  editors: Collaborator[];
}
export function revisionOf(draft: Draft) {
  return { revision: draft.revision, base_version_id: draft.base_version_id };
}

/** Only one local write at a time. Never replace typing made while a write was in flight. */
export function useAppWorkspace(id: string, onPublished: () => void) {
  const [refreshIndex, setRefreshIndex] = useState(0);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [text, setText] = useState("");
  const [editors, setEditors] = useState<Collaborator[]>([]);
  const [working, setWorking] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const cursorRef = useRef<number | null>(null);
  const saving = useRef(false);
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const queryClient = useQueryClient();
  const t = useTranslations("appWorkspace");
  const errors = useTranslations("errors");
  const path = "/apps/" + id;
  const dirty = draft !== null && draft.content !== text;
  const assertActive = useCallback(() => {
    if (
      useAuthStore.getState().sessionGeneration !== generation ||
      useOrgStore.getState().activeOrgId !== org
    )
      throw new SessionChangedError();
  }, [generation, org]);
  const adopt = useCallback((next: Draft) => {
    setDraft(next);
    setText(next.content);
    setFailure(null);
  }, []);
  function refuse(error: unknown) {
    if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
      setText("");
      setDraft(null);
      setEditors([]);
      setFailure(getErrorMessage(error, errors));
      return true;
    }
    return false;
  }
  const arrived = useEffectEvent((value: WorkState, known: Draft | null) => {
    if (!saving.current && value.draft && draft === known && (!draft || (!dirty && !failure))) {
      if (
        !draft ||
        value.draft.revision >= draft.revision ||
        value.draft.base_version_id !== draft.base_version_id
      )
        adopt(value.draft);
    }
    setEditors(value.editors);
    setOffline(false);
  });
  const poll = useEffectEvent(async () => {
    if (saving.current || document.hidden) return;
    try {
      assertActive();
      const value = await apiClient.post<WorkState>(
        path + "/workspace",
        { position: cursorRef.current, known: draft ? revisionOf(draft) : null },
        { organizationId: org },
      );
      assertActive();
      arrived(value, draft);
    } catch (error) {
      if (error instanceof SessionChangedError || refuse(error)) return;
      setOffline(true);
      if (!draft) setFailure(getErrorMessage(error, errors));
    }
  });
  useEffect(() => {
    let ended = false;
    let timer: number | undefined;
    async function tick() {
      await poll();
      if (!ended) timer = window.setTimeout(tick, 2500);
    }
    void tick();
    return () => {
      ended = true;
      window.clearTimeout(timer);
    };
  }, [id, org, generation, refreshIndex]);
  const saved = useEffectEvent((next: Draft, sent: string) => {
    const merged = sent !== next.content;
    if (merged && text !== sent) {
      setFailure(t("conflict"));
      return;
    }
    setDraft(next);
    if (text === sent) setText(next.content);
    setOffline(false);
  });
  const save = useEffectEvent(async () => {
    if (!draft || !dirty || saving.current || failure || draft.outdated) return;
    saving.current = true;
    setWorking(true);
    try {
      assertActive();
      const next = await apiClient.put<Draft>(
        path + "/draft",
        { ...revisionOf(draft), content: text },
        { organizationId: org },
      );
      assertActive();
      saved(next, text);
    } catch (error) {
      if (!(error instanceof SessionChangedError) && !refuse(error))
        setFailure(getErrorMessage(error, errors));
    } finally {
      saving.current = false;
      setWorking(false);
    }
  });
  useEffect(() => {
    if (!dirty || working || failure) return;
    const timer = window.setTimeout(() => {
      void save();
    }, 650);
    return () => window.clearTimeout(timer);
  }, [text, dirty, working, failure]);
  useUnsavedChanges("app-draft:" + id, {
    dirty,
    discard: () => setText(draft?.content ?? ""),
  });
  // An anchored comment or a decision has to refer to the revision the person
  // actually saw. A write in flight, a remote merge or further typing can change it.
  const waiting = useRef(new Set<(next: Draft | null) => void>());
  function savedRevision(): Promise<Draft | null> {
    if (!draft || failure || draft.outdated || offline) return Promise.resolve(null);
    if (!dirty && !working) return Promise.resolve(draft);
    return new Promise((resolve) => {
      waiting.current.add((next) =>
        resolve(
          next?.content === text && next.base_version_id === draft?.base_version_id ? next : null,
        ),
      );
    });
  }
  useEffect(() => {
    const requests = waiting.current;
    return () => {
      for (const resolve of requests) resolve(null);
      requests.clear();
    };
  }, [id, org, generation]);
  useEffect(() => {
    const failed = !draft || failure || draft.outdated || offline;
    if (!failed && (working || dirty)) return;
    for (const resolve of waiting.current) resolve(failed ? null : draft);
    waiting.current.clear();
  }, [draft, dirty, working, offline, failure]);

  async function publish(rendered?: string) {
    if (!draft || dirty || saving.current || failure || draft.outdated) return;
    saving.current = true;
    setWorking(true);
    try {
      assertActive();
      const result = await apiClient.post<ArtifactDetail>(
        path + "/draft/publish",
        { ...revisionOf(draft), rendered },
        { organizationId: org },
      );
      assertActive();
      queryClient.setQueryData(qk.artifacts.detail(id), result);
      void queryClient.invalidateQueries({ queryKey: qk.artifacts.all() });
      toast.success(t("published"));
      onPublished();
    } catch (error) {
      if (!refuse(error)) toast.error(getErrorMessage(error, errors));
    } finally {
      saving.current = false;
      setWorking(false);
    }
  }
  return {
    draft,
    text,
    editors,
    working,
    failure,
    offline,
    dirty,
    refresh: () => setRefreshIndex((n) => n + 1),
    setText,
    publish,
    savedRevision,
    cursorRef,
    retry: () => setFailure(null),
  };
}
