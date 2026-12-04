"""Tests for the `vault-rotate` sweep.

The command is the missing half of #8: `rewrap` existed with no production
caller, so the staged rotation the docs described had no implementation. What
matters here: a row's envelopes move together with their version column or not
at all, a failure names its row and does not stop the sweep, and a dry run
performs the full unwrap-and-rewrap without writing - so it proves every
stored envelope opens under today's keys before anything moves.
"""

import json
import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner

from app.commands import vault_rotate as sweep
from app.commands.vault_rotate import SEALED_TABLES, Report, _rotate_table, _run, vault_rotate
from app.core.config import settings
from app.core.vault import VaultScope, seal, unseal
from app.db.models.browser_sign_in import BrowserSignIn
from app.db.models.channel_bot import ChannelBot
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.user import User
from app.db.models.workflow_exposure import WorkflowExposure

pytestmark = pytest.mark.anyio

KEY_A = "vault-master-key-a-" + "a" * 32
KEY_B = "vault-master-key-b-" + "b" * 32


def _spec(label: str) -> sweep.SealedTable:
    return next(spec for spec in SEALED_TABLES if spec.label == label)


def _db_returning(*row_lists):
    db = MagicMock()
    results = []
    for rows in row_lists:
        result = MagicMock()
        result.scalars.return_value.all.return_value = rows
        results.append(result)
    db.execute = AsyncMock(side_effect=results)
    return db


def _bot(org_id: uuid.UUID, **overrides) -> ChannelBot:
    defaults: dict = {
        "id": uuid.uuid4(),
        "organization_id": org_id,
        "platform": "telegram",
        "name": "bot",
        "token_encrypted": None,
        "webhook_secret_encrypted": None,
        "slack_signing_secret_encrypted": None,
        "slack_app_token_encrypted": None,
        "whatsapp_verify_token_encrypted": None,
        "secret_key_version": 1,
    }
    return ChannelBot(**{**defaults, **overrides})


