"use client";

import { useMemo } from "react";
import Link from "next/link";
import { ChatIcon as MessageSquare } from "@/components/icons/product-icons";
import { useLocale, useTranslations } from "next-intl";

import { ConversationAgents } from "@/components/agents/conversation-agents";
import { RunningFor } from "@/components/chat/conversation-sidebar";
import { PersonFace } from "@/components/chat/person-face";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, DataTable, ListCard, ListCardEmpty, type Column } from "@/components/ui";
import { useProjectChats } from "@/hooks/use-projects";
import { useReviewVariant } from "@/hooks/use-review-variant";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useRouter } from "@/lib/locale-navigation";
import { cn, timeAgo } from "@/lib/utils";
import type { ProjectChat } from "@/types";
import type { Project } from "@/types/projects";

/**
 * The project's chats as a table; the page header owns starting a new chat.
 *
 * Everybody's, not the reader's alone: a project's chats are its members', so
 * each row says whose it is, which agents answer in it, when it last moved or
 * who is at work in it, and who has seen it - the columns a shared list is
 * scanned by, as the console's other lists are.
 */
export function ProjectChats({ project }: { project: Project }) {
  const t = useTranslations("projects");
  const tErrors = useTranslations("errors");
  const { chats, total, isLoading, error, hasMore, loadingMore, loadMore } = useProjectChats(
    project.id,
  );
  // Design review only: `?variants=card|rows|current` compares the list's looks.
  const look = useReviewVariant() ?? "current";
  const columns = useChatColumns(look === "rows");
  const router = useRouter();
  const framed = look !== "current";

  return (
    <ListCard
      namedByPage
      fill
      title={t("chats")}
      empty={!isLoading && !error && total === 0}
      data-look={look}
    >
      {isLoading ? (
        <LoadingState variant="skeleton-table" rows={4} columns={framed ? 3 : 5} />
      ) : error ? (
        <ErrorState description={getErrorMessage(error, tErrors)} />
      ) : chats.length === 0 ? (
        <ListCardEmpty
          icon={MessageSquare}
          title={t("noChatsYet")}
          description={project.can_use ? t("noChatsHint") : t("noChatsViewer")}
        />
      ) : (
        <>
          <DataTable<ProjectChat>
            className={framed ? undefined : "rounded-none border-0"}
            columns={columns}
            rows={chats}
            getRowKey={(chat) => chat.id}
            onRowClick={(chat) => router.push(`${ROUTES.CHAT}?id=${chat.id}`)}
          />
          {hasMore && (
            <div className="flex justify-center px-2 pb-3">
              <Button variant="ghost" size="sm" onClick={loadMore} disabled={loadingMore}>
                {t("moreChats")}
              </Button>
            </div>
          )}
        </>
      )}
    </ListCard>
  );
}

/** A column as wide as its widest cell, on one line. */
const FIT = "w-px whitespace-nowrap";

