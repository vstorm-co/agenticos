"""Operator recovery for locked MFA methods, without changing enrolled factors."""

import asyncio
from uuid import UUID

import click

from app.commands import command, success
from app.core.exceptions import AppException
from app.services.mfa import unlock_factor_attempts


@command("mfa-unlock", help="Reset an account's MFA failure counters; preserve its factors")
@click.option("--user", "user_id", type=click.UUID, required=True, help="Account UUID")
@click.option(
    "--reason", required=True, help="Operator recovery reason recorded in the audit trail"
)
def mfa_unlock(user_id: UUID, reason: str) -> None:
    """Reset only MFA counters after an operator has verified the account owner.

    Requires local deployment operator access. This does not remove an
    authenticator, generate recovery codes or alter a deployment's MFA policy.
    """
    try:
        asyncio.run(unlock_factor_attempts(user_id, reason=reason))
    except AppException as failure:
        raise click.ClickException(failure.message) from failure
    success(f"Reset MFA failure counters for account {user_id}; enrolled factors are unchanged.")
