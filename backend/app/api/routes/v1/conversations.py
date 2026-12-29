from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse

from app.api.deps import (
    ActiveOrg,
    Auth,
    ChatCostVisibilitySvc,
    CodingTaskChangeSvc,
    ContentReportSvc,
    ConversationMentionSvc,
    ConversationShareSvc,
    ConversationSvc,
    ConversationTaskSvc,
    CurrentUser,
    DraftCorrectionSvc,
    McpAppSvc,
    MessageRatingSvc,
    MessageReactionSvc,
    ProjectSvc,
    VisualSvc,
    WorkspaceSvc,
    key_needs,
    limit_coding_revert,
    limit_draft_correction,
    limit_fork,
    limit_mcp_app_relay,
    require,
)
from app.api.public_api import INTERNAL, PUBLIC
from app.api.responses import content_disposition
from app.api.routes.v1._artifact_bytes import visual_image_response
from app.api.routes.v1._workspace_bytes import UploadPart, file_response
from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.schemas.coding_task_change import CodingTaskChangeRead
from app.schemas.content_report import ContentReportCreate, ContentReportFiled
from app.schemas.conversation import (
    ConversationCreate,
    ConversationForkCreate,
    ConversationList,
    ConversationRead,
    ConversationReadWithMessages,
    ConversationSearchList,
    ConversationSeen,
    ConversationUpdate,
    MessageCreate,
    MessageList,
    MessageRead,
    UnreadChats,
    WaitingChatQuestionList,
    WorkStatusFilter,
)
from app.schemas.conversation_share import (
    ConversationShareCreate,
    ConversationShareList,
    ConversationShareRead,
    ConversationShareUpdate,
    SharedConversationRead,
)
from app.schemas.conversation_task import ConversationTaskRead
from app.schemas.draft_correction import DraftCorrectionCreate, DraftCorrectionRead
from app.schemas.mcp_app import (
    McpAppApprovalRead,
    McpAppFrameRead,
    McpAppResourceRead,
    McpAppToolCall,
)
from app.schemas.mention import MentionAccessList, MentionAccessRequest
from app.schemas.message_rating import (
    MessageRatingCreate,
    MessageRatingRead,
)
from app.schemas.message_reaction import ReactionGroupList
from app.schemas.visual import VisualPublish, VisualPublished
from app.schemas.workspace import (
    ConversationWorkspaceOrigins,
    WorkspaceFileContent,
    WorkspaceFileRead,
    WorkspaceListing,
    WorkspaceUploadProgress,
)
from app.services import conversation_search
from app.services.sandbox_workspace import owner_label, stored_ceiling

router = APIRouter()


@router.get(
    "/search",
    response_model=ConversationSearchList,
    dependencies=[Depends(require(Perm.AGENTS_VIEW))],
)
async def search_conversation_messages(
    current_user: CurrentUser,
    active_org: ActiveOrg,
    query: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=40, ge=1, le=50),
) -> Any:
    """Search readable message text, including archives, with highlighted snippets.

    Matches use the existing indexed full-text search and the same access rules
    as reading a transcript. Snippets contain plain text with matched words
    wrapped in `**`, never trusted HTML. Only the best `limit` threads return.
    """
    return {
        "items": await conversation_search.search(
            query=query, organization_id=active_org.id, user_id=current_user.id, limit=limit
        )
    }


@router.get("/unread-count", response_model=UnreadChats, openapi_extra=INTERNAL)
async def count_unread_chats(service: ConversationSvc, ctx: Auth) -> Any:
    """How many of your own chats hold an answer you have not seen."""
    return await service.unread_chats(ctx)


