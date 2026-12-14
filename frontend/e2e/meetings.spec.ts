import type { Page, Route } from "@playwright/test";

import { expect, test } from "./fixtures";
import { AUTH_STATE } from "./helpers";

/**
 * The Meetings module (#2093) against a controlled meetings API.
 *
 * What only a browser proves: the list links to a meeting's page, that page draws
 * what the API says - the first summary's failure, the call's chat, the transcript,
 * the people, the owner's cards - a bot sent from the dialog opens the meeting it
 * made, and the calendar tab lists the week's calls under the rule. No call is ever
 * joined: every `/api/meetings` route is answered here, and any route this spec did
 * not expect fails it. Signing in, the agents and projects, and the navigation are
 * the product. A real Google Meet or Teams call is checked by hand before a release.
 */

test.use({ storageState: AUTH_STATE });

const AT = "2026-12-12T09:00:00Z";

const ITEM = {
  id: "m1",
  title: "Weekly sync",
  platform: "google_meet",
  status: "ended",
  project_id: null,
  series_id: null,
  transcript_lines: 1,
  created_at: AT,
  joined_at: AT,
  ended_at: "2026-12-12T09:30:00Z",
  owned: true,
};

const DETAIL = {
  ...ITEM,
  url: "https://meet.google.com/abc-defg-hij",
  guest_name: "AgenticOS",
  captions_on: true,
  chat_notice_sent: true,
  joined_as_account: null,
  caption_language: null,
  caption_language_applied: false,
  records_audio: false,
  answers_chat: true,
  shows_avatar: true,
  final_status: null,
  current_version: 1,
  leave_reason: "call_ended",
  error: null,
  last_caption_at: AT,
  stop_requested_at: null,
  revision: 0,
  current_summary: null,
  final_error: null,
  audio_segments: 0,
  audio_gap_ms: 0,
  audio_deleted_at: null,
  transcript_erased_at: null,
  summary_erased_at: null,
  records_erased_at: null,
  processing: false,
  kept: { audio: false, transcript: true, summary: true, records: true },
  file_removal: null,
};

const FAILED_SUMMARY = {
  number: 1,
  origin: "assistant",
  status: "failed",
  transcript_version: 1,
  based_on: null,
  held: null,
  deliveries: [],
  body: "",
  decisions: [],
  decision_lines: [],
  proposed_project_id: null,
  tasks: [],
  since_last: null,
  error: "No model is configured for the Meeting assistant.",
  created_at: AT,
};

const CALL = {
  event_key: "acct:e1",
  series_key: null,
  title: "Launch review",
  platform: "teams",
  url: "https://teams.microsoft.com/meet/123456789",
  starts_at: "2026-12-14T10:00:00Z",
  ends_at: "2026-12-14T11:00:00Z",
  attendees: ["ana@example.com"],
  one_on_one: false,
  declined: false,
  cancelled: false,
  rule_sends_bot: false,
  join: null,
};

const RULE = {
  auto_join: "off",
  agent_id: null,
  series_keys: [],
  synced_at: AT,
  sync_error: null,
};

