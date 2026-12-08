# Fixed by M5: other resource types (2)

Rules on non-shareable resources (membership, parked calls) that read a different
input than their neighbours. M5 moves them into named policies.

| Finding (issue) | Resource | One line |
|---|---|---|
| F-208 (#3890) | membership / groups | Group operations decide from the membership row, not the context |
| F-851 (#3891) | parked call (approvals) | Inbox count and approval queue disagree for the same caller |
