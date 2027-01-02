import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { useOrgStore } from "@/stores";
import type { ActionRequest } from "@/types";

import { ToolApprovalDialog } from "./tool-approval-dialog";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});

const TABLE = {
  id: "t-1",
  name: "Suppliers",
  columns: [
    { id: "c-name", label: "Name", type: "text", required: false, archived: false },
    { id: "c-note", label: "State", type: "text", required: false, archived: false },
  ],
};
const RECORD = {
  id: "r-1",
  table_id: "t-1",
  revision: 3,
  values: { "c-name": "Lumena", "c-note": "New" },
};

/** Answers by path; anything else is a 404 as a reader without access gets. */
const answers: Record<string, unknown> = {};

function mount(actionRequests: ActionRequest[], mayRemember = false) {
  const onDecisions = vi.fn();
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <ToolApprovalDialog
        actionRequests={actionRequests}
        reviewConfigs={[]}
        onDecisions={onDecisions}
        mayRemember={mayRemember}
      />
    </QueryClientProvider>,
  );
  return onDecisions;
}

const update = (
  values: Record<string, unknown>,
  over: Partial<ActionRequest> = {},
): ActionRequest => ({
  id: "a-1",
  tool_call_id: "call-1",
  tool_name: "agenticos_update_virtual_table_record",
  args: { table_id: "t-1", record_id: "r-1", update: { expected_revision: 3, values } },
  platform_call: true,
  can_remember: true,
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1" });
  for (const key of Object.keys(answers)) delete answers[key];
  answers["/me/permissions"] = {
    organization_id: "org-1",
    role: "owner",
    is_app_admin: false,
    permissions: [{ permission: "approvals:decide", scope: "all" }],
  };
  answers["/tables/t-1"] = TABLE;
  answers["/tables/t-1/records/r-1"] = RECORD;
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    const answer = answers[path.split("?")[0]!];
    if (answer === undefined) throw new Error(`no access to ${path}`);
    return answer;
  });
});

