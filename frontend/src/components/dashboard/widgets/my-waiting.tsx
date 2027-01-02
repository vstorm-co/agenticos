"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

import { AvatarFace } from "@/components/ui/avatar-face";
import { useWaitingInbox } from "@/hooks/use-waiting-inbox";
import { WaitingRows } from "../waiting-rows";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 5;

/** The first things waiting for the person, answered here; the Inbox holds the rest. */
export function MyWaitingWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.myDay");
  const tDone = useTranslations("dashboard.widgets.my-waiting.empty");
  const { inbox, count, isLoading } = useWaitingInbox();

  // Something waited while this was open, so an empty list is work just finished.
  const [answered, setAnswered] = useState(false);
  if (count > 0 && !answered) setAnswered(true);

  return (
    <WidgetFrame
      title={title}
      suffix={count > SHOWN ? count : null}
      seeAll={seeAll}
      seeAllLabel={t("openInbox")}
      options={options}
    >
      {count > 0 ? (
        <WaitingRows limit={SHOWN} inbox={inbox} />
      ) : isLoading ? (
        <WidgetSkeleton rows={3} />
      ) : answered ? (
        <div className="m-auto flex flex-col items-center gap-3 py-4 text-center text-sm">
          <span data-all-done className="size-14">
            <AvatarFace seed="agenticos" mood="done" background={false} />
          </span>
          {tDone("title")}
        </div>
      ) : (
        <WidgetEmpty widget="my-waiting" />
      )}
    </WidgetFrame>
  );
}
