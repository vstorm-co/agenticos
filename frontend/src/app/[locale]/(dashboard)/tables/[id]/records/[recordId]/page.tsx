"use client";

import { use } from "react";

import { RecordPage } from "@/components/tables/record-page/record-page";

export default function TableRecordPage({
  params,
}: {
  params: Promise<{ id: string; recordId: string }>;
}) {
  const { id, recordId } = use(params);
  return <RecordPage tableId={id} recordId={recordId} />;
}
