import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ImportCsvDialog } from "./import-csv-dialog";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import type { ColumnDef, TableImport } from "@/types/tables";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { post: vi.fn(), get: vi.fn(), put: vi.fn() } };
});

const base = { nullable: true, default: null, options: [], archived: false };
const columns: ColumnDef[] = [
  { ...base, id: "name", label: "Name", type: "text" },
  { ...base, id: "seats", label: "Seats", type: "integer" },
];

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function renderDialog(onOpenChange = vi.fn()) {
  render(<ImportCsvDialog tableId="t1" columns={columns} open onOpenChange={onOpenChange} />, {
    wrapper,
  });
  return onOpenChange;
}

async function choose(content: string) {
  const input = screen.getByLabelText("Choose a CSV file");
  await act(async () => {
    fireEvent.change(input, { target: { files: [new File([content], "people.csv")] } });
  });
}

const sent = () =>
  vi
    .mocked(apiClient.post)
    .mock.calls.map(
      ([, body]) => (body as { records: { external_id: string | null; values: object }[] }).records,
    );

const MIB = 1024 * 1024;
const capacity = (imports: Partial<TableImport>[] = [], max_bytes = 5000 * MIB) => ({
  imports: imports.map(importRead),
  records: 10,
  record_limit: 100,
  max_bytes,
  part_bytes: 16 * MIB,
});
const importRead = (overrides: Partial<TableImport> = {}): TableImport => ({
  id: "i1",
  table_id: "t1",
  created_by: "me",
  file_name: "people.csv",
  size_bytes: 20 * MIB,
  received_bytes: 0,
  part_bytes: 16 * MIB,
  state: "uploading",
  stop_reason: null,
  offset: 0,
  rows: 0,
  created: 0,
  updated: 0,
  refused: 0,
  failures: [],
  created_at: "2026-12-12T00:00:00Z",
  finished_at: null,
  ...overrides,
});

/** A file the size of a large one, whose bytes are the few rows given. */
function large(content: string, lastModified = 1_700_000_000_000): File {
  const file = new File([content], "people.csv", { lastModified });
  Object.defineProperty(file, "size", { value: 20 * MIB });
  return file;
}

