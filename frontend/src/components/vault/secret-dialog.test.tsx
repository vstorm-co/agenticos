import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { render as baseRender, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import type { ComponentProps, ReactElement } from "react";

import { AddSecretDialog, RotateSecretDialog } from "./secret-dialog";
import { ApiError, parseErrorMessage } from "@/lib/api-error";
import type { DropboxHoldControl } from "@/hooks/use-dropbox-hold";
import type { Secret, SecretKindInfo } from "@/types/secrets";

/** What a deployment offers, as three families with something in each. */
const PURPOSES = {
  items: [
    {
      id: "openai",
      label: "OpenAI",
      category: "model_provider",
      kind: "api_key",
      help_url: null,
      description: "Run models on OpenAI.",
    },
    {
      id: "tavily",
      label: "Tavily",
      category: "search",
      kind: "api_key",
      help_url: "https://tavily.com",
      description: "Web search summarised for a model to read.",
    },
    {
      id: "custom",
      label: "Something else",
      category: "other",
      kind: "api_key",
      help_url: null,
      description: "A key for a service this deployment does not know about yet.",
    },
    {
      id: "dropbox",
      label: "Dropbox",
      category: "other",
      kind: "dropbox_app",
      help_url: null,
      description: "A Dropbox app.",
    },
    {
      id: "github_oauth_app",
      label: "GitHub OAuth App",
      category: "other",
      kind: "github_oauth_app",
      help_url: "https://github.com/settings/developers",
      description: "A GitHub OAuth App's client id and secret.",
    },
  ],
  total: 5,
};

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      get: vi
        .fn()
        .mockImplementation(async (path: string) =>
          path === "/secrets/purposes" ? PURPOSES : { items: [], total: 0 },
        ),
    },
  };
});

