# code.javascript.sandbox

Runs JavaScript on Node, with the run's files, as a durable job on the
organization's Docker (`sandboxd`) or OpenSandbox connection. The script is
the body of an async function. It reads bound values as `args` and finds its
input files in the folder named by `inputs`. It can write files to `outputs`
and use `await`. Its return value becomes the step's `result`.

## Runtime

For OpenSandbox, leave **Runtime** empty to use the connection's default image,
or set it to an image name. The image needs `node`, a POSIX shell and
standard tools such as `tail`, `nohup`, `find`, `wc`, `awk` and `stat`. The sandbox
user needs write access to `/workspace`. For Docker, **Runtime** selects a
sandboxd runtime and defaults to the connection's choice.

## Ports

| Port | Kind | Schema | What it carries |
|---|---|---|---|
| `in` | input | none | control flow; `args` and `files` are bound |
| `out` | output | `JavaScriptSandboxOutput` | `result`, `stdout_tail`, `log_file`, `output_files` |

## The same job as Python

The job protocol - stage, launch once, check on every later dispatch, measure
and collect - is `_sandbox_job.py`'s, shared with `code.python.sandbox`, so the
isolation, the limits and the retry guarantee are the same. What this step adds
is its runner: `run.js` wraps the script in an async function, reads its return
value back through `JSON.stringify`, and writes the answer and the `done` marker
however the script ended.

## Failures

A thrown error is `JAVASCRIPT_ERROR`. A result that is no JSON value - a
function, a `BigInt` - is `JAVASCRIPT_OUTPUT_NOT_JSON`; `undefined` answers
`null`. Past `timeout_seconds` it is `JAVASCRIPT_SANDBOX_TIMEOUT`, and over the
output bounds `JAVASCRIPT_OUTPUT_TOO_LARGE`. The host's own failures are
`SANDBOX_UNAVAILABLE`, `SANDBOX_START_FAILED` and `SANDBOX_UNREACHABLE`, as for
Python.
