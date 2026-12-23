"use client";

import Link from "next/link";
import { ChevronRight, Clock3, Folder } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { MessagePerson } from "@/components/people/message-person";
import { PersonFace } from "@/components/chat/person-face";
import { PresenceDot } from "@/components/presence/presence-dot";
import { usePresenceLabel } from "@/components/presence/use-presence-label";
import { LoadingState } from "@/components/states/loading-state";
import { Badge } from "@/components/ui";
import { usePersonCard } from "@/hooks/use-person-card";
import { usePresence } from "@/hooks/use-presence";
import { ROUTES } from "@/lib/constants";
import type { PersonCard as Card } from "@/lib/people-api";
import type { PersonPresence } from "@/lib/presence-api";

/** The time now where they are, or null for a zone the browser does not know. */
function timeIn(zone: string, locale: string): string | null {
  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone: zone,
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date());
  } catch {
    return null;
  }
}

/** Who a member is, whether they can be reached, and the projects both people can open. */
export function PersonCard({ userId }: { userId: string }) {
  const t = useTranslations("personCard");
  const card = usePersonCard(userId, true);
  const presence = usePresence(userId);
  const status = usePresenceLabel(presence);
  if (card.isError) return <p className="text-muted-foreground text-sm">{t("failed")}</p>;
  if (!card.data) return <LoadingState variant="pending" />;
  return <CardBody person={card.data} presence={presence} status={status} />;
}

function CardBody({
  person,
  presence,
  status,
}: {
  person: Card;
  presence: PersonPresence | null;
  status: string | null;
}) {
  const t = useTranslations("personCard");
  const locale = useLocale();
  const localTime = person.time_zone ? timeIn(person.time_zone, locale) : null;
  const more = person.shared_projects_total - person.shared_projects.length;
  return (
    <div className="space-y-3 px-1 pt-1 text-sm">
      <div className="flex min-w-0 items-center gap-3">
        {/* The dot is the state at a glance; the line under the name says it in words. */}
        <span className="relative inline-flex shrink-0">
          <PersonFace person={person} className="h-10 w-10 text-sm" />
          <PresenceDot presence={presence} surface="popover" className="size-2.5" />
        </span>
        <div className="min-w-0">
          <h3 className="text-base font-semibold tracking-tight wrap-anywhere">{person.name}</h3>
          {status && (
            <p className="text-muted-foreground mt-0.5 text-[13px] leading-5 wrap-anywhere">
              {status}
            </p>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge variant="outline" className={person.custom_role_name ? "max-w-full" : "capitalize"}>
          <span className="truncate" title={person.custom_role_name ?? person.role}>
            {person.custom_role_name ?? person.role}
          </span>
        </Badge>
        {person.job_title && (
          <span className="text-muted-foreground text-[13px] wrap-anywhere">
            {person.job_title}
          </span>
        )}
      </div>
      {localTime && (
        <p className="text-muted-foreground flex items-center gap-2 text-[13px] tabular-nums">
          <Clock3 className="size-3.5 shrink-0" aria-hidden />
          {t("localTime", { time: localTime })}
        </p>
      )}
      <MessagePerson userId={person.user_id} />
      <div className="border-border space-y-1.5 border-t pt-3">
        <p className="text-muted-foreground text-xs font-medium">{t("sharedProjects")}</p>
        {person.shared_projects.length === 0 ? (
          <p className="text-muted-foreground">{t("noSharedProjects")}</p>
        ) : (
          <ul className="space-y-0.5">
            {person.shared_projects.map((project) => (
              <li key={project.id}>
                <Link
                  href={ROUTES.PROJECT_DETAIL(project.id)}
                  className="hover:bg-control focus-visible:ring-ring touch:min-h-11 -mx-1.5 flex min-h-9 items-center gap-2 rounded-lg px-1.5 py-1.5 focus-visible:ring-2 focus-visible:outline-none"
                >
                  <Folder className="text-muted-foreground size-4 shrink-0" aria-hidden />
                  <span className="min-w-0 flex-1 wrap-anywhere">{project.name}</span>
                  <ChevronRight className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
                </Link>
              </li>
            ))}
            {more > 0 && (
              <li className="text-muted-foreground">{t("moreProjects", { count: more })}</li>
            )}
          </ul>
        )}
      </div>
    </div>
  );
}
