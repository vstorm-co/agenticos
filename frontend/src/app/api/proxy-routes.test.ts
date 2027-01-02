/**
 * @vitest-environment node
 *
 * Route handlers, in the environment they actually run in.
 */
import { describe, expect, it, vi } from "vitest";

import * as adminBackgroundJobs from "./admin/background-jobs/[[...path]]/route";
import * as adminConversations from "./admin/conversations/route";
import * as adminOrganizations from "./admin/organizations/route";
import * as adminOrganization from "./admin/organizations/[id]/route";
import * as adminRatingsSummary from "./admin/ratings/summary/route";
import * as adminSettings from "./admin/settings/[[...path]]/route";
import * as adminStats from "./admin/stats/route";
import * as adminSystem from "./admin/system/route";
import * as adminUserPasswordReset from "./admin/users/[userId]/password-reset/route";
import * as adminUserDeploymentAdmin from "./admin/users/[userId]/deployment-admin/route";
import * as adminUserEmailConfirmation from "./admin/users/[userId]/email-confirmation/route";
import * as adminUserDetail from "./admin/users/[userId]/detail/route";
import * as adminUser from "./admin/users/[userId]/route";
import * as adminUsers from "./admin/users/route";
import * as agent from "./agent/[[...path]]/route";
import * as agents from "./agents/[[...path]]/route";
import * as apiKeys from "./api-keys/[[...path]]/route";
import * as assistant from "./assistant/[[...path]]/route";
import * as approvals from "./approvals/[[...path]]/route";
import * as apps from "./apps/[[...path]]/route";
import * as appTasks from "./app-tasks/[[...path]]/route";
import * as audit from "./audit/[[...path]]/route";
import * as catalog from "./catalog/[[...path]]/route";
import * as phone from "./phone/[[...path]]/route";
import * as channels from "./channels/[[...path]]/route";
import * as contentReports from "./content-reports/[[...path]]/route";
import * as myBlocks from "./users/me/blocks/[[...path]]/route";
import * as myAiProcessing from "./users/me/ai-processing/[[...path]]/route";
import * as personalModelKeys from "./personal-model-keys/[[...path]]/route";
import * as codingAccounts from "./coding-accounts/[[...path]]/route";
import * as subscriptionAccounts from "./subscription-accounts/[[...path]]/route";
import * as context from "./context/[[...path]]/route";
import * as conversations from "./conversations/[[...path]]/route";
import * as fileInfo from "./files/[id]/info/route";
import * as datasets from "./datasets/[[...path]]/route";
import * as authoring from "./authoring/[[...path]]/route";
import * as evalRuns from "./eval-runs/[[...path]]/route";
import * as evalSuites from "./eval-suites/[[...path]]/route";
import * as eventSources from "./event-sources/[[...path]]/route";
import * as externalAgents from "./external-agents/[[...path]]/route";
import * as visuals from "./visuals/[[...path]]/route";
import * as improvements from "./improvements/[[...path]]/route";
import * as kb from "./kb/[[...path]]/route";
import * as knowledgeGaps from "./knowledge-gaps/[[...path]]/route";
import * as serviceConnections from "./service-connections/[[...path]]/route";
import * as connectedAccounts from "./connected-accounts/[[...path]]/route";
import * as myConnectedAccounts from "./me/connected-accounts/[[...path]]/route";
import * as mcpConnections from "./mcp-connections/[[...path]]/route";
import * as mcpOauth from "./mcp-oauth/[[...path]]/route";
import * as memory from "./memory/[[...path]]/route";
import * as outcomes from "./outcomes/[[...path]]/route";
import * as systemAgents from "./system-agents/[[...path]]/route";
import * as mlCalls from "./ml/calls/[[...path]]/route";
import * as projects from "./projects/[[...path]]/route";
import * as portability from "./portability/[[...path]]/route";
import * as browserSignIns from "./browser-sign-ins/[[...path]]/route";
import * as channelLink from "./me/channel-link/[[...path]]/route";
import * as notifications from "./notifications/[[...path]]/route";
import * as permissions from "./me/permissions/route";
import * as dashboardLayout from "./me/dashboard-layout/route";
import * as dashboardPresets from "./me/dashboard-layout/presets/route";
import * as dashboardPreset from "./me/dashboard-layout/presets/[presetId]/route";
import * as myMcpConnections from "./me/mcp-connections/route";
import * as myMcpConnection from "./me/mcp-connections/[id]/route";
import * as myMcpConnectionTest from "./me/mcp-connections/[id]/test/route";
import * as mcpOauthStart from "./me/mcp-connections/oauth/start/route";
import * as slashCommands from "./me/slash-commands/[[...path]]/route";
import * as receivedInvitations from "./invitations/received/route";
import * as acceptReceivedInvitation from "./invitations/received/[id]/accept/route";
import * as orgs from "./orgs/route";
import * as org from "./orgs/[id]/route";
import * as orgCurrency from "./orgs/[id]/currency/route";
import * as orgInvitations from "./orgs/[id]/invitations/route";
import * as orgInvitation from "./orgs/[id]/invitations/[invitationId]/route";
import * as orgMembers from "./orgs/[id]/members/route";
import * as orgMember from "./orgs/[id]/members/[userId]/route";
import * as orgTransferOwnership from "./orgs/[id]/transfer-ownership/route";
import * as orgRetention from "./orgs/[id]/retention/route";
import * as orgGroups from "./orgs/[id]/groups/route";
import * as orgGroup from "./orgs/[id]/groups/[groupId]/route";
import * as orgGroupMembers from "./orgs/[id]/groups/[groupId]/members/route";
import * as orgGroupMember from "./orgs/[id]/groups/[groupId]/members/[userId]/route";
import * as orgGroupResources from "./orgs/[id]/groups/[groupId]/resources/route";
import * as orgGroupShareable from "./orgs/[id]/groups/[groupId]/shareable/route";
import * as orgGroupQuality from "./orgs/[id]/groups/[groupId]/quality/route";
import * as orgGroupShares from "./orgs/[id]/groups/[groupId]/shares/route";
import * as orgGroupSpendCsv from "./orgs/[id]/groups/[groupId]/spend.csv/route";
import * as orgDirectoryMappings from "./orgs/[id]/directory-mappings/route";
import * as orgDirectoryMapping from "./orgs/[id]/directory-mappings/[mappingId]/route";
import * as providers from "./providers/[[...path]]/route";
import * as rag from "./rag/[[...path]]/route";
import * as ratings from "./ratings/[[...path]]/route";
import * as roles from "./roles/[[...path]]/route";
import * as runs from "./runs/[[...path]]/route";
import * as runRequests from "./run-requests/[[...path]]/route";
import * as triggerTemplates from "./trigger-templates/[[...path]]/route";
import * as sandboxConnections from "./sandbox-connections/[[...path]]/route";
import * as sandboxWorkspaces from "./sandbox-workspaces/[[...path]]/route";
import * as secrets from "./secrets/[[...path]]/route";
import * as push from "./push/[[...path]]/route";
import * as sessions from "./sessions/[[...path]]/route";
import * as skillChanges from "./skill-changes/[[...path]]/route";
import * as skillChecks from "./skill-checks/[[...path]]/route";
import * as skillImprovements from "./skill-improvements/[[...path]]/route";
import * as contextChanges from "./context-changes/[[...path]]/route";
import * as skills from "./skills/[[...path]]/route";
import * as spend from "./spend/[[...path]]/route";
import * as stats from "./stats/[[...path]]/route";
import * as rooms from "./rooms/[[...path]]/route";
import * as tables from "./tables/[[...path]]/route";
import * as tasks from "./tasks/[[...path]]/route";
import * as triggerPortals from "./trigger-portals/[[...path]]/route";
import * as triggers from "./triggers/[[...path]]/route";
import * as users from "./users/[userId]/route";
import * as workflowApprovals from "./workflow-approvals/[[...path]]/route";
import * as workflowLogs from "./workflow-logs/[[...path]]/route";
import * as presence from "./presence/route";
import * as person from "./people/[userId]/route";
import * as myAgenda from "./me/agenda/route";
import * as myStatus from "./me/status/route";
import * as workflowRuns from "./workflow-runs/[[...path]]/route";
import * as workflows from "./workflows/[[...path]]/route";
import * as userLocale from "./users/me/locale/route";
import * as userPreferences from "./users/me/preferences/route";
import * as userSecurityActivity from "./users/me/security-activity/route";
import * as preConfirmation from "./users/me/pre-confirmation/[[...path]]/route";
import * as consoleExperience from "./users/me/console-experience/route";
import * as sidebarPromotions from "./users/me/sidebar-promotions/route";
import * as desktopDismissal from "./users/me/sidebar-promotions/desktop-dismissal/route";
import * as mySuggestions from "./me/suggestions/[[...path]]/route";
import * as myOnboarding from "./me/onboarding/[[...path]]/route";
import * as myWatches from "./me/watches/[[...path]]/route";
import * as watchesOfOthers from "./watches/[[...path]]/route";
import * as voice from "./voice/[[...path]]/route";

