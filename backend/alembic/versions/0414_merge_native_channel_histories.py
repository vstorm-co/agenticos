"""Join native integrations to the released Google Chat and embedding histories.

The legacy revisions are kept intact. The migration environment keeps both
sets of values valid as it runs either missing history, then this revision
sets the final constraints for both channels and notification types.
"""

from alembic import op

revision: str = "0414_merge_native_channels"
down_revision: tuple[str, str] = ("0409_merge_skills_integrations", "0413_merge_chat_embedding")
branch_labels: None = None
depends_on: None = None

_SURFACE_CHECK = "agent_exposures_ck_exposure_surface_check"
_EVENT_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)
_EVENTS = (
    "'budget_exceeded', 'approval_requested', 'run_completed', 'run_failed', "
    "'ingestion_completed', 'ingestion_failed', 'usage_report', 'agent_usage_report', "
    "'security_event', 'configuration_changed', 'announcement', 'artifact_version_published', "
    "'resource_shared', 'budget_warning', 'mcp_server_down', 'mcp_server_recovered', "
    "'background_task_paused', 'eval_suite_failed', 'promotion_overridden', "
    "'shared_change_applied', 'workflow_notification', 'artifact_owner_changed', "
    "'artifact_share_requested', 'capability_requested', 'suggestion', 'finding', "
    "'improvement_finished', 'eval_suite_reevaluated', 'eval_run_finished', "
    "'case_generation_finished', 'workflow_log_alert', 'mentioned', "
    "'channel_binding_requested', 'channel_binding_decided'"
)


def upgrade() -> None:
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(
        op.f(_SURFACE_CHECK),
        "agent_exposures",
        "surface IN ('slack', 'telegram', 'mattermost', 'teams', 'discord', 'sms', "
        "'email', 'imessage', 'matrix', 'google_chat', 'whatsapp')",
    )
    for table, name in _EVENT_CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({_EVENTS})")


def downgrade() -> None:
    # Both parent revisions are still applied, so their values remain valid.
    pass
