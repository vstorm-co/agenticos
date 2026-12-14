"use client";

import { useState, type ReactNode } from "react";
import { Loader2, X } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  MemberIdentity,
  displayName,
  type IdentifiedMember,
} from "@/components/orgs/member-identity";
import { MemberPicker } from "@/components/orgs/member-picker";
import { Button, IconButton } from "@/components/ui";

interface AccessRow {
  id: string;
  person: IdentifiedMember;
  access: ReactNode;
  revokeLabel: string;
  revoke: () => void;
  revoking: boolean;
}

/** One picker and access list for member shares. Each resource owns its permission controls. */
export function PeopleAccess({
  candidates,
  scope,
  level,
  onAdd,
  isSharing,
  isLoading,
  busy,
  membersError,
  retryMembers,
  people,
  error,
  children,
}: {
  candidates: IdentifiedMember[];
  scope: string;
  level: ReactNode;
  onAdd: (userId: string) => Promise<boolean>;
  isSharing: boolean;
  isLoading: boolean;
  busy: boolean;
  membersError: boolean;
  retryMembers: () => void;
  people: AccessRow[];
  error: ReactNode;
  children?: ReactNode;
}) {
  const t = useTranslations("chat");
  const tc = useTranslations("common");
  const tSharing = useTranslations("sharing");
  const [picked, setPicked] = useState<string | null>(null);
  const chosen = candidates.find((member) => member.user_id === picked);
  const failed = Boolean(error);
  const handleShare = async (id: string) => {
    if (await onAdd(id)) setPicked(null);
  };
  return (
    <>
      <div className="space-y-2">
        <div className="grid grid-cols-2 items-center gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
          <div className="col-span-2 min-w-0 sm:col-span-1 [&>button]:min-h-10 [&>button]:w-full [&>button]:justify-start pointer-coarse:[&>button]:min-h-9">
            <MemberPicker
              members={candidates}
              selected={picked === null ? [] : [picked]}
              onToggle={(userId) => setPicked((current) => (current === userId ? null : userId))}
              label={() => (chosen ? displayName(chosen) : t("choosePerson"))}
              scope={scope}
              disabled={candidates.length === 0 || isSharing}
            />
          </div>
          {level}
          <Button
            // The narrowing *is* the guard: the button is disabled with
            // nobody picked, so a handler that re-checked would hold a
            // branch nothing can reach.
            onClick={chosen === undefined ? undefined : () => void handleShare(chosen.user_id)}
            disabled={isLoading || failed || isSharing || chosen === undefined}
            className="shrink-0"
          >
            {isSharing && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
            {tSharing("share")}
          </Button>
        </div>
        {/* Said, because the picker is the only way to name somebody: a
                members request that failed would otherwise leave it empty and
                disabled with no explanation and nothing to press. */}
        {membersError && (
          <p className="text-destructive flex flex-wrap items-center gap-2 text-xs">
            {t("membersCouldNotBeRead")}
            <Button variant="ghost" size="sm" onClick={retryMembers}>
              {tc("retry")}
            </Button>
          </p>
        )}
      </div>

      {error}
      {children}
      <section className="space-y-2">
        <h3 className="text-sm font-medium">{tSharing("peopleWithAccess")}</h3>
        {isLoading && people.length === 0 ? (
          <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
            <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
            {tc("loading")}
          </p>
        ) : failed && people.length === 0 ? null : people.length === 0 ? (
          <p className="text-muted-foreground text-sm">{tSharing("notSharedWithAnyone")}</p>
        ) : (
          <ul className="divide-border divide-y rounded-xl border">
            {people.map(({ id, person, access, revoke, revokeLabel, revoking }) => (
              <li key={id} className="flex items-center gap-3 px-3 py-2">
                <MemberIdentity member={person} className="min-w-0 flex-1" />
                {access}
                <IconButton
                  size="icon"
                  onClick={revoke}
                  disabled={busy}
                  className="text-muted-foreground hover:text-destructive touch-hit size-10 shrink-0"
                  aria-label={revokeLabel}
                >
                  {revoking ? <Loader2 className="animate-spin" /> : <X />}
                </IconButton>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
