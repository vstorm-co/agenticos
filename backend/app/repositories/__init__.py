"""Repository layer for database operations."""
# ruff: noqa: I001, RUF022 - Imports structured for Jinja2 template conditionals

from app.repositories import user as user_repo

from app.repositories import session as session_repo

from app.repositories import conversation as conversation_repo

from app.repositories import rag_document as rag_document_repo
from app.repositories import rag_document_group as rag_document_group_repo
from app.repositories import sync_log as sync_log_repo
from app.repositories import sync_source as sync_source_repo

from app.repositories import chat_file as chat_file_repo

from app.repositories import conversation_member as conversation_member_repo
from app.repositories import conversation_share as conversation_share_repo
from app.repositories import room as room_repo
from app.repositories import room_activity as room_activity_repo
from app.repositories import room_call as room_call_repo
from app.repositories import room_schedule as room_schedule_repo
from app.repositories import message_rating as message_rating_repo
from app.repositories import message_reaction as message_reaction_repo
from app.repositories import run_outcome as run_outcome_repo

from app.repositories import knowledge_base as knowledge_base_repo
from app.repositories import service_connection as service_connection_repo
from app.repositories import ml_service_call as ml_service_call_repo
from app.repositories import collection_teardown as collection_teardown_repo

from app.repositories import channel_bot as channel_bot_repo
from app.repositories import channel_identity as channel_identity_repo
from app.repositories import channel_link_request as channel_link_request_repo
from app.repositories import channel_session as channel_session_repo

from app.repositories import agent as agent_repo
from app.repositories import agent_embed as agent_embed_repo
from app.repositories import embed_visitor as embed_visitor_repo
from app.repositories import agent_environment as agent_environment_repo
from app.repositories import agent_exposure as agent_exposure_repo
from app.repositories import agent_presence as agent_presence_repo
from app.repositories import agent_run as agent_run_repo
from app.repositories import agent_trigger as agent_trigger_repo
from app.repositories import intercepted_tool_call as intercepted_tool_call_repo
from app.repositories import run_manifest as run_manifest_repo
from app.repositories import agent_workspace as agent_workspace_repo
from app.repositories import pending_sandbox_destroy as pending_sandbox_destroy_repo
from app.repositories import sandbox_connection as sandbox_connection_repo
from app.repositories import sandbox_operation as sandbox_operation_repo
from app.repositories import skill_proposal as skill_proposal_repo
from app.repositories import skill_improvement as skill_improvement_repo
from app.repositories import skill_check as skill_check_repo
from app.repositories import skill_merge as skill_merge_repo
from app.repositories import skill_usage as skill_usage_repo
from app.repositories import authoring as authoring_repo
from app.repositories import audit_log as audit_log_repo
from app.repositories import personal_data as personal_data_repo
from app.repositories import ingestion_spend as ingestion_spend_repo
from app.repositories import retention as retention_repo
from app.repositories import credential as credential_repo
from app.repositories import resource_grant as resource_grant_repo
from app.repositories import group as group_repo
from app.repositories import directory_mapping as directory_mapping_repo
from app.repositories import discord_role_mapping as discord_role_mapping_repo
from app.repositories import skill as skill_repo
from app.repositories import skill_version as skill_version_repo
from app.repositories import skill_github as skill_github_repo
from app.repositories import api_key as api_key_repo
from app.repositories import resource_last_use as resource_last_use_repo
from app.repositories import agent_archive_stop as agent_archive_stop_repo
from app.repositories import housekeeping as housekeeping_repo
from app.repositories import member_estate as member_estate_repo
from app.repositories import oauth as oauth_repo
from app.repositories import artifact as artifact_repo
from app.repositories import artifact_share_request as artifact_share_request_repo
from app.repositories import channel_binding_request as channel_binding_request_repo
from app.repositories import content_report as content_report_repo
from app.repositories import context as context_repo
from app.repositories import context_proposal as context_proposal_repo
from app.repositories import case_score as case_score_repo
from app.repositories import dataset as dataset_repo
from app.repositories import case_generation as case_generation_repo
from app.repositories import case_key_draft as case_key_draft_repo
from app.repositories import key_coverage_report as key_coverage_report_repo
from app.repositories import eval_run as eval_run_repo
from app.repositories import eval_suite as eval_suite_repo
from app.repositories import improvement as improvement_repo
from app.repositories import knowledge_gap as knowledge_gap_repo
from app.repositories import promotion_gate as promotion_gate_repo
from app.repositories import virtual_table as virtual_table_repo
from app.repositories import table_column_fill as table_column_fill_repo
from app.repositories import table_import as table_import_repo
from app.repositories import table_view as table_view_repo
from app.repositories import memory as memory_repo
from app.repositories import outcome as outcome_repo
from app.repositories import primary_conversation as primary_conversation_repo
from app.repositories import system_agent as system_agent_repo

