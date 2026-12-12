import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { OrgAgentsPerChat } from "./org-agents-per-chat";
import type { Organization } from "@/types";

const { can, save } = vi.hoisted(() => ({ can: vi.fn(), save: vi.fn() }));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can }),
  useOrganizations: () => ({ setMaxAgentsPerChat: save }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const org: Organization = {
  id: "org-1",
  name: "Acme",
  slug: "acme",
  avatar_url: null,
  avatar_color: null,
  is_personal: false,
  owner_id: "owner",
  stripe_customer_id: null,
  subscription_tier: "free",
  seats_limit: null,
  monthly_budget_usd: null,
  chat_may_waive_approvals: false,
  public_live_data: false,
  speech_to_text_provider: null,
  speech_to_text_model: null,
  speech_to_text_secret_id: null,
  speech_to_text_language: null,
  dictation_max_seconds: 300,
  max_agents_per_chat: 6,
  created_at: "2026-11-11T00:00:00Z",
  updated_at: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  can.mockReturnValue(true);
  save.mockResolvedValue(org);
});

describe("agents in one chat setting", () => {
  it("hides the control without organization settings permission", () => {
    can.mockReturnValue(false);
    render(<OrgAgentsPerChat org={org} />);
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("shows the current limit and saves the one picked", async () => {
    render(<OrgAgentsPerChat org={org} />);
    const select = screen.getByRole("combobox", { name: "Agents in one chat" });
    expect(select).toHaveTextContent("6 agents");

    await userEvent.click(select);
    await userEvent.click(
      screen.getByRole("option", { name: "1 · only the agent it started with" }),
    );

    await waitFor(() => expect(save).toHaveBeenCalledWith("org-1", 1));
    expect(toast.success).toHaveBeenCalled();
  });

  it("offers a stored limit that is not among the usual choices", async () => {
    render(<OrgAgentsPerChat org={{ ...org, max_agents_per_chat: 7 }} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Agents in one chat" }));

    expect(screen.getByRole("option", { name: "7 agents" })).toBeInTheDocument();
  });

  it("says so when the limit could not be saved", async () => {
    save.mockRejectedValue(new Error("boom"));
    render(<OrgAgentsPerChat org={org} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Agents in one chat" }));
    await userEvent.click(screen.getByRole("option", { name: "10 agents" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
  });
});
