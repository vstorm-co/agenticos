import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { addressOf, type SecretRequirement } from "@/types/secrets";
import {
  EndpointsField,
  endpointsError,
  endpointsOf,
  storedWithEndpoints,
} from "./endpoints-field";

const t = (key: string, values: Record<string, string | number>) =>
  `${key}:${values.line}:${values.message}`;

describe("the addresses a key is stored for", () => {
  it("are the typed lines, trimmed, without blanks", () => {
    expect(endpointsOf(" https://a.example/v1 \n\n  https://b.example\n")).toEqual([
      "https://a.example/v1",
      "https://b.example",
    ]);
  });

  it("are asked for an API key and a member assertion key, and no other kind", () => {
    expect(storedWithEndpoints("api_key")).toBe(true);
    expect(storedWithEndpoints("member_assertion_key")).toBe(true);
    expect(storedWithEndpoints("http_credential")).toBe(false);
  });

  it("are refused on the line the server named", () => {
    expect(endpointsError({ "endpoints.1": "Use an http(s) URL" }, t)).toBe(
      "endpointsLine:2:Use an http(s) URL",
    );
    expect(endpointsError({ endpoints: "Enter the value again" }, t)).toBe("Enter the value again");
    expect(endpointsError({ name: "Taken" }, t)).toBeUndefined();
    expect(endpointsError({ "endpoints.x": "Odd" }, t)).toBe("Odd");
  });

  it("are typed into one field, one per line", async () => {
    const onChange = vi.fn();
    render(<EndpointsField value="" onChange={onChange} idPrefix="secret" />);

    await userEvent.type(screen.getByLabelText("Addresses this key may be sent to"), "h");

    expect(onChange).toHaveBeenCalledWith("h");
  });
});

describe("the address a capability sends its key to", () => {
  const browser: SecretRequirement = {
    kind: "api_key",
    description: "",
    required_when: null,
    purpose: null,
    sent_to: [
      { field: "hosted_url", when: { field: "connection", equals: ["hosted"] } },
      { field: "proxy_url", when: { field: "connection", equals: ["proxy"] } },
    ],
  };

  it("is the field its configuration uses", () => {
    const config = {
      connection: "hosted",
      hosted_url: " wss://browser.example ",
      proxy_url: "http://left.over",
    };
    expect(addressOf(browser, config)).toBe("wss://browser.example");
  });

  it("is none when the configuration names none", () => {
    expect(addressOf(browser, { connection: "local" })).toBeUndefined();
    expect(addressOf({ ...browser, sent_to: undefined }, { hosted_url: "x" })).toBeUndefined();
  });
});
