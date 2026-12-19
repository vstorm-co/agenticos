# outlook.message.mark

Gives a message in the organization's Outlook mailbox a status a person can see and
filter on in Outlook: it adds **categories**, optionally **marks it read or unread**, and
optionally **moves it** into a folder. It works through the Outlook connection that
`trigger.outlook` reads with, so it is the step after that trigger, with `message_id`
and `mailbox` bound to the trigger's output.

The step is safe to retry. It reads the message's categories first and adds only
the ones it does not have yet, ignoring case, so a category somebody set by hand
stays and a second attempt adds nothing twice.

## Input

| Field | Meaning |
|---|---|
| `message_id` | The message, as the trigger's `message_id` (or an earlier Mark step's) gives it |
| `mailbox` | The shared mailbox it is in, as the trigger's `mailbox` gives it; empty for the connected account's own |
| `categories` | Category names to add, at most 25; the ones it has are kept |
| `mark_read` | Marks the message as read |
| `mark_unread` | Marks the message as unread, even if somebody opened it during processing |
| `move_to_folder` | Where to move it, written as the trigger's folder: a well-known name (`archive`, `deleteditems`) or a path of display names (`Inbox/Done`), case ignored; empty leaves it where it is |

Leave both switches off to preserve the read state. If both are on,
the step fails validation at run time before contacting Outlook.

The folder is looked up before anything changes, so a missing folder changes nothing.
The categories and the read state change next, merged into the version of the message
just read (`If-Match`): a category another run or a person adds at the same moment is
read again and kept. The move comes last; if it fails after the other changes, the
failure's `applied` names them (`categories`, `read`, `unread`). Graph answers
a move with the message's id in its new folder. The trigger reads immutable ids, so
that is normally the id it already had, but the step hands on what Graph returned:
bind later steps to this step's `message_id`, not the trigger's.

A message moved into a folder that another Outlook trigger watches can start that
trigger. The poll counts mail received since its previous read, less five minutes, as
new, so a move within a few minutes of the message's arrival is seen there. Move into a
watched folder only when that is meant.

## Output

| Field | Meaning |
|---|---|
| `message_id` | The message's id after any move |
| `mailbox` | The shared mailbox, as given |
| `categories` | The message's categories now |

## Categories and their colours

The step does not create Outlook's master categories and does not set colours: that
needs `MailboxSettings.ReadWrite`, which the connection does not ask for. Create each
category once in Outlook, with its colour (for example *Processed by agent* green, *To
check* orange, *Not an invoice* grey). A category Outlook does not know yet is still
added to the message, and shows without a colour.

## The write permission

Changing mail needs `Mail.ReadWrite` and `Mail.ReadWrite.Shared`, which the Outlook
connection asks for beside its read scopes. An Outlook connection made before it asked
for them keeps polling as before, and its triggers keep working; only this step fails,
with `OUTLOOK_WRITE_NOT_GRANTED`, until somebody with `mcp:manage` reconnects it from
this step's panel and accepts the new permission. The app registration has to offer the
two delegated permissions too.

Each run also needs `mcp:manage` for the run's principal, the member who published the
workflow for a run the mailbox started: writing spends the reach of the account that
consented, as naming a shared mailbox does for the trigger.

## Failures

| Code | Meaning |
|---|---|
| `OUTLOOK_MARK_NOT_ALLOWED` | The run's principal does not hold `mcp:manage` |
| `OUTLOOK_NOT_CONNECTED` | No Outlook connection, one switched off, or one that needs a new consent |
| `OUTLOOK_WRITE_NOT_GRANTED` | The connection holds only the read scopes: reconnect it |
| `OUTLOOK_MESSAGE_NOT_FOUND` | Graph answered 404: the message was deleted, or moved where this id does not reach |
| `OUTLOOK_FOLDER_NOT_FOUND` | `move_to_folder` names no folder in that mailbox; the categories may already be added |
| `OUTLOOK_ACCESS_DENIED` | Graph answered 403: the account may not change mail in that mailbox |
| `OUTLOOK_UNREACHABLE` | Graph could not be reached, throttled (429) or failed (5xx); retried when the step allows it |
| `OUTLOOK_CALL_FAILED` | Graph refused the change with another status |

A failure carries Graph's status and error codes, never its error text, which can
echo the request.
