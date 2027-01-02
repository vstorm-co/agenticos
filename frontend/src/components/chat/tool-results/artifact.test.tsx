import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as session from "@/hooks/use-own-session";
import * as motion from "@/hooks/use-reduced-motion";
import * as workspace from "../chat-workspace-context";
import * as shell from "@/hooks/use-shell";
import { ChatAppCard, parsePublishedArtifact, publishedApps } from "./artifact";

vi.mock("@/components/artifacts/artifact-thumbnail", async (original) => ({
  ...(await original<object>()),
  ArtifactThumbnail: () => <span>Cover</span>,
}));

const PUBLISHED = {
  kind: "artifact",
  artifact_id: "a1",
  version_id: "v 3",
  version: 3,
  name: "weekly-report",
  title: "Weekly report",
  url: "https://console.example/apps/a1",
  created: false,
  unchanged: false,
  visibility: "private",
  public: false,
};

describe("parsePublishedArtifact", () => {
  it("reads what the tool returns", () => {
    expect(parsePublishedArtifact(JSON.stringify(PUBLISHED))).toEqual({
      artifactId: "a1",
      versionId: "v 3",
      version: 3,
      title: "Weekly report",
      unchanged: false,
    });
  });

  it("answers null for a refusal, another tool's JSON, and a payload missing its ids", () => {
    expect(parsePublishedArtifact("Reading 'x.html' was refused")).toBeNull();
    expect(parsePublishedArtifact(JSON.stringify({ kind: "generated_image" }))).toBeNull();
    expect(
      parsePublishedArtifact(JSON.stringify({ kind: "artifact", artifact_id: "a1" })),
    ).toBeNull();
    expect(parsePublishedArtifact("null")).toBeNull();
  });

  it("falls back to an empty title rather than the word undefined", () => {
    const { title: _title, ...untitled } = PUBLISHED;
    expect(parsePublishedArtifact(JSON.stringify(untitled))?.title).toBe("");
  });
});

const DATA = {
  artifactId: "a1",
  versionId: "v 3",
  version: 3,
  title: "Weekly report",
  unchanged: false,
};

function card(data: typeof DATA = DATA) {
  return {
    id: "c",
    call: { id: "c", name: "publish_artifact", args: {}, status: "completed" as const },
    published: data,
  };
}
describe("ChatAppCard", () => {
  it("shows the title and opens the pinned version in a new tab", () => {
    render(<ChatAppCard app={card()} />);
    const link = screen.getByRole("link", { name: /Open the app/ });
    expect(link).toHaveAttribute("href", "/apps/a1?version=v%203");
    // A new tab, so the conversation stays where it was.
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("Version 3")).toBeInTheDocument();
    expect(screen.getByText("Weekly report")).toBeVisible();
  });

  it("keeps the app card in the phone webview", () => {
    const phone = vi
      .spyOn(shell, "useShell")
      .mockReturnValue({ platform: "ios", version: "1", window: "main", vibrancy: false });
    try {
      render(<ChatAppCard app={card()} returnTo="/chat?id=866b63c3-92b5-4ac7-82b9-8e97b6f09b9f" />);
      const link = screen.getByRole("link", { name: /Open the app/ });
      expect(link).not.toHaveAttribute("target");
      expect(link.getAttribute("href")).toContain("returnTo=");
    } finally {
      phone.mockRestore();
    }
  });

  it("leaves the document and its thumbnail out of the transcript", () => {
    const { container } = render(<ChatAppCard app={card()} />);
    expect(screen.getByRole("region", { name: "Weekly report" })).toBeInTheDocument();
    expect(container.querySelector("iframe, img")).toBeNull();
  });

  it("says when nothing changed and no version was added", () => {
    render(<ChatAppCard app={card({ ...DATA, versionId: "v3", unchanged: true })} />);
    expect(screen.getByText("Unchanged, still version 3")).toBeInTheDocument();
  });
});

describe("the apps a turn published", () => {
  const published = (artifact: string, version: number) => ({
    id: `${artifact}-${version}`,
    name: "publish_artifact",
    args: {},
    status: "completed" as const,
    result: JSON.stringify({
      kind: "artifact",
      artifact_id: artifact,
      version_id: `${artifact}-v${version}`,
      version,
      title: `App ${artifact}`,
    }),
  });

  it("keeps one card per app, at the last version the turn wrote", () => {
    const apps = publishedApps([
      published("a", 1),
      published("b", 1),
      published("a", 2),
      { id: "x", name: "publish_artifact", args: {}, status: "completed", result: "refused" },
      { id: "y", name: "web_search", args: {}, status: "completed", result: "{}" },
      { id: "z", name: "publish_artifact", args: {}, status: "running" },
    ]);

    expect(apps.map((app) => [app.artifactId, app.version])).toEqual([
      ["b", 1],
      ["a", 2],
    ]);
  });
});

it("finds renamed published apps and ignores an external call using the built-in name", () => {
  const common = {
    id: "app",
    args: {},
    status: "completed" as const,
    result: JSON.stringify(PUBLISHED),
  };
  expect(
    publishedApps([{ ...common, name: "ship_report", tool_id: "publish_artifact" }]),
  ).toHaveLength(1);
  expect(
    publishedApps([
      { ...common, name: "publish_artifact", tool_id: null, presentation_kind: "generic" },
    ]),
  ).toEqual([]);
});

describe("opening an app beside the chat", () => {
  const app = card();
  const host = {
    id: "chat",
    shared: true,
    apps: [app],
    activePanel: null as string | null,
    selectedApp: undefined as typeof app | undefined,
    showApp: vi.fn(),
    close: vi.fn(),
  };
  const animate = vi.fn();
  let panel: HTMLElement;

  beforeEach(() => {
    host.activePanel = null;
    host.selectedApp = undefined;
    vi.spyOn(session, "useOwnSession").mockReturnValue(true);
    vi.spyOn(workspace, "useChatWorkspace").mockReturnValue(
      host as unknown as ReturnType<typeof workspace.useChatWorkspace>,
    );
    vi.stubGlobal("requestAnimationFrame", (run: FrameRequestCallback) => {
      run(0);
      return 0;
    });
    panel = document.createElement("aside");
    panel.id = "chat-panel-apps";
    panel.animate = animate;
    document.body.append(panel);
  });
  afterEach(() => {
    panel.remove();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    animate.mockReset();
    host.showApp.mockReset();
    host.close.mockReset();
  });
  const press = () => fireEvent.click(screen.getByRole("button", { name: /Weekly report/ }));

  it("grows the panel out of the cover that was pressed", () => {
    vi.spyOn(panel, "getBoundingClientRect").mockReturnValue(new DOMRect(500, 0, 400, 800));
    render(<ChatAppCard app={app} />);
    press();
    expect(host.showApp).toHaveBeenCalledWith("c", expect.any(HTMLElement));
    expect(animate).toHaveBeenCalledOnce();
  });

  it("just opens where the panel has no size, is not there, or motion is reduced", () => {
    const { unmount } = render(<ChatAppCard app={app} />);
    press();
    panel.remove();
    press();
    unmount();
    vi.spyOn(motion, "useReducedMotion").mockReturnValue(true);
    render(<ChatAppCard app={app} />);
    press();
    expect(host.showApp).toHaveBeenCalledTimes(3);
    expect(animate).not.toHaveBeenCalled();
  });

  it("closes the panel again from the same card", () => {
    host.activePanel = "apps";
    host.selectedApp = app;
    render(<ChatAppCard app={app} />);
    press();
    expect(host.close).toHaveBeenCalledOnce();
  });
});
