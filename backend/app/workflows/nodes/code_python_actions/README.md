# Python with actions

A script reads `args`, calls workflow actions, and hands its last expression
to the next step as `result`. The workflow makes eligible native actions,
configured canvas steps, and discovered
MCP tools available as `workflow__action`, `step__name`, and
`mcp__connection__tool`. Publishing records the names in the version. A direct
MCP call takes the tool's own keyword arguments.

Catalog functions accept action settings and inputs as keyword arguments.
The dispatcher validates both and checks resources under the current run
principal and, for published versions, the publisher. The call's checkpoint
and retry identity include the supplied settings.

A manually bound alias is a regular
function with keyword arguments matching the action's input fields; its return
value is the action's JSON output. Ordinary data fields that the action marks bindable may also be
passed by name. The versioned binding fixes the connection and credentials;
keyword arguments cannot replace those settings.

The interpreter has no mounts, network client or platform credentials. At each
call it yields to the workflow engine, which owns the action, its approvals,
its retry policy and its budget. A checkpoint is private interpreter state,
not the step output. If the interpreter worker exits, the configured retry
policy can repeat the segment without repeating a completed action. An
unreadable checkpoint fails rather than restarting the script from source. Calls are sequential, at most 100 per script. Triggers and
workflow outputs stay on the graph.

Checkpoints store up to 512 KiB before base64 encoding. The interpreter compresses
larger states up to 4 MiB and checks the restored size and digest before resuming.
In pagination loops, keep only the fields you need. Release the previous page
and loop variables before requesting the next one.
