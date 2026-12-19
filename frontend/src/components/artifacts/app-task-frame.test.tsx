import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ArtifactFrame } from "./artifact-frame";
import type { OpenTask } from "@/hooks/use-artifact-actions";
import { apiClient } from "@/lib/api-client";
import { getAppTask } from "@/lib/app-tasks-api";
import * as presentedFile from "@/lib/presented-file";
import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { appTaskFileFixture, appTaskFixture } from "@/test-utils/app-task";
import type { AppTask, AppTaskFile } from "@/types/app-task";
import type { ArtifactActionView, ArtifactVersion } from "@/types/artifact";

/**
 * What the console does with the App task open beside a page (#3712).
 *
 * The page's script is untrusted, as it is for runs: it hears only what it may
 * know of the task, asks by message, and every change is made as the person
 * through the task's own routes - or refused with a code the page words itself.
 */

const useArtifactViewMock = vi.fn();
vi.mock("@/hooks/use-artifacts", () => ({
  useArtifactView: (...args: unknown[]) => useArtifactViewMock(...args),
  useArtifactData: () => ({
    data: undefined,
    error: null,
    isError: false,
    isFetching: false,
    dataUpdatedAt: 0,
    errorUpdatedAt: 0,
    refetch: vi.fn(),
  }),
  useArtifactReasons: () => ({ data: undefined, refetch: vi.fn() }),
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

const REVIEW: ArtifactActionView = {
  workflow_id: "w1",
  name: "Review contract",
  label: "Review",
  fields: [
    {
      name: "contract",
      label: "Contract",
      type: "file",
      required: true,
      description: null,
      options: [],
    },
    { name: "note", label: null, type: "text", required: false, description: null, options: [] },
  ],
};

function viewOf() {
  return {
    isLoading: false,
    dataUpdatedAt: 1,
    data: {
      url: "https://x/c/t",
      nonce: "n1",
      live: false,
      injected: false,
      version: { id: "v1" } as ArtifactVersion,
      actions_enabled: true,
      actions: [REVIEW],
    },
  };
}

const CONTRACT = appTaskFileFixture();
const RESULT = appTaskFileFixture({
  id: "r1",
  role: "deliverable",
  field: null,
  filename: "summary.md",
  workflow_run_id: "run0",
});
const TASK = appTaskFixture({ state: { step: 1 }, inputs: [CONTRACT], deliverables: [RESULT] });
const OPEN: OpenTask = { task: TASK, projectName: "Legal" };

function ObserveTask({ task }: { task: AppTask }) {
  useQuery({
    queryKey: qk.appTasks.detail(task.id),
    queryFn: () => getAppTask(task.id),
    initialData: task,
    staleTime: Infinity,
  });
  return null;
}

function page(
  task: OpenTask | null = OPEN,
  onTaskRun?: (taskId: string) => void,
  observe = false,
  onAutomaticTask?: (id: string) => void,
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (open: OpenTask | null) => (
    <QueryClientProvider client={client}>
      {observe && open && <ObserveTask task={open.task} />}
      <ArtifactFrame
        artifactId="a1"
        versionId={null}
        title="Q3 page"
        task={open}
        onTaskRun={onTaskRun}
        onAutomaticTask={onAutomaticTask}
      />
    </QueryClientProvider>
  );
  const view = render(tree(task));
  const frame = screen.getByTitle("Q3 page") as HTMLIFrameElement;
  const post = vi.spyOn(frame.contentWindow!, "postMessage").mockImplementation(() => {});
  fireEvent.load(frame);
  const sent = () => post.mock.calls.map(([message]) => message as Record<string, unknown>);
  const replies = () => sent().filter((message) => message.type === "agenticos:task-reply");
  const snapshots = () => sent().filter((message) => message.type === "agenticos:task");
  return {
    ...view,
    frame,
    sent,
    replies,
    snapshots,
    rerenderWith: (open: OpenTask | null) => view.rerender(tree(open)),
  };
}

function say(frame: HTMLIFrameElement, data: unknown, source: unknown = frame.contentWindow) {
  act(() => {
    window.dispatchEvent(
      new MessageEvent("message", { data, source: source as MessageEventSource }),
    );
  });
}

const hello = (frame: HTMLIFrameElement) => say(frame, { type: "agenticos:task-hello", n: "n1" });

async function settle() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function ask(frame: HTMLIFrameElement, body: Record<string, unknown>) {
  say(frame, { type: "agenticos:task-request", n: "n1", id: "q1", ...body });
  await settle();
}

describe("the App task beside a page", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    useArtifactViewMock.mockReturnValue(viewOf());
  });

  it.each([false, true])(
    "confirms the Project and uploads only for the same frame (reload %s)",
    async (reload) => {
      const destination = {
        project_id: "p1",
        root: "Mailings",
        group_by: "product",
        layout: "flat",
        collision: "timestamp",
      };
      const view = viewOf();
      useArtifactViewMock.mockReturnValue({
        ...view,
        data: {
          ...view.data,
          actions: [{ ...REVIEW, destination, project_name: "Product launches" }],
        },
      });
      const pending = Promise.withResolvers<typeof TASK>();
      const post = vi.spyOn(apiClient, "post").mockReturnValue(pending.promise);
      const upload = vi.spyOn(apiClient, "upload").mockResolvedValue(CONTRACT);
      const select = vi.fn();
      const { frame, replies } = page(null, undefined, false, select);
      await ask(frame, { op: "choose", field: "contract", multiple: false });
      await ask(frame, { id: "another", op: "choose", field: "contract", multiple: false });
      expect(replies().at(-1)).toMatchObject({ id: "another", ok: false, reason: "busy" });
      expect(screen.getByText("Product launches")).toBeInTheDocument();
      expect(screen.getByText("/{product}")).toBeInTheDocument();
      expect(post).not.toHaveBeenCalled();
      const picker = document.querySelector<HTMLInputElement>('input[type="file"]')!;
      fireEvent.change(picker, {
        target: { files: [new File(["%PDF"], "annex.pdf", { type: "application/pdf" })] },
      });
      await act(async () => fireEvent.click(screen.getByRole("button", { name: "Add 1 file" })));
      await settle();
      expect(post).toHaveBeenCalledWith("/apps/a1/tasks", {
        request_id: expect.any(String),
        workflow_id: "w1",
        destination,
      });
      if (reload) fireEvent.load(frame);
      pending.resolve(TASK);
      await settle();
      if (reload) {
        expect(select).not.toHaveBeenCalled();
        expect(upload).not.toHaveBeenCalled();
        expect(replies()).toHaveLength(1);
        return;
      }
      expect(select).toHaveBeenCalledWith("t1");
      expect(upload).toHaveBeenCalledWith("/app-tasks/t1/inputs", expect.any(FormData));
      expect(replies().at(-1)).toMatchObject({ ok: true });
    },
  );
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.clearAllMocks();
  });

  describe("what the page hears", () => {
    it("hears nothing until it says it listens, then the task without where its files are kept", () => {
      const { frame, snapshots } = page();
      expect(snapshots()).toEqual([]);
      hello(frame);
      expect(snapshots()).toHaveLength(1);
      const task = snapshots()[0]?.task as Record<string, unknown>;
      expect(task).toMatchObject({
        id: "t1",
        destination: { kind: "project", project: "Legal", folder: TASK.folder },
        state: { step: 1 },
        inputs: [expect.objectContaining({ id: "f1", name: "contract.pdf", field: "contract" })],
        results: [expect.objectContaining({ id: "r1", run_id: "run0" })],
      });
      expect(JSON.stringify(task)).not.toContain("Review/Q3/contract.pdf");
    });

    it("hears null with no task, and the task again whenever it changes", () => {
      const { frame, snapshots, rerenderWith } = page(null);
      hello(frame);
      expect(snapshots().at(-1)?.task).toBeNull();
      rerenderWith(OPEN);
      expect(snapshots().at(-1)?.task).toMatchObject({ id: "t1" });
      rerenderWith({ ...OPEN });
      expect(snapshots()).toHaveLength(2);
    });

    it("ignores a hello from another window or under another nonce", () => {
      const { frame, snapshots } = page();
      say(frame, { type: "agenticos:task-hello", n: "n1" }, window);
      say(frame, { type: "agenticos:task-hello", n: "n0" });
      expect(snapshots()).toEqual([]);
    });
  });

  describe("saving answers", () => {
    it("saves them against the version last read, as the person", async () => {
      const put = vi.spyOn(apiClient, "put").mockResolvedValue({ ...TASK, state_version: 2 });
      const { frame, replies } = page();
      await ask(frame, { op: "save", state: { step: 2 }, confirmed: true });
      expect(put).toHaveBeenCalledWith("/app-tasks/t1/state", {
        state: { step: 2 },
        version: 1,
        confirmed: true,
      });
      expect(replies()).toEqual([
        { type: "agenticos:task-reply", n: "n1", id: "q1", ok: true, value: { state_version: 2 } },
      ]);
    });

    it("calls a teammate's newer save a conflict, never overwriting it", async () => {
      vi.spyOn(apiClient, "put").mockRejectedValue(new ApiError(409, "Changed"));
      const { frame, replies } = page();
      await ask(frame, { op: "save", state: { step: 2 } });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "conflict" });
    });

    it("refuses answers too large to keep, without asking the server", async () => {
      const put = vi.spyOn(apiClient, "put");
      const { frame, replies } = page();
      await ask(frame, { op: "save", state: { blob: "x".repeat(64 * 1024) } });
      expect(put).not.toHaveBeenCalled();
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "too_large" });
    });

    it("refuses with no task open, or one the person may only read", async () => {
      const put = vi.spyOn(apiClient, "put");
      const none = page(null);
      await ask(none.frame, { op: "save", state: {} });
      expect(none.replies().at(-1)).toMatchObject({ ok: false, reason: "no_task" });
      none.unmount();

      const readOnly = page({ ...OPEN, task: { ...TASK, can_continue: false } });
      await ask(readOnly.frame, { op: "save", state: {} });
      expect(readOnly.replies().at(-1)).toMatchObject({ ok: false, reason: "read_only" });
      expect(put).not.toHaveBeenCalled();
    });
  });

  describe("files", () => {
    it("asks the person for files only for a field the page's actions declare", async () => {
      const { frame, replies } = page();
      await ask(frame, { op: "choose", field: "salary", multiple: false });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "invalid" });
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("tells the page the person closed the dialog, and is busy while it is open", async () => {
      const { frame, replies } = page();
      await ask(frame, { op: "choose", field: "contract", multiple: false });
      expect(screen.getByRole("dialog", { name: "Choose a file" })).toBeInTheDocument();
      say(frame, {
        type: "agenticos:task-request",
        n: "n1",
        id: "q2",
        op: "choose",
        field: "contract",
      });
      await settle();
      expect(replies().at(-1)).toMatchObject({ id: "q2", ok: false, reason: "busy" });
      fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
      await settle();
      expect(replies().at(-1)).toMatchObject({ id: "q1", ok: false, reason: "cancelled" });
    });

    it("adds what the person uploads as the task's input and tells the page its name and id", async () => {
      const added = appTaskFileFixture({ id: "f2", filename: "annex.pdf", byte_size: 9 });
      const upload = vi.spyOn(apiClient, "upload").mockResolvedValue(added);
      const { frame, replies } = page();
      await ask(frame, { op: "choose", field: "contract", multiple: false });
      const picker = document.querySelector<HTMLInputElement>('input[type="file"]');
      const file = new File(["%PDF"], "annex.pdf", { type: "application/pdf" });
      fireEvent.change(picker!, { target: { files: [file] } });
      await act(async () => fireEvent.click(screen.getByRole("button", { name: "Add 1 file" })));
      await settle();
      expect(upload).toHaveBeenCalledWith("/app-tasks/t1/inputs", expect.any(FormData));
      const form = upload.mock.calls[0]?.[1] as FormData;
      expect(form.get("field")).toBe("contract");
      expect(replies().at(-1)).toEqual({
        type: "agenticos:task-reply",
        n: "n1",
        id: "q1",
        ok: true,
        value: [
          {
            id: "f2",
            name: "annex.pdf",
            content_type: "application/pdf",
            size: 9,
            available: true,
            field: "contract",
          },
        ],
      });
    });

    it("finishes file selection after the task cache can accept the new input", async () => {
      const added = appTaskFileFixture({ id: "f2", filename: "annex.pdf" });
      vi.spyOn(apiClient, "upload").mockResolvedValue(added);
      const refresh = Promise.withResolvers<AppTask>();
      vi.spyOn(apiClient, "get").mockReturnValue(refresh.promise);
      const { frame, replies } = page(OPEN, undefined, true);
      await ask(frame, { op: "choose", field: "contract", multiple: false });
      const picker = document.querySelector<HTMLInputElement>('input[type="file"]')!;
      const file = new File(["%PDF"], "annex.pdf", { type: "application/pdf" });
      fireEvent.change(picker, { target: { files: [file] } });
      fireEvent.click(screen.getByRole("button", { name: "Add 1 file" }));
      await settle();
      expect(replies()).toEqual([]);

      refresh.resolve({ ...TASK, inputs: [added] });
      await settle();
      expect(replies().at(-1)).toMatchObject({ ok: true, value: [{ id: "f2" }] });

      say(frame, {
        type: "agenticos:run",
        n: "n1",
        id: "run-after-file",
        action: "w1",
        input: { contract: "f2" },
      });
      await settle();
      expect(screen.getByRole("dialog")).toHaveTextContent("annex.pdf");
    });

    it("ignores an upload that finishes after its picker has been replaced", async () => {
      const late = Promise.withResolvers<AppTaskFile>();
      vi.spyOn(apiClient, "upload").mockReturnValue(late.promise);
      const { frame, replies } = page();
      await ask(frame, { id: "first", op: "choose", field: "contract", multiple: false });
      const picker = document.querySelector<HTMLInputElement>('input[type="file"]')!;
      const file = new File(["%PDF"], "late.pdf", { type: "application/pdf" });
      fireEvent.change(picker, { target: { files: [file] } });
      fireEvent.click(screen.getByRole("button", { name: "Add 1 file" }));
      await settle();
      fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
      await settle();
      expect(replies().at(-1)).toMatchObject({ id: "first", ok: false, reason: "cancelled" });

      await ask(frame, { id: "second", op: "choose", field: "contract", multiple: false });
      late.resolve(appTaskFileFixture({ id: "f2", filename: "late.pdf" }));
      await settle();

      expect(screen.getByRole("dialog", { name: "Choose a file" })).toBeVisible();
      expect(replies()).toHaveLength(1);
    });

    it("drops the answer to a page that loaded again since it asked", async () => {
      const { frame, replies } = page();
      await ask(frame, { op: "choose", field: "contract", multiple: false });
      fireEvent.load(frame);
      await settle();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(replies()).toEqual([]);
    });

    it("takes out only a current input of the task", async () => {
      const remove = vi.spyOn(apiClient, "delete").mockResolvedValue(undefined);
      const { frame, replies } = page();
      await ask(frame, { op: "remove", file: "r1" });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "unknown_file" });
      await ask(frame, { op: "remove", file: "f1" });
      expect(remove).toHaveBeenCalledWith("/app-tasks/t1/inputs/f1");
      expect(replies().at(-1)).toMatchObject({ ok: true, value: null });
    });

    it("opens a file in the console's viewer, one question to the person at a time", async () => {
      vi.spyOn(apiClient, "get").mockResolvedValue({
        scope: "project",
        backend: "state",
        items: [],
      });
      const { frame, replies } = page();
      await ask(frame, { op: "open", file: "f1" });
      expect(replies().at(-1)).toMatchObject({ ok: true, value: null });
      await settle();
      expect(screen.getByRole("dialog", { name: /contract\.pdf/ })).toBeInTheDocument();
      say(frame, { type: "agenticos:task-request", n: "n1", id: "q2", op: "open", file: "f1" });
      await settle();
      expect(replies().at(-1)).toMatchObject({ id: "q2", ok: false, reason: "busy" });
      fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
      await settle();
      expect(screen.queryByRole("dialog")).toBeNull();
      await ask(frame, { op: "choose", field: "contract", multiple: false });
      expect(screen.getByRole("dialog", { name: "Choose a file" })).toBeInTheDocument();
    });

    it("downloads a file, and says when it could not", async () => {
      const download = vi
        .fn<() => Promise<void>>()
        .mockResolvedValueOnce(undefined)
        .mockRejectedValueOnce(new Error("gone"));
      vi.spyOn(presentedFile, "presentedFileAccess").mockReturnValue({
        download,
      } as unknown as ReturnType<typeof presentedFile.presentedFileAccess>);
      const { frame, replies } = page();
      await ask(frame, { op: "open", file: "f1", download: true });
      expect(replies().at(-1)).toMatchObject({ ok: true, value: null });
      await ask(frame, { op: "open", file: "f1", download: true });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "failed" });
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("says when taking an input out failed", async () => {
      vi.spyOn(apiClient, "delete").mockRejectedValue(new Error("offline"));
      const { frame, replies } = page();
      await ask(frame, { op: "remove", file: "f1" });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "failed" });
    });

    it("opens only a file of the task that is still there", async () => {
      const gone = appTaskFileFixture({ id: "g1", available: false });
      const { frame, replies } = page({ ...OPEN, task: { ...TASK, inputs: [CONTRACT, gone] } });
      await ask(frame, { op: "open", file: "nope" });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "unknown_file" });
      await ask(frame, { op: "open", file: "g1" });
      expect(replies().at(-1)).toMatchObject({ ok: false, reason: "unknown_file" });
    });
  });

  describe("a run with a file field", () => {
    const RUN = {
      type: "agenticos:run",
      n: "n1",
      id: "r1",
      action: "w1",
      input: { contract: "f1" },
    };
    const rejected = (sent: () => Record<string, unknown>[]) =>
      sent().filter((message) => message.event === "rejected");

    it("is refused with no task open to take the file from", async () => {
      const { frame, sent } = page(null);
      say(frame, RUN);
      expect(rejected(sent)).toEqual([expect.objectContaining({ reason: "no_task" })]);
    });

    it("is refused when the file is not one of the task's current inputs", async () => {
      const { frame, sent } = page();
      say(frame, { ...RUN, input: { contract: "r1" } });
      expect(rejected(sent)).toEqual([
        expect.objectContaining({
          reason: "invalid_input",
          problems: [{ field: "contract", kind: "file" }],
        }),
      ]);
    });

    it("is refused in a task the person may only read", async () => {
      const { frame, sent } = page({ ...OPEN, task: { ...TASK, can_continue: false } });
      say(frame, RUN);
      expect(rejected(sent)).toEqual([expect.objectContaining({ reason: "no_task" })]);
    });

    it("has its task read again each time its run moves", async () => {
      vi.spyOn(apiClient, "post").mockResolvedValue({ run_id: "run1", status: "pending" });
      vi.spyOn(apiClient, "get").mockResolvedValue({
        status: "running",
        finished: false,
        paused: false,
        run_path: null,
        output_text: null,
        output_structured: null,
        error_message: null,
        task_id: "t1",
        files: [],
        delivering: false,
      });
      const onTaskRun = vi.fn();
      const { frame } = page(OPEN, onTaskRun);
      say(frame, RUN);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(500);
      });
      await act(async () => fireEvent.click(screen.getByRole("button", { name: "Run" })));
      onTaskRun.mockClear();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      expect(onTaskRun).toHaveBeenCalledWith("t1");
    });

    it("says where its files go, and starts in the task under one key", async () => {
      const start = vi
        .spyOn(apiClient, "post")
        .mockResolvedValue({ run_id: "run1", status: "pending" });
      vi.spyOn(apiClient, "get").mockResolvedValue(new Promise(() => {}));
      const { frame, sent } = page();
      say(frame, RUN);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(500);
      });
      expect(screen.getByText("contract.pdf")).toBeInTheDocument();
      expect(
        screen.getByText(/Files are saved in .*Legal.*, folder .*Contract review\/Q3/),
      ).toBeInTheDocument();
      await act(async () => fireEvent.click(screen.getByRole("button", { name: "Run" })));
      expect(start).toHaveBeenCalledWith("/apps/a1/versions/v1/actions/w1/runs", {
        input: { contract: "f1" },
        task_id: "t1",
        idempotency_key: expect.any(String),
      });
      expect(sent().filter((message) => message.event === "progress")).toEqual([
        expect.objectContaining({ task_id: "t1", files: [], delivering: false }),
      ]);
    });
  });
});
