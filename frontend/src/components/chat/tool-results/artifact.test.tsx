import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PublishedArtifactResult, parsePublishedArtifact, publishedApps } from "./artifact";

let seen = true;
vi.mock("@/components/artifacts/artifact-thumbnail", () => ({
  useSeen: () => seen,
}));
vi.mock("@/components/artifacts/artifact-frame", () => ({
  ArtifactFrame: ({ artifactId, versionId }: { artifactId: string; versionId: string }) => (
    <span data-testid="app-frame">{`${artifactId}@${versionId}`}</span>
  ),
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

describe("PublishedArtifactResult", () => {
  it("shows the version this run published, live, and opens it in a new tab", () => {
    seen = true;
    render(<PublishedArtifactResult data={DATA} />);
    const link = screen.getByRole("link", { name: "Open in a new tab" });
    expect(link).toHaveAttribute("href", "/apps/a1?version=v%203");
    // A new tab, so the conversation stays where it was.
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("Version 3")).toBeInTheDocument();
    // The page itself, of that version, not of whatever the link shows today.
    expect(screen.getByTestId("app-frame")).toHaveTextContent("a1@v 3");
  });

  it("runs no page before the card comes near the screen", () => {
    seen = false;
    render(<PublishedArtifactResult data={DATA} />);
    expect(screen.getByRole("region", { name: "Weekly report" })).toBeInTheDocument();
    expect(screen.queryByTestId("app-frame")).not.toBeInTheDocument();
  });

  it("says when nothing changed and no version was added", () => {
    seen = true;
    render(<PublishedArtifactResult data={{ ...DATA, versionId: "v3", unchanged: true }} />);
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

describe("the looks compared by ?app=", () => {
  const show = (variant: string) => {
    window.sessionStorage.clear();
    window.history.replaceState(null, "", `/chat?app=${variant}`);
    return render(<PublishedArtifactResult data={DATA} />);
  };

  it("names the app on a card that opens it, with no page inside the chat", () => {
    show("card");
    expect(screen.queryByTestId("app-frame")).toBeNull();
    expect(screen.getByRole("link", { name: /Open the app/ })).toHaveAttribute(
      "href",
      expect.stringContaining("/apps/a1"),
    );
    window.history.replaceState(null, "", "/chat");
  });

  it("draws a small picture of the page beside its name", () => {
    show("tile");
    expect(screen.getByTestId("app-frame").closest("[inert]")).not.toBeNull();
    window.history.replaceState(null, "", "/chat");
  });

  it("shows the top of the page until asked for the whole of it", async () => {
    const view = show("peek");
    const window_ = view.container.querySelector(".h-48");
    expect(window_).toContainElement(screen.getByTestId("app-frame"));
    await userEvent.click(screen.getByRole("button", { name: /Show the whole app/ }));
    expect(view.container.querySelector(".h-\\[32rem\\]")).not.toBeNull();
    window.history.replaceState(null, "", "/chat");
  });
});
