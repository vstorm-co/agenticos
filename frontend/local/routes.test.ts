import { beforeEach, expect, it, vi } from "vitest";

const screens = vi.hoisted(() => {
  const draw = async () => ({ default: () => null });
  const layouts = [
    { pattern: "/", load: draw },
    { pattern: "/orgs/[id]", load: draw },
  ];
  return {
    pages: [
      { pattern: "/orgs/[id]/members", page: draw, layouts },
      { pattern: "/orgs/[id]/roles/[role]", page: draw, layouts },
    ],
  };
});
vi.mock("virtual:local-pages", () => screens);

beforeEach(() => vi.resetModules());

const open = async (path: string) => {
  const { preloadPath, routeAt } = await import("./routes");
  expect(await preloadPath(path)).toBe(true);
  return routeAt(path)!;
};

it("gives a layout the parameters of its own folder", async () => {
  const route = await open("/orgs/acme/roles/owner");
  expect(route.params).toEqual({ id: "acme", role: "owner" });
  const [outer, inner] = route.layouts;
  expect([outer!.key, inner!.key]).toEqual(["/", "/orgs/acme"]);
  await expect(outer!.params).resolves.toEqual({});
  await expect(inner!.params).resolves.toEqual({ id: "acme" });
});

it("keeps a layout's promise from screen to screen, so it does not wait again", async () => {
  const members = await open("/orgs/acme/members");
  const roles = await open("/orgs/acme/roles/owner");
  const other = await open("/orgs/globex/members");
  expect(roles.layouts[1]!.params).toBe(members.layouts[1]!.params);
  expect(other.layouts[1]!.params).not.toBe(members.layouts[1]!.params);
});
