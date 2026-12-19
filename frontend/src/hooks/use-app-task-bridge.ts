"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import type { AskingGate, OpenTask } from "@/hooks/use-artifact-actions";
import { useAppTaskActions } from "@/hooks/use-app-tasks";
import { clientUuid } from "@/lib/ids";
import type { ArtifactActionView, ProjectFiling } from "@/types/artifact";
import { ApiError } from "@/lib/api-client";
import {
  MAX_STATE_BYTES,
  currentInputs,
  pageTask,
  stateBytes,
  taskFile,
  taskHelloFrom,
  taskMessage,
  taskRefusal,
  taskReply,
  taskRequestFrom,
  type PageTaskFile,
  type TaskRefusal,
  type TaskRequest,
} from "@/lib/app-task-bridge";
import { presentedFileAccess } from "@/lib/presented-file";
import { qk } from "@/lib/query-keys";
import type { AppTask, AppTaskFile } from "@/types/app-task";

/** The page asked the person for files for one field; the dialog answers it. */
export type ChooseRequest = {
  field: string;
  multiple: boolean;
} & (
  | { task: AppTask }
  | {
      task: null;
      destination: ProjectFiling;
      projectName: string;
      requestId: string;
      start: () => Promise<AppTask | null>;
    }
);

interface Options {
  automatic?: {
    artifactId: string;
    workflows: readonly ArtifactActionView[];
    select: (id: string) => void;
  };
  frame: React.RefObject<HTMLIFrameElement | null>;
  nonce: string;
  /** Only the page viewer's own address talks about a task, as only it runs actions. */
  enabled: boolean;
  open: OpenTask | null;
  /** The file fields the page's actions declare: the only fields it may ask files for. */
  fileFields: ReadonlySet<string>;
  /** Shared with the link and run dialogs: one question to the person at a time. */
  asking: AskingGate;
}

function pageFile(file: AppTaskFile): PageTaskFile & { field: string | null } {
  return {
    id: file.id,
    name: file.filename,
    content_type: file.content_type,
    size: file.byte_size,
    available: file.available,
    field: file.field,
  };
}

/**
 * The console's half of a page's App task (#3712): tells the page about the task
 * open beside it, and does what the page asks with it, as the person.
 *
 * - The page hears of the task once it says it listens (`hello`), in each load of
 *   it, and again whenever what it may know of the task changes.
 * - Saving answers, choosing files and taking one out need a task the person may
 *   continue; a read-only task answers `read_only`. Answers are saved against the
 *   version last read, so a teammate's newer save is a `conflict`, never lost.
 * - Choosing files asks the person - their computer or the task's Project - in the
 *   one dialog the console shows at a time; a page cannot read a file it was not given.
 * - Opening a file opens the console's own viewer, or downloads it.
 * - A reply to a page that loaded again since it asked is dropped: its ids restart.
 */
