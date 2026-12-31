import { act, render } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import ConversationRedirectPage from "./page";

const { redirect } = vi.hoisted(() => ({ redirect: vi.fn() }));
vi.mock("next/navigation", () => ({ redirect }));

const open = (id: string, search: { org?: string } = {}) =>
  act(async () => {
    render(
      <ConversationRedirectPage
        params={Promise.resolve({ id })}
        searchParams={Promise.resolve(search)}
      />,
    );
  });

beforeEach(() => redirect.mockClear());

it("opens the conversation that a stored address names", async () => {
  await open("c1");
  expect(redirect).toHaveBeenLastCalledWith("/chat?id=c1");
});

it("keeps the organization that a notification names", async () => {
  await open("c1", { org: "o1" });
  expect(redirect).toHaveBeenLastCalledWith("/chat?id=c1&org=o1");
});
