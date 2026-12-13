import { platformProxy } from "@/lib/platform-proxy";

// Only read: a queued agent run is polled here for its outcome.
export const { GET } = platformProxy();
