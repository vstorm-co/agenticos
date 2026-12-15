"""Sharing endpoints for every shareable resource.

Agents, collections, skills, context files, tables, workflows, datasets, vault
secrets, apps, MCP servers and projects each get the same routes, generated from
one definition in `_sharing_routes.build_sharing_router`, wired to the
per-resource loader from `_sharing_loaders`.
"""

from app.api.routes.v1._sharing_loaders import (
    load_agent,
    load_artifact,
    load_collection,
    load_context,
    load_dataset,
    load_event_source,
    load_mcp_connection,
    load_project,
    load_secret,
    load_skill,
    load_table,
    load_workflow,
)
from app.api.routes.v1._sharing_routes import build_sharing_router
from app.services.access import (
    AGENT,
    ARTIFACT,
    COLLECTION,
    CONTEXT,
    DATASET,
    EVENT_SOURCE,
    MCP_CONNECTION,
    PROJECT,
    SECRET,
    SKILL,
    TABLE,
    WORKFLOW,
)

agent_sharing_router = build_sharing_router(
    resource_type=AGENT, load=load_agent, platform_tools=True, transferable=True
)
collection_sharing_router = build_sharing_router(
    resource_type=COLLECTION, load=load_collection, platform_tools=True, transferable=True
)
skill_sharing_router = build_sharing_router(
    resource_type=SKILL, load=load_skill, platform_tools=True, transferable=True
)
context_sharing_router = build_sharing_router(
    resource_type=CONTEXT, load=load_context, platform_tools=True
)
secret_sharing_router = build_sharing_router(resource_type=SECRET, load=load_secret)
table_sharing_router = build_sharing_router(
    resource_type=TABLE, load=load_table, platform_tools=True
)
workflow_sharing_router = build_sharing_router(
    resource_type=WORKFLOW, load=load_workflow, platform_tools=True, transferable=True
)
artifact_sharing_router = build_sharing_router(
    resource_type=ARTIFACT, load=load_artifact, platform_tools=True
)
dataset_sharing_router = build_sharing_router(
    resource_type=DATASET, load=load_dataset, platform_tools=True, transferable=True
)
mcp_connection_sharing_router = build_sharing_router(
    resource_type=MCP_CONNECTION, load=load_mcp_connection
)
project_sharing_router = build_sharing_router(
    resource_type=PROJECT, load=load_project, platform_tools=True
)

event_source_sharing_router = build_sharing_router(
    resource_type=EVENT_SOURCE, load=load_event_source
)
