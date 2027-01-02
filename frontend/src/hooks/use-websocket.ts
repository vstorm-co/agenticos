"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { FrameInbox } from "@/lib/frame-inbox";

interface UseWebSocketOptions {
  url: string;
  /** The subprotocols to open with, read when a socket is actually opened.
   *
   *  A function rather than an array, because one of them carries a credential:
   *  `access_token.<jwt>` is what the handshake authenticates with, and
   *  `get_current_user_ws` verifies it once and never again - so a socket that
   *  is already up does not need the refreshed one. Passed as a value it was
   *  part of this hook's idea of *which socket this is*, and the console
   *  re-mints that token on a timer, unprompted - so a refresh closed the
   *  socket an answer was streaming on, and the server, reading that close as
   *  the reader leaving, cancelled the turn.
   *
   *  Evaluated on each `connect()` instead: a reconnect always presents the
   *  freshest token, and a refresh on its own changes nothing. */
  protocols?: () => string[] | undefined;
  /** Who the socket speaks for, when that can change without the address
   *  changing - an impersonation starting, another account signing in. Part of
   *  the socket's identity, so a new principal opens a new socket rather than
   *  inheriting the old one's authentication; a refreshed token for the same
   *  principal does not. */
  identity?: string;
  onMessage?: (event: MessageEvent) => void;
  onMessageBatch?: (events: readonly MessageEvent[]) => void;
  /** Discard buffered messages when a consumer switches conversations. */
  messageScope?: string;
  onOpen?: () => void;
  onClose?: (event: CloseEvent) => void;
  onError?: (error: Event) => void;
  reconnect?: boolean;
  reconnectInterval?: number;
  /** Maximum backoff ramp steps; retries continue at the capped interval. */
  maxReconnectAttempts?: number;
}

// Close codes that won't fix themselves by reconnecting with the same socket
// params: clean/intentional shutdowns and auth/policy rejections. Reconnecting
// on these just hammers the server (and, in Firefox, trips its built-in
// failed-reconnect throttle which then blocks every subsequent attempt locally
// before it even reaches the server). A dropped connection (1006) or an
// internal server error (1011+) is worth retrying; an auth close (4001) or a
// normal close (1000) is not. "Going away" (1001) is a server restarting or a proxy
// recycling its connections: the next handshake finds the new one.
const NO_RETRY_CLOSE_CODES = new Set([1000, 1005, 1008, 4001, 4003, 4401, 4403, 4404]);

/** What identifies the socket this hook is holding.
 *
 *  The address, and only the address - which carries the organization, the one
 *  change that must not be answered by keeping the old connection. The
 *  subprotocols are deliberately absent: the only one that ever varies is the
 *  access token, and a token that changed is not a different socket. It is the
 *  same socket, still authenticated by the credential it shook hands with. */
const sigOf = (url: string, identity?: string) => JSON.stringify({ url, identity });

/** Detach handlers before closing so a deliberate teardown can't re-enter the
 *  onclose logic (reconnect / token refresh) for a socket we're discarding. */
function silentClose(ws: WebSocket) {
  ws.onopen = null;
  ws.onmessage = null;
  ws.onclose = null;
  ws.onerror = null;
  try {
    ws.close();
  } catch {
    // already closing/closed - nothing to do
  }
}

