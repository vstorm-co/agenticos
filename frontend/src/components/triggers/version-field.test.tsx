import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { VersionField } from "./version-field";

const versionsQuery = vi.hoisted(() => vi.fn());
beforeEach(() => versionsQuery.mockClear());
vi.mock("@/hooks/use-agents", () => ({
  useAllAgentVersions: (...args: unknown[]) => {
    versionsQuery(...args);
    return {
      versions: [
        { id: "v1", version: 1, note: "Original" },
        { id: "v2", version: 2, note: null },
      ],
      isLoading: false,
    };
  },
}));

function Harness({
  initial = null,
  configurable = true,
}: {
  initial?: string | null;
  configurable?: boolean;
}) {
  const [version, setVersion] = useState<string | null>(initial);
  const [valid, setValid] = useState(true);
  return (
    <>
      <VersionField
        agentId="a1"
        value={version}
        onChange={setVersion}
        onValidChange={setValid}
        canViewConfiguration={configurable}
      />
      <button disabled={!valid}>Save</button>
      <output data-testid="version">{version ?? "following"}</output>
    </>
  );
}

describe("routine version policy", () => {
  it("requires an explicit version before saving a pin and can return to following", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.queryByRole("combobox", { name: "Pinned version" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "Version policy" }));
    await user.click(await screen.findByRole("option", { name: "Pin a published version" }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.click(screen.getByRole("combobox", { name: "Pinned version" }));
    await user.click(await screen.findByRole("option", { name: /v1/ }));
    expect(screen.getByTestId("version")).toHaveTextContent("v1");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    await user.click(screen.getByRole("combobox", { name: "Version policy" }));
    await user.click(await screen.findByRole("option", { name: "Follow published version" }));
    expect(screen.getByTestId("version")).toHaveTextContent("following");
  });

  it("keeps an unavailable recorded pin visible rather than silently choosing latest", async () => {
    render(<Harness initial="missing" />);
    expect(screen.getByRole("combobox", { name: "Pinned version" })).toHaveTextContent(
      "Selected version unavailable",
    );
    expect(screen.getByTestId("version")).toHaveTextContent("missing");
  });
});

it("offers follow only to a chat-only caller without fetching versions", async () => {
  render(<Harness configurable={false} />);
  await userEvent.click(screen.getByRole("combobox", { name: "Version policy" }));
  expect(screen.getByRole("option", { name: "Follow published version" })).toBeVisible();
  expect(screen.queryByRole("option", { name: "Pin a published version" })).not.toBeInTheDocument();
  expect(versionsQuery).not.toHaveBeenCalled();
});

it("preserves a held pin without configuration and changes only on explicit follow", async () => {
  render(<Harness configurable={false} initial="held-pin" />);
  expect(screen.getByTestId("version")).toHaveTextContent("held-pin");
  expect(screen.queryByRole("combobox", { name: "Pinned version" })).not.toBeInTheDocument();
  expect(versionsQuery).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("combobox", { name: "Version policy" }));
  await userEvent.click(screen.getByRole("option", { name: "Follow published version" }));
  expect(screen.getByTestId("version")).toHaveTextContent("following");
});
