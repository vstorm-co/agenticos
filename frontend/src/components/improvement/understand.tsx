"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { MarkdownContent } from "@/components/chat/markdown-content";

import Link from "next/link";
import { BookCheck, MessageSquareQuote, Sparkles } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useImprovementEvidence } from "@/hooks/use-improvements";
import { subjectOf } from "@/lib/improvement-subject";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { Improvement, ImprovementEvidenceItem, KnowledgeAdded } from "@/types/improvement";
import { criteriaTotals } from "./criteria";
import { Grades, WhyCause } from "./evidence-grades";
import { StepError } from "./step-error";
import { Details, Proportion } from "./widgets";

type Column = "agent" | "missing_knowledge" | "knowledge_added" | "not_a_problem";

const COLUMN_FILL = {
  agent: "var(--series-3)",
  missing_knowledge: "var(--series-2)",
  knowledge_added: "var(--series-1)",
};

/** A miss whose topic a document covers since has nothing left to draft. */
function columnOf(item: ImprovementEvidenceItem): Column {
  if (item.branch === "unknown") return "agent";
  if (item.branch === "missing_knowledge" && item.knowledge_added) return "knowledge_added";
  return item.branch;
}

/** Which column a problem joining several sources lands in: the most specific cause wins. */
const RANK: Column[] = ["missing_knowledge", "knowledge_added", "agent", "not_a_problem"];

function sameQuestion(text: string): string {
  return text.trim().replace(/\s+/g, " ").toLocaleLowerCase();
}

/**
 * Examples are one problem when their misses joined one knowledge gap topic in the same
 * column, or when they ask the same question - a test question copied from a
 * conversation is the same problem seen twice.
 */
function problems(items: ImprovementEvidenceItem[]) {
  const parent = items.map((_, index) => index);
  const root = (index: number): number =>
    parent[index] === index ? index : (parent[index] = root(parent[index]!));
  const first = new Map<string, number>();
  items.forEach((item, index) => {
    const keys = [
      item.topic_id && `topic:${columnOf(item)}:${item.topic_id}`,
      item.question && `question:${sameQuestion(item.question)}`,
    ];
    for (const key of keys) {
      if (!key) continue;
      const seen = first.get(key);
      if (seen === undefined) first.set(key, index);
      else parent[root(index)] = root(seen);
    }
  });
  const groups = new Map<number, ImprovementEvidenceItem[]>();
  items.forEach((item, index) => {
    const key = root(index);
    groups.set(key, [...(groups.get(key) ?? []), item]);
  });
  return [...groups.values()].map((group) => ({
    column: RANK.find((column) => group.some((item) => columnOf(item) === column))!,
    items: group,
  }));
}

