# The deployment itself

Most of this product is about agents. This page is about the thing they run
inside.

**One installation, with a name, a mark, a rule about who may join it, and a switch
that closes it.** All of it lives in a single database row and is edited from
`/admin/settings` by whoever holds `is_app_admin` — no redeploy, no environment
variable, no rebuild.

!!! info "Why that authority, and not a permission"

    A permission is scoped to an organization. This row is not in one.

    It is the same authority that already administers users and tenants across the
    installation.

The console groups these settings into Identity, Access & accounts, File limits, Announcements & maintenance, Services & costs, and Updates & diagnostics. Each section has a shareable `?section=` URL. Following another section link preserves unsaved edits. While anything is unsaved, one save bar at the foot of the settings column offers **Save**, which applies the edited fields across sections, and **Discard**, which restores their saved values. Image uploads and mobile push credentials retain their own immediate save actions; announcements and maintenance are separate cards.

The Services & costs section also holds manual currency rates and the default organization currency preference. Rates are currency units per USD; USD must remain exactly 1. Clearing the currency override restores `DEFAULT_ORG_CURRENCY` and `CURRENCY_RATES`. These settings do not reinterpret stored prices or existing USD limits.

Reporting costs, estimates and limit forms share a frozen organization quote. Changing manual pricing rates affects future price conversions, not that quote. An explicit organization currency or deployment-default change snapshots a new reporting quote without rewriting USD receipts or limits. Original limit declarations remain available; see [limit currency](governance.md#limit-currency).

## Identity

| Field | Where it shows |
|---|---|
| Name | The sidebar, the sign-in header, the browser tab, the OpenGraph card, and every email this deployment sends |
| Tagline | Beside the name in the tab title and on a shared link |
| Description | The page description and link previews |
| Logo | Wherever the name appears — the brand link, the sign-in header, the legal pages |
| Favicon | The browser tab |
| Footer text | Under the sign-in form |
| Terms URL, Privacy URL | Every link that otherwise offers the built-in `/legal/*` pages |

!!! note "A null column means *the built-in*, not *empty*"

    An operator who clears a field is asking for the default back, not for a
    sign-in header with no name on it. The API answers *overrides* and each
    renderer resolves a null against its own built-in.

An operator who has never opened the page has no row at all. The console resolves
a null against `APP_NAME` and `SITE` in `frontend/src/lib/`; the backend resolves
it against `settings.PROJECT_NAME` for the mail it sends itself.

The name also reaches what the backend names after the product. Each keeps the
product's own name, `AgenticOS`, until one is set:

| Where | When a rename reaches it |
|---|---|
| The starter agent each new organization gets, and its entry in the template catalog. Its handle stays `@agenticos` | Organizations created afterwards. An agent already installed keeps its name; rename it in the Builder |
| A channel's approval prompt for a platform tool ("create routine in …") | The next prompt |
| A question the platform's own tools ask through a coding runtime | The next question |
| The platform's MCP server, as Claude or Cursor lists it | The next restart of the API and the worker |
| `{{platform_name}}` in an agent's instructions, and the web console as `{{channel}}` names it | The next run |

Two constants for one product name can drift, so
`backend/tests/test_deployment_settings.py` pins them equal. It reads the
frontend's `constants.ts` and compares it to `Settings.PROJECT_NAME`'s class
default — the same bargain `TestFrontendToolCatalog` takes with the tool catalog.

### The two images

Uploaded through `POST /api/v1/admin/settings/{logo,favicon}` and stored the way
every other image in this platform is: the bytes go to the configured file
storage and the key goes to a column. **The key is never taken from a request
body** — a caller who could name it could point this deployment's public logo at
whatever the storage backend holds — and the stored filename is minted from the
validated content type rather than from the upload's own name, because these files
are served from the origin the app's own pages run on and `logo.html` there is a
script.

JPEG, PNG, WebP and GIF, up to 2MB, which is the one definition of "an image this
platform accepts".

!!! danger "SVG is deliberately absent"

    It is a document that may carry script, and these files are served from the
    origin the app's own pages run on. ICO buys nothing a PNG favicon does not.

The branding response carries a **version**, not a URL. The address is constant
(`GET /api/v1/branding/{logo,favicon}`) and the bytes are served `immutable` for a
year, so what a client needs from the row is whether an image exists and when it
last changed; the `?v=` built from that is the only reason a replacement ever
appears. A URL would also be one every client had to rewrite, since in any real
deployment the API is not on the same origin as the pages.

## A deployment inside a compliant environment

`deploy/profiles/hipaa/` is an opinionated configuration for running this where
HIPAA's technical safeguards apply - a compose overlay that refuses to start
without the settings it cannot default, and an annotated env file - plus
`agenticos cmd doctor --profile hipaa`, which checks a running deployment against
it and exits non-zero on any unmet control.

It is evidence, not a certification, and it answers §164.312 only: the
administrative and physical safeguards are the operator's. See
[The HIPAA profile](security.md#the-hipaa-profile-and-what-it-does-not-claim)
for the sheet and for the line about who the business associate is.

## Security headers

Every console page carries a Content-Security-Policy and the usual hardening
headers, defined in `frontend/src/lib/csp.ts` and
`frontend/src/lib/security-headers.ts`, both asserted by tests. The policy is
`default-src 'self'` with a `connect-src` naming exactly this origin,
`PUBLIC_API_URL` and `PUBLIC_WS_URL`, `img-src` allowing `data:` for the brand
glyphs and avatars, `frame-src` allowing `'self'` and `blob:` for document
previews plus the artifact content route
(`{ARTIFACT_ORIGIN or PUBLIC_API_URL}/api/v1/artifact-content/`), `object-src
'none'`, `base-uri 'self'` and `frame-ancestors 'none'`. The content route is
named by its path, not its origin, so a frame can load a published page and
nothing else the API serves; see
[How the page is isolated](artifacts.md#how-the-page-is-isolated).

`script-src` carries no `'unsafe-inline'`. The middleware mints a per-request
nonce, writes `'nonce-…' 'strict-dynamic'` into the directive, and Next stamps
that nonce onto its own inline scripts — so a script injected into the page has
no nonce and does not run. `'unsafe-eval'` remains, because Next's development
runtime needs it.

The policy is stamped per request by the frontend's middleware, because the two
public URLs are read from the server's environment at runtime and a header set
at build could only name `localhost`. The other headers are constants and are
set by Next's configuration. Change the public URLs and the policy follows on
the next request; nothing is rebuilt.

Alongside it sit `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: strict-origin-when-cross-origin`, and a `Permissions-Policy`
that denies camera and geolocation and allows the microphone only on this
origin, for the chat's speech-to-text.

!!! warning "A reverse proxy must not add its own copies of these"

    Nginx, Traefik or an ALB in front of the app passes these through unchanged
    rather than setting its own. Two `Content-Security-Policy` headers on one
    response are combined by the browser into their intersection, so a proxy that
    adds a second — even a laxer one — only tightens the policy into something
    that blocks a pane nobody meant to block; and a second `X-Frame-Options` lets
    the browser pick either value. The bundled `nginx/nginx.conf` sets only
    `Strict-Transport-Security`, which belongs to whatever terminates TLS; an
    existing proxy configuration that adds the others should drop them.

## Provider-only sign-in

In **Admin → Deployment → Access & accounts**, turn
**Allow local sign-in** off after configuring an identity provider. This disables
password login, local registration, password reset and email sign-in links at
both the page and API. Existing sessions remain valid; directory passwords are
verified by LDAP and remain a separate provider method. SSO account creation
still obeys the deployment's sign-up and invitation policy.

The public branding response names only configured providers. The console filters
those names through `OAUTH_PROVIDERS`; its default allows `google,oidc,ldap,kerberos`.
An unconfigured Google button is never shown. If you set an explicit display
filter, include the provider you intend to use before disabling local sign-in.
The console refuses to disable its last visible method; the API requires at least
one configured provider.

**Operator recovery:** set `AUTH_PASSWORD_SIGN_IN_FORCE_ENABLED=true` in the API
environment and restart every API replica. Local sign-in works again, while the
saved policy stays unchanged and the administration page shows the override.
Use an existing local administrator credential, or the console's normal password
reset flow after enabling the override. Repair the provider, remove the override and restart the
replicas. The flag grants no account, role or session on its own.

## Two-step verification for local accounts { #local-two-step-verification }

Go to **Personal settings → Account & security → Two-step verification** and enter your current password. Scan the QR code with an authenticator or enter the setup key manually. Enter the first six-digit code and save the ten recovery codes somewhere safe. Each recovery code works once.

Use **Download .txt** to save them as a plain-text file, or **Copy all codes** to put them on your clipboard. Both actions happen locally in your browser without another API request. Keep the file or copied codes somewhere safe before choosing **Done**; they cannot be displayed again.

Password and email-link sign-ins both require the second step after enrollment. To disable it, provide your current password and an authenticator or recovery code. Changing or resetting your password preserves the authenticator. Enabling or disabling it signs out your other devices and invalidates pairing codes already issued.

Each account has separate durable budgets of 100 failed authenticator attempts and 100 failed recovery-code attempts. Reaching a budget locks that method before another code is checked. A fresh sign-in link, a new time window, another IP address or replacing the authenticator does not reset it. A successful verification with the other unlocked method resets both budgets. Incorrect passwords do not spend second-factor attempts.

If both methods are locked, a deployment operator must verify the owner through an appropriate recovery process, then run `uv run agenticos cmd mfa-unlock --user ACCOUNT_UUID --reason "Owner identity verified"` from the backend directory. The recovery reason must not contain credentials. The command records the recovery in the audit trail and resets counters only; it does not remove the authenticator, replace recovery codes or relax an MFA policy.

An account with a local authenticator can also sign in through generic OIDC when the deployment checks an accepted MFA authentication context. Other provider sign-ins direct that account to local sign-in. Keep a recovery code so you can sign in if you lose the authenticator.

Deployment administrators can require two-step verification in **Admin → Deployment → Access & accounts**. Organization owners and administrators can require it in **Organization → Security**. Sign in with a verified second factor before changing either policy. The deployment policy applies everywhere. An organization policy restricts that organization only.

Personal-session administration and sharing use the organization that owns the resource, even when another organization is selected. Declining your own invitation remains available under an organization-only MFA policy; a deployment-wide MFA requirement still applies. A self-export containing any protected organization content requires a verified session and is refused as a whole without it. An export containing only account metadata, bare memberships or content from organizations without the requirement remains available.

An existing session without verified MFA can still reach authenticator setup. Access resumes after enrolling an authenticator or signing in with verified MFA. With OIDC, AgenticOS uses the accepted context in the ID token. Existing API keys and service identities keep their existing authorization. Intentionally anonymous public links remain public.

The deployment user list and the organization member list for administrators show whether a local authenticator is enabled and whether OIDC MFA has previously been verified. The OIDC badge records the latest verification. Access checks use the current session.

The administrator's setup conversation and a member's start do not ask for an authenticator; the dashboard's **Finish setup** list offers **Require two-step verification** instead. The deployment and organization setup stages keep their policy steps: installation administrators can set the installation policy in the access step, and organization administrators the organization policy in the workspace settings step. Each administrator can enroll their authenticator there before applying the policy.

## Who may register

`signup_mode`, applied in `app/services/signup_policy.py` — the one place, and it
gates **every** path that mints an account: the registration form, and a sign-in
through an identity provider. Nothing about an OAuth or OIDC callback looks like
a registration, and a deployment with single sign-on and a closed sign-up form
would not be closed at all if that branch were ungated, so
`get_or_create_oauth_user` asks the same policy before it creates the account.
A refused SSO sign-in lands back on the sign-in page carrying the policy's own
sentence, which is the same one the registration form shows.

| Mode | Effect |
|---|---|
| `open` | Anybody may register. The default, and what every deployment before this feature was. |
| `invite_only` | Only an address some organization has actually invited. |
| `closed` | Nobody registers, by any route — an invitation does not override it. |

The application administrator's setup conversation changes `open` to `invite_only`
when its last turn opens while the deployment stage is still unfinished, so a
deployment set up that way does not take strangers by default. **Decide who can
join** in the dashboard's **Finish setup** list leads to **Admin → Deployment →
Access & accounts**, where the mode is changed back. A deployment whose
administrator finished the deployment stage before keeps its mode.

Under `closed`, the sign-up page tells somebody holding an invitation to sign in,
since only an account that already exists can accept, and the invite dialog warns
the administrator that somebody without an account cannot join until sign-up is
opened to invited people.

Across all three, a non-empty `allowed_email_domains` narrows who may register at
all. **An invitation overrides that list** — somebody holding `members:invite`
named the address on purpose, and a domain list is deployment policy for strangers
rather than a veto over a deliberate act. `closed` is overridden by nothing,
because "closed" that lets some registrations through is not closed.

A **directory group mapping counts as an invitation.** A first sign-in through
the directory (LDAP or Kerberos), or through OIDC with a groups claim, whose
groups match some organization's mapping is admitted by `invite_only` and by the
domain list: whoever wrote the mapping held `members:manage` and `roles:manage`
and decided everyone in that group belongs. `closed` still refuses it. See
[Directory group mappings](directory.md#directory-group-mappings).

Where the deployment [requires confirmed addresses](#confirmed-email-addresses),
registration retains the invitation ID, never its bearer token, until address
confirmation. Confirmation rechecks the invitation and current deployment rule;
acceptance still checks the current role, expiry, revocation and usage limit. The
ID grants no membership by itself. Existing registrations have no reconstructed
invitation context after upgrading.

**`closed` means closed, and there is no administrator-creates-an-account path.**
Deliberately: an account needs a password its owner chose, so adding somebody means
opening registration *to them* — which is what `invite_only` is for. A mode that
let an administrator mint accounts would be a third path minting one, and the two
that already exist are the whole reason `signup_policy` is a module rather than a
check inside `register`. So a deployment that has to admit one more person switches
to `invite_only` and invites them.

Three more things about this that are easy to get wrong, and were:

**The first user is always admitted.** A fresh installation has no accounts.
The first committed account becomes the deployment administrator (`is_app_admin`),
whether created with a password or OAuth. A transaction lock gives this exception
to only one concurrent signup. A later signup must satisfy the configured policy;
if the first signup rolls back, another can claim bootstrap authority.

**`invite_only` exists because closing registration would otherwise break
invitations.** `InvitationService.accept` requires an existing signed-in user, so
an invited person has to register first. The policy asks
`invitation_repo.first_pending_admitting`, which is cross-tenant by construction —
registration happens before an organization is chosen. What keeps that safe is
where the answer goes: the policy turns it into a boolean refusal, so a stranger
probing the sign-up form learns that somebody invited the address and never which
organization did.

**How an invitation is recognised depends on whether the registration carries its
token**, and the two answers cover different shapes:

| Arrives with | Recognised by | Which shapes it admits |
|---|---|---|
| A token (resolved from the staged invitation, never on the sign-up body) | `invitation_admission.admits` | Any live invitation that admits the address — including a link constraining **no** address, which is the shape nothing else can see |
| No token | `invitation_repo.first_pending_admitting` | An email invitation for that address, or a link scoped to its domain |

The token is the only proof available for a shareable link with neither an address
nor a domain on it. A query over the submitted address cannot recognise one, so
honouring it *without* proof of possession would turn a single open link anywhere in
the deployment into open registration for the whole internet. Holding the token is
that proof.

A token that names nothing live falls through to the address question rather than
refusing: a stale link in a bookmark should not turn a registration that would
otherwise be allowed into an error about something the person cannot fix.

**Registering with a token does not accept the invitation.** It admits the account
and nothing else; joining the organization is still `InvitationService.accept`, which
the console calls on its own as soon as the new account has a session. A token in an
unauthenticated sign-up body that also granted membership would be a membership grant
on a public route.

The console never carries the token across the sign-in round trip. An invitee with
no account opens `/invitations/<token>`; `AuthGuard` exchanges the token server-side
for an opaque handle it keeps in an `httpOnly` cookie the browser cannot read, then
sends them to `/login?returnTo=/invitations/pending?flow=…` — a landing with no
credential in it, so the token is not in the `returnTo`, in browser history, or in
session storage.

The sign-in page offers registration with the same staged return address.
Both forms show “Join *organization*” using the organization, role and invited
address from the preview. The registration form prefills the invited address.

If the exchange fails — the server unreachable, a rate limit — the
guard stays on the invitation link and offers to try again rather than leaving with
nothing staged, because the link is the only credential the invitee holds. A link
the server refuses — expired, withdrawn or already used — gets no retry, since none
could succeed: the page says the link can no longer be used, asks for a new one and
offers sign-in for somebody who has already joined.

A visitor who is already signed in has the link staged the same way and sees "Join
*organization*" with the role it grants. Nothing joins them until they confirm.

The `flow` is a random id the exchange mints per staging, and the cookie is named
for it. It is not a credential: without the cookie it names nothing. It is there
because one fixed cookie name is one slot — two invitation links opened side by side
while signed out overwrote each other, and both pending tabs then redeemed the second.
Each tab now redeems exactly the cookie its own flow names.

"Create an account" carries that credential-free landing on, and the register proxy
forwards the named flow's staged handle as a header, so the sign-up admission still
has the token it needs without the token ever being in a URL or the body.

After
sign-in or sign-up the pending page redeems the handle and accepts at once, without a
second confirmation, then opens setup in the organization joined — the same shape as the OAuth
code exchange, an opaque single-use expiring stand-in for a credential so the
credential never rides a URL.

The backend spends the handle only when the acceptance succeeds, and the console
clears the cookie then. On a refusal it clears it only where nothing the handle
names can be accepted from this browser any more: a dead invitation (400), a handle
the server no longer holds (404), or a membership the person already has (409). A
wrong account (403), a full organization (402), a rate limit (429), a server failure
or an unreachable backend leaves it, so another account can sign in, a seat can
free up, or a retry can finish the same flow.

A staged handle lives in Redis for 30 minutes, renewed each time it is read: the
preview, a registration's admission, a provider sign-in and the accept. The sign-in
and sign-up pages read it every ten minutes while they are open, so a slow
registration or a password reset does not lose it, and the cookie's 24-hour
lifetime bounds the renewals. A handle that has lapsed asks the invitee to open the
invitation link again.

Every refusal of an acceptance carries a `code`, because each has a different way
forward:

| Status | `code` | Way forward |
|---|---|---|
| 400 | `INVITATION_EXPIRED`, `INVITATION_REVOKED` (withdrawn or declined), `INVITATION_ALREADY_USED`, `INVITATION_USED_UP` | Ask whoever invited you for a new link |
| 409 | `INVITATION_ALREADY_MEMBER`, with `organization_id` and `organization_name` | Open that organization; also answered for a spent invitation reopened after joining |
| 403 | `INVITATION_WRONG_ACCOUNT`, with only a masked `invited_email` (`j***@acme.com`) or the link's `email_domain` | Sign out and continue as the invited account |
| 402 | none; `seats_limit` and `current` in the details | Wait for an administrator to free or add a seat |

The wrong account is a 403, not a 401: the session is valid, and a 401 reads to the
console as an expired session and signs the person out.

**Forgot password** keeps the page it was opened from, such as a pending
invitation, through the reset email and the reset form, and signing in afterwards
returns there. The invitation email states the role and when the invitation
expires.

**A link with a `max_uses` bounds accounts, not only joins.**

`used_count` counts acceptances, and acceptance needs a session — so a ceiling read
off it alone bounded nothing a registration did. One one-use link posted in a channel
admitted as many accounts as anybody cared to create, on the deployment that had just
closed sign-up.

So a use is **reserved** for the registering address first: `reserved_emails` on the
row, and `used_count + reserved_emails` is what "used up" means. The reservation is a
single conditional `UPDATE`, because two registrations racing on the last use would
both read the same count otherwise.

Accepting moves the address out of the list as it increments the count, which
conserves it — somebody who registered through a one-use link can still join.

A reservation nobody accepts stays spent (`max_uses` is how many people a link
admits, and an account created with it was admitted), and it dies with the
invitation.

**Signing in with a provider carries the invitation too, as its handle.** The
provider login starts same-origin, at `/api/oauth/<provider>/login`, so the staged
`httpOnly` handle can be attached to the cross-origin hop the browser then makes —
`/oauth/google/login?invitation_handle=…`, which the backend peeks into the token it
holds in the session across the round trip. The token is never in that URL. Without
this, `invite_only` refused the Google button for exactly the links that need a
token — one constraining neither an address nor a domain — while the password form
beside it accepted the same person.

**Signing in with a provider is a registration too.** `get_or_create_oauth_user`
is the second path that creates an account, and nothing about a Google callback
looks like a sign-up — so a deployment with `closed` and a Google button was wide
open until both were gated. Somebody who *already* has an account is not re-gated:
closing registration closes registration, and locking a member out of a deployment
they belong to is not what the setting says.

The sign-up form reads the policy from the public branding endpoint and says the
rule **before** anybody types. A form that accepts an address and then reports
"that email domain cannot register" is a form that lies; the visitor has no way to
know the rule exists and reads the refusal as the product being broken. That is
also why the allowed domains are published: they are not a secret, and the
deployment is on the company's own host.

## Confirmed email addresses

An account made with a password has an address that somebody typed. The address is
**confirmed** (`users.email_verified_at`) when whoever holds it shows it: a sign-in
link, a completed password reset, a completed address change, an account a provider
or the directory created, the operator vouching for the account `bootstrap` made, or
an administrator.

**By default, confirmation is not required.** An account works from its first
sign-in, and joins the default organization at once. Three things still wait for a
confirmed address, because none of them is the person using the deployment:

- **A provider or the directory does not attach itself to an unconfirmed password
  account.** Signing in with Google, OIDC or the directory under that address is
  refused, and a sign-in link is mailed to the address. Opening it confirms the
  address; the next provider sign-in links. Without this, somebody who registered
  another person's address with a password would share the account with them after
  their first provider sign-in.
- **An invitation link limited to a domain needs a confirmed address.** It is another
  organization's trust in the domain. An invitation by name does not need one.
- **The first confirmation ends what came before it,** unless it comes from a browser
  that already holds a session of the account signed in with its password. See
  [what an account set up before its address was confirmed](#what-an-account-set-up-before-its-address-was-confirmed).

**An administrator can require it:** *Require confirmed email addresses* in the
deployment settings (`email_confirmation_required`). With it on, an account whose address is
not confirmed cannot use the deployment:

- a password sign-in is refused with `403 EMAIL_CONFIRMATION_REQUIRED`, and a sign-in
  link is mailed to the address; opening it confirms the address and signs in;
- a refresh, an access token, a socket and an API key the account issued are refused
  the same way, so an account already signed in when the requirement is turned on
  stops at its next request;
- a registration mails the link at once, and the account joins the default
  organization when the address is confirmed.

The requirement governs how the account signs in and calls the API. What it set
up before the requirement was turned on - routines, triggers, watches, linked chat
accounts - goes on running as it. To stop those too, an administrator suspends the
account on *Administration → Users*, or the person confirms the address away from
its password, which pauses them (below).

Application administrators are never held to the requirement, so it cannot lock
the people who manage it out of the console. Before enabling the requirement,
keep local sign-in enabled and configure the deployment SMTP relay. The relay
must accept a test message to the acting administrator before the change is
saved. New confirmation links are sent by the background worker, so keep its
mail configuration in sync with the API. The setting is read only for an
unconfirmed account.

**An administrator can confirm one address by hand.** On *Administration → Users*,
an unconfirmed account carries a badge, and its drawer has *Mark address confirmed*
(`PUT /admin/users/{id}/email-confirmation`, `{"confirmed": true}`). That is the
administrator vouching for the address: nothing the account has ends, and it joins
the default organization if it was waiting for that. *Mark address unconfirmed* clears
it again, and the person's next sign-in link is a first confirmation, with everything
that does. Both are audited (`admin.user.email_confirmation`) and every administrator
is told.

### What an account set up before its address was confirmed

Until an address is confirmed, anybody could have registered it and set the
password. When the first confirmation comes from somebody who does not hold that
password, the deployment treats what came before as possibly somebody else's:

- the earlier password is cleared (the person sets a new one on the reset page),
  every session ends, and API keys, connected applications, linked chat accounts and
  event sources the account owns are revoked or stopped;
- everything that runs on its own as the account is **paused**: routines and
  schedules it created, workflow and table triggers that run as it, watches, and its
  own MCP connections;
- the address is told.

An account carried over from an earlier release with both a password and a
provider or directory identity starts unconfirmed, because a provider used to
attach itself to any password account with the same address. Its next provider or
directory sign-in is its first confirmation, with everything above, so its API
keys have to be issued again.

The pause covers the whole account, in every organization, including one the
person has since left. Nothing tells that organization's administrators; they see
the routine or trigger as paused on its own page and can turn it back on there.

Nothing is deleted. After signing in, the person finds *Set up before you confirmed
this address* in their account settings (`GET /users/me/pre-confirmation`). It lists
what was set up before the confirmation and what they can still reach:

| Listed | Can be |
|---|---|
| Routines and schedules | Turned back on, or deleted |
| Workflow and table triggers | Turned back on |
| Watches | Turned back on, or deleted |
| Their own MCP connections | Turned back on, or deleted |
| Agents | Deleted, or kept |
| Organizations they created, and organization MCP connections they added | Shown, so the person knows they exist |

Each action goes through the same service, with the same access check, as it does
on the item's own page. A routine still wants its sources reviewed before it runs
again, and a watch an agent to run it. Something in an organization the person has
left, or that they can no longer see, is not listed. *Done* closes the review;
anything still paused stays paused.

A confirmation from the browser holding the password, from an administrator or from
the operator holds nothing: it is the same person, or somebody vouching for them.

## Where a new account starts

Two settings beside the sign-up mode decide it, both under **New accounts** on
`/admin/settings`, and both apply to accounts created afterwards — an existing
personal organization stays (#2156).

| Setting | Default | Effect |
|---|---|---|
| `personal_organizations` | on | Each new account gets an organization of its own, with itself as Owner. |
| `default_organization_id` | none | Each new account joins this organization, as `default_organization_role`. |
| `default_organization_role` | `member` | Any role but `owner`; a setting that made every newcomer an owner would hand all of them the company's keys. |

A deployment open to independent people keeps the defaults. A deployment for one
company turns personal organizations off and names the company organization, so
a colleague starts where the company's agents and knowledge are, and nobody runs
agents under a budget, approval policy and audit trail of their own beside the
company's. A personal organization cannot be the default, and deleting the default
organization clears the setting.

**An invitation to the default organization wins.** An invitation names its own
role, and accepting one into an organization the person already belongs to is
refused — so a newcomer registering with an invitation to the default organization,
or with one pending for their address, does not join it at sign-up. They join when
they accept, with the invitation's role.

**Only the deployment's own rule joins somebody to it.** An account admitted by
the sign-up mode itself — an open deployment, an address at an allowed domain —
joins the default organization. One admitted only by another organization's
invitation or directory mapping does not: that organization's managers vouched for
the person to their own organization, and joining the default one would let them
add people to an organization they cannot manage.

**Where the deployment requires confirmed addresses, only once the address is
confirmed.** By default an account made with a password joins at registration. With
[the requirement](#confirmed-email-addresses) on, it joins when it opens the sign-in
link mailed to it at registration, or confirms its address another way: a later
sign-in link, a password reset, an address change or an administrator. The
deployment's rule is read again then, so an account the rule no longer admits does
not join. An account that waited and signs in after the requirement is turned off
joins then. An account created by a sign-in provider or the directory joins at once,
because the provider has already confirmed the address.

**The default organization is also where a session lands.** A request with a
session token and no `X-Organization-Id` acts in the default organization when the
person belongs to it, then in their personal one, then in their only one. A person
with a choice and no header gets a `400` naming the header instead of a guess —
see [the organization header](api.md#the-organization-header). The console selects
the same organization when nothing else is selected, and accepting an invitation
switches the console to the organization joined.

## Finding one tenant among all of them

`GET /admin/organizations` is the only surface that answers *what tenants exist*,
and it is app-admin only for the reason it is useful: it is cross-tenant by
construction. It answers a page of organizations with each one's member and agent
counts and its earliest owner — who to ask about it. Every owner field is null
together, for an organization whose last owner left, which is a state only the
deployment admin can fix and therefore one they have to be shown.

| Parameter | |
|---|---|
| `search` | Name, slug, or the owner's address. The term is text, not a pattern — `100%` finds the tenant called that rather than all of them |
| `sort_by` | `name`, `slug`, `members`, `agents`, `created_at`. Anything else is a 422 |
| `sort_dir` | `asc` / `desc`, defaulting to newest first |
| `kind` | `personal`, `team`, or `all`. Every account is given a personal organization at sign-up unless the deployment turned that off, so on most deployments they are most of the list |
| `skip`, `limit` | One server page, up to 100 |

**All of it happens in SQL, before `OFFSET`/`LIMIT`**, and `total` counts what was
narrowed to rather than the deployment. That is the difference between a sort and
the appearance of one: a page sorted after it arrives claims a whole-collection
order that fifty rows cannot deliver, which is why the admin's tenant list carried
no controls at all while the route answered none (#921). The order breaks ties on
the id, so paging a column where rows share a value lists each of them once.

A column outside the set is refused by name rather than matched against nothing,
for the two reasons `GET /runs` refuses one: an empty page reads as *this
deployment has no tenants*, and an `ORDER BY` assembled from a query string is an
injection surface.

## An app admin cannot lock the deployment out through the console

!!! warning "The self-inflicted lockout this prevents"

    On the single-admin install `make platform-bootstrap` produces, a stray click
    on your own row ended administration until somebody reached a terminal.
    Recovery is `agenticos cmd create-app-admin <email>` from a shell — the
    email is a required argument.

`is_active` is enforced on the next request and `is_app_admin` is what the admin
pages read, so an app admin acting on **their own** row from `/admin/users` could
sign themselves out, drop `/admin`, or delete the account.
`UserService.admin_update` and
`admin_delete` refuse the self-suspend and the self-delete, and the drawer does
not offer Suspend, Demote or Impersonate on your own row (Delete stays, visible
and refused, because "why can I not delete myself" has an answer worth showing).
The API refuses acting as yourself too — nobody acting as anybody is not an
impersonation.

The deployment cannot be left with no app admin through the API at all: the one
global privilege is granted only by CLI (`agenticos cmd create-app-admin`) and
there is no request that clears it, so the set of app admins shrinks only by
deletion — and deleting the *last* one is deleting yourself, which is refused.
Removing an admin genuinely leaving is another admin's action, which is also what
keeps the audit trail readable. Recovery, if it is ever needed, is still
`create-app-admin` from a shell on the deployment.

That argument is about the *set*, and for a while the code was about one row.

Two admins deleting each other were each not deleting themselves. They locked
different target rows, never contended, and both committed — zero app admins,
recoverable only by writing to the database (#1208).

So an admin deletion takes `SELECT ... FOR UPDATE` over the app-admin set, ordered by
id, before it decides. The second request waits, re-reads the set once the first has
committed, and is refused for emptying it.

Ordered, because two requests taking the same rows in different orders is a deadlock
rather than a queue. And taken on every admin deletion rather than only on an
admin's: deleting a user is an administrator's action, not a hot path, and a total
order is worth more than the contention it costs.

## Acting as another account

**Impersonate** on `/admin/users` starts acting as that person from your own
browser. Nothing is copied anywhere: the console swaps the session's access
cookie for one that names the target, every page renders as they would see it,
and a banner across the top says whose account this is and who is really acting,
with the one button that ends it.

An impersonation is a **session**, not a bare credential. The token names a row
in `sessions` with `impersonator_user_id` set, and the API refuses it the moment
that row is ended or has expired, or the administrator behind it is no longer an
active app admin — so it stops when you press **End impersonation**, when the
person signs out everywhere or changes their password, when the hour is
up, or when the administrator is suspended, demoted or deleted, whichever is
first. It cannot be refreshed: the window is the access token's own, and the hour
is the ceiling rather than a renewable lease.

!!! note "An open chat conversation ends with it"

    A chat conversation runs over a WebSocket that authenticates once, at the
    handshake. It now re-runs that check on every message, so ending an
    impersonation — or suspending the account — closes an open chat too, rather
    than only refusing the next HTTP request while the socket keeps answering.

!!! note "The person's own devices list does not show it"

    An impersonation is a row under their id that an administrator holds, not a
    device they signed in from — so it is not in their devices list, not in the
    drawer's open-session count, and not their "last seen". Whether they are told
    at all is the setting below, and a row in that list would decide it for them.

**Whether the person is told is a policy, set on this row.**
`notify_impersonated_users` is off by default; on, the person is emailed once
when the impersonation starts, naming the administrator. The audit trail records
the impersonation either way — both the start and the end, with the session they
belong to — which is what [Governance](governance.md#audit) describes.

## Notices, and closing the deployment

**The announcement** is one sentence with one of three styles, shown as a strip
across the top of the console, above the navigation and every page, to signed-in
users until they dismiss it. It is the one field on this row that
is *not* on the public endpoint: an announcement is an operator talking to the
people using the deployment — an upgrade window, who to ping — so it has its own
route, `GET /api/v1/branding/notice`, behind a session.

Dismissal is keyed on the **message itself**, in the browser's own storage. A flag
would make the next announcement invisible to everybody who dismissed the last
one; the settings row's timestamp would un-dismiss a notice whenever the
deployment was renamed. The text is what changed, so the text is the key. Storage
that refuses to be read or written — a privacy mode, an embedded webview — means
"nothing dismissed" rather than an exception: thrown during render it would take the
dashboard down for every signed-in user, and the banner still closes for as long as
the page is open.

**Maintenance mode holds the API shut**, not just the console.
`app/core/maintenance.py` is a pure-ASGI middleware above the routes, so a page
somebody already has open stops working — which is the whole difference between a
maintenance mode and a banner. Its allow-list is short and is tested entry by
entry:

- `/health*` — a readiness probe that fails during a window is an orchestrator
  restarting the container the operator is working in.
- `/api/v1/branding` — the closed page has to be able to say what this deployment
  is called and why it is shut.
- `/api/v1/auth/*` — an administrator has to be able to sign in **while** the
  window is open.
- `/api/v1/admin/*` — and then reach the switch.
- The docs and the OpenAPI schema, which serve no data.

Everything else is a 503 with `Retry-After`. It reads no session at all — that
would mean verifying a token above the dependency graph — so widening the path to
`/api/v1/admin/*` does not widen the authority: `CurrentAppAdmin` refuses a
non-admin there exactly as it always did.

**It fails open.** A gate that cannot read its own switch — a Redis blip, a
migration that has not run — lets traffic through, because the alternative turns an
infrastructure hiccup into a total outage nobody scheduled.

The verdict is cached in the Redis every worker already shares: written **after the
commit**, so the switch is immediate and the cache can never advertise a state the
database rolled back — published eagerly, a request that then failed left a
disabled window reopening the deployment for up to the TTL. It carries a 30-second
TTL as well, so a write that never reached Redis heals itself instead of leaving the
deployment open through a window somebody scheduled.

**And an already-open page hears about it.** The branding context is resolved once by
the root server layout and never changes for the life of a page, so a window opened
afterwards left every open tab on a dashboard whose every request had begun answering
503, with nothing on screen saying why — and closing one left a tab on the
maintenance screen until somebody reloaded. `GET /api/v1/branding/notice` carries the
maintenance verdict beside the announcement and is polled once a minute, which is one
request for both answers rather than two that can disagree about one row.

In the console, the administrator sees a strip rather than the closed page. They
are the only person who can end the window, and a maintenance mode that also hides
the switch is an outage.

## How much one account may take up

In **Deployment → File limits** (`/admin/settings?section=files`), set the ordinary file limit from 1 to 100 MiB. The project, chat and knowledge base totals each default to `3072` MiB (3 GiB). A chat follows the project setting until you unlink it. Each resource has its own counter. Enter `0` to remove a total or clear the field to restore its default. Files mode also has a 160 MiB encoded database limit by default. Disk space, provider limits and files created by commands still depend on the host.

Two ceilings, both on the same row and both **null by default — and null is no
limit rather than "not configured"**. A self-hosted deployment for one company
wants neither; a deployment open to sign-ups wants both, because one account can
otherwise mint tenants without bound.

| Setting | Counts | Does not count |
|---|---|---|
| Organizations per account | The organizations an account **owns**, personal one included | Ones somebody else invited them into |
| Agents per organization | Agents the organization holds | Archived agents |

**Every transition into the counted state is checked, not only a create.** A ceiling
enforced on new rows alone is one that gets walked past sideways: an organization at
its agent limit archives one, creates a replacement and restores what it archived,
and an account at its organization limit is handed somebody else's through
`transfer_ownership`. So `unarchive` and `transfer_ownership` ask the same question
`create` does.

**And the count is taken under a lock.** Reading `count(...) >= limit` and then
writing is two statements, so two requests both pass the count and both insert — the
ceiling exceeded deterministically, by clicking twice. No constraint can express "at
most N rows like this", so `app/db/locks.py` takes a transaction-scoped advisory lock
on the *subject* of the ceiling: two requests about one account queue, requests about
different accounts never meet, and the lock is released by the commit or the
rollback. Only where a limit is set, so an uncapped deployment pays nothing.

Both exclusions are the point of the design rather than details of it. Being
invited into ten organizations is somebody else's decision, and a ceiling one
person cannot control is a ceiling that locks them out of creating their own. And
archiving is how an agent is retired — a ceiling a retired agent went on
occupying would make the only way back under it a delete, which takes the version
history and the run attribution with it.

The refusal names the ceiling and the count it was measured against
(`{"limit": 5, "held": 5}`), so "why can I not" is answered by the response
rather than by an administrator's memory. It is raised in the service that
creates the thing, not at the route, because the route is not the only way in.

The console does not wait for that refusal. `GET /agents/ceiling`, open to a
caller with `agents:edit`, answers with the limit (`limit`, null where none is
set) and whether a create would hit it (`at_limit`), and at the limit the Agents
page disables **New agent** and template installs and says why, before anybody
fills in a form.

If another create fills the limit during a guided agent creation, the walk ends
instead of freezing the page around a disabled button. A successful creation
from that walk is recorded before the ceiling refresh, so taking the last slot
does not interrupt its remaining Builder steps.

The count itself (`held`) goes only to a caller whose
`agents:view` reaches every agent in the organization: it includes agents a
Member cannot see, and set against their own listing it would say how many are
hidden from them. **Duplicate** and **Restore** are still refused only when tried.
The refusal stays the guarantee: the count is a forecast, read without the lock.

Zero is refused by the schema: an account that may own no organizations is an
account that cannot be created, since sign-up gives every one of them a personal
organization.

## What a dictation may be uploaded as

`dictation_compressed_audio`, **off by default**, decides the format of every
[dictation](ml-services.md#dictation-in-chat) on the deployment - the `/chat`
composer, hosted pages and widgets, in every organization. Off, the server
accepts one format: WAV holding 16 kHz mono 16-bit PCM, which every browser
records. Its length is its size, 32,000 bytes a second, so the server counts the
samples and the longest dictation bounds what one recording costs exactly.

On, WebM, Ogg and MP4 are accepted as well, and uploads are about an eighth
of the size. Their length is read from the file's own header, which a file built by
hand can understate: one dictation can then carry up to about forty times the
longest dictation within the size cap. On a [public page or widget](channels.md#what-it-costs-and-what-bounds-it)
anyone holding the link can send one, billed to the organization's provider
account and outside every budget.

So the switch on `/admin/settings` asks first. Turning it on opens a dialog
naming those risks and enables its confirm button only once a box saying they
were read is ticked; turning it off asks nothing. Either way it is saved with
the rest of the form and audited like any other field. Browsers follow it the
next time a page asks: the format they record in is the one the server
advertises, never a list kept in the client.

## The row

One row for the whole installation, guarded by the database rather than by a
convention nobody can see: `singleton` is unique and constrained to true, so a
second identity is an `IntegrityError` instead of a deployment that quietly has two
and serves whichever one a query ordered first. The write is a single
`INSERT ... ON CONFLICT DO UPDATE`, because a read-then-insert races itself the
moment two administrators save from two tabs.

**Nothing is seeded.** No row means every default, which is exactly the state of a
deployment nobody has configured — and it matters because the public branding
endpoint is unauthenticated and reached on every cold page load, so a read-through
that created a row would let a stranger provoke an `INSERT`.

Every write is audited into `app_admin_audit_logs`, naming the **fields** and never
their values: an announcement and a domain list are both operator text, and an
audit row outlives the request body it came from.

## A refusal from this deployment always looks the same

Worth saying here because closing a deployment is the feature most likely to produce
one a person has never seen. `app/api/exception_handlers.py` puts **every** refusal in
`{"error": {"code", "message", "details"}}`:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Agent not found",
    "details": { "agent_id": "…" }
  }
}
```

That covers domain exceptions, schema validation,
and since #917 `HTTPException` too, which covers a 405, an unmatched path and the
twenty-two routes that raise one directly. Two shapes on the wire means every caller
either handles both or silently mishandles one.

A wrong-method request used to answer **500** rather than 405, on every route.
OpenTelemetry's FastAPI instrumentation derives a span name by walking `app.routes`,
and its `Match.PARTIAL` branch — which is exactly "the path matches and the method
does not" — reads `.path` unguarded; FastAPI 0.141 puts `_IncludedRouter` objects in
that list and they have none. `app/core/otel_compat.py` supplies, for that branch,
the same fallback upstream already uses in the branch it did guard. Still unfixed
upstream as of 0.65b0, and `tests/test_otel_route_details.py` fails when it is fixed,
which is when the module goes away.

## Background jobs

**Admin → System → Background jobs** (`/admin/system#jobs`) is the queue as the
deployment's owner sees it, and only an app admin can open it: the queue is the
deployment's, so an organization's own owner is refused. The header counts the
jobs in each state, names any kind that is paused and why, lists the workers
alive and the next time each schedule fires. Below it the jobs, newest first,
filtered by state and pool, each with its attempts and the error it last ended
on.

Under the counts, **Activity** charts what finished over the last 24 hours
or 7 days, stacked by how it ended, beside the longest wait of a job that is
due now. **By kind** gives each kind's volume, its deaths, its run time at the
median and 95th percentile, and how long its jobs waited for a worker: a wait
that grows says a pool needs more workers. The deployment's dashboard carries
the same day as a card.

Three actions, each audited with who took it:

- **Retry** gives a dead job a fresh set of attempts. A dead document ingest
  is refused: its parse copy went with it, so retry the document from its
  knowledge base, which parses the stored file again.
- **Cancel** withdraws a job nobody has started.
- **Resume** lets workers claim a paused kind again.

A kind is paused by the worker's circuit breaker: its jobs killed their worker
`WORKER_BREAKER_DEATHS` times in a row, most often a document that runs a parse
out of memory. Every owner is told in the app and by email, and the
notification cannot be switched off - work of that kind piles up until one of
them resumes it. A pause names the organization whose jobs caused it, and the
kind keeps running for every other. Retry the dead jobs only once the cause is fixed, or they die
the same way - a dead document ingest from its knowledge base instead. The settings are in
[Configuration](configuration.md#background-work).

## Recap

- The deployment's identity is **one row**, edited from `/admin/settings`, and a
  null column means *the built-in* rather than *empty*.
- `signup_mode` is applied in **one place** and gates both paths that mint an
  account. An invitation overrides a domain list; nothing overrides `closed`.
- A new account gets a **personal organization unless that is turned off**, and
  joins the **default organization** when one is set; a session naming no
  organization lands there too.
- An app admin **cannot lock themselves out** through the console.
- **Impersonation is a session**: started from the console with no token on the
  clipboard, named in a banner, ended by the administrator, by the person signing
  out everywhere, or by the hour. Whether the person is told is
  `notify_impersonated_users`, off by default.
- Dictation is **raw PCM unless `dictation_compressed_audio` is on**, which an
  administrator turns on only after a dialog naming what it costs.
- Every refusal from this deployment looks the same, whichever layer produced it.
