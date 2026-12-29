/** Where a room, or one message in it, is read. */
export function roomHref(roomId: string, messageId?: string): string {
  const params = new URLSearchParams({ id: roomId });
  if (messageId) params.set("message", messageId);
  return `/room?${params.toString()}`;
}
