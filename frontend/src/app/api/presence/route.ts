import { platformProxy } from "@/lib/platform-proxy";

// Org-scoped and read-only: presence is read here and kept by the console's own
// socket, so nothing is written through this mount.
export const { GET } = platformProxy();