class TestRotateTable:
    async def test_a_rows_envelopes_move_together_with_its_version_column(self, monkeypatch):
        """Two sealed columns and the version column, written as one unit - the
        row property #552 exists to protect, held across a real key change."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        org_id = uuid.uuid4()
        scope = VaultScope.organization(org_id)
        bot = _bot(
            org_id,
            token_encrypted=seal("bot-token", scope=scope).ciphertext,
            webhook_secret_encrypted=seal("hook-secret", scope=scope).ciphertext,
            whatsapp_verify_token_encrypted=seal("verify-token", scope=scope).ciphertext,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([bot]), _spec("channel_bots"), target=2, dry_run=False, report=report
        )

        assert report.rotated == 1 and not report.failures
        assert bot.secret_key_version == 2
        assert unseal(bot.token_encrypted, scope=scope, key_version=2) == "bot-token"
        assert unseal(bot.webhook_secret_encrypted, scope=scope, key_version=2) == "hook-secret"
        assert (
            unseal(bot.whatsapp_verify_token_encrypted, scope=scope, key_version=2)
            == "verify-token"
        )

    async def test_a_dry_run_unseals_every_envelope_and_writes_nothing(self, monkeypatch):
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        org_id = uuid.uuid4()
        sealed = seal("bot-token", scope=VaultScope.organization(org_id)).ciphertext
        bot = _bot(org_id, token_encrypted=sealed)

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([bot]), _spec("channel_bots"), target=2, dry_run=True, report=report
        )

        assert report.rotated == 1
        assert bot.secret_key_version == 1
        assert bot.token_encrypted == sealed

    async def test_a_dry_run_flags_a_damaged_payload_the_live_rewrap_would_miss(self):
        """`rewrap` authenticates only the wrapped data key, so a corrupted
        payload survives a live rotation unread and fails weeks later at
        `unseal`. The preflight's whole promise is to find that row first, so
        it opens payload and all."""
        org_id = uuid.uuid4()
        sealed = seal("bot-token", scope=VaultScope.organization(org_id)).ciphertext
        envelope = json.loads(sealed)
        envelope["p"] = envelope["p"][:-8] + "AAAAAAAA"
        bot = _bot(org_id, token_encrypted=json.dumps(envelope))

        report = Report()
        await _rotate_table(
            _db_returning([bot]), _spec("channel_bots"), target=1, dry_run=True, report=report
        )

        assert len(report.failures) == 1
        assert str(bot.id) in report.failures[0]

    async def test_a_dry_run_verifies_rows_already_at_the_current_version(self):
        """A row the live sweep rightly skips is still a row the preflight has
        to open - "already current" says nothing about whether it decrypts."""
        org_id = uuid.uuid4()
        foreign = seal("stolen", scope=VaultScope.organization(uuid.uuid4())).ciphertext
        healthy = seal("bot-token", scope=VaultScope.organization(org_id)).ciphertext
        bad = _bot(org_id, token_encrypted=foreign)
        good = _bot(org_id, token_encrypted=healthy)

        report = Report()
        await _rotate_table(
            _db_returning([bad, good]), _spec("channel_bots"), target=1, dry_run=True, report=report
        )

        assert report.current == 1
        assert len(report.failures) == 1
        assert str(bad.id) in report.failures[0]

    async def test_a_row_that_cannot_unwrap_is_reported_and_left_untouched(self, monkeypatch):
        """One unreadable row must not stop the sweep - stopping leaves an
        unknown remainder under the old key, where a report names the row."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        org_id = uuid.uuid4()
        foreign = seal("stolen", scope=VaultScope.organization(uuid.uuid4()), key_version=1)
        ours = seal("bot-token", scope=VaultScope.organization(org_id), key_version=1)
        bad = _bot(org_id, token_encrypted=foreign.ciphertext)
        good = _bot(org_id, token_encrypted=ours.ciphertext)

        report = Report()
        await _rotate_table(
            _db_returning([bad, good]),
            _spec("channel_bots"),
            target=2,
            dry_run=False,
            report=report,
        )

        assert report.rotated == 1
        assert len(report.failures) == 1
        assert str(bad.id) in report.failures[0]
        assert bad.secret_key_version == 1 and bad.token_encrypted == foreign.ciphertext
        assert good.secret_key_version == 2

    async def test_a_row_with_no_envelope_is_counted_and_skipped(self):
        report = Report()
        await _rotate_table(
            _db_returning([_bot(uuid.uuid4())]),
            _spec("channel_bots"),
            target=1,
            dry_run=False,
            report=report,
        )
        assert report.no_secret == 1 and report.rotated == 0

    async def test_a_credential_free_rows_stale_version_is_moved_to_the_current_one(self):
        """A row with no envelope still names a version, and the next seal into
        it lands there (`_seal_for`) - so a stale claim left behind by rotation
        would point at a key the operator has since dropped, and the connection
        could never be given credentials again."""
        conn = McpConnection(
            id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            organization_id=None,
            scope="user",
            name="github",
            url="https://example.com/mcp",
            auth_token=None,
            oauth_payload=None,
            oauth_pending_payload=None,
            secret_key_version=1,
        )

        report = Report()
        await _rotate_table(
            _db_returning([conn]), _spec("mcp_connections"), target=2, dry_run=False, report=report
        )

        assert report.retagged == 1 and report.no_secret == 0
        assert conn.secret_key_version == 2

    async def test_a_dry_run_leaves_a_stale_version_claim_in_place(self):
        bot = _bot(uuid.uuid4())
        report = Report()
        await _rotate_table(
            _db_returning([bot]), _spec("channel_bots"), target=2, dry_run=True, report=report
        )
        assert report.retagged == 1
        assert bot.secret_key_version == 1

    async def test_a_null_version_names_nothing_and_stays_null(self):
        """A polled trigger holds no secret and no version - the shape
        constraint ties the two - so there is no stale claim to move."""
        trigger = MagicMock(event_secret_encrypted=None, secret_key_version=None)
        report = Report()
        await _rotate_table(
            _db_returning([trigger]),
            _spec("agent_triggers"),
            target=2,
            dry_run=False,
            report=report,
        )
        assert report.no_secret == 1 and report.retagged == 0
        assert trigger.secret_key_version is None

    async def test_a_live_run_locks_the_rows_it_rewraps_and_a_dry_run_does_not(self):
        """An unlocked sweep on a live deployment can overwrite a concurrent
        credential write - an OAuth refresh between the read and the commit -
        with its stale copy, restoring an already-spent refresh token."""
        live_db = _db_returning([])
        await _rotate_table(
            live_db, _spec("channel_bots"), target=1, dry_run=False, report=Report()
        )
        assert live_db.execute.await_args.args[0]._for_update_arg is not None

        dry_db = _db_returning([])
        await _rotate_table(dry_db, _spec("channel_bots"), target=1, dry_run=True, report=Report())
        assert dry_db.execute.await_args.args[0]._for_update_arg is None

    async def test_an_already_current_row_is_left_alone(self):
        org_id = uuid.uuid4()
        sealed = seal("bot-token", scope=VaultScope.organization(org_id)).ciphertext
        bot = _bot(org_id, token_encrypted=sealed)

        report = Report()
        await _rotate_table(
            _db_returning([bot]), _spec("channel_bots"), target=1, dry_run=False, report=report
        )

        assert report.current == 1 and report.rotated == 0
        assert bot.token_encrypted == sealed

    async def test_a_personal_connection_is_rewrapped_under_its_member(self, monkeypatch):
        """A table whose scope is not the organization: a personal MCP
        connection belongs to its member, and rotating it under any org scope
        would write an envelope nobody can open."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        user_id = uuid.uuid4()
        scope = VaultScope.user(user_id)
        conn = McpConnection(
            id=uuid.uuid4(),
            user_id=user_id,
            organization_id=None,
            scope="user",
            name="github",
            url="https://example.com/mcp",
            auth_token=seal("ghp-token", scope=scope).ciphertext,
            oauth_payload=None,
            oauth_pending_payload=None,
            secret_key_version=1,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([conn]), _spec("mcp_connections"), target=2, dry_run=False, report=report
        )

        assert report.rotated == 1
        assert unseal(conn.auth_token, scope=scope, key_version=2) == "ghp-token"

    @pytest.mark.security
    async def test_authenticator_seed_is_rewrapped_for_its_own_account(self, monkeypatch):
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        user_id = uuid.uuid4()
        scope = VaultScope.user(user_id)
        user = User(
            id=user_id,
            email="member@example.com",
            totp_secret=seal("test-seed", scope=scope).ciphertext,
            totp_secret_key_version=1,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([user]), _spec("users (TOTP)"), target=2, dry_run=False, report=report
        )

        assert report.rotated == 1
        assert user.totp_secret_key_version == 2
        assert unseal(user.totp_secret, scope=scope, key_version=2) == "test-seed"

    @pytest.mark.security
    async def test_a_workflow_webhooks_signing_secret_moves_to_the_new_key(self, monkeypatch):
        """A webhook still verifies after a rotation: its secret is rewrapped
        under the organization, like every other org-owned envelope (#1792)."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        org_id = uuid.uuid4()
        scope = VaultScope.organization(org_id)
        exposure = WorkflowExposure(
            id=uuid.uuid4(),
            organization_id=org_id,
            secret_encrypted=seal("hmac-key", scope=scope, key_version=1).ciphertext,
            secret_key_version=1,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([exposure]),
            _spec("workflow_exposures"),
            target=2,
            dry_run=False,
            report=report,
        )

        assert report.rotated == 1 and exposure.secret_key_version == 2
        assert unseal(exposure.secret_encrypted, scope=scope, key_version=2) == "hmac-key"

    async def test_a_saved_browser_sign_in_is_rewrapped_under_its_member(self, monkeypatch):
        """A sign-in is the person's session, sealed under them (#2129)."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        user_id = uuid.uuid4()
        scope = VaultScope.user(user_id)
        sign_in = BrowserSignIn(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            user_id=user_id,
            site="linkedin.com",
            sealed_state=seal('{"site": "linkedin.com"}', scope=scope).ciphertext,
            secret_key_version=1,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([sign_in]),
            _spec("browser_sign_ins"),
            target=2,
            dry_run=False,
            report=report,
        )

        assert report.rotated == 1
        assert unseal(sign_in.sealed_state, scope=scope, key_version=2) == (
            '{"site": "linkedin.com"}'
        )

    async def test_the_deployments_push_key_is_rewrapped_under_the_deployment(self, monkeypatch):
        """The installation's own secret: the Web Push signing key (#2097), sealed
        under the deployment, and still the same key after the move - every
        browser subscription is bound to it."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        scope = VaultScope.deployment()
        row = DeploymentSettings(
            id=uuid.uuid4(),
            vapid_private_key=seal("raw-p256-scalar", scope=scope).ciphertext,
            vapid_public_key="BPub",
            vapid_key_version=1,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([row]),
            _spec("deployment_settings"),
            target=2,
            dry_run=False,
            report=report,
        )

        assert report.rotated == 1 and row.vapid_key_version == 2
        assert unseal(row.vapid_private_key or "", scope=scope, key_version=2) == "raw-p256-scalar"

    async def test_the_organizations_apns_key_moves_on_its_own_version(self, monkeypatch):
        """The APNs key (#2097) shares the row with the Web Push key but not its
        version: it is set by an administrator, at whichever master key is
        current then."""
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
        scope = VaultScope.deployment()
        row = DeploymentSettings(
            id=uuid.uuid4(),
            apns_private_key=seal("the organization's .p8", scope=scope).ciphertext,
            apns_key_version=1,
        )

        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        report = Report()
        await _rotate_table(
            _db_returning([row]),
            _spec("deployment_settings (apns)"),
            target=2,
            dry_run=False,
            report=report,
        )

        assert report.rotated == 1 and row.apns_key_version == 2
        assert (
            unseal(row.apns_private_key or "", scope=scope, key_version=2)
            == "the organization's .p8"
        )


class TestRun:
    @staticmethod
    def _db_context(db):
        @asynccontextmanager
        async def context():
            yield db

        return context

    async def test_it_walks_every_sealed_table_in_one_session(self, monkeypatch):
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
        org_id = uuid.uuid4()
        secret = OrganizationSecret(
            id=uuid.uuid4(),
            organization_id=org_id,
            name="openai",
            kind="api_key",
            purpose="custom",
            visibility="org",
            sealed_secret=seal(
                "sk-live-abcd", scope=VaultScope.organization(org_id), key_version=1
            ).ciphertext,
            hint="abcd",
            key_version=1,
        )
        db = _db_returning([secret], *[[] for _ in SEALED_TABLES[1:]], [], [])

        with patch.object(sweep, "get_db_context", self._db_context(db)):
            report = await _run(dry_run=False)

        assert db.execute.await_count == len(SEALED_TABLES) + 2
        assert report.rotated == 1 and secret.key_version == 2


class TestEntryPoint:
    def test_it_reports_and_exits_zero_when_every_row_moved(self):
        with patch.object(sweep.asyncio, "run", return_value=Report(rotated=3, current=1)):
            result = CliRunner().invoke(vault_rotate, [])
        assert result.exit_code == 0
        assert "3 rows re-wrapped" in result.output

    def test_a_dry_run_says_so(self):
        with patch.object(sweep.asyncio, "run", return_value=Report(rotated=2)):
            result = CliRunner().invoke(vault_rotate, ["--dry-run"])
        assert result.exit_code == 0
        assert "would be re-wrapped (dry run)" in result.output

    def test_it_exits_non_zero_when_a_row_could_not_move(self):
        """A provisioning script must not read a partial rotation as done and
        drop the old key while rows still need it."""
        report = Report(rotated=1, failures=["channel_bots 123: Failed to unwrap"])
        with patch.object(sweep.asyncio, "run", return_value=report):
            result = CliRunner().invoke(vault_rotate, [])
        assert result.exit_code == 1
        assert "keep the old key" in result.output


@pytest.mark.parametrize("dry_run", [False, True])
async def test_queued_channel_file_credentials_rotate_with_the_vault(monkeypatch, dry_run):
    from app.db.models.background_job import BackgroundJob
    from app.services.channels.base import IncomingAttachment, IncomingMessage
    from app.services.channels.ingress import normalize, restore

    org_id = uuid.uuid4()
    bot = _bot(org_id)
    bot.authorization_generation = uuid.uuid4()
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    url = "https://cdn.example.test/file?signature=credential"
    message = normalize(
        bot,
        IncomingMessage(
            platform="discord",
            bot_id=str(bot.id),
            platform_user_id="sender",
            platform_chat_id="thread",
            chat_type="group",
            text="Read file",
            discord_interaction=("application", "private-token"),
            attachments=[
                IncomingAttachment(
                    filename="a.pdf", mime_type="application/pdf", size=2, handle=url
                )
            ],
        ),
    )
    row = BackgroundJob(
        id=uuid.uuid4(),
        organization_id=org_id,
        kind="process-channel-message",
        pool="agent",
        max_attempts=1,
        payload=message.model_dump(mode="json"),
    )
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    report = Report()
    await sweep._rotate_channel_files(
        _db_returning([row]), target=2, dry_run=dry_run, report=report
    )
    assert report.rotated == 1 and not report.failures
    restored = sweep.ChannelMessage.model_validate(row.payload)
    assert restored.attachments[0].handle_key_version == (1 if dry_run else 2)
    assert restored.interaction_key_version == (1 if dry_run else 2)
    if not dry_run:
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
    assert restore(restored).attachments[0].handle == url
    assert restore(restored).discord_interaction == ("application", "private-token")


@pytest.mark.parametrize(
    "state", ["current", "legacy", "no_interaction", "foreign_owner", "corrupt", "malformed"]
)
async def test_channel_file_rotation_preserves_current_and_reports_invalid_rows(monkeypatch, state):
    from types import SimpleNamespace

    from app.worker.jobs import ChannelMessage, ChannelMessageFile

    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    org = uuid.uuid4()
    sealed = seal(
        "https://cdn.example.test/file?signature=credential", scope=VaultScope.organization(org)
    )
    payload = ChannelMessage(
        receipt_id=uuid.uuid4(),
        organization_id=org,
        bot_id=uuid.uuid4(),
        authorization_generation=uuid.uuid4(),
        platform="discord",
        platform_user_id="sender",
        platform_chat_id="thread",
        chat_type="group",
        text="Read file",
        interaction_handle=None
        if state == "no_interaction"
        else seal('["application","private-token"]', scope=VaultScope.organization(org)).ciphertext,
        interaction_key_version=1,
        attachments=[
            ChannelMessageFile(
                filename="a",
                mime_type="text/plain",
                size=2,
                handle="native-id"
                if state == "legacy"
                else "broken"
                if state == "corrupt"
                else sealed.ciphertext,
                handle_key_version=None if state == "legacy" else 1,
            )
        ],
    ).model_dump(mode="json")
    row = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4() if state == "foreign_owner" else org,
        payload={} if state == "malformed" else payload,
    )
    report = Report()
    await sweep._rotate_channel_files(
        _db_returning([row]), target=1, dry_run=state == "corrupt", report=report
    )
    assert bool(report.failures) is (state in {"foreign_owner", "corrupt", "malformed"})
    assert report.current == int(state in {"current", "legacy", "no_interaction"})
    assert "signature" not in str(report.failures)
    assert row.payload == ({} if state == "malformed" else payload)


