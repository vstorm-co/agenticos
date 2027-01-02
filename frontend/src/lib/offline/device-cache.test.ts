import { webcrypto } from "node:crypto";
import { QueryClient } from "@tanstack/react-query";
import { IDBFactory } from "fake-indexeddb";
import { SealedStore } from "./sealed-store";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/stores/auth-store";
import { permissionsOf } from "@/test-utils/role-catalog";
import { useOfflineStore } from "@/stores/offline-store";
import type { ConversationMessagesResponse, Organization, User } from "@/types";
import { ApiError } from "@/lib/api-error";
import {
  asFirstPage,
  asQueryData,
  isNetworkFailure,
  keepConsoleCode,
  keepOrganizations,
  keepOutbox,
  keptFile,
  keptOutbox,
  MAX_KEPT_FILE_BYTES,
  offlineAvailable,
  permissionsInvalidator,
  readConversation,
  readThrough,
  RECENT_CONVERSATIONS,
  refreshOutboxCounts,
  wipeDeviceCache,
} from "./device-cache";

const PHONE = { platform: "android", version: "0.1.0", window: "main", vibrancy: false };

const offline = () => Promise.reject(new TypeError("Failed to fetch"));
const thread = (text: string): ConversationMessagesResponse => ({
  items: [{ id: "m-1", role: "user", content: text } as ConversationMessagesResponse["items"][0]],
  total: 1,
  cost: null,
});

function signIn(id: string) {
  useAuthStore.setState({ user: { id } as User, isAuthenticated: true });
}

/** What the copy holds for `name`, read the way a request without a network reads it. */
function keptCopy(name: "approvals") {
  return readThrough(name, offline);
}

beforeEach(() => {
  vi.stubGlobal("indexedDB", new IDBFactory());
  vi.stubGlobal("crypto", webcrypto);
  window.__AGENTICOS_SHELL__ = PHONE;
  wipeDeviceCache();
  signIn("u-1");
});

afterEach(() => {
  // First: a test may have taken `window` away.
  vi.unstubAllGlobals();
  delete window.__AGENTICOS_SHELL__;
  useAuthStore.setState({ user: null, isAuthenticated: false });
  vi.restoreAllMocks();
});

describe("offlineAvailable", () => {
  it("is on in the apps and off in a browser tab", () => {
    expect(offlineAvailable()).toBe(true);
    delete window.__AGENTICOS_SHELL__;
    expect(offlineAvailable()).toBe(false);
  });

  it("is off where the browser has no IndexedDB or no WebCrypto", () => {
    vi.stubGlobal("indexedDB", undefined);
    Reflect.deleteProperty(window, "indexedDB");
    expect(offlineAvailable()).toBe(false);
  });

  it("is off where there is no window: on the server", () => {
    vi.stubGlobal("window", undefined);
    expect(offlineAvailable()).toBe(false);
  });

  it("is on for a console installed to the home screen", () => {
    delete window.__AGENTICOS_SHELL__;
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === "(display-mode: standalone)",
    }));
    expect(offlineAvailable()).toBe(true);
  });
});

/** An IndexedDB that refuses everything, as a browser with storage turned off does. */
function storageRefused() {
  vi.stubGlobal("indexedDB", {
    open: () => {
      throw new Error("storage refused");
    },
    deleteDatabase: () => {
      const request: { error: Error; onerror?: () => void } = {
        error: new Error("delete refused"),
      };
      setTimeout(() => request.onerror?.());
      return request;
    },
  });
}

describe("isNetworkFailure", () => {
  it("is a request that never reached a server, not a refusal or a cancel", () => {
    expect(isNetworkFailure(new TypeError("Failed to fetch"))).toBe(true);
    expect(isNetworkFailure(new Error("502"))).toBe(false);
    expect(isNetworkFailure(new DOMException("aborted", "AbortError"))).toBe(false);
  });
});