/**
 * Every mount of the shared forwarder.
 *
 * What the forwarder *does* is asserted in `platform-proxy.test.ts`; what is
 * asserted here is that each mount exports the five verbs Next looks for. A
 * route file missing one answers 405 for that method, and nothing in a type
 * check or a page render says so - the symptom is a delete button that does
 * nothing, on one page only.
 */
const MOUNTED: [string, Record<string, unknown>][] = [
  ["admin/conversations", adminConversations],
  ["admin/organizations", adminOrganizations],
  ["admin/organizations/[id]", adminOrganization],
  ["admin/ratings/summary", adminRatingsSummary],
  ["admin/background-jobs", adminBackgroundJobs],
  ["admin/settings", adminSettings],
  ["admin/stats", adminStats],
  ["admin/system", adminSystem],
  ["admin/users", adminUsers],
  ["admin/users/[userId]", adminUser],
  ["admin/users/[userId]/detail", adminUserDetail],
  ["agent", agent],
  ["agents", agents],
  ["api-keys", apiKeys],
  ["assistant", assistant],
  ["approvals", approvals],
  ["apps", apps],
  ["app-tasks", appTasks],
  ["audit", audit],
  ["browser-sign-ins", browserSignIns],
  ["catalog", catalog],
  ["channels", channels],
  ["content-reports", contentReports],
  ["users/me/blocks", myBlocks],
  ["users/me/ai-processing", myAiProcessing],
  ["context", context],
  ["conversations", conversations],
  ["datasets", datasets],
  ["eval-runs", evalRuns],
  ["eval-suites", evalSuites],
  ["event-sources", eventSources],
  ["authoring", authoring],
  ["external-agents", externalAgents],
  ["visuals", visuals],
  ["improvements", improvements],
  ["kb", kb],
  ["knowledge-gaps", knowledgeGaps],
  ["service-connections", serviceConnections],
  ["mcp-connections", mcpConnections],
  ["mcp-oauth", mcpOauth],
  ["memory", memory],
  ["outcomes", outcomes],
  ["system-agents", systemAgents],
  ["ml/calls", mlCalls],
  ["me/channel-link", channelLink],
  ["me/mcp-connections", myMcpConnections],
  ["me/mcp-connections/[id]", myMcpConnection],
  ["me/mcp-connections/[id]/test", myMcpConnectionTest],
  ["me/mcp-connections/oauth/start", mcpOauthStart],
  ["me/slash-commands", slashCommands],
  ["notifications", notifications],
  ["projects", projects],
  ["portability", portability],
  ["orgs", orgs],
  ["orgs/[id]", org],
  ["orgs/[id]/invitations", orgInvitations],
  ["orgs/[id]/invitations/[invitationId]", orgInvitation],
  ["orgs/[id]/members", orgMembers],
  ["orgs/[id]/members/[userId]", orgMember],
  ["orgs/[id]/retention", orgRetention],
  ["orgs/[id]/groups", orgGroups],
  ["orgs/[id]/groups/[groupId]", orgGroup],
  ["orgs/[id]/groups/[groupId]/members", orgGroupMembers],
  ["orgs/[id]/groups/[groupId]/members/[userId]", orgGroupMember],
  ["orgs/[id]/groups/[groupId]/resources", orgGroupResources],
  ["orgs/[id]/groups/[groupId]/shareable", orgGroupShareable],
  ["orgs/[id]/groups/[groupId]/quality", orgGroupQuality],
  ["orgs/[id]/groups/[groupId]/shares", orgGroupShares],
  ["orgs/[id]/groups/[groupId]/spend.csv", orgGroupSpendCsv],
  ["orgs/[id]/directory-mappings", orgDirectoryMappings],
  ["orgs/[id]/directory-mappings/[mappingId]", orgDirectoryMapping],
  ["providers", providers],
  ["rag", rag],
  ["ratings", ratings],
  ["roles", roles],
  ["runs", runs],
  ["sandbox-connections", sandboxConnections],
  ["sandbox-workspaces", sandboxWorkspaces],
  ["trigger-templates", triggerTemplates],
  ["secrets", secrets],
  ["push", push],
  ["sessions", sessions],
  ["skill-changes", skillChanges],
  ["skill-checks", skillChecks],
  ["skill-improvements", skillImprovements],
  ["context-changes", contextChanges],
  ["skills", skills],
  ["spend", spend],
  ["stats", stats],
  ["rooms", rooms],
  ["tables", tables],
  ["tasks", tasks],
  ["trigger-portals", triggerPortals],
  ["triggers", triggers],
  ["users/[userId]", users],
  ["workflow-approvals", workflowApprovals],
  ["workflow-runs", workflowRuns],
  ["workflows", workflows],
  ["users/me/locale", userLocale],
  ["voice", voice],
  ["me/permissions", permissions],
  ["me/dashboard-layout", dashboardLayout],
  ["me/dashboard-layout/presets", dashboardPresets],
  ["me/dashboard-layout/presets/[presetId]", dashboardPreset],
  ["me/suggestions", mySuggestions],
  ["me/watches", myWatches],
];

