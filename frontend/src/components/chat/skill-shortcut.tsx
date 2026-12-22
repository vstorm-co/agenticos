"use client";

import { BookmarkPlus } from "lucide-react";
import { useTranslations } from "next-intl";

import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";

import type { MessageAction } from "./message-action";

/** How much of the answer AgenticOS is handed when there is no conversation to read. */
const ANSWER_CHARS = 2000;

interface SkillShortcutInput {
  /** What the person asked for in this turn. */
  request: string;
  /** What the agent answered with. */
  answer: string;
  /** The conversation the turn is in, which AgenticOS reads whole. */
  conversationId?: string;
}

/**
 * "Make a skill of this" (#2301): AgenticOS is asked, in a new chat, to write down
 * how a turn that worked was done, as a skill any agent can follow next time.
 * Offered on the answer, because the answer is what shows how. The new chat cannot
 * see this one, so it is handed the conversation's id and reads all of it - the
 * steps and tool calls that made the answer, not only its last words - with
 * `read_conversation`; a turn not yet saved hands it the answer instead. The ask is
 * written into the new chat's message box, not sent: the person reads it and sends
 * it, since sending starts a run on the organization's budget.
 *
 * `null` for somebody who may not run agents or write skills.
 */
export function useSkillShortcut(input: SkillShortcutInput | null): MessageAction | null {
  const t = useTranslations("chat.extras");
  const { can } = usePermissions();
  const ask = useAskAgenticOS();
  if (input === null || !can(Perm.agentsRun) || !can(Perm.skillsCreate)) return null;
  const { request, answer, conversationId } = input;
  const question = conversationId
    ? t("makeSkillFromConversation", { request, conversation: conversationId })
    : t("makeSkillAsk", { request, answer: answer.slice(0, ANSWER_CHARS) });
  return { id: "skill", label: t("makeSkill"), icon: BookmarkPlus, onSelect: () => ask(question) };
}
