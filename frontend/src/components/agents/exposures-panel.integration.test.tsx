import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ExposuresPanel } from "./exposures-panel";
import { apiClient } from "@/lib/api-client";
import type { AgentEnvironment } from "@/types/agents";
import type { BindingRequest } from "@/types/channels";
import type { Exposure, ExposureTarget } from "@/types/exposures";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Registering a bot is `channels:manage`, separate from binding one.
let mayRegister = true;
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => mayRegister, isLoading: false }),
}));

const AGENT_ID = "a1";
let bindingRequests: BindingRequest[] = [];

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function exposure(overrides: Partial<Exposure> = {}): Exposure {
  return {
    id: "e1",
    agent_id: AGENT_ID,
    surface: "slack",
    channel_bot_id: "b1",
    channel_bot_name: "Acme Support",
    environment_id: null,
    session_scope: null,
    prompt: null,
    tools: [],
    available_tools: [],
    available_variables: [],
    usage_reporting: { mode: "near_limit", near_limit_percent: 80, every_n: 10 },
    is_active: true,
    created_at: null,
    ...overrides,
  };
}

function target(overrides: Partial<ExposureTarget> = {}): ExposureTarget {
  return { id: "b1", platform: "slack", name: "Acme Support", is_active: true, ...overrides };
}

function environment(overrides: Partial<AgentEnvironment> = {}): AgentEnvironment {
  return {
    id: "env-prod",
    agent_id: AGENT_ID,
    name: "production",
    version_id: "v2-id",
    version: 2,
    is_default: true,
    tracks_latest: false,
    behind_by: 0,
    logfire_token_secret_id: null,
    service_name: null,
    connections: [],
    guard_suite_ids: [],
    created_at: "2026-07-01T00:00:00Z",
    ...overrides,
  };
}

function serve(
  exposures: Exposure[],
  targets: ExposureTarget[],
  environments: AgentEnvironment[] = [],
) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === `/agents/${AGENT_ID}/exposures`) {
      return { items: exposures, total: exposures.length };
    }
    if (path === `/agents/${AGENT_ID}/exposures/targets`) {
      return { items: targets, total: targets.length };
    }
    if (path === `/agents/${AGENT_ID}/environments`) {
      return { items: environments, total: environments.length };
    }
    if (path === `/agents/${AGENT_ID}/binding-requests`) {
      return { items: bindingRequests, total: bindingRequests.length };
    }
    throw new Error(`unexpected GET ${path}`);
  });
}

async function mount({ canManage = true, hasWorkspace = true } = {}) {
  render(<ExposuresPanel agentId={AGENT_ID} canManage={canManage} hasWorkspace={hasWorkspace} />, {
    wrapper,
  });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
}

beforeEach(() => {
  vi.clearAllMocks();
  mayRegister = true;
  bindingRequests = [];
});

