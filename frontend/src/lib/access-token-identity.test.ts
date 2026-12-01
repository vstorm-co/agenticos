import { expect, it } from "vitest";
import { accessTokenIdentity } from "./access-token-identity";

it("reads unverified identity hints without treating the token as proof", () => {
  const body = btoa(
    String.fromCharCode(
      ...new TextEncoder().encode(JSON.stringify({ sid: "session", sub: "user", name: "Žaneta" })),
    ),
  );
  expect(accessTokenIdentity(`not-a-verified-header.${body}.not-a-verified-signature`)).toEqual({
    sid: "session",
    sub: "user",
  });
});

it.each([
  null,
  "",
  "opaque-token",
  "header.%.signature",
  `header.${btoa("not-json")}.signature`,
  `header.${btoa("null")}.signature`,
  `header.${btoa('"text"')}.signature`,
  `header.${btoa('{"sid":12,"sub":""}')}.signature`,
])("does not manufacture identity from %s", (token) => {
  expect(accessTokenIdentity(token)).toEqual({ sid: null, sub: null });
});
