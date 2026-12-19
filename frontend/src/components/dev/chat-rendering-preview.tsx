"use client";

import { useState, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";

import { AgentPicker } from "@/components/chat/agent-picker";
import { MessageItem } from "@/components/chat/message-item";
import { QuestionTurnCard } from "@/components/chat/question-turn-card";
import { RoutineResult } from "@/components/chat/tool-results/routine";
import { ToolCallCard } from "@/components/chat/tool-call-card";
import { ConversationVisualsProvider } from "@/components/chat/visual-panel";
import { ThemeToggle } from "@/components/theme";
import { ApprovalsTab } from "@/components/runs/approvals-tab";
import { StepApprovalRow, WorkflowApprovalsCard } from "@/components/runs/workflow-approvals-card";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { Button } from "@/components/ui/button";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";

import {
  auditAgent,
  auditMessages,
  auditRoutine,
  auditTools,
  invalidChartMessage,
} from "./chat-rendering-fixtures";

const servers = [{ name: "Queue", url: "https://example.com", prefix: "queue" }];
const messages = Object.values(auditMessages);
const assigned: WorkflowApprovalRead = {
  id: "approval",
  workflow_id: "handoff",
  workflow_name: "Shift handoff",
  workflow_run_id: "handoff-run",
  node_run_id: "confirm-owner",
  title: "Send the handoff to Support?",
  details: "Review the proposed handoff before it goes to the queue.",
  approver_user_ids: ["fixture-user"],
  approver_group_ids: [],
  can_decide: true,
  status: "pending",
  expires_at: null,
  decided_at: null,
  decided_by_user_id: null,
  note: null,
  created_at: "2026-10-19T10:15:00Z",
  editable: true,
  proposal: "Please confirm ownership of the two remaining support items.",
  proposal_format: "text",
  proposal_label: "Handoff message",
  final: null,
  edited: false,
  choices: [],
  choice: null,
};

function Example({ id, children }: { id: string; children: ReactNode }) {
  return (
    <article data-example={id} className="min-w-0 space-y-3 rounded-xl border p-3 sm:p-5">
      <h2 className="text-muted-foreground text-xs font-medium">{id}</h2>
      {children}
    </article>
  );
}

/** A dev-only gallery. All turns and tool results are fixed fixtures. */
export function ChatRenderingPreview() {
  const example = useSearchParams().get("example");
  const routineOnly = example === "routine-create";
  const [routineOpen, setRoutineOpen] = useState(routineOnly);
  const routineDialog = routineOpen && (
    <TriggerFormDialog agentId={auditAgent.id} open onOpenChange={setRoutineOpen} />
  );
  if (routineOnly) return <main id="main">{routineDialog}</main>;
  if (example === "invalid-chart" || example === "approval-queue") {
    return (
      <main id="main" className="mx-auto w-full max-w-3xl p-3 sm:p-6">
        <Example id={example}>
          {example === "invalid-chart" ? (
            <MessageItem message={invalidChartMessage} agent={auditAgent} latest />
          ) : (
            <>
              <WorkflowApprovalsCard />
              <ApprovalsTab
                period={{ preset: "7d", from: "2026-10-19", to: "2026-10-25" }}
                onFocusRun={() => undefined}
                includeToolApprovals={false}
              />
            </>
          )}
        </Example>
      </main>
    );
  }
  return (
    <main id="main" className="mx-auto w-full max-w-3xl space-y-4 p-3 sm:p-6">
      <header className="flex items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Chat rendering fixtures</h1>
        <ThemeToggle />
      </header>
      {Object.entries(auditMessages).map(([id, message]) => (
        <Example key={id} id={id}>
          <ConversationVisualsProvider
            messages={messages}
            conversationId={message.conversationId ?? null}
          >
            <MessageItem
              message={message}
              agent={message.role === "assistant" ? auditAgent : undefined}
              latest
            />
          </ConversationVisualsProvider>
        </Example>
      ))}
      {Object.entries(auditTools).map(([id, tool]) => (
        <Example key={id} id={id}>
          <ToolCallCard toolCall={tool} mcpServers={servers} />
        </Example>
      ))}
      <Example id="live-question">
        <QuestionTurnCard
          calls={[]}
          interaction={{
            id: "handoff-destination",
            messageId: "question",
            toolCallIds: [],
            questions: [
              {
                question: "Which queue should get the update?",
                options: [
                  { label: "Support", description: "Customer questions" },
                  { label: "Operations", description: "Internal requests" },
                ],
                allowCustom: true,
              },
            ],
            submitting: false,
            disabled: false,
            onAnswer: () => undefined,
          }}
        />
      </Example>
      <Example id="routine-result">
        <RoutineResult routine={auditRoutine} />
      </Example>
      <Example id="workflow-approval">
        <StepApprovalRow approval={assigned} deciding={false} onDecide={() => undefined} />
      </Example>
      <Example id="routine-picker">
        <AgentPicker />
      </Example>
      <Example id="routine-create">
        <Button onClick={() => setRoutineOpen(true)}>Open routine form</Button>
        {routineDialog}
      </Example>
    </main>
  );
}
