"""Every job kind bound to the function that runs it, as a production worker loads them (#2219).

A child process of the ingest pool loads these too (`app.worker.child`), so
this module is where the heavy imports happen - once per process, at start-up,
never per job.
"""

from collections.abc import Awaitable, Callable
from functools import cache

from pydantic import JsonValue

from app.worker import jobs
from app.worker.jobs import Payload, Task, Tick
from app.worker.registry import Handler, Handlers, by_kind


def _each_tick(sweep: Callable[[], Awaitable[object]]) -> Callable[[Tick], Awaitable[object]]:
    """A sweep that looks at the current state, as a schedule's job: the occurrence is not its business."""

    async def run(_tick: Tick) -> object:
        return await sweep()

    return run


def ingest() -> Handlers:
    """What an ingest child loads: its pool's kinds, and nothing that runs an agent.

    A child holds its imports for its whole life, once per child, so loading
    only the parsing and embedding stack - not the agent runtime the other pools
    need - is a quarter of its memory and half its start-up (#2229).
    """
    from app.worker.tasks import chat_file_tasks, portability_tasks, project_tasks, rag_tasks

    return by_kind(
        [
            Handler(jobs.READ_CHAT_FILE, chat_file_tasks.read_chat_file),
            Handler(jobs.PORTABLE_TRANSFER, portability_tasks.portable_transfer),
            Handler(jobs.MOVE_PROJECT_WORKSPACE, project_tasks.move_project_workspace),
            Handler(jobs.INGEST_DOCUMENT, rag_tasks.ingest_document),
            Handler(jobs.PARSE_DOCUMENT, rag_tasks.parse_document),
            Handler(jobs.SYNC_COLLECTION, rag_tasks.sync_collection),
            Handler(jobs.SYNC_SOURCE, rag_tasks.sync_source),
        ]
    )


