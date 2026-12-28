"use client";

import { normalizeIdentifier } from "@/lib/normalize-identifier";
import { useEffect, useMemo, useState } from "react";
import { Plug, Plus, Settings2, ListPlus } from "lucide-react";
import { McpTemplateDialog } from "./mcp-template-dialog";
import { toast } from "sonner";

import {
  Badge,
  Button,
  ConfirmDialog,
  ListCard,
  ListCardEmpty,
  Pager,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
} from "@/components/ui";
import { LoadingState, ErrorState } from "@/components/states";
import { ListFilters } from "@/components/ui/list-filters";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { McpServerCard } from "@/components/mcp/mcp-server-card";
import {
  BUILT_IN_CATEGORIES,
  BuiltInIntegrationCards,
  useBuiltInCatalog,
} from "@/components/mcp/built-in-integrations";
import { StatusDot } from "@/components/agents/status-badge";
import type { RingTone } from "@/components/ui/status-ring";
import { McpConnectionDialog } from "@/components/mcp/mcp-connection-dialog";
import { ArchivedMcpConnections } from "@/components/mcp/archived-mcp-connections";
import { serverKeyOf, useMcpFindingActions } from "@/components/mcp/mcp-review";
import {
  FindingActions,
  FindingSlot,
  HIDDEN,
  HiddenByYou,
  HousekeepingBanner,
  ReviewFilter,
} from "@/components/housekeeping";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { ServerConnectionsDialog } from "@/components/mcp/server-connections-dialog";
import { McpToolPickerDialog } from "@/components/mcp/mcp-tool-picker-dialog";
import {
  type ConnectionFormValues,
  type DraftState,
  type Scope,
  type ToolPickerState,
} from "@/components/mcp/mcp-server-list-types";
import { useMcpServers } from "@/hooks";
import { usePermissions } from "@/hooks/use-permissions";
import { coversOrganization, Perm } from "@/types/permissions";
import { useCreatedToast } from "@/hooks/use-created-toast";
import {
  MCP_PAGE_SIZE,
  useMcpCatalog,
  useMcpCatalogEvery,
  useMcpCatalogPage,
  useMcpServerEntry,
} from "@/hooks/use-mcp-servers";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import type { McpConnectionRecord } from "@/lib/mcp-connections-api";
import { startMcpOAuth } from "@/lib/mcp-connections-api";
import {
  type McpOAuthClient,
  mcpOAuthClient,
  needsGoogleOAuthClient,
  rememberMcpOAuthReturn,
  secretWithoutClientId,
} from "@/lib/mcp-oauth";
import {
  connectionState,
  CUSTOM_CATEGORY,
  categoryLabel,
  customRows,
  freePrefix,
  isReviewed,
  MCP_AUTH_LABEL,
  MCP_STATE_LABEL,
  rowsForEntries,
  slugForPrefix,
} from "@/lib/mcp-servers";
import type { McpServerRow } from "@/lib/mcp-servers";
import { setUrlParam } from "@/lib/utils";
import type { McpAuthKind, McpServerStateFilter } from "@/types/mcp";
import type { AudiencePayload } from "@/types/sharing";
import { useTranslations } from "next-intl";

const NAME_PATTERN = /^[a-z0-9][a-z0-9-]{0,31}$/;

/** Familiar starting points from the curated catalog; the full catalog remains opt-in. */
const ONBOARDING_SERVICES = new Set([
  "github",
  "linear",
  "notion",
  "slack",
  "work-iq",
  "google-gmail",
  "google-calendar",
  "google-drive",
]);

/**
 * `?connect=<catalog key>` opens the personal connect flow for that server.
 *
 * The link an agent hands somebody when a binding to each person's own account
 * finds they have none: the backend writes it (`_personal_gap_briefing`), so the
 * parameter's name is a contract between the two rather than this file's own.
 */
const CONNECT_PARAM = "connect";

/**
 * Which server's accounts are open, by key: in the URL so a reload, a shared link
 * and the return from a provider's consent screen all land on that server's
 * accounts rather than on the list (#2301).
 */
const SERVER_PARAM = "server";

/** Which servers the list shows, in the URL like the other pages' To review filters. */
const SHOW_PARAM = "show";
const NO_TYPES = [] as const;
type ListState = McpServerStateFilter | "archived" | "review" | "hidden";
const SERVER_REVIEW_TYPES = ["mcp_connection"] as const;
const LIST_STATES: readonly ListState[] = [
  "all",
  "connected",
  "not-connected",
  "archived",
  "review",
  HIDDEN,
];

function bookmarkedState(persisted: boolean): ListState {
  /* v8 ignore next -- an SSR guard, and the test environment is jsdom */
  if (typeof window === "undefined") return "all";
  if (!persisted) return "all";
  const shown = new URL(window.location.href).searchParams.get(SHOW_PARAM);
  return LIST_STATES.find((each) => each === shown) ?? "all";
}

/** Where a consent started here comes back to: this page, with the server open. */
function serverReturn(key: string): string {
  const url = new URL(window.location.href);
  url.searchParams.set(SERVER_PARAM, key);
  return `${url.pathname}?${url.searchParams.toString()}`;
}

/**
 * A name nothing in this scope holds yet, for a second account on one server.
 *
 * A slug of the entry's key first (the name, not the namespace it lives in - so
 * `com.snitcher/snitcher` seeds `snitcher`, which the tool-prefix pattern accepts,
 * #1628); then `-2`, `-3` and so on. A name is unique per organization and becomes
 * the tool prefix, so seeding one already taken made the form's first submit a
 * guaranteed conflict, and each suffixed candidate stays within the pattern's 32.
 */
function freeName(row: McpServerRow, taken: Set<string>): string | undefined {
  const key = row.entry?.key;
  if (key === undefined) return undefined;
  const base = slugForPrefix(key);
  if (base === "") return undefined;
  return freePrefix(base, taken);
}

