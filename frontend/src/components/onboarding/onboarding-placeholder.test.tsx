import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Organization, User } from "@/types";
import { useAuthStore, useOrgStore } from "@/stores";
import { OnboardingPlaceholder } from "./onboarding-placeholder";
vi.mock("@/components/layout/auth-guard", () => ({
  AuthGuard: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/components/layout/active-org-guard", () => ({ ActiveOrgGuard: () => null }));
vi.mock("@/components/layout/account-locale", () => ({ AccountLocale: () => null }));
const testState = vi.hoisted(() => ({ organizations: [] as Organization[] }));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({ data: testState.organizations }),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ error: null }) }));
vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ logout: vi.fn() }),
  useReauthenticate: () => vi.fn(),
}));
vi.mock("@/components/settings/totp-settings", () => ({
  TotpSettings: () => <button>Enable two-step verification</button>,
}));
vi.mock("./start-entry", () => ({ StartEntry: () => <h1>First task</h1> }));
it("routes historical onboarding links into the working start hub", () => {
  renderOnboarding();
  expect(screen.getByRole("heading", { name: "First task" })).toBeVisible();
});

vi.mock("@/components/layout/account-appearance", () => ({ AccountAppearance: () => null }));

function renderOnboarding() {
  const queryClient = new QueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <OnboardingPlaceholder />
    </QueryClientProvider>,
  );
}

it("offers MFA setup instead of attempting the wizard in a protected organization", () => {
  testState.organizations = [
    { id: "managed", name: "Northline", require_mfa: true } as Organization,
  ];
  useOrgStore.setState({ activeOrgId: "managed" });
  useAuthStore.setState({ user: { id: "member", mfa_verified: false } as User });
  try {
    renderOnboarding();
    expect(screen.getByRole("heading", { name: "Two-step verification required" })).toBeVisible();
    expect(screen.getByText(/To access Northline/)).toBeVisible();
    expect(screen.queryByRole("heading", { name: "First task" })).toBeNull();
  } finally {
    testState.organizations = [];
    useOrgStore.setState({ activeOrgId: null });
    useAuthStore.setState({ user: null });
  }
});