describe("readThrough", () => {
  it("discards cached and in-flight Owner permissions after transfer, preserving the outbox", async () => {
    const owner = permissionsOf("owner");
    await keepOutbox("c-1", [{ id: "q-1", content: "draft" }]);
    await readThrough("permissions", async () => owner);
    await vi.waitFor(async () => expect(await readThrough("permissions", offline)).toEqual(owner));

    const late = Promise.withResolvers<typeof owner>();
    const pending = readThrough("permissions", () => late.promise);
    const forget = permissionsInvalidator();
    await forget();
    await expect(readThrough("permissions", offline)).rejects.toBeInstanceOf(TypeError);
    expect(await keptOutbox("c-1")).toEqual([{ id: "q-1", content: "draft" }]);

    const admin = permissionsOf("admin");
    await readThrough("permissions", async () => admin);
    await vi.waitFor(async () => expect(await readThrough("permissions", offline)).toEqual(admin));
    const put = vi.spyOn(SealedStore.prototype, "put");
    late.resolve(owner);
    await pending;
    expect(put).not.toHaveBeenCalled();
    await expect(readThrough("permissions", offline)).resolves.toEqual(admin);
  });

  it("does not restore the old permissions if deleting the record fails", async () => {
    const owner = permissionsOf("owner");
    await readThrough("permissions", async () => owner);
    await vi.waitFor(async () => expect(await readThrough("permissions", offline)).toEqual(owner));
    vi.spyOn(SealedStore.prototype, "delete").mockRejectedValueOnce(new Error("storage refused"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    await permissionsInvalidator()();
    expect(warn).toHaveBeenCalledWith("offline", "forget permissions", expect.any(Error));
    await expect(readThrough("permissions", offline)).rejects.toBeInstanceOf(TypeError);
  });

  it("answers from the server, and from the copy when the server cannot be reached", async () => {
    const answer = { items: [], total: 3 };
    expect(await readThrough("approvals", () => Promise.resolve(answer))).toEqual(answer);

    await vi.waitFor(async () => expect(await keptCopy("approvals")).toEqual(answer));
    expect(useOfflineStore.getState().savedAt).toBeInstanceOf(Date);
  });

  it("stops saying the screen is a copy once the server answers", async () => {
    useOfflineStore.getState().servedFromDevice(new Date());
    await readThrough("approvals", () => Promise.resolve({ items: [], total: 0 }));

    expect(useOfflineStore.getState().savedAt).toBeNull();
  });

  it("lets a refusal stand rather than answering it with the copy", async () => {
    await readThrough("approvals", () => Promise.resolve({ items: [], total: 1 }));
    await vi.waitFor(async () => expect(await keptCopy("approvals")).toBeTruthy());

    const refusal = new Error("403");
    await expect(readThrough("approvals", () => Promise.reject(refusal))).rejects.toBe(refusal);
  });

  it("fails as the request failed when there is no copy", async () => {
    await expect(keptCopy("approvals")).rejects.toBeInstanceOf(TypeError);
    expect(useOfflineStore.getState().savedAt).toBeNull();
  });

  it("keeps nothing in a browser tab", async () => {
    delete window.__AGENTICOS_SHELL__;
    await readThrough("approvals", () => Promise.resolve({ items: [], total: 1 }));
    window.__AGENTICOS_SHELL__ = PHONE;

    await expect(keptCopy("approvals")).rejects.toBeInstanceOf(TypeError);
  });

  it("does not keep an answer that lands after the tenant's copy was wiped", async () => {
    let answer!: (value: { items: never[]; total: number }) => void;
    const late = readThrough("approvals", () => new Promise((resolve) => (answer = resolve)));
    wipeDeviceCache();
    answer({ items: [], total: 9 });
    await late;

    await new Promise((resolve) => setTimeout(resolve, 20));
    await expect(keptCopy("approvals")).rejects.toBeInstanceOf(TypeError);
  });

  it("passes the request through with nobody signed in", async () => {
    useAuthStore.setState({ user: null });
    await expect(readThrough("approvals", offline)).rejects.toBeInstanceOf(TypeError);
    expect(await readThrough("approvals", () => Promise.resolve({ items: [], total: 1 }))).toEqual({
      items: [],
      total: 1,
    });
  });

  it("answers from the server when the copy cannot be written, and says so", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    storageRefused();
    wipeDeviceCache();

    expect(await readThrough("approvals", () => Promise.resolve({ items: [], total: 1 }))).toEqual({
      items: [],
      total: 1,
    });
    await vi.waitFor(() =>
      expect(warn).toHaveBeenCalledWith("offline", "keep approvals", expect.any(Error)),
    );
  });

  it("fails as the request failed when the copy cannot be read", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    storageRefused();
    wipeDeviceCache();

    await expect(keptCopy("approvals")).rejects.toBeInstanceOf(TypeError);
    expect(warn).toHaveBeenCalledWith("offline", "read approvals", expect.any(Error));
  });

  it("opens the next account's copy after a copy that never opened", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    storageRefused();
    await keepOutbox("c-1", [{ id: "q-1", content: "x" }]);

    vi.stubGlobal("indexedDB", new IDBFactory());
    signIn("u-2");
    await keepOutbox("c-1", [{ id: "q-2", content: "y" }]);
    expect(await keptOutbox("c-1")).toEqual([{ id: "q-2", content: "y" }]);
  });

  it("does not show one account the copy another account kept", async () => {
    await readThrough("approvals", () => Promise.resolve({ items: [], total: 1 }));
    await vi.waitFor(async () => expect(await keptCopy("approvals")).toBeTruthy());

    signIn("u-2");
    await expect(keptCopy("approvals")).rejects.toBeInstanceOf(TypeError);
  });
});

