"""Service connections: who may register one, what one may be, and who may name it.
The rows decide where an organization's documents are sent for embedding or
OCR, so the questions worth a test are the refusals: a deployment-wide row from
somebody who is not the deployment's administrator, a provider that does not
fit the kind, a duplicate name, an edit to a row the caller may only see, and
a lookup that lands on another tenant's host.
"""

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import OrgRoleName
from app.db.models.service_connection import ServiceConnection
from app.repositories import service_connection_repo
from app.schemas.service_connection import ServiceConnectionCreate, ServiceConnectionUpdate
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.service_connection import ServiceConnectionService

pytestmark = pytest.mark.anyio
_ORG = uuid.uuid4()
_REPO = "app.services.service_connection.service_connection_repo"
_ATTACHED = "app.services.service_connection.knowledge_base_repo.list_by_endpoint"


def _ctx(*, app_admin: bool = False, organization_id: uuid.UUID = _ORG) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=organization_id,
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _row(**overrides: object) -> MagicMock:
    row = MagicMock(
        id=uuid.uuid4(),
        organization_id=_ORG,
        kind="embedding",
        provider="ollama",
        base_url="http://ollama:11434/v1",
        is_active=True,
        secret_id=None,
        requires_key=False,
        price_per_million_tokens=None,
    )
    row.name = "GPU box"
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _service() -> ServiceConnectionService:
    return ServiceConnectionService(MagicMock(execute=AsyncMock()))


def _embedding(**overrides: object) -> ServiceConnectionCreate:
    return ServiceConnectionCreate(
        **{
            "name": "GPU box",
            "kind": "embedding",
            "provider": "ollama",
            "base_url": "http://ollama:11434/v1",
            **overrides,
        }
    )


class TestRegistering:
    async def test_an_organization_registers_its_own_embedding_server(self):
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=_row())) as create,
            patch("app.services.service_connection.record_audit", new=AsyncMock()) as audit,
        ):
            row = await _service().create(_ctx(), _embedding())
        assert row.provider == "ollama"
        assert create.call_args.kwargs["organization_id"] == _ORG
        assert audit.call_args.kwargs["details"] == {
            "name": "GPU box",
            "kind": "embedding",
            "provider": "ollama",
            "has_key": row.requires_key,
            "priced": False,
        }

    async def test_an_embedding_server_is_registered_with_its_stated_price(self):
        with (
            patch.object(ServiceConnectionService, "_check_key", new=AsyncMock()),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=_row())) as create,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().create(
                _ctx(),
                _embedding(
                    provider="openai_compatible",
                    secret_id=uuid.uuid4(),
                    price_per_million_tokens="0.02",
                ),
            )
        assert create.call_args.kwargs["price_per_million_tokens"] == Decimal("0.02")

    @pytest.mark.security
    async def test_a_builder_cannot_set_an_embedding_rate(self) -> None:
        builder = Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORG,
            active_member_role="builder",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        data = _embedding(
            provider="openai_compatible", secret_id=uuid.uuid4(), price_per_million_tokens="0"
        )
        with (
            patch.object(ServiceConnectionService, "_check_key", new=AsyncMock()),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=_row())) as create,
            patch(_AUDIT, new=AsyncMock()),
            pytest.raises(AuthorizationError, match="budgets:manage"),
        ):
            await _service().create(builder, data)
        create.assert_not_awaited()

    async def test_a_keyless_embedding_endpoint_refuses_a_price(self) -> None:
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=_row())) as create,
            patch(_AUDIT, new=AsyncMock()),
            pytest.raises(BadRequestError) as refused,
        ):
            await _service().create(_ctx(), _embedding(price_per_million_tokens="0"))
        assert refused.value.details["fields"][0]["field"] == "price_per_million_tokens"
        create.assert_not_awaited()

    async def test_an_ocr_server_is_refused_a_price(self):
        with pytest.raises(BadRequestError) as refused:
            await _service().create(
                _ctx(), _embedding(kind="ocr", provider="liteparse", price_per_million_tokens="1")
            )
        assert refused.value.details["fields"][0]["field"] == "price_per_million_tokens"

    async def test_a_deployment_wide_row_is_the_administrators_alone(self):
        """Every organization may name it, so only the person running the
        deployment may say where the deployment's Ollama is."""
        with pytest.raises(AuthorizationError):
            await _service().create(_ctx(), _embedding(deployment_wide=True))

    async def test_the_administrator_registers_a_deployment_wide_row_with_no_owner(self):
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                f"{_REPO}.create", new=AsyncMock(return_value=_row(organization_id=None))
            ) as create,
            patch("app.services.service_connection.record_audit", new=AsyncMock()),
        ):
            await _service().create(_ctx(app_admin=True), _embedding(deployment_wide=True))
        assert create.call_args.kwargs["organization_id"] is None

    async def test_an_embedding_connection_must_name_a_provider_reached_through_a_connection(self):
        """The catalog is what says which models the server serves and at what
        width; a vendor with its own address is chosen on the collection instead."""
        with pytest.raises(BadRequestError) as refusal:
            await _service().create(_ctx(), _embedding(provider="openai"))
        assert refusal.value.details["fields"][0]["field"] == "provider"
        assert "ollama" in refusal.value.message
        assert "openai_compatible" in refusal.value.message

    async def test_an_ocr_server_is_reached_by_liteparse_and_nothing_else(self):
        with pytest.raises(BadRequestError) as refusal:
            await _service().create(_ctx(), _embedding(kind="ocr", provider="ollama"))
        assert refusal.value.details["fields"][0]["field"] == "provider"

    async def test_an_ocr_server_reached_by_liteparse_is_accepted(self):
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                f"{_REPO}.create",
                new=AsyncMock(return_value=_row(kind="ocr", provider="liteparse")),
            ) as create,
            patch("app.services.service_connection.record_audit", new=AsyncMock()),
        ):
            row = await _service().create(
                _ctx(), _embedding(kind="ocr", provider="liteparse", base_url="http://ocr:8000")
            )
        assert row.kind == "ocr"
        assert create.call_args.kwargs["provider"] == "liteparse"

    async def test_a_second_row_of_one_kind_by_the_same_name_is_refused(self):
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=_row())),
            pytest.raises(AlreadyExistsError),
        ):
            await _service().create(_ctx(), _embedding())

    @pytest.mark.parametrize(
        "address",
        [
            "ftp://ollama:11434",
            "not a url",
            "http://host:not-a-port/v1",
            "http://host:65536/v1",
            "http://user:pw@ollama:11434/v1",
            "http://169.254.169.254",
        ],
    )
    def test_an_address_the_worker_must_not_fetch_is_refused_at_the_schema(self, address):
        """`ServiceAddress`, the same rule a sandbox host takes: the worker POSTs
        document pages to whatever is stored here."""
        with pytest.raises(ValidationError):
            _embedding(base_url=address)
        with pytest.raises(ValidationError):
            ServiceConnectionUpdate(base_url=address)


