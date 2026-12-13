"use client";

import { useTranslations } from "next-intl";

import { Card, CardContent } from "@/components/ui";
import type { ChatMessage } from "@/lib/meetings-api";

/** What was written in the call's chat, with the bot's reply under each question to it. */
export function MeetingChat({ messages }: { messages: ChatMessage[] }) {
  const t = useTranslations("meetings.chat");

  return (
    <Card>
      <CardContent className="pt-6">
        {messages.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          <ol className="space-y-3 text-sm">
            {messages.map((message) => (
              <li key={message.seq} className="space-y-1">
                <p>
                  <span className="font-medium">{message.sender ?? t("someone")}</span>{" "}
                  <span className="whitespace-pre-wrap">{message.text}</span>
                </p>
                {!message.reply &&
                  (message.answer_status === "queued" || message.answer_status === "running") && (
                    <p className="text-muted-foreground ml-4 text-xs">{t("answering")}</p>
                  )}
                {message.reply && (
                  <div className="bg-muted/60 ml-4 rounded-lg px-3 py-2">
                    <p className="whitespace-pre-wrap">{message.reply}</p>
                    {message.reply_sent === false && (
                      <p className="text-muted-foreground mt-1 text-xs">{t("notSent")}</p>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
