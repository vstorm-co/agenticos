import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";

import { SettingsDrafts, useSettingsDraft } from "./settings-drafts";

function Draft({
  id,
  save,
  problem = null,
}: {
  id: string;
  save: (value: string) => Promise<boolean>;
  problem?: string | null;
}) {
  const [value, setValue] = useState("");
  const inBar = useSettingsDraft(id, {
    dirty: value !== "",
    saving: false,
    problem,
    save: async () => {
      const saved = await save(value);
      if (saved) setValue("");
      return saved;
    },
    discard: () => setValue(""),
  });
  return (
    <label>
      {id}
      <input value={value} onChange={(event) => setValue(event.target.value)} />
      {!inBar && <button type="button">{`Own save for ${id}`}</button>}
    </label>
  );
}

it("saves only the drafts that changed, through one bar", async () => {
  const budget = vi.fn(async () => true);
  const voice = vi.fn(async () => true);
  render(
    <SettingsDrafts>
      <Draft id="Budget" save={budget} />
      <Draft id="Voice" save={voice} />
    </SettingsDrafts>,
  );
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Own save/ })).not.toBeInTheDocument();
  await userEvent.type(screen.getByRole("textbox", { name: "Budget" }), "40");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(budget).toHaveBeenCalledWith("40"));
  expect(voice).not.toHaveBeenCalled();
  await waitFor(() =>
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).not.toBeInTheDocument(),
  );
});

it("stops at the first refused draft and says the save failed", async () => {
  const budget = vi.fn(async () => false);
  const voice = vi.fn(async () => true);
  render(
    <SettingsDrafts>
      <Draft id="Budget" save={budget} />
      <Draft id="Voice" save={voice} />
    </SettingsDrafts>,
  );
  await userEvent.type(screen.getByRole("textbox", { name: "Budget" }), "40");
  await userEvent.type(screen.getByRole("textbox", { name: "Voice" }), "alloy");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(screen.getByRole("status")).toHaveTextContent("Your changes were not saved. Try again."),
  );
  expect(voice).not.toHaveBeenCalled();
  expect(screen.getByRole("textbox", { name: "Voice" })).toHaveValue("alloy");
});

it("discards every changed draft at once", async () => {
  render(
    <SettingsDrafts>
      <Draft id="Budget" save={vi.fn(async () => true)} />
      <Draft id="Voice" save={vi.fn(async () => true)} />
    </SettingsDrafts>,
  );
  await userEvent.type(screen.getByRole("textbox", { name: "Budget" }), "40");
  await userEvent.type(screen.getByRole("textbox", { name: "Voice" }), "alloy");
  await userEvent.click(screen.getByRole("button", { name: "Discard" }));
  expect(screen.getByRole("textbox", { name: "Budget" })).toHaveValue("");
  expect(screen.getByRole("textbox", { name: "Voice" })).toHaveValue("");
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
});

it("holds Save shut while a changed draft cannot be saved", async () => {
  render(
    <SettingsDrafts>
      <Draft id="Budget" save={vi.fn(async () => true)} problem="Enter a positive amount." />
    </SettingsDrafts>,
  );
  await userEvent.type(screen.getByRole("textbox", { name: "Budget" }), "-1");
  expect(screen.getByRole("status")).toHaveTextContent("Enter a positive amount.");
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
});

it("leaves a form its own save where no bar is rendered", () => {
  render(<Draft id="Budget" save={vi.fn(async () => true)} />);
  expect(screen.getByRole("button", { name: "Own save for Budget" })).toBeInTheDocument();
});
