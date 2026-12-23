import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AddChannelDialog } from "./add-channel-dialog";

vi.mock("@/hooks", () => ({ useOrganizationList: () => ({ data: [] }) }));
vi.mock("@/components/channels/transcription-fields", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/channels/transcription-fields")>()),
  TranscriptionFields: () => null,
}));

function open(onSubmit = vi.fn().mockResolvedValue(undefined)) {
  render(
    <AddChannelDialog
      open
      onOpenChange={vi.fn()}
      onSubmit={onSubmit}
      isPending={false}
      initialPlatform="feishu"
    />,
  );
  return onSubmit;
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { exact: false }), { target: { value } });
}

const FIELDS: Record<string, string> = {
  Name: "Ops assistant",
  "App Secret": "app-secret-of-this-app",
  "Tenant key": "tenant_1",
  "App ID": "cli_a1b2c3d4e5f6",
  "Encrypt Key": "encrypt-key-of-this-app",
  "Verification Token": "verification-token-of-this-app",
};

function fill(except?: string) {
  chooseEdition(/Webhook/);
  for (const [label, value] of Object.entries(FIELDS)) {
    if (label !== except) type(label, value);
  }
}

function chooseEdition(name: RegExp) {
  fireEvent.click(screen.getByRole("radio", { name }));
}

describe("registering a Feishu / Lark bot", () => {
  it.each([
    [/Feishu \(China\)/, "cn"],
    [/Lark \(international\)/, "intl"],
  ] as const)("creates a webhook bot for the %s edition", async (edition, region) => {
    const onSubmit = open();
    fill();
    chooseEdition(edition);

    fireEvent.click(screen.getByRole("button", { name: "Register" }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0]?.[0]).toMatchObject({
      platform: "feishu",
      token: FIELDS["App Secret"],
      feishu_region: region,
      feishu_tenant_key: FIELDS["Tenant key"],
      rate_answers: false,
      feishu_app_id: FIELDS["App ID"],
      feishu_verification_token: FIELDS["Verification Token"],
      webhook_secret: FIELDS["Encrypt Key"],
      webhook_mode: true,
    });
  });

  it.each([
    [/Feishu \(China\)/, "cn"],
    [/Lark \(international\)/, "intl"],
  ] as const)(
    "defaults to WebSocket and sends no hidden webhook secrets for %s",
    async (edition, region) => {
      const submit = open();
      expect(screen.getByRole("radio", { name: /WebSocket/ })).toBeChecked();
      expect(screen.queryByLabelText(/Encrypt Key/)).toBeNull();
      fill();
      chooseEdition(edition);
      chooseEdition(/WebSocket/);
      expect(screen.queryByLabelText(/Verification Token/)).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Register" }));
      await waitFor(() => expect(submit).toHaveBeenCalled());
      const data = submit.mock.calls[0]?.[0];
      expect(data).toMatchObject({
        webhook_mode: false,
        feishu_region: region,
        feishu_tenant_key: "tenant_1",
      });
      expect(data).not.toHaveProperty("webhook_secret");
      expect(data).not.toHaveProperty("feishu_verification_token");
    },
  );

  it("does not pick an edition for the operator", () => {
    open();
    fill();

    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
    for (const radio of screen.getAllByRole("radio", {
      name: /Feishu \(China\)|Lark \(international\)/,
    })) {
      expect(radio).toHaveAttribute("aria-checked", "false");
    }
  });

  it.each(Object.keys(FIELDS).filter((label) => label !== "Name"))(
    "requires every credential: %s",
    (missing) => {
      open();
      fill(missing);
      chooseEdition(/Feishu \(China\)/);

      expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
    },
  );

  it("refuses an App ID that is not one and secrets that are too short", () => {
    open();
    fill();
    chooseEdition(/Lark \(international\)/);
    type("App ID", "not an id");
    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();

    type("App ID", FIELDS["App ID"]!);
    type("Tenant key", "tenant:wrong");
    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
    type("Tenant key", "tenant_1");
    type("Verification Token", "short");
    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
  });

  it("keeps its three secrets in password inputs", () => {
    open();
    chooseEdition(/Webhook/);
    for (const label of ["App Secret", "Encrypt Key", "Verification Token"]) {
      expect(screen.getByLabelText(label, { exact: false })).toHaveAttribute("type", "password");
    }
  });
});
