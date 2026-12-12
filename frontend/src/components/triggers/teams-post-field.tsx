"use client";

import { useFormatter, useTranslations } from "next-intl";

import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import {
  FormField,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useTeamsConversations } from "@/hooks/use-channel-bots";

/** Sentinel for "post nowhere" - a Select item may not be empty. */
export const NO_TEAMS_POST = "__none__";

/**
 * Where a fire's answer is also posted, by the agent's own Teams bot (#1985, #3854):
 * a team channel the bot is in, or a group chat where the reader talks to it.
 *
 * Drawn only where there is somewhere to post - an agent with no Teams bot, or a
 * bot nobody has talked to yet, has nothing to offer, and an empty picker is a
 * question nobody can answer. A personal chat is never offered: it is somebody's
 * own. A group chat is private to its participants, so only the routine's creator
 * picks one; anybody else sees the creator's choice but not their own chats.
 */
export function TeamsPostField({
  value,
  onChange,
  agentId,
  isCreator,
  runsAsCreator,
}: {
  value: string;
  onChange: (value: string) => void;
  agentId: string | null;
  isCreator: boolean;
  runsAsCreator: boolean;
}) {
  const t = useTranslations("triggers");
  const format = useFormatter();
  const { data: listed = [] } = useTeamsConversations(agentId, agentId !== null);
  const conversations = listed.filter(
    (conversation) =>
      isCreator || conversation.conversation_type === "channel" || conversation.id === value,
  );
  const posting = value !== NO_TEAMS_POST;
  // A target the list no longer offers - another agent's bot, a chat the reader is
  // not in - stays shown, so that posting there can still be stopped.
  const unlisted = posting && !conversations.some((conversation) => conversation.id === value);
  if (conversations.length === 0 && !unlisted) return null;
  return (
    <FormField
      label={t("teamsPost")}
      htmlFor="trigger-teams-post"
      description={posting && runsAsCreator ? t("teamsPostRunsAsYou") : t("teamsPostHint")}
    >
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id="trigger-teams-post">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NO_TEAMS_POST}>{t("teamsPostNowhere")}</SelectItem>
          {unlisted && <SelectItem value={value}>{t("teamsPostCurrent")}</SelectItem>}
          {conversations.map((conversation) => (
            <SelectItem key={conversation.id} value={conversation.id}>
              <span className="flex items-center gap-2">
                <ChannelPlatformIcon platform="teams" className="h-5 w-5 rounded-md" />
                <span>
                  {conversation.name ??
                    t(
                      conversation.conversation_type === "channel"
                        ? "teamsPostUnnamedChannel"
                        : "teamsPostUnnamedGroup",
                    )}
                </span>
                {conversation.name === null && conversation.conversation_type === "groupChat" && (
                  // Teams names no group chat, so its last activity tells two apart.
                  <span className="text-muted-foreground text-xs">
                    {format.dateTime(new Date(conversation.last_activity_at), {
                      dateStyle: "medium",
                    })}
                  </span>
                )}
              </span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </FormField>
  );
}
