"use client";

import { useOwnSession } from "@/hooks/use-own-session";
import { listedInTurn } from "@/lib/listed-results";
import { leadingPassage, type SourceItem } from "@/lib/chat-sources";
import { pythonFigures } from "@/lib/python-figures";
import { testReport } from "@/lib/test-report";
import { toolLookupName } from "@/lib/tool-identity";
import type { ToolCall } from "@/types";
import { ListedAgents } from "./listed-agents";
import { ListedRoutines } from "./listed-routines";
import { PassageResult } from "./passage-result";
import { PythonResult } from "./python-result";
import { TestsResult } from "./tests-result";

/**
 * What an answer rests on: the figures a script worked out, the passage it quotes,
 * and the agents and routines it lists.
 */
export function AnswerResults({
  calls,
  sources,
  answer,
}: {
  calls: ToolCall[];
  sources: SourceItem[];
  answer: string;
}) {
  const own = useOwnSession();
  // The last script is the one the answer was written from; earlier ones are its drafts.
  const script = calls.findLast(
    (call) =>
      toolLookupName(call) === "run_python" && call.status === "completed" && !call.ui_visibility,
  );
  const figures = typeof script?.result === "string" ? pythonFigures(script.result) : null;
  // A number in the answer already opens its passage there; a card would say it twice.
  const cited = /\[\d+\]/.test(answer);
  const passage = own && !cited ? leadingPassage(sources, answer) : null;
  // The last run is what the work came to; the ones before it are how it got there.
  const tests = calls
    .filter((call) => toolLookupName(call) === "execute" && call.status === "completed")
    .map((call) => (typeof call.result === "string" ? testReport(call.result) : null))
    .findLast((report) => report !== null);
  const { agents, routines } = own ? listedInTurn(calls) : {};
  if (!figures && !tests && !passage && !agents && !routines) return null;
  return (
    <div className="mt-1 space-y-2 empty:hidden">
      {figures && (
        <PythonResult
          figures={figures}
          code={typeof script?.args.code === "string" ? script.args.code.trim() : null}
        />
      )}
      {tests && <TestsResult report={tests} />}
      {passage && <PassageResult source={passage} />}
      {agents && <ListedAgents listing={agents} answer={answer} />}
      {routines && <ListedRoutines listing={routines} answer={answer} />}
    </div>
  );
}
