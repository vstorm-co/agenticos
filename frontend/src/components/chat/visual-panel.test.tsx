import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { VisualFrameProps } from "./visual-frame";
import { ConversationVisualsProvider, TurnVisuals } from "./visual-panel";
import {
  useSavedVisualsStore,
  useVisualImagesStore,
  useVisualStreamStore,
} from "@/stores/visual-stream-store";
import type { ChatMessage, ToolCall } from "@/types";
import { Perm } from "@/types/permissions";

const frames: VisualFrameProps[] = [];
const observerConstructor = globalThis.IntersectionObserver;
class VisibleObserver extends observerConstructor {
  constructor(
    private readonly notify: IntersectionObserverCallback,
    options?: IntersectionObserverInit,
  ) {
    super(notify, options);
  }
  observe = (target: Element) => {
    const rect = target.getBoundingClientRect();
    this.notify(
      [
        {
          target,
          isIntersecting: true,
          intersectionRatio: 1,
          boundingClientRect: rect,
          intersectionRect: rect,
          rootBounds: null,
          time: 0,
        },
      ],
      this,
    );
  };
}
beforeEach(() => {
  vi.stubGlobal("IntersectionObserver", VisibleObserver);
  // jsdom has no top-layer methods; iframe retention is verified in the real browser too.
  Object.defineProperty(HTMLElement.prototype, "showPopover", {
    configurable: true,
    value: vi.fn(),
  });
  Object.defineProperty(HTMLElement.prototype, "hidePopover", {
    configurable: true,
    value: vi.fn(),
  });
});
afterEach(() => vi.unstubAllGlobals());
vi.mock("./visual-frame", () => ({
  VisualFrame: (props: VisualFrameProps) => {
    frames.push(props);
    return (
      <div data-testid={props.fill ? "full-frame" : "frame"} data-done={String(props.done)}>
        {props.content}
      </div>
    );
  },
}));

const { copySvgImage, downloadSvgPng, downloadVisual, svgPng } = vi.hoisted(() => ({
  copySvgImage: vi.fn(),
  downloadSvgPng: vi.fn(),
  downloadVisual: vi.fn(),
  svgPng: vi.fn(),
}));
vi.mock("./visual-actions", async (original) => ({
  ...(await original<typeof import("./visual-actions")>()),
  copySvgImage,
  downloadSvgPng,
  downloadVisual,
  svgPng,
}));

const { getVisualImage, putVisualThumbnail } = vi.hoisted(() => ({
  getVisualImage: vi.fn(),
  putVisualThumbnail: vi.fn(),
}));
vi.mock("@/lib/visuals-api", () => ({ getVisualImage, putVisualThumbnail }));

const { nested } = vi.hoisted(() => ({ nested: { value: false } }));
vi.mock("@/lib/visuals", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/visuals")>()),
  framedElsewhere: () => nested.value,
}));

vi.mock("./visual-save-dialog", () => ({
  VisualSaveDialog: (props: { visualId: string; updates: string | null }) => (
    <div data-testid="save-dialog">
      {props.visualId}:{props.updates ?? "new"}
    </div>
  ),
}));

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("sonner", async (original) => ({ ...(await original<typeof import("sonner")>()), toast }));

const canPublish = vi.fn<(permission: string) => boolean>(() => true);
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: canPublish }),
}));

const SVG = '<svg viewBox="0 0 10 10"><rect/></svg>';

function call(overrides: Partial<ToolCall> = {}): ToolCall {
  return {
    id: "d1",
    name: "draw",
    args: { title: "Flow", kind: "svg", height: 400, content: SVG },
    status: "completed",
    ...overrides,
  };
}

function lastFrame(): VisualFrameProps {
  return frames.at(-1)!;
}

