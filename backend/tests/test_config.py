"""Tests for application settings validation."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.repositories.conversation import RUNNING_HORIZON


class TestDefaultOrgBudget:
    def test_a_positive_default_is_accepted(self):
        expected = Decimal("100")
        settings = Settings(DEFAULT_ORG_MONTHLY_BUDGET_USD=expected)
        assert expected == settings.DEFAULT_ORG_MONTHLY_BUDGET_USD

    def test_none_disables_the_default(self):
        """`None` is the older opt-in posture, not a misconfiguration."""
        settings = Settings(DEFAULT_ORG_MONTHLY_BUDGET_USD=None)
        assert settings.DEFAULT_ORG_MONTHLY_BUDGET_USD is None

    @pytest.mark.parametrize("bad", [Decimal("0"), Decimal("-1")])
    def test_a_non_positive_default_is_refused(self, bad):
        """Zero or below would refuse every new org's first run - the same reason
        `ck_organization_budget_positive` forbids it on the row."""
        with pytest.raises(ValidationError):
            Settings(DEFAULT_ORG_MONTHLY_BUDGET_USD=bad)


class TestDetachedChatTurn:
    def test_two_hours_is_the_longest_a_left_turn_may_run(self):
        """Past `RUNNING_HORIZON` the conversation list stops calling the run at
        work, so a longer grace would keep a turn going that nobody can see."""
        assert Settings(CHAT_DETACHED_TURN_MINUTES=120).CHAT_DETACHED_TURN_MINUTES == 120
        with pytest.raises(ValidationError):
            Settings(CHAT_DETACHED_TURN_MINUTES=121)

    def test_the_cap_is_the_conversation_lists_horizon(self):
        """The two numbers live apart and have to move together."""
        field = Settings.model_fields["CHAT_DETACHED_TURN_MINUTES"]
        cap = next(rule.le for rule in field.metadata if getattr(rule, "le", None) is not None)
        assert cap == RUNNING_HORIZON.total_seconds() / 60


KEY = "vault-master-key-" + "x" * 32


class TestVaultMasterKeyValidation:
    """The vault key must be explicit anywhere real credentials live.

    An unset `VAULT_MASTER_KEY` falls back to `SECRET_KEY`, whose default is a
    string published in this repository. The old validator refused that default
    only in production, so a staging deployment - first-class here - booted with
    its whole vault sealed under a public key (#8).
    """

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_an_unset_key_is_refused_outside_local_and_development(self, env):
        # SECRET_KEY and API_KEY are valid so the one refusal left is the vault's -
        # production already refused their defaults, staging refused nothing (#8).
        with pytest.raises(ValidationError, match="VAULT_MASTER_KEY"):
            Settings(
                ENVIRONMENT=env,
                SECRET_KEY="s" * 64,
                API_KEY="a" * 64,
                VAULT_MASTER_KEY="",
                VAULT_MASTER_KEYS={},
            )

    @pytest.mark.parametrize("env", ["local", "development"])
    def test_a_fresh_checkout_still_boots(self, env):
        settings = Settings(ENVIRONMENT=env, VAULT_MASTER_KEY="", VAULT_MASTER_KEYS={})
        assert settings.VAULT_MASTER_KEY == ""

    def test_the_single_key_satisfies_staging(self):
        settings = Settings(ENVIRONMENT="staging", VAULT_MASTER_KEY=KEY, VAULT_MASTER_KEYS={})
        assert settings.VAULT_MASTER_KEY == KEY

    def test_the_versioned_map_satisfies_staging(self):
        settings = Settings(ENVIRONMENT="staging", VAULT_MASTER_KEY="", VAULT_MASTER_KEYS={1: KEY})
        assert settings.VAULT_MASTER_KEYS == {1: KEY}

    def test_both_forms_at_once_are_refused(self):
        """Two sources for the current key make it ambiguous which seals new
        secrets - a rotation configured that way would be wrong half the time."""
        with pytest.raises(ValidationError, match="not both"):
            Settings(ENVIRONMENT="local", VAULT_MASTER_KEY=KEY, VAULT_MASTER_KEYS={1: KEY})

    def test_an_empty_key_in_the_map_is_refused(self):
        with pytest.raises(ValidationError, match="must not be empty"):
            Settings(ENVIRONMENT="local", VAULT_MASTER_KEY="", VAULT_MASTER_KEYS={1: ""})

    def test_a_non_positive_version_is_refused(self):
        """`key_version` columns default to 1 and `current_key_version` is the
        highest configured, so version 0 could never be anything but a mistake."""
        with pytest.raises(ValidationError, match="positive"):
            Settings(ENVIRONMENT="local", VAULT_MASTER_KEY="", VAULT_MASTER_KEYS={0: KEY})


class TestAlembicDriver:
    def test_the_sync_url_selects_the_installed_psycopg2(self):
        """SQLAlchemy 2.1 resolves a bare `postgresql://` to psycopg 3, which is not
        installed, and every migration failed to import it (#1906)."""
        from sqlalchemy.engine import make_url

        assert make_url(Settings().DATABASE_URL_SYNC).get_dialect().driver == "psycopg2"


class TestStoreTls:
    """Encrypted transport to the two stores, off by default (#1418)."""

    def test_both_urls_are_plaintext_by_default(self):
        settings = Settings()
        assert "ssl" not in settings.DATABASE_URL
        assert "sslmode" not in settings.DATABASE_URL_SYNC
        assert settings.REDIS_URL.startswith("redis://")

    def test_postgres_sslmode_sets_each_driver_s_own_parameter(self):
        # asyncpg's parameter is `ssl`; psycopg2 (Alembic) speaks libpq's `sslmode`.
        settings = Settings(POSTGRES_SSLMODE="require")
        assert settings.DATABASE_URL.endswith("?ssl=require")
        assert settings.DATABASE_URL_SYNC.endswith("?sslmode=require")

    def test_redis_ssl_switches_the_scheme_to_rediss_and_verifies_the_server(self):
        """`rediss://` alone leaves the chain and hostname checks to redis-py's
        defaults, which have differed between releases; the URL states both, so
        a certificate for another host is refused whatever version is installed."""
        url = Settings(REDIS_SSL=True).REDIS_URL
        assert url.startswith("rediss://")
        assert url.endswith("/0?ssl_cert_reqs=required&ssl_check_hostname=true")
        with_password = Settings(REDIS_SSL=True, REDIS_PASSWORD="pw").REDIS_URL
        assert with_password.startswith("rediss://:pw@")
        assert with_password.endswith("?ssl_cert_reqs=required&ssl_check_hostname=true")

    def test_a_plaintext_redis_url_carries_no_tls_parameters(self):
        assert "?" not in Settings(REDIS_SSL=False, REDIS_PASSWORD="pw").REDIS_URL


class TestWorkflowAdmissionQuota:
    """The admission ceilings must never sit below one graph's worth of nodes,
    and a deployment that only raised the graph cap must still start."""

    def test_the_defaults_hold_at_the_default_graph_cap(self):
        settings = Settings()
        assert settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG == 5000
        assert settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_PRINCIPAL == 2000

    def test_a_raised_graph_cap_scales_the_unset_ceilings(self):
        # Only the graph cap is set; the ceilings derive above it rather than
        # failing startup on a fixed default that is now too low.
        settings = Settings(WORKFLOW_GRAPH_MAX_NODES=3000)
        assert settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG == 30000
        assert settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_PRINCIPAL == 12000

    def test_an_explicit_ceiling_below_the_graph_cap_is_refused(self):
        with pytest.raises(ValidationError):
            Settings(WORKFLOW_GRAPH_MAX_NODES=500, WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG=100)

    def test_an_explicit_ceiling_at_or_above_the_cap_is_kept(self):
        settings = Settings(
            WORKFLOW_GRAPH_MAX_NODES=500, WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_PRINCIPAL=600
        )
        assert settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_PRINCIPAL == 600


class TestMcpAllowedHosts:
    """Read from the environment as a JSON list, like `CORS_ORIGINS`.

    `_env_file=None` keeps a developer's `backend/.env` out of the answer.
    """

    def test_a_deployment_that_never_set_it_lists_nothing(self, monkeypatch):
        """Empty is what keeps every internal address refused, so it has to be
        the default and not a value somebody remembered to write."""
        monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)

        assert Settings(_env_file=None).MCP_ALLOWED_HOSTS == []

    def test_the_environment_names_the_hosts_as_a_json_list(self, monkeypatch):
        monkeypatch.setenv("MCP_ALLOWED_HOSTS", '["postgres-mcp"]')

        assert Settings(_env_file=None).MCP_ALLOWED_HOSTS == ["postgres-mcp"]

    @pytest.mark.parametrize(
        "entry",
        [
            "169.254.169.254",
            "[fe80::1]",
            "fe80::1",
            "metadata.google.internal",
            "Metadata.Google.Internal.",
            " instance-data ",
            "100.100.100.200",
            "fd00:ec2::254",
            "2852039166",
            "0xa9fea9fe",
            "::ffff:169.254.169.254",
        ],
    )
    def test_a_metadata_or_link_local_entry_stops_the_settings_loading(self, entry):
        """A listed host is never range-checked, so these would hand any
        connection the instance's credentials. Refused however it is spelled,
        including the metadata addresses outside link-local and the numeric
        forms a resolver reads as `169.254.169.254`."""
        with pytest.raises(ValidationError, match="cloud metadata, link-local or loopback"):
            Settings(_env_file=None, MCP_ALLOWED_HOSTS=[entry])

    @pytest.mark.parametrize(
        "entry",
        [
            "localhost",
            "LOCALHOST.",
            "api.localhost",
            "127.0.0.1",
            "127.1",
            "[::1]",
            "0.0.0.0",
            "::ffff:127.0.0.1",
        ],
    )
    def test_a_loopback_entry_stops_the_settings_loading(self, entry):
        """Loopback is the API's own host: listing it would open every port the
        deployment binds there to every account."""
        with pytest.raises(ValidationError, match="cloud metadata, link-local or loopback"):
            Settings(_env_file=None, MCP_ALLOWED_HOSTS=[entry])

    @pytest.mark.parametrize("entry", ["postgres-mcp", "10.0.0.5", "fd00::1", "100.64.0.5"])
    def test_a_private_address_is_still_allowed(self, entry):
        """A private address is the reason the setting exists."""
        hosts = Settings(_env_file=None, MCP_ALLOWED_HOSTS=[entry]).MCP_ALLOWED_HOSTS

        assert hosts == [entry]


class TestOutboundPrivateAllowlist:
    """Read from the environment as a JSON list, like `MCP_ALLOWED_HOSTS`."""

    def test_a_deployment_that_never_set_it_lists_nothing(self, monkeypatch):
        monkeypatch.delenv("OUTBOUND_PRIVATE_ALLOWLIST", raising=False)

        assert Settings(_env_file=None).OUTBOUND_PRIVATE_ALLOWLIST == []

    def test_the_environment_names_entries_as_a_json_list(self, monkeypatch):
        monkeypatch.setenv("OUTBOUND_PRIVATE_ALLOWLIST", '["10.1.2.0/24", ".corp.example"]')

        assert Settings(_env_file=None).OUTBOUND_PRIVATE_ALLOWLIST == [
            "10.1.2.0/24",
            ".corp.example",
        ]

    @pytest.mark.parametrize("entry", ["127.0.0.0/8", ".internal", "http://wiki", "*.corp.example"])
    def test_a_refused_entry_stops_the_settings_loading_naming_it(self, entry):
        with pytest.raises(ValidationError, match="OUTBOUND_PRIVATE_ALLOWLIST lists") as raised:
            Settings(_env_file=None, OUTBOUND_PRIVATE_ALLOWLIST=[entry])

        assert repr(entry) in str(raised.value)

    @pytest.mark.parametrize(
        ("host", "entry"),
        [("db", "db"), ("pg.svc.example", ".svc.example"), ("10.0.0.7", "10.0.0.0/24")],
    )
    def test_the_database_host_cannot_be_listed(self, host, entry):
        with pytest.raises(ValidationError, match="reaches this deployment's database"):
            Settings(_env_file=None, POSTGRES_HOST=host, OUTBOUND_PRIVATE_ALLOWLIST=[entry])

    @pytest.mark.parametrize(
        ("host", "entry"),
        [("cache", "cache"), ("redis.svc.example", ".svc.example"), ("10.0.0.8", "10.0.0.0/24")],
    )
    def test_the_redis_host_cannot_be_listed(self, host, entry):
        with pytest.raises(ValidationError, match="reaches this deployment's Redis"):
            Settings(_env_file=None, REDIS_HOST=host, OUTBOUND_PRIVATE_ALLOWLIST=[entry])

    def test_the_api_host_cannot_be_listed_but_a_suffix_over_it_can(self):
        with pytest.raises(ValidationError, match="reaches this deployment's API"):
            Settings(
                _env_file=None,
                PUBLIC_BASE_URL="https://agents.corp.example",
                OUTBOUND_PRIVATE_ALLOWLIST=["agents.corp.example"],
            )

        accepted = Settings(
            _env_file=None,
            PUBLIC_BASE_URL="https://agents.corp.example",
            OUTBOUND_PRIVATE_ALLOWLIST=[".corp.example"],
        )
        assert accepted.OUTBOUND_PRIVATE_ALLOWLIST == [".corp.example"]

    def test_the_mcp_alias_is_checked_against_the_stores_too(self):
        with pytest.raises(ValidationError, match="MCP_ALLOWED_HOSTS lists"):
            Settings(_env_file=None, POSTGRES_HOST="db", MCP_ALLOWED_HOSTS=["db"])

    def test_an_api_host_that_is_an_address_cannot_be_listed_by_a_range(self):
        with pytest.raises(ValidationError, match="reaches this deployment's API"):
            Settings(
                _env_file=None,
                PUBLIC_BASE_URL="https://10.0.0.9",
                OUTBOUND_PRIVATE_ALLOWLIST=["10.0.0.0/24"],
            )


class TestLoggingConfiguration:
    def test_defaults_emit_info_without_console_spans(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
        monkeypatch.delenv("LOGFIRE_CONSOLE", raising=False)
        settings = Settings(_env_file=None)
        assert settings.LOG_LEVEL == "INFO"
        assert settings.LOGFIRE_CONSOLE is False

    def test_an_invalid_level_fails_at_startup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOG_LEVEL", "DEBIG")
        with pytest.raises(ValidationError, match="LOG_LEVEL"):
            Settings(_env_file=None)


@pytest.mark.security
def test_official_chatgpt_plan_usage_requires_a_persistent_installation_uuid() -> None:
    from uuid import uuid4

    assert not Settings().OPENAI_CHATGPT_PLAN_USAGE_ENABLED
    with pytest.raises(ValidationError, match="OPENAI_CHATGPT_HOST_ID"):
        Settings(OPENAI_CHATGPT_PLAN_USAGE_ENABLED=True, OPENAI_CHATGPT_HOST_ID=None)
    host = uuid4()
    configured = Settings(OPENAI_CHATGPT_PLAN_USAGE_ENABLED=True, OPENAI_CHATGPT_HOST_ID=host)
    assert host == configured.OPENAI_CHATGPT_HOST_ID


@pytest.mark.parametrize("bad", [0, -1])
def test_a_docling_result_cap_below_one_megabyte_is_refused(bad: int) -> None:
    """Zero would refuse every Docling document, text-only ones included."""
    with pytest.raises(ValidationError):
        Settings(DOCLING_MAX_RESULT_MB=bad)
