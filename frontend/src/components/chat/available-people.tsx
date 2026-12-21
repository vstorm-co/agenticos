"use client";

import { ChevronDown, RefreshCw } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { PersonCardTrigger } from "@/components/people/person-card-trigger";
import { PresenceDot } from "@/components/presence/presence-dot";
import { useMembers } from "@/hooks/use-members";
import { usePermissions } from "@/hooks/use-permissions";
import { usePeoplePresenceRead } from "@/hooks/use-presence";
import { cn } from "@/lib/utils";
import { useAuthStore, useChatBandsStore, useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";
import { PersonFace } from "./person-face";

const BAND = "presence:people";

export function AvailablePeople({ pinned = true }: { pinned?: boolean }) {
  const orgId = useOrgStore((state) => state.activeOrgId);
  const me = useAuthStore((state) => state.user?.id);
  const { can } = usePermissions();
  if (!orgId || !me || !can(Perm.membersView)) return null;
  return <AvailableList key={orgId} orgId={orgId} me={me} pinned={pinned} />;
}

function AvailableList({ orgId, me, pinned }: { orgId: string; me: string; pinned: boolean }) {
  const t = useTranslations("dashboard.widgets.reachable");
  const common = useTranslations("common");
  const locale = useLocale();
  const folded = useChatBandsStore((state) => state.folded.includes(BAND));
  const toggle = useChatBandsStore((state) => state.toggle);
  const { members, isLoading, error, refetch } = useMembers(orgId);
  const others = members.filter((member) => member.user_id !== me);
  const { presence, pending, failed, retry } = usePeoplePresenceRead(
    others.map((member) => member.user_id),
  );
  // A meeting or a manual status can outlive a connection. Only available
  // colleagues have both an open console and no overriding status.
  const available = others
    .filter((member) => presence.get(member.user_id)?.state === "available")
    .map((member) => ({
      user_id: member.user_id,
      name: member.full_name || member.email,
      has_avatar: member.avatar_url !== null,
      avatar_color: member.avatar_color,
    }))
    .sort((a, b) => a.name.localeCompare(b.name, locale));

  if (isLoading || pending || (!error && others.length === 0)) return null;
  const heading = t("states.available");
  return (
    <section
      aria-label={heading}
      className={pinned ? "border-border shrink-0 border-t px-3 py-2" : "pb-2"}
    >
      {error || failed ? (
        <button
          type="button"
          className="text-muted-foreground hover:bg-muted/60 flex min-h-9 w-full items-center gap-2 rounded-md px-2 text-xs"
          onClick={() => (error ? void refetch() : retry())}
        >
          <RefreshCw aria-hidden className="size-3.5" />
          {heading} · {common("retry")}
        </button>
      ) : (
        <>
          <h3>
            <button
              type="button"
              aria-expanded={!folded}
              onClick={() => toggle(BAND, folded)}
              className="text-muted-foreground hover:text-foreground hover:bg-muted/60 flex min-h-8 w-full items-center gap-1.5 rounded-md px-2 text-xs font-medium max-md:min-h-11"
            >
              {heading}
              <span className="text-muted-foreground/80 tabular-nums">{available.length}</span>
              <ChevronDown aria-hidden className={cn("ms-auto size-3.5", folded && "-rotate-90")} />
            </button>
          </h3>
          {!folded &&
            (available.length ? (
              <ul className="max-h-[min(11rem,25dvh)] scrollbar-thin overflow-y-auto overscroll-contain">
                {available.map((person) => (
                  <li key={person.user_id}>
                    <PersonCardTrigger
                      userId={person.user_id}
                      name={person.name}
                      className="hover:bg-muted/60 flex min-h-9 w-full items-center gap-2 rounded-md px-2 text-start text-sm focus-visible:ring-inset max-md:min-h-11"
                    >
                      <span className="relative shrink-0">
                        <PersonFace person={person} className="size-6 text-[9px]" />
                        <PresenceDot
                          presence={presence.get(person.user_id) ?? null}
                          surface="sidebar"
                        />
                      </span>
                      <span className="truncate">{person.name}</span>
                    </PersonCardTrigger>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground px-2 py-1 text-xs">{t("nobody")}</p>
            ))}
        </>
      )}
    </section>
  );
}