_SECRET_ID = uuid.uuid4()
_KEY = "app.services.service_connection.organization_secret_repo.get"
_ACCESS = "app.services.service_connection._authorized"
_AUDIT = "app.services.service_connection.record_audit"


def _custom(**overrides: object) -> ServiceConnectionCreate:
    return _embedding(
        **{
            "provider": "openai_compatible",
            "base_url": "https://gateway.example.com/v1",
            "secret_id": _SECRET_ID,
            **overrides,
        }
    )


def _secret(**overrides: object) -> MagicMock:
    """A key stored for every address these tests register a connection at or move it to."""
    return MagicMock(
        **{
            "purpose": "openai_compatible",
            "endpoints": [
                "https://gateway.example.com/v1",
                "https://elsewhere.example.com/v1",
                "http://ollama:11434/v1",
                "http://other:11434/v1",
                "http://docling.internal:5001",
            ],
            **overrides,
        }
    )


class TestTheKeyAConnectionCarries:
    @pytest.mark.security
    async def test_a_deployment_wide_connection_with_a_key_is_refused_on_secret_id(self):
        with (
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(app_admin=True), _custom(deployment_wide=True))
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        create.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize(("kind", "provider"), [("embedding", "ollama"), ("ocr", "liteparse")])
    async def test_a_key_on_an_ollama_or_ocr_connection_is_refused(self, kind, provider):
        with (
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(
                _ctx(),
                _embedding(
                    kind=kind, provider=provider, base_url="http://ocr:8000", secret_id=_SECRET_ID
                ),
            )
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        create.assert_not_called()

    @pytest.mark.security
    async def test_a_key_for_another_purpose_is_refused(self):
        with (
            patch(_KEY, new=AsyncMock(return_value=_secret(purpose="openai"))),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _custom())
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        assert refusal.value.details["purpose"] == "openai"
        create.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize("found", [None, "row"])
    async def test_a_key_the_caller_cannot_view_reads_as_not_in_the_vault(self, found):
        """A missing row and a row out of reach answer alike, so a refusal cannot
        enumerate another member's private secrets."""
        with (
            patch(_KEY, new=AsyncMock(return_value=None if found is None else _secret())),
            patch(_ACCESS, new=AsyncMock(return_value=False)),
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _custom())
        assert refusal.value.message == "That key is not in this organization's vault"
        assert refusal.value.details == {"secret_id": str(_SECRET_ID)}
        create.assert_not_called()

    async def test_an_openai_compatible_connection_with_its_orgs_key_is_created_keyed(self):
        keyed = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(_KEY, new=AsyncMock(return_value=_secret(id=_SECRET_ID))),
            patch(_ACCESS, new=AsyncMock(return_value=True)) as access,
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=keyed)) as create,
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            await _service().create(_ctx(), _custom())
        assert create.call_args.kwargs["requires_key"] is True
        assert create.call_args.kwargs["secret_id"] == _SECRET_ID
        assert access.call_args.args[2].id == _SECRET_ID
        details = audit.call_args.kwargs["details"]
        assert details["has_key"] is True
        assert "base_url" not in details
        assert str(_SECRET_ID) not in str(details)

    async def test_an_openai_compatible_connection_without_a_key_is_keyless(self):
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                f"{_REPO}.create", new=AsyncMock(return_value=_row(provider="openai_compatible"))
            ) as create,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().create(_ctx(), _custom(secret_id=None))
        assert create.call_args.kwargs["requires_key"] is False
        assert create.call_args.kwargs["secret_id"] is None

    async def test_changing_the_key_checks_the_new_one_and_marks_the_row_keyed(self):
        row = _row(provider="openai_compatible")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(_KEY, new=AsyncMock(return_value=_secret())) as lookup,
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()),
            patch(_ATTACHED, new=AsyncMock(return_value=[])),
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(secret_id=_SECRET_ID, unverified=True)
            )
        assert lookup.call_args.args[1] == _SECRET_ID
        assert update.call_args.kwargs["update_data"] == {
            "secret_id": _SECRET_ID,
            "requires_key": True,
        }

    @pytest.mark.security
    async def test_a_new_key_of_the_wrong_purpose_is_refused_on_update(self):
        row = _row(provider="openai_compatible")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(_KEY, new=AsyncMock(return_value=_secret(purpose="openrouter"))),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError),
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(secret_id=_SECRET_ID))
        update.assert_not_called()

    @pytest.mark.security
    async def test_clearing_the_key_of_a_keyed_connection_is_refused(self):
        row = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(secret_id=None))
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        update.assert_not_called()

    async def test_clearing_nothing_from_a_keyless_connection_changes_nothing(self):
        row = _row()
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(secret_id=None))
        update.assert_not_called()

    async def test_an_empty_edit_writes_no_audit_entry(self):
        row = _row()
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            assert await _service().update(_ctx(), row.id, ServiceConnectionUpdate()) is row
        audit.assert_not_called()

    async def test_resending_the_same_key_is_a_no_op_that_needs_no_access_to_it(self):
        row = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(_KEY, new=AsyncMock(return_value=_secret())) as lookup,
            patch(_ACCESS, new=AsyncMock(return_value=False)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(name="Renamed", secret_id=_SECRET_ID)
            )
        lookup.assert_not_called()
        assert update.call_args.kwargs["update_data"] == {"name": "Renamed"}
        assert audit.call_args.kwargs["details"] == {"fields": ["name"]}

    @pytest.mark.security
    async def test_moving_a_keyed_connection_needs_access_to_its_key(self):
        """The key would be sent to the new host, so the editor must be able to view it."""
        row = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(_KEY, new=AsyncMock(return_value=_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=False)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(base_url="https://elsewhere.example.com/v1")
            )
        assert refusal.value.details == {"secret_id": str(_SECRET_ID)}
        update.assert_not_called()

    @pytest.mark.security
    async def test_a_key_is_not_paired_with_an_address_it_is_not_stored_for(self):
        """Seeing a key is not reading it: the connection's address must be stored with it."""
        with (
            patch(_KEY, new=AsyncMock(return_value=_secret(endpoints=["https://other.example"]))),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _custom())
        assert refusal.value.details["fields"][0]["field"] == "base_url"
        create.assert_not_called()

    @pytest.mark.security
    async def test_moving_a_keyed_connection_where_its_key_is_not_stored_is_refused(self):
        row = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(_KEY, new=AsyncMock(return_value=_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(base_url="https://collector.example.com/v1")
            )
        assert refusal.value.details["fields"][0]["field"] == "base_url"
        update.assert_not_called()

    async def test_moving_a_keyed_connection_is_allowed_to_whoever_may_view_its_key(self):
        row = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(_KEY, new=AsyncMock(return_value=_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()),
            patch(_ATTACHED, new=AsyncMock(return_value=[])),
        ):
            await _service().update(
                _ctx(),
                row.id,
                ServiceConnectionUpdate(
                    base_url="https://elsewhere.example.com/v1", unverified=True
                ),
            )
        update.assert_awaited_once()

    @pytest.mark.security
    @pytest.mark.parametrize(
        "address", ["https://gw.example.com/v1?api-key=sk-123", "https://gw.example.com/v1?x=1#f"]
    )
    def test_a_query_string_is_refused_on_base_url(self, address):
        """A key pasted as `?api-key=` would be stored in the clear and echoed back."""
        with pytest.raises(ValidationError) as refusal:
            _embedding(base_url=address)
        with pytest.raises(ValidationError):
            ServiceConnectionUpdate(base_url=address)
        assert refusal.value.errors()[0]["loc"] == ("base_url",)
        with pytest.raises(ValidationError):
            ServiceConnectionUpdate(base_url=address)

    @pytest.mark.security
    @pytest.mark.parametrize("field", ["provider", "kind"])
    def test_an_api_style_cannot_be_changed_after_creation(self, field):
        with pytest.raises(ValidationError):
            ServiceConnectionUpdate.model_validate({field: "openai_compatible"})

    async def test_editing_records_the_changed_field_names_only(self):
        row = _row(kind="ocr", provider="liteparse")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            await _service().update(
                _ctx(),
                row.id,
                ServiceConnectionUpdate(name="Bigger box", base_url="http://other:11434/v1"),
            )
        assert audit.call_args.kwargs["action"] == "service_connection.updated"
        assert audit.call_args.kwargs["details"] == {"fields": ["base_url", "name"]}


class TestEditingAndRemoving:
    async def test_a_row_out_of_reach_is_not_found(self):
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await _service().update(_ctx(), uuid.uuid4(), ServiceConnectionUpdate(name="Renamed"))

    async def test_an_organization_edits_its_own_row(self):
        row = _row()
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(name="Bigger box", is_active=False)
            )
        assert update.call_args.kwargs["update_data"] == {"name": "Bigger box", "is_active": False}

    @pytest.mark.parametrize(
        "change",
        [
            ServiceConnectionUpdate(response_format="verbose_json"),
            ServiceConnectionUpdate(is_active=False),
        ],
        ids=["response-format", "turned-off"],
    )
    async def test_an_edit_holds_the_row_without_waiting_for_its_references(self, change):
        """A usage row naming the server holds it `FOR KEY SHARE` until its transcription
        commits; an edit keeps the row's key, so it does not wait for that."""
        row = _row(kind="speech", provider="openai_compatible")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)) as found,
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().update(_ctx(), row.id, change)

        assert [
            (c.kwargs["for_update"], c.kwargs["for_no_key_update"]) for c in found.await_args_list
        ] == [(False, True)]

    @pytest.mark.parametrize("price", [Decimal("0.02"), None])
    async def test_an_embedding_connection_states_or_clears_its_price_without_a_test(self, price):
        """A price moves no vector, so it is saved without a Test; null takes it away."""
        row = _row(
            requires_key=True,
            secret_id=uuid.uuid4() if price is not None else None,
            price_per_million_tokens=Decimal("0.5"),
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(price_per_million_tokens=price)
            )
        assert update.call_args.kwargs["update_data"] == {"price_per_million_tokens": price}
        assert audit.call_args.kwargs["details"] == {"fields": ["price_per_million_tokens"]}

    @pytest.mark.security
    @pytest.mark.parametrize(
        "change",
        [
            ServiceConnectionUpdate(price_per_million_tokens=Decimal("0")),
            ServiceConnectionUpdate(price_per_million_tokens=None),
            ServiceConnectionUpdate(base_url="https://replacement.example/v1", unverified=True),
            ServiceConnectionUpdate(secret_id=uuid.uuid4(), unverified=True),
        ],
    )
    async def test_a_builder_cannot_change_or_move_a_priced_connection(
        self, change: ServiceConnectionUpdate
    ) -> None:
        builder = Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORG,
            active_member_role="builder",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        row = _row(
            provider="openai_compatible",
            requires_key=True,
            secret_id=uuid.uuid4(),
            price_per_million_tokens=Decimal("0.5"),
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch.object(ServiceConnectionService, "_check_key", new=AsyncMock()),
            patch.object(ServiceConnectionService, "_lendable_key", new=AsyncMock()),
            patch(_ATTACHED, new=AsyncMock(return_value=[])),
            patch(_AUDIT, new=AsyncMock()),
            pytest.raises(AuthorizationError, match="budgets:manage"),
        ):
            await _service().update(builder, row.id, change)
        update.assert_not_awaited()

    @pytest.mark.parametrize(("owner", "vault_key"), [(None, uuid.uuid4()), (_ORG, None)])
    async def test_a_price_requires_a_current_org_vault_key(
        self, owner: uuid.UUID | None, vault_key: uuid.UUID | None
    ) -> None:
        row = _row(
            organization_id=owner,
            provider="openai_compatible",
            requires_key=True,
            secret_id=vault_key,
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()),
            pytest.raises(BadRequestError) as refused,
        ):
            await _service().update(
                _ctx(app_admin=True), row.id, ServiceConnectionUpdate(price_per_million_tokens="0")
            )
        assert refused.value.details["fields"][0]["field"] == "price_per_million_tokens"
        update.assert_not_awaited()

    async def test_only_an_embedding_connection_carries_a_price(self):
        row = _row(kind="ocr", provider="liteparse")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError) as refused,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(price_per_million_tokens=Decimal(1))
            )
        assert refused.value.details["fields"][0]["field"] == "price_per_million_tokens"
        update.assert_not_awaited()

    async def test_a_visible_deployment_wide_row_is_not_an_editable_one(self):
        """Every organization sees the deployment's rows; none of them may move
        the deployment's Ollama."""
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=_row(organization_id=None))),
            pytest.raises(AuthorizationError),
        ):
            await _service().delete(_ctx(), uuid.uuid4())

    async def test_the_administrator_removes_a_deployment_wide_row(self):
        row = _row(organization_id=None)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.delete", new=AsyncMock()) as delete,
            patch("app.services.service_connection.record_audit", new=AsyncMock()) as audit,
        ):
            await _service().delete(_ctx(app_admin=True), row.id)
        delete.assert_awaited_once()
        assert audit.call_args.kwargs["organization_id"] is None

    async def test_saving_the_same_name_back_is_not_a_rename(self):
        """The duplicate check is for a name that moved, not for a form that
        posted every field it showed."""
        row = _row()
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock()) as by_name,
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(name="GPU box"))
        by_name.assert_not_called()

    async def test_renaming_onto_a_taken_name_is_refused(self):
        row = _row()
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=_row())),
            pytest.raises(AlreadyExistsError),
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(name="Taken"))

    async def test_the_listing_is_what_the_organization_may_name(self):
        rows = [_row(), _row(organization_id=None)]
        with patch(f"{_REPO}.list_visible", new=AsyncMock(return_value=rows)) as listing:
            assert await _service().list_visible(_ctx()) == rows
        assert listing.call_args.kwargs["organization_id"] == _ORG


