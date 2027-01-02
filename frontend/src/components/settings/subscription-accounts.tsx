"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { CreditCard, ExternalLink } from "lucide-react";
import { CopyIcon } from "@/components/ui/copy-icon";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  IconButton,
  Input,
  ListCardEmpty,
  Skeleton,
} from "@/components/ui";
import { ErrorState } from "@/components/states";
import { SubscriptionCard } from "./subscription-card";
import { ContextHelp } from "@/components/ui/context-help";
import {
  useSubscriptionAccounts,
  useSubscriptionSignInStatus,
} from "@/hooks/use-subscription-accounts";
import { getErrorMessage } from "@/lib/api-error";
import {
  SUBSCRIPTION_PROVIDERS,
  subscriptionBelongsTo,
  type SubscriptionProvider,
  type SubscriptionSignIn,
  type SubscriptionAccount,
} from "@/lib/subscription-accounts-api";

interface SubscriptionRow {
  id: string;
  provider: SubscriptionProvider;
  account: SubscriptionAccount | null;
  name: string;
}

/** One card per account, the connected ones first. */
export function SubscriptionAccounts() {
  const t = useTranslations("subscriptionAccounts");
  const models = useTranslations("modelSources");
  const errors = useTranslations("errors");
  const actions = useSubscriptionAccounts();
  const [connecting, setConnecting] = useState<SubscriptionProvider | null>(null);
  const listed = actions.accounts.data;
  const disabled = listed?.enabled === false && !actions.accounts.error;
  const own = listed?.items ?? [];
  const providers = [...SUBSCRIPTION_PROVIDERS].sort(
    (a, b) =>
      Number(own.some((account) => subscriptionBelongsTo(account, b))) -
      Number(own.some((account) => subscriptionBelongsTo(account, a))),
  );
  const rows: SubscriptionRow[] = providers.flatMap<SubscriptionRow>((provider) => {
    const accounts = own.filter((account) => subscriptionBelongsTo(account, provider));
    return accounts.length
      ? accounts.map((account, index) => ({
          id: account.name,
          provider,
          account,
          name: account.email || account.label || models("accountNumber", { number: index + 1 }),
        }))
      : [{ id: `provider:${provider}`, provider, account: null, name: "" }];
  });
  const failure = (error: unknown) => toast.error(getErrorMessage(error, errors));
  return (
    <section
      aria-labelledby="subscription-accounts-title"
      data-tour="personal-subscription-accounts"
      className="space-y-4"
    >
      <div>
        <div className="flex items-center gap-1">
          <h2 id="subscription-accounts-title" className="text-base font-semibold">
            {t("title")}
          </h2>
          <ContextHelp>{t("risk")}</ContextHelp>
        </div>
        {!disabled && <p className="text-muted-foreground mt-1 text-sm">{t("description")}</p>}
      </div>
      {disabled ? (
        <ListCardEmpty
          icon={CreditCard}
          title={t("disabledTitle")}
          description={t("disabledDescription")}
          cta={{ label: t("retry"), onClick: () => void actions.accounts.refetch() }}
        />
      ) : actions.accounts.error ? (
        <ErrorState
          title={t("loadFailed")}
          cta={{ label: t("retry"), onClick: () => void actions.accounts.refetch() }}
        />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {actions.accounts.isLoading
            ? [0, 1, 2].map((card) => (
                <li key={card}>
                  <Skeleton className="h-56 rounded-2xl" />
                </li>
              ))
            : rows.map(({ id, provider, account, name }) => (
                <SubscriptionCard
                  key={id}
                  provider={provider}
                  account={account}
                  name={name}
                  ready={actions.ready}
                  disconnecting={actions.disconnect.isPending}
                  onConnect={() => setConnecting(provider)}
                  onDisconnect={() => {
                    if (account) void actions.disconnect.mutateAsync(account.name).catch(failure);
                  }}
                />
              ))}
        </ul>
      )}
      {connecting && (
        <SubscriptionSignInDialog
          key={`${actions.scope}:${connecting}`}
          provider={connecting}
          actions={actions}
          onClose={() => setConnecting(null)}
        />
      )}
    </section>
  );
}

type Actions = ReturnType<typeof useSubscriptionAccounts>;

