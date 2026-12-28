"use client";

import { useId, useState, useRef, useLayoutEffect, type ReactNode } from "react";
import { Command } from "cmdk";
import { Check, KeyRound, RefreshCw, Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { ModelIcon } from "@/components/icons/model-icon";
import { ProviderRow } from "@/components/vault/provider-row";
import {
  Button,
  Skeleton,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Spinner,
  Tabs,
  TabsList,
  TabsTrigger,
  TabsContent,
} from "@/components/ui";
import {
  COMMAND_ITEM_FOCUS,
  CONTROL_FOCUS,
  MENU_BUTTON_HOVER,
} from "@/components/ui/control-styles";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import type { ProviderModel } from "@/hooks/use-model-providers";
import type { ModelProfile } from "@/types/providers";
import { modelIdIsWellFormed } from "@/components/agents/add-model";
import { catalogModelName, contextWindowLabel, modelName } from "@/lib/model-profiles";
import { subscriptionFromChoice } from "@/lib/subscription-accounts-api";
import { cn } from "@/lib/utils";

interface LibraryProvider {
  id: string;
  label: string;
  connected: boolean | null;
  group?: "subscriptions" | "organization" | "custom";
  mark?: string;
}
export interface ChatModelLibraryProps {
  pane?: ReactNode;
  credentialTabLabel?: string;
  connectionLabel?: string;
  allowCustom?: boolean;
  providers: LibraryProvider[];
  providerId: string;
  model: string;
  models: ProviderModel[];
  profiles: ModelProfile[];
  catalogProfiles?: ModelProfile[];
  loading: boolean;
  catalogRefreshing?: boolean;
  catalogSource?: "live" | "curated" | "unlisted" | null;
  catalogError?: boolean;
  onRefresh?: () => void;
  catalogConnection?: ReactNode;
  loadingProviders?: boolean;
  needsCredential?: boolean;
  credentialPicker?: ReactNode;
  applying: boolean;
  disabled: boolean;
  onProviderChange: (id: string) => void;
  onModelChange: (model: string) => void;
  credentialForm: ReactNode;
  /** An endpoint-required provider uses the shared connection/model form before creation. */
  configurationForm?: ReactNode;
  failure: ReactNode;
}

/** Provider navigation stays mounted while each source owns its selection state. */
export function ChatModelLibrary(props: ChatModelLibraryProps) {
  const t = useTranslations("chat.modelPicker");
  const sources = useTranslations("modelSources");
  const sorted = [...props.providers].sort(
    (a, b) => Number(b.connected) - Number(a.connected) || a.label.localeCompare(b.label),
  );
  const selectedProvider = useRef<HTMLButtonElement>(null);
  const providerOrder = sorted.map((entry) => entry.id).join("|");
  useLayoutEffect(() => {
    selectedProvider.current?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }, [props.providerId, props.loadingProviders, providerOrder]);
  const inGroup = (entry: LibraryProvider, group: string | boolean | null) =>
    group === "subscriptions" || group === "custom"
      ? entry.group === group
      : entry.group !== "subscriptions" && entry.group !== "custom" && entry.connected === group;
  return (
    <div
      className="grid h-[440px] min-h-0 flex-1 grid-cols-1 grid-rows-[auto_minmax(0,1fr)] sm:grid-cols-[196px_minmax(0,1fr)] sm:grid-rows-[minmax(0,1fr)]"
      data-chat-model-library
    >
      <div className="border-border border-b p-2 sm:hidden" data-chat-model-provider-select>
        <Select
          value={props.providerId}
          onValueChange={props.onProviderChange}
          disabled={props.loadingProviders}
        >
          <SelectTrigger aria-label={t("provider")} className="min-h-10 w-full max-md:min-h-11">
            <SelectValue placeholder={t("provider")} />
          </SelectTrigger>
          <SelectContent>
            {sorted.map((entry) => (
              <SelectItem key={entry.id} value={entry.id} textValue={entry.label}>
                <ProviderRow provider={entry.mark ?? entry.id} name={entry.label} />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div
        role="group"
        aria-label={t("provider")}
        className="border-border bg-muted/20 hidden min-h-0 scrollbar-thin overflow-y-auto overscroll-contain border-r p-1.5 sm:block"
      >
        {props.loadingProviders ? (
          <div className="space-y-2 p-2" role="status">
            <span className="sr-only">{t("provider")}</span>
            {Array.from({ length: 5 }, (_, index) => (
              <Skeleton key={index} className="h-9 w-full rounded-lg" />
            ))}
          </div>
        ) : (
          ["subscriptions", true, false, null, "custom"]
            .filter((group) => sorted.some((entry) => inGroup(entry, group)))
            .map((connected) => (
              <div key={String(connected)} className="mb-3">
                <p className="text-muted-foreground px-2 py-2 text-[10px] font-medium">
                  {connected === "subscriptions" || connected === "custom"
                    ? sources(connected)
                    : t(
                        connected === null
                          ? "provider"
                          : connected
                            ? "connectedProviders"
                            : "providersWithoutKey",
                      )}
                </p>
                {sorted
                  .filter((entry) => inGroup(entry, connected))
                  .map((entry) => (
                    <button
                      key={entry.id}
                      type="button"
                      ref={props.providerId === entry.id ? selectedProvider : undefined}
                      aria-pressed={props.providerId === entry.id}
                      onClick={() => {
                        props.onProviderChange(entry.id);
                      }}
                      className={cn(
                        CONTROL_FOCUS,
                        "touch:min-h-10 flex min-h-10 w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-xs",
                        props.providerId === entry.id
                          ? "bg-control-active font-medium [scroll-initial-target:nearest]"
                          : cn("text-muted-foreground", MENU_BUTTON_HOVER),
                      )}
                    >
                      <ProviderRow
                        wrap
                        provider={entry.mark ?? entry.id}
                        name={entry.label.charAt(0).toLocaleUpperCase() + entry.label.slice(1)}
                      />
                      {entry.group === "subscriptions" && entry.connected === true && (
                        <Check className="text-success ml-auto size-3 shrink-0" aria-hidden />
                      )}
                      {connected === false && (
                        <KeyRound className="ml-auto size-3 shrink-0 opacity-50" aria-hidden />
                      )}
                    </button>
                  ))}
              </div>
            ))
        )}
      </div>
      {props.pane ?? <ChatModelPane key={props.providerId} {...props} />}
    </div>
  );
}

export type ChatModelPaneProps = Omit<
  ChatModelLibraryProps,
  "providers" | "loadingProviders" | "onProviderChange" | "pane"
>;

/** The same searchable model list is used for API keys and subscription accounts. */
export function ChatModelPane(props: ChatModelPaneProps) {
  const t = useTranslations("chat.modelPicker");
  const ui = useTranslations("ui");
  const phone = usePhoneLayout();
  const [query, setQuery] = useState("");
  const [searchExpanded, setSearchExpanded] = useState(false);
  const searchButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const searchId = useId();
  const infoId = useId();
  const [tab, setTab] = useState("catalog");
  // Keys and the catalog's region: what a provider needs set once, kept out
  // of the way of picking a model.
  const hasAdvanced = Boolean(
    props.credentialPicker || props.credentialForm || props.catalogConnection,
  );
  // A single "Models" tab costs a whole row above the keyboard.
  const inlineSearch = phone && !hasAdvanced && !props.configurationForm;
  const showSearch = inlineSearch || searchExpanded;
  const activeTab = tab === "advanced" && !hasAdvanced ? "catalog" : tab;
  useLayoutEffect(() => {
    if (searchExpanded && activeTab === "catalog") searchInput.current?.focus();
  }, [searchExpanded, activeTab]);
  const closeSearch = () => {
    setSearchExpanded(false);
    setQuery("");
    if (inlineSearch) searchInput.current?.blur();
    else searchButton.current?.focus();
  };
  const needle = query.trim().toLowerCase();
  const profileProvider = subscriptionFromChoice(props.providerId)
    ? "subscription_accounts"
    : props.providerId;
  const profiles = props.profiles.filter((entry) => entry.provider === profileProvider);
  const matches = (model: string, label: string) =>
    `${model} ${label}`.toLowerCase().includes(needle);
  const catalog = new Map(props.models.map((entry) => [entry.id, entry]));
  for (const profile of props.catalogProfiles ?? profiles) {
    if (!catalog.has(profile.model)) {
      catalog.set(profile.model, {
        id: profile.model,
        name: modelName(profile),
        context_length: profile.context_length,
      });
    }
  }
  const modelRows = [...catalog.values()]
    .filter((entry) => matches(entry.id, entry.name))
    .sort((a, b) => Number(b.id === props.model) - Number(a.id === props.model));
  const catalogSource = props.catalogSource
    ? t(
        props.catalogSource === "live"
          ? "catalogLive"
          : props.catalogSource === "curated"
            ? "catalogFallback"
            : "catalogUnlisted",
      )
    : "";
  const refresh = props.onRefresh && (
    <Button
      type="button"
      size="icon-sm"
      variant="ghost"
      className="max-md:size-11"
      aria-label={t("refreshCatalog")}
      disabled={props.loading || props.catalogRefreshing}
      onClick={props.onRefresh}
    >
      <RefreshCw
        aria-hidden
        className={cn(
          "size-3.5",
          props.catalogRefreshing && "animate-spin motion-reduce:animate-none",
        )}
      />
    </Button>
  );
  const row = (
    id: string,
    model: string,
    label: string,
    selected: boolean,
    onSelect: () => void,
    context?: number | null,
  ) => (
    <Command.Item
      disabled={
        props.disabled ||
        props.applying ||
        (activeTab === "catalog" && (props.loading || props.catalogRefreshing))
      }
      key={id}
      value={id}
      data-current-model={selected || undefined}
      onSelect={onSelect}
      className={cn(
        COMMAND_ITEM_FOCUS,
        "phone-press flex min-h-10 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5 max-md:min-h-14 max-md:rounded-[0.875rem] max-md:px-3",
      )}
    >
      <ModelIcon model={model} provider={props.providerId} />
      <span className="min-w-0 flex-1 text-[13px] font-medium max-md:text-sm max-md:[overflow-wrap:anywhere] md:truncate">
        {label}
      </span>
      {selected ? (
        <Check className="phone-choice-check size-3.5 shrink-0" aria-label={t("selected")} />
      ) : context ? (
        <span className="text-muted-foreground shrink-0 text-[10px]">
          {contextWindowLabel(context)}
        </span>
      ) : null}
    </Command.Item>
  );
  return (
    <div className="flex min-h-0 min-w-0 flex-col">
      {props.needsCredential ? (
        <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain p-4 [&>div]:justify-center">
          {props.credentialForm}
        </div>
      ) : (
        <Tabs value={activeTab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
          <div
            className={cn(
              "border-border shrink-0 items-center gap-1 border-b pr-2",
              inlineSearch ? "hidden" : "flex",
            )}
            hidden={inlineSearch}
            data-model-toolbar
          >
            <TabsList className="min-w-0 flex-1 border-0 px-2 shadow-none" aria-label={t("model")}>
              <TabsTrigger value="catalog" aria-describedby={infoId}>
                {t("allModels")}
              </TabsTrigger>
              {hasAdvanced && (
                <TabsTrigger value="advanced" title={props.connectionLabel}>
                  {props.credentialTabLabel ?? t("advanced")}
                </TabsTrigger>
              )}
            </TabsList>
            <span id={infoId} className="sr-only">
              {t("catalogCount", { count: modelRows.length })}
              {catalogSource && ` · ${catalogSource}`}
            </span>
            {!inlineSearch && activeTab === "catalog" && !props.configurationForm && (
              <div className="flex shrink-0 items-center gap-0.5">
                <Button
                  ref={searchButton}
                  className="max-md:size-11"
                  type="button"
                  size="icon-sm"
                  variant="ghost"
                  aria-label={t("searchModels")}
                  aria-expanded={searchExpanded}
                  aria-controls={searchId}
                  onClick={() => (searchExpanded ? closeSearch() : setSearchExpanded(true))}
                >
                  <Search aria-hidden className="size-3.5" />
                </Button>
                {refresh}
              </div>
            )}
          </div>
          {props.catalogError && (
            <p role="alert" className="text-destructive shrink-0 px-3 py-2 text-xs">
              {t("catalogFailed")}
            </p>
          )}
          <TabsContent value="advanced" className="mt-0 flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 scrollbar-thin space-y-3 overflow-y-auto overscroll-contain p-3">
              {props.credentialPicker}
              {props.catalogConnection}
              {props.credentialForm}
            </div>
          </TabsContent>
          <TabsContent
            value="catalog"
            key={activeTab}
            className="mt-0 flex min-h-0 flex-1 flex-col"
          >
            {activeTab === "catalog" && props.configurationForm ? (
              <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain p-3">
                {props.configurationForm}
              </div>
            ) : (
              <div className="flex min-h-0 min-w-0 flex-1 flex-col">
                <Command
                  label={t("searchModels")}
                  shouldFilter={false}
                  loop
                  className="flex min-h-0 flex-1 flex-col"
                >
                  <div
                    id={searchId}
                    data-model-search
                    hidden={!showSearch}
                    className={cn(
                      "border-border shrink-0 items-center gap-2 border-b px-3 py-2 max-md:py-0 max-md:ps-4 max-md:pe-2",
                      showSearch ? "flex" : "hidden",
                    )}
                  >
                    <Search className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
                    <Command.Input
                      ref={searchInput}
                      value={query}
                      onValueChange={setQuery}
                      placeholder={t("searchModels")}
                      aria-label={t("searchModels")}
                      onKeyDown={(event) => {
                        if (event.key === "Escape") {
                          event.preventDefault();
                          event.stopPropagation();
                          closeSearch();
                        }
                      }}
                      autoComplete="off"
                      autoCorrect="off"
                      spellCheck={false}
                      autoCapitalize="none"
                      className="h-7 min-w-0 flex-1 bg-transparent text-xs outline-none max-md:h-11 max-md:text-base"
                    />
                    {phone && query ? (
                      <Button
                        type="button"
                        size="icon-sm"
                        variant="ghost"
                        className="size-11"
                        aria-label={ui("clearSearch")}
                        onMouseDown={(event) => event.preventDefault()}
                        onClick={() => {
                          setQuery("");
                          searchInput.current?.focus();
                        }}
                      >
                        <X aria-hidden className="size-4" />
                      </Button>
                    ) : inlineSearch ? (
                      refresh
                    ) : null}
                  </div>
                  <Command.List className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain p-1.5">
                    {activeTab === "catalog" && props.loading && (
                      <div role="status" className="space-y-2 p-2">
                        <span className="sr-only">{t("loadingModels")}</span>
                        {Array.from({ length: 5 }, (_, index) => (
                          <Skeleton key={index} className="h-10 w-full rounded-lg" />
                        ))}
                      </div>
                    )}
                    {!props.loading && (
                      <Command.Empty className="text-muted-foreground px-3 py-5 text-xs">
                        {t(query.trim() ? "noMatchingModels" : "searchOrType")}
                      </Command.Empty>
                    )}
                    {activeTab === "catalog" &&
                      modelRows.map((entry) =>
                        row(
                          entry.id,
                          entry.id,
                          catalogModelName(entry.id, entry.name),
                          props.model === entry.id,
                          () => props.onModelChange(entry.id),
                          entry.context_length,
                        ),
                      )}
                    {activeTab === "catalog" &&
                      props.allowCustom !== false &&
                      query.trim() &&
                      modelIdIsWellFormed(props.providerId, query.trim()) &&
                      !catalog.has(query.trim()) && (
                        <Command.Item
                          disabled={
                            props.disabled ||
                            props.applying ||
                            props.loading ||
                            props.catalogRefreshing ||
                            !modelIdIsWellFormed(props.providerId, query.trim())
                          }
                          value={`custom:${query.trim()}`}
                          onSelect={() => props.onModelChange(query.trim())}
                          className={cn(
                            COMMAND_ITEM_FOCUS,
                            "phone-press cursor-pointer rounded-lg px-3 py-3 text-xs max-md:min-h-14 max-md:rounded-[0.875rem] max-md:[overflow-wrap:anywhere]",
                          )}
                        >
                          {t("customModel", { model: query.trim() })}
                        </Command.Item>
                      )}
                  </Command.List>
                </Command>
              </div>
            )}
          </TabsContent>
        </Tabs>
      )}
      {(props.failure || props.applying) && (
        <div className="border-border max-h-24 shrink-0 scrollbar-thin space-y-3 overflow-y-auto overscroll-contain border-t p-3">
          {props.failure}
          {props.applying && (
            <p role="status" className="text-muted-foreground flex items-center gap-2 text-xs">
              <Spinner className="size-3.5" />
              {t("applyingModel")}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
