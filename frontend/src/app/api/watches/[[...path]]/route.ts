import { platformProxy } from "@/lib/platform-proxy";

// Everybody else's watches in the active organization, to look at and not to change.
export const { GET } = platformProxy();
