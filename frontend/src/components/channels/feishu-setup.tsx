"use client";

import { useTranslations } from "next-intl";
import { useId } from "react";

import { cn } from "@/lib/utils";
import type { ChannelBot, FeishuRegion } from "@/types/channels";

/** What the backend accepts as an App ID, so a typo is caught before the round trip. */
export const FEISHU_APP_ID = /^[A-Za-z0-9_-]{6,64}$/;

/** The shortest Encrypt Key or Verification Token the backend seals. */
export const FEISHU_MIN_SECRET = 8;

export function FeishuTransport({
  webhookMode,
  onChange,
}: {
  webhookMode: boolean;
  onChange: (webhook: boolean) => void;
}) {
  const t = useTranslations("pages.channels");
  const id = useId();
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm leading-none font-medium">{t("feishuTransport")}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {[false, true].map((webhook) => (
          <div
            key={String(webhook)}
            className={cn(
              "relative flex items-start gap-2 rounded-lg border p-3",
              webhookMode === webhook ? "border-foreground/40 bg-accent" : "hover:bg-accent/50",
            )}
          >
            <input
              type="radio"
              name={id}
              id={`${id}-${webhook}`}
              aria-describedby={`${id}-hint-${webhook}`}
              className="accent-primary mt-1"
              checked={webhookMode === webhook}
              onChange={() => onChange(webhook)}
            />
            <span className="flex flex-col gap-1">
              <label
                htmlFor={`${id}-${webhook}`}
                className="cursor-pointer text-sm font-medium after:absolute after:inset-0"
              >
                {t(webhook ? "webhook" : "feishuSocketRecommended")}
              </label>
              <span id={`${id}-hint-${webhook}`} className="text-muted-foreground text-xs">
                {t(webhook ? "feishuWebhookHint" : "feishuSocketHint")}
              </span>
            </span>
          </div>
        ))}
      </div>
    </fieldset>
  );
}

const REGIONS: readonly FeishuRegion[] = ["cn", "intl"];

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
}: {
  value: FeishuRegion | null;
  onChange: (region: FeishuRegion) => void;
}) {
  const t = useTranslations("pages.channels");
  const labels: Record<FeishuRegion, { label: string; hint: string }> = {
    cn: { label: t("feishuRegionCn"), hint: t("feishuRegionCnHint") },
    intl: { label: t("feishuRegionIntl"), hint: t("feishuRegionIntlHint") },
  };
  return (
    <div className="space-y-2">
      <p id="feishu-region" className="text-sm leading-none font-medium">
        {t("feishuRegion")}
      </p>
      <div role="radiogroup" aria-labelledby="feishu-region" className="grid gap-2 sm:grid-cols-2">
        {REGIONS.map((region) => (
          <button
            key={region}
            type="button"
            role="radio"
            aria-checked={value === region}
            onClick={() => onChange(region)}
            className={cn(
              "flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-colors",
              value === region ? "border-foreground/40 bg-accent" : "hover:bg-accent/50",
            )}
          >
            <span className="text-sm font-medium">{labels[region].label}</span>
            <span className="text-muted-foreground text-xs">{labels[region].hint}</span>
          </button>
        ))}
      </div>
      <p className="text-muted-foreground text-xs">{t("feishuRegionFixed")}</p>
    </div>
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
        <ol className="text-muted-foreground list-decimal space-y-0.5 pl-5 text-sm">
          <li>{t("feishuStepEvents")}</li>
          <li>{t(webhookMode ? "feishuStepCallback" : "feishuSocketCallback")}</li>
          <li>{t("feishuStepPermissions")}</li>
          <li>{t("feishuStepPublish")}</li>
        </ol>
      </div>
    </div>
  );
}
