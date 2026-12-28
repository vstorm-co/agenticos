"use client";

import { AgentAccessPage } from "@/components/agents/agent-access-page";
import { ArchiveImpactLine } from "@/components/agents/archive-impact";
import { ArchiveStopsCard } from "@/components/agents/archive-stops-card";
import { HousekeepingStrip, UsageCard } from "@/components/housekeeping";
import { AgentReview, useAgentFinding } from "@/components/agents/agent-review";
import { ExpensiveModelNotice } from "@/components/agents/expensive-model-notice";
import { useUnusedModels } from "@/components/agents/model-review";

import { MonetaryInput } from "@/components/money/monetary-input";
import { useMonetaryInputs } from "@/hooks/use-monetary-inputs";
import { useMoney } from "@/components/providers/currency-provider";

import { NATIVE_CHOICE } from "@/components/ui/control-styles";

import { canonicalJson, sameJson } from "@/lib/canonical-json";
import { AttachmentReaderSection } from "@/components/agents/attachment-reader-section";
import { BuildSection } from "@/components/agents/build-section";
import { MoreOptions } from "@/components/ui/more-options";
import { SectionPicker } from "@/components/ui/section-picker";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { useResourceCreation, mergeResourceChoices } from "@/components/agents/resource-creation";
import { use, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMcpOAuthOutcome } from "@/hooks/use-mcp-oauth-outcome";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import {
  SlidersHorizontal,
  Wrench,
  ShieldCheck,
  Archive,
  ArchiveRestore,
  Copy,
  Download,
  Pencil,
  FlaskConical,
  History,
  ImagePlus,
  Network,
  Plug,
  Trash2,
  TrendingUp,
  Upload,
  Radio,
  CalendarClock,
  RotateCcw,
  SearchX,
  UserPlus,
  X,
} from "lucide-react";
import {
  ChatIcon as MessageSquare,
  WorkflowIcon as Workflow,
} from "@/components/icons/product-icons";