export function useWebSocket({
  url,
  protocols,
  identity,
  onMessage,
  onMessageBatch,
  messageScope,
  onOpen,
  onClose,
  onError,
  reconnect = true,
  reconnectInterval = 1500,
  maxReconnectAttempts = 8,
}: UseWebSocketOptions) {
  const [isConnected, setIsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const inboxRef = useRef<FrameInbox | null>(null);
  const wantedSigRef = useRef(sigOf(url, identity));
  // Params the live socket was opened with - lets connect() tell a StrictMode
  // remount / quick nav-back (same params → reuse the socket) apart from a real
  // change like switching organization (different params → swap the socket).
  // A refreshed token is deliberately not such a change; see `protocols`.
  const wsSigRef = useRef<string | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  // Deferred teardown timer. disconnect() schedules the close instead of doing
  // it inline so an immediate remount can cancel it and keep the live socket -
  // abruptly closing a still-connecting socket is exactly what trips Firefox's
  // reconnect throttle and looks like "the request never reached the server".
  const closeTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const reconnectAttemptsRef = useRef(0);
  // Distinguishes a deliberate disconnect (don't reconnect) from a dropped
  // connection (do reconnect). Set true on connect(), false on disconnect().
  const shouldReconnectRef = useRef(false);

  // Use refs for callbacks to avoid recreating connect function
  const onMessageRef = useRef(onMessage);
  const onMessageBatchRef = useRef(onMessageBatch);
  const onOpenRef = useRef(onOpen);
  const onCloseRef = useRef(onClose);
  const onErrorRef = useRef(onError);
  // Here for the same reason the four above are, and it is what keeps a token
  // refresh out of `connect`'s identity: read through the ref, the getter is
  // not a dependency, so a new one does not rebuild `connect` and re-run the
  // caller's lifecycle effect. Seeded rather than left undefined because the
  // first `connect()` can run before this effect has flushed.
  const protocolsRef = useRef(protocols);

  useLayoutEffect(() => {
    onMessageRef.current = onMessage;
    onMessageBatchRef.current = onMessageBatch;
    onOpenRef.current = onOpen;
    onCloseRef.current = onClose;
    onErrorRef.current = onError;
    protocolsRef.current = protocols;
  }, [onMessage, onMessageBatch, onOpen, onClose, onError, protocols]);

  useLayoutEffect(() => {
    wantedSigRef.current = sigOf(url, identity);
    inboxRef.current?.clear();
  }, [url, identity, messageScope]);

  // `connect` reconnects by calling itself from a timeout, and a `useCallback`
  // cannot reference its own binding before it exists. Held in a ref, kept
  // current by the effect below: the timeout fires long after render, so it
  // reads whichever `connect` is newest rather than the one captured when the
  // socket dropped. Seeding the ref with `connect` instead of a placeholder
  // would read better, but the compiler then treats the ref as derived from a
  // memo and refuses the write that keeps it current.
  /* v8 ignore next -- a reconnect can only be scheduled by a socket `connect` opened, so the effect has run */
  const connectRef = useRef<() => void>(() => {});

  /**
   * Open the socket, or keep the one already open on the same address for the
   * same person. True when that kept socket is already open: it will not say it
   * opened again, so the caller knows it is connected now.
   */
  const connect = useCallback((): boolean => {
    // Explicit recovery supersedes a retry scheduled by the previous socket.
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    // A pending deferred close means we're mid-teardown; cancel it - we're
    // (re)connecting again, so don't drop the socket out from under ourselves.
    if (closeTimeoutRef.current) {
      clearTimeout(closeTimeoutRef.current);
      closeTimeoutRef.current = null;
    }

    const sig = sigOf(url, identity);
    const live = wsRef.current;

    // Same params + live socket → reuse it (StrictMode double-mount, fast
    // navigate-back). Reconnecting here would needlessly churn the connection.
    if (
      live &&
      wsSigRef.current === sig &&
      (live.readyState === WebSocket.OPEN || live.readyState === WebSocket.CONNECTING)
    ) {
      shouldReconnectRef.current = true;
      return live.readyState === WebSocket.OPEN;
    }

    // The address changed (an organization switch), or a stale socket lingers →
    // discard it silently before opening the replacement.
    if (live) {
      inboxRef.current?.clear();
      silentClose(live);
      wsRef.current = null;
    }

    shouldReconnectRef.current = true;
    // Read here rather than captured: this is the one moment the credential is
    // used, so reading it now is what lets a refreshed token reach the *next*
    // handshake without disturbing the live one.
    const opening = protocolsRef.current?.();
    const ws = opening && opening.length > 0 ? new WebSocket(url, opening) : new WebSocket(url);
    wsRef.current = ws;
    wsSigRef.current = sig;
    const inbox = new FrameInbox((events) => {
      if (wsRef.current !== ws || !shouldReconnectRef.current) return;
      const batch = onMessageBatchRef.current;
      if (batch) batch(events);
      else events.forEach((event) => onMessageRef.current?.(event));
    });
    inboxRef.current = inbox;

    ws.onopen = () => {
      setIsConnected(true);
      reconnectAttemptsRef.current = 0;
      onOpenRef.current?.();
    };

    ws.onmessage = (event) => {
      if (wantedSigRef.current !== sig) return;
      if (onMessageBatchRef.current) inbox.push(event);
      else onMessageRef.current?.(event);
    };

    ws.onclose = (event) => {
      // A queued close can outlive an organization/account switch or reopen.
      // It must not invoke the replacement socket's auth-revocation callback.
      if (wantedSigRef.current !== sig || wsRef.current !== ws) return;
      inbox.flush();
      setIsConnected(false);

      // A deliberate disconnect() (unmount, logout, token swap) is not a failure
      // - don't surface it to the consumer (which would e.g. fire a token
      // refresh) and don't reconnect.
      if (!shouldReconnectRef.current) return;

      // Auth/policy/clean closes won't recover by retrying the same socket.
      // Stop browser signals too, while allowing the consumer to explicitly
      // connect again once it has refreshed credentials or changed context.
      const terminal = NO_RETRY_CLOSE_CODES.has(event.code);
      if (terminal) shouldReconnectRef.current = false;
      onCloseRef.current?.(event);
      if (terminal || !shouldReconnectRef.current || wsRef.current !== ws) return;

      if (reconnect) {
        // Exponential backoff, capped: a flapping or restarting server isn't
        // hammered and the console isn't flooded with failed-connection noise.
        // The ramp maxes out at `maxReconnectAttempts` steps and then keeps
        // retrying at that capped interval rather than giving up. A socket whose
        // server was briefly down (or a laptop that slept) past its attempts used
        // to stay stuck "reconnecting" until a full reload, because a handshake
        // refused for any reason reaches the browser as a generic 1006 and
        // nothing else reopens the socket. Steady retries at a 15s floor are not a
        // storm. An auth-dead session does not spin here: the consumer's onClose
        // refreshes the token, and a refused refresh signs out and tears the
        // socket down deliberately (shouldReconnect is then false).
        const steps = Math.min(reconnectAttemptsRef.current, maxReconnectAttempts);
        const delay = Math.min(reconnectInterval * 2 ** steps, 15000);
        reconnectTimeoutRef.current = setTimeout(() => {
          reconnectTimeoutRef.current = null;
          reconnectAttemptsRef.current += 1;
          connectRef.current();
        }, delay);
      }
    };

    ws.onerror = (error) => {
      inbox.flush();
      onErrorRef.current?.(error);
    };
    return false;
  }, [url, identity, reconnect, reconnectInterval, maxReconnectAttempts]);

  useEffect(() => {
    connectRef.current = connect;
  }, [connect]);

  // Reconnect proactively the moment connectivity could be back, rather than only
  // on the backoff timer: coming back online, or returning to a window (or tab)
  // that was hidden while the socket dropped. A handshake refused for any reason -
  // a server that restarted, a laptop that woke - reaches the browser as a generic
  // 1006, so without this the person waits out the backoff staring at
  // "reconnecting"; with it the socket is back as soon as the OS says it can be,
  // and the app never needs a restart to recover. A deliberate disconnect
  // (shouldReconnect false) and a socket already open or connecting are left alone.
  useEffect(() => {
    if (!reconnect) return;
    const resume = () => {
      if (!shouldReconnectRef.current) return;
      const live = wsRef.current;
      if (
        live &&
        (live.readyState === WebSocket.OPEN || live.readyState === WebSocket.CONNECTING)
      ) {
        return;
      }
      if (navigator.onLine === false) return;
      // A real connectivity signal earns a fresh ramp, not the exhausted count.
      reconnectAttemptsRef.current = 0;
      connectRef.current();
    };
    const becameVisible = () => {
      if (document.visibilityState === "visible") resume();
    };
    window.addEventListener("online", resume);
    window.addEventListener("focus", resume);
    document.addEventListener("visibilitychange", becameVisible);
    return () => {
      window.removeEventListener("online", resume);
      window.removeEventListener("focus", resume);
      document.removeEventListener("visibilitychange", becameVisible);
    };
  }, [reconnect]);

  const disconnect = useCallback(() => {
    inboxRef.current?.clear();
    shouldReconnectRef.current = false;
    reconnectAttemptsRef.current = 0;
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }

    const ws = wsRef.current;
    if (!ws) return;

    // Defer the actual close so a StrictMode remount (or fast navigate-back) can
    // cancel it in connect() and reuse the live socket instead of tearing down a
    // connection that's about to be re-requested.
    if (closeTimeoutRef.current) clearTimeout(closeTimeoutRef.current);
    closeTimeoutRef.current = setTimeout(() => {
      closeTimeoutRef.current = null;
      if (wsRef.current === ws) {
        wsRef.current = null;
        wsSigRef.current = null;
      }
      silentClose(ws);
    }, 150);
  }, []);

  /**
   * Replace the live socket with a fresh one, now.
   *
   * For leaving a conversation whose turn is still running: the server serves one
   * turn per socket and ignores a message that arrives during it, so the next
   * conversation needs a socket of its own - and the old one's closing is what
   * lets the server finish that turn on its own and save it. Disconnected until
   * the new one opens, so whatever is sent meanwhile waits in the queue rather
   * than going into a socket that is not open yet.
   */
  const reopen = useCallback(() => {
    inboxRef.current?.clear();
    const live = wsRef.current;
    if (live) {
      silentClose(live);
      wsRef.current = null;
      wsSigRef.current = null;
    }
    setIsConnected(false);
    connectRef.current();
  }, []);

  const sendMessage = useCallback((data: string | object) => {
    const socket = wsRef.current;
    if (
      socket?.readyState !== WebSocket.OPEN ||
      wsSigRef.current !== wantedSigRef.current ||
      !shouldReconnectRef.current
    ) {
      return false;
    }
    socket.send(typeof data === "string" ? data : JSON.stringify(data));
    return true;
  }, []);

  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  return {
    isConnected,
    connect,
    disconnect,
    reopen,
    sendMessage,
  };
}
