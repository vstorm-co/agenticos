"use client";

import Link from "next/link";
import { useLocale } from "next-intl";

import { ROUTES } from "@/lib/constants";

/** Agents as one list in the reader's language - "Lead, Triage and Billing" - each name a link to it. */
export function AgentLinkList({ agents }: { agents: { id: string; name: string }[] }) {
  const locale = useLocale();
  const parts = new Intl.ListFormat(locale, { type: "conjunction" }).formatToParts(
    agents.map((agent) => agent.name),
  );
  let item = 0;
  return (
    <>
      {parts.map((part, index) => {
        if (part.type !== "element") return part.value;
        const agent = agents[item++]!;
        return (
          <Link
            key={index}
            href={ROUTES.AGENT_DETAIL(agent.id)}
            className="hover:text-foreground underline underline-offset-2"
          >
            {part.value}
          </Link>
        );
      })}
    </>
  );
}
