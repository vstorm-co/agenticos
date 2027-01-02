import { platformProxy } from "@/lib/platform-proxy";

// A person's own day: the service reads tasks and scheduled runs with their access.
export const { GET } = platformProxy();
