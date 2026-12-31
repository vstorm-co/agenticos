import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { FilePickArea } from "./file-pick-area";

const file = new File(["{}"], "agent.json");
const input = () => screen.getByLabelText("Choose a file", { selector: "input" });

it("takes a file by choosing it or dropping it, and says which one it holds", async () => {
  const onFile = vi.fn();
  const { rerender } = render(
    <FilePickArea label="Choose a file" accept=".json" fileName={null} onFile={onFile} />,
  );
  const area = screen.getByRole("button", { name: /Choose a file/ });
  const pick = vi.spyOn(input() as HTMLInputElement, "click");
  await userEvent.click(area);
  expect(pick).toHaveBeenCalledOnce();

  await userEvent.upload(input(), file);
  fireEvent.dragOver(area);
  fireEvent.dragLeave(area);
  fireEvent.drop(area, { dataTransfer: { files: [file] } });
  expect(onFile.mock.calls).toEqual([[file], [file]]);

  rerender(
    <FilePickArea label="Choose a file" accept=".json" fileName="agent.json" onFile={onFile} />,
  );
  expect(screen.getByRole("button", { name: /agent\.json/ })).toBeVisible();
});

it("ignores a closed picker, an empty drop and anything while disabled", () => {
  const onFile = vi.fn();
  const { rerender } = render(
    <FilePickArea label="Choose a file" accept=".json" fileName={null} onFile={onFile} />,
  );
  fireEvent.change(input(), { target: { files: [] } });
  fireEvent.drop(screen.getByRole("button"), { dataTransfer: { files: [] } });
  rerender(
    <FilePickArea label="Choose a file" accept=".json" fileName={null} disabled onFile={onFile} />,
  );
  fireEvent.drop(screen.getByRole("button"), { dataTransfer: { files: [file] } });
  expect(onFile).not.toHaveBeenCalled();
});
