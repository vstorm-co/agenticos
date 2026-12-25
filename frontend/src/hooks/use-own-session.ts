import { useMediaSurface } from "@/lib/generated-media";
import { useAuthStore } from "@/stores";

/**
 * Whether the reader is signed in and looking at their own console.
 *
 * A shared page may be read by somebody signed in elsewhere: it still has no
 * session to read an object with, so both have to hold.
 */
export function useOwnSession(): boolean {
  const signedIn = useAuthStore((state) => state.user !== null);
  return useMediaSurface().kind === "session" && signedIn;
}