async function chooseFile(file: File) {
  const input = screen.getByLabelText("Choose a CSV file");
  await act(async () => {
    fireEvent.change(input, { target: { files: [file] } });
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(apiClient.get).mockResolvedValue(capacity());
  useAuthStore.setState({ user: { id: "me" } as never });
  localStorage.clear();
});

describe("ImportCsvDialog", () => {
  it("opens on a file already read and mapped, for a table just made from it", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ created: 2, failed: [] });
    const user = userEvent.setup();
    render(
      <ImportCsvDialog
        tableId="t1"
        columns={columns}
        open
        onOpenChange={vi.fn()}
        preset={{
          fileName: "people.csv",
          headers: ["Who", "Seats", "Notes"],
          rows: [
            ["Acme", "3", "x"],
            ["Globex", "4", "y"],
          ],
          mapping: ["name", "seats", null],
          file: new File([""], "people.csv"),
          delimiter: ",",
          whole: true,
        }}
      />,
      { wrapper },
    );

    expect(screen.getByText("2 rows in people.csv.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Where Who goes" })).toHaveTextContent("Name");
    expect(screen.getByRole("combobox", { name: "Where Notes goes" })).toHaveTextContent(
      "Don't import",
    );
    await user.click(screen.getByRole("button", { name: "Import 2 rows" }));

    expect(await screen.findByText("2 records added.")).toBeInTheDocument();
    expect(sent()).toEqual([
      [
        { external_id: null, values: { name: "Acme", seats: 3 } },
        { external_id: null, values: { name: "Globex", seats: 4 } },
      ],
    ]);
  });

  it("says so when a file holds no rows", async () => {
    renderDialog();

    await choose("Name,Seats\n,\n");

    expect(screen.getByText("That file has no rows under its header.")).toBeInTheDocument();
  });

  it("blocks duplicate column targets and imports after one is skipped", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ created: 1, failed: [] });
    renderDialog();
    await choose("Name,name\nFirst value,Last value\n");
    expect(screen.getByRole("alert")).toHaveTextContent("Map each table column only once");
    expect(screen.getByRole("combobox", { name: "Where name goes" })).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByRole("button", { name: "Import 1 row" })).toBeDisabled();
    expect(apiClient.post).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("combobox", { name: "Where name goes" }));
    await userEvent.click(screen.getByRole("option", { name: "Don't import" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Import 1 row" }));
    expect(await screen.findByText("1 record added.")).toBeVisible();
    expect(sent()).toEqual([[{ external_id: null, values: { name: "First value" } }]]);
  });

  it("also blocks duplicate external-id mappings", async () => {
    renderDialog();
    await choose("External ID,external_id,Name\none,two,Acme\n");
    expect(screen.getByRole("button", { name: "Import 1 row" })).toBeDisabled();
    expect(screen.getByRole("alert")).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("maps the file's columns by name, sends what reads and lists what does not", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      created: 1,
      failed: [{ index: 1, code: "ALREADY_EXISTS", message: "Taken", details: null }],
    });
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const user = userEvent.setup();
    renderDialog();

    await choose("Name,Seats,External ID,Notes\nAcme,3,a-1,x\nGlobex,lots,a-2,y\nInitech,,a-3,z\n");
    expect(screen.getByText("3 rows in people.csv.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Where Name goes" })).toHaveTextContent("Name");
    expect(screen.getByRole("combobox", { name: "Where External ID goes" })).toHaveTextContent(
      "External id",
    );
    expect(screen.getByRole("combobox", { name: "Where Notes goes" })).toHaveTextContent(
      "Don't import",
    );
    expect(screen.getByText("Acme · Globex · Initech")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Import 3 rows" }));

    expect(await screen.findByText("1 record added.")).toBeInTheDocument();
    expect(sent()).toEqual([
      [
        { external_id: "a-1", values: { name: "Acme", seats: 3 } },
        { external_id: "a-3", values: { name: "Initech" } },
      ],
    ]);
    expect(screen.getByText("2 rows were not imported:")).toBeInTheDocument();
    expect(screen.getByText("Seats: not a number")).toBeInTheDocument();
    expect(screen.getByText("Taken")).toBeInTheDocument();
    expect(screen.getByText("Line 3:")).toBeInTheDocument();
    expect(screen.getByText("Line 4:")).toBeInTheDocument();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["tables", "t1", "records"] });
  });

  it("updates the records a file names by external id when asked, and says how many", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ created: 1, updated: 2, failed: [] });
    const user = userEvent.setup();
    renderDialog();

    await choose("Name,External ID\nAcme,a-1\nGlobex,a-2\nInitech,a-3\n");
    await user.click(screen.getByRole("checkbox", { name: /Update records already here/ }));
    await user.click(screen.getByRole("button", { name: "Import 3 rows" }));

    expect(await screen.findByText("1 record added.")).toBeInTheDocument();
    expect(screen.getByText("2 records updated.")).toBeInTheDocument();
    expect(vi.mocked(apiClient.post).mock.calls[0]?.[1]).toMatchObject({ update_existing: true });
  });

  it("offers no update of existing records without an external id to find them by", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ created: 1, failed: [] });
    const user = userEvent.setup();
    renderDialog();

    await choose("Name\nAcme\n");
    expect(screen.queryByRole("checkbox", { name: /Update records already here/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Import 1 row" }));

    expect(await screen.findByText("1 record added.")).toBeInTheDocument();
    expect(screen.queryByText(/updated/)).toBeNull();
    expect(vi.mocked(apiClient.post).mock.calls[0]?.[1]).toMatchObject({ update_existing: false });
  });

  it("sends a long file in batches, and lists every row not sent once a batch is refused", async () => {
    let release!: () => void;
    vi.mocked(apiClient.post)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            release = () => resolve({ created: 200, failed: [] });
          }),
      )
      .mockRejectedValueOnce(new ApiError(429, "Too many table writes"));
    const onOpenChange = vi.fn();
    const user = userEvent.setup();
    renderDialog(onOpenChange);
    const rows = Array.from({ length: 250 }, (_, i) => `Row ${i},${i}`).join("\n");

    await choose(`Name,Seats\n${rows}\n`);
    await user.click(screen.getByRole("button", { name: "Import 250 rows" }));
    expect(await screen.findByText("0 of 250 sent")).toBeInTheDocument();
    // An import in progress cannot be closed out from under itself.
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(onOpenChange).not.toHaveBeenCalled();
    await act(async () => release());

    expect(await screen.findByText("200 records added.")).toBeInTheDocument();
    expect(sent().map((batch) => batch.length)).toEqual([200, 50]);
    expect(screen.getByText("50 rows were not imported:")).toBeInTheDocument();
    expect(screen.getAllByText("Too many table writes")).toHaveLength(50);
    expect(screen.queryByText(/more\./)).not.toBeInTheDocument();
  });

  it("sends the time the import began with every batch after the first", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      created: 200,
      failed: [],
      as_of: "2026-11-12T09:00:00Z",
    });
    const user = userEvent.setup();
    renderDialog();
    const rows = Array.from({ length: 250 }, (_, i) => `Row ${i},r-${i}`).join("\n");

    await choose(`Name,External ID\n${rows}\n`);
    await user.click(screen.getByRole("checkbox", { name: /Update records already here/ }));
    await user.click(screen.getByRole("button", { name: "Import 250 rows" }));

    expect(await screen.findByText("400 records added.")).toBeInTheDocument();
    const bodies = vi.mocked(apiClient.post).mock.calls.map(([, body]) => body as object);
    expect(bodies[0]).not.toHaveProperty("as_of");
    expect(bodies[1]).toMatchObject({ as_of: "2026-11-12T09:00:00Z" });
  });

  it("lists a row repeating an external id the file already named, and sends it nowhere", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ created: 1, failed: [], as_of: "x" });
    const user = userEvent.setup();
    renderDialog();

    await choose("Name,External ID\nAcme,a-1\nAcme Ltd,a-1\nAnon,\n");
    await user.click(screen.getByRole("button", { name: "Import 3 rows" }));

    expect(await screen.findByText("Repeats the external id on line 2")).toBeInTheDocument();
    expect(sent()).toEqual([
      [
        { external_id: "a-1", values: { name: "Acme" } },
        { external_id: null, values: { name: "Anon" } },
      ],
    ]);
  });

  it("offers no import while every column is skipped, and goes back to choose again", async () => {
    const user = userEvent.setup();
    renderDialog();

    await choose("Other\nx\n");
    expect(screen.getByRole("button", { name: "Import 1 row" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Choose a CSV file")).toBeInTheDocument();
  });

  it("changes where a column goes, and lists at most fifty failures", async () => {
    const user = userEvent.setup();
    const onOpenChange = renderDialog();
    const rows = Array.from({ length: 60 }, (_, i) => `n${i}`).join("\n");

    await choose(`Count\n${rows}\n`);
    await user.click(screen.getByRole("combobox", { name: "Where Count goes" }));
    await user.click(screen.getByRole("option", { name: "Seats" }));
    await user.click(screen.getByRole("button", { name: "Import 60 rows" }));

    expect(await screen.findByText("No records were added.")).toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(screen.getAllByText("Seats: not a number")).toHaveLength(50);
    expect(screen.getByText("And 10 more.")).toBeInTheDocument();

    await user.click(screen.getAllByRole("button", { name: "Close" })[0] as HTMLElement);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("names a column without a header", async () => {
    renderDialog();
    await choose(",Name\nx,Acme\n");
    expect(screen.getByText("Unnamed column")).toBeInTheDocument();
  });

  it("ignores a file input left empty", () => {
    renderDialog();
    fireEvent.change(screen.getByLabelText("Choose a CSV file"), { target: { files: [] } });
    expect(screen.getByLabelText("Choose a CSV file")).toBeInTheDocument();
  });

  describe("a large file", () => {
    it("is sent in parts to be imported on the server, with the room the table has left", async () => {
      vi.mocked(apiClient.post).mockResolvedValue(importRead());
      vi.mocked(apiClient.put)
        .mockResolvedValueOnce(importRead({ received_bytes: 16 * MIB }))
        .mockResolvedValueOnce(importRead({ received_bytes: 20 * MIB, state: "running" }));
      const user = userEvent.setup();
      renderDialog();
      await screen.findByLabelText("Choose a CSV file");
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name,Seats,Notes\nAcme,3,x\nGlobex,4,y\nCut sho"));

      expect(screen.getByText(/people\.csv is 20\.0 MB/)).toBeInTheDocument();
      expect(screen.getByText(/can take 90 more records of 100/)).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Upload and import" }));

      await screen.findByText(/import starts in a moment|rows read/);
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/imports", {
        file_name: "people.csv",
        size_bytes: 20 * MIB,
        delimiter: ",",
        mapping: ["name", "seats", null],
        update_existing: false,
        time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      });
      expect(vi.mocked(apiClient.put).mock.calls.map(([url]) => url)).toEqual([
        "/tables/t1/imports/i1/parts/0",
        "/tables/t1/imports/i1/parts/1",
      ]);
    });

    it("picks up an upload of the same file the member left unfinished", async () => {
      localStorage.setItem(
        "table-import:i1",
        `people.csv\u0000${20 * MIB}\u0000${1_700_000_000_000}`,
      );
      vi.mocked(apiClient.get).mockResolvedValue(
        capacity([{ received_bytes: 16 * MIB }, { id: "other", created_by: "someone" }]),
      );
      vi.mocked(apiClient.put).mockResolvedValue(
        importRead({ received_bytes: 20 * MIB, state: "running" }),
      );
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name,Seats\nAcme,3\n\n"));

      await waitFor(() => expect(apiClient.put).toHaveBeenCalledTimes(1));
      expect(vi.mocked(apiClient.put).mock.calls[0]?.[0]).toBe("/tables/t1/imports/i1/parts/1");
      expect(apiClient.post).not.toHaveBeenCalled();
    });

    it("starts again, stopping the old upload, for a file it cannot tell is the same", async () => {
      // Codex on #3959: an edited file of the same name and length went on from
      // the old one's parts, joining two versions of the file.
      localStorage.setItem(
        "table-import:i1",
        `people.csv\u0000${20 * MIB}\u0000${1_700_000_000_000}`,
      );
      vi.mocked(apiClient.get).mockResolvedValue(capacity([{ received_bytes: 16 * MIB }]));
      vi.mocked(apiClient.post).mockResolvedValue(importRead({ state: "stopped" }));
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name,Seats\nAcme,3\n\n", 1_700_000_999_000));

      await screen.findByRole("button", { name: "Upload and import" });
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/imports/i1/stop");
      expect(apiClient.put).not.toHaveBeenCalled();
      expect(localStorage.getItem("table-import:i1")).toBeNull();
    });

    it("starts again when the browser will not say which file the upload came from", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(capacity([{ received_bytes: 16 * MIB }]));
      vi.mocked(apiClient.post).mockResolvedValue(importRead({ state: "stopped" }));
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      const read = vi.spyOn(localStorage, "getItem").mockImplementation(() => {
        throw new DOMException("Storage is disabled", "SecurityError");
      });
      try {
        await chooseFile(large("Name,Seats\nAcme,3\n\n"));
        await screen.findByRole("button", { name: "Upload and import" });
      } finally {
        read.mockRestore();
      }

      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/imports/i1/stop");
      expect(apiClient.put).not.toHaveBeenCalled();
    });

    it("keeps the old upload and says why when it cannot be stopped", async () => {
      localStorage.setItem(
        "table-import:i1",
        `people.csv\u0000${20 * MIB}\u0000${1_700_000_000_000}`,
      );
      vi.mocked(apiClient.get).mockResolvedValue(capacity([{ received_bytes: 16 * MIB }]));
      vi.mocked(apiClient.post).mockRejectedValue(new ApiError(409, "The import already finished"));
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name,Seats\nAcme,3\n\n", 1_700_000_999_000));

      expect(await screen.findByText("The import already finished")).toBeInTheDocument();
      expect(apiClient.put).not.toHaveBeenCalled();
      expect(localStorage.getItem("table-import:i1")).not.toBeNull();
    });

    it("sends a part again after a dropped connection, but takes a refusal as final", async () => {
      vi.mocked(apiClient.post).mockResolvedValue(
        importRead({ size_bytes: 10, part_bytes: 16 * MIB }),
      );
      vi.mocked(apiClient.put)
        .mockRejectedValueOnce(new TypeError("Failed to fetch"))
        .mockRejectedValueOnce(new ApiError(409, "The import is no longer taking parts"));
      const user = userEvent.setup();
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name,Seats\nAcme,3\n\n"));
      await user.click(screen.getByRole("button", { name: "Upload and import" }));

      expect(
        await screen.findByText("The import is no longer taking parts", {}, { timeout: 3000 }),
      ).toBeInTheDocument();
      expect(apiClient.put).toHaveBeenCalledTimes(2);
    });

    it("matches rows by their external id and updates the records already there", async () => {
      vi.mocked(apiClient.post).mockResolvedValue(importRead());
      vi.mocked(apiClient.put).mockResolvedValue(
        importRead({ received_bytes: 20 * MIB, state: "running" }),
      );
      const user = userEvent.setup();
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("External ID,Name\nx-1,Acme\n\n"));
      await user.click(screen.getByRole("checkbox", { name: /Update records already here/ }));
      await user.click(screen.getByRole("button", { name: "Upload and import" }));

      await waitFor(() =>
        expect(apiClient.post).toHaveBeenCalledWith(
          "/tables/t1/imports",
          expect.objectContaining({ mapping: ["external_id", "name"], update_existing: true }),
        ),
      );
    });

    it("is refused before anything is sent when larger than an import takes", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(capacity([], 10 * MIB));
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name\nAcme\n\n"));

      expect(screen.getByText(/larger than an import takes \(10\.0 MB\)/)).toBeInTheDocument();
    });

    it("says so when the table's imports cannot be read", async () => {
      vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "Imports unavailable"));
      renderDialog();
      await chooseFile(large("Name\nAcme\n\n"));

      expect(await screen.findByText("Imports unavailable")).toBeInTheDocument();
    });

    it("says why starting the import was refused", async () => {
      vi.mocked(apiClient.post).mockRejectedValue(
        new ApiError(409, "The table is already importing a file"),
      );
      const user = userEvent.setup();
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name\nAcme\n\n"));
      await user.click(screen.getByRole("button", { name: "Upload and import" }));

      expect(await screen.findByText("The table is already importing a file")).toBeInTheDocument();
    });

    it("shows what the import did once the server has finished it", async () => {
      vi.mocked(apiClient.post).mockResolvedValue(importRead());
      vi.mocked(apiClient.put).mockResolvedValue(
        importRead({ received_bytes: 20 * MIB, state: "running" }),
      );
      vi.mocked(apiClient.get)
        .mockResolvedValueOnce(capacity())
        .mockResolvedValue(
          capacity([{ state: "done", created: 2, finished_at: "2026-12-12T01:00:00Z" }]),
        );
      const user = userEvent.setup();
      renderDialog();
      await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
      await chooseFile(large("Name\nAcme\n\n"));
      await user.click(screen.getByRole("button", { name: "Upload and import" }));

      expect(await screen.findByText("2 records added.")).toBeInTheDocument();
    });
  });
});