const VERBS = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;

describe("the proxied route mounts", () => {
  it("the old local-services proxy route is gone", async () => {
    const { existsSync } = await import("node:fs");
    const { join } = await import("node:path");
    expect(existsSync(join(__dirname, "local-services"))).toBe(false);
    expect(existsSync(join(__dirname, "service-connections"))).toBe(true);
  });

  it("requires a session before issuing an administrator recovery link", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(adminUserPasswordReset)).toEqual(["POST"]);
    const response = await adminUserPasswordReset.POST(
      new NextRequest("http://localhost/api/admin/users/user-1/password-reset", { method: "POST" }),
    );
    expect(response.status).toBe(401);
  });
  it("mounts deployment access as a session-authenticated PUT only", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(adminUserDeploymentAdmin)).toEqual(["PUT"]);
    const response = await adminUserDeploymentAdmin.PUT(
      new NextRequest("http://localhost/api/admin/users/user-1/deployment-admin", {
        method: "PUT",
      }),
    );
    expect(response.status).toBe(401);
  });
  it("mounts the address confirmation override as a session-authenticated write only", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(adminUserEmailConfirmation)).toEqual(["PUT"]);
    const response = await adminUserEmailConfirmation.PUT(
      new NextRequest("http://localhost/api/admin/users/user-1/email-confirmation", {
        method: "PUT",
      }),
    );
    expect(response.status).toBe(401);
  });
  it("limits a person's agenda to session-authenticated reads", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(myAgenda)).toEqual(["GET"]);
    const response = await myAgenda.GET(new NextRequest("http://localhost/api/me/agenda"));
    expect(response.status).toBe(401);
  });
  it("reads everybody else's watches and never writes them", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(watchesOfOthers)).toEqual(["GET"]);
    const response = await watchesOfOthers.GET(new NextRequest("http://localhost/api/watches"));
    expect(response.status).toBe(401);
  });
  it("limits an attachment's state to session-authenticated reads", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(fileInfo)).toEqual(["GET"]);
    const response = await fileInfo.GET(new NextRequest("http://localhost/api/files/f1/info"));
    expect(response.status).toBe(401);
  });

  it("limits organization currency to session-authenticated reads", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(orgCurrency)).toEqual(["GET"]);
    const response = await orgCurrency.GET(
      new NextRequest("http://localhost/api/orgs/o1/currency"),
    );
    expect(response.status).toBe(401);
  });

  it("forwards an ownership transfer as a session-authenticated write only", async () => {
    const { NextRequest } = await import("next/server");
    const { ACCESS_TOKEN_COOKIE } = await import("@/lib/session-cookie");
    expect(Object.keys(orgTransferOwnership)).toEqual(["POST"]);
    const fetch = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(null, { status: 204 }));
    try {
      const body = JSON.stringify({ new_owner_user_id: "u-2" });
      const request = new NextRequest("http://localhost/api/orgs/o1/transfer-ownership", {
        method: "POST",
        body,
      });
      expect((await orgTransferOwnership.POST(request)).status).toBe(401);
      expect(fetch).not.toHaveBeenCalled();

      const signedIn = new NextRequest("http://localhost/api/orgs/o1/transfer-ownership", {
        method: "POST",
        body,
      });
      signedIn.cookies.set(ACCESS_TOKEN_COOKIE, "own-session");
      expect((await orgTransferOwnership.POST(signedIn)).status).toBe(204);
      expect(fetch).toHaveBeenCalledExactlyOnceWith(
        expect.stringMatching(/\/api\/v1\/orgs\/o1\/transfer-ownership$/),
        expect.objectContaining({ method: "POST" }),
      );
    } finally {
      fetch.mockRestore();
    }
  });

  it("limits received invitations to session-authenticated reads and acceptance", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(receivedInvitations)).toEqual(["GET"]);
    expect(Object.keys(acceptReceivedInvitation)).toEqual(["POST"]);
    expect(
      (await receivedInvitations.GET(new NextRequest("http://localhost/api/invitations/received")))
        .status,
    ).toBe(401);
    expect(
      (
        await acceptReceivedInvitation.POST(
          new NextRequest("http://localhost/api/invitations/received/invite/accept", {
            method: "POST",
          }),
        )
      ).status,
    ).toBe(401);
  });
  it("mounts only the supported start verbs behind session authentication", async () => {
    const { NextRequest } = await import("next/server");
    expect(Object.keys(myOnboarding).sort()).toEqual(["GET", "PATCH", "POST"]);
    const response = await myOnboarding.GET(new NextRequest("http://localhost/api/me/onboarding"));
    expect(response.status).toBe(401);
  });
  it.each(MOUNTED)("%s handles every verb", (_name, module) => {
    for (const verb of VERBS) {
      expect(typeof module[verb], verb).toBe("function");
    }
  });

  it("mounts the workflow logs as a read-only forwarder that refuses an unauthenticated request", async () => {
    const { NextRequest } = await import("next/server");

    expect(Object.keys(workflowLogs)).toEqual(["GET"]);
    const response = await workflowLogs.GET(
      new NextRequest("http://localhost:3000/api/workflow-logs"),
    );

    expect(response.status).toBe(401);
  });

  it("mounts presence as a read-only forwarder that refuses an unauthenticated request", async () => {
    const { NextRequest } = await import("next/server");

    expect(Object.keys(presence)).toEqual(["GET"]);
    const response = await presence.GET(
      new NextRequest("http://localhost:3000/api/presence?user_ids=u1"),
    );

    expect(response.status).toBe(401);
  });

  it("mounts a queued run's outcome as a read-only forwarder that refuses an unauthenticated request", async () => {
    const { NextRequest } = await import("next/server");

    expect(Object.keys(runRequests)).toEqual(["GET"]);
    const response = await runRequests.GET(
      new NextRequest("http://localhost:3000/api/run-requests/r1"),
    );

    expect(response.status).toBe(401);
  });

  it("mounts a person's card as a read-only forwarder that refuses an unauthenticated request", async () => {
    const { NextRequest } = await import("next/server");

    expect(Object.keys(person)).toEqual(["GET"]);
    const response = await person.GET(new NextRequest("http://localhost:3000/api/people/u1"));

    expect(response.status).toBe(401);
  });

  it("requires authentication to read, set or clear the caller's status", async () => {
    const { NextRequest } = await import("next/server");

    expect(Object.keys(myStatus).sort()).toEqual(["DELETE", "GET", "PUT"]);
    for (const [method, handler] of Object.entries(myStatus)) {
      const response = await handler(
        new NextRequest("http://localhost:3000/api/me/status", {
          method,
          body: method === "PUT" ? "{}" : undefined,
        }),
      );
      expect(response.status).toBe(401);
    }
  });

  it("mounts one forwarder per file rather than sharing an instance", () => {
    // Each `platformProxy()` call closes over nothing but the request, so two
    // mounts are independent - and a shared instance would be a shared
    // handler with a path taken from whichever request arrived first.
    expect(agents.GET).not.toBe(runs.GET);
  });

  it("refuses an unauthenticated request at every mount", async () => {
    // The gate is the forwarder's, but a mount that somehow bypassed it would be
    // an open door to that whole endpoint family.
    const { NextRequest } = await import("next/server");

    for (const [name, module] of MOUNTED) {
      const handler = module.GET as (request: unknown) => Promise<Response>;
      const response = await handler(new NextRequest(`http://localhost:3000/api/${name}`));

      expect(response.status, name).toBe(401);
    }
  });
});