describe("ExposuresPanel", () => {
  it("names each place a person would recognise", async () => {
    serve([exposure()], []);
    await mount();

    expect(await screen.findByText("Acme Support")).toBeInTheDocument();
  });

  it("says out loud that a paused binding answers nothing", async () => {
    // Silence here reads as the agent ignoring people, which is the state this
    // section exists to explain.
    serve([exposure({ is_active: false })], []);
    await mount();

    expect(
      await screen.findByText("Paused - the handle answers nothing here."),
    ).toBeInTheDocument();
  });

  it("shows every chat app it can answer on, with no bot registered yet", async () => {
    // An empty picker said nothing about what could go in it; a tile per
    // platform says what is supported before anything is registered.
    serve([], []);
    await mount();

    for (const platform of ["Slack", "Telegram", "Mattermost"]) {
      expect(
        await screen.findByRole("button", { name: `Connect a ${platform} bot` }),
      ).toBeEnabled();
    }
  });

  it("registers a bot from a tile and binds it to this agent", async () => {
    serve([], []);
    vi.mocked(apiClient.post).mockImplementation(async (path: string) =>
      path === "/channels/bots"
        ? { id: "b9", name: "Ops bot", platform: "telegram" }
        : exposure({ channel_bot_name: "Ops bot" }),
    );
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Connect a Telegram bot" }));
    const dialog = await screen.findByRole("dialog");
    // The tile decided the platform, so the dialog opens on it.
    expect(within(dialog).getByRole("button", { name: /Telegram/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.type(within(dialog).getByLabelText(/Name/), "Ops bot");
    await userEvent.type(within(dialog).getByLabelText(/Bot token/), "123456:abcdefghijk");
    await userEvent.click(within(dialog).getByRole("button", { name: "Register" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures`, {
        channel_bot_id: "b9",
      }),
    );
  });

  it("refreshes a plugin-created agent binding without registering or binding it again", async () => {
    serve([], []);
    await mount();
    await userEvent.click(await screen.findByRole("button", { name: "Connect a Mattermost bot" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /Use plugin/ }));
    serve([exposure({ surface: "mattermost", channel_bot_name: "Mattermost plugin bot" })], []);
    await userEvent.click(within(dialog).getByRole("button", { name: "Refresh channels" }));
    expect(await screen.findByText("Mattermost plugin bot")).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("does not offer to register a bot to somebody who may not", async () => {
    mayRegister = false;
    serve([], []);
    await mount();

    const channels = within(await screen.findByRole("group", { name: "Add to a chat app" }));
    expect(channels.getByRole("button", { name: "Connect a Google Chat bot" })).toBeDisabled();
    expect(channels.getByRole("button", { name: "Connect a WhatsApp bot" })).toBeDisabled();
    for (const tile of channels.getAllByRole("button")) {
      expect(tile).toBeDisabled();
      expect(
        within(tile).getByText("No bot yet. Ask an organization admin to add one."),
      ).toBeVisible();
    }
  });

  it("does not offer a bot the agent already answers on", async () => {
    // Binding twice is refused by the server; offering it would spend a round
    // trip to tell somebody what the menu already knew.
    serve([exposure({ channel_bot_id: "b1" })], [target({ id: "b1" }), target({ id: "b2" })]);
    await mount();

    expect(await screen.findByText("1 bot ready")).toBeInTheDocument();
  });

  it("binds the bot that was picked", async () => {
    serve([], [target({ id: "b2", platform: "telegram", name: "Ops bot" })]);
    vi.mocked(apiClient.post).mockResolvedValue(exposure({ channel_bot_name: "Ops bot" }));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Add on Telegram" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Ops bot" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures`, {
      channel_bot_id: "b2",
    });
  });

  it("offers another bot beside the free ones", async () => {
    serve([], [target({ id: "b2", name: "Ops bot" })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Add on Slack" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Connect another bot" }));

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("offers only the free bots to somebody who may not register one", async () => {
    mayRegister = false;
    serve([], [target({ id: "b2", name: "Ops bot" })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Add on Slack" }));
    await screen.findByRole("menuitem", { name: "Ops bot" });

    expect(screen.queryByRole("menuitem", { name: "Connect another bot" })).not.toBeInTheDocument();
  });

  it("hides every control from somebody who cannot publish the agent", async () => {
    // Where an agent is available is `agents:publish` on the server. A viewer
    // seeing live buttons would only learn that from a 403.
    serve([exposure()], [target({ id: "b2" })]);
    await mount({ canManage: false });

    await screen.findByText("Acme Support");
    expect(screen.queryByRole("group", { name: "Add to a chat app" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause on Acme Support" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove from Acme Support" })).toBeDisabled();
  });

  it("pauses a binding without removing it", async () => {
    serve([exposure()], []);
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ is_active: false }));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Pause on Acme Support" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      is_active: false,
    });
    expect(apiClient.delete).not.toHaveBeenCalled();
  });

  it("removes a binding when asked to", async () => {
    serve([exposure()], []);
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Remove from Acme Support" }));

    expect(apiClient.delete).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`);
  });

  it("resumes a paused binding", async () => {
    serve([exposure({ is_active: false })], []);
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ is_active: true }));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Resume on Acme Support" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      is_active: true,
    });
  });

  it("offers no environment picker when the default is the only environment", async () => {
    // A picker with one option is a control that cannot be used.
    serve([exposure()], [], [environment()]);
    await mount();

    await screen.findByText("Acme Support");
    expect(screen.queryByRole("combobox", { name: /Environment on/ })).not.toBeInTheDocument();
  });

  it("says which environment a bot is served from, and lets it be moved", async () => {
    // The reason this control exists: a Slack workspace pointed at staging while
    // production serves everyone else is invisible anywhere else in the product.
    serve(
      [exposure()],
      [],
      [environment(), environment({ id: "env-staging", name: "staging", is_default: false })],
    );
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ environment_id: "env-staging" }));
    await mount();

    const picker = await screen.findByRole("combobox", { name: "Environment on Acme Support" });
    expect(picker).toHaveTextContent("default");
    await userEvent.click(picker);
    await userEvent.click(await screen.findByRole("option", { name: "staging (v2)" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      environment_id: "env-staging",
    });
  });

  it("returns a binding to the default environment as an explicit null", async () => {
    // The sentinel exists because a Select item may not be empty; the server
    // reads "back to default" off the null and would ignore an absent field.
    serve(
      [exposure({ environment_id: "env-staging" })],
      [],
      [environment(), environment({ id: "env-staging", name: "staging", is_default: false })],
    );
    vi.mocked(apiClient.patch).mockResolvedValue(exposure());
    await mount();

    await userEvent.click(
      await screen.findByRole("combobox", { name: "Environment on Acme Support" }),
    );
    await userEvent.click(await screen.findByRole("option", { name: "default" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      environment_id: null,
    });
  });

  it("marks a bot that is registered but switched off", async () => {
    // Binding to it is legal and answers nothing; the menu is the only place
    // that says so before somebody wonders why the handle is silent.
    serve([], [target({ id: "b2", name: "Ops bot", is_active: false })]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Add on Slack" }));

    const off = await screen.findByRole("menuitem", { name: /Ops bot/ });
    expect(within(off).getByText("inactive")).toBeVisible();
  });

  it("warns that an approval parks a channel thread, where files are in play", async () => {
    // Otherwise the bot looks broken while somebody is meant to be switching
    // tabs to approve a shell command.
    serve([exposure()], []);
    await mount();

    expect(await screen.findByText(/the thread sits there meanwhile/)).toBeVisible();
  });

  it("says nothing about approvals for an agent that keeps no files", async () => {
    serve([exposure()], []);
    await mount({ hasWorkspace: false });

    await screen.findByText(/Acme Support/);
    expect(screen.queryByText(/the thread sits there meanwhile/)).toBeNull();
  });

  it("saves extra instructions for one binding only", async () => {
    // The same published agent answers in a dashboard, on a widget and in a
    // Mattermost channel. Editing the spec to suit one changes all of them.
    serve([exposure()], []);
    vi.mocked(apiClient.patch).mockResolvedValue(exposure({ prompt: "Be terse." }));
    await mount();

    await userEvent.type(
      await screen.findByLabelText("Channel instructions on Acme Support"),
      "Be terse.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      prompt: "Be terse.",
      prompt_replaces_defaults: true,
    });
  });

  it("offers no workspace-sharing control at all", async () => {
    // Six options, on every binding of every agent, for a question most people
    // never ask: who shares the sandbox. The spec already answers it the way
    // Slack does - a thread is a chat - and somebody who genuinely needs
    // otherwise changes the agent rather than each of its bindings.
    serve([exposure()], []);
    await mount();

    await screen.findByText(/Acme Support/);
    expect(screen.queryByRole("combobox", { name: /Workspace sharing/ })).toBeNull();
  });

  it("offers the channel lookups this platform can actually answer", async () => {
    // Under the binding rather than in the Toolbox, because the answer belongs
    // to the binding: the same agent on an internal Mattermost and a customer
    // Slack gets a different one.
    serve(
      [
        exposure({
          available_tools: [
            { id: "get_channel_info", name: "get_channel_info", description: "Describe it." },
            { id: "read_channel_history", name: "read_channel_history", description: "Read it." },
          ],
          tools: ["get_channel_info"],
        }),
      ],
      [],
    );
    await mount();

    expect(await screen.findByText("What this agent may do on Slack")).toBeInTheDocument();
    expect(screen.getByLabelText("Describe this channel")).toBeChecked();
    expect(screen.getByLabelText("Read this conversation")).not.toBeChecked();
  });

  it("sends the whole grant, not the box that moved", async () => {
    // What a binding grants is what it is: a patch describing one checkbox
    // could not say "and nothing else".
    serve(
      [
        exposure({
          available_tools: [
            { id: "get_channel_info", name: "get_channel_info", description: "Describe it." },
            { id: "read_channel_history", name: "read_channel_history", description: "Read it." },
          ],
          tools: ["get_channel_info"],
        }),
      ],
      [],
    );
    await mount();

    await userEvent.click(await screen.findByLabelText("Read this conversation"));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      tools: ["get_channel_info", "read_channel_history"],
    });
  });

  it("takes a lookup away without touching the others", async () => {
    serve(
      [
        exposure({
          available_tools: [
            { id: "get_channel_info", name: "get_channel_info", description: "Describe it." },
            { id: "read_channel_history", name: "read_channel_history", description: "Read it." },
          ],
          tools: ["get_channel_info", "read_channel_history"],
        }),
      ],
      [],
    );
    await mount();

    await userEvent.click(await screen.findByLabelText("Read this conversation"));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      tools: ["get_channel_info"],
    });
  });

  it("is where cost reporting is chosen, per binding", async () => {
    // It moved off the Channels page: whether a reply says what the turn cost
    // is part of what this agent says on this surface, and on the bot it was an
    // operator's setting in a table of servers and tokens.
    serve([exposure()], []);
    vi.mocked(apiClient.patch).mockResolvedValue(exposure());
    await mount();

    await userEvent.click(await screen.findByRole("combobox", { name: "Cost reporting" }));
    await userEvent.click(await screen.findByRole("option", { name: "Cost: on every reply" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
        usage_reporting: { mode: "always", near_limit_percent: 80, every_n: 10 },
      }),
    );
  });

  it("offers nothing where the platform answers nothing", async () => {
    // A checkbox whose only effect is a tool that refuses is worse than none.
    serve([exposure({ available_tools: [] })], []);
    await mount();

    await screen.findByText(/Acme Support/);
    expect(screen.queryByText(/What this agent may look up/)).toBeNull();
  });

  it("shows a placeholder while the bindings are being fetched", () => {
    serve([], []);
    render(<ExposuresPanel agentId={AGENT_ID} canManage hasWorkspace />, { wrapper });

    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});

it("persists participation changes for the selected bot only", async () => {
  serve([exposure()], []);
  vi.mocked(apiClient.patch).mockResolvedValue(exposure());
  await mount();
  await userEvent.click(await screen.findByRole("button", { name: "Configure" }));
  fireEvent.change(screen.getByRole("slider"), { target: { value: "65" } });
  await userEvent.click(screen.getByRole("button", { name: "Save participation settings" }));
  await waitFor(() =>
    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures/e1`, {
      observation: expect.objectContaining({ threshold_percent: 65, enabled: false }),
    }),
  );
});

describe("a binding on a public line", () => {
  it("warns that customers, not colleagues, talk to the agent here, and links the bot", async () => {
    serve([exposure({ surface: "whatsapp", public_line: true })], []);
    await mount();

    expect(
      await screen.findByText(/answers customers who have not linked an account/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /review the line/i })).toHaveAttribute(
      "href",
      "/channels",
    );
  });

  it("says nothing on an ordinary binding", async () => {
    serve([exposure({ public_line: false }), exposure({ id: "e2", public_line: undefined })], []);
    await mount();

    await screen.findAllByText(/Acme Support/);
    expect(screen.queryByText(/not linked an account/i)).toBeNull();
  });
});

describe("asking for a public line", () => {
  const publicBot = () => target({ id: "b9", name: "Shop line", public_line: true });

  it("tells somebody who cannot decide that an administrator has to", async () => {
    mayRegister = false;
    serve([], [publicBot()]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: /Add on Slack/ }));

    expect(await screen.findByRole("menuitem", { name: /Shop line/ })).toHaveTextContent(
      "Ask an administrator",
    );
  });

  it("sends the request with the note, and lists it as waiting", async () => {
    mayRegister = false;
    serve([], [publicBot()]);
    vi.mocked(apiClient.post).mockImplementation(async () => {
      bindingRequests = [
        {
          id: "r1",
          kind: "bind",
          status: "pending",
          void_reason: null,
          agent_id: AGENT_ID,
          agent_name: "Front desk",
          channel_bot_id: "b9",
          channel_bot_name: "Shop line",
          exposure_id: null,
          environment_id: null,
          session_scope: null,
          requester_user_id: "u1",
          requester_email: "me@example.com",
          note: "For the shop",
          decided_by_user_id: null,
          decided_at: null,
          created_at: "2026-11-04T09:00:00Z",
        },
      ];
      return { status: "requested", request_id: "r1", waiting_for: null };
    });
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: /Add on Slack/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Shop line/ }));
    await userEvent.type(
      await screen.findByLabelText("Note for the administrator"),
      "For the shop",
    );
    await userEvent.click(screen.getByRole("button", { name: "Send request" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures`, {
      channel_bot_id: "b9",
      request_note: "For the shop",
    });
    expect(await screen.findByText(/Waiting for an administrator/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Note for the administrator")).not.toBeInTheDocument();
  });

  it("sends no note when none was written", async () => {
    mayRegister = false;
    serve([], [publicBot()]);
    vi.mocked(apiClient.post).mockResolvedValue({ request_id: "r1", waiting_for: "administrator" });
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: /Add on Slack/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Shop line/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Send request" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures`, {
      channel_bot_id: "b9",
    });
  });

  it("holds the note to 500 characters and can be dismissed", async () => {
    mayRegister = false;
    serve([], [publicBot()]);
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: /Add on Slack/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Shop line/ }));
    expect(await screen.findByLabelText("Note for the administrator")).toHaveAttribute(
      "maxlength",
      "500",
    );
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByLabelText("Note for the administrator")).not.toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("binds a public line at once for somebody who can decide it", async () => {
    serve([], [publicBot()]);
    vi.mocked(apiClient.post).mockResolvedValue(exposure({ channel_bot_name: "Shop line" }));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: /Add on Slack/ }));
    const item = await screen.findByRole("menuitem", { name: /Shop line/ });
    expect(item).not.toHaveTextContent("Ask an administrator");
    await userEvent.click(item);

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures`, {
      channel_bot_id: "b9",
    });
  });

  it("binds an ordinary bot at once, whoever asks", async () => {
    mayRegister = false;
    serve([], [target({ id: "b2", name: "Ops bot" })]);
    vi.mocked(apiClient.post).mockResolvedValue(exposure({ channel_bot_name: "Ops bot" }));
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: /Add on Slack/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Ops bot/ }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/exposures`, {
      channel_bot_id: "b2",
    });
  });
});

it("does not offer channel connections for an agent requiring personal model keys", async () => {
  serve([], []);
  render(<ExposuresPanel agentId={AGENT_ID} canManage hasWorkspace={false} personalModel />, {
    wrapper,
  });
  expect(await screen.findByText("Chat apps")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Connect a .* bot/ })).not.toBeInTheDocument();
});
