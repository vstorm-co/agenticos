"use client";

import type { ReactNode } from "react";
import { AppWindow, ArrowUpRight, Ellipsis } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import {
  Button,
  IconButton,
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
} from "@/components/ui";
import { useCreateAppDraft } from "@/hooks/use-create-app-draft";
import { usePermissions } from "@/hooks/use-permissions";
import { appLinkFromChat } from "@/lib/app-return";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

import { useAnswerBlock, useAnswerPreference } from "./use-answer-preference";
import { choiceDraft, initialValues, type ChoiceSpec } from "./answer-choice-model";
import { Allocation, Offers } from "./answer-choice-controls";

function SaveChoice({
  spec,
  values,
  conversationId,
}: {
  spec: ChoiceSpec;
  values: number[];
  conversationId: string;
}) {
  const t = useTranslations("chatChoices");
  const a = useTranslations("artifacts");
  const { can } = usePermissions();
  const draft = useCreateAppDraft();
  if (!can(Perm.artifactsCreate)) return null;
  const snapshot = choiceDraft(spec, values);
  const current = snapshot && draft.variables?.content === snapshot.content;
  const saved = current && draft.data;
  return (
    <>
      {saved ? (
        <Button
          asChild
          size="sm"
          variant="ghost"
          className="size-8 rounded-full p-0 max-md:size-10"
        >
          <Link
            aria-label={t("open")}
            title={t("open")}
            href={appLinkFromChat(
              ROUTES.ARTIFACT_DETAIL(saved.id),
              `/chat?id=${encodeURIComponent(conversationId)}`,
            )}
          >
            <ArrowUpRight aria-hidden />
          </Link>
        </Button>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <IconButton
              data-tour="chat-choice"
              aria-label={a("moreActions")}
              className="size-8 rounded-full max-md:size-10"
            >
              <Ellipsis />
            </IconButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" data-phone-actions>
            <DropdownMenuItem
              disabled={!snapshot || draft.isPending}
              onSelect={() => snapshot && draft.mutate(snapshot)}
            >
              <AppWindow aria-hidden /> {t("save")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {current && draft.isError && (
        <p role="alert" className="text-destructive-ink w-full text-sm">
          {t("failed")}
        </p>
      )}
    </>
  );
}

interface ChoiceProps {
  spec: ChoiceSpec;
  controls: ReactNode;
  showCode: boolean;
}

function ChoiceBody({
  spec,
  controls,
  showCode,
  storageKey,
  conversationId,
}: ChoiceProps & { storageKey?: string; conversationId?: string }) {
  const [values, change] = useAnswerPreference(storageKey, (stored) => initialValues(spec, stored));
  const pair = spec.type === "allocation" && spec.items.length === 2;
  return (
    <>
      <div className="flex flex-wrap items-center gap-1 px-3 py-2">
        <div className="min-w-0 flex-1 ps-1 text-sm font-medium [overflow-wrap:anywhere]">
          {!pair && spec.title}
          {spec.type === "allocation" && (
            <span className="text-muted-foreground ms-2 inline-block text-xs tabular-nums">
              {spec.total} {spec.unit}
            </span>
          )}
        </div>
        {controls}
        {conversationId && (
          <SaveChoice spec={spec} values={values} conversationId={conversationId} />
        )}
      </div>
      <div hidden={showCode} className="px-4 pt-1 pb-4">
        {spec.type === "allocation" ? (
          <Allocation spec={spec} values={values} change={change} />
        ) : (
          <Offers spec={spec} values={values} change={change} />
        )}
      </div>
    </>
  );
}

export function AnswerChoice({ start, ...props }: ChoiceProps & { start: number }) {
  const { renderKey, storageKey, conversationId } = useAnswerBlock("choice", start);
  return (
    <ChoiceBody
      key={renderKey}
      {...props}
      storageKey={storageKey}
      conversationId={conversationId}
    />
  );
}
