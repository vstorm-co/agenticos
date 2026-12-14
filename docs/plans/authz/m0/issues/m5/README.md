# Fixed by M5: other resource types and domain policies

Rules on non-shareable resources and remaining domains that M5 moves into named
policies (`approval_policy`, `personal_policy`, `membership_policy`,
`api_key_policy`, `notification_content_policy`, `authz/policies`).

| Finding (issue) | Resource | One line | Status |
|---|---|---|---|
| F-208 (#3890) | membership / groups | Group operations decide from the membership row, not the context | fixed (`ctx.has` + app-admin ceiling) |
| F-851 (#3891) | parked call (approvals) | Inbox count and approval queue disagree for the same caller | fixed (approve/reject policy + inbox reach) |
| F-901 (#3882) | API keys | App admin issues scopes the key can never use | fixed (role-only grantable) |
| F-207 (#387x) | notifications | Security-event gate used role names | fixed (`org:settings` via `ctx.has`) |
| (policy) | membership | Invite / role / remove / leave / transfer | `membership_policy.py` |
| (policy) | app admin bypass | Scattered bypass vs engine rule | `authz/policies.app_admin_bypass` |