export function Understand({ session }: { session: Improvement }) {
  const t = useTranslations("improvement");
  const locale = useLocale();
  const sources = useImprovementEvidence(subjectOf(session), {
    sessionId: session.id,
    live: session.status === "running" || session.status === "queued",
  });
  if (sources.error) return <StepError error={sources.error} retry={sources.refetch} />;
  if (sources.isLoading || !sources.evidence) return <p role="status">{t("loading")}</p>;
  const items = sources.evidence.items;
  const found = problems(items);
  const inColumn = (column: Column) =>
    found.filter((problem) => problem.column === column).map((problem) => problem.items);
  const topics = {
    agent: inColumn("agent"),
    missing_knowledge: inColumn("missing_knowledge"),
    knowledge_added: inColumn("knowledge_added"),
    not_a_problem: inColumn("not_a_problem"),
  };
  const activeColumns = (["agent", "missing_knowledge"] as const).filter(
    (column) => topics[column].length > 0,
  );
  const card = (group: ImprovementEvidenceItem[]) => (
    <TopicCard key={group[0]!.run_id} items={group} />
  );
  const summary = t("problemsFound", {
    total: topics.agent.length + topics.missing_knowledge.length + topics.knowledge_added.length,
    agent: topics.agent.length,
    knowledge: topics.missing_knowledge.length,
    added: topics.knowledge_added.length,
  });
  return (
    <section className="space-y-5" data-tour="improvement-evidence">
      <h2 className="font-medium">{t("steps.understand")}</h2>
      <figure className="space-y-3 rounded-xl border p-4">
        <figcaption className="text-lg font-medium">{summary}</figcaption>
        <Proportion
          label={summary}
          parts={[
            { label: t("cause.agent"), value: topics.agent.length, fill: COLUMN_FILL.agent },
            {
              label: t("cause.missing_knowledge"),
              value: topics.missing_knowledge.length,
              fill: COLUMN_FILL.missing_knowledge,
            },
            {
              label: t("cause.knowledge_added"),
              value: topics.knowledge_added.length,
              fill: COLUMN_FILL.knowledge_added,
            },
            {
              label: t("cause.not_a_problem"),
              value: topics.not_a_problem.length,
              fill: "bg-muted-foreground/40",
            },
          ]}
        />
      </figure>
      <HeldBySkills session={session} locale={locale} />
      {session.timeline.some((event) => event.action === "improvement.classification_failed") && (
        <p role="status" className="rounded-lg border p-3 text-sm">
          {t("classificationFailed")}
        </p>
      )}
      {items.length === 0 && <p className="text-sm">{t("noLearningExamples")}</p>}
      {items.some((item) => item.branch === "unknown") && (
        <p className="text-muted-foreground text-sm">{t("unknownCauses")}</p>
      )}
      <div className={cn("grid items-start gap-4", activeColumns.length > 1 && "md:grid-cols-2")}>
        {activeColumns.map((column) => (
          <section
            key={column}
            className="bg-muted/30 min-w-0 space-y-3 rounded-xl border p-3"
            aria-label={t(`cause.${column}`)}
          >
            <h3 className="flex items-center gap-2 text-sm font-medium">
              <span
                aria-hidden
                className="size-2.5 shrink-0 rounded-[3px]"
                style={{ background: COLUMN_FILL[column] }}
              />
              <span className="flex-1">{t(`cause.${column}`)}</span>
              <span
                aria-hidden
                className="bg-background rounded-full border px-2 text-xs tabular-nums"
              >
                {topics[column].length}
              </span>
              <span className="sr-only">({topics[column].length})</span>
            </h3>
            <div
              className={cn(
                "grid items-start gap-3",
                activeColumns.length === 1 && "lg:grid-cols-2",
              )}
            >
              {topics[column].map(card)}
            </div>
          </section>
        ))}
      </div>
      {topics.knowledge_added.length > 0 && (
        <section
          className="bg-muted/30 min-w-0 space-y-3 rounded-xl border p-3"
          aria-label={t("cause.knowledge_added")}
        >
          <h3 className="flex items-center gap-2 text-sm font-medium">
            <span
              aria-hidden
              className="size-2.5 shrink-0 rounded-[3px]"
              style={{ background: COLUMN_FILL.knowledge_added }}
            />
            <span className="flex-1">{t("cause.knowledge_added")}</span>
            <span
              aria-hidden
              className="bg-background rounded-full border px-2 text-xs tabular-nums"
            >
              {topics.knowledge_added.length}
            </span>
            <span className="sr-only">({topics.knowledge_added.length})</span>
          </h3>
          <p className="text-muted-foreground text-sm">{t("knowledgeAddedHint")}</p>
          {topics.knowledge_added.map(card)}
        </section>
      )}
      <Details summary={`${t("cause.not_a_problem")} (${topics.not_a_problem.length})`}>
        <p className="text-muted-foreground text-sm">{t("notAProblemHint")}</p>
        {topics.not_a_problem.map(card)}
      </Details>
      <p className="text-muted-foreground text-xs">
        {t("evidenceSample", { count: items.length, limit: sources.evidence.sample_limit })}
      </p>
    </section>
  );
}