/** The dialog fetches the purpose catalog, so it needs a query client. */
function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return baseRender(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

// The Dropbox authorization has its own tests; here it is only a probe of what the dialog hands it.
vi.mock("./dropbox-authorize", () => ({
  DropboxAuthorize: ({ fields }: { fields: Record<string, unknown> }) => (
    <output data-testid="dropbox-authorize">{JSON.stringify(fields)}</output>
  ),
}));

const API_KEY: SecretKindInfo = {
  kind: "api_key",
  name: "API key",
  description: "A single token, sent as-is to the service.",
  json_schema: {
    type: "object",
    properties: {
      kind: { const: "api_key", type: "string" },
      api_key: { type: "string", format: "password", title: "Api Key" },
    },
    required: ["api_key"],
  },
};

const GCP: SecretKindInfo = {
  kind: "gcp_service_account",
  name: "Google service account",
  description: "The service account JSON downloaded from the Google Cloud console.",
  json_schema: {
    type: "object",
    properties: {
      kind: { const: "gcp_service_account", type: "string" },
      service_account_json: {
        type: "string",
        format: "password",
        title: "Service Account Json",
      },
      location: { anyOf: [{ type: "string" }, { type: "null" }], title: "Location" },
    },
    required: ["service_account_json"],
  },
};

const GITHUB_OAUTH_APP: SecretKindInfo = {
  kind: "github_oauth_app",
  name: "GitHub OAuth App",
  description: "A GitHub OAuth App's client id and secret.",
  json_schema: {
    type: "object",
    properties: {
      kind: { const: "github_oauth_app", type: "string" },
      client_id: { type: "string", title: "Client ID" },
      client_secret: { type: "string", format: "password", title: "Client secret" },
    },
    required: ["client_id", "client_secret"],
  },
};

const KINDS = [API_KEY, GCP, GITHUB_OAUTH_APP];

const STORED: Secret = {
  id: "s1",
  name: "Zendesk API token",
  description: "Used by the ticketing capability.",
  kind: "api_key",
  hint: "4Q2X",
};

const DROPBOX_APP: SecretKindInfo = {
  kind: "dropbox_app",
  name: "Dropbox app",
  description: "A Dropbox app and the refresh token an account granted it.",
  json_schema: {
    type: "object",
    properties: {
      kind: { const: "dropbox_app", type: "string" },
      app_key: { type: "string", title: "App key" },
      app_secret: { type: "string", format: "password", title: "App secret" },
      refresh_token: { type: "string", format: "password", title: "Refresh token" },
      account_id: { anyOf: [{ type: "string" }, { type: "null" }], title: "Dropbox account" },
    },
    required: ["app_key", "app_secret", "refresh_token"],
  },
};

const HELD = {
  name: "Team Dropbox",
  description: "Shared folders",
  visibility: "private" as const,
  app_key: "abcdefghij12345",
  hold_id: "i".repeat(22),
  expires_at: "2026-11-30T12:15:00Z",
};

function holdControl(overrides: Partial<DropboxHoldControl> = {}): DropboxHoldControl {
  return {
    held: null,
    save: { mutateAsync: vi.fn().mockResolvedValue({}), isPending: false },
    discard: vi.fn(),
    drop: vi.fn(),
    ...overrides,
  };
}

function openHeld(control: DropboxHoldControl, onSubmit = vi.fn(), purposeId?: string) {
  const onOpenChange = vi.fn();
  render(
    <AddSecretDialog
      asksName
      open
      onOpenChange={onOpenChange}
      kinds={[DROPBOX_APP]}
      kind="dropbox_app"
      purposeId={purposeId}
      initial={{ name: HELD.name, description: HELD.description, visibility: HELD.visibility }}
      dropboxHold={control}
      onSubmit={onSubmit}
      isPending={false}
    />,
  );
  return { onOpenChange, onSubmit };
}

describe("AddSecretDialog with a Dropbox grant on hold", () => {
  const held = () => holdControl({ held: HELD });

  it("shows the authorization, the app key, and no app secret value", () => {
    openHeld(held());

    expect(screen.getByText("Authorized with Dropbox")).toBeVisible();
    expect(screen.getByLabelText("App key")).toHaveValue("abcdefghij12345");
    expect(screen.getByLabelText("App secret")).toHaveValue("");
    expect(screen.getByLabelText("App secret")).toBeDisabled();
    expect(screen.queryByTestId("dropbox-authorize")).toBeNull();
    expect(screen.queryByRole("button", { name: "Paste a refresh token instead" })).toBeNull();
  });

  it("starts from what was typed before leaving", () => {
    openHeld(held());

    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Team Dropbox");
  });

  it("saves with only a name, through the hold and not the plain create", async () => {
    const control = held();
    const { onSubmit } = openHeld(control);
    await userEvent.clear(screen.getByRole("textbox", { name: "Name" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Renamed");

    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(control.save.mutateAsync).toHaveBeenCalledWith({
      name: "Renamed",
      description: "Shared folders",
      visibility: "private",
    });
    expect(onSubmit).not.toHaveBeenCalled();
    expect(control.discard).not.toHaveBeenCalled();
  });

  it("cannot save without a name", async () => {
    openHeld(held());
    await userEvent.clear(screen.getByRole("textbox", { name: "Name" }));

    expect(screen.getByRole("button", { name: "Store key" })).toBeDisabled();
  });

  it("marks the name and keeps the grant when the name is taken", async () => {
    const control = held();
    vi.mocked(control.save.mutateAsync).mockRejectedValue(
      new ApiError(409, "A secret named Team Dropbox already exists", {
        error: {
          code: "ALREADY_EXISTS",
          message: "A secret named Team Dropbox already exists",
          details: { name: "Team Dropbox" },
        },
      }),
    );
    openHeld(control);

    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(await screen.findByText(/already exists/)).toBeVisible();
    expect(control.discard).not.toHaveBeenCalled();
    expect(control.drop).not.toHaveBeenCalled();
  });

  it("drops the grant and says it expired when the server no longer has it", async () => {
    const control = held();
    vi.mocked(control.save.mutateAsync).mockRejectedValue(
      new ApiError(400, "expired", {
        error: { code: "BAD_REQUEST", message: "expired", details: { code: "expired" } },
      }),
    );
    openHeld(control);

    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    await waitFor(() => expect(control.drop).toHaveBeenCalled());
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/expired or was already used/));
    expect(control.discard).not.toHaveBeenCalled();
  });

  it("discards the grant when the dialog is cancelled", async () => {
    const control = held();
    const { onOpenChange } = openHeld(control);

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(control.discard).toHaveBeenCalledTimes(1);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  function openOnDropbox(control: DropboxHoldControl) {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={[DROPBOX_APP]}
        purposeId="dropbox"
        initial={{ name: HELD.name }}
        dropboxHold={control}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );
  }

  it("keeps the grant when the family that is chosen is chosen again", async () => {
    const control = held();
    openOnDropbox(control);
    await screen.findByText("Authorized with Dropbox");

    await userEvent.click(screen.getByRole("button", { name: /Something else/ }));

    expect(control.discard).not.toHaveBeenCalled();
    expect(screen.getByText("Authorized with Dropbox")).toBeVisible();
  });

  it("discards the grant when another family is chosen", async () => {
    const control = held();
    openOnDropbox(control);
    await screen.findByText("Authorized with Dropbox");

    await userEvent.click(screen.getByRole("button", { name: /Web search/ }));

    expect(control.discard).toHaveBeenCalledTimes(1);
  });

  it("does not discard a dialog with nothing on hold", async () => {
    const control = holdControl();
    openHeld(control);

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(control.discard).not.toHaveBeenCalled();
  });
});

describe("AddSecretDialog for a Dropbox app", () => {
  it("offers the authorization beside the paste form, with what was typed so far", async () => {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={[DROPBOX_APP]}
        kind="dropbox_app"
        dropboxHold={holdControl()}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    await userEvent.clear(screen.getByRole("textbox", { name: "Name" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "  Team Dropbox ");
    await userEvent.type(screen.getByLabelText(/App key/, { selector: "input" }), "abc123");

    const handed = JSON.parse(screen.getByTestId("dropbox-authorize").textContent ?? "{}");
    expect(handed).toMatchObject({
      app_key: "abc123",
      app_secret: "",
      name: "Team Dropbox",
      description: null,
      visibility: "org",
    });
  });

  function openDropbox(onSubmit = vi.fn().mockResolvedValue({})) {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={[DROPBOX_APP]}
        kind="dropbox_app"
        dropboxHold={holdControl()}
        onSubmit={onSubmit}
        isPending={false}
      />,
    );
    return onSubmit;
  }

  async function fillKeyAndName() {
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Team Dropbox");
    await userEvent.type(screen.getByLabelText(/App key/, { selector: "input" }), "abc123");
    await userEvent.type(
      screen.getByLabelText(/App secret/, { selector: "input" }),
      "secret-value",
    );
  }

  it("hides the refresh token behind a fold and does not wait for it to save", async () => {
    openDropbox();
    await fillKeyAndName();

    expect(screen.queryByLabelText(/Refresh token/, { selector: "input" })).toBeNull();
    expect(screen.getByRole("button", { name: "Store key" })).toBeDisabled();
  });

  it("restores the paste path when the fold is opened, and saves with the token", async () => {
    const onSubmit = openDropbox();
    await fillKeyAndName();
    await userEvent.click(screen.getByRole("button", { name: "Paste a refresh token instead" }));
    await userEvent.type(
      screen.getByLabelText(/Refresh token/, { selector: "input" }),
      "r".repeat(64),
    );

    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        value: expect.objectContaining({ kind: "dropbox_app", refresh_token: "r".repeat(64) }),
      }),
    );
  });

  it("forgets a pasted token when the fold is closed", async () => {
    const onSubmit = openDropbox();
    await fillKeyAndName();
    const toggle = screen.getByRole("button", { name: "Paste a refresh token instead" });
    await userEvent.click(toggle);
    await userEvent.type(
      screen.getByLabelText(/Refresh token/, { selector: "input" }),
      "r".repeat(64),
    );
    await userEvent.click(toggle);

    expect(screen.getByRole("button", { name: "Store key" })).toBeDisabled();
    await userEvent.click(toggle);
    expect(screen.getByLabelText(/Refresh token/, { selector: "input" })).toHaveValue("");
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("shows only the refresh token in the fold, and never the account", async () => {
    openDropbox();
    await userEvent.click(screen.getByRole("button", { name: "Paste a refresh token instead" }));

    expect(screen.getByLabelText(/Refresh token/, { selector: "input" })).toBeVisible();
    expect(screen.queryByLabelText(/Dropbox account/)).toBeNull();
  });

  it("offers pasting alone where the return from Dropbox cannot be received", async () => {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={[DROPBOX_APP]}
        kind="dropbox_app"
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    expect(screen.queryByTestId("dropbox-authorize")).toBeNull();
    expect(screen.queryByRole("button", { name: "Paste a refresh token instead" })).toBeNull();
    expect(screen.getByLabelText(/Refresh token/, { selector: "input" })).toBeVisible();
  });

  it("offers it for no other kind", () => {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        kind="api_key"
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    expect(screen.queryByTestId("dropbox-authorize")).toBeNull();
  });
});

describe("AddSecretDialog with the kind fixed", () => {
  it("starts from what the caller hands it", () => {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        kind="api_key"
        initial={{ name: "CRM token", value: { api_key: "k-1" } }}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("CRM token");
    expect(screen.getByLabelText(/Api Key/, { selector: "input" })).toHaveValue("k-1");
  });

  it("asks no service, and stores the field's kind as custom", async () => {
    const onSubmit = vi.fn().mockResolvedValue({});
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        kind="gcp_service_account"
        onSubmit={onSubmit}
        isPending={false}
      />,
    );

    expect(screen.queryByRole("combobox", { name: "Which one" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Kind" })).toBeNull();
    await userEvent.clear(screen.getByRole("textbox", { name: "Name" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Drive reader");
    await userEvent.type(
      screen.getByLabelText(/Service Account Json/, { selector: "input" }),
      "sa-json",
    );
    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Drive reader",
        purpose: "custom",
        value: expect.objectContaining({ kind: "gcp_service_account" }),
      }),
    );
  });
});

describe("AddSecretDialog", () => {
  function open(onSubmit = vi.fn().mockResolvedValue({})) {
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={onSubmit}
        isPending={false}
      />,
    );
    return onSubmit;
  }

  const store = () => screen.getByRole("button", { name: "Store key" });

  it("generates the value fields from the kind's published schema", () => {
    open();
    expect(screen.getByLabelText(/Api Key/, { selector: "input" })).toHaveAttribute(
      "type",
      "password",
    );
  });

  it("shows the service it will store the key for, not a blank picker", async () => {
    open();

    // The first service in the family is the default; the picker names it, as
    // the hint and the suggested name under it already do.
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Which one" })).toHaveTextContent("OpenAI"),
    );
  });

  it("refuses to submit without a name", async () => {
    // The name is how a capability binding picks this secret in the Builder.
    // An unnamed one could be stored and never found again. Cleared first,
    // because the field carries the chosen service's name until somebody
    // replaces it - blank is now a state you have to ask for.
    open();
    // The suggestion arrives with the purpose catalog. Clearing before it lands
    // clears nothing, and what is typed then gets appended to it.
    await screen.findByDisplayValue("OpenAI");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-x");
    expect(store()).toBeDisabled();
  });

  it("refuses to submit without a value", async () => {
    open();
    // The suggestion arrives with the purpose catalog. Clearing before it lands
    // clears nothing, and what is typed then gets appended to it.
    await screen.findByDisplayValue("OpenAI");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Zendesk");
    expect(store()).toBeDisabled();
  });

  it("sends the name, the description and a payload carrying its own kind", async () => {
    const onSubmit = open();

    // The suggestion arrives with the purpose catalog. Clearing before it lands
    // clears nothing, and what is typed then gets appended to it.
    await screen.findByDisplayValue("OpenAI");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Zendesk");
    // The note is folded under More options; nothing else a key needs is.
    await userEvent.click(screen.getByRole("button", { name: "More options" }));
    await userEvent.type(screen.getByLabelText(/Note/), "Ticketing");
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-x");
    await userEvent.click(store());

    expect(onSubmit).toHaveBeenCalledWith({
      name: "Zendesk",
      description: "Ticketing",
      value: { kind: "api_key", api_key: "sk-x" },
      // What it is for, and how far it reaches - both sent explicitly, so the
      // server never has to guess what an older client meant. The form opens
      // on the first model provider because that is what most keys are; the
      // two questions above it are what change it.
      purpose: "openai",
      visibility: "org",
    });
  });

  it("stores the key for the addresses typed with it", async () => {
    const onSubmit = open();

    await screen.findByDisplayValue("OpenAI");
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-x");
    await userEvent.type(
      screen.getByLabelText("Addresses this key may be sent to"),
      "https://gateway.example.com/v1{enter}{enter} http://vllm.internal:8000 ",
    );
    await userEvent.click(store());

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        endpoints: ["https://gateway.example.com/v1", "http://vllm.internal:8000"],
      }),
    );
  });

  it("puts a refused address on the field, with its line", async () => {
    const body = {
      error: {
        code: "VALIDATION_ERROR",
        message: "Validation failed",
        details: {
          fields: [{ field: "endpoints.1", message: "Leave credentials out of the URL" }],
        },
      },
    };
    const onSubmit = open(vi.fn().mockRejectedValue(new ApiError(422, "Validation failed", body)));

    await screen.findByDisplayValue("OpenAI");
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-x");
    await userEvent.type(
      screen.getByLabelText("Addresses this key may be sent to"),
      "https://a.example{enter}https://u:p@b.example",
    );
    await userEvent.click(store());

    expect(onSubmit).toHaveBeenCalled();
    expect(await screen.findByText("Line 2: Leave credentials out of the URL")).toBeInTheDocument();
  });

  it("sends no description rather than an empty one", async () => {
    // `null` is "nobody said", which is what the backend stores. An empty
    // string would render as a blank line under every such row.
    const onSubmit = open();
    // The suggestion arrives with the purpose catalog. Clearing before it lands
    // clears nothing, and what is typed then gets appended to it.
    await screen.findByDisplayValue("OpenAI");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Zendesk");
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-x");
    await userEvent.click(store());

    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ description: null }));
  });

  it("puts a name already in use under the name, not in a toast", async () => {
    // The refusal people actually hit here, because the obvious name for a
    // secret is the service it belongs to and somebody already used it. It is
    // fixable in the field they are looking at.
    const body = {
      error: {
        code: "ALREADY_EXISTS",
        message: "A secret with this name already exists",
        details: {},
      },
    };
    open(vi.fn().mockRejectedValue(new ApiError(409, parseErrorMessage(body), body)));

    // The suggestion arrives with the purpose catalog. Clearing before it lands
    // clears nothing, and what is typed then gets appended to it.
    await screen.findByDisplayValue("OpenAI");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Zendesk");
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-x");
    await userEvent.click(store());

    expect(await screen.findByText(/already exists/)).toBeInTheDocument();
  });

  it("wires every label to the control it names", () => {
    const { container } = render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );
    const labels = Array.from(container.ownerDocument.querySelectorAll<HTMLLabelElement>("label"));

    expect(labels.length).toBeGreaterThan(0);
    for (const label of labels) {
      expect(label.htmlFor, `"${label.textContent}" names no control`).not.toBe("");
      expect(document.getElementById(label.htmlFor)).not.toBeNull();
    }
  });
});