it("the phone proxy exposes only its read and admitted effect verbs", () => {
  expect(typeof phone.GET).toBe("function");
  expect(typeof phone.POST).toBe("function");
  expect(typeof phone.PUT).toBe("function");
  expect(Object.keys(phone).sort()).toEqual(["GET", "POST", "PUT"]);
});

it("coding accounts forwards only credential operations and requires a session", async () => {
  const { NextRequest } = await import("next/server");
  expect(Object.keys(codingAccounts).sort()).toEqual(["DELETE", "GET", "PATCH", "POST"]);
  const response = await codingAccounts.GET(
    new NextRequest("http://localhost:3000/api/coding-accounts"),
  );
  expect(response.status).toBe(401);
});

it.each([
  ["connected-accounts", connectedAccounts],
  ["me/connected-accounts", myConnectedAccounts],
] as const)("mounts the account wizard and lifecycle proxy at %s", async (name, route) => {
  const { NextRequest } = await import("next/server");
  expect(Object.keys(route).sort()).toEqual(["DELETE", "GET", "POST"]);
  const response = await route.GET(
    new NextRequest(`http://localhost:3000/api/${name}/setup/google`),
  );
  expect(response.status).toBe(401);
});

it("subscription accounts forwards list, sign-in and disconnect only, behind a session", async () => {
  const { NextRequest } = await import("next/server");
  expect(Object.keys(subscriptionAccounts).sort()).toEqual(["DELETE", "GET", "POST"]);
  for (const method of ["GET", "POST", "DELETE"] as const) {
    const response = await subscriptionAccounts[method](
      new NextRequest("http://localhost:3000/api/subscription-accounts/sign-ins", { method }),
    );
    expect(response.status).toBe(401);
  }
});