describe("one write a person can take back", () => {
  it("asks about the cell in the table's own words, as it is and as it would be", async () => {
    mount([update({ "c-note": "Active" })]);
    expect(await screen.findByText("Change “Lumena”?")).toBeInTheDocument();
    expect(screen.getByText("New").closest("del")).not.toBeNull();
    expect(screen.getByText("Active").closest("ins")).not.toBeNull();
    expect(
      screen.getByText("Table Suppliers. You can undo it in the record’s history."),
    ).toBeInTheDocument();
  });

  it("says a cell would be cleared rather than set to nothing", async () => {
    mount([update({ "c-note": null })]);
    expect(await screen.findByText("Change “Lumena”?")).toBeInTheDocument();
    expect(screen.getByText("New").closest("del")).not.toBeNull();
    expect(screen.getByText("Empty").closest("ins")).not.toBeNull();
  });

  it("shows every cell before and after when the call writes more than one", async () => {
    mount([update({ "c-note": "Active", "c-name": "Lumena 2" })]);
    expect(await screen.findByText("Change “Lumena”?")).toBeInTheDocument();
    expect(screen.getByText("Lumena").closest("del")).not.toBeNull();
    expect(screen.getByText("Lumena 2").closest("ins")).not.toBeNull();
    expect(screen.getByText("Active").closest("ins")).not.toBeNull();
  });

  it("keeps the call as sent for somebody who cannot read the table", async () => {
    delete answers["/tables/t-1"];
    mount([update({ "c-note": "Active" })]);
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.queryByText(/Lumena/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("r-1")).toBeInTheDocument();
  });

  it("remembers the tool for this chat only once the box is ticked", async () => {
    const onDecisions = mount([update({ "c-note": "Active" })], true);
    const box = await screen.findByRole("checkbox", {
      name: "Do not ask about this tool again in this chat",
    });
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecisions).toHaveBeenLastCalledWith([{ type: "approve" }]);
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecisions).toHaveBeenLastCalledWith([
      { type: "approve", remember_scope: "conversation" },
    ]);
  });

  it("never remembers a refusal", async () => {
    const onDecisions = mount([update({ "c-note": "Active" })], true);
    await userEvent.click(await screen.findByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(onDecisions).toHaveBeenCalledWith([{ type: "reject" }]);
  });

  it("offers no box where the server cannot remember, and no answer without the permission", async () => {
    mount([update({ "c-note": "Active" }, { can_remember: false })], true);
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("says who can decide to somebody who may not", async () => {
    answers["/me/permissions"] = {
      organization_id: "org-1",
      role: "member",
      is_app_admin: false,
      permissions: [{ permission: "agents:run", scope: "all" }],
    };
    mount([update({ "c-note": "Active" })], true);
    expect(await screen.findByText("Change “Lumena”?")).toBeInTheDocument();
    expect(screen.getByText(/needs a permission you do not hold/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("a call that reaches other people", () => {
  const invite = (id: string, email: string, role?: string): ActionRequest => ({
    id,
    tool_call_id: id,
    tool_name: "agenticos_invite_member",
    args: role ? { email, role } : { email },
    platform_call: true,
    always_asks: true,
    may_decide: true,
    may_approve: true,
  });

  it("asks one question about everybody an agent would invite", async () => {
    const onDecisions = mount([invite("a", "ola@x.test", "viewer"), invite("b", "jan@x.test")]);
    expect(await screen.findByText("Invite 2 people to the organization?")).toBeInTheDocument();
    expect(screen.getByText("ola@x.test")).toBeInTheDocument();
    expect(screen.getByText("jan@x.test")).toBeInTheDocument();
    expect(screen.getByText("viewer")).toBeInTheDocument();
    expect(screen.getByText("member")).toBeInTheDocument();
    expect(screen.getByText(/Invitations go out right away/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Invite" }));
    expect(onDecisions).toHaveBeenCalledWith([{ type: "approve" }, { type: "approve" }]);
  });

  it("writes out a character that would hide in an address", async () => {
    mount([invite("a", "ola\u202e@x.test")]);
    expect(await screen.findByText("Invite this person to the organization?")).toBeInTheDocument();
    expect(screen.queryByText("ola\u202e@x.test")).toBeNull();
  });

  it("offers only a refusal to somebody the server would not let approve", async () => {
    mount([{ ...invite("a", "ola@x.test"), may_approve: false }]);
    expect(await screen.findByRole("button", { name: "Don’t invite" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
    expect(screen.getByText(/Only the person this run acts for/)).toBeInTheDocument();
  });

  it("names who gets into what, and falls back to the ids it cannot name", async () => {
    answers["/orgs/org-1/members"] = {
      items: [{ user_id: "u-1", email: "ola@x.test", full_name: "Ola Nowak", role: "member" }],
      total: 1,
    };
    const share: ActionRequest = {
      id: "s",
      tool_call_id: "s",
      tool_name: "agenticos_share_resource",
      args: { kind: "tables", resource_id: "t-1", user_id: "u-1", level: "edit" },
      platform_call: true,
    };
    mount([share]);
    expect(await screen.findByText("Ola Nowak")).toBeInTheDocument();
    expect(screen.getByText("Gets into “Suppliers”")).toBeInTheDocument();

    delete answers["/tables/t-1"];
    mount([{ ...share, args: { ...share.args, resource_id: "t-2" } }]);
    await waitFor(() => expect(screen.getAllByText("t-2").length).toBeGreaterThan(0));
  });

  it("names the agent a publish puts live as the server read it", async () => {
    mount([
      {
        id: "p",
        tool_call_id: "p",
        tool_name: "agenticos_publish_agent",
        args: { agent_id: "ag-1", note: "Shorter answers" },
        context: { agent: "Analyst" },
        platform_call: true,
      },
    ]);
    expect(await screen.findByText("Publish this agent?")).toBeInTheDocument();
    expect(screen.getByText("Analyst")).toBeInTheDocument();
    expect(screen.getByText("Shorter answers")).toBeInTheDocument();
  });
});
