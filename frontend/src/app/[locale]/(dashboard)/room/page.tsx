"use client";

import { useOrganizationList, useRoomsEnabled } from "@/hooks/use-organizations";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { MessagesSquare } from "lucide-react";

import { ChatContainer } from "@/components/chat/chat-container";
import { ChatPanelResize, PANEL_GRIP } from "@/components/chat/chat-panel-resize";
import { ChatLayout } from "@/components/chat/chat-layout";
import { PhoneChatBar, PhoneChatBarProvider } from "@/components/chat/phone-chat-bar";
import { useListLayout } from "@/components/chat/chat-layout-settings";
import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { RoomsDisabled } from "@/components/rooms/rooms-disabled";
import { RoomsSection } from "@/components/rooms/rooms-section";
import { LoadingState } from "@/components/states";
import { Button } from "@/components/ui";
import { useConversations } from "@/hooks/use-conversations";
import { useConversationAccess } from "@/hooks/use-conversation-shares";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useRooms } from "@/hooks/use-rooms";
import { SAFE_AREA_CLEARANCE } from "@/lib/page-clearance";
import { turnChat } from "@/lib/page-swap";
import { cn } from "@/lib/utils";
import { useAuthStore, useChatStore, useOrgStore, useConversationStore } from "@/stores";
import { ChatScope } from "@/stores/chat-scope";
import { useRoomLayoutStore } from "@/stores/room-layout-store";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";

const LIST_LIMITS = { min: 200, max: 440, step: 16 };
const LIST_DEFAULT_WIDTH = 288;

function openRoom(id: string) {
  const url = new URL(window.location.href);
  if (url.searchParams.get("id") === id && !url.searchParams.has("message")) return;
  url.searchParams.set("id", id);
  url.searchParams.delete("message");
  url.searchParams.delete("question");
  url.hash = "";
  // A question waiting its turn is kept by this page alone, and leaves with its room.
  useUnsavedChangesStore.getState().leave(() => window.history.pushState(null, "", url));
}

function RoomTranscript({ id, ready }: { id: string; ready: boolean }) {
  const params = useSearchParams();
  const t = useTranslations("common");
  const { fetchConversations, error } = useConversations({}, false);
  const setError = useConversationStore((state) => state.setError);
  const currentId = useConversationStore((state) => state.currentConversationId);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    if (!ready) return;
    setError(null);
    const controller = new AbortController();
    void fetchConversations(controller.signal);
    return () => controller.abort();
  }, [fetchConversations, id, ready, attempt, setError]);
  if (error && ready && currentId !== id) {
    return (
      <div className="grid h-full place-content-center gap-3 p-6 text-center">
        <p role="alert" className="text-muted-foreground text-sm">
          {error}
        </p>
        <Button className="mx-auto" variant="outline" onClick={() => retry((n) => n + 1)}>
          {t("retry")}
        </Button>
      </div>
    );
  }
  const [questionId, runId] = params.get("question")?.split(":") ?? [];
  return (
    <ChatLayout>
      <ChatContainer
        requestedConversationId={id}
        requestedMessageId={params.get("message")}
        requestedQuestionRunId={questionId === id ? runId : null}
      />
    </ChatLayout>
  );
}

