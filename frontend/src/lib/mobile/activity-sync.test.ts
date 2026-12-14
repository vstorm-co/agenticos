import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ActivitySync } from "./activity-sync";
import { endActivity, showActivity, type LiveActivity } from "./live-activities";

vi.mock("./live-activities", () => ({ showActivity: vi.fn(), endActivity: vi.fn() }));
vi.mock("@/lib/desktop/shell", () => ({ reportShellFailure: vi.fn() }));

const run: LiveActivity = { id: "run:a", title: "Working", body: "", kind: "run", path: "/runs" };
const show = vi.mocked(showActivity);
const end = vi.mocked(endActivity);
const failed = new Error("temporarily unavailable");

describe("ActivitySync", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    show.mockReset().mockResolvedValue(undefined);
    end.mockReset().mockResolvedValue(undefined);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("retries a failed start and end on return without redrawing on identical polls", async () => {
    const sync = new ActivitySync();
    show.mockRejectedValueOnce(failed);
    sync.sync([run]);
    await Promise.resolve();
    sync.sync([{ ...run }]);
    expect(show).toHaveBeenCalledOnce();
    sync.foreground();
    sync.sync([run]);
    await vi.runAllTimersAsync();
    sync.sync([{ ...run }]);
    expect(show).toHaveBeenCalledTimes(2);
    end.mockRejectedValueOnce(failed);
    sync.sync([]);
    await Promise.resolve();
    sync.sync([]);
    sync.foreground();
    await vi.runAllTimersAsync();
    sync.sync([]);
    expect(end).toHaveBeenCalledTimes(2);
    expect(end).toHaveBeenLastCalledWith(run.id);
  });

  it("bounds retries, skips hidden timers and drops a failed start once the run ends", async () => {
    const sync = new ActivitySync();
    show.mockRejectedValue(failed);
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    sync.sync([run]);
    await vi.runAllTimersAsync();
    expect(show).toHaveBeenCalledOnce();
    visibility.mockReturnValue("visible");
    sync.foreground();
    await vi.runAllTimersAsync();
    sync.sync([run]);
    expect(show).toHaveBeenCalledTimes(4);
    sync.sync([]);
    sync.foreground();
    expect(end).not.toHaveBeenCalled();
    expect(show).toHaveBeenCalledTimes(4);
  });

  it("serializes updates for one id and lets others complete independently", async () => {
    const sync = new ActivitySync();
    const first = Promise.withResolvers<void>();
    show.mockReturnValueOnce(first.promise);
    const second = { ...run, id: "run:b" };
    const renamed = { ...run, title: "Still working" };
    sync.sync([run, second]);
    sync.sync([renamed]);
    await Promise.resolve();
    expect(show).toHaveBeenCalledTimes(2);
    expect(end).toHaveBeenCalledWith(second.id);
    first.resolve();
    await Promise.resolve();
    expect(show).toHaveBeenLastCalledWith(renamed);
    sync.stop();
    await Promise.resolve();
    expect(end).toHaveBeenLastCalledWith(run.id);
  });

  it("cancels retries on sign-out and never starts a superseded activity", async () => {
    const sync = new ActivitySync();
    show.mockRejectedValue(failed);
    sync.sync([run]);
    sync.sync([]);
    await vi.runAllTimersAsync();
    sync.sync([run]);
    await Promise.resolve();
    sync.stop();
    await vi.runAllTimersAsync();
    expect(show).toHaveBeenCalledTimes(2);
    expect(end).not.toHaveBeenCalled();
  });

  it("drops a failed update if the last confirmed content is wanted again", async () => {
    const sync = new ActivitySync();
    sync.sync([run]);
    await Promise.resolve();
    show.mockRejectedValueOnce(failed);
    sync.sync([{ ...run, title: "Renamed" }]);
    await Promise.resolve();
    sync.sync([{ ...run }]);
    await vi.runAllTimersAsync();
    expect(show).toHaveBeenCalledTimes(2);
    end.mockRejectedValueOnce(failed);
    sync.sync([]);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(end).toHaveBeenCalledTimes(2);
  });

  it("does not end twice or retry a failed cleanup", async () => {
    const sync = new ActivitySync();
    end.mockRejectedValue(failed);
    sync.sync([run]);
    await Promise.resolve();
    sync.foreground();
    sync.stop();
    await vi.runAllTimersAsync();
    expect(end).toHaveBeenCalledOnce();
  });
});
