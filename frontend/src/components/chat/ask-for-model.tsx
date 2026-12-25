"use client";

import { useEffect, useEffectEvent, useId, useRef, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Check, Pencil, Send } from "lucide-react";
import { useTranslations } from "next-intl";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { displayName } from "@/components/orgs/member-identity";
import { usePresenceLabel } from "@/components/presence/use-presence-label";
import { Badge, Button, Textarea } from "@/components/ui";
import { useAgents } from "@/hooks";
import { useMembers } from "@/hooks/use-members";
import { useTenantId } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { reachableFirst, usePeoplePresence } from "@/hooks/use-presence";
import { useStart } from "@/hooks/use-start";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { openDirectRoom } from "@/lib/room-activity-api";
import { roomHref } from "@/lib/room-links";
import { useAuthStore } from "@/stores";
import type { OrganizationMember } from "@/types/organization";
import { Perm } from "@/types/permissions";

import { PersonFace } from "./person-face";
import { ResultCard, ResultFooter, ResultHeader } from "./result-cards/result-card";
import type { WaitingCommand } from "./waiting-command";

/** How often to look whether an administrator connected the model meanwhile. */
const LOOK_AGAIN_MS = 15_000;
/** Whom to offer: enough to find somebody at their desk without reading everybody's presence. */
const MOST_ADMINS = 6;
/** How much of the command goes into the prepared request. */
const QUOTED = 200;

/**
 * For somebody who may not connect a model: whom to ask, with the request
 * written already. It goes as a direct message in their own name, and their
 * command starts by itself when the administrator is done.
 */
export function AskForModel({ agentId, command }: { agentId: string; command: WaitingCommand }) {
  const t = useTranslations("chat.modelSetup");
  const { agents, refetch } = useAgents({ includeArchived: true });
  const agent = agents.find((entry) => entry.id === agentId);
  const answers = agent !== undefined && agent.setup_required !== true;
  const waits = command.messageId !== null;
  // A model that was there before this card opened waits for a word from the reader;
  // one that arrives while they look on is the thing they were waiting for.
  const seenWithout = useRef(false);
  const arrived = useEffectEvent(() => command.start(""));
  useEffect(() => {
    if (agent === undefined || !waits) return;
    if (!answers) seenWithout.current = true;
    else if (seenWithout.current) arrived();
  }, [agent, answers, waits]);
  const look = useEffectEvent(() => {
    if (!document.hidden) void refetch();
  });
  useEffect(() => {
    if (answers) return;
    const timer = window.setInterval(() => look(), LOOK_AGAIN_MS);
    return () => window.clearInterval(timer);
  }, [answers]);

  if (answers)
    return waits ? (
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <p className="flex items-center gap-2 text-sm font-medium">
          <Check className="text-success-ink size-4 shrink-0" aria-hidden />
          {t("connected")}
        </p>
        <Button type="button" size="sm" onClick={() => command.start("")}>
          {t("begin")}
        </Button>
      </div>
    ) : null;
  return (
    <div className="mt-3">
      <Administrator command={command} agentName={agent?.name ?? ""} />
    </div>
  );
}

function Administrator({ command, agentName }: { command: WaitingCommand; agentName: string }) {
  const { can } = usePermissions();
  const orgId = useTenantId();
  const me = useAuthStore((state) => state.user?.id);
  const asks = can(Perm.membersView) && can(Perm.roomsCreate);
  const { members, isLoading } = useMembers(asks && orgId ? orgId : "");
  const admins = members
    .filter(
      (member) => member.user_id !== me && (member.role === "owner" || member.role === "admin"),
    )
    .slice(0, MOST_ADMINS);
  const presence = usePeoplePresence(admins.map((member) => member.user_id));
  const [skipped, setSkipped] = useState(0);
  const order = reachableFirst(admins, (member) => member.user_id, presence);
  // Whoever was shown stays, or a status that changes would swap the person mid-sentence.
  const [first, setFirst] = useState<string | null>(null);
  const start = Math.max(
    0,
    order.findIndex((member) => member.user_id === first),
  );
  const admin = order[(start + skipped) % Math.max(1, order.length)];
  if (asks && isLoading) return null;
  if (!admin) return <Contact />;
  if (first === null && presence.size === admins.length) setFirst(admin.user_id);
  return (
    <Request
      key={admin.user_id}
      admin={admin}
      available={presence.get(admin.user_id) ?? null}
      agentName={agentName}
      command={command}
      onSomebodyElse={order.length > 1 ? () => setSkipped((count) => count + 1) : undefined}
    />
  );
}

