# <platform>.message.send

`slack.message.send`, `mattermost.message.send` and `telegram.message.send`.
Posts `text` to `channel_id` - or inside `thread_id` - as the step's bot, through
the adapter its replies already go through. The platform's own formatting
applies. Sending is not repeated on its own: a retry could post twice.

## Threads

The thread is folded into the chat id the adapters read back, so `thread_id`
answers inside it: Slack's thread timestamp, Mattermost's **root post** id, a
Telegram forum topic's number. The message is posted into the thread, never as a
quoted reply. An empty `thread_id` posts to the channel itself.

## The bot

Each platform's step takes a bot of that platform only, checked at publish and
on every run. A bot speaks for the whole organization, so a step that acts as
one needs `channels:manage`: the graph's author to publish, the run's principal
on every run. A bot deleted or switched off, or a member who lost the
permission, stops the step with `CHANNEL_NOT_USABLE`.

## Failures

| Code | Meaning |
|---|---|
| `CHANNEL_NOT_USABLE` | The bot is gone, off, or no longer yours to use |
| `CHANNEL_UNSUPPORTED` | The platform does not let a bot do this |
| `CHANNEL_TARGET_INVALID` | The channel or thread id is not one the platform can address; nothing sent |
| `CHANNEL_CALL_FAILED` | The platform did not answer; retried when the step allows it |

## Buttons

In **Send a message** for Teams, Slack, Telegram or WhatsApp, add up to three **Buttons**. A link opens an HTTPS address. A reply pauses this step until the first person in the chat picks an option. Bind `choice` in the next step to read the value, or the label if you left the value blank. Anyone in the chat can answer. Use an approval step for authorization.

Links alone continue immediately. Waiting 24 hours without a reply fails with `CHANNEL_CHOICE_TIMEOUT`. In `whatsapp.message.send`, set `channel_id` to the customer’s business-scoped user ID and leave the thread empty. The bot needs an open 24-hour messaging window or the step fails with `CHANNEL_WINDOW_CLOSED`. Each link arrives separately.

Use at most 3000 characters on Slack or 4096 on Telegram with buttons. Longer messages fail with `CHANNEL_TEXT_TOO_LONG`. Sending is never retried automatically.
