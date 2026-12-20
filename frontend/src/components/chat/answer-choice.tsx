"use client";

import { AppWindow, ArrowUpRight, LockKeyhole } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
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
  const { can } = usePermissions();
  const draft = useCreateAppDraft();
  if (!can(Perm.artifactsCreate)) return null;
  const snapshot = choiceDraft(spec, values);
  const current = snapshot && draft.variables?.content === snapshot.content;
  const saved = current && draft.data;
  return (
    <div
      data-tour="chat-choice"
      className="border-foreground/10 mt-3 flex flex-wrap items-center justify-between gap-2 border-t pt-3"
    >
      <span className="text-muted-foreground flex items-center gap-1.5 text-xs">
        <LockKeyhole className="size-3.5" aria-hidden />
        {t("private")}
      </span>
      {saved ? (
        <Button asChild size="sm" variant="outline" className="max-md:min-h-10">
          <Link
            href={appLinkFromChat(
              ROUTES.ARTIFACT_DETAIL(saved.id),
              `/chat?id=${encodeURIComponent(conversationId)}`,
            )}
          >
            {t("open")} <ArrowUpRight aria-hidden />
          </Link>
        </Button>
      ) : (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="max-md:min-h-10"
          loading={draft.isPending}
          disabled={!snapshot}
          onClick={() => snapshot && draft.mutate(snapshot)}
        >
          <AppWindow aria-hidden /> {t("save")}
        </Button>
      )}
      {current && draft.isError && (
        <p role="alert" className="text-destructive-ink w-full text-sm">
          {t("failed")}
        </p>
      )}
    </div>
  );
}

function ChoiceBody({
  spec,
  storageKey,
  conversationId,
}: {
  spec: ChoiceSpec;
  storageKey?: string;
  conversationId?: string;
}) {
  const [values, change] = useAnswerPreference(storageKey, (stored) => initialValues(spec, stored));
  return (
    <>
      {spec.type === "allocation" ? (
        <Allocation spec={spec} values={values} change={change} />
      ) : (
        <Offers spec={spec} values={values} change={change} />
      )}
      {conversationId && <SaveChoice spec={spec} values={values} conversationId={conversationId} />}
    </>
  );
}

export function AnswerChoice({ spec, start }: { spec: ChoiceSpec; start: number }) {
  const { renderKey, storageKey, conversationId } = useAnswerBlock("choice", start);
  return (
    <ChoiceBody
      key={renderKey}
      spec={spec}
      storageKey={storageKey}
      conversationId={conversationId}
    />
  );
}
