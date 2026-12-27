import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, describe, expect, it } from "vitest";

import { releaseUnobservedQueries } from "./query-release";

describe("releaseUnobservedQueries", () => {
  const client = new QueryClient();

  afterEach(() => client.clear());

  it("drops data no view is showing and keeps what one is", async () => {
    await client.prefetchQuery({ queryKey: ["left"], queryFn: () => "old page" });
    const shown = new QueryObserver(client, { queryKey: ["shown"], queryFn: () => "open page" });
    const unsubscribe = shown.subscribe(() => undefined);
    await shown.refetch();

    releaseUnobservedQueries(client);

    expect(client.getQueryData(["left"])).toBeUndefined();
    expect(client.getQueryData(["shown"])).toBe("open page");
    unsubscribe();
  });

  it("keeps a query that is still being fetched", async () => {
    let finish: (value: string) => void = () => undefined;
    const pending = client.prefetchQuery({
      queryKey: ["loading"],
      queryFn: () => new Promise<string>((resolve) => (finish = resolve)),
    });

    releaseUnobservedQueries(client);
    finish("arrived");
    await pending;

    expect(client.getQueryData(["loading"])).toBe("arrived");
  });

  it("keeps state written into the cache, which nothing could fetch again", () => {
    client.setQueryData(["draft"], { text: "unsaved" });

    releaseUnobservedQueries(client);

    expect(client.getQueryData(["draft"])).toEqual({ text: "unsaved" });
  });
});
