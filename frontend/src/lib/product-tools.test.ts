import { expect, it } from "vitest";

import { productAction, productBrand, productSubject, type NodeNames } from "./product-tools";

const names: Record<string, string> = {
  "integration_gmail_send_message.name": "Gmail: send message",
  "integration_word_read.name": "Word",
};
const tNode = Object.assign((key: string) => names[key]!, {
  has: (key: string) => key in names,
}) as NodeNames;

it("knows whose tool it is and what the product calls the action", () => {
  expect(productBrand("gmail_send_message")).toBe("gmail");
  expect(productBrand("read_file")).toBeNull();
  expect(productAction("gmail_send_message", tNode)).toEqual({
    product: "Gmail",
    action: "Send message",
  });
  expect(productAction("word_read", tNode)).toBeNull();
  expect(productAction("read_file", tNode)).toBeNull();
});

it.each([
  [{ body: { subject: "Offer\nsecond line", to: "x" } }, "Offer"],
  [{ body: { message: { subject: "Hello" } } }, "Hello"],
  [{ parameters: { spreadsheet_id: "1a", range: "A1:C9" } }, "A1:C9"],
  [{ query: { q: "from:anna" } }, "from:anna"],
  [{ parameters: { id: "18c0" }, body: [] }, null],
  [undefined, null],
])("reads the subject out of a request and never an id (%j)", (args, subject) => {
  expect(productSubject(args)).toBe(subject);
});
