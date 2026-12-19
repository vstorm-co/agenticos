import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { LOGO_DATA_URI } from "@/lib/logo.generated";
import { AccountCredentialsSource } from "./account-credentials-source";

it("shows the canonical AgenticOS mark and lets the user change the connection method", async () => {
  const onChange = vi.fn();
  render(
    <AccountCredentialsSource
      value="own"
      bridgeStatus="ready"
      locked={false}
      onChange={onChange}
    />,
  );
  expect(screen.getByAltText("")).toHaveAttribute("src", LOGO_DATA_URI);
  const managed = screen.getByRole("radio", { name: /Continue with AgenticOS/ });
  await userEvent.click(managed);
  expect(onChange).toHaveBeenCalledWith("agenticos");
  expect(managed).toHaveClass("sr-only");
});

it("explains where tokens go when the shared application is selected", () => {
  render(
    <AccountCredentialsSource
      value="agenticos"
      bridgeStatus="ready"
      locked={false}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByText(/Tokens are exchanged through our bridge/)).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: /Continue with AgenticOS/ })).toBeChecked();
});

it("keeps an unavailable managed account locked during repair", () => {
  render(
    <AccountCredentialsSource
      value="agenticos"
      bridgeStatus="unavailable"
      locked
      onChange={vi.fn()}
    />,
  );
  for (const radio of screen.getAllByRole("radio")) expect(radio).toBeDisabled();
  expect(screen.getByText("Not available on this deployment yet.")).toBeInTheDocument();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it.each(["disabled", "unconfigured"] as const)(
  "shows how to request access when Bridge is %s",
  async (bridgeStatus) => {
    const onChange = vi.fn();
    const { rerender } = render(
      <AccountCredentialsSource
        value="own"
        bridgeStatus={bridgeStatus}
        locked={false}
        onChange={onChange}
      />,
    );
    const agenticos = screen.getByRole("radio", { name: /Continue with AgenticOS/ });
    expect(agenticos).toBeEnabled();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    await userEvent.click(agenticos);
    expect(onChange).toHaveBeenCalledWith("agenticos");
    rerender(
      <AccountCredentialsSource
        value="agenticos"
        bridgeStatus={bridgeStatus}
        locked={false}
        onChange={onChange}
      />,
    );
    expect(screen.getByRole("radio", { name: /Use your own credentials/ })).toBeEnabled();
    expect(screen.getByRole("link", { name: "kacper.wlodarczyk@vstorm.co" })).toHaveAttribute(
      "href",
      "mailto:kacper.wlodarczyk@vstorm.co",
    );
  },
);