@pytest.mark.security
async def test_source_credentials_rotate_with_the_organization_vault(monkeypatch):
    from app.db.models.event_source import EventSourceCredential

    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    organization_id = uuid.uuid4()
    scope = VaultScope.organization(organization_id)
    row = EventSourceCredential(
        id=uuid.uuid4(),
        organization_id=organization_id,
        sealed_secret=seal('{"secret":"source-key"}', scope=scope).ciphertext,
        secret_key_version=1,
    )
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    report = Report()
    await _rotate_table(
        _db_returning([row]),
        _spec("event_source_credentials"),
        target=2,
        dry_run=False,
        report=report,
    )
    assert report.rotated == 1 and not report.failures
    assert row.secret_key_version == 2
    assert unseal(row.sealed_secret, scope=scope, key_version=2) == '{"secret":"source-key"}'


@pytest.mark.security
async def test_project_mount_binding_survives_master_key_rotation_without_changing_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib

    from app.db.models.project_filesystem import ProjectFilesystemBinding
    from app.repositories import project_filesystem_bindings as bindings
    from app.services.project_filesystem_bindings import ProjectFilesystemBindingService

    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    organization_id = uuid.uuid4()
    scope = VaultScope.organization(organization_id)
    plaintext = "synthetic-immutable-binding-token"
    row = ProjectFilesystemBinding(
        id=uuid.uuid4(),
        organization_id=organization_id,
        connection_id=uuid.uuid4(),
        session_name="rotation-proof",
        ciphertext=seal(plaintext, scope=scope).ciphertext,
        secret_key_version=1,
        token_digest=hashlib.sha256(plaintext.encode()).hexdigest(),
    )
    digest = row.token_digest
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    report = Report()
    await _rotate_table(
        _db_returning([row]),
        _spec("project_filesystem_bindings"),
        target=2,
        dry_run=False,
        report=report,
    )
    assert report.rotated == 1 and not report.failures
    assert row.secret_key_version == 2 and row.token_digest == digest
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
    monkeypatch.setattr(bindings, "binding_for_session", AsyncMock(return_value=row))
    credential = await ProjectFilesystemBindingService(MagicMock()).credential(
        organization_id=organization_id,
        connection_id=row.connection_id,
        session_name=row.session_name,
        workspace_id=None,
        conversation_id=None,
    )
    assert credential.binding_id == row.id
    assert credential.token.get_secret_value() == plaintext
    assert plaintext not in repr(credential)


