"""Portal-adapter failures, caught by the create flow to fall back to manual setup.

These are not surfaced to the caller as errors: a portal that cannot register a
webhook automatically is a portal the user wires by hand, so the create flow
turns either of these into the manual path (a returned URL and a reveal-once
secret) rather than a 4xx. They subclass `AppException` only so a stray one that
escapes the create flow is logged and mapped like any other domain error.
"""

from app.core.exceptions import AppException


class PortalError(AppException):
    """Base for portal-adapter failures."""

    message = "Portal operation failed"
    code = "PORTAL_ERROR"
    status_code = 502


class WebhookRegistrationUnavailable(PortalError):
    """The portal cannot register a webhook automatically at all.

    A manual-delivery portal, a provider with no webhook API, or an adapter that
    has not implemented registration yet. The create flow falls back to manual.
    """

    message = "This portal cannot register a webhook automatically"
    code = "PORTAL_WEBHOOK_UNAVAILABLE"


class WebhookRegistrationForbidden(PortalError):
    """The connected account lacks the permission to register the webhook.

    The OAuth grant is missing the webhook-admin scope, or the account cannot
    administer the chosen target. The create flow falls back to manual.
    """

    message = "The connected account may not register this webhook"
    code = "PORTAL_WEBHOOK_FORBIDDEN"


class PortalUnreachable(PortalError):
    """The provider could not be reached at all - a timeout or a broken connection.

    Raised in place of the raw `httpx` transport error so the create flow's
    one `except PortalError` covers it: a provider that is down while a trigger
    is being created must degrade to the documented manual fallback (a URL and
    a reveal-once secret), not roll the trigger back with a 500.
    """

    message = "The portal's provider could not be reached"
    code = "PORTAL_UNREACHABLE"


class AttachmentTooLarge(PortalError):
    """The attachment is bigger than the caller's limit; nothing past the limit was kept."""

    message = "The attachment is larger than the allowed size"
    code = "PORTAL_ATTACHMENT_TOO_LARGE"
    status_code = 413


class PortalWriteNotGranted(PortalError):
    """The grant was consented before the portal asked for its `write_scopes`.

    Reading still works; changing mail needs the account reconnected, which asks
    for the write scopes too.
    """

    message = "The connected account has not allowed changing mail"
    code = "PORTAL_WRITE_NOT_GRANTED"
    status_code = 403


class MailFolderNotFound(PortalError):
    """A folder a message was to be moved into does not exist in that mailbox."""

    message = "The mailbox has no such folder"
    code = "PORTAL_FOLDER_NOT_FOUND"
    status_code = 404
