import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as shell from "@/hooks/use-shell";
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
  it("shows a picture of the version this run published, and opens it in a new tab", () => {
    seen = true;
    render(<PublishedArtifactResult data={DATA} />);
    const link = screen.getByRole("link", { name: /Open the app/ });
    expect(link).toHaveAttribute("href", "/apps/a1?version=v%203");
    // A new tab, so the conversation stays where it was.
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("Version 3")).toBeInTheDocument();
    // The page of that version, not of whatever the link shows today - drawn small
    // and inert, a picture to recognise rather than a window to use in the chat.
    expect(screen.getByTestId("app-frame")).toHaveTextContent("a1@v 3");
    expect(screen.getByTestId("app-frame").closest("[inert]")).not.toBeNull();
  });

  it("keeps the app card in the phone webview", () => {
    const phone = vi
      .spyOn(shell, "useShell")
      .mockReturnValue({ platform: "ios", version: "1", window: "main", vibrancy: false });
    try {
      render(
        <PublishedArtifactResult
          data={DATA}
          returnTo="/chat?id=866b63c3-92b5-4ac7-82b9-8e97b6f09b9f"
        />,
      );
      const link = screen.getByRole("link", { name: /Open the app/ });
      expect(link).not.toHaveAttribute("target");
      expect(link.getAttribute("href")).toContain("returnTo=");
    } finally {
      phone.mockRestore();
    }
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
