"""A nudge that keeps the `security` marker honest as the suite grows.

The `security` marker names the platform's refusal tests as a set, so the
security report can *show* the refusals rather than assert they exist (#1417).
A marker only stays a faithful index if new refusal tests actually carry it, and
nothing makes that automatic - a `tenant`-named test written next month would
quietly sit outside `-m security` and outside the report.

So this file draws a keyword net over the suite: any test whose function name or
module name contains `tenant`, `permission`, `budget`, `approval`, `secret` or
`plaintext` must either carry the marker or be named, with a reason, in
`EXEMPT` below. It is a nudge, not a gate on wording - a coincidental match (a
budget *shown* on a dashboard, an approval *notification*) is exempted rather
than mislabelled a refusal, and the exemption records why.

The check is static: it reads the decorators, the class and the module-level
`pytestmark`, rather than collecting the suite. That is deliberate - a
collection-based check sees only the tests collected in the same run, so it
would pass vacuously when this file is run on its own. Static analysis holds
whether the file runs alone or inside `make test`. The trade is that a marker
applied any way other than a literal `pytest.mark.security` decorator or
`pytestmark` assignment is invisible here; the suite applies them exactly those
two ways, and the assertion in `TestTheMarkerIsLive` fails loudly if that stops
being true.
"""

import ast
import tomllib
from pathlib import Path
from typing import NamedTuple

BACKEND_ROOT = Path(__file__).resolve().parent.parent
TESTS_ROOT = BACKEND_ROOT / "tests"

# The net, fixed by #1417. A test whose function or module name contains one of
# these must carry the marker or be exempted.
KEYWORDS = ("tenant", "permission", "budget", "approval", "secret", "plaintext")