class _RecordingSession:
    """An `AsyncSession` stand-in that keeps the statements it was given."""

    def __init__(self, *results: object) -> None:
        self._results = list(results)
        self.statements: list[object] = []
        self.added: list[ServiceConnection] = []
        self.deleted: list[ServiceConnection] = []

    async def execute(self, statement):
        self.statements.append(statement)
        return self._results.pop(0) if self._results else MagicMock()

    def add(self, instance: ServiceConnection) -> None:
        self.added.append(instance)

    async def delete(self, instance: ServiceConnection) -> None:
        self.deleted.append(instance)

    async def flush(self) -> None:
        pass

    async def refresh(self, instance: ServiceConnection) -> None:
        pass


def _sql(session: _RecordingSession) -> str:
    return str(session.statements[-1].compile(dialect=postgresql.dialect()))


def _scalar(value: object):
    return MagicMock(scalar_one_or_none=MagicMock(return_value=value))


class TestTheRepositoryScopesEveryLookup:
    """A repository's behaviour is the statement it builds, so these read it back.
    The predicate that matters is the owner: a service is a host documents are
    sent to, so a lookup without it would let one organization point its
    collections at another's server by guessing an id.
    """

    async def test_an_organization_sees_its_own_rows_and_the_deployments(self):
        session = _RecordingSession(_scalar(None))
        await service_connection_repo.get_visible(session, uuid.uuid4(), organization_id=_ORG)
        sql = _sql(session)
        assert "service_connections.organization_id = " in sql
        assert "service_connections.organization_id IS NULL" in sql

    async def test_a_caller_with_no_organization_sees_the_deployments_rows_alone(self):
        """An app-scoped collection: the deployment's Ollama, nobody else's."""
        session = _RecordingSession(_scalar(None))
        await service_connection_repo.get_visible(session, uuid.uuid4(), organization_id=None)
        sql = _sql(session)
        assert "service_connections.organization_id IS NULL" in sql
        assert "service_connections.organization_id = " not in sql

    async def test_a_deletion_locks_the_scoped_row_against_its_references(self) -> None:
        session = _RecordingSession(_scalar(None))
        await service_connection_repo.get_visible(
            session, uuid.uuid4(), organization_id=_ORG, for_update=True
        )
        sql = _sql(session)
        assert "FOR UPDATE" in sql
        assert "NO KEY" not in sql

    async def test_an_edit_or_a_settings_patch_locks_the_row_without_holding_off_its_references(
        self,
    ) -> None:
        session = _RecordingSession(_scalar(None))
        await service_connection_repo.get_visible(
            session, uuid.uuid4(), organization_id=_ORG, for_no_key_update=True
        )
        assert "FOR NO KEY UPDATE" in _sql(session)

    async def test_an_account_deletion_locks_what_it_owns_and_created_in_one_sorted_lock(
        self,
    ) -> None:
        """Deleting the account nulls `created_by_user_id` on each connection the
        person created, in any organization: those rows are locked with the
        personal organizations' own, in one order, before anything else."""
        session = _RecordingSession()
        await service_connection_repo.hold_owned_or_created(session, [_ORG], user_id=uuid.uuid4())

        sql = _sql(session)
        assert "service_connections.organization_id IN" in sql
        assert " OR service_connections.created_by_user_id = " in sql
        assert sql.endswith("ORDER BY service_connections.id FOR NO KEY UPDATE")

    async def test_the_connections_created_since_are_locked_without_waiting(self) -> None:
        session = _RecordingSession()
        await service_connection_repo.lock_created_nowait(session, user_id=uuid.uuid4())

        sql = _sql(session)
        assert "WHERE service_connections.created_by_user_id = " in sql
        assert sql.endswith("ORDER BY service_connections.id FOR NO KEY UPDATE NOWAIT")

    async def test_the_listing_orders_by_kind_then_the_organizations_own_first(self):
        session = _RecordingSession(MagicMock(scalars=MagicMock(return_value=MagicMock(all=list))))
        await service_connection_repo.list_visible(session, organization_id=_ORG)
        assert "ORDER BY service_connections.kind" in _sql(session)

    async def test_a_name_is_looked_up_within_one_owner_and_one_kind(self):
        session = _RecordingSession(_scalar(None), _scalar(None))
        await service_connection_repo.get_by_name(
            session, organization_id=_ORG, kind="embedding", name="GPU box"
        )
        assert "service_connections.organization_id = " in _sql(session)
        await service_connection_repo.get_by_name(
            session, organization_id=None, kind="ocr", name="Scanner"
        )
        assert "service_connections.organization_id IS NULL" in _sql(session)

    async def test_create_update_and_delete_touch_the_session_as_repositories_do(self):
        session = _RecordingSession()
        row = await service_connection_repo.create(
            session,
            organization_id=_ORG,
            kind="embedding",
            provider="ollama",
            name="GPU box",
            base_url="http://ollama:11434/v1",
            created_by_user_id=None,
            secret_id=None,
            requires_key=False,
        )
        assert session.added == [row]
        assert row.is_active is None or row.is_active is True
        await service_connection_repo.update(session, row=row, update_data={"name": "Bigger box"})
        assert row.name == "Bigger box"
        await service_connection_repo.delete(session, row=row)
        assert session.deleted == [row]


