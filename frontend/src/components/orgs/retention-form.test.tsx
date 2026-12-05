import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { toast } from "sonner";
import { SettingsDrafts } from "@/components/settings/settings-drafts";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { RetentionFormLoading } from "./retention-table";
import { RetentionForm } from "./retention-form";
import type { RetentionPolicy } from "@/lib/retention-api";

vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

vi.mock("next-intl", () => ({
  useTranslations:
    () =>
    (key: string, values?: Record<string, string | number>): string =>
      values ? `${key}:${Object.values(values).join(",")}` : key,
}));

function policy(overrides: Partial<RetentionPolicy> = {}): RetentionPolicy {
  return {
    requested: {},
    effective: { audit: 2190 },
    ceilings: {},
    audit_floor_days: 2190,
    conflicts: [],
    ...overrides,
  };
}

function renderForm(over: Partial<RetentionPolicy> = {}, onSave = vi.fn()) {
  render(<RetentionForm policy={policy(over)} isSaving={false} saved={false} onSave={onSave} />);
  return onSave;
}

describe("the retention form", () => {
  it("keeps a refused write editable and blocks navigation until discarded", async () => {
    const onSave = vi.fn().mockRejectedValue(new Error("Refused save"));
    renderForm({}, onSave);
    const box = screen.getByLabelText("classes.runs");
    await userEvent.type(box, "30");
    await userEvent.click(screen.getByRole("button", { name: "save" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(box).toHaveValue(30);
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("save"));
    expect(proceed).not.toHaveBeenCalled();
    expect(box).toHaveValue(30);
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("discard"));
    expect(proceed).toHaveBeenCalledOnce();
    expect(box).toHaveValue(null);
  });

  it("validates the period before direct or navigation-guard submission", async () => {
    const onSave = renderForm();
    await userEvent.type(screen.getByLabelText("classes.runs"), "0");
    await userEvent.click(screen.getByRole("button", { name: "save" }));
    expect(onSave).not.toHaveBeenCalled();
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("save"));
    expect(onSave).not.toHaveBeenCalled();
    expect(proceed).not.toHaveBeenCalled();
  });

  it("shows a row per class", () => {
    renderForm();

    expect(screen.getAllByRole("spinbutton")).toHaveLength(7);
  });

  it("says what actually sweeps beside what was asked for", () => {
    // A ceiling cuts a longer period, so the number that sweeps is frequently
    // not the number in the box - and a page showing only one is one somebody
    // argues with.
    renderForm({
      requested: { conversations: 3650 },
      effective: { conversations: 365, audit: 2190 },
      ceilings: { conversations: 365 },
    });

    expect(screen.getByText("cappedByDeployment:365")).toBeInTheDocument();
    expect(screen.getByText("atLeastDays:2190")).toBeInTheDocument();
  });

  it("says the plain period where nothing bounded it", () => {
    renderForm({ requested: { runs: 90 }, effective: { runs: 90, audit: 2190 } });

    expect(screen.getByText("afterDays:90")).toBeInTheDocument();
  });

  it("distinguishes a deployment default from an explicit indefinite period", async () => {
    renderForm({
      requested: { runs: null, workspaces: 30 },
      effective: { runs: null, workspaces: 30, audit: 2190 },
    });

    const inherited = screen.getByLabelText("classes.conversations");
    expect(inherited).toHaveAttribute("placeholder", "deploymentPeriod");
    expect(inherited).toHaveAccessibleDescription(/emptyPeriodHint/);
    expect(screen.getByLabelText("classes.runs")).toHaveAttribute("placeholder", "forEver");
    const workspaces = screen.getByLabelText("classes.workspaces");
    await userEvent.clear(workspaces);
    expect(workspaces).toHaveAttribute("placeholder", "forEver");
  });

  it("describes a matching period plainly and an indefinite period bounded by the ceiling", () => {
    renderForm({
      requested: { runs: 30, workspaces: null },
      effective: { runs: 30, workspaces: 90, audit: 2190 },
      ceilings: { runs: 30, workspaces: 90 },
    });

    expect(screen.getByText("afterDays:30")).toBeInTheDocument();
    expect(screen.getByText("cappedByDeployment:90")).toBeInTheDocument();
  });

  it("sends nothing at all when nothing was typed", async () => {
    // An empty box means two different things - "nothing has been said about
    // this class" and "keep for ever, deliberately" - and only the typing tells
    // them apart. Sending `null` for every empty box turned opening the page and
    // saving into overriding every deployment default with "for ever".
    const onSave = renderForm({ requested: { conversations: 30 } });

    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "save" })).toBeDisabled();
  });

  it("sends null for a box the person cleared, and that alone", async () => {
    const onSave = renderForm({ requested: { conversations: 30, runs: 90 } });

    await userEvent.clear(screen.getByLabelText("classes.conversations"));
    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave).toHaveBeenCalledWith({ conversations: null });
  });

  it("sends what was typed, not what was loaded", async () => {
    const onSave = renderForm({ requested: { runs: 30 } });
    const box = screen.getByLabelText("classes.runs");

    await userEvent.clear(box);
    await userEvent.type(box, "90");
    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave.mock.calls[0]?.[0]).toEqual({ runs: 90 });
  });

  it("follows the policy the server answered with, not what was typed at it", async () => {
    // A save comes back with what the ceiling made of the period, so the box has
    // to move to it - otherwise the form keeps showing a number nothing applies.
    const { rerender } = render(
      <RetentionForm
        policy={policy({ requested: { runs: 30 } })}
        isSaving={false}
        saved={false}
        onSave={vi.fn()}
      />,
    );
    const box = screen.getByLabelText("classes.runs");
    await userEvent.clear(box);
    await userEvent.type(box, "3650");

    rerender(
      <RetentionForm
        policy={policy({ requested: { runs: 365 } })}
        isSaving={false}
        saved={false}
        onSave={vi.fn()}
      />,
    );

    expect(screen.getByLabelText("classes.runs")).toHaveValue(365);
  });

  it("names the deployment's own contradiction rather than picking one", () => {
    // An audit ceiling below the audit floor asks for a trail kept six years and
    // deleted after one; resolving it silently leaves a deployment behaving
    // unlike its own settings page.
    renderForm({ conflicts: ["audit"] });

    expect(screen.getByText("conflictingBounds:classes.audit")).toBeInTheDocument();
  });

  it("says nothing about a save nobody made", () => {
    renderForm();

    expect(screen.queryByText("saved")).not.toBeInTheDocument();
  });

  it("disables the button while a save is in flight", () => {
    render(<RetentionForm policy={policy()} isSaving saved onSave={vi.fn()} />);

    expect(screen.getByRole("button", { name: "saving" })).toBeDisabled();
    expect(screen.getByText("saved")).toBeInTheDocument();
  });
});

