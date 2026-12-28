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
import { useModelPickerPrefetch } from "@/hooks/use-model-picker-prefetch";
import { useMounted } from "@/hooks/use-mounted";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useSidebarStore } from "@/stores/sidebar-store";
import { SAFE_AREA_CLEARANCE } from "@/lib/page-clearance";
import { cn, setUrlParam } from "@/lib/utils";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";

function WarmModelPicker() {
  useModelPickerPrefetch();
  return null;
}

export default function ChatPage() {
  const mounted = useMounted();
  const phone = usePhoneLayout();
  const developer = useSidebarStore((state) => state.drawerMode === "developer");
  const params = useSearchParams();
  const t = useTranslations("inbox.chatDraft");
  const discuss = params.get("discuss");
  const validDiscuss = !!discuss && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(discuss);
  const suggested = useSuggestions(validDiscuss);
  const item =
    validDiscuss && !suggested.isLoading && !suggested.error
      ? suggested.suggestions.find((suggestion) => suggestion.id === discuss)
      : undefined;
  // An ask from elsewhere in the console - "Make an agent of this" - waits in the
  // store until written into the message box of the new AgenticOS chat it opened.
  const asked = useAgenticOSAskStore((state) => state.request);
  const answered = useAgenticOSAskStore((state) => state.answered);
  const composerDraft = item
    ? { text: suggestionChatPrompt(item, t), consume: () => setUrlParam("discuss", null) }
    : asked?.text
      ? { text: asked.text, consume: () => answered(asked.id) }
      : undefined;
  const requestedConversationId = params.get("id");
  const [questionConversationId, questionRunId] = params.get("question")?.split(":") ?? [];
  // A consent started from the chat comes back here, and the outcome is in the
  // query string exactly as it is on the servers page.
  useMcpOAuthOutcome();
  // Projects, desktop New Chat, and pinned-agent links start a fresh conversation.
  useChatWith();
  // The ?id= query param is read by useConversations.fetchConversations on mount;
  // it sets currentConversationId AND loads messages atomically. Pre-setting the
  // id here would short-circuit that loader and leave the chat empty on refresh.
  return (
    <PhoneChatBarProvider>
      {/* Keep the conversation mounted when the drawer changes mode. A phone
          in Chat can wait for the user to open the provider/key library. */}
      {mounted && (!phone || developer) && <WarmModelPicker />}
      <div className={cn("flex min-h-0 flex-1", SAFE_AREA_CLEARANCE)}>
        <ConversationSidebar />
        {/* Room at the top of the transcript for
            the buttons floating over it on a phone. */}
        <div
          data-chat-pane
          className="relative min-w-0 flex-1 max-md:[&_[data-chat-scroller]]:scroll-pt-20 max-md:[&_[data-transcript]]:pt-20"
        >
          {phone && <PhoneChatBar openingThread={!!requestedConversationId} />}
          <ChatLayout>
            <ChatContainer
              redirectRooms
              composerDraft={composerDraft}
              requestedConversationId={requestedConversationId}
              requestedMessageId={params.get("message")}
              requestedQuestionRunId={
                questionConversationId === requestedConversationId ? questionRunId : null
              }
            />
          </ChatLayout>
        </div>
      </div>
    </PhoneChatBarProvider>
  );
}