describe("RotateSecretDialog", () => {
  function open(onSubmit = vi.fn().mockResolvedValue({}), secret: Secret | null = STORED) {
    render(
      <RotateSecretDialog
        secret={secret}
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={onSubmit}
        isPending={false}
      />,
    );
    return onSubmit;
  }

  it("rotates a Dropbox credential by paste with no account field and no account in the payload", async () => {
    const onSubmit = vi.fn().mockResolvedValue({});
    render(
      <RotateSecretDialog
        secret={{ ...STORED, kind: "dropbox_app" }}
        onOpenChange={vi.fn()}
        kinds={[DROPBOX_APP]}
        onSubmit={onSubmit}
        isPending={false}
      />,
    );
    expect(screen.queryByLabelText(/Dropbox account/)).toBeNull();
    await userEvent.type(screen.getByLabelText(/App key/, { selector: "input" }), "abc123");
    await userEvent.type(
      screen.getByLabelText(/App secret/, { selector: "input" }),
      "secret-value",
    );
    await userEvent.type(
      screen.getByLabelText(/Refresh token/, { selector: "input" }),
      "r".repeat(64),
    );
    await userEvent.click(screen.getByRole("button", { name: "Rotate" }));

    const sent = onSubmit.mock.calls[0]?.[0].value;
    expect(sent).toMatchObject({ kind: "dropbox_app", refresh_token: "r".repeat(64) });
    expect(sent).not.toHaveProperty("account_id");
  });

  it("stays shut when nothing is being rotated", () => {
    open(vi.fn(), null);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says the old value is replaced and bound agents keep working", () => {
    // Both halves matter: somebody who has not written the old key down
    // elsewhere needs the warning, and somebody worried about their agents
    // needs the reassurance.
    open();
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(/old value is replaced on save/i);
    expect(dialog).toHaveTextContent(/keep working/i);
  });

  it("names the value being replaced by the four characters it ends with", () => {
    open();
    expect(screen.getByText(/····4Q2X/)).toBeInTheDocument();
  });

  it("asks only for a new value, because the kind cannot change", () => {
    // The server refuses a change of shape with a 400: a capability bound to an
    // api_key cannot be handed an AWS key pair by whoever rotated it.
    open();
    expect(screen.getByLabelText(/Api Key/, { selector: "input" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Kind")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
  });

  it("rotates against the id, keeping the kind the secret already has", async () => {
    const onSubmit = open();

    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-new");
    await userEvent.click(screen.getByRole("button", { name: "Rotate" }));

    expect(onSubmit).toHaveBeenCalledWith({
      id: "s1",
      value: { kind: "api_key", api_key: "sk-new" },
    });
  });

  it("leaves the stored addresses to the server when the field is not edited", async () => {
    const onSubmit = open(vi.fn().mockResolvedValue({}), {
      ...STORED,
      endpoints: ["https://gateway.example.com/v1"],
    });

    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-new");
    await userEvent.click(screen.getByRole("button", { name: "Rotate" }));

    expect(onSubmit).toHaveBeenCalledWith({
      id: "s1",
      value: { kind: "api_key", api_key: "sk-new" },
    });
  });

  it("keeps where the key may go unless the new value says otherwise", async () => {
    const onSubmit = open(vi.fn().mockResolvedValue({}), {
      ...STORED,
      endpoints: ["https://gateway.example.com/v1"],
    });
    const field = screen.getByLabelText("Addresses this key may be sent to");
    expect(field).toHaveValue("https://gateway.example.com/v1");

    await userEvent.type(field, "{enter}http://vllm.internal:8000");
    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-new");
    await userEvent.click(screen.getByRole("button", { name: "Rotate" }));

    expect(onSubmit).toHaveBeenCalledWith({
      id: "s1",
      value: { kind: "api_key", api_key: "sk-new" },
      endpoints: ["https://gateway.example.com/v1", "http://vllm.internal:8000"],
    });
  });

  it("refuses an empty rotation", async () => {
    // Saving nothing would be a request the server rejects, and on a control
    // labelled "Rotate" it reads as having replaced the key with nothing.
    open();
    expect(screen.getByRole("button", { name: "Rotate" })).toBeDisabled();
  });

  it("puts a refusal about the value beside the field it was pasted into", async () => {
    // The refusal this exists for: a truncated paste or the wrong kind of
    // Google credential is otherwise indistinguishable from a working one until
    // a run fails hours later with nothing pointing back at the paste. The
    // server names the field under `value.`, and it has to reach the input the
    // form calls by its leaf name.
    const vertex: Secret = {
      id: "s2",
      name: "Vertex",
      description: null,
      kind: "gcp_service_account",
      hint: "com",
    };
    const body = {
      error: {
        code: "VALIDATION_ERROR",
        message: "Validation failed",
        details: {
          fields: [
            {
              field: "value.service_account_json",
              message: "This is not a service account key - its 'type' is not service_account",
            },
          ],
        },
      },
    };
    open(vi.fn().mockRejectedValue(new ApiError(422, parseErrorMessage(body), body)), vertex);

    await userEvent.type(
      screen.getByLabelText(/Service Account Json/, { selector: "input" }),
      "{{}",
    );
    await userEvent.click(screen.getByRole("button", { name: "Rotate" }));

    expect(await screen.findByText(/not a service account key/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Service Account Json/, { selector: "input" })).toBeInvalid();
  });
});

describe("AddSecretDialog · choosing what a key is for", () => {
  it("asks for the family first, and narrows the list to it", async () => {
    // Thirty-one services in one select is a scroll. Three answers rule out
    // most of it: picking "Web search" turns the second question into a choice
    // between three, not a hunt through every model provider.
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    await userEvent.click(await screen.findByRole("button", { name: /Web search/ }));
    await userEvent.click(screen.getByLabelText("Which one"));

    expect(screen.getByRole("option", { name: "Tavily" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "OpenAI" })).toBeNull();
  });

  it("stores what was chosen, not what the form opened on", async () => {
    const onSubmit = vi.fn();
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={onSubmit}
        isPending={false}
      />,
    );

    await userEvent.click(await screen.findByRole("button", { name: /Web search/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Tavily prod");
    await userEvent.type(screen.getByLabelText(/API key/i, { selector: "input" }), "tvly-abc");
    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ purpose: "tavily" }));
  });

  it("only asks which shape the credential is for a service it does not know", async () => {
    // Every named service declares its own shape. Asking twice is asking
    // somebody to disagree with the server, which then refuses the pair.
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

    await userEvent.click(await screen.findByRole("button", { name: /Model provider/ }));
    expect(screen.queryByLabelText("Kind")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /Something else/ }));
    expect(screen.getByLabelText("Kind")).toBeInTheDocument();
  });

  it("stores a GitHub OAuth App as a client id and a masked secret", async () => {
    // A named service carries its own shape, so no Kind picker appears: choosing
    // it renders the two fields the kind declares - the public client id as text
    // and the client secret masked.
    const onSubmit = vi.fn().mockResolvedValue({});
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={onSubmit}
        isPending={false}
      />,
    );

    await userEvent.click(await screen.findByRole("button", { name: /Something else/ }));
    await userEvent.click(screen.getByLabelText("Service"));
    await userEvent.click(screen.getByRole("option", { name: /GitHub OAuth App/ }));

    expect(screen.queryByLabelText("Kind")).toBeNull();
    expect(screen.getByLabelText(/Client ID/, { selector: "input" })).toHaveValue("");
    expect(screen.getByLabelText(/Client secret/, { selector: "input" })).toHaveAttribute(
      "type",
      "password",
    );

    await userEvent.type(
      screen.getByLabelText(/Client ID/, { selector: "input" }),
      "Iv1.0123456789abcdef",
    );
    await userEvent.type(
      screen.getByLabelText(/Client secret/, { selector: "input" }),
      "ghs-live-4242",
    );
    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        value: {
          kind: "github_oauth_app",
          client_id: "Iv1.0123456789abcdef",
          client_secret: "ghs-live-4242",
        },
        purpose: "github_oauth_app",
      }),
    );
  });
});