@pytest.mark.security
async def test_retained_environment_cleanup_credentials_rotate_after_owner_scope_is_detached(
    monkeypatch,
):
    from app.db.models.conversation_environment import ConversationEnvironment

    organization_id = uuid.uuid4()
    scope = VaultScope.organization(organization_id)
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    sealed = seal("private-provider-cleanup-credential", scope=scope)
    row = ConversationEnvironment(
        id=uuid.uuid4(),
        organization_id=None,
        user_id=None,
        conversation_id=None,
        vault_organization_id=organization_id,
        kind="desktop",
        state="expired",
        resource_ciphertext=sealed.ciphertext,
        resource_key_version=sealed.key_version,
    )
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    report = Report()
    await _rotate_table(
        _db_returning([row]),
        _spec("conversation_environments"),
        target=2,
        dry_run=False,
        report=report,
    )
    assert report.rotated == 1 and not report.failures
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
    assert row.resource_key_version == 2
    assert (
        unseal(row.resource_ciphertext, scope=scope, key_version=2)
        == "private-provider-cleanup-credential"
    )


@pytest.mark.security
async def test_private_browser_profile_key_rotates_under_original_person_after_deletion(
    monkeypatch,
):
    from app.db.models.browser_profile import BrowserProfile

    owner = uuid.uuid4()
    scope = VaultScope.user(owner)
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    sealed = seal("private-browser-profile-key", scope=scope)
    row = BrowserProfile(
        id=uuid.uuid4(),
        organization_id=None,
        user_id=None,
        vault_organization_id=uuid.uuid4(),
        vault_user_id=owner,
        sealed_state=sealed.ciphertext,
        secret_key_version=sealed.key_version,
    )
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    report = Report()
    await _rotate_table(
        _db_returning([row]), _spec("browser_profiles"), target=2, dry_run=False, report=report
    )
    assert report.rotated == 1 and not report.failures
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
    assert unseal(row.sealed_state, scope=scope, key_version=2) == "private-browser-profile-key"


