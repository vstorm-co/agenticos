"""Tests for the application-administrator dependency.

There is no role-name gate to test beside it: authority inside an organization is a
permission from the catalog (`require(...)`), never a role name.
"""

from unittest.mock import MagicMock

import pytest

from app.api.deps import _require_app_admin
from app.core.exceptions import AuthorizationError


class TestCurrentAppAdmin:
    """Tests for CurrentAppAdmin dependency."""

    @pytest.mark.anyio
    async def test_app_admin_passes(self):
        mock_user = MagicMock()
        mock_user.is_app_admin = True

        result = await _require_app_admin(user=mock_user)
        assert result is mock_user

    @pytest.mark.anyio
    async def test_non_app_admin_fails(self):
        mock_user = MagicMock()
        mock_user.is_app_admin = False

        with pytest.raises(AuthorizationError):
            await _require_app_admin(user=mock_user)