export function useAppTaskBridge({
  frame,
  nonce,
  enabled,
  open,
  fileFields,
  asking,
  automatic,
}: Options) {
  const queryClient = useQueryClient();
  const actions = useAppTaskActions();
  const [choosing, setChoosing] = useState<ChooseRequest | null>(null);
  const [opening, setOpening] = useState<AppTaskFile | null>(null);
  const load = useRef({ generation: 0, listening: false });
  const waiting = useRef<{ id: string; generation: number; choice: ChooseRequest } | null>(null);
  const current = useRef({ open, nonce, actions, fileFields, automatic });
  useEffect(() => {
    current.current = { open, nonce, actions, fileFields, automatic };
  });

  const [post] = useState(
    () => (message: object) => frame.current?.contentWindow?.postMessage(message, "*"),
  );

  const snapshot = useMemo(
    () => (open === null ? null : pageTask(open.task, open.projectName)),
    [open],
  );
  const told = useRef<string | null>(null);

  // What the page may know changed: tell a page that listens.
  useEffect(() => {
    if (!enabled || !load.current.listening) return;
    const said = JSON.stringify(snapshot);
    if (said === told.current) return;
    told.current = said;
    post(taskMessage(nonce, snapshot));
  }, [enabled, nonce, snapshot, post]);

  const reply = useCallback(
    (generation: number, id: string, value: unknown) => {
      if (load.current.generation === generation) post(taskReply(current.current.nonce, id, value));
    },
    [post],
  );
  const refuse = useCallback(
    (generation: number, id: string, reason: TaskRefusal) => {
      if (load.current.generation === generation)
        post(taskRefusal(current.current.nonce, id, reason));
    },
    [post],
  );

  const handle = useCallback(
    async (request: TaskRequest, generation: number) => {
      const displayed = current.current.open?.task;
      const config = current.current.automatic;
      if (
        config &&
        request.op === "choose" &&
        (!displayed || (displayed.automatic && displayed.run_count > 0))
      ) {
        const matches = config.workflows.filter((action) =>
          action.fields.some(
            (field) => field.name === request.field && ["file", "files"].includes(field.type),
          ),
        );
        const match = matches.length === 1 ? matches[0] : undefined;
        if (match?.workflow_id && match.destination && match.project_name) {
          if (!asking.take("file")) return refuse(generation, request.id, "busy");
          const workflowId = match.workflow_id;
          const destination = match.destination;
          const requestId = clientUuid();
          const choice: ChooseRequest = {
            field: request.field,
            multiple: request.multiple,
            task: null,
            projectName: match.project_name,
            destination,
            requestId,
            start: async () => {
              const task = await current.current.actions.automatic.mutateAsync({
                artifactId: config.artifactId,
                requestId,
                workflowId,
                destination,
              });
              if (load.current.generation !== generation) return null;
              config.select(task.id);
              return task;
            },
          };
          waiting.current = { id: request.id, generation, choice };
          setChoosing(choice);
          return;
        }
      }
      if (!displayed) return refuse(generation, request.id, "no_task");
      const task = queryClient.getQueryData<AppTask>(qk.appTasks.detail(displayed.id)) ?? displayed;
      if (request.op === "open") {
        const file = taskFile(task, request.file);
        if (file === null || !file.available || file.presented === null) {
          return refuse(generation, request.id, "unknown_file");
        }
        if (request.download) {
          try {
            await presentedFileAccess(file.presented, file.presented.path).download();
          } catch {
            return refuse(generation, request.id, "failed");
          }
          return reply(generation, request.id, null);
        }
        if (!asking.take("file")) return refuse(generation, request.id, "busy");
        setOpening(file);
        return reply(generation, request.id, null);
      }
      if (!task.can_continue) return refuse(generation, request.id, "read_only");
      const { actions: changes } = current.current;
      if (request.op === "save") {
        if (stateBytes(request.state) > MAX_STATE_BYTES) {
          return refuse(generation, request.id, "too_large");
        }
        try {
          const saved = await changes.saveState.mutateAsync({
            taskId: task.id,
            state: request.state,
            version: task.state_version,
            confirmed: request.confirmed,
          });
          return reply(generation, request.id, { state_version: saved.state_version });
        } catch (error) {
          const status = error instanceof ApiError ? error.status : 0;
          return refuse(generation, request.id, status === 409 ? "conflict" : "failed");
        }
      }
      if (request.op === "remove") {
        if (!currentInputs(task, taskFile(task, request.file)?.field ?? "").has(request.file)) {
          return refuse(generation, request.id, "unknown_file");
        }
        try {
          await changes.removeInput.mutateAsync({ task, fileId: request.file });
          return reply(generation, request.id, null);
        } catch {
          return refuse(generation, request.id, "failed");
        }
      }
      if (!current.current.fileFields.has(request.field)) {
        return refuse(generation, request.id, "invalid");
      }
      if (!asking.take("file")) return refuse(generation, request.id, "busy");
      const choice = { field: request.field, multiple: request.multiple, task };
      waiting.current = { id: request.id, generation, choice };
      setChoosing(choice);
    },
    [asking, reply, refuse, queryClient],
  );

  useEffect(() => {
    if (!enabled) return;
    const listen = (event: MessageEvent) => {
      if (taskHelloFrom(event, frame.current, nonce)) {
        load.current.listening = true;
        told.current = JSON.stringify(snapshot);
        post(taskMessage(nonce, snapshot));
        return;
      }
      const request = taskRequestFrom(event, frame.current, nonce);
      if (request !== null) void handle(request, load.current.generation);
    };
    window.addEventListener("message", listen);
    return () => window.removeEventListener("message", listen);
  }, [enabled, frame, nonce, snapshot, post, handle]);

  /** The person chose files, or closed the dialog (`null`): the page hears which. */
  const finishChoosing = useCallback(
    (choice: ChooseRequest, files: AppTaskFile[] | null) => {
      const asked = waiting.current;
      if (asked === null || asked.choice !== choice) return;
      waiting.current = null;
      setChoosing(null);
      asking.release("file");
      if (files === null) refuse(asked.generation, asked.id, "cancelled");
      else reply(asked.generation, asked.id, files.map(pageFile));
    },
    [asking, reply, refuse],
  );

  const closeOpening = useCallback(() => {
    setOpening(null);
    asking.release("file");
  }, [asking]);

  /** The frame loaded again: the page that asked is gone, and the new one has not said hello. */
  const onLoad = useCallback(() => {
    load.current = { generation: load.current.generation + 1, listening: false };
    told.current = null;
    const asked = waiting.current;
    if (asked !== null) finishChoosing(asked.choice, null);
  }, [finishChoosing]);

  return { choosing, finishChoosing, opening, closeOpening, onLoad };
}