it("disables Save again when the stored period is restored", async () => {
  renderForm({ requested: { runs: 30 } });
  const box = screen.getByLabelText("classes.runs");
  const save = screen.getByRole("button", { name: "save" });
  expect(save).toBeDisabled();
  await userEvent.clear(box);
  expect(save).toBeEnabled();
  await userEvent.type(box, "30");
  expect(save).toBeDisabled();
});

it("keeps all seven retention classes while loading without editable values", () => {
  render(<RetentionFormLoading />);
  expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
  for (const name of ["runs", "conversations", "workspaces", "audit"]) {
    expect(screen.getByText(`classes.${name}`)).toBeInTheDocument();
  }
  expect(screen.getAllByText(/^classes\./)).toHaveLength(7);
  expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
});

it("preserves an unsaved period across an identical background policy read", async () => {
  const onSave = vi.fn();
  const view = render(
    <RetentionForm
      policy={policy({ requested: { runs: 30 } })}
      isSaving={false}
      saved={false}
      onSave={onSave}
    />,
  );
  const box = screen.getByLabelText("classes.runs");
  await userEvent.clear(box);
  await userEvent.type(box, "90");
  view.rerender(
    <RetentionForm
      policy={policy({ requested: { runs: 30 } })}
      isSaving={false}
      saved={false}
      onSave={onSave}
    />,
  );
  expect(box).toHaveValue(90);
  expect(screen.getByRole("button", { name: "save" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "save" }));
  expect(onSave).toHaveBeenCalledWith({ runs: 90 });
});

it("saves through the settings page's bar, shown only while a period is changed", async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  render(
    <SettingsDrafts>
      <RetentionForm
        policy={policy({ requested: { runs: 30 } })}
        isSaving={false}
        saved={false}
        onSave={onSave}
      />
    </SettingsDrafts>,
  );
  expect(screen.queryByRole("region", { name: "unsaved" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "save" })).not.toBeInTheDocument();

  const box = screen.getByLabelText("classes.runs");
  await userEvent.clear(box);
  await userEvent.type(box, "90");
  const bar = screen.getByRole("region", { name: "unsaved" });
  await userEvent.click(within(bar).getByRole("button", { name: "save" }));

  expect(onSave).toHaveBeenCalledWith({ runs: 90 });
});
