# Stale project file check: what it costs per model request

With `PROJECT_STALE_FILE_NOTICES` on, a run checks the project files it read before every model request and
tells the model which ones another member changed. This eval measures how long that check takes on a stored
(`state`) project and on a sandboxd project, and how much memory it uses. The results and the default they led to
are in [Projects](../../docs/projects.md#when-a-shared-file-changes-during-a-run).

It calls no model provider. It times `RunProjectWorkspace.stale_shared_files()`, the call
`StaleProjectFiles.before_model_request` makes, so the numbers are the time the check adds to each model request.

## Run it

Use a disposable Docker host with uv installed. The sandbox service mounts
`/var/run/docker.sock` and can control the host's containers. Only use an image
you trust. Run the following command from the repository root.

```bash
./evals/stale_file_check/run.sh --out /tmp/stale-check.json
```

`results.txt` is the output of the run that [Projects](../../docs/projects.md#what-a-check-costs) reports.

`run.sh` does these steps:

1. It starts `pgvector/pgvector:pg16` and `ghcr.io/vstorm-co/sandboxd:0.3.0` on their own network.
2. It migrates the database with the backend's Alembic chain.
3. It runs `run.py` in the backend's environment.
4. When it exits, pass or fail, it removes both containers, the sandboxes the service started, the network and
   the workspace directory.

Each run gets a new workspace directory under `/tmp`, mounted at the same path in the service, and names its
containers after it. Two runs need different ports, and a run that cannot start removes only what it started.
Each service has a 60-second readiness deadline. If a service exits, the run stops.

The sandbox service gets a minimal `workbench` runtime (`python:3.12-slim`). File operations are served from the
service's workspace directory on the host and do not run in the runtime, so the runtime's packages do not change
the result.

| Variable | Default | What it sets |
|---|---|---|
| `PROBE_PREFIX` | `agenticos-stale-check` | The start of the container, network and workspace directory names |
| `PROBE_DB_PORT` | `55429` | The Postgres port on `127.0.0.1` |
| `PROBE_SANDBOXD_PORT` | `18429` | The sandbox service port on `127.0.0.1` |
| `PROBE_SANDBOXD_IMAGE` | `ghcr.io/vstorm-co/sandboxd:0.3.0` | The sandbox service image |

`run.py` takes these arguments:

- `--series` (default 5) and `--checks` (default 200): how many timed checks are made;
- `--warmup` (default 20): how many checks run before the timed ones;
- `--only <case> ...`: run only the named cases;
- `--out <file>`: write the results as JSON, again after each case. `run.sh` runs `run.py` from `backend/`,
  so give an absolute path.

## Method

Each case makes a new project and does these steps:

1. One run writes the files.
2. A second run reads them with the project file tool, so they are tracked the way a model's read tracks them.
3. In a `changed` case, the first run then writes one of them again.
4. The harness calls the check once and confirms that it reports the change only in a `changed` case.
5. It runs `--warmup` checks, then `--series` series of `--checks` checks. Each check is timed with
   `time.perf_counter_ns`.
6. It runs a series again if the 1-minute load average was above 6 at its start or end, or if the series' p95
   values differ by more than 25%. It repeats series at most 5 times per case, and the report says how many.
   A sandboxd run raises the load average itself, so on a laptop the load rule can repeat every series.

The report gives:

- p50, p95, p99 and the maximum over all checks;
- the lowest and highest p95 of the separate series, which shows how much the machine changed the result;
- the peak Python allocation during 20 checks (`tracemalloc`);
- the growth of the process's maximum RSS while it checks;
- the load average at the start and end of each series.

For a `state` project it also times `tracked_file_digests` alone, the database query a check makes. It
runs that query once more with `EXPLAIN (ANALYZE, BUFFERS)`. These are timed in a pass of their own after the
series, so the repository p95 can be at or above the check's p95.

The harness takes the pooled database engines, as the API process does. Without them, every check would open a
new database connection.

| Case | Project |
|---|---|
| `<backend>-{1,5,20}x4KiB` | 1, 5 or 20 tracked 4 KiB files, nothing changed |
| `<backend>-20x4KiB-changed` | The same 20 files, one changed by another run |
| `<backend>-20x50KiB` | 20 tracked 50 KiB files: 1000 KiB, just inside the 1 MiB a check reads |
| `state-1x4KiB-beside-50MiB` | One tracked 4 KiB file beside an untracked 50 MiB file |
| `state-1x4KiB-beside-2000x1KiB` | One tracked 4 KiB file beside 2000 untracked 1 KiB files |

`<backend>` is `service` (sandboxd) or `state`.

Run it on a quiet machine. The sandboxd numbers include real HTTP round trips to a local container, so the run
itself raises the load average. Other load on the machine shows in the spread between series.

The recorded run used an Apple M1 Pro laptop with the containers in Docker Desktop's virtual machine, so its
times are an upper estimate for that setup. Load above 6 or a spread over 25% repeats a series, at most 5 times;
after that the case is kept as measured. Its first case, `service-1x4KiB`, ran at load 6.3-22.2 and used all 5
repeats, so it is kept with a 39% spread and its time is high. The sandboxd case the default
rests on, `service-20x4KiB`, ran at load 2.2-4.1.
