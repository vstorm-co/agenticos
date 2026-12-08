# Latent (4)

Not reachable today: the API-key route gate (R-234) or the audience rule refuses
first. Fix whenever convenient. Re-check each one before a change that marks one of
its routes PUBLIC or ASSISTANT, or lets key-started runs read organization claims;
that change makes it live.

| Finding (issue) | What keeps it latent | One line |
|---|---|---|
| F-201 (#3892) | R-234 (memory routes refuse keys) | Self-erase ignores key scopes |
| F-202 (#3893) | Audience rule (key runs have no audience person) | `_may_write_wide` ignores key scopes |
| F-205 (#3894) | R-234 (review routes refuse keys) | Two routine reviews accept different credentials |
| F-207 (#3895) | R-234 (notification routes refuse keys) | Notification gate reads role names, not permissions |
