"""Looking at the public GitHub branches skills follow."""

import logging

from app.db.session import get_worker_db_context
from app.worker.jobs import CheckGitHubSkills

logger = logging.getLogger(__name__)


async def sweep_github_skills() -> int:
    from app.services.skill_github import SkillGitHubService

    async with get_worker_db_context() as db:
        return await SkillGitHubService(db).sweep()


async def check_github_skills(job: CheckGitHubSkills) -> None:
    """Read the branch once, then each skill's folder, holding no transaction meanwhile.

    Each skill is written in its own transaction, so one that fails to save keeps none
    of the others from their update; it stays due, and the next sweep asks again.
    """
    from app.services.skill_github import BranchCheck, SkillGitHubService

    async with get_worker_db_context() as db:
        followers = await SkillGitHubService(db).followers(job.repository, job.branch)
    if not followers:
        return
    branch = await BranchCheck.start(followers)
    for follower in followers:
        reading = await branch.read(follower)
        try:
            async with get_worker_db_context() as db:
                await SkillGitHubService(db).record(follower, reading)
        except Exception:
            logger.exception(
                "github_skill_check_failed", extra={"skill_id": str(follower.skill_id)}
            )
