"use client";

import Link from "next/link";
import type { ComponentProps, ComponentType, ReactNode } from "react";

import { AddToAgent } from "@/components/agents/add-to-agent";
import { UsedBy } from "@/components/agents/used-by";
import { AudienceChip } from "@/components/sharing/audience-chip";
import {
  RESOURCE_CARD_TRIGGER,
  ResourceCard,
  ResourceCardFooter,
  ResourceCardHeader,
} from "@/components/ui/resource-card";
import type { AgentUsage } from "@/types/agents";

/**
 * Something written for agents to read - a skill, a context file - on the card
 * agents, tables and knowledge bases share: what it is called, who it is for,
 * what it says and which agents use it.
 */
export function LibraryCard({
  resource,
  name,
  description,
  icon: Icon,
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
  /** A state beside who may use it. */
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
      <ResourceCardHeader className="w-full">
        <span className="bg-muted text-foreground grid size-10 shrink-0 place-items-center rounded-xl">
          <Icon className="size-5" aria-hidden />
        </span>
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className="text-foreground block truncate text-sm leading-5 font-semibold">
            {name}
          </span>
          <span className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            <AudienceChip visibility={visibility} groups={groups} />
            {chip}
            {meta}
          </span>
        </span>
      </ResourceCardHeader>
      <span className="text-muted-foreground my-3 line-clamp-2 w-full text-sm wrap-anywhere">
        {description}
      </span>
      <UsedBy agents={usedBy} drafted={draftedBy} className="mt-auto gap-2" />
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
      <ResourceCardFooter className="text-muted-foreground -mb-1.5 text-xs">
        {details}
        {/* Above the card's own link. */}
        <AddToAgent
          variant="ghost"
          resource={resource}
          name={name}
          has={has}
          className="text-muted-foreground hover:text-foreground relative z-10 ms-auto -me-2 h-8 shrink-0"
        />
      </ResourceCardFooter>
    </ResourceCard>
  );
}
