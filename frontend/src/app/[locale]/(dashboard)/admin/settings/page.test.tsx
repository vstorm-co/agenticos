import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BrandingProvider } from "@/components/branding/branding-provider";
import { ApiError } from "@/lib/api-error";
import { BUILT_IN_BRANDING } from "@/lib/branding";
import { DeploymentSettingsForm } from "@/components/admin/deployment-settings-form";
import type { DeploymentSettings, DeploymentSettingsPatch } from "@/hooks/use-deployment-settings";
import DeploymentSettingsPage from "./page";

// APNs has its own query-backed form and tests; this suite covers deployment settings.
vi.mock("@/components/admin/apns-key-card", () => ({ ApnsKeyCard: () => null }));

vi.mock("@/lib/api-client", () => ({
  apiClient: {
    get: vi.fn(async (path: string) => {
      if (path === "/admin/diagnostics")
        return {
          enabled: true,
          collector: "https://analytics.example.com",
          instance_id: null,
          last_attempt: null,
          last_success: null,
          last_error: null,
        };
      if (path === "/admin/updates")
        return {
          configured: false,
          reachable: false,
          pipeline_url: null,
          operation: null,
        };
      if (path === "/releases/latest") return { latest: null };
      throw new Error(`Unexpected request: ${path}`);
    }),
  },
}));

function queryWrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>
        <BrandingProvider
          branding={{ ...BUILT_IN_BRANDING, signInProviders: settings?.sign_in_providers ?? [] }}
        >
          {children}
        </BrandingProvider>
      </QueryClientProvider>
    );
  };
}

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
const save =
  vi.fn<(changes: DeploymentSettingsPatch, callbacks: { onSuccess: () => void }) => void>();
let settings: DeploymentSettings | null = null;
let error: Error | null = null;
let saveError: Error | null = null;
let loading = true;
vi.mock("@/hooks/use-deployment-settings", async () => {
  const actual = await vi.importActual<typeof import("@/hooks/use-deployment-settings")>(
    "@/hooks/use-deployment-settings",
  );
  return {
    ...actual,
    useDeploymentSettings: () => ({
      settings,
      isLoading: loading,
      error,
      refetch: vi.fn(),
      save: { mutate: save, isPending: false, error: saveError },
      uploadImage: { mutate: vi.fn(), isPending: false },
      clearImage: { mutate: vi.fn(), isPending: false },
    }),
  };
});
vi.mock("@/hooks/use-admin-organizations", () => ({
  useAdminOrganizations: () => ({
    organizations: [
      { id: "a", name: "Acme A" },
      { id: "b", name: "Acme B" },
    ],
  }),
}));

const SAVED: DeploymentSettings = {
  app_name: "Acme",
  tagline: null,
  description: null,
  logo_version: null,
  favicon_version: null,
  footer_text: null,
  terms_url: null,
  privacy_url: null,
  signup_mode: "open",
  allowed_email_domains: [],
  maintenance_mode: false,
  maintenance_message: null,
  announcement: null,
  announcement_level: "info",
  max_organizations_per_user: null,
  max_agents_per_organization: null,
  max_single_file_mb: 100,
  upload_ceiling_mb: 100,
  chat_upload_ceiling_mb: 100,
  stored_workspace_bytes: 160 * 1024 * 1024,
  max_project_files_mb: 3072,
  max_chat_files_mb: null,
  max_knowledge_base_files_mb: 3072,
  notify_impersonated_users: false,
  personal_organizations: true,
  default_organization_id: null,
  default_organization_role: "member",
  dictation_compressed_audio: false,
  updated_at: null,
};

beforeEach(() => {
  window.history.replaceState(null, "", "/admin/settings");
  settings = null;
  error = null;
  loading = true;
  saveError = null;
  save.mockReset();
});