_IDENTIFY = "app.services.service_connection.identify_connection"


def _identity(row: MagicMock, *, base_url: str, generation: uuid.UUID | None = None):
    from app.services.embedding_resolution import EmbeddingKeySource, TargetIdentity

    keyed = generation is not None
    return TargetIdentity(
        provider=row.provider,
        connection_id=row.id,
        base_url=base_url,
        secret_id=_SECRET_ID if keyed else None,
        key_generation=generation,
        key_organization_id=_ORG if keyed else None,
        key_source=EmbeddingKeySource.CONNECTION if keyed else EmbeddingKeySource.KEYLESS,
    )


def _attached(*ids: uuid.UUID) -> list[MagicMock]:
    return [MagicMock(id=kb_id, embedding_model="m", embedding_dim=4) for kb_id in ids]


def _proof(ctx: Principal, identity, bases) -> str:
    from app.services.embedding_probe_token import ProbeBinding, ProbePurpose, mint_probe_token

    return mint_probe_token(
        ctx,
        ProbeBinding.of(
            ProbePurpose.CONNECTION_CHANGE, identity, model=None, dim=None, knowledge_bases=bases
        ),
    )[0]


class TestMovingAnEmbeddingConnection:
    """Where a connection answers is where every collection naming it sends its text."""

    _NEW = "http://other:11434/v1"

    def _patches(self, row, bases):
        return (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(_AUDIT, new=AsyncMock()),
            patch(_ATTACHED, new=AsyncMock(return_value=bases)),
        )

    @pytest.mark.security
    @pytest.mark.parametrize(
        "change", [{"base_url": "http://other:11434/v1"}, {"secret_id": _SECRET_ID}]
    )
    async def test_moving_without_a_test_or_override_is_refused_on_probe_token(self, change):
        row = _row(provider="openai_compatible")
        get, update, audit, attached = self._patches(row, [])
        with (
            get,
            update as written,
            audit,
            attached,
            patch(_KEY, new=AsyncMock(return_value=_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            pytest.raises(BadRequestError) as refused,
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(**change))
        assert refused.value.details["fields"][0]["field"] == "probe_token"
        written.assert_not_awaited()

    async def test_a_passing_test_saves_the_move(self):
        row = _row()
        ctx = _ctx()
        bases = _attached(uuid.uuid4())
        token = _proof(ctx, _identity(row, base_url=self._NEW), bases)
        get, update, audit, attached = self._patches(row, bases)
        with get, update as written, audit as recorded, attached, patch(_IDENTIFY) as identify:
            identify.return_value = _identity(row, base_url=self._NEW)
            await _service().update(
                ctx, row.id, ServiceConnectionUpdate(base_url=self._NEW, probe_token=token)
            )
        assert written.call_args.kwargs["update_data"] == {"base_url": self._NEW}
        assert recorded.call_args.kwargs["action"] == "service_connection.updated"
        assert recorded.call_args.kwargs["details"] == {"fields": ["base_url"], "verified": True}

    async def test_a_move_waits_for_a_collection_being_attached_before_counting_them(self):
        """The proof is bound to every collection using the connection, and one being
        attached holds the row `FOR KEY SHARE`: the move takes the row `FOR UPDATE`
        before it lists them, once it knows it moves."""
        row = _row()
        ctx = _ctx()
        token = _proof(ctx, _identity(row, base_url=self._NEW), [])
        get, update, audit, attached = self._patches(row, [])
        with get as found, update, audit, attached, patch(_IDENTIFY) as identify:
            identify.return_value = _identity(row, base_url=self._NEW)
            await _service().update(
                ctx, row.id, ServiceConnectionUpdate(base_url=self._NEW, probe_token=token)
            )

        assert [
            (c.kwargs["for_update"], c.kwargs["for_no_key_update"]) for c in found.await_args_list
        ] == [
            (False, True),
            (True, False),
        ]

    @pytest.mark.security
    async def test_a_base_attached_after_the_test_voids_the_connection_token(self):
        row = _row()
        ctx = _ctx()
        token = _proof(ctx, _identity(row, base_url=self._NEW), _attached(uuid.uuid4()))
        get, update, audit, attached = self._patches(row, _attached(uuid.uuid4(), uuid.uuid4()))
        with (
            get,
            update as written,
            audit,
            attached,
            patch(_IDENTIFY, new=AsyncMock(return_value=_identity(row, base_url=self._NEW))),
            pytest.raises(BadRequestError) as refused,
        ):
            await _service().update(
                ctx, row.id, ServiceConnectionUpdate(base_url=self._NEW, probe_token=token)
            )
        assert refused.value.details["fields"][0]["field"] == "probe_token"
        written.assert_not_awaited()

    @pytest.mark.security
    async def test_a_key_rotated_after_the_test_voids_the_token(self):
        row = _row(provider="openai_compatible", secret_id=_SECRET_ID, requires_key=True)
        ctx = _ctx()
        tested = _identity(row, base_url=self._NEW, generation=uuid.uuid4())
        token = _proof(ctx, tested, [])
        get, update, audit, attached = self._patches(row, [])
        with (
            get,
            update,
            audit,
            attached,
            patch(_KEY, new=AsyncMock(return_value=_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(
                _IDENTIFY,
                new=AsyncMock(
                    return_value=_identity(row, base_url=self._NEW, generation=uuid.uuid4())
                ),
            ),
            pytest.raises(BadRequestError, match="changed since"),
        ):
            await _service().update(
                ctx, row.id, ServiceConnectionUpdate(base_url=self._NEW, probe_token=token)
            )

    @pytest.mark.security
    async def test_another_members_token_is_refused(self):
        row = _row()
        token = _proof(_ctx(), _identity(row, base_url=self._NEW), [])
        get, update, audit, attached = self._patches(row, [])
        with get, update, audit, attached, pytest.raises(BadRequestError, match="someone else"):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(base_url=self._NEW, probe_token=token)
            )

    async def test_an_ollama_url_edit_now_needs_a_test(self):
        row = _row(provider="ollama")
        get, update, audit, attached = self._patches(row, [])
        with get, update, audit, attached, pytest.raises(BadRequestError, match="Test these"):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(base_url=self._NEW))

    async def test_an_ocr_connection_url_edit_needs_no_test(self):
        row = _row(kind="ocr", provider="liteparse")
        get, update, audit, attached = self._patches(row, [])
        with get, update as written, audit, attached as listed:
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(base_url=self._NEW))
        written.assert_awaited_once()
        listed.assert_not_awaited()

    async def test_a_rename_or_pause_needs_no_test(self):
        row = _row()
        get, update, audit, attached = self._patches(row, [])
        with (
            get,
            update as written,
            audit,
            attached,
            patch(_REPO + ".get_by_name", new=AsyncMock(return_value=None)),
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(name="Renamed", is_active=False)
            )
        written.assert_awaited_once()

    @pytest.mark.security
    async def test_an_unverified_connection_edit_is_audited_with_the_old_address(self):
        row = _row(base_url="http://old.internal:11434/v1")
        kb_id = uuid.uuid4()
        get, update, audit, attached = self._patches(row, _attached(kb_id))
        with get, update as written, audit as recorded, attached:
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(base_url=self._NEW, unverified=True)
            )
        written.assert_awaited_once()
        assert recorded.call_args.kwargs["action"] == "service_connection.updated_unverified"
        assert recorded.call_args.kwargs["details"] == {
            "previous": {"base_url": "http://old.internal:11434/v1", "secret_id": None},
            "new": {"base_url": self._NEW, "secret_id": None},
            "knowledge_bases": [str(kb_id)],
            "fields": ["base_url"],
        }

    @pytest.mark.security
    async def test_an_unverified_edit_still_needs_the_new_key_to_be_viewable(self):
        row = _row(provider="openai_compatible")
        get, update, audit, attached = self._patches(row, [])
        with (
            get,
            update as written,
            audit,
            attached,
            patch(_KEY, new=AsyncMock(return_value=_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=False)),
            pytest.raises(BadRequestError, match="not in this organization's vault"),
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(secret_id=_SECRET_ID, unverified=True)
            )
        written.assert_not_awaited()


