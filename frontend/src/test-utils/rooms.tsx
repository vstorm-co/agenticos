import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Room, RoomMember } from "@/types/room";

export const ME = "u-ada";

export function room(overrides: Partial<Room> = {}): Room {
  return {
    id: "r-launch",
    name: "Launch",
    description: null,
    visibility: "open",
    is_archived: false,
    member_count: 2,
    my_role: "member",
    unread_count: 0,
    mentioned: false,
    direct: null,
    last_read_at: null,
    call_count: 0,
    created_at: "2026-12-14T00:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

export function member(
  userId: string,
  name: string,
  role: RoomMember["role"] = "member",
): RoomMember {
  return {
    person: { user_id: userId, name, has_avatar: false, avatar_color: null },
    role,
    joined_at: "2026-12-14T00:00:00Z",
  };
}

/** The organization's people as `GET /orgs/{id}/members` lists them. */
export const COLLEAGUES = [
  // i18n-exempt: fixture names a test asserts on, not copy
  { user_id: ME, email: "ada@acme.test", full_name: "Ada Lovelace" },
  // i18n-exempt: fixture names a test asserts on, not copy
  { user_id: "u-grace", email: "grace@acme.test", full_name: "Grace Hopper" },
  // i18n-exempt: fixture names a test asserts on, not copy
  { user_id: "u-linus", email: "linus@acme.test", full_name: "Linus Torvalds" },
].map((person, index) => ({
  ...person,
  id: `m-${index}`,
  organization_id: "o-1",
  role: "member",
  is_app_admin: false,
  avatar_url: null,
  avatar_color: null,
  created_at: "2026-12-01T00:00:00Z",
}));

export function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
