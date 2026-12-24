import { platformProxy } from "@/lib/platform-proxy";

// Every member can read and change their own status without directory access.
export const { GET, PUT, DELETE } = platformProxy();
