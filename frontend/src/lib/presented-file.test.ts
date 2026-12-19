import { afterEach, describe, expect, it, vi } from "vitest";

import * as appTasks from "./app-tasks-api";
import * as fileAccess from "./file-access";
import * as projects from "./projects-api";
import {
  asPresentedFile,
  listedEntry,
  parsePresentedFile,
  presentedFileAccess,
  presentedFileListing,
} from "./presented-file";
import * as workspaces from "./sandbox-workspaces-api";

/** A file shown as a card, read through where it is kept (#3686, #3712). */

afterEach(() => {
  vi.restoreAllMocks();
});

const task = {
  origin: { kind: "task", task_id: "t1" },
  path: "f1/summary.html",
  name: "",
  size: 3,
};

describe("reading a file reference", () => {
  it("takes each kind of place, naming the file by its path when no name came", () => {
    expect(asPresentedFile(task)).toEqual({
      origin: { kind: "task", task_id: "t1" },
      path: "f1/summary.html",
      name: "summary.html",
      size: 3,
    });
    expect(
      asPresentedFile({ origin: { kind: "agent", workspace_id: "w1" }, path: "/", name: "r" }),
    ).toEqual({ origin: { kind: "agent", workspace_id: "w1" }, path: "/", name: "r", size: null });
    expect(
      asPresentedFile({ origin: { kind: "project", project_id: "p1" }, path: "/" })?.name,
    ).toBe("/");
  });

  it.each([
    null,
    [],
    { origin: null, path: "a" },
    { origin: { kind: "task" }, path: "a" },
    { origin: { kind: "elsewhere", task_id: "t1" }, path: "a" },
    { origin: { kind: "task", task_id: "t1" }, path: "" },
    { origin: { kind: "task", task_id: "t1" }, path: 3 },
  ])("refuses anything else: %j", (value) => {
    expect(asPresentedFile(value)).toBeNull();
  });

  it("reads what present_file answered, and nothing from a sentence", () => {
    expect(parsePresentedFile(JSON.stringify({ presented_file: task }))?.name).toBe("summary.html");
    expect(parsePresentedFile("The file does not exist.")).toBeNull();
    expect(parsePresentedFile("[1]")).toBeNull();
  });
});

describe("a personal task's file", () => {
  const file = asPresentedFile(task)!;

  it("is listed and read through the task", async () => {
    const list = vi.spyOn(appTasks, "listAppTaskFiles").mockResolvedValue({} as never);
    const listing = presentedFileListing(file);
    expect(listing.queryKey).toEqual(["app-tasks", "t1", "files"]);
    await listing.queryFn();
    expect(list).toHaveBeenCalledWith("t1");

    const text = vi
      .spyOn(appTasks, "readAppTaskText")
      .mockResolvedValue({ content: "body", truncated: false });
    const bytes = vi.spyOn(appTasks, "readAppTaskBytes").mockResolvedValue(new Blob(["x"]));
    const access = presentedFileAccess(file, file.path);
    expect(access.textKey).toEqual(["app-tasks", "t1", "file", "f1/summary.html"]);
    expect(access.bytesKey).toEqual(["app-tasks", "t1", "bytes", "f1/summary.html"]);
    await access.readText();
    await access.readBytes?.();
    expect(text).toHaveBeenCalledWith("t1", "f1/summary.html");
    expect(bytes).toHaveBeenCalledWith("t1", "f1/summary.html");
  });

  it("previews HTML with a stylesheet the same run delivered beside it", async () => {
    vi.spyOn(appTasks, "readAppTaskText").mockImplementation(async (_task, path) =>
      path === "f1/summary.html"
        ? { content: '<link rel="stylesheet" href="style.css"><p>Quote</p>', truncated: false }
        : { content: "p { color: teal; background: url(logo.png) }", truncated: false },
    );
    const logo = vi
      .spyOn(appTasks, "readAppTaskBytes")
      .mockResolvedValue(new Blob(["png"], { type: "image/png" }));
    const preview = await presentedFileAccess(file, file.path).readPreview?.();
    expect(appTasks.readAppTaskText).toHaveBeenLastCalledWith("t1", "f1/style.css");
    expect(preview?.content).toMatch(/<style>[^<]*teal/);
    expect(logo).toHaveBeenCalledWith("t1", "f1/logo.png");
  });

  it("downloads under its own name", async () => {
    const blob = new Blob(["x"]);
    vi.spyOn(appTasks, "readAppTaskBytes").mockResolvedValue(blob);
    const save = vi.spyOn(fileAccess, "saveBlob").mockImplementation(() => undefined);
    await presentedFileAccess(file, file.path).download();
    expect(appTasks.readAppTaskBytes).toHaveBeenCalledWith("t1", "f1/summary.html", {
      download: true,
    });
    expect(save).toHaveBeenCalledWith(blob, "summary.html");
    await presentedFileAccess(file, "/").download();
    expect(save).toHaveBeenLastCalledWith(blob, "file");
  });
});