# Keyword matches that are not refusal tests: the word is coincidental. Each
# entry is a pytest nodeid mapped to the reason it is not a security test. Kept
# honest by `TestNoStaleExemptions`, which fails if an entry no longer exists or
# no longer matches the net.
EXEMPT: dict[str, str] = {
    "tests/test_audio_duration.py::test_an_ogg_of_more_pages_than_the_budget_is_unknown": "a limit on how many container elements are read, not spend enforcement",
    "tests/test_history_shelf.py::TestRecovery::test_resends_stop_once_the_process_spent_its_budget": "a per-process cap on resends, not spend enforcement",
    "tests/test_history_shelf.py::TestRecovery::test_the_budget_frees_up_as_the_window_moves": "a per-process cap on resends, not spend enforcement",
    "tests/test_agent_runner.py::test_a_poll_asked_after_an_approval_hangs_on_the_saved_answer": "which message a poll belongs to after a resume, not a refusal",
    "tests/test_room_message_frames.py::TestHearingTheRoom::test_an_answered_approval_is_drawn_answered_by_whoever_answered": "relays who answered an approval to a room's sockets, not a refusal",
    "tests/test_agent_runner.py::TestTheBrowsersStepModel::test_the_approval_reviewers_model_is_resolved_beside_the_run_reviewers": "resolves a model profile, not a refusal",
    "tests/test_steering.py::test_a_correction_before_an_approval_park_is_kept_once_across_the_resume": "where a correction lands around an approval park, not a refusal",
    "tests/test_record_drafts.py::TestThePromptFitsARun::test_properties_past_half_the_budget_are_left_out_and_counted": "a prompt's size limit, not spend enforcement",
    "tests/test_run_state.py::TestWaitingForTheUser::test_approvals_inbox_and_due_tasks_are_listed_in_the_person_s_day": "lists what waits on a person in their day, not an approval refusal",
    "tests/test_platform_describers.py::test_a_plan_names_the_steps_its_approval_will_stand_in_for": "describes a plan card, not a refusal",
    "tests/test_parked_runs.py::TestDecidingInTheWebChat::test_a_run_no_longer_parked_at_the_claim_is_left_to_the_approval_service": "routing a decision on a run that moved on, not a refusal - the keyword is coincidental",
    "tests/test_bootstrap.py::TestMemoryMaintenance::test_configures_a_separate_model_and_preserves_the_role_budget": "preserves an existing configuration value, not a budget refusal",
    "tests/test_completion_check.py::TestWhatTheJudgeReads::test_an_answer_within_the_budget_is_read_whole": "a judge's input size limit, not spend enforcement",
    "tests/test_artifact_scan.py::test_a_part_after_the_budget_is_spent_is_skipped_unless_empty": "a pattern scan's size limit, not spend enforcement",
    "tests/test_artifact_scan.py::test_a_binary_resource_is_not_read_and_spends_no_budget": "a pattern scan's size limit, not spend enforcement",
    "tests/test_budget_cutoff.py::test_a_provider_error_books_nothing": "spend booking after a cut-off request, not spend enforcement",
    "tests/test_budget_cutoff.py::test_a_normal_request_books_as_before": "spend booking after a cut-off request, not spend enforcement",
    "tests/test_budget_cutoff.py::test_a_cancel_before_anything_was_sent_books_nothing": "spend booking after a cut-off request, not spend enforcement",
    "tests/test_completion_check.py::TestTheCapability::test_it_is_registered_without_tools_or_a_secret": "registration metadata, not a secret or its handling",
    "tests/test_require_verification.py::TestTheCapability::test_it_is_registered_without_tools_or_a_secret": "registration metadata, not a secret or its handling",
    "tests/test_run_counts_resume.py::TestWhatAParkRecords::test_a_tool_budget_and_a_loop_window_are_stored_with_them": "per-tool call-cap bookkeeping and shape, not a refusal",
    "tests/test_run_limits.py::TestTheCapability::test_a_budget_below_one_is_refused": "publish-time validation of a call cap, not an authorization refusal",
    "tests/test_run_limits.py::TestTheCapability::test_it_is_registered_without_tools_or_a_secret": "registration metadata, not a secret or its handling",
    "tests/test_run_limits.py::TestToolBudgets::test_a_budget_is_off_until_it_is_set": "per-tool call-cap bookkeeping and shape, not a refusal",
    "tests/test_run_limits.py::TestToolBudgets::test_a_budget_follows_the_tool_across_a_rename": "per-tool call-cap bookkeeping and shape, not a refusal",
    "tests/test_run_limits.py::TestPublishing::test_a_budget_on_an_unknown_tool_is_refused_naming_the_id": "publish-time validation of a call cap, not an authorization refusal",
    "tests/test_run_limits.py::TestPublishing::test_a_budget_on_a_tool_the_agent_has_publishes": "publish-time validation of a call cap, not an authorization refusal",
    "tests/test_run_limits.py::TestPublishing::test_a_budget_on_a_tool_of_a_switched_off_capability_is_refused": "publish-time validation of a call cap, not an authorization refusal",
    "tests/test_run_limits.py::test_the_harness_fields_budgets_carry_still_have_the_shape_we_read": "per-tool call-cap bookkeeping and shape, not a refusal",
    "tests/test_run_limits.py::test_per_tool_budgets_are_edited_with_the_tool_budget_widget": "per-tool call-cap bookkeeping and shape, not a refusal",
    "tests/test_mobile_microphone_permission.py::test_microphone_purpose_is_present_in_the_shipped_app_and_generator": "native microphone purpose metadata consistency, not a runtime authorization decision",
    "tests/test_mobile_microphone_permission.py::test_microphone_purpose_is_translated_in_every_existing_native_locale": "native purpose-string localization coverage, not a runtime authorization decision",
    "tests/test_platform_describers.py::test_invalid_nested_eval_references_do_not_break_the_approval_card": "malformed display-reference handling, not permission to decide the approval",
    "tests/test_matrix_adapter.py::TestPrompts::test_an_approval_is_numbered_in_its_thread": "numbered prompt rendering, not an authorization decision or refusal",
    "tests/test_platform_mcp_disclosure.py::test_large_run_history_preserves_the_real_pending_approval_contract": "preserves pending-call metadata in a bounded response, not an approval authorization refusal",
    "tests/test_platform_mcp_disclosure.py::test_large_pending_approvals_keep_bounded_identities_and_a_full_console_review_link": "bounds pending-call payloads and hands full review to the console, not an approval decision",
    "tests/api/test_workflow_run_routes.py::TestNodesRoute::test_an_approval_step_says_who_decided_and_when": "decision metadata serialization, not an authorization refusal",
    "tests/test_sandbox_workspace.py::TestRecordedTaskWorkspace::test_reading_undo_permissions_never_opens_a_provider_client": "authorized metadata reads must not create a provider client; no access refusal",
    "tests/test_coverage_edges.py::TestRunNotifications::test_a_budget_stop_hands_its_limit_and_spend_to_the_notification": "budget notification values, not spend enforcement",
    "tests/test_notification_params.py::test_a_budget_stop_hands_over_its_numbers_and_none_of_the_rest": "budget notification allowlist, not spend enforcement",
    "tests/test_notification_params.py::test_a_department_s_budget_stop_names_the_department": "budget notification wording, not spend enforcement",
    "tests/test_notification_params.py::test_worded_budget_rows_do_not_expose_legacy_budget_params": "budget notification backward compatibility, not spend enforcement",
    "tests/test_notification_params.py::test_an_approval_request_hands_over_only_the_agent_name": "approval notification allowlist, not an authorization refusal",
    "tests/test_notification_params.py::test_a_workflow_approval_hands_over_its_title_and_a_step_s_own_notice_nothing": "workflow approval notification allowlist, not an authorization refusal",
    "tests/test_notification_params.py::test_an_approval_parked_in_a_workflow_also_names_the_workflow": "approval notification wording params, not an authorization refusal",
    "tests/test_notification_content_policy.py::TestDegradePresentation::test_full_when_holds_approvals_decide": "inbox presentation when the decide permission is already known, not the refusal itself",
    "tests/test_notification_content_policy.py::TestDegradePresentation::test_ctx_adapter_uses_approvals_decide": "maps a principal onto presentation, not an authorization refusal",
    "tests/test_workflow_agent_node.py::test_an_approval_or_an_answer_tells_nobody_about_a_question": "which parked state sends a question notice, not an authorization refusal",
    "tests/test_authoring_fields.py::TestSet::test_a_tool_approval_set_back_to_none_is_removed": "undoing a tightened tool approval restores the spec, no refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_an_answered_or_ended_question_wakes_its_owning_step": "'approval' names the wake module; an accepted question continuation, not an authorization refusal",
    "tests/test_workflow_run_status.py::test_a_question_is_visible_beside_running_approval_and_retry_siblings": "'approval' names a waiting status; severity reporting, not an authorization refusal",
    "tests/integration/test_artifact_log_bindings.py::TestReading::test_the_lines_are_cut_to_the_pages_byte_budget": "'budget' names the page's byte allowance for log lines, a size cut, not a spend cap or a refusal",
    "tests/integration/test_artifact_log_bindings.py::TestBesideATable::test_the_byte_budget_is_shared_fairly_between_a_table_and_a_log": "'budget' names the page's byte allowance for log lines, a size cut, not a spend cap or a refusal",
    "tests/integration/test_workflow_approval_metrics_migration.py::test_an_existing_request_reads_unmeasured": "'approval' names the approval step's stored column the migration adds, not an authorization refusal",
    "tests/integration/test_workflow_approval_metrics_migration.py::test_the_ratio_stays_between_zero_and_one": "'approval' names the approval step's stored column the migration adds, not an authorization refusal",
    "tests/integration/test_workflow_approval_metrics_migration.py::test_the_downgrade_drops_the_column_and_keeps_the_request": "'approval' names the approval step's stored column the migration adds, not an authorization refusal",
    "tests/integration/test_workflow_approval_proposal_migration.py::test_an_existing_request_reads_as_a_plain_one_after_the_upgrade": "'approval' names the approval step's stored columns the migration adds, not an authorization refusal",
    "tests/integration/test_workflow_approval_proposal_migration.py::test_the_format_takes_only_text_or_markdown": "'approval' names the approval step's stored columns the migration adds, not an authorization refusal",
    "tests/integration/test_workflow_approval_proposal_migration.py::test_the_downgrade_drops_the_columns_and_keeps_the_request": "'approval' names the approval step's stored columns the migration adds, not an authorization refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_the_counts_and_rates_of_a_step": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_time_to_decide_quantiles_count_decided_requests_only": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_the_edit_ratio_distribution": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_a_ratio_on_a_bucket_bound_falls_in_the_lower_bucket": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_each_step_reports_its_own": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_a_request_decided_before_the_ratio_existed_is_not_counted_as_unchanged_edits": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheFiguresOfAStep::test_a_step_no_longer_in_the_workflow_is_named_by_nothing": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestWhatIsLeftOut::test_a_request_outside_the_window_is_left_out": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestWhatIsLeftOut::test_a_workflow_with_no_approvals_reports_zeros": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheDaySeries::test_the_day_series_counts_each_outcome": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestThePerWorkflowLevel::test_each_workflow_reports_its_own_and_only_the_visible_ones": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheOrganizationSummary::test_the_summary_adds_up_every_visible_workflow": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheOrganizationSummary::test_the_five_busiest_come_first": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_approval_stats.py::TestTheOrganizationSummary::test_the_window_is_whole_utc_days": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_workflow_exposures.py::TestOutlook::test_a_message_refused_by_runs_waiting_for_approval_is_skipped_and_audited": "'approval' names a run waiting for a human approval step; the message is skipped as a workflow rule, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_stored_output_from_before_validates": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_stored_config_from_before_validates": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_proposal_over_the_limit_is_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_an_unknown_format_is_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_label_over_80_characters_is_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_the_proposal_limit_is_the_long_text_limit": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_stored_config_and_output_from_before_choices_validate": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_choice_id_in_the_pattern_is_accepted": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_choice_id_outside_the_pattern_or_reserved_is_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_choice_label_of_the_wrong_length_is_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_choice_label_of_40_characters_is_accepted": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_choice_takes_no_unknown_field": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_five_choices_are_accepted_and_six_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_two_choices_with_one_id_are_refused": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_without_choices_the_ports_are_the_static_ones": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_with_choices_the_ports_are_in_each_choice_then_rejected": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_the_definition_keeps_exclusive_branches_and_registers_its_ports": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_an_approval_with_a_choice_leaves_by_it": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_an_approval_without_a_choice_leaves_by_approved": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_human_approval_contract.py::test_a_rejection_and_an_expiry_leave_by_rejected_whatever_the_choice": "'approval' names the approval step's config and output shapes; a schema check on input, not an authorization refusal",
    "tests/test_workflow_html_parse.py::test_a_matchs_markup_is_closed_where_its_node_budget_ends": "'budget' names the parser's node and length allowance, a size cut, not a spend cap or a refusal",
    "tests/test_workflow_html_parse.py::test_a_string_over_the_budget_is_cut_inside_its_open_tags": "'budget' names the parser's node and length allowance, a size cut, not a spend cap or a refusal",
    "tests/test_workflow_html_parse.py::test_a_string_that_exactly_fills_the_budget_ends_the_markup": "'budget' names the parser's node and length allowance, a size cut, not a spend cap or a refusal",
    "tests/test_workflow_input_schema.py::test_diagnostic_byte_budget_uses_utf8_and_reserves_its_marker": "'budget' names encoded diagnostic size and its truncation marker, not a spend cap or authorization refusal",
    "tests/test_workflow_mcp_call.py::TestIdempotencyKey::test_a_keyed_call_lists_the_tools_even_without_approval": "'approval' names a tool's approval flag in a listing, no gate is exercised",
    "tests/test_workflow_stats_window.py::test_an_approval_after_the_window_is_left_out_not_a_failure": "'approval' names the approval step whose outcomes are counted, a report and not a refusal",
    "tests/integration/test_artifact_data.py::TestTheDeadline::test_a_page_past_its_budget_answers_timeout_and_commits": "'budget' names a live page's read deadline, answered as a timeout, not a spend cap or a refusal",
    "tests/integration/test_virtual_table_links.py::test_read_bound_never_loads_linked_cells_past_the_budget": "'budget' names the bound reader's byte allowance, a size limit, not a spend cap or a refusal",
    "tests/integration/test_virtual_table_records.py::test_read_bound_stops_at_the_byte_budget_measured_on_shaped_records": "'budget' names the bound reader's byte allowance, a size limit, not a spend cap or a refusal",
    "tests/integration/test_virtual_table_records.py::test_read_bound_does_not_fetch_rows_past_the_budget": "'budget' names the bound reader's byte allowance, a size limit, not a spend cap or a refusal",
    "tests/test_logfire_redaction.py::test_a_route_with_nothing_secret_in_its_path_keeps_its_arguments": "a span with no secret-bearing address keeps its arguments, the redaction's complement",
    "tests/test_logging.py::TestSecretPaths::test_an_address_with_nothing_secret_in_it_is_left_alone": "an address with no credential segment is left alone, the redaction's complement",
    "tests/integration/test_workflow_error_foreach.py::test_an_approval_inside_an_iteration_resumes_that_iteration": "an approval resuming a loop iteration, not a refusal",
    "tests/test_workflow_node_guards.py::TestHttpConfig::test_a_step_without_a_credential_has_no_secret_to_check": "no credential configured means nothing to check, not a refusal",
    "tests/test_e2b_desktop.py::test_the_desktop_uses_the_tenants_key_and_releases_its_session": "explicit E2B key wiring and desktop cleanup, no caller refusal",
    "tests/test_platform_mcp_tools.py::TestConfiguredDrafts::test_an_explicit_null_clears_a_binding_secret_reference": "serializes a nullable UUID reference in a JSONB spec, no credential read or authorization refusal",
    "tests/test_generated_media.py::TestTheRetentionSweep::test_no_batch_starts_once_the_time_budget_is_spent": "the sweep's time budget, not a spending budget, no refusal",
    "tests/test_mcp_connections.py::TestStartingOutlooksConsent::test_the_consent_url_is_the_tenants_and_asks_for_mail_only": "'tenant' is the Azure tenant whose endpoints Outlook's consent uses, not tenancy",
    "tests/test_mcp_connections.py::TestStartingOutlooksConsent::test_the_staged_grant_carries_the_tenants_token_endpoint": "'tenant' is the Azure tenant whose token endpoint is staged, not tenancy",
    "tests/test_microsoft_oauth.py::test_the_endpoints_are_the_tenants": "'tenant' is the Azure tenant in Microsoft's endpoint URLs, not tenancy",
    "tests/test_teams_channel.py::TestRegisteringABot::test_a_teams_bot_carries_its_app_and_tenant_and_is_a_webhook_bot": (
        "'tenant' is the Azure tenant id a Teams bot is registered with, not tenancy"
    ),
    "tests/test_agent_realtime.py::test_azure_builds_from_the_azure_secret_with_the_deployment_name": "builds a client from a secret of the right kind, no refusal",
    "tests/test_agent_voice.py::test_a_voice_agent_resolves_approvals_inline": "assembly wiring of the inline approval handler, no refusal",
    "tests/integration/test_channel_prompts.py::test_an_approval_prompt_must_name_its_approval": "a table check constraint on a prompt row, no refusal of a caller",
    "tests/test_ask_user.py::test_a_parked_question_s_step_waits_for_an_answer_and_any_other_for_approval": "the stored step status a parked call reads, no refusal",
    "tests/test_channel_prompts.py::TestOffering::test_each_approval_and_each_question_is_its_own_message": "what a chat is offered, display, no refusal",
    "tests/test_channel_prompts.py::TestOffering::test_an_offered_approval_says_what_the_tool_said_about_its_call": "the sentence a chat's approval card shows, display, no refusal",
    "tests/test_discord_adapter.py::TestPrompts::test_an_approval_is_buttons_and_a_press_takes_them_off": "how a prompt is drawn and cleared on Discord, display, no refusal",
    "tests/test_agent_runner.py::TestParkedQuestions::test_a_question_parked_beside_an_approval_is_declined_when_it_resumes": "a question's resume answer beside an approval, no refusal",
    "tests/test_agent_runner.py::TestParkedQuestions::test_a_question_declined_beside_an_approval_is_recorded_as_declined": "a declined question recorded beside an approval, no refusal",
    "tests/api/test_platform_routes.py::TestEveryPlatformRouteIsGuarded::test_every_gated_route_is_named_in_the_permission_table": "meta test that the CALLS gate fixture is complete, no runtime refusal",
    "tests/integration/test_virtual_table_retention.py::test_a_smaller_table_sweep_budget_leaves_the_remainder_for_the_next_pass": "retention sweep batch budget, not a security refusal, keyword coincidental",
    "tests/integration/test_virtual_table_retention.py::test_the_table_sweep_budget_scales_with_the_write_rate_and_member_count": "retention sweep batch budget, not a security refusal, keyword coincidental",
    "tests/integration/test_virtual_table_retention.py::test_an_organizations_active_member_count_reaches_the_sweep_budget": "retention sweep batch budget, not a security refusal, keyword coincidental",
    "tests/integration/test_virtual_table_retention.py::test_the_member_count_actually_queried_is_what_the_budget_is_sized_by": "retention sweep batch budget, not a security refusal, keyword coincidental",
    "tests/integration/test_virtual_table_retention.py::test_a_deactivated_members_membership_does_not_count_toward_the_budget": "retention sweep batch budget, not a security refusal, keyword coincidental",
    "tests/api/test_platform_routes.py::TestEveryPlatformRouteIsGuarded::test_the_permission_table_has_no_stale_entries": "meta test of gate-fixture hygiene, no runtime refusal",
    "tests/api/test_platform_routes.py::TestPermissionIntrospectionIsOpenToEveryMember::test_every_role_can_read_its_own_permissions": "permission introspection is open to every role, no refusal",
    "tests/api/test_platform_routes.py::TestReadingWhatARunIsParkedOn::test_the_parked_calls_come_back_with_the_approval_to_decide": "reads parked approvals for an authorized caller, display/read",
    "tests/api/test_run_export_routes.py::TestTheFiltersReachTheService::test_approval_filters_arrive_as_named": "query filters reach the service, plumbing, no refusal",
    "tests/integration/test_agent_trigger_schema.py::TestTheEventShapeRejectsABadRow::test_a_polled_event_trigger_with_no_secret_is_accepted": "the valid polled shape is accepted, schema accept-complement",
    "tests/integration/test_audit_hash_chain.py::TestTheDeploymentChain::test_a_tenant_less_write_chains_and_verifies": "a deployment-wide (tenant-less) audit chain verifies, functionality, keyword coincidental",
    "tests/integration/test_deletion_reconciliation.py::TestDeletingAUser::test_deleting_a_member_promotes_their_private_secret_to_the_org": "deleting a member promotes their private secret to the org, reconciliation, no refusal",
    "tests/integration/test_platform_flows.py::TestTheListingCarriesThePublishedCap::test_a_version_with_no_budget_block_answers_null": "a version with no budget block reports a null cap, listing, no refusal",
    "tests/integration/test_platform_flows.py::TestTheOrganizationsSecrets::test_a_deleted_secret_is_gone_and_a_second_delete_says_so": "delete is idempotent (a second delete returns False), CRUD, no refusal",
    "tests/integration/test_platform_flows.py::TestTheOrganizationsSecrets::test_deleting_the_organization_takes_its_secrets_with_it": "deleting the organization cascades its secrets, lifecycle, no refusal",
    "tests/test_coding_agent.py::TestConfiguringIt::test_a_binding_with_no_secret_builds_without_a_key": "the capability builds with no secret bound, construction, no refusal",
    "tests/integration/test_platform_flows.py::TestTheOrganizationsSecrets::test_several_secrets_resolve_in_one_query": "batch resolves several secrets for a run, query feature, no refusal",
    "tests/integration/test_admin_org_owner.py::TestTheDetail::test_it_carries_the_members_owner_budget_and_size": "reads the budget onto an admin's page, display, no refusal",
    "tests/test_media_offload.py::TestTheBytesHaveALifetime::test_the_tenant_s_media_is_removed_with_the_tenant": "a teardown removing a prefix, not a refusal - the isolation case beside it carries the marker",
    "tests/test_office_convert.py::test_setup_that_drags_comes_out_of_the_conversion_budget": "a conversion deadline, not a spend budget or a refusal - the keyword is coincidental",
    "tests/test_attachment_parsers.py::TestOdfSpaceBudgetIsSpentOnKeptText::test_kept_text_still_shares_one_space_budget": "a parser's space allowance, not a spend budget or a refusal - the keyword is coincidental",
    "tests/test_codeql_workflow.py::test_the_upload_permission_is_scoped_to_the_analysing_job": "a GitHub Actions permission in a workflow file, not a runtime refusal",
    "tests/test_deploy_queue_workflow.py::TestItCancelsAndReportsAndNothingElse::test_it_acts_only_on_a_run_that_is_waiting_for_an_approval": "'approval' names a GitHub environment gate a workflow cancels past, not a runtime refusal",
    "tests/test_capability_contracts.py::TestDocumentationSecret::test_a_capability_needing_no_secret_gets_none": "picks a stand-in value for a documentation stub, no runtime secret",
    "tests/test_capability_contracts.py::TestDocumentationSecret::test_a_conditional_secret_the_default_config_does_not_need_gets_none": "picks a stand-in value for a documentation stub, no runtime secret",
    "tests/test_capability_contracts.py::TestDocumentationSecret::test_a_non_api_key_secret_gets_no_stand_in": "picks a stand-in value for a documentation stub, no runtime secret",
    "tests/integration/test_notification_center.py::TestMandatoryEvents::test_a_metered_mandatory_write_within_budget_still_writes": "'budget' names the rate-limit allowance, not a spend cap; a write within it succeeds, no refusal",
    "tests/integration/test_notification_center.py::TestMandatoryEvents::test_a_burst_past_the_budget_coalesces_into_one_row": "'budget' names the same rate-limit allowance; a burst past it is coalesced rather than refused",
    "tests/integration/test_notification_center.py::TestListInboxPagination::test_a_fully_gated_backlog_exhausts_its_fetch_budget": "'budget' names the pagination fetch-round bound, not a spend cap; no refusal",
    "tests/test_mcp_connections.py::TestProbeErrors::test_a_session_past_the_handshake_budget_is_a_timeout": "'budget' names the MCP probe's time limit, not a spend cap; a timeout, no refusal",
    "tests/test_mcp_connections.py::TestProbeErrors::test_a_callers_budget_reaches_the_transport_and_the_refusal": "'budget' names the MCP probe's time limit, not a spend cap; a timeout, no refusal",
    "tests/test_mcp_connections.py::TestProbeErrors::test_a_connect_timeout_names_the_connect_budget": "'budget' names the MCP probe's connect time limit, not a spend cap; a timeout, no refusal",
    "tests/integration/test_notification_delivery.py::TestRenderDispatch::test_budget_exceeded_renders_its_own_key_unchanged": "'budget' names the notification event type (budget_exceeded), not a spend cap; renders successfully, no refusal",
    "tests/integration/test_table_fill_notices.py::test_a_column_its_budget_stops_sends_the_budget_notice_alone": "which notices a stopped column fill sends, not spend enforcement",
    "tests/integration/test_table_fill_notices.py::test_a_budget_stop_still_reports_the_cells_that_failed_before_it": "which notices a stopped column fill sends, not spend enforcement",
    "tests/integration/test_platform_work.py::test_the_parts_of_a_bill_add_up_to_what_the_budget_is_held_to": "the dashboard's cost parts against the spend figure, no cap checked",
    "tests/test_capability_contracts.py::TestDocumentationSecret::test_an_unconditional_api_key_secret_gets_a_probe_value": "picks a stand-in value for a documentation stub, no runtime secret",
    "tests/test_embedding_resolution.py::TestCredentialDegradation::test_a_deleted_secret_degrades_to_no_key": "a missing secret degrades to no key rather than refusing, availability",
    "tests/test_embedding_resolution.py::TestCredentialDegradation::test_a_secret_of_the_wrong_kind_degrades": "a wrong-kind secret degrades to no key rather than refusing, availability",
    "tests/test_mcp_connections.py::TestMcpConnectionService::test_a_pre_registered_public_client_needs_no_secret": "a public client with no secret is the accepted path, accept-complement",
    "tests/integration/test_usage_stats_sql.py::TestPendingApprovals::test_counts_the_callers_parked_runs_not_their_approvals": "counts the caller's parked runs for the dashboard, reporting, no refusal",
    "tests/integration/test_vault_usage_batch.py::test_it_groups_agents_by_the_secret_their_draft_binds": "groups agents using each secret, usage query, no refusal",
    "tests/integration/test_vault_usage_batch.py::test_no_secret_ids_asks_nothing": "empty secret-id input returns empty, edge case, no refusal",
    "tests/integration/test_vault_usage_batch.py::test_the_same_secret_bound_twice_counts_the_agent_once": "dedups an agent that binds a secret twice, usage query, no refusal",
    "tests/test_agent_chat.py::TestWhatTheTurnCost::test_an_agent_whose_budget_block_names_no_amount_has_no_cap": "reports no cap when the budget names no amount, reporting, no refusal",
    "tests/test_agent_chat.py::TestWhatTheTurnCost::test_an_agent_with_no_budget_block_reports_no_cap_of_its_own": "reports no agent cap when the budget block is absent, reporting, no refusal",
    "tests/test_agent_observability.py::TestInstrumentation::test_a_secret_deleted_after_publish_leaves_the_agent_running": "a deleted tracing secret degrades gracefully, resilience, no refusal/masking",
    "tests/test_agent_session.py::TestTellingThePersonWhoLeft::test_a_turn_that_parked_on_an_approval_says_nothing_more": "a parked turn sends no away notice; notification wording, no approval decision",
    "tests/test_agent_session.py::TestATurnThatDidNotFinish::test_a_budget_stop_says_why_the_answer_stopped": "surfaces an error frame explaining the budget stop, display, no enforcement",
    "tests/test_agent_spec_and_factory.py::TestBudgetComposition::test_an_agent_with_no_budget_under_an_uncapped_org_is_unlimited": "no budget under an uncapped org yields no limit, config, no refusal",
    "tests/test_agent_spec_and_factory.py::TestSpecContract::test_an_mcp_binding_stored_before_per_tool_approval_dumps_unchanged": "a stored binding re-dumps byte for byte, compatibility, no refusal",
    "tests/test_agent_spec_and_factory.py::TestSpecContract::test_per_tool_mcp_approval_is_stored_sorted_and_only_where_decided": "how per-tool approval is serialized, format, no refusal",
    "tests/test_agent_spec_and_factory.py::TestBudgetComposition::test_budgets_are_decimal_not_float": "budgets are stored as exact Decimal, precision, no refusal",
    "tests/test_agent_templates.py::TestWhatAManifestMayCarry::test_a_budget_that_is_not_a_number_is_dropped_rather_than_guessed": "a non-numeric template budget is dropped, manifest parsing, no security refusal",
    "tests/test_capability_edges.py::TestFactoryHelpers::test_a_float_budget_becomes_an_exact_decimal": "a float budget becomes an exact Decimal, precision helper, no refusal",
    "tests/test_channel_live_reply.py::TestAnEmptyAnswerTellsItsReasonsApart::test_a_budget_stop_says_the_ceiling_was_hit_not_approval": "picks the budget-stop message over approval wording, display, no enforcement",
    "tests/test_channel_live_reply.py::TestAnEmptyAnswerTellsItsReasonsApart::test_an_answer_empty_for_any_other_reason_does_not_claim_approval": "an empty answer does not falsely claim approval or budget, message text, no enforcement",
    "tests/test_config.py::TestStoreTls::test_a_plaintext_redis_url_carries_no_tls_parameters": "a plaintext redis URL carries no TLS params, config, keyword coincidental",
    "tests/test_config.py::TestStoreTls::test_both_urls_are_plaintext_by_default": "store URLs are plaintext by default, config default, keyword coincidental",
    "tests/test_attachments.py::TestThePerTurnTextBudget::test_text_past_the_turn_budget_is_truncated_and_said_once": "a per-turn character budget truncates pasted attachment text, text limit, not spend",
    "tests/test_conversation_search.py::TestWhatARenderedTranscriptCosts::test_the_first_turn_is_written_even_when_it_alone_blows_the_budget": "the first turn is written past the character budget, text limit, not spend",
    "tests/test_conversation_search.py::TestWhatARenderedTranscriptCosts::test_the_window_stops_at_the_budget_and_reports_where": "a character budget bounds transcript rendering, text limit, not a spend budget",
    "tests/test_coverage_edges.py::TestRunNotifications::test_a_tried_case_still_asks_for_an_approval": "an approval notification is still sent, not a refusal",
    "tests/test_coverage_edges.py::TestRunNotifications::test_a_budget_stop_is_reported_with_the_reason_it_gave": "a budget-stop notification carries reason and scope, notification, no enforcement",
    "tests/test_email_smtp_provider.py::test_tls_off_is_plaintext_whatever_the_mode_says": "TLS-off SMTP is plaintext regardless of mode, config, keyword coincidental",
    "tests/test_email_smtp_provider.py::test_tls_off_sends_plaintext_and_never_upgrades": "TLS-off SMTP stays plaintext and never upgrades, config, keyword coincidental",
    "tests/test_embed_frames.py::TestATurnThatProducedNoWords::test_a_run_stopped_by_its_budget_says_so": "the embed shows a usage-limit message for a budget stop, display, no enforcement",
    "tests/test_ingestion_embedding_key.py::TestWhenTheChosenKeyCannotBeUsed::test_a_secret_of_the_wrong_kind_says_which_collection_chose_it": "a wrong-kind ingestion key raises a config error naming the collection, diagnostics, no security boundary",
    "tests/test_mcp_connection_repo.py::TestListOauthConnections::test_the_sweep_reads_the_whole_deployment_rather_than_one_tenant": "the OAuth sweep is intentionally deployment-wide, not tenant-scoped, health query",
    "tests/test_mcp_connections.py::TestGithubPortalOAuth::test_a_start_without_a_stored_secret_is_a_clean_4xx_not_a_500": "a missing secret yields a clean 4xx and no row, error robustness, no security boundary",
    "tests/test_model_profiles.py::TestAnEndpointOfItsOwn::test_a_keyless_profile_resolves_with_no_secret_at_all": "a keyless model profile resolves with no secret, feature, no refusal",
    "tests/test_notifications.py::TestApprovalRequested::test_an_agent_can_send_approvals_only_to_whoever_asked": "the approval alert routes to the initiator only, audience routing, no refusal",
    "tests/test_notifications.py::TestApprovalRequested::test_many_approvals_parked_at_once_fit_the_occurrence_id_column": "a hashed occurrence id fits the notifications column at scale, storage correctness, no refusal",
    "tests/test_notifications.py::TestApprovalRequested::test_the_occurrence_id_is_the_approval_not_the_run": "the notification dedup key is keyed on the approval id, occurrence-id correctness, no refusal",
    "tests/test_notifications.py::TestBudgetExceeded::test_an_agent_can_silence_its_own_budget_alert": "a disabled budget alert sends nothing, alert config, no refusal",
    "tests/test_notifications.py::TestEveryLinkNamesItsOrganization::test_the_approval_alert_names_the_runs_organization": "the approval alert link names the run's org, deep-link feature, no refusal",
    "tests/test_notifications.py::TestEveryLinkNamesItsOrganization::test_the_budget_alert_names_the_runs_organization": "the budget alert link names the org, deep-link feature, no refusal",
    "tests/test_notifications.py::TestWhereAnAlertSends::test_the_approval_alert_addresses_the_queue_not_the_builder": "the approval alert links to the queue not the agent editor, link correctness, no refusal",
    "tests/test_rag_parent_context.py::TestAssemblingAPassage::test_the_match_is_never_shortened_however_small_the_budget": "'budget' names the parent-context character cap, not a spend budget; a size bound, no refusal",
    "tests/test_rag_parent_context.py::TestAssemblingAPassage::test_a_chunk_too_big_for_the_budget_stops_its_direction": "'budget' names the parent-context character cap, not a spend budget; a size bound, no refusal",
    "tests/test_rag_parent_context.py::TestExpandingResults::test_the_per_search_budget_is_shared_and_stops_expansion": "'budget' names the per-search parent-context character cap, not a spend budget; a size bound, no refusal",
    "tests/test_sandbox_workspace.py::TestDrawingAHostsImages::test_the_budget_bounds_a_page_of_photographs": "a thumbnail budget bounds image reads, resource limit, not a spend budget",
    "tests/test_sandbox_workspace.py::TestDrawingAHostsImages::test_the_budget_goes_to_the_first_workspaces_listed": "thumbnail fetch budget ordering, not a spend budget",
    "tests/test_services_organizations.py::TestOrganizationService::test_a_new_team_org_starts_with_the_default_monthly_budget": "a new team org gets the default monthly budget, default config, no refusal",
    "tests/test_services_organizations.py::TestOrganizationService::test_a_personal_org_starts_with_the_default_monthly_budget": "a personal org gets the default monthly budget, default config, no refusal",
    "tests/test_services_organizations.py::TestOrganizationService::test_the_default_budget_can_be_disabled": "the default budget can be disabled, config, no refusal",
    "tests/test_services_organizations.py::TestOrganizationService::test_whoever_decides_approvals_lets_routines_trust_their_agent_and_it_is_audited": "the permitted side of the routine trust switch; its refusal is marked separately",
    "tests/test_stats.py::TestTheComposedAnswer::test_org_scope_carries_active_users_and_no_approvals_count": "org-scope stats carry active users, not the approvals count, reporting, no refusal",
    "tests/test_stats.py::TestTheComposedAnswer::test_own_scope_carries_the_approvals_count_and_no_member_table": "own-scope stats carry the approvals count, reporting, no refusal",
    "tests/test_subagent_nested_resume.py::TestWhatADelegateSpentBeforeItParked::test_an_unpriced_segment_before_the_approval_still_marks_the_row": "cost accounting marks a partial floor when a delegate parked at an approval, accounting precision, no refusal",
    "tests/test_usage_report.py::TestHowMuchOfTheMonthIsGone::test_the_share_of_the_budget_spent": "computes the budget percent for the report, reporting, no refusal",
    "tests/test_usage_report.py::TestTheFrameAChatReads::test_the_budget_share_travels_with_it": "the usage frame carries the budget percent, display, no refusal",
    "tests/test_usage_report.py::TestTheLineAChannelCarries::test_no_cap_means_no_budget_clause_rather_than_a_zero": "no cap means no budget clause in the footer, display, no refusal",
    "tests/test_usage_report.py::TestTheLineAChannelCarries::test_the_budget_share_is_named_when_there_is_a_cap": "the footer names the budget share, display, no refusal",
    "tests/test_usage_report.py::TestWhenAChannelSaysIt::test_near_limit_speaks_once_the_budget_is_close": "near-limit reporting threshold, reporting, no refusal",
    "tests/test_vault.py::TestRotation::test_a_secret_sealed_under_the_old_master_key_survives_a_real_rotation": "a secret survives a real master-key rotation, rotation correctness, no refusal",
    "tests/test_vault.py::TestRotation::test_rewrap_preserves_the_secret": "rewrap preserves the secret across a version bump, rotation round-trip, no refusal",
    "tests/test_web_search.py::TestConfiguration::test_a_keyless_method_publishes_without_a_secret": "a keyless web-search method needs no secret, conditional requirement, no refusal",
    "tests/test_liteparse_office_timeout.py::test_the_conversion_and_parse_share_one_timeout_budget": "a conversion/parse time budget, not a spend budget, no refusal",
    "tests/test_workflow_execution_approval_wake.py::TestTheLockedReRead::test_a_node_dispatched_by_the_other_wake_meanwhile_gets_no_row": "'approval' names the module; a wake skipping a node that moved on under the lock is sequencing, not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestTheLockedReRead::test_a_node_now_waiting_on_another_agent_run_gets_no_row": "'approval' names the module; a wake skipping a node that moved on under the lock is sequencing, not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestTheLockedReRead::test_a_run_that_ended_meanwhile_gets_no_row": "'approval' names the module; a wake skipping a node that moved on under the lock is sequencing, not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_no_node_run_waiting_on_this_agent_run_is_a_no_op": "the ordinary case - a decision unrelated to any workflow - is a no-op, not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_a_node_run_no_longer_waiting_is_left_alone": "a node run already moved on is left alone, idempotence, no refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_a_run_that_no_longer_exists_is_a_no_op": "a vanished run makes the wake a no-op, defensive handling, no refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_a_waiting_node_run_gets_a_fresh_outbox_row": "the happy path - a decided approval wakes its parked node - not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_a_race_with_the_reconciler_backstop_is_swallowed": "a duplicate-dispatch race is swallowed via the unique index, concurrency correctness, no refusal",
    "tests/test_workflow_execution_budget.py::TestAccumulate::test_adds_cost_onto_the_running_total": "cost summation, accounting, no refusal",
    "tests/test_workflow_execution_budget.py::TestAccumulate::test_a_partial_cost_flags_the_run": "cost summation, accounting, no refusal",
    "tests/test_workflow_execution_budget.py::TestAccumulate::test_an_exact_cost_never_unflags_an_already_partial_run": "cost summation, accounting, no refusal",
    "tests/test_workflow_execution_facade.py::TestStart::test_a_real_run_reads_the_published_versions_graph_and_budget": "the happy path - a version's pinned budget cap is copied onto the new run - not a refusal",
    "tests/integration/test_workflow_run_dispatch.py::TestWaits::test_an_expired_approval_wakes_its_node_and_the_node_fails": "an expired approval ends the parked workflow node instead of stranding it, recovery, not a refusal",
    "tests/integration/test_workflow_run_repo.py::TestStaleApprovalWaits::test_finds_a_node_run_whose_blocking_approval_was_decided": "the happy path - the backstop finds a decided approval to redispatch - not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_another_pending_approval_on_the_same_run_defers_the_outbox_insert": "'approval' names a parked agent run's decisions; waiting for the last one is sequencing, not a refusal",
    "tests/test_workflow_execution_approval_wake.py::TestWakeAfterApprovalDecision::test_the_decision_that_clears_the_last_pending_approval_enqueues_it": "'approval' names a parked agent run's decisions; the last decision enqueues the wake, the accepted path",
    "tests/test_computer_use.py::TestTheTools::test_a_run_resumed_after_approval_acts_on_the_screen_it_was_shown": "an approved batch runs on the screen it was approved against, no refusal",
    "tests/integration/test_workflow_budget_reservations.py::test_a_run_without_a_budget_reserves_nothing": "An uncapped run needs no spend reservation; configuration, no refusal.",
    "tests/integration/test_workflow_budget_reservations.py::test_a_step_that_spends_nothing_neither_reserves_nor_waits": "A free step does not enter spend admission; configuration, no refusal.",
    "tests/integration/test_workflow_budget_reservations.py::test_the_model_and_knowledge_steps_are_the_spenders": "The node catalog declares which steps spend; registry configuration, no refusal.",
    "tests/integration/test_workflow_parallel_branches.py::test_a_sibling_dispatching_does_not_hide_an_approval_wait": "Run status prioritizes a human wait over a running branch; reporting, no refusal.",
    "tests/integration/test_workflow_run_repo.py::TestWaitingOnPeople::test_a_run_waiting_for_approval_beside_a_running_branch_is_counted_once": "Counts each waiting run once for the queue; reporting, no refusal.",
    "tests/test_workflow_execution_budget.py::test_own_cap_reads_max_cost_usd_and_nothing_else": "Reads a step cap from configuration; parsing, no refusal.",
    "tests/test_workflow_execution_budget.py::TestUnreserved::test_a_run_without_a_cap_has_nothing_to_reserve_against": "An uncapped run has no remaining-cap calculation; configuration, no refusal.",
    "tests/test_workflow_joins.py::test_conditions_are_unknown_once_the_build_budget_is_spent": "Budget names the bounded graph-analysis work, not a financial spend cap.",
    "tests/test_workflow_joins.py::test_questions_fall_back_once_the_question_budget_is_spent": "Budget names the bounded graph-analysis work, not a financial spend cap.",
    "tests/test_workflow_joins.py::test_a_condition_comparison_without_a_budget_is_exact": "Budget names the bounded graph-analysis work, not a financial spend cap.",
    "tests/test_workflow_run_status.py::test_an_approval_wait_outranks_a_running_sibling": "Approval names the run status being prioritized; reporting, no refusal.",
    "tests/test_workflow_run_status.py::test_a_retry_wait_outranks_a_running_sibling_but_not_an_approval": "Approval names the run status being prioritized; reporting, no refusal.",
    "tests/test_tool_errors.py::test_invalid_uuid_names_the_field_and_lookup_before_approval": "'approval' names validation ordering; this tests an argument schema, not an authorization decision",
    "tests/integration/test_workflows_capability.py::test_a_run_waiting_for_an_approval_ends_the_wait_at_once": "'approval' names the run status that ends a tool's wait; reporting, no refusal",
    "tests/test_tool_errors.py::test_repeated_unknown_names_are_unavailable_without_permission_claims": "'permission' names a diagnostic wording assertion; this tests tool registration, not permission enforcement",
}


