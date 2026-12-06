"use client";

import { use } from "react";

import { TableDetail } from "@/components/tables/table-detail";

export default function TableDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <TableDetail id={id} />;
}