/** The row's sentence, from whichever side wrote it. */
function rowDescription(row: McpServerRow, t: (key: string) => string): string {
  if (row.descriptionKey !== null) return t(row.descriptionKey);
  return row.description ?? "";
}

interface McpServerListProps {
  presentation?: "catalog" | "onboarding";
  includeBuiltIn?: boolean;
  allowMcpServers?: boolean;
  /** Whether the caller holds `mcp:manage` and may manage organization accounts. */
  canManageOrganization: boolean;
  /** An embedded account picker starts on the service its caller needs. */
  initialServerKey?: string;
  /** The full page bookmarks its selection; an embedded picker keeps its caller’s URL. */
  persistSelection?: boolean;
  /** Disable only when the enclosing page already owns the initial organization read. */
  retryOrganizationOnMount?: boolean;
}

/**
 * Every MCP server, with connection state on the row rather than on a second page.
 *
 * The list is the catalog, because a catalog entry is not a sibling of a
 * connection - it is what a connection points at. Servers nobody curated appear
 * here too, so a credential is never reachable only from a URL somebody
 * remembers.
 *
 * Each row has two columns because there are genuinely two owners, and the
 * difference decides what the connection can be used for:
 *
 * - **Organization** - the organization's credential. The only kind an agent
 *   spec may name by id, because a published agent must not reach different
 *   tools depending on whose session built it. Gated on `mcp:manage`.
 * - **You** - your own credential. What an agent bound to *each person's own
 *   account* speaks through when you are the one talking to it, and what a
 *   `?connect=<key>` arrival from such an agent creates.
 *
 * OAuth is offered on the personal column only. A consent grant is one human's,
 * and holding it as the organization's would give everybody that member's
 * access and lose it the day their account closed. There is no endpoint for it,
 * so the row says why rather than showing a button that cannot work.
 */
/** Whether `scope` already holds an account on this server. */
function hasAccount(scope: Scope, row: McpServerRow): boolean {
  return (scope === "organization" ? row.organizations : row.personals).length > 0;
}