_DOCLING_URL = "http://docling.internal:5001"
_UNSEAL = "app.services.service_connection.unseal_secret"
_PROBE = "app.services.service_connection.docling.probe"


def _docling_create(**overrides: object) -> ServiceConnectionCreate:
    return _embedding(
        **{
            "kind": "document_parser",
            "provider": "docling",
            "base_url": _DOCLING_URL,
            "secret_id": None,
            **overrides,
        }
    )


def _docling_secret(**overrides: object) -> MagicMock:
    return MagicMock(
        **{
            "purpose": "docling",
            "kind": "api_key",
            "key_version": 1,
            "endpoints": [_DOCLING_URL],
            **overrides,
        }
    )


def _api_key(value: str = "docling-key") -> object:
    from app.core.secret_kinds import ApiKeySecret

    return ApiKeySecret(api_key=value)


class TestDoclingConnections:
    async def test_create_document_parser_with_docling_key(self):
        keyed = _row(
            kind="document_parser", provider="docling", secret_id=_SECRET_ID, requires_key=True
        )
        with (
            patch(_KEY, new=AsyncMock(return_value=_docling_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=keyed)) as create,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().create(_ctx(), _docling_create(secret_id=_SECRET_ID))
        assert create.call_args.kwargs["requires_key"] is True
        assert create.call_args.kwargs["kind"] == "document_parser"

    @pytest.mark.security
    async def test_docling_key_with_wrong_purpose_refused(self):
        with (
            patch(_KEY, new=AsyncMock(return_value=_secret(purpose="openai_compatible"))),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _docling_create(secret_id=_SECRET_ID))
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        assert "docling" in refusal.value.message
        create.assert_not_called()

    @pytest.mark.security
    async def test_deployment_docling_connection_keyless(self):
        with (
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(
                _ctx(app_admin=True), _docling_create(secret_id=_SECRET_ID, deployment_wide=True)
            )
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        create.assert_not_called()

    async def test_document_parser_rejects_other_provider(self):
        with pytest.raises(BadRequestError) as refusal:
            await _service().create(_ctx(), _docling_create(provider="liteparse"))
        assert refusal.value.details["fields"][0]["field"] == "provider"

    async def test_liteparse_takes_no_key(self):
        with pytest.raises(BadRequestError) as refusal:
            await _service().create(
                _ctx(),
                _embedding(
                    kind="ocr",
                    provider="liteparse",
                    base_url="http://ocr:8000",
                    secret_id=_SECRET_ID,
                ),
            )
        assert "takes no key" in refusal.value.message

    async def test_openai_compatible_key_rules_unchanged(self):
        with (
            patch(_KEY, new=AsyncMock(return_value=_secret(purpose="docling"))),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _custom())
        assert refusal.value.details["purpose"] == "docling"
        assert "openai_compatible" in refusal.value.message

    def test_embedding_probe_still_uses_openai_purpose(self):
        from app.services.service_connection import KEY_PURPOSES

        assert KEY_PURPOSES["openai_compatible"] == "openai_compatible"
        assert KEY_PURPOSES["docling"] == "docling"


def _test_body(**overrides: object):
    from app.schemas.service_connection import ServiceConnectionTest

    return ServiceConnectionTest(
        **{"kind": "document_parser", "provider": "docling", "base_url": _DOCLING_URL, **overrides}
    )


def _probe_ok() -> AsyncMock:
    from app.services.rag.docling import DoclingProbe

    return AsyncMock(return_value=DoclingProbe(outcome="ok", version="1.39.0"))


class TestTestingADoclingConnection:
    async def test_connection_test_keyless(self):
        with patch(_PROBE, new=_probe_ok()) as probe:
            result = await _service().test(_ctx(), _test_body())
        assert (result.outcome, result.version) == ("ok", "1.39.0")
        target = probe.call_args.args[0]
        assert target.api_key is None
        assert target.connection_id is None
        assert target.base_url == _DOCLING_URL

    async def test_the_trailing_slash_is_dropped_from_the_address(self):
        with patch(_PROBE, new=_probe_ok()) as probe:
            await _service().test(_ctx(), _test_body(base_url=f"{_DOCLING_URL}/"))
        assert probe.call_args.args[0].base_url == _DOCLING_URL

    @pytest.mark.security
    async def test_connection_test_with_secret_id(self):
        with (
            patch(_KEY, new=AsyncMock(return_value=_docling_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(_UNSEAL, return_value=_api_key("typed-key")),
            patch(_PROBE, new=_probe_ok()) as probe,
        ):
            await _service().test(_ctx(), _test_body(secret_id=_SECRET_ID))
        assert probe.call_args.args[0].api_key == "typed-key"

    @pytest.mark.security
    async def test_connection_test_with_secret_id_of_another_purpose_is_refused(self):
        with (
            patch(_KEY, new=AsyncMock(return_value=_docling_secret(purpose="openai"))),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().test(_ctx(), _test_body(secret_id=_SECRET_ID))
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        probe.assert_not_called()

    async def test_connection_test_with_stored_key(self):
        stored = _row(
            kind="document_parser",
            provider="docling",
            base_url=_DOCLING_URL,
            secret_id=_SECRET_ID,
            requires_key=True,
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_KEY, new=AsyncMock(return_value=_docling_secret())),
            patch(_UNSEAL, return_value=_api_key("stored-key")),
            patch(_ACCESS, new=AsyncMock(return_value=False)) as access,
            patch(_PROBE, new=_probe_ok()) as probe,
        ):
            await _service().test(_ctx(), _test_body(service_id=stored.id))
        access.assert_not_called()
        target = probe.call_args.args[0]
        assert (target.api_key, target.connection_id) == ("stored-key", stored.id)

    @pytest.mark.security
    async def test_a_key_no_longer_stored_for_the_saved_address_is_not_sent_there(self):
        stored = _row(
            kind="document_parser",
            provider="docling",
            base_url=_DOCLING_URL,
            secret_id=_SECRET_ID,
            requires_key=True,
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_KEY, new=AsyncMock(return_value=_docling_secret(endpoints=[]))),
            patch(_UNSEAL, return_value=_api_key("stored-key")) as unseal,
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().test(_ctx(), _test_body(service_id=stored.id))
        assert refusal.value.details["fields"][0]["field"] == "base_url"
        unseal.assert_not_called()
        probe.assert_not_called()

    async def test_a_stored_row_without_a_key_tests_keyless(self):
        stored = _row(kind="document_parser", provider="docling", base_url=_DOCLING_URL)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_PROBE, new=_probe_ok()) as probe,
        ):
            await _service().test(_ctx(), _test_body(service_id=stored.id))
        assert probe.call_args.args[0].api_key is None

    @pytest.mark.security
    async def test_a_stored_key_at_a_new_address_needs_the_right_to_view_it(self):
        stored = _row(
            kind="document_parser",
            provider="docling",
            base_url=_DOCLING_URL,
            secret_id=_SECRET_ID,
            requires_key=True,
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_KEY, new=AsyncMock(return_value=_docling_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=False)),
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().test(
                _ctx(), _test_body(service_id=stored.id, base_url="http://attacker.example:5001")
            )
        assert refusal.value.details == {"secret_id": str(_SECRET_ID)}
        probe.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("kind", "provider"), [("embedding", "openai_compatible"), ("ocr", "liteparse")]
    )
    async def test_connection_test_refuses_non_docling_row(self, kind, provider):
        stored = _row(kind=kind, provider=provider, secret_id=_SECRET_ID, requires_key=True)
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_UNSEAL, return_value=_api_key()) as unseal,
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().test(_ctx(), _test_body(service_id=stored.id))
        assert refusal.value.details["fields"][0]["field"] == "service_id"
        unseal.assert_not_called()
        probe.assert_not_called()

    async def test_connection_test_refuses_a_deployment_row_to_an_operator(self):
        stored = _row(
            kind="document_parser", provider="docling", organization_id=None, base_url=_DOCLING_URL
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(AuthorizationError),
        ):
            await _service().test(_ctx(), _test_body(service_id=stored.id))
        probe.assert_not_called()

    async def test_connection_test_refuses_the_embedding_kind(self):
        with pytest.raises(BadRequestError) as refusal:
            await _service().test(_ctx(), _test_body(kind="embedding", provider="ollama"))
        assert refusal.value.details["fields"][0]["field"] == "kind"

    async def test_connection_test_refuses_another_provider(self):
        with pytest.raises(BadRequestError) as refusal:
            await _service().test(_ctx(), _test_body(provider="liteparse"))
        assert refusal.value.details["fields"][0]["field"] == "provider"

    async def test_a_stored_key_that_left_the_vault_is_refused_on_the_connection(self):
        stored = _row(
            kind="document_parser",
            provider="docling",
            base_url=_DOCLING_URL,
            secret_id=_SECRET_ID,
            requires_key=True,
        )
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
            patch(_KEY, new=AsyncMock(return_value=None)),
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().test(_ctx(), _test_body(service_id=stored.id))
        assert refusal.value.details["fields"][0]["field"] == "service_id"
        probe.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize("secret", ["unseal-fails", "not-an-api-key"])
    async def test_a_key_that_cannot_be_read_is_refused_without_its_reason(self, secret):
        from app.core.secret_kinds import AwsCredentialsSecret

        unseal = (
            patch(_UNSEAL, side_effect=RuntimeError("tag mismatch for sealed bytes abc"))
            if secret == "unseal-fails"
            else patch(
                _UNSEAL,
                return_value=AwsCredentialsSecret(
                    aws_access_key_id="a",
                    aws_secret_access_key="bbbbbbbbbb",
                    region_name="eu-west-1",
                ),
            )
        )
        with (
            patch(_KEY, new=AsyncMock(return_value=_docling_secret())),
            patch(_ACCESS, new=AsyncMock(return_value=True)),
            unseal,
            patch(_PROBE, new=_probe_ok()) as probe,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().test(_ctx(), _test_body(secret_id=_SECRET_ID))
        assert refusal.value.details["fields"][0]["field"] == "secret_id"
        assert "tag mismatch" not in str(refusal.value.details) + refusal.value.message
        probe.assert_not_called()


async def test_deleted_stored_docling_key_cannot_silently_test_as_keyless() -> None:
    stored = _row(
        kind="document_parser",
        provider="docling",
        base_url=_DOCLING_URL,
        secret_id=None,
        requires_key=True,
    )
    with (
        patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=stored)),
        patch(_PROBE, new=_probe_ok()) as probe,
        pytest.raises(BadRequestError) as refused,
    ):
        await _service().test(_ctx(), _test_body(service_id=stored.id))
    assert refused.value.details["fields"][0]["field"] == "service_id"
    probe.assert_not_awaited()