describe("AddSecretDialog · the name that follows the service", () => {
  const open = () =>
    render(
      <AddSecretDialog
        asksName
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        onSubmit={vi.fn()}
        isPending={false}
      />,
    );

  it("renames along with the service while the name is still a suggestion", async () => {
    // Switching provider used to leave the field reading "OpenAI" on an
    // Anthropic key - and this is a list people scan by name.
    open();
    expect(await screen.findByDisplayValue("OpenAI")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Web search/ }));

    expect(screen.getByLabelText("Name")).toHaveValue("Tavily");
  });

  it("never overwrites a name somebody typed", async () => {
    open();
    // The suggestion arrives with the purpose catalog. Clearing before it lands
    // clears nothing, and what is typed then gets appended to it.
    await screen.findByDisplayValue("OpenAI");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Prod billing key");

    await userEvent.click(screen.getByRole("button", { name: /Web search/ }));

    expect(screen.getByLabelText("Name")).toHaveValue("Prod billing key");
  });

  it("clears the suggestion for a service it cannot name", async () => {
    // "Something else" has no label worth pre-filling; leaving "OpenAI" there
    // would store a custom key called after a provider it has nothing to do with.
    open();
    await screen.findByDisplayValue("OpenAI");
    await userEvent.click(screen.getByRole("button", { name: /Something else/ }));

    expect(screen.getByLabelText("Name")).toHaveValue("");
  });
});

