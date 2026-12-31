import { redirect } from "next/navigation";
import { use } from "react";

import { ROUTES } from "@/lib/constants";

/** Background jobs became a section of System (#3959); old links land on it. */
export default function BackgroundJobsPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string }>;
}): never {
  const { view } = use(searchParams);
  redirect(`${ROUTES.ADMIN_SYSTEM}${view ? `?view=${encodeURIComponent(view)}` : ""}#jobs`);
}