it("personal model keys require a signed-in session for every exposed verb", async () => {
  const { NextRequest } = await import("next/server");
  expect(Object.keys(personalModelKeys).sort()).toEqual(["DELETE", "GET", "POST", "PUT"]);
  for (const method of ["GET", "POST", "PUT", "DELETE"] as const) {
    const response = await personalModelKeys[method](
      new NextRequest("http://localhost:3000/api/personal-model-keys", { method }),
    );
    expect(response.status).toBe(401);
  }
});

it("mounts self-only preferences reads and edits behind the authenticated forwarder", async () => {
  const { NextRequest } = await import("next/server");
  const { ACCESS_TOKEN_COOKIE } = await import("@/lib/session-cookie");
  expect(Object.keys(userPreferences).sort()).toEqual(["GET", "PATCH"]);
  const fetch = vi.spyOn(globalThis, "fetch");
  try {
    for (const method of ["GET", "PATCH"] as const) {
      const request = new NextRequest("http://localhost/api/users/me/preferences", {
        method,
        ...(method === "PATCH"
          ? {
              body: JSON.stringify({ theme: "dark" }),
              headers: { "Content-Type": "application/json" },
            }
          : {}),
      });
      expect((await userPreferences[method](request)).status).toBe(401);
      expect(fetch).not.toHaveBeenCalled();
      request.cookies.set(ACCESS_TOKEN_COOKIE, "own-session");
      fetch.mockResolvedValueOnce(Response.json({ theme: "dark", look: null, locale: "en" }));
      const response = await userPreferences[method](request);
      expect(response.status).toBe(200);
      expect(await response.json()).toEqual({ theme: "dark", look: null, locale: "en" });
      expect(fetch).toHaveBeenCalledWith(
        expect.stringMatching(/\/api\/v1\/users\/me\/preferences$/),
        expect.objectContaining({
          method,
          headers: expect.objectContaining({ Authorization: "Bearer own-session" }),
        }),
      );
      if (method === "PATCH") {
        expect(await new Response(fetch.mock.calls[0]?.[1]?.body).json()).toEqual({
          theme: "dark",
        });
      }
      fetch.mockClear();
    }
  } finally {
    fetch.mockRestore();
  }
});