describe("deployment settings loading", () => {
  it("keeps the actual form cards and controls mounted until the saved values arrive", () => {
    const { container, rerender } = render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    // Only form surfaces matter here; a decorative header may change freely.
    const formCards = () =>
      Array.from(
        container.querySelectorAll('[data-slot="settings-card"],[data-slot="service-card"]'),
      ).filter((card) => card.querySelector("input,textarea,button[role=combobox]") !== null);
    const cards = formCards();
    const inputs = Array.from(container.querySelectorAll("input,textarea,button[role=combobox]"));
    expect(cards.length).toBeGreaterThan(0);
    expect(inputs.length).toBeGreaterThan(10);
    expect(screen.getByRole("status", { name: /loading/i })).toBeInTheDocument();
    expect(container.querySelector("[inert]")).toHaveAttribute("aria-hidden", "true");
    settings = SAVED;
    loading = false;
    rerender(<DeploymentSettingsPage />);
    expect(formCards()).toEqual(cards);
    expect(Array.from(container.querySelectorAll("input,textarea,button[role=combobox]"))).toEqual(
      inputs,
    );
    // Loaded, nothing is held inert but a folded card a person has not opened.
    expect(container.querySelector("[inert] #app-name")).toBeNull();
    expect(screen.queryByRole("status", { name: /loading/i })).not.toBeInTheDocument();
    const name = container.querySelector<HTMLInputElement>("#app-name");
    if (name === null) throw new Error("missing name input");
    expect(name).toHaveValue("Acme");
    fireEvent.change(name, { target: { value: "Updated" } });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(save).toHaveBeenCalledWith({ app_name: "Updated" }, expect.any(Object));
  });

  it("shows numeric defaults and keeps chat and project totals linked until explicitly separated", async () => {
    settings = SAVED;
    loading = false;
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    await userEvent.click(screen.getByRole("tab", { name: "File limits" }));
    const perFile = screen.getByLabelText("Maximum per file (MiB)");
    expect(perFile).toBeVisible();
    expect(screen.getByText(/160 MiB/)).toBeVisible();
    expect(perFile).toHaveValue(100);
    expect(screen.getByLabelText("Files per knowledge base (MiB)")).toHaveValue(3072);
    expect(screen.getByLabelText("Files per project (MiB)")).toHaveValue(3072);
    const chat = screen.getByLabelText("Attachments per chat (MiB)");
    expect(chat).toHaveValue(3072);
    expect(chat).toBeDisabled();
    fireEvent.change(perFile, { target: { value: "101" } });
    expect(screen.getByRole("button", { name: /^Save$/ })).toBeDisabled();
    fireEvent.change(perFile, { target: { value: "80" } });
    fireEvent.change(screen.getByLabelText("Files per project (MiB)"), {
      target: { value: "5120" },
    });
    expect(chat).toHaveValue(5120);
    const linked = screen.getByRole("switch", { name: "Use the project limit" });
    await userEvent.click(linked);
    expect(chat).toBeEnabled();
    fireEvent.change(chat, { target: { value: "1024" } });
    expect(chat).toHaveValue(1024);
    await userEvent.click(linked);
    expect(chat).toHaveValue(5120);
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    expect(save).toHaveBeenCalledWith(
      { max_single_file_mb: 80, max_project_files_mb: 5120, max_chat_files_mb: null },
      expect.any(Object),
    );
  });

  it("keeps drafts across sections and discards them without saving", async () => {
    settings = SAVED;
    loading = false;
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    expect(screen.getByRole("tab", { name: /^Identity$/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "New name" } });
    await userEvent.click(screen.getByRole("tab", { name: "Access & accounts" }));
    expect(screen.queryByLabelText("Name")).not.toBeVisible();
    expect(screen.getByRole("tab", { name: "Access & accounts" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await userEvent.click(screen.getByRole("tab", { name: /^Identity$/ }));
    expect(screen.getByLabelText("Name")).toHaveValue("New name");
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.getByLabelText("Name")).toHaveValue("Acme");
    expect(screen.queryByRole("button", { name: /^Save$/ })).not.toBeInTheDocument();
    expect(save).not.toHaveBeenCalled();
  });

  it("previews Member after moving a custom default and restores the saved role on return", async () => {
    settings = {
      ...SAVED,
      default_organization_id: "a",
      default_organization_role: "custom",
      default_organization_custom_role_id: "qa",
    };
    loading = false;
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    await userEvent.click(screen.getByRole("tab", { name: "Access & accounts" }));
    const role = screen.getByLabelText("Role in the default organization");
    expect(role).toHaveTextContent("A custom role");
    const choose = async (label: string, name: string) => {
      await userEvent.click(screen.getByLabelText(label));
      await userEvent.click(screen.getByRole("option", { name }));
    };
    await choose("Default organization", "Acme B");
    expect(role).toHaveTextContent("member");
    await choose("Default organization", "Acme A");
    expect(role).toHaveTextContent("A custom role");
    await choose("Role in the default organization", "viewer");
    await choose("Default organization", "Acme B");
    expect(role).toHaveTextContent("viewer");
    expect(save).not.toHaveBeenCalled();
  });

  it("saves edited fields from different sections in a single patch", async () => {
    settings = SAVED;
    loading = false;
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Across sections" } });
    await userEvent.click(screen.getByRole("tab", { name: "Access & accounts" }));
    fireEvent.click(screen.getByRole("switch", { name: "Personal organizations" }));
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    expect(save).toHaveBeenCalledWith(
      { app_name: "Across sections", personal_organizations: false },
      expect.any(Object),
    );
    await userEvent.click(screen.getByRole("tab", { name: /^Updates & diagnostics$/ }));
    // The updates card lays its facts out as labelled rows.
    expect(screen.getByText("Installed version")).toBeVisible();
  });

  it("reports a failed read instead of offering a default-valued form", () => {
    loading = false;
    error = new Error("down");
    const { container } = render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    expect(container.querySelector("#app-name")).toBeNull();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

it("guides setup from access settings and advances only when edited settings have saved", async () => {
  settings = SAVED;
  loading = false;
  const next = vi.fn();
  render(<DeploymentSettingsForm onContinue={next} />, { wrapper: queryWrapper() });
  expect(screen.getByRole("tab", { name: "Access & accounts" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  fireEvent.click(screen.getByRole("switch", { name: "Personal organizations" }));
  fireEvent.click(screen.getByRole("button", { name: "Save and continue" }));
  expect(next).not.toHaveBeenCalled();
  expect(save).toHaveBeenCalledWith({ personal_organizations: false }, expect.any(Object));
  const firstSave = save.mock.calls[0];
  if (!firstSave) throw new Error("Expected deployment settings to be saved");
  act(() => firstSave[1].onSuccess());
  expect(next).toHaveBeenCalledOnce();
});

it("saves only the edited currency document", async () => {
  settings = SAVED;
  loading = false;
  const user = userEvent.setup();
  render(<DeploymentSettingsForm />, { wrapper: queryWrapper() });
  await user.click(screen.getByRole("tab", { name: "Services & costs" }));
  await user.type(screen.getByLabelText("Currency code"), "EUR");
  await user.type(screen.getByLabelText("Units per USD"), "0.9");
  await user.click(screen.getByRole("button", { name: "Add currency" }));
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(save).toHaveBeenCalledWith(
    { currency_settings: { default_currency: "USD", rates: { USD: "1", EUR: "0.9" } } },
    expect.any(Object),
  );
});

it("previews the environment values before saving a cleared currency override", async () => {
  settings = {
    ...SAVED,
    currency_settings: { default_currency: "EUR", rates: { USD: "1", EUR: "0.9" } },
    effective_currency_settings: { default_currency: "EUR", rates: { USD: "1", EUR: "0.9" } },
    environment_currency_settings: { default_currency: "USD", rates: { USD: "1" } },
  };
  loading = false;
  const user = userEvent.setup();
  render(<DeploymentSettingsForm />, { wrapper: queryWrapper() });
  await user.click(screen.getByRole("tab", { name: "Services & costs" }));
  await user.click(screen.getByRole("button", { name: "Use environment defaults" }));
  expect(screen.queryByLabelText("EUR per USD")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(save).toHaveBeenCalledWith({ currency_settings: null }, expect.any(Object));
});

describe("local sign-in policy", () => {
  it("saves the policy without resending other deployment settings", async () => {
    loading = false;
    settings = { ...SAVED, password_sign_in_enabled: true, sign_in_providers: ["oidc"] };
    window.history.replaceState(null, "", "/admin/settings?section=access");
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    await userEvent.click(screen.getByRole("switch", { name: "Allow local sign-in" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(save).toHaveBeenCalledWith({ password_sign_in_enabled: false }, expect.any(Object));
  });

  it("keeps the last visible sign-in method enabled", () => {
    loading = false;
    settings = { ...SAVED, password_sign_in_enabled: true, sign_in_providers: [] };
    window.history.replaceState(null, "", "/admin/settings?section=access");
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    expect(screen.getByRole("switch", { name: "Allow local sign-in" })).toBeDisabled();
  });

  it("shows the operator override without changing the saved switch", () => {
    loading = false;
    settings = { ...SAVED, password_sign_in_enabled: false, password_sign_in_forced: true };
    window.history.replaceState(null, "", "/admin/settings?section=access");
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    expect(screen.getByText(/operator recovery override currently enables/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Allow local sign-in" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Allow local sign-in" })).toBeEnabled();
  });
});

describe("confirmed email addresses", () => {
  it("saves the requirement alone", async () => {
    loading = false;
    settings = { ...SAVED, email_confirmation_required: false };
    window.history.replaceState(null, "", "/admin/settings?section=access");
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    const toggle = screen.getByRole("switch", { name: "Require confirmed email addresses" });
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(save).toHaveBeenCalledWith({ email_confirmation_required: true }, expect.any(Object));
  });

  it("shows why the server refused to require them", () => {
    loading = false;
    settings = { ...SAVED, email_confirmation_required: false };
    const message = "Configure email delivery before requiring confirmed addresses";
    saveError = new ApiError(400, message, {
      error: {
        code: "BAD_REQUEST",
        message,
        details: { fields: [{ field: "email_confirmation_required", message }] },
      },
    });
    window.history.replaceState(null, "", "/admin/settings?section=access");
    render(<DeploymentSettingsPage />, { wrapper: queryWrapper() });
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(
      screen.getByRole("switch", { name: "Require confirmed email addresses" }),
    ).toHaveAttribute("aria-invalid", "true");
  });
});
