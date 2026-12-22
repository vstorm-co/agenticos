import { platformProxy } from "@/lib/platform-proxy";

// Org-scoped and read-only: a member's card, as the reader is allowed to see it.
export const { GET } = platformProxy();