it("forwards only authenticated console-experience reads and partial edits with their organization", async () => {
  const { NextRequest } = await import("next/server");
  const { ACCESS_TOKEN_COOKIE } = await import("@/lib/session-cookie");
  expect(Object.keys(consoleExperience).sort()).toEqual(["GET", "PATCH"]);
  const fetch = vi.spyOn(globalThis, "fetch");
  try {
    for (const method of ["GET", "PATCH"] as const) {
      const body = { preferences: { inbox: false }, reminders: { snooze_days: 7 } };
      const request = new NextRequest("http://localhost/api/users/me/console-experience", {
        method,
        headers: { "X-Organization-Id": "org-one", "Content-Type": "application/json" },
        ...(method === "PATCH" ? { body: JSON.stringify(body) } : {}),
      });
      expect((await consoleExperience[method](request)).status).toBe(401);
      expect(fetch).not.toHaveBeenCalled();
      request.cookies.set(ACCESS_TOKEN_COOKIE, "own-session");
      fetch.mockResolvedValueOnce(Response.json({ effective: { inbox: false } }));
      expect((await consoleExperience[method](request)).status).toBe(200);
      expect(fetch).toHaveBeenCalledWith(
        expect.stringMatching(/\/api\/v1\/users\/me\/console-experience$/),
        expect.objectContaining({
          method,
          headers: expect.objectContaining({
            Authorization: "Bearer own-session",
            "X-Organization-Id": "org-one",
          }),
        }),
      );
      if (method === "PATCH")
        expect(await new Response(fetch.mock.calls[0]?.[1]?.body).json()).toEqual(body);
      fetch.mockClear();
      fetch.mockResolvedValueOnce(
        Response.json({ error: { message: "Membership not found" } }, { status: 403 }),
      );
      const refused = new NextRequest(request.url, {
        method,
        headers: request.headers,
        ...(method === "PATCH" ? { body: JSON.stringify(body) } : {}),
      });
      expect((await consoleExperience[method](refused)).status).toBe(403);
      fetch.mockClear();
    }
  } finally {
    fetch.mockRestore();
  }
});

