"use client";

import { useState, type FormEvent } from "react";
import { ArrowRight } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button } from "@/components/ui";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { useAuth } from "@/hooks";
import type { useQuickAccess } from "@/hooks/use-quick-access";
import { choices, type CatalogItem } from "@/lib/explore";
import { taskScore } from "@/lib/listed-results";
import { cn } from "@/lib/utils";
import type { Agent } from "@/types/agents";
import styles from "./task-finder.module.css";

const SHOWN = 3;
const CHIPS = 4;

type AgentItem = CatalogItem & { agent: Agent };

const isAgent = (item: CatalogItem): item is AgentItem => item.agent !== undefined;

/** Agents that say they do what the person typed, best first. */
export function agentsForTask(items: AgentItem[], task: string): AgentItem[] {
  return items
    .map((item) => ({
      item,
      score: taskScore(
        task,
        item.name,
        item.description,
        ...(item.agent.tags ?? []),
        ...(item.agent.categories ?? []),
        ...(item.agent.starters ?? []),
      ),
    }))
    .filter(({ score }) => score > 0)
    .sort((a, b) => b.score - a.score || a.item.name.localeCompare(b.item.name))
    .map(({ item }) => item);
}

/**
 * Explore's opening: what the person wants done, before a list of names.
 *
 * What they type is matched against what each agent says about itself, and the
 * agent they pick opens with those words waiting in its message box. Before that,
 * the agents of the person's own departments, then the ones they already use.
 */
export function TaskFinder({
  items,
  shortcuts,
}: {
  items: CatalogItem[];
  shortcuts: ReturnType<typeof useQuickAccess>;
}) {
  const t = useTranslations("explore.finder");
  const { user } = useAuth();
  const ask = useAskAgenticOS();
  const [draft, setDraft] = useState("");
  const [task, setTask] = useState("");
  const agents = items.filter(isAgent);
  if (agents.length === 0) return null;
  const name = user?.full_name?.trim().split(/\s+/)[0];
  const department = agents.flatMap((item) => item.departments)[0];
  const topics = choices(agents.flatMap((item) => item.agent.categories ?? [])).slice(0, CHIPS);
  const mine = (item: AgentItem) =>
    Number(item.departments.length > 0) * 4 +
    Number(shortcuts.pinned.includes(item.key)) * 2 +
    Number(shortcuts.recent.includes(item.key));
  const recommended = [...agents].sort((a, b) => mine(b) - mine(a) || a.name.localeCompare(b.name));
  const found = task ? agentsForTask(agents, task) : recommended;
  const find = (text: string) => {
    setDraft(text);
    setTask(text.trim());
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    find(draft);
  };
  return (
    <div className="space-y-6 max-md:space-y-4">
      <form onSubmit={submit} className={styles.panel}>
        <label htmlFor="explore-task" className="block text-xl font-semibold tracking-tight">
          {name ? t("titleNamed", { name }) : t("title")}
        </label>
        <div className={cn(styles.field, "mt-4")}>
          <input
            id="explore-task"
            value={draft}
            maxLength={500}
            placeholder={t("placeholder")}
            onChange={(event) => {
              setDraft(event.target.value);
              if (!event.target.value.trim()) setTask("");
            }}
          />
          <Button type="submit" size="lg" className="shrink-0 rounded-2xl" disabled={!draft.trim()}>
            <span className="max-sm:sr-only">{t("find")}</span>
            <ArrowRight className="sm:hidden" aria-hidden />
          </Button>
        </div>
        {topics.length > 1 && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {topics.map((topic) => (
              <button key={topic} type="button" className={styles.chip} onClick={() => find(topic)}>
                {topic}
              </button>
            ))}
          </div>
        )}
      </form>
      <section aria-labelledby="explore-found" aria-live="polite">
        <h2 id="explore-found" className="mb-3 text-[15px] font-semibold">
          {task
            ? t(found.length ? "matches" : "noMatch")
            : department
              ? t("recommendedFor", { department })
              : t("recommended")}
        </h2>
        {found.length > 0 ? (
          <ul className="grid gap-3 md:grid-cols-3 md:gap-4">
            {found.slice(0, SHOWN).map((item) => (
              <Suggested
                key={item.key}
                item={item}
                task={task}
                onOpen={() => shortcuts.visit(item.key)}
              />
            ))}
          </ul>
        ) : (
          <Button variant="secondary" onClick={() => ask(task)}>
            {t("askAgenticOS")}
          </Button>
        )}
      </section>
    </div>
  );
}

function Suggested({ item, task, onOpen }: { item: AgentItem; task: string; onOpen: () => void }) {
  const t = useTranslations("explore");
  const ask = useAskAgenticOS();
  const { agent } = item;
  const starter = agent.starters?.[0];
  const question = task || starter || "";
  const label = task || !starter ? t("chat") : agent.starter_titles?.[starter]?.trim() || starter;
  const audience = item.departments.length ? item.departments : item.groups;
  return (
    <li className="bg-card flex min-w-0 flex-col gap-3 rounded-2xl border p-4">
      <div className="flex min-w-0 items-center gap-3 md:block">
        <AgentAvatar
          agentId={agent.id}
          slug={agent.slug}
          hasAvatar={agent.has_avatar}
          colorSlot={agent.avatar_color}
          size="lg"
        />
        <div className="min-w-0 md:mt-3">
          <h3 className="truncate font-semibold">{item.name}</h3>
          {item.description && (
            <p className="text-muted-foreground line-clamp-2 text-sm">{item.description}</p>
          )}
        </div>
      </div>
      <button
        type="button"
        aria-label={t("finder.start", { name: item.name, question: label })}
        onClick={() => {
          onOpen();
          ask(question, agent.id);
        }}
        className="bg-muted/70 hover:bg-muted focus-visible:ring-ring mt-auto flex min-h-11 items-center gap-2 rounded-xl px-3 py-2 text-start text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="line-clamp-2 min-w-0 flex-1">{label}</span>
        <ArrowRight className="size-4 shrink-0 rtl:rotate-180" aria-hidden />
      </button>
      <p className="text-muted-foreground truncate text-xs">
        {audience.join(", ") || t(item.organization ? "organization" : "direct")}
      </p>
    </li>
  );
}
