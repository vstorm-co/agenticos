import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { beforeEach, expect, it, vi } from "vitest";
import { MediaSurfaceContext } from "@/lib/generated-media";
import { useOrgStore } from "@/stores/org-store";
import type { ToolCall } from "@/types";
import { producedCalls, TurnProducedOutputs } from "./turn-produced-outputs";
vi.mock("./tool-results/workspace", () => ({
  WorkspaceFileCard: ({ path }: { path: string }) => <span>{path}</span>,
}));
vi.mock("./tool-results/coding-agent", async () => {
  const original = await vi.importActual<typeof import("./tool-results/coding-agent")>(
    "./tool-results/coding-agent",
  );
  return {
    ...original,
    CodingAgentResult: ({ resultText }: { resultText: string }) => <span>{resultText}</span>,
  };
});

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: null, refusedOrgIds: [] });
});

const call = (name: string, result: unknown, extra: Partial<ToolCall> = {}): ToolCall => ({
  id: name,
  name,
  status: "completed",
  args: {},
  result,
  ...extra,
});
it("shows produced media exactly once outside diagnostic steps", () => {
  const view = render(
    <TurnProducedOutputs
      calls={[
        call(
          "generate_image",
          JSON.stringify({
            kind: "generated_image",
            filename: "image.png",
            prompt: "A lighthouse",
          }),
        ),
        call(
          "generate_speech",
          JSON.stringify({
            kind: "generated_speech",
            filename: "voice.mp3",
            text: "Spoken answer",
          }),
        ),
        call(
          "generate_video",
          JSON.stringify({
            kind: "generated_video",
            filename: "clip.mp4",
            prompt: "Moving clouds",
          }),
        ),
        call(
          "computer_save_screenshot",
          JSON.stringify({
            kind: "desktop_screenshot",
            filename: "screen.png",
            caption: "Saved evidence",
          }),
        ),
      ]}
    />,
  );
  expect(screen.getByRole("img", { name: "A lighthouse" })).toHaveAttribute(
    "src",
    "/api/generated/image.png",
  );
  expect(screen.getByRole("img", { name: "Saved evidence" })).toHaveAttribute(
    "src",
    "/api/generated/screen.png",
  );
  expect(view.container.querySelectorAll("audio")).toHaveLength(1);
  expect(view.container.querySelectorAll("video")).toHaveLength(1);
});
it("shows a picture an agent opened from a document, captioned with its page", () => {
  render(
    <TurnProducedOutputs
      calls={[
        call(
          "view_picture",
          JSON.stringify({
            kind: "document_picture",
            document: "manual.pdf",
            page: 4,
            filename: "abc_picture.png",
            url: "/api/v1/generated/abc_picture.png",
          }),
        ),
        call("view_picture", "No picture 'x' is in the documents"),
      ]}
    />,
  );
  expect(screen.getByRole("img", { name: "manual.pdf, page 4" })).toHaveAttribute(
    "src",
    "/api/generated/abc_picture.png",
  );
});
it("keeps produced workspace files and coding change reports accessible", () => {
  render(
    <TurnProducedOutputs
      calls={[
        call("write_file", "written", { args: { path: "report.md" } }),
        call("edit_file", "edited", { args: { path: "existing.md" } }),
        call(
          "run_coding_agent",
          JSON.stringify({
            kind: "coding_agent",
            harness: "codex",
            access: "edit",
            outcome: "completed",
            answer: "Review these changes",
          }),
        ),
      ]}
    />,
  );
  expect(screen.getByText("report.md")).toBeVisible();
  expect(screen.getByText("existing.md")).toBeVisible();
  expect(screen.getByText(/Review these changes/)).toBeVisible();
});
it("never promotes failed, pending, malformed or generic external data to a visual output", () => {
  const { container } = render(
    <TurnProducedOutputs
      calls={[
        call("write_file", "failed", { status: "error", args: { path: "missing.md" } }),
        call("generate_image", "waiting", { status: "running" }),
        ...["generate_image", "generate_speech", "generate_video", "computer_save_screenshot"].map(
          (name) => call(name, "not media"),
        ),
        call("write_file", "no path"),
        call("edit_file", null),
        call("run_coding_agent", JSON.stringify({ kind: "coding_agent", steps: "invalid" })),
        call("recall", "profile role"),
        call("generate_image", "not native", { presentation_kind: "generic", tool_id: null }),
      ]}
    />,
  );
  expect(container).toBeEmptyDOMElement();
});
it("retains the immutable file source and the registered identity of renamed writes", () => {
  render(
    <TurnProducedOutputs
      fileSource={{ kind: "conversation", id: "source" }}
      calls={[call("save_report", "ok", { tool_id: "write_file", args: { path: "renamed.md" } })]}
    />,
  );
  expect(screen.getByText("renamed.md")).toBeVisible();
});
it("plays generated speech in the selected organization and follows a switch", () => {
  useOrgStore.setState({ activeOrgId: "org-a" });
  const view = render(
    <TurnProducedOutputs
      calls={[
        call(
          "generate_speech",
          JSON.stringify({
            kind: "generated_speech",
            filename: "voice.mp3",
            voice: "marin",
          }),
        ),
      ]}
    />,
  );
  const audio = () => view.container.querySelector("audio");
  expect(audio()).toHaveAttribute("src", "/api/generated/voice.mp3?organization_id=org-a");

  act(() => useOrgStore.setState({ activeOrgId: "org-b" }));
  expect(audio()).toHaveAttribute("src", "/api/generated/voice.mp3?organization_id=org-b");
});

