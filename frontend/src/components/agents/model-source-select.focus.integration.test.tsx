import { useState, type ReactElement } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ModelSourceSelect } from "./model-source-select";
import { ModelCombobox } from "./model-combobox";

function Form(): ReactElement {
  const [provider, setProvider] = useState("openai");
  const [model, setModel] = useState("");
  return (
    <>
      <label htmlFor="provider">Provider</label>
      <ModelSourceSelect
        id="provider"
        value={provider}
        onChange={setProvider}
        providers={[
          { id: "openai", label: "OpenAI" },
          { id: "ollama", label: "Ollama" },
        ]}
        subscriptions={false}
      />
      <label htmlFor="model">Model</label>
      <ModelCombobox
        id="model"
        provider={provider}
        value={model}
        onChange={setModel}
        options={[]}
        source="unlisted"
        placeholder="Choose a model"
      />
    </>
  );
}
afterEach(() => vi.useRealTimers());

it("keeps the next model picker open when provider focus restoration runs late", async () => {
  render(<Form />);
  await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
  const option = screen.getByRole("option", { name: "Ollama" });
  vi.useFakeTimers();
  fireEvent.keyDown(option, { key: "Enter" });
  fireEvent.click(screen.getByRole("combobox", { name: "Model" }));
  const search = screen.getByPlaceholderText("Search models…");
  fireEvent.change(search, { target: { value: "llama3.2" } });
  expect(search).toHaveFocus();
  await act(async () => vi.runOnlyPendingTimers());
  expect(search).toHaveFocus();
  const custom = screen.getByRole("option", { name: /Use llama3.2/ });
  expect(custom).toBeVisible();
  fireEvent.click(custom);
  expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent("llama3.2");
});

it("returns focus to the provider when no later field has taken it", async () => {
  render(<Form />);
  const trigger = screen.getByRole("combobox", { name: "Provider" });
  await userEvent.click(trigger);
  vi.useFakeTimers();
  fireEvent.keyDown(screen.getByRole("option", { name: "Ollama" }), { key: "Enter" });
  await act(async () => vi.runOnlyPendingTimers());
  expect(trigger).toHaveFocus();
  expect(trigger).toHaveTextContent("Ollama");
  expect(screen.queryByPlaceholderText("Search models…")).not.toBeInTheDocument();
});
