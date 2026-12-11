"use client";

import { useId, useRef, useState } from "react";
import { Search } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { LoadingForm } from "@/components/states/loading-form";
import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import { ErrorState } from "@/components/states";
import {
  ListCardEmpty,
  Pager,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  ChoiceGroup,
  useListControls,
} from "@/components/ui";
import { useNotificationPreferences } from "@/hooks";
import { glideOrJump } from "@/lib/motion";
import { getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import {
  CHAT_NOTIFICATION_CHANNELS,
  type ChatNotificationChannel,
  type NotificationChannel,
} from "@/lib/notification-preferences-api";
import {
  CHANNEL_LABEL,
  PREFERENCE_EVENTS,
  matchingPreset,
  presetPairs,
} from "./notification-event-catalog";
import { SectionCard, SettingsRow } from "./settings-section";

type PresetChoice = "all" | "important" | "custom";

const events = [...PREFERENCE_EVENTS];
/** The channels every event offers a column for; the fourth is the chat platform picked in its header. */
const FIXED_CHANNELS = [
  "in_app",
  "email",
  "push",
] as const satisfies readonly NotificationChannel[];
/**
 * One column per channel, shared by the header and every row so the switches line up under it.
 * Capped at the row's width: at 320px the card is narrower than the 18.5rem, and the columns
 * give way rather than pushing the last switches past the card's edge.
 */
const MATRIX =
  "grid w-[18.5rem] max-w-full shrink-0 grid-cols-[repeat(3,minmax(0,3.5rem))_minmax(0,8rem)] gap-0";

export function NotificationEventPreferences() {
  const t = useTranslations("pages.settings");
  const tc = useTranslations("common");
  const errors = useTranslations("errors");
  const rows = useRef<HTMLUListElement>(null);
  const channelId = useId();
  const [chatChannel, setChatChannel] = useState<ChatNotificationChannel>("slack");
  const [pending, setPending] = useState<Set<string>>(new Set());
  const tp = useTranslations("notificationPresets");
  const presetId = useId();
  const { isEnabled, setPreference, applyPreset, isLoading, error, retry } =
    useNotificationPreferences();
  // A preset first; the event-by-channel switches only for somebody who wants them.
  const [customizing, setCustomizing] = useState(false);
  const [applying, setApplying] = useState(false);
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
    if (isLoading || pending.has(key)) return;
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
                disabled={applying || isLoading}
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
              {/* Pinned on a phone: the column names are only in this row, and a
              screen below it was a wall of unlabelled switches. Lifted by the
              page inset, which a sticky row otherwise leaves open above it. */}
              <div className="max-sm:bg-card flex flex-col gap-3 max-sm:sticky max-sm:-top-(--page-inset-top) max-sm:z-10 max-sm:py-2 sm:flex-row sm:items-center sm:gap-4">
                <SearchInput
                  value={list.query}
                  onChange={list.setQuery}
                  placeholder={t("notificationSearch")}
                  className="w-full min-w-0 sm:flex-1"
                />
                <div
                  className={cn(MATRIX, "items-center self-end text-center text-xs sm:self-auto")}
                >
                  {FIXED_CHANNELS.map((channel) => (
                    <span key={channel} className="text-muted-foreground">
                      {t(CHANNEL_LABEL[channel])}
                    </span>
                  ))}
                  <Select
                    value={chatChannel}
                    onValueChange={(value) => {
                      const channel = CHAT_NOTIFICATION_CHANNELS.find((item) => item === value);
                      if (channel) setChatChannel(channel);
                    }}
                  >
                    <SelectTrigger
                      id={channelId}
                      aria-label={t("chatChannelPreferences")}
                      className="h-8 min-w-0 px-2 text-xs"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {CHAT_NOTIFICATION_CHANNELS.map((channel) => (
                        <SelectItem key={channel} value={channel}>
                          <span className="flex items-center gap-2">
                            <ChannelPlatformIcon
                              platform={channel}
                              className="size-5 bg-transparent"
                            />
                            {t(CHANNEL_LABEL[channel])}
                          </span>
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>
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
                  <ul
                    ref={rows}
                    className="divide-border border-border scroll-mt-32 divide-y border-y lg:scroll-mt-6"
                  >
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
                            (
                              channel === chatChannel
                                ? event.chat !== false
                                : event.channels.includes(channel)
                            ) ? (
                              <span key={channel} className="flex justify-center">
                                <Switch
                                  aria-label={`${t(event.words)} - ${t(CHANNEL_LABEL[channel])}`}
                                  checked={isEnabled(event.eventType, channel)}
                                  disabled={
                                    isLoading || pending.has(`${event.eventType}:${channel}`)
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
                  rows.current?.scrollIntoView({ block: "start", behavior: glideOrJump() });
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
