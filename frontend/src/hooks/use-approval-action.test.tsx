import { renderHook } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import en from "../../messages/en.json";
import fr from "../../messages/fr.json";
import pl from "../../messages/pl.json";
import { useActionPhrase } from "./use-approval-action";

// The suite answers every translation in English; this one is about the others.
vi.unmock("next-intl");

function phrase(toolName: string, locale = "en", messages: object = en): string {
  const { result } = renderHook(() => useActionPhrase(), {
    wrapper: ({ children }) => (
      <NextIntlClientProvider locale={locale} messages={messages as typeof en}>
        {children}
      </NextIntlClientProvider>
    ),
  });
  return result.current(toolName);
}

describe("what an approval says it would do", () => {
  it("names a connected product's action in the reader's language", () => {
    expect(phrase("gmail_send_message")).toBe("Send message in Gmail");
    expect(phrase("gmail_send_message", "pl", pl)).toBe("Wyślij wiadomość w Gmail");
    expect(phrase("gmail_send_message", "fr", fr)).toBe("Envoyer un message dans Gmail");
  });

  it("keeps the words of every other tool", () => {
    expect(phrase("notion_notion-search")).toBe("Search in Notion");
    expect(phrase("send_email")).toBe("Send email");
  });
});
