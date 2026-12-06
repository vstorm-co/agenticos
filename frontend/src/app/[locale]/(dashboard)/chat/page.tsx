"use client";

import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";

import { ChatContainer, ConversationSidebar } from "@/components/chat";
import { ChatLayout } from "@/components/chat/chat-layout";
import { PhoneChatBar, PhoneChatBarProvider } from "@/components/chat/phone-chat-bar";
import { useMcpOAuthOutcome } from "@/hooks";
import { useSuggestions } from "@/hooks/use-suggestions";
import { suggestionChatPrompt } from "@/lib/suggestion-chat-prompt";
import { useChatWith } from "@/hooks/use-chat-with";
import { useLinkedMessage } from "@/hooks/use-linked-message";
import { useModelPickerPrefetch } from "@/hooks/use-model-picker-prefetch";
import { SAFE_AREA_CLEARANCE } from "@/lib/page-clearance";
import { StartExample } from "@/components/onboarding/start-example";
import { startGoal } from "@/lib/onboarding-api";
import { cn, setUrlParam } from "@/lib/utils";

export default function ChatPage() {
  const params = useSearchParams();
  const t = useTranslations("inbox.chatDraft");
  const discuss = params.get("discuss");
  const validDiscuss = !!discuss && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(discuss);
  const suggested = useSuggestions(validDiscuss);
  const item =
    validDiscuss && !suggested.isLoading && !suggested.error
      ? suggested.suggestions.find((suggestion) => suggestion.id === discuss)
      : undefined;
  const composerDraft = item
    ? { text: suggestionChatPrompt(item, t), consume: () => setUrlParam("discuss", null) }
    : undefined;
  const example = startGoal(params.get("example"));
  const requestedConversationId = params.get("id");
  const [questionConversationId, questionRunId] = params.get("question")?.split(":") ?? [];
  // A consent started from the chat comes back here, and the outcome is in the
  // query string exactly as it is on the servers page.
  useMcpOAuthOutcome();
  // Projects, desktop New Chat, and pinned-agent links start a fresh conversation.
  useChatWith();
  // A mention's notice opens the chat at the message that named the reader.
  useLinkedMessage(params.get("message"));
  // The model picker opens on what it would otherwise wait for.
  useModelPickerPrefetch();
  // The ?id= query param is read by useConversations.fetchConversations on mount;
  // it sets currentConversationId AND loads messages atomically. Pre-setting the
  // id here would short-circuit that loader and leave the chat empty on refresh.
  return (
    <PhoneChatBarProvider>
      <div className={cn("flex min-h-0 flex-1", SAFE_AREA_CLEARANCE)}>
        <ConversationSidebar />
        {/* Room at the top of the transcript for
            the buttons floating over it on a phone. */}
        <div className="relative min-w-0 flex-1 max-md:[&_[data-chat-scroller]]:scroll-pt-20 max-md:[&_[data-transcript]]:pt-20">
          <PhoneChatBar />
          <ChatLayout>
            <ChatContainer
              composerDraft={composerDraft}
              requestedConversationId={requestedConversationId}
              requestedQuestionRunId={
                questionConversationId === requestedConversationId ? questionRunId : null
              }
              emptyState={
                example
                  ? (onPick) => <StartExample key={example} goal={example} onRun={onPick} />
                  : undefined
              }
            />
          </ChatLayout>
        </div>
      </div>
    </PhoneChatBarProvider>
  );
}
