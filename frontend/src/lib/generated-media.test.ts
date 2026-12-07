import { beforeEach, describe, expect, it } from "vitest";

import { useOrgStore } from "@/stores/org-store";

import { generatedMediaUrl, SESSION_SURFACE, type MediaSurface } from "./generated-media";

const HOSTED: MediaSurface = { kind: "hosted", publicKey: "pk_abc" };
const TOKEN = `1792689903.${"a".repeat(64)}`;

/**
 * Where a generated file's card fetches it from, on each surface (#2309, #3823).
 *
 * A signed-in chat names the selected organization, because the player cannot
 * send the organization header. With nothing selected the address stays bare.
 * A hosted page reads through its own key with the link the socket signed,
 * because a visitor has no session to forward.
 */
describe("the address of a generated file", () => {
  beforeEach(() => {
    useOrgStore.setState({ activeOrgId: null, refusedOrgIds: [] });
  });

  it("is the console's own in a signed-in chat", () => {
    expect(generatedMediaUrl({ filename: "abc_image.png" }, SESSION_SURFACE)).toBe(
      "/api/generated/abc_image.png",
    );
  });

  it("ignores a token in a signed-in chat, where the session is what opens it", () => {
    expect(generatedMediaUrl({ filename: "abc_image.png", token: TOKEN }, SESSION_SURFACE)).toBe(
      "/api/generated/abc_image.png",
    );
  });

  it("names the selected organization, and follows a switch (#3823)", () => {
    useOrgStore.setState({ activeOrgId: "org-a" });
    expect(generatedMediaUrl({ filename: "clip.mp3" }, SESSION_SURFACE)).toBe(
      "/api/generated/clip.mp3?organization_id=org-a",
    );

    useOrgStore.setState({ activeOrgId: "org-b" });
    expect(generatedMediaUrl({ filename: "clip.mp3" }, SESSION_SURFACE)).toBe(
      "/api/generated/clip.mp3?organization_id=org-b",
    );

    useOrgStore.setState({ activeOrgId: null });
    expect(generatedMediaUrl({ filename: "clip.mp3" }, SESSION_SURFACE)).toBe(
      "/api/generated/clip.mp3",
    );
  });

  it("keeps a hosted page on its signed link when an organization is selected", () => {
    useOrgStore.setState({ activeOrgId: "org-a" });

    expect(generatedMediaUrl({ filename: "abc_video.mp4", token: TOKEN }, HOSTED)).toBe(
      `/api/embed/pk_abc/generated/abc_video.mp4?token=${TOKEN}`,
    );
  });

  it("goes through the page's key with its link on a hosted page", () => {
    expect(generatedMediaUrl({ filename: "abc_video.mp4", token: TOKEN }, HOSTED)).toBe(
      `/api/embed/pk_abc/generated/abc_video.mp4?token=${TOKEN}`,
    );
  });

  it("encodes what it puts in the address", () => {
    const surface: MediaSurface = { kind: "hosted", publicKey: "a/b" };

    expect(generatedMediaUrl({ filename: "x y.png", token: "t&u" }, surface)).toBe(
      "/api/embed/a%2Fb/generated/x%20y.png?token=t%26u",
    );
  });

  it("has none on a hosted page for a result the socket did not sign", () => {
    expect(generatedMediaUrl({ filename: "abc_image.png" }, HOSTED)).toBeNull();
    expect(generatedMediaUrl({ filename: "abc_image.png", token: 7 }, HOSTED)).toBeNull();
  });

  it.each([SESSION_SURFACE, HOSTED])("has none for a file that was not stored", (surface) => {
    expect(generatedMediaUrl({ filename: null, token: TOKEN }, surface)).toBeNull();
    expect(generatedMediaUrl({}, surface)).toBeNull();
  });
});
