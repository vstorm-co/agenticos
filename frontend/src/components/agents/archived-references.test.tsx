import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { AgentSpec } from "@/types/agents";
import { ArchivedBindingsNote, ArchivedReferences, archivedBindings } from "./archived-references";

const state = vi.hoisted(() => ({
  canRestore: true,
  restore: vi.fn(),
  restoreSkill: vi.fn(),
  restoreConnection: vi.fn(),
  pending: false,
}));
vi.mock("@/hooks/use-skill-archive", () => ({
  useSkillArchive: () => ({ restore: { mutate: state.restoreSkill, isPending: false } }),
}));
vi.mock("@/hooks/use-mcp-connection-archive", () => ({
  useMcpConnectionArchive: () => ({
    restore: { mutate: state.restoreConnection, isPending: false },
  }),
}));
vi.mock("@/hooks/use-kb-archive", () => ({
  useKBCanRestore: () => state.canRestore,
  useKBArchive: () => ({ restore: { mutate: state.restore, isPending: state.pending } }),
}));

const live = { id: "kb-live", name: "Handbook", archived_at: null };
const old = { id: "kb-old", name: "Old policies", archived_at: "2026-11-30T00:00:00Z" };
const spec = {
  collection_ids: ["kb-old", "kb-live", "kb-gone"],
  skill_ids: [],
  mcp_servers: [],
} as unknown as AgentSpec;

beforeEach(() => {
  state.canRestore = true;
  state.restore.mockReset();
});

it("finds the bound bases that are archived, and only those", () => {
  expect(archivedBindings(spec, [live, old])).toEqual([old]);
  expect(archivedBindings({ collection_ids: ["kb-live"] }, [live, old])).toEqual([]);
});

it("says nothing when no bound base is archived", () => {
  const { container } = render(
    <ArchivedReferences
      spec={{ collection_ids: ["kb-live"], skill_ids: [], mcp_servers: [] } as unknown as AgentSpec}
      collections={[live, old]}
      onUnbind={vi.fn()}
      canUnbind
    />,
  );
  expect(container).toBeEmptyDOMElement();
});

it("restores the base or takes it out of the draft", async () => {
  const onUnbind = vi.fn();
  render(
    <ArchivedReferences spec={spec} collections={[live, old]} onUnbind={onUnbind} canUnbind />,
  );

  expect(
    screen.getByText(
      "Knowledge base »Old policies« is archived and is skipped when the agent runs",
    ),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));
  await userEvent.click(screen.getByRole("button", { name: "Unbind" }));

  expect(state.restore).toHaveBeenCalledWith("kb-old");
  expect(onUnbind).toHaveBeenCalledWith({ collection_ids: ["kb-live", "kb-gone"] });
});

it("offers neither action to someone who may do neither", () => {
  state.canRestore = false;
  render(
    <ArchivedReferences spec={spec} collections={[old]} onUnbind={vi.fn()} canUnbind={false} />,
  );
  expect(screen.queryByRole("button")).toBeNull();
});

it("tells the publisher which archived bases stay bound", () => {
  const { container, rerender } = render(
    <ArchivedBindingsNote spec={{ collection_ids: ["kb-live"] }} collections={[live, old]} />,
  );
  expect(container).toBeEmptyDOMElement();

  rerender(<ArchivedBindingsNote spec={spec} collections={[live, old]} />);

  expect(
    screen.getByText(
      "The archived knowledge base Old policies stays bound, and the agent will not search it.",
    ),
  ).toBeVisible();
});

it("restores an archived skill or takes it out of the draft", async () => {
  const onUnbind = vi.fn();
  const skillSpec = {
    collection_ids: [],
    skill_ids: ["sk-old", "sk-live"],
    skill_bindings: [{ skill_id: "sk-old", version_id: "v1" }],
    mcp_servers: [],
  } as unknown as AgentSpec;
  const skills = [
    { id: "sk-old", name: "Old tone", archived_at: "2026-11-30T00:00:00Z", can_edit: true },
    { id: "sk-live", name: "Tone", archived_at: null, can_edit: true },
  ];
  render(
    <ArchivedReferences
      spec={skillSpec}
      collections={[]}
      skills={skills}
      onUnbind={onUnbind}
      canUnbind
    />,
  );

  expect(
    screen.getByText("Skill »Old tone« is archived and is skipped when the agent runs"),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));
  await userEvent.click(screen.getByRole("button", { name: "Unbind" }));

  expect(state.restoreSkill).toHaveBeenCalledWith("sk-old");
  expect(onUnbind).toHaveBeenCalledWith({ skill_ids: ["sk-live"], skill_bindings: [] });
});

