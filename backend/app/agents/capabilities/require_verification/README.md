# Require verification

Sends an agent that edited code in its sandbox back to test it before the run may
end. Contributes no tools. Opt in per agent; publish requires the Sandbox
capability on a connection with shell commands allowed.

- **Edits.** A write or edit with the sandbox's file tools, or a shell command that
  changes files (`sed -i`, a formatter, a redirect), makes earlier test results
  stale. Edits made before an approval the run was parked on are seen after it.
- **Checks.** A test, lint, type-check or build command counts when its exit
  status is the command's own. When the run would end with an edit and no passing
  check since, it is sent back, up to `max_attempts` times.
- **Failures read as failures.** The sandbox reports a failed command in its first
  line. A last line, `[exit code: N]`, is added to a failed command's result, and
  to an `Error:` result (`unknown`): a timeout (124), a transport error and output
  cut short would otherwise read as a pass.
- **Unverified.** A run that ends without a passing check stays `COMPLETED` and is
  recorded as partial (`unverified`). The record is taken back if something later
  in the run verifies it.
- **At the last request** nothing is asked of the model any more: the run ends and
  is recorded as unverified instead of failing at the step limit.
- **Across an approval** the attempts already used are carried, not given back.

Not covered: edits an external coding harness makes on its own (`coding_agent`,
`external_acp`) are not seen by this capability.
