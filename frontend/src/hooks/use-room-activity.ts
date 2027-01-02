"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { useConsoleRouter } from "@/hooks/use-console-router";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import {
  addRoomDecision,
  addRoomTask,
  cancelRoomMessage,
  catchUpWithRoom,
  closeRoomPoll,
  makeRoomTask,
  markRoomMessage,
  openDirectRoom,
  readRoomActivity,
  scheduleRoomMessage,
  searchRoom,
  setRoomTaskStatus,
  startRoomPoll,
  unmarkRoomMessage,
  voteInRoom,
} from "@/lib/room-activity-api";
import { ensureTaskBoard, type TaskStatus } from "@/lib/tasks-api";
import { useOrgStore } from "@/stores/org-store";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type {
  RoomActivity,
  RoomMarkKind,
  RoomPollInput,
  RoomReader,
  RoomScheduledPost,
  RoomTaskInput,
} from "@/types/room-activity";

const NOTHING: RoomActivity = {
  pins: [],
  decisions: [],
  polls: [],
  tasks: [],
  can_edit_tasks: false,
  scheduled: [],
  call: null,
  calls: [],
  readers: [],
};

/** One read shared by the header, every message and the composer; the socket refreshes it. */
export function useRoomActivity(roomId: string | undefined): RoomActivity {
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { data } = useQuery({
    queryKey: qk.rooms.activity(roomId ?? "", orgId),
    queryFn: ({ signal }) => readRoomActivity(roomId!, signal),
    enabled: roomId !== undefined,
  });
  return data ?? NOTHING;
}

/** One member has read further. Told in full, so nobody has to ask the server again. */
export function withReader(activity: RoomActivity, reader: RoomReader): RoomActivity {
  return {
    ...activity,
    readers: [reader, ...activity.readers.filter((one) => one.user_id !== reader.user_id)],
  };
}

/** Everything changing what a room keeps. A refusal is said as the server said it. */
export function useRoomActivityActions(roomId: string) {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const key = qk.rooms.activity(roomId, orgId);
  const onError = (failure: unknown) => toast.error(getErrorMessage(failure, tErrors));
  // Each change answers with the room's activity as it is after it. Written where the
  // change was asked for: the answer may come once the reader has opened another room.
  const keep = async (change: Promise<RoomActivity>) => {
    queryClient.setQueryData(key, await change);
  };
  const wait = async (change: Promise<RoomScheduledPost[]>) => {
    const scheduled = await change;
    queryClient.setQueryData<RoomActivity>(key, (now) => ({ ...(now ?? NOTHING), scheduled }));
  };

  const mark = useMutation({
    mutationFn: ({ id, kind, text }: { id: string; kind: RoomMarkKind; text?: string }) =>
      keep(markRoomMessage(roomId, id, kind, text)),
    onError,
  });
  const decide = useMutation({
    mutationFn: ({ id, text }: { id?: string; text: string }) =>
      keep(
        id === undefined
          ? addRoomDecision(roomId, text)
          : markRoomMessage(roomId, id, "decision", text),
      ),
    onError,
  });
  const unmark = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: RoomMarkKind }) =>
      keep(unmarkRoomMessage(roomId, id, kind)),
    onError,
  });
  const startPoll = useMutation({
    mutationFn: (poll: RoomPollInput) => keep(startRoomPoll(roomId, poll)),
    onError,
  });
  const vote = useMutation({
    mutationFn: ({ id, choices }: { id: string; choices: number[] }) =>
      keep(voteInRoom(roomId, id, choices)),
    onError,
  });
  const closePoll = useMutation({
    mutationFn: (id: string) => keep(closeRoomPoll(roomId, id)),
    onError,
  });
  const makeTask = useMutation({
    mutationFn: ({ id, task }: { id?: string; task: RoomTaskInput }) =>
      keep(id === undefined ? addRoomTask(roomId, task) : makeRoomTask(roomId, id, task)),
    onError,
  });
  const setTaskStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: TaskStatus }) =>
      keep(setRoomTaskStatus(roomId, id, status)),
    onError,
  });
  const schedule = useMutation({
    mutationFn: (post: { content: string; mentioned_ids: string[]; send_at: string }) =>
      wait(scheduleRoomMessage(roomId, post)),
    onError,
  });
  const cancelScheduled = useMutation({
    mutationFn: (id: string) => wait(cancelRoomMessage(roomId, id)),
    onError,
  });
  return {
    mark,
    decide,
    unmark,
    startPoll,
    vote,
    closePoll,
    makeTask,
    setTaskStatus,
    schedule,
    cancelScheduled,
  };
}

/** The room's messages and files holding every word of `query`, a page at a time. */
export function useRoomSearch(roomId: string, query: string) {
  const orgId = useOrgStore((state) => state.activeOrgId);
  const asked = query.trim();
  const read = useInfiniteQuery({
    queryKey: qk.rooms.search(roomId, orgId, asked),
    queryFn: ({ pageParam, signal }) => searchRoom(roomId, asked, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (last, pages) =>
      last.has_more ? pages.reduce((count, page) => count + page.items.length, 0) : undefined,
    enabled: asked.length > 1,
  });
  return { ...read, hits: read.data?.pages.flatMap((page) => page.items) ?? [] };
}

/** What the reader missed since `since`, read once when they come back. */
export function useRoomCatchUp(roomId: string, since: string | null) {
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { data } = useQuery({
    queryKey: qk.rooms.catchUp(roomId, orgId, since),
    queryFn: ({ signal }) => catchUpWithRoom(roomId, since!, signal),
    enabled: since !== null,
    staleTime: Infinity,
  });
  return data;
}

/** Open the conversation with a colleague; the caller goes to the room it answers with. */
export function useDirectRoom() {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (userId: string) => openDirectRoom(userId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: qk.rooms.all() }),
    onError: (failure: unknown) => toast.error(getErrorMessage(failure, tErrors)),
  });
}

/** Open the room's task board in Tables; the first to ask for it creates it. */
export function useOpenRoomBoard(roomId: string) {
  const router = useConsoleRouter();
  const queryClient = useQueryClient();
  const tErrors = useTranslations("errors");
  return useMutation({
    mutationFn: () => ensureTaskBoard("room", roomId),
    onSuccess: (board) => {
      void queryClient.invalidateQueries({ queryKey: qk.tables.all() });
      useUnsavedChangesStore
        .getState()
        .leave(() => router.push(ROUTES.TABLE_DETAIL(board.table_id)));
    },
    onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
  });
}
