import userEvent from "@testing-library/user-event";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { SettingsSaveBar } from "./settings-save-bar";

it("is absent while nothing is changed, and keeps its announcement region mounted", () => {
  render(<SettingsSaveBar dirty={false} saving={false} onSave={vi.fn()} onDiscard={vi.fn()} />);
  expect(screen.queryByRole("region", { name: "Unsaved changes" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  expect(screen.getByRole("status")).toBeEmptyDOMElement();
});

it("says there are unsaved changes, saves and discards them", async () => {
  const onSave = vi.fn();
  const onDiscard = vi.fn();
  render(<SettingsSaveBar dirty saving={false} onSave={onSave} onDiscard={onDiscard} />);
  expect(screen.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent("Unsaved changes");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(onSave).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Discard" }));
  expect(onDiscard).toHaveBeenCalledOnce();
});

it("holds both buttons while the save is in flight", () => {
  render(<SettingsSaveBar dirty saving onSave={vi.fn()} onDiscard={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent("Saving…");
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Discard" })).toBeDisabled();
});

it("stays up after the person discards mid-save and comes down when the save ends", () => {
  const props = { onSave: vi.fn(), onDiscard: vi.fn() };
  const view = render(<SettingsSaveBar dirty={false} saving {...props} />);
  expect(screen.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
  view.rerender(<SettingsSaveBar dirty={false} saving={false} {...props} />);
  expect(screen.queryByRole("region", { name: "Unsaved changes" })).not.toBeInTheDocument();
});

it("says a refused save failed, and keeps the draft to try again", async () => {
  const onSave = vi.fn();
  render(<SettingsSaveBar dirty failed saving={false} onSave={onSave} onDiscard={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent("Your changes were not saved. Try again.");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(onSave).toHaveBeenCalledOnce();
});

it("holds Save shut and says why while the change cannot be saved", () => {
  render(
    <SettingsSaveBar
      dirty
      saving={false}
      problem="Pick a time in the future."
      onSave={vi.fn()}
      onDiscard={vi.fn()}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Pick a time in the future.");
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Discard" })).toBeEnabled();
});

it("submits the form it names, so Enter in a field and the button take one path", () => {
  const submit = vi.fn((event: SubmitEvent) => event.preventDefault());
  render(
    <>
      <form id="profile-form" onSubmit={(event) => submit(event.nativeEvent as SubmitEvent)}>
        <input aria-label="Name" />
      </form>
      <SettingsSaveBar dirty saving={false} form="profile-form" onDiscard={vi.fn()} />
    </>,
  );
  const save = screen.getByRole("button", { name: "Save" });
  expect(save).toHaveAttribute("type", "submit");
  expect(save).toHaveAttribute("form", "profile-form");
  fireEvent.click(save);
  expect(submit).toHaveBeenCalledOnce();
});

it("stays above the keyboard and the phone's safe area", () => {
  render(<SettingsSaveBar dirty saving={false} onSave={vi.fn()} onDiscard={vi.fn()} />);
  const bar = screen
    .getByRole("region", { name: "Unsaved changes" })
    .closest('[data-slot="settings-save-bar"]');
  expect(screen.getByRole("region", { name: "Unsaved changes" })).toHaveClass("mx-auto", "w-full");
  expect(bar).toHaveClass("sticky", "bottom-0", "pb-[max(1rem,var(--safe-bottom))]");
});

it("stays a moment to say the save went through", () => {
  vi.useFakeTimers();
  try {
    const props = { onSave: vi.fn(), onDiscard: vi.fn() };
    const view = render(<SettingsSaveBar dirty saving {...props} />);
    view.rerender(<SettingsSaveBar dirty={false} saving={false} {...props} />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toHaveAttribute("data-done");
    fireEvent.click(save);
    expect(props.onSave).not.toHaveBeenCalled();
    act(() => void vi.advanceTimersByTime(1500));
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

it("does not call a refused save saved", () => {
  const props = { onSave: vi.fn(), onDiscard: vi.fn() };
  const view = render(<SettingsSaveBar dirty saving {...props} />);
  view.rerender(<SettingsSaveBar dirty saving={false} failed {...props} />);
  expect(screen.getByRole("status")).toHaveTextContent("Your changes were not saved. Try again.");
});
