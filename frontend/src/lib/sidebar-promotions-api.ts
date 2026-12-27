import { z } from "zod";

import { apiClient } from "./api-client";

export type PromotionClient = "desktop-browser" | "mobile-browser" | "native";
const promotion = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("onboarding"),
    scope: z.enum(["deployment", "organization", "personal"]),
    snooze_days: z.union([z.literal(1), z.literal(3), z.literal(7)]),
    steps_done: z.number().int().nonnegative().nullable().optional(),
    steps_total: z.number().int().min(2).nullable().optional(),
  }),
  z.object({ kind: z.literal("desktop") }),
]);
const promotions = z.object({
  user_id: z.uuid(),
  organization_id: z.uuid().nullable(),
  server_time: z.iso.datetime({ offset: true }),
  refresh_at: z.iso.datetime({ offset: true }).nullable(),
  items: z
    .array(promotion)
    .max(2)
    .refine((items) => new Set(items.map((item) => item.kind)).size === items.length),
});
export type SidebarPromotion = z.infer<typeof promotion>;
export type SidebarPromotionsRead = z.infer<typeof promotions>;

function address(organizationId: string | null) {
  return organizationId === null ? {} : { headers: { "X-Organization-Id": organizationId } };
}

export async function readSidebarPromotions(
  organizationId: string | null,
  client: PromotionClient,
  signal?: AbortSignal,
): Promise<SidebarPromotionsRead> {
  return promotions.parse(
    await apiClient.get<unknown>(`/users/me/sidebar-promotions?client=${client}`, {
      ...address(organizationId),
      ...(signal ? { signal } : {}),
    }),
  );
}

/** The server owns the fourteen-day deadline, shared across organizations and devices. */
export async function dismissDesktopPromotion(
  organizationId: string | null,
  client: PromotionClient,
): Promise<SidebarPromotionsRead> {
  return promotions.parse(
    await apiClient.post<unknown>(
      `/users/me/sidebar-promotions/desktop-dismissal?client=${client}`,
      {},
      address(organizationId),
    ),
  );
}