it("forwards authenticated promotion decisions and fixed snoozes with the client facts and organization", async () => {
  const { NextRequest } = await import("next/server");
  const { ACCESS_TOKEN_COOKIE } = await import("@/lib/session-cookie");
  const fetch = vi.spyOn(globalThis, "fetch");
  try {
    const paths = [
      {
        path: "/api/users/me/sidebar-promotions?client=desktop-browser",
        method: "GET",
        handle: sidebarPromotions.GET,
      },
      {
        path: "/api/users/me/sidebar-promotions/desktop-dismissal?client=desktop-browser",
        method: "POST",
        handle: desktopDismissal.POST,
      },
    ];
    for (const { path, method, handle } of paths) {
      const request = new NextRequest(`http://localhost${path}`, {
        method,
        headers: { "X-Organization-Id": "org-one", "Content-Type": "application/json" },
        ...(method === "POST" ? { body: "{}" } : {}),
      });
      expect((await handle(request)).status).toBe(401);
      expect(fetch).not.toHaveBeenCalled();
      request.cookies.set(ACCESS_TOKEN_COOKIE, "own-session");
      fetch.mockResolvedValueOnce(Response.json({ items: [] }));
      expect((await handle(request)).status).toBe(200);
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining(path.replace("/api/", "/api/v1/")),
        expect.objectContaining({
          method,
          headers: expect.objectContaining({
            Authorization: "Bearer own-session",
            "X-Organization-Id": "org-one",
          }),
        }),
      );
      if (method === "POST")
        expect(await new Response(fetch.mock.calls[0]?.[1]?.body).json()).toEqual({});
      fetch.mockClear();
    }
  } finally {
    fetch.mockRestore();
  }
});