describe("readConversation", () => {
  it.each([
    { label: "default", flags: { is_default: true }, other: true },
    { label: "personal", flags: { is_personal: true }, other: true },
    { label: "only", flags: {}, other: false },
  ])(
    "honors the saved $label organization's Rooms policy before restoring the session",
    async ({ flags, other }) => {
      const saved = { id: "o-1", ...flags } as Organization;
      const others = other ? [{ id: "o-2", rooms_enabled: true } as Organization] : [];
      const items = [{ ...saved, rooms_enabled: true }, ...others];
      await keepOrganizations({ items, total: items.length });

      const cached = { ...thread("a room conversation"), requires_rooms: true };
      await readConversation("c-1", async () => cached);
      await vi.waitFor(async () => {
        await expect(readConversation("c-1", offline)).resolves.toEqual(cached);
      });

      await keepOrganizations({
        items: [{ ...saved, rooms_enabled: false }, ...others],
        total: items.length,
      });
      await expect(readConversation("c-1", offline)).rejects.toBeInstanceOf(TypeError);
    },
  );

  it("keeps the most recently opened conversations and lets the oldest go", async () => {
    for (let n = 0; n <= RECENT_CONVERSATIONS; n++) {
      await readConversation(`c-${n}`, () => Promise.resolve(thread(`text ${n}`)));
      // One at a time: each keeps its copy and moves the list before the next.
      await vi.waitFor(async () =>
        expect(await readConversation(`c-${n}`, offline)).toEqual(thread(`text ${n}`)),
      );
    }

    await expect(readConversation("c-0", offline)).rejects.toBeInstanceOf(TypeError);
    expect(await readConversation("c-1", offline)).toEqual(thread("text 1"));
  });
});

