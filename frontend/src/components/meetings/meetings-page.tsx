"use client";

import { useState } from "react";
import { Plus, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { Button, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { useUrlState } from "@/hooks/use-url-state";
import { usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";
import { MeetingAccountDialog } from "./meeting-account-dialog";
import { FileRemovals } from "./file-removal";
import { MeetingList } from "./meeting-list";
import { SendBotDialog } from "./send-bot-dialog";
import { UpcomingCalls } from "./upcoming-calls";

const CALENDAR = "calendar";

/**
 * Meetings (#2093): the calls the person's bots attended, and under Calendar the
 * calls coming up on their own calendars with the bot due for each.
 */
export function MeetingsPage() {
  const t = useTranslations("meetings");
  const [tab, setTab] = useUrlState("tab");
  const { can } = usePermissions();
  const admin = can(Perm.orgSettings);
  const [managing, setManaging] = useState(false);
  const [sending, setSending] = useState(false);

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("title")}
        description={t("description")}
        secondaryActions={
          admin && (
            <Button variant="outline" onClick={() => setManaging(true)}>
              <Settings2 className="size-4" />
              {t("account.title")}
            </Button>
          )
        }
        actions={
          <Button onClick={() => setSending(true)} data-tour="meetings-send">
            <Plus className="h-4 w-4" />
            {t("sendBot")}
          </Button>
        }
      />
      <Tabs
        value={tab === CALENDAR ? CALENDAR : "meetings"}
        onValueChange={(value) => setTab(value === CALENDAR ? CALENDAR : null)}
        className="flex flex-1 flex-col"
      >
        <TabsList className="self-start">
          <TabsTrigger value="meetings">{t("tabs.meetings")}</TabsTrigger>
          <TabsTrigger value={CALENDAR} data-tour="meetings-calendar-tab">
            {t("tabs.calendar")}
          </TabsTrigger>
        </TabsList>
        <TabsContent value="meetings" className="flex flex-1 flex-col space-y-4">
          <FileRemovals />
          <MeetingList />
        </TabsContent>
        <TabsContent value={CALENDAR} className="flex flex-1 flex-col">
          <UpcomingCalls />
        </TabsContent>
      </Tabs>
      {admin && managing && <MeetingAccountDialog onClose={() => setManaging(false)} />}
      {sending && <SendBotDialog onClose={() => setSending(false)} />}
    </div>
  );
}