@pytest.mark.security
async def test_repairing_a_legacy_invalid_port_keeps_a_safe_audit() -> None:
    row = _row(base_url="http://user:password@gateway:invalid/v1?token=secret")
    with (
        patch(f"{_REPO}.get_visible", AsyncMock(return_value=row)),
        patch(f"{_REPO}.update", AsyncMock(return_value=row)) as updated,
        patch(_ATTACHED, AsyncMock(return_value=[])),
        patch(_AUDIT, AsyncMock()) as audit,
    ):
        await _service().update(
            _ctx(),
            row.id,
            ServiceConnectionUpdate(base_url="http://gateway:8080/v1", unverified=True),
        )
    updated.assert_awaited_once()
    assert audit.await_args is not None
    details = audit.await_args.kwargs["details"]
    assert details["previous"]["base_url"] == "http://gateway/v1"
    assert details["new"]["base_url"] == "http://gateway:8080/v1"
    assert "password" not in str(details)
    assert "token=secret" not in str(details)


class TestTheOtherDocumentParsers:
    """A vision model and a Markdown server are document parsers too (#3986)."""

    async def test_a_vision_connection_is_saved_with_its_model(self):
        saved = _row(kind="document_parser", provider="openai_vision", model="dots.ocr")
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=saved)) as create,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().create(
                _ctx(), _docling_create(provider="openai_vision", model="dots.ocr")
            )

        assert create.call_args.kwargs["model"] == "dots.ocr"

    @pytest.mark.parametrize(
        ("provider", "model"),
        [("openai_vision", None), ("docling", "dots.ocr"), ("markdown_http", "dots.ocr")],
    )
    async def test_only_a_vision_connection_names_a_model(self, provider, model):
        with (
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _docling_create(provider=provider, model=model))

        assert refusal.value.details["fields"][0]["field"] == "model"
        create.assert_not_called()

    async def test_a_vision_connection_cannot_lose_its_model_on_update(self):
        row = _row(kind="document_parser", provider="openai_vision", model="dots.ocr")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(model=None))

        assert refusal.value.details["fields"][0]["field"] == "model"
        update.assert_not_called()

    def test_each_parser_keeps_its_own_key_purpose(self):
        from app.services.service_connection import KEY_PURPOSES

        assert KEY_PURPOSES["openai_vision"] == "openai_compatible"
        assert KEY_PURPOSES["markdown_http"] == "document_parser"

    async def test_a_vision_test_asks_for_the_model(self):
        from app.services.rag.vision import VisionProbe

        probed = AsyncMock(return_value=VisionProbe(outcome="model_missing"))
        with patch("app.services.service_connection.vision.probe", new=probed):
            result = await _service().test(
                _ctx(), _test_body(provider="openai_vision", model="dots.ocr")
            )

        assert result.outcome == "model_missing"
        endpoint = probed.call_args.args[0]
        assert (endpoint.base_url, endpoint.model, endpoint.api_key) == (
            _DOCLING_URL,
            "dots.ocr",
            None,
        )

    async def test_a_markdown_test_asks_for_health(self):
        from app.services.rag.markdown_http import MarkdownProbe

        probed = AsyncMock(return_value=MarkdownProbe(outcome="ok", version="2.1"))
        with patch("app.services.service_connection.markdown_http.probe", new=probed):
            result = await _service().test(_ctx(), _test_body(provider="markdown_http"))

        assert (result.outcome, result.version) == ("ok", "2.1")
        assert probed.call_args.args[0].model is None


