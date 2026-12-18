# teams.message.update

Replaces the text of a message the step's Teams bot posted - typically one a
`teams.message.send` step returned - with `text`, as Markdown. The message keeps
its place in the channel; Teams marks it as edited. Teams lets a bot edit only
its own messages.

Setting the same text twice leaves the same message, so the step is safe to
retry.

## Input

| Field | Meaning |
|---|---|
| `conversation_id` | The channel the message is in, as `teams.message.send` returned it |
| `message_id` | The message's id, as `teams.message.send` returned it |
| `text` | The new text, at most 6000 characters (one Teams message) |
| `thread_id` | The `thread_id` the Send step returned, for a message posted as a reply |

The output has the same three ids, so a second update can follow.

The channel rules are those of `teams.message.send`: a team channel of this
step's bot, in the run's organization.

## Failures

| Code | Meaning |
|---|---|
| `CHANNEL_NOT_USABLE` | The Teams bot is gone, off, or no longer yours to use |
| `CHANNEL_NOT_IN_CONVERSATION` | The channel is not one of this bot's team channels, or Teams says the bot left it (403) |
| `CHANNEL_TARGET_INVALID` | `message_id` or `thread_id` is not a Teams message id; nothing changed |
| `CHANNEL_MESSAGE_NOT_FOUND` | Teams does not know that message in this channel (404) |
| `CHANNEL_CALL_FAILED` | Teams answered with another error; retried when the step allows it |


## Optional Adaptive Card

Bind the original conversation, message and thread IDs from Send. Supply the link again if you want to keep it. The replacement accepts no reply buttons and does not start another wait.

```json
{
  "text": "Count recorded.",
  "card_title": "Inventory checked",
  "card_completed": true,
  "card_link_label": "Open record", "card_link_url": "https://example.org/items/42"
}
```

Set `card_title` to enable the card. Both steps share the fields in `TeamsCardFields`. Add a subtitle or up to three label and value pairs as needed. Only public HTTPS domain names without credentials are supported for the image and link. Teams retrieves the image and controls the styling. Hidden details travel with the card. A card over 24,000 serialized bytes fails with `CHANNEL_CARD_TOO_LARGE` before any write.