function Request({
  admin,
  available,
  agentName,
  command,
  onSomebodyElse,
}: {
  admin: OrganizationMember;
  available: Parameters<typeof usePresenceLabel>[0];
  agentName: string;
  command: WaitingCommand;
  onSomebodyElse?: () => void;
}) {
  const t = useTranslations("chat.modelSetup");
  const errors = useTranslations("errors");
  const client = useQueryClient();
  const id = useId();
  const status = usePresenceLabel(available);
  const name = displayName(admin);
  const said = command.text.trim().replace(/\s+/g, " ").replace(/\.$/, "");
  const quoted = said.length > QUOTED ? `${said.slice(0, QUOTED).trimEnd()}…` : said;
  const prepared = quoted
    ? t("request", {
        name: admin.full_name?.trim().split(/\s+/)[0] || name,
        agent: agentName,
        command: quoted,
      })
    : t("requestPlain", {
        name: admin.full_name?.trim().split(/\s+/)[0] || name,
        agent: agentName,
      });
  const [text, setText] = useState<string | null>(null);
  const message = text ?? prepared;
  const send = useMutation({
    mutationFn: () =>
      openDirectRoom(admin.user_id, {
        text: message.trim(),
        // Pressed again after a lost answer, it is still the one request.
        id: `model-request:${command.messageId ?? "chat"}:${admin.user_id}`.slice(0, 128),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.rooms.all() }),
  });
  const person = {
    user_id: admin.user_id,
    name,
    has_avatar: admin.avatar_url !== null,
    avatar_color: admin.avatar_color,
  };
  return (
    <ResultCard label={t("askName", { name })} className="max-w-xl">
      <ResultHeader
        mark={<PersonFace person={person} className="size-10 rounded-full" />}
        title={name}
        subtitle={t(admin.role === "owner" ? "owner" : "admin")}
        action={
          status && (
            <Badge variant={available?.state === "available" ? "success" : "secondary"}>
              {status}
            </Badge>
          )
        }
      />
      <div className="px-4 pb-4">
        {text === null || send.isSuccess ? (
          <p className="bg-muted/60 rounded-xl px-3.5 py-3 text-sm leading-relaxed wrap-anywhere whitespace-pre-line">
            {message}
          </p>
        ) : (
          <Textarea
            id={`${id}-text`}
            aria-label={t("edit")}
            value={text}
            rows={4}
            autoFocus
            onChange={(event) => setText(event.target.value)}
          />
        )}
        {send.isError && (
          <p role="alert" className="text-destructive mt-2 text-[13px]">
            {getErrorMessage(send.error, errors)}
          </p>
        )}
      </div>
      <ResultFooter>
        {send.isSuccess ? (
          <>
            <p role="status" className="flex items-center gap-2 text-sm font-medium">
              <Check className="text-success-ink size-4 shrink-0" aria-hidden />
              {t("sent")}
            </p>
            <Button asChild size="sm" variant="ghost">
              <Link href={roomHref(send.data.id)}>{t("openChat")}</Link>
            </Button>
          </>
        ) : (
          <>
            <Button
              type="button"
              size="sm"
              loading={send.isPending}
              disabled={message.trim() === ""}
              onClick={() => send.mutate()}
            >
              <Send aria-hidden />
              {t("send")}
            </Button>
            {text === null && (
              <Button
                type="button"
                size="sm"
                variant="secondary"
                disabled={send.isPending}
                onClick={() => setText(prepared)}
              >
                <Pencil aria-hidden />
                {t("edit")}
              </Button>
            )}
            {onSomebodyElse && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={send.isPending}
                onClick={onSomebodyElse}
              >
                {t("somebodyElse")}
              </Button>
            )}
          </>
        )}
        {command.messageId !== null && (
          <p className="text-muted-foreground ml-auto text-[13px]">{t("startsWhenReady")}</p>
        )}
      </ResultFooter>
    </ResultCard>
  );
}

/** Nobody to write to from here: a role without direct messages, or no other administrator. */
function Contact() {
  const t = useTranslations("chat.modelSetup");
  const { data } = useStart();
  return (
    <div className="bg-card max-w-lg rounded-2xl border px-4 py-3.5 text-sm">
      <p>{t("ownerHint")}</p>
      {data?.support_email && (
        <a
          href={`mailto:${data.support_email}?subject=${encodeURIComponent(
            t("contactSubject", { organization: data.organization_name }),
          )}`}
          className="focus-visible:ring-ring mt-2 inline-flex min-h-8 items-center gap-1.5 rounded-sm font-medium underline underline-offset-4 outline-none focus-visible:ring-2"
        >
          {t("contact")}
          <ArrowUpRight className="size-3.5" aria-hidden />
        </a>
      )}
    </div>
  );
}
