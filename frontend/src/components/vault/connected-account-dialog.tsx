"use client";

import type { ReactNode } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";

export function ConnectedAccountDialog({
  title,
  description,
  onClose,
  children,
}: {
  title: string;
  description: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        mobilePresentation="center"
        className="top-0 left-0 flex h-[var(--app-height,100dvh)] max-h-none w-full max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-hidden rounded-none border-0 p-0 sm:gap-0 sm:p-0 [&>[data-slot=dialog-close]]:top-[max(0.625rem,var(--shell-inset-top,0px))]"
      >
        <DialogHeader className="border-border border-b px-5 pt-[max(1.25rem,var(--shell-inset-top,0px))] pr-14 pb-4 sm:px-8 sm:pr-16">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain px-5 pt-5 pb-[calc(1.25rem+var(--safe-bottom,0px))] sm:px-8">
          {children}
        </div>
      </DialogContent>
    </Dialog>
  );
}
