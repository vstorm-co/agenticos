"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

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
    <div className="space-y-3 text-sm">
      <div className="flex min-w-0 items-center gap-3">
        {/* The dot is the state at a glance; the line under the name says it in words. */}
        <span className="relative inline-flex shrink-0">
          <PersonFace person={person} className="h-10 w-10 text-sm" />
          <PresenceDot presence={presence} surface="popover" className="size-2.5" />
        </span>
        <div className="min-w-0">
          <h3 className="truncate font-medium">{person.name}</h3>
          {status && <p className="text-muted-foreground truncate text-xs">{status}</p>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge variant="outline" className={person.custom_role_name ? "max-w-full" : "capitalize"}>
          <span className="truncate">{person.custom_role_name ?? person.role}</span>
        </Badge>
        {person.job_title && <span className="truncate">{person.job_title}</span>}
      </div>
      {localTime && <p className="text-muted-foreground">{t("localTime", { time: localTime })}</p>}
      <div className="space-y-1">
        <p className="text-muted-foreground text-xs font-medium">{t("sharedProjects")}</p>
        {person.shared_projects.length === 0 ? (
          <p className="text-muted-foreground">{t("noSharedProjects")}</p>
        ) : (
          <ul className="space-y-0.5">
            {person.shared_projects.map((project) => (
              <li key={project.id} className="truncate">
                <Link href={ROUTES.PROJECT_DETAIL(project.id)} className="hover:underline">
                  {project.name}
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
