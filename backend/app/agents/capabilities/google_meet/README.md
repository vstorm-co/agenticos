# Google Meet notetaker

The first slice of meetings (#2093). It has four tools. `meet_join` sends a visible,
listen-only guest into a Google Meet call. `meet_status` reports where the guest is.
`meet_transcript` reads what the call's live captions showed. `meet_leave` calls the
guest back. The bot never speaks, never shares its screen and never writes in the
chat. Hermes' `meet_say` and realtime voice are not ported.

## Layout

| File | Holds |
|---|---|
| `_toolset.py` | `GoogleMeetTools`: the four tools, their prompts, and the member checks every one makes |
| `_capability.py` | The `GoogleMeet` dataclass and its instructions |
| `__init__.py` | The registry entry. `GoogleMeetConfig` is in `app/schemas/meeting.py` |

The domain is `app/services/meetings/`:

- `service.py`: what a tool may do. It records the meeting and queues its job.
- `runner.py`: the `run-meeting-bot` job and the `reap-meetings` sweep.
- `google_meet.py`: the bot. It handles the join flow, the waiting room, captions and the reasons to leave.
- `_browser.py`: the sandbox browser and the DevTools tab that the bot drives.

## How it attends

1. `meet_join` checks the link, the organization's and the deployment's limits of
   bots in calls (`MEETINGS_MAX_ACTIVE_PER_ORG`, `MEETINGS_MAX_ACTIVE`) and the
   default sandbox connection. One advisory lock admits sends one at a time. It
   then writes a `meetings` row and queues `run-meeting-bot` in the same
   transaction.
2. The job runs on the agent pool. It checks again that the member is active, then
   opens a sandboxd `browser` session named `meeting-<id>`. Meet is told that there
   is no camera and no microphone. The stay is cut to a minute less than the
   browser lifetime sandboxd publishes in its policy. sandboxd renews a browser's
   idle on input only, so a tab that has only read for a minute moves the mouse.
3. The bot opens the link with `hl=en`, because every probe reads Meet's English UI.
   It presses *Continue as guest* when Meet offers it, types the guest name and
   presses *Join now*, *Ask to join* or *Join here too*.
   It never presses *Switch here*.
4. While the guest waits to be let in, the row is `waiting`. When the bot is
   admitted, it turns captions on and optionally sets the caption language. A
   `MutationObserver` then reports caption rows. `CaptionBuffer` merges Meet's
   growing and corrected partial captions into settled lines.
5. Every few seconds the bot writes the settled lines and its heartbeat, and reads
   `stop_requested_at`, which `meet_leave` sets. Every minute it checks that its
   member is still active. If Meet turns captions off, the bot turns them on again.
6. The bot leaves for one of these reasons:
   - a leave request
   - the longest stay ends
   - the waiting-room timeout ends
   - the host denies or removes the guest
   - the call ends
   - the guest is the only one left for two minutes
   - the page is lost

   It presses *Leave call*, and the sandbox session is destroyed.

`reap-meetings` closes a row whose heartbeat is more than five minutes old as
`reaped`, and destroys its sandbox session. It leaves a row whose job is still
queued for up to fifteen minutes, and it closes with a conditional update, so a
bot that beats in the meantime keeps its row.

In a group chat, a project chat or a chat shared to edit, the tools tell only
about a meeting sent from that conversation. The transcript reaches the model
fenced as data.

## Limits to know

- The sandbox Chromium blocks UDP, so Meet must fall back to TCP media. If a
  deployment's network blocks that too, the guest never connects.
- sandboxd clamps a browser's lifetime to `SANDBOXD_INTERACTIVE_MAX_LIFETIME`,
  which is one hour by default. The bot leaves before then and says why; a longer
  meeting needs that raised on the sandbox host.
- Meet's selectors and English labels are what the probes read. A Meet redesign
  shows up first as `lobby_timeout` or as an empty transcript.
- Each bot holds one slot of the agent worker pool while it is in the call, so
  keep `MEETINGS_MAX_ACTIVE` well below the agent pool's size.

## Origin

The join flow, probes, caption observer and leave conditions are ported from the
Hermes Agent `google-meet` plugin (MIT licence, Nous Research), from Playwright to
DevTools input over the sandbox browser. See `docs/licenses.md`.