def _retire_row(org: uuid.UUID, *, sealed: str, key_version: int = 1, status: str = "queued"):
    from types import SimpleNamespace

    from app.worker.jobs import RetireDropboxGrant

    payload = RetireDropboxGrant(
        organization_id=org,
        sealed=sealed,
        key_version=key_version,
        reason="replaced",
        name="Dropbox",
    ).model_dump(mode="json")
    return SimpleNamespace(id=uuid.uuid4(), organization_id=org, status=status, payload=payload)


@pytest.mark.parametrize("dry_run", [False, True])
async def test_a_queued_dropbox_grant_is_rewrapped_with_the_vault(monkeypatch, dry_run):
    from app.worker.jobs import RetireDropboxGrant

    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    org = uuid.uuid4()
    scope = VaultScope.organization(org)
    row = _retire_row(org, sealed=seal("grant", scope=scope).ciphertext)
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    report = Report()
    await sweep._rotate_dropbox_grants(
        _db_returning([row]), target=2, dry_run=dry_run, report=report
    )

    payload = RetireDropboxGrant.model_validate(row.payload)
    assert report.rotated == 1 and not report.failures
    assert payload.key_version == (1 if dry_run else 2)
    if not dry_run:
        monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {2: KEY_B})
    assert unseal(payload.sealed, scope=scope, key_version=payload.key_version) == "grant"


