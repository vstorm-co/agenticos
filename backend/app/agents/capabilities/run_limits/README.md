# Run limits

Holds one agent's runs to limits the step limit alone cannot express. Contributes
no tools.

- **Answer at the limit.** When the run's step or tool-call limit leaves room for
  one more request, that request is made the last: tools are off and the model is
  asked to answer with what it has. The run completes, and is recorded as partial
  (`request_limit` or `tool_calls_limit`). Always on while the capability is.
- **Tell the model what is left.** On by default; `report_remaining` turns it
  off. The remaining steps go into the newest request only, so the prompt before
  it stays the same and cached. Steps only: never a sum of money.
- **Cap a tool.** `total_tool_calls` and `per_tool` (keyed by the tool's stable id,
  so a rename does not break it) refuse a call past the budget. The model is told
  and the run goes on. Off until set.

## Approvals

The budget is checked before the approval gate, so a call over budget is refused
without asking anybody. A call parked for approval keeps its slot, and once a
person approves it the call runs and is not counted again.

## Across an approval

The counts travel in the parked run's state, so a run continued after an approval
does not get its limits back.
