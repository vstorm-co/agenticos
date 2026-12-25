"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { SquareTerminal } from "lucide-react";

import { Button } from "@/components/ui";
import type { PythonFigures } from "@/lib/python-figures";
import { MarkdownContent } from "../markdown-content";
import { ResultCard, ResultFooter, ResultHeader, ResultMark } from "./result-card";

/** What a script worked out, as bars, with the script one press away. */
export function PythonResult({ figures, code }: { figures: PythonFigures; code: string | null }) {
  const t = useTranslations("chat.resultCards");
  const locale = useLocale();
  const [shown, setShown] = useState(false);
  const number = (value: number) =>
    new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value);
  const top = Math.max(...figures.rows.map((row) => row.value));
  const title = figures.result === null ? t("python.title") : number(figures.result);
  return (
    <ResultCard label={t("python.title")}>
      <ResultHeader
        mark={<ResultMark icon={SquareTerminal} />}
        title={title}
        subtitle={figures.result === null ? undefined : t("python.title")}
      />
      <dl className="grid grid-cols-[minmax(0,auto)_minmax(3rem,1fr)_auto] items-center gap-x-3 gap-y-2.5 border-t px-4 py-4 text-sm">
        {figures.rows.map((row, index) => (
          <div key={`${index}:${row.label}`} className="contents">
            <dt className="max-w-44 truncate" title={row.label}>
              {row.label}
            </dt>
            <dd className="bg-muted h-2 overflow-hidden rounded-full" aria-hidden>
              <span
                className="bg-foreground block h-full rounded-full"
                style={{ width: `${top > 0 ? (row.value / top) * 100 : 0}%` }}
              />
            </dd>
            <dd className="text-right font-medium tabular-nums">{number(row.value)}</dd>
          </div>
        ))}
      </dl>
      {code && (
        <ResultFooter>
          <Button
            size="sm"
            variant="secondary"
            aria-expanded={shown}
            onClick={() => setShown(!shown)}
          >
            {t(shown ? "python.hide" : "python.show")}
          </Button>
        </ResultFooter>
      )}
      {code && shown && (
        <div className="max-h-80 scrollbar-thin overflow-auto border-t px-4 py-3 text-sm">
          <MarkdownContent content={"```python\n" + code + "\n```"} bareCode />
        </div>
      )}
    </ResultCard>
  );
}