def _mentions_security(node: ast.AST) -> bool:
    """Whether an AST expression applies `pytest.mark.security`.

    Covers the two forms the suite uses - a `@pytest.mark.security` decorator and
    a `pytestmark = [..., pytest.mark.security]` assignment (single value or a
    list). Unparsing and matching the attribute path is enough because no marker
    here is built dynamically.
    """

    return "mark.security" in ast.unparse(node)


def _pytestmark_is_security(body: list[ast.stmt]) -> bool:
    """Whether a module or class body assigns a `security` marker to `pytestmark`."""

    for node in body:
        if isinstance(node, ast.Assign):
            targets = [t for t in node.targets if isinstance(t, ast.Name)]
            if any(t.id == "pytestmark" for t in targets) and _mentions_security(node.value):
                return True
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "pytestmark"
            and node.value is not None
            and _mentions_security(node.value)
        ):
            return True
    return False


def _decorated_security(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(_mentions_security(dec) for dec in node.decorator_list)


class _TestFn(NamedTuple):
    nodeid: str
    keyword: str
    marked: bool


def _keyword_for(module_stem: str, func_name: str) -> str | None:
    hay = f"{module_stem} {func_name}".lower()
    for kw in KEYWORDS:
        if kw in hay:
            return kw
    return None


def _iter_test_functions() -> list[_TestFn]:
    """Every collected test function, its keyword match and whether it is marked.

    Walks the same files pytest collects (`test_*.py`, `*_test.py`) and resolves
    the effective marker from the module, the class and the function together.
    """

    results: list[_TestFn] = []
    files = sorted(
        p
        for p in TESTS_ROOT.rglob("*.py")
        if p.name.startswith("test_") or p.name.endswith("_test.py")
    )
    for path in files:
        rel = path.relative_to(BACKEND_ROOT).as_posix()
        stem = path.stem
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        module_marked = _pytestmark_is_security(tree.body)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test_"
            ):
                keyword = _keyword_for(stem, node.name)
                if keyword is not None:
                    marked = module_marked or _decorated_security(node)
                    results.append(_TestFn(f"{rel}::{node.name}", keyword, marked))
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                class_marked = _decorated_security(node) or _pytestmark_is_security(node.body)
                for sub in node.body:
                    if not (
                        isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and sub.name.startswith("test_")
                    ):
                        continue
                    keyword = _keyword_for(stem, sub.name)
                    if keyword is not None:
                        marked = module_marked or class_marked or _decorated_security(sub)
                        results.append(_TestFn(f"{rel}::{node.name}::{sub.name}", keyword, marked))
    return results


