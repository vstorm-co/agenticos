"use client";

import { PhoneResourceDetails } from "@/components/ui/phone-resource-details";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import type { ReactNode } from "react";

import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import {
  ResourceCard,
  ResourceCardHeader,
  ResourceCardDescription,
  ResourceCardFooter,
} from "@/components/ui";
import { StatusRing, type RingTone } from "@/components/ui/status-ring";
import { cn } from "@/lib/utils";

interface McpServerCardProps {
  presentation?: "card" | "onboarding" | "catalog";
  name: string;
  icon: string | null;
  category?: string;
  /** Drawn in place of the catalog icon - the deployment's own mark, which no catalog holds. */
  mark?: ReactNode;
  url: string | null;
  description: string;
  /** Beside the name, for the one thing worth saying there - a registry server. */
  badge?: ReactNode;
  /** Its own line under the name: a housekeeping suggestion's chip. */
  suggestion?: ReactNode;
  /** Top right: the Builder's switch. */
  headerAction?: ReactNode;
  /** Where the server stands, as a ring round its logo: the servers page's card. */
  ring?: { tone: RingTone; label: string };
  /** The foot's left end: the Builder's line on how this agent reaches the server. */
  status?: ReactNode;
  /** The foot's right end: the page's verbs, where it has any. */
  actions?: ReactNode;
  /** The Builder's card for a server this agent uses. */
  selected?: boolean;
  /** Clicking the card's body, where the card is more than its controls. */
  onOpen?: () => void;
  dataTour?: string;
}

/**
 * One MCP server, drawn the same on the servers page and in the Builder, and
 * the same whatever state it is in.
 *
 * Every card is a logo, a name, two lines of what it does, and one foot: where
 * it stands on the left, the verbs on the right. The address, the category,
 * the documentation link and the date of the last catalog check used to sit
 * in between, and whether a card had a Connect, a settings button or nothing
 * at all depended on its state, so no two cards in a row looked alike. The
 * address and the documentation are one click away, in the server's own
 * dialog.
 *
 * Whether anything answers is the ring round the logo, as on the agents
 * gallery, so the foot is left to what the page does with the server.
 */
export function McpServerCard({
  presentation = "card",
  name,
  icon,
  category,
  mark,
  url,
  description,
  badge,
  suggestion,
  headerAction,
  ring,
  status,
  actions,
  selected = false,
  onOpen,
  dataTour,
}: McpServerCardProps) {
  const phone = usePhoneLayout();
  if (presentation === "onboarding")
    return (
      <div
        role="group"
        aria-label={name}
        data-tour={dataTour}
        className="flex min-w-0 items-center gap-4 py-4"
      >
        <Ringed ring={ring}>
          <span className="border-foreground/10 grid size-12 shrink-0 place-items-center rounded-xl border bg-white">
            {mark ?? (
              <McpServerIcon
                icon={icon}
                category={category}
                name={name}
                url={url}
                className="size-8 text-neutral-900"
              />
            )}
          </span>
        </Ringed>
        <div className="min-w-0 flex-1">
          <span className="text-sm font-semibold">{name}</span>
          <p className="text-muted-foreground mt-0.5 line-clamp-2 text-xs leading-5">
            {description}
          </p>
          {status && (
            <div className="text-muted-foreground mt-1 flex min-w-0 items-center gap-1.5 text-xs">
              {status}
            </div>
          )}
        </div>
        <div className="shrink-0">{actions}</div>
      </div>
    );
  const logo = (
    <Ringed ring={ring}>
      <span className="border-foreground/10 grid size-10 shrink-0 place-items-center rounded-xl border bg-white">
        {mark ?? (
          <McpServerIcon
            icon={icon}
            category={category}
            name={name}
            url={url}
            className="size-6 text-neutral-900"
          />
        )}
      </span>
    </Ringed>
  );
  if (phone && presentation === "catalog") {
    return (
      <PhoneResourceDetails name={name} avatar={logo} subtitle={ring?.label} data-tour={dataTour}>
        <div className="flex items-center gap-3">
          {logo}
          <h3 className="flex min-w-0 flex-wrap items-center gap-2 font-semibold">
            {name}
            {badge}
          </h3>
        </div>
        {suggestion && <div className="mt-3">{suggestion}</div>}
        <p className="text-muted-foreground mt-3">{description}</p>
        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">{actions}</div>
      </PhoneResourceDetails>
    );
  }
  return (
    <ResourceCard
      role="group"
      aria-label={name}
      className={cn(
        "h-full min-h-0 p-4 transition-colors",
        selected && "border-foreground/40",
        onOpen && "hover:border-foreground/25 cursor-pointer",
      )}
      data-tour={dataTour}
      onClick={
        onOpen &&
        ((event) => {
          // The card's own controls act for themselves; only the rest of it opens.
          if (!(event.target as HTMLElement).closest("button, a, [role=switch]")) onOpen();
        })
      }
    >
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <ResourceCardHeader>
          {logo}
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="min-w-0 text-sm leading-5 font-semibold [overflow-wrap:anywhere]">
                {name}
              </span>
              {badge}
            </div>
            {suggestion}
            {/* Beside the logo rather than under it: a row the card no longer spends. */}
            <ResourceCardDescription className="my-0 mt-0.5 line-clamp-2 flex-none text-xs leading-5">
              {description}
            </ResourceCardDescription>
          </div>
          {headerAction && <span className="shrink-0">{headerAction}</span>}
        </ResourceCardHeader>
        <ResourceCardFooter className="mt-auto min-h-8 min-w-0 pt-2.5">
          {status && (
            <span className="text-muted-foreground flex min-w-0 flex-1 items-center gap-1.5 text-xs">
              {status}
            </span>
          )}
          {actions && (
            <span className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
              {actions}
            </span>
          )}
        </ResourceCardFooter>
      </div>
    </ResourceCard>
  );
}

/** A server's logo, ringed when the card says where it stands. */
function Ringed({
  ring,
  children,
}: {
  ring?: { tone: RingTone; label: string };
  children: ReactNode;
}) {
  if (ring === undefined) return children;
  return (
    <StatusRing tone={ring.tone} label={ring.label} shape="tile">
      {children}
    </StatusRing>
  );
}

/** The foot's left end: a dot for whether anything answers, and what that is. */
export function CardStatus({
  tone,
  children,
  onClick,
  label,
}: {
  tone: "live" | "off";
  children: ReactNode;
  /** Where the line opens the server's accounts or settings - the keyboard's way in. */
  onClick?: () => void;
  label?: string;
}) {
  const body = (
    <>
      <span
        aria-hidden
        className={cn(
          "size-1.5 shrink-0 rounded-full",
          tone === "live" ? "bg-success" : "bg-muted-foreground/35",
        )}
      />
      <span className="truncate">{children}</span>
    </>
  );
  if (onClick === undefined) return body;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      className="hover:text-foreground flex min-w-0 items-center gap-1.5 rounded-sm underline-offset-2 hover:underline"
    >
      {body}
    </button>
  );
}