describe("a recent conversation's files", () => {
  const withFiles = (...ids: string[]): ConversationMessagesResponse => ({
    items: [
      {
        id: "m-1",
        role: "user",
        content: "see attached",
        files: ids.map((id) => ({
          id,
          filename: `${id}.png`,
          mime_type: "image/png",
          file_type: "image",
        })),
      } as ConversationMessagesResponse["items"][0],
    ],
    total: 1,
    cost: null,
  });
  const file = (status = 200, size = 3) => ({
    ok: status === 200,
    status,
    blob: async () => new Blob(["x".repeat(size)], { type: "image/png" }),
  });

  it("are kept the first time the thread is read with them, and open offline", async () => {
    const fetchFile = vi.fn(async () => file());
    vi.stubGlobal("fetch", fetchFile);

    await readConversation("c-1", () => Promise.resolve(withFiles("f-1", "f-2")));
    await vi.waitFor(async () => expect(await keptFile("f-2")).not.toBeNull());
    const kept = (await keptFile("f-1"))!;
    expect(kept.type).toBe("image/png");
    expect(await kept.text()).toBe("xxx");
    expect(fetchFile).toHaveBeenCalledWith("/api/files/f-1", { credentials: "include" });

    fetchFile.mockClear();
    await readConversation("c-1", () => Promise.resolve(withFiles("f-1", "f-2")));
    // Long enough for the background keeping to have run, had it fetched anything.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(fetchFile).not.toHaveBeenCalled();
  });

  it("leaves one too large, or one that will not load, to the network", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) =>
        url.endsWith("big")
          ? file(200, MAX_KEPT_FILE_BYTES + 1)
          : url.endsWith("gone")
            ? file(404)
            : file(),
      ),
    );

    await readConversation("c-1", () => Promise.resolve(withFiles("big", "gone", "ok")));
    await vi.waitFor(async () => expect(await keptFile("ok")).not.toBeNull());
    expect(await keptFile("big")).toBeNull();
    expect(await keptFile("gone")).toBeNull();
  });

  it("go with their conversation when it is no longer a recent one", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => file()),
    );
    await readConversation("c-0", () => Promise.resolve(withFiles("f-0")));
    await vi.waitFor(async () => expect(await keptFile("f-0")).not.toBeNull());
    for (let n = 1; n <= RECENT_CONVERSATIONS; n++) {
      await readConversation(`c-${n}`, () => Promise.resolve(thread(`text ${n}`)));
      await vi.waitFor(async () => expect(await readConversation(`c-${n}`, offline)).toBeTruthy());
    }

    expect(await keptFile("f-0")).toBeNull();
  });

  it("are not kept for a tenant left while they were loading", async () => {
    let answer!: (value: ReturnType<typeof file>) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise((resolve) => (answer = resolve))),
    );
    await readConversation("c-1", () => Promise.resolve(withFiles("f-1")));
    await vi.waitFor(() => expect(answer).toBeDefined());
    wipeDeviceCache();
    answer(file());

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(await keptFile("f-1")).toBeNull();
  });

  it("are nothing in a browser tab, and nothing when the copy cannot be read", async () => {
    delete window.__AGENTICOS_SHELL__;
    expect(await keptFile("f-1")).toBeNull();

    window.__AGENTICOS_SHELL__ = PHONE;
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    storageRefused();
    wipeDeviceCache();
    expect(await keptFile("f-1")).toBeNull();
    expect(warn).toHaveBeenCalledWith("offline", "read file", expect.any(Error));
  });
});