export function McpServerList({
  presentation = "catalog",
  includeBuiltIn = false,
  allowMcpServers = true,
  canManageOrganization,
  initialServerKey,
  persistSelection = true,
  retryOrganizationOnMount = true,
}: McpServerListProps) {
  const t = useTranslations("mcp");
  const integrationText = useTranslations("pages.mcp-servers");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const {
    organization,
    personal,
    recordTools,
    error: accountsError,
    isLoading: accountsLoading,
    retry,
  } = useMcpServers({
    retryOnMount: retryOrganizationOnMount,
    enabled: allowMcpServers,
  });
  const createdToast = useCreatedToast();
  // The whole curated catalog, for the category filter alone - see below.
  const catalog = useMcpCatalog(allowMcpServers);
  const { scopeOf } = usePermissions();
  const phone = usePhoneLayout();
  const canManageTemplates =
    allowMcpServers && canManageOrganization && coversOrganization(scopeOf(Perm.mcpManage));
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const onboarding = presentation === "onboarding";
  const featured = onboarding && !browsing;
  const [category, setCategory] = useState<string>("all");
  // "archived" lists the archived connections instead of the catalog: they hold
  // no server row of their own, since every listing behind the catalog leaves
  // them out. "review" lists the servers housekeeping suggests reviewing: the
  // organization's for whoever manages them, and the reader's own.
  const [state, setShownState] = useState<ListState>(() => bookmarkedState(persistSelection));
  const setState = (next: ListState) => {
    setShownState(next);
    // Suggestions carry no integration type, category or auth kind, so the review
    // takes none of those filters.
    if (next === "review") {
      setKind("all");
      setCategory("all");
      setAuth("all");
    }
    if (persistSelection) setUrlParam(SHOW_PARAM, next === "all" ? null : next);
  };
  const archivedView = state === "archived";
  const reviewView = state === "review";
  const hiddenView = state === HIDDEN;
  // A server housekeeping suggests reviewing says why on its card, as on every other tab.
  const suggestions = useHousekeepingFindings(
    allowMcpServers && !onboarding ? SERVER_REVIEW_TYPES : NO_TYPES,
  );
  // A suggestion names a connection, and a card holds its server's connections: a custom
  // server's card is keyed by its address, not by any one connection.
  const findingOf = (row: McpServerRow) =>
    suggestions.findings.find((each) =>
      [...row.organizations, ...row.personals].some((one) => one.id === each.resource_id),
    );
  const findingActions = useMcpFindingActions();
  // A suggestion is about a connection, so the review pages through connected servers
  // only and keeps the cards a suggestion names.
  const catalogState = archivedView || hiddenView ? "all" : reviewView ? "connected" : state;
  // What a server asks for, asked of the server like the category: the mirror's
  // rows say it only where the catalog check found it out (#2103).
  const [auth, setAuth] = useState<McpAuthKind | "all">("all");
  // The query, the category and the page all go to the server, because the list
  // is a request now rather than a filter over what the client holds. It held
  // the curated hundred and filtered them locally, which was right until 5,703
  // mirrored registry servers arrived behind them: filtering a page is filtering
  // whatever that page happened to contain, and so is ranking one.
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [kind, setKind] = useState<"all" | "built-in" | "mcp">("all");
  const showMcp = allowMcpServers && kind !== "built-in";
  const showBuiltIn = includeBuiltIn && kind !== "mcp";
  const catalogReady = allowMcpServers && (!includeBuiltIn || !accountsLoading);
  const builtIn = useBuiltInCatalog({
    enabled: showBuiltIn && !archivedView && !reviewView && !hiddenView,
    query,
    category,
    auth,
    state: catalogState,
  });
  const loadingBuiltIn = showBuiltIn && builtIn.isLoading && catalogState !== "all";
  // Built-ins take the first slots on the first page, so the server offset on
  // later pages excludes those slots.
  const visibleBuiltIn = page === 0 ? builtIn.entries : [];
  const paged = useMcpCatalogPage(
    query,
    category === "all" ? "" : category,
    auth === "all" ? "" : auth,
    page,
    showMcp && !featured && !loadingBuiltIn && !archivedView && !reviewView && !hiddenView,
    catalogState,
    {
      skip: Math.max(0, page * MCP_PAGE_SIZE - builtIn.entries.length),
      limit: MCP_PAGE_SIZE - visibleBuiltIn.length,
    },
  );
  const every = useMcpCatalogEvery(
    query,
    category === "all" ? "" : category,
    auth === "all" ? "" : auth,
    showMcp && reviewView,
    catalogState,
  );
  const listing = reviewView ? every : paged;

  // The API groups accessible accounts and applies every filter before paging,
  // including saved custom servers and connected entries outside this page.
  const rows = useMemo(
    () =>
      showMcp
        ? rowsForEntries(
            featured
              ? catalog.servers.filter(
                  (entry) => entry.gallery_visible !== false && ONBOARDING_SERVICES.has(entry.key),
                )
              : listing.servers,
            organization.connections,
            personal.connections,
          )
        : [],
    [
      showMcp,
      featured,
      catalog.servers,
      listing.servers,
      organization.connections,
      personal.connections,
    ],
  );

  const total = (showMcp ? listing.total : 0) + builtIn.entries.length;
  const pageCount = Math.max(1, Math.ceil(total / MCP_PAGE_SIZE));
  // A disconnect may remove the last result on a page. Wait for the new answer:
  // placeholder totals belong to the previous request while filters change.
  if (
    showMcp &&
    !featured &&
    !loadingBuiltIn &&
    !listing.isLoading &&
    !listing.isPlaceholderData &&
    page >= pageCount
  ) {
    setPage(pageCount - 1);
  }

  // Answered by the server rather than derived from the rows on screen: a page
  // holds whichever categories landed on it, so a filter built from one offers a
  // different set on page two.
  const categories = useMemo(
    () =>
      [
        ...new Set([
          ...(allowMcpServers
            ? [
                ...catalog.servers
                  .filter((entry) => entry.gallery_visible !== false)
                  .map((entry) => entry.category)
                  .filter(Boolean),
                CUSTOM_CATEGORY,
              ]
            : []),
          ...(includeBuiltIn ? BUILT_IN_CATEGORIES : []),
        ]),
      ].sort(),
    [allowMcpServers, catalog.servers, includeBuiltIn],
  );

  function ask(next: string) {
    setQuery(next);
    setPage(0);
  }

  function narrow(next: string) {
    setCategory(next);
    setPage(0);
  }

  const [draft, setDraft] = useState<DraftState | null>(null);
  // The open server by key, read from live data below: a disconnect then shows
  // at once, where a row held from the moment it opened kept the account on
  // screen until the dialog was closed and opened again.
  const [managingKey, setManagingKey] = useState<string | null>(
    () =>
      initialServerKey ??
      (typeof window === "undefined"
        ? null
        : new URL(window.location.href).searchParams.get(SERVER_PARAM)),
  );
  const manage = (key: string | null) => {
    setManagingKey(key);
    if (persistSelection) setUrlParam(SERVER_PARAM, key);
  };
  // A bookmarked custom or registry server may sit beyond the current page.
  // Resolve that one key, while page entries continue to supply live metadata.
  const { entry: bookmarkedEntry } = useMcpServerEntry(
    managingKey !== null &&
      !listing.servers.some((entry) => entry.key === managingKey) &&
      !catalog.servers.some((entry) => entry.key === managingKey)
      ? managingKey
      : null,
    allowMcpServers,
  );
  const managing = useMemo((): McpServerRow | null => {
    if (!catalogReady || managingKey === null) return null;
    const entry =
      listing.servers.find((each) => each.key === managingKey) ??
      catalog.servers.find((each) => each.key === managingKey) ??
      bookmarkedEntry;
    if (entry) {
      return rowsForEntries([entry], organization.connections, personal.connections)[0]!;
    }
    return (
      customRows(catalog.servers, organization.connections, personal.connections).find(
        (row) => row.key === managingKey,
      ) ?? null
    );
  }, [
    catalogReady,
    managingKey,
    listing.servers,
    catalog.servers,
    bookmarkedEntry,
    organization.connections,
    personal.connections,
  ]);
  const [submitting, setSubmitting] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [toolPicker, setToolPicker] = useState<ToolPickerState | null>(null);
  // The connection a disconnect has been asked for and not yet granted, and
  // whether a granted one is still in flight. `confirmBusy` is what makes a
  // second click a no-op: `window.confirm` blocked the thread, so a double
  // DELETE was impossible; a `ConfirmDialog` does not, so the guard has to.
  const [disconnecting, setDisconnecting] = useState<{
    scope: Scope;
    connection: McpConnectionRecord;
  } | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);

  const api = (scope: Scope) => (scope === "organization" ? organization : personal);

  const openDraft = (scope: Scope, row: McpServerRow, existing: McpConnectionRecord | null) => {
    // The dialog seeds its own fields from this - name, url and auth type off
    // the row and any connection being edited.
    setDraft({
      scope,
      row,
      existing,
      suggestedName: existing ? undefined : freeName(row, takenNames(scope)),
      needsLabel: existing === null && hasAccount(scope, row),
    });
  };

  /**
   * **Connect**: straight to the provider's sign-in for a catalog server that
   * signs in - its address, sign-in and prefix are the catalog's, so the form
   * had nothing left to ask - and the form for everything else. **Configure**
   * is the way to that form for the first kind.
   */
  const connect = (scope: Scope, row: McpServerRow) => {
    const name = freeName(row, takenNames(scope));
    // A second account goes through the form, where it is named.
    if (
      row.auth === "oauth" &&
      row.entry !== null &&
      name !== undefined &&
      !hasAccount(scope, row) &&
      !needsGoogleOAuthClient(row.url ?? "")
    ) {
      void handleOAuth(row, name, scope);
      return;
    }
    openDraft(scope, row, null);
  };

  /** The names this scope already holds, which a new connection cannot take. */
  const takenNames = (scope: Scope): Set<string> =>
    new Set(
      (scope === "organization" ? organization.connections : personal.connections).map(
        (connection) => connection.name,
      ),
    );

  /** Probe a server, returning its tools or null after saying why not. */
  const probe = async (scope: Scope, connection: McpConnectionRecord) => {
    setBusyId(connection.id);
    try {
      const result = await api(scope).test(connection.id);
      if (!result.ok) {
        toast.error(result.error ?? t("serverCouldNotBe"));
        return null;
      }
      recordTools(connection.id, result.tools);
      return result.tools;
    } catch (caught) {
      toast.error(getErrorMessage(caught, tErrors, t("checkFailed")));
      return null;
    } finally {
      setBusyId(null);
    }
  };

  const handleTools = async (scope: Scope, connection: McpConnectionRecord) => {
    const tools = await probe(scope, connection);
    if (!tools) return;
    setToolPicker({
      scope,
      name: connection.name,
      connection,
      tools,
      checked: new Set(
        connection.allowed_tools === null
          ? tools.map((tool) => tool.name)
          : connection.allowed_tools,
      ),
      appliesTo: "connection",
      ...(scope === "organization" ? { trustReadOnlyHints: connection.trust_read_only_hints } : {}),
    });
  };

  const handleOAuth = async (
    row: McpServerRow,
    name: string,
    scope: Scope = "personal",
    client?: McpOAuthClient,
    audience?: AudiencePayload,
    label?: string,
  ): Promise<boolean> => {
    setBusyId(row.key);
    try {
      const { authorization_url } = await startMcpOAuth(
        {
          name,
          url: row.url ?? "",
          catalog_key: row.entry?.key,
          ...(label ? { label } : {}),
          ...client,
          ...audience,
        },
        scope,
      );
      rememberMcpOAuthReturn(serverReturn(row.key));
      // `assign`, not a write to `href`: the React compiler reads a property
      // write on `window` as mutating a value from outside the component.
      // On success the browser navigates away - leave the row busy.
      window.location.assign(authorization_url);
      return true;
    } catch (caught) {
      toast.error(getErrorMessage(caught, tErrors, t("couldNotStartSign")));
      setBusyId(null);
      return false;
    }
  };

  // The key `?connect=` arrived with, read once. Lazily, so the server render -
  // which has no window - and the client's first render agree on a closed
  // dialog; the row it names is derived below rather than set from an effect.
  const [connectKey, setConnectKey] = useState<string | null>(() =>
    typeof window === "undefined"
      ? null
      : new URL(window.location.href).searchParams.get(CONNECT_PARAM),
  );
  const catalogLoaded = catalogReady && catalog.servers.length > 0;
  const requestedRow = useMemo(
    () =>
      connectKey === null || !catalogLoaded
        ? null
        : (rowsForEntries(catalog.servers, organization.connections, personal.connections).find(
            (row) => row.entry?.key === connectKey,
          ) ?? null),
    [connectKey, catalogLoaded, catalog.servers, organization.connections, personal.connections],
  );
  // A token or credential-free server opens the personal connect dialog as
  // soon as the catalog has named the row - derived, so nothing has to be set.
  // Closing it is what clears the request.
  const requestedDraft: DraftState | null =
    draft === null &&
    requestedRow !== null &&
    (requestedRow.auth !== "oauth" || needsGoogleOAuthClient(requestedRow.url ?? ""))
      ? {
          scope: "personal",
          row: requestedRow,
          existing: null,
          suggestedName: freeName(requestedRow, takenNames("personal")),
          needsLabel: hasAccount("personal", requestedRow),
        }
      : null;
  const activeDraft = catalogReady ? (draft ?? requestedDraft) : null;
  const closeDraft = () => {
    setDraft(null);
    setConnectKey(null);
  };

  // The two halves that are not a render: the parameter is stripped as it is
  // read, like the OAuth outcome, so a reload does not reopen a dialog somebody
  // closed - and OAuth is a navigation, which no render can express. Guarded on
  // the parameter still being in the URL, so a refetch of the connections does
  // not send the browser to the consent screen a second time.
  useEffect(() => {
    if (connectKey === null || !catalogLoaded) return;
    const url = new URL(window.location.href);
    if (!url.searchParams.has(CONNECT_PARAM)) return;
    url.searchParams.delete(CONNECT_PARAM);
    window.history.replaceState({}, "", url.toString());
    if (requestedRow === null) {
      toast.error(t("noSuchServerToConnect", { key: connectKey }));
      return;
    }
    if (requestedRow.auth !== "oauth" || needsGoogleOAuthClient(requestedRow.url ?? "")) return;
    const taken = new Set(personal.connections.map((connection) => connection.name));
    const name = freeName(requestedRow, taken) ?? slugForPrefix(connectKey);
    startMcpOAuth({ name, url: requestedRow.url ?? "", catalog_key: connectKey }, "personal")
      .then(({ authorization_url }) => {
        rememberMcpOAuthReturn(serverReturn(connectKey));
        window.location.assign(authorization_url);
      })
      .catch((caught: unknown) =>
        toast.error(getErrorMessage(caught, tErrors, t("couldNotStartSign"))),
      );
  }, [connectKey, catalogLoaded, requestedRow, personal.connections, t, tErrors]);

  const handleSubmit = async (values: ConnectionFormValues) => {
    if (!activeDraft) return;
    const name =
      values.name === activeDraft.existing?.name ? values.name : normalizeIdentifier(values.name);
    const label = values.label.trim();
    const url = values.url.trim();
    // Only a token connection carries one. Switching to OAuth or None and
    // submitting must not quietly store whatever was typed before.
    const token = values.auth === "token" ? values.token.trim() : "";
    if (!NAME_PATTERN.test(name)) {
      toast.error(t("nameMustBeLowercase"));
      return;
    }
    if (!/^https?:\/\//.test(url)) {
      toast.error(t("urlMustStartWithHttp"));
      return;
    }
    const { row, existing } = activeDraft;
    const scope = values.scope;

    // OAuth is not a row this dialog writes: the grant is obtained at the
    // provider's consent screen and the connection is created by the callback.
    // Sending the form would make an unauthorized bearer connection that then
    // has to be repaired.
    if (values.auth === "oauth" && existing === null) {
      if (needsGoogleOAuthClient(url) && (!values.clientId.trim() || !values.clientSecret.trim())) {
        toast.error(t("googleOAuthClientRequired"));
        return;
      }
      if (secretWithoutClientId(values.clientId, values.clientSecret)) {
        toast.error(t("clientSecretNeedsId"));
        return;
      }
      setSubmitting(true);
      const started = await handleOAuth(
        { ...row, url },
        name,
        scope,
        mcpOAuthClient(values.clientId, values.clientSecret),
        scope === "organization" ? values.audience : undefined,
        label,
      );
      if (started) closeDraft();
      setSubmitting(false);
      return;
    }

    setSubmitting(true);
    try {
      if (existing === null) {
        const created = await api(scope).create({
          ...values.personal,
          name,
          url,
          ...(label ? { label } : {}),
          ...(token ? { auth_token: token } : {}),
          // Provenance for both owners: it groups the row under its catalog entry,
          // and a personal connection without it can never be matched to a
          // binding to each person's own account.
          ...(row.entry ? { catalog_key: row.entry.key } : {}),
          ...(scope === "organization" ? values.audience : {}),
        });
        // The organization's account is what an agent binds, so its toast offers
        // to add it to one (#2075); a member's own is reached through bindings
        // to each person's account, never added by id.
        if (scope === "organization") {
          createdToast(t("connectedForOrg", { name }), { kind: "mcp", id: created.id }, name);
        } else {
          toast.success(t("connectedForYou", { name }));
        }
        closeDraft();
        void handleTools(scope, created);
      } else {
        // Only what changed. Re-sending the same URL discards the last check
        // result, and a stale green tick is how somebody publishes an agent
        // bound to a server nobody has reached.
        await api(scope).update(existing.id, {
          ...values.personal,
          ...(name !== existing.name ? { name } : {}),
          // `""` is what clears one, so an emptied field has to be sent rather
          // than treated as "nothing to say".
          ...(label !== (existing.label ?? "") ? { label } : {}),
          ...(url !== existing.url ? { url } : {}),
          ...(token ? { auth_token: token } : values.clearToken ? { auth_token: "" } : {}),
          ...(values.includeInstructions !== existing.include_instructions
            ? { include_instructions: values.includeInstructions }
            : {}),
          ...(scope === "organization" &&
          (values.sendIdentity !== (existing.send_identity ?? false) ||
            (values.sendIdentity && url !== existing.url))
            ? { send_identity: values.sendIdentity, send_identity_endpoint: url }
            : {}),
          ...(values.mcpApps !== existing.mcp_apps ? { mcp_apps: values.mcpApps } : {}),
          ...(JSON.stringify(values.mcpAppDomains) !==
          JSON.stringify(existing.mcp_app_domains ?? [])
            ? { mcp_app_domains: values.mcpAppDomains }
            : {}),
        });
        toast.success(t("serverUpdated", { name }));
        closeDraft();
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        // The endpoint changed after the administrator reviewed it: show the
        // current connection so member identity is chosen again for it.
        closeDraft();
        void organization.refresh();
      }
      toast.error(getErrorMessage(caught, tErrors, t("couldNotSaveServer")));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDisconnect = (scope: Scope, connection: McpConnectionRecord) => {
    setDisconnecting({ scope, connection });
  };

  const confirmDisconnect = async () => {
    if (!disconnecting) return;
    const { scope, connection } = disconnecting;
    setConfirmBusy(true);
    try {
      await api(scope).remove(connection.id);
      toast.success(t("serverDisconnected", { name: connection.name }));
    } catch (caught) {
      toast.error(getErrorMessage(caught, tErrors, t("couldNotDisconnect")));
    } finally {
      setConfirmBusy(false);
      setDisconnecting(null);
    }
  };

  const handleNominate = async (connection: McpConnectionRecord, use: boolean) => {
    setBusyId(connection.id);
    try {
      await api("personal").update(connection.id, { is_default: use });
      toast.success(use ? t("nowMainAccount") : t("noLongerMainAccount"));
    } catch (caught) {
      toast.error(getErrorMessage(caught, tErrors));
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveTools = async () => {
    if (!toolPicker) return;
    const { scope, connection, tools, checked, trustReadOnlyHints } = toolPicker;
    setSubmitting(true);
    try {
      await api(scope).update(connection.id, {
        // Everything selected → store NULL, so tools the server adds later flow
        // through instead of silently staying off.
        ...(checked.size === tools.length
          ? { clear_allowed_tools: true }
          : { allowed_tools: [...checked] }),
        ...(trustReadOnlyHints !== undefined &&
        trustReadOnlyHints !== connection.trust_read_only_hints
          ? { trust_read_only_hints: trustReadOnlyHints }
          : {}),
      });
      toast.success(t("toolSelectionSaved"));
      setToolPicker(null);
    } catch (caught) {
      toast.error(getErrorMessage(caught, tErrors, t("couldNotSaveTool")));
    } finally {
      setSubmitting(false);
    }
  };

  const openCustom = (scope: Scope) =>
    openDraft(
      scope,
      {
        key: "new",
        name: t("customServer"),
        description: null,
        descriptionKey: null,
        category: CUSTOM_CATEGORY,
        auth: "token",
        url: null,
        docsUrl: null,
        tokenHint: null,
        entry: null,
        organizations: [],
        personals: [],
      },
      null,
    );
  const loadError =
    showMcp &&
    (featured ? accountsError : (listing.error ?? (includeBuiltIn ? accountsError : null)));
  // A cached page has a different external-card budget when built-ins take up
  // slots. Never combine that snapshot with the new page's built-ins.
  const changingMixedPage = showMcp && !featured && includeBuiltIn && listing.isPlaceholderData;
  const loading =
    showMcp &&
    (featured
      ? catalog.isLoading || personal.isLoading || (canManageOrganization && organization.isLoading)
      : listing.isLoading ||
        changingMixedPage ||
        loadingBuiltIn ||
        (includeBuiltIn && accountsLoading));
  const reviewing = reviewView && (loading || suggestions.isLoading);
  const loadedMcpRows =
    loadError || loading || reviewing
      ? []
      : reviewView
        ? rows.filter((row) => findingOf(row) !== undefined)
        : rows;
  const narrowable = !reviewView && !hiddenView;
  const viewFilter = (
    <ReviewFilter
      value={state}
      onValueChange={(value) => {
        setState(value as ListState);
        setPage(0);
      }}
      options={[
        { value: "all", label: t("anyState") },
        {
          value: "connected",
          // The colours of the cards' rings: the filter is their legend.
          label: (
            <span className="inline-flex items-center gap-2">
              <StatusDot className="bg-success size-2" />
              {t("connected")}
            </span>
          ),
        },
        { value: "not-connected", label: t("notConnected") },
        { value: "archived", label: t("archive.filter") },
      ]}
      resourceTypes={SERVER_REVIEW_TYPES}
      hidden
      aria-label={t("connectionState")}
      data-tour="mcp-archived"
    />
  );
  const archivedSuggestions = suggestions.findings.filter(
    (finding) =>
      serverKeyOf(finding) === null &&
      finding.resource_name.toLowerCase().includes(query.trim().toLowerCase()),
  );

  return (
    <>
      {onboarding && (
        <div className="flex flex-wrap items-center gap-2 pb-3">
          <Button variant="ghost" size="sm" onClick={() => setBrowsing(!browsing)}>
            {t(featured ? "onboarding.browseAll" : "onboarding.showFeatured")}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => openCustom("personal")}>
            <Plus aria-hidden />
            {t("onboarding.customServer")}
          </Button>
        </div>
      )}
      {!onboarding && (
        <HousekeepingBanner
          list="mcp"
          resourceTypes={SERVER_REVIEW_TYPES}
          onReview={() => {
            setState("review");
            setPage(0);
          }}
        />
      )}
      <ListCard
        fill
        namedByPage
        layout="grid"
        headerTour="mcp-catalog"
        title={includeBuiltIn ? integrationText("integrations") : t("servers")}
        controls={
          featured ? undefined : (
            <div
              data-tour="mcp-filter"
              className="flex w-full min-w-0 flex-wrap items-center gap-2"
            >
              <div
                data-phone-search={includeBuiltIn || undefined}
                className="contents max-md:items-center max-md:gap-1 max-md:data-[phone-search]:flex"
              >
                <SearchInput
                  className="min-w-0 flex-1 basis-36 sm:max-w-sm"
                  value={query}
                  onChange={ask}
                  placeholder={
                    includeBuiltIn ? integrationText("searchIntegrations") : t("searchServers")
                  }
                />
                {(phone || narrowable) && (
                  <ListFilters
                    compact
                    active={
                      Number(phone && state !== "all") +
                      (narrowable
                        ? Number(kind !== "all") +
                          Number(category !== "all") +
                          Number(auth !== "all")
                        : 0)
                    }
                    phoneTour="mcp-archived"
                  >
                    {phone && viewFilter}
                    {narrowable && (
                      <div className="order-2 grid min-w-0 basis-full grid-cols-[repeat(auto-fit,minmax(min(100%,11rem),1fr))] gap-2">
                        {includeBuiltIn && allowMcpServers && (
                          <Select
                            value={kind}
                            onValueChange={(value) => {
                              if (value !== "all" && value !== "built-in" && value !== "mcp")
                                return;
                              setKind(value);
                              setPage(0);
                            }}
                          >
                            <SelectTrigger
                              className="w-full min-w-0"
                              aria-label={integrationText("integrationType")}
                            >
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value="all">
                                {integrationText("allIntegrations")}
                              </SelectItem>
                              <SelectItem value="built-in">{integrationText("builtIn")}</SelectItem>
                              <SelectItem value="mcp">{integrationText("mcpServers")}</SelectItem>
                            </SelectContent>
                          </Select>
                        )}
                        <Select value={category} onValueChange={narrow}>
                          <SelectTrigger className="w-full min-w-0" aria-label={t("category")}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="all">{t("allCategories")}</SelectItem>
                            {categories.map((entry) => (
                              <SelectItem key={entry} value={entry}>
                                {categoryLabel(entry)}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <Select
                          value={auth}
                          onValueChange={(value) => {
                            setAuth(value as McpAuthKind | "all");
                            setPage(0);
                          }}
                        >
                          <SelectTrigger className="w-full min-w-0" aria-label={t("authFilter")}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="all">{t("anyAuth")}</SelectItem>
                            {(["oauth", "token", "none"] as const).map((kind) => (
                              <SelectItem key={kind} value={kind}>
                                {t(MCP_AUTH_LABEL[kind])}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                    )}
                  </ListFilters>
                )}
                {canManageTemplates && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="max-md:size-11 max-md:rounded-full max-md:border-0 max-md:bg-transparent"
                    title={t("personalTemplates.title")}
                    onClick={() => setTemplatesOpen(true)}
                  >
                    <ListPlus className="size-3.5" aria-hidden />
                    <span className="max-lg:sr-only">{t("personalTemplates.title")}</span>
                  </Button>
                )}
              </div>
              {!phone && viewFilter}
              {canManageOrganization && allowMcpServers && (
                <Button
                  size="sm"
                  variant="outline"
                  data-tour="mcp-add"
                  data-phone-create={includeBuiltIn || undefined}
                  className="max-md:data-[phone-create]:bg-action max-md:data-[phone-create]:text-action-foreground max-md:data-[phone-create]:active:bg-action-active max-md:size-11 max-md:px-0"
                  title={t("addCustomServer")}
                  onClick={() => openCustom("organization")}
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden />
                  <span className="max-md:sr-only">{t("addCustomServer")}</span>
                </Button>
              )}
              <div
                data-slot="list-count"
                className="text-muted-foreground order-1 basis-full text-xs tabular-nums sm:order-none sm:ml-auto sm:basis-auto"
              >
                {archivedView || reviewView || hiddenView ? null : loading ||
                  loadError ||
                  loadingBuiltIn ? (
                  <Skeleton className="h-4 w-24" />
                ) : includeBuiltIn ? (
                  integrationText("integrationCount", { count: total })
                ) : (
                  t("serverCount", { count: total })
                )}
              </div>
            </div>
          )
        }
        contentClassName="space-y-4 p-0 pt-2"
      >
        {hiddenView ? (
          <HiddenByYou resourceTypes={SERVER_REVIEW_TYPES} />
        ) : archivedView ? (
          <ArchivedMcpConnections canManageOrganization={canManageOrganization} />
        ) : reviewView && suggestions.error ? (
          <ErrorState
            description={getErrorMessage(suggestions.error, tErrors)}
            cta={{ label: tc("retry"), onClick: suggestions.refetch }}
          />
        ) : (
          <>
            {showBuiltIn && builtIn.error && (
              <ErrorState
                description={getErrorMessage(builtIn.error, tErrors)}
                cta={{ label: tc("retry"), onClick: () => void builtIn.refetch() }}
              />
            )}
            {loadError && (
              <ErrorState
                title={t("catalogLoadFailed")}
                description={getErrorMessage(loadError, tErrors)}
                cta={{
                  label: tc("retry"),
                  onClick: () => {
                    if (!featured) void listing.refetch();
                    if (featured || includeBuiltIn) void retry();
                  },
                }}
              />
            )}
            {(loading || loadingBuiltIn || reviewing) &&
              !loadError &&
              visibleBuiltIn.length === 0 &&
              loadedMcpRows.length === 0 && <LoadingState variant="skeleton-cards" />}
            {!loadError &&
              !loading &&
              !reviewing &&
              !(showBuiltIn && (builtIn.error || builtIn.isLoading)) &&
              loadedMcpRows.length === 0 &&
              visibleBuiltIn.length === 0 &&
              (!reviewView || archivedSuggestions.length === 0) && (
                <ListCardEmpty
                  icon={Plug}
                  title={reviewView && !query ? t("nothingToReview") : t("noServersMatch")}
                  description={
                    reviewView && !query ? t("nothingToReviewDescription") : t("noServersMatchHint")
                  }
                  onClearFilters={
                    query ||
                    kind !== "all" ||
                    category !== "all" ||
                    auth !== "all" ||
                    state !== "all"
                      ? () => {
                          setQuery("");
                          setKind("all");
                          setCategory("all");
                          setAuth("all");
                          setState("all");
                          setPage(0);
                        }
                      : undefined
                  }
                />
              )}
            {(visibleBuiltIn.length > 0 || loadedMcpRows.length > 0) && (
              <>
                {/*
                 * One grid over the whole catalog, and no per-category sections.
                 *
                 * The categories were headings until it was a grid, and a grid made the
                 * arithmetic obvious: this catalog has six entries under six distinct
                 * categories, so every section held exactly one card and the page was a
                 * column of headings down the left quarter of the screen. A category that
                 * groups one thing is not a group - so it moves onto the card, where it
                 * still says what the server is for without claiming to sort anything.
                 *
                 * Three columns at a normal window, four on a wide one. Six to a dozen
                 * cards then land in two or three rows with no scrolling, which is the
                 * only reason to lay a catalog out as a grid rather than as rows.
                 */}
                <div
                  className={
                    featured
                      ? "divide-y"
                      : "rise-in grid grid-cols-1 gap-2 md:grid-cols-2 md:gap-3 lg:grid-cols-3 xl:grid-cols-4"
                  }
                >
                  {showBuiltIn && (
                    <BuiltInIntegrationCards catalog={{ ...builtIn, entries: visibleBuiltIn }} />
                  )}
                  {loadedMcpRows.map((row, index) => {
                    const finding = findingOf(row);
                    return (
                      <McpServerCard
                        key={row.key}
                        presentation={featured ? "onboarding" : "catalog"}
                        name={row.name}
                        icon={row.entry?.icon ?? null}
                        category={row.category}
                        url={row.url}
                        // Nobody here checked a registry server: the description is the
                        // publisher's and there is no token hint, which is worth knowing
                        // before pasting a credential into it.
                        badge={
                          isReviewed(row) ? null : (
                            <Badge
                              variant="secondary"
                              className="shrink-0"
                              title={t("fromRegistryHint")}
                            >
                              {t("fromRegistry")}
                            </Badge>
                          )
                        }
                        suggestion={finding && <FindingSlot finding={finding} />}
                        description={rowDescription(row, t)}
                        dataTour={index === 0 ? "mcp-connect" : undefined}
                        ring={rowRing(row, t)}
                        // A server somebody holds an account on opens its accounts.
                        onOpen={connectionCount(row) > 0 ? () => manage(row.key) : undefined}
                        // Configure and Connect on every card, and Manage where it holds accounts.
                        actions={
                          featured ? (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyId === row.key}
                              onClick={() =>
                                connectionCount(row) > 0
                                  ? manage(row.key)
                                  : connect(defaultScope(row, canManageOrganization), row)
                              }
                            >
                              {busyId === row.key
                                ? t("redirecting")
                                : connectionCount(row) > 0
                                  ? t("onboarding.manage")
                                  : t("connectAction")}
                            </Button>
                          ) : (
                            <>
                              {finding && (
                                <FindingActions
                                  finding={finding}
                                  actions={findingActions.actionsFor(finding)}
                                />
                              )}
                              {/* The accounts a card holds, from the keyboard as well as by
                            clicking the card - where its status line used to lead. */}
                              {connectionCount(row) > 0 && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => manage(row.key)}
                                  aria-label={t("manageConnectionsOn", {
                                    name: row.name,
                                    count: connectionCount(row),
                                  })}
                                >
                                  {t("onboarding.manage")}
                                </Button>
                              )}
                              <Button
                                size="icon-sm"
                                variant="ghost"
                                onClick={() =>
                                  openDraft(defaultScope(row, canManageOrganization), row, null)
                                }
                                disabled={busyId === row.key}
                                title={t("configureNamed", { name: row.name })}
                                aria-label={t("configureNamed", { name: row.name })}
                              >
                                <Settings2 aria-hidden />
                              </Button>
                              {connectionCount(row) === 0 && (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() =>
                                    connect(defaultScope(row, canManageOrganization), row)
                                  }
                                  disabled={busyId === row.key}
                                >
                                  <Plug className="mr-1 h-3.5 w-3.5" />
                                  {busyId === row.key ? t("redirecting") : t("connectAction")}
                                </Button>
                              )}
                            </>
                          )
                        }
                      />
                    );
                  })}
                </div>
              </>
            )}
            {reviewView && !reviewing && archivedSuggestions.length > 0 && (
              <ArchivedMcpConnections
                canManageOrganization={canManageOrganization}
                findings={archivedSuggestions}
                actionsFor={findingActions.actionsFor}
              />
            )}
            {findingActions.dialogs}
            {!featured &&
              !reviewView &&
              !loadError &&
              (loadedMcpRows.length > 0 || changingMixedPage) && (
                <Pager
                  page={page}
                  pageCount={pageCount}
                  matched={total}
                  total={total}
                  isLoading={loading}
                  onPage={setPage}
                  counted={
                    includeBuiltIn
                      ? integrationText("integrationCount", { count: total })
                      : t("serverCount", { count: listing.total })
                  }
                />
              )}
          </>
        )}
      </ListCard>

      {canManageTemplates && templatesOpen && (
        <McpTemplateDialog servers={catalog.servers} close={() => setTemplatesOpen(false)} />
      )}
      <ServerConnectionsDialog
        row={managing}
        canManageOrganization={canManageOrganization}
        busyId={busyId}
        onClose={() => manage(null)}
        onConnect={(scope, row) => {
          manage(null);
          connect(scope, row);
        }}
        onEdit={(scope, row, connection) => {
          manage(null);
          openDraft(scope, row, connection);
        }}
        onTools={handleTools}
        onDisconnect={handleDisconnect}
        onNominate={handleNominate}
        onOAuth={(scope, row, connection) =>
          handleOAuth({ ...row, url: connection.url }, connection.name, scope)
        }
      />

      <McpConnectionDialog
        draft={activeDraft}
        onClose={closeDraft}
        submitting={submitting}
        canManageOrganization={canManageOrganization}
        onSubmit={handleSubmit}
      />

      <McpToolPickerDialog
        toolPicker={toolPicker}
        setToolPicker={setToolPicker}
        submitting={submitting}
        onSave={handleSaveTools}
      />

      {disconnecting && (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && !confirmBusy && setDisconnecting(null)}
          title={t("disconnectServerTitle")}
          description={
            disconnecting.scope === "organization"
              ? t("disconnectOrgWarning", { name: disconnecting.connection.name })
              : t("disconnectWarning", { name: disconnecting.connection.name })
          }
          confirmLabel={t("disconnect")}
          destructive
          loading={confirmBusy}
          onConfirm={confirmDisconnect}
        />
      )}
    </>
  );
}

/**
 * Which owner the Connect button offers first.
 *
 * The one that has nothing yet, preferring the organization when both are
 * empty - a server connected for the organization is available to every agent,
 * which is what somebody adding one on this page is usually after.
 */
function defaultScope(row: McpServerRow, canManageOrganization: boolean): Scope {
  // Your own account first: it is what most people connecting a server mean, and
  // a shared one deserves a deliberate choice, since every agent in the
  // organization then acts through it. Once you hold your own, a second account
  // is the organization's - where an administrator can make one.
  if (row.entry?.personal_fields?.length || row.personals.length === 0 || !canManageOrganization)
    return "personal";
  return "organization";
}

/**
 * Everything you can do to one existing connection, behind one control.
 *
 * A card in a grid has room for a primary action and no more. Laid out flat,
 * a server connected for one owner grew four buttons - and a server mid-OAuth
 * grew five, one of which read "you" beside a slider icon and meant "edit the
 * personal connection". The owner is what the trigger says; the verbs are
 * inside.
 */
/** How many accounts this server holds, across both owners. */
function connectionCount(row: McpServerRow): number {
  return row.organizations.length + row.personals.length;
}

/**
 * The card's one piece of state, as the ring round its logo.
 *
 * The worst state wins: a card whose three accounts include one that failed
 * says so, because "mostly working" is not what somebody scanning a grid of
 * sixty servers for a broken one needs to see. A server nobody connected has no
 * ring at all - most of a catalog is that, and its Connect already says so.
 */
function rowRing(
  row: McpServerRow,
  t: (key: string) => string,
): { tone: RingTone; label: string } | undefined {
  const states = [...row.organizations, ...row.personals].map((c) => connectionState(c));
  if (states.length === 0) return undefined;
  const trouble = states.find((state) => state === "error" || state === "needs-authorization");
  if (trouble) return { tone: "draft", label: t(MCP_STATE_LABEL[trouble]) };
  if (states.includes("connected")) return { tone: "live", label: t("connected") };
  return { tone: "off", label: t("stateDisabled") };
}
