import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { PublicArtifact } from "./public-artifact";
import { PublicExecutionSettings } from "./public-execution-settings";
import type { OpenPublicArtifact } from "@/types/artifact";

const { unlock, form } = vi.hoisted(() => ({ unlock: vi.fn(), form: vi.fn() }));
vi.mock("@/hooks/use-artifacts", () => ({ usePublicArtifactUnlock: unlock }));
vi.mock("@/hooks/use-public-form", () => ({ usePublicForm: form }));
vi.mock("@/components/artifacts/artifact-frame", () => ({
  ArtifactFrameView: () => <div data-testid="frame" />,
}));

const artifact: OpenPublicArtifact = {
  password_required: false,
  title: "Report",
  published_at: "2026-11-10T15:00:00Z",
  view: {
    url: "https://content.example/api/v1/artifact-content/token",
    nonce: "nonce",
    live: false,
    injected: false,
    awaiting_consent: false,
    bindings: 0,
    expires_at: "2026-11-12T00:00:00Z",
    actions_enabled: false,
    actions: [],
    version: {
      id: "v1",
      number: 1,
      media_type: "text/html",
      size_bytes: 10,
      run_id: null,
      restored_from: null,
      consent_state: "not_needed",
      created_at: "2026-11-10T15:00:00Z",
    },
  },
};

beforeEach(() => {
  unlock.mockReturnValue({ data: undefined, error: null, isPending: false, mutate: vi.fn() });
  form.mockReturnValue({ sent: null, dismiss: vi.fn() });
});

it("applies the server preference to an opened app", () => {
  const { rerender } = render(<PublicArtifact artifact={artifact} publicKey="key" />);
  expect(screen.getByRole("link")).toHaveAttribute(
    "href",
    "https://github.com/vstorm-co/agenticos",
  );
  rerender(
    <PublicArtifact
      artifact={{ ...artifact, show_agenticos_attribution: false }}
      publicKey="key"
    />,
  );
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  expect(screen.getByTestId("frame")).toBeInTheDocument();
});

it("waits until a password-protected page is unlocked before showing branding", () => {
  const locked = { password_required: true, title: null, published_at: null, view: null } as const;
  const { rerender } = render(<PublicArtifact artifact={locked} publicKey="key" />);
  expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  unlock.mockReturnValue({ data: artifact });
  rerender(<PublicArtifact artifact={locked} publicKey="key" />);
  expect(screen.getByRole("contentinfo")).toBeVisible();
});

it("switches from a public viewer to the trusted host only when a grant is present", () => {
  const interactive_url = "https://content.example/api/v1/artifact-embed/key";
  const { rerender } = render(
    <PublicArtifact
      artifact={{ ...artifact, interactive_url, view: { ...artifact.view, form_enabled: true } }}
      publicKey="key"
    />,
  );
  expect(form).toHaveBeenLastCalledWith(expect.objectContaining({ enabled: false }));
  expect(screen.getByTitle("Report")).toHaveAttribute("src", interactive_url);
  expect(screen.queryByTestId("frame")).not.toBeInTheDocument();
  rerender(<PublicArtifact artifact={artifact} publicKey="key" />);
  expect(screen.getByTestId("frame")).toBeInTheDocument();
});

it("requires a reviewed workflow and leaves visitor files off by default", () => {
  const onSave = vi.fn().mockResolvedValue(true);
  const versions = {
    app_version_id: "app-v1",
    workflow_id: "flow",
    workflow_version_id: "flow-v2",
  };
  const link = {
    expires_at: null,
    pinned_version_id: null,
    pinned_version: null,
    password_protected: false,
    view_count: 0,
    last_viewed_at: null,
    embed_origins: [],
    embed_url: null,
  };
  const { container, rerender } = render(
    <PublicExecutionSettings link={link} saving={false} onSave={onSave} />,
  );
  expect(container).toBeEmptyDOMElement();
  const execution_choices = [{ ...versions, label: "Generate", name: "Build", version: 2 }];
  rerender(
    <PublicExecutionSettings
      link={{ ...link, execution_choices }}
      saving={false}
      onSave={onSave}
    />,
  );
  const form = container.querySelector("form");
  if (!form) throw new Error("Missing visitor settings");
  fireEvent.submit(form);
  expect(onSave).toHaveBeenCalledWith(
    expect.objectContaining({ ...versions, max_files: 0, results: false, suffixes: [] }),
  );
  for (const toggle of screen.getAllByRole("switch")) fireEvent.click(toggle);
  fireEvent.submit(form);
  expect(onSave).toHaveBeenLastCalledWith(
    expect.objectContaining({ ...versions, results: true, max_files: expect.any(Number) }),
  );
  rerender(
    <PublicExecutionSettings
      link={{
        ...link,
        execution_choices,
        execution: {
          ...versions,
          results: true,
          max_files: 2,
          max_mb: 5,
          suffixes: ["pdf"],
          retention_hours: 24,
          runs_per_minute: 3,
        },
      }}
      saving={false}
      onSave={onSave}
    />,
  );
  fireEvent.click(screen.getByRole("button"));
  expect(onSave).toHaveBeenLastCalledWith(null);
});

it("relays the page's form only when the server enabled it, with the link's password", () => {
  const { rerender } = render(<PublicArtifact artifact={artifact} publicKey="key" />);
  expect(form).toHaveBeenLastCalledWith(
    expect.objectContaining({ enabled: false, publicKey: "key", nonce: "nonce", version: 1 }),
  );

  const withForm = { ...artifact, view: { ...artifact.view, form_enabled: true } };
  const locked = { password_required: true, title: null, published_at: null, view: null } as const;
  unlock.mockReturnValue({ data: withForm, variables: "pw" });
  rerender(<PublicArtifact artifact={locked} publicKey="key" />);

  expect(form).toHaveBeenLastCalledWith(
    expect.objectContaining({ enabled: true, publicKey: "key", password: "pw" }),
  );
});

it("shows the visitor what the page sent and how it went, until they close it", () => {
  const dismiss = vi.fn();
  form.mockReturnValue({ sent: { text: "name: Ada", result: null }, dismiss });
  const { rerender } = render(<PublicArtifact artifact={artifact} publicKey="key" />);
  expect(screen.getByRole("status")).toHaveTextContent("name: Ada");

  form.mockReturnValue({ sent: { text: "name: Ada", result: { status: "sent" } }, dismiss });
  rerender(<PublicArtifact artifact={artifact} publicKey="key" />);
  const sentText = screen.getByRole("status").textContent;

  form.mockReturnValue({
    sent: { text: "name: Ada", result: { status: "rate_limited" } },
    dismiss,
  });
  rerender(<PublicArtifact artifact={artifact} publicKey="key" />);
  expect(screen.getByRole("status").textContent).not.toBe(sentText);
  expect(screen.getByRole("status")).toHaveTextContent("name: Ada");

  fireEvent.click(within(screen.getByRole("status")).getByRole("button"));
  expect(dismiss).toHaveBeenCalled();
});
