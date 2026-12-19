import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ArtifactFindings } from "./artifact-findings";
import type { ArtifactFinding } from "@/types/artifact-scan";

const comment: ArtifactFinding = {
  location: "references/guide.md",
  threat: "html_comment",
  pattern: "html_comment",
  excerpt: "<!-- reviewer note -->",
};

describe("ArtifactFindings", () => {
  it.each([undefined, null, { findings: [], complete: true }])("draws nothing for %s", (scan) => {
    const { container } = render(<ArtifactFindings scan={scan} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("names each finding's kind, where it is and the matched text", () => {
    render(
      <ArtifactFindings
        scan={{
          findings: [comment, { ...comment, threat: "invisible_unicode", excerpt: "U+200B" }],
          complete: true,
        }}
      />,
    );
    expect(screen.getByText("2 passages match attack patterns")).toBeVisible();
    expect(screen.getByText("HTML comment hidden when rendered")).toBeVisible();
    expect(screen.getByText("Invisible characters")).toBeVisible();
    expect(screen.getAllByText("references/guide.md")).toHaveLength(2);
    expect(screen.getByText("U+200B")).toBeVisible();
    expect(screen.queryByText(/Only part of the text was checked/)).not.toBeInTheDocument();
  });

  it("says a scan stopped early even when it found nothing", () => {
    render(<ArtifactFindings scan={{ findings: [], complete: false }} />);
    expect(screen.getByText(/Only part of the text was checked/)).toBeVisible();
    expect(screen.queryByText(/attack pattern/)).not.toBeInTheDocument();
  });

  it("says when the scan did not read or list everything", () => {
    render(<ArtifactFindings scan={{ findings: [comment], complete: false }} />);
    expect(screen.getByText(/Only part of the text was checked/)).toBeVisible();
  });
});
