"use client";

import { use } from "react";

import { MeetingPage } from "@/components/meetings/meeting-page";

export default function Meeting({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <MeetingPage id={id} />;
}
