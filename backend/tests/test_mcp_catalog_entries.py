"""What the curated MCP catalog offers for Microsoft 365 and Gmail.

The two self-hosted mail servers are listed; the six Work IQ application servers
Microsoft keeps for compatibility only are not, and `work-iq` states its terms.
"""

import json
from urllib.parse import urlsplit

from app.core import catalog
from app.services import mcp_audit
from app.services.mcp_catalog import BY_KEY, CATALOG

REMOVED = (
    "m365-mail",
    "m365-calendar",
    "m365-teams",
    "m365-sharepoint",
    "m365-onedrive",
    "m365-word",
)


def test_frappe_uses_the_site_endpoint_and_a_bearer_token() -> None:
    entry = BY_KEY["frappe"]
    assert entry.url == "" and entry.auth == "token"
    assert "/api/v2/mcp" in entry.token_hint and "OAuth" in entry.token_hint
    assert entry.icon == "frappe" and catalog.custom_icon(entry.icon) is not None


def test_logbrew_uses_the_hosted_oauth_server() -> None:
    entry = BY_KEY["logbrew"]
    assert entry.category == "observability"
    assert entry.auth == "oauth" and entry.url == "https://logbrew.co/mcp"
    assert entry.docs_url == "https://docs.logbrew.co/guides/mcp"
    assert entry.icon == "logbrew" and not entry.token_hint


def test_mint_uses_the_hosted_oauth_server_and_says_generation_is_paid() -> None:
    entry = BY_KEY["mint"]
    assert entry.category == "design"
    assert entry.auth == "oauth" and entry.url == "https://mcp.mint.gg/mcp"
    assert entry.docs_url == "https://docs.mint.gg/integrations/mcp"
    assert "paid" in entry.description and not entry.token_hint


def test_figma_states_that_only_listed_mcp_clients_can_sign_in() -> None:
    """Figma's remote server refuses every client that is not in its MCP catalog.

    The catalog card shows `description`; the OAuth dialog shows `token_hint`.
    Both have to name the limit, or Connect is a dead end (#4506).
    """
    entry = BY_KEY["figma"]
    assert entry.auth == "oauth" and entry.url == "https://mcp.figma.com/mcp"
    assert entry.description.startswith("AgenticOS cannot connect.")
    assert "MCP catalog" in entry.description
    assert "MCP catalog" in entry.token_hint
    assert "AgenticOS" in entry.token_hint
    assert "mcp:connect" in entry.token_hint


def test_questionpunk_uses_the_hosted_oauth_server() -> None:
    entry = BY_KEY["questionpunk"]
    assert entry.category == "productivity"
    assert entry.auth == "oauth" and entry.url == "https://app.questionpunk.com/api/v1"
    assert entry.docs_url == "https://www.questionpunk.com/features/mcp-server"
    assert entry.icon == "questionpunk" and catalog.custom_icon(entry.icon) is not None
    assert not entry.token_hint


def test_supabird_uses_the_hosted_oauth_server_and_says_it_is_paid() -> None:
    entry = BY_KEY["supabird"]
    assert entry.category == "marketing"
    assert entry.auth == "oauth" and entry.url == "https://api.supabird.io/mcp"
    assert entry.docs_url == "https://github.com/Farid18baku/supabird-mcp"
    assert entry.icon == "supabird" and catalog.custom_icon(entry.icon) is not None
    assert "paid" in entry.description and "published for real" in entry.description
    assert not entry.token_hint


def test_automatio_uses_the_hosted_oauth_server_and_names_the_credits() -> None:
    entry = BY_KEY["automatio"]
    assert entry.category == "data"
    assert entry.auth == "oauth" and entry.url == "https://automatio.ai/api/v1/mcp"
    assert entry.docs_url == "https://github.com/automatio-co/automatio-mcp"
    assert entry.icon == "automatio" and catalog.custom_icon(entry.icon) is not None
    assert "credits" in entry.description
    assert not entry.token_hint


def test_the_self_hosted_mail_servers_are_offered() -> None:
    for key in ("google-workspace", "ms-365"):
        entry = BY_KEY[key]
        assert entry.auth == "oauth"
        assert entry.url == ""
        assert entry.category == "communication"
    assert BY_KEY["google-workspace"].docs_url.endswith("taylorwilsdon/google_workspace_mcp")
    assert BY_KEY["ms-365"].docs_url.endswith("softeria/ms-365-mcp-server")
    assert "MCP_ENABLE_OAUTH21=true" in BY_KEY["google-workspace"].token_hint
    assert "--org-mode" in BY_KEY["ms-365"].token_hint


def test_the_work_iq_applications_are_gone_and_work_iq_stays() -> None:
    assert not set(REMOVED) & set(BY_KEY)
    work_iq = BY_KEY["work-iq"]
    assert work_iq.url == "https://workiq.svc.cloud.microsoft/mcp"
    assert work_iq.auth == "oauth"
    assert "Copilot Credits" in work_iq.description
    assert "25 results" in work_iq.description
    assert "tenant administrator" in work_iq.token_hint


def test_every_catalog_entry_has_a_check_and_no_check_names_a_removed_entry() -> None:
    rows = json.loads((catalog._DIR / mcp_audit.SNAPSHOT).read_text())
    checked = {row["key"] for row in rows if row["source"] == "catalog"}
    assert checked == {entry.key for entry in CATALOG}


def test_official_workspace_apps_have_independent_hosted_oauth_connections() -> None:
    hosts = {
        "google-gmail": "gmailmcp",
        "google-drive": "drivemcp",
        "google-docs": "docsmcp",
        "google-sheets": "sheetsmcp",
        "google-slides": "slidesmcp",
        "google-calendar": "calendarmcp",
        "google-chat": "chatmcp",
        "google-people": "people",
        "google-classroom": "classroommcp",
        "google-workspace-search": "workspacemcp",
    }
    for key, host in hosts.items():
        entry = BY_KEY[key]
        assert entry.url == f"https://{host}.googleapis.com/mcp/v1"
        assert entry.auth == "oauth"
        assert entry.docs_url.startswith("https://developers.google.com/")
        assert "Developer Preview" in entry.token_hint
        assert "OAuth client" in entry.token_hint
        assert entry.icon


def test_google_cloud_uses_verified_remote_addresses_without_region_placeholders() -> None:
    assert BY_KEY["bigquery"].url == "https://bigquery.googleapis.com/mcp"
    assert BY_KEY["bigquery"].docs_url
    official = [
        entry
        for entry in CATALOG
        if urlsplit(entry.url).scheme == "https"
        and (urlsplit(entry.url).hostname or "").endswith(".googleapis.com")
    ]
    assert len(official) >= 70
    assert len({entry.url for entry in official}) == len(official)
    for entry in official:
        assert entry.auth == "oauth"
        assert "REGION" not in entry.url
        assert entry.docs_url
        assert entry.token_hint
        assert entry.icon


def test_battle_training_uses_hosted_streamable_http_mcp() -> None:
    entry = BY_KEY["battle-training"]
    assert entry.category == "development"
    assert entry.auth == "none"
    assert entry.url == "https://api.battle.training/mcp"
    assert entry.docs_url == "https://battle.training"
    assert not entry.token_hint
    rows = json.loads((catalog._DIR / mcp_audit.SNAPSHOT).read_text())
    checks = [r for r in rows if r["source"] == "catalog" and r["key"] == "battle-training"]
    assert len(checks) == 1
    assert checks[0]["outcome"] == "open"
    assert checks[0]["tools"] >= 1
