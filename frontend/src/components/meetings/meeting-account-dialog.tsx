"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { useMeetingAccount } from "@/hooks/use-meetings";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";

export function MeetingAccountDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("meetings.account");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const router = useConsoleRouter();
  const { status, connect, disconnect } = useMeetingAccount();
  const [removing, setRemoving] = useState<string | null>(null);
  const id = status.data?.account_id;
  const busy = connect.isPending || disconnect.isPending;
  const confirm = Boolean(id && id === removing);
  const start = async () => {
    try {
      const session = await connect.mutateAsync();
      router.push(`/browse/${session.run_id}/${session.call_id}`);
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      void status.refetch();
    }
  };
  const remove = async (id: string) => {
    try {
      await disconnect.mutateAsync(id);
      toast.success(t("removed"));
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      setRemoving(null);
      void status.refetch();
    }
  };
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={DIALOG_CONFIRM} dismissible={!busy}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        {status.error ? (
          <p role="alert" className="text-destructive text-sm">
            {getErrorMessage(status.error, tErrors)}
          </p>
        ) : !status.data || status.isFetching ? (
          <p role="status">{tc("loading")}</p>
        ) : (
          <p className="bg-muted rounded-xl p-3 text-sm">
            {id
              ? confirm
                ? t("confirm")
                : t("connected")
              : status.data.can_connect
                ? t("steps")
                : t("unavailable")}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={busy}>
            {tc("cancel")}
          </Button>
          {status.error ? (
            <Button onClick={() => void status.refetch()}>{tc("retry")}</Button>
          ) : (
            status.data &&
            !status.isFetching &&
            (id ? (
              <Button
                variant="destructive"
                loading={disconnect.isPending}
                onClick={() => (confirm ? void remove(id) : setRemoving(id))}
              >
                {confirm ? t("confirmRemove") : t("disconnect")}
              </Button>
            ) : (
              status.data.can_connect && (
                <Button onClick={() => void start()} loading={connect.isPending}>
                  {t("connect")}
                </Button>
              )
            ))
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
