"use client";

import { useId, useRef, useState } from "react";
import { Search } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { LoadingForm } from "@/components/states/loading-form";
import { ErrorState } from "@/components/states";
import { ChoiceGroup, ListCardEmpty, Pager, Switch, useListControls } from "@/components/ui";
import { useNotificationPreferences } from "@/hooks";
import { glideOrJump } from "@/lib/motion";
import { getErrorMessage } from "@/lib/api-error";
import { scrollWithin } from "@/lib/scroll-within";
import { cn } from "@/lib/utils";
import {
  type ChatNotificationChannel,
  type NotificationChannel,
} from "@/lib/notification-preferences-api";
import { FIXED_CHANNELS, MATRIX, NotificationChannelHeader } from "./notification-channel-header";
import {
  CHANNEL_LABEL,
  PREFERENCE_EVENTS,
  matchingPreset,
  offersChannel,
  presetPairs,
} from "./notification-event-catalog";
import { SectionCard, SettingsRow } from "./settings-section";
import { useChannelSwitch } from "./use-channel-switch";

type PresetChoice = "all" | "important" | "custom";

const events = [...PREFERENCE_EVENTS];

export function NotificationEventPreferences() {
  const t = useTranslations("pages.settings");
  const tc = useTranslations("common");
  const errors = useTranslations("errors");
  const rows = useRef<HTMLUListElement>(null);
  const [chatChannel, setChatChannel] = useState<ChatNotificationChannel>("slack");
  const [pending, setPending] = useState<Set<string>>(new Set());
  const tp = useTranslations("notificationPresets");
  const presetId = useId();
  const {
    isEnabled,
    setPreference,
    applyPreset,
    setChannel,
    restore,
    channelSummary,
    isLoading,
    error,
    retry,
  } = useNotificationPreferences();
  // A preset first; the event-by-channel switches only for somebody who wants them.
  const [customizing, setCustomizing] = useState(false);
  const [applying, setApplying] = useState(false);
  const { busy, locked, apply } = useChannelSwitch(pending, applying, { setChannel, restore });
  const stored: PresetChoice | undefined = isLoading
    ? undefined
    : (matchingPreset(isEnabled) ?? "custom");
  const choice = customizing ? "custom" : stored;
  const pick = async (value: PresetChoice) => {
    if (value === "custom") {
      setCustomizing(true);
      return;
    }
    setCustomizing(false);
    setApplying(true);
    try {
      await applyPreset(presetPairs(value));
    } catch (failure) {
      toast.error(getErrorMessage(failure, errors, t("failedSavePreference")));
    } finally {
      setApplying(false);
    }
  };
  const list = useListControls({
    items: events,
    pageSize: 6,
    matches: (event, query) =>
      `${t(event.words)} ${t(`${event.words}Trigger`)}`.toLowerCase().includes(query),
  });
  const toggle = async (eventType: string, channel: NotificationChannel, enabled: boolean) => {
    const key = `${eventType}:${channel}`;
    if (isLoading || applying || pending.has(key)) return;
    setPending((current) => new Set(current).add(key));
    try {
      await setPreference(eventType, channel, enabled);
    } catch (failure) {
      toast.error(getErrorMessage(failure, errors, t("failedSavePreference")));
    } finally {
      setPending((current) => {
        const next = new Set(current);
        next.delete(key);
        return next;
      });
    }
  };
  return (
    <SectionCard
      framed
      title={t("notificationPreferences")}
      description={t("notificationPreferencesDescription")}
    >
      {error ? (
        <ErrorState description={error} cta={{ label: tc("retry"), onClick: retry }} />
      ) : (
        <div className="flex flex-col gap-3">
          <SettingsRow
            label={<span id={presetId}>{tp("label")}</span>}
            description={choice && tp(`${choice}Hint`)}
            control={
              <ChoiceGroup
                labelledBy={presetId}
                value={choice}
                // A switch still saving could land after the preset and undo it.
                disabled={applying || isLoading || pending.size > 0 || busy.size > 0}
                onChange={(value) => void pick(value)}
                options={[
                  { value: "all", label: tp("all") },
                  { value: "important", label: tp("important") },
                  { value: "custom", label: tp("custom") },
                ]}
              />
            }
          />
          {choice === "custom" && (
            <>
              <NotificationChannelHeader
                query={list.query}
                onQuery={list.setQuery}
                chatChannel={chatChannel}
                onChatChannel={setChatChannel}
                loading={isLoading}
                summary={channelSummary}
                locked={locked}
                onApply={(channel, enabled) => void apply(channel, enabled)}
              />
              <p className="text-muted-foreground text-[13px] leading-5">
                {t("channelAlwaysNote")}
              </p>
              <LoadingForm loading={isLoading}>
                {list.visible.length === 0 ? (
                  <ListCardEmpty
                    onClearFilters={() => list.setQuery("")}
                    icon={Search}
                    title={t("notificationNoMatches")}
                    description={t("notificationSearchHint")}
                    cta={{ label: t("notificationClearSearch"), onClick: () => list.setQuery("") }}
                  />
                ) : (
                  <ul ref={rows} className="divide-border border-border divide-y border-y">
                    {list.visible.map((event) => (
                      <li
                        key={event.eventType}
                        aria-label={t(event.words)}
                        className="flex min-w-0 flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-4"
                      >
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <h3 className="text-sm font-medium [overflow-wrap:anywhere]">
                            {t(event.words)}
                          </h3>
                          <p className="text-muted-foreground text-[13px] leading-5">
                            {t(`${event.words}Trigger`)}
                          </p>
                        </div>
                        <div className={cn(MATRIX, "self-end sm:self-auto")}>
                          {[...FIXED_CHANNELS, chatChannel].map((channel) =>
                            offersChannel(event.eventType, channel) ? (
                              <span key={channel} className="flex justify-center">
                                <Switch
                                  aria-label={`${t(event.words)} - ${t(CHANNEL_LABEL[channel])}`}
                                  checked={isEnabled(event.eventType, channel)}
                                  disabled={
                                    isLoading ||
                                    busy.has(channel) ||
                                    pending.has(`${event.eventType}:${channel}`)
                                  }
                                  onCheckedChange={(enabled) =>
                                    void toggle(event.eventType, channel, enabled)
                                  }
                                />
                              </span>
                            ) : (
                              <span key={channel} aria-hidden />
                            ),
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </LoadingForm>
              <Pager
                page={list.page}
                pageCount={list.pageCount}
                matched={list.matched}
                total={list.total}
                onPage={(page) => {
                  list.setPage(page);
                  // Only when the card's top has scrolled out of sight: the page's own scroller
                  // moves, never an ancestor, and a card already in view stays put.
                  const card = rows.current?.closest<HTMLElement>('[data-slot="settings-card"]');
                  const main = card?.closest("main");
                  if (
                    card &&
                    main &&
                    card.getBoundingClientRect().top < main.getBoundingClientRect().top
                  )
                    scrollWithin(card, "start", glideOrJump());
                }}
                counted={t("notificationEventCount", { count: list.total })}
              />
            </>
          )}
        </div>
      )}
    </SectionCard>
  );
}
