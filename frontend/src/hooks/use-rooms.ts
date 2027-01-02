"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useMemo } from "react";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { asQueryData, readThrough } from "@/lib/offline/device-cache";
import { qk } from "@/lib/query-keys";
import {
  addRoomMembers,
  createRoom,
  joinRoom,
  leaveRoom,
  muteRoom,
  listJoinableRooms,
  listRoomMembers,
  ROOM_PAGE_SIZE,
  listRooms,
  removeRoomMember,
  updateRoom,
} from "@/lib/rooms-api";
import { useRoomsEnabled } from "@/hooks/use-organizations";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useOrgStore } from "@/stores/org-store";
import type { RoomCreate, RoomUpdate } from "@/types/room";

/** The reader's joined rooms in the active organization. */
export function useRooms({ enabled = true }: { enabled?: boolean } = {}) {
  const orgId = useOrgStore((state) => state.activeOrgId);
  const roomsEnabled = useRoomsEnabled();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.rooms.list(orgId),
    queryFn: (context) =>
      readThrough("rooms", () => listRooms(orgId, context.signal), {
        showFirst: asQueryData(context),
      }),
    networkMode: "offlineFirst",
    // A former member no longer receives private room events. Refresh stale lists too.
    refetchInterval: 60_000,
    enabled: enabled && roomsEnabled,
  });
  return { rooms: roomsEnabled ? (data ?? []) : [], isLoading, error, refetch };
}

/** Keep page zero warm for the Browse button. Fetch later pages on demand. */
export function useRoomDirectory(page: number) {
  const roomsEnabled = useRoomsEnabled();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.rooms.directory(orgId, page),
    queryFn: ({ signal }) => listJoinableRooms(orgId, page, signal),
    refetchInterval: 60_000,
    enabled: roomsEnabled,
  });
  return {
    rooms: roomsEnabled ? (data?.items ?? []) : [],
    total: roomsEnabled ? (data?.total ?? 0) : 0,
    pageSize: ROOM_PAGE_SIZE,
    isLoading,
    error,
    refetch,
  };
}

/** Who is in a room. Its dialog mounts only while open, so there is always a room to ask about. */
export function useRoomMembers(roomId: string) {
  const roomsEnabled = useRoomsEnabled();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.rooms.members(roomId, orgId),
    queryFn: () => listRoomMembers(roomId),
    enabled: roomsEnabled,
  });
  return { members: roomsEnabled ? (data?.items ?? []) : [], isLoading, error, refetch };
}

/** The room's people by id, and how far the others among them have read. */
export function useRoomPeople(roomId: string | undefined) {
  const roomsEnabled = useRoomsEnabled();
  const activeRoom = roomsEnabled ? roomId : undefined;
  const orgId = useOrgStore((state) => state.activeOrgId);
  const { data } = useQuery({
    queryKey: qk.rooms.members(roomId ?? "", orgId),
    queryFn: () => listRoomMembers(roomId!),
    enabled: activeRoom !== undefined,
  });
  const people = useMemo(
    () => new Map(roomsEnabled ? data?.items.map(({ person }) => [person.user_id, person]) : []),
    [data, roomsEnabled],
  );
  return { people, readers: useRoomActivity(activeRoom).readers };
}

/**
 * Everything a person does to a room, each refreshing every room read after it.
 *
 * A refusal is said as the server said it, in a toast. Creating and saving say
 * nothing of their own failures: their forms mark the field a refusal names, a
 * taken name under the name, as `useDirectoryMappings` leaves to its dialog.
 * Joining says nothing on success, because the room opens.
 */
export function useRoomActions() {
  const t = useTranslations("rooms");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: qk.rooms.all() }),
      queryClient.invalidateQueries({ queryKey: qk.conversationShares.accessAll() }),
    ]);
  };
  const refused = (failure: unknown) => toast.error(getErrorMessage(failure, tErrors));
  const done = (message: string) => async () => {
    await refresh();
    toast.success(message);
  };

  const create = useMutation({
    mutationFn: (input: RoomCreate) => createRoom(input),
    onSuccess: done(t("created")),
  });
  const update = useMutation({
    mutationFn: ({ roomId, input }: { roomId: string; input: RoomUpdate }) =>
      updateRoom(roomId, input),
    onSuccess: done(t("saved")),
  });
  const join = useMutation({
    mutationFn: (roomId: string) => joinRoom(roomId),
    onSuccess: refresh,
    onError: refused,
  });
  const addMembers = useMutation({
    mutationFn: ({ roomId, userIds }: { roomId: string; userIds: string[] }) =>
      addRoomMembers(roomId, userIds),
    onSuccess: done(t("membersAdded")),
    onError: refused,
  });
  const removeMember = useMutation({
    mutationFn: ({ roomId, userId }: { roomId: string; userId: string }) =>
      removeRoomMember(roomId, userId),
    onSuccess: done(t("memberRemoved")),
    onError: refused,
  });
  const leave = useMutation({
    mutationFn: (roomId: string) => leaveRoom(roomId),
    onSuccess: done(t("left")),
    onError: refused,
  });

  const mute = useMutation({
    mutationFn: ({ roomId, muted }: { roomId: string; muted: boolean }) => muteRoom(roomId, muted),
    onSuccess: (_room, { muted }) => done(t(muted ? "muted" : "unmuted"))(),
    onError: refused,
  });

  return { create, update, join, addMembers, removeMember, leave, mute };
}
