import { notFound } from "next/navigation";

import { ChatRenderingPreview } from "@/components/dev/chat-rendering-preview";

export default function ChatRenderingPage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <ChatRenderingPreview />;
}
