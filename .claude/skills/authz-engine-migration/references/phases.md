# Remaining migration work

M7–M10 and the leftover conversation, custom-role, admission, table, MCP,
memory, workspace, and related moves are on the engine.

Current remaining paths: `docs/plans/authz/REMAINING_DATA_PATHS.md`.

Do not claim every data access is engine-gated, and do not peel
`get_active_organization`, until those remaining paths are classified and gated.
See `docs/plans/authz/m6/carve_outs.yaml`.

Chat share stays owner-only in `ConversationShareService`. Standard share asks
the type’s edit Action.