it("unbinds an archived skill from a draft that pins no version", async () => {
  const onUnbind = vi.fn();
  const skillSpec = {
    collection_ids: [],
    skill_ids: ["sk-old"],
    mcp_servers: [],
  } as unknown as AgentSpec;
  const skills = [{ id: "sk-old", name: "Old tone", archived_at: "2026-11-30T00:00:00Z" }];
  render(
    <ArchivedReferences
      spec={skillSpec}
      collections={[]}
      skills={skills}
      onUnbind={onUnbind}
      canUnbind
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Unbind" }));
  expect(onUnbind).toHaveBeenCalledWith({ skill_ids: [], skill_bindings: [] });
});

it("offers no restore of a skill the person may not edit, and tells the publisher", () => {
  const skillSpec = {
    collection_ids: [],
    skill_ids: ["sk-old"],
    mcp_servers: [],
  } as unknown as AgentSpec;
  const skills = [{ id: "sk-old", name: "Old tone", archived_at: "2026-11-30T00:00:00Z" }];
  render(
    <>
      <ArchivedReferences
        spec={skillSpec}
        collections={[]}
        skills={skills}
        onUnbind={vi.fn()}
        canUnbind={false}
      />
      <ArchivedBindingsNote spec={skillSpec} collections={[]} skills={skills} />
    </>,
  );

  expect(screen.queryByRole("button")).toBeNull();
  expect(
    screen.getByText("The archived skill Old tone stays bound, and the agent will not load it."),
  ).toBeVisible();
});

it("restores an archived organization connection or unbinds only that connection", async () => {
  const onUnbind = vi.fn();
  const connectionSpec = {
    collection_ids: [],
    skill_ids: [],
    mcp_servers: [
      { account: "organization", connection_id: "c-old" },
      { account: "organization", connection_id: "c-live" },
      { account: "personal", catalog_key: "github" },
    ],
  } as unknown as AgentSpec;
  const connections = [
    { id: "c-old", name: "Old ledger", archived_at: "2026-11-30T00:00:00Z" },
    { id: "c-live", name: "Ledger", archived_at: null },
  ];
  render(
    <>
      <ArchivedReferences
        spec={connectionSpec}
        collections={[]}
        connections={connections}
        canRestoreConnections
        onUnbind={onUnbind}
        canUnbind
      />
      <ArchivedBindingsNote spec={connectionSpec} collections={[]} connections={connections} />
    </>,
  );

  expect(
    screen.getByText(
      "MCP connection »Old ledger« is archived; its tools are skipped when the agent runs",
    ),
  ).toBeVisible();
  expect(
    screen.getByText(
      "The archived MCP connection Old ledger stays bound, and the agent will not use its tools.",
    ),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));
  await userEvent.click(screen.getByRole("button", { name: "Unbind" }));

  expect(state.restoreConnection).toHaveBeenCalledWith("c-old");
  expect(onUnbind).toHaveBeenCalledWith({
    mcp_servers: [
      { account: "organization", connection_id: "c-live" },
      { account: "personal", catalog_key: "github" },
    ],
  });
});

it("keeps the restore of an archived connection for an editor who cannot unbind", () => {
  const connectionSpec = {
    collection_ids: [],
    skill_ids: [],
    mcp_servers: [{ account: "organization", connection_id: "c-old" }],
  } as unknown as AgentSpec;
  render(
    <ArchivedReferences
      spec={connectionSpec}
      collections={[]}
      connections={[{ id: "c-old", name: "Old ledger", archived_at: "2026-11-30T00:00:00Z" }]}
      canRestoreConnections
      onUnbind={vi.fn()}
      canUnbind={false}
    />,
  );

  expect(screen.getByRole("button", { name: "Restore" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Unbind" })).toBeNull();
});

it("tells a reader without mcp:manage about an archived connection, with no Restore", async () => {
  const onUnbind = vi.fn();
  const connectionSpec = {
    collection_ids: [],
    skill_ids: [],
    mcp_servers: [{ account: "organization", connection_id: "c-old" }],
  } as unknown as AgentSpec;
  render(
    <ArchivedReferences
      spec={connectionSpec}
      collections={[]}
      connections={[{ id: "c-old", name: "Old ledger", archived_at: "2026-11-30T00:00:00Z" }]}
      onUnbind={onUnbind}
      canUnbind
    />,
  );

  expect(
    screen.getByText(
      "MCP connection »Old ledger« is archived; its tools are skipped when the agent runs",
    ),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Restore" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Unbind" }));
  expect(onUnbind).toHaveBeenCalledWith({ mcp_servers: [] });
});

it("names what an inline specialist binds and unbinds it from that specialist alone", async () => {
  const onUnbind = vi.fn();
  const researcher = {
    name: "researcher",
    collection_ids: ["kb-old"],
    skill_ids: ["sk-old"],
    skill_bindings: [{ skill_id: "sk-old", state: "main" }],
  };
  const writer = {
    name: "writer",
    collection_ids: ["kb-live"],
    skill_ids: [],
    skill_bindings: [{ skill_id: "sk-live", state: "main" }],
  };
  const delegation = {
    id: "subagents",
    config: { mode: "sync", inline: [researcher, writer] },
    approval: "never",
  };
  const specialistSpec = {
    collection_ids: [],
    skill_ids: [],
    skill_bindings: [],
    mcp_servers: [],
    capabilities: [delegation],
  } as unknown as AgentSpec;
  const skills = [{ id: "sk-old", name: "Old tone", archived_at: "2026-11-30T00:00:00Z" }];
  render(
    <>
      <ArchivedReferences
        spec={specialistSpec}
        collections={[live, old]}
        skills={skills}
        onUnbind={onUnbind}
        canUnbind
      />
      <ArchivedBindingsNote spec={specialistSpec} collections={[live, old]} skills={skills} />
    </>,
  );

  expect(
    screen.getByText("The archived skill Old tone stays bound, and the agent will not load it."),
  ).toBeVisible();
  const [unbindBase, unbindSkill] = screen.getAllByRole("button", { name: "Unbind" }) as [
    HTMLElement,
    HTMLElement,
  ];
  await userEvent.click(unbindBase);
  expect(onUnbind).toHaveBeenLastCalledWith({
    collection_ids: [],
    capabilities: [
      {
        ...delegation,
        config: {
          mode: "sync",
          inline: [{ ...researcher, collection_ids: [] }, writer],
        },
      },
    ],
  });
  await userEvent.click(unbindSkill);
  expect(onUnbind).toHaveBeenLastCalledWith({
    skill_ids: [],
    skill_bindings: [],
    capabilities: [
      {
        ...delegation,
        config: {
          mode: "sync",
          inline: [{ ...researcher, skill_ids: [], skill_bindings: [] }, writer],
        },
      },
    ],
  });
});