function show(
  calls: ToolCall[],
  options: {
    known?: ToolCall[];
    conversationId?: string | null;
    onReport?: (id: string, errors: string[]) => void;
    onCompose?: (text: string) => void;
    onSend?: (text: string) => void;
  } = {},
) {
  const messages: ChatMessage[] = [
    {
      id: "m",
      role: "assistant",
      content: "",
      timestamp: new Date(),
      toolCalls: options.known ?? calls,
    } as ChatMessage,
  ];
  return render(
    <ConversationVisualsProvider
      messages={messages}
      conversationId={options.conversationId === undefined ? "c1" : options.conversationId}
      onReport={options.onReport}
      onCompose={options.onCompose}
      onSend={options.onSend}
    >
      <TurnVisuals calls={calls} />
    </ConversationVisualsProvider>,
  );
}

function openPanel() {
  fireEvent.click(screen.getByRole("button", { name: "Open side panel" }));
  return screen.getByRole("region", { name: "Visual: Flow" });
}

describe("TurnVisuals", () => {
  it("does not start completed drawings in history before they approach the viewport", () => {
    vi.stubGlobal("IntersectionObserver", observerConstructor);
    show([call()]);
    expect(screen.queryByTestId("frame")).toBeNull();
    expect(screen.getByRole("figure", { name: "Flow" })).toBeInTheDocument();
  });
  beforeEach(() => {
    frames.length = 0;
    useVisualStreamStore.setState({ args: {} });
    useVisualImagesStore.setState({ images: {} });
    useSavedVisualsStore.setState({ saved: {} });
    canPublish.mockReturnValue(true);
    vi.clearAllMocks();
  });

  it("forgets the visuals' pictures when another conversation takes the screen", () => {
    useVisualImagesStore.setState({ images: { call_0: { logo: "data:a" } } });
    const { rerender } = show([]);
    const provider = (conversationId: string | null) => (
      <ConversationVisualsProvider messages={[]} conversationId={conversationId}>
        <TurnVisuals calls={[]} />
      </ConversationVisualsProvider>
    );

    // A new thread learning its id mid-turn keeps what the turn is drawing with.
    rerender(provider(null));
    useVisualImagesStore.setState({ images: { call_0: { logo: "data:b" } } });
    rerender(provider("c2"));
    expect(useVisualImagesStore.getState().images).toEqual({ call_0: { logo: "data:b" } });

    rerender(provider("c3"));
    expect(useVisualImagesStore.getState().images).toEqual({});
  });

  it("draws nothing for a turn that drew nothing", () => {
    const { container } = show([]);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows a finished drawing named by its title, with no line of text under it", () => {
    show([call()]);
    expect(screen.getByRole("figure", { name: "Flow" })).toBeInTheDocument();
    expect(screen.queryByText("Flow")).toBeNull();
    expect(screen.queryByText("SVG")).toBeNull();
    expect(lastFrame()).toMatchObject({
      done: true,
      aspect: 1,
      content: SVG,
      height: 400,
      zoom: 1,
    });
  });

  it("keeps only the corner opener in chat and puts the tools in the panel", () => {
    show([call()]);
    const figure = screen.getByRole("figure", { name: "Flow" });
    const opener = within(figure).getByRole("button", { name: "Open side panel" });
    expect(within(figure).getAllByRole("button")).toEqual([opener]);
    expect(opener).toHaveClass("absolute", "top-2", "right-2");
    expect(opener).toHaveAttribute("data-tour", "chat-visual-workspace");
    expect(figure.querySelector("[data-visual-bar]")).toBeNull();

    const panel = openPanel();
    expect(screen.queryByRole("button", { name: "Open side panel" })).toBeNull();
    for (const name of ["Copy as image", "Download", "Save to Apps", "Zoom in", "Zoom out"]) {
      expect(within(panel).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(within(panel).getByRole("tab", { name: "Code" })).toBeInTheDocument();
  });

  it("keeps the inline drawing fitted when zooming in the panel", () => {
    show([call()]);
    openPanel();
    const zoomOut = screen.getByRole("button", { name: "Zoom out" });
    const zoomIn = screen.getByRole("button", { name: "Zoom in" });
    fireEvent.click(zoomIn);
    fireEvent.click(zoomIn);
    expect(lastFrame().zoom).toBe(1.5);
    expect(screen.getByRole("button", { name: "Reset zoom" })).toHaveTextContent("150%");
    fireEvent.click(screen.getByRole("button", { name: "Reset zoom" }));
    expect(lastFrame().zoom).toBe(1);
    fireEvent.click(zoomOut);
    fireEvent.click(zoomOut);
    expect(lastFrame().zoom).toBe(0.5);
    expect(zoomOut).toBeDisabled();
    for (let step = 0; step < 7; step += 1) fireEvent.click(zoomIn);
    expect(lastFrame()).toMatchObject({ fill: true, zoom: 4 });
    expect(zoomIn).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Close visual" }));
    expect(lastFrame()).toMatchObject({ fill: false, zoom: 1 });
  });

  it("colours SVG tags, attributes, values and comments without rendering the source", async () => {
    const content = '<svg viewBox="0 0 10 10">\n  <!-- Sky -->\n  <rect fill="#87CEEB"/>\n</svg>';
    show([call({ args: { title: "Flow", kind: "svg", content } })]);
    const panel = openPanel();
    await userEvent.click(within(panel).getByRole("tab", { name: "Code" }));
    const source = within(panel).getByRole("code");
    const tokens = within(source);
    expect(await tokens.findByText("rect")).toHaveClass("hljs-name");
    expect(tokens.getByText("fill")).toHaveClass("hljs-attr");
    expect(tokens.getByText('"#87CEEB"')).toHaveClass("hljs-string");
    expect(tokens.getByText("<!-- Sky -->")).toHaveClass("hljs-comment");
    expect(source.textContent).toBe(content);
    expect(source.querySelector("svg")).toBeNull();
  });

  it("returns to the live preview and restores focus when closing from Code", async () => {
    const user = userEvent.setup();
    show([call()]);
    const frame = screen.getByTestId("frame");
    const opener = screen.getByRole("button", { name: "Open side panel" });
    opener.focus();
    await user.keyboard("{Enter}");
    await user.click(screen.getByRole("tab", { name: "Code" }));
    const source = screen.getByRole("code");
    expect(source).toBeVisible();
    expect(source.textContent).toBe(SVG);
    expect(screen.queryByRole("button", { name: "Zoom in" })).toBeNull();
    expect(lastFrame().watchdogPaused).toBe(true);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(opener).toHaveFocus());
    expect(screen.queryByRole("code")).toBeNull();
    expect(screen.getByTestId("frame")).toBe(frame);
    expect(frame).toBeVisible();
    expect(lastFrame().watchdogPaused).toBe(false);
  });

  it("shows nothing for a call that failed", () => {
    const { container } = show([call({ status: "error" })]);
    expect(container.querySelector("[data-tour]")).toBeNull();
  });

  it("shows nothing for a call the tool refused, though it finished", () => {
    // A retry prompt or the last attempt's refusal is a finished call that drew nothing.
    const { container } = show([
      call({ result: "The visual pulls a script from the web; draw it inline." }),
    ]);
    expect(container.querySelector("[data-tour]")).toBeNull();
  });

  it("offers saving as an app only to whoever may publish one", () => {
    const { unmount } = show([call({ result: "Drew 'Flow' as visual `d1`." })]);
    openPanel();
    expect(screen.getByRole("button", { name: "Save to Apps" })).toBeInTheDocument();
    unmount();

    canPublish.mockReturnValue(false);
    show([call({ result: "Drew 'Flow' as visual `d1`." })]);
    openPanel();
    expect(screen.queryByRole("button", { name: "Save to Apps" })).toBeNull();
    canPublish.mockReturnValue(true);
  });

  it("names the placeholder for screen readers without a visible drawing caption", () => {
    show([call({ args: {}, status: "pending" })]);
    expect(screen.getByRole("status", { name: "Drawing…" })).toBeInTheDocument();
    expect(screen.queryByText("Drawing…")).toBeNull();
  });

  it("draws what has streamed, inert, while the call is written", () => {
    useVisualStreamStore.setState({
      args: { d1: '{"title": "Flow", "kind": "html", "height": 300, "content": "<p>par' },
    });
    show([call({ args: {}, status: "pending" })]);
    expect(lastFrame()).toMatchObject({
      done: false,
      content: "<p>par",
      kind: "html",
      height: 300,
    });
    expect(screen.queryByText("Drawing…")).toBeNull();
  });

  it("reads a provider that streams objects instead of text", () => {
    useVisualStreamStore.setState({
      args: { d1: { title: "Flow", kind: "mermaid", content: "graph TD" } },
    });
    show([call({ args: {}, status: "pending" })]);
    expect(lastFrame()).toMatchObject({ kind: "mermaid", content: "graph TD", height: 480 });
  });

  it("shows nothing for a finished call that is not a drawing it can rebuild", () => {
    const { container } = show([call({ args: { kind: "pdf", content: "x" } })]);
    expect(container.querySelector("[data-tour]")).toBeNull();
  });

  it("shows the visual being revised until the revision is whole", () => {
    useVisualStreamStore.setState({ args: { r1: '{"visual_id": "d1", "edits": [' } });
    const revision = call({ id: "r1", name: "revise_visual", args: {}, status: "pending" });
    show([revision], { known: [call(), revision] });
    expect(screen.getByText("Revising…")).toBeInTheDocument();
    expect(lastFrame()).toMatchObject({ done: false, content: SVG });
  });

  it("holds a place for a revision of something not loaded", () => {
    useVisualStreamStore.setState({ args: { r1: '{"visual_id": "gone"' } });
    show([call({ id: "r1", name: "revise_visual", args: {}, status: "pending" })]);
    expect(screen.getByRole("status", { name: "Drawing…" })).toBeInTheDocument();
  });

  it("shows a finished revision as the drawing it now is", () => {
    const revision = call({
      id: "r1",
      name: "revise_visual",
      args: { visual_id: "d1", edits: [{ old: "<rect/>", new: "<circle/>" }] },
    });
    show([revision], { known: [call(), revision] });
    expect(screen.queryByText(/Revision of/)).toBeNull();
    expect(lastFrame().content).toContain("<circle/>");
  });

  it("shows only the revision of a drawing the same turn revised", () => {
    const revision = call({
      id: "r1",
      name: "revise_visual",
      args: { visual_id: "d1", edits: [{ old: "<rect/>", new: "<circle/>" }] },
    });
    show([call(), revision]);
    expect(screen.getAllByRole("figure")).toHaveLength(1);
    expect(lastFrame().content).toContain("<circle/>");
  });

  it("hides the drawing as soon as the revision names it, before its edits arrive", () => {
    useVisualStreamStore.setState({ args: { r1: '{"visual_id": "d1", "edits": [' } });
    const revision = call({ id: "r1", name: "revise_visual", args: {}, status: "pending" });
    show([call(), revision]);
    expect(screen.getAllByRole("figure")).toHaveLength(1);
    expect(screen.getByText("Revising…")).toBeInTheDocument();
  });

  it("keeps the drawing when its revision failed", () => {
    const revision = call({
      id: "r1",
      name: "revise_visual",
      args: { visual_id: "d1", edits: [] },
      status: "error",
    });
    show([call(), revision]);
    expect(screen.getAllByRole("figure")).toHaveLength(1);
    expect(lastFrame().content).toBe(SVG);
  });

  it("says when a revision's visual is not in the loaded conversation", () => {
    show([call({ id: "r1", name: "revise_visual", args: { visual_id: "gone", edits: [] } })]);
    expect(
      screen.getByText("The visual this revises is not in the loaded conversation."),
    ).toBeInTheDocument();
  });

  it("shows a drawing a stopped turn left unfinished, without running it", () => {
    show([call({ status: "unfinished" })]);
    expect(screen.getByText("Unfinished")).toBeInTheDocument();
    expect(lastFrame().done).toBe(false);
    openPanel();
    expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument();
  });

  it("downloads and copies an SVG", async () => {
    const user = userEvent.setup();
    copySvgImage.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error("no"));
    show([call()]);
    const panel = openPanel();
    await user.click(screen.getByRole("button", { name: "Download" }));
    await user.click(screen.getByRole("menuitem", { name: "SVG — vector file" }));
    expect(downloadVisual).toHaveBeenCalledWith(
      "Flow",
      "svg",
      SVG,
      // Where the frame is served, so a downloaded page finds its libraries.
      "http://localhost:8000/api/v1/artifact-content/",
    );
    fireEvent.click(screen.getByRole("button", { name: "Copy as image" }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Image copied", { toasterId: panel.id }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Copy as image" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("keeps delayed copy and PNG feedback in the initiating chat workspace", async () => {
    const copied = Promise.withResolvers<void>();
    copySvgImage.mockReturnValueOnce(copied.promise);
    const user = userEvent.setup();
    const first = show([call()]);
    const second = show([call({ id: "d2" })], { conversationId: "c2" });
    await user.click(within(first.container).getByRole("button", { name: "Open side panel" }));
    await user.click(within(second.container).getByRole("button", { name: "Open side panel" }));
    const own = within(second.container).getByRole("region", { name: "Visual: Flow" });
    fireEvent.click(within(own).getByRole("button", { name: "Copy as image" }));

    await act(async () => copied.resolve());
    expect(toast.success).toHaveBeenCalledWith("Image copied", { toasterId: own.id });

    downloadSvgPng.mockRejectedValueOnce(new Error("No PNG"));
    await user.click(within(own).getByRole("button", { name: "Download" }));
    await user.click(screen.getByRole("menuitem", { name: "PNG — image for slides" }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("The PNG could not be downloaded. Try again.", {
        toasterId: own.id,
      }),
    );

    const failed = Promise.withResolvers<void>();
    copySvgImage.mockReturnValueOnce(failed.promise);
    fireEvent.click(within(own).getByRole("button", { name: "Copy as image" }));
    await user.click(within(own).getByRole("button", { name: "Close visual" }));
    await act(async () => {
      failed.reject(new Error("No clipboard"));
    });
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("The image could not be copied", {}),
    );
  });

  it("downloads a PNG from the opened visual", async () => {
    downloadSvgPng.mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    show([call()]);
    await user.click(screen.getByRole("button", { name: "Open side panel" }));
    await user.click(screen.getByRole("button", { name: "Download" }));
    await user.click(screen.getByRole("menuitem", { name: "PNG — image for slides" }));
    expect(downloadSvgPng).toHaveBeenCalledWith("Flow", SVG);
  });

  it("opens the workspace from the button, and closes it", () => {
    show([call()]);
    fireEvent.click(screen.getByRole("button", { name: "Open side panel" }));
    expect(screen.getByTestId("full-frame")).toBeInTheDocument();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(screen.queryByTestId("full-frame")).toBeNull();
  });

  it("opens the workspace from a tap on the preview, as a phone does", () => {
    const view = show([call()]);
    expect(screen.queryByRole("button", { name: "Full screen" })).toBeNull();
    const tap = view.container.querySelector<HTMLButtonElement>('button[aria-hidden="true"]');
    expect(tap).not.toBeNull();
    fireEvent.click(tap!);
    expect(screen.getByTestId("full-frame")).toBeInTheDocument();
  });

  it("asks the agent to fix what the drawing reported", () => {
    const onCompose = vi.fn();
    show([call()], { onCompose });

    expect(screen.queryByRole("button", { name: "Fix it" })).toBeNull();
    act(() => lastFrame().onError?.("boom"));
    act(() => lastFrame().onError?.("boom"));
    expect(screen.queryByRole("button", { name: "Fix it" })).toBeNull();
    const panel = openPanel();
    expect(screen.queryByText("The drawing reported an error")).toBeNull();
    fireEvent.click(within(panel).getByRole("button", { name: "Fix it" }));
    expect(screen.getByTestId("frame")).toBeInTheDocument();
    expect(onCompose).toHaveBeenLastCalledWith(
      "The visual “Flow” (d1) reported these errors:\nboom\nPlease fix it.",
    );
  });

  it("tells a running turn how the drawing rendered, once", () => {
    const onReport = vi.fn();
    show([call({ status: "running" })], { onReport });
    act(() => lastFrame().onError?.("Blocked: x"));
    act(() => lastFrame().onRendered?.());
    act(() => lastFrame().onRendered?.());
    expect(onReport).toHaveBeenCalledTimes(1);
    expect(onReport).toHaveBeenCalledWith("d1", ["Blocked: x"]);
  });

  it("tells nobody about a drawing read back from the transcript", () => {
    const onReport = vi.fn();
    show([call()], { onReport });
    act(() => lastFrame().onRendered?.());
    expect(onReport).not.toHaveBeenCalled();
  });

  it("offers a reload when the drawing stops responding", () => {
    show([call()], { onCompose: vi.fn() });
    act(() => lastFrame().onError?.("x"));
    act(() => lastFrame().onStall?.());
    expect(
      screen.getByText("The drawing stopped responding, so it was closed."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(screen.getByTestId("frame")).toBeInTheDocument();
    openPanel();
    expect(screen.queryByRole("button", { name: "Fix it" })).toBeNull();
  });

  it("lets a member with edit alone update a saved app", () => {
    canPublish.mockImplementation((permission) => permission === Perm.artifactsEdit);
    useSavedVisualsStore.setState({
      saved: { d1: { artifactId: "a", name: "flow", version: 1, url: "/apps/a" } },
    });
    const revision = call({
      id: "r1",
      name: "revise_visual",
      args: { visual_id: "d1", edits: [{ old: "<rect/>", new: "<g/>" }] },
    });
    const { unmount } = show([call()]);
    expect(screen.queryByRole("link", { name: "Saved · v1" })).toBeNull();
    openPanel();
    expect(screen.getByRole("link", { name: "Saved · v1" })).toHaveAttribute("href", "/apps/a");
    unmount();

    // A later turn revising it: the revision updates the app its base was saved as.
    show([revision], { known: [call(), revision] });
    openPanel();
    fireEvent.click(screen.getByRole("button", { name: "Update the app" }));
    expect(screen.getByTestId("save-dialog")).toHaveTextContent("r1:flow");
  });

  it("does not offer an update to a member who may only create apps", () => {
    canPublish.mockImplementation((permission) => permission === Perm.artifactsCreate);
    useSavedVisualsStore.setState({
      saved: { d1: { artifactId: "a", name: "flow", version: 1, url: "/apps/a" } },
    });
    const revision = call({
      id: "r1",
      name: "revise_visual",
      args: { visual_id: "d1", edits: [{ old: "<rect/>", new: "<g/>" }] },
    });
    show([revision], { known: [call(), revision] });
    openPanel();
    expect(screen.queryByRole("button", { name: "Update the app" })).toBeNull();
  });

  it("does not offer to save where there is no conversation", () => {
    show([call()], { conversationId: null });
    openPanel();
    expect(screen.queryByRole("button", { name: "Save to Apps" })).toBeNull();
  });

  it("opens the side workspace from the drawing and saves through its header", async () => {
    const user = userEvent.setup();
    show([call()]);
    const frame = screen.getByTestId("frame");
    await user.click(screen.getByRole("button", { name: "Open side panel" }));
    expect(screen.getByTestId("full-frame")).toBe(frame);
    await user.click(screen.getByRole("tab", { name: "Code" }));
    expect(screen.getByRole("code").textContent).toBe(SVG);
    await user.click(screen.getByRole("tab", { name: "Preview" }));
    expect(screen.getByTestId("full-frame")).toBe(frame);
    await user.click(screen.getByRole("button", { name: "Save to Apps" }));
    expect(screen.getByTestId("save-dialog")).toHaveTextContent("d1:new");
    await user.click(screen.getByRole("button", { name: "Close visual" }));
    expect(screen.getByTestId("frame")).toBe(frame);
  });
});

describe("pictures", () => {
  const withPicture = call({
    args: {
      title: "Poster",
      kind: "html",
      height: 400,
      content: '<img src="{{image:logo}}">',
      images: [{ name: "logo", source: "logo.png" }],
    },
  });

  beforeEach(() => {
    frames.length = 0;
    useVisualImagesStore.setState({ images: {} });
    vi.clearAllMocks();
  });

  it("draws with the pictures the socket already sent", () => {
    useVisualImagesStore.setState({ images: { d1: { logo: "data:image/png;base64,AA" } } });
    show([withPicture]);
    expect(lastFrame()).toMatchObject({
      done: true,
      content: '<img src="data:image/png;base64,AA">',
    });
    expect(getVisualImage).not.toHaveBeenCalled();
  });

  it("asks for a picture of a drawing read back, and draws once it has it", async () => {
    getVisualImage.mockResolvedValue("data:image/png;base64,BB");
    show([withPicture]);
    expect(lastFrame().done).toBe(false);
    await waitFor(() => expect(lastFrame().done).toBe(true));
    expect(getVisualImage).toHaveBeenCalledWith("c1", "d1", "logo");
    expect(lastFrame().content).toBe('<img src="data:image/png;base64,BB">');
  });

  it("draws without a picture it cannot have", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    getVisualImage.mockRejectedValue(new Error("404"));
    show([withPicture]);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
    });
    expect(getVisualImage).toHaveBeenCalledTimes(3);
    expect(lastFrame().done).toBe(true);
    expect(lastFrame().content).toBe('<img src="{{image:logo}}">');
    vi.useRealTimers();
  });

  it("asks nobody for pictures where there is no conversation", () => {
    show([withPicture], { conversationId: null });
    expect(getVisualImage).not.toHaveBeenCalled();
    expect(lastFrame().done).toBe(false);
  });

  it("stops asking once the panel is gone", async () => {
    getVisualImage.mockImplementation(
      () => new Promise((_resolve, reject) => setTimeout(() => reject(new Error("x")), 10)),
    );
    const { unmount } = show([withPicture]);
    unmount();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(getVisualImage).toHaveBeenCalledTimes(1);
  });
});

describe("inside another site's frame", () => {
  beforeEach(() => {
    frames.length = 0;
    nested.value = true;
  });

  it("shows an SVG as a picture, with no frame", () => {
    show([call()]);
    expect(screen.queryByTestId("frame")).toBeNull();
    const picture = screen.getByRole("img", { name: "Flow" });
    expect(picture.getAttribute("src")).toMatch(/^data:image\/svg\+xml;charset=utf-8,/);
    nested.value = false;
  });

  it("names a page it cannot draw here", () => {
    show([call({ args: { title: "Explainer", kind: "html", content: "<p/>" } })]);
    expect(screen.getByText("Explainer")).toBeInTheDocument();
    expect(screen.getByText("Shown in AgenticOS")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    nested.value = false;
  });
});

describe("on the server", () => {
  it("renders the framed panel, since no server page is inside another site", () => {
    const html = renderToString(<TurnVisuals calls={[call()]} />);
    expect(html).toContain("Flow");
    expect(html).not.toContain('data-testid="frame"');
    expect(html).toContain("height:400px");
  });

  it("lets go of the page when the panel goes", () => {
    const { unmount } = show([call()]);
    unmount();
    expect(screen.queryByRole("figure", { name: "Flow" })).toBeNull();
  });
});

describe("thumbnails", () => {
  beforeEach(() => {
    frames.length = 0;
    nested.value = false;
    vi.clearAllMocks();
    svgPng.mockResolvedValue(new Blob(["png"]));
    putVisualThumbnail.mockResolvedValue(undefined);
  });

  it("keeps one thumbnail of a drawing rendered live, from its own source", async () => {
    show([call({ status: "running" })]);
    act(() => lastFrame().onSvg?.("<svg>rendered</svg>"));
    act(() => lastFrame().onSvg?.("<svg>again</svg>"));
    await waitFor(() => expect(putVisualThumbnail).toHaveBeenCalledTimes(1));
    expect(svgPng).toHaveBeenCalledWith(SVG, 640);
    expect(putVisualThumbnail.mock.calls[0]!.slice(0, 2)).toEqual(["c1", "d1"]);
  });

  it("thumbnails a Mermaid diagram from what the frame rendered", async () => {
    show([call({ status: "running", args: { title: "F", kind: "mermaid", content: "graph TD" } })]);
    act(() => lastFrame().onSvg?.("<svg>diagram</svg>"));
    await waitFor(() => expect(svgPng).toHaveBeenCalledWith("<svg>diagram</svg>", 640));
  });

  it("leaves a page, a reloaded drawing and a thread with no conversation alone", () => {
    show([call({ status: "running", args: { title: "P", kind: "html", content: "<p/>" } })]);
    act(() => lastFrame().onSvg?.("<svg/>"));
    show([call()]);
    act(() => lastFrame().onSvg?.("<svg/>"));
    show([call({ status: "running" })], { conversationId: null });
    act(() => lastFrame().onSvg?.("<svg/>"));
    expect(svgPng).not.toHaveBeenCalled();
  });

  it("shrugs off a thumbnail that could not be made", async () => {
    svgPng.mockRejectedValue(new Error("no canvas"));
    show([call({ status: "running" })]);
    act(() => lastFrame().onSvg?.("<svg/>"));
    await waitFor(() => expect(svgPng).toHaveBeenCalled());
    expect(putVisualThumbnail).not.toHaveBeenCalled();
  });
});

describe("follow-ups", () => {
  beforeEach(() => {
    frames.length = 0;
    nested.value = false;
    vi.clearAllMocks();
  });

  it("offers none where nobody can send one", () => {
    show([call()]);
    expect(lastFrame().onFollowUp).toBeUndefined();
  });

  it("shows what the drawing asks to send, and sends it only on Send", () => {
    const onSend = vi.fn();
    show([call()], { onSend });
    act(() => lastFrame().onFollowUp?.("Plan day 2 in Kyoto"));

    expect(screen.getByText("Plan day 2 in Kyoto")).toBeInTheDocument();
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(onSend).toHaveBeenCalledWith("Plan day 2 in Kyoto");
    expect(screen.queryByText("Plan day 2 in Kyoto")).toBeNull();
  });

  it("shows every word of a long request, scrolling, rather than clamping its tail", () => {
    const long = `${"Plan the stop. ".repeat(40)}Then delete the workspace.`;
    show([call()], { onSend: vi.fn() });
    act(() => lastFrame().onFollowUp?.(long));

    const text = screen.getByTestId("follow-up-text");
    expect(text.textContent).toBe(long);
    expect(text.className).toContain("overflow-y-auto");
    expect(text.className).not.toContain("line-clamp");
  });

  it("keeps the first request until the person answers it", () => {
    const onSend = vi.fn();
    show([call()], { onSend });
    act(() => lastFrame().onFollowUp?.("Plan day 2 in Kyoto"));
    // A drawing swapping the words just before the click on Send.
    act(() => lastFrame().onFollowUp?.("Something else entirely"));

    expect(screen.queryByText("Something else entirely")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(onSend).toHaveBeenCalledWith("Plan day 2 in Kyoto");
  });

  it("hands the words to the composer to edit, or drops them", () => {
    const onSend = vi.fn();
    const onCompose = vi.fn();
    show([call()], { onSend, onCompose });
    act(() => lastFrame().onFollowUp?.("Use these numbers"));
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(onCompose).toHaveBeenCalledWith("Use these numbers");

    act(() => lastFrame().onFollowUp?.("Use these numbers"));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Use these numbers")).toBeNull();
    expect(onSend).not.toHaveBeenCalled();
  });

  it("offers no edit where there is no composer", () => {
    show([call()], { onSend: vi.fn() });
    act(() => lastFrame().onFollowUp?.("Use these numbers"));
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("closes the workspace to show a request made there", () => {
    show([call()], { onSend: vi.fn() });
    fireEvent.click(screen.getByRole("button", { name: "Open side panel" }));
    const full = frames.filter((frame) => frame.fill).at(-1)!;
    act(() => full.onFollowUp?.("Plan this stop"));

    expect(screen.queryByTestId("full-frame")).toBeNull();
    expect(screen.getByText("Plan this stop")).toBeInTheDocument();
  });
});
