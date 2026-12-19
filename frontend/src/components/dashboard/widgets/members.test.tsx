import { TooltipProvider } from "@radix-ui/react-tooltip";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { resolvePreset } from "@/lib/dashboard/period";
import { MembersWidget } from "./members";

vi.mock("@/hooks", () => ({
  useMembers: () => ({
    total: 4,
    members: [
      { role: "owner" },
      { role: "custom", custom_role_id: "1", custom_role_name: "Auditor" },
      { role: "custom", custom_role_id: "2", custom_role_name: "Planner" },
      { role: "custom", custom_role_id: "1", custom_role_name: "Auditor" },
    ],
  }),
}));

it.each(["meter", "bars"] as const)("counts every member once in the %s breakdown", (style) => {
  render(
    <MembersWidget title="Members" hint="" period={resolvePreset("7d")} options={{ style }} />,
    { wrapper: TooltipProvider },
  );
  expect(screen.getByText("Owner")).toBeInTheDocument();
  expect(screen.getByText("Auditor")).toBeInTheDocument();
  expect(screen.getByText("Planner")).toBeInTheDocument();
  expect(screen.getAllByText("1")).toHaveLength(2);
  expect(screen.getByText("2")).toBeInTheDocument();
  expect(screen.getByText("4")).toBeInTheDocument();
  if (style === "meter") expect(screen.getByText("50%")).toBeInTheDocument();
});
