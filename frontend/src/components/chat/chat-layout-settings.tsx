"use client";

import { useId, useMemo } from "react";
import { RotateCcw } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import {
  POSITIONS,
  ROOM_FILTERS,
  ROOM_ORDERS,
  readChatLayout,
  useChatListPreferencesStore,
  type ChatListLayout,
} from "@/stores/chat-sidebar-store";
import { useAuthStore } from "@/stores/auth-store";

export function useListLayout(surface: "chat" | "rooms") {
  const account = useAuthStore((state) => state.user?.id);
  const key = account ? surface + ":" + account : null;
  const stored = useChatListPreferencesStore((state) =>
    key ? state.layoutByUser?.[key] : undefined,
  );
  const layout = useMemo(() => readChatLayout(stored), [stored]);
  const save = useChatListPreferencesStore((state) => state.setLayout);
  return {
    layout,
    customized: Object.keys(layout).length > 0,
    onChange: key ? (next: ChatListLayout | null) => save(key, next) : undefined,
  };
}

function LayoutChoice<T extends string>({
  label,
  value,
  options,
  name,
  onChange,
}: {
  label: string;
  value: T;
  options: readonly T[];
  name: (option: T) => string;
  onChange: (choice: T) => void;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id} className="text-muted-foreground text-xs">
        {label}
      </Label>
      <Select
        value={value}
        onValueChange={(raw) => {
          const match = options.find((option) => option === raw);
          if (match) onChange(match);
        }}
      >
        <SelectTrigger className="w-full" id={id} aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((key) => (
            <SelectItem key={key} value={key}>
              {name(key)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export function ChatLayoutSettings({
  layout,
  onChange,
  customized,
  grouped = true,
  byActivity = true,
  rooms = false,
  canSeePeople = false,
}: {
  layout: ChatListLayout;
  onChange: (layout: ChatListLayout | null) => void;
  customized: boolean;
  grouped?: boolean;
  byActivity?: boolean;
  rooms?: boolean;
  canSeePeople?: boolean;
}) {
  const t = useTranslations("chat.sidebar.customize");
  const chat = useTranslations("chat");
  const room = useTranslations("rooms");
  const presence = useTranslations("dashboard.widgets.reachable");
  return (
    <div className="space-y-4">
      {rooms ? (
        <>
          <LayoutChoice
            label={t("visibility")}
            options={ROOM_FILTERS}
            value={layout.roomFilter ?? "all"}
            name={(key) => (key === "all" ? t("all") : room(key))}
            onChange={(roomFilter) => onChange({ ...layout, roomFilter })}
          />
          <LayoutChoice
            label={t("roomOrder")}
            options={ROOM_ORDERS}
            value={layout.roomOrder ?? "name"}
            name={(key) => t(key)}
            onChange={(roomOrder) => onChange({ ...layout, roomOrder })}
          />
          {canSeePeople && (
            <LayoutChoice
              label={presence("states.available")}
              options={POSITIONS}
              value={layout.people ?? "below"}
              name={(key) => t(key)}
              onChange={(people) => onChange({ ...layout, people })}
            />
          )}
        </>
      ) : (
        <>
          <LayoutChoice
            label={chat("presence.heading")}
            options={POSITIONS}
            value={layout.agents ?? (grouped ? "above" : "hidden")}
            name={(key) => t(key)}
            onChange={(agents) => onChange({ ...layout, agents })}
          />
          <label className="flex items-center justify-between gap-4 text-[13px]">
            {chat("sidebar.sharedHeading")}
            <Switch
              aria-label={chat("sidebar.sharedHeading")}
              checked={layout.shared ?? true}
              onCheckedChange={(shared) => onChange({ ...layout, shared })}
            />
          </label>
          {grouped && byActivity && (
            <label className="flex items-center justify-between gap-4 text-[13px]">
              {t("days")}
              <Switch
                aria-label={t("days")}
                checked={layout.days ?? true}
                onCheckedChange={(days) => onChange({ ...layout, days })}
              />
            </label>
          )}
        </>
      )}
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="text-muted-foreground w-full gap-2"
        disabled={!customized}
        onClick={() => onChange(null)}
      >
        <RotateCcw className="size-3.5" aria-hidden />
        {t("reset")}
      </Button>
    </div>
  );
}
