import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/layout/auth-guard", () => ({
  AuthGuard: ({ children }: { children: ReactNode }) => <div data-testid="auth">{children}</div>,
}));
vi.mock("@/components/layout/active-org-guard", () => ({
  ActiveOrgGuard: () => <span data-testid="tenant-guard" />,
}));
vi.mock("@/components/layout/account-locale", () => ({ AccountLocale: () => null }));
vi.mock("@/components/layout/account-appearance", () => ({ AccountAppearance: () => null }));

import InvitationLayout from "./layout";

describe("the invitation pages' frame", () => {
  it("keeps the tenant guard watching, so accepting drops the previous organization's cache", () => {
    render(
      <InvitationLayout>
        <p>Join Northwind</p>
      </InvitationLayout>,
    );
    expect(screen.getByTestId("auth")).toContainElement(screen.getByTestId("tenant-guard"));
    expect(screen.getByText("Join Northwind")).toBeVisible();
  });
});
