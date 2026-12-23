# code.python.sandbox

Runs full Python, with packages and the run's files, as a durable job on the
organization's Docker (`sandboxd`) or OpenSandbox connection. The script reads
the bound values as `args`, finds its input files in the folder named by `inputs`, writes files to
`outputs`, and sets `result` to its answer.

## Runtime

For OpenSandbox, leave **Runtime** empty to use the connection's default image,
or set it to an image name. The image needs `python3`, a POSIX shell and
standard tools such as `tail`, `nohup`, `find`, `wc`, `awk` and `stat`. The sandbox
user needs write access to `/workspace`. For Docker, **Runtime** selects a
sandboxd runtime and defaults to the connection's choice.

## Ports

| Port | Kind | Schema | What it carries |
|---|---|---|---|
| `in` | input | none | control flow; `args` and `files` are bound |
| `out` | output | `PythonSandboxOutput` | `result`, `stdout_tail`, `log_file`, `output_files` |

## Job lifecycle

The step stages the inputs and starts the script in the background. Dispatches
look up the session using the step's stable operation key. A retry can create
an OpenSandbox session only if the previous attempt recorded that it never
submitted a create request. If creation may have been submitted, retries look
up the original session and report `SANDBOX_UNREACHABLE` while it is missing.
OpenSandbox gets up to 120 seconds to
become ready. An atomic launch marker prevents relaunch if the worker loses
the response before the PID is recorded.

## Isolation and limits

Only `args`, the input files and the script are staged. No platform credential,
token or vault secret is ever placed in the sandbox. What the script can reach
beyond that is the runtime's own configuration on the host: use a runtime with
no network for untrusted work. CPU, memory, processes and `/tmp` are the
runtime's per-sandbox limits, and `timeout_seconds` bounds the job's whole wall
clock. Past it the session is purged and the step fails with
`PYTHON_SANDBOX_TIMEOUT`.

## Output

The full log is stored as `log_file` and only its tail travels inline. At most
20 output files and 100 MB are imported, and each gets the type its bytes show.
A result that is not a JSON value is `PYTHON_OUTPUT_NOT_JSON`, and an exception
in the script `PYTHON_ERROR`.
