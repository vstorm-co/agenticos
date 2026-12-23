"""Encrypted Feishu and Lark events, card interactions and address checks."""

import asyncio
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import ChannelBotSvc
from app.services.channels.feishu_auth import FeishuAuthError
from app.services.channels.feishu_inbound import (
    FeishuUnavailable,
    NotFeishuBot,
    admit,
    authenticate,
)
from app.services.channels.feishu_protocol import Challenge, FeishuProtocolError
from app.services.workflow_execution.exceptions import WorkflowRunInputTooLargeError
from app.services.workflow_execution.resume import read_workflow_body

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_BODY_BYTES = 1_000_000
CHALLENGE_SECONDS = 0.85
ADMISSION_SECONDS = 2.6


@router.post("/{bot_id}/events", status_code=200, response_model=None)
async def feishu_events(bot_id: UUID, request: Request, bot_service: ChannelBotSvc) -> Any:
    """Return the address challenge or acknowledge admission after the request commits."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and (len(declared) > 10 or int(declared) > MAX_BODY_BYTES):
        raise HTTPException(status_code=413, detail="Payload too large")
    # Leave time for the function-scoped session to commit before the provider's deadline.
    try:
        async with asyncio.timeout(ADMISSION_SECONDS):
            # The encrypted body, not the presence of a signature, identifies a challenge.
            async with asyncio.timeout(CHALLENGE_SECONDS):
                raw = await read_workflow_body(request.stream(), limit=MAX_BODY_BYTES)
                verified = await authenticate(bot_service, bot_id, raw, request.headers)
            if isinstance(verified, Challenge):
                return {"challenge": verified.challenge}
            if verified is not None:
                await admit(bot_service, verified)
            return {}
    except WorkflowRunInputTooLargeError:
        raise HTTPException(status_code=413, detail="Payload too large") from None
    except NotFeishuBot:
        raise HTTPException(status_code=403, detail="Forbidden") from None
    except FeishuAuthError as exc:
        logger.warning("feishu_event_refused", extra={"bot_id": str(bot_id), "reason": str(exc)})
        raise HTTPException(status_code=401, detail="Unauthorized") from None
    except FeishuProtocolError:
        raise HTTPException(status_code=400, detail="Not a Feishu event") from None
    except TimeoutError, FeishuUnavailable:
        raise HTTPException(status_code=503, detail="Try again") from None