it("uses the hosted surface token for media instead of a private console address", () => {
  useOrgStore.setState({ activeOrgId: "org-a" });
  render(
    <MediaSurfaceContext value={{ kind: "hosted", publicKey: "page" }}>
      <TurnProducedOutputs
        calls={[
          call(
            "computer_save_screenshot",
            JSON.stringify({
              kind: "desktop_screenshot",
              filename: "screen.png",
              caption: "Public evidence",
              token: "scoped",
            }),
          ),
        ]}
      />
    </MediaSurfaceContext>,
  );
  expect(screen.getByRole("img", { name: "Public evidence" })).toHaveAttribute(
    "src",
    "/api/embed/page/generated/screen.png?token=scoped",
  );
});

it("accepts structured media results and keeps an absent output empty", () => {
  render(
    <TurnProducedOutputs
      calls={[
        call("generate_image", {
          kind: "generated_image",
          filename: "structured.png",
          prompt: "Structured image",
        }),
        call("edit_file", undefined),
      ]}
    />,
  );
  expect(screen.getByRole("img", { name: "Structured image" })).toHaveAttribute(
    "src",
    "/api/generated/structured.png",
  );
});

it("keeps repeated writes to one file as a single produced document", () => {
  render(
    <TurnProducedOutputs
      calls={[
        call("write_file", "created", { id: "write", args: { path: "report.md" } }),
        call("edit_file", "edited", { id: "edit", args: { path: "report.md" } }),
      ]}
    />,
  );
  expect(screen.getAllByText("report.md")).toHaveLength(1);
});

it("shows a page published as an App as the App alone, until a later edit changes it", () => {
  const app = JSON.stringify({
    kind: "artifact",
    artifact_id: "a1",
    version_id: "v1",
    version: 1,
    title: "Bill splitter",
  });
  const write = call("write_file", "created", {
    id: "write",
    args: { path: "bill-splitter.html" },
  });
  const publish = call("publish_artifact", app, {
    id: "publish",
    args: { name: "bill-splitter", path: "./bill-splitter.html" },
  });
  const view = render(<TurnProducedOutputs calls={[write, publish]} />);
  expect(view.container).toBeEmptyDOMElement();

  const edit = call("edit_file", "edited", { id: "edit", args: { path: "bill-splitter.html" } });
  view.rerender(<TurnProducedOutputs calls={[write, publish, edit]} />);
  expect(screen.getByText("bill-splitter.html")).toBeInTheDocument();

  const refused = { ...publish, result: "Error: the page is too large" };
  view.rerender(<TurnProducedOutputs calls={[write, refused]} />);
  expect(screen.getByText("bill-splitter.html")).toBeInTheDocument();
});

it("does not show a file card when a completed SDK write reports an explicit failure", () => {
  const view = render(
    <TurnProducedOutputs
      calls={[
        call("write_file", "Error: Permission denied", { args: { path: "never-created.txt" } }),
        call("edit_file", { error: "Failed to edit" }, { args: { path: "not-edited.txt" } }),
      ]}
    />,
  );
  expect(view.container).toBeEmptyDOMElement();
});

function ProducedWorkspaceState() {
  const workspace = useRequiredChatWorkspace();
  return (
    <output aria-label="Produced workspace">
      {workspace.activePanel}:{workspace.environment}
    </output>
  );
}

