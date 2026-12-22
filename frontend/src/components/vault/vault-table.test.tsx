import { TooltipProvider } from "@radix-ui/react-tooltip";
import { render as baseRender, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as layout from "@/hooks/use-phone-layout";
import type { ConnectedAccount } from "@/types/mirage";
import { VaultTable } from "./vault-table";
import type { Secret, SecretPurpose } from "@/types/secrets";

/** The app mounts one provider at its root; a tooltip cannot render without it. */
const render = (ui: ReactElement) => baseRender(ui, { wrapper: TooltipProvider });

/**
 * Every key the organization holds, one row each, named by what it is for.
 * There is no service filter over them: an organization holds a handful of
 * keys, and a select over five rows was a control nobody needed.
 */

function secret(overrides: Partial<Secret> = {}): Secret {
  return {
    id: crypto.randomUUID(),
    name: "a-key",
    hint: "abcd",
    description: null,
    kind: "api_key",
    purpose: "custom",
    visibility: "private",
    shared_with: 0,
    created_by_email: "kim@acme.test",
    created_by_avatar_url: null,
    used_by: [],
    ...overrides,
  };
}

const PURPOSES: SecretPurpose[] = [
  {
    id: "openai",
    label: "OpenAI",
    category: "model_provider",
    kind: "api_key",
    help_url: null,
    description: "Model provider",
    icon: "openai",
  },
];

const noop = vi.fn();

function renderTable(secrets: Secret[]) {
  return render(
    <VaultTable
      secrets={secrets}
      purposes={PURPOSES}
      onShare={noop}
      onRotate={noop}
      onDelete={noop}
    />,
  );
}

describe("phone vault rows", () => {
  it("distinguishes key audiences, keeps values masked and limits actions to the selected key", async ({
    onTestFinished,
  }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    const personal = secret({ name: "Mine", hint: "1234", can_edit: true });
    const team = secret({
      name: "Payroll",
      visibility: "team",
      purpose: undefined,
      shared_with: 2,
      can_edit: false,
    });
    const company = secret({ name: "Office", visibility: "org" });
    const rotate = vi.fn();
    render(
      <VaultTable
        secrets={[personal, team, company]}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={rotate}
        onDelete={noop}
      />,
    );
    const row = (name: string) => screen.getByRole("button", { name });
    expect(row("Mine")).toHaveAccessibleDescription(/Private.*····1234/);
    expect(row("Payroll")).toHaveAccessibleDescription(/Team.*····abcd/);
    expect(row("Office")).toHaveAccessibleDescription(/Organization.*····abcd/);
    expect(screen.queryByText("kim@acme.test")).toBeNull();
    const user = userEvent.setup();
    await user.click(row("Payroll"));
    const details = within(screen.getByRole("dialog", { name: /Payroll/ }));
    expect(details.getByText("shared with 2 people")).toBeVisible();
    expect(details.getByText("Custom service")).toBeVisible();
    expect(details.queryByRole("button", { name: /Rotate|Delete|Manage access/ })).toBeNull();
    await user.click(row("Close"));
    await user.click(row("Mine"));
    await user.click(row("Rotate Mine"));
    expect(rotate).toHaveBeenCalledWith(personal);
  });

  it("prioritizes reconnect and polling failures over account email on phones", async ({
    onTestFinished,
  }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    const account: ConnectedAccount = {
      id: "a1",
      provider: "google",
      owner: "personal",
      email: "alex@example.test",
      scopes: ["mail"],
      needs_reconnect: false,
      created_at: "2026-11-01",
    };
    const expired = { ...account, label: "Personal", needs_reconnect: true, polling_failed: true };
    const reconnect = vi.fn();
    render(
      <VaultTable
        secrets={[]}
        purposes={PURPOSES}
        accounts={[
          expired,
          {
            ...account,
            id: "a2",
            email: "sales@example.test",
            label: "Sales",
            owner: "organization",
            polling_failed: true,
          },
          { ...account, id: "a3", email: "hr@example.test", label: "HR", owner: "organization" },
          { ...account, id: "a4", email: "billing@example.test", label: "billing@example.test" },
          { ...account, id: "a5", email: "ops@example.test" },
        ]}
        canManageAccount={(entry) => entry.owner === "personal"}
        onReconnectAccount={reconnect}
        onDisconnectAccount={noop}
        onShare={noop}
        onRotate={noop}
        onDelete={noop}
      />,
    );
    const row = (name: string) => screen.getByRole("button", { name });
    expect(row("Personal")).toHaveAccessibleDescription(/Private.*Connect it again/);
    expect(row("Sales")).toHaveAccessibleDescription(/Organization.*Polling failed/);
    expect(row("HR")).toHaveAccessibleDescription(/Organization.*hr@example.test/);
    expect(row("billing@example.test")).toHaveTextContent(/^billing@example\.test$/);
    expect(row("ops@example.test")).toHaveTextContent(/^ops@example\.test$/);
    const user = userEvent.setup();
    await user.click(row("Sales"));
    expect(screen.getByRole("dialog", { name: /Sales/ })).toHaveTextContent("sales@example.test");
    expect(screen.queryByRole("button", { name: /Reconnect|Disconnect/ })).toBeNull();
    await user.click(row("Close"));
    await user.click(row("ops@example.test"));
    expect(screen.queryByRole("button", { name: /Reconnect/ })).toBeNull();
    expect(row("Disconnect ops@example.test")).toBeVisible();
    await user.click(row("Close"));
    await user.click(row("Personal"));
    await user.click(row("Reconnect alex@example.test"));
    expect(reconnect).toHaveBeenCalledWith(expired);
  });
});

describe("the keys", () => {
  it("lists every key, each named by the service it is for", () => {
    renderTable([
      secret({ name: "Main OpenAI", purpose: "openai" }),
      secret({ name: "Scraper token" }),
    ]);

    expect(screen.getByText("Main OpenAI")).toBeInTheDocument();
    expect(screen.getByText("OpenAI")).toBeInTheDocument();
    expect(screen.getByText("Scraper token")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("says where each key may be sent, and nothing for a key stored for none", () => {
    renderTable([
      secret({
        name: "Gateway",
        endpoints: ["https://gateway.example.com/v1", "http://vllm.internal:8000"],
      }),
      secret({ name: "Plain" }),
    ]);

    expect(
      screen.getByText("Sent to https://gateway.example.com/v1, http://vllm.internal:8000"),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/^Sent to /)).toHaveLength(1);
  });

  it("offers a manager the key's actions", async () => {
    const onRotate = vi.fn();
    render(
      <VaultTable
        secrets={[secret({ name: "Main OpenAI", purpose: "openai", can_edit: true })]}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={onRotate}
        onDelete={noop}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Rotate Main OpenAI" }));

    expect(onRotate).toHaveBeenCalled();
  });
});

describe("the rotate action", () => {
  it("hides rotation for a protected credential while keeping access and deletion actions", () => {
    render(
      <VaultTable
        secrets={[secret({ name: "Priced key", can_edit: true, can_rotate: false })]}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={noop}
        onDelete={noop}
      />,
    );

    expect(screen.queryByRole("button", { name: "Rotate Priced key" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /manage access to priced key/i })).toBeVisible();
    expect(screen.getByRole("button", { name: /delete priced key/i })).toBeVisible();
  });

  it("is a reconnect for a ChatGPT sign-in, which is replaced by signing in again", async () => {
    const onRotate = vi.fn();
    const chatgpt = secret({
      name: "My ChatGPT",
      kind: "openai_codex",
      purpose: "openai_codex",
      can_edit: true,
    });
    render(
      <VaultTable
        secrets={[chatgpt, secret({ name: "a-key", can_edit: true })]}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={onRotate}
        onDelete={noop}
      />,
    );

    expect(screen.getByRole("button", { name: "Rotate a-key" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reconnect My ChatGPT" }));

    expect(onRotate).toHaveBeenCalledWith(chatgpt);
  });
});

it("shows actions only on individually editable keys while retaining read-only metadata", async () => {
  const edit = secret({ name: "Granted key", can_edit: true });
  const read = secret({ name: "Read-only key", can_edit: false });
  const onShare = vi.fn(),
    onDelete = vi.fn();
  render(
    <VaultTable
      secrets={[edit, read]}
      purposes={PURPOSES}
      onShare={onShare}
      onRotate={noop}
      onDelete={onDelete}
    />,
  );
  expect(screen.getByText("Read-only key")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Rotate Read-only key" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Delete Read-only key" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Delete Granted key" }));
  expect(onDelete).toHaveBeenCalledWith(edit);
  await userEvent.click(screen.getByRole("button", { name: /access.*Granted key/i }));
  expect(onShare).toHaveBeenCalledWith(edit);
});

it("keeps personal and organization accounts in the same table with owner-specific actions", async () => {
  const reconnect = vi.fn(),
    disconnect = vi.fn();
  render(
    <VaultTable
      secrets={[secret()]}
      purposes={PURPOSES}
      accounts={[
        {
          id: "a1",
          provider: "google",
          owner: "personal",
          email: "alex@example.test",
          scopes: ["mail"],
          needs_reconnect: true,
          created_at: "2026-11-01",
        },
        {
          id: "a2",
          provider: "google",
          owner: "organization",
          email: "sales@example.test",
          scopes: [],
          needs_reconnect: false,
          created_at: "2026-11-01",
        },
      ]}
      canManageAccount={(account) => account.owner === "personal"}
      onReconnectAccount={reconnect}
      onDisconnectAccount={disconnect}
      onShare={noop}
      onRotate={noop}
      onDelete={noop}
    />,
  );
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.getByText("alex@example.test")).toBeInTheDocument();
  expect(screen.getByText("sales@example.test")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Reconnect alex@example.test" }));
  expect(reconnect).toHaveBeenCalledWith(expect.objectContaining({ id: "a1", owner: "personal" }));
  await userEvent.click(screen.getByRole("button", { name: "Disconnect alex@example.test" }));
  expect(disconnect).toHaveBeenCalledWith(expect.objectContaining({ id: "a1" }));
  expect(screen.queryByRole("button", { name: "Disconnect sales@example.test" })).toBeNull();
});

it("shows data without promising unavailable account actions or inventing an account creator", () => {
  render(
    <VaultTable
      secrets={[]}
      purposes={[]}
      accounts={[
        {
          id: "a1",
          provider: "google",
          owner: "organization",
          email: "sales@example.test",
          scopes: ["mail"],
          needs_reconnect: true,
          created_at: "2026-11-01",
        },
      ]}
      canManageAccount={() => true}
      onShare={noop}
      onRotate={noop}
      onDelete={noop}
    />,
  );
  expect(screen.queryByRole("button", { name: /^Reconnect/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Disconnect sales@example.test" })).toBeNull();
  expect(screen.getAllByLabelText("Not recorded")).toHaveLength(2);
});

it("distinguishes hidden identities from authors who left the organization", () => {
  renderTable([
    secret({ name: "Restricted", created_by_user_id: null, created_by_email: null }),
    secret({
      name: "Former member",
      created_by_user_id: crypto.randomUUID(),
      created_by_email: null,
    }),
  ]);
  expect(screen.getByLabelText("Not recorded")).toHaveTextContent("—");
  expect(screen.getByText("no longer here")).toBeInTheDocument();
});

it("uses its real columns while data loads", () => {
  const { rerender } = render(
    <VaultTable
      secrets={[]}
      purposes={[]}
      loading
      onShare={noop}
      onRotate={noop}
      onDelete={noop}
    />,
  );
  const headers = screen.getAllByRole("columnheader").map((header) => header.textContent);
  expect(screen.getByRole("table")).toHaveAttribute("aria-busy", "true");
  rerender(
    <VaultTable
      secrets={[secret({ purpose: "custom", created_by_email: null, can_edit: false })]}
      purposes={[]}
      onShare={noop}
      onRotate={noop}
      onDelete={noop}
    />,
  );
  expect(screen.getAllByRole("columnheader").map((header) => header.textContent)).toEqual(headers);
});

it("sorts the combined inventory and preserves shared-key and usage metadata", async () => {
  render(
    <VaultTable
      secrets={[
        secret({
          name: "Shared team key",
          visibility: "team",
          shared_with: 2,
          used_by: [{ kind: "agent", id: "agent-1", name: "Support" }],
        }),
        secret({ name: "Legacy key", visibility: "org", created_by_email: null }),
      ]}
      purposes={[]}
      accounts={[
        {
          id: "a1",
          provider: "google",
          owner: "personal",
          email: "alex@example.test",
          scopes: [],
          needs_reconnect: false,
          created_at: "2026-11-01",
        },
      ]}
      onShare={noop}
      onRotate={noop}
      onDelete={noop}
    />,
  );
  expect(screen.getByText("Support")).toBeInTheDocument();
  expect(screen.getByText(/shared with 2/i)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /^Name/ }));
  await userEvent.click(screen.getByRole("button", { name: /^Added by/ }));
  expect(screen.getByText("Legacy key")).toBeInTheDocument();
});

describe("authorizing a Dropbox credential again", () => {
  function renderWith(secrets: Secret[], onAuthorizeAgain?: (secret: Secret) => void) {
    return render(
      <VaultTable
        secrets={secrets}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={noop}
        onDelete={noop}
        onAuthorizeAgain={onAuthorizeAgain}
      />,
    );
  }

  it("is offered on a Dropbox credential its reader may edit, and passes that row", async () => {
    const dropbox = secret({ name: "Team Dropbox", kind: "dropbox_app", can_edit: true });
    const authorize = vi.fn();
    renderWith([dropbox], authorize);

    await userEvent.click(screen.getByRole("button", { name: "Authorize Team Dropbox again" }));

    expect(authorize).toHaveBeenCalledWith(dropbox);
  });

  it("is not offered when the reader may not edit it", () => {
    renderWith([secret({ kind: "dropbox_app", can_edit: false })], vi.fn());
    expect(screen.queryByRole("button", { name: /again/ })).toBeNull();
  });

  it("is not offered on any other kind of credential", () => {
    renderWith([secret({ kind: "api_key", can_edit: true })], vi.fn());
    expect(screen.queryByRole("button", { name: /again/ })).toBeNull();
  });

  it("is not offered by a table that was given no way to do it", () => {
    renderWith([secret({ kind: "dropbox_app", can_edit: true })]);
    expect(screen.queryByRole("button", { name: /again/ })).toBeNull();
  });
});

describe("naming the row actions on hover", () => {
  const ACCOUNT = {
    id: "a1",
    owner: "personal" as const,
    email: "kim@acme.test",
    provider: "google" as const,
    scopes: [],
    needs_reconnect: true,
    created_at: "2026-11-01",
  };

  it.each([
    "Manage access to Team Dropbox",
    "Authorize Team Dropbox again",
    "Rotate Team Dropbox",
    "Delete Team Dropbox",
  ])("shows %s as a tooltip on a key", async (name) => {
    render(
      <VaultTable
        secrets={[secret({ name: "Team Dropbox", kind: "dropbox_app", can_edit: true })]}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={noop}
        onDelete={noop}
        onAuthorizeAgain={noop}
      />,
    );

    await userEvent.hover(screen.getByRole("button", { name }));

    expect(await screen.findByRole("tooltip")).toHaveTextContent(name);
  });

  it.each(["Reconnect kim@acme.test", "Disconnect kim@acme.test"])(
    "shows %s as a tooltip on an account",
    async (name) => {
      render(
        <VaultTable
          secrets={[]}
          purposes={PURPOSES}
          accounts={[ACCOUNT]}
          canManageAccount={() => true}
          onShare={noop}
          onRotate={noop}
          onDelete={noop}
          onReconnectAccount={noop}
          onDisconnectAccount={noop}
        />,
      );

      await userEvent.hover(screen.getByRole("button", { name }));

      expect(await screen.findByRole("tooltip")).toHaveTextContent(name);
    },
  );

  it("still runs the action when the hinted button is clicked", async () => {
    const onDelete = vi.fn();
    const key = secret({ name: "Old", can_edit: true });
    render(
      <VaultTable
        secrets={[key]}
        purposes={PURPOSES}
        onShare={noop}
        onRotate={noop}
        onDelete={onDelete}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Delete Old" }));

    expect(onDelete).toHaveBeenCalledWith(key);
  });
});
