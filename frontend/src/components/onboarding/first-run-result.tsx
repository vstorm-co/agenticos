"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowRight, CheckCircle2, Mail, UserPlus } from "lucide-react";

import { CustomIconsProvider } from "@/components/icons/custom-icons";
import { CurrencyProvider } from "@/components/providers/currency-provider";
import { ChatContainer, type ChatPrompt } from "@/components/chat/chat-container";
import { Button, Spinner } from "@/components/ui";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { ROUTES } from "@/lib/constants";
import { ChatScope } from "@/stores/chat-scope";
import { useChatStore, useConversationStore } from "@/stores";
import type { ChatMessage } from "@/types/chat";
import { Perm } from "@/types/permissions";

import styles from "./first-run.module.css";

/** A task on its way to the agent that answers it. */
export interface SentTask {
  agentId: string;
  closedSignup: boolean;
  prompt: ChatPrompt;
}

/**
 * Step 4: the console's own chat, answering for real. Its files, sources and
 * approvals work here as they will tomorrow, so nothing shown is a sample.
 */
export function FirstResult({ task, organizationId }: { task: SentTask; organizationId: string }) {
  return (
    <CustomIconsProvider>
      <CurrencyProvider>
        <ChatScope agentId={task.agentId}>
          <div className={styles.result}>
            <ChatContainer
              prompt={task.prompt}
              agentFixed
              emptyState={() => <Spinner className="mx-auto" />}
              aboveComposer={
                <WhatNext organizationId={organizationId} closedSignup={task.closedSignup} />
              }
            />
          </div>
        </ChatScope>
      </CurrencyProvider>
    </CustomIconsProvider>
  );
}

/** The agent has answered: the last message is its own, whole, and did not fail. */
export function hasAnswered(messages: readonly ChatMessage[]): boolean {
  const last = messages.at(-1);
  return (
    last?.role === "assistant" &&
    last.isStreaming !== true &&
    last.runFailed !== true &&
    last.runWaitingFor === undefined &&
    last.content.trim() !== ""
  );
}

function WhatNext({
  organizationId,
  closedSignup,
}: {
  organizationId: string;
  closedSignup: boolean;
}) {
  const t = useTranslations("start.first.result");
  const answered = useChatStore((state) => hasAnswered(state.messages));
  const conversationId = useConversationStore((state) => state.currentConversationId);
  const { activeOrg } = useOrganizations();
  const { can } = usePermissions();
  if (!answered) return null;
  const invites = activeOrg?.is_personal === false && can(Perm.membersManage);
  return (
    <section aria-label={t("works")} className={styles.next}>
      <p className={styles.connected} role="status">
        <CheckCircle2 aria-hidden />
        {t("works")}
      </p>
      <div className={styles.nextActions}>
        <Button asChild size="sm">
          <Link href={conversationId ? `/chat?id=${conversationId}` : "/chat"}>
            {t("open")}
            <ArrowRight className="size-4" aria-hidden />
          </Link>
        </Button>
        {invites && (
          <Button asChild size="sm" variant="outline">
            <Link href={ROUTES.ORG_MEMBERS(organizationId)}>
              <UserPlus className="size-4" aria-hidden />
              {t("invite")}
            </Link>
          </Button>
        )}
        <Button asChild size="sm" variant="outline">
          <Link href={ROUTES.SETTINGS_MCP}>
            <Mail className="size-4" aria-hidden />
            {t("mail")}
          </Link>
        </Button>
      </div>
      <p className={styles.nextNote}>
        {t("rest")}
        {closedSignup && ` ${t("invitationOnly")}`}
      </p>
    </section>
  );
}
