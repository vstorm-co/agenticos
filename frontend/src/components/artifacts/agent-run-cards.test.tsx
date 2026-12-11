import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentRunCards } from "./agent-run-cards";
import type { AgentRunView } from "@/hooks/use-artifact-actions";
import type { PresentedFile } from "@/lib/presented-file";
import type { ArtifactActionRun } from "@/types/artifact";

const answerParkedRun = vi.fn();
vi.mock("@/lib/agent-presence-api", () => ({
  answerParkedRun: (...args: unknown[]) => answerParkedRun(...args),
}));
const download = vi.fn();
const presentedFileAccess = vi.fn((_file: PresentedFile, _path: string) => ({ download }));
vi.mock("@/lib/presented-file", () => ({
  presentedFileAccess: (file: PresentedFile, path: string) => presentedFileAccess(file, path),
}));
vi.mock("@/components/files/file-viewer", () => ({
  FileViewer: ({ file, onClose }: { file: { name: string }; onClose: () => void }) => (
    <div role="dialog" aria-label={file.name}>
      <button onClick={onClose}>Close viewer</button>
    </div>
  ),
}));
// The carousel has its own tests: here it answers every question it is given at once,
// and counts how often a fresh one was mounted.
const prompts = { mounted: 0 };
vi.mock("@/components/ui", async (importOriginal) => {
  const { useState } = await import("react");
  return {
    ...(await importOriginal<typeof import("@/components/ui")>()),
    QuestionPrompt: function Prompt({
      questions,
      disabled,
      onComplete,
    }: {
      questions: { question: string }[];
      disabled: boolean;
      onComplete: (answers: { answer: string; selected?: string[]; skipped: boolean }[]) => void;
    }) {
      useState(() => ++prompts.mounted);
      return (
        <button
          disabled={disabled}
          onClick={() =>
            onComplete(
              questions.map((asked, index) =>
                index === 0
                  ? { answer: "", selected: ["Q1"], skipped: false }
                  : { answer: `about ${asked.question}`, skipped: false },
              ),
            )
          }
        >
          Answer {questions.length}
        </button>
      );
    },
  };
});
const toastError = vi.fn();
vi.mock("sonner", () => ({ toast: { error: (...args: unknown[]) => toastError(...args) } }));

const SUMMARY: PresentedFile = {
  origin: { kind: "project", project_id: "p1" },
  path: "out/summary.pdf",
  name: "summary.pdf",
  size: 12,
};

const ASKING: ArtifactActionRun = {
  status: "awaiting_answer",
  finished: false,
  paused: true,
  run_path: "/chat?id=c1",
  output_text: null,
  output_structured: null,
  error_message: null,
  agent_run_id: "run-9",
  conversation_id: "c1",
  questions: [
    { tool_call_id: "a", questions: [{ question: "Which quarter?", allow_custom: true }] },
    {
      tool_call_id: "b",
      questions: [
        { question: "Which region?", allow_custom: true },
        { question: "Which team?", allow_custom: true },
      ],
    },
  ],
  results: [],
};

function cards(run: ArtifactActionRun, handlers = { onAnswered: vi.fn(), onDismiss: vi.fn() }) {
  const runs: AgentRunView[] = [{ runId: "req1", name: "Reviewer", run }];
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const tree = (shown: AgentRunView[]) => (
    <QueryClientProvider client={client}>
      <AgentRunCards runs={shown} {...handlers} />
    </QueryClientProvider>
  );
  const { rerender } = render(tree(runs));
  const show = (next: ArtifactActionRun) =>
    rerender(tree([{ runId: "req1", name: "Reviewer", run: next }]));
  return { ...handlers, show };
}

describe("an App's agent run, above the page", () => {
  beforeEach(() => {
    answerParkedRun.mockReset();
    download.mockReset();
    toastError.mockReset();
  });

  it("asks its questions and sends every answer under its own call to the same run", async () => {
    answerParkedRun.mockResolvedValue(undefined);
    const { onAnswered, onDismiss } = cards(ASKING);
    expect(screen.getByRole("region", { name: "Run of Reviewer" })).toBeInTheDocument();
    expect(screen.getByText("Has a question for you")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open conversation" })).toHaveAttribute(
      "href",
      "/chat?id=c1",
    );
    // A run still going is not closed from here.
    expect(screen.queryByRole("button", { name: "Close" })).toBeNull();

    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Answer 3" })));
    expect(answerParkedRun).toHaveBeenCalledWith("run-9", {
      a: [{ selected: ["Q1"], answer: "", skipped: false }],
      b: [
        { selected: [], answer: "about Which region?", skipped: false },
        { selected: [], answer: "about Which team?", skipped: false },
      ],
    });
    expect(onAnswered).toHaveBeenCalledOnce();
    expect(onDismiss).not.toHaveBeenCalled();
  });

  it("starts a fresh form for the next round of questions on the same run", () => {
    const { show } = cards(ASKING);
    const before = prompts.mounted;

    show({ ...ASKING });
    expect(prompts.mounted).toBe(before);

    show({
      ...ASKING,
      questions: [
        { tool_call_id: "c", questions: [{ question: "Which month?", allow_custom: true }] },
      ],
    });
    expect(prompts.mounted).toBe(before + 1);
  });

  it("says when an answer was not sent", async () => {
    answerParkedRun.mockRejectedValue(new Error("409"));
    cards(ASKING);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Answer 3" })));
    expect(toastError).toHaveBeenCalledWith("Your answer was not sent. Try again.");
  });

  it("opens and downloads the files it presented where they are kept, and closes once done", async () => {
    const { onDismiss } = cards({
      ...ASKING,
      status: "completed",
      finished: true,
      paused: false,
      questions: [],
      results: [SUMMARY],
      conversation_id: null,
    });
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Answer/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Open conversation" })).toBeNull();
    expect(screen.getByText("Files it presented")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(screen.getByRole("dialog", { name: "summary.pdf" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close viewer" }));
    expect(screen.queryByRole("dialog")).toBeNull();

    download.mockResolvedValue(undefined);
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Download summary.pdf" })),
    );
    expect(presentedFileAccess).toHaveBeenLastCalledWith(SUMMARY, "out/summary.pdf");
    expect(download).toHaveBeenCalledOnce();

    download.mockRejectedValue(new Error("gone"));
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Download summary.pdf" })),
    );
    expect(toastError).toHaveBeenCalledWith("The file could not be downloaded.");

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it("reads any status it does not know as not finished well, with its first error line", () => {
    cards({
      ...ASKING,
      status: "budget_exceeded",
      finished: true,
      paused: false,
      error_message: "Budget gone",
      questions: undefined,
      results: undefined,
    });
    expect(screen.getByText("Did not finish")).toBeInTheDocument();
    expect(screen.getByText("Budget gone")).toBeInTheDocument();
  });
});
