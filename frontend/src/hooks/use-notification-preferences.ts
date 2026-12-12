"use client";

import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { qk } from "@/lib/query-keys";
import { getErrorMessage } from "@/lib/api-error";
import {
  listNotificationPreferences,
  updateNotificationPreference,
  updateNotificationPreferences,
  type NotificationChannel,
  type NotificationPreference,
} from "@/lib/notification-preferences-api";

interface UseNotificationPreferencesResult {
  preferences: NotificationPreference[];
  isLoading: boolean;
  error: string | null;
  retry: () => void;
  /** Whether `event_type`'s `channel` is on - unset pairs default to on
   * (the server's own default), matching what `GET` never has to say. Only
   * meaningful once the read has actually succeeded; a caller with `error`
   * set has no stored value to fall back to and must not trust this. */
  isEnabled: (eventType: string, channel: NotificationChannel) => boolean;
  /** Write a preset's pairs in one request, all or none, as `restore` does. */
  applyPreset: (items: NotificationPreference[]) => Promise<void>;
  setPreference: (
    eventType: string,
    channel: NotificationChannel,
    enabled: boolean,
  ) => Promise<void>;
  /**
   * Sets every pair of `channel` the server lists, on all pages, in one request.
   * Resolves to the pairs that changed, with their previous values, to hand to
   * `restore`. Sends nothing when no pair would change.
   */
  setChannel: (channel: NotificationChannel, enabled: boolean) => Promise<NotificationPreference[]>;
  /** Writes these pairs back, only these, in one request. */
  restore: (items: NotificationPreference[]) => Promise<void>;
  /** How many of the server's pairs for `channel` are on. */
  channelSummary: (channel: NotificationChannel) => { on: number; total: number };
}

/**
 * The per-user notification channel preferences (#1598, Decision 4).
 *
 * React Query owns the list, the same shape `useSlashCommands` uses: fetched
 * once, cached, and a mutation replaces its own row in the cache directly
 * rather than refetching the whole list for one flipped switch.
 */
export function useNotificationPreferences(): UseNotificationPreferencesResult {
  const tErrors = useTranslations("errors");
  const tSettings = useTranslations("pages.settings");
  const queryClient = useQueryClient();

  const {
    data: preferences = [],
    isLoading,
    error: queryError,
    refetch,
  } = useQuery({
    queryKey: qk.notifications.preferences(),
    queryFn: listNotificationPreferences,
  });

  const error = queryError
    ? getErrorMessage(queryError, tErrors, tSettings("failedLoadPreferences"))
    : null;

  const isEnabled = useCallback(
    (eventType: string, channel: NotificationChannel) => {
      const stored = preferences.find((p) => p.event_type === eventType && p.channel === channel);
      return stored?.enabled ?? true;
    },
    [preferences],
  );

  const setPreference = useCallback<UseNotificationPreferencesResult["setPreference"]>(
    async (eventType, channel, enabled) => {
      const updated = await updateNotificationPreference({
        event_type: eventType,
        channel,
        enabled,
      });
      // A background refetch already in flight when this PATCH started can
      // otherwise land after this write and replace it with the pre-write
      // value it read, reverting the switch until the next refetch (the same
      // dedup race `use-secrets.ts`'s `invalidate` cancels for).
      await queryClient.cancelQueries({ queryKey: qk.notifications.preferences() });
      queryClient.setQueryData<NotificationPreference[]>(
        qk.notifications.preferences(),
        (prev = []) => {
          const existing = prev.findIndex(
            (p) => p.event_type === eventType && p.channel === channel,
          );
          if (existing >= 0) {
            const next = prev.slice();
            next[existing] = updated;
            return next;
          }
          return [...prev, updated];
        },
      );
    },
    [queryClient],
  );

  const pairKey = (pair: Pick<NotificationPreference, "event_type" | "channel">) =>
    `${pair.event_type}:${pair.channel}`;

  /** Sends `items` in one request and merges back only the pairs it sent, from the reply. */
  const put = useCallback(
    async (items: NotificationPreference[]) => {
      const replied = await updateNotificationPreferences(items);
      // See `setPreference`: a refetch already running would land over this write.
      await queryClient.cancelQueries({ queryKey: qk.notifications.preferences() });
      const sent = new Set(items.map(pairKey));
      const fresh = new Map(
        replied.filter((p) => sent.has(pairKey(p))).map((p) => [pairKey(p), p]),
      );
      queryClient.setQueryData<NotificationPreference[]>(
        qk.notifications.preferences(),
        (prev = []) => {
          const held = new Set(prev.map(pairKey));
          return [
            ...prev.map((p) => fresh.get(pairKey(p)) ?? p),
            ...[...fresh.values()].filter((p) => !held.has(pairKey(p))),
          ];
        },
      );
    },
    [queryClient],
  );

  const setChannel = useCallback<UseNotificationPreferencesResult["setChannel"]>(
    async (channel, enabled) => {
      const stored =
        queryClient.getQueryData<NotificationPreference[]>(qk.notifications.preferences()) ?? [];
      const previous = stored.filter((p) => p.channel === channel && p.enabled !== enabled);
      if (previous.length === 0) return [];
      await put(previous.map((p) => ({ ...p, enabled })));
      return previous;
    },
    [put, queryClient],
  );

  const channelSummary = useCallback<UseNotificationPreferencesResult["channelSummary"]>(
    (channel) => {
      const pairs = preferences.filter((p) => p.channel === channel);
      return { on: pairs.filter((p) => p.enabled).length, total: pairs.length };
    },
    [preferences],
  );

  const applyPreset = useCallback<UseNotificationPreferencesResult["applyPreset"]>(
    (items) => put(items),
    [put],
  );

  return {
    preferences,
    isLoading,
    error,
    retry: () => {
      void refetch();
    },
    isEnabled,
    setPreference,
    applyPreset,
    setChannel,
    restore: put,
    channelSummary,
  };
}
