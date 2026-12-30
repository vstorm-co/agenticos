"use client";

import { useTranslations } from "next-intl";
import { FlaskConical } from "lucide-react";

import { cn } from "@/lib/utils";
import type { TestReport } from "@/lib/test-report";
import { ResultCard, ResultHeader, ResultMark, ResultRow, ResultRows } from "./result-card";

/** Past this the squares are wallpaper, and the sentence says it better. */
const LIGHTS = 120;

/** The tests an agent ran, a square each, with the ones that failed named below. */
export function TestsResult({ report }: { report: TestReport }) {
  const t = useTranslations("chat.resultCards");
  const { passed, failed, failures } = report;
  const count = passed + failed;
  return (
    <ResultCard label={t("tests.title")}>
      <ResultHeader
        mark={<ResultMark icon={FlaskConical} />}
        title={t("tests.passed", { passed, count })}
      />
      {count <= LIGHTS && (
        <ul aria-hidden className="flex flex-wrap gap-1.5 px-4 pb-4">
          {Array.from({ length: count }, (_, index) => (
            <li
              key={index}
              data-test-light
              style={{ animationDelay: `${index * 14}ms` }}
              className={cn(
                "size-3 rounded-[3px]",
                index < passed ? "bg-success" : "bg-destructive",
              )}
            />
          ))}
        </ul>
      )}
      {failures.length > 0 && (
        <ResultRows>
          {failures.map((name) => (
            <ResultRow key={name}>
              <span aria-hidden className="bg-destructive size-2 shrink-0 rounded-full" />
              <span className="min-w-0 flex-1 font-mono text-xs wrap-anywhere">{name}</span>
            </ResultRow>
          ))}
        </ResultRows>
      )}
    </ResultCard>
  );
}