export function SubscriptionSignInDialog({
  provider,
  actions,
  onClose,
}: {
  provider: SubscriptionProvider;
  actions: Actions;
  onClose: () => void;
}) {
  const t = useTranslations("subscriptionAccounts");
  const errors = useTranslations("errors");
  const common = useTranslations("common");
  const formId = useId();
  const [started, setStarted] = useState<SubscriptionSignIn | null>(null);
  const [redirectUrl, setRedirectUrl] = useState("");
  const [copied, setCopied] = useState(false);
  const status = useSubscriptionSignInStatus(actions.scope, started?.state ?? null);
  const finished = status.data?.status === "ok";
  const refused = status.data?.status === "error";
  const pollFailed = status.isError;
  const name = t(`providers.${provider}`);

  // Start once, when the dialog opens; the effect's own flag survives a re-render.
  const start = actions.start.mutateAsync;
  const begun = useRef(false);
  useEffect(() => {
    if (begun.current) return;
    begun.current = true;
    start(provider)
      .then(setStarted)
      .catch((error: unknown) => {
        toast.error(getErrorMessage(error, errors));
        onClose();
      });
  }, [start, provider, errors, onClose]);

  const refresh = actions.refresh;
  useEffect(() => {
    if (!finished) return;
    toast.success(t("connected", { name }));
    void refresh();
    onClose();
  }, [finished, refresh, onClose, t, name]);

  const close = () => {
    // Best effort: an abandoned sign-in also expires on its own at the provider.
    if (started !== null && !finished)
      void actions.cancel.mutateAsync(started.state).catch(() => {});
    onClose();
  };

  const submit = (signIn: SubscriptionSignIn) => async (event: FormEvent) => {
    event.preventDefault();
    try {
      await actions.complete.mutateAsync({ state: signIn.state, redirectUrl: redirectUrl.trim() });
      void status.refetch();
    } catch (error) {
      toast.error(getErrorMessage(error, errors));
    }
  };

  const device = started?.flow === "device" || started?.user_code != null;
  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("dialogTitle", { name })}</DialogTitle>
          <DialogDescription>
            {device ? t("deviceHelp") : t("browserHelp")}
            <span className="mt-2 block">{t("risk")}</span>
          </DialogDescription>
        </DialogHeader>

        {started === null ? (
          <p className="text-muted-foreground text-sm" aria-live="polite">
            {t("starting")}
          </p>
        ) : (
          <form id={formId} onSubmit={submit(started)} className="space-y-4" aria-live="polite">
            {device && started.user_code && (
              <div className="flex flex-wrap items-center gap-3">
                <code className="bg-muted rounded-md px-3 py-1.5 font-mono text-2xl tracking-[0.2em] tabular-nums">
                  {started.user_code}
                </code>
                <IconButton
                  type="button"
                  variant="ghost"
                  aria-label={t("copyCode")}
                  onClick={() => {
                    void navigator.clipboard?.writeText(started.user_code ?? "");
                    setCopied(true);
                  }}
                >
                  <CopyIcon copied={copied} />
                </IconButton>
              </div>
            )}
            <Button asChild variant="outline" size="sm">
              <a href={started.url} target="_blank" rel="noreferrer noopener">
                <ExternalLink aria-hidden />
                {t("openSignIn", { name })}
              </a>
            </Button>
            {!device && (
              <FormField
                htmlFor={`${formId}-redirect`}
                label={t("redirectLabel")}
                help={t("localReturnHelp")}
              >
                <Input
                  id={`${formId}-redirect`}
                  value={redirectUrl}
                  onChange={(event) => setRedirectUrl(event.target.value)}
                  placeholder="http://localhost:…"
                  autoComplete="off"
                  spellCheck={false}
                />
              </FormField>
            )}
            <p
              className={
                refused || pollFailed
                  ? "text-destructive-ink text-xs"
                  : "text-muted-foreground text-xs"
              }
              role={pollFailed ? "alert" : undefined}
            >
              {pollFailed
                ? getErrorMessage(status.error, errors)
                : refused
                  ? (status.data?.error ?? t("refused"))
                  : t("waiting")}
            </p>
            {pollFailed && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={status.isFetching}
                onClick={() => void status.refetch()}
              >
                {common("retry")}
              </Button>
            )}
          </form>
        )}

        <DialogFooter>
          <Button type="button" variant="ghost" onClick={close}>
            {common("cancel")}
          </Button>
          {started !== null && !device && (
            <Button
              type="submit"
              form={formId}
              disabled={redirectUrl.trim() === "" || actions.complete.isPending}
            >
              {t("finish")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