describe("the outbox", () => {
  it("keeps a conversation's messages, counts every outbox, and forgets an emptied one", async () => {
    await keepOutbox("c-1", [{ id: "q-1", content: "first" }]);
    await keepOutbox(null, [
      { id: "q-2", content: "a new chat", paused: true },
      { id: "q-3", content: "and more", paused: true, refused: "not sent" },
    ]);

    expect(await keptOutbox("c-1")).toEqual([{ id: "q-1", content: "first" }]);
    expect(useOfflineStore.getState().outbox).toEqual(
      expect.arrayContaining([
        { conversationId: "c-1", count: 1, paused: 0, refused: 0 },
        { conversationId: null, count: 2, paused: 1, refused: 1 },
      ]),
    );

    await keepOutbox("c-1", []);
    expect(await keptOutbox("c-1")).toEqual([]);
    useOfflineStore.getState().setOutbox([]);
    await refreshOutboxCounts();
    expect(useOfflineStore.getState().outbox).toEqual([
      { conversationId: null, count: 2, paused: 1, refused: 1 },
    ]);
  });

  it("keeps nothing for a tenant wiped while the write was on its way", async () => {
    const write = keepOutbox("c-1", [{ id: "q-1", content: "first" }]);
    wipeDeviceCache();
    await write;

    expect(await keptOutbox("c-1")).toEqual([]);
  });

  it("never publishes counts back into a new account during an outbox write", async () => {
    vi.spyOn(SealedStore.prototype, "names").mockImplementationOnce(async () => {
      signIn("u-2");
      return ["outbox:c-1"];
    });
    await keepOutbox("c-1", [{ id: "q-1", content: "private" }]);
    expect(useOfflineStore.getState().outbox).toEqual([]);
  });

  it("skips a queue drained between the list and the read", async () => {
    vi.spyOn(SealedStore.prototype, "names").mockResolvedValueOnce(["outbox:gone"]);
    await refreshOutboxCounts();
    expect(useOfflineStore.getState().outbox).toEqual([]);
  });

  it("is read for nobody once somebody else has signed in", async () => {
    await keepOutbox("c-1", [{ id: "q-1", content: "first" }]);
    useOfflineStore.getState().setOutbox([]);

    const read = keptOutbox("c-1");
    const counted = refreshOutboxCounts();
    signIn("u-2");

    expect(await read).toEqual([]);
    await counted;
    expect(useOfflineStore.getState().outbox).toEqual([]);
  });

  it("is wiped with the rest of the tenant's copy", async () => {
    await keepOutbox("c-1", [{ id: "q-1", content: "first" }]);
    wipeDeviceCache();

    expect(useOfflineStore.getState().outbox).toEqual([]);
    expect(await keptOutbox("c-1")).toEqual([]);
  });

  it("is nothing in a browser tab", async () => {
    delete window.__AGENTICOS_SHELL__;
    await keepOutbox("c-1", [{ id: "q-1", content: "first" }]);
    expect(await keptOutbox("c-1")).toEqual([]);
    await refreshOutboxCounts();
    expect(useOfflineStore.getState().outbox).toEqual([]);
  });

  it("says where it failed rather than failing the chat", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    storageRefused();
    wipeDeviceCache();

    await keepOutbox("c-1", [{ id: "q-1", content: "first" }]);
    expect(await keptOutbox("c-1")).toEqual([]);
    await refreshOutboxCounts();
    expect(warn).toHaveBeenCalledWith("offline", "keep outbox", expect.any(Error));
  });
});

describe("keepConsoleCode", () => {
  it("installs the console's service worker in the apps", async () => {
    const register = vi.fn(() => Promise.resolve());
    vi.stubGlobal("navigator", { ...navigator, serviceWorker: { register } });

    await keepConsoleCode();

    expect(register).toHaveBeenCalledWith("/sw.js");
  });

  it("installs nothing in a browser tab, or where there are no service workers", async () => {
    const register = vi.fn(() => Promise.resolve());
    vi.stubGlobal("navigator", { ...navigator, serviceWorker: { register } });
    delete window.__AGENTICOS_SHELL__;
    await keepConsoleCode();
    expect(register).not.toHaveBeenCalled();

    window.__AGENTICOS_SHELL__ = PHONE;
    vi.stubGlobal("navigator", {});
    await expect(keepConsoleCode()).resolves.toBeUndefined();
  });

  it("says where a web view refused it", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const refusal = new Error("not an app-bound domain");
    vi.stubGlobal("navigator", { serviceWorker: { register: () => Promise.reject(refusal) } });

    await keepConsoleCode();

    expect(warn).toHaveBeenCalledWith("offline", "register worker", refusal);
  });
});

describe("wipeDeviceCache", () => {
  it("has nothing to delete in a browser tab", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    delete window.__AGENTICOS_SHELL__;
    storageRefused();
    wipeDeviceCache();

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(warn).not.toHaveBeenCalled();
  });

  it("says where the browser refused to delete the copy", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    storageRefused();
    wipeDeviceCache();

    await vi.waitFor(() => expect(warn).toHaveBeenCalledWith("offline", "wipe", expect.any(Error)));
  });
});

