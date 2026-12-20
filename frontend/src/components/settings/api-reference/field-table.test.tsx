import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { FieldTable } from "./field-table";
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => true }));
it("shows field metadata on demand without a wide table on a phone", async () => {
  render(
    <FieldTable
      showLocation
      rows={[
        {
          name: "agent_id",
          location: "path",
          type: "string",
          required: true,
          description: "Identifier of the agent.",
        },
        { name: "version", location: "query", type: "integer", required: false, description: null },
      ]}
    />,
  );
  expect(screen.queryByRole("table")).toBeNull();
  await userEvent.click(screen.getByText("agent_id"));
  expect(screen.getByText("path").closest("details")).toHaveAttribute("open");
  expect(screen.getByText("integer").closest("details")).not.toHaveAttribute("open");
});
