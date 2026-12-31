"use client";

import { ProjectAvatar } from "@/components/projects/project-avatar";

import { FileIcon } from "@/components/files/file-icon";
import { Wrench } from "lucide-react";
import { KnowledgeIcon, SkillIcon } from "@/components/icons/product-icons";
import { ChatIcon as MessageSquare } from "@/components/icons/product-icons";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import { BrandMark } from "@/components/branding/brand-mark";
import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import { readableLink, richSegments } from "@/lib/rich-text";
import { BrandIcon } from "@/components/icons/brand-icon";
import { CAPABILITY_BRAND } from "@/components/agents/capability-art/brand-tile";
import { CAPABILITY_HUE } from "@/components/agents/capability-art/capability-hue";
import { STEP_ICONS } from "@/lib/step-icons";
import { toolEntry } from "@/lib/tool-catalog";
import { cn } from "@/lib/utils";
import type { Mentionable } from "@/types/mention";

import { LinkFavicon } from "./link-favicon";
import { useRoomThreads } from "./room-threads";

/** The mark a mention carries: the server's logo, the agent's face, or what kind of thing it is. */
export function MentionMark({ item, className }: { item: Mentionable; className?: string }) {
  const size = cn("h-4 w-4 shrink-0", className);
  // The platform's own server wears the deployment's mark, as its card in the
  // Builder does; it has no catalog entry, so it fell through to a monogram.
  if (item.kind === "mcp" && item.id === "platform")
    return <BrandMark size={16} className={size} />;
  if (item.kind === "mcp")
    return (
      <McpServerIcon
        icon={item.icon}
        name={item.name}
        url={item.host ? `https://${item.host}` : null}
        className={size}
      />
    );
  if (item.kind === "agent" || item.kind === "participant")
    return (
      <AgentAvatar
        agentId={item.id}
        slug={item.slug ?? item.name}
        hasAvatar={item.has_avatar}
        colorSlot={item.avatar_color}
        size="sm"
        // The size the caller gives every mark, so a face sits as large as a
        // server's logo or a capability's tile beside it.
        className={cn("h-4 w-4 text-[8px]", className)}
      />
    );
  if (item.kind === "capability") {
    const brand = CAPABILITY_BRAND[item.id]?.[0];
    if (brand) return <BrandIcon name={brand} className={size} />;
    // The capability's own hue, as its Toolbox card has it, behind the icon of
    // what it does - one glance from the menu to the card it came from.
    const entry = item.icon ? toolEntry(item.icon) : null;
    const Icon = entry ? STEP_ICONS[entry.kind] : Wrench;
    const hue = CAPABILITY_HUE[item.id];
    return (
      <span
        className={cn(size, "grid place-items-center rounded-[4px]")}
        style={
          hue === undefined
            ? undefined
            : { background: `oklch(0.92 0.06 ${hue})`, color: `oklch(0.45 0.13 ${hue})` }
        }
        aria-hidden
      >
        <Icon className="h-[75%] w-[75%]" />
      </span>
    );
  }
  if (item.kind === "context")
    return <FileIcon name={item.name} className={cn(size, "text-muted-foreground")} />;
  if (item.kind === "conversation")
    return <MessageSquare className={cn(size, "text-muted-foreground")} aria-hidden />;
  if (item.kind === "project") return <ProjectAvatar name={item.name} className={size} />;
  if (item.kind === "member")
    return (
      <EntityAvatar
        seed={item.id}
        name={item.name}
        hasImage={item.has_avatar === true}
        imageSrc={`/api/users/avatar/${item.id}`}
        colorSlot={item.avatar_color}
        size="xs"
        ariaHidden
        className={cn(size, "text-[8px]")}
      />
    );
  const Icon = item.kind === "collection" ? KnowledgeIcon : SkillIcon;
  return <Icon className={cn(size, "text-muted-foreground")} aria-hidden />;
}

/**
 * A mention the transcript has but its text does not - a turn sent before
 * mentions stayed in the message - as a chip beside it.
 */
export function MentionChip({ item }: { item: Mentionable }) {
  return (
    <span
      className="bg-foreground/[0.06] text-foreground inline-flex h-7 max-w-56 items-center gap-2 rounded-full px-2 text-xs font-medium"
      title={item.detail ?? item.name}
    >
      <MentionMark item={item} />
      <span className="truncate">{item.name}</span>
    </span>
  );
}

/** Whether a mention names the reader. */
export const isMe = (item: Mentionable, myId: string | undefined) =>
  item.kind === "member" && item.id === myId;

/** A sent address as a small card: the site's mark, its host and what is after it. */
function LinkCard({ url }: { url: string }) {
  const { host, path } = readableLink(url);
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      title={url}
      className="decoration-brand hover:text-brand-hover inline-flex max-w-72 items-center gap-1 align-bottom font-medium underline decoration-2 underline-offset-[3px] transition-colors"
    >
      <LinkFavicon url={url} className="h-3.5 w-3.5" />
      <span className="truncate">
        {host}
        {path && <span className="text-muted-foreground font-normal">{path}</span>}
      </span>
    </a>
  );
}

/**
 * A sent message's text, each mention in it shown as what it names - its mark
 * and name - and each address as its site's mark and a readable link.
 */
export function RichText({ text, mentions }: { text: string; mentions: readonly Mentionable[] }) {
  const room = useRoomThreads();
  // A stored mention keeps an id and a name. In a room its face is the member's own.
  const asMember = (item: Mentionable): Mentionable => {
    const person = item.kind === "member" ? room?.people?.get(item.id) : undefined;
    return person
      ? { ...item, has_avatar: person.has_avatar, avatar_color: person.avatar_color }
      : item;
  };
  return (
    <>
      {richSegments(text, mentions).map((segment, index) =>
        segment.item ? (
          <span
            key={index}
            title={segment.item.detail ?? segment.item.name}
            data-mentions-me={isMe(segment.item, room?.myId) || undefined}
            className={cn(
              "inline-flex items-center gap-1 rounded-md px-1.5 align-bottom font-medium",
              isMe(segment.item, room?.myId)
                ? "bg-warning/30 text-warning-ink"
                : room && (segment.item.kind === "member" || segment.item.kind === "participant")
                  ? "bg-document-link/10 text-document-link"
                  : "bg-foreground/[0.08] text-foreground",
            )}
          >
            <MentionMark item={asMember(segment.item)} className="h-3.5 w-3.5" />
            {segment.item.name}
          </span>
        ) : segment.url ? (
          <LinkCard key={index} url={segment.url} />
        ) : (
          <span key={index}>{segment.text}</span>
        ),
      )}
    </>
  );
}
