"use client";

import { PhoneResourceDetails } from "@/components/ui/phone-resource-details";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import type { MouseEvent, ReactNode } from "react";

import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import { ResourceCard, ResourceCardDescription } from "@/components/ui";
import { StatusRing, type RingTone } from "@/components/ui/status-ring";
import { cn } from "@/lib/utils";

interface McpServerCardProps {
  /** `catalog` is the servers page's card, a row on a phone. */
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
  /** Top right: the Builder's switch. */
  headerAction?: ReactNode;
  /** Where the server stands, as a ring round its logo: the servers page's card. */
  ring?: { tone: RingTone; label: string };
  /** The foot: the Builder's line on how this agent reaches the server. */
  status?: ReactNode;
  /** Top right as well: the page's verbs, where it has any. */
  actions?: ReactNode;
  /** The Builder's card for a server this agent uses. */
  selected?: boolean;
  /** Clicking the card's body, where the card is more than its controls. */
  onOpen?: () => void;
  dataTour?: string;
  /** Connected a moment ago: the logo drops into its place once. */
  plugged?: boolean;
}

/**
 * One MCP server, drawn the same on the servers page and in the Builder, and
 * the same whatever state it is in.
 *
 * A directory tile: the logo and what can be done with the server on one line,
 * then its name and two lines of what it does. The address, the documentation
 * and the accounts are one click away, in the server's own dialog.
 *
 * Whether anything answers is the ring round the logo, as on the agents
 * gallery; the Builder's line on how an agent reaches the server is the foot.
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
  headerAction,
  ring,
  status,
  actions,
  selected = false,
  onOpen,
  dataTour,
  plugged = false,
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
            <div className="text-muted-foreground mt-1 flex min-w-0 items-center gap-2 text-xs">
              {status}
            </div>
          )}
        </div>
        <div className="shrink-0">{actions}</div>
      </div>
    );
  const logo = (
    <Ringed ring={ring} plugged={plugged}>
      <span
        data-plug
        className="border-foreground/10 grid size-10 shrink-0 place-items-center rounded-xl border bg-white"
      >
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
        <p className="text-muted-foreground mt-3">{description}</p>
        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">{actions}</div>
      </PhoneResourceDetails>
    );
  }
  // The card's own controls act for themselves; only the rest of it opens.
  const open =
    onOpen &&
    ((event: MouseEvent) => {
      if (!(event.target as HTMLElement).closest("button, a, [role=switch]")) onOpen();
    });
  return (
    <ResourceCard
      role="group"
      aria-label={name}
      className={cn(
        "h-full min-h-0 p-4",
        selected && "border-foreground/40",
        onOpen && "hover:border-foreground/25 cursor-pointer",
      )}
      data-tour={dataTour}
      onClick={open}
    >
      <div className="flex min-h-10 items-start justify-between gap-3">
        {logo}
        {(headerAction || actions) && (
          <span className="flex min-w-0 flex-wrap items-center justify-end gap-1">
            {actions}
            {headerAction}
          </span>
        )}
      </div>
      <div className="mt-3.5 flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="min-w-0 text-base leading-5 font-semibold [overflow-wrap:anywhere]">
          {name}
        </span>
        {badge}
      </div>
      <ResourceCardDescription className="my-0 mt-1 line-clamp-2 flex-none text-sm leading-5">
        {description}
      </ResourceCardDescription>
      {status && (
        <div className="text-muted-foreground mt-auto flex min-w-0 items-center gap-2 pt-3 text-xs">
          {status}
        </div>
      )}
    </ResourceCard>
  );
}

/** A server's logo, ringed when the card says where it stands. */
function Ringed({
  ring,
  plugged = false,
  children,
}: {
  ring?: { tone: RingTone; label: string };
  plugged?: boolean;
  children: ReactNode;
}) {
  if (ring === undefined) return children;
  return (
    <StatusRing
      tone={ring.tone}
      label={ring.label}
      shape="tile"
      className={plugged ? "plug-in" : undefined}
    >
      {children}
    </StatusRing>
  );
}

/** The foot: a dot for whether anything answers, and what that is. */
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
      className="hover:text-foreground flex min-w-0 items-center gap-2 rounded-sm underline-offset-2 hover:underline"
    >
      {body}
    </button>
  );
}
