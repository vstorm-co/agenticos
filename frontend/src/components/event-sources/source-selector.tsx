"use client";

import { useState } from "react";
import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { EventSourceMark } from "@/components/triggers/event-source-mark";
import { ROUTES } from "@/lib/constants";
import { useTranslations } from "next-intl";
import {
  Button,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { ErrorState } from "@/components/states";
import { CopyableValue } from "@/components/workflows/triggers/copyable-value";
import { useEventSources } from "@/hooks/use-event-sources";
import { usePermissions } from "@/hooks/use-permissions";
import type { EventSource, EventSourceCreated } from "@/lib/event-sources-api";
import { Perm } from "@/types/permissions";
import { SourceForm } from "./source-form";

export function SourceSelector({
  value,
  onChange,
  allowDedicated = false,
  unconfigured = false,
  disabled = false,
}: {
  value: string | null;
  onChange: (source: EventSource | null) => void;
  allowDedicated?: boolean;
  /** The draft still needs a source choice, rather than already using a dedicated endpoint. */
  unconfigured?: boolean;
  disabled?: boolean;
}) {
  const t = useTranslations("eventSources");
  const { can } = usePermissions();
  const canViewSources = can(Perm.eventSourcesView);
  const sources = useEventSources(canViewSources);
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<EventSourceCreated | null>(null);
  const available = canViewSources && !sources.error ? sources.data?.items : undefined;
  const selected =
    available?.find((source) => source.id === value) ?? (created?.id === value ? created : null);
  return (
    <div className="space-y-3" data-tour="event-source-select">
      <Label htmlFor="event-source-select">{t("selectSource")}</Label>
      {canViewSources && sources.error && (
        <ErrorState
          description={t("loadError")}
          cta={{ label: t("retry"), onClick: () => void sources.refetch() }}
        />
      )}
      <Select
        value={value ?? (allowDedicated && !unconfigured ? "dedicated" : "")}
        disabled={disabled || sources.isLoading}
        onValueChange={(id) => {
          setCreated(null);
          onChange(available?.find((source) => source.id === id) ?? null);
        }}
      >
        <SelectTrigger id="event-source-select">
          <SelectValue placeholder={t("chooseSource")} />
        </SelectTrigger>
        <SelectContent>
          {value && !selected && !sources.isLoading && (
            <SelectItem value={value} disabled>
              {t("sourceUnavailable")}
            </SelectItem>
          )}
          {available
            ?.filter((source) => source.can_use || source.id === value)
            .map((source) => (
              <SelectItem key={source.id} value={source.id} disabled={!source.can_use}>
                <span className="flex items-center gap-2">
                  <EventSourceMark source={source.provider} className="size-4 shrink-0" />
                  {source.name}
                  {!source.is_active ? ` (${t("paused")})` : ""}
                </span>
              </SelectItem>
            ))}
          {allowDedicated && <SelectItem value="dedicated">{t("dedicated")}</SelectItem>}
        </SelectContent>
      </Select>
      {canViewSources && (
        <Button asChild type="button" variant="ghost" size="sm">
          <Link href={ROUTES.EVENT_SOURCES} target="_blank" rel="noopener noreferrer">
            <ExternalLink className="size-4" aria-hidden />
            {t("manageSources")}
          </Link>
        </Button>
      )}
      {selected && (
        <CopyableValue id="source-live-url" label={t("liveUrl")} value={selected.webhook_url} />
      )}
      {created?.reveal_secret && (
        <div className="rounded-md border p-3">
          <p className="text-sm">{t("revealOnce")}</p>
          <CopyableValue
            id="source-reveal-secret"
            label={t("secret")}
            value={created.reveal_secret}
          />
        </div>
      )}
      {can(Perm.eventSourcesCreate) &&
        !disabled &&
        (creating ? (
          <SourceForm
            onCancel={() => setCreating(false)}
            onSaved={(source) => {
              setCreated(source);
              onChange(source);
              setCreating(false);
            }}
          />
        ) : (
          <Button type="button" variant="outline" onClick={() => setCreating(true)}>
            {t("createNew")}
          </Button>
        ))}
    </div>
  );
}
