"use client";

import { clientUuid } from "@/lib/ids";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { ApiError, apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import {
  consolePath,
  inputProblems,
  progress,
  rejection,
  resolveAction,
  runRequestFrom,
  sameRun,
  settledRun,
  startedRun,
  stillGoing,
  type InputProblem,
  type RejectReason,
  type RunRequest,
} from "@/lib/artifact-actions";
import { currentInputs } from "@/lib/app-task-bridge";
import { qk } from "@/lib/query-keys";
import type { AppTask } from "@/types/app-task";
import type {
  ArtifactActionRun,
  ArtifactActionRunStarted,
  ArtifactActionView,
} from "@/types/artifact";

/** Who the console is asking right now: one question at a time, of any kind. */
export type Asking = "link" | "run" | "file" | null;

/** The gate the link, run and file dialogs share, so a page cannot stack one question on another. */
export interface AskingGate {
  /** What is being asked right now, if anything. */
  held: () => Asking;
  /** Takes the gate for `kind`; false, and nothing changes, when it is held. */
  take: (kind: Exclude<Asking, null>) => boolean;
  /** Lets go, only if `kind` is what holds it. */
  release: (kind: Exclude<Asking, null>) => void;
}

/** One gate for the life of the component that owns both dialogs. */
export function useAskingGate(): AskingGate {
  const [gate] = useState<AskingGate>(() => {
    let held: Asking = null;
    return {
      held: () => held,
      take: (kind) => {
        if (held !== null) return false;
        held = kind;
        return true;
      },
      release: (kind) => {
        if (held === kind) held = null;
      },
    };
  });
  return gate;
}

/** How many times a person may decline for one served page (nonce and version) before it is not asked again. */
export const MAX_CANCELS = 3;

/** The first wait before reading a run again, and the longest one. */
const FIRST_POLL_MS = 500;
const LONGEST_POLL_MS = 5000;
const POLL_BACKOFF = 1.5;
/** Reads that failed in a row before the run is given up on, for the page. */
const MAX_FAILED_READS = 3;
/** How long a paused run is read for, in time spent waiting with the tab visible. */
export const PAUSED_POLL_LIMIT_MS = 10 * 60 * 1000;

/** Resolves when the tab is visible: at once if it already is. */
function whenVisible(): Promise<void> {
  if (!document.hidden) return Promise.resolve();
  return new Promise((resolve) => {
    const onChange = () => {
      if (document.hidden) return;
      document.removeEventListener("visibilitychange", onChange);
      resolve();
    };
    document.addEventListener("visibilitychange", onChange);
  });
}

/** The requests the console makes of the server for a page's actions. */
export function useArtifactActionApi(artifactId: string) {
  const queryClient = useQueryClient();
  return useMemo(
    () => ({
      start: (
        versionId: string,
        action: ArtifactActionView,
        input: Record<string, unknown>,
        task: { id: string; key: string } | null = null,
      ) =>
        apiClient.post<ArtifactActionRunStarted>(
          action.kind === "agent"
            ? `/apps/${artifactId}/versions/${versionId}/agent-actions/${action.agent_id}/runs`
            : `/apps/${artifactId}/versions/${versionId}/actions/${action.workflow_id}/runs`,
          task === null ? { input } : { input, task_id: task.id, idempotency_key: task.key },
        ),
      // Never served from the cache: a run moves, and every read is the point.
      read: (runId: string, kind: ActionKind = "workflow") =>
        queryClient.fetchQuery({
          queryKey: qk.artifacts.actionRun(artifactId, runId),
          queryFn: () =>
            apiClient.get<ArtifactActionRun>(
              kind === "agent"
                ? `/apps/${artifactId}/actions/agent-runs/${runId}`
                : `/apps/${artifactId}/actions/runs/${runId}`,
            ),
          staleTime: 0,
          gcTime: 0,
          retry: false,
        }),
    }),
    [artifactId, queryClient],
  );
}

/** The App task a request runs in, as the dialog shows it (#3712). */
export interface PendingTask {
  id: string;
  title: string;
  /** Where the run's files go: a Project's folder, or the person's own task. */
  destination: { kind: "project"; project: string | null; folder: string } | { kind: "personal" };
  /** The names of the files each file field sends, by field. */
  files: Record<string, string[]>;
  /**
   * Sent with the start: the server answers a second start under it with the run
   * the first one began, so a double click or a retried request starts one run.
   */
  key: string;
}

/** A request waiting on the person, with what the dialog needs to show it. */
export interface PendingAction {
  request: RunRequest;
  action: ArtifactActionView;
  /** The App task it runs in, or null when none is open. */
  task: PendingTask | null;
}

/** The App task open beside the page, which its runs are submitted for. */
export interface OpenTask {
  task: AppTask;
  /** The name of the task's Project, once read; null while it is or for a personal task. */
  projectName: string | null;
}

/** What the dialog shows of the task a request runs in. */
function pendingTask(open: OpenTask, action: ArtifactActionView, input: Record<string, unknown>) {
  const { task, projectName } = open;
  const files: Record<string, string[]> = {};
  for (const field of action.fields) {
    if (field.type !== "file" && field.type !== "files") continue;
    const given = input[field.name];
    const ids = typeof given === "string" ? [given] : Array.isArray(given) ? given : [];
    const inputs = currentInputs(task, field.name);
    files[field.name] = ids.map((id) => inputs.get(String(id))?.filename ?? String(id));
  }
  return {
    id: task.id,
    title: task.title,
    destination:
      task.project_id !== null && task.folder !== null
        ? { kind: "project" as const, project: projectName, folder: task.folder }
        : { kind: "personal" as const },
    files,
    key: clientUuid(),
  } satisfies PendingTask;
}

/** A run waiting on someone, which the console points at. */
export interface PausedRun {
  runId: string;
  name: string;
  path: string;
}

type ActionKind = "workflow" | "agent";

/**
 * An agent's run a page started (#3898), as the console shows it beside the page:
 * its questions to answer and the files it presented, until the person closes it.
 */
export interface AgentRunView {
  /** The run request's id, which its reads name. */
  runId: string;
  name: string;
  run: ArtifactActionRun;
}

interface Options {
  artifactId: string;
  frame: React.RefObject<HTMLIFrameElement | null>;
  /** The nonce of this load of the page; a message under any other is not its own. */
  nonce: string;
  /** The version the server served, which a start names - never the page. */
  versionId: string;
  /** The view says this is the page viewer's address. Off, nothing is listened for. */
  enabled: boolean;
  actions: readonly ArtifactActionView[];
  /** Shared with the link and file dialogs: only one may be open. */
  asking: AskingGate;
  /** The App task open beside the page: its runs are submitted for it. */
  task?: OpenTask | null;
  /** A run of the task moved: what the console shows of the task is read again. */
  onTaskRun?: (taskId: string) => void;
}

/**
 * The console's half of a page's actions: takes the page's requests, asks the
 * person, starts what they agree to and tells the page how it goes.
 *
 * - One request at a time: the first stays until decided, a later one is
 *   refused as `busy`, so the input the person reads is never swapped for
 *   another just before they click.
 * - One question at a time across the console: while a link is being asked
 *   about (`asking`), a request is refused as `busy`, and the other way round.
 * - Three declines for one served page - one nonce and version, reloads of its
 *   document included - and it is not asked again: further requests are refused
 *   as `too_many_cancels` with no dialog. Only a new nonce or version resets it.
 * - A request before the frame's first load of this nonce is refused as
 *   `not_ready` - and the page's own bridge refuses one made before its document
 *   has loaded, a reload included; one that names no declared action as `unknown_action`; one
 *   that does not fit the action's fields as `invalid_input`, with the
 *   problems. None of these opens a dialog or spends a decline.
 *   The version a start names is `versionId`, from the view.
 * - The dialog and every run being followed end when the frame loads again or
 *   its nonce or served version changes: the page that asked is gone. A load of the
 *   same nonce tells the new document nothing; a changed nonce is answered
 *   `page_changed` under the old one, which no page of the new load reads.
 * - A started run is read with a growing delay until it finishes; each change
 *   is posted to the frame. A paused one is listed in `paused`, and is read
 *   only while the tab is visible and for ten minutes of that: after it the
 *   page's promise settles with the last projection (`paused: true`,
 *   `finished: false`), it hears nothing more, and the listed run is the way
 *   to it. A page that is gone or reloaded is told nothing: ids restart with
 *   each document, so a late event could settle another run.
 *
 * `*` as the target because the page's origin is opaque and cannot be named.
 */
export function useArtifactActions({
  artifactId,
  frame,
  nonce,
  versionId,
  enabled,
  actions,
  asking,
  task = null,
  onTaskRun,
}: Options) {
  const t = useTranslations("artifacts");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const api = useArtifactActionApi(artifactId);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [paused, setPaused] = useState<PausedRun[]>([]);
  const [agentRuns, setAgentRuns] = useState<AgentRunView[]>([]);
  // The agent runs being read now, so an answer given after the console stopped
  // reading a paused one reads it again.
  const following = useRef(new Set<string>());
  // What a message needs to be decided on at the moment it arrives, kept out of
  // state so two requests in one tick cannot both find the dialog closed.
  const session = useRef({ open: false, cancels: 0, generation: 0, loadedFor: "" });
  const current = useRef({ nonce, versionId, api, task, onTaskRun });
  useEffect(() => {
    current.current = { nonce, versionId, api, task, onTaskRun };
  });

  // One function for the life of the hook: it reads the frame when called, never while rendering.
  const [post] = useState(
    () => (message: object) => frame.current?.contentWindow?.postMessage(message, "*"),
  );

  const pendingRef = useRef<PendingAction | null>(null);
  const ask = useCallback((next: PendingAction | null) => {
    pendingRef.current = next;
    setPending(next);
  }, []);

  /** The run dialog is no longer open, so the gate may be taken by a link. */
  const release = useCallback(() => {
    session.current.open = false;
    asking.release("run");
  }, [asking]);

  /** The page is gone or changed: end the dialog and every follower without a word to a new page. */
  const reset = useCallback(
    (asked: PendingAction | null, at: string) => {
      session.current.generation += 1;
      release();
      if (asked !== null) post(rejection(at, asked.request.id, "page_changed"));
      ask(null);
      setPaused((all) => (all.length === 0 ? all : []));
      setAgentRuns((all) => (all.length === 0 ? all : []));
    },
    [post, ask, release],
  );

  // Another nonce or served version is another page: it is asked three times again,
  // and has not loaded. Also at unmount. A reload of the same page does not reset.
  useEffect(() => {
    const at = nonce;
    session.current.cancels = 0;
    return () => reset(pendingRef.current, at);
  }, [nonce, versionId, reset]);

  const onLoad = useCallback(() => {
    session.current.loadedFor = current.current.nonce;
    // The document that asked is gone, and this one is the same nonce: a rejection
    // posted now would reach a page that asked nothing yet - its first request is `r1`
    // too - so the dialog ends without a word. A page that asks before it has loaded is
    // answered `not_ready` by its own bridge.
    reset(null, current.current.nonce);
  }, [reset]);

  const follow = useCallback(
    async (
      request: RunRequest,
      runId: string,
      name: string,
      at: string,
      generation: number,
      kind: ActionKind = "workflow",
    ) => {
      let delay = FIRST_POLL_MS;
      let failed = 0;
      let last: ArtifactActionRun | null = null;
      let pausedFor = 0;
      const alive = () => session.current.generation === generation;
      if (kind === "agent") following.current.add(runId);
      try {
        while (alive()) {
          if (pausedFor > 0) {
            if (pausedFor >= PAUSED_POLL_LIMIT_MS) {
              // Settle the page's promise with the last projection; the listed run is the way on.
              if (last !== null) post(settledRun(at, request.id, last));
              return;
            }
            await whenVisible();
            if (!alive()) return;
          }
          await new Promise((resolve) => setTimeout(resolve, delay));
          if (!alive()) return;
          const waited = delay;
          delay = Math.min(delay * POLL_BACKOFF, LONGEST_POLL_MS);
          let run: ArtifactActionRun | null = null;
          try {
            run = await current.current.api.read(runId, kind);
          } catch {
            // Counted below, once the page is known to still be there.
          }
          if (!alive()) return;
          if (run === null) {
            failed += 1;
            if (failed >= MAX_FAILED_READS) {
              post(rejection(at, request.id, "failed"));
              return;
            }
            continue;
          }
          failed = 0;
          pausedFor = run.paused ? pausedFor + waited : 0;
          if (!sameRun(last, run)) {
            last = run;
            post(progress(at, request.id, run));
            if (run.task_id) current.current.onTaskRun?.(run.task_id);
            // An agent's run shows its own card, with its questions and its conversation.
            const path = run.paused && kind === "workflow" ? consolePath(run.run_path) : null;
            setPaused((all) => {
              const rest = all.filter((item) => item.runId !== runId);
              return path === null ? rest : [...rest, { runId, name, path }];
            });
            if (kind === "agent") {
              const seen = run;
              setAgentRuns((all) => [
                ...all.filter((item) => item.runId !== runId),
                { runId, name, run: seen },
              ]);
            }
          }
          // A task's run is followed until its files are saved, so the page hears of them.
          if (!stillGoing(run)) return;
        }
      } finally {
        if (kind === "agent") following.current.delete(runId);
      }
    },
    [post],
  );

  const refuse = useCallback(
    (request: RunRequest, reason: RejectReason, at: string, problems?: InputProblem[]) =>
      post(rejection(at, request.id, reason, problems)),
    [post],
  );

  useEffect(() => {
    if (!enabled) return;
    const listen = (event: MessageEvent) => {
      const request = runRequestFrom(event, frame.current, nonce);
      if (request === null) return;
      if (session.current.loadedFor !== nonce) return refuse(request, "not_ready", nonce);
      if (session.current.open || asking.held() !== null) return refuse(request, "busy", nonce);
      if (session.current.cancels >= MAX_CANCELS) return refuse(request, "too_many_cancels", nonce);
      const action = resolveAction(actions, request.action);
      if (action === null) return refuse(request, "unknown_action", nonce);
      const displayed = current.current.task;
      const open =
        displayed === null
          ? null
          : {
              ...displayed,
              task:
                queryClient.getQueryData<AppTask>(qk.appTasks.detail(displayed.task.id)) ??
                displayed.task,
            };
      const asksForFiles = action.fields.some(
        (field) =>
          (field.type === "file" || field.type === "files") &&
          request.input[field.name] !== undefined &&
          request.input[field.name] !== null,
      );
      if (asksForFiles && open === null) return refuse(request, "no_task", nonce);
      const problems = inputProblems(action.fields, request.input, open?.task ?? null);
      if (problems.length > 0) return refuse(request, "invalid_input", nonce, problems);
      // A task the person may only read is not theirs to run in: the page runs without it.
      const runsIn = open !== null && open.task.can_continue ? open : null;
      if (asksForFiles && runsIn === null) return refuse(request, "no_task", nonce);
      session.current.open = true;
      asking.take("run");
      ask({
        request,
        action,
        task: runsIn === null ? null : pendingTask(runsIn, action, request.input),
      });
    };
    window.addEventListener("message", listen);
    return () => window.removeEventListener("message", listen);
  }, [enabled, frame, nonce, actions, asking, refuse, ask, queryClient]);

  const cancel = useCallback(() => {
    const asked = pendingRef.current;
    if (asked === null) return;
    release();
    session.current.cancels += 1;
    ask(null);
    refuse(asked.request, "cancelled", current.current.nonce);
  }, [refuse, ask, release]);

  const confirm = useCallback(async () => {
    const asked = pendingRef.current;
    const { nonce: at, versionId: version } = current.current;
    if (asked === null) return;
    const generation = session.current.generation;
    release();
    ask(null);
    try {
      const started = await current.current.api.start(
        version,
        asked.action,
        asked.request.input,
        asked.task === null ? null : { id: asked.task.id, key: asked.task.key },
      );
      if (asked.task !== null) current.current.onTaskRun?.(asked.task.id);
      if (session.current.generation !== generation) return;
      post(progress(at, asked.request.id, startedRun(started.status, asked.task?.id ?? null)));
      void follow(
        asked.request,
        started.run_id,
        asked.action.name,
        at,
        generation,
        asked.action.kind ?? "workflow",
      );
    } catch (error) {
      if (session.current.generation !== generation) return;
      const status = error instanceof ApiError ? error.status : 0;
      if (status === 429) toast.error(t("actions.rateLimited"));
      else if (status !== 422 && status !== 404) toast.error(getErrorMessage(error, tErrors));
      const reason: RejectReason =
        status === 429
          ? "rate_limited"
          : status === 422
            ? "invalid_input"
            : status === 404
              ? "not_found"
              : status === 409
                ? "unavailable"
                : "failed";
      refuse(asked.request, reason, at);
    }
  }, [follow, post, refuse, ask, release, t, tErrors]);

  /**
   * An agent run's questions were answered: it is read again if the console had
   * stopped reading it while it waited, so the person sees it go on.
   */
  const answered = useCallback(
    (runId: string) => {
      const shown = agentRuns.find((item) => item.runId === runId);
      if (shown === undefined || following.current.has(runId)) return;
      // The page's request was settled when the console stopped reading: what is read
      // now is for the card alone, under an id the page never made.
      const request = { id: "", action: shown.name, input: {} };
      void follow(request, runId, shown.name, "", session.current.generation, "agent");
    },
    [agentRuns, follow],
  );

  /** The person closed an agent run's card. */
  const dismiss = useCallback((runId: string) => {
    setAgentRuns((all) => all.filter((item) => item.runId !== runId));
  }, []);

  return { pending, paused, agentRuns, answered, dismiss, cancel, confirm, onLoad };
}