it("exposes own security activity only as an authenticated read and preserves its query", async () => {
  const { NextRequest } = await import("next/server");
  const { ACCESS_TOKEN_COOKIE } = await import("@/lib/session-cookie");
  expect(Object.keys(userSecurityActivity)).toEqual(["GET"]);
  const history = { items: [], total: 0 };
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(Response.json(history));
  try {
    const request = new NextRequest("http://localhost/api/users/me/security-activity?limit=20");
    expect((await userSecurityActivity.GET(request)).status).toBe(401);
    expect(fetch).not.toHaveBeenCalled();

    request.cookies.set(ACCESS_TOKEN_COOKIE, "own-session");
    const response = await userSecurityActivity.GET(request);
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(history);
    expect(fetch).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/\/api\/v1\/users\/me\/security-activity\?limit=20$/),
      expect.objectContaining({
        method: "GET",
        headers: expect.objectContaining({ Authorization: "Bearer own-session" }),
      }),
    );
  } finally {
    fetch.mockRestore();
  }
});

it("exposes the pre-confirmation review as an authenticated read and its actions", async () => {
  const { NextRequest } = await import("next/server");
  const { ACCESS_TOKEN_COOKIE } = await import("@/lib/session-cookie");
  expect(Object.keys(preConfirmation)).toEqual(["GET", "POST"]);
  const fetch = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(new Response(null, { status: 204 }));
  try {
    const path = "http://localhost/api/users/me/pre-confirmation/routine/r-1/resume";
    const request = new NextRequest(path, { method: "POST" });
    expect((await preConfirmation.POST(request)).status).toBe(401);
    expect(fetch).not.toHaveBeenCalled();

    request.cookies.set(ACCESS_TOKEN_COOKIE, "own-session");
    expect((await preConfirmation.POST(request)).status).toBe(204);
    expect(fetch).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/\/api\/v1\/users\/me\/pre-confirmation\/routine\/r-1\/resume$/),
      expect.objectContaining({ method: "POST" }),
    );
  } finally {
    fetch.mockRestore();
  }
});
