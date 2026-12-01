import { QueryClient } from "@tanstack/react-query";
import { expect, it } from "vitest";
import { resetCredentialCatalogs } from "./provider-catalog-cache";
import { qk } from "./query-keys";

it.each([true, false])(
  "resets dormant credential catalogs with a known purpose=%s",
  async (known) => {
    const client = new QueryClient();
    const selected = qk.providers.models("bedrock", undefined, "key-1");
    const other = qk.providers.models("bedrock", undefined, "key-2");
    const implicit = qk.providers.models("bedrock");
    const decision = [...qk.providers.models("bedrock"), "decisions"];
    const endpointDecision = [
      ...qk.providers.models("bedrock", "https://gateway.test/v1"),
      "decisions",
    ];
    const unrelatedImplicit = qk.providers.models("openai");
    const profiles = qk.providers.modelProfiles();
    const catalog = qk.providers.catalog();
    for (const key of [
      selected,
      other,
      implicit,
      decision,
      endpointDecision,
      unrelatedImplicit,
      profiles,
      catalog,
    ])
      client.setQueryData(key, "retained");
    if (known)
      client.setQueryData(qk.secrets.list(), { items: [{ id: "key-1", purpose: "bedrock" }] });
    await resetCredentialCatalogs(client, "key-1");
    for (const key of [selected, implicit, decision, endpointDecision])
      expect(client.getQueryData(key)).toBeUndefined();
    for (const key of [other, profiles, catalog]) expect(client.getQueryData(key)).toBe("retained");
    expect(client.getQueryData(unrelatedImplicit)).toBe(known ? "retained" : undefined);
    client.clear();
  },
);

it("resets only implicit listings when an event cannot name the new credential", async () => {
  const client = new QueryClient();
  const explicit = qk.providers.models("openai", undefined, "named-key");
  const implicit = qk.providers.models("openai");
  client.setQueryData(explicit, "retained");
  client.setQueryData(implicit, "retained");
  await resetCredentialCatalogs(client, null);
  expect(client.getQueryData(explicit)).toBe("retained");
  expect(client.getQueryData(implicit)).toBeUndefined();
  client.clear();
});

it.each(["eu", "eea", "global"])(
  "resets regional implicit catalogs when their credential changes (%s)",
  async (region) => {
    const client = new QueryClient();
    const implicit = [...qk.providers.models("stav"), "region", region];
    const selected = [...qk.providers.models("stav", undefined, "key-1"), "region", region];
    const other = [...qk.providers.models("stav", undefined, "key-2"), "region", region];
    const unrelated = [...qk.providers.models("other"), "region", region];
    for (const key of [implicit, selected, other, unrelated]) client.setQueryData(key, "retained");
    await resetCredentialCatalogs(client, "key-1", "stav");
    expect(client.getQueryData(implicit)).toBeUndefined();
    expect(client.getQueryData(selected)).toBeUndefined();
    expect(client.getQueryData(other)).toBe("retained");
    expect(client.getQueryData(unrelated)).toBe("retained");
    client.clear();
  },
);