def production() -> Handlers:
    """Every kind, for a worker that runs the agent and system pools on its own loop."""
    from app.services.sandbox_workspace import retry_pending_destroys
    from app.services.subscription_accounts import wipe_scopes
    from app.worker.tasks import (
        account_mail_tasks,
        app_task_tasks,
        approval_tasks,
        authoring_tasks,
        case_generation_tasks,
        case_key_tasks,
        channel_observation_tasks,
        channel_tasks,
        coding_tasks,
        conversation_environment_tasks,
        conversation_tasks,
        diagnostics_tasks,
        dropbox_tasks,
        eval_suite_tasks,
        eval_tasks,
        event_source_tasks,
        generated_media_tasks,
        improvement_tasks,
        invitation_tasks,
        key_coverage_tasks,
        knowledge_gap_tasks,
        mcp_tasks,
        meeting_tasks,
        memory_tasks,
        notification_tasks,
        portability_tasks,
        proactive_tasks,
        rag_tasks,
        report_tasks,
        run_tasks,
        session_tasks,
        skill_check_tasks,
        table_fill_tasks,
        table_import_tasks,
        task_tasks,
        teardown_tasks,
        trigger_tasks,
        voice_tasks,
        workflow_tasks,
    )
    from app.worker.tasks.background_tasks import sweep_background_jobs

    return by_kind(
        [
            *ingest().values(),
            Handler(jobs.PROCESS_CHANNEL_CONTROL, channel_tasks.process_channel_message),
            Handler(jobs.PROCESS_CHANNEL_MESSAGE, channel_tasks.process_channel_message),
            Handler(jobs.PROCESS_CHANNEL_PRESS, channel_tasks.process_channel_press),
            Handler(jobs.PROCESS_CHANNEL_DELIVERY, channel_tasks.process_channel_delivery),
            Handler(jobs.PROCESS_EMAIL_DELIVERY, channel_tasks.process_email_delivery),
            Handler(jobs.PROCESS_WHATSAPP_DELIVERY, channel_tasks.process_whatsapp_delivery),
            Handler(
                jobs.PROCESS_WHATSAPP_WINDOW_REFUSAL, channel_tasks.process_whatsapp_window_refusal
            ),
            Handler(jobs.DELIVER_CHANNEL_REPLY, channel_tasks.deliver_initial_reply),
            Handler(jobs.DELIVER_CHANNEL_HANDBACK, channel_tasks.deliver_handback),
            Handler(jobs.ROUTINE_CHAT_ANSWER, channel_tasks.deliver_routine_answer),
            Handler(jobs.FIRE_TRIGGER, trigger_tasks.fire_trigger),
            Handler(jobs.DISPATCH_SOURCE_EVENT, event_source_tasks.dispatch_source_event),
            Handler(
                jobs.SOURCE_DELIVERY_RETENTION,
                _each_tick(event_source_tasks.cleanup_source_deliveries),
            ),
            Handler(jobs.WAKE_TASK, task_tasks.wake_task),
            Handler(jobs.DELIVER_ROUTINE_ANSWER, trigger_tasks.deliver_routine_answer),
            Handler(
                jobs.PROVISION_CONVERSATION_ENVIRONMENT,
                conversation_environment_tasks.provision_environment,
            ),
            Handler(
                jobs.CLEANUP_CONVERSATION_ENVIRONMENT,
                conversation_environment_tasks.cleanup_environment,
            ),
            Handler(
                jobs.MAINTAIN_CONVERSATION_ENVIRONMENT,
                conversation_environment_tasks.maintain_environment,
            ),
            Handler(
                jobs.SWEEP_CONVERSATION_ENVIRONMENTS,
                _each_tick(conversation_environment_tasks.sweep_environments),
            ),
            Handler(jobs.RUN_AGENT, run_tasks.run_agent),
            Handler(jobs.FILL_COLUMN, table_fill_tasks.fill_column),
            Handler(jobs.IMPORT_TABLE_FILE, table_import_tasks.import_table_file),
            Handler(jobs.SWEEP_TABLE_IMPORTS, _each_tick(table_import_tasks.sweep_table_imports)),
            Handler(jobs.CONTINUE_WEB_CHAT, run_tasks.continue_web_chat),
            Handler(jobs.NOTIFY_WEB_CHAT_COMPLETION, run_tasks.notify_web_chat_completion),
            Handler(jobs.REVERT_CODING_TASK, coding_tasks.revert_coding_task),
            Handler(jobs.RUN_EVAL, eval_tasks.run_eval),
            Handler(jobs.RUN_AUTHORING, authoring_tasks.run_authoring),
            Handler(jobs.ADVANCE_IMPROVEMENT, improvement_tasks.advance_improvement),
            Handler(jobs.SWEEP_IMPROVEMENTS, _each_tick(improvement_tasks.sweep_improvements)),
            Handler(jobs.SEARCH_IMPROVEMENT, improvement_tasks.search_improvement),
            Handler(jobs.SEARCH_SKILL_IMPROVEMENT, improvement_tasks.search_skill_improvement),
            Handler(jobs.ADVANCE_SKILL_IMPROVEMENT, improvement_tasks.advance_skill_improvement),
            Handler(
                jobs.SWEEP_SKILL_IMPROVEMENTS,
                _each_tick(improvement_tasks.sweep_skill_improvements),
            ),
            Handler(jobs.ADVANCE_SKILL_CHECK, skill_check_tasks.advance_skill_check),
            Handler(jobs.SWEEP_SKILL_CHECKS, _each_tick(skill_check_tasks.sweep_skill_checks)),
            Handler(jobs.CLASSIFY_GAPS, knowledge_gap_tasks.classify_knowledge_gaps),
            Handler(jobs.DRAFT_TOPIC, knowledge_gap_tasks.draft_knowledge_gap),
            Handler(jobs.GENERATE_CASES, case_generation_tasks.generate_cases),
            Handler(jobs.EXTRACT_CASE_KEYS, case_key_tasks.extract_case_keys),
            Handler(jobs.REPORT_KEY_COVERAGE, key_coverage_tasks.report_key_coverage),
            Handler(jobs.EXPIRE_CASE_KEY_DRAFTS, _each_tick(case_key_tasks.expire_case_key_drafts)),
            Handler(jobs.RUN_CONVERSATION_TASK, conversation_tasks.run_task),
            Handler(jobs.RETURN_CONVERSATION_TASK, conversation_tasks.return_task),
            Handler(
                jobs.RECONCILE_CONVERSATION_TASKS, _each_tick(conversation_tasks.reconcile_tasks)
            ),
            Handler(jobs.WORKFLOW_DISPATCH_NODE, workflow_tasks.dispatch_node),
            Handler(jobs.THINK_FOR_PERSON, proactive_tasks.think_for_person),
            Handler(jobs.LOOK_THROUGH_WATCH, proactive_tasks.look_through_watch),
            Handler(jobs.BRIEF_PERSON, proactive_tasks.brief_person),
            Handler(jobs.INSTALL_ROLE_PACK, proactive_tasks.install_role_pack),
            Handler(jobs.WELCOME_MEMBER, proactive_tasks.welcome_member),
            Handler(jobs.CLEANUP_EXTERNAL_STATE, teardown_tasks.run_external_state_cleanup),
            Handler(jobs.DISCARD_VECTOR_DOCUMENT, teardown_tasks.discard_vector_document),
            Handler(jobs.WIPE_SUBSCRIPTION_ACCOUNTS, wipe_scopes),
            Handler(jobs.RETIRE_DROPBOX_GRANT, dropbox_tasks.retire_dropbox_grant),
            Handler(jobs.CHECK_AGENT_TRIGGERS, _each_tick(trigger_tasks.check_agent_triggers)),
            Handler(jobs.POLL_PORTAL_GRANTS, _each_tick(trigger_tasks.poll_portal_grants)),
            Handler(
                jobs.DELIVER_NOTIFICATIONS, _each_tick(notification_tasks.deliver_due_notifications)
            ),
            Handler(jobs.DISPATCH_DUE_SYNCS, _each_tick(rag_tasks.dispatch_due_syncs)),
            Handler(jobs.RETRY_SANDBOX_DESTROYS, _each_tick(retry_pending_destroys)),
            Handler(
                jobs.SWEEP_SANDBOX_OPERATIONS, _each_tick(trigger_tasks.sweep_sandbox_operations)
            ),
            Handler(jobs.SWEEP_MCP_CONNECTIONS, _each_tick(mcp_tasks.sweep_mcp_connections)),
            Handler(jobs.SYNC_DISCORD_ROLES, _each_tick(channel_tasks.sync_discord_roles)),
            Handler(jobs.EXPIRE_APPROVALS, _each_tick(approval_tasks.expire_approvals)),
            Handler(jobs.WHATSAPP_NUDGES, _each_tick(channel_tasks.send_whatsapp_nudges)),
            Handler(jobs.EXPIRE_INVITATIONS, _each_tick(invitation_tasks.expire_invitations)),
            Handler(jobs.SEND_ADDRESS_PROOF, account_mail_tasks.send_address_proof),
            Handler(jobs.SEND_SECURITY_NOTICE, account_mail_tasks.send_security_notice),
            Handler(jobs.SWEEP_REFRESH_HISTORY, _each_tick(session_tasks.sweep_refresh_history)),
            Handler(jobs.REAP_STALE_RUNS, _each_tick(run_tasks.reap_stale_runs)),
            Handler(
                jobs.SWEEP_TEARDOWN_RESERVATIONS,
                _each_tick(teardown_tasks.sweep_teardown_reservations),
            ),
            Handler(jobs.SWEEP_RAG_SCRATCH, _each_tick(teardown_tasks.sweep_rag_scratch)),
            Handler(jobs.APPLY_RETENTION, _each_tick(rag_tasks.apply_retention)),
            Handler(jobs.SWEEP_NOTIFICATIONS, _each_tick(notification_tasks.sweep_notifications)),
            Handler(jobs.SWEEP_PORTABLE_TRANSFERS, _each_tick(portability_tasks.sweep_transfers)),
            Handler(jobs.COLLECT_APP_TASK_RUN, app_task_tasks.collect_run),
            Handler(jobs.EXPIRE_APP_TASK_SCRATCH, _each_tick(app_task_tasks.expire_scratch)),
            Handler(jobs.SWEEP_BACKGROUND_JOBS, _each_tick(sweep_background_jobs)),
            Handler(jobs.CONSOLIDATE_MEMORY, _each_tick(memory_tasks.consolidate_memory)),
            Handler(jobs.EXTRACT_MEMORY, memory_tasks.extract_memory),
            Handler(jobs.LEARN_FROM_CORRECTION, memory_tasks.learn_from_correction),
            Handler(jobs.DELIVER_MEMORY_INBOX, memory_tasks.notify_memory_change),
            Handler(jobs.SHADOW_MEMORY_INBOX, memory_tasks.shadow_memory_change),
            Handler(jobs.BACKFILL_MEMORY_OBJECTS, memory_tasks.backfill_memory_objects),
            Handler(jobs.DIAL_PHONE, voice_tasks.dial_phone),
            Handler(jobs.END_PHONE, voice_tasks.end_phone),
            Handler(jobs.REAP_VOICE_CALLS, _each_tick(voice_tasks.reap_voice_calls)),
            Handler(jobs.RUN_MEETING_BOT, meeting_tasks.run_meeting_bot),
            Handler(jobs.REAP_MEETINGS, _each_tick(meeting_tasks.reap_meetings)),
            Handler(jobs.TRANSCRIBE_MEETING_AUDIO, meeting_tasks.transcribe_meeting_audio),
            Handler(jobs.TRANSCRIBE_MEETING, meeting_tasks.transcribe_meeting),
            Handler(jobs.SUMMARIZE_MEETING, meeting_tasks.summarize_meeting),
            Handler(jobs.ANSWER_MEETING_QUESTION, meeting_tasks.answer_meeting_question),
            Handler(jobs.REMOVE_MEETING_FILES, meeting_tasks.remove_meeting_files),
            Handler(jobs.PURGE_MEETING_AUDIO, _each_tick(meeting_tasks.purge_meeting_audio)),
            Handler(jobs.SYNC_MEETING_CALENDARS, _each_tick(meeting_tasks.sync_meeting_calendars)),
            Handler(jobs.SEND_CALENDAR_BOTS, _each_tick(meeting_tasks.send_calendar_bots)),
            Handler(jobs.CHECK_EVAL_SUITES, _each_tick(eval_suite_tasks.check_eval_suites)),
            Handler(jobs.REAP_ABANDONED_EVALS, _each_tick(run_tasks.reap_abandoned_evals)),
            Handler(
                jobs.GROUP_KNOWLEDGE_GAPS, _each_tick(knowledge_gap_tasks.group_knowledge_gaps)
            ),
            Handler(jobs.WORKFLOW_DISPATCH_POLL, _each_tick(workflow_tasks.poll_due_dispatches)),
            Handler(jobs.WORKFLOW_RECONCILE, _each_tick(workflow_tasks.reconcile)),
            Handler(
                jobs.WORKFLOW_SCHEDULES_CHECK, _each_tick(workflow_tasks.check_workflow_schedules)
            ),
            Handler(
                jobs.WORKFLOW_TABLE_TRIGGERS, _each_tick(workflow_tasks.consume_table_triggers)
            ),
            Handler(jobs.WORKFLOW_LOG_ALERTS, _each_tick(workflow_tasks.check_workflow_log_alerts)),
            Handler(
                jobs.WORKFLOW_RUN_RETENTION,
                _each_tick(workflow_tasks.sweep_workflow_run_retention),
            ),
            Handler(
                jobs.SWEEP_GENERATED_MEDIA,
                _each_tick(generated_media_tasks.sweep_generated_media),
            ),
            Handler(jobs.SEND_DIAGNOSTICS, diagnostics_tasks.send_diagnostics),
            Handler(jobs.PROACTIVE_SWEEP, proactive_tasks.proactive_sweep),
            Handler(jobs.CHANNEL_OBSERVATION_SWEEP, channel_observation_tasks.sweep_channels),
            Handler(jobs.ANALYZE_CHANNEL, channel_observation_tasks.analyze_channel),
            Handler(jobs.WATCH_SWEEP, proactive_tasks.watch_sweep),
            Handler(jobs.WEEKLY_USAGE_REPORT, report_tasks.weekly_usage_report),
            Handler(jobs.MONTHLY_USAGE_REPORT, report_tasks.monthly_usage_report),
        ]
    )


