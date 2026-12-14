# teams.message.send

Posts `text` to a Teams team channel as the step's Teams bot and returns the
**id Teams gave the message**, so a workflow can store it and later edit the
message with `teams.message.update`. The text is sent as Markdown through the
adapter the bot's answers already go through. Sending is not repeated on its
own: a retry could post twice.

A workflow can post as a Teams bot but not listen to one: there is no Teams
bot trigger, and `WORKFLOW_PLATFORMS` stays without Teams.

## The channel

`conversation_id` is the id `GET /api/v1/channels/teams-conversations` lists:
AgenticOS's record of a team channel the bot has been in, not Teams' own
`19:…@thread.tacv2` id. A channel appears there once the bot was added to it
and received an activity from it. It must be a channel of **this step's bot**,
in the run's organization. Group chats and personal chats are refused, as for a
trigger's post: they are private to their participants.

## Threads

`reply_to` answers inside a channel thread: give the id of the thread's
**first** message - the `message_id` this step returned for a post made without
`reply_to`. The bot posts into the thread through the Bot Connector, with the
permissions it already has; no Microsoft Graph permission is needed. An empty
`reply_to` starts a new post in the channel.

## Output

| Field | Meaning |
|---|---|
| `conversation_id` | The channel, as given |
| `message_id` | Teams' id of the new message |
| `thread_id` | The `reply_to` it was posted under, or null |

Pass all three to `teams.message.update` to edit the message.

## The bot

A bot of the Teams platform only, checked at publish and on every run. Acting
as one needs `channels:manage`: the graph's author to publish, the run's
principal on every run.

## Failures

| Code | Meaning |
|---|---|
| `CHANNEL_NOT_USABLE` | The Teams bot is gone, off, or no longer yours to use |
| `CHANNEL_NOT_IN_CONVERSATION` | The channel is not one of this bot's team channels, or Teams says the bot left it (403) |
| `CHANNEL_TARGET_INVALID` | `reply_to` is not a Teams message id; nothing sent |
| `CHANNEL_MESSAGE_NOT_FOUND` | Teams does not know the `reply_to` message (404) |
| `CHANNEL_CALL_FAILED` | Teams answered with another error, or returned no id |

Emoji reactions are not offered: the Bot Framework does not let a bot react.