from app.repositories import invitation as invitation_repo
from app.repositories import custom_role as custom_role_repo
from app.repositories import member as member_repo
from app.repositories import organization as organization_repo
from app.repositories import channel_prompt as channel_prompt_repo
from app.repositories import external_agent as external_agent_repo
from app.repositories import project as project_repo
from app.repositories import suggestion as suggestion_repo
from app.repositories import watch as watch_repo
from app.repositories import teams_conversation as teams_conversation_repo
from app.repositories import organization_assistant as organization_assistant_repo

from app.repositories import user_slash_command as user_slash_command_repo

from app.repositories import dashboard_layout as dashboard_layout_repo
from app.repositories import user_status as user_status_repo
from app.repositories import deployment_settings as deployment_settings_repo
from app.repositories import dashboard_preset as dashboard_preset_repo

from app.repositories import mcp_connection as mcp_connection_repo
from app.repositories import mcp_registry_server as mcp_registry_server_repo
from app.repositories import mcp_server_check as mcp_server_check_repo
from app.repositories import organization_secret as organization_secret_repo
from app.repositories import secret_references as secret_references_repo

from app.repositories import notification as notification_repo
from app.repositories import oidc_username as oidc_username_repo
from app.repositories import voice_call as voice_call_repo
from app.repositories import generated_media as generated_media_repo
from app.repositories import customer_erasure as customer_erasure_repo
from app.repositories import whatsapp_customer as whatsapp_customer_repo

__all__ = [
    "onboarding_repo",
    "user_repo",
    "session_repo",
    "conversation_repo",
    "rag_document_repo",
    "rag_document_group_repo",
    "sync_log_repo",
    "sync_source_repo",
    "chat_file_repo",
    "conversation_member_repo",
    "conversation_share_repo",
    "room_repo",
    "room_activity_repo",
    "room_call_repo",
    "room_schedule_repo",
    "message_rating_repo",
    "message_reaction_repo",
    "run_outcome_repo",
    "knowledge_base_repo",
    "service_connection_repo",
    "ml_service_call_repo",
    "collection_teardown_repo",
    "channel_bot_repo",
    "channel_identity_repo",
    "channel_link_request_repo",
    "channel_session_repo",
    "organization_repo",
    "channel_prompt_repo",
    "external_agent_repo",
    "project_repo",
    "suggestion_repo",
    "watch_repo",
    "teams_conversation_repo",
    "organization_assistant_repo",
    "member_repo",
    "custom_role_repo",
    "invitation_repo",
    "user_slash_command_repo",
    "dashboard_layout_repo",
    "user_status_repo",
    "deployment_settings_repo",
    "dashboard_preset_repo",
    "mcp_connection_repo",
    "mcp_registry_server_repo",
    "mcp_server_check_repo",
    "organization_secret_repo",
    "secret_references_repo",
    "resource_grant_repo",
    "group_repo",
    "directory_mapping_repo",
    "discord_role_mapping_repo",
    "audit_log_repo",
    "personal_data_repo",
    "credential_repo",
    "agent_repo",
    "agent_environment_repo",
    "agent_exposure_repo",
    "agent_embed_repo",
    "embed_visitor_repo",
    "agent_presence_repo",
    "agent_run_repo",
    "agent_trigger_repo",
    "intercepted_tool_call_repo",
    "run_manifest_repo",
    "agent_workspace_repo",
    "pending_sandbox_destroy_repo",
    "sandbox_connection_repo",
    "sandbox_operation_repo",
    "skill_proposal_repo",
    "authoring_repo",
    "ingestion_spend_repo",
    "retention_repo",
    "skill_repo",
    "skill_version_repo",
    "skill_github_repo",
    "api_key_repo",
    "resource_last_use_repo",
    "agent_archive_stop_repo",
    "housekeeping_repo",
    "member_estate_repo",
    "oauth_repo",
    "artifact_repo",
    "context_proposal_repo",
    "artifact_share_request_repo",
    "channel_binding_request_repo",
    "content_report_repo",
    "context_repo",
    "case_score_repo",
    "dataset_repo",
    "case_generation_repo",
    "case_key_draft_repo",
    "key_coverage_report_repo",
    "eval_run_repo",
    "eval_suite_repo",
    "improvement_repo",
    "promotion_gate_repo",
    "knowledge_gap_repo",
    "skill_usage_repo",
    "skill_improvement_repo",
    "skill_check_repo",
    "skill_merge_repo",
    "virtual_table_repo",
    "table_column_fill_repo",
    "table_import_repo",
    "table_view_repo",
    "memory_repo",
    "outcome_repo",
    "primary_conversation_repo",
    "system_agent_repo",
    "notification_repo",
    "oidc_username_repo",
    "voice_call_repo",
    "generated_media_repo",
    "customer_erasure_repo",
    "whatsapp_customer_repo",
]

from app.repositories import onboarding as onboarding_repo