Settler = Callable[[dict[str, JsonValue], str], Awaitable[None]]


def _settler[P: Payload](task: Task[P], settle: Callable[[P, str], Awaitable[None]]) -> Settler:
    async def run(payload: dict[str, JsonValue], why: str) -> None:
        await settle(task.load(payload), why)

    return run


@cache
def _settlers() -> dict[str, Settler]:
    from app.worker.tasks import (
        app_task_tasks,
        authoring_tasks,
        case_generation_tasks,
        case_key_tasks,
        channel_tasks,
        chat_file_tasks,
        conversation_environment_tasks,
        conversation_tasks,
        dropbox_tasks,
        eval_tasks,
        key_coverage_tasks,
        meeting_tasks,
        portability_tasks,
        project_tasks,
        rag_tasks,
        run_tasks,
        table_fill_tasks,
    )

    return {
        jobs.PROVISION_CONVERSATION_ENVIRONMENT.kind: _settler(
            jobs.PROVISION_CONVERSATION_ENVIRONMENT,
            conversation_environment_tasks.settle_environment,
        ),
        jobs.PORTABLE_TRANSFER.kind: _settler(
            jobs.PORTABLE_TRANSFER, portability_tasks.settle_transfer
        ),
        jobs.RUN_CONVERSATION_TASK.kind: _settler(
            jobs.RUN_CONVERSATION_TASK, conversation_tasks.settle_lost_task
        ),
        jobs.RETURN_CONVERSATION_TASK.kind: _settler(
            jobs.RETURN_CONVERSATION_TASK, conversation_tasks.settle_lost_return
        ),
        jobs.GENERATE_CASES.kind: _settler(
            jobs.GENERATE_CASES, case_generation_tasks.settle_lost_generation
        ),
        jobs.EXTRACT_CASE_KEYS.kind: _settler(
            jobs.EXTRACT_CASE_KEYS, case_key_tasks.settle_lost_draft
        ),
        jobs.REPORT_KEY_COVERAGE.kind: _settler(
            jobs.REPORT_KEY_COVERAGE, key_coverage_tasks.settle_lost_report
        ),
        jobs.MOVE_PROJECT_WORKSPACE.kind: _settler(
            jobs.MOVE_PROJECT_WORKSPACE, project_tasks.settle_project_copies
        ),
        jobs.INGEST_DOCUMENT.kind: _settler(jobs.INGEST_DOCUMENT, rag_tasks.settle_lost_ingest),
        jobs.PARSE_DOCUMENT.kind: _settler(jobs.PARSE_DOCUMENT, rag_tasks.settle_lost_parse),
        jobs.READ_CHAT_FILE.kind: _settler(jobs.READ_CHAT_FILE, chat_file_tasks.settle_lost_read),
        jobs.SYNC_COLLECTION.kind: _settler(
            jobs.SYNC_COLLECTION, rag_tasks.settle_lost_collection_sync
        ),
        jobs.SYNC_SOURCE.kind: _settler(jobs.SYNC_SOURCE, rag_tasks.settle_lost_source_sync),
        jobs.RUN_EVAL.kind: _settler(jobs.RUN_EVAL, eval_tasks.settle_lost_eval),
        jobs.RETIRE_DROPBOX_GRANT.kind: _settler(
            jobs.RETIRE_DROPBOX_GRANT, dropbox_tasks.settle_dropbox_grant
        ),
        jobs.RUN_AUTHORING.kind: _settler(
            jobs.RUN_AUTHORING, authoring_tasks.settle_lost_authoring
        ),
        jobs.ROUTINE_CHAT_ANSWER.kind: _settler(
            jobs.ROUTINE_CHAT_ANSWER, channel_tasks.settle_lost_routine_answer
        ),
        jobs.COLLECT_APP_TASK_RUN.kind: _settler(
            jobs.COLLECT_APP_TASK_RUN, app_task_tasks.settle_lost_collect
        ),
        jobs.RUN_AGENT.kind: _settler(jobs.RUN_AGENT, run_tasks.settle_lost_run),
        jobs.TRANSCRIBE_MEETING_AUDIO.kind: _settler(
            jobs.TRANSCRIBE_MEETING_AUDIO, meeting_tasks.settle_lost_live_minute
        ),
        jobs.TRANSCRIBE_MEETING.kind: _settler(
            jobs.TRANSCRIBE_MEETING, meeting_tasks.settle_lost_final_pass
        ),
        jobs.SUMMARIZE_MEETING.kind: _settler(
            jobs.SUMMARIZE_MEETING, meeting_tasks.settle_lost_summary
        ),
        jobs.ANSWER_MEETING_QUESTION.kind: _settler(
            jobs.ANSWER_MEETING_QUESTION, meeting_tasks.settle_lost_question
        ),
        jobs.REMOVE_MEETING_FILES.kind: _settler(
            jobs.REMOVE_MEETING_FILES, meeting_tasks.settle_lost_file_removal
        ),
        jobs.FILL_COLUMN.kind: _settler(jobs.FILL_COLUMN, table_fill_tasks.settle_lost_fill),
    }


async def settle_ended(kind: str, payload: dict[str, JsonValue], why: str) -> None:
    """Close what a job left outside the queue, now that no attempt of it is coming.

    The ingestion kinds leave a document `processing` or a sync log `running`
    when their process dies - the handler never reaches its own cleanup - and
    nothing else would ever finish them (Codex, #2248); a case generation is
    left `running` the same way. An eval run or an authoring request left live
    would hold its suite, its gate and its eval slots until a sweep gave up on
    it. An App task's run whose delivery never ended keeps its page waiting.
    Every other kind leaves nothing behind.
    """
    settle = _settlers().get(kind)
    if settle is not None:
        await settle(payload, why)