import { PinAgentButton } from "@/components/agents/pin-agent-button";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ExportAgentDialog } from "@/components/agents/export-dialog";
import { StartImprovementDialog } from "@/components/improvement/start-improvement-dialog";
import { ImprovementHistory } from "@/components/improvement/improvement-history";
import {
  AgentMap,
  capabilityMark,
  MAP_ICONS,
  MAP_ITEM_ICONS,
  surfaceMark,
  type MapDelegate,
  type MapNode,
} from "@/components/agents/agent-map";
import { MODE_LABEL } from "@/components/agents/agent-map-nodes";
import { entryForConnection } from "@/lib/mcp-servers";
import { openPrimaryConversation } from "@/lib/primary-conversation-api";
import { askedToTest, readTestPanel, writeTestPanel } from "@/lib/test-panel-state";
import { toMapDelegates } from "@/components/agents/agent-map-tree";
import { AGENT_LABEL, AGENT_RING } from "@/components/agents/status-badge";
import { StatusRing } from "@/components/ui/status-ring";
import { RemoteChangeBanner } from "@/components/live-updates/remote-change-banner";
import { ContextHelp } from "@/components/ui/context-help";
import { InstructionsEditor } from "@/components/agents/instructions-editor";
import { PromptVariablesPanel } from "@/components/agents/prompt-variables-panel";
import { StartersPanel } from "@/components/agents/starters-panel";
import { runsAgents, usableForAgents } from "@/lib/model-profiles";
import { glideOrJump } from "@/lib/motion";
import { insertVariable } from "@/lib/variable-completion";
import { useAgentTabAttention } from "@/hooks/use-agent-tab-attention";
import { useArchiveImpact } from "@/hooks/use-agent-archive";
import { useRemoteDraft } from "@/hooks/use-remote-draft";
import { AssistantStrip } from "@/components/authoring/assistant-strip";
import { AlertsPanel } from "@/components/agents/alerts-panel";
import { LoopGuardFields } from "@/components/agents/loop-guard-fields";
import { ApprovalReviewerCard } from "@/components/agents/approval-reviewer-card";
import { ReviewersCard } from "@/components/agents/reviewers-card";
import { ToolCallJudgeCard } from "@/components/agents/tool-call-judge-card";
import { CodeModeField } from "@/components/agents/code-mode-field";
import { UnattendedApprovalField } from "@/components/agents/unattended-approval-field";
import { CapabilityWorkbench } from "@/components/agents/capability-workbench";
import type { AgentResources } from "@/components/agents/capability-resources";
import { A2aPanel } from "@/components/agents/a2a-panel";
import { EmbedsPanel } from "@/components/agents/embeds-panel";
import { ExposuresPanel } from "@/components/agents/exposures-panel";
import { TriggersPanel } from "@/components/triggers/triggers-panel";
import { BackgroundWork } from "@/components/agents/background-work";
import type { McpCatalogEntry } from "@/types/mcp";
import {
  ConnectOwnServerDialog,
  ConnectServerDialog,
  useConnectEntry,
  useSignInOwn,
} from "@/components/agents/connect-server-dialog";
import { hereForMcpOAuthReturn } from "@/lib/mcp-oauth";
import { McpToolPickerDialog } from "@/components/mcp/mcp-tool-picker-dialog";
import type { ToolPickerState } from "@/components/mcp/mcp-server-list-types";
import { McpServerPicker } from "@/components/agents/mcp-server-picker";
import { McpToolLoadNotice } from "@/components/agents/mcp-tool-load-notice";
import { StaleReferences } from "@/components/agents/stale-references";
import { ArchivedBindingsNote, ArchivedReferences } from "@/components/agents/archived-references";
import { withoutArchived } from "@/lib/agent-unbind";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { MetadataEditor } from "@/components/agents/metadata-editor";
import { ModelProfilePicker } from "@/components/agents/model-profile-picker";
import { ObservabilityCard } from "@/components/agents/observability-card";
import { VoiceCard } from "@/components/agents/voice-card";
import { ShippedUpdateDialog } from "@/components/agents/shipped-update-dialog";
import { PublishDialog } from "@/components/agents/publish-dialog";
import { PublishRefusal } from "@/components/agents/publish-refusal";
import { PublishState } from "@/components/agents/publish-state";
import { ModelSettingsForm } from "@/components/agents/model-settings-form";
import { AnswerFormatForm } from "@/components/agents/answer-format-form";
import { ThinkingSetting } from "@/components/agents/thinking-setting";
import { EnvironmentsPanel } from "@/components/agents/environments-panel";
import { useGuardedPromotion } from "@/components/agents/promotion-dialog";
import { useAgentEvalSuites } from "@/hooks/use-eval-suites";
import { DraftEvalNote } from "@/components/evals/draft-eval-note";
import { EvalsPanel } from "@/components/evals/evals-panel";
import { EvalSuitesCard } from "@/components/evals/suites/eval-suites-card";
import { useDraftEvalRuns, useEvalArmSpec, useRunsADataset } from "@/hooks/use-eval-runs";
import { StartEvalDialog } from "@/components/evals/start-eval-dialog";
import { TestPanel } from "@/components/agents/test-panel/test-panel";
import { useTestShortcut } from "@/components/agents/test-panel/use-test-shortcut";
import { VersionHistory } from "@/components/agents/version-history";
import { KnowledgeGapsPanel } from "@/components/knowledge-gaps/knowledge-gaps-panel";
import { gapStatus } from "@/lib/knowledge-gap-status";
import { AttentionDot } from "@/components/agents/attention-dot";
import { ImproveButton, ImproveLink } from "@/components/agents/improve-link";
import { PageHeader } from "@/components/dashboard/page-header";
import { useAudienceAccess } from "@/components/sharing/audience-chip";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/states";
import {
  ResourceUnavailable,
  RunsPermissionNotice,
} from "@/components/states/resource-unavailable";
import { SharingPanel } from "@/components/sharing/sharing-panel";
import {
  Badge,
  Button,
  buttonVariants,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  AvatarColorPicker,
  IconButton,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  MarkdownModeToggle,
  type MarkdownMode,
  Textarea,
  Alert,
  AlertDescription,
} from "@/components/ui";
import {
  useAgent,
  useAgentEnvironments,
  useAgents,
  useAgentVersion,
  useAgentVersions,
  useDraftBase,
  useCapabilityCatalog,
  usePromptVariables,
  useAgentCallers,
  useDelegationTree,
  useEmbeds,
  useExposures,
  useKnowledgeBases,
  useMcpCatalog,
  useMcpConnections,
  useModelProviders,
  useOrgMcpConnections,
  usePermissions,
  useSkills,
  useUrlState,
} from "@/hooks";
import { useUrlOverlay } from "@/hooks/use-url-state";
import {
  readSubagentsConfig,
  PERSONAL_CAPABILITIES,
  SANDBOX_ID,
  SUBAGENTS_ID,
  THINKING_ID,
  withCapability,
  withCapabilitySettings,
  enableMcpToolSearch,
  withContextFiles,
  withSkills,
  withVisuals,
  VISUALS_ID,
} from "@/lib/agent-spec";
import { useContextFiles } from "@/hooks/use-context";
import {
  useAgentArchivedConnections,
  useArchivedMcpConnections,
} from "@/hooks/use-mcp-connection-archive";
import type { SpecRefusal } from "@/hooks/use-agents";
import { ApiError, getErrorMessage, type FieldProblem } from "@/lib/api-error";
import { applySpecFix, type SpecFix } from "@/lib/spec-fixes";
import { toolsForBinding } from "@/lib/binding-tools";
import { ROUTES } from "@/lib/constants";
import { useAgentSelectionStore, useConversationStore } from "@/stores";
import { cn, setUrlParam } from "@/lib/utils";
import type { AgentSpec, CapabilityBindingSpec, McpServerRef } from "@/types/agents";
import type { OrgMcpConnectionRecord } from "@/lib/org-mcp-connections-api";
import { forSystemAgent, isSystemAgent } from "@/lib/system-agents";
// The module, not the `@/stores` barrel, which this page's tests stub in part.
import { useOnboardingStore } from "@/stores/onboarding-store";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { DIALOG_CANVAS, DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { applyMcpToolSelection, bindingKey } from "@/lib/mcp-servers";
import { notArchived } from "@/lib/knowledge-bases";

interface PageProps {
  params: Promise<{ id: string }>;
}

/**
 * What the tool picker opens with for one binding.
 *
 * The tools come from the connection's **last successful probe** rather than a
 * fresh one: probing dials out to a third party and is gated on
 * `connections:manage`, which an agent author need not hold (#1341).
 *
 * A connection nothing has probed yet has no catalogue, and a binding that
 * already names tools would then read "0 of 0 on" while its card says three -
 * so the names it holds stand in. They came from the server once, they are what
 * the agent is bound to, and they can at least be narrowed further without a
 * probe. The dialog says where to get the real list.
 */
function toolChoice(
  ref: McpServerRef,
  connection: OrgMcpConnectionRecord,
  name: string,
): ToolPickerState {
  const probed = connection.last_tools;
  const tools =
    probed ?? (ref.allowed_tools ?? []).map((tool) => ({ name: tool, description: "" }));
  return {
    scope: "organization",
    // The server's name, not the connection's: a binding to each person's own
    // account borrows an organization connection's probe for the catalogue of
    // tools and is not a narrowing of that connection.
    name,
    connection,
    tools,
    checked: new Set(ref.allowed_tools ?? tools.map((one) => one.name)),
    appliesTo: "agent",
  };
}

export default function AgentPage({ params }: PageProps) {
  const { id } = use(params);
  useMcpOAuthOutcome();
  return (
    <AgentAccessPage agentId={id}>
      <AgentBuilderPage params={params} />
    </AgentAccessPage>
  );
}

function AgentBuilderPage({ params }: PageProps) {
  const phone = usePhoneLayout();
  const monetary = useMonetaryInputs();
  const money = useMoney();
  const t = useTranslations("pages.agents");
  // The reader's own MCP accounts: the tools of a server bound only through each
  // person's account are listed from theirs.
  const { connections: myMcpConnections, remove: removeMyMcpConnection } = useMcpConnections();
  const tc = useTranslations("common");
  const tSharing = useTranslations("sharing");
  const tAgents = useTranslations("agents");
  const tErrors = useTranslations("errors");
  const tGaps = useTranslations("knowledgeGaps");
  const tAttention = useTranslations("attention");
  const tAnswer = useTranslations("answerFormat");
  const { id } = use(params);
  // A link from an eval run lands on the tab it names: its Evals, the History
  // comparing the two versions it measured, or Build with the publish asked for.
  const searchParams = useSearchParams();
  const compareFrom = Number(searchParams.get("from")) || null;
  const testedRun = searchParams.get("run");
  const testedArm = searchParams.get("arm");
  const compareTo = testedRun ? "tested" : Number(searchParams.get("to")) || "draft";
  const { spec: testedSpec, error: testedSpecError } = useEvalArmSpec(testedRun, testedArm);
  const publishAsked = searchParams.get("publish") === "1";
  const router = useRouter();
  const {
    agent,
    isLoading,
    fetchedAt,
    error: agentError,
    refetch: refetchAgent,
    saveDraft,
    discardDraft,
    validate,
    publish,
    rollback,
    setAvatar,
    setColor,
  } = useAgent(id);
  const access = useAudienceAccess(agent?.visibility, agent?.shared_groups);
  const { environments } = useAgentEnvironments(id);
  const promotion = useGuardedPromotion(id, environments);
  const { agents, clone, archive, unarchive, remove } = useAgents();
  const { capabilities } = useCapabilityCatalog();
  const { variables: promptVariables } = usePromptVariables();
  const instructionsBox = useRef<HTMLTextAreaElement>(null);
  const [instructionsMode, setInstructionsMode] = useState<MarkdownMode>("source");
  const { profiles, profilesStatus } = useModelProviders();
  // The Builder holds the set rather than paging it: the gallery has to know
  // which selected skills still exist, and it can only tell that from what it
  // has. 100 is the endpoint's ceiling; `total` says when that is not all.
  const {
    skills,
    total: skillCount,
    isLoading: skillsLoading,
    error: skillsError,
  } = useSkills({ limit: 100 });
  // Archived skills are listed apart; read here so a bound one is told apart from a
  // deleted one, and offered back.
  const {
    skills: archivedSkills,
    total: archivedSkillCount,
    isLoading: archivedSkillsLoading,
    error: archivedSkillsError,
  } = useSkills({
    limit: 100,
    archived: true,
  });
  const {
    files: contextFiles,
    total: contextCount,
    isLoading: contextLoading,
    error: contextError,
  } = useContextFiles({ limit: 100 });
  const {
    kbs: collections,
    isLoading: collectionsLoading,
    listError: collectionsError,
  } = useKnowledgeBases();
  // Only the newest, and only for the number below: the history card pages the
  // rest itself, so a page that fetched fifty to read one would be fetching a
  // list nothing on it renders.
  const { versions } = useAgentVersions(id, { limit: 1 });
  const { base: draftBase } = useDraftBase(id);
  const { version: served } = useAgentVersion(id, agent?.current_version_id ?? null);
  const { can, isLoaded: permissionsLoaded } = usePermissions();
  const unusedModels = useUnusedModels(can(Perm.modelsManage)).findings;
  // The organization's servers, never the author's own: a personal connection
  // is refused at publish, so offering one would be offering a choice that
  // cannot be published. `useMcpCatalog` only supplies the names and logos -
  // the ids the spec stores belong to the connections.
  const {
    connections: mcpConnections,
    test: probeMcpConnection,
    isLoading: connectionsLoading,
    error: connectionsError,
  } = useOrgMcpConnections({ enabled: can(Perm.mcpManage) });
  // Archived connections are left out of that list; read here so a bound one is
  // told apart from a deleted one, and offered back.
  const { connections: archivedMcpConnections, isLoading: archivedConnectionsLoading } =
    useArchivedMcpConnections("organization", can(Perm.mcpManage));
  const boundArchivedConnections = useAgentArchivedConnections(id, !can(Perm.mcpManage));
  const archivedBoundConnections = can(Perm.mcpManage)
    ? archivedMcpConnections
    : boundArchivedConnections;
  const [connectingServer, setConnectingServer] = useState<McpCatalogEntry | null>(null);
  const [connectingOwnServer, setConnectingOwnServer] = useState<McpCatalogEntry | null>(null);
  const connectServer = useConnectEntry("organization", {
    openForm: setConnectingServer,
    held: mcpConnections,
  });
  const signInOwnServer = useSignInOwn({ returnTo: hereForMcpOAuthReturn() });
  const connectOwnServer = useConnectEntry("personal", {
    returnTo: hereForMcpOAuthReturn(),
    openForm: setConnectingOwnServer,
    held: myMcpConnections,
  });
  const [toolPicker, setToolPicker] = useState<ToolPickerState | null>(null);
  // Which binding the open tool picker narrows, by `bindingKey`. Kept beside the
  // picker state rather than inside it because the dialog is shared with the
  // servers page, where a binding is not a thing.
  const [toolBinding, setToolBinding] = useState<string | null>(null);
  const { exposures } = useExposures(id);
  const { embeds } = useEmbeds(id);
  const { servers: mcpCatalog, isLoading: catalogLoading, error: catalogError } = useMcpCatalog();
  const selectAgentForChat = useAgentSelectionStore((state) => state.select);
  const resetConversation = useConversationStore((state) => state.reset);
  const openConversation = useConversationStore((state) => state.setCurrentConversationId);

  const [spec, setSpec] = useState<AgentSpec | null>(null);
  const [adoptedBudget, setAdoptedBudget] = useState<AgentSpec["budget"]>(null);
  const [adoptedCapabilities, setAdoptedCapabilities] = useState<AgentSpec["capabilities"]>([]);
  const [draftRevision, setDraftRevision] = useState<string | null>(null);
  const [draftConflict, setDraftConflict] = useState(false);
  const [discardTarget, setDiscardTarget] = useState<{
    id: string;
    version: number;
    revision: string;
  } | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  // The subset of them that names an input, so the capability whose
  // configuration was refused marks the box rather than only saying so in
  // the list above the form (#882).
  const [configProblems, setConfigProblems] = useState<FieldProblem[]>([]);
  const [fixes, setFixes] = useState<SpecFix[]>([]);
  const [fixing, setFixing] = useState(false);
  const [confirming, setConfirming] = useState<"archive" | "delete" | null>(null);
  const archiveImpact = useArchiveImpact(confirming === "archive" ? id : null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const tPortability = useTranslations("portability");
  const [shippedUpdateOpen, setShippedUpdateOpen] = useState(false);
  const [mapOpen, setMapOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const moreActions = useRef<HTMLButtonElement>(null);
  // In the address, so a reload or a shared link lands on the same tab.
  const [tabParam, changeTab] = useUrlState("tab");
  const [gapTopic, gapTopicView] = useUrlOverlay("topic");
  const [improveMode, improveView] = useUrlOverlay("improve");
  const [gapStatusParam, setGapStatusParam] = useUrlState("status");
  const setTab = (next: string) => changeTab(next === "build" ? null : next);
  // The Model card, which "No model selected" takes its reader to (#2483).
  // From another tab the card mounts a render after the tab changes, so the
  // scroll waits for the card to attach rather than for the tab.
  const modelCard = useRef<HTMLDivElement | null>(null);
  // A link from a housekeeping suggestion asks for the card with `?focus=model`.
  const revealModel = useRef(searchParams.get("focus") === "model");
  const attachModelCard = useCallback((node: HTMLDivElement | null) => {
    modelCard.current = node;
    if (node && revealModel.current) {
      revealModel.current = false;
      node.scrollIntoView({ behavior: glideOrJump(), block: "start" });
    }
  }, []);
  const goToModel = () => {
    if (tab === "build" && modelCard.current) {
      modelCard.current.scrollIntoView({ behavior: glideOrJump(), block: "start" });
      return;
    }
    revealModel.current = true;
    setTab("build");
  };
  // Set by the first publish only: the moment an agent can be reached is the
  // moment to say where it can be reached from, which people did not find on
  // their own (#2131).
  const [firstPublished, setFirstPublished] = useState(false);
  // Fetched only while the map shows it: the server resolves and
  // access-checks every pinned version to build this.
  const {
    tree,
    isLoading: treeLoading,
    error: treeError,
  } = useDelegationTree(id, { enabled: mapOpen });
  const [connectingMcp, setConnectingMcp] = useState(false);
  // Open or shut per agent, remembered with the panel's width and pinned prompts.
  const [testing, setTesting] = useState(() => readTestPanel(id).open || askedToTest());
  const toggleTesting = (open: boolean) => {
    writeTestPanel(id, { ...readTestPanel(id), open });
    setTesting(open);
  };

  // Bumped after an upload so the <img> src changes; the URL is otherwise
  // identical and the browser would keep showing the picture it replaced.
  const [avatarVersion, setAvatarVersion] = useState(0);
  const avatarInput = useRef<HTMLInputElement>(null);

  // A system agent's stored draft can hold what its save refuses and its page
  // cannot show, so none of that is adopted, compared or sent.
  const draftSpec = agent?.draft_spec;
  const kind = agent?.kind;
  const storedDraft = useMemo(
    () => (draftSpec && isSystemAgent(kind) ? forSystemAgent(draftSpec) : draftSpec),
    [draftSpec, kind],
  );

  function adoptDraft(next: AgentSpec, revision: string | null) {
    setSpec(next);
    setDraftRevision(revision);
    setAdoptedBudget(next.budget);
    setAdoptedCapabilities(next.capabilities);
  }

  // A blank limit may have been saved as an empty budget object. Until the
  // published base is known, preserve the shape from the draft we opened, not
  // from an autosave that may already contain the temporary limit.
  const budgetBase = draftBase === undefined ? adoptedBudget : draftBase.spec.budget;
  const clearedBudget = budgetBase?.monthly_usd == null ? (budgetBase ?? null) : null;

  // Adopt the server's draft whenever there is nothing local, and not
  // otherwise: every autosave invalidates the agent query, and re-adopting the
  // answer would overwrite whatever was typed while the save was in flight.
  // `setSpec(null)` is how a flow that really does replace the draft (rollback)
  // asks to adopt again - so the condition is the absent spec, not a changed
  // draft. Rolling back to a version structurally equal to the current draft
  // leaves React Query holding the same reference, and gating on the reference
  // moving left the page on its skeleton with no way out.
  if (agent && storedDraft && spec === null) {
    adoptDraft(storedDraft, agent.draft_revision);
  }

  // This caller on this agent, not their role: a grant widens what the role
  // allows, and a role that may edit agents may still not reach this one. A
  // workflow step's own agent is changed in that step, so nothing here edits it.
  const ownedByWorkflow = agent?.workflow_id ?? null;
  const canEdit = agent?.can_edit === true && ownedByWorkflow === null;
  const finding = useAgentFinding(agent, canEdit);
  const canPublish = agent?.can_publish === true && ownedByWorkflow === null;
  // Duplicating creates an agent, which only the role allows - a grant on this
  // one never does.
  const canDuplicate = can(Perm.agentsCreate) && agent?.can_view_configuration === true;
  const duplicate = () =>
    clone.mutate(id, { onSuccess: (created) => router.push(ROUTES.AGENT_DETAIL(created.id)) });
  // Only the platform runs a system agent - nobody chats with it, gives it tools
  // or exposes it - so its page holds what changes how it works, and nothing else.
  const isSystem = isSystemAgent(agent?.kind);
  // Its "?" walks the stops this page renders for a system agent, which its path
  // cannot tell the walk.
  const setSystemAgentPage = useOnboardingStore((state) => state.setSystemAgentPage);
  useEffect(() => {
    setSystemAgentPage(isSystem);
    return () => setSystemAgentPage(false);
  }, [isSystem, setSystemAgentPage]);
  const canViewRuns = can(Perm.runsView);
  const { runs: publishTests } = useDraftEvalRuns(canViewRuns && !isSystem ? id : null, {
    enabled: publishOpen,
  });
  // Fetched when the dialog opens: who pins this agent is only asked at publish.
  const { callers: publishCallers, failed: publishCallersFailed } = useAgentCallers(
    isSystem ? null : id,
    {
      enabled: publishOpen,
    },
  );
  const { suites: publishSuites } = useAgentEvalSuites(id, {
    enabled:
      publishOpen &&
      canViewRuns &&
      !isSystem &&
      environments.some((environment) => environment.guard_suite_ids.length > 0),
  });
  // The Builder's tabs, as `?tab=` names them, for this caller; a link naming one
  // they lack - Knowledge gaps without runs:view - opens the first.
  const tabs = [
    "build",
    "toolbox",
    "mcp",
    "availability",
    "background",
    "limits",
    "evals",
    ...(canViewRuns ? ["gaps"] : []),
    "history",
  ];
  const tab = tabParam !== null && tabs.includes(tabParam) ? tabParam : "build";
  // An eval needs a dataset with a case this caller may run - a grant on one is
  // enough - asked only for who may start one.
  const couldStartEvals = !isSystem && agent?.can_run === true;
  const runsADataset = useRunsADataset({ enabled: couldStartEvals && (canViewRuns || canEdit) });
  const canStartEvals = canViewRuns && couldStartEvals && runsADataset;
  // Said by a description rather than a label: the tab keeps its own name.
  const tabAttention = useAgentTabAttention(id, {
    enabled: canViewRuns && agent !== undefined && !isSystem,
    canEdit,
  });
  const evalsWhy = useId();
  const gapsWhy = useId();
  const evalsReason =
    tabAttention.evals.length > 0
      ? tAttention("tabLabel", { reasons: tabAttention.evals.join(", ") })
      : undefined;
  const gapsReason =
    tabAttention.gaps > 0 ? tAttention("gapsLabel", { count: tabAttention.gaps }) : undefined;
  // Testing the draft runs it - the editors' work in progress - on a dataset.
  const canTestDraft = canStartEvals && canEdit;
  const [testingDraft, setTestingDraft] = useState(false);
  const resourceCreation = useResourceCreation({
    mayCreateSkill: canEdit && can(Perm.skillsCreate),
    mayCreateContext: canEdit && can(Perm.contextCreate),
    setSpec,
  });
  useTestShortcut(canEdit && !isSystem, () => toggleTesting(!testing));

  // The stale-reference check reads a reference as dead when its id is absent
  // from a list, so it must not run until every list it consults has *succeeded*:
  // each defaults to `[]` while loading and stays `[]` when the request fails, so
  // gating on "no longer loading" alone would still declare every reference stale
  // when a list 403s - which the org-connections read does for an editor without
  // `mcp:manage` (#1472).
  const referenceListsLoaded =
    !collectionsLoading &&
    !collectionsError &&
    !contextLoading &&
    !contextError &&
    !skillsLoading &&
    !skillsError &&
    !archivedSkillsLoading &&
    !archivedSkillsError &&
    can(Perm.mcpManage) &&
    !connectionsLoading &&
    !connectionsError &&
    !archivedConnectionsLoading &&
    !catalogLoading &&
    !catalogError;

  // A builder who cannot add a model, in an organization that has none, can
  // create a draft they can never make work. Both halves are read from a
  // *settled* query rather than from "no longer loading": a profiles read that
  // failed or is still in flight also answers `[]` - hence `"loaded"` rather
  // than "not pending" - and `can()` answers false until the set is in, so
  // either alone tells a caller who has models, or who may add one, they are stuck.
  const modelDeadEnd =
    profilesStatus === "loaded" &&
    !profiles.some(spec?.model_credential_mode === "personal" ? runsAgents : usableForAgents) &&
    permissionsLoaded &&
    !can(Perm.modelsManage);

  // A draft differs from what is live the moment anything is edited. Showing
  // that difference is what stops someone testing a change that never shipped.
  const isDirty = useMemo(() => !sameJson(spec, storedDraft), [spec, storedDraft]);

  // The draft stores itself. A Builder with a Save button is a Builder where
  // the tab closed on twenty minutes of instructions; the debounce means a
  // burst of typing is one request.
  //
  // `storing` is a dependency because a save *settling* is what decides whether
  // another is owed, and nothing else reports it. This effect used to depend on
  // the edit alone and claim it re-armed "after every invalidation until the
  // spec and the stored draft agree" - which it did not: when a save does not
  // land, the refetch that follows returns data deeply equal to what is cached,
  // React Query hands back the same object, and no dependency here changes. One
  // missed save therefore left the Builder saying "Unsaved" for as long as the
  // page stayed open, with nothing retrying and nothing else to click, until
  // the next edit happened to carry the lost one along.
  //
  // Two attempts per distinct spec, and the count is per payload rather than
  // per render: the second covers a save that failed or did not take, and
  // stopping there keeps a spec the API genuinely refuses from becoming a
  // request every 1.2 seconds. When both are spent the badge keeps saying
  // "Unsaved", which by then is the truth.
  const { mutateAsync: storeDraft, isPending: storing } = saveDraft;
  // A change to this draft made through the API, MCP, the assistant or another
  // console holds the autosave: storing the spec on this page would otherwise
  // overwrite it unseen, because the refetch it causes makes this page "dirty"
  // against the new stored draft (#2061).
  const remote = useRemoteDraft({
    resource: "agent",
    id,
    local: spec,
    stored: storedDraft,
    fetchedAt,
    adopt: (next) => adoptDraft(next, agent?.draft_revision ?? null),
  });
  const saveEditedDraft = useCallback(
    async (next: AgentSpec): Promise<boolean> => {
      if (discardTarget !== null || draftConflict || draftRevision === null) return false;
      try {
        const saved = await storeDraft({ spec: next, expected_revision: draftRevision });
        setDraftRevision(saved.draft_revision);
        setSpec((current) =>
          sameJson(current, next)
            ? isSystem
              ? forSystemAgent(saved.draft_spec)
              : saved.draft_spec
            : current,
        );
        return true;
      } catch (error) {
        if (error instanceof ApiError && error.details?.reason === "draft_changed") {
          setDraftConflict(true);
        }
        return false;
      }
    },
    [discardTarget, draftConflict, draftRevision, storeDraft, isSystem],
  );
  const reloadDraft = async (): Promise<void> => {
    const latest = await refetchAgent();
    if (latest.error) {
      toast.error(getErrorMessage(latest.error, tErrors));
      return;
    }
    if (!latest.data) return;
    const fresh = latest.data;
    adoptDraft(fresh.draft_spec, fresh.draft_revision);
    setDraftConflict(false);
    remote.keepMine();
    attempts.current = { payload: "", tries: 0 };
  };
  const attempts = useRef<{ payload: string; tries: number }>({ payload: "", tries: 0 });
  function showRefusal(found: SpecRefusal) {
    setProblems(found.problems);
    setConfigProblems(found.fields);
    setFixes(found.fixes);
  }

  /**
   * Store the draft, and stop if it did not store.
   *
   * `validate` asks the server about the draft it holds, so running it after a
   * failed save reports on a spec nobody is looking at - and reports it as the
   * verdict on the one on screen. `saveDraft` has already said what went wrong.
   */
  async function persist(): Promise<boolean> {
    if (!spec || remote.held || storing) return false;
    return saveEditedDraft(spec);
  }

  /**
   * Store, validate, and then *ask* - publishing is the one click on this page
   * that changes what every channel, widget and API call answers with, and the
   * dialog is where that is said before it happens rather than after.
   */
  async function handlePublish() {
    if (!(await persist())) return;
    const found = await validate();
    showRefusal(found);
    if (found.problems.length === 0) setPublishOpen(true);
  }

  const discard = async (): Promise<void> => {
    if (discardTarget === null || storing || discardDraft.isPending) return;
    try {
      const saved = await discardDraft.mutateAsync({
        expected_revision: discardTarget.revision,
        expected_version_id: discardTarget.id,
      });
      adoptDraft(saved.draft_spec, saved.draft_revision);
      attempts.current = { payload: "", tries: 0 };
      showRefusal({ problems: [], fields: [], fixes: [] });
      setDiscardTarget(null);
    } catch (error) {
      const reason = error instanceof ApiError ? error.details?.reason : null;
      if (reason === "draft_changed") setDraftConflict(true);
      if (reason === "draft_changed" || reason === "published_version_changed")
        setDiscardTarget(null);
    }
  };
  useEffect(() => {
    // A blank name is a 422 from the spec, so it waits here with the field
    // saying why rather than spending both attempts on a refusal.
    if (
      !canEdit ||
      !spec ||
      !storedDraft ||
      !isDirty ||
      storing ||
      discardTarget !== null ||
      remote.held ||
      draftConflict ||
      !spec.name.trim()
    )
      return;
    const payload = canonicalJson(spec);
    if (payload === attempts.current.payload && attempts.current.tries >= 2) return;
    const timer = setTimeout(() => {
      attempts.current =
        payload === attempts.current.payload
          ? { payload, tries: attempts.current.tries + 1 }
          : { payload, tries: 1 };
      // Errors already toast in the hook; the badge only needs to keep saying
      // "unsaved", which `isDirty` staying true does on its own.
      void saveEditedDraft(spec);
    }, 1200);
    return () => clearTimeout(timer);
  }, [
    spec,
    storedDraft,
    isDirty,
    canEdit,
    saveEditedDraft,
    storing,
    discardTarget,
    remote.held,
    draftConflict,
  ]);

  // Asked once per visit, and only of someone who may publish: the dialog still
  // validates first and still asks before anything goes live.
  const publishOffered = useRef(false);
  useEffect(() => {
    if (!publishAsked || publishOffered.current || !agent || !spec || !canPublish) return;
    publishOffered.current = true;
    void handlePublish();
  });

  // Names, never ids: the map exists to be read, and a row of uuids is the
  // thing it replaces. Anything the spec references but the organization no
  // longer has is named as missing rather than dropped - a silently shorter
  // list hides exactly the problem that refuses at publish.
  //
  // Four directions, each its own question (#518): what reaches the agent on
  // the left, what it runs as on top, what it reaches for on the right, and
  // what it hands work to at the bottom.
  const mapNodes = useMemo<MapNode[]>(() => {
    if (!spec) return [];
    const name = <T extends { id: string; name: string }>(pool: T[], id: string) =>
      pool.find((entry) => entry.id === id)?.name ?? t("namedMissing", { name: id });
    const chosen = profiles.find((entry) => entry.id === spec.model_profile_id);
    // The label already names the model on every profile the picker creates, so
    // appending it unconditionally read as "OpenRouter · claude-haiku-4.5 ·
    // claude-haiku-4.5" - which truncation used to hide and a wrapped tile does
    // not. Appended only where the label leaves it out.
    const profile = spec.model_profile_id
      ? chosen
        ? chosen.label.includes(chosen.model)
          ? chosen.label
          : `${chosen.label} · ${chosen.model}`
        : t("namedMissing", { name: spec.model_profile_id })
      : t("organizationDefault");

    const nodes: MapNode[] = [
      {
        key: "surfaces",
        title: t("mapSurfaces"),
        icon: MAP_ICONS.surfaces,
        side: "left",
        // The standing surfaces first - every agent is reachable from the
        // dashboard, the API and the raw socket - then whatever this one was
        // published as: widgets, and each channel binding. Each wears the mark
        // its surface wears in run history, from the one table that owns them.
        items: [
          { key: "chat", label: t("surfaceChat"), icon: surfaceMark("web") },
          { key: "api", label: t("surfaceApi"), icon: surfaceMark("api") },
          { key: "socket", label: t("surfaceSocket"), icon: MAP_ITEM_ICONS.socket },
          ...embeds.map((embed) => ({
            key: `embed-${embed.id}`,
            label: embed.name,
            icon: surfaceMark("embed"),
          })),
          ...exposures.map((exposure) => ({
            key: `exposure-${exposure.id}`,
            label: exposure.channel_bot_name,
            icon: surfaceMark(exposure.surface),
            // Bound but not answering. Drawn dimmed rather than annotated: a
            // paused binding is still a place this agent is published to.
            muted: !exposure.is_active,
          })),
        ],
        empty: t("chatOnlyNotSlack"),
      },
      {
        key: "model",
        title: t("model"),
        icon: MAP_ICONS.model,
        side: "top",
        items: [{ key: "model", label: profile, icon: MAP_ICONS.model }],
        empty: t("noModel"),
      },
      {
        key: "budget",
        title: t("budget"),
        icon: MAP_ICONS.budget,
        side: "top",
        items: spec.budget?.monthly_usd
          ? [
              {
                key: "budget",
                label: t("perMonth", { amount: spec.budget.monthly_usd }),
                icon: MAP_ICONS.budget,
              },
            ]
          : [],
        empty: t("spendsWithoutCeilingIts"),
      },
      {
        key: "capabilities",
        title: t("toolbox"),
        icon: MAP_ICONS.capabilities,
        side: "right",
        items: spec.capabilities
          .filter((binding) => binding.enabled)
          .map((binding) => ({
            key: binding.id,
            label: name(capabilities, binding.id),
            // What this capability's tools do, from the table the chat's own
            // step list reads - so a capability wears the same mark whether it
            // is being configured here or watched running there.
            icon: capabilityMark(capabilities.find((entry) => entry.id === binding.id)),
          })),
        empty: t("noCapabilitiesEnabled"),
      },
      {
        key: "mcp",
        title: t("mcpServers"),
        icon: MAP_ICONS.mcp,
        side: "right",
        items: spec.mcp_servers.map((ref) => {
          if (ref.account === "platform") {
            // This deployment's own server - what the AI Architect works through.
            return {
              key: bindingKey(ref),
              label: t("thisPlatformMcp"),
              mcp: { icon: null, name: t("thisPlatformMcp") },
            };
          }
          if (ref.account === "personal") {
            // Named after the service, because there is no connection to name:
            // whose answers is decided when somebody talks to the agent.
            const entry = mcpCatalog.find((one) => one.key === ref.catalog_key);
            const name = entry?.name ?? ref.catalog_key;
            return {
              key: bindingKey(ref),
              label: t("eachPersonsOwnNamed", { name }),
              mcp: { icon: entry?.icon ?? null, name, url: entry?.url ?? null },
            };
          }
          const connection = [...mcpConnections, ...archivedMcpConnections].find(
            (row) => row.id === ref.connection_id,
          );
          // The mark belongs to the *catalog* entry a connection matches, not to
          // the connection - which is how the picker resolves it, and the same
          // three-source fallback `McpServerIcon` applies underneath.
          const known =
            connection === undefined ? null : entryForConnection(connection, mcpCatalog);
          return {
            key: bindingKey(ref),
            label: connection?.name ?? t("namedMissing", { name: ref.connection_id }),
            mcp: {
              icon: known?.icon ?? null,
              name: connection?.name ?? ref.connection_id,
              url: connection?.url ?? null,
            },
          };
        }),
        empty: t("noMcpServersAttached"),
      },
      {
        key: "knowledge",
        title: t("knowledge"),
        icon: MAP_ICONS.knowledge,
        side: "right",
        items: spec.collection_ids.map((entry) => ({
          key: entry,
          label: name(collections, entry),
          icon: MAP_ICONS.knowledge,
        })),
        empty: t("noCollectionsAttached"),
      },
      {
        key: "skills",
        title: t("skills"),
        icon: MAP_ICONS.skills,
        side: "right",
        items: spec.skill_ids.map((entry) => ({
          key: entry,
          label: name(skills, entry),
          icon: MAP_ICONS.skills,
        })),
        empty: t("noSkillsAttached"),
      },
    ];

    // The delegation policy, next to the delegates it governs. `allow_dynamic`
    // is the setting with the widest consequences on this page - an agent that
    // may invent specialists mid-run - so the map says it either way.
    const subagentsBinding = spec.capabilities.find((binding) => binding.id === SUBAGENTS_ID);
    if (subagentsBinding?.enabled) {
      const config = readSubagentsConfig(subagentsBinding);
      nodes.push({
        key: "delegation",
        title: tAgents("delegation"),
        icon: MAP_ICONS.delegation,
        side: "bottom",
        items: [
          {
            key: "mode",
            label: tAgents("mapHandsBack", { mode: tAgents(MODE_LABEL[config.mode]) }),
            icon: MAP_ITEM_ICONS.mode,
          },
          {
            key: "dynamic",
            label: config.allow_dynamic ? t("mapMayInventSpecialists") : t("mapFixedRosterOnly"),
            icon: MAP_ITEM_ICONS.roster,
          },
          {
            key: "depth",
            label: t("mapDepthLimit", { depth: config.max_depth }),
            icon: MAP_ITEM_ICONS.limit,
          },
          {
            key: "fanout",
            label: t("mapFanoutLimit", { fanout: config.max_fanout }),
            icon: MAP_ITEM_ICONS.limit,
          },
        ],
        empty: "",
      });
    }

    return nodes;
  }, [
    spec,
    exposures,
    embeds,
    collections,
    profiles,
    capabilities,
    mcpConnections,
    archivedMcpConnections,
    mcpCatalog,
    skills,
    t,
    tAgents,
  ]);

  // Subagents as their own kind of node - another agent this one reaches for,
  // not a tool. A pinned delegate carries a link to its own page and, when the
  // server has walked the tree, its own delegates as children - recursively, so
  // the whole delegation tree reads on one map (#276). An inline specialist has
  // no page and no link. A delegate the organization no longer has, or that
  // this caller cannot see, is named as unreachable rather than dropped - the
  // same silence that hides what publishing will refuse.
  //
  // The first level stays built from the local draft rather than the server
  // tree, because the draft on screen may be ahead of the stored one by an
  // autosave; the server's answer is matched onto it by agent id, which
  // `_one_pin_per_delegate` makes unique on anything publishable.
  const delegateNodes = useMemo<MapDelegate[]>(() => {
    if (!spec) return [];
    const inline = readSubagentsConfig(
      spec.capabilities.find((binding) => binding.id === SUBAGENTS_ID),
    ).inline;
    const walked = new Map(
      (tree?.nodes ?? [])
        .filter((node) => node.kind === "delegate" && node.agent_id !== null)
        .map((node) => [node.agent_id, node] as const),
    );
    // The index is part of the key because a draft can carry a duplicate before
    // publishing refuses it - two pins of one agent, or two specialists sharing
    // a name - and two nodes under one key would collide in the ref map the
    // edges are measured from, dropping one silently. `delegate-list` keys the
    // same way, for the same reason.
    const delegates: MapDelegate[] = (spec.subagents ?? []).map((ref, index) => {
      const agent = agents.find((entry) => entry.id === ref.agent_id);
      const key = `delegate:${ref.agent_id}:${index}`;
      const node = walked.get(ref.agent_id);
      return {
        key,
        // The walk's name first: it is access-checked, and it reaches rows the
        // agent list does not carry. An archived delegate is the one that
        // matters - it is not in the list, so the list alone calls it "an agent
        // you cannot see" while the badge beside it says "Archived".
        name: node?.name ?? agent?.name ?? t("delegateUnreachable"),
        kind: "delegate",
        mode: ref.preferred_mode ?? null,
        href: agent ? ROUTES.AGENT_DETAIL(ref.agent_id) : undefined,
        problem: node && node.status !== "ok" ? node.status : undefined,
        stale: node?.stale || undefined,
        truncated: node?.truncated || undefined,
        children:
          node && node.children.length > 0
            ? toMapDelegates(node.children, tAgents, key)
            : undefined,
      };
    });
    const specialists: MapDelegate[] = inline.map((specialist, index) => ({
      key: `specialist:${index}`,
      name: specialist.name || t("unnamedSpecialist"),
      kind: "specialist",
      mode: specialist.preferred_mode ?? null,
    }));
    return [...delegates, ...specialists];
  }, [spec, agents, tree, t, tAgents]);

  // One line under the delegation heading whenever what is drawn is not the
  // whole tree. The loading half matters as much as the other two: until the
  // walk answers, every first-level delegate renders childless, which is what a
  // leaf looks like - so a map that says nothing is a map claiming a tree it has
  // not read yet.
  const delegationNotice = treeLoading
    ? tAgents("mapTreeLoading")
    : treeError
      ? tAgents("mapTreeUnavailable")
      : tree?.truncated
        ? tAgents("mapTreeTruncated")
        : null;

  // Thinking is the one capability kept off this list, because a second control
  // for one field is a control that disagrees with the first: it sits with the
  // model settings, contributes no tools, and changes how the model runs rather
  // than what the agent can do.
  //
  // Skills used to be kept off it too, on the grounds that its own tab owned both
  // halves of the decision. That tab is gone: the gallery is in this capability's
  // panel, so switching it off is exactly what unpicking every skill already did,
  // and there was no way to grant the tools without picking one first.
  //
  const grantable = useMemo(
    () => capabilities.filter((entry) => entry.id !== THINKING_ID),
    [capabilities],
  );

  if (isLoading) return <BuilderSkeleton tab={tab} />;
  if (agentError instanceof ApiError && (agentError.status === 404 || agentError.status === 403))
    return (
      <div role="alert" className="flex min-h-0 flex-1 flex-col gap-3">
        <ResourceUnavailable
          back={ROUTES.AGENTS}
          label={t("backToAgents")}
          retry={{ label: tAgents("retryLoad"), onClick: () => void refetchAgent() }}
        />
      </div>
    );
  if (!agent)
    return (
      <ErrorState
        title={tAgents("loadFailedTitle")}
        description={getErrorMessage(agentError, tErrors)}
        cta={{ label: tAgents("retryLoad"), onClick: () => void refetchAgent() }}
      />
    );
  if (!spec) return <BuilderSkeleton tab={tab} />;
  if (isSystem) return <ResourceUnavailable back={ROUTES.AGENTS} label={t("backToAgents")} />;

  const isPublished = agent.status === "published";
  const canDiscard =
    canEdit &&
    isPublished &&
    draftBase !== undefined &&
    draftRevision !== null &&
    (!sameJson(agent.draft_spec, draftBase.spec) || !sameJson(spec, draftBase.spec));

  // The Memory tab exists only when the capability is bound; a bare binding reads as
  // what the builder returns for one (native, both shapes on).

  const update = (changes: Partial<AgentSpec>) => setSpec({ ...spec, ...changes });
  /** A variable from the panel, put where the caret is in the instructions. */
  const insertVariableAtCaret = (name: string) => {
    const field = instructionsBox.current;
    const caret = field ? field.selectionStart : spec.instructions.length;
    update({ instructions: insertVariable(spec.instructions, caret, null, name).text });
  };

  const toggleCapability = (capabilityId: string) => {
    const on = spec.capabilities.some((binding) => binding.id === capabilityId);
    if (capabilityId === VISUALS_ID && !on) {
      update(withVisuals(spec, skills));
      return;
    }
    update({ capabilities: withCapability(spec.capabilities, capabilityId, !on) });
  };

  const updateCapability = (updated: CapabilityBindingSpec) =>
    update({
      capabilities: withCapabilitySettings(
        spec.capabilities,
        updated,
        draftBase?.spec.capabilities ?? adoptedCapabilities,
      ),
    });

  const toggleId = (list: string[], value: string) =>
    list.includes(value) ? list.filter((item) => item !== value) : [...list, value];

  const setSkills = (skillIds: string[]) => update(withSkills(spec, skillIds));
  const setContext = (contextIds: string[]) => update(withContextFiles(spec, contextIds));
  // What the agent is *given*, picked in the panel of the capability that reads
  // it. Each setter switches that capability on with the first pick, because bound
  // without it the resources are resolved and then discarded.
  const offeredContext = { items: contextFiles, total: contextCount };
  const offeredSkills = { items: skills, total: skillCount };
  const resources: AgentResources = {
    contextFiles: mergeResourceChoices(offeredContext.items, resourceCreation.context),
    onCreateContext: resourceCreation.createContext,
    contextTotal: offeredContext.total,
    contextIds: spec.context_ids,
    onContextToggle: (fileId: string) => setContext(toggleId(spec.context_ids, fileId)),
    collections: collections.filter(notArchived),
    collectionIds: spec.collection_ids,
    onCollectionToggle: (collectionId: string) =>
      update({ collection_ids: toggleId(spec.collection_ids, collectionId) }),
    skills: mergeResourceChoices(offeredSkills.items, resourceCreation.skills),
    onCreateSkill: resourceCreation.createSkill,
    skillTotal: offeredSkills.total,
    skillIds: spec.skill_ids,
    onSkillToggle: (skillId: string) => setSkills(toggleId(spec.skill_ids, skillId)),
  };

  /** Rewrite the draft as the refusal offered, save it and check it again - publishing stays a click of its own. */
  async function handleFix(fix: SpecFix) {
    if (!spec) return;
    const next = applySpecFix(spec, fix);
    setSpec(next);
    setFixing(true);
    try {
      if (await saveEditedDraft(next)) showRefusal(await validate());
    } catch {
      // `saveDraft` has already said what went wrong.
    } finally {
      setFixing(false);
    }
  }

  // What the next publish will be called. The server owns the number; this
  // predicts it the only way a sentence shown *before* the publish can - one
  // past the newest version, or v1 when there is none.
  const nextVersion = versions.reduce((max, entry) => Math.max(max, entry.version), 0) + 1;

  /**
   * Address the chat to this agent, then open it on a fresh thread.
   *
   * Selecting first is the whole point: the chat sends whichever agent the
   * selection names. Resetting the conversation matters just as much - the
   * store keeps whichever thread was open last, and landing in an old
   * conversation reads as the agent answering with somebody else's context.
   */
  function openInChat() {
    selectAgentForChat(id);
    resetConversation();
    router.push(ROUTES.CHAT);
  }

  /**
   * Continue the one private conversation this person has with this agent.
   *
   * Unlike "Open in chat" it does not start a thread: it opens the stable one the
   * server keeps per person and agent, creating it the first time. A failure is
   * reported, because landing in an empty new chat would read as the history
   * being gone.
   */
  async function continueConversation() {
    try {
      const conversationId = await openPrimaryConversation(id);
      selectAgentForChat(id);
      openConversation(conversationId);
      router.push(ROUTES.CHAT);
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }

  async function handleAvatar(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // Cleared before awaiting, so picking the same file twice in a row still
    // fires a change event - otherwise a failed upload cannot be retried with
    // the same image.
    event.target.value = "";
    if (!file) return;
    await setAvatar.mutateAsync(file).catch(() => null);
    setAvatarVersion((version) => version + 1);
  }

  const sections = [
    { id: "build", label: t("build"), icon: SlidersHorizontal },
    { id: "toolbox", label: t("toolbox"), icon: Wrench },
    { id: "mcp", label: t("mcpServers"), icon: Plug },
    { id: "limits", label: t("limits"), icon: ShieldCheck },
    { id: "availability", label: t("availability"), icon: Radio },
    { id: "background", label: t("background"), icon: CalendarClock },
    ...(canViewRuns || tab === "evals"
      ? [{ id: "evals", label: t("evals"), icon: FlaskConical, attention: evalsReason }]
      : []),
    ...(canViewRuns
      ? [{ id: "gaps", label: tGaps("tab"), icon: SearchX, attention: gapsReason }]
      : []),
    { id: "history", label: t("history"), icon: History },
  ];

  return (
    // Beside the Builder rather than over it: the test panel shares the width
    // (#2074), so the Builder stays usable while the agent is being tried.
    <div className="flex flex-1 items-start gap-4">
      <div className="flex min-w-0 flex-1 flex-col gap-3 self-stretch sm:gap-4">
        {agentError && (
          <ErrorState
            title={tAgents("loadFailedTitle")}
            description={getErrorMessage(agentError, tErrors)}
            cta={{ label: tAgents("retryLoad"), onClick: () => void refetchAgent() }}
          />
        )}
        <PageHeader
          className="agent-editor-heading"
          icon={
            <StatusRing
              tone={AGENT_RING[agent.status]}
              label={tAgents(AGENT_LABEL[agent.status])}
              className="group"
            >
              <AgentAvatar
                agentId={id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar}
                colorSlot={agent.avatar_color}
                size="lg"
                className="max-md:size-11"
                version={avatarVersion}
              />
              {canEdit && (
                <button
                  type="button"
                  onClick={() => avatarInput.current?.click()}
                  disabled={setAvatar.isPending}
                  aria-label={agent.has_avatar ? t("replaceAvatar") : t("uploadAvatar")}
                  title={t("squareImagesLookBest")}
                  className="bg-background/70 text-foreground absolute inset-0 flex items-center justify-center rounded-full opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100 disabled:cursor-not-allowed"
                >
                  <ImagePlus className="h-5 w-5" />
                </button>
              )}
            </StatusRing>
          }
          access={access}
          title={
            <span className="max-md:line-clamp-2 md:truncate" title={agent.name}>
              {agent.name}
            </span>
          }
          badges={
            <>
              {/* Two badges, two different questions. This one: is the stored
                draft a published version, and which one production runs -
                computed from the server's copies, so the autosave settling
                cannot clear it into a page that reads as finished. */}
              <PublishState
                agentId={id}
                production={environments.find((environment) => environment.is_default)}
                draftSpec={agent.draft_spec}
              />
              {/* And this one: is my edit stored. The draft saves itself; this
                says where that stands. Quiet when everything is stored -
                "saved" as a permanent label reads as a button. */}
              {canEdit &&
                (saveDraft.isPending ? (
                  <Badge variant="secondary">{t("saving")}</Badge>
                ) : (
                  isDirty && <Badge variant="secondary">{t("unsaved")}</Badge>
                ))}
              {/* Its labels beside its status, under the name, rather than a row
                of their own between the header and the tabs. */}
              {[...(agent.categories ?? []), ...(agent.tags ?? [])].map((label, index) => (
                <Badge
                  key={`${index}:${label}`}
                  variant="outline"
                  className="text-muted-foreground font-normal"
                >
                  {label}
                </Badge>
              ))}
            </>
          }
          description={agent.description ?? undefined}
          breadcrumbs={[{ label: t("agents"), href: ROUTES.AGENTS }, { label: agent.name }]}
          secondaryActions={
            <>
              {/* Trying the agent happens in the chat, which streams, keeps the
                conversation and can hand a tool call to the approval queue.
                Only a published agent has a version to run - the chat's own
                picker offers no others - so a draft says what unlocks it
                instead of opening a chat that would answer as somebody else. */}
              {/* Trying it here, beside the Builder, needs nothing published: the
                draft answers as a test (#2074). */}
              {canEdit && (
                <Button
                  variant={testing ? "secondary" : "outline"}
                  onClick={() => toggleTesting(!testing)}
                  aria-pressed={testing}
                  title={t("testPanelShortcut")}
                  aria-keyshortcuts="T"
                  data-tour="agent-test"
                >
                  <FlaskConical className="h-4 w-4" />
                  {t("testPanelOpen")}
                </Button>
              )}
              {/* Only a published agent has a version to chat with; until then
                Test beside it is the way to try the draft. */}
              {isPublished && (
                <Button variant="outline" onClick={openInChat}>
                  <MessageSquare className="h-4 w-4" />
                  {t("openChat")}
                </Button>
              )}
              <PinAgentButton
                agent={{
                  id,
                  name: agent.name,
                  slug: agent.slug,
                  hasAvatar: agent.has_avatar ?? false,
                  colorSlot: agent.avatar_color ?? null,
                }}
                disabled={!isPublished}
              />
              <input
                ref={avatarInput}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                className="hidden"
                onChange={handleAvatar}
              />
            </>
          }
          menu={[
            {
              kind: "item",
              label: tc("details"),
              icon: Pencil,
              onSelect: () => setDetailsOpen(true),
            },
            isPublished && {
              kind: "item",
              label: t("continueConversation"),
              icon: History,
              onSelect: continueConversation,
            },
            {
              kind: "item",
              label: t("visualMap"),
              icon: Network,
              onSelect: () => setMapOpen(true),
            },
            {
              kind: "item",
              label: tSharing("share"),
              icon: UserPlus,
              onSelect: () => setShareOpen(true),
            },
            agent.can_review_shipped_update && {
              kind: "item",
              label: t("shippedUpdate.review"),
              icon: History,
              disabled: isDirty || saveDraft.isPending,
              onSelect: () => setShippedUpdateOpen(true),
            },
            { kind: "separator" },
            {
              kind: "item",
              label: tPortability("exportTitle"),
              icon: Download,
              disabled: isDirty || saveDraft.isPending,
              onSelect: () => setExportOpen(true),
            },
            canDuplicate && {
              kind: "item",
              label: t("duplicate"),
              icon: Copy,
              onSelect: duplicate,
            },
            canEdit &&
              canDiscard && {
                kind: "item",
                label: t("discardDraft"),
                icon: RotateCcw,
                disabled: storing || draftConflict || remote.held,
                onSelect: () =>
                  setDiscardTarget({
                    id: draftBase.id,
                    version: draftBase.version,
                    revision: draftRevision,
                  }),
              },
            canEdit && {
              kind: "item",
              label: agent.has_avatar ? t("replaceAvatar2") : t("uploadAvatar2"),
              icon: ImagePlus,
              onSelect: () => avatarInput.current?.click(),
            },
            canEdit && { kind: "label", label: t("avatarColour") },
            // Not a menu item: a swatch click picks a colour and leaves the menu
            // open, where selecting an item would close it.
            canEdit && {
              kind: "content",
              id: "avatar-colour",
              content: (
                <AvatarColorPicker
                  value={agent.avatar_color ?? null}
                  onChange={(slot) => setColor.mutate(slot)}
                  disabled={setColor.isPending}
                />
              ),
            },
            // A seeded system agent is the platform's own: archiving or deleting
            // it is refused, whatever the caller holds.
            canEdit && !agent.system_key && { kind: "separator" },
            canEdit &&
              !agent.system_key &&
              (agent.status === "archived"
                ? {
                    kind: "item",
                    label: t("restore"),
                    icon: ArchiveRestore,
                    onSelect: () => unarchive.mutate(id),
                  }
                : {
                    kind: "item",
                    label: t("archive"),
                    icon: Archive,
                    onSelect: () => setConfirming("archive"),
                  }),
            canEdit && !agent.system_key && { kind: "separator" },
            canEdit &&
              !agent.system_key && {
                kind: "item",
                label: t("deletePermanently"),
                icon: Trash2,
                destructive: true,
                onSelect: () => setConfirming("delete"),
              },
          ]}
          menuTriggerRef={moreActions}
          menuTour="agent-share"
          actions={
            canPublish && (
              <Button
                onClick={handlePublish}
                disabled={publish.isPending || storing || draftConflict || !spec?.name.trim()}
                data-tour="agent-publish"
                className="max-[440px]:size-11 max-[440px]:p-0 max-md:rounded-full"
              >
                <Upload className="h-4 w-4" />
                <span className="max-[440px]:sr-only">{t("publish")}</span>
              </Button>
            )
          }
        />

        {draftConflict && (
          <Alert variant="warning" role="alert">
            <AlertDescription className="flex flex-wrap items-center gap-3">
              <span className="min-w-0 flex-1">{t("draftChanged")}</span>
              <Button size="sm" onClick={() => void reloadDraft()}>
                {t("reloadDraft")}
              </Button>
            </AlertDescription>
          </Alert>
        )}
        {!draftConflict && remote.conflict && (
          <RemoteChangeBanner
            change={remote.conflict}
            onReload={() => void reloadDraft()}
            onKeepMine={() => {
              setDraftRevision(agent.draft_revision);
              remote.keepMine();
            }}
          />
        )}

        <Dialog open={detailsOpen} onOpenChange={setDetailsOpen}>
          <DialogContent
            className={cn(DIALOG_SCROLL, DIALOG_FORM)}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              moreActions.current?.focus();
            }}
          >
            <DialogHeader>
              <DialogTitle>{tc("details")}</DialogTitle>
              <DialogDescription>{t("identityHelp", { slug: agent.slug })}</DialogDescription>
            </DialogHeader>
            {draftConflict && (
              <Alert variant="warning" role="alert">
                <AlertDescription className="flex flex-wrap items-center gap-3">
                  <span className="min-w-0 flex-1">{t("draftChanged")}</span>
                  <Button size="sm" onClick={() => void reloadDraft()}>
                    {t("reloadDraft")}
                  </Button>
                </AlertDescription>
              </Alert>
            )}
            <section className="space-y-3">
              <h3 className="text-sm font-semibold">{t("identity")}</h3>
              <div className="space-y-2">
                <Label htmlFor="agent-name">{t("agentNameLabel")}</Label>
                <Input
                  id="agent-name"
                  value={spec.name}
                  maxLength={128}
                  disabled={!canEdit}
                  aria-invalid={!spec.name.trim()}
                  aria-describedby={spec.name.trim() ? undefined : "agent-name-error"}
                  onChange={(event) => update({ name: event.target.value })}
                />
                {!spec.name.trim() && (
                  <p id="agent-name-error" className="text-destructive text-xs">
                    {t("agentNameRequired")}
                  </p>
                )}
              </div>
              <div className="space-y-2">
                <Label htmlFor="agent-description">{t("agentDescriptionLabel")}</Label>
                <Textarea
                  id="agent-description"
                  value={spec.description ?? ""}
                  maxLength={1000}
                  rows={2}
                  disabled={!canEdit}
                  onChange={(event) => update({ description: event.target.value || null })}
                />
              </div>
            </section>
            {canEdit && (
              <section className="border-border space-y-3 border-t pt-4">
                <h3 className="text-sm font-semibold">{t("discovery")}</h3>
                <p className="text-muted-foreground text-xs">{t("discoveryHelp")}</p>
                <MetadataEditor
                  agentId={id}
                  categories={agent.categories ?? []}
                  tags={agent.tags ?? []}
                />
              </section>
            )}
          </DialogContent>
        </Dialog>

        <Dialog open={shareOpen} onOpenChange={setShareOpen}>
          <DialogContent className={cn(DIALOG_SCROLL, DIALOG_FORM)}>
            <DialogHeader>
              <DialogTitle>{tSharing("shareNamed", { name: agent.name })}</DialogTitle>
            </DialogHeader>
            <SharingPanel resourceType="agent" resourceId={id} canManage={canEdit} />
          </DialogContent>
        </Dialog>

        <Dialog open={mapOpen} onOpenChange={setMapOpen}>
          <DialogContent
            className={cn(
              DIALOG_SCROLL,
              DIALOG_CANVAS,
              "max-md:h-[var(--dialog-available-height)] max-md:grid-rows-[auto_minmax(14rem,1fr)]",
            )}
          >
            <DialogHeader>
              <DialogTitle>{t("visualMap")}</DialogTitle>
              <DialogDescription>{t("draftAsStandsWhat")}</DialogDescription>
            </DialogHeader>
            <AgentMap
              agentName={spec.name}
              instructions={spec.instructions}
              nodes={mapNodes}
              delegates={delegateNodes}
              delegationNotice={delegationNotice}
            />
          </DialogContent>
        </Dialog>

        {/* The catalog itself, not a second connect form beside it. `McpServerList`
          reads and writes the same query cache the picker above does, so a server
          connected in here appears in the picker as soon as the dialog closes -
          without a refetch, and without this page knowing how a connection is
          made. */}
        <Dialog open={connectingMcp} onOpenChange={setConnectingMcp}>
          <DialogContent className={cn(DIALOG_SCROLL, DIALOG_CANVAS)}>
            <DialogHeader>
              <DialogTitle>{t("connectMcpServer")}</DialogTitle>
              <DialogDescription>{t("connectServerOrganizationBecomes")}</DialogDescription>
            </DialogHeader>
            <McpServerList canManageOrganization={can(Perm.mcpManage)} />
          </DialogContent>
        </Dialog>

        <McpToolPickerDialog
          toolPicker={toolPicker}
          setToolPicker={setToolPicker}
          submitting={false}
          onSave={() => {
            if (toolPicker === null) return;
            const next = applyMcpToolSelection(
              spec.mcp_servers,
              toolBinding,
              toolPicker.checked,
              toolPicker.tools,
            );
            if (next !== spec.mcp_servers) update({ mcp_servers: next });
            setToolPicker(null);
            setToolBinding(null);
          }}
        />

        {/* The builder's own account, for a server bound through each person's:
            back here when the consent lands, and its tools list from it. */}
        <ConnectOwnServerDialog
          entry={connectingOwnServer}
          onClose={() => setConnectingOwnServer(null)}
          returnTo={hereForMcpOAuthReturn()}
        />

        <ConnectServerDialog
          entry={connectingServer}
          onClose={() => setConnectingServer(null)}
          // Bound as soon as it exists: somebody who connected a server from
          // inside the Builder was going to tick it next. Its tools come up at
          // once, from the check that connecting just ran - one path from "I want
          // Notion" to the tools this agent may call (#2073).
          onConnected={(connection) => {
            const ref: McpServerRef = {
              account: "organization",
              connection_id: connection.id,
              allowed_tools: null,
              approval: "writes",
            };
            update({ mcp_servers: [...spec.mcp_servers, ref] });
            setToolBinding(bindingKey(ref));
            setToolPicker(toolChoice(ref, connection, connection.label ?? connection.name));
          }}
        />

        {shippedUpdateOpen && (
          <ShippedUpdateDialog agentId={id} onClose={() => setShippedUpdateOpen(false)} />
        )}
        {exportOpen && <ExportAgentDialog agentId={id} open onOpenChange={setExportOpen} />}
        <PublishDialog
          open={publishOpen}
          onOpenChange={setPublishOpen}
          version={nextVersion}
          environments={environments}
          publishing={publish.isPending}
          draftBreaks={(publishTests[0]?.outcome?.regressions_confirmed ?? 0) > 0}
          guardNames={Object.fromEntries(publishSuites.map((suite) => [suite.id, suite.name]))}
          onTest={
            canTestDraft
              ? () => {
                  setPublishOpen(false);
                  setTestingDraft(true);
                }
              : undefined
          }
          callers={
            isSystem
              ? undefined
              : publishCallers !== null
                ? { status: "ready", list: publishCallers }
                : { status: publishCallersFailed ? "failed" : "loading" }
          }
          onConfirm={async (updateCallers) => {
            try {
              await publish.mutateAsync({ updateCallers });
              setPublishOpen(false);
              if (nextVersion === 1) setFirstPublished(true);
            } catch {
              // The hook already toasts the refusal; the dialog stays open so
              // the retry is one click rather than a re-run of validation.
            }
          }}
        >
          <ArchivedBindingsNote
            spec={spec}
            collections={collections}
            skills={archivedSkills}
            connections={archivedBoundConnections}
          />
          {canViewRuns && (
            <DraftEvalNote
              agentId={id}
              onTest={() => {
                setPublishOpen(false);
                setTestingDraft(true);
              }}
            />
          )}
        </PublishDialog>
        {testingDraft && (
          <StartEvalDialog agentId={id} target="compare" onOpenChange={setTestingDraft} />
        )}

        {discardTarget !== null && (
          <ConfirmDialog
            open
            onOpenChange={(open) => !open && setDiscardTarget(null)}
            title={t("discardDraftTitle")}
            description={t("discardDraftBody", { version: discardTarget.version })}
            confirmLabel={t("discardDraft")}
            loading={discardDraft.isPending || storing}
            destructive
            onConfirm={discard}
          />
        )}

        {confirming === "archive" && (
          <ConfirmDialog
            open
            onOpenChange={() => setConfirming(null)}
            title={tc("archiveNamedConfirm", { name: agent.name })}
            description={t("stopsAnsweringEverywhereAvailable")}
            confirmLabel={t("archive")}
            loading={archive.isPending}
            confirmDisabled={!archiveImpact.current}
            onConfirm={async () => {
              await archive.mutateAsync(id);
              setConfirming(null);
            }}
          >
            <ArchiveImpactLine agentId={id} />
          </ConfirmDialog>
        )}

        {confirming === "delete" && (
          <ConfirmDialog
            open
            onOpenChange={() => setConfirming(null)}
            title={tc("deleteNamedConfirm", { name: agent.name })}
            description={t("removesAgentEveryVersion")}
            confirmLabel={t("delete")}
            confirmText={agent.slug}
            destructive
            loading={remove.isPending}
            onConfirm={async () => {
              await remove.mutateAsync(id);
              router.push(ROUTES.AGENTS);
            }}
          />
        )}

        {problems.length > 0 && (
          <PublishRefusal
            problems={problems}
            fixes={fixes}
            canEdit={canEdit}
            onFix={handleFix}
            fixing={fixing}
            isModelProblem={(problem) =>
              configProblems.some(
                (found) => found.field === "model_profile_id" && found.message === problem,
              )
            }
            onGoToModel={goToModel}
          />
        )}

        {/* Tabs, because the alternative was a single column of eleven cards and
          a page of scroll between the instructions and the version history.
          Grouped by the question being answered, not by implementation. */}
        {ownedByWorkflow !== null && (
          <Alert>
            <Workflow className="h-4 w-4" />
            <AlertDescription className="flex flex-wrap items-center gap-3">
              <span className="min-w-0 flex-1">{t("ownedByWorkflow")}</span>
              <Button asChild size="sm" variant="outline">
                <Link href={ROUTES.WORKFLOW_DETAIL(ownedByWorkflow)}>{t("openWorkflow")}</Link>
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {/* Above the tabs, whatever tab is open: a reference to something deleted
          is refused at publish, and the panel that would have listed it belongs
          to a capability the agent may not even have switched on. */}
        <StaleReferences
          spec={spec}
          collections={collections}
          contextFiles={contextFiles}
          contextTotal={contextCount}
          skills={[...skills, ...archivedSkills]}
          skillTotal={skillCount + archivedSkillCount}
          connections={[...mcpConnections, ...archivedMcpConnections]}
          catalog={mcpCatalog}
          loaded={referenceListsLoaded}
          onRemove={update}
          disabled={!canEdit}
        />

        {firstPublished && (
          <div className="border-border bg-muted/40 mb-6 flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3">
            <Radio className="text-muted-foreground size-4 shrink-0" aria-hidden />
            <p className="min-w-0 flex-1 text-sm">{t("firstPublishNext")}</p>
            <Button
              size="sm"
              onClick={() => {
                improveView.open("baseline");
                setFirstPublished(false);
              }}
            >
              {t("setBaseline")}
            </Button>
            <IconButton aria-label={tc("dismiss")} onClick={() => setFirstPublished(false)}>
              <X />
            </IconButton>
          </div>
        )}

        {evalsReason && (
          <span id={evalsWhy} className="sr-only">
            {evalsReason}
          </span>
        )}
        {gapsReason && (
          <span id={gapsWhy} className="sr-only">
            {gapsReason}
          </span>
        )}
        <ArchiveStopsCard agentId={id} enabled={canEdit && agent.status !== "archived"} />
        <HousekeepingStrip storageId={id}>
          <ArchivedReferences
            spec={spec}
            collections={collections}
            skills={archivedSkills}
            connections={archivedBoundConnections}
            canRestoreConnections={can(Perm.mcpManage)}
            onUnbind={update}
            canUnbind={canEdit}
          />
          {canEdit && (
            <ExpensiveModelNotice
              agentId={id}
              draftProfileId={spec.model_profile_id ?? null}
              servedProfileId={served?.spec.model_profile_id ?? null}
              profiles={profiles}
              canAddModel={can(Perm.modelsManage)}
              canCompare={canViewRuns && couldStartEvals}
              hasDataset={runsADataset}
              onSwitch={(model_profile_id) => update({ model_profile_id })}
            />
          )}
          {finding && (
            <AgentReview
              agent={agent}
              finding={finding}
              onArchive={() => setConfirming("archive")}
              onDelete={() => setConfirming("delete")}
              onRemove={(resource) => update(withoutArchived(spec, resource))}
            />
          )}
        </HousekeepingStrip>
        <Tabs value={tab} onValueChange={setTab} className="flex flex-1 flex-col">
          {phone && (
            <SectionPicker
              label={tc("chooseSection", {
                section: sections.find(({ id }) => id === tab)?.label ?? t("build"),
              })}
              active={tab}
              sections={sections}
              onChange={setTab}
            />
          )}
          <TabsList hidden={phone} data-responsive-tab-activation>
            <TabsTrigger value="build" data-tour="agent-tab-build">
              <SlidersHorizontal className="size-4 shrink-0" aria-hidden />
              {t("build")}
            </TabsTrigger>
            <TabsTrigger value="toolbox" data-tour="agent-tab-toolbox">
              <Wrench className="size-4 shrink-0" aria-hidden />
              {t("toolbox")}
            </TabsTrigger>
            {
              <TabsTrigger value="mcp" data-tour="agent-tab-mcp">
                <Plug className="size-4 shrink-0" aria-hidden />
                {t("mcpServers")}
              </TabsTrigger>
            }
            <TabsTrigger value="limits" data-tour="agent-tab-limits">
              <ShieldCheck className="size-4 shrink-0" aria-hidden />
              {t("limits")}
            </TabsTrigger>
            {
              <TabsTrigger value="availability" data-tour="agent-tab-availability">
                <Radio className="size-4 shrink-0" aria-hidden />
                {t("availability")}
              </TabsTrigger>
            }
            <TabsTrigger value="background" data-tour="agent-tab-background">
              <CalendarClock className="size-4 shrink-0" aria-hidden />
              {t("background")}
            </TabsTrigger>
            {(canViewRuns || tab === "evals") && (
              <TabsTrigger
                value="evals"
                data-tour="agent-tab-evals"
                aria-describedby={evalsReason ? evalsWhy : undefined}
                title={evalsReason}
              >
                <span className="relative inline-flex shrink-0" aria-hidden>
                  <FlaskConical className="size-4" />
                  {evalsReason && <AttentionDot testId="evals-attention" />}
                </span>
                {t("evals")}
              </TabsTrigger>
            )}
            {canViewRuns && (
              <TabsTrigger
                value="gaps"
                data-tour="agent-tab-gaps"
                aria-describedby={gapsReason ? gapsWhy : undefined}
                title={gapsReason}
              >
                <span className="relative inline-flex shrink-0" aria-hidden>
                  <SearchX className="size-4" />
                  {gapsReason && <AttentionDot testId="gaps-attention" />}
                </span>
                {tGaps("tab")}
              </TabsTrigger>
            )}
            <TabsTrigger value="history" data-tour="agent-tab-history">
              <History className="size-4 shrink-0" aria-hidden />
              {t("history")}
            </TabsTrigger>
          </TabsList>

          <TabsContent value="build" className="mt-4 space-y-4">
            <Card data-tour="agent-instructions">
              <CardContent className="p-4 sm:p-5">
                <InstructionsEditor
                  // Named, because a placeholder is not a label: it is the only
                  // accessible name this control had, and it is the one thing that
                  // disappears the moment somebody types into it.
                  label={t("instructions2")}
                  toolbar={
                    <>
                      <div
                        data-tour="agent-instructions-header"
                        className="flex min-w-0 flex-1 items-center gap-1"
                      >
                        <CardTitle className="min-w-0 truncate text-sm">
                          {t("instructions")}
                        </CardTitle>
                        <ContextHelp>{t("agentAposSBehaviour")}</ContextHelp>
                      </div>
                      <MarkdownModeToggle
                        compact
                        mode={instructionsMode}
                        onChange={setInstructionsMode}
                      />
                    </>
                  }
                  value={spec.instructions}
                  onChange={(instructions) => update({ instructions })}
                  disabled={!canEdit}
                  placeholder={t("youAreSupportCopilot")}
                  textareaRef={instructionsBox}
                  mode={instructionsMode}
                  variables={[
                    ...promptVariables,
                    ...(spec.variables ?? []).map((variable) => ({
                      name: variable.name,
                      description: variable.description ?? variable.value,
                    })),
                  ]}
                />
              </CardContent>
            </Card>

            <div
              data-agent-build-settings
              className="bg-card divide-border divide-y rounded-xl border"
            >
              {/* The model, then how it is asked: one card, apart from the
                instructions, which are a thing to read rather than to set. */}
              <BuildSection
                ref={attachModelCard}
                data-tour="agent-model"
                title={t("model")}
                // The card never folds, and the picker under it names the model in
                // use ("Current model"), so the header says only what it does not.
                summary={
                  profilesStatus === "failed"
                    ? tAgents("modelsCouldNotBeListed")
                    : profilesStatus === "pending"
                      ? tc("loading")
                      : profiles.some((profile) => profile.id === spec.model_profile_id)
                        ? undefined
                        : spec.model_profile_id
                          ? t("namedMissing", { name: spec.model_profile_id })
                          : t("organizationDefault")
                }
                headerEnd={<ContextHelp>{t("howAgentAsksIts")}</ContextHelp>}
                collapsible={false}
                framed={false}
                className="scroll-mt-4"
              >
                <div className="space-y-2">
                  <div className="space-y-2" data-tour="agent-model-picker">
                    <ModelProfilePicker
                      // A model profile is `models:manage`, which somebody who
                      // may edit this agent need not hold - and both halves of this
                      // panel write one: the form posts `/providers/model-profiles`
                      // and the bin deletes one from under every agent pointed at
                      // it. Ungated, they were a 403 dressed as a control, the same
                      // way Connect server below would be without its own gate.
                      allowAdd={can(Perm.modelsManage)}
                      // The Builder is where an organization's models are managed,
                      // so it is the one panel that also takes one away.
                      allowRemove={can(Perm.modelsManage)}
                      findings={unusedModels}
                      requireOrganizationKey={spec.model_credential_mode !== "personal"}
                      profiles={profiles}
                      profilesStatus={profilesStatus}
                      value={spec.model_profile_id ?? null}
                      onChange={(model_profile_id) => update({ model_profile_id })}
                      disabled={!canEdit}
                    />
                    {/* Said where the missing control would be, because publish
                    would otherwise be the first thing to say it. */}
                    {modelDeadEnd && (
                      <p className="text-muted-foreground text-xs">
                        {t("noModelNeedsConnections")}
                      </p>
                    )}
                  </div>
                  <div className="space-y-2">
                    <MoreOptions
                      label={`${t("modelCredentialMode")} · ${t(spec.model_credential_mode === "personal" ? "personalModelKey" : "organizationModelKey")}`}
                    >
                      <fieldset className="space-y-2" data-tour="agent-model-credentials">
                        <legend className="text-sm font-medium">{t("modelCredentialMode")}</legend>
                        <div className="grid gap-1 sm:grid-cols-2">
                          {(["organization", "personal"] as const).map((mode) => (
                            <label key={mode} className="flex min-h-10 items-center gap-2 text-sm">
                              <input
                                type="radio"
                                className={NATIVE_CHOICE}
                                name="model-credential-mode"
                                value={mode}
                                checked={(spec.model_credential_mode ?? "organization") === mode}
                                disabled={!canEdit}
                                onChange={() => update({ model_credential_mode: mode })}
                              />
                              {t(
                                mode === "organization"
                                  ? "organizationModelKey"
                                  : "personalModelKey",
                              )}
                            </label>
                          ))}
                        </div>
                        {spec.model_credential_mode === "personal" && (
                          <p className="text-muted-foreground text-xs">
                            {t("personalModelLimits")}
                          </p>
                        )}
                      </fieldset>
                    </MoreOptions>
                    <MoreOptions label={t("modelSettings")}>
                      <ModelSettingsForm
                        value={spec.model_settings}
                        onChange={(model_settings) => update({ model_settings })}
                        disabled={!canEdit}
                      />
                      {capabilities
                        .filter((entry) => entry.id === THINKING_ID)
                        .map((definition) => (
                          <div key={definition.id} className="border-t pt-4">
                            <ThinkingSetting
                              definition={definition}
                              binding={spec.capabilities.find(
                                (binding) => binding.id === THINKING_ID,
                              )}
                              onToggle={() => toggleCapability(THINKING_ID)}
                              onChange={updateCapability}
                              disabled={!canEdit}
                            />
                          </div>
                        ))}
                      <div data-tour="agent-answer-format" className="space-y-3 border-t pt-4">
                        <div>
                          <h3 className="text-sm font-medium">{tAnswer("title")}</h3>
                          <p className="text-muted-foreground text-xs">{tAnswer("description")}</p>
                        </div>
                        <AnswerFormatForm
                          value={spec.output_schema ?? null}
                          onChange={(output_schema) => update({ output_schema })}
                          disabled={!canEdit}
                        />
                      </div>
                    </MoreOptions>
                  </div>
                </div>
              </BuildSection>

              <PromptVariablesPanel
                framed={false}
                system={promptVariables}
                custom={spec.variables ?? []}
                timeZone={spec.time_zone ?? "system"}
                disabled={!canEdit}
                onInsert={insertVariableAtCaret}
                onCustomChange={(variables) => update({ variables })}
                onTimeZoneChange={(time_zone) => update({ time_zone })}
              />

              <VoiceCard
                framed={false}
                collapsible
                value={spec.speech_to_text}
                onChange={(speech_to_text) => update({ speech_to_text })}
                conversation={{
                  agentId: id,
                  value: spec.voice,
                  onChange: (voice) => update({ voice }),
                  hasGuardrails: spec.capabilities.some(
                    (binding) => binding.id === "guardrails" && binding.enabled !== false,
                  ),
                }}
                disabled={!canEdit}
              />
              <AttachmentReaderSection
                value={spec.attachment_reader}
                onChange={(attachment_reader) => update({ attachment_reader })}
                disabled={!canEdit}
              />
              <StartersPanel
                framed={false}
                draws={spec.capabilities.some(
                  (binding) => binding.id === VISUALS_ID && binding.enabled !== false,
                )}
                starters={spec.starters ?? []}
                showStarters={spec.show_starters ?? true}
                onShowStartersChange={(show_starters) => update({ show_starters })}
                icons={spec.starter_icons ?? {}}
                titles={spec.starter_titles ?? {}}
                disabled={!canEdit}
                onChange={(starters, starter_icons, starter_titles) =>
                  update({
                    starters,
                    starter_icons,
                    starter_titles,
                  })
                }
              />
            </div>
          </TabsContent>

          <TabsContent value="toolbox" className="mt-4 space-y-4">
            <Card data-tour="agent-capabilities">
              <CardHeader data-tour="agent-capabilities-header">
                <CardTitle>{t("capabilities")}</CardTitle>
              </CardHeader>
              <CardContent>
                <CapabilityWorkbench
                  agentId={id}
                  catalog={grantable}
                  selected={spec.capabilities}
                  onToggle={toggleCapability}
                  onChange={updateCapability}
                  // Delegates are top level on the spec rather than inside the
                  // delegation capability's config, so the panel that edits them
                  // is handed that slice as well as the binding.
                  subagents={spec.subagents ?? []}
                  onSubagentsChange={(subagents) => update({ subagents })}
                  externalAgents={spec.external_agents ?? []}
                  onExternalAgentsChange={(external_agents) => update({ external_agents })}
                  skipDocumentTextCompanions={spec.skip_document_text_companions ?? false}
                  onSkipDocumentTextCompanionsChange={(skip_document_text_companions) =>
                    update({ skip_document_text_companions })
                  }
                  resources={resources}
                  // So promoting a specialist that runs on the parent's model can
                  // resolve one for the standalone agent it becomes.
                  modelProfileId={spec.model_profile_id ?? null}
                  disabled={!canEdit}
                  configProblems={configProblems}
                  system={undefined}
                />
              </CardContent>
            </Card>
          </TabsContent>

          {/* Its own tab rather than the tail of the Toolbox. The two answer
            different questions - what this agent can do, and what it reaches
            outside the deployment for - and the picker embeds the whole server
            catalog, so it pushed the capability workbench off the top of the
            screen on any organization with more than a handful of servers. */}
          <TabsContent value="mcp" className="mt-4 space-y-4">
            <Card data-tour="agent-mcp">
              {/* The passive tour points here rather than at the card: the picker
                below embeds the whole server catalog, so the card runs well past
                the bottom of the screen and a spotlight on it lit the entire
                viewport — a highlight that highlights nothing, with the caption
                stranded in the one dim strip left (#624). The card keeps its own
                anchor for the guided flow, which needs the list itself reachable
                so the reader can tick a server. */}
              <CardHeader data-tour="agent-mcp-intro">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-1">
                    <CardTitle>{t("mcpServers")}</CardTitle>
                    <ContextHelp>
                      <span className="block space-y-2">
                        <span className="block">
                          {t.rich("mcpServersDescription", {
                            servers: (chunks) => (
                              <Link href={ROUTES.MCP_SERVERS} className="underline">
                                {chunks}
                              </Link>
                            ),
                          })}
                        </span>
                        <span className="block">{t("twoLimitsWorthKnowing")}</span>
                      </span>
                    </ContextHelp>
                  </div>
                  {/* Connecting a server was a different page, and the trip was
                    the problem: the moment you need one is while binding tools
                    to an agent, and leaving the Builder to get it meant leaving
                    an unsaved draft. The dialog holds the real catalog rather
                    than a second copy of the connect form - one flow, one set
                    of refusals, and the connection it creates lands in the same
                    cache this picker reads. */}
                  {can(Perm.mcpManage) && (
                    <Button
                      variant="outline"
                      size="sm"
                      data-tour="agent-mcp-connect"
                      onClick={() => setConnectingMcp(true)}
                    >
                      <Plug className="h-3.5 w-3.5" />
                      {t("connectServer")}
                    </Button>
                  )}
                </div>
              </CardHeader>
              <CardContent>
                <McpToolLoadNotice
                  className="mb-4"
                  spec={spec}
                  connections={mcpConnections}
                  personalConnections={myMcpConnections}
                  onEnableToolSearch={() =>
                    update({ capabilities: enableMcpToolSearch(spec.capabilities) })
                  }
                  disabled={!canEdit}
                />
                <McpServerPicker
                  connections={mcpConnections}
                  catalog={mcpCatalog}
                  value={spec.mcp_servers}
                  onChange={(mcp_servers) => update({ mcp_servers })}
                  personalConnections={myMcpConnections}
                  onConnectOwn={connectOwnServer}
                  onSignInOwn={signInOwnServer}
                  onDisconnectOwn={(connection) => {
                    removeMyMcpConnection(connection.id).catch((caught: unknown) =>
                      toast.error(getErrorMessage(caught, tErrors)),
                    );
                  }}
                  onConfigure={(entry, scope) => {
                    if (scope === "organization") setConnectingServer(entry);
                    else setConnectingOwnServer(entry);
                  }}
                  onTools={async (ref, connection, name) => {
                    setToolBinding(bindingKey(ref));
                    // A connection nobody has checked has no tool list; check it
                    // here for whoever may, rather than sending them to the servers
                    // page to press the button and find their way back.
                    try {
                      const { connection: probed, error } = await toolsForBinding(
                        connection,
                        can(Perm.mcpManage) ? probeMcpConnection : null,
                      );
                      if (error !== null) toast.error(error);
                      setToolPicker(toolChoice(ref, probed, name));
                    } catch (caught) {
                      toast.error(getErrorMessage(caught, tErrors));
                      setToolPicker(toolChoice(ref, connection, name));
                    }
                  }}
                  onConnect={connectServer}
                  disabled={!canEdit}
                />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="limits" className="mt-4 space-y-4">
            <Card data-tour="agent-limits">
              <CardHeader>
                <div className="flex items-center gap-1">
                  <CardTitle>{t("runLimits")}</CardTitle>
                  <ContextHelp>{t("agentAposSOwn")}</ContextHelp>
                </div>
              </CardHeader>
              <CardContent className="space-y-5">
                {/* The figures in one row, the switches in a list under them: a
                    switch in a half-width grid cell sat a column away from its
                    label, and Code mode was left alone in its row. */}
                <div className="grid gap-4 sm:grid-cols-3">
                  <div className="space-y-2">
                    <div className="flex items-center gap-1">
                      <Label htmlFor="monthly">
                        {t("monthlyUsd", { currency: money.currency ?? "—" })}
                      </Label>
                      <ContextHelp>{t("monthlyUsdHint")}</ContextHelp>
                    </div>
                    <MonetaryInput
                      id="monthly"
                      monetary={monetary}
                      field="monthly_usd"
                      value={spec.budget?.monthly_usd ?? ""}
                      disabled={!canEdit}
                      onValueChange={(value, input) =>
                        update({
                          budget: value
                            ? {
                                monthly_usd: Number(value),
                                monetary_inputs: input ? { monthly_usd: input } : {},
                                ...(spec.budget?.hourly_percent == null
                                  ? {}
                                  : { hourly_percent: spec.budget.hourly_percent }),
                              }
                            : clearedBudget,
                        })
                      }
                      placeholder={t("noLimit")}
                    />
                  </div>
                  {spec.budget?.monthly_usd != null && (
                    <div className="space-y-2">
                      <div className="flex items-center gap-1">
                        <Label htmlFor="hourly-percent">{t("hourlyPercent")}</Label>
                        <ContextHelp>{t("hourlyPercentHint")}</ContextHelp>
                      </div>
                      <Input
                        id="hourly-percent"
                        type="number"
                        step="1"
                        min="1"
                        max="100"
                        value={spec.budget.hourly_percent ?? 10}
                        disabled={!canEdit}
                        onChange={(event) =>
                          update({
                            budget: {
                              ...spec.budget,
                              hourly_percent: Number(event.target.value) || 10,
                            },
                          })
                        }
                      />
                    </div>
                  )}
                  <div className="space-y-2">
                    <div className="flex items-center gap-1">
                      <Label htmlFor="max-steps">{t("maxStepsPerRun")}</Label>
                      <ContextHelp>{t("howManyModelRequests")}</ContextHelp>
                    </div>
                    <Input
                      id="max-steps"
                      type="number"
                      step="1"
                      min="1"
                      max="200"
                      value={spec.max_steps ?? ""}
                      disabled={!canEdit}
                      onChange={(event) =>
                        update({
                          max_steps: event.target.value ? Number(event.target.value) : null,
                        })
                      }
                    />
                  </div>
                </div>
                <div className="divide-border divide-y rounded-lg border [&>*]:px-4 [&>*]:py-3">
                  <LoopGuardFields
                    value={spec.loop_guard}
                    onChange={(loop_guard) => update({ loop_guard })}
                    disabled={!canEdit}
                  />
                  <CodeModeField
                    value={spec.code_mode}
                    onChange={(code_mode) => update({ code_mode })}
                    disabled={!canEdit}
                  />
                  <UnattendedApprovalField
                    value={spec.unattended_approval}
                    onChange={(unattended_approval) => update({ unattended_approval })}
                    disabled={!canEdit}
                  />
                </div>
              </CardContent>
            </Card>
            {/* Beside the budget rather than in a settings page of its own: the two
              questions are "how much may this agent spend" and "who is told when
              it stops", and answering the first without the second is how a run
              stops quietly. */}
            <div className="bg-card divide-border divide-y rounded-xl border">
              <ReviewersCard
                value={spec.reviewers}
                onChange={(reviewers) => update({ reviewers })}
                disabled={!canEdit}
              />
              {canEdit && (
                <ApprovalReviewerCard
                  value={spec.approval_reviewer}
                  onChange={(approval_reviewer) => update({ approval_reviewer })}
                />
              )}
              {canEdit && (
                <ToolCallJudgeCard
                  value={spec.tool_call_judge}
                  onChange={(tool_call_judge) => update({ tool_call_judge })}
                />
              )}
              <AlertsPanel
                value={spec.notifications}
                onChange={(notifications) => update({ notifications })}
                disabled={!canEdit}
                approvals
              />
              <ObservabilityCard
                value={spec.observability}
                onChange={(observability) => update({ observability })}
                disabled={!canEdit}
                agentName={spec.name}
              />
            </div>
          </TabsContent>

          <TabsContent value="availability" className="mt-4 space-y-4">
            {/* With a suggestion, the card above the tabs already reports the usage. */}
            {!finding && <UsageCard resourceType="agent" resourceId={id} />}
            {spec.model_credential_mode === "personal" && (
              <p role="status" className="bg-muted text-muted-foreground rounded-xl p-4 text-sm">
                {t("personalModelLimits")}
              </p>
            )}
            {/* Where people reach it first - a website, a page, the API - then the
                chat apps, then what runs it on its own. Two cards here were both
                called "where", and the one most people came for was last. */}
            <div data-tour="agent-availability">
              <EmbedsPanel
                agentId={id}
                canManage={canPublish}
                personalModel={spec.model_credential_mode === "personal"}
              />
            </div>
            <ExposuresPanel
              personalModel={spec.model_credential_mode === "personal"}
              agentId={id}
              canManage={canPublish}
              hasWorkspace={spec.capabilities.some(
                (binding) => binding.id === SANDBOX_ID && binding.enabled !== false,
              )}
            />
            <A2aPanel agent={agent} canManage={canPublish} />
          </TabsContent>

          {/* What it does with nobody at the keyboard: what needs a person
              first, its routines and watches, then what they last did. */}
          <TabsContent value="background" className="mt-4 space-y-4">
            <BackgroundWork agentId={id} canViewRuns={canViewRuns}>
              {/* Managing a trigger is the same floor as running the agent, not
                publishing it - the server resolves `agents:run` per row. */}
              <TriggersPanel
                agentId={id}
                canCreate={agent.can_run && spec.model_credential_mode !== "personal"}
                reachesPersonal={
                  spec.capabilities.some(
                    (binding) =>
                      PERSONAL_CAPABILITIES.includes(binding.id) && binding.enabled !== false,
                  ) || spec.mcp_servers.some((server) => server.account === "personal")
                }
              />
            </BackgroundWork>
          </TabsContent>

          <TabsContent value="history" className="mt-4 space-y-4">
            {/* The first publish mints `production`; before it there is nothing
                to point anywhere, and a card of explanation with nothing under
                it read as a page that failed to load. */}
            {agent.current_version_id !== null && (
              <Card>
                <CardHeader>
                  <div className="flex items-center gap-1">
                    <CardTitle>{t("environments")}</CardTitle>
                    <ContextHelp>{t("namedPointersAtPublished")}</ContextHelp>
                  </div>
                </CardHeader>
                <CardContent>
                  <EnvironmentsPanel agentId={id} canManage={canPublish} system={false} />
                </CardContent>
              </Card>
            )}

            <Card data-tour="agent-history">
              <CardHeader>
                <div className="flex items-center gap-1">
                  <CardTitle>{t("versions")}</CardTitle>
                  <ContextHelp>{t("eachPublishFreezesSpec")}</ContextHelp>
                </div>
              </CardHeader>
              <CardContent className="space-y-2">
                {promotion.dialog}
                <VersionHistory
                  agentId={id}
                  currentVersionId={agent.current_version_id}
                  draftSpec={spec}
                  canRestore={canPublish}
                  onRestore={(versionId) =>
                    // Restoring replaces the draft server-side; clearing the local
                    // spec is the once-only adoption effect's cue to take the new one.
                    rollback.mutate(versionId, { onSuccess: () => setSpec(null) })
                  }
                  restoring={rollback.isPending}
                  environments={environments}
                  onPromote={promotion.request}
                  promoting={promotion.promoting}
                  compareFrom={compareFrom}
                  compareTo={compareTo}
                  testedSpec={testedSpec ? { spec: testedSpec, label: t("draftAsTested") } : null}
                  testedSpecError={testedSpecError}
                />
              </CardContent>
            </Card>
            {canViewRuns && <ImprovementHistory agentId={id} />}
          </TabsContent>

          {
            <TabsContent value="evals" className="mt-4 flex min-h-0 flex-1 flex-col gap-4">
              {canViewRuns ? (
                <>
                  {canEdit && (
                    <AssistantStrip
                      agentId={id}
                      storedDraft={agent.draft_spec}
                      canCheck={canTestDraft}
                      persist={persist}
                      onDraft={setSpec}
                    />
                  )}
                  <EvalsPanel
                    agentId={id}
                    canStart={canStartEvals}
                    actions={
                      canEdit ? (
                        <ImproveButton
                          agentId={id}
                          persist={persist}
                          onStart={() => improveView.open("new")}
                          tour="agent-improve"
                        />
                      ) : undefined
                    }
                  />
                  <EvalSuitesCard agentId={id} canManage={canStartEvals && canEdit} />
                </>
              ) : (
                <RunsPermissionNotice />
              )}
            </TabsContent>
          }
          {canViewRuns && (
            <TabsContent value="gaps" className="mt-4 flex min-h-0 flex-1 flex-col">
              <div data-tour="agent-gaps" className="flex min-h-0 flex-1 flex-col gap-4">
                <KnowledgeGapsPanel
                  scope={{ kind: "agent", id }}
                  topicId={gapTopic}
                  onTopicChange={(topic) =>
                    topic === null ? gapTopicView.close() : gapTopicView.open(topic)
                  }
                  status={gapStatus(gapStatusParam)}
                  onStatusChange={(next) => setGapStatusParam(next === "open" ? null : next)}
                  action={
                    canEdit && (
                      <ImproveLink
                        agentId={id}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        <TrendingUp className="h-4 w-4" aria-hidden />
                        {/* On a phone the toolbar keeps one row: the icon, named for readers. */}
                        <span className="max-sm:sr-only">{t("improveFromGaps")}</span>
                      </ImproveLink>
                    )
                  }
                />
              </div>
            </TabsContent>
          )}
        </Tabs>
      </div>
      {improveMode !== null && (
        <StartImprovementDialog
          agent={agent}
          allowed={canEdit && canViewRuns}
          onClose={() => {
            setUrlParam("improveDataset", null);
            improveView.close();
          }}
        />
      )}
      {resourceCreation.dialogs}
      {testing && canEdit && (
        <TestPanel
          agentId={id}
          currentVersionId={agent.current_version_id}
          environments={environments}
          draftSpec={spec}
          saving={isDirty || saveDraft.isPending}
          onClose={() => toggleTesting(false)}
        />
      )}
    </div>
  );
}

/**
 * The Builder's own skeleton.
 *
 * None of the shared variants fit: this page is a breadcrumbed header with four
 * actions, an eight-tab strip, and a card whose body is dominated by a ten-row
 * textarea. Approximating that with a card grid would move the tab strip the
 * moment the agent arrived, which is the jump the skeleton exists to prevent.
 * `ConversationSkeleton` in `chat-container.tsx` is the same argument.
 */
function BuilderSkeleton({ tab }: { tab: string }) {
  const t = useTranslations("pages.agents");
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      aria-label={t("loading")}
      className="min-w-0 space-y-6"
    >
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <Skeleton className="size-12 rounded-full" />
            <Skeleton className="h-8 w-52 max-w-full" />
          </span>
        }
        breadcrumbs={[{ label: t("agents"), href: ROUTES.AGENTS }, { label: "…" }]}
        badges={
          <>
            <Skeleton className="h-5 w-20 rounded-full" />
            <Skeleton className="h-5 w-40 rounded-full" />
          </>
        }
        actions={
          <div aria-hidden="true" className="flex flex-wrap gap-2">
            {["w-20", "w-36", "w-56", "w-32", "w-24", "w-9", "w-28"].map((width, index) => (
              <Skeleton
                key={index}
                className={cn(
                  "touch:min-h-10 h-10 rounded-lg",
                  width,
                  index > 1 && "hidden md:block",
                )}
              />
            ))}
          </div>
        }
      />

      {/* Tab strip - one placeholder per tab, at the width its label takes.
          Keyed by position rather than by the width class: the classes repeat,
          which React reported as duplicate keys on every load of this page. */}
      <div className="border-border touch:min-h-10 flex h-9 max-w-full min-w-0 items-center gap-3 overflow-hidden border-b px-2">
        {["w-12", "w-20", "w-28", "w-16", "w-24", "w-24", "w-16", "w-28", "w-16"].map(
          (width, index) => (
            <div
              key={index}
              className={cn("bg-foreground/10 h-4 shrink-0 animate-pulse rounded-md", width)}
            />
          ),
        )}
      </div>

      {tab === "build" ? (
        <Card aria-hidden="true">
          <CardContent className="space-y-2 p-4 sm:p-5">
            <div className="flex h-9 items-center justify-between">
              <Skeleton className="h-4 w-28" />
              <Skeleton className="h-8 w-24 rounded-lg" />
            </div>
            <Skeleton className="border-input h-64 w-full rounded-xl border" />
          </CardContent>
        </Card>
      ) : (
        <div aria-hidden="true" className="border-border bg-card min-h-96 rounded-xl border p-5">
          <div className="bg-muted h-5 w-36 animate-pulse rounded" />
          <div className="bg-muted mt-5 h-32 w-full animate-pulse rounded-lg" />
        </div>
      )}
    </div>
  );
}
