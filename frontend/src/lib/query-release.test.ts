import { onlineManager, QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, describe, expect, it } from "vitest";

import { releaseUnobservedQueries } from "./query-release";

describe("releaseUnobservedQueries", () => {
  const client = new QueryClient();

  afterEach(() => {
    onlineManager.setOnline(true);
    client.clear();
  });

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

  it("keeps a query waiting for the network, which resumes once it is back", async () => {
    client.mount(); // as the provider does, so the cache hears the network come back
    onlineManager.setOnline(false);
    const pending = client.fetchQuery({ queryKey: ["next page"], queryFn: () => "page 2" });
    expect(client.getQueryState(["next page"])?.fetchStatus).toBe("paused");

    releaseUnobservedQueries(client);
    onlineManager.setOnline(true);

    await expect(pending).resolves.toBe("page 2");
    client.unmount();
  });

  it("keeps state written into the cache, which nothing could fetch again", () => {
    client.setQueryData(["draft"], { text: "unsaved" });

    releaseUnobservedQueries(client);

    expect(client.getQueryData(["draft"])).toEqual({ text: "unsaved" });
  });
});
