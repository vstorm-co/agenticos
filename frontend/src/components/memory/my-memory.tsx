"use client";

import { useState } from "react";
import { Boxes, Brain } from "lucide-react";
import { DocumentIcon as Files } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";
import { Button, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { usePermissions } from "@/hooks/use-permissions";
import { useOrgStore } from "@/stores";
import { MyClaims } from "./my-claims";
import { MemoryOperations } from "./memory-operations";
import { MyNotes } from "./my-notes";
import { ManualClaimButton, ManualNoteButton } from "./manual-memory";
import {
  MemoryObjectLibrary,
  SharedMemoryClaims,
  SharedMemoryNotes,
} from "./memory-object-library";
import type { MemoryLibrary } from "@/lib/memory-api";

export function MyMemory({
  initialObject,
  initialLibrary,
}: {
  initialObject?: string;
  initialLibrary?: MemoryLibrary;
}) {
  const org = useOrgStore((state) => state.activeOrgId);
  const [entryOrg] = useState(org);
  const object = entryOrg === org ? initialObject : undefined;
  const objectLibrary = entryOrg === org ? initialLibrary : undefined;
  return (
    <MemoryWorkspace
      // A new target opens afresh: "Open object" from a note on this page
      // changes only the query, and the workspace would keep showing Notes.
      key={`${org}|${objectLibrary ?? ""}|${object ?? ""}`}
      initialObject={object}
      initialLibrary={objectLibrary}
    />
  );
}

function MemoryWorkspace({
  initialObject,
  initialLibrary,
}: {
  initialObject?: string;
  initialLibrary?: MemoryLibrary;
}) {
  const t = useTranslations("pages.memory.browser");
  const libraryText = useTranslations("pages.memory.library");
  const operationsText = useTranslations("pages.memory.operations");
  const [operations, setOperations] = useState(false);
  const [library, setLibrary] = useState<MemoryLibrary>(initialLibrary ?? "personal");
  const [view, setView] = useState<MemoryView>(initialObject ? "objects" : "memories");
  const [linkedObject, setLinkedObject] = useState(initialObject);
  const permissions = usePermissions();
  const canViewShared = permissions.can("context:view");
  const canShare = permissions.scopeOf?.("context:edit") === "all";

  const activeLibrary = canViewShared ? library : "personal";
  const can = permissions.can;
  const canViewAgents = can("agents:view");
  const { agents } = useAgents({ includeArchived: true, enabled: canViewAgents });
  const visibleAgents = canViewAgents ? agents : [];
  const isOwner = activeLibrary === "organization" && permissions.role === "owner";
  const pickLibrary = (next: MemoryLibrary) => {
    setLibrary(next);
    setLinkedObject(undefined);
  };
  return (
    <Tabs
      value={view}
      onValueChange={(next) => setView(next as MemoryView)}
      className="flex min-h-0 flex-1 flex-col gap-4"
    >
      {/* One row: what to look at on the left, whose and what to add on the
          right. Scope, view and sub-view used to be three stacked rows of
          tabs and pills, each a level to read before the list. */}
      <div className="flex flex-wrap items-center gap-2">
        <TabsList data-tour="memory-views" aria-label={t("viewLabel")} className="w-fit shrink-0">
          <TabsTrigger value="memories" data-tour="memory-claims-tab">
            <Brain className="size-4" aria-hidden />
            {t("memories")}
          </TabsTrigger>
          <TabsTrigger value="objects">
            <Boxes className="size-4" aria-hidden />
            {libraryText("objects")}
          </TabsTrigger>
          <TabsTrigger value="notes">
            <Files className="size-4" aria-hidden />
            {t("notes")}
          </TabsTrigger>
        </TabsList>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {canViewShared && (
            <div
              role="group"
              aria-label={libraryText("scopeLabel")}
              className="bg-muted flex rounded-lg p-0.5"
            >
              {(["personal", "organization"] as const).map((scope) => (
                <Button
                  key={scope}
                  size="sm"
                  variant="ghost"
                  aria-pressed={activeLibrary === scope}
                  className="aria-pressed:bg-background h-7 rounded-md px-2.5 aria-pressed:shadow-sm"
                  onClick={() => pickLibrary(scope)}
                >
                  {libraryText(scope)}
                </Button>
              ))}
            </div>
          )}
          {isOwner && (
            <Button
              size="sm"
              variant="outline"
              aria-expanded={operations}
              onClick={() => setOperations(!operations)}
            >
              {operationsText("title")}
            </Button>
          )}
          {view === "memories" && (activeLibrary === "personal" || canShare) && (
            <ManualClaimButton key={activeLibrary} library={activeLibrary} />
          )}
          {view === "notes" &&
            ((activeLibrary === "personal" && visibleAgents.length > 0) ||
              (activeLibrary === "organization" && canShare)) && (
              <ManualNoteButton
                key={activeLibrary}
                library={activeLibrary}
                agents={visibleAgents}
              />
            )}
        </div>
      </div>
      {operations && isOwner && <MemoryOperations />}
      <TabsContent value="memories" className="mt-0 flex min-h-0 flex-1 flex-col">
        {activeLibrary === "personal" ? (
          <MyClaims agents={visibleAgents} canShare={canShare} />
        ) : (
          <SharedMemoryClaims />
        )}
      </TabsContent>
      <TabsContent value="objects" className="mt-0 flex min-h-0 flex-1 flex-col">
        <MemoryObjectLibrary
          key={activeLibrary}
          library={activeLibrary}
          initialObject={activeLibrary === initialLibrary ? linkedObject : undefined}
        />
      </TabsContent>
      <TabsContent value="notes" className="mt-0 flex min-h-0 flex-1 flex-col">
        {activeLibrary === "personal" ? (
          <MyNotes agents={visibleAgents} canShare={canShare} />
        ) : (
          <SharedMemoryNotes />
        )}
      </TabsContent>
    </Tabs>
  );
}

type MemoryView = "memories" | "objects" | "notes";