it("routes registered renamed Computer screenshots to Desktop without guessing from filenames", async () => {
  render(
    <ChatWorkspaceProvider shared conversationId="chat" environmentPanels={["desktop"]}>
      <TurnProducedOutputs
        calls={[
          call(
            "saved evidence",
            { kind: "desktop_screenshot", filename: "capture.png", caption: "Desktop proof" },
            { tool_id: "computer_save_screenshot" },
          ),
          call("generate_image", {
            kind: "generated_image",
            filename: "ordinary_screenshot.png",
            prompt: "Ordinary illustration",
          }),
          call(
            "external screenshot",
            { kind: "desktop_screenshot", filename: "not-native.png", caption: "External" },
            { tool_id: null, presentation_kind: "generic" },
          ),
        ]}
      />
      <ProducedWorkspaceState />
    </ChatWorkspaceProvider>,
  );
  expect(screen.queryByRole("img", { name: "External" })).not.toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Ordinary illustration" })).toHaveAttribute(
    "src",
    "/api/generated/ordinary_screenshot.png",
  );
  await userEvent.click(screen.getByRole("img", { name: "Ordinary illustration" }));
  await userEvent.keyboard("{Escape}");
  expect(screen.getByLabelText("Produced workspace")).not.toHaveTextContent("desktop");
  await userEvent.click(screen.getByRole("button", { name: "Desktop proof" }));
  expect(screen.getByLabelText("Produced workspace")).toHaveTextContent("desktop:desktop");
});

vi.mock("@/components/files", () => ({
  PresentedFileCard: ({ file }: { file: { path: string } }) => <span>presented:{file.path}</span>,
}));

it.each(["present_project_file", "agenticos_present_project_file"])(
  "draws a file from %s once, and no card for a refusal",
  (tool) => {
    const presented = JSON.stringify({
      presented_file: {
        origin: { kind: "project", project_id: "p-1" },
        path: "Quotes/proposal.xlsx",
        name: "proposal.xlsx",
        size: 10,
      },
      note: "shown",
    });
    const fromPlatform = tool === "agenticos_present_project_file";
    const presentation_kind = fromPlatform ? "platform" : null;
    if (fromPlatform) {
      expect(
        producedCalls([
          call(tool, presented),
          call(tool, presented, { presentation_kind: "generic" }),
        ]),
      ).toEqual([]);
    }
    render(
      <TurnProducedOutputs
        calls={[
          call(tool, presented, { id: "a", presentation_kind }),
          call(tool, presented, { id: "b", presentation_kind }),
          call("present_file", "No file exists at that path.", { id: "c" }),
        ]}
      />,
    );
    expect(screen.getAllByText("presented:Quotes/proposal.xlsx")).toHaveLength(1);
  },
);

it("holds the place of media while it is made, and draws it there once it is", () => {
  const making = (name: string, args: Record<string, unknown>) =>
    call(name, undefined, { status: "running", args });
  const picture = making("generate_image", { prompt: "A lighthouse" });
  const clip = making("generate_video", { prompt: "Waves", aspect_ratio: "9:16" });
  const voice = making("generate_speech", { text: "Good morning", voice: "marin" });
  const view = render(<TurnProducedOutputs live calls={[picture, clip, voice]} />);
  const frames = () => [...view.container.querySelectorAll<HTMLElement>("[data-media-frame]")];
  expect(frames()).toHaveLength(2);
  expect(frames()[1]!.style.aspectRatio).toContain("0.5625");
  expect(screen.getByText("A lighthouse")).toBeVisible();
  expect(screen.getByRole("button", { name: "Play" })).toBeDisabled();

  const [held] = frames();
  const done = {
    ...picture,
    status: "completed" as const,
    result: { kind: "generated_image", filename: "image.png", prompt: "A lighthouse" },
  };
  view.rerender(<TurnProducedOutputs live calls={[done, clip, voice]} />);
  expect(frames()[0]).toBe(held);
  expect(screen.getByRole("img", { name: "A lighthouse" })).toBeInTheDocument();

  // A turn that was stopped holds no place for what will never come.
  view.rerender(<TurnProducedOutputs calls={[picture, clip, making("generate_speech", {})]} />);
  expect(view.container).toBeEmptyDOMElement();
});

it("holds a cell for each version of a picture being drawn", () => {
  const version = (id: string) => ({
    ...call("generate_image", undefined, { status: "running" }),
    id,
  });
  const { container } = render(
    <TurnProducedOutputs live calls={[version("one"), version("two")]} />,
  );
  expect(container.querySelectorAll("[data-media-frame]")).toHaveLength(2);
  for (const button of screen.getAllByRole("button")) expect(button).toBeDisabled();
});
