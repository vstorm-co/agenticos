import { redirect } from "next/navigation";

import { ROUTES } from "@/lib/constants";

/** Background jobs became a section of System (#3959); old links land on it. */
export default async function BackgroundJobsPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string }>;
}) {
  const { view } = await searchParams;
  redirect(`${ROUTES.ADMIN_SYSTEM}${view ? `?view=${encodeURIComponent(view)}` : ""}#jobs`);
}