function useChatColumns(twoLine = false): Column<ProjectChat>[] {
  const t = useTranslations("projects");
  const tChat = useTranslations("chat");
  const tTime = useTranslations("time");
  const locale = useLocale();
  return useMemo<Column<ProjectChat>[]>(() => {
    const all: Column<ProjectChat>[] = [
      {
        key: "title",
        header: t("columnChat"),
        // The title takes whatever the other columns leave: they fit their
        // contents, so a wide page shows more of the title, not a gap on the right.
        className: "w-full max-w-0",
        sortable: true,
        sortValue: (chat) => (chat.title || "").toLowerCase(),
        cell: (chat) => (
          <Link
            title={chat.title || t("untitledChat")}
            href={`${ROUTES.CHAT}?id=${chat.id}`}
            className="flex min-w-0 items-center gap-2"
            onClick={(event) => event.stopPropagation()}
          >
            <span className="relative shrink-0">
              <MessageSquare className="text-muted-foreground h-4 w-4" aria-hidden />
              {chat.unread === true && (
                <span
                  role="status"
                  aria-label={tChat("sidebar.unread")}
                  className="unread-dot ring-card absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full ring-2"
                />
              )}
            </span>
            <span className="min-w-0">
              <span
                className={cn(
                  "block truncate",
                  chat.unread === true ? "text-foreground font-semibold" : "font-medium",
                )}
              >
                {chat.title || t("untitledChat")}
              </span>
              {twoLine && (
                <span className="text-muted-foreground block truncate text-xs">
                  {[
                    chat.owner?.name,
                    (chat.agents ?? []).map((agent) => agent.name).join(", "),
                    chat.working
                      ? t("isWorking", { name: chat.working.name })
                      : timeAgo(chat.updated_at ?? chat.created_at, tTime, locale),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              )}
            </span>
          </Link>
        ),
      },
      {
        key: "owner",
        header: t("columnStartedBy"),
        hideBelow: "md",
        className: FIT,
        sortable: true,
        sortValue: (chat) => chat.owner?.name.toLowerCase() ?? null,
        cell: (chat) =>
          chat.owner ? (
            <span className="text-muted-foreground flex items-center gap-1.5 text-xs">
              <PersonFace person={chat.owner} className="h-5 w-5 shrink-0 text-[8px]" />
              <span className="truncate">{chat.owner.name}</span>
            </span>
          ) : null,
      },
      {
        key: "agents",
        header: t("columnAgents"),
        hideBelow: "lg",
        className: FIT,
        cell: (chat) =>
          (chat.agents ?? []).length > 0 || chat.coding_agents?.length ? (
            <ConversationAgents agents={chat.agents ?? []} codingAgents={chat.coding_agents} />
          ) : null,
      },
      {
        key: "activity",
        header: t("columnActivity"),
        className: FIT,
        sortable: true,
        sortValue: (chat) => new Date(chat.updated_at ?? chat.created_at).getTime(),
        cell: (chat) =>
          chat.working ? (
            // Who is at work in it, before how long: in a shared project the
            // question is whether somebody is already on it.
            <span className="flex items-center gap-1.5 text-xs">
              <PersonFace person={chat.working} className="h-4 w-4 shrink-0 text-[7px]" />
              <span className="text-foreground">{t("isWorking", { name: chat.working.name })}</span>
              {chat.running_since && (
                <span className="text-muted-foreground">
                  · <RunningFor since={chat.running_since} />
                </span>
              )}
            </span>
          ) : (
            <span className="text-muted-foreground text-xs">
              {timeAgo(chat.updated_at ?? chat.created_at, tTime, locale)}
            </span>
          ),
      },
      {
        key: "people",
        header: t("columnPeople"),
        hideBelow: "sm",
        className: FIT,
        cell: (chat) => <SeenBy readers={chat.seen_by} here={chat.here} />,
      },
    ];
    // The two-line rows carry who, which agents and when under the title.
    return twoLine
      ? all.filter((column) => !["owner", "agents", "activity"].includes(String(column.key)))
      : all;
  }, [t, tChat, tTime, locale, twoLine]);
}

/** Faces shown before the rest of the people fold into a count. */
const FACES = 3;

/**
 * Who is in the chat now and who has had it open: the people here first, each
 * with a live dot, then the latest readers as overlapping faces, the rest as a
 * count, and every name in the tooltip - the way a shared document says who has
 * it open and who has looked at it.
 */
function SeenBy({ readers, here }: { readers: ProjectChat["seen_by"]; here: ProjectChat["here"] }) {
  const t = useTranslations("projects");
  const present = new Set(here.map((person) => person.user_id));
  const people = [...here, ...readers.filter((reader) => !present.has(reader.user_id))];
  if (people.length === 0) return null;
  const label = [
    here.length > 0 && t("hereNow", { names: here.map((person) => person.name).join(", ") }),
    readers.length > 0 && t("seenBy", { names: readers.map((reader) => reader.name).join(", ") }),
  ]
    .filter(Boolean)
    .join("\n");
  const shown = people.slice(0, FACES);
  const more = people.length - shown.length;
  return (
    <span className="inline-flex shrink-0 items-center" title={label} aria-label={label} role="img">
      {shown.map((person, index) => (
        // The first face on top, so the live dot at its corner is not under the next.
        <span
          key={person.user_id}
          className={cn("relative", index > 0 && "-ml-1.5")}
          style={{ zIndex: shown.length - index }}
        >
          <PersonFace person={person} className="ring-card h-5 w-5 text-[8px] ring-2" />
          {present.has(person.user_id) && (
            <span className="bg-success ring-card absolute -right-px -bottom-px h-2 w-2 rounded-full ring-2" />
          )}
        </span>
      ))}
      {more > 0 && (
        <span className="bg-muted text-muted-foreground ring-card -ml-1.5 grid h-5 min-w-5 place-items-center rounded-full px-1 text-[9px] font-medium ring-2">
          {t("moreReaders", { count: more })}
        </span>
      )}
    </span>
  );
}
