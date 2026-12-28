"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import type {
  NotificationChannel,
  NotificationPreference,
} from "@/lib/notification-preferences-api";
import { CHANNEL_LABEL, channelSelector } from "./notification-event-catalog";

/**
 * Switching a whole channel from its header, with an Undo in the toast.
 *
 * `busy` holds the channels with a request on the way; a channel is also locked
 * while one of its own switches is saving (`pending`, as `eventType:channel`
 * keys), so a single-pair write never races the bulk one on the same pair. While
 * a preset saves (`presetSaving`) every channel is locked, the toast's Undo too: the
 * preset's reply could otherwise land after the Undo's and put its state back.
 */
export function useChannelSwitch(
  pending: ReadonlySet<string>,
  presetSaving: boolean,
  {
    setChannel,
    restore,
  }: {
    setChannel: (
      channel: NotificationChannel,
      enabled: boolean,
    ) => Promise<NotificationPreference[]>;
    restore: (items: NotificationPreference[]) => Promise<void>;
  },
) {
  const t = useTranslations("pages.settings");
  const errors = useTranslations("errors");
  const [busy, setBusy] = useState<ReadonlySet<NotificationChannel>>(new Set());

  // Read by `run`, not by render: the toast's Undo is a closure made when the toast opened,
  // and two clicks in one frame both see the same render.
  const running = useRef(new Set<NotificationChannel>());
  const pendingNow = useRef(pending);
  const presetNow = useRef(presetSaving);
  // Before paint, so an Undo clicked as the column unlocks is not refused by the old value.
  useLayoutEffect(() => {
    pendingNow.current = pending;
    presetNow.current = presetSaving;
  }, [pending, presetSaving]);

  const locked = (channel: NotificationChannel) =>
    presetSaving || busy.has(channel) || saving(pending, channel);

  const refused = (channel: NotificationChannel) =>
    presetNow.current || running.current.has(channel) || saving(pendingNow.current, channel);

  const run = async (channel: NotificationChannel, work: () => Promise<void>) => {
    if (refused(channel)) return;
    running.current.add(channel);
    setBusy((current) => new Set(current).add(channel));
    try {
      await work();
    } catch (failure) {
      toast.error(getErrorMessage(failure, errors, t("failedSavePreference")));
    } finally {
      running.current.delete(channel);
      setBusy((current) => {
        const next = new Set(current);
        next.delete(channel);
        return next;
      });
    }
  };

  // A refused Undo keeps its toast open (the toast closes on any click it does not prevent),
  // so it can be clicked again once the column is free.
  const undo = (
    event: { preventDefault: () => void },
    channel: NotificationChannel,
    previous: NotificationPreference[],
  ) => {
    if (refused(channel)) {
      event.preventDefault();
      return;
    }
    void run(channel, () => restore(previous));
  };

  const apply = async (channel: NotificationChannel, enabled: boolean) => {
    await run(channel, async () => {
      const previous = await setChannel(channel, enabled);
      if (previous.length === 0) return;
      toast.success(
        t(enabled ? "channelTurnedOn" : "channelTurnedOff", {
          channel: channelSelector(channel),
          platform: t(CHANNEL_LABEL[channel]),
          count: previous.length,
        }),
        { action: { label: t("undo"), onClick: (event) => undo(event, channel, previous) } },
      );
    });
  };

  return { busy, locked, apply };
}

/** Whether one of `channel`'s own switches is saving (`pending` holds `eventType:channel`). */
function saving(pending: ReadonlySet<string>, channel: NotificationChannel): boolean {
  return [...pending].some((key) => key.endsWith(`:${channel}`));
}
