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

const select = (name: string) => screen.getByRole("combobox", { name: `classes.${name}` });
const days = (name: string) => screen.getByLabelText(`customDays:classes.${name}`);

async function typeCustom(name: string, value: string) {
  await userEvent.selectOptions(select(name), "custom");
  const box = days(name);
  await userEvent.clear(box);
  await userEvent.type(box, value);
  return box;
}

describe("the retention form", () => {
  it("keeps a refused write editable and blocks navigation until discarded", async () => {
    const onSave = vi.fn().mockRejectedValue(new Error("Refused save"));
    renderForm({}, onSave);
    await userEvent.selectOptions(select("runs"), "30");
    await userEvent.click(screen.getByRole("button", { name: "save" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(select("runs")).toHaveValue("30");
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("save"));
    expect(proceed).not.toHaveBeenCalled();
    expect(select("runs")).toHaveValue("30");
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("discard"));
    expect(proceed).toHaveBeenCalledOnce();
    expect(select("runs")).toHaveValue("default");
  });

  it("validates a custom period before direct or navigation-guard submission", async () => {
    const onSave = renderForm();
    await typeCustom("runs", "0");
    await userEvent.click(screen.getByRole("button", { name: "save" }));
    expect(onSave).not.toHaveBeenCalled();
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("save"));
    expect(onSave).not.toHaveBeenCalled();
    expect(proceed).not.toHaveBeenCalled();
  });

  it("shows a period picker per class and a days box only for a custom period", async () => {
    renderForm();

    expect(screen.getAllByRole("combobox")).toHaveLength(7);
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    await userEvent.selectOptions(select("runs"), "custom");
    expect(screen.getAllByRole("spinbutton")).toHaveLength(1);
  });

  it("says what actually sweeps beside what was asked for", () => {
    // A ceiling cuts a longer period, so the number that sweeps is frequently
    // not the number chosen - and a page showing only one is one somebody
    // argues with.
    renderForm({
      requested: { conversations: 3650 },
      effective: { conversations: 365, audit: 2190 },
      ceilings: { conversations: 365 },
    });

    expect(screen.getByText("cappedByDeployment:365")).toBeInTheDocument();
    expect(screen.getByText("atLeastDays:2190")).toBeInTheDocument();
    expect(select("conversations")).toHaveValue("custom");
    expect(days("conversations")).toHaveValue(3650);
  });

  it("says the plain period where nothing bounded it", () => {
    renderForm({ requested: { runs: 90 }, effective: { runs: 90, audit: 2190 } });

    expect(screen.getByText("afterDays:90")).toBeInTheDocument();
    expect(select("runs")).toHaveValue("90");
  });

  it("distinguishes a deployment default from an explicit indefinite period", () => {
    renderForm({
      requested: { runs: null, workspaces: 30 },
      effective: { runs: null, workspaces: 30, audit: 2190 },
    });

    expect(select("conversations")).toHaveValue("default");
    expect(select("runs")).toHaveValue("forever");
    // A class with a period of its own cannot go back to "no opinion" on the wire.
    expect(
      within(select("runs")).queryByRole("option", { name: "deploymentPeriod" }),
    ).not.toBeInTheDocument();
    expect(select("workspaces")).toHaveValue("30");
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

  it("sends nothing at all when nothing was chosen", async () => {
    // A row nobody touched has no opinion; sending `null` for it would turn
    // opening the page and saving into overriding every deployment default.
    const onSave = renderForm({ requested: { conversations: 30 } });

    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "save" })).toBeDisabled();
  });

  it("sends null for a class set to for ever, and that alone", async () => {
    const onSave = renderForm({ requested: { conversations: 30, runs: 90 } });

    await userEvent.selectOptions(select("conversations"), "forever");
    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave).toHaveBeenCalledWith({ conversations: null });
  });

  it("sends a preset or a custom period, not what was loaded", async () => {
    const onSave = renderForm({ requested: { runs: 30 } });

    await userEvent.selectOptions(select("runs"), "365");
    await typeCustom("knowledge_documents", "45");
    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave.mock.calls[0]?.[0]).toEqual({ runs: 365, knowledge_documents: 45 });
  });

  it("returns an untouched class to the deployment default", async () => {
    const onSave = renderForm({ requested: { runs: 30 } });

    await userEvent.selectOptions(select("knowledge_documents"), "90");
    await userEvent.selectOptions(select("knowledge_documents"), "default");
    await userEvent.click(screen.getByRole("button", { name: "save" }));

    expect(onSave).not.toHaveBeenCalled();
  });

  it("follows the policy the server answered with, not what was chosen", async () => {
    // A save comes back with what the ceiling made of the period, so the picker
    // has to move to it - otherwise the form keeps showing a period nothing applies.
    const { rerender } = render(
      <RetentionForm
        policy={policy({ requested: { runs: 30 } })}
        isSaving={false}
        saved={false}
        onSave={vi.fn()}
      />,
    );
    await typeCustom("runs", "3650");

    rerender(
      <RetentionForm
        policy={policy({ requested: { runs: 365 } })}
        isSaving={false}
        saved={false}
        onSave={vi.fn()}
      />,
    );

    expect(select("runs")).toHaveValue("365");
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
  const save = screen.getByRole("button", { name: "save" });
  expect(save).toBeDisabled();
  await userEvent.selectOptions(select("runs"), "forever");
  expect(save).toBeEnabled();
  await userEvent.selectOptions(select("runs"), "30");
  expect(save).toBeDisabled();
});

it("keeps all seven retention classes while loading without editable values", () => {
  render(<RetentionFormLoading />);
  expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
  for (const name of ["runs", "conversations", "workspaces", "audit"]) {
    expect(screen.getByText(`classes.${name}`)).toBeInTheDocument();
  }
  expect(screen.getAllByText(/^classes\./)).toHaveLength(7);
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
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
  await userEvent.selectOptions(select("runs"), "90");
  view.rerender(
    <RetentionForm
      policy={policy({ requested: { runs: 30 } })}
      isSaving={false}
      saved={false}
      onSave={onSave}
    />,
  );
  expect(select("runs")).toHaveValue("90");
  expect(screen.getByRole("button", { name: "save" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "save" }));
  expect(onSave).toHaveBeenCalledWith({ runs: 90 });
});

it("saves through the settings page's bar, shown only while a period is changed", async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  const view = render(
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

  await userEvent.selectOptions(select("runs"), "90");
  const bar = screen.getByRole("region", { name: "unsaved" });
  await userEvent.click(within(bar).getByRole("button", { name: "save" }));

  expect(onSave).toHaveBeenCalledWith({ runs: 90 });
  view.rerender(
    <SettingsDrafts>
      <RetentionForm
        policy={policy({ requested: { runs: 90 } })}
        isSaving={false}
        saved
        onSave={onSave}
      />
    </SettingsDrafts>,
  );
  expect(screen.getByText("saved", { selector: "[role=status]" })).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "saved" })).toBeNull(), {
    timeout: 4000,
  });
  await userEvent.selectOptions(select("runs"), "30");
  expect(screen.queryByText("saved")).toBeNull();
  expect(screen.getByRole("region", { name: "unsaved" })).toBeVisible();
});
