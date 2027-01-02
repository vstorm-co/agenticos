"use client";

import Link from "next/link";
import type { ComponentProps, ComponentType, ReactNode } from "react";

import { AddToAgent } from "@/components/agents/add-to-agent";
import { UsedBy } from "@/components/agents/used-by";
import { AudienceChip } from "@/components/sharing/audience-chip";
import { BlankPeek, DocPeek, TextPeek } from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import {
  RESOURCE_CARD_TRIGGER,
  ResourceCard,
  ResourceCardFooter,
  ResourceCardHeader,
} from "@/components/ui/resource-card";
import { seedPastel } from "@/lib/avatar-blob";
import type { AgentUsage } from "@/types/agents";

/**
 * Something written for agents to read - a skill, a context file - on the card
 * agents, tables and knowledge bases share: its first lines on a tinted band,
 * then what it is called, who it is for and which agents use it.
 */
export function LibraryCard({
  resource,
  name,
  description,
  icon: Icon,
  excerpt,
  format,
  sheets,
  chip,
  meta,
  details,
  visibility,
  groups,
  usedBy,
  draftedBy,
  has,
  href,
  onOpen,
}: {
  resource: ComponentProps<typeof AddToAgent>["resource"];
  name: string;
  description: string | null;
  icon: ComponentType<{ className?: string }>;
  excerpt?: string;
  format?: ComponentProps<typeof TextPeek>["format"];
  /** Files that travel with it, drawn as pages behind the first. */
  sheets?: number;
  /** A state on the band's corner. */
  chip?: ReactNode;
  /** Beside who may use it. */
  meta?: ReactNode;
  /** In the footer, before the next step. */
  details?: ReactNode;
  visibility: string;
  groups?: string[];
  usedBy?: AgentUsage[];
  draftedBy?: AgentUsage[];
  /** The agents that have it already. */
  has?: string[];
  href?: string;
  onOpen?: () => void;
}) {
  const preview = (
    <>
      <PreviewBand
        tint={seedPastel(resource.id)}
        chip={chip == null ? undefined : <PreviewChip>{chip}</PreviewChip>}
      >
        {/* Below the chip, which the first line would otherwise run under. */}
        <DocPeek
          sheets={sheets}
          className="absolute inset-x-0 top-7 bottom-0 overflow-visible bg-transparent"
          paperClassName="bg-card [mask-image:none]! rounded-t-xl!"
        >
          {excerpt ? <TextPeek source={excerpt} format={format} /> : <BlankPeek />}
        </DocPeek>
      </PreviewBand>
      <ResourceCardHeader className="w-full">
        <span className="bg-muted text-foreground grid size-10 shrink-0 place-items-center rounded-xl">
          <Icon className="size-5" aria-hidden />
        </span>
        <span className="min-w-0 flex-1 space-y-2">
          <span className="text-foreground line-clamp-2 text-base font-semibold wrap-anywhere">
            {name}
          </span>
          <span className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            <AudienceChip visibility={visibility} groups={groups} />
            {meta}
          </span>
        </span>
      </ResourceCardHeader>
      <span className="text-muted-foreground my-4 line-clamp-2 min-h-[2lh] w-full text-sm wrap-anywhere">
        {description}
      </span>
      <UsedBy agents={usedBy} drafted={draftedBy} className="mt-auto mb-3 gap-2" />
    </>
  );
  return (
    <ResourceCard className="group">
      {onOpen ? (
        <button
          type="button"
          data-press-feedback="quiet"
          onClick={onOpen}
          className={RESOURCE_CARD_TRIGGER}
        >
          {preview}
        </button>
      ) : (
        <Link href={href ?? ""} className={RESOURCE_CARD_TRIGGER}>
          {preview}
        </Link>
      )}
      <ResourceCardFooter className="text-muted-foreground pt-3 text-xs">
        {details}
        {/* Above the card's own link. */}
        <AddToAgent
          resource={resource}
          name={name}
          has={has}
          variant="ghost"
          className="relative z-10 ms-auto -me-2 h-8 shrink-0 text-sm"
        />
      </ResourceCardFooter>
    </ResourceCard>
  );
}
