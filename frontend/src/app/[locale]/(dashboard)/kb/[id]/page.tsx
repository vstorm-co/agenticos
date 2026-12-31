import { redirect } from "next/navigation";
import { use } from "react";

import { ROUTES } from "@/lib/constants";

/** The knowledge pages live under /rag; old links and bookmarks land there. */
export default function KBDetailRedirectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  redirect(ROUTES.RAG_DETAIL(id));
}
