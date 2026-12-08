"use client";

import { useId, useMemo, useState } from "react";
import { useTranslations } from "next-intl";

import { LiveSample, PasteSample } from "@/components/event-sources/live-sample";
import { Button, Checkbox, Input, NativeDisclosure } from "@/components/ui";
import { useEventSource } from "@/hooks/use-event-sources";
import type { EventSample } from "@/lib/event-sources-api";
import { eventPayloadSampleFields, MAX_EVENT_PAYLOAD_FIELDS } from "@/lib/routine-event-payload";

const FIELD_PAGE_SIZE = 25;

export function EventPayloadFields({
  sourceId,
  paths,
  onChange,
  disabled = false,
}: {
  sourceId?: string | null;
  paths: string[];
  onChange: (paths: string[]) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("triggers.eventPayload");
  const source = useEventSource(sourceId ?? null);
  const canEditPaths = !sourceId || (!source.error && source.data?.can_use === true);
  const checkboxId = useId();
  const [sample, setSample] = useState<EventSample | null>(null);
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(FIELD_PAGE_SIZE);
  const fields = useMemo(() => (sample ? eventPayloadSampleFields(sample.body) : []), [sample]);
  const needle = filter.trim().toLowerCase();
  const matches = fields.filter(({ path }) => path.toLowerCase().includes(needle));
  const visible = matches.slice(0, limit);
  const displayed = new Set(visible.map(({ path }) => path));
  for (const path of paths) {
    if (!displayed.has(path)) visible.push(fields.find((field) => field.path === path) ?? { path });
  }
  const full = paths.length >= MAX_EVENT_PAYLOAD_FIELDS;
  const applySample = (next: EventSample) => {
    setSample(next);
    setFilter("");
    setLimit(FIELD_PAGE_SIZE);
  };

  return (
    <NativeDisclosure
      open={paths.length > 0 || undefined}
      className="space-y-2 rounded-md border p-3"
    >
      <summary
        className="cursor-pointer text-sm font-medium"
        data-tour="routine-event-payload-fields"
      >
        {t("title")}
      </summary>
      <p className="text-muted-foreground text-xs">
        {t("help", { count: MAX_EVENT_PAYLOAD_FIELDS })}
      </p>
      {sourceId ? (
        <LiveSample sourceId={sourceId} onSample={canEditPaths ? applySample : undefined} />
      ) : (
        <PasteSample onSample={applySample} />
      )}
      {fields.length > FIELD_PAGE_SIZE && (
        <Input
          type="search"
          aria-label={t("search")}
          placeholder={t("search")}
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value);
            setLimit(FIELD_PAGE_SIZE);
          }}
          disabled={disabled}
        />
      )}
      {sample && matches.length === 0 && (
        <p role="status" className="text-xs">
          {t("noFields")}
        </p>
      )}
      {visible.length > 0 && (
        <ul className="space-y-1.5">
          {visible.map(({ path, sampleValue }, index) => {
            const checked = paths.includes(path);
            const id = `${checkboxId}-${index}`;
            return (
              <li key={path} className="flex min-h-8 min-w-0 items-center gap-2">
                <Checkbox
                  id={id}
                  checked={checked}
                  disabled={disabled || !canEditPaths || (full && !checked)}
                  onCheckedChange={(next) =>
                    onChange(
                      next === true ? [...paths, path] : paths.filter((item) => item !== path),
                    )
                  }
                />
                <label
                  htmlFor={id}
                  className="flex min-w-0 flex-1 cursor-pointer flex-wrap gap-x-2 text-xs"
                >
                  <code className="wrap-anywhere">{path}</code>
                  {sampleValue !== undefined && (
                    <code className="text-muted-foreground truncate">
                      {JSON.stringify(sampleValue)}
                    </code>
                  )}
                </label>
              </li>
            );
          })}
        </ul>
      )}
      {matches.length > limit && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setLimit(limit + FIELD_PAGE_SIZE)}
        >
          {t("more")}
        </Button>
      )}
    </NativeDisclosure>
  );
}
