"""Install the bundled skills into an organization.

The same copy organization creation and the skills listing's top-up make, from
a terminal - for a fresh deployment that should come up with something in it,
and for a scripted setup that has no browser to click in.

Idempotent, and it refreshes: a skill the organization is missing is installed,
and a copy nobody has edited since it was seeded is brought up to the version
this release ships - which is how an improved bundled skill reaches an
organization created before it. A copy the organization edited is left exactly
as it is: a seed command that reset the refund policy on every deploy would be a
command nobody dares run twice. `--replace` is the one way to take the bundled
version over such edits, named on the command line by whoever decides to lose
them.
"""

import asyncio
from uuid import UUID

import click
from sqlalchemy.exc import IntegrityError

from app.commands import command, info, success, warning
from app.core.exceptions import AlreadyExistsError
from app.db.session import get_db_context
from app.repositories import member_repo, organization_repo
from app.services import skill_library
from app.services.authz import PrincipalService
from app.services.skills import LibraryRefresh, SkillService


@command("seed-skills", help="Install the bundled skills into an organization")
@click.option("--org", "org_id", help="Organization id. Defaults to every organization.")
@click.option(
    "--skill",
    "skill_keys",
    multiple=True,
    help="Only this bundled skill, by folder name; repeat for more. Defaults to all of them.",
)
@click.option("--dry-run", is_flag=True, help="Say what would change and stop")
@click.option(
    "--replace",
    is_flag=True,
    help="Also replace copies edited here with the bundled version - their edits are lost",
)
def seed_skills(
    org_id: str | None, skill_keys: tuple[str, ...], dry_run: bool, replace: bool
) -> None:
    """Install and refresh the skills in `app/core/catalog/skills` in an organization.

    `--skill` narrows it to the ones named: a release that ships a new bundled skill
    installs that one without bringing back a skill an organization deleted.
    """
    asyncio.run(_run(org_id, skill_keys, dry_run, replace))


_DONE = {
    LibraryRefresh.INSTALL: "installed",
    LibraryRefresh.CURRENT: "up to date",
    LibraryRefresh.UPDATE: "updated to the bundled version",
    LibraryRefresh.EDITED: "edited here, left alone (--replace takes the bundled version)",
    LibraryRefresh.UNTRACKED: (
        "differs from the bundled version and was copied before edits were tracked, "
        "left alone (--replace takes the bundled version)"
    ),
    LibraryRefresh.WAITING: (
        "agents follow it: the bundled version waits under Skills until it is checked on them"
    ),
    LibraryRefresh.ARCHIVED: "archived here, left alone until it is restored",
}
_WOULD = {
    LibraryRefresh.INSTALL: "would install",
    LibraryRefresh.CURRENT: "up to date",
    LibraryRefresh.UPDATE: "would update to the bundled version",
    LibraryRefresh.EDITED: _DONE[LibraryRefresh.EDITED],
    LibraryRefresh.UNTRACKED: _DONE[LibraryRefresh.UNTRACKED],
    LibraryRefresh.WAITING: "agents follow it: would wait under Skills until it is checked on them",
    LibraryRefresh.ARCHIVED: _DONE[LibraryRefresh.ARCHIVED],
}


async def _run(
    org_id: str | None, skill_keys: tuple[str, ...], dry_run: bool, replace: bool
) -> None:
    bundled = skill_library.library()
    if not bundled:
        warning("No bundled skills found - is app/core/catalog/skills missing?")
        return
    if skill_keys:
        unknown = sorted(set(skill_keys) - {skill.key for skill in bundled})
        if unknown:
            warning(f"No bundled skill named {', '.join(unknown)}.")
            return
        bundled = tuple(skill for skill in bundled if skill.key in skill_keys)

    info(f"{len(bundled)} bundled skill(s): {', '.join(skill.key for skill in bundled)}")

    async with get_db_context() as db:
        organizations = (
            [await organization_repo.get_by_id(db, UUID(org_id))]
            if org_id
            else await organization_repo.list_all(db)
        )
        targets = [organization for organization in organizations if organization is not None]
        if not targets:
            warning("No such organization.")
            return

        for organization in targets:
            info(f"→ {organization.name}")
            # Seeded as the organization's owner, not as "the organization":
            # a skill records who owns it, that column is a foreign key to a
            # real person, and an owner is the one member guaranteed to exist
            # and to be allowed to edit what lands here.
            owner = await member_repo.first_owner_id(db, organization_id=organization.id)
            if owner is None:
                warning("    no owner - skipped")
                continue

            service = SkillService(db)
            ctx = PrincipalService(db).for_provisioning_owner(
                organization_id=organization.id, owner_id=owner
            )
            if dry_run:
                for skill in bundled:
                    plan = await service.plan_library_refresh(
                        ctx, skill.key, replace_edited=replace
                    )
                    click.echo(f"    {skill.name} - {_WOULD[plan]}")
                continue

            # Each skill under its own savepoint, exactly as the listing's
            # top-up does it: a listing committing the same skill mid-command
            # surfaces as an IntegrityError at flush, and without the savepoint
            # a caught one leaves the session dead for every skill after it.
            for skill in bundled:
                try:
                    async with db.begin_nested():
                        done = await service.refresh_from_library(
                            ctx, skill.key, replace_edited=replace
                        )
                except AlreadyExistsError, IntegrityError:
                    click.echo(
                        f"    {skill.name} - installed by somebody else meanwhile, left alone"
                    )
                    continue
                click.echo(f"    {skill.name} - {_DONE[done]}")

    success("Done." if not dry_run else "Dry run - nothing was written.")
