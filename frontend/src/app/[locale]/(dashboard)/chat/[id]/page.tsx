import { redirect } from "next/navigation";
import { use } from "react";

import { ROUTES } from "@/lib/constants";

/** Stored notifications and findings may hold this address; a conversation opens at `/chat?id=`. */
export default function ConversationRedirectPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ org?: string }>;
}): never {
  const { id } = use(params);
  const { org } = use(searchParams);
  const query = new URLSearchParams(org ? { id, org } : { id });
  redirect(`${ROUTES.CHAT}?${query}`);
}
