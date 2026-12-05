"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores/org-store";
import type { Conversation, ConversationListResponse, WorkStatus } from "@/types";

/** The statuses a chat can be given, in the order work moves through them. */
export const WORK_STATUSES: readonly WorkStatus[] = ["todo", "in_progress", "done"];

/** A board column: one status, or the chats nobody gave one. */
export type BoardColumn = WorkStatus | "none";
export const BOARD_COLUMNS: readonly BoardColumn[] = ["none", ...WORK_STATUSES];

/** How many chats one column reads; the newest come first. */
export const COLUMN_LIMIT = 100;

export interface BoardColumnData {
  items: Conversation[];
  /** Every chat with this status, which can be more than the column holds. */
  total: number;
}

/**
 * One column: the caller's own chats with this status and those shared with them,
 * newest first. Archived and channel threads are left out, as in the sidebar.
 */
async function readColumn(column: BoardColumn): Promise<BoardColumnData> {
  const [own, shared] = await Promise.all([
    apiClient.get<ConversationListResponse>(
      `/conversations?work_status=${column}&limit=${COLUMN_LIMIT}&favourites_first=false`,
    ),
    apiClient.get<ConversationListResponse>(
      `/conversations/shared-with-me?work_status=${column}&limit=${COLUMN_LIMIT}&include_archived=false`,
    ),
  ]);
  // A thread can reach the reader both ways - a share and a project they see.
  const listed = new Set(own.items.map((conversation) => conversation.id));
  const items = [...own.items, ...shared.items.filter((item) => !listed.has(item.id))].sort(
    (a, b) => activity(b).localeCompare(activity(a)),
  );
  return { items, total: own.total + shared.total };
}

function activity(conversation: Conversation): string {
  return conversation.updated_at ?? conversation.created_at;
}

export function useBoardColumn(column: BoardColumn) {
  const orgId = useOrgStore((state) => state.activeOrgId);
  return useQuery({
    queryKey: qk.conversations.boardColumn(column, orgId),
    queryFn: () => readColumn(column),
  });
}

/**
 * Whether the caller may change a chat's status: its owner, or somebody it was
 * shared with to edit. The server decides; this only keeps the control off a
 * chat that would refuse it.
 */
export function mayChangeStatus(conversation: Conversation, userId: string | undefined): boolean {
  if (userId === undefined) return false;
  return conversation.user_id === userId || conversation.share_permission === "edit";
}

/**
 * Set or clear a chat's status. The board moves the card at once and puts it back
 * with the server's reason when the change is refused; the sidebar and every
 * board column read again once it settles.
 */
export function useSetWorkStatus() {
  const queryClient = useQueryClient();
  const tErrors = useTranslations("errors");
  return useMutation({
    mutationFn: ({ id, status }: { id: string; status: WorkStatus | null }) =>
      apiClient.patch<Conversation>(`/conversations/${id}`, { work_status: status }),
    onMutate: async ({ id, status }) => {
      const orgId = useOrgStore.getState().activeOrgId;
      await queryClient.cancelQueries({ queryKey: qk.conversations.board() });
      const columns = queryClient.getQueriesData<BoardColumnData>({
        queryKey: qk.conversations.board(),
      });
      const moving = columns
        .flatMap(([, data]) => data?.items ?? [])
        .find((conversation) => conversation.id === id);
      for (const [key, data] of columns) {
        if (!data) continue;
        const target = key[2] === (status ?? "none");
        const kept = data.items.filter((conversation) => conversation.id !== id);
        const items = target && moving ? [{ ...moving, work_status: status }, ...kept] : kept;
        queryClient.setQueryData<BoardColumnData>(key, {
          items,
          total: data.total + items.length - data.items.length,
        });
      }
      return { columns, orgId };
    },
    onError: (error, _change, context) => {
      for (const [key, data] of context?.columns ?? []) queryClient.setQueryData(key, data);
      toast.error(getErrorMessage(error, tErrors));
    },
    onSettled: (_conversation, _error, { id }, context) => {
      void queryClient.invalidateQueries({ queryKey: qk.conversations.board() });
      void queryClient.invalidateQueries({ queryKey: qk.conversations.list() });
      void queryClient.invalidateQueries({ queryKey: qk.conversationShares.sharedLists() });
      if (context)
        void queryClient.invalidateQueries({
          queryKey: qk.conversationShares.access(id, context.orgId),
        });
    },
  });
}