function TopicCard({ items }: { items: ImprovementEvidenceItem[] }) {
  const t = useTranslations("improvement");
  const [item, ...rest] = items as [ImprovementEvidenceItem, ...ImprovementEvidenceItem[]];
  const asked = item.question && sameQuestion(item.question);
  const others = rest.filter((other) => !other.question || sameQuestion(other.question) !== asked);
  const kinds = new Set(items.map((each) => each.kind));
  const conversation = items.find((each) => each.conversation_id)?.conversation_id;
  const comments = items.flatMap((each) => each.comments);
  return (
    <article className="bg-background rounded-xl border text-sm">
      <NativeDisclosure>
        <summary className="hover:bg-muted/50 cursor-pointer space-y-1.5 rounded-xl p-3">
          <span className="line-clamp-2 font-medium break-words">
            {item.question || t("unavailableAnswer")}
          </span>
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="text-muted-foreground text-xs">
              {kinds.size > 1
                ? t("bothSources")
                : others.length
                  ? t("topicExamples", { count: items.length })
                  : t(item.kind === "train_eval" ? "trainExample" : "chatExample")}
            </span>
            {item.knowledge_added && <KnowledgeAddedNote added={item.knowledge_added} />}
            {[
              ...new Map(
                items.flatMap((each) => each.skills ?? []).map((skill) => [skill.skill_id, skill]),
              ).values(),
            ].map((skill) => (
              <span
                key={skill.skill_id}
                className="bg-muted text-muted-foreground inline-flex items-center gap-1 rounded px-1.5 text-xs"
              >
                <Sparkles className="size-3.5" aria-hidden />
                {t("usedSkill", { name: skill.name })}
              </span>
            ))}
            {comments.length > 0 && (
              <span className="text-muted-foreground inline-flex items-center gap-1 text-xs">
                <MessageSquareQuote className="size-3.5" aria-hidden />
                {t("widgets.comments", { count: comments.length })}
              </span>
            )}
          </span>
        </summary>
        <div className="space-y-3 border-t p-3">
          <div className="prose-sm min-w-0 leading-relaxed wrap-anywhere">
            <MarkdownContent content={item.answer || t("unavailableAnswer")} inertImages />
          </div>
          {comments.map((comment, index) => (
            <blockquote
              key={index}
              className="text-muted-foreground border-l-2 pl-3 break-words whitespace-pre-wrap"
            >
              {comment}
            </blockquote>
          ))}
          <Grades items={items} />
          <WhyCause items={items} />
          {conversation && (
            <Link className="underline underline-offset-4" href={`/chat?id=${conversation}`}>
              {t("openConversation")}
            </Link>
          )}
          {others.length > 0 && (
            <div>
              <h4 className="text-xs font-medium">
                {t("otherExamples", { count: others.length })}
              </h4>
              <ul className="mt-2 space-y-2">
                {others.map((other) => (
                  <li key={other.run_id} className="break-words">
                    {other.question || t("unavailableAnswer")}{" "}
                    {other.conversation_id && (
                      <Link
                        className="underline underline-offset-4"
                        href={`/chat?id=${other.conversation_id}`}
                      >
                        {t("openConversation")}
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </NativeDisclosure>
    </article>
  );
}

function KnowledgeAddedNote({ added }: { added: KnowledgeAdded }) {
  const t = useTranslations("improvement");
  const locale = useLocale();
  return (
    <span className="text-muted-foreground inline-flex min-w-0 items-center gap-1 text-xs">
      <BookCheck className="size-3.5 shrink-0" aria-hidden />
      <span className="min-w-0 break-words">
        {t.rich("knowledgeAddedOn", {
          name: added.filename,
          dated: added.added_at ? "yes" : "no",
          date: added.added_at
            ? new Date(added.added_at).toLocaleDateString(locale, {
                month: "short",
                day: "numeric",
              })
            : "",
          link: (chunks) => (
            <Link
              href={`${ROUTES.RAG_DETAIL(added.knowledge_base_id)}?tab=documents`}
              className="underline underline-offset-4"
            >
              {chunks}
            </Link>
          ),
        })}
      </span>
    </span>
  );
}

/**
 * What the agent's column holds that its skills fix: an answer can fail criteria of
 * both, so the sort before an attempt keeps them together, and the latest checked
 * attempt names the still-failing criteria the helper put down to a skill.
 */
function HeldBySkills({ session, locale }: { session: Improvement; locale: string }) {
  const t = useTranslations("improvement");
  const checked = [...session.iterations].reverse().find((round) => round.verdict !== null);
  const totals = criteriaTotals(checked);
  if (!totals || totals.held === 0) return null;
  return (
    <p className="text-muted-foreground text-sm">
      {t("heldBySkillNote", {
        count: totals.held,
        skills: new Intl.ListFormat(locale, { type: "conjunction" }).format(totals.skills),
      })}
    </p>
  );
}
