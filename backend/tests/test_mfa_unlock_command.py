"""Local operator recovery explicitly targets one account and changes counters only."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from click.testing import CliRunner

from app.commands import mfa_unlock as module
from app.core.exceptions import NotFoundError


@pytest.mark.security
def test_operator_command_requires_an_account_and_reason_then_calls_counter_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recover = AsyncMock()
    monkeypatch.setattr(module, "unlock_factor_attempts", recover)
    runner = CliRunner()
    assert runner.invoke(module.mfa_unlock, []).exit_code == 2
    recover.assert_not_awaited()
    account = uuid4()
    result = runner.invoke(
        module.mfa_unlock,
        ["--user", str(account), "--reason", "Account owner verified by the operator"],
    )
    assert result.exit_code == 0, result.output
    recover.assert_awaited_once_with(account, reason="Account owner verified by the operator")
    assert "enrolled factors are unchanged" in result.output


@pytest.mark.security
def test_operator_command_reports_an_expected_recovery_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        module,
        "unlock_factor_attempts",
        AsyncMock(side_effect=NotFoundError(message="Account not found.")),
    )
    result = CliRunner().invoke(
        module.mfa_unlock, ["--user", str(uuid4()), "--reason", "Account owner verified"]
    )
    assert result.exit_code == 1
    assert "Account not found." in result.output
    assert "enrolled factors are unchanged" not in result.output
