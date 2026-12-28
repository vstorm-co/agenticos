"use client";

import { useCallback, useEffect, useState } from "react";

import { usePublicConfig } from "@/components/public-config/public-config-provider";
import {
  SUBMIT_RESULT,
  describeValues,
  sendPublicForm,
  submitFrom,
  type SubmitResult,
} from "@/lib/public-form";

/** What the visitor is shown of the last send: the values as text, and how it went. */
export interface SentValues {
  text: string;
  /** Null while it is on its way. */
  result: SubmitResult | null;
}

interface PublicFormOptions {
  frame: React.RefObject<HTMLIFrameElement | null>;
  nonce: string;
  publicKey: string;
  version: number;
  /** The link's password, when the visitor gave one to open it. */
  password?: string;
  /** The server said this address may submit: a public view of a version with a form. */
  enabled: boolean;
}

/**
 * The public page's half of a page's `agenticos.submit`: send the values to the
 * link's form route, show the visitor what was sent, and tell the page a code.
 *
 * One at a time - a request that arrives while one is on its way is answered `busy`
 * - and only from this frame under this load's nonce. No question is asked: the form
 * behind it is as public as its own link, and the route counts every send against
 * the link and the form. What was sent stays in view until the visitor closes it.
 */
export function usePublicForm({
  frame,
  nonce,
  publicKey,
  version,
  password,
  enabled,
}: PublicFormOptions): { sent: SentValues | null; dismiss: () => void } {
  const { apiUrl } = usePublicConfig();
  const [sent, setSent] = useState<SentValues | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let sending = false;
    const answer = (id: string, result: SubmitResult) => {
      frame.current?.contentWindow?.postMessage(
        { type: SUBMIT_RESULT, n: nonce, id, ...result },
        "*",
      );
    };
    const listen = (event: MessageEvent) => {
      const request = submitFrom(event, frame.current, nonce);
      if (request === null) return;
      if (sending) return answer(request.id, { status: "busy" });
      let text: string;
      try {
        if (request.values === null) throw new TypeError("not an object");
        text = describeValues(request.values);
      } catch {
        return answer(request.id, { status: "invalid_input" });
      }
      const values = request.values;
      sending = true;
      setSent({ text, result: null });
      void sendPublicForm(apiUrl, publicKey, { version, values, password }).then((result) => {
        if (!active) return;
        sending = false;
        setSent((current) => current && { text, result });
        answer(request.id, result);
      });
    };
    window.addEventListener("message", listen);
    return () => {
      active = false;
      window.removeEventListener("message", listen);
    };
  }, [enabled, frame, nonce, apiUrl, publicKey, version, password]);

  const dismiss = useCallback(() => setSent(null), []);
  return { sent, dismiss };
}