describe("the copy shown first", () => {
  const first = { items: [], total: 1 };
  const second = { items: [], total: 2 };

  async function keepFirst() {
    await readThrough("approvals", () => Promise.resolve(first));
    await vi.waitFor(async () => expect(await keptCopy("approvals")).toEqual(first));
    useOfflineStore.getState().reset();
  }

  it("is drawn while the server is asked, and says nothing about the network", async () => {
    await keepFirst();
    const answer = Promise.withResolvers<typeof second>();
    const showFirst = vi.fn();
    const reading = readThrough("approvals", () => answer.promise, { showFirst });
    await vi.waitFor(() => expect(showFirst).toHaveBeenCalledExactlyOnceWith(first));
    expect(useOfflineStore.getState().savedAt).toBeNull();
    answer.resolve(second);
    expect(await reading).toEqual(second);
  });

  it("does not come after the answer, or after the organization was left", async () => {
    await keepFirst();
    const showFirst = vi.fn();
    await readThrough("approvals", () => Promise.resolve(second), { showFirst });
    const answer = Promise.withResolvers<typeof second>();
    const left = readThrough("approvals", () => answer.promise, { showFirst });
    wipeDeviceCache();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(showFirst).not.toHaveBeenCalled();
    answer.resolve(second);
    await left;
  });

  it("is forgotten when the server refuses what it holds", async () => {
    await keepFirst();
    const refusal = new ApiError(403, "no");
    await expect(readThrough("approvals", () => Promise.reject(refusal))).rejects.toBe(refusal);
    await vi.waitFor(() => expect(keptCopy("approvals")).rejects.toBeInstanceOf(TypeError));
  });

  it("is missed without harm where storage is refused", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    wipeDeviceCache();
    storageRefused();
    const showFirst = vi.fn();
    const refusal = new ApiError(404, "gone");
    await expect(
      readThrough("approvals", () => Promise.reject(refusal), { showFirst }),
    ).rejects.toBe(refusal);
    await vi.waitFor(() => {
      expect(warn).toHaveBeenCalledWith("offline", "show approvals", expect.anything());
      expect(warn).toHaveBeenCalledWith("offline", "forget approvals", expect.anything());
    });
    expect(showFirst).not.toHaveBeenCalled();
  });

  it("fills an empty query and leaves a newer answer alone", () => {
    const client = new QueryClient();
    const show = asQueryData<number>({ client, queryKey: ["n"] }, String);
    show(1);
    expect(client.getQueryData(["n"])).toBe("1");
    show(2);
    expect(client.getQueryData(["n"])).toBe("1");
    asFirstPage({ client, queryKey: ["p"], pageParam: 0 })("one");
    expect(client.getQueryData(["p"])).toEqual({ pages: ["one"], pageParams: [0] });
  });
});

describe("a connection the system dropped", () => {
  /** Every connection opened from now on, and a way to drop one as iOS does. */
  function connections() {
    const opened: IDBDatabase[] = [];
    const open = indexedDB.open.bind(indexedDB);
    vi.spyOn(indexedDB, "open").mockImplementation((...args) => {
      const request = open(...args);
      request.addEventListener("success", () => opened.push(request.result));
      return request;
    });
    const drop = (db: IDBDatabase | undefined) => {
      if (!db) throw new Error("no connection was opened");
      db.close();
      db.onclose?.(new Event("close"));
    };
    return { opened, drop };
  }

  it("is opened again, so the copy goes on being kept and read", async () => {
    const { opened, drop } = connections();
    await readThrough("approvals", () => Promise.resolve({ items: [], total: 1 }));
    await vi.waitFor(async () => expect(await keptCopy("approvals")).toMatchObject({ total: 1 }));

    drop(opened.at(-1));

    expect(await keptCopy("approvals")).toMatchObject({ total: 1 });
    await readThrough("approvals", () => Promise.resolve({ items: [], total: 2 }));
    await vi.waitFor(async () => expect(await keptCopy("approvals")).toMatchObject({ total: 2 }));
  });

  it("leaves the connection that replaced it alone", async () => {
    const { opened, drop } = connections();
    await keptCopy("approvals").catch(() => undefined);
    const before = opened.at(-1);
    wipeDeviceCache();
    await keptCopy("approvals").catch(() => undefined);
    const count = opened.length;

    drop(before);
    await keptCopy("approvals").catch(() => undefined);

    expect(opened).toHaveLength(count);
  });
});