/** Answer the meetings API from fixtures; collect any route no answer was written for. */
async function stubMeetings(page: Page): Promise<{ unexpected: string[]; sent: unknown[] }> {
  const unexpected: string[] = [];
  const sent: unknown[] = [];
  const answers: Record<string, unknown> = {
    "GET /api/meetings": { items: [ITEM], total: 1 },
    "GET /api/meetings/m1": DETAIL,
    "GET /api/meetings/m2": { ...DETAIL, id: "m2", title: null, status: "joining" },
    "GET /api/meetings/m1/transcript": {
      version: 1,
      revision: 0,
      lines: [
        {
          seq: 1,
          source: "captions",
          speaker: "Ana",
          name: "Ana",
          text: "We ship on Friday.",
          spoken_at: AT,
        },
      ],
    },
    "GET /api/meetings/m1/versions": [
      { number: 1, origin: "live", status: "ready", lines: 1, based_on: null, created_at: AT },
    ],
    "GET /api/meetings/m1/summaries": [FAILED_SUMMARY],
    "GET /api/meetings/m1/chat": [
      {
        seq: 1,
        sender: "Bo",
        text: "@AgenticOS when do we ship?",
        said_at: AT,
        answer_status: "answered",
        reply: "On Friday.",
        reply_sent: true,
        run_id: null,
      },
    ],
    "GET /api/meetings/m1/participants": [
      {
        id: "p1",
        name: "Ana",
        speaker: "Ana",
        email: null,
        user_id: null,
        source: "captions",
      },
    ],
    "GET /api/meetings/m1/history": [],
    "GET /api/meetings/m1/shares": [],
    "GET /api/meetings/m1/share-proposal": [],
    "GET /api/meetings/m1/attachments": [],
    "GET /api/meetings/m1/assistant": {
      own: { instructions: null },
      effective: { instructions: ["List the release dates."] },
    },
    "GET /api/meetings/calendar": {
      items: [CALL],
      calendars: 1,
      errors: [],
      incomplete: 0,
      settings: RULE,
    },
    "GET /api/meetings/calendar/settings": RULE,
    "GET /api/meetings/file-removals": [],
    "GET /api/meetings/readiness": {
      ready: true,
      checks: [
        { key: "sandbox", status: "ok", code: "ready", limit: null },
        { key: "workers", status: "warning", code: "none", limit: null },
        { key: "join", status: "ok", code: "guest", limit: null },
      ],
    },
  };
  // A meeting's page polls while it reads; every one of its routes answers the same way.
  for (const id of ["m2"]) {
    for (const part of ["transcript", "chat", "participants", "history", "summaries"]) {
      answers[`GET /api/meetings/${id}/${part}`] =
        part === "transcript" ? { version: 1, revision: 0, lines: [] } : [];
    }
    answers[`GET /api/meetings/${id}/versions`] = [];
    for (const part of ["shares", "share-proposal", "attachments"]) {
      answers[`GET /api/meetings/${id}/${part}`] = [];
    }
    answers[`GET /api/meetings/${id}/assistant`] = answers["GET /api/meetings/m1/assistant"];
  }

  await page.route(/\/api\/meetings(?:[/?]|$)/, async (route: Route) => {
    const request = route.request();
    const key = `${request.method()} ${new URL(request.url()).pathname}`;
    if (key === "POST /api/meetings") {
      sent.push(request.postDataJSON());
      return route.fulfill({ json: { ...DETAIL, id: "m2", title: null, status: "joining" } });
    }
    if (key in answers) return route.fulfill({ json: answers[key] });
    unexpected.push(key);
    return route.fulfill({ status: 500, json: { detail: `No answer written for ${key}` } });
  });
  return { unexpected, sent };
}

test.describe("Meetings", () => {
  test("opens a meeting from the list and shows why its first summary failed", async ({ page }) => {
    const { unexpected } = await stubMeetings(page);
    await page.goto("/meetings");

    await page
      .getByRole("link", { name: /Weekly sync/ })
      .first()
      .click();
    await expect(page).toHaveURL(/\/meetings\/m1$/);

    await expect(page.getByText(/No model is configured for the Meeting assistant/)).toBeVisible();
    await page.getByRole("button", { name: "Add instructions" }).click();
    const instructions = page.getByRole("dialog", { name: "Instructions for the assistant" });
    await expect(instructions.getByText("List the release dates.")).toBeVisible();
    await expect(instructions.getByLabel("Instructions for this meeting")).toHaveValue("");
    await instructions.getByRole("button", { name: "Cancel" }).click();
    await expect(instructions).toBeHidden();
    await expect(page.getByRole("button", { name: "1 person" })).toBeVisible();
    await page.getByRole("tab", { name: /^Transcript/ }).click();
    await expect(page.getByText("We ship on Friday.")).toBeVisible();
    await page.getByRole("tab", { name: /^Chat/ }).click();
    await expect(page.getByText("On Friday.", { exact: true })).toBeVisible();
    expect(unexpected).toEqual([]);
  });

  test("sends a bot to a link and opens the meeting it made", async ({ page }) => {
    const { unexpected, sent } = await stubMeetings(page);
    await page.goto("/meetings");

    await page.getByRole("button", { name: "Send bot" }).first().click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(/Call link/).fill("https://meet.google.com/abc-defg-hij");
    await expect(dialog.getByText(/No worker is running meeting bots now/)).toBeVisible();
    await dialog.getByRole("button", { name: "Send bot" }).click();

    await expect(page).toHaveURL(/\/meetings\/m2$/);
    expect(sent).toEqual([
      expect.objectContaining({ url: "https://meet.google.com/abc-defg-hij", agent_id: null }),
    ]);
    expect(unexpected).toEqual([]);
  });

  test("lists the week's calls under the calendar rule", async ({ page }) => {
    const { unexpected } = await stubMeetings(page);
    await page.goto("/meetings?tab=calendar");

    await expect(page.getByText("Launch review")).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Send a bot on its own to" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Send bot" }).last()).toBeVisible();
    expect(unexpected).toEqual([]);
  });
});
