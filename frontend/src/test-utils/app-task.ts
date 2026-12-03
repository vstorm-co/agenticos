import type { AppTask, AppTaskFile, AppTaskRun } from "@/types/app-task";

export function appTaskFileFixture(overrides: Partial<AppTaskFile> = {}): AppTaskFile {
  return {
    id: "f1",
    role: "input",
    field: "contract",
    revision: 1,
    superseded_in: null,
    filename: "contract.pdf",
    content_type: "application/pdf",
    byte_size: 1200,
    workflow_run_id: null,
    created_at: "2026-12-01T10:00:00Z",
    created_by_user_id: "u1",
    available: true,
    presented: {
      origin: { kind: "project", project_id: "p1" },
      path: "Review/Q3/contract.pdf",
      name: "contract.pdf",
      size: 1200,
    },
    ...overrides,
  };
}

export function appTaskFixture(overrides: Partial<AppTask> = {}): AppTask {
  return {
    id: "t1",
    artifact_id: "a1",
    // i18n-exempt: test data the server would send, not copy the console shows of its own
    app_title: "Contract review",
    project_id: "p1",
    // i18n-exempt: test data the server would send, not copy the console shows of its own
    folder: "Contract review/Q3",
    title: "Q3",
    status: "draft",
    revision: 1,
    created_by_user_id: "u1",
    created_by_name: "Ada",
    workflow_ids: [],
    workflow_names: [],
    run_count: 0,
    deliverable_count: 0,
    created_at: "2026-12-01T10:00:00Z",
    last_activity_at: "2026-12-01T10:00:00Z",
    state: {},
    state_version: 1,
    scratch_expired_at: null,
    can_continue: true,
    can_delete: true,
    inputs: [],
    deliverables: [],
    runs: [],
    events: [],
    ...overrides,
  };
}

export function appTaskRunFixture(overrides: Partial<AppTaskRun> = {}): AppTaskRun {
  return {
    id: "run1",
    workflow_id: "w1",
    // i18n-exempt: test data the server would send, not copy the console shows of its own
    workflow_name: "Review contract",
    status: "succeeded",
    revision: 1,
    started_by_user_id: "u1",
    started_by_name: "Ada",
    retry_of_run_id: null,
    created_at: "2026-12-01T10:00:00Z",
    ended_at: "2026-12-01T10:01:00Z",
    error_message: null,
    delivery: null,
    delivery_error: null,
    ...overrides,
  };
}
