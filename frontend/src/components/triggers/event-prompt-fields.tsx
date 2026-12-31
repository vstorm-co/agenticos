"use client";

import { useId, useMemo, useState } from "react";
import { useTranslations } from "next-intl";

import { LiveSample, PasteSample } from "@/components/event-sources/live-sample";
import { Button, Checkbox, Input, Label, NativeDisclosure } from "@/components/ui";
import { useEventSource } from "@/hooks/use-event-sources";
import { useEventPromptPreview } from "@/hooks/use-triggers";
import type { EventSample } from "@/lib/event-sources-api";
import { eventPayloadSampleFields } from "@/lib/routine-event-payload";

const FIELD_PAGE_SIZE = 25;

export function EventPromptFields({
  agentId,
  sourceId,
  enabled,
  onEnabledChange,
  prompt,
  onInsert,
  disabled,
}: {
  agentId: string | null;
  sourceId?: string | null;
  enabled: boolean;
  onEnabledChange: (enabled: boolean) => void;
  prompt: string;
  onInsert: (reference: string) => void;
  disabled: boolean;
}) {
  const t = useTranslations("triggers.eventPrompt");
  const toggleId = useId();
  const source = useEventSource(sourceId ?? null);
  const canUseSource = !sourceId || (!source.error && source.data?.can_use === true);
  const [open, setOpen] = useState(enabled);
  const [sample, setSample] = useState<EventSample | null>(null);
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(FIELD_PAGE_SIZE);
  const fields = useMemo(() => (sample ? eventPayloadSampleFields(sample.body) : []), [sample]);
  const query = filter.trim().toLowerCase();
  const matches = fields.filter(({ reference }) => reference.toLowerCase().includes(query));

  function applySample(next: EventSample) {
    setSample(next);
    setFilter("");
    setLimit(FIELD_PAGE_SIZE);
  }

  return (
    <NativeDisclosure
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      className="space-y-2 rounded-md border p-3"
    >
      <summary className="cursor-pointer text-sm font-medium" data-tour="routine-event-prompt">
        {t("title")}
      </summary>
      <div className="flex items-center gap-2">
        <Checkbox
          id={toggleId}
          checked={enabled}
          onCheckedChange={(checked) => onEnabledChange(checked === true)}
          disabled={disabled || !canUseSource}
        />
        <Label htmlFor={toggleId}>{t("enable")}</Label>
      </div>
      <p className="text-muted-foreground text-xs">{t("help", { example: "{{ issue.title }}" })}</p>
      {sourceId ? (
        <LiveSample sourceId={sourceId} onSample={canUseSource ? applySample : undefined} />
      ) : (
        <PasteSample onSample={applySample} />
      )}
      {canUseSource && fields.length > FIELD_PAGE_SIZE && (
        <Input
          type="search"
          aria-label={t("search")}
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value);
            setLimit(FIELD_PAGE_SIZE);
          }}
          disabled={disabled}
        />
      )}
      {canUseSource && sample && matches.length === 0 && (
        <p role="status" className="text-xs">
          {t("noFields")}
        </p>
      )}
      {canUseSource && matches.length > 0 && (
        <ul className="space-y-2">
          {matches.slice(0, limit).map(({ reference, sampleValue }) => (
            <li key={reference} className="flex min-w-0 flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-auto min-h-7 max-w-full whitespace-normal"
                aria-label={t("insert", { reference })}
                onClick={() => onInsert(reference)}
                disabled={disabled}
              >
                <code className="wrap-anywhere">{reference}</code>
              </Button>
              <code className="text-muted-foreground max-w-full truncate text-xs">
                {JSON.stringify(sampleValue)}
              </code>
            </li>
          ))}
        </ul>
      )}
      {canUseSource && matches.length > limit && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setLimit(limit + FIELD_PAGE_SIZE)}
        >
          {t("more")}
        </Button>
      )}
      {canUseSource && enabled && sample && agentId && (
        <EventPromptPreview
          agentId={agentId}
          prompt={prompt}
          sample={sample.body}
          disabled={disabled}
        />
      )}
    </NativeDisclosure>
  );
}

function EventPromptPreview({
  agentId,
  prompt,
  sample,
  disabled,
}: {
  agentId: string;
  prompt: string;
  sample: Record<string, unknown>;
  disabled: boolean;
}) {
  const t = useTranslations("triggers.eventPrompt");
  const preview = useEventPromptPreview(agentId);
  const current = preview.variables?.prompt === prompt && preview.variables.sample === sample;

  return (
    <div className="space-y-2">
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => preview.mutate({ prompt, sample })}
        disabled={disabled || preview.isPending || !prompt.trim()}
        aria-busy={preview.isPending}
      >
        {t("preview")}
      </Button>
      {current && preview.error && (
        <p role="alert" className="text-destructive-ink text-xs">
          {t("previewFailed")}
        </p>
      )}
      {current && preview.data && (
        <pre
          role="region"
          aria-label={t("previewResult")}
          aria-live="polite"
          className="bg-muted max-h-80 overflow-auto rounded-md p-3 text-xs [overflow-wrap:anywhere] whitespace-pre-wrap"
        >
          {preview.data.rendered_prompt}
        </pre>
      )}
    </div>
  );
}
