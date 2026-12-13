"use client";

import { notFound } from "next/navigation";

import { PageHeader } from "@/components/dashboard/page-header";
import { DraftCardView } from "@/components/chat/draft-card";
import { useReviewVariant } from "@/hooks/use-review-variant";
import { cn } from "@/lib/utils";
import type { DraftCard } from "@/lib/drafts";

/** The looks to compare; `current` is the card the chat shows today. */
const LOOKS = ["current", "sheet", "inline", "stack"] as const;

/** One of each kind of draft an agent writes, to judge a look against all of them. */
const SAMPLES: DraftCard[] = [
  {
    id: "mail",
    title: "Launch announcement to customers",
    kind: "email",
    versions: [
      {
        label: null,
        fields: [
          { name: "To", format: "text", text: "customers@acme.example" },
          { name: "Subject", format: "text", text: "AgenticOS 1.120 is live" },
          {
            name: "Body",
            format: "markdown",
            text: "Hi Anna,\n\nToday we released **two new document parsers** and attachment readers you can choose per organization.\n\n- Scans and handwriting read through a vision model\n- PDFs keep their tables, headers and links\n\nReply to this email if you want a walkthrough.\n\nBest,\n[Your name]",
          },
        ],
      },
    ],
  },
  {
    id: "options",
    title: "Team plan pricing-page headline",
    kind: "Headline options",
    versions: [
      {
        label: "Option 1",
        fields: [{ name: null, format: "text", text: "Bring your team together" }],
      },
      {
        label: "Option 2",
        fields: [
          { name: null, format: "text", text: "One workspace for every agent your team runs" },
        ],
      },
      {
        label: "Option 3",
        fields: [{ name: null, format: "text", text: "Your agents, your rules, your whole team" }],
      },
    ],
  },
  {
    id: "translation",
    title: "Release note for the Polish newsletter",
    kind: "translation",
    versions: [
      {
        label: null,
        fields: [
          {
            name: "English",
            format: "text",
            text: "Chats now accept code, logs and other plain text files.",
          },
          {
            name: "Polski",
            format: "text",
            text: "Czaty przyjmują teraz kod, logi i inne pliki tekstowe.",
          },
        ],
      },
    ],
  },
  {
    id: "post",
    title: "LinkedIn post about the release",
    kind: "LinkedIn post",
    versions: [
      {
        label: null,
        fields: [
          {
            name: null,
            format: "markdown",
            text: "We shipped two new document parsers this week.\n\nThe hard part was not reading text - it was keeping tables, headers and links where a person expects them. Here is what changed and what we learned.",
          },
        ],
      },
    ],
  },
  {
    id: "reply",
    title: "Reply to Piotr in #launch",
    kind: "Slack message",
    versions: [
      {
        label: null,
        fields: [
          {
            name: null,
            format: "text",
            text: "Thanks Piotr - the release notes draft is in the project, can you look before 16:00?",
          },
        ],
      },
    ],
  },
];

/**
 * Dev-only: every kind of draft in the look `?variant=` names, to choose one.
 * Hidden in production builds, as the component gallery is.
 */
export default function DraftLooksPage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <DraftLooks />;
}

function DraftLooks() {
  const look = useReviewVariant() ?? "current";
  return (
    <div className="mx-auto w-full max-w-3xl space-y-6 pb-16">
      <PageHeader
        title="Draft looks"
        description="Each kind of draft in one look. Switch the look above."
      />
      <nav className="flex flex-wrap gap-2" aria-label="Looks">
        {LOOKS.map((one) => (
          <a
            key={one}
            href={`?variant=${one}`}
            className={cn(
              "h-8 rounded-full border px-3 text-sm leading-8",
              one === look ? "border-foreground bg-foreground text-background" : "border-border",
            )}
          >
            {one}
          </a>
        ))}
      </nav>
      {SAMPLES.map((card) => (
        <section key={card.id} className="space-y-1">
          <p className="text-muted-foreground text-xs">{card.kind}</p>
          <DraftCardView card={card} conversationId="dev-preview" />
        </section>
      ))}
    </div>
  );
}
