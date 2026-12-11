# Fixed by M4: named policies for shareable resources (6)

Two code paths answer the same question about a shareable resource differently.
M4 moves both onto one named policy, so the disagreement disappears. Fix with the
M4 PR for that resource; F-924 is cheap enough to fix earlier if it bites.

| Finding (issue) | Resource | One line |
|---|---|---|
| F-203 (#3886) | sandbox workspace | Listing shows workspaces the read by id refuses (maintainer must pick the rule) |
| F-211 (#3887) | agent (org assistant) | Edit/publish offered, then refused |
| F-239 (#3888) | published page | Page and listing serve different versions |
| F-924 (#3889) | agent | Listing where an agent is published needs more than its docstring says |
| F-961 (#3943) | App task | A key reads and lists its issuer's personal tasks without a scope for them |
| F-971 (#3944) | connected account | A knowledge source keeps syncing from an account its creator lost access to |
