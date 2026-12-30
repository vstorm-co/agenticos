"use client";

import Link from "next/link";
import { MessageCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { MessagePerson } from "@/components/people/message-person";
import { displayName } from "@/components/orgs/member-identity";
import { Button, EntityAvatar } from "@/components/ui";
import { heldRoleKey } from "@/lib/assignable-roles";
import { useAgents, usePermissions } from "@/hooks";
import { useGroupMembers } from "@/hooks/use-groups";
import { useMembers } from "@/hooks/use-members";
import { useRoleLabel } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import { useAuthStore } from "@/stores";
import type { Group } from "@/types/groups";
import { Perm } from "@/types/permissions";
import { ARRANGED_GRID_CLASS } from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import { AgentFace } from "./agent-face";
import { CardRows } from "./primitives/card-rows";
import { Tile } from "./primitives/status-list";
import { StartCard } from "./start-card";
import { TipCard } from "./tip-card";
import { WidgetFrame } from "./widget-frame";
import { WidgetOutline } from "./widget-outline";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "./widget-states";
import { WIDGET_COMPONENTS } from "./widgets";

const SHOWN = 3;

/** My page before my first chat: what to do first, today, and agents to try. */
export function MeStart({ period }: { period: Period }) {
  const t = useTranslations("dashboard");
  const MyDay = WIDGET_COMPONENTS["my-day"];
  const Conversations = WIDGET_COMPONENTS.conversations;
  return (
    <div className={ARRANGED_GRID_CLASS}>
      <StartCard className="lg:col-span-8" />
      <div className="lg:col-span-4">
        <MyDay title={t("widgets.my-day.title")} period={period} seeAll={ROUTES.TABLES} />
      </div>
      <div className="lg:col-span-4">
        <Conversations
          title={t("widgets.conversations.title")}
          period={period}
          seeAll={ROUTES.CHAT}
        />
      </div>
      <div className="lg:col-span-4">
        <AgentsToTry />
      </div>
      <TipCard className="lg:col-span-4" />
    </div>
  );
}

function AgentsToTry() {
  const t = useTranslations("dashboard.start");
  const { agents, isLoading, error, refetch } = useAgents();
  return (
    <WidgetFrame title={t("agentsToTry")} seeAll={ROUTES.AGENTS} seeAllLabel={t("allAgents")}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : agents.length === 0 ? (
        <WidgetEmpty widget="agents" />
      ) : (
        <ul className="grid flex-1 grid-cols-3 content-center gap-1.5">
          {agents.slice(0, SHOWN).map((agent) => (
            <li key={agent.id} className="min-w-0">
              <Link
                href={`${ROUTES.CHAT}?with=${agent.id}`}
                title={agent.name}
                className="hover:bg-foreground/[0.04] focus-visible:ring-ring flex flex-col items-center gap-2 rounded-xl px-1 py-2 outline-none focus-visible:ring-2"
              >
                <AgentFace agentId={agent.id} className="size-12" />
                <span className="w-full truncate text-center text-xs font-medium">
                  {agent.name}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </WidgetFrame>
  );
}

/** One wide card in place of a page of zeros: what will be here, and how it starts. */
function Hero({ title, body, children }: { title: string; body: string; children: ReactNode }) {
  return (
    <section
      aria-label={title}
      data-ui-card
      className="bg-card flex flex-col rounded-2xl border p-5 lg:col-span-12"
    >
      <WidgetOutline
        shape="bars"
        className="animate-in fade-in h-40 flex-none [mask-image:linear-gradient(black,transparent)] duration-500 motion-reduce:animate-none"
      />
      <div className="flex flex-col items-center gap-2 px-4 py-6 text-center">
        <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
        <p className="text-muted-foreground text-sm">{body}</p>
        <div className="mt-3 flex flex-wrap justify-center gap-2">{children}</div>
      </div>
    </section>
  );
}

/** The organization before anybody ran an agent. */
export function OrgStart({ orgId }: { orgId: string }) {
  const t = useTranslations("dashboard.nothingYet");
  const tCard = useTranslations("dashboard.widgets");
  const { can } = usePermissions();
  const invites = can(Perm.membersManage);
  return (
    <div className={ARRANGED_GRID_CLASS}>
      <Hero title={t("org.title")} body={t("org.body")}>
        {can(Perm.agentsRun) ? (
          <Button asChild>
            <Link href={ROUTES.CHAT}>{t("newChat")}</Link>
          </Button>
        ) : null}
        {invites ? (
          <Button asChild variant="secondary">
            <Link href={ROUTES.ORG_MEMBERS(orgId)}>{tCard("top-people.empty.action")}</Link>
          </Button>
        ) : null}
      </Hero>
      <div className="lg:col-span-4">
        <FirstAgents />
      </div>
      <div className="lg:col-span-4">
        <FirstPeople orgId={orgId} />
      </div>
      <div className="lg:col-span-4">
        <WidgetFrame title={tCard("channels.title")}>
          <CardRows
            next="channels"
            fill={2}
            rows={[
              {
                id: "web",
                mark: (
                  <Tile>
                    <MessageCircle aria-hidden />
                  </Tile>
                ),
                title: t("webChat"),
                sub: t("ready"),
                href: ROUTES.CHAT,
              },
            ]}
          />
        </WidgetFrame>
      </div>
    </div>
  );
}

function FirstAgents() {
  const t = useTranslations("dashboard.nothingYet");
  const tCard = useTranslations("dashboard.widgets");
  const { can } = usePermissions();
  const { agents, isLoading, error, refetch } = useAgents();
  return (
    <WidgetFrame
      title={tCard("agents.title")}
      seeAll={ROUTES.AGENTS}
      seeAllLabel={tCard("agents.all")}
    >
      {isLoading ? (
        <WidgetSkeleton rows={2} />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : (
        <CardRows
          next="agents"
          fill={Math.min(agents.length, SHOWN) + 1}
          rows={agents.slice(0, SHOWN).map((agent) => ({
            id: agent.id,
            mark: <AgentFace agentId={agent.id} className="size-8" />,
            title: agent.name,
            sub: t("ready"),
            end: can(Perm.agentsRun) ? (
              <Button asChild size="sm" variant="secondary">
                <Link
                  href={`${ROUTES.CHAT}?with=${agent.id}`}
                  aria-label={t("chatWith", { name: agent.name })}
                >
                  {t("chat")}
                </Link>
              </Button>
            ) : null,
          }))}
        />
      )}
    </WidgetFrame>
  );
}

function FirstPeople({ orgId }: { orgId: string }) {
  const tCard = useTranslations("dashboard.widgets");
  const roleLabel = useRoleLabel();
  const { members, isLoading, error, refetch } = useMembers(orgId);
  return (
    <WidgetFrame
      title={tCard("top-people.title")}
      seeAll={ROUTES.ORG_MEMBERS(orgId)}
      seeAllLabel={tCard("top-people.all")}
    >
      {isLoading ? (
        <WidgetSkeleton rows={2} />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : (
        <CardRows
          next="top-people"
          fill={Math.min(members.length, SHOWN) + 1}
          rows={members.slice(0, SHOWN).map((member) => ({
            id: member.user_id,
            mark: <PersonFace userId={member.user_id} name={displayName(member)} />,
            title: displayName(member),
            sub: <span className="capitalize">{roleLabel(heldRoleKey(member))}</span>,
          }))}
        />
      )}
    </WidgetFrame>
  );
}

function PersonFace({ userId, name }: { userId: string; name: string }) {
  return (
    <EntityAvatar
      seed={userId}
      name={name}
      imageSrc={`/api/users/avatar/${userId}`}
      hasImage
      className="size-8 text-xs"
      ariaHidden
    />
  );
}

/** A group none of whose members has run an agent. */
export function GroupStart({ orgId, group }: { orgId: string; group: Group }) {
  const t = useTranslations("dashboard.nothingYet");
  const tCard = useTranslations("dashboard.widgets");
  const me = useAuthStore((state) => state.user?.id);
  const { can } = usePermissions();
  const { members, isLoading, error, refetch } = useGroupMembers(orgId, group.id);
  const href = ROUTES.GROUP_DETAIL(group.id);
  const manages = can(Perm.membersManage);
  return (
    <div className={ARRANGED_GRID_CLASS}>
      <Hero title={t("group.title")} body={t("group.body")}>
        <Button asChild>
          <Link href={href}>{t(manages ? "group.share" : "group.open")}</Link>
        </Button>
      </Hero>
      <div className="lg:col-span-4">
        <WidgetFrame
          title={tCard("top-people.title")}
          seeAll={href}
          seeAllLabel={tCard("top-people.all")}
        >
          {isLoading ? (
            <WidgetSkeleton />
          ) : error ? (
            <WidgetErrorBody onRetry={() => void refetch()} />
          ) : (
            <CardRows
              rows={members.slice(0, 4).map((member) => ({
                id: member.user_id,
                mark: <PersonFace userId={member.user_id} name={displayName(member)} />,
                title: displayName(member),
                sub: t("group.noRuns"),
                end: member.user_id === me ? null : <MessagePerson userId={member.user_id} inRow />,
              }))}
            />
          )}
        </WidgetFrame>
      </div>
      <div className="lg:col-span-4">
        <Outline
          title={tCard("agents.title")}
          text={t("group.noAgents")}
          shape="rank"
          action={manages ? { href, label: t("group.share") } : null}
        />
      </div>
      <div className="lg:col-span-4">
        <Outline
          title={tCard("spend.title")}
          text={tCard("spend.empty.title")}
          shape="rank"
          action={manages ? { href, label: tCard("spend.empty.action") } : null}
        />
      </div>
    </div>
  );
}

function Outline({
  title,
  text,
  shape,
  action,
}: {
  title: string;
  text: string;
  shape: "rank" | "list";
  action: { href: string; label: string } | null;
}) {
  return (
    <WidgetFrame title={title}>
      <WidgetOutline shape={shape} rows={3} className="flex-1" />
      <div className="flex flex-col items-center gap-3 pt-3 text-center">
        <p className="text-sm">{text}</p>
        {action ? (
          <Button asChild size="sm" variant="secondary">
            <Link href={action.href}>{action.label}</Link>
          </Button>
        ) : null}
      </div>
    </WidgetFrame>
  );
}
