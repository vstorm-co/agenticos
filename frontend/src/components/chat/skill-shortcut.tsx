"use client";

import { BookmarkPlus } from "lucide-react";
import { useTranslations } from "next-intl";

import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { usePermissions } from "@/hooks/use-permissions";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";

import { TURN_ACTION } from "./turn-action";

/** How much of the answer AgenticOS is handed when there is no conversation to read. */
const ANSWER_CHARS = 2000;

interface SkillShortcutProps {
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
 * Under the answer, because the answer is what shows how. The new chat cannot see
 * this one, so it is handed the conversation's id and reads all of it - the
 * steps and tool calls that made the answer, not only its last words - with
 * `read_conversation`; a turn not yet saved hands it the answer instead. The ask is
 * written into the new chat's message box, not sent: the person reads it and sends
 * it, since sending starts a run on the organization's budget.
 */
export function SkillShortcut({ request, answer, conversationId }: SkillShortcutProps) {
  const t = useTranslations("chat.extras");
  const { can } = usePermissions();
  const ask = useAskAgenticOS();
  if (!can(Perm.agentsRun) || !can(Perm.skillsEdit)) return null;

  const question = conversationId
    ? t("makeSkillFromConversation", { request, conversation: conversationId })
    : t("makeSkillAsk", { request, answer: answer.slice(0, ANSWER_CHARS) });
  return (
    <button
      type="button"
      onClick={() => ask(question)}
      title={t("makeSkill")}
      aria-label={t("makeSkill")}
      className={cn(TURN_ACTION, "sm:opacity-0 sm:group-hover:opacity-100")}
    >
      <BookmarkPlus />
    </button>
  );
}