@router.get("/waiting-questions", response_model=WaitingChatQuestionList, openapi_extra=INTERNAL)
async def list_waiting_questions(
    service: ConversationSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> Any:
    """Find unanswered web-chat questions addressed to the signed-in member.

    Returns only navigation metadata. Open the conversation to read and answer
    the question; access to the approval queue is unrelated.
    """
    return await service.list_waiting_questions(ctx, skip=skip, limit=limit)


@router.post("/mention-access", response_model=MentionAccessList, openapi_extra=INTERNAL)
async def check_mention_access(
    body: MentionAccessRequest,
    service: ConversationMentionSvc,
    current_user: CurrentUser,
    ctx: Auth,
) -> Any:
    """Whether each member about to be `@`-mentioned can open the chat (#3746).

    Asked by the composer before a message naming people is sent, so the author
    can share the chat with whoever cannot open it yet. `can_share` says whether
    the caller may: they own the chat and it is not a project's. Without a
    `conversation_id` the answer is for the chat the message starts. Members of
    other organizations are left out of the answer.
    """
    items = await service.access(
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        conversation_id=body.conversation_id,
        project_id=body.project_id,
        people=body.user_ids,
    )
    return {"items": items}


@router.get("/background-tasks", response_model=list[ConversationTaskRead])
async def list_background_tasks(
    service: ConversationTaskSvc, ctx: Auth, conversation_id: UUID | None = None
) -> Any:
    """The current member's delegated topics, optionally from one source conversation."""
    return await service.list_for_member(ctx, conversation_id=conversation_id)


@router.post("/background-tasks/{task_id}/stop", response_model=ConversationTaskRead)
async def stop_background_task(task_id: UUID, service: ConversationTaskSvc, ctx: Auth) -> Any:
    """Stop the member's task, retaining its transcript and any work already done."""
    return await service.stop(ctx, task_id)


@router.get("/coding-changes/{change_id}", response_model=CodingTaskChangeRead)
async def get_coding_task_change(change_id: UUID, service: CodingTaskChangeSvc, ctx: Auth) -> Any:
    """What one coding-agent task changed: its files, then each file's part of the patch.

    `change_id` is the `changes_id` a `run_coding_agent` result names. Readable by
    whoever may read the conversation the task ran in - the transcript's own
    check - and missing (404) for anybody else, in this organization or another.
    """
    return await service.read(ctx, change_id)


@router.post(
    "/coding-changes/{change_id}/revert",
    dependencies=[Depends(limit_coding_revert)],
    response_model=CodingTaskChangeRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def revert_coding_task_change(
    change_id: UUID, service: CodingTaskChangeSvc, ctx: Auth
) -> Any:
    """Queue a recoverable task revert; read its change set to follow the outcome."""
    return await service.revert(ctx, change_id)


@router.get("/shared-with-me", response_model=ConversationList)
async def list_shared_with_me(
    share_service: ConversationShareSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    include_archived: bool = True,
    work_status: WorkStatusFilter | None = Query(
        default=None, description="Only chats with this status; `none` for chats without one"
    ),
) -> Any:
    """List shares in the active organization; filter archives before paging/counting.

    Set `include_archived=false` for the newest active shares, as in the sidebar.
    """
    items, total = await share_service.list_shared_with_me(
        current_user.id,
        organization_id=active_org.id,
        skip=skip,
        limit=limit,
        include_archived=include_archived,
        work_status=work_status,
    )
    return ConversationList(items=items, total=total)


@router.get("/shared/{token}", response_model=SharedConversationRead)
async def get_shared_conversation(
    token: str,
    share_service: ConversationShareSvc,
) -> Any:
    """Access a shared conversation via public token (no auth required)."""
    return await share_service.get_by_token(token)


@router.get(
    "",
    response_model=ConversationList,
    dependencies=[PUBLIC, Depends(key_needs(Perm.RUNS_VIEW))],
)
async def list_conversations(
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    auth: Auth,
    skip: int = Query(0, ge=0, description="Number of conversations to skip"),
    limit: int = Query(50, ge=1, le=100, description="Maximum conversations to return"),
    for_model: bool = Query(
        False, description="Omit conversations containing guardrail-refused turns"
    ),
    search: str | None = Query(default=None, description="Search by title"),
    agent_id: UUID | None = Query(default=None, description="Only threads this agent answered in"),
    include_archived: bool = Query(False, description="Include archived conversations"),
    archived_only: bool = Query(False, description="Only archived conversations"),
    sort_by: Literal["title", "created_at", "updated_at"] = Query(
        "updated_at", description="Sort column"
    ),
    sort_dir: Literal["asc", "desc"] = Query("desc", description="Sort direction"),
    favourites_first: bool = Query(
        True, description="Pin favourites before the requested ordering"
    ),
    hide_api: bool = Query(False, description="Leave out conversations opened over the API"),
    hide_channels: bool = Query(
        True,
        description="Leave out threads a bot answers in (Slack, Mattermost, Telegram, Teams)",
    ),
    project_id: UUID | None = Query(default=None, description="Only chats started in this project"),
    project_scope: Literal["include", "only", "exclude"] = Query(
        "include", description="Include, isolate or exclude project chats from pagination"
    ),
    work_status: WorkStatusFilter | None = Query(
        default=None, description="Only chats with this status; `none` for chats without one"
    ),
) -> Any:
    """List conversations for the current user.

    Threads from channels are left out by default: they belong to the channel and are
    reached from Runs and the channel's page. `hide_channels=false` lists them again.

    Narrowed the same way `/admin/conversations` is, minus what only a
    deployment administrator may ask - there is no filter by owner here, and
    nothing sorts by one. `agent_id` matches threads an agent *answered in*
    rather than threads it owns, because the picker can be changed mid-thread;
    one from another organization matches nothing, since the search runs inside
    the caller's own tenant.

    The sort keys are a `Literal` rather than a string the repository looks up:
    an unknown key there falls back to recency, which would answer a typo with
    a plausible page instead of a 422.
    """
    items, total = await conversation_service.list_conversations(
        user_id=current_user.id,
        organization_id=active_org.id,
        skip=skip,
        limit=limit,
        search=search,
        agent_id=agent_id,
        include_archived=include_archived,
        archived_only=archived_only,
        sort_by=sort_by,
        sort_dir=sort_dir,
        **({"favourites_first": False} if not favourites_first else {}),
        hide_api=hide_api,
        hide_channels=hide_channels,
        project_id=project_id,
        project_scope=project_scope,
        reader=auth,
        for_model=for_model,
        work_status=work_status,
    )
    return ConversationList(items=items, total=total)  # ty: ignore[invalid-argument-type]


@router.post(
    "",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def create_conversation(
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    projects: ProjectSvc,
    ctx: Auth,
    data: ConversationCreate | None = None,
) -> Any:
    """Create a new conversation, in a project the caller may work in when one is named."""
    if data is None:
        data = ConversationCreate()
    if data.project_id is not None:
        await projects.check_can_start(ctx, data.project_id)
    data = data.model_copy(update={"user_id": current_user.id})
    data = data.model_copy(update={"organization_id": active_org.id})
    return await conversation_service.create_conversation(data)


@router.get("/{conversation_id}", response_model=ConversationReadWithMessages)
async def get_conversation(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    costs: ChatCostVisibilitySvc,
    include_messages: bool = Query(True),
) -> Any:
    """Get a conversation, optionally including its full transcript.

    `include_messages=false` returns metadata and an empty messages list; use
    the paginated messages route to open a transcript in the console. The
    default remains the complete transcript for existing API callers.

    Always scoped to the caller. This used to pass `user_id=None` - "do not
    filter by owner" - for anybody whose `users.role` column said `admin`, which
    made a conversation somebody else had with an agent readable on the strength
    of a column no other check on the platform respected. Reading another
    person's conversations is a deployment-administration act and lives on
    `/admin/conversations`, gated on `is_app_admin`.

    `ctx` carries the caller's grants so a trigger's run-log - owned by nobody -
    resolves against its agent's access; without it that thread would 404 for
    the very person who created the schedule.
    """
    conversation = await conversation_service.get_conversation(
        conversation_id,
        organization_id=active_org.id,
        include_messages=include_messages,
        user_id=current_user.id,
        ctx=ctx,
    )

    if not include_messages:
        return ConversationRead.model_validate(conversation)
    return await costs.conversation(ctx, await conversation_service.as_read(conversation, ctx))


@router.post(
    "/{conversation_id}/fork",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_fork)],
)
async def fork_conversation(
    conversation_id: UUID,
    data: ConversationForkCreate,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """Fork one of your conversations at an answer into a new chat (#2762).

    The new conversation is yours, in the same project, and holds a copy of the
    messages up to and including `message_id`, with their tool calls; the next
    turn continues from there. The source is unchanged. Attachments, cost and
    run records are not copied.

    Only the conversation's owner, or the creator of a shared routine history,
    may fork it; anybody else gets 404. `400`
    when a run in the copied history is still running or parked on an
    approval or a question, or the prefix exceeds 2,000 messages, 10,000 tool
    calls or 20 MiB. Conversations with a saved checklist require their latest
    answer with no later messages, so the checklist cannot come from later
    history (`400` otherwise).
    Externalized summary content is restored within the same byte quota, at
    most 100 references and ten seconds; unavailable or over-limit content
    refuses the copy (`400`) without creating a partial fork.
    Retained copies reserve their payload plus 4 KiB per conversation and
    1 KiB per message/tool call, within 100 MiB per member in the organization
    and 1 GiB per organization. Only deleting a fork frees its charge.
    Exhaustion or a drawing with source-only image files returns `400`.
    `409` means the history or organization admission is busy and can be retried.
    `forked_from` on the response names the source, and is only ever
    set for the person who owns both. `429` past ten forks a minute per member
    and organization.
    """
    return await conversation_service.fork(
        conversation_id,
        message_id=data.message_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        ctx=ctx,
    )


@router.get("/{conversation_id}/metadata", response_model=ConversationRead)
async def get_conversation_metadata(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """Read conversation metadata without loading its transcript or model summary.

    Uses the same tenant and reader access as the full conversation read.
    Transcript consumers should page `/conversations/{id}/messages` separately.
    """
    return await conversation_service.get_metadata(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        ctx=ctx,
    )


@router.post(
    "/{conversation_id}/visuals/{visual_id}/publish",
    response_model=VisualPublished,
    status_code=status.HTTP_201_CREATED,
)
async def publish_visual(
    conversation_id: UUID, visual_id: str, data: VisualPublish, service: VisualSvc, ctx: Auth
) -> Any:
    """Save a visual from this conversation as an app, or as a new version of one.

    The visual is rebuilt from the transcript - revisions applied - and published
    under the agent whose turn drew it. The locked target determines whether
    this needs permission to create an app or edit an existing one.
    """
    return await service.publish(ctx, conversation_id, visual_id, data)


@router.post(
    "/{conversation_id}/visuals/{visual_id}/thumbnail",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def put_visual_thumbnail(
    conversation_id: UUID,
    visual_id: str,
    service: VisualSvc,
    ctx: Auth,
    file: UploadFile = File(...),
) -> None:
    """Keep the thumbnail the console made of a drawing, for the dashboard's tile."""
    await service.save_thumbnail(ctx, conversation_id, visual_id, await file.read())


@router.get(
    "/{conversation_id}/visuals/{visual_id}/images/{name}",
    response_class=Response,
)
async def get_visual_image(
    conversation_id: UUID, visual_id: str, name: str, service: VisualSvc, ctx: Auth
) -> Response:
    """One image a visual uses, for the console to put into the drawing.

    Read with the conversation's own access: whoever may read the thread may see
    the pictures drawn in it.
    """
    data, media_type = await service.image(ctx, conversation_id, visual_id, name)
    return visual_image_response(data, media_type)


@router.patch(
    "/{conversation_id}",
    response_model=ConversationRead,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def update_conversation(
    conversation_id: UUID,
    data: ConversationUpdate,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
) -> Any:
    """Update a conversation's title or archived status."""
    return await conversation_service.update_conversation(
        conversation_id,
        data,
        organization_id=active_org.id,
        user_id=current_user.id,
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_conversation(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    workspaces: WorkspaceSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> None:
    """Delete a conversation and all its messages."""
    await conversation_service.lock_for_deletion(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        ctx=ctx,
    )
    # Read workspace refs before the conversation delete flushes their cascade.
    # The purge queues remote destruction after commit, so a later refusal or
    # rollback cannot delete the files of a restored conversation.
    await workspaces.purge_for_conversation(ctx, conversation_id=conversation_id)
    await conversation_service.delete_conversation(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        ctx=ctx,
    )


@router.post(
    "/{conversation_id}/archive",
    response_model=ConversationRead,
)
async def archive_conversation(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
) -> Any:
    """Archive a conversation.

    Archived conversations are hidden from the default list view.
    """
    return await conversation_service.archive_conversation(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
    )


@router.post("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_conversation_read(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    data: ConversationSeen | None = None,
) -> None:
    """Record that the caller has the conversation open, which clears its unread mark.

    With `through`, only up to the newest message named there.

    The caller's own: a shared thread opened by one reader stays unread for the
    others. Authorized as a read, as a favourite is.
    """
    await conversation_service.mark_read(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        ctx=ctx,
        through=data.through if data else (),
    )


@router.post(
    "/{conversation_id}/tool-calls/{tool_call_id:path}/app",
    response_model=McpAppFrameRead,
    openapi_extra=INTERNAL,
    # Each address may load the page a few times, so minting them is counted too.
    dependencies=[Depends(limit_mcp_app_relay)],
)
async def mcp_app_frame(
    conversation_id: UUID,
    tool_call_id: str,
    ctx: Auth,
    service: McpAppSvc,
    message_id: UUID = Query(description="The saved assistant message owning this call"),
) -> Any:
    """A signed address of the MCP Apps page a tool call is shown with (#3450).

    For a reader of the conversation, while the call's connection shows pages.
    """
    return await service.frame(
        ctx, conversation_id=conversation_id, message_id=message_id, tool_call_id=tool_call_id
    )


@router.post(
    "/{conversation_id}/tool-calls/{tool_call_id:path}/app/tools-call",
    response_model=dict[str, Any],
    openapi_extra=INTERNAL,
    dependencies=[Depends(limit_mcp_app_relay)],
)
async def mcp_app_tools_call(
    conversation_id: UUID,
    tool_call_id: str,
    data: McpAppToolCall,
    ctx: Auth,
    service: McpAppSvc,
    message_id: UUID = Query(description="The saved assistant message owning this call"),
) -> Any:
    """Relay a page's `tools/call` to its server and answer with its `CallToolResult`.

    Held to the recorded and current binding. An action needing approval waits
    in the existing queue, then consumes that exact decision once before dispatch.
    """
    return await service.call_tool(
        ctx,
        conversation_id=conversation_id,
        message_id=message_id,
        tool_call_id=tool_call_id,
        name=data.name,
        arguments=data.arguments,
        approval_id=data.approval_id,
    )


@router.post(
    "/{conversation_id}/tool-calls/{tool_call_id:path}/app/resources-read",
    response_model=dict[str, Any],
    openapi_extra=INTERNAL,
    dependencies=[Depends(limit_mcp_app_relay)],
)
async def mcp_app_resources_read(
    conversation_id: UUID,
    tool_call_id: str,
    data: McpAppResourceRead,
    ctx: Auth,
    service: McpAppSvc,
    message_id: UUID = Query(description="The saved assistant message owning this call"),
) -> Any:
    """Relay a page's `resources/read` of a `ui://` resource on its server."""
    return await service.read_resource(
        ctx,
        conversation_id=conversation_id,
        message_id=message_id,
        tool_call_id=tool_call_id,
        uri=data.uri,
    )


@router.get(
    "/{conversation_id}/tool-calls/{tool_call_id:path}/app/approvals/{approval_id}",
    response_model=McpAppApprovalRead,
    openapi_extra=INTERNAL,
    dependencies=[Depends(limit_mcp_app_relay)],
)
async def mcp_app_action_approval(
    conversation_id: UUID,
    tool_call_id: str,
    approval_id: UUID,
    ctx: Auth,
    service: McpAppSvc,
    message_id: UUID = Query(description="The saved assistant message owning this call"),
) -> Any:
    """Read the page requester's own decision state without resuming the source run."""
    return await service.action_approval(
        ctx,
        conversation_id=conversation_id,
        message_id=message_id,
        tool_call_id=tool_call_id,
        approval_id=approval_id,
    )


@router.post("/{conversation_id}/favourite", response_model=ConversationRead)
async def favourite_conversation(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """Star a conversation, for the caller.

    A favourite belongs to the reader: it lifts the thread to the top of *their*
    sidebar and changes nothing about the thread. So it is authorized as a read -
    somebody a conversation was shared with may star it exactly as its owner may -
    and starring what is already starred is not an error (#929).
    """
    return await conversation_service.set_favourite(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        favourite=True,
        ctx=ctx,
    )


@router.delete("/{conversation_id}/favourite", response_model=ConversationRead)
async def unfavourite_conversation(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """Unstar a conversation, for the caller.

    Answers with the row rather than 204, like its POST: the sidebar re-renders
    one item and would otherwise have to guess what the rest of it now says.
    """
    return await conversation_service.set_favourite(
        conversation_id,
        organization_id=active_org.id,
        user_id=current_user.id,
        favourite=False,
        ctx=ctx,
    )


@router.get("/{conversation_id}/messages", response_model=MessageList)
async def list_messages(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    costs: ChatCostVisibilitySvc,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    latest: bool = False,
    before: UUID | None = None,
) -> Any:
    """List messages in a conversation, always scoped to the caller.

    `latest=true` selects the newest page, still returned chronologically.
    `before` selects messages older than this conversation's named message;
    combine both to page backwards without concurrent appends shifting offsets.

    Same reasoning as `get_conversation` above: cross-user reads belong to
    `/admin/conversations`, not to a column on the user row.

    `user_id` only enriches each message with the caller's rating. The
    organization is what makes the sentence above true - without it this
    returned any conversation in the deployment, transcript and tool
    arguments included.
    """
    items, total, cost, requires_rooms = await conversation_service.transcript(
        conversation_id,
        skip=skip,
        limit=limit,
        latest=latest,
        before=before,
        include_tool_calls=True,
        organization_id=active_org.id,
        user_id=current_user.id,
        ctx=ctx,
    )
    return await costs.transcript(
        ctx,
        MessageList(
            items=[MessageRead.model_validate(item) for item in items],
            total=total,
            cost=cost,
            requires_rooms=requires_rooms,
        ),
    )


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_message(
    conversation_id: UUID,
    data: MessageCreate,
    conversation_service: ConversationSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    costs: ChatCostVisibilitySvc,
) -> Any:
    """Add a message to a conversation in the caller's organization.

    Unscoped, this accepted a `role: "assistant"` turn into any conversation
    in the deployment, and it rendered to its owner as the agent's answer.
    """
    message = await conversation_service.add_message(
        conversation_id, data, organization_id=active_org.id, user_id=current_user.id
    )

    return await costs.message(ctx, MessageRead.model_validate(message))


@router.post(
    "/{conversation_id}/messages/{message_id}/rate",
    response_model=MessageRatingRead,
)
async def rate_message(
    conversation_id: UUID,
    message_id: UUID,
    data: MessageRatingCreate,
    rating_service: MessageRatingSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    response: Response,
) -> Any:
    """Rate an assistant message - 201 for new rating, 200 when updating."""
    rating, is_new = await rating_service.rate_message(
        conversation_id=conversation_id,
        message_id=message_id,
        user_id=current_user.id,
        organization_id=active_org.id,
        data=data,
    )
    if is_new:
        response.status_code = status.HTTP_201_CREATED
    return rating


@router.post(
    "/{conversation_id}/drafts/{tool_call_id}/corrections",
    response_model=DraftCorrectionRead,
    openapi_extra=INTERNAL,
    dependencies=[Depends(limit_draft_correction)],
)
async def correct_draft(
    conversation_id: UUID,
    tool_call_id: str,
    data: DraftCorrectionCreate,
    service: DraftCorrectionSvc,
    ctx: Auth,
) -> Any:
    """Keep your own version of one part of a draft the agent wrote you.

    Only in a conversation of your own. Where the agent keeps personal memory and
    memory maintenance is on, the edit is read once for a lasting writing
    preference, which that agent then remembers for you; `lesson_queued` says
    whether it will be. 404 for a draft part that is not there, 400 for an
    unchanged text.
    """
    return DraftCorrectionRead(
        lesson_queued=await service.accept(ctx, conversation_id, tool_call_id, data)
    )


@router.delete(
    "/{conversation_id}/messages/{message_id}/rate",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def remove_rating(
    conversation_id: UUID,
    message_id: UUID,
    rating_service: MessageRatingSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
) -> None:
    """Remove your rating from a message."""
    await rating_service.remove_rating(
        conversation_id=conversation_id,
        message_id=message_id,
        user_id=current_user.id,
        organization_id=active_org.id,
    )


@router.put(
    "/{conversation_id}/messages/{message_id}/reactions/{emoji}",
    response_model=ReactionGroupList,
)
async def react_to_message(
    conversation_id: UUID,
    message_id: UUID,
    emoji: str,
    service: MessageReactionSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """Put an emoji on a message you can read: an agent's answer or a person's turn.

    Reacting again with the same emoji changes nothing. Reactions are social and
    never count as a rating; the agent that wrote an answer reads them on its next
    turn. 400 for an emoji outside the chat's set, 404 for a message you cannot read.
    """
    return ReactionGroupList(
        items=await service.react(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=current_user.id,
            organization_id=active_org.id,
            emoji=emoji,
            ctx=ctx,
        )
    )


@router.delete(
    "/{conversation_id}/messages/{message_id}/reactions/{emoji}",
    response_model=ReactionGroupList,
)
async def remove_reaction(
    conversation_id: UUID,
    message_id: UUID,
    emoji: str,
    service: MessageReactionSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """Take your emoji off a message; one that was not there changes nothing."""
    return ReactionGroupList(
        items=await service.unreact(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=current_user.id,
            organization_id=active_org.id,
            emoji=emoji,
            ctx=ctx,
        )
    )


@router.post(
    "/{conversation_id}/messages/{message_id}/report",
    response_model=ContentReportFiled,
    status_code=status.HTTP_201_CREATED,
)
async def report_message(
    conversation_id: UUID,
    message_id: UUID,
    data: ContentReportCreate,
    service: ContentReportSvc,
    ctx: Auth,
) -> Any:
    """Report a message you can read to the people who manage members.

    `block_author` also blocks the member who wrote it: their messages are hidden from
    you, and the people told of the report are told of the block.
    """
    return await service.report_message(ctx, conversation_id, message_id, data)


@router.post(
    "/{conversation_id}/shares",
    response_model=ConversationShareRead,
    status_code=status.HTTP_201_CREATED,
)
async def share_conversation(
    request: Request,
    conversation_id: UUID,
    data: ConversationShareCreate,
    share_service: ConversationShareSvc,
    current_user: CurrentUser,
) -> Any:
    """Share a conversation with another user or generate a public link.

    Direct shares are bounded per organization, sender, recipient and pair across
    conversations. A refused attempt returns `429` with `Retry-After` and writes
    neither the share nor a notification. Link generation sends no notification.
    """
    result = await share_service.share_conversation(
        conversation_id,
        shared_by=current_user.id,
        shared_with=data.shared_with,
        shared_with_email=data.shared_with_email,
        generate_link=data.generate_link,
        permission=data.permission,
        mfa_verified=getattr(request.state, "mfa_verified", False) is True,
    )
    return result["share"]


@router.get("/{conversation_id}/shares", response_model=ConversationShareList)
async def list_shares(
    request: Request,
    conversation_id: UUID,
    share_service: ConversationShareSvc,
    current_user: CurrentUser,
) -> Any:
    """List all shares for a conversation (owner only)."""
    shares = await share_service.list_shares(
        conversation_id,
        current_user.id,
        mfa_verified=getattr(request.state, "mfa_verified", False) is True,
    )
    return ConversationShareList(items=shares, total=len(shares))


@router.patch("/{conversation_id}/shares/{share_id}", response_model=ConversationShareRead)
async def change_share_permission(
    conversation_id: UUID,
    share_id: UUID,
    data: ConversationShareUpdate,
    share_service: ConversationShareSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
) -> Any:
    """Change what a share with a person lets them do: `view` or `edit`.

    The conversation's owner only (`403` otherwise). `400` for a share link,
    which stays view-only; `404` when the share is not this conversation's
    or the conversation belongs to another organization.
    """
    return await share_service.change_permission(
        conversation_id,
        share_id,
        current_user.id,
        permission=data.permission,
        organization_id=active_org.id,
    )


@router.delete(
    "/{conversation_id}/shares/{share_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def revoke_share(
    request: Request,
    conversation_id: UUID,
    share_id: UUID,
    share_service: ConversationShareSvc,
    current_user: CurrentUser,
) -> None:
    """Revoke a conversation share."""
    await share_service.revoke_share(
        share_id,
        current_user.id,
        mfa_verified=getattr(request.state, "mfa_verified", False) is True,
    )


@router.delete(
    "/{conversation_id}/shared-with-me",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def leave_shared_conversation(
    conversation_id: UUID,
    share_service: ConversationShareSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
) -> None:
    """Remove a conversation somebody shared with you from your chats.

    Ends your own share of it; the conversation and everybody else's access to
    it stay. `404` when it was not shared with you in the active organization.
    """
    await share_service.leave(conversation_id, current_user.id, organization_id=active_org.id)


@router.post("/{conversation_id}/workspace/parts", response_model=WorkspaceUploadProgress)
async def upload_chat_part(
    conversation_id: UUID, workspaces: WorkspaceSvc, ctx: Auth, part: UploadPart
) -> Any:
    """Upload a large original to this chat's attached sandboxd container in ordered 8 MiB slices."""
    return await workspaces.add_chat_part(ctx, conversation_id, part)


@router.get("/{conversation_id}/workspace", response_model=WorkspaceListing)
async def list_workspace_files(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    workspaces: WorkspaceSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
) -> Any:
    """The files the agent kept in this conversation.

    Authorised by fetching the conversation first, which is the platform's
    answer to "is this yours" and reports a refusal as "not found" so ids stay
    unprobeable. The workspace itself is behind a service token that also
    unlocks `exec`, so nothing here is proxied until that check has passed - and
    the token never leaves this process.

    Read-only, and no sandbox is started: a container-backed workspace is read
    off the volume the service keeps, so a conversation from last week lists its
    files after its session was long reaped.
    """
    await conversation_service.get_conversation(
        conversation_id,
        organization_id=active_org.id,
        include_messages=False,
        user_id=current_user.id,
        include_favourite=False,
    )
    found = await workspaces.listing(ctx, conversation_id=conversation_id)
    if found is None:
        # No workspace is not an error. An agent without one is the default, and
        # an empty listing is the honest answer for a chat that never had files.
        return WorkspaceListing(
            scope="none", backend="none", owner_label="No files", items=[], total=0
        )

    row, contents = found
    items = [
        WorkspaceFileRead(
            path=str(entry.get("path")),
            size=entry.get("size"),
            is_dir=bool(entry.get("is_dir")),
            modified_at=entry.get("modified_at"),
            preview=contents.previews.get(str(entry.get("path"))),
            thumbnail=contents.thumbnails.get(str(entry.get("path"))),
        )
        for entry in contents.entries
    ]
    return WorkspaceListing(
        scope=row.scope,
        backend=row.backend,
        owner_label=owner_label(row),
        items=items,
        total=len(items),
        bytes_total=row.bytes_total,
        # So the strip under the composer can show the fill when a conversation is
        # *opened*, rather than only after the next turn reports one. How full a
        # workspace is is a fact about now, not about what a turn cost.
        bytes_limit=stored_ceiling(row),
        unreadable_reason=contents.unreadable_reason,
        unreadable_code=contents.unreadable_code,
        truncated=contents.truncated,
    )


@router.get("/{conversation_id}/workspace-origins", response_model=ConversationWorkspaceOrigins)
async def list_workspace_origins(conversation_id: UUID, workspaces: WorkspaceSvc, ctx: Auth) -> Any:
    """List actual project and agent file origins without starting any runtime.

    Each origin is read through its own existing resource endpoint: project_id
    selects project files, workspace_id selects agent files. Identical paths in
    separate origins never fall back to one another. Access is rechecked on reads.
    """
    return await workspaces.origins(ctx, conversation_id=conversation_id)


@router.get("/{conversation_id}/workspace/file", response_model=WorkspaceFileContent)
async def read_workspace_file(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    workspaces: WorkspaceSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    path: str = Query(description="Path inside the workspace, as the listing gives it"),
) -> Any:
    """One file's text.

    The path arrives as a query parameter rather than in the URL: workspace
    paths contain slashes, and a path parameter would either need escaping the
    client has to get right or a catch-all route that swallows the ones below
    it.
    """
    await conversation_service.get_conversation(
        conversation_id,
        organization_id=active_org.id,
        include_messages=False,
        user_id=current_user.id,
        include_favourite=False,
    )
    content = await workspaces.read_text(ctx, conversation_id=conversation_id, path=path)
    if content is None:
        raise NotFoundError(
            message="No such file in this conversation's workspace",
            details={"path": path},
        )
    return WorkspaceFileContent(path=path, content=content)


@router.get("/{conversation_id}/workspace/raw", response_model=None)
async def read_workspace_bytes(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    workspaces: WorkspaceSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    path: str = Query(description="Path inside the workspace, as the listing gives it"),
    download: bool = Query(False, description="Force a download rather than a preview"),
) -> Response:
    """One file as bytes, so the panel beside the chat can show it and save it.

    The sibling of `/file`, which answers with text in JSON: a chart or a PDF an
    agent produced is not a string, and decoding one as UTF-8 to re-encode it is a
    corrupt file.

    Addressed through the conversation rather than through the workspace's own id,
    which is not a duplicate of `/sandbox-workspaces/{id}/raw` but the reason both
    exist: this authorises by fetching the conversation, so somebody a chat was
    *shared with* reaches these files, and the id-addressed route matches
    conversations a caller owns. Pointing the panel at that one showed a share
    recipient files it then refused to open.

    What may be displayed rather than downloaded is decided once, in
    `_workspace_bytes.INLINE_TYPES`, so the answer cannot differ by surface.
    """
    await conversation_service.get_conversation(
        conversation_id,
        organization_id=active_org.id,
        include_messages=False,
        user_id=current_user.id,
        include_favourite=False,
    )
    data = await workspaces.read_bytes(ctx, conversation_id=conversation_id, path=path)
    return file_response(data, path=path, download=download)


@router.get("/{conversation_id}/workspace/archive", response_model=None)
async def download_workspace_folder(
    conversation_id: UUID,
    conversation_service: ConversationSvc,
    workspaces: WorkspaceSvc,
    current_user: CurrentUser,
    active_org: ActiveOrg,
    ctx: Auth,
    path: str = Query(
        "", description="Folder inside the workspace, as the listing gives it; empty for all of it"
    ),
) -> Any:
    """One workspace folder as a `.zip`, streamed (#2479).

    Authorised exactly as `/raw` is, by fetching the conversation first - so
    somebody a chat was shared with downloads a folder of it, and nobody who
    could not open one of its files can. Bounded by
    `WORKSPACE_ARCHIVE_MAX_ENTRIES` and `WORKSPACE_ARCHIVE_MAX_BYTES`: a folder
    past either is refused with a 413 before anything is sent, rather than
    arriving as a zip that silently lacks files. Tooling folders the panel hides
    (`.git`, `node_modules`, `.venv`, ...) are left out.
    """
    await conversation_service.get_conversation(
        conversation_id,
        organization_id=active_org.id,
        include_messages=False,
        user_id=current_user.id,
        include_favourite=False,
    )
    folder = await workspaces.folder_zip(ctx, conversation_id=conversation_id, folder=path)
    return StreamingResponse(
        folder.chunks,
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition("attachment", folder.name)},
    )