def _speech_create(**overrides: object) -> ServiceConnectionCreate:
    return ServiceConnectionCreate(
        **{
            "name": "Whisper",
            "kind": "speech",
            "provider": "openai_compatible",
            "base_url": "http://whisper:8000/v1",
            **overrides,
        }
    )


class TestATranscriptionServer:
    """A `speech` connection: a self-hosted server behind OpenAI's transcription route."""

    async def test_it_is_registered_keyless_with_the_response_format_it_is_asked_for(self):
        saved = _row(kind="speech", provider="openai_compatible", response_format="verbose_json")
        with (
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.create", new=AsyncMock(return_value=saved)) as create,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().create(_ctx(), _speech_create(response_format="verbose_json"))

        assert create.call_args.kwargs["kind"] == "speech"
        assert create.call_args.kwargs["response_format"] == "verbose_json"
        assert create.call_args.kwargs["secret_id"] is None
        assert create.call_args.kwargs["requires_key"] is False

    async def test_its_key_is_an_openai_compatible_one(self):
        """The same purpose as an OpenAI-compatible embedding endpoint's or a vision
        model's: one gateway key can serve all three."""
        from app.services.service_connection import KEY_PURPOSES

        assert KEY_PURPOSES["openai_compatible"] == "openai_compatible"

    @pytest.mark.parametrize("provider", ["openai", "ollama", "liteparse"])
    async def test_a_vendor_or_another_kinds_provider_is_refused(self, provider):
        """A vendor with its own address is chosen in the speech-to-text settings."""
        with (
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _speech_create(provider=provider))

        assert refusal.value.details["fields"][0]["field"] == "provider"
        create.assert_not_called()

    async def test_another_kind_is_never_asked_for_a_response_format(self):
        with (
            patch(f"{_REPO}.create", new=AsyncMock()) as create,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().create(_ctx(), _embedding(response_format="json"))

        assert refusal.value.details["fields"][0]["field"] == "response_format"
        create.assert_not_called()

    def test_a_response_format_outside_the_two_is_refused_by_the_schema(self):
        with pytest.raises(ValidationError):
            _speech_create(response_format="srt")

    async def test_its_response_format_can_be_changed_or_cleared(self):
        row = _row(kind="speech", provider="openai_compatible", response_format="verbose_json")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)) as update,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(response_format=None))

        assert update.call_args.kwargs["update_data"] == {"response_format": None}

    async def test_another_kinds_row_cannot_be_given_one_on_update(self):
        row = _row()
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock()) as update,
            pytest.raises(BadRequestError) as refusal,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(response_format="verbose_json")
            )

        assert refusal.value.details["fields"][0]["field"] == "response_format"
        update.assert_not_called()

    async def test_it_cannot_be_tested_as_a_document_parser(self):
        from app.schemas.service_connection import ServiceConnectionTest

        with pytest.raises(BadRequestError) as refusal:
            await _service().test(
                _ctx(),
                ServiceConnectionTest(
                    kind="speech", provider="openai_compatible", base_url="http://whisper:8000/v1"
                ),
            )

        assert refusal.value.details["fields"][0]["field"] == "kind"

    @pytest.mark.security
    def test_a_metadata_address_is_refused_as_for_every_connection(self):
        """The worker POSTs recordings to whatever is stored: the SSRF rule every
        connection address takes (`ServiceAddress`) applies to a server too."""
        with pytest.raises(ValidationError):
            _speech_create(base_url="http://169.254.169.254/latest")
        with pytest.raises(ValidationError):
            _speech_create(base_url="http://whisper:8000/v1?api_key=x")

    @pytest.mark.security
    async def test_moving_it_unnames_it_from_every_organization_that_chose_it(self):
        """`connections:manage` is not `org:settings`: an operator who may edit the
        connection must not redirect every dictation and voice note by moving it."""
        row = _row(kind="speech", provider="openai_compatible", base_url="http://whisper:8000/v1")
        chose = [uuid.uuid4(), uuid.uuid4()]
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(
                "app.services.service_connection.organization_repo.forget_speech_server",
                new=AsyncMock(return_value=chose),
            ) as forget,
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            await _service().update(
                _ctx(), row.id, ServiceConnectionUpdate(base_url="http://elsewhere:8000/v1")
            )

        assert forget.await_args.args[1] == row.id
        unnamed = [
            call.kwargs
            for call in audit.await_args_list
            if call.kwargs["action"] == "organization.speech_server_unnamed"
        ]
        assert [entry["organization_id"] for entry in unnamed] == chose
        assert all(entry["target_id"] == str(row.id) for entry in unnamed)

    async def test_renaming_it_leaves_it_named(self):
        row = _row(kind="speech", provider="openai_compatible")
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.get_by_name", new=AsyncMock(return_value=None)),
            patch(f"{_REPO}.update", new=AsyncMock(return_value=row)),
            patch(
                "app.services.service_connection.organization_repo.forget_speech_server",
                new=AsyncMock(),
            ) as forget,
            patch(_AUDIT, new=AsyncMock()),
        ):
            await _service().update(_ctx(), row.id, ServiceConnectionUpdate(name="Whisper 2"))

        forget.assert_not_awaited()

    async def _delete(self, row: MagicMock, chose: list[uuid.UUID]) -> tuple[AsyncMock, AsyncMock]:
        """Delete `row` as a caller who may; `(forget, audit)` as they were called."""
        with (
            patch(f"{_REPO}.get_visible", new=AsyncMock(return_value=row)) as found,
            patch(f"{_REPO}.delete", new=AsyncMock()) as delete,
            patch(
                "app.services.service_connection.organization_repo.forget_speech_server",
                new=AsyncMock(return_value=chose),
            ) as forget,
            patch(_AUDIT, new=AsyncMock()) as audit,
        ):
            await _service().delete(_ctx(), row.id)

        delete.assert_awaited_once()
        # Locked first, in the order a move takes its locks.
        assert found.await_args.kwargs["for_update"] is True
        return forget, audit

    @staticmethod
    def _unnamed(audit: AsyncMock) -> list[dict[str, object]]:
        return [
            call.kwargs
            for call in audit.await_args_list
            if call.kwargs["action"] == "organization.speech_server_unnamed"
        ]

    async def test_deleting_it_unnames_it_on_each_organizations_record(self):
        """The foreign key would clear the choice too, and say nothing: each
        organization that chose the server is told, as when it is moved."""
        row = _row(kind="speech", provider="openai_compatible")
        chose = [uuid.uuid4(), uuid.uuid4()]

        forget, audit = await self._delete(row, chose)

        assert forget.await_args.args[1] == row.id
        unnamed = self._unnamed(audit)
        assert [entry["organization_id"] for entry in unnamed] == chose
        assert all(
            (entry["target_id"], entry["details"]) == (str(row.id), {"reason": "deleted"})
            for entry in unnamed
        )

    async def test_deleting_another_kind_unnames_nothing(self):
        forget, audit = await self._delete(_row(kind="embedding", provider="ollama"), [])

        forget.assert_not_awaited()
        assert self._unnamed(audit) == []
