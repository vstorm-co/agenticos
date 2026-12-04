import type { QueryClient } from "@tanstack/react-query";
import { z } from "zod";

import { apiClient } from "./api-client";
import { qk } from "./query-keys";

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

/**
 * After a chat turn, refresh the sidebar's offers when one of them is the
 * personal start card: the server drops it once the person has chatted in
 * the organization, and without a refresh it lingers until the next read.
 * Any other offer is left alone, so a turn costs no request.
 */
export function refreshPersonalStart(client: QueryClient): void {
  const showing = client
    .getQueriesData<SidebarPromotionsRead>({ queryKey: qk.sidebarPromotions.all() })
    .some(([, data]) =>
      data?.items.some((item) => item.kind === "onboarding" && item.scope === "personal"),
    );
  if (showing) void client.invalidateQueries({ queryKey: qk.sidebarPromotions.all() });
}
