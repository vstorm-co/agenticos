"use client";

import { useTranslations } from "next-intl";
import { useId } from "react";

import { cn } from "@/lib/utils";
import type { ChannelBot, FeishuRegion } from "@/types/channels";

/** What the backend accepts as an App ID, so a typo is caught before the round trip. */
export const FEISHU_APP_ID = /^[A-Za-z0-9_-]{6,64}$/;

/** The shortest Encrypt Key or Verification Token the backend seals. */
export const FEISHU_MIN_SECRET = 8;

/** Native radios drawn as cards, so the arrow keys and a screen reader work as they do elsewhere. */
function ChoiceCards<Value extends string>({
  legend,
  options,
  value,
  onChange,
  note,
  error,
}: {
  legend: string;
  options: readonly { value: Value; label: string; hint: string }[];
  value: Value | null;
  onChange: (value: Value) => void;
  note?: string;
  error?: string;
}) {
  const id = useId();
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm leading-none font-medium">{legend}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((option) => (
          <div
            key={option.value}
            className={cn(
              "relative flex items-start gap-2 rounded-lg border p-3 transition-colors",
              value === option.value ? "border-foreground/40 bg-accent" : "hover:bg-accent/50",
            )}
          >
            <input
              type="radio"
              name={id}
              id={`${id}-${option.value}`}
              aria-describedby={`${id}-hint-${option.value}`}
              className="accent-primary mt-1"
              checked={value === option.value}
              onChange={() => onChange(option.value)}
            />
            <span className="flex flex-col gap-1">
              <label
                htmlFor={`${id}-${option.value}`}
                className="cursor-pointer text-sm font-medium after:absolute after:inset-0"
              >
                {option.label}
              </label>
              <span id={`${id}-hint-${option.value}`} className="text-muted-foreground text-xs">
                {option.hint}
              </span>
            </span>
          </div>
        ))}
      </div>
      {note && <p className="text-muted-foreground text-xs">{note}</p>}
      {error && (
        <p role="alert" className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
    </fieldset>
  );
}

export function FeishuTransport({
  webhookMode,
  onChange,
}: {
  webhookMode: boolean;
  onChange: (webhook: boolean) => void;
}) {
  const t = useTranslations("pages.channels");
  return (
    <ChoiceCards
      legend={t("feishuTransport")}
      options={[
        { value: "socket", label: t("feishuSocketRecommended"), hint: t("feishuSocketHint") },
        { value: "webhook", label: t("webhook"), hint: t("feishuWebhookHint") },
      ]}
      value={webhookMode ? "webhook" : "socket"}
      onChange={(mode) => onChange(mode === "webhook")}
    />
  );
}

/**
 * Which edition the app was created in: Feishu or Lark.
 *
 * Asked first because it names the host every call goes to and is never changed
 * afterwards: an app exists in exactly one of them, and a request is never retried
 * on the other.
 */
export function FeishuRegionChoice({
  value,
  onChange,
  error,
}: {
  value: FeishuRegion | null;
  onChange: (region: FeishuRegion) => void;
  error?: string;
}) {
  const t = useTranslations("pages.channels");
  return (
    <ChoiceCards<FeishuRegion>
      legend={t("feishuRegion")}
      options={[
        { value: "cn", label: t("feishuRegionCn"), hint: t("feishuRegionCnHint") },
        { value: "intl", label: t("feishuRegionIntl"), hint: t("feishuRegionIntlHint") },
      ]}
      value={value}
      onChange={onChange}
      note={t("feishuRegionFixed")}
      error={error}
    />
  );
}

/**
 * A registered Feishu / Lark bot: its edition and app, which cannot be changed, the
 * request URL to paste into the developer console, and what to switch on there.
 */
export function FeishuSetup({ bot, webhookMode }: { bot: ChannelBot; webhookMode: boolean }) {
  const t = useTranslations("pages.channels");
  return (
    <div className="border-border space-y-3 rounded-lg border p-3">
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
        <dt className="text-muted-foreground">{t("feishuRegion")}</dt>
        <dd>
          {bot.feishu_region
            ? t(bot.feishu_region === "intl" ? "feishuRegionIntl" : "feishuRegionCn")
            : `${t("feishuChina")} / ${t("feishuInternational")}`}
        </dd>
        <dt className="text-muted-foreground">{t("feishuTenantKey")}</dt>
        <dd className="font-mono break-all">{bot.feishu_tenant_key}</dd>
        <dt className="text-muted-foreground">{t("feishuAppId")}</dt>
        <dd className="font-mono break-all">{bot.feishu_app_id}</dd>
      </dl>
      <p className="text-muted-foreground text-xs" role="status">
        {webhookMode !== bot.webhook_mode
          ? t("feishuSwitch")
          : !webhookMode
            ? t("feishuSocketSetup")
            : t(
                bot.webhook_mode &&
                  bot.messaging_endpoint?.startsWith("https://") &&
                  bot.has_webhook_secret &&
                  bot.feishu_tenant_key &&
                  bot.feishu_app_id &&
                  bot.feishu_region
                  ? "feishuConfigured"
                  : "feishuIncomplete",
              )}
      </p>
      {webhookMode && bot.messaging_endpoint && (
        <div className="space-y-1">
          <p className="text-sm font-medium">{t("feishuEndpoint")}</p>
          <p className="text-muted-foreground text-xs">{t("feishuEndpointHint")}</p>
          <code className="bg-muted block rounded-md px-2 py-1.5 text-xs break-all">
            {bot.messaging_endpoint}
          </code>
        </div>
      )}
      <div className="space-y-1">
        <p className="text-muted-foreground text-sm">{t("feishuSetupSteps")}</p>
        <ol className="text-muted-foreground list-decimal space-y-0.5 pl-6 text-sm">
          <li>{t("feishuStepEvents")}</li>
          <li>{t(webhookMode ? "feishuStepCallback" : "feishuSocketCallback")}</li>
          <li>{t("feishuStepPermissions")}</li>
          <li>{t("feishuStepPublish")}</li>
        </ol>
      </div>
    </div>
  );
}
