"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { useAuthStore, useConversationStore, useOrgStore } from "@/stores";
import type { Mentionable, MentionShare } from "@/types/mention";
import { useMembers } from "./use-members";
import { reachableFirst, usePeoplePresence } from "./use-presence";

/** The server's answer for one person: can they open the chat, can the caller share it. */
export interface MentionAccess {
  user_id: string;
  can_open: boolean;
  can_share: boolean;
}

/** Somebody named who cannot open the chat, as the share question lists them. */
export interface UnreachedPerson {
  person: Mentionable;
  canShare: boolean;
}

/** What the author answered: share as this, send as written, or keep the message. */
export type MentionAnswer = { share: MentionShare } | "as-written" | "cancel";

/**
 * The teammates `@` offers (#3746), and the question asked before a message
 * naming them goes out.
 *
 * Whoever cannot open the chat is asked about first: the chat's owner can share
 * it with them as it is sent, View or Edit; anybody else's message names them
 * and they are not told. The answer comes back as the mentions to send, the
 * chosen share on each person it applies to, or null to keep the message unsent.
 */
export function usePeopleMentions(conversationId: string | null, enabled: boolean) {
  const tErrors = useTranslations("errors");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const userId = useAuthStore((state) => state.user?.id);
  const projectId = useConversationStore((state) => state.pendingProjectId);
  const { members, isLoading } = useMembers(enabled ? orgId : "");
  const [question, setQuestion] = useState<UnreachedPerson[] | null>(null);
  const settle = useRef<((answer: MentionAnswer) => void) | null>(null);

  const people = useMemo<Mentionable[]>(
    () =>
      (enabled ? members : [])
        .filter((member) => member.user_id !== userId)
        .map((member) => ({
          kind: "member",
          id: member.user_id,
          name: member.full_name || member.email,
          detail: member.full_name ? member.email : null,
          has_avatar: member.avatar_url !== null,
          avatar_color: member.avatar_color,
        })),
    [enabled, members, userId],
  );
  const presence = usePeoplePresence(useMemo(() => people.map((person) => person.id), [people]));
  const items = useMemo(
    () => reachableFirst(people, (person) => person.id, presence),
    [people, presence],
  );

  const confirm = useCallback(
    async (mentions: Mentionable[]): Promise<Mentionable[] | null> => {
      const people = mentions.filter((mention) => mention.kind === "member");
      let access: MentionAccess[];
      try {
        const answer = await apiClient.post<{ items: MentionAccess[] }>(
          "/conversations/mention-access",
          {
            conversation_id: conversationId,
            project_id: conversationId === null ? projectId : null,
            user_ids: people.map((person) => person.id),
          },
        );
        access = answer.items;
      } catch (error) {
        toast.error(getErrorMessage(error, tErrors));
        return null;
      }
      const shut = people.flatMap((person) => {
        const known = access.find((item) => item.user_id === person.id);
        return known === undefined || known.can_open ? [] : [{ person, canShare: known.can_share }];
      });
      if (shut.length === 0) return mentions;
      const answer = await new Promise<MentionAnswer>((resolve) => {
        settle.current = resolve;
        setQuestion(shut);
      });
      settle.current = null;
      setQuestion(null);
      if (answer === "cancel") return null;
      if (answer === "as-written") return mentions;
      const shared = new Set(shut.filter((one) => one.canShare).map((one) => one.person.id));
      return mentions.map((mention) =>
        mention.kind === "member" && shared.has(mention.id)
          ? { ...mention, share: answer.share }
          : mention,
      );
    },
    [conversationId, projectId, tErrors],
  );

  const answer = useCallback((reply: MentionAnswer) => settle.current?.(reply), []);

  return { items, isLoading: enabled && isLoading, confirm, question, answer };
}
