"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Boxes, Brain } from "lucide-react";
import { DocumentIcon as Files } from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";
import { Button, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { usePermissions } from "@/hooks/use-permissions";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { ListFilters } from "@/components/ui/list-filters";
import { useOrgStore } from "@/stores";
import { coversOrganization, Perm } from "@/types/permissions";
import { MyClaims } from "./my-claims";
import { MemoryOperations } from "./memory-operations";
import { MyNotes } from "./my-notes";
import { ManualClaimButton, ManualNoteButton } from "./manual-memory";
import {
  MemoryObjectLibrary,
  SharedMemoryClaims,
  SharedMemoryNotes,
} from "./memory-object-library";
import { getMemoryObjects, type MemoryLibrary } from "@/lib/memory-api";
import { qk } from "@/lib/query-keys";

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
  const canViewShared = coversOrganization(permissions.scopeOf(Perm.contextView));
  const canShare = permissions.scopeOf?.("context:edit") === "all";

  const activeLibrary = canViewShared ? library : "personal";
  const can = permissions.can;
  const canViewAgents = can("agents:view");
  const { agents } = useAgents({ includeArchived: true, enabled: canViewAgents });
  const visibleAgents = canViewAgents ? agents : [];
  const isOwner = activeLibrary === "organization" && permissions.role === "owner";
  // Objects (people, companies, projects) appear once memories name them; before that
  // the tab is an empty page to wonder about. Same query the library's first page reads.
  const org = useOrgStore((state) => state.activeOrgId) ?? "current";
  const objects = useQuery({
    queryKey: [...qk.memory.all(org), "objects", activeLibrary, "", "all", null],
    queryFn: () => getMemoryObjects(activeLibrary, "", "all", null),
  });
  const phone = usePhoneLayout();
  const showObjects = view === "objects" || (objects.data?.items.length ?? 0) > 0;
  const pickLibrary = (next: MemoryLibrary) => {
    setLibrary(next);
    setLinkedObject(undefined);
  };
  const scopes = (
    <div
      role="group"
      data-view-switch
      aria-label={libraryText("scopeLabel")}
      className="bg-muted flex rounded-lg p-0.5"
    >
      {(["personal", "organization"] as const).map((scope) => (
        <Button
          key={scope}
          size="sm"
          variant="ghost"
          aria-pressed={activeLibrary === scope}
          className="aria-pressed:bg-background h-7 rounded-md px-3 aria-pressed:shadow-sm max-md:h-11 max-md:flex-1"
          onClick={() => pickLibrary(scope)}
        >
          {libraryText(scope)}
        </Button>
      ))}
    </div>
  );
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
          {showObjects && (
            <TabsTrigger value="objects">
              <Boxes className="size-4" aria-hidden />
              {libraryText("objects")}
            </TabsTrigger>
          )}
          <TabsTrigger value="notes">
            <Files className="size-4" aria-hidden />
            {t("notes")}
          </TabsTrigger>
        </TabsList>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {canViewShared &&
            (phone ? (
              <ListFilters active={Number(activeLibrary === "organization")}>{scopes}</ListFilters>
            ) : (
              scopes
            ))}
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