it("keeps an ingress credential shared when the caller requires organization visibility", async () => {
  const onSubmit = vi.fn().mockResolvedValue({});
  render(
    <AddSecretDialog
      asksName
      open
      onOpenChange={vi.fn()}
      kinds={KINDS}
      kind="api_key"
      fixedVisibility="org"
      onSubmit={onSubmit}
      isPending={false}
    />,
  );
  expect(screen.getByRole("combobox", { name: "Who can use it" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Name"), "Webhook signing");
  await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "signing-value");
  await userEvent.click(screen.getByRole("button", { name: "Store key" }));
  expect(onSubmit).toHaveBeenCalledWith(
    expect.objectContaining({
      visibility: "org",
      value: { kind: "api_key", api_key: "signing-value" },
    }),
  );
});

describe("AddSecretDialog opened from the form that needs the key", () => {
  const added = (over: Partial<ComponentProps<typeof AddSecretDialog>> = {}) => {
    const onSubmit = vi.fn().mockResolvedValue({});
    render(
      <AddSecretDialog
        open
        onOpenChange={vi.fn()}
        kinds={KINDS}
        isPending={false}
        onSubmit={onSubmit}
        {...over}
      />,
    );
    return onSubmit;
  };
  const taken = (name: string) =>
    new ApiError(409, "taken", {
      error: { code: "ALREADY_EXISTS", message: "taken", details: { name } },
    });

  it("asks for no name, and numbers the service's own when it is taken", async () => {
    const onSubmit = added({ purposeId: "openai" });
    onSubmit.mockRejectedValueOnce(taken("OpenAI"));
    await waitFor(() => expect(screen.queryByLabelText("Name")).toBeNull());

    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-1");
    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(onSubmit.mock.calls.map(([data]) => data.name)).toEqual(["OpenAI", "OpenAI 2"]);
  });

  it("names a fixed kind after the kind", async () => {
    const onSubmit = added({ kind: "api_key" });
    expect(screen.queryByLabelText("Name")).toBeNull();

    await userEvent.type(screen.getByLabelText(/Api Key/, { selector: "input" }), "sk-1");
    await userEvent.click(screen.getByRole("button", { name: "Store key" }));

    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ name: "API key" }));
  });
});