class TestEveryRefusalTestIsMarked:
    def test_keyword_matching_tests_carry_the_marker_or_are_exempt(self) -> None:
        violations: list[str] = []
        for fn in _iter_test_functions():
            if fn.marked or fn.nodeid in EXEMPT:
                continue
            violations.append(f"{fn.nodeid}  (matched '{fn.keyword}')")
        assert not violations, (
            "These tests match the security keyword net but neither carry "
            "@pytest.mark.security nor appear in EXEMPT. Mark the refusals; add a "
            "coincidental match to EXEMPT with a one-line reason:\n  " + "\n  ".join(violations)
        )


class TestNoStaleExemptions:
    def test_every_exemption_still_exists_and_still_matches(self) -> None:
        live = {fn.nodeid for fn in _iter_test_functions()}
        stale = sorted(nodeid for nodeid in EXEMPT if nodeid not in live)
        assert not stale, (
            "EXEMPT names tests that no longer exist or no longer match the "
            "keyword net - remove them:\n  " + "\n  ".join(stale)
        )


class TestTheMarkerIsLive:
    def test_the_marker_is_registered(self) -> None:
        with (BACKEND_ROOT / "pyproject.toml").open("rb") as handle:
            config = tomllib.load(handle)
        markers = config["tool"]["pytest"]["ini_options"]["markers"]
        assert any(m.startswith("security:") for m in markers), (
            "the `security` marker must be registered in [tool.pytest.ini_options]"
        )

    def test_the_marker_selects_a_non_empty_set(self) -> None:
        marked = [fn.nodeid for fn in _iter_test_functions() if fn.marked]
        assert marked, "no test carries @pytest.mark.security - the marker is dead"