function RoomWorkspace() {
  const t = useTranslations("chat.sidebar.customize");
  const common = useTranslations("common");
  const title = useTranslations("rooms");
  const params = useSearchParams();
  const id = params.get("id") || null;
  const valid = id !== null && /^[a-zA-Z0-9_-]+$/.test(id);
  const conversation = useConversationStore.useApi();
  const chat = useChatStore.useApi();
  // Back at the list no room is open: the next one, the same one included, is read
  // anew, with what was said there meanwhile.
  useEffect(() => {
    if (id !== null || conversation.getState().currentConversationId === null) return;
    conversation.getState().setCurrentConversationId(null);
    conversation.getState().setCurrentMessages([]);
    chat.getState().clearMessages();
  }, [id, conversation, chat]);
  const phone = usePhoneLayout();
  const list = useRef<HTMLElement>(null);
  const listWidth = useRoomLayoutStore((state) => state.listWidth);
  const setListWidth = useRoomLayoutStore((state) => state.setListWidth);
  const preferences = useListLayout("rooms");
  const { rooms, isLoading, error, refetch } = useRooms();
  const joined = rooms.some((room) => room.id === id && room.my_role !== null && !room.is_archived);
  // Archived rooms are absent from the joined list. An old link may still
  // open their read-only transcript, but never a personal chat by its id.
  const access = useConversationAccess(valid ? id : null, valid && !joined && !isLoading);
  const knownRoom = joined || access.conversation?.kind === "room";
  const waiting = valid && !knownRoom && (isLoading || (!access.failed && !access.known));
  const showList = !phone || !id;
  return (
    <PhoneChatBarProvider>
      <div className={cn("relative flex min-h-0 flex-1", SAFE_AREA_CLEARANCE)}>
        {phone && id && <PhoneChatBar room openingThread />}
        {showList && (
          <aside
            ref={list}
            id="room-list"
            aria-label={title("heading")}
            // The room keeps most of a small window, whatever was chosen on a large one.
            style={phone || listWidth === null ? undefined : { width: `min(${listWidth}px, 35vw)` }}
            className="md:bg-sidebar-secondary relative flex min-h-0 w-full shrink-0 flex-col max-md:pt-2 md:w-64 xl:w-72"
          >
            {!phone && (
              <ChatPanelResize
                label={title("resizeList")}
                controls="room-list"
                width={listWidth ?? LIST_DEFAULT_WIDTH}
                onWidthChange={setListWidth}
                onReset={() => setListWidth(null)}
                limits={LIST_LIMITS}
                edge="right"
                getBounds={() => list.current?.getBoundingClientRect()}
                className={cn(
                  "hover:bg-foreground/10 focus-visible:bg-foreground/10 absolute inset-y-0 right-0 z-30 w-3 translate-x-1/2 cursor-col-resize touch-none bg-transparent focus-visible:outline-none",
                  PANEL_GRIP,
                )}
              />
            )}
            <div
              data-tab-scroller
              className="min-h-0 flex-1 scrollbar-thin overflow-y-auto px-3 pb-3"
            >
              <RoomsSection
                currentConversationId={id}
                onOpenRoom={(next) =>
                  next === id ? openRoom(next) : void turnChat(() => openRoom(next), "cut")
                }
                preferences={preferences}
              />
            </div>
          </aside>
        )}
        <div
          data-chat-pane
          className={cn(
            "relative min-w-0 flex-1 max-md:[&_[data-chat-scroller]]:scroll-pt-20 max-md:[&_[data-transcript]]:pt-20 max-md:has-[[data-room-keeps]]:[&_[data-transcript]]:pt-3",
            !id && "max-md:hidden",
          )}
        >
          {id && (knownRoom || waiting) ? (
            <RoomTranscript id={id} ready={knownRoom} />
          ) : (
            <div className="grid h-full place-content-center gap-3 p-6 text-center">
              <EmptyIllustration icon={MessagesSquare} />
              <h1 className="text-2xl font-semibold">{id ? t("unavailable") : t("pick")}</h1>
              {!id && <p className="text-muted-foreground max-w-sm text-sm">{t("introduction")}</p>}
              {(error || access.failed) && (
                <Button
                  variant="outline"
                  className="mx-auto"
                  onClick={() => {
                    void refetch();
                    if (id && access.failed) access.retry();
                  }}
                >
                  {common("retry")}
                </Button>
              )}
            </div>
          )}
        </div>
      </div>
    </PhoneChatBarProvider>
  );
}

export default function RoomPage() {
  const user = useAuthStore((state) => state.user?.id);
  const org = useOrgStore((state) => state.activeOrgId);
  const roomsEnabled = useRoomsEnabled();
  const { isPending } = useOrganizationList();
  if (isPending) return <LoadingState variant="pending" />;
  if (!roomsEnabled) return <RoomsDisabled showChatLink />;
  return (
    <ChatScope key={JSON.stringify([org, user])} agentId={null} roomPage>
      <RoomWorkspace />
    </ChatScope>
  );
}
