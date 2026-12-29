"use client";

import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, type ReactNode } from "react";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { displayName } from "@/components/orgs/member-identity";
import {
  Button,
  EntityAvatar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { useAgents } from "@/hooks";
import { useMembers } from "@/hooks/use-members";
import { SPAN_ORDER, type LayoutEntry, type WidgetOptions } from "@/lib/dashboard/layouts";
import { PERIOD_PRESETS, type PeriodPreset } from "@/lib/dashboard/period";
import { optionSpec, type CardWidth, type WidgetStyle } from "@/lib/dashboard/registry";
import { useOrgStore } from "@/stores";

/** The select's "no narrowing" choice; Radix refuses an empty string for a value. */
const ANY = "__any";

export interface CardSettingsProps {
  entry: LayoutEntry;
  /** Absent on a phone, where every card is as wide as the screen. */
  onWidth?: (span: CardWidth) => void;
  onMove: (direction: -1 | 1) => void;
  onRemove: () => void;
  onOptions: (options: WidgetOptions | undefined) => void;
}

/** Everything one card can be told: its width, what it shows, its place. */
export function CardSettings({ entry, onWidth, onMove, onRemove, onOptions }: CardSettingsProps) {
  const t = useTranslations("dashboard");
  const id = useId();
  const { options } = entry;
  const spec = optionSpec(entry.widget);
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { agents } = useAgents();
  // Only the cards that narrow to a person ask who the people are.
  const { members } = useMembers(spec.person ? (activeOrgId ?? "") : "");

  const set = (patch: Partial<WidgetOptions>) => {
    const next: WidgetOptions = { ...options, ...patch };
    for (const key of Object.keys(next) as (keyof WidgetOptions)[]) {
      if (next[key] === undefined) delete next[key];
    }
    onOptions(Object.keys(next).length > 0 ? next : undefined);
  };
  const Back = onWidth ? ArrowLeft : ArrowUp;
  const Forward = onWidth ? ArrowRight : ArrowDown;

  return (
    <div className="space-y-4">
      {onWidth ? (
        <Field id={`${id}-width`} label={t("options.width")}>
          <ChoiceGroup
            compact
            labelledBy={`${id}-width`}
            value={entry.span}
            onChange={onWidth}
            options={SPAN_ORDER.map((span) => ({
              value: span,
              label: t(`options.widths.${span}`),
            }))}
          />
        </Field>
      ) : null}
      {spec.styles && spec.styles.length > 1 ? (
        <Field id={`${id}-style`} label={t("options.style")}>
          <ChoiceGroup
            compact
            labelledBy={`${id}-style`}
            value={(options?.style as WidgetStyle | undefined) ?? spec.styles[0]}
            onChange={(style) => set({ style: style === spec.styles?.[0] ? undefined : style })}
            options={spec.styles.map((style) => ({ value: style, label: t(`styles.${style}`) }))}
          />
        </Field>
      ) : null}
      {spec.period ? (
        <Picker
          id={`${id}-period`}
          label={t("options.period")}
          value={options?.period ?? ANY}
          onSelect={(value) => set({ period: value === ANY ? undefined : (value as PeriodPreset) })}
          items={[
            { value: ANY, label: t("options.samePeriod") },
            ...PERIOD_PRESETS.map((preset) => ({ value: preset, label: t(`period.${preset}`) })),
          ]}
        />
      ) : null}
      {spec.agent ? (
        <Picker
          id={`${id}-agent`}
          label={t("options.agent")}
          value={options?.agentId ?? ANY}
          onSelect={(value) => set({ agentId: value === ANY ? undefined : value })}
          items={[
            { value: ANY, label: t("options.allAgents") },
            ...agents.map((agent) => ({
              value: agent.id,
              label: agent.name,
              mark: (
                <AgentAvatar
                  agentId={agent.id}
                  slug={agent.slug}
                  hasAvatar={agent.has_avatar}
                  colorSlot={agent.avatar_color}
                  size="sm"
                  className="size-5"
                />
              ),
            })),
          ]}
        />
      ) : null}
      {spec.person ? (
        <Picker
          id={`${id}-person`}
          label={t("options.person")}
          value={options?.userId ?? ANY}
          onSelect={(value) => set({ userId: value === ANY ? undefined : value })}
          items={[
            { value: ANY, label: t("options.everyone") },
            ...members.map((member) => ({
              value: member.user_id,
              label: displayName(member),
              mark: (
                <EntityAvatar
                  seed={member.user_id}
                  name={displayName(member)}
                  imageSrc={`/api/users/avatar/${member.user_id}`}
                  hasImage={!!member.avatar_url}
                  className="size-5 shrink-0 text-[9px]"
                  ariaHidden
                />
              ),
            })),
          ]}
        />
      ) : null}
      <div className="grid grid-cols-2 gap-2">
        <Button variant="secondary" size="sm" className="max-md:h-12" onClick={() => onMove(-1)}>
          <Back aria-hidden />
          {t(onWidth ? "edit.moveBack" : "edit.moveUp")}
        </Button>
        <Button variant="secondary" size="sm" className="max-md:h-12" onClick={() => onMove(1)}>
          <Forward aria-hidden />
          {t(onWidth ? "edit.moveForward" : "edit.moveDown")}
        </Button>
      </div>
      <Button variant="destructive-ghost" size="sm" className="max-md:h-11" onClick={onRemove}>
        <Trash2 aria-hidden />
        {t("edit.remove")}
      </Button>
    </div>
  );
}

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <p id={id} className="text-muted-foreground text-xs">
        {label}
      </p>
      {children}
    </div>
  );
}

function Picker({
  id,
  label,
  value,
  items,
  onSelect,
}: {
  id: string;
  label: string;
  value: string;
  items: { value: string; label: string; mark?: ReactNode }[];
  onSelect: (value: string) => void;
}) {
  return (
    <Field id={id} label={label}>
      <Select value={value} onValueChange={onSelect}>
        <SelectTrigger className="w-full" aria-labelledby={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {items.map((item) => (
            <SelectItem key={item.value} value={item.value} textValue={item.label}>
              <span className="flex min-w-0 items-center gap-2">
                {item.mark ? <span aria-hidden>{item.mark}</span> : null}
                <span className="truncate">{item.label}</span>
              </span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}
