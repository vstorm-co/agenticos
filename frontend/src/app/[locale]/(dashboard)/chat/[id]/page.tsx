import { redirect } from "next/navigation";

import { ROUTES } from "@/lib/constants";

/** Stored notifications and findings may hold this address; a conversation opens at `/chat?id=`. */
export default async function ConversationRedirectPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ org?: string }>;
}) {
  const { id } = await params;
  const { org } = await searchParams;
  const query = new URLSearchParams(org ? { id, org } : { id });
  redirect(`${ROUTES.CHAT}?${query}`);
}