describe("a Project's or a workspace's file", () => {
  it("is listed as Files lists that place", async () => {
    const project = vi.spyOn(projects, "listProjectFiles").mockResolvedValue({} as never);
    const workspace = vi.spyOn(workspaces, "readWorkspaceFiles").mockResolvedValue({} as never);
    const inProject = asPresentedFile({
      origin: { kind: "project", project_id: "p1" },
      path: "a",
    })!;
    const inWorkspace = asPresentedFile({
      origin: { kind: "agent", workspace_id: "w1" },
      path: "a",
    })!;
    await presentedFileListing(inProject).queryFn();
    await presentedFileListing(inWorkspace).queryFn();
    expect(project).toHaveBeenCalledWith("p1");
    expect(workspace).toHaveBeenCalledWith("w1");
    expect(presentedFileAccess(inProject, "a").textKey).not.toEqual(
      presentedFileAccess(inWorkspace, "a").textKey,
    );
  });
});

describe("finding the file in its listing", () => {
  const entry = (path: string, is_dir = false) => ({ path, size: 1, is_dir, modified_at: null });

  it("prefers the exact path, then the same path however its root is spelled", () => {
    const items = [entry("reports", true), entry("/workspace/reports/q3.xlsx"), entry("q3.xlsx")];
    expect(listedEntry(items, "q3.xlsx", "agent")?.path).toBe("q3.xlsx");
    expect(listedEntry(items, "./workspace/reports/q3.xlsx", "agent")?.path).toBe(
      "/workspace/reports/q3.xlsx",
    );
    expect(
      listedEntry([entry("/workspace/reports/q3.xlsx")], "reports/q3.xlsx", "agent")?.path,
    ).toBe("/workspace/reports/q3.xlsx");
    expect(
      listedEntry([entry("reports/q3.xlsx")], "/workspace/reports/q3.xlsx", "agent")?.path,
    ).toBe("reports/q3.xlsx");
  });

  it("reads an agent's /workspace path as the sandbox does, before a folder named workspace", () => {
    const items = [entry("workspace/q3.xlsx"), entry("q3.xlsx")];

    expect(listedEntry(items, "/workspace/q3.xlsx", "agent")?.path).toBe("q3.xlsx");
    expect(listedEntry(items, "/workspace/workspace/q3.xlsx", "agent")?.path).toBe(
      "workspace/q3.xlsx",
    );
  });

  it("never takes a folder or a file that only shares the name", () => {
    expect(listedEntry([entry("reports", true)], "reports", "project")).toBeNull();
    expect(listedEntry([entry("other/q3.xlsx")], "reports/q3.xlsx", "project")).toBeNull();
    expect(listedEntry([entry("q3.xlsx")], "reports/q3.xlsx", "project")).toBeNull();
    expect(listedEntry([entry("other/q3.xlsx")], "q3.xlsx", "project")).toBeNull();
    expect(listedEntry([entry("workspace/q3.xlsx")], "q3.xlsx", "project")).toBeNull();
    expect(listedEntry([entry("other/q3.xlsx")], "q3.xlsx", "agent")).toBeNull();
    expect(listedEntry([entry("other/q3.xlsx")], "q3.xlsx", "task")).toBeNull();
  });
});
