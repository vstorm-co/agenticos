import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { loadModelPicker, ModelPickerPanel } from "./model-picker-panel";

vi.mock("./chat-model-picker", () => ({ ChatModelPicker: () => <p>Models</p> }));

it("shows the outline until its code is here, then opens on the picker at once", async () => {
  const props = { value: null, agentModel: null, onChange: vi.fn() };
  const { unmount } = render(<ModelPickerPanel {...props} />);
  expect(screen.getByRole("status")).toBeInTheDocument();
  expect(await screen.findByText("Models")).toBeVisible();
  unmount();

  await loadModelPicker();
  render(<ModelPickerPanel {...props} />);
  expect(screen.getByText("Models")).toBeVisible();
});
