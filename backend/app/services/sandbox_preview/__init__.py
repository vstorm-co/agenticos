"""Live previews of web apps agents run in their sandboxes (#3184).

`service` decides access, `remote` speaks sandboxd's preview routes, `run_port`
is the run's side of `open_preview`, and `proxy` serves the preview hosts.
`docs/design/sandbox-dev-server-previews.md` has the design.
"""
