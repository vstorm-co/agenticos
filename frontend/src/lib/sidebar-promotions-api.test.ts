import { beforeEach, expect, it, vi } from "vitest";
import { apiClient } from "./api-client";
import { readSidebarPromotions, dismissDesktopPromotion } from "./sidebar-promotions-api";
vi.mock("./api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
const response = () => ({
  user_id: "11111111-1111-4111-8111-111111111111",
  organization_id: null,
  server_time: "2026-11-29T10:00:00Z",
  refresh_at: null,
  items: [{ kind: "onboarding", scope: "deployment", snooze_days: 1 }],
});
beforeEach(() => vi.clearAllMocks());
it("reads one typed server decision without an organization for deployment setup", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(response());
  expect((await readSidebarPromotions(null, "native")).items).toEqual(response().items);
  expect(apiClient.get).toHaveBeenCalledWith("/users/me/sidebar-promotions?client=native", {});
});
it("pins the organization and sends no client-selected snooze timestamp", async () => {
  vi.mocked(apiClient.post).mockResolvedValue(response());
  await dismissDesktopPromotion("org", "desktop-browser");
  expect(apiClient.post).toHaveBeenCalledWith(
    "/users/me/sidebar-promotions/desktop-dismissal?client=desktop-browser",
    {},
    { headers: { "X-Organization-Id": "org" } },
  );
});
it.each([
  { ...response(), items: [{ kind: "desktop" }, { kind: "desktop" }] },
  { ...response(), items: [{ kind: "onboarding", scope: "foreign", snooze_days: 1 }] },
  { ...response(), server_time: "yesterday" },
])("rejects malformed eligibility instead of falling back to a desktop card", async (data) => {
  vi.mocked(apiClient.get).mockResolvedValue(data);
  await expect(readSidebarPromotions(null, "desktop-browser")).rejects.toThrow();
});
