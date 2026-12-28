"use client";

import Link from "next/link";
import { MessageSquare } from "lucide-react";
import { useTranslations } from "next-intl";

import { ConversationBoard } from "@/components/chat/conversation-board";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui";
import { ROUTES } from "@/lib/constants";

/** The reader's chats by status: To do, In progress, Done, and none yet (#3745). */
export default function ChatBoardPage() {
  const t = useTranslations("chat.board");
  return (
    <div className="flex min-h-0 w-full flex-1 flex-col gap-4">
      <PageHeader
        title={t("title")}
        actions={
          <Button variant="outline" size="icon" asChild>
            <Link data-phone-back href={ROUTES.CHAT} aria-label={t("list")} title={t("list")}>
              <MessageSquare className="size-4" aria-hidden />
            </Link>
          </Button>
        }
      />
      <ConversationBoard />
    </div>
  );
}