@pytest.mark.parametrize("dry_run", [False, True])
async def test_a_current_dropbox_grant_is_counted_without_rewrapping(
    monkeypatch: pytest.MonkeyPatch, dry_run: bool
) -> None:
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A, 2: KEY_B})
    org = uuid.uuid4()
    sealed = seal("grant", scope=VaultScope.organization(org))
    row = _retire_row(org, sealed=sealed.ciphertext, key_version=sealed.key_version)
    original_payload = row.payload.copy()
    report = Report()

    await sweep._rotate_dropbox_grants(
        _db_returning([row]), target=2, dry_run=dry_run, report=report
    )

    assert report.current == 1
    assert report.rotated == 0
    assert not report.failures
    assert row.payload == original_payload


async def test_a_blanked_dropbox_grant_is_skipped_and_a_broken_one_is_reported(monkeypatch):
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    org = uuid.uuid4()
    blank = _retire_row(org, sealed="", status="succeeded")
    broken = _retire_row(org, sealed="not-an-envelope")
    report = Report()
    await sweep._rotate_dropbox_grants(
        _db_returning([blank, broken]), target=1, dry_run=True, report=report
    )

    assert report.rotated == 0 and report.current == 0
    assert len(report.failures) == 1 and "not-an-envelope" not in str(report.failures)


async def test_a_dropbox_grant_job_owned_by_another_organization_is_reported_and_untouched(
    monkeypatch,
):
    monkeypatch.setattr(settings, "VAULT_MASTER_KEYS", {1: KEY_A})
    org = uuid.uuid4()
    row = _retire_row(org, sealed=seal("grant", scope=VaultScope.organization(org)).ciphertext)
    row.organization_id = uuid.uuid4()
    before = dict(row.payload)
    report = Report()
    await sweep._rotate_dropbox_grants(_db_returning([row]), target=1, dry_run=False, report=report)

    assert report.failures == [f"background_jobs {row.id}: invalid Dropbox grant owner"]
    assert report.rotated == 0 and report.current == 0
    assert row.payload == before
