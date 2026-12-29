"use client";
import { usePhoneCalls } from "@/hooks/use-phone";
import { PhoneReceiptCard } from "@/components/phone/phone-call-card";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

export function PhoneCallsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const query = usePhoneCalls();
  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {query.isLoading ? (
        <WidgetSkeleton />
      ) : query.error ? (
        <WidgetErrorBody onRetry={query.refetch} />
      ) : !query.data?.length ? (
        <WidgetEmpty widget="phone-calls" />
      ) : (
        <div className="space-y-2">
          {query.data.slice(0, 3).map((call) => (
            <PhoneReceiptCard key={call.id} call={call} />
          ))}
        </div>
      )}
    </WidgetFrame>
  );
}
