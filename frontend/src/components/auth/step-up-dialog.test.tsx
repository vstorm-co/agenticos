import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { StepUpDialog } from "./step-up-dialog";
import { ApiError } from "@/lib/api-error";
import { useStepUpStore } from "@/stores";

const post = vi.fn();

const logout = vi.fn();

vi.mock("@/lib/api-client", () => ({ apiClient: { post: (...args: unknown[]) => post(...args) } }));
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ logout }) }));

function ask(method: "password" | "sign_in") {
  let answer!: Promise<boolean>;
  act(() => {
    answer = useStepUpStore.getState().ask(method);
  });
  return answer;
}

function wrongPassword() {
  return new ApiError(400, "That password is not right", {
    error: {
      code: "BAD_REQUEST",
      message: "That password is not right",
      details: { fields: [{ field: "password", message: "That password is not right" }] },
    },
  });
}

beforeEach(() => {
  post.mockReset();
  logout.mockReset();
});

afterEach(() => {
  act(() => useStepUpStore.getState().settle(false));
  vi.unstubAllGlobals();
});

describe("StepUpDialog", () => {
  it("shows nothing while no action waits on the person", () => {
    render(<StepUpDialog />);

    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("confirms with the password, and lets the action go through", async () => {
    post.mockResolvedValue({ confirmed: true });
    render(<StepUpDialog />);
    const answer = ask("password");

    await userEvent.type(await screen.findByLabelText("Password"), "the-password");
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await expect(answer).resolves.toBe(true);
    expect(post).toHaveBeenCalledWith("/auth/step-up", { password: "the-password" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("says a wrong password is wrong, and keeps asking", async () => {
    post.mockRejectedValueOnce(wrongPassword());
    render(<StepUpDialog />);
    ask("password");

    await userEvent.type(await screen.findByLabelText("Password"), "not-it{Enter}");

    expect(await screen.findByText("That password is not right.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("says when it could not confirm for another reason", async () => {
    post.mockRejectedValueOnce(new Error("offline"));
    render(<StepUpDialog />);
    ask("password");

    await userEvent.type(await screen.findByLabelText("Password"), "the-password{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't confirm it's you. Try again.",
    );
  });

  it("sends nothing until a password is typed", async () => {
    render(<StepUpDialog />);
    ask("password");

    await userEvent.type(await screen.findByLabelText("Password"), "{Enter}");

    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
  });

  it("declines when the person cancels or closes it", async () => {
    render(<StepUpDialog />);
    const cancelled = ask("password");
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await expect(cancelled).resolves.toBe(false);

    const closed = ask("password");
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    await expect(closed).resolves.toBe(false);
  });

  it("sends an account without a password to sign in again", async () => {
    render(<StepUpDialog />);
    const answer = ask("sign_in");

    expect(
      await screen.findByText(
        "This change outlasts your session. Sign in again, then make it once more.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in again" }));

    await expect(answer).resolves.toBe(false);
    expect(logout).toHaveBeenCalledWith(`${window.location.pathname}${window.location.search}`);
  });
  it("a late password check cannot confirm a newer action or retain the previous password", async () => {
    let finishOld!: () => void;
    post.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finishOld = resolve;
        }),
    );
    render(<StepUpDialog />);
    const first = ask("password");
    await userEvent.type(await screen.findByLabelText("Password"), "old-secret{Enter}");
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

    act(() => useStepUpStore.getState().settle(false));
    await expect(first).resolves.toBe(false);
    const second = ask("password");
    let secondSettled = false;
    void second.then(() => {
      secondSettled = true;
    });
    expect(await screen.findByLabelText("Password")).toHaveValue("");
    await act(async () => finishOld());

    expect(secondSettled).toBe(false);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Password"), "new-secret");
    post.mockResolvedValueOnce({ confirmed: true });
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await expect(second).resolves.toBe(true);
  });
});
