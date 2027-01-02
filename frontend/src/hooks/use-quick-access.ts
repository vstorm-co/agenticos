"use client";

import { create } from "zustand";
import { persist } from "zustand/middleware";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";

export type ResourceKey = `${"agent" | "app" | "project" | "table"}:${string}`;
type Choices = { pinned: ResourceKey[]; recent: ResourceKey[] };
const empty: Choices = { pinned: [], recent: [] };

// Keep only opaque ids. The listing must still authorize each one on every visit.
const useChoices = create<{ byViewer: Record<string, Choices> }>()(
  persist(() => ({ byViewer: {} }), { name: "agenticos-quick-access" }),
);

export function useQuickAccess() {
  const user = useAuthStore((s) => s.user?.id);
  const org = useOrgStore((s) => s.activeOrgId);
  const scope = org && user ? org + ":" + user : null;
  const choices = useChoices((s) => (scope ? (s.byViewer[scope] ?? empty) : empty));
  function update(key: ResourceKey, action: "pin" | "visit") {
    if (!scope) return;
    useChoices.setState(({ byViewer }) => {
      const previous = byViewer[scope] ?? empty;
      const { pinned, recent } = previous;
      const next =
        action === "pin"
          ? {
              ...previous,
              pinned: pinned.includes(key) ? pinned.filter((id) => id !== key) : [...pinned, key],
            }
          : { ...previous, recent: [key, ...recent.filter((id) => id !== key)].slice(0, 20) };
      return { byViewer: { ...byViewer, [scope]: next } };
    });
  }
  return {
    ...choices,
    scope,
    pin: (key: ResourceKey) => update(key, "pin"),
    visit: (key: ResourceKey) => update(key, "visit"),
  };
}

export function quickRank(key: ResourceKey, choices: Choices): number {
  const pinned = choices.pinned.indexOf(key);
  if (pinned !== -1) return pinned;
  const recent = choices.recent.indexOf(key);
  return recent === -1 ? Number.MAX_SAFE_INTEGER : choices.pinned.length + recent;
}
