import { beforeEach, describe, expect, it, vi } from "vitest";

import { fetchPersonCard, type PersonCard } from "./people-api";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

const ANNA: PersonCard = {
  user_id: "anna",
  name: "Anna Nowak",
  has_avatar: false,
  avatar_color: null,
  role: "admin",
  job_title: "Head of sales",
  time_zone: "Europe/Warsaw",
  shared_projects: [{ id: "p-1", name: "Launch" }],
  shared_projects_total: 1,
};

beforeEach(() => vi.clearAllMocks());

describe("fetchPersonCard", () => {
  it("reads one member's card by their id", async () => {
    http.get.mockResolvedValue(ANNA);

    await expect(fetchPersonCard("anna")).resolves.toEqual(ANNA);
    expect(http.get).toHaveBeenCalledWith("/people/anna");
  });

  it("keeps an id from reaching another path", async () => {
    http.get.mockResolvedValue(ANNA);

    await fetchPersonCard("../me");
    expect(http.get).toHaveBeenCalledWith("/people/..%2Fme");
  });

  it("accepts a card without a job title or a time zone", async () => {
    http.get.mockResolvedValue({ ...ANNA, job_title: null, time_zone: null });

    await expect(fetchPersonCard("anna")).resolves.toMatchObject({
      job_title: null,
      time_zone: null,
    });
  });

  it("refuses an answer that is not a card", async () => {
    http.get.mockResolvedValue({ ...ANNA, shared_projects: "Launch" });

    await expect(fetchPersonCard("anna")).rejects.toThrow();
  });
});
